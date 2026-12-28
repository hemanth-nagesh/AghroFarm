"""Single Gemini wrapper with timeout, single 429 retry, structured JSON, vision, and embeddings."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from google import genai
from google.genai import types

from app.config import get_settings

logger = logging.getLogger(__name__)

_client: Optional[genai.Client] = None


def _get_client() -> genai.Client:
    global _client
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    if _client is None:
        _client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _client


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return code == 429 or "429" in msg or "resource_exhausted" in msg or "rate limit" in msg


async def llm(
    contents: Any,
    schema: Any = None,
    *,
    system_instruction: Optional[str] = None,
    timeout: Optional[float] = None,
) -> str:
    """Call the configured Gemini model with a timeout and one retry on HTTP 429."""
    settings = get_settings()
    if not settings.GEMINI_MODEL:
        raise RuntimeError("GEMINI_MODEL is not configured.")

    cfg: dict[str, Any] = {}
    if schema is not None:
        cfg["response_mime_type"] = "application/json"
        cfg["response_schema"] = schema
    if system_instruction:
        cfg["system_instruction"] = system_instruction

    client = _get_client()
    eff_timeout = timeout or settings.LLM_TIMEOUT_SECONDS

    last_err: Optional[Exception] = None
    for attempt in range(2):
        try:
            coro = client.aio.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=contents,
                config=cfg if cfg else None,
            )
            res = await asyncio.wait_for(coro, timeout=eff_timeout)
            return res.text or ""
        except Exception as exc:
            last_err = exc
            if attempt == 0 and _is_rate_limit_error(exc):
                logger.warning("Gemini 429 rate limit hit; retrying once after brief backoff.")
                await asyncio.sleep(1.5)
                continue
            raise
    assert last_err is not None
    raise last_err


def image_part(image_bytes: bytes, mime_type: str = "image/jpeg") -> types.Part:
    """Build an inline image Part for multimodal Gemini calls."""
    return types.Part.from_bytes(data=image_bytes, mime_type=mime_type)


async def embed_text(text: str, *, output_dimensionality: int = 768) -> list[float]:
    """Generate a 768-dimension embedding vector with GEMINI_EMBED_MODEL."""
    settings = get_settings()
    if not settings.GEMINI_EMBED_MODEL:
        raise RuntimeError("GEMINI_EMBED_MODEL is not configured.")

    client = _get_client()
    cfg = types.EmbedContentConfig(output_dimensionality=output_dimensionality)
    res = await asyncio.wait_for(
        client.aio.models.embed_content(
            model=settings.GEMINI_EMBED_MODEL,
            contents=text,
            config=cfg,
        ),
        timeout=settings.LLM_TIMEOUT_SECONDS,
    )
    if res.embeddings and len(res.embeddings) > 0:
        return list(res.embeddings[0].values)
    raise RuntimeError("Empty embedding response from Gemini.")
