"""Storyteller Agent: organizes visible photos into narrative chapters, cover photo, highlight reel, and trip summary."""
import json
import logging
from datetime import datetime
from typing import Optional

from google.genai import types
from pydantic import BaseModel

from ..db import get_db
from .gemini_client import call_with_retry, extract_response_json, get_genai_client

logger = logging.getLogger(__name__)


class ChapterPlan(BaseModel):
    title: str
    title_ur: str = ""
    summary: str = ""
    photo_ids: list[str]


class StoryOutput(BaseModel):
    trip_summary: str
    trip_summary_ur: str = ""
    cover_photo_id: str
    highlight_photo_ids: list[str]
    chapters: list[ChapterPlan]


def _sort_key(item: tuple[str, dict]) -> str:
    _, data = item
    taken = data.get("takenAt")
    if taken:
        return str(taken)
    created = data.get("createdAt")
    if created:
        return str(created)
    return item[0]


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    except Exception:
        return None


def _fallback_story(visible: list[tuple[str, dict]], trip_name: str) -> StoryOutput:
    chapters: list[ChapterPlan] = []
    current_ids: list[str] = []
    prev_dt: Optional[datetime] = None

    for photo_id, data in visible:
        dt = _parse_dt(data.get("takenAt"))
        if current_ids and dt and prev_dt and (dt - prev_dt).total_seconds() > 4 * 3600:
            idx = len(chapters) + 1
            chapters.append(ChapterPlan(
                title=f"Chapter {idx}",
                title_ur=f"Baab {idx}",
                summary="Moments captured together along the way.",
                photo_ids=current_ids,
            ))
            current_ids = []
        current_ids.append(photo_id)
        if dt:
            prev_dt = dt

    if current_ids:
        idx = len(chapters) + 1
        chapters.append(ChapterPlan(
            title=f"Chapter {idx}: {trip_name}" if idx == 1 else f"Chapter {idx}",
            title_ur=f"Baab {idx}",
            summary="Shared memories from the trip.",
            photo_ids=current_ids,
        ))

    ranked = sorted(visible, key=lambda x: float(x[1].get("quality") or 0.5), reverse=True)
    cover_id = ranked[0][0]
    highlights = [pid for pid, _ in ranked[:10]]
    return StoryOutput(
        trip_summary=f"{len(visible)} curated moments from {trip_name}, organized into {len(chapters)} chapter(s).",
        trip_summary_ur=f"{trip_name} ki {len(visible)} khoobsurat yaadein, {len(chapters)} hisson mein.",
        cover_photo_id=cover_id,
        highlight_photo_ids=highlights,
        chapters=chapters,
    )


def _normalize_story(story: StoryOutput, visible: list[tuple[str, dict]], trip_name: str) -> StoryOutput:
    valid_ids = [pid for pid, _ in visible]
    valid_set = set(valid_ids)
    seen: set[str] = set()
    clean_chapters: list[ChapterPlan] = []

    for ch in story.chapters:
        ids = [pid for pid in ch.photo_ids if pid in valid_set and pid not in seen]
        if ids:
            seen.update(ids)
            clean_chapters.append(ChapterPlan(
                title=ch.title.strip() or f"Chapter {len(clean_chapters) + 1}",
                title_ur=ch.title_ur.strip(),
                summary=ch.summary.strip(),
                photo_ids=ids,
            ))

    missing = [pid for pid in valid_ids if pid not in seen]
    if missing:
        if clean_chapters:
            clean_chapters[-1].photo_ids.extend(missing)
        else:
            clean_chapters.append(ChapterPlan(
                title=f"{trip_name} Highlights",
                title_ur=f"{trip_name} ki Yaadein",
                summary="Memories from the trip.",
                photo_ids=missing,
            ))

    cover = story.cover_photo_id if story.cover_photo_id in valid_set else valid_ids[0]
    highlights = [pid for pid in story.highlight_photo_ids if pid in valid_set][:10]
    if not highlights:
        highlights = valid_ids[:10]

    return StoryOutput(
        trip_summary=story.trip_summary.strip() or f"Memories from {trip_name}.",
        trip_summary_ur=story.trip_summary_ur.strip(),
        cover_photo_id=cover,
        highlight_photo_ids=highlights,
        chapters=clean_chapters,
    )


