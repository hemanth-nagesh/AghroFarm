"""Fertilizer agent: plain code lookup against dose_table + area calculation.

Never invents a dose. Asks one Telugu follow-up question when crop or stage is missing.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app.db.queries import find_doses
from app.state import KisanState

IST = ZoneInfo("Asia/Kolkata")
BAG_WEIGHT_KG = 50.0

CROP_LABELS_TE = {
    "paddy": "వరి",
    "cotton": "పత్తి",
    "chilli": "మిరప",
    "maize": "మొక్కజొన్న",
    "groundnut": "వేరుశెనగ",
    "redgram": "కంది",
    "bengalgram": "శనగలు",
    "jowar": "జొన్న",
    "millets": "చిరుధాన్యాలు",
    "sugarcane": "చెరుకు",
    "tomato": "టమాట",
    "onion": "ఉల్లి",
    "sunflower": "పొద్దుతిరుగుడు",
}

STAGE_LABELS_TE = {
    "basal": "దుక్కి (basal)",
    "tillering": "పిలక దశ (tillering)",
    "panicle_initiation": "చిరుపొట్ట దశ (panicle initiation)",
    "vegetative": "పెరుగుదల దశ (vegetative)",
    "flowering": "పూత దశ (flowering)",
}


def compute_fertilizer_bags(
    n_kg: Optional[float],
    p2o5_kg: Optional[float],
    k2o_kg: Optional[float],
    *,
    bag_kg: float = BAG_WEIGHT_KG,
) -> dict[str, Any]:
    """Deterministically convert elemental N/P2O5/K2O (kg) into DAP, Urea, and MOP kg & bag counts.

    Standard Indian FCO grades:
      - DAP (18-46-0): supplies all P2O5 and credits 18% N
      - Urea (46-0-0): supplies remaining N
      - MOP (0-0-60): supplies all K2O
    Default bag weight is 50 kg for all three products.
    """
    n = max(0.0, float(n_kg or 0.0))
    p = max(0.0, float(p2o5_kg or 0.0))
    k = max(0.0, float(k2o_kg or 0.0))
    safe_bag = max(1.0, float(bag_kg))

    dap_kg = round(p / 0.46, 1) if p > 0 else 0.0
    rem_n = max(0.0, n - dap_kg * 0.18)
    urea_kg = round(rem_n / 0.46, 1) if rem_n > 0 else 0.0
    mop_kg = round(k / 0.60, 1) if k > 0 else 0.0

    return {
        "urea_kg": urea_kg,
        "urea_bags": round(urea_kg / safe_bag, 2),
        "dap_kg": dap_kg,
        "dap_bags": round(dap_kg / safe_bag, 2),
        "mop_kg": mop_kg,
        "mop_bags": round(mop_kg / safe_bag, 2),
        "bag_weight_kg": int(safe_bag),
    }


def infer_stage_from_sowing_date(
    crop: Optional[str],
    sowing_date: Any,
    *,
    today: Optional[date] = None,
) -> tuple[Optional[str], Optional[int]]:
    """Infer crop growth stage and Days After Sowing (DAS) from a saved sowing_date."""
    if not crop or not sowing_date:
        return None, None
    try:
        if isinstance(sowing_date, date) and not isinstance(sowing_date, datetime):
            sown = sowing_date
        else:
            sown = date.fromisoformat(str(sowing_date).strip()[:10])
    except (TypeError, ValueError):
        return None, None

    ref = today or datetime.now(IST).date()
    das = (ref - sown).days
    if das < 0 or das > 365:
        return None, None

    c = crop.strip().lower()
    if c in {"redgram", "bengalgram", "groundnut"}:
        return "basal", das
    if c == "paddy":
        if das <= 14:
            return "basal", das
        if das <= 35:
            return "tillering", das
        if das <= 60:
            return "panicle_initiation", das
        return "flowering", das
    if c == "cotton":
        if das <= 15:
            return "basal", das
        if das <= 45:
            return "vegetative", das
        return "flowering", das
    # Default for maize, jowar, millets, chilli, tomato, onion, sunflower, sugarcane
    if das <= 15:
        return "basal", das
    if das <= 45:
        return "vegetative", das
    return "flowering", das


def compute_totals_for_area(row: dict[str, Any], acres: float) -> dict[str, Any]:
    """Multiply per-acre NPK quantities by farm area in acres and add Urea/DAP/MOP bag counts."""
    safe_acres = max(0.1, float(acres))

    def _mul(val: Any) -> Optional[float]:
        if val is None:
            return None
        return round(float(val) * safe_acres, 2)

    per_acre = {
        "n_kg": float(row["n_kg_acre"]) if row.get("n_kg_acre") is not None else None,
        "p2o5_kg": float(row["p2o5_kg_acre"]) if row.get("p2o5_kg_acre") is not None else None,
        "k2o_kg": float(row["k2o_kg_acre"]) if row.get("k2o_kg_acre") is not None else None,
    }
    total = {
        "n_kg": _mul(row.get("n_kg_acre")),
        "p2o5_kg": _mul(row.get("p2o5_kg_acre")),
        "k2o_kg": _mul(row.get("k2o_kg_acre")),
    }

    return {
        "crop": row["crop"],
        "stage": row["stage"],
        "season": row.get("season"),
        "soil": row.get("soil"),
        "acres": safe_acres,
        "per_acre": per_acre,
        "total": total,
        "bags": {
            "per_acre": compute_fertilizer_bags(per_acre["n_kg"], per_acre["p2o5_kg"], per_acre["k2o_kg"]),
            "total": compute_fertilizer_bags(total["n_kg"], total["p2o5_kg"], total["k2o_kg"]),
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
    inferred_das: Optional[int] = None
    stage_inferred = False
    if not stage and crop and profile.get("sowing_date"):
        inferred_stage, das = infer_stage_from_sowing_date(str(crop), profile.get("sowing_date"))
        if inferred_stage:
            stage = inferred_stage
            inferred_das = das
            stage_inferred = True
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
                if stage_inferred:
                    result["inferred_das"] = inferred_das
                    result["stage_inferred_from_sowing_date"] = True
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
