"""Safety check node: verifies fertilizer and weather numbers, and blocks web/doctor pesticide dosages."""

from __future__ import annotations

import re
import time
from typing import Any

from typing import Optional

from app.state import KisanState
from app.utils.telugu_numbers import format_weather_te, strip_audio_tags, words_to_digits_te

# Matches numbers associated with weight/volume dose units in English, Telugu, or Kannada
DOSE_NUMBER_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:కి\.?గ్రా\.?|కిలోలు|కిలో(?!మీటర్)|గ్రాములు|గ్రా\.?|మి\.?లీ\.?|మిల్లీలీటర్|లీటర్|లీటర్లు|లీటరు|ಮಿ\.?ಲೀ\.?|ಲೀಟರ್‌ಗೆ|ಲೀಟರ್|ಕಿಲೋ|ಕೆ\.?ಜಿ\.?|ಗ್ರಾಂ|(?:kg|kgs|grams?|g|ml|l|litres?|liters?)(?![a-z]))",
    flags=re.IGNORECASE,
)

# Matches numbers associated with weather units in English or Telugu
WEATHER_NUMBER_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:°\s*c|డిగ్రీ|డిగ్రీల|మి\.?మీ\.?|మిల్లీమీటర్|mm|%|శాతం|కి\.?మీ\.?|కిలోమీటర్|km/?h|kmph)",
    flags=re.IGNORECASE,
)

_WEB_UNIT_PATTERN = (
    r"(?:(?:ml|m\.?l\.?|litres?|liters?|litr|kg|kgs|grams?|packets?|spoons?)(?![a-z])"
    r"|లీటరుకు|లీటర్లు|లీటరు|లీటర్|మి\.?లీ\.?|ಲೀಟರ್‌ಗೆ|ಲೀಟರ್|ಮಿ\.?ಲೀ\.?"
    r"|కిలోలు|కిలోకు|కిలో|కి\.?గ్రా\.?|ಕಿಲೋ|ಕೆ\.?ಜಿ\.?|గ్రాములు|గ్రా\.?|ಗ್ರಾಂ"
    r"|ప్యాకెట్లు|ప్యాకెట్|ಪ್ಯಾಕೆಟ್|చెంచా|చెంచాలు|ಚಮಚ)"
)
_PER_UNIT_PATTERN = r"(?:per|/|ఒక|కు|కి|ಗೆ|చొప్పున|ప్రతి|ಪ್ರತಿ)"

# Catches e.g. "5 ml per litre", "200 g/acre", "2 packets per acre", "5 మి.లీ. లీటరుకు"
WEB_DOSAGE_NUM_RE = re.compile(
    rf"(\d+(?:\.\d+)?)\s*{_WEB_UNIT_PATTERN}(?:\s*{_PER_UNIT_PATTERN})?",
    flags=re.IGNORECASE,
)
# Catches Indic unit-first phrasing e.g. "లీటరుకు 2 మి.లీ.", "ఎకరాకు 2 ప్యాకెట్లు", "ಲೀಟರ್‌ಗೆ 2 ಮಿ.ಲೀ"
WEB_DOSAGE_PER_UNIT_RE = re.compile(
    rf"(?:లీటరుకు|లీటర్‌?కి|ఎకరాకు|ఎకరాకి|ಲೀಟರ್‌?ಗೆ|ಎಕರೆಗೆ|per\s+(?:litre|liter|acre))\s*(?:\d+(?:\.\d+)?)\s*{_WEB_UNIT_PATTERN}?",
    flags=re.IGNORECASE,
)
# Catches tank-mix / mixing ratio instructions
WEB_TANK_MIX_RE = re.compile(
    r"(?:tank[-\s]?mix|mix(?:ing)?\s+ratio|ట్యాంక్\s*మిక్స్|ಮಿಶ್ರಣ\s*ಮಾಡಿ)"
    r"|(?:mix|కలిపి|మిక్స్|ಮಿಶ್ರಣ).{0,25}\b\d+\s*:\s*\d+\b"
    r"|\b\d+\s*:\s*\d+\b.{0,25}(?:ratio|mix|కలిపి|ಮಿಶ್ರಣ)",
    flags=re.IGNORECASE,
)

