"""Writer agent: produces display_te (clear Telugu with digits) and speech_te (numbers as Telugu words)."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from pydantic import BaseModel

from app.config import get_settings
from app.services.gemini import llm
from app.state import KisanState


class WriterOutput(BaseModel):
    display_te: str
    speech_te: str


def _deterministic_fallback_te(state: KisanState) -> tuple[str, str]:
    """Produce a safe Telugu reply without Gemini when unavailable or for follow-up questions."""
    if state.get("followup_question_te"):
        q = state["followup_question_te"]
        return q, q

    parts: list[str] = []
    weather = state.get("weather_result")
    if weather:
        if weather.get("ok") and weather.get("focus_day"):
            d = weather["focus_day"]
            loc = weather.get("location", "మీ ప్రాంతం")
            parts.append(
                f"{loc} వాతావరణం ({d['date']}): వర్షం {d['rain_mm']} మి.మీ. "
                f"(అవకాశం {d['rain_chance_pct']}%), గరిష్ఠం {d['high_c']}°C, కనిష్ఠం {d['low_c']}°C."
            )
        elif weather.get("reason") == "missing_location":
            parts.append("వాతావరణం చెప్పాలంటే దయచేసి మీ గ్రామం పేరు లేదా GPS లొకేషన్ ఇవ్వండి.")

    fert = state.get("fertilizer_result")
    if fert:
        if fert.get("ok"):
            tot = fert["total"]
            parts.append(
                f"{fert['acres']} ఎకరాలకు {fert['crop']} ({fert['stage']}) ఎరువుల మోతాదు: "
                f"నత్రజని (N) {tot['n_kg']} కి.గ్రా, భాస్వరం (P2O5) {tot['p2o5_kg']} కి.గ్రా, "
                f"పొటాష్ (K2O) {tot['k2o_kg']} కి.గ్రా."
            )
            if not fert.get("reviewed"):
                parts.append("గమనిక: ఇది సమీక్షించబడని రికార్డు. వాడే ముందు మీ వ్యవసాయ అధికారిని సంప్రదించండి.")
        elif fert.get("followup_te"):
            parts.append(fert["followup_te"])
        elif fert.get("reason") == "not_in_table":
            parts.append("ఈ పంట దశకు ధృవీకరించిన ఎరువు మోతాదు డేటాబేస్‌లో లేదు. దయచేసి వ్యవసాయ అధికారిని సంప్రదించండి.")

    crop = state.get("crop_result")
    if crop and crop.get("ok") and crop.get("recommendations"):
        names = ", ".join(r["crop"] for r in crop["recommendations"])
        parts.append(f"మీ ప్రాంతానికి సూచించే పంటలు: {names}.")

    doc = state.get("doctor_result")
    if doc:
        if doc.get("ok"):
            if not doc.get("image_clear", True):
                parts.append("ఫోటో స్పష్టంగా లేదు. దయచేసి వెలుతురులో దగ్గరి నుండి మరొక స్పష్టమైన ఫోటో తీసి పంపండి.")
            else:
                parts.append(
                    f"గమనించిన సమస్య: {doc['likely_issue']} (నమ్మకం: {doc['confidence']}). "
                    f"తదుపరి చర్య: {doc['next_step']}"
                )
        elif doc.get("reason") == "missing_photo":
            parts.append("దయచేసి దెబ్బతిన్న ఆకు లేదా పంట యొక్క స్పష్టమైన ఫోటోను పంపండి.")

    if not parts:
        parts.append("నమస్కారం! వర్షం, ఎరువుల మోతాదు, పంటల ఎంపిక లేదా పంట ఫోటో గురించి నన్ను తెలుగులో అడగండి.")

    text = " ".join(parts)
    return text, text


async def writer_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    # Fast path for single follow-up question
    if state.get("followup_question_te"):
        q = state["followup_question_te"]
        latency = int((time.perf_counter() - t0) * 1000)
        traces.append({"step": "writer", "model": "followup_direct", "latency_ms": latency, "error": None})
        agents_run.append("writer")
        return {"display_te": q, "speech_te": q, "agents_run": agents_run, "traces": traces}

    settings = get_settings()
    model_used = settings.GEMINI_MODEL or "fallback"
    error_msg: Optional[str] = None

    context = {
        "question": state.get("transcript") or "",
        "weather": state.get("weather_result"),
        "fertilizer": state.get("fertilizer_result"),
        "crop": state.get("crop_result"),
        "doctor": state.get("doctor_result"),
    }

    if not settings.GEMINI_API_KEY or not settings.GEMINI_MODEL:
        display_te, speech_te = _deterministic_fallback_te(state)
        model_used = "deterministic_fallback"
    else:
        try:
            prompt = (
                "You are Kisan Voice, a warm, concise Telugu farming assistant.\n"
                "Write the final answer using ONLY the verified facts in the JSON below.\n"
                "Return JSON with two fields:\n"
                "1. display_te: clear, short Telugu text suitable for reading on a phone (digits allowed).\n"
                "2. speech_te: natural spoken Telugu for text-to-speech where ALL numbers, percentages, "
                "and units are written as Telugu words (no digits like 0-9, no symbols like °C or % or URLs).\n\n"
                "SAFETY RULES:\n"
                "- Do NOT invent or change ANY fertilizer quantity. Copy ONLY numbers present in context.fertilizer.\n"
                "- If context.fertilizer is reviewed=false, include a brief reminder to verify with an agriculture officer.\n"
                "- If context.doctor.image_clear is false, politely ask for a clearer photo.\n"
                "- NEVER mention any pesticide/fungicide/insecticide dose (ml, grams, per acre, per liter).\n"
                "- Keep replies concise (2-5 short sentences).\n\n"
                f"DATA:\n{json.dumps(context, ensure_ascii=False)}"
            )
            raw = await llm(prompt, schema=WriterOutput)
            parsed = WriterOutput.model_validate(json.loads(raw))
            display_te = parsed.display_te.strip()
            speech_te = parsed.speech_te.strip() or display_te
        except Exception as exc:
            error_msg = str(exc)
            errors.append(f"writer: {error_msg}")
            display_te, speech_te = _deterministic_fallback_te(state)

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "writer", "model": model_used, "latency_ms": latency, "error": error_msg})
    agents_run.append("writer")

    return {
        "display_te": display_te,
        "speech_te": speech_te,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
