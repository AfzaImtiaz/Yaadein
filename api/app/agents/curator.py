"""Curator Agent: multimodal Gemini vision tagging, captions (EN/Roman UR/UR script), alt-text, and privacy holds."""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal, Optional

from google.genai import types
from pydantic import BaseModel, Field

from ..db import get_db
from .gemini_client import call_with_retry, extract_response_json, get_genai_client
from .photo_utils import compute_dhash, load_photo_thumbnail_bytes

logger = logging.getLogger(__name__)
MAX_PHOTOS_PER_TRIP = 200


class SensitivePhotoFlag(BaseModel):
    flag: bool
    type: Literal["id_card", "passport", "receipt", "screenshot", "none"]


class CuratedPhoto(BaseModel):
    tags: list[str]
    scene: str
    people_count: int = Field(ge=0)
    quality: float = Field(ge=0, le=1)
    is_blurry: bool
    sensitive: SensitivePhotoFlag
    caption_en: str
    caption_ur: str
    caption_ur_script: str = ""
    alt_text: str


CURATOR_PROMPT = (
    "You are the Curator agent for Yaadein, a shared group trip album app from Pakistan. "
    "Analyze this 768px trip photo and return structured JSON matching the schema.\n"
    "- tags: 3-6 lowercase keywords (e.g. 'mountain', 'sunset', 'dinner', 'laughing', 'chai').\n"
    "- scene: concise 2-5 word scene description.\n"
    "- people_count: integer count of visible people.\n"
    "- quality: 0.0 to 1.0 (sharpness, lighting, framing).\n"
    "- is_blurry: true if noticeably out of focus or motion-blurred.\n"
    "- sensitive: set flag=true and type='id_card' (CNIC/ID), 'passport', 'receipt' (bill/ticket/bank slip), "
    "or 'screenshot' (chat/phone UI screenshot); otherwise flag=false and type='none'.\n"
    "- caption_en: warm, concise 1-sentence caption in English.\n"
    "- caption_ur: warm, natural Roman Urdu caption (e.g. 'Jheel par ghuroob dekhte dost').\n"
    "- caption_ur_script: same warm caption in Urdu script (e.g. 'جھیل پر غروب آفتاب دیکھتے دوست').\n"
    "- alt_text: clear accessibility description for a blind or low-vision friend using a screen reader."
)


def curate_image_bytes(image_bytes: bytes, client=None, model: Optional[str] = None) -> CuratedPhoto:
    if client is None or model is None:
        client, model, _ = get_genai_client()

    def _invoke():
        return client.models.generate_content(
            model=model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
                CURATOR_PROMPT,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=CuratedPhoto,
            ),
        )

    response = call_with_retry(_invoke)
    return CuratedPhoto.model_validate_json(extract_response_json(response))


def _curate_single_doc(trip_id: str, doc_id: str, data: dict, client, model: str) -> dict:
    thumb_bytes = load_photo_thumbnail_bytes(data)
    if not thumb_bytes:
        return {"photoId": doc_id, "skipped": True, "reason": "no_thumbnail"}

    photo_hash = data.get("hash") or compute_dhash(thumb_bytes)
    curated = curate_image_bytes(thumb_bytes, client=client, model=model)

    existing_flags = dict(data.get("flags") or {})
    review_status = data.get("reviewStatus", "none")

    is_sensitive = curated.sensitive.flag and curated.sensitive.type != "none"
    if review_status in {"approved", "restored"}:
        # Respect prior owner review decision
        flags_update = existing_flags
        next_review_status = review_status
    elif is_sensitive:
        flags_update = {
            **existing_flags,
            "sensitive": True,
            "sensitiveType": curated.sensitive.type,
            "hidden": True,
        }
        next_review_status = "pending"
    else:
        flags_update = {
            **existing_flags,
            "sensitive": False,
            "sensitiveType": None,
        }
        next_review_status = review_status

    get_db().collection("trips").document(trip_id).collection("photos").document(doc_id).update({
        "hash": photo_hash,
        "tags": [t.strip().lower() for t in curated.tags[:8] if t.strip()],
        "scene": curated.scene,
        "peopleCount": curated.people_count,
        "quality": round(float(curated.quality), 3),
        "isBlurry": curated.is_blurry,
        "captionEn": curated.caption_en,
        "captionUr": curated.caption_ur,
        "captionUrScript": curated.caption_ur_script,
        "altText": curated.alt_text,
        "flags": flags_update,
        "reviewStatus": next_review_status,
    })
    return {
        "photoId": doc_id,
        "skipped": False,
        "sensitive": is_sensitive,
        "sensitiveType": curated.sensitive.type if is_sensitive else None,
    }


def run(trip_id: str, log_fn=None) -> dict:
    db = get_db()
    docs = list(
        db.collection("trips")
        .document(trip_id)
        .collection("photos")
        .limit(MAX_PHOTOS_PER_TRIP)
        .stream()
    )

    pending = []
    for doc in docs:
        data = doc.to_dict() or {}
        if data.get("captionEn") is not None and data.get("quality") is not None and data.get("hash"):
            continue
        pending.append((doc.id, data))

    if not pending:
        if log_fn:
            log_fn(trip_id, "Curator", f"All {len(docs)} photos already curated (cached in Firestore)")
        return {"total": len(docs), "analysed": 0, "sensitive": 0, "failed": 0}

    client, model, billing_mode = get_genai_client()
    if log_fn:
        log_fn(
            trip_id,
            "Curator",
            f"Inspecting {len(pending)} photo(s) with Gemini ({model}, {billing_mode})...",
        )

    analysed = 0
    sensitive_count = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {
            pool.submit(_curate_single_doc, trip_id, doc_id, data, client, model): doc_id
            for doc_id, data in pending
        }
        for future in as_completed(futures):
            doc_id = futures[future]
            try:
                res = future.result()
                if not res.get("skipped"):
                    analysed += 1
                if res.get("sensitive"):
                    sensitive_count += 1
            except Exception as exc:
                failed += 1
                logger.exception("Curator failed for photo %s in trip %s", doc_id, trip_id)
                # Populate safe fallback metadata so downstream agents can continue
                try:
                    db.collection("trips").document(trip_id).collection("photos").document(doc_id).update({
                        "tags": ["trip", "memory"],
                        "scene": "trip moment",
                        "peopleCount": 0,
                        "quality": 0.5,
                        "isBlurry": False,
                        "captionEn": "A shared trip moment",
                        "captionUr": "Safar ka ek yaadgar lamha",
                        "captionUrScript": "سفر کا ایک یادگار لمحہ",
                        "altText": "Trip photo uploaded by a group member.",
                    })
                except Exception:
                    logger.exception("Failed writing curator fallback for %s", doc_id)

    summary_msg = f"Curator analysed {analysed} photo(s)"
    if sensitive_count:
        summary_msg += f" · held {sensitive_count} sensitive item(s) for owner approval"
    if failed:
        summary_msg += f" · {failed} used fallback metadata"
    if log_fn:
        log_fn(trip_id, "Curator", summary_msg)

    return {"total": len(docs), "analysed": analysed, "sensitive": sensitive_count, "failed": failed}
