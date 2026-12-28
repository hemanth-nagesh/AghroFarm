"""Gnani speech-to-text (prisma-v3.0) and text-to-speech (timbre) with Supabase Storage caching."""

from __future__ import annotations

import hashlib
import logging
from typing import Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

BASE = "https://api.vachana.ai"


def _headers() -> dict[str, str]:
    settings = get_settings()
    if not settings.GNANI_API_KEY:
        raise RuntimeError("GNANI_API_KEY is not configured.")
    return {"X-API-Key-ID": settings.GNANI_API_KEY}


def tts_content_type(container: Optional[str] = None) -> str:
    c = (container or get_settings().GNANI_TTS_CONTAINER or "wav").lower()
    if c == "mp3":
        return "audio/mpeg"
    if c == "ogg":
        return "audio/ogg"
    return "audio/wav"


async def stt(wav_bytes: bytes, *, language_code: str = "te-IN") -> str:
    """Transcribe WAV audio (up to 30s) using Gnani prisma-v3.0."""
    settings = get_settings()
    async with httpx.AsyncClient(timeout=max(60.0, settings.HTTP_TIMEOUT_SECONDS)) as client:
        r = await client.post(
            f"{BASE}/stt/v3",
            headers=_headers(),
            files={"audio_file": ("q.wav", wav_bytes, "audio/wav")},
            data={"language_code": language_code, "model": settings.GNANI_STT_MODEL},
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Gnani STT HTTP {r.status_code}: {r.text[:300]}")
        payload = r.json()
        return (payload.get("transcript") or "").strip()


async def tts(
    text: str,
    *,
    language: str = "te-IN",
    model: Optional[str] = None,
    voice: Optional[str] = None,
    container: Optional[str] = None,
) -> bytes:
    """Synthesize Telugu speech (numbers should already be written as words)."""
    settings = get_settings()
    eff_voice = (voice or settings.GNANI_TTS_VOICE or "").strip()
    if not eff_voice:
        raise RuntimeError("GNANI_TTS_VOICE is not configured.")

    eff_model = (model or settings.GNANI_TTS_MODEL or "timbre-v3.0").strip()
    eff_container = (container or settings.GNANI_TTS_CONTAINER or "wav").lower()
    audio_config = {
        "sample_rate": 48000,
        "container": eff_container,
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(
            f"{BASE}/api/v1/tts/inference",
            headers={**_headers(), "Content-Type": "application/json"},
            json={
                "text": text,
                "voice": eff_voice,
                "model": eff_model,
                "language": language,
                "audio_config": audio_config,
            },
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Gnani TTS HTTP {r.status_code}: {r.text[:300]}")
        return r.content


def _cache_filename(text: str) -> str:
    settings = get_settings()
    digest = hashlib.sha256(
        f"{settings.GNANI_TTS_MODEL}:{settings.GNANI_TTS_VOICE}:{settings.GNANI_TTS_CONTAINER}:{text}".encode(
            "utf-8"
        )
    ).hexdigest()
    ext = (settings.GNANI_TTS_CONTAINER or "wav").lower()
    return f"{digest}.{ext}"


async def get_cached_audio_bytes(filename: str) -> Optional[bytes]:
    """Read cached audio from private Supabase Storage bucket `tts-cache`."""
    settings = get_settings()
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None
    url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{settings.TTS_CACHE_BUCKET}/{filename}"
    headers = {
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url, headers=headers)
            if r.status_code == 200:
                return r.content
    except Exception as exc:
        logger.debug("TTS cache read skipped: %s", exc)
    return None


async def put_cached_audio_bytes(filename: str, audio: bytes) -> None:
    """Upload synthesized audio into private Supabase Storage bucket `tts-cache`."""
    settings = get_settings()
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return
    url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{settings.TTS_CACHE_BUCKET}/{filename}"
    headers = {
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
        "Content-Type": tts_content_type(),
        "x-upsert": "true",
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(url, headers=headers, content=audio)
            if r.status_code not in (200, 201):
                logger.warning("TTS cache upload returned %s: %s", r.status_code, r.text[:200])
    except Exception as exc:
        logger.debug("TTS cache write skipped: %s", exc)


async def tts_with_cache(text: str, *, language: str = "te-IN") -> tuple[bytes, str, bool]:
    """Return (audio_bytes, content_type, cache_hit) using Supabase Storage cache when available."""
    filename = _cache_filename(text)
    cached = await get_cached_audio_bytes(filename)
    if cached:
        return cached, tts_content_type(), True
    audio = await tts(text, language=language)
    await put_cached_audio_bytes(filename, audio)
    return audio, tts_content_type(), False
