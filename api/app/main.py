import io
import logging
import os
import secrets
import string
import zipfile
from datetime import datetime
from typing import Literal, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from firebase_admin import auth as fb_auth
from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists
from pydantic import BaseModel, Field

from .agents import chaser, librarian
from .agents.gemini_client import get_model_name, should_use_vertexai
from .agents.photo_utils import load_photo_thumbnail_bytes
from .db import get_db, get_project_id, init_firebase
from .pipeline import log, run_pipeline, set_status

MAX_PHOTOS_PER_TRIP = 200

logger = logging.getLogger(__name__)

DEFAULT_ORIGINS = (
    "http://localhost:5173,"
    "http://127.0.0.1:5173,"
    "https://yaadein-gdg-ad475.web.app,"
    "https://yaadein-gdg-ad475.firebaseapp.com"
)

app = FastAPI(title="Yaadein API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip()
        for o in os.getenv("ALLOWED_ORIGINS", DEFAULT_ORIGINS).split(",")
        if o.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- auth + access helpers ----------

def current_uid(
    authorization: str = Header(default=""),
    x_dev_uid: str = Header(default=""),
) -> str:
    if authorization.startswith("Bearer "):
        try:
            init_firebase()
            decoded_token = fb_auth.verify_id_token(authorization[7:])
            return decoded_token["uid"]
        except Exception:
            logger.exception("Firebase token verification failed")
            raise HTTPException(401, "Invalid or expired token")

    if os.getenv("ALLOW_DEV_AUTH", "").lower() == "true" and x_dev_uid.strip():
        return x_dev_uid.strip()

    raise HTTPException(401, "Missing bearer token")


def trip_ref(trip_id: str):
    return get_db().collection("trips").document(trip_id)


def require_member(trip_id: str, uid: str) -> dict:
    snap = trip_ref(trip_id).get()
    if not snap.exists:
        raise HTTPException(404, "Trip not found")
    if not trip_ref(trip_id).collection("members").document(uid).get().exists:
        raise HTTPException(403, "Not a member of this trip")
    return snap.to_dict() or {}


def new_code(n: int = 6) -> str:
    return "".join(
        secrets.choice(string.ascii_uppercase + string.digits)
        for _ in range(n)
    )


def _serialize_ts(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _serialize_doc(doc_id: str, data: dict) -> dict:
    out = {"id": doc_id}
    for k, v in data.items():
        if isinstance(v, datetime) or hasattr(v, "isoformat"):
            out[k] = _serialize_ts(v)
        else:
            out[k] = v
    return out


# ---------- models ----------

class CreateTrip(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    ownerName: str = Field(min_length=1, max_length=40)
    startDate: Optional[str] = None
    endDate: Optional[str] = None


class JoinTrip(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    joinCode: str


class RegisterPhoto(BaseModel):
    photoId: str = Field(min_length=1, max_length=64)
    storagePath: Optional[str] = None
    thumbPath: Optional[str] = None
    thumbB64: Optional[str] = Field(default=None, max_length=350000)
    takenAt: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    hash: Optional[str] = None
    fileName: Optional[str] = Field(default=None, max_length=160)


class Review(BaseModel):
    photoId: str
    action: Literal["approve", "restore", "hide"]


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=300)


class NudgeRequest(BaseModel):
    joinUrl: Optional[str] = None


# ---------- routes ----------

@app.get("/health")
def health():
    return {
        "ok": True,
        "project": get_project_id(),
        "vertexai": should_use_vertexai(),
        "model": get_model_name(),
    }


@app.get("/trips")
def list_my_trips(uid: str = Depends(current_uid)):
    db = get_db()
    docs = list(db.collection("trips").where("memberUids", "array_contains", uid).stream())

    # Fallback for any earlier trips created before memberUids was added
    if not docs:
        owner_docs = list(db.collection("trips").where("ownerUid", "==", uid).stream())
        docs = owner_docs

    trips = []
    for doc in docs:
        data = doc.to_dict() or {}
        photo_count = sum(
            int((m.to_dict() or {}).get("photoCount") or 0)
            for m in doc.reference.collection("members").stream()
        )
        cover_b64 = None
        cover_id = data.get("coverPhotoId")
        if cover_id:
            cover_snap = doc.reference.collection("photos").document(cover_id).get()
            if cover_snap.exists:
                cover_b64 = (cover_snap.to_dict() or {}).get("thumbB64")
        if not cover_b64:
            first_photos = list(doc.reference.collection("photos").limit(1).stream())
            if first_photos:
                cover_b64 = (first_photos[0].to_dict() or {}).get("thumbB64")

        serialized = _serialize_doc(doc.id, data)
        serialized["tripId"] = doc.id
        serialized["photoCount"] = photo_count
        serialized["coverThumbB64"] = cover_b64
        trips.append(serialized)

    trips.sort(key=lambda t: str(t.get("createdAt") or ""), reverse=True)
    return {"trips": trips}


@app.post("/trips")
def create_trip(body: CreateTrip, uid: str = Depends(current_uid)):
    ref = get_db().collection("trips").document()
    code = new_code()

    ref.set({
        "name": body.name.strip(),
        "startDate": body.startDate,
        "endDate": body.endDate,
        "ownerUid": uid,
        "memberUids": [uid],
        "joinCode": code,
        "status": "uploading",
        "summary": None,
        "summaryUr": None,
        "coverPhotoId": None,
        "highlightPhotoIds": [],
        "createdAt": firestore.SERVER_TIMESTAMP,
    })

    ref.collection("members").document(uid).set({
        "name": body.ownerName.strip(),
        "joinedAt": firestore.SERVER_TIMESTAMP,
        "photoCount": 0,
    })

    log(ref.id, "Trip Concierge", f"Trip '{body.name.strip()}' created by {body.ownerName.strip()}")

    return {"tripId": ref.id, "joinCode": code}


@app.post("/trips/join")
def join_trip_by_code(body: JoinTrip, uid: str = Depends(current_uid)):
    code = body.joinCode.strip().upper()
    matches = list(get_db().collection("trips").where("joinCode", "==", code).limit(1).stream())
    if not matches:
        raise HTTPException(404, "Trip not found or wrong invite code")

    snap = matches[0]
    trip_id = snap.id
    return _join_trip_doc(trip_id, snap.to_dict() or {}, body.name.strip(), uid)


@app.post("/trips/{trip_id}/join")
def join_trip(trip_id: str, body: JoinTrip, uid: str = Depends(current_uid)):
    snap = trip_ref(trip_id).get()
    data = snap.to_dict() or {}
    if not snap.exists or data.get("joinCode") != body.joinCode.strip().upper():
        raise HTTPException(404, "Trip not found or wrong code")

    return _join_trip_doc(trip_id, data, body.name.strip(), uid)


def _join_trip_doc(trip_id: str, trip_data: dict, member_name: str, uid: str) -> dict:
    ref = trip_ref(trip_id)
    member = ref.collection("members").document(uid)
    if not member.get().exists:
        member.set({
            "name": member_name,
            "joinedAt": firestore.SERVER_TIMESTAMP,
            "photoCount": 0,
        })
        ref.update({"memberUids": firestore.ArrayUnion([uid])})
        log(trip_id, "Trip Concierge", f"{member_name} joined the trip")
    else:
        ref.update({"memberUids": firestore.ArrayUnion([uid])})
    return {"tripId": trip_id, "name": trip_data.get("name")}


@app.get("/trips/{trip_id}")
def get_trip_detail(trip_id: str, uid: str = Depends(current_uid)):
    trip_data = require_member(trip_id, uid)
    ref = trip_ref(trip_id)
    is_owner = trip_data.get("ownerUid") == uid

    members = [
        _serialize_doc(m.id, m.to_dict() or {})
        for m in ref.collection("members").stream()
    ]

    photos = []
    for p in ref.collection("photos").stream():
        pdata = p.to_dict() or {}
        flags = pdata.get("flags") or {}
        is_sensitive_pending = bool(flags.get("sensitive")) and pdata.get("reviewStatus") == "pending"
        # Privacy: keep unreviewed sensitive photo pixels hidden from other members
        if is_sensitive_pending and not is_owner and pdata.get("uploaderUid") != uid:
            pdata = {**pdata, "thumbB64": None, "storagePath": None, "thumbPath": None}
        photos.append(_serialize_doc(p.id, pdata))

    photos.sort(key=lambda p: str(p.get("takenAt") or p.get("createdAt") or ""))

    chapters = [
        _serialize_doc(c.id, c.to_dict() or {})
        for c in ref.collection("chapters").stream()
    ]
    chapters.sort(key=lambda c: int(c.get("order") or 0))

    logs = [
        _serialize_doc(l.id, l.to_dict() or {})
        for l in ref.collection("agentLog").stream()
    ]
    logs.sort(key=lambda l: str(l.get("ts") or ""))

    trip_out = _serialize_doc(trip_id, trip_data)
    trip_out["tripId"] = trip_id

    return {
        "trip": trip_out,
        "members": members,
        "photos": photos,
        "chapters": chapters,
        "agentLog": logs,
        "viewerUid": uid,
        "isOwner": is_owner,
    }


@app.post("/trips/{trip_id}/photos/register")
def register_photo(trip_id: str, body: RegisterPhoto, uid: str = Depends(current_uid)):
    require_member(trip_id, uid)
    if body.storagePath or body.thumbPath:
        prefix = f"trips/{trip_id}/{uid}/"
        if not ((body.storagePath or "").startswith(prefix) and (body.thumbPath or "").startswith(prefix)):
            raise HTTPException(400, "Storage path must be inside your own upload folder")

    photos = trip_ref(trip_id).collection("photos")
    if len(photos.select([]).limit(MAX_PHOTOS_PER_TRIP).get()) >= MAX_PHOTOS_PER_TRIP:
        raise HTTPException(429, f"Trip photo limit ({MAX_PHOTOS_PER_TRIP}) reached")

    try:
        photos.document(body.photoId).create({
            "uploaderUid": uid,
            "storagePath": body.storagePath,
            "thumbPath": body.thumbPath,
            "thumbB64": body.thumbB64,
            "fileName": body.fileName,
            "takenAt": body.takenAt,
            "lat": body.lat,
            "lng": body.lng,
            "hash": body.hash,
            "tags": [],
            "scene": None,
            "peopleCount": 0,
            "isBlurry": False,
            "captionEn": None,
            "captionUr": None,
            "captionUrScript": None,
            "altText": None,
            "quality": None,
            "flags": {
                "sensitive": False,
                "sensitiveType": None,
                "duplicateOf": None,
                "duplicateReason": None,
                "hidden": False,
            },
            "chapterId": None,
            "reviewStatus": "none",
            "createdAt": firestore.SERVER_TIMESTAMP,
        })
    except AlreadyExists:
        return {"ok": True, "duplicate": True}

    trip_ref(trip_id).collection("members").document(uid).update({"photoCount": firestore.Increment(1)})
    return {"ok": True}


@app.post("/trips/{trip_id}/process", status_code=202)
def process(
    trip_id: str,
    background: BackgroundTasks,
    sync: bool = Query(default=False),
    uid: str = Depends(current_uid),
):
    trip_data = require_member(trip_id, uid)

    if trip_data.get("status") == "processing":
        return {"status": "already_running"}

    set_status(trip_id, "processing")
    if sync:
        run_pipeline(trip_id)
        return {"status": "completed"}

    background.add_task(run_pipeline, trip_id)
    return {"status": "started"}


@app.post("/trips/{trip_id}/review")
def review(
    trip_id: str,
    body: Review,
    uid: str = Depends(current_uid),
):
    trip_data = require_member(trip_id, uid)

    if trip_data.get("ownerUid") != uid:
        raise HTTPException(403, "Only the trip owner can review")

    ref = trip_ref(trip_id).collection("photos").document(body.photoId)
    snap = ref.get()
    if not snap.exists:
        raise HTTPException(404, "Photo not found")

    if body.action == "approve":
        ref.update({"reviewStatus": "approved", "flags.hidden": True})
    elif body.action == "restore":
        ref.update({
            "reviewStatus": "restored",
            "flags.hidden": False,
            "flags.duplicateOf": None,
            "flags.sensitive": False,
        })
    else:
        ref.update({
            "reviewStatus": "approved",
            "flags.hidden": True,
        })

    log(
        trip_id,
        "Trip Concierge",
        f"Owner chose '{body.action}' for photo {body.photoId}",
    )

    return {"ok": True}


@app.post("/trips/{trip_id}/ask")
def ask_album(trip_id: str, body: AskRequest, uid: str = Depends(current_uid)):
    require_member(trip_id, uid)
    result = librarian.answer_question(trip_id, body.question.strip())
    log(trip_id, "Librarian", f"Answered query: '{body.question.strip()}' ({len(result['photoIds'])} match(es))")
    return result


@app.post("/trips/{trip_id}/nudges")
def get_nudges(trip_id: str, body: Optional[NudgeRequest] = None, uid: str = Depends(current_uid)):
    require_member(trip_id, uid)
    join_url = body.joinUrl if body and body.joinUrl else ""
    nudges = chaser.generate_nudges(trip_id, join_url=join_url)
    log(trip_id, "Chaser", f"Prepared {len(nudges)} friendly nudge draft(s)")
    return {"nudges": nudges}


@app.get("/trips/{trip_id}/export")
def export_trip(trip_id: str, uid: str = Depends(current_uid)):
    trip_data = require_member(trip_id, uid)
    ref = trip_ref(trip_id)
    trip_name = trip_data.get("name", "yaadein-trip")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        story_lines = [
            f"Yaadein Album: {trip_name}",
            f"Summary: {trip_data.get('summary') or ''}",
            f"Roman Urdu: {trip_data.get('summaryUr') or ''}",
            "",
            "Photos:",
        ]
        idx = 0
        for doc in ref.collection("photos").stream():
            pdata = doc.to_dict() or {}
            if (pdata.get("flags") or {}).get("hidden"):
                continue
            img_bytes = load_photo_thumbnail_bytes(pdata)
            if not img_bytes:
                continue
            idx += 1
            fname = f"photos/{idx:03d}_{doc.id}.jpg"
            zf.writestr(fname, img_bytes)
            story_lines.append(
                f"- {fname} | {pdata.get('takenAt') or 'no-date'} | "
                f"{pdata.get('captionEn') or ''} | {pdata.get('captionUr') or ''}"
            )
        zf.writestr("trip-story.txt", "\n".join(story_lines))

    safe_name = "".join(c if c.isalnum() or c in "-_" else "-" for c in trip_name).strip("-") or "yaadein-album"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.zip"'},
    )


@app.delete("/trips/{trip_id}")
def delete_trip(trip_id: str, uid: str = Depends(current_uid)):
    trip_data = require_member(trip_id, uid)
    if trip_data.get("ownerUid") != uid:
        raise HTTPException(403, "Only the trip owner can delete this trip")

    ref = trip_ref(trip_id)
    for sub in ("photos", "chapters", "members", "agentLog"):
        for doc in ref.collection(sub).stream():
            doc.reference.delete()
    ref.delete()
    return {"ok": True}
