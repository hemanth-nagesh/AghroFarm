"""Gnani speech-to-text (prisma-v3.0) and text-to-speech (timbre) with Supabase Storage caching."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import struct
from typing import AsyncIterator, Optional

import httpx

from app.config import get_settings
from app.services.http_client import get_shared_http_client

logger = logging.getLogger(__name__)

BASE = "https://api.vachana.ai"
DEFAULT_STREAM_SAMPLE_RATE = 24000
_cache_bucket_missing = False
_bg_tasks: set[asyncio.Task] = set()


def _spawn_bg(coro) -> None:
    """Fire-and-forget while keeping a strong reference so the task can't be garbage-collected mid-upload."""
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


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
    client = get_shared_http_client()
    r = await client.post(
        f"{BASE}/stt/v3",
        headers=_headers(),
        files={"audio_file": ("q.wav", wav_bytes, "audio/wav")},
        data={"language_code": language_code, "model": settings.GNANI_STT_MODEL},
        timeout=max(60.0, settings.HTTP_TIMEOUT_SECONDS),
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
    sample_rate: Optional[int] = None,
    speed: float = 1.0,
) -> bytes:
    """Synthesize Telugu speech (numbers should already be written as words)."""
    settings = get_settings()
    eff_voice = (voice or settings.GNANI_TTS_VOICE or "").strip()
    if not eff_voice:
        raise RuntimeError("GNANI_TTS_VOICE is not configured.")

    eff_model = (model or settings.GNANI_TTS_MODEL or "timbre-v3.0").strip()
    eff_container = (container or settings.GNANI_TTS_CONTAINER or "mp3").lower()
    audio_config: dict[str, object] = {"container": eff_container}
    if eff_container != "mp3":
        audio_config["sample_rate"] = sample_rate or settings.GNANI_TTS_SAMPLE_RATE or 24000
    client = get_shared_http_client()
    r = await client.post(
        f"{BASE}/api/v1/tts/inference",
        headers={**_headers(), "Content-Type": "application/json"},
        json={
            "text": text,
            "voice": eff_voice,
            "model": eff_model,
            "language": language,
            "speed": speed,
            "audio_config": audio_config,
        },
        timeout=60.0,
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
    global _cache_bucket_missing
    settings = get_settings()
    if _cache_bucket_missing or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return None
    url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{settings.TTS_CACHE_BUCKET}/{filename}"
    headers = {
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
    }
    try:
        client = get_shared_http_client()
        r = await client.get(url, headers=headers, timeout=10.0)
        if r.status_code == 200:
            return r.content
        if r.status_code in (400, 404) and "NoSuchBucket" in r.text:
            _cache_bucket_missing = True
            logger.info("Supabase bucket %r not found; disabling TTS cache for this process.", settings.TTS_CACHE_BUCKET)
    except Exception as exc:
        logger.debug("TTS cache read skipped: %s", exc)
    return None


async def put_cached_audio_bytes(filename: str, audio: bytes, *, content_type: Optional[str] = None) -> None:
    """Upload synthesized audio into private Supabase Storage bucket `tts-cache`."""
    global _cache_bucket_missing
    settings = get_settings()
    if _cache_bucket_missing or not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        return
    url = f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{settings.TTS_CACHE_BUCKET}/{filename}"
    headers = {
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
        "Content-Type": content_type or tts_content_type(),
        "x-upsert": "true",
    }
    try:
        client = get_shared_http_client()
        r = await client.post(url, headers=headers, content=audio, timeout=10.0)
        if r.status_code not in (200, 201):
            if r.status_code in (400, 404) and "NoSuchBucket" in r.text:
                _cache_bucket_missing = True
                logger.info("Supabase bucket %r not found; disabling TTS cache for this process.", settings.TTS_CACHE_BUCKET)
            else:
                logger.warning("TTS cache upload returned %s: %s", r.status_code, r.text[:200])
    except Exception as exc:
        logger.debug("TTS cache write skipped: %s", exc)


def parse_wav_header(data: bytes) -> tuple[int, int, int, int]:
    """Parse a RIFF/WAVE header and return (data_offset, sample_rate, channels, bits_per_sample).

    Falls back to (0, DEFAULT_STREAM_SAMPLE_RATE, 1, 16) when data is not a WAV header.
    """
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return 0, DEFAULT_STREAM_SAMPLE_RATE, 1, 16

    sample_rate = DEFAULT_STREAM_SAMPLE_RATE
    channels = 1
    bits_per_sample = 16
    pos = 12
    total = len(data)
    while pos + 8 <= total:
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        if chunk_id == b"fmt " and pos + 24 <= total:
            channels = struct.unpack_from("<H", data, pos + 10)[0] or 1
            sample_rate = struct.unpack_from("<I", data, pos + 12)[0] or DEFAULT_STREAM_SAMPLE_RATE
            bits_per_sample = struct.unpack_from("<H", data, pos + 22)[0] or 16
        elif chunk_id == b"data":
            return pos + 8, sample_rate, channels, bits_per_sample
        if chunk_size == 0xFFFFFFFF:
            break
        pos += 8 + chunk_size + (chunk_size & 1)
    # Standard 44-byte header fallback if data chunk wasn't reached
    return min(44, total), sample_rate, channels, bits_per_sample


def wrap_pcm_as_wav(
    pcm_bytes: bytes,
    *,
    sample_rate: int = DEFAULT_STREAM_SAMPLE_RATE,
    channels: int = 1,
    bits_per_sample: int = 16,
) -> bytes:
    """Wrap raw linear PCM bytes in a valid RIFF/WAVE header with accurate chunk sizes."""
    byte_rate = sample_rate * channels * (bits_per_sample // 8)
    block_align = channels * (bits_per_sample // 8)
    data_size = len(pcm_bytes)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM format
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size,
    )
    return header + pcm_bytes


def _stream_cache_filename(text: str, sample_rate: int) -> str:
    settings = get_settings()
    digest = hashlib.sha256(
        f"stream:{settings.GNANI_TTS_MODEL}:{settings.GNANI_TTS_VOICE}:{sample_rate}:{text}".encode("utf-8")
    ).hexdigest()
    return f"{digest}.wav"


async def tts_stream_pcm(
    text: str,
    *,
    language: str = "te-IN",
    model: Optional[str] = None,
    voice: Optional[str] = None,
    sample_rate: int = DEFAULT_STREAM_SAMPLE_RATE,
    first_chunk_bytes: int = 4800,
    min_chunk_bytes: int = 9600,
    max_429_retries: int = 3,
) -> AsyncIterator[tuple[bytes, int, int]]:
    """Stream raw 16-bit LE PCM chunks from Gnani /api/v1/tts/sse as (pcm_bytes, sample_rate, channels).

    Retries HTTP 429 (Gnani's 1-active-request limit) with short backoff before falling back to batch TTS.
    """
    settings = get_settings()
    eff_voice = (voice or settings.GNANI_TTS_VOICE or "").strip()
    if not eff_voice:
        raise RuntimeError("GNANI_TTS_VOICE is not configured.")
    eff_model = (model or settings.GNANI_TTS_MODEL or "timbre-v3.0").strip()

    # 1. Check Supabase cache first (instant replay for repeated sentences)
    cache_key = _stream_cache_filename(text, sample_rate)
    cached = await get_cached_audio_bytes(cache_key)
    if cached:
        offset, sr, ch, _bps = parse_wav_header(cached)
        pcm = cached[offset:]
        if len(pcm) & 1:
            pcm = pcm[:-1]
        if pcm:
            yield pcm, sr, ch
            return

    # 2. Stream live from Gnani SSE endpoint (with backoff retries on HTTP 429)
    payload_body = {
        "text": text,
        "voice": eff_voice,
        "model": eff_model,
        "language": language,
        "audio_config": {
            "sample_rate": sample_rate,
            "container": "wav",
        },
    }
    timeout = httpx.Timeout(60.0, read=30.0)
    backoff_delays = (0.8, 1.6, 2.5)
    emitted_any = False

    for attempt in range(max_429_retries + 1):
        header_parsed = False
        eff_sr = sample_rate
        eff_ch = 1
        pending = bytearray()
        all_pcm = bytearray()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"{BASE}/api/v1/tts/sse",
                    headers={**_headers(), "Content-Type": "application/json"},
                    json=payload_body,
                ) as r:
                    if r.status_code == 429 and not emitted_any and attempt < max_429_retries:
                        await r.aread()
                        delay = backoff_delays[min(attempt, len(backoff_delays) - 1)]
                        logger.warning(
                            "Gnani TTS SSE returned 429 (attempt %d/%d); retrying in %.1fs.",
                            attempt + 1,
                            max_429_retries,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    if r.status_code >= 400:
                        err_body = (await r.aread()).decode("utf-8", "ignore")[:300]
                        raise RuntimeError(f"Gnani TTS SSE HTTP {r.status_code}: {err_body}")

                    async for line in r.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if not data_str or data_str == "[DONE]":
                            break
                        event = json.loads(data_str)
                        audio_b64 = event.get("audio")
                        if audio_b64:
                            raw = base64.b64decode(audio_b64)
                            if not header_parsed:
                                offset, eff_sr, eff_ch, _bps = parse_wav_header(raw)
                                header_parsed = True
                                raw = raw[offset:]
                            if raw:
                                pending.extend(raw)
                                all_pcm.extend(raw)
                                threshold = min_chunk_bytes if emitted_any else first_chunk_bytes
                                if len(pending) >= threshold:
                                    send_len = len(pending) - (len(pending) & 1)
                                    if send_len > 0:
                                        chunk = bytes(pending[:send_len])
                                        del pending[:send_len]
                                        emitted_any = True
                                        yield chunk, eff_sr, eff_ch
                        if event.get("is_final"):
                            break

            if pending:
                send_len = len(pending) - (len(pending) & 1)
                if send_len > 0:
                    emitted_any = True
                    yield bytes(pending[:send_len]), eff_sr, eff_ch

            if all_pcm:
                if len(all_pcm) & 1:
                    del all_pcm[-1]
                if not _cache_bucket_missing:
                    wav_full = wrap_pcm_as_wav(bytes(all_pcm), sample_rate=eff_sr, channels=eff_ch)
                    _spawn_bg(put_cached_audio_bytes(cache_key, wav_full))
            return
        except Exception as exc:
            if emitted_any:
                raise
            logger.warning("Gnani TTS SSE failed before first chunk (%s); falling back to batch TTS.", exc)
            break

    # 3. Fallback to non-streaming /api/v1/tts/inference (with single 429 retry)
    for attempt in range(2):
        try:
            wav_bytes = await tts(text, language=language, model=eff_model, voice=eff_voice, container="wav")
            break
        except Exception as exc:
            if attempt == 0 and "429" in str(exc):
                logger.warning("Gnani batch TTS fallback hit 429; retrying in 1.2s.")
                await asyncio.sleep(1.2)
                continue
            raise
    offset, sr, ch, _bps = parse_wav_header(wav_bytes)
    pcm = wav_bytes[offset:]
    if len(pcm) & 1:
        pcm = pcm[:-1]
    if pcm:
        if not _cache_bucket_missing:
            _spawn_bg(put_cached_audio_bytes(cache_key, wrap_pcm_as_wav(pcm, sample_rate=sr, channels=ch)))
        yield pcm, sr, ch


async def tts_stream_mp3(
    text: str,
    *,
    language: str = "te-IN",
    model: Optional[str] = None,
    voice: Optional[str] = None,
    speed: float = 1.0,
    first_chunk_bytes: int = 1200,
    min_chunk_bytes: int = 3200,
    max_429_retries: int = 3,
    use_cache: bool = True,
) -> AsyncIterator[bytes]:
    """Stream raw MP3 chunks from Gnani /api/v1/tts/sse (~780ms TTFC, ~1.8s total).

    Preserves all inline audio tags in a single TTS call with no sentence splitting.
    Retries HTTP 429 before first chunk, and falls back to batch MP3 inference on error.
    """
    settings = get_settings()
    eff_voice = (voice or settings.GNANI_TTS_VOICE or "").strip()
    if not eff_voice:
        raise RuntimeError("GNANI_TTS_VOICE is not configured.")
    eff_model = (model or settings.GNANI_TTS_MODEL or "timbre-v3.0").strip()

    # 1. Check Supabase cache first (instant replay for repeated tagged phrases)
    cache_key = hashlib.sha256(
        f"mp3:{eff_model}:{eff_voice}:{speed}:{text}".encode("utf-8")
    ).hexdigest() + ".mp3"
    # Dynamic LLM replies almost never repeat, so callers disable the cache for them to skip the
    # ~150-400ms Supabase round-trip (and avoid filling free-tier storage with one-off audio).
    cached = await get_cached_audio_bytes(cache_key) if use_cache else None
    if cached:
        yield cached
        return

    payload_body = {
        "text": text,
        "voice": eff_voice,
        "model": eff_model,
        "language": language,
        "speed": speed,
        "audio_config": {"container": "mp3"},
    }
    backoff_delays = (0.8, 1.6, 2.5)
    emitted_any = False

    for attempt in range(max_429_retries + 1):
        pending = bytearray()
        all_mp3 = bytearray()
        try:
            client = get_shared_http_client()
            async with client.stream(
                "POST",
                f"{BASE}/api/v1/tts/sse",
                headers={**_headers(), "Content-Type": "application/json"},
                json=payload_body,
                timeout=httpx.Timeout(60.0, read=30.0),
            ) as r:
                if r.status_code == 429 and not emitted_any and attempt < max_429_retries:
                    await r.aread()
                    delay = backoff_delays[min(attempt, len(backoff_delays) - 1)]
                    logger.warning(
                        "Gnani MP3 SSE returned 429 (attempt %d/%d); retrying in %.1fs.",
                        attempt + 1,
                        max_429_retries,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                if r.status_code >= 400:
                    err_body = (await r.aread()).decode("utf-8", "ignore")[:300]
                    raise RuntimeError(f"Gnani TTS SSE HTTP {r.status_code}: {err_body}")

                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        break
                    event = json.loads(data_str)
                    audio_b64 = event.get("audio")
                    if audio_b64:
                        raw = base64.b64decode(audio_b64)
                        if raw:
                            pending.extend(raw)
                            all_mp3.extend(raw)
                            threshold = min_chunk_bytes if emitted_any else first_chunk_bytes
                            if len(pending) >= threshold:
                                chunk = bytes(pending)
                                pending.clear()
                                emitted_any = True
                                yield chunk
                    if event.get("is_final"):
                        break

            if pending:
                emitted_any = True
                yield bytes(pending)

            if all_mp3 and use_cache and not _cache_bucket_missing:
                _spawn_bg(put_cached_audio_bytes(cache_key, bytes(all_mp3), content_type="audio/mpeg"))
            return
        except Exception as exc:
            if emitted_any:
                raise
            logger.warning("Gnani MP3 SSE failed before first chunk (%s); falling back to batch MP3.", exc)
            break

    # 3. Fallback to non-streaming MP3 inference (single 429 retry)
    for attempt in range(2):
        try:
            mp3_bytes = await tts(text, language=language, model=eff_model, voice=eff_voice, container="mp3", speed=speed)
            break
        except Exception as exc:
            if attempt == 0 and "429" in str(exc):
                logger.warning("Gnani batch MP3 fallback hit 429; retrying in 1.2s.")
                await asyncio.sleep(1.2)
                continue
            raise
    if mp3_bytes:
        if use_cache and not _cache_bucket_missing:
            _spawn_bg(put_cached_audio_bytes(cache_key, mp3_bytes, content_type="audio/mpeg"))
        yield mp3_bytes


async def tts_with_cache(text: str, *, language: str = "te-IN") -> tuple[bytes, str, bool]:
    """Return (audio_bytes, content_type, cache_hit) using Supabase Storage cache when available."""
    filename = _cache_filename(text)
    cached = await get_cached_audio_bytes(filename)
    if cached:
        return cached, tts_content_type(), True
    audio = await tts(text, language=language)
    if not _cache_bucket_missing:
        _spawn_bg(put_cached_audio_bytes(filename, audio))
    return audio, tts_content_type(), False
