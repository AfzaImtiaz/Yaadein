"""Curator Agent: multimodal Gemini vision tagging, captions (EN/Roman UR/UR script), alt-text, and privacy holds."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal, Optional

from google.genai import types
from pydantic import BaseModel, Field

from ..db import get_db
from .gemini_client import call_with_retry, extract_response_json, get_genai_client
from .photo_utils import compute_dhash, load_photo_thumbnail_bytes

logger = logging.getLogger(__name__)
MAX_PHOTOS_PER_TRIP = 200

_ID_CARD_RE = re.compile(
    r"\b(cnic|nicop|id\s*card|identity\s*card|national\s*id|driving\s*licen[cs]e|"
    r"driver'?s\s*licen[cs]e|student\s*id|employee\s*id|aadhaar|pan\s*card|"
    r"debit\s*card|credit\s*card|atm\s*card|smart\s*card|b-?form)\b",
    re.IGNORECASE,
)
_PASSPORT_RE = re.compile(r"\b(passport|boarding\s*pass|visa\s*page)\b", re.IGNORECASE)
_RECEIPT_RE = re.compile(
    r"\b(receipt|invoice|hotel\s*bill|restaurant\s*bill|utility\s*bill|fuel\s*bill|"
    r"electricity\s*bill|bill\s*slip|payment\s*slip|bank\s*slip|transaction\s*slip|"
    r"cash\s*memo|tax\s*invoice|pos\s*slip|easypaisa|jazzcash|toll\s*slip|"
    r"prescription|handwritten\s*note|script|document)\b",
    re.IGNORECASE,
)
_SCREENSHOT_RE = re.compile(r"\b(screenshot|screen\s*shot)\b", re.IGNORECASE)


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
    "- sensitive: PRIVACY GUARDRAIL — check carefully if this image is or prominently shows ANY "
    "sensitive personal or financial document. Set flag=true and:\n"
    "  * type='id_card' for any CNIC, Smart NIC, NICOP, B-Form, national ID, driving license, "
    "student/employee ID card, debit/credit/ATM card, or government ID document.\n"
    "  * type='passport' for any passport page, visa, or boarding pass.\n"
    "  * type='receipt' for any paper or digital receipt, restaurant/hotel/fuel/toll bill, invoice, "
    "cash memo, ATM/POS slip, bank/JazzCash/Easypaisa transfer slip, or ticket.\n"
    "  * type='screenshot' for phone/chat/app UI screenshots.\n"
    "  When in doubt about any receipt, bill, invoice, or ID card, ALWAYS set flag=true so a human reviewer can verify it. "
    "Otherwise set flag=false and type='none'.\n"
    "- caption_en: warm, concise 1-sentence caption in English.\n"
    "- caption_ur: warm, natural Roman Urdu caption (e.g. 'Jheel par ghuroob dekhte dost').\n"
    "- caption_ur_script: same warm caption in Urdu script (e.g. 'جھیل پر غروب آفتاب دیکھتے دوست').\n"
    "- alt_text: clear accessibility description for a blind or low-vision friend using a screen reader."
)


def _resolve_sensitive_flag(curated: CuratedPhoto, existing_flags: dict) -> tuple[bool, Optional[str]]:
    """Combine Gemini structured sensitive flag with keyword/pre-hold safeguards."""
    if curated.sensitive.flag and curated.sensitive.type != "none":
        return True, curated.sensitive.type

    haystack = " ".join([
        " ".join(curated.tags),
        curated.scene,
        curated.caption_en,
        curated.alt_text,
    ])
    if _ID_CARD_RE.search(haystack):
        return True, "id_card"
    if _PASSPORT_RE.search(haystack):
        return True, "passport"
    if _RECEIPT_RE.search(haystack):
        return True, "receipt"
    if _SCREENSHOT_RE.search(haystack):
        return True, "screenshot"

    if curated.sensitive.flag:
        return True, "receipt" if "bill" in haystack.lower() else "id_card"

    if existing_flags.get("sensitive") and existing_flags.get("sensitiveType"):
        return True, str(existing_flags["sensitiveType"])

    return False, None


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

    is_sensitive, sensitive_type = _resolve_sensitive_flag(curated, existing_flags)
    if review_status in {"approved", "restored"}:
        # Respect prior owner review decision
        flags_update = existing_flags
        next_review_status = review_status
    elif is_sensitive:
        flags_update = {
            **existing_flags,
            "sensitive": True,
            "sensitiveType": sensitive_type,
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

    tags = [t.strip().lower() for t in curated.tags[:8] if t.strip()]
    if is_sensitive and "sensitive" not in tags:
        tags.append("sensitive")

    get_db().collection("trips").document(trip_id).collection("photos").document(doc_id).update({
        "hash": photo_hash,
        "tags": tags,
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
        "sensitiveType": sensitive_type if is_sensitive else None,
    }


def run(trip_id: str, log_fn=None, force: bool = False) -> dict:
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
        if not force and data.get("captionEn") is not None and data.get("quality") is not None and data.get("hash"):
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
    first_error = None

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
                if first_error is None:
                    first_error = str(exc)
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
        summary_msg += f" · {failed} failed Gemini ({first_error})"
    if log_fn:
        log_fn(trip_id, "Curator", summary_msg)

    return {"total": len(docs), "analysed": analysed, "sensitive": sensitive_count, "failed": failed}
