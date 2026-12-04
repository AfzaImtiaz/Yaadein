"""Dedup Agent: groups near-duplicate photos across all trip members and asks Gemini to pick the sharpest keeper."""
import logging
from datetime import datetime
from typing import Optional

from google.genai import types
from pydantic import BaseModel

from ..db import get_db
from .gemini_client import call_with_retry, extract_response_json, get_genai_client
from .photo_utils import compute_dhash, hamming_distance, load_photo_thumbnail_bytes

logger = logging.getLogger(__name__)


class KeeperChoice(BaseModel):
    keeper_id: str
    reason: str


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def _are_near_duplicates(a: dict, b: dict) -> bool:
    dist = hamming_distance(a.get("hash"), b.get("hash"))
    if dist is None:
        return False
    if dist <= 6:
        return True
    if dist <= 12:
        dt_a = _parse_iso(a.get("takenAt"))
        dt_b = _parse_iso(b.get("takenAt"))
        if dt_a and dt_b and abs((dt_a - dt_b).total_seconds()) <= 20 * 60:
            return True
    return False


def _pick_keeper_with_gemini(group: list[tuple[str, dict]]) -> tuple[str, str]:
    """Compare up to 4 candidate photos with Gemini multimodal to select the sharpest, best-framed shot."""
    candidates = group[:4]
    parts: list = [
        "These trip photos are near-duplicates. Pick the single best photoId to keep "
        "(sharpest focus, eyes open, best framing and lighting) and give a concise 1-sentence reason."
    ]
    loaded_ids = []
    for photo_id, data in candidates:
        thumb = load_photo_thumbnail_bytes(data)
        if thumb:
            loaded_ids.append(photo_id)
            parts.append(f"Photo ID: {photo_id}")
            parts.append(types.Part.from_bytes(data=thumb, mime_type="image/jpeg"))

    if len(loaded_ids) >= 2:
        try:
            client, model, _ = get_genai_client()

            def _invoke():
                return client.models.generate_content(
                    model=model,
                    contents=parts,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=KeeperChoice,
                    ),
                )

            resp = call_with_retry(_invoke)
            choice = KeeperChoice.model_validate_json(extract_response_json(resp))
            if choice.keeper_id in loaded_ids:
                return choice.keeper_id, choice.reason
        except Exception:
            logger.exception("Gemini keeper comparison failed; using quality-score fallback")

    best_id, best_data = max(
        group,
        key=lambda item: (
            0 if item[1].get("isBlurry") else 1,
            float(item[1].get("quality") or 0.0),
        ),
    )
    return best_id, "Highest visual sharpness and framing score"


def run(trip_id: str, log_fn=None) -> dict:
    db = get_db()
    photos_col = db.collection("trips").document(trip_id).collection("photos")
    docs = list(photos_col.stream())

    candidates: list[tuple[str, dict]] = []
    for doc in docs:
        data = doc.to_dict() or {}
        flags = data.get("flags") or {}
        if flags.get("sensitive"):
            continue
        if data.get("reviewStatus") == "restored":
            # Owner explicitly restored this photo; do not re-hide it as duplicate
            continue
        if not data.get("hash"):
            thumb = load_photo_thumbnail_bytes(data)
            if thumb:
                computed = compute_dhash(thumb)
                data["hash"] = computed
                photos_col.document(doc.id).update({"hash": computed})
        candidates.append((doc.id, data))

    n = len(candidates)
    if n < 2:
        if log_fn:
            log_fn(trip_id, "Dedup", "Fewer than 2 eligible photos; no duplicates to collapse")
        return {"groups": 0, "hidden": 0}

    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        for j in range(i + 1, n):
            if _are_near_duplicates(candidates[i][1], candidates[j][1]):
                union(i, j)

    clusters: dict[int, list[tuple[str, dict]]] = {}
    for idx, item in enumerate(candidates):
        clusters.setdefault(find(idx), []).append(item)

    dup_groups = [grp for grp in clusters.values() if len(grp) >= 2]
    if not dup_groups:
        if log_fn:
            log_fn(trip_id, "Dedup", f"Checked {n} photos across members — no near-duplicates found")
        return {"groups": 0, "hidden": 0}

    hidden_count = 0
    for grp in dup_groups:
        # If owner already approved all non-keepers in this group, leave untouched
        keeper_id, reason = _pick_keeper_with_gemini(grp)
        for photo_id, data in grp:
            existing_flags = dict(data.get("flags") or {})
            review_status = data.get("reviewStatus", "none")
            if photo_id == keeper_id:
                if existing_flags.get("duplicateOf") is not None:
                    photos_col.document(photo_id).update({
                        "flags.duplicateOf": None,
                        "flags.duplicateReason": reason,
                        "flags.hidden": False,
                    })
            else:
                if review_status == "approved":
                    continue
                photos_col.document(photo_id).update({
                    "flags.duplicateOf": keeper_id,
                    "flags.duplicateReason": reason,
                    "flags.hidden": True,
                    "reviewStatus": "pending",
                })
                hidden_count += 1

    if log_fn:
        log_fn(
            trip_id,
            "Dedup",
            f"Found {len(dup_groups)} near-duplicate group(s) across members — kept sharpest shots, held {hidden_count} for review",
        )
    return {"groups": len(dup_groups), "hidden": hidden_count}
