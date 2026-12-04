"""Photo thumbnail loading, resizing (max 768px), and perceptual dHash helpers."""
import base64
from io import BytesIO
from typing import Optional

from PIL import Image, ImageOps

from ..db import get_bucket

MAX_GEMINI_DIM = 768


def decode_b64_bytes(thumb_b64: str) -> bytes:
    payload = thumb_b64.split(",", 1)[1] if "," in thumb_b64 else thumb_b64
    return base64.b64decode(payload)


def resize_to_jpeg_768(raw_bytes: bytes) -> bytes:
    """Ensure image is oriented, RGB, and at most 768px on its longest side."""
    with Image.open(BytesIO(raw_bytes)) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((MAX_GEMINI_DIM, MAX_GEMINI_DIM), Image.Resampling.LANCZOS)
        out = BytesIO()
        image.save(out, format="JPEG", quality=85, optimize=True)
        return out.getvalue()


def load_photo_thumbnail_bytes(photo: dict) -> Optional[bytes]:
    """Load 768px thumbnail bytes from Firestore thumbB64 or Cloud Storage."""
    thumb_b64 = photo.get("thumbB64")
    if thumb_b64:
        return decode_b64_bytes(thumb_b64)

    bucket = get_bucket()
    if bucket:
        path = photo.get("thumbPath") or photo.get("storagePath")
        if path:
            blob = bucket.blob(path)
            if blob.exists():
                raw = blob.download_as_bytes()
                if photo.get("thumbPath"):
                    return raw
                return resize_to_jpeg_768(raw)
    return None


def compute_dhash(image_bytes: bytes) -> str:
    """Compute a 64-bit difference hash (16 hex chars) for near-duplicate detection."""
    with Image.open(BytesIO(image_bytes)) as image:
        gray = ImageOps.exif_transpose(image).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
        bits = 0
        for row in range(8):
            offset = row * 9
            for col in range(8):
                bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
        return f"{bits:016x}"


def hamming_distance(hash_a: Optional[str], hash_b: Optional[str]) -> Optional[int]:
    if not hash_a or not hash_b:
        return None
    try:
        return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()
    except ValueError:
        return None
