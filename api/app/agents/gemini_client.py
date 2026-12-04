"""Shared Gemini client helper preferring Vertex AI so GCP hackathon credits are billed."""
import logging
import os
from functools import lru_cache
from typing import Any, Callable, TypeVar

from google import genai
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from ..db import get_project_id

logger = logging.getLogger(__name__)
T = TypeVar("T")

DEFAULT_MODEL = "gemini-3-flash-preview"
DEFAULT_LOCATION = "global"


def get_model_name() -> str:
    model = (
        os.getenv("MODEL_NAME")
        or os.getenv("GEMINI_MODEL")
        or DEFAULT_MODEL
    ).strip()
    if "," in model:
        model = model.split(",")[0].strip()
    return model or DEFAULT_MODEL


def should_use_vertexai() -> bool:
    """Use Vertex AI by default (bills GCP credits) unless explicitly disabled for local API-key dev."""
    flag = os.getenv("USE_VERTEXAI", "").strip().lower()
    if flag in {"0", "false", "no"}:
        return False
    if flag in {"1", "true", "yes"}:
        return True
    if os.getenv("K_SERVICE") or os.getenv("GOOGLE_CLOUD_PROJECT"):
        return True
    # If only GEMINI_API_KEY is present locally without GOOGLE_CLOUD_PROJECT, allow API key fallback,
    # otherwise prefer Vertex AI with ADC.
    if os.getenv("GEMINI_API_KEY") and not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        return False
    return True


@lru_cache(maxsize=1)
def get_genai_client() -> tuple[genai.Client, str, str]:
    """Return (client, model_name, billing_mode)."""
    model = get_model_name()
    use_vertex = should_use_vertexai()
    if use_vertex:
        project = get_project_id()
        location = os.getenv("GOOGLE_CLOUD_LOCATION", DEFAULT_LOCATION)
        try:
            client = genai.Client(vertexai=True, project=project, location=location)
            logger.info("Initialized Gemini client via Vertex AI (project=%s, location=%s, model=%s)", project, location, model)
            return client, model, "vertexai"
        except Exception as exc:
            api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            if api_key:
                logger.warning("Vertex AI init failed (%s); falling back to GEMINI_API_KEY", exc)
                return genai.Client(api_key=api_key), model, "gemini_api"
            raise

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if api_key:
        logger.info("Initialized Gemini client via API key (model=%s)", model)
        return genai.Client(api_key=api_key), model, "gemini_api"

    project = get_project_id()
    location = os.getenv("GOOGLE_CLOUD_LOCATION", DEFAULT_LOCATION)
    return genai.Client(vertexai=True, project=project, location=location), model, "vertexai"


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type(Exception),
)
def call_with_retry(fn: Callable[[], T]) -> T:
    return fn()


def extract_response_json(response: Any) -> str:
    text = getattr(response, "text", None)
    if text:
        return text
    raise RuntimeError("Gemini returned empty structured output")
