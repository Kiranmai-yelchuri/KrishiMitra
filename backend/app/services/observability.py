import logging
import os
import time
from contextlib import contextmanager
from typing import Any, Iterator

from app.config import settings

logger = logging.getLogger("uvicorn.error")

_SENSITIVE_KEYS = {
    "authorization",
    "token",
    "access_token",
    "password",
    "password_hash",
    "image_bytes",
    "audio_bytes",
    "file",
    "secret",
    "api_key",
    "groq_api_key",
}

_client_initialized = False
_langfuse_client: Any = None


def _sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    return {
        k: v
        for k, v in metadata.items()
        if k.lower() not in _SENSITIVE_KEYS
    }


def _get_langfuse_client() -> Any:
    """Lazily initialize Langfuse only when both public and secret keys are configured."""
    global _client_initialized, _langfuse_client
    if _client_initialized:
        return _langfuse_client

    _client_initialized = True
    public_key = (settings.LANGFUSE_PUBLIC_KEY or os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip()
    secret_key = (settings.LANGFUSE_SECRET_KEY or os.getenv("LANGFUSE_SECRET_KEY") or "").strip()
    host = (
        settings.LANGFUSE_HOST
        or os.getenv("LANGFUSE_HOST")
        or "https://cloud.langfuse.com"
    ).strip()

    if not public_key or not secret_key:
        _langfuse_client = None
        return None

    try:
        from langfuse import Langfuse  # type: ignore[import-not-found]

        _langfuse_client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
        )
        logger.info("Langfuse tracing enabled (host=%s).", host)
    except Exception as exc:
        logger.warning("Langfuse disabled due to initialization error: %s", exc)
        _langfuse_client = None
    return _langfuse_client


def reset_observability_client() -> None:
    """Reset cached Langfuse client state (useful for unit tests)."""
    global _client_initialized, _langfuse_client
    _client_initialized = False
    _langfuse_client = None


@contextmanager
def trace_endpoint(
    endpoint: str,
    *,
    language: str = "en",
    metadata: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Trace an AI endpoint with Langfuse when configured; safe no-op otherwise.

    Records endpoint name, language, latency_ms, status, and optional non-sensitive metadata.
    Never logs raw image bytes or sensitive auth tokens.
    """
    start = time.perf_counter()
    safe_meta = _sanitize_metadata(metadata)
    ctx: dict[str, Any] = {
        "endpoint": endpoint,
        "language": language,
        "status": "ok",
        "error": None,
        "latency_ms": 0.0,
        "metadata": safe_meta,
    }

    client = _get_langfuse_client()
    if client is None:
        try:
            yield ctx
        except Exception as exc:
            ctx["status"] = "error"
            ctx["error"] = type(exc).__name__
            raise
        finally:
            ctx["latency_ms"] = round((time.perf_counter() - start) * 1000.0, 2)
        return

    observation_cm: Any = None
    observation: Any = None
    try:
        if hasattr(client, "start_as_current_observation"):
            observation_cm = client.start_as_current_observation(
                name=endpoint,
                as_type="span",
                metadata={"endpoint": endpoint, "language": language, **safe_meta},
            )
            observation = observation_cm.__enter__()
        elif hasattr(client, "trace"):
            observation = client.trace(
                name=endpoint,
                metadata={"endpoint": endpoint, "language": language, **safe_meta},
            )
    except Exception as exc:
        logger.warning("Langfuse trace start failed for '%s': %s", endpoint, exc)
        observation_cm = None
        observation = None

    caught_exc: BaseException | None = None
    try:
        yield ctx
    except Exception as exc:
        caught_exc = exc
        ctx["status"] = "error"
        ctx["error"] = type(exc).__name__
        raise
    finally:
        ctx["latency_ms"] = round((time.perf_counter() - start) * 1000.0, 2)
        final_meta = {
            "endpoint": endpoint,
            "language": language,
            "status": ctx["status"],
            "latency_ms": ctx["latency_ms"],
            **_sanitize_metadata(ctx.get("metadata")),
        }
        if ctx["error"]:
            final_meta["error"] = ctx["error"]

        if observation is not None:
            try:
                if hasattr(observation, "update"):
                    observation.update(
                        metadata=final_meta,
                        level="ERROR" if caught_exc is not None else "DEFAULT",
                        status_message=ctx["error"] if caught_exc is not None else "ok",
                    )
            except Exception as exc:
                logger.warning("Langfuse trace update failed for '%s': %s", endpoint, exc)
        if observation_cm is not None:
            try:
                observation_cm.__exit__(
                    type(caught_exc) if caught_exc else None,
                    caught_exc,
                    caught_exc.__traceback__ if caught_exc else None,
                )
            except Exception as exc:
                logger.warning("Langfuse trace close failed for '%s': %s", endpoint, exc)