PESTICIDE_TERMS = (
    "పురుగుమందు",
    "క్రిమిసంహారక",
    "తెగులు మందు",
    "మందు",
    "ఫంగిసైడ్",
    "స్ప్రే",
    "పిచికారీ",
    "మోతాదు",
    "ಔಷಧಿ",
    "ಮದ್ದು",
    "ಸಿಂಪಡಣೆ",
    "ಪ್ರಮಾಣ",
    "pesticide",
    "insecticide",
    "fungicide",
    "herbicide",
    "chemical",
    "medicine",
    "spray",
    "tank mix",
    "tank-mix",
)

FERTILIZER_TERMS = (
    "ఎరువు",
    "యూరియా",
    "డిఏపి",
    "పొటాష్",
    "fertilizer",
    "fertiliser",
    "urea",
    "dap",
    "potash",
    "npk",
)

SAFE_MSG_TE = (
    "భద్రతా తనిఖీలో ధృవీకరించని మందు లేదా ఎరువు మోతాదు కనిపించింది. "
    "దయచేసి ఖచ్చితమైన మోతాదు కోసం మీ సమీప వ్యవసాయ అధికారి లేదా కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి."
)

SAFE_MSG_KN = (
    "ಸುರಕ್ಷತಾ ಪರಿಶೀಲನೆಯಲ್ಲಿ ದೃಢೀಕರಿಸದ ಔಷಧ ಅಥವಾ ಗೊಬ್ಬರದ ಪ್ರಮಾಣ ಕಂಡುಬಂದಿದೆ. "
    "ದಯವಿಟ್ಟು ನಿಖರವಾದ ಪ್ರಮಾಣಕ್ಕಾಗಿ ನಿಮ್ಮ ಸಮೀಪದ ಕೃಷಿ ಅಧಿಕಾರಿ ಅಥವಾ ಕೃಷಿ ವಿಜ್ಞಾನ ಕೇಂದ್ರವನ್ನು (KVK) ಸಂಪರ್ಕಿಸಿ."
)


def detect_safe_fallback_msg(transcript: str = "", display_te: str = "") -> str:
    """Return deterministic safe message in Kannada if the text is primarily Kannada, else Telugu."""
    sample = f"{transcript or ''} {display_te or ''}"
    kn_count = len(re.findall(r"[\u0C80-\u0CFF]", sample))
    te_count = len(re.findall(r"[\u0C00-\u0C7F]", sample))
    if kn_count > 0 and kn_count >= te_count:
        return SAFE_MSG_KN
    return SAFE_MSG_TE


def _allowed_fertilizer_numbers(fert: dict[str, Any] | None) -> set[float]:
    allowed: set[float] = set()
    if not fert or not fert.get("ok"):
        return allowed
    if fert.get("acres") is not None:
        allowed.add(round(float(fert["acres"]), 2))
    if fert.get("inferred_das") is not None:
        allowed.add(round(float(fert["inferred_das"]), 2))
    for bucket in ("per_acre", "total"):
        vals = fert.get(bucket) or {}
        for v in vals.values():
            if v is not None:
                allowed.add(round(float(v), 2))
    bags = fert.get("bags") or {}
    if isinstance(bags, dict):
        for bucket in ("per_acre", "total"):
            bvals = bags.get(bucket) or {}
            if isinstance(bvals, dict):
                for v in bvals.values():
                    if v is not None:
                        allowed.add(round(float(v), 2))
    return allowed


