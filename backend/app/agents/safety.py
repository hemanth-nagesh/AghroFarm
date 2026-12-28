"""Safety check node: verifies fertilizer doses come strictly from dose_table & blocks pesticide doses."""

from __future__ import annotations

import re
import time
from typing import Any

from app.state import KisanState

# Matches numbers associated with weight/volume dose units in English or Telugu
DOSE_NUMBER_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:కి\.?గ్రా\.?|కిలోలు|కిలో|గ్రాములు|గ్రా\.?|మి\.?లీ\.?|లీటర్|లీటర్లు|kg|kgs|grams?|g|ml|l|litres?|liters?)",
    flags=re.IGNORECASE,
)

PESTICIDE_TERMS = (
    "పురుగుమందు",
    "క్రిమిసంహారక",
    "తెగులు మందు",
    "పిచికారీ",
    "pesticide",
    "insecticide",
    "fungicide",
    "herbicide",
    "spray",
)


def _allowed_fertilizer_numbers(fert: dict[str, Any] | None) -> set[float]:
    allowed: set[float] = set()
    if not fert or not fert.get("ok"):
        return allowed
    if fert.get("acres") is not None:
        allowed.add(round(float(fert["acres"]), 2))
    for bucket in ("per_acre", "total"):
        vals = fert.get(bucket) or {}
        for v in vals.values():
            if v is not None:
                allowed.add(round(float(v), 2))
    return allowed


def validate_answer_safety(
    display_te: str,
    fertilizer_result: dict[str, Any] | None,
    doctor_result: dict[str, Any] | None,
    intents: list[str] | None = None,
) -> tuple[bool, list[str]]:
    """Return (passed, violations). Rejects ungrounded doses or pesticide quantities."""
    violations: list[str] = []
    text = display_te or ""
    text_l = text.lower()
    allowed_nums = _allowed_fertilizer_numbers(fertilizer_result)

    # 1. Any dose quantity mentioned when fertilizer agent ran must match allowed values
    found_doses = [float(m.group(1)) for m in DOSE_NUMBER_RE.finditer(text)]
    if found_doses:
        if not fertilizer_result or not fertilizer_result.get("ok"):
            violations.append(f"Dose quantities found without verified fertilizer lookup: {found_doses}")
        else:
            for num in found_doses:
                if not any(abs(num - a) <= 0.1 for a in allowed_nums):
                    violations.append(f"Ungrounded fertilizer quantity detected: {num}")

    # 2. Never allow pesticide doses from crop doctor replies
    if doctor_result and found_doses and any(t in text_l for t in PESTICIDE_TERMS):
        violations.append("Pesticide/spray dosage is prohibited in crop doctor guidance.")

    return len(violations) == 0, violations


async def safety_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])

    display_te = state.get("display_te") or ""
    speech_te = state.get("speech_te") or display_te
    fert = state.get("fertilizer_result")
    doc = state.get("doctor_result")
    intents = state.get("intents") or []

    passed, violations = validate_answer_safety(display_te, fert, doc, intents)

    if not passed:
        # Replace unsafe output with a grounded Telugu refusal / safe fallback
        safe_msg = (
            "భద్రతా తనిఖీలో ధృవీకరించని మందు లేదా ఎరువు మోతాదు కనిపించింది. "
            "దయచేసి ఖచ్చితమైన మోతాదు కోసం మీ సమీప వ్యవసాయ అధికారి లేదా కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి."
        )
        display_te = safe_msg
        speech_te = safe_msg

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append(
        {
            "step": "safety",
            "model": "deterministic_check",
            "latency_ms": latency,
            "error": "; ".join(violations) if violations else None,
        }
    )
    agents_run.append("safety")

    return {
        "display_te": display_te,
        "speech_te": speech_te,
        "safety_passed": passed,
        "safety_notes": violations,
        "agents_run": agents_run,
        "traces": traces,
    }
