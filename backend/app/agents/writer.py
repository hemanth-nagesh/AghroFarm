"""Writer agent: full dynamic LLM Telugu writer with pruned weather context & clean speech_te repair."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from pydantic import BaseModel

from app.config import get_settings
from app.services.gemini import llm, llm_stream
from app.state import KisanState
from app.utils.telugu_numbers import (
    ALLOWED_AUDIO_TAGS,
    format_weather_te,
    has_disallowed_speech_chars,
    normalize_speech_preserving_tags,
    sanitize_speech_audio_tags,
    strip_audio_tags,
)

LANG_NAMES = {"te": "Telugu", "kn": "Kannada"}


def _is_kannada_text(text: str) -> bool:
    kn = sum(1 for ch in text or "" if "\u0C80" <= ch <= "\u0CFF")
    te = sum(1 for ch in text or "" if "\u0C00" <= ch <= "\u0C7F")
    return kn > 0 and kn >= te


def _writer_model(settings: Any) -> str:
    """GEMINI_WRITER_MODEL if set, else GEMINI_MODEL (used by both batch and streaming writers)."""
    for name in ("GEMINI_WRITER_MODEL", "GEMINI_MODEL"):
        val = getattr(settings, name, "")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


class WriterOutput(BaseModel):
    display_te: str
    speech_te: str


def _prune_weather_context(weather: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Keep only the active requested window and single wind unit (km/h) for the LLM."""
    if not weather:
        return None
    if not weather.get("ok"):
        return {
            "ok": False,
            "reason": weather.get("reason"),
            "requested_location": weather.get("requested_location"),
            "message_en": weather.get("message_en"),
        }

    def _clean_day(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "date": d.get("date"),
            "high_c": d.get("high_c"),
            "low_c": d.get("low_c"),
            "rain_mm": d.get("rain_mm"),
            "rain_chance_pct": d.get("rain_chance_pct"),
            "max_wind_kmh": d.get("max_wind_kmh"),
            "humidity_avg_pct": d.get("humidity_avg_pct"),
            "rain_window": d.get("rain_window"),
            "summary": d.get("summary"),
            "is_partial_day": d.get("is_partial_day", False),
        }

    focus_days = [_clean_day(d) for d in (weather.get("focus_days") or [])]
    return {
        "ok": True,
        "location": weather.get("location"),
        "location_source": weather.get("location_source"),
        "timeframe": weather.get("timeframe"),
        "mode": weather.get("mode", "single"),
        "current": weather.get("current"),
        "focus_days": focus_days,
        "range_summary": weather.get("range_summary"),
        "advice_flags": weather.get("advice_flags"),
        "source": weather.get("source"),
    }


