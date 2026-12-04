"""Agent pipeline entry point & local CLI."""
import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from firebase_admin import firestore

from .agents.concierge import run_trip_pipeline
from .agents.curator import CuratedPhoto, SensitivePhotoFlag, curate_image_bytes
from .agents.photo_utils import resize_to_jpeg_768
from .db import get_db

__all__ = ["CuratedPhoto", "SensitivePhotoFlag", "log", "set_status", "run_pipeline", "main"]


def log(trip_id: str, agent: str, message: str) -> None:
    get_db().collection("trips").document(trip_id).collection("agentLog").add(
        {"agent": agent, "message": message, "ts": firestore.SERVER_TIMESTAMP}
    )


def set_status(trip_id: str, status: str) -> None:
    get_db().collection("trips").document(trip_id).update({"status": status})


def run_pipeline(trip_id: str, force: bool = False) -> None:
    try:
        run_trip_pipeline(trip_id, log_fn=log, set_status_fn=set_status, force=force)
    except Exception:
        # Error already logged and status already marked "error" inside run_trip_pipeline
        pass


def _prepare_thumbnail(photo_path: Path) -> bytes:
    return resize_to_jpeg_768(photo_path.read_bytes())


def _curate_photo(client, model: str, photo_path: Path) -> CuratedPhoto:
    return curate_image_bytes(_prepare_thumbnail(photo_path), client=client, model=model)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Curate local trip photos with the Gemini Curator schema."
    )
    parser.add_argument("photo_folder", type=Path, help="Folder containing photos to curate")
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

    if not args.photo_folder.is_dir():
        parser.error(f"photo folder does not exist: {args.photo_folder}")

    model = os.getenv("GEMINI_MODEL") or os.getenv("MODEL_NAME")
    if not model:
        parser.error("Set GEMINI_MODEL or MODEL_NAME in the environment or repository-root .env file")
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

    from .agents.gemini_client import get_genai_client

    client, resolved_model, mode = get_genai_client()
    active_model = model or resolved_model
    print(f"Using model={active_model} via {mode}", file=sys.stderr)
    for photo_path in selected_paths:
        curated = _curate_photo(client, active_model, photo_path)
        print(
            json.dumps(
                {"file": photo_path.name, **curated.model_dump()},
                ensure_ascii=False,
            )
        )
    return 0