def _allowed_weather_numbers(weather: dict[str, Any] | None) -> set[float]:
    allowed: set[float] = set()
    if not weather or not weather.get("ok"):
        return allowed

    def _add(val: Any) -> None:
        if val is not None:
            try:
                allowed.add(round(float(val), 1))
            except (TypeError, ValueError):
                pass

    cur = weather.get("current") or {}
    for k in ("temp_c", "feels_like_c", "humidity_pct", "rain_mm", "wind_kmh"):
        _add(cur.get(k))

    rs = weather.get("range_summary") or {}
    for k in (
        "total_rain_mm",
        "rainy_days_count",
        "peak_rain_mm",
        "peak_rain_chance_pct",
        "temp_max_c",
        "temp_min_c",
        "max_wind_kmh",
    ):
        _add(rs.get(k))

    days = list(weather.get("focus_days") or [])
    if weather.get("focus_day"):
        days.append(weather["focus_day"])
    for d in days:
        for k in (
            "rain_mm",
            "high_c",
            "low_c",
            "max_wind_kmh",
            "max_gust_kmh",
            "rain_chance_pct",
            "humidity_avg_pct",
            "feels_like_max_c",
        ):
            _add(d.get(k))
    return allowed


def validate_weather_numbers(display_te: str, weather_result: dict[str, Any] | None) -> list[str]:
    """Return violations if weather-unit numbers in display_te don't match weather_result."""
    if not weather_result or not weather_result.get("ok"):
        return []
    allowed = _allowed_weather_numbers(weather_result)
    violations: list[str] = []
    for m in WEATHER_NUMBER_RE.finditer(display_te or ""):
        num = float(m.group(1))
        if not any(abs(num - a) <= 0.5 for a in allowed):
            violations.append(f"Ungrounded weather number detected: {m.group(0)}")
    return violations


def _text_variants(text: str, *, strip_tags: bool = False) -> list[str]:
    """Return the text plus a digits-form (Telugu number words converted) so word-form numbers are checked too."""
    base = strip_audio_tags(text) if strip_tags else (text or "")
    variants = [base]
    as_digits = words_to_digits_te(base)
    if as_digits != base:
        variants.append(as_digits)
    return variants


def validate_weather_numbers_all(
    display_te: str,
    weather_result: dict[str, Any] | None,
    speech_te: Optional[str] = None,
) -> list[str]:
    """Check weather numbers in display_te AND speech_te, including numbers spelled as Telugu words."""
    violations: list[str] = []
    texts = _text_variants(display_te)
    if speech_te:
        texts += _text_variants(speech_te, strip_tags=True)
    for t in texts:
        for v in validate_weather_numbers(t, weather_result):
            if v not in violations:
                violations.append(v)
    return violations


def _has_near_keyword(text_l: str, start: int, end: int, keywords: tuple[str, ...], window: int = 80) -> bool:
    lo = max(0, start - window)
    hi = min(len(text_l), end + window)
    snippet = text_l[lo:hi]
    return any(k in snippet for k in keywords)


def validate_web_dosage_safety(display_te: str, web_result: dict[str, Any] | None) -> list[str]:
    """Block pesticide/medicine dosage quantities and tank-mix ratios in web-sourced replies."""
    if not web_result:
        return []
    text = display_te or ""
    text_l = text.lower()
    topic = (web_result.get("topic") or "").lower()
    is_medicine = topic == "medicine"
    violations: list[str] = []

    if is_medicine and WEB_TANK_MIX_RE.search(text):
        violations.append("Tank-mix or mixing ratio is prohibited in web-sourced medicine guidance.")
    elif WEB_TANK_MIX_RE.search(text) and any(k in text_l for k in PESTICIDE_TERMS):
        violations.append("Tank-mix or mixing ratio is prohibited near pesticide terms.")

    for m in WEB_DOSAGE_PER_UNIT_RE.finditer(text):
        if is_medicine or _has_near_keyword(text_l, m.start(), m.end(), PESTICIDE_TERMS):
            violations.append(f"Web-sourced per-unit dosage prohibited: {m.group(0)}")

    for m in WEB_DOSAGE_NUM_RE.finditer(text):
        if is_medicine or _has_near_keyword(text_l, m.start(), m.end(), PESTICIDE_TERMS):
            violations.append(f"Web-sourced dosage number prohibited: {m.group(0)}")

    return violations


