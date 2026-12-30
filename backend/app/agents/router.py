"""Router agent: full dynamic LLM routing (with deterministic keyword fallback)."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.config import get_settings
from app.services.gemini import llm
from app.state import KisanState

IST = ZoneInfo("Asia/Kolkata")
Intent = Literal["weather", "fertilizer", "crop", "doctor", "web_research", "general"]
WebTopic = Literal["price", "scheme", "alert", "medicine", "general"]
Freshness = Literal["today", "this_week", "general"]
Timeframe = Literal["today", "tomorrow", "day_after_tomorrow", "multi_day", "week", "specific_day"]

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

WEB_PRICE_KEYWORDS = (
    "రేటు", "రేట్లు", "ధర", "ధరలు", "మార్కెట్", "మండి", "బజార్", "క్వింటాల్",
    "ಬೆಲೆ", "ಬೆಲೆಗಳು", "ದರ", "ದರಗಳು", "ಮಾರುಕಟ್ಟೆ", "ಮಂಡಿ",
    "price", "prices", "rate", "rates", "market", "mandi", "apmc", "msp", "quintal",
    "retu", "dhara", "bele", "dara",
)

WEB_SCHEME_KEYWORDS = (
    "పథకం", "పథకాలు", "సబ్సిడీ", "రుణం", "బీమా", "పీఎం కిసాన్", "రైతు బంధు", "రైతు భరోసా",
    "ಯೋಜನೆ", "ಯೋಜನೆಗಳು", "ಸಬ್ಸಿಡಿ", "ಸಾಲ", "ವಿಮೆ", "ಪಿಎಂ ಕಿಸಾನ್",
    "subsidy", "scheme", "schemes", "loan", "insurance", "pm-kisan", "pm kisan", "pmfby", "kcc", "grant",
    "pathakam", "yojane",
)

WEB_ALERT_KEYWORDS = (
    "మట్టి పురుగు", "గులాబీ పురుగు", "గులాబీ రంగు పురుగు", "కత్తెర పురుగు", "హెచ్చరిక", "వార్త", "వార్తలు", "కొత్త రకం",
    "ಎಚ್ಚರಿಕೆ", "ಸುದ್ದಿ", "ಹೊಸ ತಳಿ",
    "pink bollworm", "fall armyworm", "armyworm", "outbreak", "alert", "warning", "news", "new variety",
)

WEB_MEDICINE_KEYWORDS = (
    "మందు", "మందులు", "పురుగుమందు", "తెగులు మందు", "ఫంగిసైడ్", "స్ప్రే",
    "ಔಷಧಿ", "ಮದ್ದು", "ಸಿಂಪಡಣೆ",
    "medicine", "spray", "fungicide", "insecticide", "pesticide", "herbicide", "chemical", "brand",
    "mandhu", "maddhu", "aushadhi",
)

# Boundary-checked short tokens so e.g. Kannada "ಟರ್" (tur) doesn't match inside "ಲೀಟರ್" (litre).
_INDIC_BOUNDARY_KEYWORDS = frozenset({"ಟರ್", "టర్", "దర", "ದರ"})

COMMODITY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "redgram": ("కంది", "కందులు", "తుగరి", "తొగరి", "టర్", "ಟರ್", "ತುಗರಿ", "ತೊಗರಿ", "tur", "redgram", "red gram", "arhar", "pigeonpea", "kandi"),
    "pulses": ("పప్పుధాన్య", "పప్పుధాన్యాలు", "బೇಳೆ", "ಬೇಳೆಕಾಳು", "pulses", "dal", "pappudhanyalu"),
    "paddy": ("వరి", "ధాన్యం", "వడ్లు", "ಭತ್ತ", "ಅಕ್ಕಿ", "paddy", "rice", "dhan", "vari"),
    "cotton": ("పత్తి", "ಹತ್ತಿ", "cotton", "kapas", "patti"),
    "chilli": ("మిరప", "మిర్చి", "ಮೆಣಸಿನಕಾಯಿ", "chilli", "chili", "mirapa", "mirchi"),
    "maize": ("మొక్కజొన్న", "ಮೆಕ್ಕೆಜೋಳ", "maize", "corn", "mokkajonna"),
    "groundnut": ("వేరుశెనగ", "వేరుశనగ", "పల్లీ", "ಶೇಂಗಾ", "ನೆಲಗಡಲೆ", "groundnut", "peanut"),
    "onion": ("ఉల్లి", "ఉల్లిపాయ", "ఈరుళ్ళి", "ಈರುಳ್ಳಿ", "onion", "ulli"),
    "tomato": ("టమాట", "టొమాటో", "ಟೊಮೇಟೊ", "tomato"),
    "bengalgram": ("శనగ", "శనగలు", "ಕಡಲೆ", "bengal gram", "chana", "chickpea", "gram"),
    "greengram": ("పెసర", "పెసలు", "ಹೆಸರು", "green gram", "moong"),
    "blackgram": ("మినుము", "మినుములు", "ಉದ್ದು", "black gram", "urad"),
    "soybean": ("సోయాబీన్", "ಸೋಯಾಬೀನ್", "soybean", "soyabean"),
    "turmeric": ("పసుపు", "ಅರಿಶಿನ", "turmeric"),
    "jowar": ("జొన్న", "ಜೋಳ", "jowar", "sorghum"),
    "bajra": ("సజ్జ", "ಸಜ್ಜೆ", "bajra", "pearl millet"),
    "ragi": ("రాగి", "ರಾಗಿ", "ragi", "finger millet"),
    "sugarcane": ("చెరుకు", "ಕಬ್ಬು", "sugarcane"),
    "sunflower": ("పొద్దుతిరుగుడు", "ಸೂರ್ಯಕಾಂತಿ", "sunflower"),
}

DISTRICT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Raichur": ("రాయచూరు", "రాయచూర్", "ರಾಯಚೂರು", "raichur"),
    "Dharwad": ("ధార్వాడ్", "ಧಾರವಾಡ", "dharwad"),
    "Ballari": ("బళ్ళారి", "బళ్లారి", "ಬಳ್ಳಾರಿ", "ballari", "bellary"),
    "Kalaburagi": ("కలబురగి", "గుల్బర్గా", "ಕಲಬುರಗಿ", "kalaburagi", "gulbarga"),
    "Yadgir": ("యాద్గిర్", "ಯಾದಗಿರಿ", "yadgir"),
    "Koppal": ("కొప్పల్", "ಕೊಪ್ಪಳ", "koppal"),
    "Bidar": ("బీదర్", "ಬೀದರ್", "bidar"),
    "Mysuru": ("మైసూరు", "మైసూర్", "ಮೈಸೂರು", "mysuru", "mysore"),
    "Mandya": ("మాండ్య", "ಮಂಡ್ಯ", "mandya"),
    "Gadag": ("గదగ్", "ಗದಗ", "gadag"),
    "Haveri": ("హావేరి", "ಹಾವೇರಿ", "haveri"),
    "Shivamogga": ("శివమొగ్గ", "ಶಿವಮೊಗ್ಗ", "shivamogga", "shimoga"),
    "Vijayapura": ("విజయపుర", "ವಿಜಯಪುರ", "vijayapura", "bijapur"),
    "Belagavi": ("బెళగావి", "ಬೆಳಗಾವಿ", "belagavi", "belgaum"),
    "Bengaluru": ("బెంగళూరు", "ಬೆಂಗಳೂರು", "bengaluru", "bangalore"),
    "Guntur": ("గుంటూరు", "గుంటూర్", "guntur"),
    "Kurnool": ("కర్నూలు", "కర్నూల్", "kurnool"),
    "Anantapur": ("అనంతపురం", "anantapur"),
    "Warangal": ("వరంగల్", "warangal"),
    "Karimnagar": ("కరీంనగర్", "karimnagar"),
    "Nizamabad": ("నిజామాబాద్", "nizamabad"),
    "Khammam": ("ఖమ్మం", "khammam"),
    "Nalgonda": ("నల్గొండ", "nalgonda"),
    "Hyderabad": ("హైదరాబాద్", "hyderabad"),
}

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
    location_query: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    web_topic: Optional[WebTopic] = None
    commodity: Optional[str] = None
    freshness: Optional[Freshness] = None
    timeframe: Optional[Timeframe] = None
    num_days: Optional[int] = None
    target_date: Optional[str] = None


def _has_any(text_l: str, keywords: tuple[str, ...]) -> bool:
    for kw in keywords:
        if kw.isascii():
            if re.search(rf"\b{re.escape(kw)}\b", text_l):
                return True
        elif kw in _INDIC_BOUNDARY_KEYWORDS:
            # Guard short Indic tokens against matching inside unrelated words (e.g. ಟರ್ inside ಲೀಟರ್).
            if re.search(rf"(?<![\u0C00-\u0C7F\u0C80-\u0CFF]){re.escape(kw)}(?![\u0C00-\u0C7F\u0C80-\u0CFF])", text_l):
                return True
        else:
            if kw in text_l:
                return True
    return False


def _extract_web_topic(text_l: str) -> Optional[str]:
    if _has_any(text_l, WEB_PRICE_KEYWORDS):
        return "price"
    if _has_any(text_l, WEB_SCHEME_KEYWORDS):
        return "scheme"
    if _has_any(text_l, WEB_ALERT_KEYWORDS):
        return "alert"
    if _has_any(text_l, WEB_MEDICINE_KEYWORDS):
        return "medicine"
    return None


def _extract_freshness(text_l: str, web_topic: Optional[str]) -> str:
    if (
        any(k in text_l for k in ("ఈ వారం", "వచ్చే వారం", "వారం", "ಈ ವಾರ", "ವಾರ", "this week", "week", "latest", "recent", "కొత్త", "ಹೊಸ"))
        or re.search(r"\bnew\b", text_l)
    ):
        return "this_week"
    if any(k in text_l for k in ("ఈరోజు", "నేడు", "ఇవాళ", "ಇಂದು", "today", "current", "now", "eeroju")):
        return "today"
    if web_topic == "price":
        return "today"
    if web_topic == "alert":
        return "this_week"
    return "general"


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


def _extract_timeframe(text_l: str) -> tuple[str, Optional[int]]:
    if any(k in text_l for k in ("ఈ వారం", "వారం", "వచ్చే వారం", "7 రోజు", "ఏడు రోజు", "week", "7 day", "seven day")):
        return "week", 7
    if any(k in text_l for k in ("5 రోజు", "ఐదు రోజు", "5 day", "five day")):
        return "multi_day", 5
    if any(k in text_l for k in ("3 రోజు", "మూడు రోజు", "3 day", "three day")):
        return "multi_day", 3
    if any(k in text_l for k in ("వచ్చే", "days")):
        return "multi_day", 5
    if any(k in text_l for k in ("ఎల్లుండి", "ellundi", "day after tomorrow")):
        return "day_after_tomorrow", 1
    if any(k in text_l for k in ("ఈరోజు", "నేడు", "ఇవాళ", "today", "eeroju")):
        return "today", 1
    if any(k in text_l for k in ("రేపు", "రేపటి", "tomorrow", "repu")):
        return "tomorrow", 1
    return "tomorrow", 1


def route_by_rules(transcript: str, *, has_photo: bool = False) -> dict[str, Any]:
    """Deterministic fallback router using Telugu, Kannada, and English keyword rules."""
    text = (transcript or "").strip()
    text_l = text.lower()
    intents: list[str] = []

    web_topic = _extract_web_topic(text_l)
    is_medicine_only_text = web_topic == "medicine" and not has_photo

    if has_photo or (_has_any(text_l, DOCTOR_KEYWORDS) and not is_medicine_only_text):
        intents.append("doctor")
    if _has_any(text_l, WEATHER_KEYWORDS):
        intents.append("weather")
    if _has_any(text_l, FERTILIZER_KEYWORDS) and not is_medicine_only_text:
        intents.append("fertilizer")
    if _has_any(text_l, CROP_ADVISOR_KEYWORDS):
        intents.append("crop")
    if web_topic is not None:
        intents.append("web_research")

    crop = _match_map(text_l, CROP_KEYWORDS)
    commodity = _match_map(text_l, COMMODITY_KEYWORDS) or (crop if web_topic == "price" else None)
    district = _match_map(text_l, DISTRICT_KEYWORDS)
    freshness = _extract_freshness(text_l, web_topic)
    timeframe, num_days = _extract_timeframe(text_l)
    return {
        "intents": intents,
        "crop": crop,
        "stage": _match_map(text_l, STAGE_KEYWORDS),
        "acres": _extract_acres(text),
        "soil": _match_map(text_l, SOIL_KEYWORDS),
        "water": _match_map(text_l, WATER_KEYWORDS),
        "season": _match_map(text_l, SEASON_KEYWORDS),
        "location_query": district,
        "village": None,
        "district": district,
        "web_topic": web_topic,
        "commodity": commodity,
        "freshness": freshness,
        "timeframe": timeframe,
        "num_days": num_days,
        "target_date": None,
    }


_FOLLOWUP_CUES = (
    "మరి",
    "అక్కడ",
    "అదే",
    "దానికి",
    "దాని",
    "దీనికి",
    "దీని",
    "ఇక్కడ",
    "అయితే",
    "ఆ ",
    "కూడా",
    "ఇంకా",
    "అలాగే",
    "ಮತ್ತೆ",
    "ಅಲ್ಲಿ",
    "ಅದೇ",
    "ಅದಕ್ಕೆ",
    "ಇಲ್ಲಿ",
    "ಇದಕ್ಕೆ",
    "ಹಾಗಾದರೆ",
    "there",
    "that ",
    "same",
    "also",
    "what about",
    "and ",
)

_PLACE_CUES = (
    "లో ",
    "లొ ",
    "లో?",
    "గ్రామం",
    "ఊరు",
    "జిల్లా",
    "మండలం",
    "నగరం",
    " in ",
    " at ",
    " near ",
    "district",
    "village",
    "city",
)

_GREETING_WORDS = (
    "నమస్కారం",
    "నమస్తే",
    "హలో",
    "హాయ్",
    "బాగున్నారా",
    "ఎలా ఉన్నారు",
    "ధన్యవాదాలు",
    "థాంక్స్",
    "ఏం చేయగలవు",
    "ఏమేం చేయగలవు",
    "ನಮಸ್ಕಾರ",
    "ನಮಸ್ತೆ",
    "ಹಲೋ",
    "ಹಾಯ್",
    "ಹೇಗಿದ್ದೀರಾ",
    "ಧನ್ಯವಾದ",
    "hello",
    "hi",
    "hey",
    "namaskaram",
    "namaste",
    "thanks",
    "how are you",
)


def _can_skip_llm_router(
    transcript: str,
    rules_decision: dict[str, Any],
    profile: Optional[dict[str, Any]],
    has_photo: bool,
    *,
    has_history: bool = False,
) -> bool:
    """Return True only when deterministic rules are completely unambiguous (~1ms vs ~1s LLM)."""
    text = (transcript or "").strip()
    text_l = text.lower()
    if not text:
        return True
    if any(c in text_l for c in _FOLLOWUP_CUES):
        return False

    intents = rules_decision.get("intents") or []
    # 1. Pure short greeting / capability check with no domain intent or photo
    if not intents and not has_photo and len(text) <= 45 and any(g in text_l for g in _GREETING_WORDS):
        return True

    # 2. Clear photo-only or single-intent weather using saved GPS without explicit place name
    # (Skip fast-path when history exists so prior place/context isn't accidentally dropped.)
    if intents == ["weather"] and not has_photo and not has_history:
        has_saved_loc = bool((profile or {}).get("lat") is not None and (profile or {}).get("lon") is not None)
        mentions_place = any(p in text_l for p in _PLACE_CUES)
        # Skip only for short, unambiguous local weather asks without specific weekday/date words
        if has_saved_loc and not mentions_place and len(text) <= 55:
            return True

    # 3. Complete single-intent fertilizer question with crop + stage + acres already extracted
    if (
        intents == ["fertilizer"]
        and not has_photo
        and rules_decision.get("crop")
        and rules_decision.get("stage")
        and rules_decision.get("acres") is not None
    ):
        return True

    # 4. Clear web_research query (price / scheme / alert / medicine) — web agent rewrites query itself
    # (Skip fast-path when history exists so follow-up entities are resolved by LLM.)
    if intents == ["web_research"] and not has_photo and not has_history:
        return True

    return False


async def router_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    transcript = state.get("transcript") or ""
    has_photo = bool(state.get("photo_bytes"))
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])

    rules_decision = route_by_rules(transcript, has_photo=has_photo)
    decision = dict(rules_decision)
    router_source = "rules"
    model_used = "keyword_rules"
    error_msg: Optional[str] = None

    settings = get_settings()
    eff_router_model = (getattr(settings, "GEMINI_ROUTER_MODEL", "") or settings.GEMINI_MODEL or "").strip()
    skip_llm = _can_skip_llm_router(
        transcript,
        rules_decision,
        state.get("profile"),
        has_photo,
        has_history=bool(state.get("history")),
    )
    if skip_llm and not decision["intents"]:
        decision["intents"] = ["general"]
        router_source = "rules_fastpath"
    elif skip_llm:
        router_source = "rules_fastpath"
    elif transcript.strip() and settings.GEMINI_API_KEY and eff_router_model:
        router_source = "gemini"
        model_used = eff_router_model
        now_ist = datetime.now(IST)
        recent_history = (state.get("history") or [])[-4:]
        history_block = ""
        if recent_history:
            lines = []
            for turn in recent_history:
                h = str(turn.get("human") or "").strip()
                a = str(turn.get("ai") or "").strip()
                if h or a:
                    lines.append(f"Human: {h}\nAI: {a}")
            if lines:
                history_block = (
                    "Recent conversation (use for follow-ups; carry forward implicit location_query, district, "
                    "crop, stage, or commodity when the user asks a follow-up without changing them):\n"
                    + "\n---\n".join(lines)
                    + "\n\n"
                )
        try:
            prompt = (
                "You are the intent & slot router for Kisan Voice, a Telugu agricultural assistant.\n"
                f"Current date in IST: {now_ist.date().isoformat()} ({now_ist.strftime('%A')}).\n"
                "Choose one or more intents from: weather, fertilizer, crop, doctor, web_research, general.\n"
                "- weather: rain, temperature, wind, humidity, forecast, heat, storm.\n"
                "- fertilizer: urea, DAP, potash, NPK, dose, quantity per acre.\n"
                "- crop: which crop to grow/sow, crop suitability/recommendation.\n"
                "- doctor: pest, disease, leaf spots, yellowing, crop photo diagnosis.\n"
                "- web_research: mandi/market prices, government schemes/subsidies/loans/insurance (PM-KISAN), "
                "pest outbreak alerts/news/new varieties, medicine/pesticide/product info or label claims.\n"
                "- general: greeting or anything else.\n"
                "Also extract carefully:\n"
                "- web_topic: 'price' | 'scheme' | 'alert' | 'medicine' | 'general' (null if not web_research).\n"
                "- commodity: normalized English commodity name for price queries (e.g. 'redgram', 'cotton', 'paddy', 'pulses').\n"
                "- freshness: 'today' | 'this_week' | 'general' for web_research queries.\n"
                "- location_query: FULL village/mandal/town/city/district/pincode/address mentioned in the question, "
                "transliterated to clean English spelling for geocoding (null if no place is mentioned in the question).\n"
                "- village / district: English names if identifiable (null if not mentioned).\n"
                "- timeframe: exact match for what user asks: 'today', 'tomorrow', 'day_after_tomorrow', "
                "'multi_day' (e.g. next 2/3/5 days), 'week' (this week / 7 days), or 'specific_day' (a named date/weekday).\n"
                "- num_days: integer 1-7 matching the requested range (e.g. 1 for single day, 3 for 3 days, 5 for 5 days, 7 for week).\n"
                "- target_date: YYYY-MM-DD in IST when user asks about a specific weekday/date (else null).\n"
                "- crop, stage, acres, soil, water, season: normalized English values if mentioned.\n"
                f"{history_block}"
                f"Has photo attached: {has_photo}\n"
                f"Question: {transcript}"
            )
            raw = await llm(prompt, schema=RouteDecision, model=eff_router_model)
            parsed = RouteDecision.model_validate(json.loads(raw))
            llm_intents = list(dict.fromkeys(parsed.intents))
            if has_photo and "doctor" not in llm_intents:
                llm_intents.insert(0, "doctor")
            decision["intents"] = llm_intents or rules_decision["intents"] or ["general"]
            decision["crop"] = parsed.crop or rules_decision["crop"]
            decision["stage"] = parsed.stage or rules_decision["stage"]
            decision["acres"] = parsed.acres if parsed.acres is not None else rules_decision["acres"]
            decision["soil"] = parsed.soil or rules_decision["soil"]
            decision["water"] = parsed.water or rules_decision["water"]
            decision["season"] = parsed.season or rules_decision["season"]
            decision["location_query"] = (parsed.location_query or "").strip() or rules_decision.get("location_query")
            decision["village"] = (parsed.village or "").strip() or None
            decision["district"] = (parsed.district or "").strip() or rules_decision.get("district")
            decision["web_topic"] = parsed.web_topic or rules_decision.get("web_topic")
            decision["commodity"] = (parsed.commodity or "").strip() or rules_decision.get("commodity")
            decision["freshness"] = parsed.freshness or rules_decision.get("freshness") or "general"
            if parsed.timeframe:
                decision["timeframe"] = parsed.timeframe
            if parsed.num_days is not None:
                decision["num_days"] = max(1, min(7, int(parsed.num_days)))
            elif decision["timeframe"] == "week":
                decision["num_days"] = 7
            elif decision["timeframe"] == "multi_day":
                decision["num_days"] = rules_decision.get("num_days") or 5
            decision["target_date"] = (parsed.target_date or "").strip() or None
        except Exception as exc:
            error_msg = str(exc)
            router_source = "rules_fallback"
            model_used = "keyword_rules"
            decision["intents"] = rules_decision["intents"] or ["general"]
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
        "extracted_location_query": decision.get("location_query"),
        "extracted_village": decision.get("village"),
        "extracted_district": decision.get("district"),
        "web_topic": decision.get("web_topic"),
        "extracted_commodity": decision.get("commodity"),
        "freshness": decision.get("freshness"),
        "timeframe": decision["timeframe"],
        "num_days": decision.get("num_days"),
        "target_date": decision.get("target_date"),
        "agents_run": agents_run,
        "traces": traces,
    }
