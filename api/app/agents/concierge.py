"""Trip Concierge Orchestrator: coordinates Curator -> Dedup -> Storyteller and logs live progress."""
import logging

from ..db import get_db
from . import curator, dedup, storyteller

logger = logging.getLogger(__name__)


def run_trip_pipeline(trip_id: str, log_fn, set_status_fn, force: bool = False) -> dict:
    db = get_db()
    trip_snap = db.collection("trips").document(trip_id).get()
    if not trip_snap.exists:
        raise ValueError(f"Trip {trip_id} not found")

    try:
        log_fn(trip_id, "Trip Concierge", "Starting multi-agent pipeline (Curator → Dedup → Storyteller)")

        curator_res = curator.run(trip_id, log_fn=log_fn, force=force)
        dedup_res = dedup.run(trip_id, log_fn=log_fn)
        story_res = storyteller.run(trip_id, log_fn=log_fn)

        set_status_fn(trip_id, "ready")
        log_fn(
            trip_id,
            "Trip Concierge",
            f"Album is ready! {story_res['visible']} photo(s) across {story_res['chapters']} chapter(s).",
        )
        return {
            "status": "ready",
            "curator": curator_res,
            "dedup": dedup_res,
            "storyteller": story_res,
        }
    except Exception as exc:
        logger.exception("Pipeline failed for trip %s", trip_id)
        log_fn(trip_id, "Trip Concierge", f"Pipeline failed: {exc}")
        set_status_fn(trip_id, "error")
        raise
