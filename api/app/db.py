import json
import os
from functools import lru_cache

import firebase_admin
from firebase_admin import credentials, firestore, storage

DEFAULT_PROJECT_ID = "yaadein-gdg-ad475"


def get_project_id() -> str:
    return (
        os.getenv("GOOGLE_CLOUD_PROJECT")
        or os.getenv("FIREBASE_PROJECT_ID")
        or DEFAULT_PROJECT_ID
    )


def get_firebase_project_id() -> str:
    return (
        os.getenv("FIREBASE_PROJECT_ID")
        or os.getenv("GOOGLE_CLOUD_PROJECT")
        or DEFAULT_PROJECT_ID
    )


def init_firebase():
    """Initialize Firebase Admin from service account JSON or ADC / Cloud Run identity."""
    if not firebase_admin._apps:
        raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        cred = credentials.Certificate(json.loads(raw)) if raw else None
        project_id = get_firebase_project_id()
        options = {"projectId": project_id}
        bucket = os.getenv("FIREBASE_STORAGE_BUCKET")
        if bucket:
            options["storageBucket"] = bucket
        firebase_admin.initialize_app(cred, options)


@lru_cache(maxsize=1)
def get_db():
    init_firebase()
    return firestore.client()


def get_bucket():
    """Return optional Cloud Storage bucket if configured, else None."""
    bucket_name = os.getenv("FIREBASE_STORAGE_BUCKET")
    if not bucket_name:
        return None
    init_firebase()
    return storage.bucket(bucket_name)