def validate_answer_safety(
    display_te: str,
    fertilizer_result: dict[str, Any] | None,
    doctor_result: dict[str, Any] | None,
    intents: list[str] | None = None,
    web_result: dict[str, Any] | None = None,
    speech_te: Optional[str] = None,
) -> tuple[bool, list[str]]:
    """Return (passed, violations). Rejects ungrounded doses, doctor/web pesticide quantities, and tank-mix ratios.

    Checks display_te and (when given) speech_te, both as written and with Telugu number words
    converted to digits, so a hallucinated dose cannot hide in spoken-word form.
    """
    texts = _text_variants(display_te)
    if speech_te:
        texts += _text_variants(speech_te, strip_tags=True)
    violations: list[str] = []
    for t in dict.fromkeys(texts):  # de-dupe, keep order
        for v in _validate_single_text(t, fertilizer_result, doctor_result, intents, web_result):
            if v not in violations:
                violations.append(v)
    return len(violations) == 0, violations


def _validate_single_text(
    display_te: str,
    fertilizer_result: dict[str, Any] | None,
    doctor_result: dict[str, Any] | None,
    intents: list[str] | None,
    web_result: dict[str, Any] | None,
) -> list[str]:
    violations: list[str] = []
    text = display_te or ""
    text_l = text.lower()
    allowed_nums = _allowed_fertilizer_numbers(fertilizer_result)
    eff_intents = set(intents or [])

    web_topic = ((web_result or {}).get("topic") or "").lower()
    is_non_med_web_only = bool(
        web_result
        and web_topic in {"price", "scheme", "alert", "general"}
        and not fertilizer_result
        and not doctor_result
        and "fertilizer" not in eff_intents
        and "doctor" not in eff_intents
    )

    # 1. Any dose quantity mentioned when fertilizer/doctor/medicine context applies must match allowed values
    found_matches = list(DOSE_NUMBER_RE.finditer(text))
    found_doses = [float(m.group(1)) for m in found_matches]
    if found_doses:
        if is_non_med_web_only:
            # Allow harmless weights like "100 kg" in mandi price or scheme replies,
            # while still blocking ungrounded fertilizer/pesticide numbers.
            for m in found_matches:
                if _has_near_keyword(text_l, m.start(), m.end(), FERTILIZER_TERMS):
                    violations.append(f"Ungrounded fertilizer quantity in web reply: {m.group(0)}")
        elif not fertilizer_result or not fertilizer_result.get("ok"):
            violations.append(f"Dose quantities found without verified fertilizer lookup: {found_doses}")
        else:
            for num in found_doses:
                if not any(abs(num - a) <= 0.1 for a in allowed_nums):
                    violations.append(f"Ungrounded fertilizer quantity detected: {num}")

    # 2. Never allow pesticide doses from crop doctor replies
    if doctor_result and found_doses and any(t in text_l for t in PESTICIDE_TERMS):
        violations.append("Pesticide/spray dosage is prohibited in crop doctor guidance.")

    # 3. Never allow pesticide/medicine dosages or tank-mix ratios from web results
    if web_result:
        violations.extend(validate_web_dosage_safety(text, web_result))

    return violations


async def safety_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])

    display_te = state.get("display_te") or ""
    speech_te = state.get("speech_te") or display_te
    transcript = state.get("transcript") or ""
    fert = state.get("fertilizer_result")
    doc = state.get("doctor_result")
    weather = state.get("weather_result")
    web = state.get("web_result")
    intents = state.get("intents") or []

    passed, violations = validate_answer_safety(
        display_te, fert, doc, intents, web_result=web, speech_te=speech_te
    )
    weather_violations = validate_weather_numbers_all(display_te, weather, speech_te)

    if not passed:
        # Replace unsafe output with a deterministic Telugu/Kannada refusal
        safe_msg = detect_safe_fallback_msg(transcript, display_te)
        display_te = safe_msg
        speech_te = safe_msg
    elif weather_violations:
        violations.extend(weather_violations)
        weather_only = bool(
            weather and weather.get("ok") and not fert and not doc and not web and not state.get("crop_result")
        )
        if weather_only:
            # Replace mismatched weather reply with exact deterministic Telugu output
            display_te, speech_te = format_weather_te(weather)
        else:
            # Mixed-intent reply: rebuild BOTH display and speech from grounded agent results
            # (never keep the ungrounded number in either channel).
            from app.agents.writer import deterministic_fallback_te

            display_te, speech_te = deterministic_fallback_te(state)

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
