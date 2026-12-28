"""Fertilizer agent: plain code lookup against dose_table + area calculation.

Never invents a dose. Asks one Telugu follow-up question when crop or stage is missing.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from app.db.queries import find_doses
from app.state import KisanState

CROP_LABELS_TE = {
    "paddy": "వరి",
    "cotton": "పత్తి",
    "chilli": "మిరప",
    "maize": "మొక్కజొన్న",
    "groundnut": "వేరుశెనగ",
    "redgram": "కంది",
    "millets": "చిరుధాన్యాలు",
}

STAGE_LABELS_TE = {
    "basal": "దుక్కి (basal)",
    "tillering": "పిలక దశ (tillering)",
    "panicle_initiation": "చిరుపొట్ట దశ (panicle initiation)",
    "vegetative": "పెరుగుదల దశ (vegetative)",
    "flowering": "పూత దశ (flowering)",
}


def compute_totals_for_area(row: dict[str, Any], acres: float) -> dict[str, Any]:
    """Multiply per-acre NPK quantities by farm area in acres."""
    safe_acres = max(0.1, float(acres))

    def _mul(val: Any) -> Optional[float]:
        if val is None:
            return None
        return round(float(val) * safe_acres, 2)

    return {
        "crop": row["crop"],
        "stage": row["stage"],
        "season": row.get("season"),
        "soil": row.get("soil"),
        "acres": safe_acres,
        "per_acre": {
            "n_kg": float(row["n_kg_acre"]) if row.get("n_kg_acre") is not None else None,
            "p2o5_kg": float(row["p2o5_kg_acre"]) if row.get("p2o5_kg_acre") is not None else None,
            "k2o_kg": float(row["k2o_kg_acre"]) if row.get("k2o_kg_acre") is not None else None,
        },
        "total": {
            "n_kg": _mul(row.get("n_kg_acre")),
            "p2o5_kg": _mul(row.get("p2o5_kg_acre")),
            "k2o_kg": _mul(row.get("k2o_kg_acre")),
        },
        "source_url": row.get("source_url", ""),
        "source_page": row.get("source_page"),
        "reviewed": bool(row.get("reviewed", False)),
    }


def missing_info_followup_te(crop: Optional[str], stage: Optional[str]) -> Optional[str]:
    if not crop and not stage:
        return "దయచేసి మీ పంట పేరు మరియు ప్రస్తుత దశ (ఉదాహరణకు: వరి - పిలక దశ లేదా పత్తి - దుక్కి) చెప్పగలరా?"
    if not crop:
        return "ఈ ఎరువు మోతాదు ఏ పంటకు కావాలి? (ఉదాహరణకు: వరి లేదా పత్తి)"
    if not stage:
        crop_te = CROP_LABELS_TE.get(crop, crop)
        return f"{crop_te} పంట ఇప్పుడు ఏ దశలో ఉంది? (ఉదాహరణకు: దుక్కి, పిలక దశ, లేదా పూత దశ)"
    return None


async def fertilizer_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    profile = state.get("profile") or {}
    crop = state.get("extracted_crop") or profile.get("crop")
    stage = state.get("extracted_stage")
    acres = state.get("extracted_acres") or profile.get("acres") or 1.0
    season = state.get("extracted_season")
    soil = state.get("extracted_soil") or profile.get("soil")

    followup = missing_info_followup_te(crop, stage)
    result: Optional[dict[str, Any]] = None
    error_msg: Optional[str] = None

    if followup:
        result = {"ok": False, "reason": "missing_crop_or_stage", "followup_te": followup}
    else:
        try:
            rows = await find_doses(str(crop), str(stage), season=season, soil=soil)
            if not rows:
                # Fallback lookup ignoring season/soil so we still find base university row if present
                rows = await find_doses(str(crop), str(stage))
            if not rows:
                result = {
                    "ok": False,
                    "reason": "not_in_table",
                    "crop": crop,
                    "stage": stage,
                    "message_en": f"No verified dose row found for crop={crop}, stage={stage}.",
                }
            else:
                best = rows[0]
                calc = compute_totals_for_area(best, float(acres))
                result = {"ok": True, **calc}
        except Exception as exc:
            error_msg = str(exc)
            errors.append(f"fertilizer: {error_msg}")
            result = {"ok": False, "reason": "service_error", "message_en": error_msg}

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "fertilizer", "model": "dose_table_sql", "latency_ms": latency, "error": error_msg})
    agents_run.append("fertilizer")

    update: dict[str, Any] = {
        "fertilizer_result": result,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
    if followup and state.get("intents") == ["fertilizer"]:
        update["followup_question_te"] = followup
    return update
