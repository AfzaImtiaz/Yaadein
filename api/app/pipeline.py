"""Agent pipeline entry point. Member B owns the wiring; Member C plugs agents in."""
import argparse
import json
import os
import sys
from pathlib import Path
from typing import Literal

from firebase_admin import firestore
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from .db import get_db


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
    alt_text: str


def log(trip_id: str, agent: str, message: str) -> None:
    get_db().collection("trips").document(trip_id).collection("agentLog").add(
        {"agent": agent, "message": message, "ts": firestore.SERVER_TIMESTAMP}
    )


def set_status(trip_id: str, status: str) -> None:
    get_db().collection("trips").document(trip_id).update({"status": status})


def run_pipeline(trip_id: str) -> None:
    try:
        log(trip_id, "Trip Concierge", "Starting analysis of new photos")
        # TODO (Member C): replace the stubs below with real agents, in this order:
        #   from .agents import curator, dedup, storyteller
        #   curator.run(trip_id); dedup.run(trip_id); storyteller.run(trip_id)
        log(trip_id, "Curator", "(stub) photos analysed")
        log(trip_id, "Dedup", "(stub) duplicates checked")
        log(trip_id, "Storyteller", "(stub) chapters created")
        set_status(trip_id, "ready")
        log(trip_id, "Trip Concierge", "Album is ready")
    except Exception as e:  # never leave a trip stuck in "processing"
        log(trip_id, "Trip Concierge", f"Pipeline failed: {e}")
        set_status(trip_id, "error")


def _prepare_thumbnail(photo_path: Path) -> bytes:
    from io import BytesIO

    from PIL import Image, ImageOps

    with Image.open(photo_path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((768, 768), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="JPEG", quality=85, optimize=True)
        return output.getvalue()


def _curate_photo(client, model: str, photo_path: Path) -> CuratedPhoto:
    from google.genai import types

    prompt = (
        "Analyze this trip photo. Return the requested schema. Use Roman Urdu "
        "for caption_ur. Set sensitive.flag when it contains an ID card, "
        "passport, receipt, or screenshot; otherwise use type 'none'."
    )
    response = client.models.generate_content(
        model=model,
        contents=[
            prompt,
            types.Part.from_bytes(
                data=_prepare_thumbnail(photo_path),
                mime_type="image/jpeg",
            ),
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=CuratedPhoto,
        ),
    )
    if not response.text:
        raise RuntimeError(f"Gemini returned no structured output for {photo_path.name}")
    return CuratedPhoto.model_validate_json(response.text)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Curate local trip photos with the existing Gemini Curator schema."
    )
    parser.add_argument("photo_folder", type=Path, help="Folder containing photos to curate")
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

    if not args.photo_folder.is_dir():
        parser.error(f"photo folder does not exist: {args.photo_folder}")

    model = os.getenv("GEMINI_MODEL")
    if not model:
        parser.error("Set GEMINI_MODEL in the environment or repository-root .env file")
    if "," in model:
        parser.error("GEMINI_MODEL must contain one model ID, not a comma-separated list")

    photo_paths = sorted(
        (
            path
            for path in args.photo_folder.iterdir()
            if path.is_file()
            and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
        ),
        key=lambda path: path.name.casefold(),
    )
    if not photo_paths:
        parser.error(f"no supported photo files found in {args.photo_folder}")

    selected_paths = photo_paths[:200]
    print(
        f"Curating {len(selected_paths)} of {len(photo_paths)} photos (200-photo cap).",
        file=sys.stderr,
    )

    from google import genai

    with genai.Client() as client:
        for photo_path in selected_paths:
            curated = _curate_photo(client, model, photo_path)
            print(
                json.dumps(
                    {"file": photo_path.name, **curated.model_dump()},
                    ensure_ascii=False,
                )
            )
    return 0
