"""Librarian Agent: natural-language search across trip photos using captions, tags, scenes, and alt-text."""
import json
import logging

from google.genai import types
from pydantic import BaseModel

from ..db import get_db
from .gemini_client import call_with_retry, extract_response_json, get_genai_client

logger = logging.getLogger(__name__)


class LibrarianAnswer(BaseModel):
    answer: str
    photo_ids: list[str]


def answer_question(trip_id: str, question: str) -> dict:
    db = get_db()
    trip_doc = db.collection("trips").document(trip_id)
    trip_data = trip_doc.get().to_dict() or {}
    trip_name = trip_data.get("name", "Trip")

    members_map = {
        m.id: (m.to_dict() or {}).get("name", "Friend")
        for m in trip_doc.collection("members").stream()
    }

    catalog = []
    valid_ids = set()
    for doc in trip_doc.collection("photos").stream():
        data = doc.to_dict() or {}
        if (data.get("flags") or {}).get("hidden"):
            continue
        valid_ids.add(doc.id)
        catalog.append({
            "photoId": doc.id,
            "by": members_map.get(data.get("uploaderUid", ""), "Member"),
            "takenAt": data.get("takenAt"),
            "scene": data.get("scene"),
            "tags": data.get("tags", []),
            "peopleCount": data.get("peopleCount", 0),
            "captionEn": data.get("captionEn"),
            "captionUr": data.get("captionUr"),
            "altText": data.get("altText"),
        })

    if not catalog:
        return {"answer": "There are no visible curated photos in this trip yet.", "photoIds": []}

    try:
        client, model, _ = get_genai_client()
        prompt = (
            f"You are the Librarian agent for the '{trip_name}' photo album.\n"
            f"User question: {question}\n\n"
            "Search the photo catalog below and return:\n"
            "- answer: a concise, friendly 1-2 sentence reply.\n"
            "- photo_ids: the matching photoId values ordered by relevance (empty list if none match).\n\n"
            f"Catalog JSON:\n{json.dumps(catalog, ensure_ascii=False)}"
        )

        def _invoke():
            return client.models.generate_content(
                model=model,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=LibrarianAnswer,
                ),
            )

        resp = call_with_retry(_invoke)
        parsed = LibrarianAnswer.model_validate_json(extract_response_json(resp))
        matched = [pid for pid in parsed.photo_ids if pid in valid_ids]
        return {"answer": parsed.answer, "photoIds": matched}
    except Exception:
        logger.exception("Librarian Gemini search failed; using keyword fallback")

    tokens = [t.strip().lower() for t in question.split() if len(t.strip()) > 2]
    scored = []
    for item in catalog:
        haystack = " ".join([
            str(item.get("scene") or ""),
            " ".join(item.get("tags") or []),
            str(item.get("captionEn") or ""),
            str(item.get("captionUr") or ""),
            str(item.get("altText") or ""),
            str(item.get("by") or ""),
        ]).lower()
        score = sum(1 for tok in tokens if tok in haystack)
        if score > 0:
            scored.append((score, item["photoId"]))
    scored.sort(reverse=True)
    matched = [pid for _, pid in scored[:20]]
    if matched:
        return {
            "answer": f"Found {len(matched)} photo(s) matching '{question}'.",
            "photoIds": matched,
        }
    return {
        "answer": f"I couldn't find any photos matching '{question}'. Try another scene, person, or activity.",
        "photoIds": [],
    }
