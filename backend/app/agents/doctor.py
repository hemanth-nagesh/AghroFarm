"""Crop doctor agent: sends resized crop photo to Gemini.

Returns likely problem, confidence, clarity check, and safe next step.
NEVER recommends a pesticide chemical dosage.
"""

from __future__ import annotations

import json
import time
from typing import Any, Literal, Optional

from pydantic import BaseModel

from app.config import get_settings
from app.db.queries import search_doc_chunks
from app.services.gemini import embed_text, image_part, llm
from app.state import KisanState


class DoctorDiagnosis(BaseModel):
    image_clear: bool = True
    likely_issue: str
    confidence: Literal["low", "medium", "high"] = "low"
    next_step: str
    ask_retake_reason: Optional[str] = None


def _build_history_block(history: Optional[list[dict[str, Any]]]) -> str:
    turns = list(history or [])[-5:]
    if not turns:
        return ""
    lines: list[str] = []
    for t in turns:
        if not isinstance(t, dict):
            continue
        h = str(t.get("human") or "").strip()[:180]
        a = str(t.get("ai") or "").strip()[:220]
        if h or a:
            lines.append(f"Human: {h}\nAI: {a}")
    if not lines:
        return ""
    return "Recent conversation (last turns, use for symptom/crop context):\n" + "\n---\n".join(lines) + "\n\n"


def _build_profile_block(profile: dict[str, Any], crop: str) -> str:
    parts = [f"crop={crop}"]
    for key in ("district", "soil", "water", "sowing_date"):
        val = profile.get(key)
        if val not in (None, ""):
            parts.append(f"{key}={val}")
    return "Farm profile: " + ", ".join(parts) + "\n"


def _build_weather_block(weather: Optional[dict[str, Any]]) -> str:
    if not isinstance(weather, dict) or not weather.get("ok"):
        return ""
    fd = weather.get("focus_day") or {}
    flags = weather.get("advice_flags") or {}
    bits: list[str] = []
    if fd.get("high_c") is not None:
        bits.append(f"high={fd['high_c']}C")
    if fd.get("rain_mm") is not None:
        bits.append(f"rain={fd['rain_mm']}mm")
    if fd.get("rain_chance_pct") is not None:
        bits.append(f"rain_chance={fd['rain_chance_pct']}%")
    if fd.get("humidity_avg_pct") is not None:
        bits.append(f"humidity={fd['humidity_avg_pct']}%")
    active_flags = [k for k, v in flags.items() if v]
    if active_flags:
        bits.append(f"flags={','.join(active_flags)}")
    if not bits:
        return ""
    loc = weather.get("location") or "farm"
    return f"Weather context ({loc}): " + ", ".join(bits) + "\n"


async def doctor_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    photo_bytes = state.get("photo_bytes")
    photo_mime = state.get("photo_mime") or "image/jpeg"
    transcript = state.get("transcript") or ""
    profile = state.get("profile") or {}
    crop = state.get("extracted_crop") or profile.get("crop") or "unknown"

    settings = get_settings()
    vision_model = (settings.GEMINI_VISION_MODEL or settings.GEMINI_MODEL or "gemini").strip()
    error_msg: Optional[str] = None
    result: Optional[dict[str, Any]] = None
    sources: list[dict[str, Any]] = []

    if not photo_bytes:
        recent_history = (state.get("history") or [])[-3:]
        had_recent_doctor = any(
            isinstance(turn, dict) and "doctor" in (turn.get("agents") or [])
            for turn in recent_history
        )
        if had_recent_doctor:
            result = {
                "ok": True,
                "followup_on_previous_diagnosis": True,
                "image_clear": True,
                "likely_issue": "previous_diagnosis_followup",
                "confidence": "medium",
                "next_step": (
                    "Answer the follow-up safely using the prior diagnosis in conversation_history; "
                    "never give pesticide dosages and advise checking with an Agriculture Officer or KVK."
                ),
            }
        else:
            result = {
                "ok": False,
                "reason": "missing_photo",
                "message_en": "Please attach a clear close-up photo of the affected leaf or plant.",
            }
    else:
        try:
            history_block = _build_history_block(state.get("history"))
            profile_block = _build_profile_block(profile, str(crop))
            weather_block = _build_weather_block(state.get("weather_result"))
            prompt = (
                "You are a careful agricultural crop diagnostician helping Indian farmers.\n"
                "Inspect the attached crop photo carefully, taking into account recent conversation, "
                "farm profile, and weather context (e.g., high humidity raises fungal/blight risk; "
                "high heat raises physiological stress).\n"
                "RULES:\n"
                "1. If the photo is blurry, dark, too far away, or does not show a plant clearly, "
                "set image_clear=false and explain briefly what clearer photo to retake.\n"
                "2. Otherwise give the likely problem (pest/disease/nutrient stress), confidence (low/medium/high), "
                "and one safe, practical next step (e.g., scouting, removing severely affected leaves, "
                "consulting the local Krishi Vigyan Kendra / Agriculture Officer).\n"
                "3. NEVER provide any pesticide/fungicide/insecticide dosage, ml/liter, or g/acre numbers.\n\n"
                f"{history_block}"
                f"{profile_block}"
                f"{weather_block}"
                f"Farmer note: {transcript}\n"
            )
            raw = await llm(
                [prompt, image_part(photo_bytes, mime_type=photo_mime)],
                schema=DoctorDiagnosis,
                model=vision_model,
            )
            parsed = DoctorDiagnosis.model_validate(json.loads(raw))
            result = {"ok": True, **parsed.model_dump()}

            # Enrich clear diagnosis with grounded non-chemical management tips from verified doc_chunks.
            if (
                parsed.image_clear
                and parsed.likely_issue
                and settings.GEMINI_API_KEY
                and settings.GEMINI_EMBED_MODEL
            ):
                try:
                    rag_q = f"{crop} {parsed.likely_issue} management nutrition disease"
                    q_vec = await embed_text(rag_q)
                    hits = await search_doc_chunks(
                        q_vec,
                        limit=2,
                        min_similarity=0.40,
                        verified_only=True,
                        query_text=f"{crop} {parsed.likely_issue}",
                    )
                    if hits:
                        result["advisory_notes"] = [
                            {
                                "title": (h.get("title") or "Advisory").strip(),
                                "snippet": (h.get("content") or "").strip()[:320],
                                "source_url": (h.get("source_url") or "").strip(),
                            }
                            for h in hits[:2]
                        ]
                        seen_urls: set[str] = set()
                        for h in hits[:2]:
                            u = (h.get("source_url") or "").strip()
                            if u and u not in seen_urls:
                                seen_urls.add(u)
                                sources.append(
                                    {
                                        "url": u,
                                        "title": (h.get("title") or "Verified Advisory").strip(),
                                        "trusted": True,
                                        "source_type": "doc_cache",
                                    }
                                )
                except Exception as rag_exc:
                    errors.append(f"doctor_rag: {rag_exc}")
        except Exception as exc:
            error_msg = str(exc)
            errors.append(f"doctor: {error_msg}")
            result = {"ok": False, "reason": "service_error", "message_en": error_msg}

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append(
        {"step": "doctor", "model": vision_model, "latency_ms": latency, "error": error_msg}
    )
    agents_run.append("doctor")

    out: dict[str, Any] = {
        "doctor_result": result,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
    if sources:
        out["sources"] = list(state.get("sources") or []) + sources
    return out
