"""Deterministic Telugu number/date words and weather formatting helpers for display_te & speech_te."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

_ONES = {
    0: "సున్నా",
    1: "ఒకటి",
    2: "రెండు",
    3: "మూడు",
    4: "నాలుగు",
    5: "ఐదు",
    6: "ఆరు",
    7: "ఏడు",
    8: "ఎనిమిది",
    9: "తొమ్మిది",
    10: "పది",
    11: "పదకొండు",
    12: "పన్నెండు",
    13: "పదమూడు",
    14: "పద్నాలుగు",
    15: "పదిహేను",
    16: "పదహారు",
    17: "పదిహేడు",
    18: "పద్దెనిమిది",
    19: "పంతొమ్మిది",
}

_TENS = {
    20: "ఇరవై",
    30: "ముప్పై",
    40: "నలభై",
    50: "యాభై",
    60: "అరవై",
    70: "డెబ్బై",
    80: "ఎనభై",
    90: "తొంభై",
}

_MONTHS_TE = {
    1: "జనవరి",
    2: "ఫిబ్రవరి",
    3: "మార్చి",
    4: "ఏప్రిల్",
    5: "మే",
    6: "జూన్",
    7: "జూలై",
    8: "ఆగస్టు",
    9: "సెప్టెంబర్",
    10: "అక్టోబర్",
    11: "నవంబర్",
    12: "డిసెంబర్",
}

_WEEKDAYS_TE = {
    0: "సోమవారం",
    1: "మంగళవారం",
    2: "బుధవారం",
    3: "గురువారం",
    4: "శుక్రవారం",
    5: "శనివారం",
    6: "ఆదివారం",
}

_RAIN_WINDOW_TE = {
    "morning": "ఉదయం",
    "afternoon": "మధ్యాహ్నం",
    "evening": "సాయంత్రం",
    "night": "రాత్రి",
}


def _int_to_telugu(n: int) -> str:
    if n < 0:
        return f"మైనస్ {_int_to_telugu(-n)}"
    if n < 20:
        return _ONES[n]
    if n < 100:
        ten = (n // 10) * 10
        rem = n % 10
        return _TENS[ten] if rem == 0 else f"{_TENS[ten]} {_ONES[rem]}"
    if n < 1000:
        hundreds = n // 100
        rem = n % 100
        prefix = "వంద" if hundreds == 1 else f"{_ONES[hundreds]} వందల"
        if hundreds == 1 and rem > 0:
            prefix = "నూట"
        return prefix if rem == 0 else f"{prefix} {_int_to_telugu(rem)}"
    return " ".join(_ONES[int(ch)] for ch in str(n) if ch.isdigit())


def num_to_telugu_words(val: int | float) -> str:
    """Convert an integer or decimal number into natural Telugu spoken words."""
    fval = round(float(val), 1)
    if fval == int(fval):
        return _int_to_telugu(int(fval))
    sign = "మైనస్ " if fval < 0 else ""
    abs_s = f"{abs(fval):.1f}"
    whole_s, frac_s = abs_s.split(".")
    frac_words = " ".join(_ONES[int(ch)] for ch in frac_s)
    return f"{sign}{_int_to_telugu(int(whole_s))} పాయింట్ {frac_words}"


def _clean_num_str(val: int | float) -> str:
    fval = round(float(val), 1)
    if fval == int(fval):
        return str(int(fval))
    return f"{fval:.1f}"


def date_to_telugu(iso_date: str, *, speech: bool = False) -> str:
    """Format an ISO YYYY-MM-DD date as a natural Telugu relative/calendar label."""
    try:
        d = date.fromisoformat(iso_date)
    except Exception:
        return iso_date
    today = datetime.now(IST).date()
    if d == today:
        return "ఈరోజు"
    if d == today + timedelta(days=1):
        return "రేపు"
    if d == today + timedelta(days=2):
        return "ఎల్లుండి"
    month = _MONTHS_TE.get(d.month, "")
    weekday = _WEEKDAYS_TE.get(d.weekday(), "")
    if speech:
        return f"{month} {num_to_telugu_words(d.day)} {weekday}"
    return f"{month} {d.day} ({weekday})"


def has_disallowed_speech_chars(text: str) -> bool:
    """Return True if speech_te contains raw ASCII digits, weather symbols, or ISO dates."""
    if not text:
        return True
    return bool(re.search(r"[0-9°%/]|https?://", text))


# Exact inline audio tags supported by Gnani timbre-v3.0 TTS
ALLOWED_AUDIO_TAGS: tuple[str, ...] = (
    "<Coughs>",
    "<Excited>",
    "<Exhales>",
    "<Giggle>",
    "<Laugh>",
    "<Pauses>",
    "<Shouting>",
    "<Sigh>",
    "<Slow>",
    "<Sniffles>",
    "<Whispers>",
    "<Yawns>",
    "<Clears throat>",
)

_AUDIO_TAG_CANONICAL: dict[str, str] = {t[1:-1].lower(): t for t in ALLOWED_AUDIO_TAGS}
_ANY_ANGLE_TAG_RE = re.compile(r"<([^<>]{1,40})>")


def strip_audio_tags(text: str) -> str:
    """Remove all inline <...> audio tags so display_te stays clean for reading."""
    if not text:
        return ""
    cleaned = _ANY_ANGLE_TAG_RE.sub("", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def sanitize_speech_audio_tags(text: str) -> str:
    """Preserve only exact supported Gnani audio tags (normalized to canonical casing) and drop unknown tags."""
    if not text:
        return ""

    def _replace_tag(m: re.Match[str]) -> str:
        inner = re.sub(r"\s+", " ", m.group(1).strip()).lower()
        canonical = _AUDIO_TAG_CANONICAL.get(inner)
        if canonical:
            return f" {canonical} "
        return " "

    cleaned = _ANY_ANGLE_TAG_RE.sub(_replace_tag, text)
    return re.sub(r"\s+", " ", cleaned).strip()


_ABBREV_ENDINGS = (
    "మి.మీ.",
    "కి.మీ.",
    "కి.గ్రా.",
    "మి.లీ.",
    "గ్రా.",
    "గం.",
    "నెం.",
    "డా.",
    "శ్రీ.",
    "ac.",
    "no.",
    "mr.",
    "mrs.",
    "dr.",
    "etc.",
    "e.g.",
    "i.e.",
    "vs.",
)

_NUM_RE = r"(\d+(?:\.\d+)?)"


def normalize_for_speech_te(text: str) -> str:
    """Convert display Telugu text (digits, units, symbols, dates, markdown) into TTS-ready spoken Telugu."""
    if not text:
        return ""
    s = text

    # Strip URLs and markdown syntax
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[*_`#>]+", "", s)
    s = re.sub(r"(?m)^\s*[-•*]\s+", "", s)
    s = re.sub(r"(?m)^\s*\d+[.)]\s+", "", s)

    # Chemical notation
    s = re.sub(r"\bP2O5\b", "భాస్వరం", s, flags=re.IGNORECASE)
    s = re.sub(r"\bK2O\b", "పొటాష్", s, flags=re.IGNORECASE)
    s = re.sub(r"\(\s*N\s*\)", "", s)

    # ISO dates YYYY-MM-DD
    def _repl_date(m: re.Match[str]) -> str:
        return date_to_telugu(m.group(0), speech=True)

    s = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", _repl_date, s)

    # Temperature ranges e.g. 23–31°C or 23-31 °C
    def _repl_temp_range(m: re.Match[str]) -> str:
        low_w = num_to_telugu_words(float(m.group(1)))
        high_w = num_to_telugu_words(float(m.group(2)))
        return f"{low_w} నుండి {high_w} డిగ్రీల సెల్సియస్"

    s = re.sub(
        rf"{_NUM_RE}\s*[–\-]\s*{_NUM_RE}\s*°\s*[cC]?",
        _repl_temp_range,
        s,
    )

    # Single temperatures e.g. 31.5°C
    s = re.sub(
        rf"{_NUM_RE}\s*°\s*[cC]?",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} డిగ్రీల సెల్సియస్",
        s,
    )

    # Wind speed km/h (before generic km/mm rules)
    s = re.sub(
        rf"{_NUM_RE}\s*(?:కి\.?\s*మీ\.?\s*/\s*గం\.?|km\s*/?\s*h|kmph)",
        lambda m: f"గంటకు {num_to_telugu_words(float(m.group(1)))} కిలోమీటర్లు",
        s,
        flags=re.IGNORECASE,
    )

    # Rainfall mm
    s = re.sub(
        rf"{_NUM_RE}\s*(?:మి\.?\s*మీ\.?|mm\b)",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} మిల్లీమీటర్లు",
        s,
        flags=re.IGNORECASE,
    )

    # Weights & volumes
    s = re.sub(
        rf"{_NUM_RE}\s*(?:కి\.?\s*గ్రా\.?|kgs?\b)",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} కిలోగ్రాములు",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        rf"{_NUM_RE}\s*(?:గ్రా\.?|grams?\b)",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} గ్రాములు",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        rf"{_NUM_RE}\s*(?:మి\.?\s*లీ\.?|ml\b)",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} మిల్లీలీటర్లు",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        rf"{_NUM_RE}\s*(?:లీ\.?|litres?\b|liters?\b)",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} లీటర్లు",
        s,
        flags=re.IGNORECASE,
    )

    # Percentages
    s = re.sub(
        rf"{_NUM_RE}\s*%",
        lambda m: f"{num_to_telugu_words(float(m.group(1)))} శాతం",
        s,
    )

    # Remaining standalone numbers
    s = re.sub(
        _NUM_RE,
        lambda m: num_to_telugu_words(float(m.group(1))),
        s,
    )

    # Replace remaining symbols forbidden in speech_te
    s = s.replace("°", " డిగ్రీలు ").replace("%", " శాతం ").replace("/", " ")
    s = s.replace("–", " ").replace("—", " ").replace("|", ", ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _is_abbreviation_tail(text: str) -> bool:
    """Return True if text ends with a known abbreviation or single list number like '1.'."""
    stripped = text.rstrip()
    low = stripped.lower()
    if any(low.endswith(abbr) for abbr in _ABBREV_ENDINGS):
        return True
    # Single numbered list prefix e.g. "1." or "2."
    if re.search(r"(?:^|\s)\d+\.$", stripped):
        return True
    return False


class SentenceSplitter:
    """Incrementally splits streamed LLM text into complete sentences without breaking decimals/abbreviations."""

    def __init__(self, *, min_chars: int = 8) -> None:
        self._buf = ""
        self._min_chars = min_chars

    def feed(self, delta: str) -> list[str]:
        if not delta:
            return []
        self._buf += delta
        out: list[str] = []

        while True:
            split_idx = self._find_split_index(self._buf)
            if split_idx is None:
                break
            candidate = self._buf[:split_idx].strip()
            self._buf = self._buf[split_idx:].lstrip()
            if not candidate:
                continue
            if len(candidate) < self._min_chars:
                # Re-attach very short fragment so TTS isn't invoked on tiny noise
                self._buf = f"{candidate} {self._buf}"
                break
            out.append(candidate)
        return out

    def flush(self) -> list[str]:
        tail = self._buf.strip()
        self._buf = ""
        return [tail] if tail else []

    def _find_split_index(self, text: str) -> Optional[int]:
        n = len(text)
        for i, ch in enumerate(text):
            if ch == "\n":
                # Split on newline when we already have a meaningful line
                if text[:i].strip():
                    return i + 1
                continue

            if ch in ".!?।":
                # Must be followed by whitespace or newline (don't split on 31.5 or mid-token)
                if i + 1 >= n:
                    continue
                nxt = text[i + 1]
                if not nxt.isspace():
                    continue
                # Avoid splitting on decimals like "31. " (unlikely) or abbreviations like "మి.మీ. "
                if ch == "." and _is_abbreviation_tail(text[: i + 1]):
                    continue
                return i + 1
        return None


def split_sentences(text: str) -> list[str]:
    """Convenience helper to split a full Telugu string into clean sentences."""
    splitter = SentenceSplitter(min_chars=4)
    parts = splitter.feed(text or "")
    parts.extend(splitter.flush())
    return parts


def _format_single_day(d: dict[str, Any], loc: str, current: Optional[dict[str, Any]], flags: dict[str, bool]) -> tuple[str, str]:
    day_disp = date_to_telugu(d["date"], speech=False)
    day_sp = date_to_telugu(d["date"], speech=True)
    rain_mm = float(d.get("rain_mm") or 0.0)
    rain_pct = int(d.get("rain_chance_pct") or 0)
    high_c = float(d.get("high_c") or 0.0)
    low_c = float(d.get("low_c") or 0.0)
    wind_kmh = float(d.get("max_wind_kmh") or 0.0)
    hum = d.get("humidity_avg_pct")
    win = _RAIN_WINDOW_TE.get(d.get("rain_window") or "", "")

    disp_parts = [f"{loc} {day_disp} వాతావరణం:"]
    sp_parts = [f"{loc} {day_sp} వాతావరణం చెబుతున్నాను. <Pauses>"]

    if current and current.get("temp_c") is not None:
        tc = float(current["temp_c"])
        disp_parts.append(f"ప్రస్తుతం {_clean_num_str(tc)}°C.")
        sp_parts.append(f"ప్రస్తుతం {num_to_telugu_words(tc)} డిగ్రీల సెల్సియస్ ఉంది.")

    disp_parts.append(
        f"గరిష్ఠం {_clean_num_str(high_c)}°C, కనిష్ఠం {_clean_num_str(low_c)}°C."
    )
    sp_parts.append(
        f"గరిష్ఠ ఉష్ణోగ్రత {num_to_telugu_words(high_c)} డిగ్రీల సెల్సియస్, "
        f"కనిష్ఠ ఉష్ణోగ్రత {num_to_telugu_words(low_c)} డిగ్రీల సెల్సియస్. <Pauses>"
    )

    if rain_mm > 0 or rain_pct > 0:
        win_disp = f" ({win})" if win else ""
        win_sp = f" {win} సమయంలో" if win else ""
        disp_parts.append(
            f"వర్షం {_clean_num_str(rain_mm)} మి.మీ., అవకాశం {rain_pct}%{win_disp}."
        )
        sp_parts.append(
            f"వర్షం {num_to_telugu_words(rain_mm)} మిల్లీమీటర్లు పడే అవకాశం {num_to_telugu_words(rain_pct)} శాతం{win_sp} ఉంది."
        )
    else:
        disp_parts.append("వర్షం అవకాశం లేదు (0 మి.మీ., 0%).")
        sp_parts.append("వర్షం పడే అవకాశం లేదు.")

    disp_parts.append(f"గాలి వేగం {_clean_num_str(wind_kmh)} కి.మీ./గం.")
    sp_parts.append(f"గాలి వేగం గంటకు {num_to_telugu_words(wind_kmh)} కిలోమీటర్లు.")

    if hum is not None:
        disp_parts.append(f"తేమ {int(hum)}%.")
        sp_parts.append(f"గాలిలో తేమ {num_to_telugu_words(int(hum))} శాతం.")

    if flags.get("heavy_rain_alert"):
        msg = "భారీ వర్షం సూచన ఉంది; పొలంలో నీటి నిల్వ కాకుండా చూసుకోండి."
        disp_parts.append(msg)
        sp_parts.append(f"<Pauses> <Sigh> {msg}")
    elif flags.get("avoid_spray"):
        msg = "గాలి లేదా వర్షం కారణంగా మందుల పిచికారీ వాయిదా వేయడం మంచిది."
        disp_parts.append(msg)
        sp_parts.append(f"<Pauses> <Slow> {msg}")
    elif flags.get("heat_stress"):
        msg = "ఎండ ఎక్కువగా ఉంటుంది; పంటకు తగినంత నీరు అందించండి."
        disp_parts.append(msg)
        sp_parts.append(f"<Pauses> <Exhales> {msg}")

    return " ".join(disp_parts), " ".join(sp_parts)


def _format_range(rs: dict[str, Any], focus_days: list[dict[str, Any]], loc: str, flags: dict[str, bool]) -> tuple[str, str]:
    n = int(rs.get("num_days") or len(focus_days))
    t_min = float(rs.get("temp_min_c") or 0.0)
    t_max = float(rs.get("temp_max_c") or 0.0)
    tot_rain = float(rs.get("total_rain_mm") or 0.0)
    rainy_days = int(rs.get("rainy_days_count") or 0)
    max_wind = float(rs.get("max_wind_kmh") or 0.0)
    peak_date_disp = date_to_telugu(rs.get("peak_rain_date", ""), speech=False)
    peak_date_sp = date_to_telugu(rs.get("peak_rain_date", ""), speech=True)
    peak_rain = float(rs.get("peak_rain_mm") or 0.0)

    disp_lines = [
        f"{loc} వచ్చే {n} రోజుల వాతావరణం: ఉష్ణోగ్రత {_clean_num_str(t_min)}°C నుండి {_clean_num_str(t_max)}°C మధ్య ఉంటుంది.",
        f"మొత్తం వర్షం {_clean_num_str(tot_rain)} మి.మీ., వర్షం పడే రోజులు {rainy_days}, గరిష్ఠ గాలి వేగం {_clean_num_str(max_wind)} కి.మీ./గం.",
    ]
    sp_lines = [
        f"{loc} వచ్చే {num_to_telugu_words(n)} రోజుల వాతావరణం చెబుతున్నాను. <Pauses>",
        f"ఉష్ణోగ్రత {num_to_telugu_words(t_min)} నుండి {num_to_telugu_words(t_max)} డిగ్రీల సెల్సియస్ మధ్య ఉంటుంది.",
        f"మొత్తం వర్షం {num_to_telugu_words(tot_rain)} మిల్లీమీటర్లు పడే అవకాశం ఉంది.",
    ]

    if rainy_days > 0 and peak_rain > 0:
        disp_lines.append(f"అధిక వర్షం {peak_date_disp} ({_clean_num_str(peak_rain)} మి.మీ.).")
        sp_lines.append(
            f"<Pauses> మొత్తం {num_to_telugu_words(rainy_days)} రోజులు వర్షం పడవచ్చు. ముఖ్యంగా {peak_date_sp} నాడు {num_to_telugu_words(peak_rain)} మిల్లీమీటర్ల వర్షం పడే అవకాశం ఉంది."
        )
    else:
        disp_lines.append("ఈ వారం ఎక్కువగా పొడి వాతావరణం ఉంటుంది.")
        sp_lines.append("ఈ రోజుల్లో ఎక్కువగా పొడి వాతావరణమే ఉంటుంది.")

    if flags.get("heavy_rain_alert"):
        msg = "భారీ వర్షం వచ్చే అవకాశం ఉంది; పంట భద్రత చర్యలు తీసుకోండి."
        disp_lines.append(msg)
        sp_lines.append(f"<Pauses> <Sigh> {msg}")
    elif flags.get("heat_stress"):
        msg = "ఎండ ఎక్కువగా ఉంటుంది; సరైన సమయంలో నీరు పెట్టండి."
        disp_lines.append(msg)
        sp_lines.append(f"<Pauses> <Exhales> {msg}")

    return " ".join(disp_lines), " ".join(sp_lines)


def format_weather_te(weather: dict[str, Any]) -> tuple[str, str]:
    """Deterministically format weather_result into grounded (display_te, speech_te)."""
    if not weather:
        msg = "వాతావరణ సమాచారం ప్రస్తుతం అందుబాటులో లేదు."
        return msg, msg

    if not weather.get("ok"):
        reason = weather.get("reason")
        if reason == "missing_location":
            msg = "వాతావరణం చెప్పాలంటే దయచేసి మీ గ్రామం పేరు లేదా GPS లొకేషన్ ఇవ్వండి."
            return msg, msg
        if reason == "location_not_found":
            req = weather.get("requested_location", "ఆ ప్రాంతం")
            msg = f"{req} లొకేషన్ దొరకలేదు. దయచేసి గ్రామం మరియు జిల్లా పేరును స్పష్టంగా చెప్పండి."
            return msg, msg
        msg = "ప్రస్తుతం వాతావరణ సమాచారం పొందలేకపోయాము. దయచేసి కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి."
        return msg, msg

    loc = weather.get("location") or "మీ ప్రాంతం"
    flags = weather.get("advice_flags") or {}
    if weather.get("mode") == "range" and weather.get("range_summary"):
        return _format_range(weather["range_summary"], weather.get("focus_days") or [], loc, flags)

    focus_day = weather.get("focus_day")
    if focus_day:
        return _format_single_day(focus_day, loc, weather.get("current"), flags)

    msg = "వాతావరణ వివరాలు లభించలేదు."
    return msg, msg


# ---------------------------------------------------------------------------
# Spoken Telugu number words -> digits (inverse of num_to_telugu_words) so the
# safety layer can validate numbers in speech_te / display text written as words.
# ---------------------------------------------------------------------------

_NUM_WORD_TO_INT: dict[str, int] = {w: v for v, w in _ONES.items()}
_TENS_WORD_TO_INT: dict[str, int] = {w: v for v, w in _TENS.items()}
_PUNCT_SPLIT_RE = re.compile(r"^([^\w\u0C00-\u0C7F]*)(.*?)([^\w\u0C00-\u0C7F]*)$", re.DOTALL)


def _classify_num_word(core: str) -> Optional[tuple[str, int]]:
    if core in _TENS_WORD_TO_INT:
        return "tens", _TENS_WORD_TO_INT[core]
    if core in _NUM_WORD_TO_INT:
        val = _NUM_WORD_TO_INT[core]
        return ("digit" if val < 10 else "teen"), val
    if core == "వందల":
        return "hmul", 100
    if core in ("వంద", "నూట"):
        return "hundred", 100
    if core == "పాయింట్":
        return "point", 0
    return None


def _parse_number_run(toks: list[tuple[str, int]]) -> list[str]:
    out: list[str] = []
    i, n = 0, len(toks)
    while i < n:
        kind, val = toks[i]
        if kind in ("hmul", "point"):
            i += 1
            continue
        text: Optional[str] = None
        num = 0
        has_hundred = False
        if kind == "digit" and i + 1 < n and toks[i + 1][0] == "hmul":
            num, has_hundred, i = val * 100, True, i + 2
        elif kind == "hundred":
            num, has_hundred, i = 100, True, i + 1

        if has_hundred or kind in ("tens", "teen"):
            if not has_hundred:
                num, i = val, i + 1
            # After a hundred: optional tens | teen. After a bare tens: nothing but a ones digit.
            if has_hundred and i < n and toks[i][0] == "tens":
                num, i = num + toks[i][1], i + 1
                has_tens = True
            elif has_hundred and i < n and toks[i][0] == "teen":
                num, i = num + toks[i][1], i + 1
                has_tens = False
            else:
                has_tens = kind == "tens"
            if (
                (has_hundred or has_tens)
                and i < n
                and toks[i][0] == "digit"
                and toks[i][1] > 0
                and not (i + 1 < n and toks[i + 1][0] == "hmul")
            ):
                num, i = num + toks[i][1], i + 1
        else:  # bare digit word(s)
            j = i
            while j < n and toks[j][0] == "digit":
                j += 1
            if j - i >= 4:  # digit-by-digit reading of 4+ digit numbers
                text = "".join(str(t[1]) for t in toks[i:j])
                i = j
            else:
                num, i = val, i + 1
        s = text if text is not None else str(num)
        if i + 1 < n and toks[i][0] == "point" and toks[i + 1][0] == "digit":
            s = f"{s}.{toks[i + 1][1]}"
            i += 2
        out.append(s)
    return out


def words_to_digits_te(text: str) -> str:
    """Replace runs of Telugu number words (e.g. 'ముప్పై రెండు పాయింట్ ఐదు') with digits ('32.5')."""
    if not text:
        return ""
    matches = list(re.finditer(r"\S+", text))
    pieces: list[str] = []
    last = 0
    i = 0
    while i < len(matches):
        lead, core, trail = _PUNCT_SPLIT_RE.match(matches[i].group(0)).groups()  # type: ignore[union-attr]
        cls = _classify_num_word(core)
        if cls is None:
            i += 1
            continue
        toks = [cls]
        first_lead = lead
        run_trail = trail
        j = i
        while not run_trail and j + 1 < len(matches):
            nl, nc, nt = _PUNCT_SPLIT_RE.match(matches[j + 1].group(0)).groups()  # type: ignore[union-attr]
            ncls = _classify_num_word(nc) if not nl else None
            if ncls is None:
                break
            toks.append(ncls)
            run_trail = nt
            j += 1
        nums = _parse_number_run(toks)
        pieces.append(text[last : matches[i].start()])
        pieces.append(first_lead + " ".join(nums) + run_trail)
        last = matches[j].end()
        i = j + 1
    pieces.append(text[last:])
    return "".join(pieces)


_TAG_SPLIT_RE = re.compile(r"(<[^<>]{1,40}>)")


def normalize_speech_preserving_tags(text: str) -> str:
    """Run normalize_for_speech_te on each text segment while keeping inline <Audio> tags intact."""
    if not text:
        return ""
    out: list[str] = []
    for part in _TAG_SPLIT_RE.split(text):
        if not part:
            continue
        out.append(part if _TAG_SPLIT_RE.fullmatch(part) else normalize_for_speech_te(part))
    return re.sub(r"\s+", " ", " ".join(out)).strip()
