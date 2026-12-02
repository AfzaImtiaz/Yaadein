"""Agent pipeline entry point. Member B owns the wiring; Member C plugs agents in."""
from firebase_admin import firestore
from .db import get_db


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
