"""FastAPI entrypoint: registers /api/* routes first, then mounts built React static files."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import get_settings
from app.db.pool import check_db_health, close_pool, init_pool
from app.db.queries import (
    create_request,
    get_farm_profile,
    get_recent_conversation,
    get_trace,
    insert_doc_chunk,
    insert_trace_logs,
    upsert_farm_profile,
)
from app.graph import kisan_graph
from app.services.gemini import embed_text
from app.services.gnani import stt, tts_stream_mp3, tts_with_cache
from app.services.http_client import close_shared_http_client
from app.services.openweather import reverse_geocode
from app.services.streaming import format_sse, stream_kisan_response

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# Simple per-IP sliding-window rate limiter to protect API keys on the public Render URL
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(client_ip: str) -> None:
    settings = get_settings()
    now = time.monotonic()
    window = settings.RATE_LIMIT_WINDOW_SECONDS
    bucket = _rate_buckets[client_ip]
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= settings.RATE_LIMIT_REQUESTS:
        raise HTTPException(
            status_code=429,
            detail="చాలా ఎక్కువ ప్రశ్నలు పంపారు. దయచేసి కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి.",
        )
    bucket.append(now)


def _validate_uuid(value: str, label: str = "id") -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {label} (expected UUID).") from exc


class FarmProfileUpdate(BaseModel):
    village: Optional[str] = Field(default=None, max_length=120)
    district: Optional[str] = Field(default=None, max_length=120)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lon: Optional[float] = Field(default=None, ge=-180, le=180)
    crop: Optional[str] = Field(default=None, max_length=80)
    sowing_date: Optional[str] = Field(default=None, max_length=20)
    acres: Optional[float] = Field(default=None, gt=0, le=10000)
    soil: Optional[str] = Field(default=None, max_length=80)
    water: Optional[str] = Field(default=None, max_length=80)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await init_pool()
    except Exception as exc:
        logger.error("Failed to initialize database pool on startup: %s", exc)
    yield
    await close_shared_http_client()
    await close_pool()


_bg_tasks: set[asyncio.Task[Any]] = set()


async def _maybe_ingest_web_kb(
    transcript: str,
    answer: str,
    web_result: Optional[dict[str, Any]],
    safety_passed: bool,
) -> None:
    """Ingest durable, safety-passed, trusted-domain web answers into doc_chunks (verified=False)."""
    if not safety_passed or not web_result or not web_result.get("ok"):
        return
    if not web_result.get("cacheable_to_kb"):
        return
    clean_answer = (answer or "").strip()
    if len(clean_answer) < 40:
        return
    trusted_sources = [s for s in (web_result.get("sources") or []) if s.get("trusted") and str(s.get("url") or "").startswith("http")]
    if not trusted_sources:
        return
    settings = get_settings()
    if not settings.GEMINI_API_KEY or not settings.GEMINI_EMBED_MODEL:
        return
    top_src = trusted_sources[0]
    topic = web_result.get("topic") or "general"
    title = f"[web:{topic}] {(top_src.get('title') or transcript[:80]).strip()}"
    embed_input = f"{transcript.strip()}\n{clean_answer[:400]}"
    try:
        vec = await embed_text(embed_input)
        await insert_doc_chunk(
            title=title,
            source_url=str(top_src["url"]).strip(),
            content=clean_answer,
            embedding=vec,
            verified=False,  # Requires Deep-Research review before crop/fertilizer agents cite it
        )
    except Exception as exc:
        logger.warning("Failed to ingest web answer into doc_chunks: %s", exc)


def _spawn_bg_persist(
    sid: Optional[str],
    transcript: str,
    answer: str,
    agents_run: list[str],
    request_id: str,
    all_traces: list[dict[str, Any]],
    *,
    web_result: Optional[dict[str, Any]] = None,
    safety_passed: bool = True,
) -> None:
    """Persist request, trace logs, and eligible web KB chunks off the critical response path."""

    async def _job() -> None:
        try:
            await create_request(sid, transcript, answer, agents_run, request_id=request_id)
            await insert_trace_logs(request_id, all_traces)
        except Exception as exc:
            logger.warning("Failed to persist request/trace_log: %s", exc)
        await _maybe_ingest_web_kb(transcript, answer, web_result, safety_passed)

    task = asyncio.create_task(_job())
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


app = FastAPI(title="Kisan Voice API", version="0.1.0", lifespan=lifespan)
api = APIRouter()


@api.api_route("/health", methods=["GET", "HEAD"])
async def health() -> dict[str, Any]:
    settings = get_settings()
    db_ok, db_error = await check_db_health()
    return {
        "status": "ok" if db_ok else "degraded",
        "database_connected": db_ok,
        "database_error": db_error,
        "missing_env_keys": settings.missing_keys(),
    }


@api.get("/profile/{session_id}")
async def read_profile(session_id: str) -> dict[str, Any]:
    sid = _validate_uuid(session_id, "session_id")
    profile = await get_farm_profile(sid)
    return profile or {"session_id": sid}


@api.put("/profile/{session_id}")
async def write_profile(session_id: str, payload: FarmProfileUpdate) -> dict[str, Any]:
    sid = _validate_uuid(session_id, "session_id")
    data = payload.model_dump(exclude_unset=True)
    return await upsert_farm_profile(sid, data)


@api.get("/trace/{request_id}")
async def read_trace(request_id: str) -> dict[str, Any]:
    rid = _validate_uuid(request_id, "request_id")
    return await get_trace(rid)


@api.get("/reverse-geocode")
async def api_reverse_geocode(lat: float, lon: float) -> dict[str, Any]:
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise HTTPException(status_code=400, detail="Invalid latitude or longitude.")
    result = await reverse_geocode(lat, lon)
    if not result:
        return {"ok": False, "lat": lat, "lon": lon, "village": "", "district": "", "state": ""}
    return {"ok": True, **result}


@api.post("/ask")
async def ask(
    request: Request,
    session_id: Optional[str] = Form(default=None),
    text: Optional[str] = Form(default=None),
    village: Optional[str] = Form(default=None),
    district: Optional[str] = Form(default=None),
    lat: Optional[float] = Form(default=None),
    lon: Optional[float] = Form(default=None),
    audio: Optional[UploadFile] = File(default=None),
    photo: Optional[UploadFile] = File(default=None),
) -> dict[str, Any]:
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    request_id = str(uuid.uuid4())
    sid: Optional[str] = None
    if session_id:
        sid = _validate_uuid(session_id, "session_id")

    traces: list[dict[str, Any]] = []
    transcript = (text or "").strip()
    if len(transcript) > settings.MAX_TEXT_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"ప్రశ్న చాలా పెద్దదిగా ఉంది (గరిష్ఠం {settings.MAX_TEXT_CHARS} అక్షరాలు).",
        )

    # 1. Audio STT via Gnani if WAV uploaded
    if audio is not None:
        wav_bytes = await audio.read()
        if len(wav_bytes) > settings.MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="ఆడియో ఫైల్ పరిమాణం చాలా పెద్దదిగా ఉంది (30 సెకన్ల లోపు పంపండి).")
        if wav_bytes:
            t0 = time.perf_counter()
            stt_err: Optional[str] = None
            try:
                transcript = await stt(wav_bytes, language_code="te-IN")
            except Exception as exc:
                stt_err = str(exc)
                logger.warning("STT failed: %s", exc)
                traces.append(
                    {
                        "step": "stt",
                        "model": settings.GNANI_STT_MODEL,
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                        "error": stt_err,
                    }
                )
                return {
                    "request_id": request_id,
                    "session_id": sid,
                    "transcript": "",
                    "answer": "మీ గొంతును అర్థం చేసుకోలేకపోయాను. దయచేసి నిశ్శబ్దంగా ఉన్న చోట నుండి మళ్లీ మాట్లాడండి లేదా టైప్ చేసి పంపండి.",
                    "speech_te": "",
                    "audio_base64": None,
                    "audio_content_type": None,
                    "agents": [],
                    "safety_passed": True,
                    "traces": traces,
                    "error": "stt_failed",
                }
            traces.append(
                {
                    "step": "stt",
                    "model": settings.GNANI_STT_MODEL,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": None,
                }
            )

    # 2. Optional photo
    photo_bytes: Optional[bytes] = None
    photo_mime: Optional[str] = None
    if photo is not None:
        photo_bytes = await photo.read()
        if len(photo_bytes) > settings.MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="ఫోటో పరిమాణం చాలా పెద్దదిగా ఉంది (2MB లోపు పంపండి).")
        photo_mime = photo.content_type or "image/jpeg"
        if not photo_bytes:
            photo_bytes = None

    if not transcript and not photo_bytes:
        raise HTTPException(status_code=400, detail="దయచేసి ప్రశ్న మాట్లాడండి, టైప్ చేయండి, లేదా పంట ఫోటో పంపండి.")

    # 3. Load saved farm profile & last 3 conversation pairs (human + AI)
    profile: dict[str, Any] = {}
    history: list[dict[str, str]] = []
    if sid:
        try:
            profile = await get_farm_profile(sid) or {}
        except Exception as exc:
            logger.warning("Failed to load profile for %s: %s", sid, exc)
        try:
            history = await get_recent_conversation(sid, limit=3)
        except Exception as exc:
            logger.warning("Failed to load recent history for %s: %s", sid, exc)
    if village:
        profile["village"] = village.strip()
    if district:
        profile["district"] = district.strip()
    if lat is not None:
        profile["lat"] = lat
    if lon is not None:
        profile["lon"] = lon

    # 4. Run LangGraph workflow
    # Keep saved profile separate from extracted_* so router_node can override GPS
    # whenever the user explicitly mentions a different village/address in their question.
    initial_state: dict[str, Any] = {
        "request_id": request_id,
        "session_id": sid,
        "transcript": transcript,
        "photo_bytes": photo_bytes,
        "photo_mime": photo_mime,
        "profile": profile,
        "history": history,
        "agents_run": [],
        "traces": traces,
        "errors": [],
    }
    final_state = await kisan_graph.ainvoke(initial_state)

    display_te = final_state.get("display_te") or ""
    speech_te = final_state.get("speech_te") or display_te
    agents_run = final_state.get("agents_run") or []
    all_traces = list(final_state.get("traces") or [])
    safety_passed = bool(final_state.get("safety_passed", True))
    sources = list(final_state.get("sources") or [])
    web_result = final_state.get("web_result")

    # 5. Synthesize speech via Gnani TTS (never drop text answer if TTS fails)
    audio_b64: Optional[str] = None
    audio_ctype: Optional[str] = None
    if speech_te and settings.GNANI_API_KEY and settings.GNANI_TTS_VOICE:
        t0 = time.perf_counter()
        tts_err: Optional[str] = None
        try:
            audio_bytes, audio_ctype, cache_hit = await tts_with_cache(speech_te, language="te-IN")
            audio_b64 = base64.b64encode(audio_bytes).decode("ascii")
            all_traces.append(
                {
                    "step": "tts_cache" if cache_hit else "tts",
                    "model": settings.GNANI_TTS_MODEL,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": None,
                }
            )
        except Exception as exc:
            tts_err = str(exc)
            logger.warning("TTS failed (returning text anyway): %s", exc)
            all_traces.append(
                {
                    "step": "tts",
                    "model": settings.GNANI_TTS_MODEL,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": tts_err,
                }
            )

    # 6. Persist request, trace_log, and eligible web KB chunk in background (never block HTTP response)
    _spawn_bg_persist(
        sid,
        transcript,
        display_te,
        agents_run,
        request_id,
        all_traces,
        web_result=web_result,
        safety_passed=safety_passed,
    )

    return {
        "request_id": request_id,
        "session_id": sid,
        "transcript": transcript,
        "answer": display_te,
        "speech_te": speech_te,
        "audio_base64": audio_b64,
        "audio_content_type": audio_ctype,
        "agents": agents_run,
        "safety_passed": safety_passed,
        "sources": sources,
        "traces": all_traces,
        "followup": bool(final_state.get("followup_question_te")),
    }


async def _load_profile_with_overrides(
    sid: Optional[str],
    village: Optional[str],
    district: Optional[str],
    lat: Optional[float],
    lon: Optional[float],
) -> dict[str, Any]:
    profile: dict[str, Any] = {}
    if sid:
        try:
            profile = await get_farm_profile(sid) or {}
        except Exception as exc:
            logger.warning("Failed to load profile for %s: %s", sid, exc)
    if village:
        profile["village"] = village.strip()
    if district:
        profile["district"] = district.strip()
    if lat is not None:
        profile["lat"] = lat
    if lon is not None:
        profile["lon"] = lon
    return profile


@api.post("/ask/stream")
async def ask_stream(
    request: Request,
    session_id: Optional[str] = Form(default=None),
    text: Optional[str] = Form(default=None),
    village: Optional[str] = Form(default=None),
    district: Optional[str] = Form(default=None),
    lat: Optional[float] = Form(default=None),
    lon: Optional[float] = Form(default=None),
    audio: Optional[UploadFile] = File(default=None),
    photo: Optional[UploadFile] = File(default=None),
) -> StreamingResponse:
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    request_id = str(uuid.uuid4())
    sid: Optional[str] = _validate_uuid(session_id, "session_id") if session_id else None

    transcript = (text or "").strip()
    if len(transcript) > settings.MAX_TEXT_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"ప్రశ్న చాలా పెద్దదిగా ఉంది (గరిష్ఠం {settings.MAX_TEXT_CHARS} అక్షరాలు).",
        )

    wav_bytes: Optional[bytes] = None
    if audio is not None:
        raw_audio = await audio.read()
        if len(raw_audio) > settings.MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="ఆడియో ఫైల్ పరిమాణం చాలా పెద్దదిగా ఉంది (30 సెకన్ల లోపు పంపండి).")
        if raw_audio:
            wav_bytes = raw_audio

    photo_bytes: Optional[bytes] = None
    photo_mime: Optional[str] = None
    if photo is not None:
        raw_photo = await photo.read()
        if len(raw_photo) > settings.MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="ఫోటో పరిమాణం చాలా పెద్దదిగా ఉంది (2MB లోపు పంపండి).")
        if raw_photo:
            photo_bytes = raw_photo
            photo_mime = photo.content_type or "image/jpeg"

    if not transcript and not wav_bytes and not photo_bytes:
        raise HTTPException(status_code=400, detail="దయచేసి ప్రశ్న మాట్లాడండి, టైప్ చేయండి, లేదా పంట ఫోటో పంపండి.")

    async def _sse_generator():
        nonlocal transcript
        traces: list[dict[str, Any]] = []

        # 1. STT first inside SSE so the user sees immediate progress & transcript
        if wav_bytes:
            yield format_sse({"type": "start", "request_id": request_id, "session_id": sid})
            yield format_sse({"type": "status", "stage": "transcribing"})
            t0 = time.perf_counter()
            try:
                transcript = await stt(wav_bytes, language_code="te-IN")
            except Exception as exc:
                stt_err = str(exc)
                logger.warning("STT failed (stream): %s", exc)
                traces.append(
                    {
                        "step": "stt",
                        "model": settings.GNANI_STT_MODEL,
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                        "error": stt_err,
                    }
                )
                fail_msg = "మీ గొంతును అర్థం చేసుకోలేకపోయాను. దయచేసి నిశ్శబ్దంగా ఉన్న చోట నుండి మళ్లీ మాట్లాడండి లేదా టైప్ చేసి పంపండి."
                yield format_sse({"type": "text_delta", "seq": 0, "delta": fail_msg})
                yield format_sse(
                    {
                        "type": "done",
                        "request_id": request_id,
                        "session_id": sid,
                        "transcript": "",
                        "answer": fail_msg,
                        "speech_te": "",
                        "agents": [],
                        "safety_passed": True,
                        "followup": False,
                        "traces": traces,
                        "error": "stt_failed",
                    }
                )
                return
            traces.append(
                {
                    "step": "stt",
                    "model": settings.GNANI_STT_MODEL,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": None,
                }
            )

        if not transcript and not photo_bytes:
            empty_msg = "మీ గొంతు వినిపించలేదు. దయచేసి మళ్లీ మాట్లాడండి."
            yield format_sse({"type": "text_delta", "seq": 0, "delta": empty_msg})
            yield format_sse(
                {
                    "type": "done",
                    "request_id": request_id,
                    "session_id": sid,
                    "transcript": "",
                    "answer": empty_msg,
                    "speech_te": "",
                    "agents": [],
                    "safety_passed": True,
                    "followup": False,
                    "traces": traces,
                }
            )
            return

        profile = await _load_profile_with_overrides(sid, village, district, lat, lon)
        history: list[dict[str, str]] = []
        if sid:
            try:
                history = await get_recent_conversation(sid, limit=3)
            except Exception as exc:
                logger.warning("Failed to load recent history for %s: %s", sid, exc)
        initial_state: dict[str, Any] = {
            "request_id": request_id,
            "session_id": sid,
            "transcript": transcript,
            "photo_bytes": photo_bytes,
            "photo_mime": photo_mime,
            "profile": profile,
            "history": history,
            "agents_run": [],
            "traces": traces,
            "errors": [],
        }

        async def _persist(final_result: dict[str, Any], agents_run: list[str], all_traces: list[dict[str, Any]]) -> None:
            answer_txt = final_result.get("display_te") or ""
            await create_request(
                sid,
                transcript,
                answer_txt,
                agents_run,
                request_id=request_id,
            )
            await insert_trace_logs(request_id, all_traces)
            await _maybe_ingest_web_kb(
                transcript,
                answer_txt,
                final_result.get("web_result"),
                bool(final_result.get("safety_passed", True)),
            )

        async for chunk in stream_kisan_response(initial_state=initial_state, on_complete=_persist):
            yield chunk

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _load_history_safe(sid: Optional[str]) -> list[dict[str, str]]:
    if not sid:
        return []
    try:
        return await get_recent_conversation(sid, limit=3)
    except Exception as exc:
        logger.warning("Failed to load recent history for %s: %s", sid, exc)
        return []


@api.post("/ask/fast")
async def ask_fast(
    request: Request,
    session_id: Optional[str] = Form(default=None),
    text: Optional[str] = Form(default=None),
    village: Optional[str] = Form(default=None),
    district: Optional[str] = Form(default=None),
    lat: Optional[float] = Form(default=None),
    lon: Optional[float] = Form(default=None),
    audio: Optional[UploadFile] = File(default=None),
    photo: Optional[UploadFile] = File(default=None),
) -> StreamingResponse:
    """Progressive low-latency SSE endpoint:
    1) transcript immediately after STT (overlapped with DB profile+history fetch)
    2) full clean display_te + tagged speech_te immediately after writer+safety
    3) single full MP3 SSE stream from Gnani preserving all 13 audio tags
    4) done event (DB writes run off critical path)
    """
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    request_id = str(uuid.uuid4())
    sid: Optional[str] = _validate_uuid(session_id, "session_id") if session_id else None

    transcript = (text or "").strip()
    if len(transcript) > settings.MAX_TEXT_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"ప్రశ్న చాలా పెద్దదిగా ఉంది (గరిష్ఠం {settings.MAX_TEXT_CHARS} అక్షరాలు).",
        )

    wav_bytes: Optional[bytes] = None
    if audio is not None:
        raw_audio = await audio.read()
        if len(raw_audio) > settings.MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="ఆడియో ఫైల్ పరిమాణం చాలా పెద్దదిగా ఉంది (30 సెకన్ల లోపు పంపండి).")
        if raw_audio:
            wav_bytes = raw_audio

    photo_bytes: Optional[bytes] = None
    photo_mime: Optional[str] = None
    if photo is not None:
        raw_photo = await photo.read()
        if len(raw_photo) > settings.MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="ఫోటో పరిమాణం చాలా పెద్దదిగా ఉంది (2MB లోపు పంపండి).")
        if raw_photo:
            photo_bytes = raw_photo
            photo_mime = photo.content_type or "image/jpeg"

    if not transcript and not wav_bytes and not photo_bytes:
        raise HTTPException(status_code=400, detail="దయచేసి ప్రశ్న మాట్లాడండి, టైప్ చేయండి, లేదా పంట ఫోటో పంపండి.")

    async def _fast_sse():
        nonlocal transcript
        traces: list[dict[str, Any]] = []
        yield format_sse({"type": "start", "request_id": request_id, "session_id": sid})

        # Overlap DB profile + 3-turn history lookup with STT
        profile_task = asyncio.create_task(_load_profile_with_overrides(sid, village, district, lat, lon))
        history_task = asyncio.create_task(_load_history_safe(sid))

        if wav_bytes:
            yield format_sse({"type": "status", "stage": "transcribing"})
            t0 = time.perf_counter()
            try:
                transcript = await stt(wav_bytes, language_code="te-IN")
            except Exception as exc:
                stt_err = str(exc)
                logger.warning("STT failed (fast): %s", exc)
                traces.append(
                    {
                        "step": "stt",
                        "model": settings.GNANI_STT_MODEL,
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                        "error": stt_err,
                    }
                )
                profile_task.cancel()
                history_task.cancel()
                fail_msg = "మీ గొంతును అర్థం చేసుకోలేకపోయాను. దయచేసి నిశ్శబ్దంగా ఉన్న చోట నుండి మళ్లీ మాట్లాడండి లేదా టైప్ చేసి పంపండి."
                yield format_sse({"type": "answer", "answer": fail_msg, "speech_te": "", "agents": [], "safety_passed": True, "followup": False})
                yield format_sse({"type": "done", "request_id": request_id, "session_id": sid, "transcript": "", "answer": fail_msg, "traces": traces, "error": "stt_failed"})
                return
            traces.append(
                {
                    "step": "stt",
                    "model": settings.GNANI_STT_MODEL,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": None,
                }
            )

        if not transcript and not photo_bytes:
            profile_task.cancel()
            history_task.cancel()
            empty_msg = "మీ గొంతు వినిపించలేదు. దయచేసి మళ్లీ మాట్లాడండి."
            yield format_sse({"type": "answer", "answer": empty_msg, "speech_te": "", "agents": [], "safety_passed": True, "followup": False})
            yield format_sse({"type": "done", "request_id": request_id, "session_id": sid, "transcript": "", "answer": empty_msg, "traces": traces})
            return

        if transcript:
            yield format_sse({"type": "transcript", "transcript": transcript})

        yield format_sse({"type": "status", "stage": "thinking"})
        profile, history = await asyncio.gather(profile_task, history_task)

        initial_state: dict[str, Any] = {
            "request_id": request_id,
            "session_id": sid,
            "transcript": transcript,
            "photo_bytes": photo_bytes,
            "photo_mime": photo_mime,
            "profile": profile,
            "history": history,
            "agents_run": [],
            "traces": traces,
            "errors": [],
        }
        final_state = await kisan_graph.ainvoke(initial_state)

        display_te = final_state.get("display_te") or ""
        speech_te = final_state.get("speech_te") or display_te
        agents_run = final_state.get("agents_run") or []
        all_traces = list(final_state.get("traces") or [])
        safety_passed = bool(final_state.get("safety_passed", True))
        followup = bool(final_state.get("followup_question_te"))
        sources = list(final_state.get("sources") or [])
        web_result = final_state.get("web_result")

        # Emit full clean answer text IMMEDIATELY before TTS starts
        yield format_sse(
            {
                "type": "answer",
                "answer": display_te,
                "speech_te": speech_te,
                "agents": agents_run,
                "safety_passed": safety_passed,
                "followup": followup,
                "sources": sources,
            }
        )

        # Stream full tagged speech_te as MP3 chunks via Gnani SSE (single call, all tags preserved!)
        if speech_te and settings.GNANI_API_KEY and settings.GNANI_TTS_VOICE:
            t0 = time.perf_counter()
            chunk_index = 0
            tts_err: Optional[str] = None
            try:
                async for mp3_chunk in tts_stream_mp3(speech_te, language="te-IN"):
                    yield format_sse(
                        {
                            "type": "audio_chunk",
                            "chunk_index": chunk_index,
                            "content_type": "audio/mpeg",
                            "mp3_base64": base64.b64encode(mp3_chunk).decode("ascii"),
                        }
                    )
                    chunk_index += 1
            except Exception as exc:
                tts_err = str(exc)
                logger.warning("MP3 SSE TTS failed (text already delivered): %s", exc)
            all_traces.append(
                {
                    "step": "tts_mp3_sse",
                    "model": settings.GNANI_TTS_MODEL,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": tts_err,
                }
            )
            yield format_sse({"type": "audio_end", "chunks": chunk_index, "content_type": "audio/mpeg"})

        _spawn_bg_persist(
            sid,
            transcript,
            display_te,
            agents_run,
            request_id,
            all_traces,
            web_result=web_result,
            safety_passed=safety_passed,
        )

        yield format_sse(
            {
                "type": "done",
                "request_id": request_id,
                "session_id": sid,
                "transcript": transcript,
                "answer": display_te,
                "speech_te": speech_te,
                "agents": agents_run,
                "safety_passed": safety_passed,
                "followup": followup,
                "sources": sources,
                "traces": all_traces,
            }
        )

    return StreamingResponse(
        _fast_sse(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


app.include_router(api, prefix="/api")

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="web")
