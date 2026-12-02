
import os
import secrets
import string
import logging
from typing import Literal, Optional

import firebase_admin
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from firebase_admin import auth as fb_auth
from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists
from pydantic import BaseModel, Field

from .db import get_db
from .pipeline import log, run_pipeline, set_status

MAX_PHOTOS_PER_TRIP = 200

logger = logging.getLogger(__name__)

app = FastAPI(title="Yaadein API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip()
        for o in os.getenv(
            "ALLOWED_ORIGINS", "http://localhost:5173"
        ).split(",")
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- auth + access helpers ----------

def current_uid(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer token")

    try:
        # Initialize Firebase Admin before token verification.
        if not firebase_admin._apps:
            firebase_admin.initialize_app()

        decoded_token = fb_auth.verify_id_token(authorization[7:])
        return decoded_token["uid"]

    except Exception:
        logger.exception("Firebase token verification failed")
        raise HTTPException(401, "Invalid or expired token")


def trip_ref(trip_id: str):
    return get_db().collection("trips").document(trip_id)


def require_member(trip_id: str, uid: str):
    if not trip_ref(trip_id).collection("members").document(uid).get().exists:
        raise HTTPException(403, "Not a member of this trip")


def new_code(n: int = 6) -> str:
    return "".join(
        secrets.choice(string.ascii_uppercase + string.digits)
        for _ in range(n)
    )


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
    storagePath: str
    thumbPath: str
    takenAt: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    hash: Optional[str] = None


class Review(BaseModel):
    photoId: str
    action: Literal["approve", "restore", "hide"]


# ---------- routes ----------

@app.get("/health")
def health():
    return {"ok": True}


@app.post("/trips")
def create_trip(body: CreateTrip, uid: str = Depends(current_uid)):
    ref = get_db().collection("trips").document()
    code = new_code()

    ref.set({
        "name": body.name,
        "startDate": body.startDate,
        "endDate": body.endDate,
        "ownerUid": uid,
        "joinCode": code,
        "status": "uploading",
        "summary": None,
        "coverPhotoId": None,
        "createdAt": firestore.SERVER_TIMESTAMP,
    })

    ref.collection("members").document(uid).set({
        "name": body.ownerName,
        "joinedAt": firestore.SERVER_TIMESTAMP,
        "photoCount": 0,
    })

    log(ref.id, "Trip Concierge", f"Trip '{body.name}' created")

    return {"tripId": ref.id, "joinCode": code}


@app.post("/trips/{trip_id}/join")
def join_trip(trip_id: str, body: JoinTrip, uid: str = Depends(current_uid)):
    snap = trip_ref(trip_id).get()

    if not snap.exists or snap.to_dict().get("joinCode") != body.joinCode.upper():
        raise HTTPException(404, "Trip not found or wrong code")

    member = trip_ref(trip_id).collection("members").document(uid)

    if not member.get().exists:
        member.set({
            "name": body.name,
            "joinedAt": firestore.SERVER_TIMESTAMP,
            "photoCount": 0,
        })
        log(trip_id, "Trip Concierge", f"{body.name} joined the trip")

    return {"tripId": trip_id, "name": snap.to_dict().get("name")}


@app.post("/trips/{trip_id}/photos/register")
def register_photo(
    trip_id: str,
    body: RegisterPhoto,
    uid: str = Depends(current_uid),
):
    require_member(trip_id, uid)

    prefix = f"trips/{trip_id}/{uid}/"

    if not (
        body.storagePath.startswith(prefix)
        and body.thumbPath.startswith(prefix)
    ):
        raise HTTPException(
            400, "Storage path must be inside your own upload folder"
        )

    photos = trip_ref(trip_id).collection("photos")

    if len(photos.limit(MAX_PHOTOS_PER_TRIP).get()) >= MAX_PHOTOS_PER_TRIP:
        raise HTTPException(
            429, f"Trip photo limit ({MAX_PHOTOS_PER_TRIP}) reached"
        )

    try:
        photos.document(body.photoId).create({
            "uploaderUid": uid,
            "storagePath": body.storagePath,
            "thumbPath": body.thumbPath,
            "takenAt": body.takenAt,
            "lat": body.lat,
            "lng": body.lng,
            "hash": body.hash,
            "tags": [],
            "captionEn": None,
            "captionUr": None,
            "altText": None,
            "quality": None,
            "flags": {
                "sensitive": False,
                "sensitiveType": None,
                "duplicateOf": None,
                "hidden": False,
            },
            "chapterId": None,
            "reviewStatus": "none",
            "createdAt": firestore.SERVER_TIMESTAMP,
        })

    except AlreadyExists:
        return {"ok": True, "duplicate": True}

    trip_ref(trip_id).collection("members").document(uid).update({
        "photoCount": firestore.Increment(1)
    })

    return {"ok": True}


@app.post("/trips/{trip_id}/process", status_code=202)
def process(
    trip_id: str,
    background: BackgroundTasks,
    uid: str = Depends(current_uid),
):
    require_member(trip_id, uid)

    if trip_ref(trip_id).get().to_dict().get("status") == "processing":
        return {"status": "already_running"}

    set_status(trip_id, "processing")
    background.add_task(run_pipeline, trip_id)

    return {"status": "started"}


@app.post("/trips/{trip_id}/review")
def review(
    trip_id: str,
    body: Review,
    uid: str = Depends(current_uid),
):
    require_member(trip_id, uid)

    if trip_ref(trip_id).get().to_dict().get("ownerUid") != uid:
        raise HTTPException(403, "Only the trip owner can review")

    ref = trip_ref(trip_id).collection("photos").document(body.photoId)

    if not ref.get().exists:
        raise HTTPException(404, "Photo not found")

    if body.action == "approve":
        ref.update({"reviewStatus": "approved"})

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