def run(trip_id: str, log_fn=None) -> dict:
    db = get_db()
    trip_doc = db.collection("trips").document(trip_id)
    trip_data = trip_doc.get().to_dict() or {}
    trip_name = trip_data.get("name", "Trip")

    photos_col = trip_doc.collection("photos")
    all_docs = list(photos_col.stream())

    visible: list[tuple[str, dict]] = []
    for doc in all_docs:
        data = doc.to_dict() or {}
        if (data.get("flags") or {}).get("hidden"):
            continue
        visible.append((doc.id, data))

    visible.sort(key=_sort_key)

    chapters_col = trip_doc.collection("chapters")
    for old_ch in chapters_col.stream():
        old_ch.reference.delete()

    if not visible:
        trip_doc.update({"summary": "No visible photos yet.", "coverPhotoId": None, "highlightPhotoIds": []})
        if log_fn:
            log_fn(trip_id, "Storyteller", "No visible photos available to build chapters")
        return {"chapters": 0, "visible": 0}

    timeline_payload = [
        {
            "photoId": pid,
            "takenAt": data.get("takenAt"),
            "scene": data.get("scene"),
            "tags": data.get("tags", []),
            "captionEn": data.get("captionEn"),
            "quality": data.get("quality"),
            "peopleCount": data.get("peopleCount", 0),
        }
        for pid, data in visible
    ]

    story: Optional[StoryOutput] = None
    try:
        client, model, _ = get_genai_client()
        prompt = (
            f"You are the Storyteller agent for a shared trip album named '{trip_name}'.\n"
            "Given this chronological timeline of visible photos, group ALL photoId values into 1 to 6 "
            "meaningful narrative chapters (e.g. 'Chapter 1: Morning Road to Hunza'). "
            "Every photoId in the input MUST appear in exactly one chapter.\n"
            "Also write a warm 2-sentence trip_summary (English) and trip_summary_ur (Roman Urdu), "
            "pick the best cover_photo_id, and pick up to 10 highlight_photo_ids.\n\n"
            f"Timeline JSON:\n{json.dumps(timeline_payload, ensure_ascii=False)}"
        )

        def _invoke():
            return client.models.generate_content(
                model=model,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=StoryOutput,
                ),
            )

        resp = call_with_retry(_invoke)
        raw_story = StoryOutput.model_validate_json(extract_response_json(resp))
        story = _normalize_story(raw_story, visible, trip_name)
    except Exception:
        logger.exception("Storyteller Gemini call failed; using deterministic chapter fallback")
        story = _fallback_story(visible, trip_name)

    for order, ch in enumerate(story.chapters, start=1):
        ch_photos = [next((d for pid, d in visible if pid == p), {}) for p in ch.photo_ids]
        times = [str(p.get("takenAt")) for p in ch_photos if p.get("takenAt")]
        ch_ref = chapters_col.document()
        ch_ref.set({
            "title": ch.title,
            "titleUr": ch.title_ur,
            "summary": ch.summary,
            "order": order,
            "startAt": min(times) if times else None,
            "endAt": max(times) if times else None,
            "photoIds": ch.photo_ids,
        })
        for pid in ch.photo_ids:
            photos_col.document(pid).update({"chapterId": ch_ref.id})

    trip_doc.update({
        "summary": story.trip_summary,
        "summaryUr": story.trip_summary_ur,
        "coverPhotoId": story.cover_photo_id,
        "highlightPhotoIds": story.highlight_photo_ids,
    })

    if log_fn:
        log_fn(
            trip_id,
            "Storyteller",
            f"Created {len(story.chapters)} chapter(s), picked cover photo and {len(story.highlight_photo_ids)} highlight(s)",
        )
    return {"chapters": len(story.chapters), "visible": len(visible)}
