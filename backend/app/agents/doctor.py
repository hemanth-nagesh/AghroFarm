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
from app.services.gemini import image_part, llm
from app.state import KisanState


class DoctorDiagnosis(BaseModel):
    image_clear: bool = True
    likely_issue: str
    confidence: Literal["low", "medium", "high"] = "low"
    next_step: str
    ask_retake_reason: Optional[str] = None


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

    if not photo_bytes:
        result = {
            "ok": False,
            "reason": "missing_photo",
            "message_en": "Please attach a clear close-up photo of the affected leaf or plant.",
        }
    else:
        try:
            prompt = (
                "You are a careful agricultural crop diagnostician helping Indian farmers.\n"
                "Inspect the attached crop photo.\n"
                "RULES:\n"
                "1. If the photo is blurry, dark, too far away, or does not show a plant clearly, "
                "set image_clear=false and explain briefly what clearer photo to retake.\n"
                "2. Otherwise give the likely problem (pest/disease/nutrient stress), confidence (low/medium/high), "
                "and one safe, practical next step (e.g., scouting, removing severely affected leaves, "
                "consulting the local Krishi Vigyan Kendra / Agriculture Officer).\n"
                "3. NEVER provide any pesticide/fungicide/insecticide dosage, ml/liter, or g/acre numbers.\n\n"
                f"Crop hint: {crop}\n"
                f"Farmer note: {transcript}\n"
            )
            raw = await llm(
                [prompt, image_part(photo_bytes, mime_type=photo_mime)],
                schema=DoctorDiagnosis,
                model=vision_model,
            )
            parsed = DoctorDiagnosis.model_validate(json.loads(raw))
            result = {"ok": True, **parsed.model_dump()}
        except Exception as exc:
            error_msg = str(exc)
            errors.append(f"doctor: {error_msg}")
            result = {"ok": False, "reason": "service_error", "message_en": error_msg}

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append(
        {"step": "doctor", "model": vision_model, "latency_ms": latency, "error": error_msg}
    )
    agents_run.append("doctor")

    return {
        "doctor_result": result,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
