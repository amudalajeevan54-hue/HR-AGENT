"""Centralized Google Gen AI SDK wrapper with .env discovery, model verification, and safe error handling."""

from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
from typing import Any, TypeVar

from dotenv import dotenv_values, load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

# Resolve project root reliably regardless of terminal working directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent
ENV_CANDIDATE_PATHS = [
    PROJECT_ROOT / ".env",
    WORKSPACE_ROOT / ".env",
]

T = TypeVar("T", bound=BaseModel)

_PLACEHOLDER_KEYS = {
    "",
    "your_google_gemini_api_key_here",
    "your_actual_google_gemini_api_key",
    "your_api_key_here",
    "replace_me",
}

SUPPORTED_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.5-pro",
]

# Short-lived cache for live health checks (keyed by sha256(key)+model, never stores key)
_CONNECTION_CACHE: dict[str, Any] = {
    "fingerprint": None,
    "checked_at": 0.0,
    "result": None,
}
_CACHE_TTL_SECONDS = 30.0


class GeminiServiceError(Exception):
    """Raised when Gemini API is unconfigured, unreachable, or returns invalid output."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _is_placeholder(value: str) -> bool:
    cleaned = value.strip()
    return cleaned.lower() in _PLACEHOLDER_KEYS or len(cleaned) < 12


def _load_env() -> Path | None:
    """Load .env from HireGenius-AI/.env (or workspace root .env) without relying on CWD.

    If a .env file contains a non-placeholder GEMINI_API_KEY, load it with override=True so
    updating .env on disk takes effect without stale placeholder values sticking in os.environ.
    """
    chosen_path: Path | None = None
    for candidate in ENV_CANDIDATE_PATHS:
        if not candidate.is_file():
            continue
        if chosen_path is None:
            chosen_path = candidate
        values = dotenv_values(candidate)
        file_key = (values.get("GEMINI_API_KEY") or values.get("GOOGLE_API_KEY") or "").strip()
        if not _is_placeholder(file_key):
            load_dotenv(candidate, override=True)
            return candidate

    if chosen_path is not None:
        load_dotenv(chosen_path, override=False)
    return chosen_path


def get_gemini_api_key() -> str:
    """Return the configured Gemini API key or raise GeminiServiceError if missing."""
    _load_env()
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if _is_placeholder(key):
        raise GeminiServiceError(
            "Google Gemini API key is not configured. Please set a valid GEMINI_API_KEY in HireGenius-AI/.env.",
            status_code=503,
        )
    return key


def is_gemini_key_present() -> bool:
    """Return True if a non-placeholder GEMINI_API_KEY exists in environment or .env."""
    _load_env()
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    return not _is_placeholder(key)


def is_gemini_configured() -> bool:
    """Alias preserved for callers checking key presence; live connectivity uses verify_gemini_connection()."""
    return is_gemini_key_present()


def get_gemini_model() -> str:
    """Return the configured Gemini model name from environment."""
    _load_env()
    raw = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    return raw.removeprefix("models/")


def sanitize_error_text(text: str) -> str:
    """Redact anything resembling an API key or bearer token from error text."""
    redacted = re.sub(r"AIza[0-9A-Za-z_-]{16,}", "[REDACTED_KEY]", text)
    redacted = re.sub(r"AQ\.[0-9A-Za-z._-]{20,}", "[REDACTED_KEY]", redacted)
    redacted = re.sub(r"key=[0-9A-Za-z._-]+", "key=[REDACTED]", redacted, flags=re.IGNORECASE)
    redacted = re.sub(r"Bearer\s+[0-9A-Za-z._-]+", "Bearer [REDACTED]", redacted, flags=re.IGNORECASE)
    return redacted[:400]


def _translate_sdk_exception(exc: Exception) -> GeminiServiceError:
    """Map Google Gen AI SDK, HTTP, and network exceptions into clean GeminiServiceError instances."""
    safe_msg = sanitize_error_text(str(exc))
    lowered = safe_msg.lower()

    if isinstance(exc, genai_errors.ClientError):
        code = getattr(exc, "code", None)
        if code in (401, 403) or "api_key_invalid" in lowered or "api key not valid" in lowered or "permission_denied" in lowered:
            return GeminiServiceError(
                "Gemini API authentication failed. Please verify your GEMINI_API_KEY in HireGenius-AI/.env.",
                status_code=502,
            )
        if code == 429 or "quota" in lowered or "resource_exhausted" in lowered or "rate" in lowered:
            return GeminiServiceError(
                "Gemini API rate limit or quota exceeded. Please wait briefly and try again.",
                status_code=429,
            )
        if code == 404 or "not found" in lowered or "is not supported" in lowered:
            return GeminiServiceError(
                f"Configured Gemini model is unavailable or unsupported: {safe_msg}",
                status_code=502,
            )
        return GeminiServiceError(f"Gemini API client error: {safe_msg}", status_code=502)

    if isinstance(exc, genai_errors.ServerError):
        return GeminiServiceError(
            "Google Gemini service is temporarily unavailable. Please retry shortly.",
            status_code=503,
        )

    if any(tok in lowered for tok in ("getaddrinfo", "connecterror", "connection", "timeout", "timed out", "network", "dns", "ssl")):
        return GeminiServiceError(
            f"Network error while connecting to Google Gemini API: {safe_msg}",
            status_code=503,
        )

    if "api_key_invalid" in lowered or "api key not valid" in lowered or "401" in lowered or "403" in lowered:
        return GeminiServiceError(
            "Gemini API authentication failed. Please verify your GEMINI_API_KEY in HireGenius-AI/.env.",
            status_code=502,
        )
    if "429" in lowered or "quota" in lowered or "rate" in lowered:
        return GeminiServiceError(
            "Gemini API rate limit or quota exceeded. Please wait briefly and try again.",
            status_code=429,
        )
    return GeminiServiceError(f"Gemini API request failed: {safe_msg}", status_code=502)


def create_gemini_client() -> tuple[genai.Client, str]:
    """Create an initialized google-genai Client and return (client, configured_model)."""
    api_key = get_gemini_api_key()
    model_name = get_gemini_model()
    return genai.Client(api_key=api_key), model_name


_RESOLVED_MODEL_CACHE: dict[str, str] = {}


def resolve_supported_model(client: genai.Client, preferred_model: str, api_key_hint: str = "") -> str:
    """Verify preferred_model is actually usable (not deprecated/404), falling back to a supported model."""
    cache_key = hashlib.sha256(f"{api_key_hint}:{preferred_model}".encode("utf-8")).hexdigest()
    if cache_key in _RESOLVED_MODEL_CACHE:
        return _RESOLVED_MODEL_CACHE[cache_key]

    candidates_to_try = [preferred_model] + [m for m in SUPPORTED_GEMINI_MODELS if m != preferred_model]

    try:
        client.models.count_tokens(model=preferred_model, contents="ping")
        _RESOLVED_MODEL_CACHE[cache_key] = preferred_model
        return preferred_model
    except Exception as exc:
        # Only fall back if the error is specifically an unavailable/deprecated/unsupported model (404).
        # Never swallow auth, quota, or network errors!
        translated = _translate_sdk_exception(exc)
        if "unavailable or unsupported" not in translated.message.lower():
            raise translated from exc

    # Inspect available models from the Gemini API and pick the first actually usable model
    try:
        available_names: list[str] = []
        for m in client.models.list():
            name = (getattr(m, "name", "") or "").removeprefix("models/")
            actions = getattr(m, "supported_actions", None) or []
            if name and (not actions or "generateContent" in actions):
                available_names.append(name)

        ordered_candidates = [c for c in candidates_to_try if c in available_names] + [
            n for n in available_names if "gemini" in n.lower() and "image" not in n.lower()
        ]
        for candidate in ordered_candidates:
            try:
                client.models.count_tokens(model=candidate, contents="ping")
                _RESOLVED_MODEL_CACHE[cache_key] = candidate
                return candidate
            except Exception as exc:
                translated = _translate_sdk_exception(exc)
                if "unavailable or unsupported" not in translated.message.lower():
                    raise translated from exc
    except GeminiServiceError:
        raise
    except Exception as exc:
        raise _translate_sdk_exception(exc) from exc

    raise GeminiServiceError(
        f"No supported Gemini model found for '{preferred_model}'. Please verify GEMINI_MODEL in HireGenius-AI/.env.",
        status_code=502,
    )


def verify_gemini_connection(*, force_refresh: bool = False) -> dict[str, Any]:
    """Perform a live Gemini API connection & model check without exposing credentials.

    Returns status dict with keys:
      ai_key_present, ai_connected, ai_configured, ai_status_label, gemini_model, ai_error
    """
    env_path = _load_env()
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    preferred_model = get_gemini_model()

    if _is_placeholder(key):
        return {
            "ai_key_present": False,
            "ai_connected": False,
            "ai_configured": False,
            "ai_status_label": "API Key Not Configured",
            "gemini_model": preferred_model,
            "env_file_detected": env_path is not None,
            "ai_error": "GEMINI_API_KEY is missing or still set to a placeholder in HireGenius-AI/.env.",
        }

    fingerprint = hashlib.sha256(f"{key}:{preferred_model}".encode("utf-8")).hexdigest()
    now = time.monotonic()
    if (
        not force_refresh
        and _CONNECTION_CACHE["fingerprint"] == fingerprint
        and _CONNECTION_CACHE["result"] is not None
        and (now - _CONNECTION_CACHE["checked_at"]) < _CACHE_TTL_SECONDS
    ):
        return dict(_CONNECTION_CACHE["result"])

    try:
        client = genai.Client(api_key=key)
        resolved_model = resolve_supported_model(client, preferred_model, api_key_hint=key)
        # Ensure live API connectivity is freshly verified when health check runs
        client.models.count_tokens(model=resolved_model, contents="HireGenius AI health check")
        result = {
            "ai_key_present": True,
            "ai_connected": True,
            "ai_configured": True,
            "ai_status_label": "Gemini API Connected",
            "gemini_model": resolved_model,
            "env_file_detected": env_path is not None,
            "ai_error": None,
        }
    except GeminiServiceError as exc:
        label = "Gemini Connection Failed"
        low = exc.message.lower()
        if "authentication" in low or "invalid" in low:
            label = "API Key Invalid"
        elif "quota" in low or "rate" in low:
            label = "Gemini Quota Exceeded"
        elif "network" in low or "unavailable" in low:
            label = "Gemini Network Error"
        result = {
            "ai_key_present": True,
            "ai_connected": False,
            "ai_configured": False,
            "ai_status_label": label,
            "gemini_model": preferred_model,
            "env_file_detected": env_path is not None,
            "ai_error": exc.message,
        }
    except Exception as exc:
        translated = _translate_sdk_exception(exc)
        result = {
            "ai_key_present": True,
            "ai_connected": False,
            "ai_configured": False,
            "ai_status_label": "Gemini Connection Failed",
            "gemini_model": preferred_model,
            "env_file_detected": env_path is not None,
            "ai_error": translated.message,
        }

    _CONNECTION_CACHE["fingerprint"] = fingerprint
    _CONNECTION_CACHE["checked_at"] = now
    _CONNECTION_CACHE["result"] = dict(result)
    return result


def generate_structured_json(
    *,
    system_instruction: str,
    user_prompt: str,
    response_model: type[T],
    temperature: float = 0.15,
) -> tuple[T, str]:
    """Call Gemini API and return a strictly validated Pydantic model instance + resolved model name."""
    api_key = get_gemini_api_key()
    preferred_model = get_gemini_model()
    client = genai.Client(api_key=api_key)

    try:
        model_name = resolve_supported_model(client, preferred_model, api_key_hint=api_key)
        response = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=response_model,
                temperature=temperature,
            ),
        )
    except GeminiServiceError:
        raise
    except Exception as exc:
        raise _translate_sdk_exception(exc) from exc

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        raise GeminiServiceError(
            "Gemini API returned an empty response. No results were fabricated.",
            status_code=502,
        )

    # Strip accidental markdown fences if present
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)

    try:
        validated = response_model.model_validate_json(raw_text)
    except ValidationError as exc:
        raise GeminiServiceError(
            f"Gemini API returned a response that failed structured schema validation: {sanitize_error_text(str(exc))}",
            status_code=502,
        ) from exc

    return validated, model_name
