"""Chaser Agent: spots members who haven't contributed yet and drafts friendly EN / Roman Urdu / Urdu WhatsApp nudges."""
import json
import logging
from urllib.parse import quote

from google.genai import types
from pydantic import BaseModel

from ..db import get_db
from .gemini_client import call_with_retry, extract_response_json, get_genai_client

logger = logging.getLogger(__name__)


class NudgeDraft(BaseModel):
    uid: str
    message_en: str
    message_roman_ur: str
    message_ur: str


class NudgeBatch(BaseModel):
    nudges: list[NudgeDraft]


def generate_nudges(trip_id: str, join_url: str = "") -> list[dict]:
    db = get_db()
    trip_doc = db.collection("trips").document(trip_id)
    trip_data = trip_doc.get().to_dict() or {}
    trip_name = trip_data.get("name", "our trip")
    join_code = trip_data.get("joinCode", "")

    members = []
    for doc in trip_doc.collection("members").stream():
        data = doc.to_dict() or {}
        members.append({
            "uid": doc.id,
            "name": data.get("name", "Friend"),
            "photoCount": int(data.get("photoCount") or 0),
        })

    if not members:
        return []

    avg_photos = sum(m["photoCount"] for m in members) / max(len(members), 1)
    under_contributing = [
        m for m in members
        if m["photoCount"] == 0 or (avg_photos >= 4 and m["photoCount"] < avg_photos * 0.4)
    ]
    if not under_contributing:
        return []

    link_hint = join_url or f"invite code {join_code}"

    drafts_by_uid: dict[str, NudgeDraft] = {}
    try:
        client, model, _ = get_genai_client()
        prompt = (
            f"You are the Chaser agent for Yaadein, helping collect missing trip photos for '{trip_name}'.\n"
            f"Invite link / code: {link_hint} (code: {join_code}).\n"
            "For each friend below, write a warm, playful 1-2 sentence nudge asking them to drop their photos "
            "into the shared album so originals don't get compressed on WhatsApp:\n"
            "- message_en: friendly English\n"
            "- message_roman_ur: warm Pakistani Roman Urdu (e.g. 'Yaar apni photos bhi daal do...')\n"
            "- message_ur: Urdu script\n\n"
            f"Friends JSON:\n{json.dumps(under_contributing, ensure_ascii=False)}"
        )

        def _invoke():
            return client.models.generate_content(
                model=model,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=NudgeBatch,
                ),
            )

        resp = call_with_retry(_invoke)
        parsed = NudgeBatch.model_validate_json(extract_response_json(resp))
        drafts_by_uid = {d.uid: d for d in parsed.nudges}
    except Exception:
        logger.exception("Chaser Gemini call failed; using template nudges")

    results = []
    for m in under_contributing:
        draft = drafts_by_uid.get(m["uid"])
        if draft:
            msg_en = draft.message_en
            msg_roman = draft.message_roman_ur
            msg_ur = draft.message_ur
        else:
            name = m["name"]
            msg_en = (
                f"Hey {name}! We're putting together our {trip_name} album on Yaadein — "
                f"drop your photos here ({link_hint}, code {join_code}) so we keep full-quality originals!"
            )
            msg_roman = (
                f"Yaar {name}! {trip_name} ki saari yaadein Yaadein album mein jama ho rahi hain — "
                f"apni photos bhi daal do ({link_hint}, code {join_code}) taake WhatsApp par quality kharab na ho!"
            )
            msg_ur = (
                f"سلام {name}! {trip_name} کی تصاویر یادیں البم میں جمع ہو رہی ہیں۔ "
                f"اپنی تصاویر یہاں شامل کریں ({join_code})۔"
            )

        results.append({
            "uid": m["uid"],
            "name": m["name"],
            "photoCount": m["photoCount"],
            "messageEn": msg_en,
            "messageRomanUr": msg_roman,
            "messageUr": msg_ur,
            "whatsappUrlRomanUr": f"https://wa.me/?text={quote(msg_roman)}",
            "whatsappUrlEn": f"https://wa.me/?text={quote(msg_en)}",
        })
    return results
