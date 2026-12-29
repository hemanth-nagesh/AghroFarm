"""Parallel text + TTS SSE streaming orchestrator with sentence-level safety & ordering."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from typing import Any, AsyncIterator, Optional

from app.agents.router import router_node
from app.agents.safety import (
    detect_safe_fallback_msg,
    validate_answer_safety,
    validate_weather_numbers,
)
from app.agents.writer import _deterministic_fallback_te, stream_writer_display_te
from app.config import get_settings
from app.graph import run_agents_node
from app.services.gnani import tts_stream_pcm
from app.utils.telugu_numbers import (
    SentenceSplitter,
    format_weather_te,
    normalize_for_speech_te,
    split_sentences,
)

logger = logging.getLogger(__name__)

_UNSAFE_DOSE_FALLBACK_TE = (
    "భద్రతా తనిఖీలో ధృవీకరించని మందు లేదా ఎరువు మోతాదు కనిపించింది. "
    "దయచేసి ఖచ్చితమైన మోతాదు కోసం మీ సమీప వ్యవసాయ అధికారి లేదా కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి."
)

# Gnani's API enforces 1 active TTS request at a time ("Only 1 active request is allowed").
# Serialize TTS across sentences (and requests) while STILL running in parallel with the LLM stream!
_TTS_CONCURRENCY = 1
_global_tts_lock: Optional[asyncio.Semaphore] = None


def _get_global_tts_semaphore() -> asyncio.Semaphore:
    global _global_tts_lock
    if _global_tts_lock is None:
        _global_tts_lock = asyncio.Semaphore(_TTS_CONCURRENCY)
    return _global_tts_lock


def format_sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _safety_check_text(
    text: str,
    state: dict[str, Any],
) -> tuple[bool, bool, list[str]]:
    """Return (dose_passed, weather_passed, violations)."""
    fert = state.get("fertilizer_result")
    doc = state.get("doctor_result")
    weather = state.get("weather_result")
    web = state.get("web_result")
    intents = state.get("intents") or []
    passed, violations = validate_answer_safety(text, fert, doc, intents, web_result=web)
    w_violations = validate_weather_numbers(text, weather)
    if w_violations:
        violations.extend(w_violations)
    return passed, len(w_violations) == 0, violations


def _weather_only(state: dict[str, Any]) -> bool:
    weather = state.get("weather_result")
    return bool(
        weather
        and weather.get("ok")
        and not state.get("fertilizer_result")
        and not state.get("crop_result")
        and not state.get("doctor_result")
        and not state.get("web_result")
    )


async def _run_tts_for_sentence(
    *,
    seq: int,
    speech_text: str,
    out_q: asyncio.Queue[Optional[dict[str, Any]]],
    sem: asyncio.Semaphore,
    traces: list[dict[str, Any]],
) -> None:
    """Synthesize a single sentence via Gnani SSE and push raw PCM chunks into its ordered queue."""
    settings = get_settings()
    if not speech_text or not settings.GNANI_API_KEY or not settings.GNANI_TTS_VOICE:
        await out_q.put(None)
        return

    t0 = time.perf_counter()
    chunk_index = 0
    err: Optional[str] = None
    try:
        async with sem:
            async for pcm_bytes, sample_rate, channels in tts_stream_pcm(
                speech_text,
                language="te-IN",
            ):
                await out_q.put(
                    {
                        "type": "audio_chunk",
                        "seq": seq,
                        "chunk_index": chunk_index,
                        "pcm_base64": base64.b64encode(pcm_bytes).decode("ascii"),
                        "sample_rate": sample_rate,
                        "channels": channels,
                    }
                )
                chunk_index += 1
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        err = str(exc)
        logger.warning("Streaming TTS failed for sentence %d: %s", seq, exc)
    finally:
        traces.append(
            {
                "step": f"tts_stream_{seq}",
                "model": settings.GNANI_TTS_MODEL,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "error": err,
            }
        )
        await out_q.put(None)


async def _stream_sentences_and_tts(
    *,
    state: dict[str, Any],
    sentences_in: list[str],
    event_q: asyncio.Queue[Optional[dict[str, Any]]],
    traces: list[dict[str, Any]],
    emit_text_deltas: bool,
    start_seq: int = 0,
    speech_overrides: Optional[list[str]] = None,
) -> tuple[str, str]:
    """Emit all text immediately and stream TTS strictly in sentence order (seq 0, 1, 2...)."""
    settings = get_settings()
    tts_enabled = bool(settings.GNANI_API_KEY and settings.GNANI_TTS_VOICE)
    sem = _get_global_tts_semaphore()

    display_parts: list[str] = []
    speech_parts: list[str] = []
    tts_jobs: list[tuple[int, str]] = []

    # 1. Emit all text deltas & sentence_ready immediately so UI shows full text right away
    for i, raw_sent in enumerate(sentences_in):
        seq = start_seq + i
        sent = raw_sent.strip()
        if not sent:
            continue
        sp = (
            speech_overrides[i].strip()
            if speech_overrides and i < len(speech_overrides) and speech_overrides[i].strip()
            else normalize_for_speech_te(sent)
        )
        display_parts.append(sent)
        speech_parts.append(sp)

        if emit_text_deltas:
            prefix = " " if i > 0 else ""
            await event_q.put({"type": "text_delta", "seq": seq, "delta": prefix + sent})
        await event_q.put({"type": "sentence_ready", "seq": seq, "text": sent, "speech_te": sp})

        if tts_enabled and sp:
            tts_jobs.append((seq, sp))

    # 2. Stream TTS strictly one sentence at a time in exact order (respecting Gnani's 1-active-request limit)
    for seq, sp in tts_jobs:
        aq: asyncio.Queue[Optional[dict[str, Any]]] = asyncio.Queue()
        worker = asyncio.create_task(
            _run_tts_for_sentence(seq=seq, speech_text=sp, out_q=aq, sem=sem, traces=traces)
        )
        try:
            while True:
                item = await aq.get()
                if item is None:
                    break
                await event_q.put(item)
            await event_q.put({"type": "sentence_audio_end", "seq": seq})
            await worker
        finally:
            if not worker.done():
                worker.cancel()

    return " ".join(display_parts), " ".join(speech_parts)


async def stream_kisan_response(
    *,
    initial_state: dict[str, Any],
    on_complete: Optional[Any] = None,
) -> AsyncIterator[str]:
    """Run router -> agents -> parallel streaming writer LLM + Gnani SSE TTS.

    Yields formatted SSE strings (`data: {...}\\n\\n`).
    """
    request_id = initial_state["request_id"]
    session_id = initial_state.get("session_id")
    transcript = initial_state.get("transcript") or ""
    traces: list[dict[str, Any]] = list(initial_state.get("traces") or [])
    agents_run: list[str] = list(initial_state.get("agents_run") or [])

    event_q: asyncio.Queue[Optional[dict[str, Any]]] = asyncio.Queue()
    tts_job_q: asyncio.Queue[Optional[tuple[int, str]]] = asyncio.Queue()
    sem = _get_global_tts_semaphore()

    final_result: dict[str, Any] = {
        "display_te": "",
        "speech_te": "",
        "safety_passed": True,
        "safety_notes": [],
        "followup": False,
        "sources": [],
        "web_result": None,
    }

    async def _tts_fifo_worker() -> None:
        """Synthesize and emit TTS strictly in FIFO sentence order (seq 0, 1, 2...).

        Runs concurrently with the LLM stream so sentence 0 starts speaking while
        sentences 1..N are still generating, without ever exceeding Gnani's
        1-active-request concurrency limit.
        """
        while True:
            job = await tts_job_q.get()
            if job is None:
                break
            seq, speech_text = job
            aq: asyncio.Queue[Optional[dict[str, Any]]] = asyncio.Queue()
            t = asyncio.create_task(
                _run_tts_for_sentence(
                    seq=seq,
                    speech_text=speech_text,
                    out_q=aq,
                    sem=sem,
                    traces=traces,
                )
            )
            try:
                while True:
                    item = await aq.get()
                    if item is None:
                        break
                    await event_q.put(item)
                await event_q.put({"type": "sentence_audio_end", "seq": seq})
                await t
            finally:
                if not t.done():
                    t.cancel()

    async def _producer() -> None:
        settings = get_settings()
        tts_enabled = bool(settings.GNANI_API_KEY and settings.GNANI_TTS_VOICE)
        state: dict[str, Any] = dict(initial_state)
        state["traces"] = traces
        state["agents_run"] = agents_run

        tts_worker_task: Optional[asyncio.Task[None]] = None
        try:
            # 1. Router
            await event_q.put({"type": "status", "stage": "routing"})
            r_out = await router_node(state)  # type: ignore[arg-type]
            state.update(r_out)
            traces[:] = list(state.get("traces") or [])
            agents_run[:] = list(state.get("agents_run") or [])

            # 2. Specialist agents
            await event_q.put(
                {
                    "type": "status",
                    "stage": "agents",
                    "intents": state.get("intents") or [],
                }
            )
            a_out = await run_agents_node(state)  # type: ignore[arg-type]
            state.update(a_out)
            traces[:] = list(state.get("traces") or [])
            agents_run[:] = list(state.get("agents_run") or [])
            final_result["sources"] = list(state.get("sources") or [])
            final_result["web_result"] = state.get("web_result")

            await event_q.put(
                {
                    "type": "status",
                    "stage": "writing",
                    "agents": list(agents_run),
                }
            )

            # 3. Fast path: follow-up question
            if state.get("followup_question_te"):
                q_text = state["followup_question_te"].strip()
                agents_run.append("writer")
                traces.append({"step": "writer", "model": "followup_direct", "latency_ms": 0, "error": None})
                sents = split_sentences(q_text) or [q_text]
                disp, sp = await _stream_sentences_and_tts(
                    state=state,
                    sentences_in=sents,
                    event_q=event_q,
                    traces=traces,
                    emit_text_deltas=True,
                )
                agents_run.append("safety")
                traces.append({"step": "safety", "model": "deterministic_check", "latency_ms": 0, "error": None})
                final_result.update(
                    {
                        "display_te": disp,
                        "speech_te": sp,
                        "safety_passed": True,
                        "followup": True,
                    }
                )
                return

            # 4. Deterministic fallback when Gemini is unavailable
            if not settings.GEMINI_API_KEY or not settings.GEMINI_MODEL:
                fb_disp, fb_sp = _deterministic_fallback_te(state)  # type: ignore[arg-type]
                agents_run.append("writer")
                traces.append({"step": "writer", "model": "deterministic_fallback", "latency_ms": 0, "error": None})
                disp_sents = split_sentences(fb_disp) or [fb_disp]
                sp_sents = split_sentences(fb_sp) if len(split_sentences(fb_sp)) == len(disp_sents) else None
                disp, sp = await _stream_sentences_and_tts(
                    state=state,
                    sentences_in=disp_sents,
                    speech_overrides=sp_sents,
                    event_q=event_q,
                    traces=traces,
                    emit_text_deltas=True,
                )
                agents_run.append("safety")
                traces.append({"step": "safety", "model": "deterministic_check", "latency_ms": 0, "error": None})
                final_result.update(
                    {
                        "display_te": disp,
                        "speech_te": sp,
                        "safety_passed": True,
                        "followup": False,
                    }
                )
                return

            # 5. Live parallel LLM text streaming + ordered FIFO Gnani SSE TTS
            tts_worker_task = asyncio.create_task(_tts_fifo_worker())
            t_writer = time.perf_counter()
            model_name, delta_iter = await stream_writer_display_te(state)  # type: ignore[arg-type]
            splitter = SentenceSplitter(min_chars=8)

            full_text = ""
            speech_parts: list[str] = []
            seq = 0
            replaced = False
            safety_passed = True
            safety_notes: list[str] = []
            writer_err: Optional[str] = None

            async def _dispatch_sentence(raw_sent: str) -> bool:
                """Verify sentence safety, emit sentence_ready, and enqueue parallel TTS.

                Returns False if a safety violation triggered a full replacement.
                """
                nonlocal seq, replaced, safety_passed, safety_notes
                sent = raw_sent.strip()
                if not sent:
                    return True

                dose_ok, weather_ok, violations = _safety_check_text(sent, state)
                if not dose_ok or (not weather_ok and _weather_only(state)):
                    safety_passed = dose_ok
                    safety_notes.extend(violations)
                    replaced = True
                    return False

                sp_sent = normalize_for_speech_te(sent)
                if not weather_ok and state.get("weather_result"):
                    # Keep safe weather spoken wording when mixed intent has minor weather mismatch
                    safety_notes.extend(violations)
                    _, safe_w_sp = format_weather_te(state["weather_result"])
                    if safe_w_sp:
                        sp_sent = safe_w_sp

                cur_seq = seq
                seq += 1
                speech_parts.append(sp_sent)
                await event_q.put(
                    {"type": "sentence_ready", "seq": cur_seq, "text": sent, "speech_te": sp_sent}
                )

                if tts_enabled and sp_sent:
                    await tts_job_q.put((cur_seq, sp_sent))
                return True

            try:
                async for delta in delta_iter:
                    if not delta:
                        continue
                    full_text += delta
                    await event_q.put({"type": "text_delta", "seq": seq, "delta": delta})
                    for completed in splitter.feed(delta):
                        ok = await _dispatch_sentence(completed)
                        if not ok:
                            break
                    if replaced:
                        break

                if not replaced:
                    for tail in splitter.flush():
                        ok = await _dispatch_sentence(tail)
                        if not ok:
                            break
            except Exception as exc:
                writer_err = str(exc)
                logger.warning("Writer stream failed mid-stream: %s", exc)
                if not full_text:
                    fb_disp, _fb_sp = _deterministic_fallback_te(state)  # type: ignore[arg-type]
                    full_text = fb_disp
                    await event_q.put({"type": "text_delta", "seq": 0, "delta": fb_disp})
                    for s_item in split_sentences(fb_disp) or [fb_disp]:
                        await _dispatch_sentence(s_item)

            agents_run.append("writer")
            traces.append(
                {
                    "step": "writer_stream",
                    "model": model_name,
                    "latency_ms": int((time.perf_counter() - t_writer) * 1000),
                    "error": writer_err,
                }
            )

            # Final cross-sentence safety verification
            if not replaced and full_text:
                dose_ok, weather_ok, violations = _safety_check_text(full_text, state)
                if not dose_ok or (not weather_ok and _weather_only(state)):
                    safety_passed = dose_ok
                    safety_notes.extend(violations)
                    replaced = True

            if replaced:
                # Cancel in-flight unsafe TTS worker before replacing
                if tts_worker_task and not tts_worker_task.done():
                    tts_worker_task.cancel()
                    await asyncio.gather(tts_worker_task, return_exceptions=True)
                tts_worker_task = None

                if not safety_passed:
                    safe_disp = detect_safe_fallback_msg(transcript, full_text)
                    safe_sp = safe_disp
                else:
                    safe_disp, safe_sp = format_weather_te(state["weather_result"])

                await event_q.put({"type": "replace_text", "text": safe_disp, "speech_te": safe_sp})
                safe_sents = split_sentences(safe_disp) or [safe_disp]
                safe_sp_sents = split_sentences(safe_sp) if len(split_sentences(safe_sp)) == len(safe_sents) else None
                disp_final, sp_final = await _stream_sentences_and_tts(
                    state=state,
                    sentences_in=safe_sents,
                    speech_overrides=safe_sp_sents,
                    event_q=event_q,
                    traces=traces,
                    emit_text_deltas=False,
                )
                agents_run.append("safety")
                traces.append(
                    {
                        "step": "safety",
                        "model": "deterministic_check",
                        "latency_ms": 0,
                        "error": "; ".join(safety_notes) if safety_notes else None,
                    }
                )
                final_result.update(
                    {
                        "display_te": disp_final,
                        "speech_te": sp_final,
                        "safety_passed": safety_passed,
                        "safety_notes": safety_notes,
                    }
                )
                return

            # Finish draining ordered FIFO TTS jobs
            await tts_job_q.put(None)
            if tts_worker_task:
                await tts_worker_task

            agents_run.append("safety")
            traces.append(
                {
                    "step": "safety",
                    "model": "deterministic_check",
                    "latency_ms": 0,
                    "error": "; ".join(safety_notes) if safety_notes else None,
                }
            )
            final_result.update(
                {
                    "display_te": full_text.strip(),
                    "speech_te": " ".join(speech_parts).strip() or normalize_for_speech_te(full_text),
                    "safety_passed": safety_passed,
                    "safety_notes": safety_notes,
                }
            )
        except Exception as exc:
            logger.exception("Unhandled error in stream_kisan_response: %s", exc)
            await event_q.put(
                {
                    "type": "error",
                    "message": "సమాధానం పంపడంలో లోపం జరిగింది. దయచేసి మళ్లీ ప్రయత్నించండి.",
                }
            )
        finally:
            if tts_worker_task and not tts_worker_task.done():
                tts_worker_task.cancel()
            await event_q.put(None)

    # Emit start & transcript immediately if already known (e.g. after STT)
    yield format_sse({"type": "start", "request_id": request_id, "session_id": session_id})
    if transcript:
        yield format_sse({"type": "transcript", "transcript": transcript})

    producer_task = asyncio.create_task(_producer())
    try:
        while True:
            event = await event_q.get()
            if event is None:
                break
            yield format_sse(event)
        await producer_task
    finally:
        if not producer_task.done():
            producer_task.cancel()
            await asyncio.gather(producer_task, return_exceptions=True)

    # Persist request & traces (best effort)
    if on_complete is not None:
        try:
            await on_complete(final_result, agents_run, traces)
        except Exception as exc:
            logger.warning("Failed to run stream on_complete hook: %s", exc)

    yield format_sse(
        {
            "type": "done",
            "request_id": request_id,
            "session_id": session_id,
            "transcript": transcript,
            "answer": final_result["display_te"],
            "speech_te": final_result["speech_te"],
            "agents": agents_run,
            "safety_passed": final_result["safety_passed"],
            "followup": final_result["followup"],
            "sources": final_result["sources"],
            "traces": traces,
        }
    )
