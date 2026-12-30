"""FastAPI entrypoint: registers /api/* routes first, then mounts built React static files."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from collections import OrderedDict, defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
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
    get_conversation_history,
    get_farm_profile,
    get_recent_conversation,
    get_trace,
    insert_doc_chunk,
    insert_trace_logs,
    prune_expired_cache,
    prune_old_traces,
    upsert_farm_profile,
)
from app.graph import kisan_graph
from app.services.gemini import embed_text
from app.services.gnani import stt, tts_stream_mp3, tts_with_cache
from app.services.http_client import close_shared_http_client
from app.services.openweather import reverse_geocode
from app.services.streaming import format_sse, get_global_tts_semaphore, stream_kisan_response
from app.utils.ui_cards import build_ui_cards

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

LANG_CODES = {"te": "te-IN", "kn": "kn-IN"}
STT_FAIL_MSG_TE = "మీ గొంతును అర్థం చేసుకోలేకపోయాను. దయచేసి నిశ్శబ్దంగా ఉన్న చోట నుండి మళ్లీ మాట్లాడండి లేదా టైప్ చేసి పంపండి."
EMPTY_SPEECH_MSG_TE = "మీ గొంతు వినిపించలేదు. దయచేసి మళ్లీ మాట్లాడండి."
NO_INPUT_MSG_TE = "దయచేసి ప్రశ్న మాట్లాడండి, టైప్ చేయండి, లేదా పంట ఫోటో పంపండి."


def _cfg_int(settings: Any, name: str, default: int) -> int:
    """Read an int setting defensively (tolerates partially-mocked settings objects)."""
    val = getattr(settings, name, default)
    return val if isinstance(val, int) and not isinstance(val, bool) else default


def _norm_lang(lang: Optional[str]) -> str:
    return "kn" if (lang or "").strip().lower().startswith("kn") else "te"


# Simple per-IP sliding-window rate limiter to protect API keys on the public Render URL
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_RATE_SWEEP_EVERY = 200
_rate_calls = 0


def _client_ip(request: Request, settings: Any = None) -> str:
    """Real client IP: behind N trusted proxy hops, take the Nth entry from the right of X-Forwarded-For."""
    settings = settings or get_settings()
    direct = request.client.host if request.client else "unknown"
    hops = _cfg_int(settings, "TRUSTED_PROXY_HOPS", 1)
    if hops <= 0:
        return direct
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if not parts:
        return direct
    return parts[-hops] if len(parts) >= hops else parts[0]


def _check_rate_limit(client_ip: str) -> None:
    global _rate_calls
    settings = get_settings()
    now = time.monotonic()
    window = settings.RATE_LIMIT_WINDOW_SECONDS

    _rate_calls += 1
    if _rate_calls % _RATE_SWEEP_EVERY == 0:
        # Evict idle clients so the dict can't grow without bound.
        for ip in [k for k, b in _rate_buckets.items() if not b or now - b[-1] > window]:
            _rate_buckets.pop(ip, None)

    bucket = _rate_buckets[client_ip]
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= settings.RATE_LIMIT_REQUESTS:
        raise HTTPException(
            status_code=429,
            detail="చాలా ఎక్కువ ప్రశ్నలు పంపారు. దయచేసి కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి.",
        )
    bucket.append(now)


async def _read_inputs(
    settings: Any,
    text: Optional[str],
    audio: Optional[UploadFile],
    photo: Optional[UploadFile],
) -> tuple[str, Optional[bytes], Optional[bytes], Optional[str]]:
    """Validate and read text/audio/photo form inputs (shared by every /ask* route)."""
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
        wav_bytes = raw_audio or None
    photo_bytes: Optional[bytes] = None
    photo_mime: Optional[str] = None
    if photo is not None:
        raw_photo = await photo.read()
        if len(raw_photo) > settings.MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="ఫోటో పరిమాణం చాలా పెద్దదిగా ఉంది (2MB లోపు పంపండి).")
        if raw_photo:
            photo_bytes = raw_photo
            photo_mime = photo.content_type or "image/jpeg"
    return transcript, wav_bytes, photo_bytes, photo_mime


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


async def _housekeeping_loop() -> None:
    """Periodically prune old traces/requests and expired api_cache rows (Supabase free-tier hygiene)."""
    settings = get_settings()
    interval = max(600, _cfg_int(settings, "HOUSEKEEPING_INTERVAL_SECONDS", 6 * 3600))
    days = max(1, _cfg_int(settings, "TRACE_RETENTION_DAYS", 30))
    while True:
        try:
            old = await prune_old_traces(days)
            expired = await prune_expired_cache()
            logger.info("Housekeeping: pruned %d old requests, %d expired cache rows.", old, expired)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Housekeeping run failed: %s", exc)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await init_pool()
    except Exception as exc:
        logger.error("Failed to initialize database pool on startup: %s", exc)
    housekeeping = asyncio.create_task(_housekeeping_loop())
    yield
    housekeeping.cancel()
    await asyncio.gather(housekeeping, return_exceptions=True)
    await close_shared_http_client()
    await close_pool()


_bg_tasks: set[asyncio.Task[Any]] = set()
_history_cache: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
_HISTORY_CACHE_MAX_SESSIONS = 500
_HISTORY_CACHE_MAX_TURNS = 6


def _remember_turn(
    sid: Optional[str],
    human: str,
    ai: str,
    agents: Optional[list[str]] = None,
) -> None:
    """Write-through bounded LRU session history cache so rapid follow-ups never miss a turn."""
    if not sid:
        return
    clean_h = (human or "").strip()
    clean_a = (ai or "").strip()
    if not clean_h or not clean_a:
        return
    entry: dict[str, Any] = {
        "human": clean_h,
        "ai": clean_a,
        "agents": list(agents or []),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    turns = _history_cache.get(sid)
    if turns is None:
        turns = []
        _history_cache[sid] = turns
    turns.append(entry)
    if len(turns) > _HISTORY_CACHE_MAX_TURNS:
        del turns[:-_HISTORY_CACHE_MAX_TURNS]
    _history_cache.move_to_end(sid)
    while len(_history_cache) > _HISTORY_CACHE_MAX_SESSIONS:
        _history_cache.popitem(last=False)


def _track_bg_task(task: asyncio.Task[Any]) -> asyncio.Task[Any]:
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task


async def _persist_request_safe(
    sid: Optional[str],
    transcript: str,
    answer: str,
    agents_run: list[str],
    request_id: str,
) -> None:
    try:
        await create_request(sid, transcript, answer, agents_run, request_id=request_id)
    except Exception as exc:
        logger.warning("Failed to persist request %s: %s", request_id, exc)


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
    req_persist_task: Optional[asyncio.Task[Any]] = None,
) -> None:
    """Persist request, trace logs, and eligible web KB chunks off the critical response path."""

    async def _job() -> None:
        try:
            if req_persist_task is not None:
                await req_persist_task
            else:
                await create_request(sid, transcript, answer, agents_run, request_id=request_id)
            await insert_trace_logs(request_id, all_traces)
        except Exception as exc:
            logger.warning("Failed to persist request/trace_log: %s", exc)
        await _maybe_ingest_web_kb(transcript, answer, web_result, safety_passed)

    _track_bg_task(asyncio.create_task(_job()))


app = FastAPI(title="Kisan Voice API", version="0.1.0", lifespan=lifespan)
api = APIRouter()


@api.api_route("/health", methods=["GET", "HEAD"])
async def health() -> dict[str, Any]:
    settings = get_settings()
    db_ok, db_error = await check_db_health()
    if not db_ok:
        # Details stay in server logs; the public endpoint only reports a boolean.
        logger.warning("Health check: database unavailable: %s", db_error)
    return {
        "status": "ok" if db_ok else "degraded",
        "database_connected": db_ok,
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


@api.get("/history/{session_id}")
async def read_history(session_id: str, limit: int = 20) -> dict[str, Any]:
    """Recent answered turns for a session so the chat can be restored after a page reload."""
    sid = _validate_uuid(session_id, "session_id")
    try:
        rows = await get_conversation_history(sid, limit=limit)
    except Exception as exc:
        logger.warning("Failed to load history for %s: %s", sid, exc)
        rows = []
    return {
        "session_id": sid,
        "turns": [
            {
                "id": r.get("id"),
                "transcript": r.get("transcript"),
                "answer": r.get("answer"),
                "created_at": r.get("created_at"),
            }
            for r in rows
        ],
    }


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
    lang: Optional[str] = Form(default=None),
    audio: Optional[UploadFile] = File(default=None),
    photo: Optional[UploadFile] = File(default=None),
) -> dict[str, Any]:
    settings = get_settings()
    _check_rate_limit(_client_ip(request, settings))
    lang = _norm_lang(lang)
    lang_code = LANG_CODES[lang]

    request_id = str(uuid.uuid4())
    sid: Optional[str] = None
    if session_id:
        sid = _validate_uuid(session_id, "session_id")

    traces: list[dict[str, Any]] = []
    transcript, wav_bytes, photo_bytes, photo_mime = await _read_inputs(settings, text, audio, photo)

    # 1. Audio STT via Gnani if WAV uploaded
    if wav_bytes:
        t0 = time.perf_counter()
        stt_err: Optional[str] = None
        try:
            transcript = await stt(wav_bytes, language_code=lang_code)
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
                "answer": STT_FAIL_MSG_TE,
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

    if not transcript and not photo_bytes:
        raise HTTPException(status_code=400, detail=NO_INPUT_MSG_TE)

    # 3. Load saved farm profile & recent conversation history (cache-backed)
    profile: dict[str, Any] = {}
    history: list[dict[str, Any]] = []
    if sid:
        try:
            profile = await get_farm_profile(sid) or {}
        except Exception as exc:
            logger.warning("Failed to load profile for %s: %s", sid, exc)
        history = await _load_history_safe(sid)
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
        "lang": lang,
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
    cards = build_ui_cards(final_state)
    _remember_turn(sid, transcript, display_te, agents_run)

    # 5. Synthesize speech via Gnani TTS (never drop text answer if TTS fails)
    audio_b64: Optional[str] = None
    audio_ctype: Optional[str] = None
    if speech_te and settings.GNANI_API_KEY and settings.GNANI_TTS_VOICE:
        t0 = time.perf_counter()
        tts_err: Optional[str] = None
        try:
            audio_bytes, audio_ctype, cache_hit = await tts_with_cache(speech_te, language=lang_code)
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
        "cards": cards,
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
    lang: Optional[str] = Form(default=None),
    audio: Optional[UploadFile] = File(default=None),
    photo: Optional[UploadFile] = File(default=None),
) -> StreamingResponse:
    settings = get_settings()
    _check_rate_limit(_client_ip(request, settings))
    lang = _norm_lang(lang)
    lang_code = LANG_CODES[lang]

    request_id = str(uuid.uuid4())
    sid: Optional[str] = _validate_uuid(session_id, "session_id") if session_id else None

    transcript, wav_bytes, photo_bytes, photo_mime = await _read_inputs(settings, text, audio, photo)
    if not transcript and not wav_bytes and not photo_bytes:
        raise HTTPException(status_code=400, detail=NO_INPUT_MSG_TE)

    async def _sse_generator():
        nonlocal transcript
        traces: list[dict[str, Any]] = []

        # 1. STT first inside SSE so the user sees immediate progress & transcript
        if wav_bytes:
            yield format_sse({"type": "start", "request_id": request_id, "session_id": sid})
            yield format_sse({"type": "status", "stage": "transcribing"})
            t0 = time.perf_counter()
            try:
                transcript = await stt(wav_bytes, language_code=lang_code)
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
                fail_msg = STT_FAIL_MSG_TE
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
            empty_msg = EMPTY_SPEECH_MSG_TE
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
        history = await _load_history_safe(sid)
        initial_state: dict[str, Any] = {
            "request_id": request_id,
            "session_id": sid,
            "lang": lang,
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
            _remember_turn(sid, transcript, answer_txt, agents_run)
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


async def _load_history_safe(sid: Optional[str], limit: int = 5) -> list[dict[str, Any]]:
    if not sid:
        return []
    cached = _history_cache.get(sid)
    if cached:
        _history_cache.move_to_end(sid)
        return list(cached[-limit:])
    try:
        rows = await get_recent_conversation(sid, limit=limit)
    except Exception as exc:
        logger.warning("Failed to load recent history for %s: %s", sid, exc)
        return []
    if rows:
        _history_cache[sid] = list(rows[-_HISTORY_CACHE_MAX_TURNS:])
        _history_cache.move_to_end(sid)
        while len(_history_cache) > _HISTORY_CACHE_MAX_SESSIONS:
            _history_cache.popitem(last=False)
    return list(rows[-limit:])


@api.post("/ask/fast")
async def ask_fast(
    request: Request,
    session_id: Optional[str] = Form(default=None),
    text: Optional[str] = Form(default=None),
    village: Optional[str] = Form(default=None),
    district: Optional[str] = Form(default=None),
    lat: Optional[float] = Form(default=None),
    lon: Optional[float] = Form(default=None),
    lang: Optional[str] = Form(default=None),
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
    _check_rate_limit(_client_ip(request, settings))
    lang = _norm_lang(lang)
    lang_code = LANG_CODES[lang]

    request_id = str(uuid.uuid4())
    sid: Optional[str] = _validate_uuid(session_id, "session_id") if session_id else None

    transcript, wav_bytes, photo_bytes, photo_mime = await _read_inputs(settings, text, audio, photo)
    if not transcript and not wav_bytes and not photo_bytes:
        raise HTTPException(status_code=400, detail=NO_INPUT_MSG_TE)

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
                transcript = await stt(wav_bytes, language_code=lang_code)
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
                fail_msg = STT_FAIL_MSG_TE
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
            empty_msg = EMPTY_SPEECH_MSG_TE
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
            "lang": lang,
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
        cards = build_ui_cards(final_state)

        # Update in-memory history and kick off DB insert BEFORE TTS streaming so aborting audio never drops context.
        _remember_turn(sid, transcript, display_te, agents_run)
        req_persist_task = _track_bg_task(
            asyncio.create_task(_persist_request_safe(sid, transcript, display_te, agents_run, request_id))
        )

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
                "cards": cards,
            }
        )

        # Stream full tagged speech_te as MP3 chunks via Gnani SSE (single call, all tags preserved!)
        if speech_te and settings.GNANI_API_KEY and settings.GNANI_TTS_VOICE:
            t0 = time.perf_counter()
            chunk_index = 0
            tts_err: Optional[str] = None
            # Only fixed/short utterances (follow-ups, safety refusals, greetings) are worth caching;
            # unique LLM answers would just add a Storage round-trip and fill the free tier.
            cache_ok = followup or (not safety_passed) or len(speech_te) <= _cfg_int(settings, "TTS_CACHE_MAX_CHARS", 160)
            try:
                # Gnani allows 1 active TTS request: queue behind other in-flight requests instead of 429-ing.
                async with get_global_tts_semaphore():
                    async for mp3_chunk in tts_stream_mp3(speech_te, language=lang_code, use_cache=cache_ok):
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
            req_persist_task=req_persist_task,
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
                "cards": cards,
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
