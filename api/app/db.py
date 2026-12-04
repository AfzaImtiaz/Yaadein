import json, os
from functools import lru_cache
import firebase_admin
from firebase_admin import credentials, firestore


def init_firebase():
    """Use the service account from an env var on Vercel; fall back to local login."""
    if not firebase_admin._apps:
        raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        cred = credentials.Certificate(json.loads(raw)) if raw else None
        firebase_admin.initialize_app(cred, {"projectId": "yaadein-gdg-ad475"})


@lru_cache(maxsize=1)
def get_db():
    init_firebase()
    return firestore.client()