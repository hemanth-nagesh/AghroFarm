"""Router agent: deterministic Telugu/English keyword rules first, then Gemini JSON schema."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.config import get_settings
from app.services.gemini import llm
from app.state import KisanState

Intent = Literal["weather", "fertilizer", "crop", "doctor", "general"]

# Canonical crop & stage normalization (Telugu + English + common transliterations)
CROP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "paddy": ("వరి", "ధాన్యం", "వడ్లు", "paddy", "rice", "vari", "dhan"),
    "cotton": ("పత్తి", "cotton", "patti", "kapas"),
    "chilli": ("మిరప", "మిర్చి", "chilli", "chili", "mirapa", "mirchi"),
    "maize": ("మొక్కజొన్న", "maize", "corn", "mokkajonna"),
    "groundnut": ("వేరుశెనగ", "వేరుశనగ", "పల్లీ", "groundnut", "peanut", "verusenaga"),
    "redgram": ("కంది", "కందులు", "redgram", "red gram", "tur", "kandi"),
    "millets": ("సజ్జ", "జొన్న", "రాగి", "చిరుధాన్యాలు", "millet", "jowar", "bajra", "ragi"),
    "turmeric": ("పసుపు", "turmeric", "pasupu"),
    "sugarcane": ("చెరుకు", "sugarcane", "cheruku"),
    "tomato": ("టమాట", "టొమాటో", "tomato"),
}

STAGE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "basal": ("దుక్కి", "దుక్కిలో", "విత్తే", "నాటే", "నాటు", "మొదటి", "ఆఖరి దుక్కి", "basal", "sowing", "planting", "transplanting"),
    "tillering": ("పిలక", "పిలకలు", "పిలక దశ", "tillering", "pilaka"),
    "panicle_initiation": ("చిరుపొట్ట", "పొట్ట", "కంకి", "panicle", "booting", "potta"),
    "vegetative": ("పెరుగుదల", "శాఖీయ", "vegetative", "growth"),
    "flowering": ("పూత", "పువ్వు", "కాయ", "బొడ్డు", "flowering", "boll", "square", "pootha"),
}

WEATHER_KEYWORDS = (
    "వర్షం", "వాన", "వాతావరణం", "ఎండ", "గాలి", "ఉష్ణోగ్రత", "వేడి", "చలి", "తుఫాను", "మేఘం", "మేఘాలు",
    "rain", "weather", "forecast", "temperature", "wind", "storm", "cloudy", "varsham", "vaana",
)

FERTILIZER_KEYWORDS = (
    "ఎరువు", "ఎరువులు", "యూరియా", "డిఏపి", "డి.ఎ.పి", "పొటాష్", "సూపర్", "కాంప్లెక్స్",
    "మోతాదు", "ఎంత వేయాలి", "నత్రజని", "భాస్వరం",
    "fertilizer", "fertiliser", "urea", "dap", "potash", "mop", "ssp", "npk", "dose", "dosage", "eruvu",
)

CROP_ADVISOR_KEYWORDS = (
    "ఏ పంట", "ఏపంట", "పంట వేయాలి", "పంట సాగు", "మంచి పంట", "సూచించు", "సలహా", "విత్తుకోవాలి", "ఎంచుకోవాలి",
    "which crop", "what crop", "best crop", "suggest crop", "recommend crop", "crop selection", "sow", "plant next",
)

DOCTOR_KEYWORDS = (
    "పురుగు", "తెగులు", "రోగం", "మచ్చ", "మచ్చలు", "పసుపు", "ఎండిపో", "కుళ్లి", "ఆకు", "ఆకులు", "ముడుత",
    "pest", "disease", "spot", "blight", "yellowing", "wilt", "leaf", "leaves", "fungus", "insect", "photo", "image",
    "purugu", "tegulu", "machalu",
)

SOIL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "black": ("నల్ల", "నల్లరేగడి", "రేగడి", "black", "regur"),
    "red": ("ఎర్ర", "చెల్క", "చల్క", "red", "chalka"),
    "loam": ("ఒండ్రు", "గోధుమ", "loam", "alluvial"),
    "clay": ("బంక", "బంకమన్ను", "clay"),
    "sandy": ("ఇసుక", "sandy"),
}

WATER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "high": ("కాలువ", "బోరు", "చెరువు", "నీటి వసతి ఎక్కువ", "canal", "borewell", "irrigated"),
    "low": ("వర్షాధారం", "తక్కువ నీరు", "rainfed", "low water"),
}

SEASON_KEYWORDS: dict[str, tuple[str, ...]] = {
    "kharif": ("ఖరీఫ్", "వానాకాలం", "kharif", "monsoon"),
    "rabi": ("రబీ", "యాసంగి", "rabi", "winter"),
    "summer": ("వేసవి", "ఎండాకాలం", "summer", "zaid"),
}


class RouteDecision(BaseModel):
    intents: list[Intent] = Field(default_factory=lambda: ["general"])
    crop: Optional[str] = None
    stage: Optional[str] = None
    acres: Optional[float] = None
    soil: Optional[str] = None
    water: Optional[str] = None
    season: Optional[str] = None
    timeframe: Optional[Literal["today", "tomorrow", "5day"]] = None


def _has_any(text_l: str, keywords: tuple[str, ...]) -> bool:
    for kw in keywords:
        if kw.isascii():
            if re.search(rf"\b{re.escape(kw)}\b", text_l):
                return True
        else:
            if kw in text_l:
                return True
    return False


def _match_map(text_l: str, mapping: dict[str, tuple[str, ...]]) -> Optional[str]:
    for canonical, kws in mapping.items():
        if _has_any(text_l, kws):
            return canonical
    return None


def _extract_acres(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:ఎకర|ఎకరాలు|ఎకరా|acres?|ac\.?)", text, flags=re.IGNORECASE)
    if m:
        return float(m.group(1))
    # Common Telugu number words before ఎకర
    word_nums = {
        "అర": 0.5,
        "ఒక": 1.0,
        "రెండు": 2.0,
        "మూడు": 3.0,
        "నాలుగు": 4.0,
        "ఐదు": 5.0,
        "ఆరు": 6.0,
        "ఏడు": 7.0,
        "ఎనిమిది": 8.0,
        "తొమ్మిది": 9.0,
        "పది": 10.0,
    }
    for word, val in word_nums.items():
        if re.search(rf"{word}\s*ఎకర", text):
            return val
    return None


def _extract_timeframe(text_l: str) -> str:
    if any(k in text_l for k in ("రేపు", "రేపటి", "tomorrow", "repu")):
        return "tomorrow"
    if any(k in text_l for k in ("ఈరోజు", "నేడు", "ఇవాళ", "today", "eeroju")):
        return "today"
    if any(k in text_l for k in ("వచ్చే", "5 రోజు", "ఐదు రోజు", "వారం", "5 day", "five day", "week")):
        return "5day"
    return "tomorrow"


def route_by_rules(transcript: str, *, has_photo: bool = False) -> dict[str, Any]:
    """Fast deterministic router using Telugu and English keyword rules."""
    text = (transcript or "").strip()
    text_l = text.lower()
    intents: list[str] = []

    if has_photo or _has_any(text_l, DOCTOR_KEYWORDS):
        intents.append("doctor")
    if _has_any(text_l, WEATHER_KEYWORDS):
        intents.append("weather")
    if _has_any(text_l, FERTILIZER_KEYWORDS):
        intents.append("fertilizer")
    if _has_any(text_l, CROP_ADVISOR_KEYWORDS):
        intents.append("crop")

    # Avoid false positive "weather" vs "doctor" only when pure crop question? Keep multi-intent if user asks both.
    # Avoid routing "ఏ పంట వేయాలి" as fertilizer just in case.
    return {
        "intents": intents,
        "crop": _match_map(text_l, CROP_KEYWORDS),
        "stage": _match_map(text_l, STAGE_KEYWORDS),
        "acres": _extract_acres(text),
        "soil": _match_map(text_l, SOIL_KEYWORDS),
        "water": _match_map(text_l, WATER_KEYWORDS),
        "season": _match_map(text_l, SEASON_KEYWORDS),
        "timeframe": _extract_timeframe(text_l),
    }


async def router_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    transcript = state.get("transcript") or ""
    has_photo = bool(state.get("photo_bytes"))
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])

    decision = route_by_rules(transcript, has_photo=has_photo)
    router_source = "rules"
    model_used = "keyword_rules"
    error_msg: Optional[str] = None

    # Fall back to Gemini structured JSON only when keyword rules matched nothing
    if not decision["intents"] and transcript.strip():
        settings = get_settings()
        router_source = "gemini"
        model_used = settings.GEMINI_MODEL or "gemini"
        try:
            prompt = (
                "You are routing a farmer's question (often in Telugu) to agricultural agents.\n"
                "Choose one or more intents from: weather, fertilizer, crop, doctor, general.\n"
                "- weather: rain, temperature, wind, forecast.\n"
                "- fertilizer: urea, DAP, potash, NPK, dose, quantity per acre.\n"
                "- crop: which crop to grow/sow, crop suitability/recommendation.\n"
                "- doctor: pest, disease, leaf spots, yellowing, crop photo diagnosis.\n"
                "- general: greeting or anything else.\n"
                f"Has photo attached: {has_photo}\n"
                f"Question: {transcript}"
            )
            raw = await llm(prompt, schema=RouteDecision)
            parsed = RouteDecision.model_validate(json.loads(raw))
            decision["intents"] = list(dict.fromkeys(parsed.intents)) or ["general"]
            decision["crop"] = decision["crop"] or parsed.crop
            decision["stage"] = decision["stage"] or parsed.stage
            decision["acres"] = decision["acres"] or parsed.acres
            decision["soil"] = decision["soil"] or parsed.soil
            decision["water"] = decision["water"] or parsed.water
            decision["season"] = decision["season"] or parsed.season
            if parsed.timeframe:
                decision["timeframe"] = parsed.timeframe
        except Exception as exc:
            error_msg = str(exc)
            decision["intents"] = ["general"]
    elif not decision["intents"]:
        decision["intents"] = ["general"]

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "router", "model": model_used, "latency_ms": latency, "error": error_msg})
    agents_run.append("router")

    return {
        "intents": decision["intents"],
        "router_source": router_source,
        "extracted_crop": decision["crop"],
        "extracted_stage": decision["stage"],
        "extracted_acres": decision["acres"],
        "extracted_soil": decision["soil"],
        "extracted_water": decision["water"],
        "extracted_season": decision["season"],
        "timeframe": decision["timeframe"],
        "agents_run": agents_run,
        "traces": traces,
    }