def _prune_web_context(web: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Keep grounded web snippets, trust flags, and URLs concise for the writer LLM."""
    if not web:
        return None
    if not web.get("ok"):
        return {
            "ok": False,
            "topic": web.get("topic"),
            "reason": web.get("reason"),
            "message_en": web.get("message_en"),
        }
    items = [
        {
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "text": (r.get("text") or r.get("content") or "")[:900],
            "trusted": bool(r.get("trusted", False)),
            "source_type": r.get("source_type", "web"),
        }
        for r in (web.get("results") or [])[:8]
    ]
    return {
        "ok": True,
        "topic": web.get("topic"),
        "source_type": web.get("source_type", "web"),
        "commodity": web.get("commodity"),
        "district": web.get("district"),
        "summary_answer": (web.get("summary_answer") or "")[:600],
        "has_trusted_sources": bool(web.get("has_trusted_sources", False)),
        "used_open_web": bool(web.get("used_open_web", False)),
        "results": items,
    }


def _format_web_fallback_te(web: dict[str, Any]) -> tuple[str, str]:
    if not web.get("ok"):
        msg = "ఈ ప్రశ్నకు ప్రస్తుతం నమ్మదగిన ఆన్‌లైన్ సమాచారం దొరకలేదు. దయచేసి మీ సమీప వ్యవసాయ అధికారిని లేదా కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి."
        return msg, msg
    results = web.get("results") or []
    if web.get("topic") == "medicine":
        msg = "మందు లేదా పిచికారీ వివరాల కోసం, ఖచ్చితమైన మోతాదు నిర్ధారించుకోవడానికి దయచేసి మీ సమీప వ్యవసాయ అధికారి లేదా కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి."
        return msg, msg
    if results:
        top = results[0]
        title = (top.get("title") or "").strip()
        prefix = f"{title}: " if title else ""
        disp = f"{prefix}{(top.get('text') or top.get('content') or '')[:260]}"
        sp = "మీ ప్రశ్నకు దొరికిన తాజా సమాచారాన్ని స్క్రీన్‌పై చూపించాము."
        return disp, sp
    msg = "ఈ ప్రశ్నకు ప్రస్తుతం సమాచారం దొరకలేదు."
    return msg, msg


def _deterministic_fallback_te(state: KisanState) -> tuple[str, str]:
    """Produce a safe, grounded Telugu reply without Gemini when unavailable or failing."""
    if state.get("followup_question_te"):
        q = state["followup_question_te"]
        return q, q

    disp_parts: list[str] = []
    sp_parts: list[str] = []
    weather = state.get("weather_result")
    if weather:
        w_disp, w_sp = format_weather_te(weather)
        disp_parts.append(w_disp)
        sp_parts.append(w_sp)

    fert = state.get("fertilizer_result")
    if fert:
        if fert.get("ok"):
            tot = fert["total"]
            das_note = ""
            if fert.get("inferred_das") is not None:
                das_note = f" (విత్తిన {fert['inferred_das']} రోజులు)"
            f_txt = (
                f"{fert['acres']} ఎకరాలకు {fert['crop']} ({fert['stage']}){das_note} ఎరువుల మోతాదు: "
                f"నత్రజని (N) {tot['n_kg']} కి.గ్రా, భాస్వరం (P2O5) {tot['p2o5_kg']} కి.గ్రా, "
                f"పొటాష్ (K2O) {tot['k2o_kg']} కి.గ్రా."
            )
            bag_tot = (fert.get("bags") or {}).get("total") or {}
            bag_parts: list[str] = []
            for key, bags_key, label in (
                ("urea_kg", "urea_bags", "యూరియా"),
                ("dap_kg", "dap_bags", "డిఏపి"),
                ("mop_kg", "mop_bags", "పొటాష్ (MOP)"),
            ):
                kg_val = float(bag_tot.get(key) or 0.0)
                if kg_val > 0:
                    b_val = bag_tot.get(bags_key)
                    bag_w = int(bag_tot.get("bag_weight_kg") or 50)
                    bag_parts.append(f"{label} {kg_val} కి.గ్రా ({b_val} × {bag_w} కి.గ్రా బస్తా)")
            if bag_parts:
                f_txt += " బస్తాల ప్రకారం: " + ", ".join(bag_parts) + "."
            disp_parts.append(f_txt)
            sp_parts.append(f"<Pauses> <Slow> {f_txt}")
            if not fert.get("reviewed"):
                note = "గమనిక: ఇది సమీక్షించబడని రికార్డు. వాడే ముందు మీ వ్యవసాయ అధికారిని సంప్రదించండి."
                disp_parts.append(note)
                sp_parts.append(f"<Pauses> {note}")
        elif fert.get("followup_te"):
            disp_parts.append(fert["followup_te"])
            sp_parts.append(fert["followup_te"])
        elif fert.get("reason") == "not_in_table":
            msg = "ఈ పంట దశకు ధృవీకరించిన ఎరువు మోతాదు డేటాబేస్‌లో లేదు. దయచేసి వ్యవసాయ అధికారిని సంప్రదించండి."
            disp_parts.append(msg)
            sp_parts.append(f"<Sigh> {msg}")

    crop = state.get("crop_result")
    if crop and crop.get("ok") and crop.get("recommendations"):
        names = ", ".join(r["crop"] for r in crop["recommendations"])
        c_txt = f"మీ ప్రాంతానికి సూచించే పంటలు: {names}."
        disp_parts.append(c_txt)
        sp_parts.append(f"<Excited> {c_txt}")

    doc = state.get("doctor_result")
    if doc:
        if doc.get("ok"):
            if not doc.get("image_clear", True):
                d_txt = "ఫోటో స్పష్టంగా లేదు. దయచేసి వెలుతురులో దగ్గరి నుండి మరొక స్పష్టమైన ఫోటో తీసి పంపండి."
                disp_parts.append(d_txt)
                sp_parts.append(f"<Sigh> {d_txt}")
            else:
                d_txt = (
                    f"గమనించిన సమస్య: {doc['likely_issue']} (నమ్మకం: {doc['confidence']}). "
                    f"తదుపరి చర్య: {doc['next_step']}"
                )
                disp_parts.append(d_txt)
                sp_parts.append(f"<Pauses> {d_txt}")
        elif doc.get("reason") == "missing_photo":
            d_txt = "దయచేసి దెబ్బతిన్న ఆకు లేదా పంట యొక్క స్పష్టమైన ఫోటోను పంపండి."
            disp_parts.append(d_txt)
            sp_parts.append(d_txt)

    web = state.get("web_result")
    if web:
        w_disp, w_sp = _format_web_fallback_te(web)
        disp_parts.append(w_disp)
        sp_parts.append(w_sp)

    if not disp_parts:
        allow_greeting = is_first_conversation_turn(state.get("history")) or user_greeted(
            state.get("transcript") or ""
        )
        base_msg = "వర్షం, ఎరువుల మోతాదు, పంటల ఎంపిక లేదా పంట ఫోటో గురించి నన్ను తెలుగులో అడగండి."
        if allow_greeting:
            return f"నమస్కారం! {base_msg}", f"<Excited> నమస్కారం! <Pauses> {base_msg}"
        return base_msg, base_msg

    # speech_te must never carry raw digits/units: spell them out (inline audio tags are preserved).
    return " ".join(disp_parts), normalize_speech_preserving_tags(" ".join(sp_parts))


deterministic_fallback_te = _deterministic_fallback_te

MAX_HISTORY_PAIRS = 5
_OLDER_AI_MAX_CHARS = 240
_PROFILE_CONTEXT_KEYS = ("village", "district", "crop", "acres", "soil", "water")

_GREETING_RE_TE = (
    r"(?:నమస్కారం|నమస్కారము|నమస్తే|హలో|హాయ్|శుభోదయం|శుభ\s+సాయంత్రం|బాగున్నారా|ఎలా\s+ఉన్నారు)"
)
_GREETING_RE_KN = (
    r"(?:ನಮಸ್ಕಾರ|ನಮಸ್ತೆ|ಹಲೋ|ಹಾಯ್|ಶುಭೋದಯ|ಹೇಗಿದ್ದೀರಾ)"
)
_GREETING_RE_EN = (
    r"\b(?:namaskaram|namaste|hello|hi|hey|good\s+morning|good\s+evening|how\s+are\s+you)\b"
)
_USER_GREETING_RE = re.compile(
    rf"{_GREETING_RE_TE}|{_GREETING_RE_KN}|{_GREETING_RE_EN}",
    flags=re.IGNORECASE,
)

_LEADING_TAGS_RE = re.compile(r"^((?:<[^<>]{1,40}>\s*)*)")
_HONORIFIC_RE = (
    r"(?:రైతు\s+మిత్రా|రైతు\s+మిత్ర|రైతు\s+సోదరా|రైతు\s+గారు|అండీ|సోదరా|మిత్రమా|గారు"
    r"|ರೈತ\s+ಮಿತ್ರರೇ|ರೈತ\s+ಬಾಂಧವರೇ|ಸರ್|ಗಾರು|ಅಣ್ಣ|ಅಕ್ಕ|ಗೆಳೆಯರೇ"
    r"|farmer|friends?|sir)"
)
_LEADING_GREETING_RE = re.compile(
    rf"^(?:(?:{_GREETING_RE_TE}|{_GREETING_RE_KN}|{_GREETING_RE_EN})(?:\s+{_HONORIFIC_RE})?(?:\s*[!,.:;—–-]+|\s+))+",
    flags=re.IGNORECASE,
)
_TAG_STRIP_LEN_RE = re.compile(r"<[^<>]{1,40}>")


def user_greeted(transcript: str) -> bool:
    """Return True when the farmer's message explicitly contains a greeting."""
    return bool(_USER_GREETING_RE.search(transcript or ""))


def is_first_conversation_turn(
    history: Optional[list[dict[str, Any]]],
    *,
    gap_hours: float = 6.0,
) -> bool:
    """Return True if history is empty or the most recent turn is older than gap_hours."""
    if not history:
        return True
    last = history[-1]
    ts_raw = last.get("created_at") if isinstance(last, dict) else None
    if not ts_raw:
        return False
    try:
        ts_str = str(ts_raw).strip()
        if ts_str.endswith("Z"):
            ts_str = ts_str[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
        return age_hours >= gap_hours
    except (TypeError, ValueError):
        return False


def strip_leading_greeting(text: str) -> str:
    """Remove accidental leading greeting phrases while preserving leading <Audio> tags.

    Returns the original text unchanged if fewer than 6 non-tag characters would remain.
    """
    if not text:
        return text
    raw = text.strip()
    tag_match = _LEADING_TAGS_RE.match(raw)
    prefix = tag_match.group(1) if tag_match else ""
    body = raw[len(prefix) :].lstrip()
    if not body:
        return text
    new_body = _LEADING_GREETING_RE.sub("", body).lstrip("!,.:;—–- ").strip()
    if new_body == body:
        return text
    # Guard against stripping standalone greetings or leaving empty/tiny fragments
    non_tag_len = len(re.sub(r"\s+", "", _TAG_STRIP_LEN_RE.sub("", new_body)))
    if non_tag_len < 6:
        return text
    combined = f"{prefix.strip()} {new_body}".strip() if prefix.strip() else new_body
    return re.sub(r"\s+", " ", combined).strip()


def _trim_history(history: Optional[list[dict[str, Any]]]) -> list[dict[str, str]]:
    """Keep at most the last 5 clean (human, ai) pairs, stripping old greetings & compacting older AI replies."""
    if not history:
        return []
    cleaned: list[dict[str, str]] = []
    for turn in history:
        human = str(turn.get("human") or "").strip()
        ai = str(turn.get("ai") or "").strip()
        if ai:
            ai = strip_leading_greeting(ai)
        if human or ai:
            cleaned.append({"human": human, "ai": ai})
    recent = cleaned[-MAX_HISTORY_PAIRS:]
    # Keep the latest 2 turns full; compact older AI replies to save tokens and latency.
    keep_full_from = max(0, len(recent) - 2)
    for idx in range(keep_full_from):
        ai_txt = recent[idx]["ai"]
        if len(ai_txt) > _OLDER_AI_MAX_CHARS:
            recent[idx]["ai"] = ai_txt[: _OLDER_AI_MAX_CHARS - 1].rstrip() + "…"
    return recent


def _compact_profile(profile: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not profile or not isinstance(profile, dict):
        return None
    out = {k: profile[k] for k in _PROFILE_CONTEXT_KEYS if profile.get(k) not in (None, "")}
    return out or None


def build_writer_context(state: KisanState) -> dict[str, Any]:
    """Build pruned grounded context shared by batch and streaming writers."""
    raw_history = list(state.get("history") or [])
    transcript = state.get("transcript") or ""
    is_first = is_first_conversation_turn(raw_history)
    greeted = user_greeted(transcript)
    ctx: dict[str, Any] = {
        "conversation_state": {
            "turn_number": len(raw_history) + 1,
            "is_first_turn": is_first,
            "user_greeted": greeted,
            "allow_greeting": is_first or greeted,
        },
        "conversation_history": _trim_history(raw_history),
        "question": transcript,
        "weather": _prune_weather_context(state.get("weather_result")),
        "fertilizer": state.get("fertilizer_result"),
        "crop": state.get("crop_result"),
        "doctor": state.get("doctor_result"),
        "web": _prune_web_context(state.get("web_result")),
    }
    farm_profile = _compact_profile(state.get("profile"))
    if farm_profile:
        ctx["farm_profile"] = farm_profile
    return ctx


def build_writer_system_instruction(*, streaming: bool = False, lang: str = "te") -> str:
    """System instruction containing all Gnani audio tags so the LLM chooses them naturally."""
    allowed_tags_str = ", ".join(ALLOWED_AUDIO_TAGS)
    if streaming:
        output_section = (
            "Write ONLY the final answer in clear, natural Telugu plain text "
            "(NO JSON, NO markdown headings, NO bullet lists, NO asterisks).\n"
            "Write 2 to 6 short, crisp sentences ending with a period (.), suitable for reading on a phone AND speaking aloud.\n"
            "Start immediately with the first useful sentence.\n\n"
        )
    else:
        output_section = (
            "Return JSON with exactly two fields:\n"
            "1. display_te: clean, natural Telugu text suitable for reading on a phone screen "
            "(digits allowed; NO audio tags like <Pauses> or <Giggle>).\n"
            "2. speech_te: the SAME answer as display_te, adapted naturally for text-to-speech (TTS). "
            "ALL numbers, percentages, dates, and units MUST be written as words "
            "(NO digits 0-9, NO symbols °C or % or /, NO ISO dates or URLs). "
            "Weave expressive inline audio tags naturally between sentences so the voice sounds human and conversational, "
            "but NEVER invent extra greetings, intros, or new facts that are not in display_te.\n\n"
        )

    tag_section = (
        f"AVAILABLE AUDIO TAGS FOR speech_te ONLY (use exact spelling from this list):\n{allowed_tags_str}\n"
        "AUDIO TAG GUIDELINES:\n"
        "- Automatically choose the most realistic, fitting tags between sentences based on the conversation flow and previous turns.\n"
        "- Include natural human vocal touches where they feel real—such as <Clears throat> when starting a helpful tip, "
        "<Coughs> gently in passing, <Giggle> or <Laugh> for friendly/warm moments, <Sniffles> or <Sigh> or <Exhales> for empathetic moments, "
        "<Pauses> between thoughts, <Slow> right before key numbers or safety advice, <Excited> for encouraging news, "
        "<Whispers> for a soft reassuring tip, <Yawns> for very casual tired/late-night banter, and <Shouting> only for playful emphasis.\n"
        "- Keep it natural and realistic (not every single word—spread fitting tags naturally between sentences).\n"
        "- Keep serious fertilizer doses and safety refusals clear and respectful.\n"
        "- NEVER invent tags outside the list above, and NEVER put any <...> tag inside display_te.\n\n"
    )
    if streaming:
        tag_section = ""

    lang_rule = ""
    if lang == "kn":
        lang_rule = (
            "REPLY LANGUAGE: The farmer chose Kannada. Write display_te / the answer ONLY in natural Kannada (kn-IN), "
            "and write every number in speech_te as Kannada words. Keep all other rules identical.\n\n"
        )
    return (
        "You are Kisan Voice, a warm, realistic, conversational Telugu farming assistant.\n"
        f"{lang_rule}"
        "Use conversation_history (up to the last 3 human/AI turns) for natural continuity and tone, "
        "and ground every factual answer using ONLY the verified facts in the DATA JSON.\n\n"
        f"{output_section}"
        f"{tag_section}"
        f"{_writer_rules_block()}"
    )


def _writer_rules_block() -> str:
    return (
        "GREETING & CONTINUITY RULES:\n"
        "- Check context.conversation_state.allow_greeting BEFORE writing display_te or speech_te.\n"
        "- Greet briefly ONLY when allow_greeting is true (first turn of the session or when the farmer greeted you).\n"
        "- When allow_greeting is false, NEVER start display_te OR speech_te with 'నమస్కారం', 'నమస్తే', 'నమస్కారం అండీ', 'నమస్కారం రైతు మిత్రా', 'హలో', 'ನಮಸ್ಕಾರ', or any greeting — start directly with the answer.\n"
        "- Use conversation_history and farm_profile (when present) for continuity without asking again for details already known.\n\n"
        "WEATHER RULES (when context.weather is present):\n"
        "- Always name context.weather.location clearly in Telugu.\n"
        "- Copy EVERY temperature (°C), rain (mm), rain chance (%), humidity (%), and wind (km/h) EXACTLY as in context.weather.\n"
        "- Do NOT invent, swap, or convert units (use km/h only, never m/s).\n"
        "- If context.weather.mode is 'single': report that day's high/low °C, rain mm, rain chance %, rain window (morning/afternoon/evening/night in Telugu if present), wind km/h, and current temp if context.weather.current is present.\n"
        "- If context.weather.mode is 'range': dynamically summarize the requested multi-day/week range using range_summary (overall temp min–max, total rain mm, rainy days count, peak rain day) plus brief highlights for key days from focus_days.\n"
        "- If context.weather.advice_flags.heavy_rain_alert or avoid_spray or heat_stress is true, include one short practical Telugu caution.\n"
        "- If context.weather.ok is false (e.g. location_not_found or missing_location), politely ask the farmer for a clear village/district or GPS.\n\n"
        "WEB RESEARCH & PROVENANCE RULES (when context.web is present):\n"
        "- Prefer trusted=true sources (gov/ICAR/KVK/UAS portals) over trusted=false sources.\n"
        "- If trusted and untrusted sources disagree, either follow the trusted source or explicitly say you are unsure and advise checking with the local agriculture officer or KVK.\n"
        "- When context.web.topic is 'price': quote ONLY prices and dates explicitly present in context.web.results or summary_answer, preferring trusted=true sources (agmarknet.gov.in, enam.gov.in), and note if prices may vary by mandi.\n"
        "- When context.web.topic is 'medicine': you MAY name the disease and product class or specific trade product ONLY if listed by trusted=true KVK/ICAR/state/CIB&RC sources and state what it is approved for. NEVER include ANY dosage (ml/litre, g/acre, packets/acre, kg/acre, spoons, or tank-mix/mixing ratios). Always advise confirming the exact dose with the agriculture officer or KVK.\n"
        "- NEVER include raw URLs in speech_te.\n"
        "- If context.web.ok is false, clearly say no reliable current information was found and suggest checking with the local agriculture officer / KVK / APMC.\n"
        "- If the farmer's question is clearly in Kannada, reply in natural Kannada; otherwise reply in Telugu.\n\n"
        "SAFETY RULES:\n"
        "- Do NOT invent or change ANY fertilizer quantity. Copy ONLY numbers present in context.fertilizer (including bags.total Urea/DAP/MOP kg and 50 kg bag counts when present).\n"
        "- When context.fertilizer.inferred_das is present, briefly note the growth stage was estimated from the farmer's sowing date.\n"
        "- If context.fertilizer is reviewed=false, include a brief reminder to verify with an agriculture officer.\n"
        "- If context.doctor.image_clear is false, politely ask for a clearer photo.\n"
        "- NEVER mention any pesticide/fungicide/insecticide dose (ml, grams, per acre, per liter).\n"
        "- Keep replies concise (2-4 crisp sentences for normal questions; up to 5 for weekly forecasts) so voice playback starts quickly.\n\n"
    )


def build_writer_stream_prompt(state: KisanState) -> str:
    """Plain-text Telugu streaming prompt (no JSON wrapper) for lowest TTFT and live TTS syncing."""
    context = build_writer_context(state)
    return f"DATA:\n{json.dumps(context, ensure_ascii=False)}"


async def stream_writer_display_te(state: KisanState) -> tuple[str, AsyncIterator[str]]:
    """Return (model_label, async_text_delta_iterator) for live writer streaming.

    Falls back to deterministic Telugu text if Gemini is unconfigured or errors before the first token.
    """
    settings = get_settings()
    if state.get("followup_question_te"):
        q = state["followup_question_te"]

        async def _followup_iter() -> AsyncIterator[str]:
            yield q

        return "followup_direct", _followup_iter()

    if not settings.GEMINI_API_KEY or not settings.GEMINI_MODEL:
        disp, _sp = _deterministic_fallback_te(state)

        async def _fallback_iter() -> AsyncIterator[str]:
            yield disp

        return "deterministic_fallback", _fallback_iter()

    prompt = build_writer_stream_prompt(state)
    sys_inst = build_writer_system_instruction(streaming=True, lang=state.get("lang") or "te")
    model_name = _writer_model(settings) or settings.GEMINI_MODEL

    async def _gemini_iter() -> AsyncIterator[str]:
        yielded = False
        try:
            async for delta in llm_stream(prompt, model=model_name, system_instruction=sys_inst):
                if delta:
                    yielded = True
                    yield delta
        except Exception as exc:
            if not yielded:
                disp, _sp = _deterministic_fallback_te(state)
                yield disp
                return
            raise exc

    return model_name, _gemini_iter()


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
    eff_writer_model = _writer_model(settings)
    model_used = eff_writer_model or "fallback"
    error_msg: Optional[str] = None
    weather_result = state.get("weather_result")
    allow_greeting = is_first_conversation_turn(state.get("history")) or user_greeted(
        state.get("transcript") or ""
    )

    context = build_writer_context(state)

    if not settings.GEMINI_API_KEY or not eff_writer_model:
        display_te, speech_te = _deterministic_fallback_te(state)
        model_used = "deterministic_fallback"
    else:
        try:
            sys_inst = build_writer_system_instruction(streaming=False, lang=state.get("lang") or "te")
            prompt = f"DATA:\n{json.dumps(context, ensure_ascii=False)}"
            raw = await llm(
                prompt,
                schema=WriterOutput,
                model=eff_writer_model,
                system_instruction=sys_inst,
            )
            parsed = WriterOutput.model_validate(json.loads(raw))
            display_te = strip_audio_tags(parsed.display_te)
            speech_te = sanitize_speech_audio_tags(parsed.speech_te) or display_te

            if not allow_greeting:
                display_te = strip_leading_greeting(display_te)
                speech_te = strip_leading_greeting(speech_te)

            # Repair speech_te (all intents, tags preserved) if the LLM leaked digits/symbols/URLs.
            # Kannada replies are left to the LLM (we only have Telugu number words).
            if has_disallowed_speech_chars(speech_te) and not _is_kannada_text(speech_te):
                speech_te = normalize_speech_preserving_tags(speech_te) or display_te
                if (
                    has_disallowed_speech_chars(speech_te)
                    and weather_result
                    and weather_result.get("ok")
                    and not state.get("fertilizer_result")
                    and not state.get("crop_result")
                    and not state.get("doctor_result")
                    and not state.get("web_result")
                ):
                    _, safe_sp = format_weather_te(weather_result)
                    speech_te = safe_sp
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
