"""Unit tests for fertilizer dose calculation, weather aggregation/providers, Telugu numbers, doctor vision model, and safety validation."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest

from app.agents.doctor import doctor_node
from app.agents.fertilizer import compute_totals_for_area, missing_info_followup_te
from app.agents.safety import validate_answer_safety, validate_weather_numbers
from app.agents.weather import compute_advice_flags, select_forecast_window, weather_node
from app.agents.writer import writer_node
from app.services.openmeteo import normalize_openmeteo_response, wmo_code_to_summary
from app.services.openweather import _pick_best_geo_item, group_forecast_by_ist_date
from app.utils.telugu_numbers import (
    ALLOWED_AUDIO_TAGS,
    format_weather_te,
    has_disallowed_speech_chars,
    num_to_telugu_words,
    sanitize_speech_audio_tags,
    strip_audio_tags,
)

IST = ZoneInfo("Asia/Kolkata")


def test_compute_totals_for_area():
    row = {
        "crop": "paddy",
        "stage": "basal",
        "season": "kharif",
        "soil": "loam",
        "n_kg_acre": 16,
        "p2o5_kg_acre": 24,
        "k2o_kg_acre": 16,
        "source_url": "https://example.org/paddy",
        "source_page": 12,
        "reviewed": False,
    }
    res = compute_totals_for_area(row, 2.5)
    assert res["total"]["n_kg"] == 40.0
    assert res["total"]["p2o5_kg"] == 60.0
    assert res["total"]["k2o_kg"] == 40.0
    assert res["source_page"] == 12
    assert res["reviewed"] is False


def test_missing_crop_or_stage_followup():
    assert missing_info_followup_te(None, None) is not None
    assert missing_info_followup_te(None, "basal") is not None
    assert missing_info_followup_te("paddy", None) is not None
    assert missing_info_followup_te("paddy", "basal") is None


def test_group_forecast_by_ist_date():
    # 2026-07-01 18:00 UTC is 2026-07-01 23:30 IST
    # 2026-07-01 21:00 UTC is 2026-07-02 02:30 IST (next IST date!)
    raw = {
        "list": [
            {
                "dt": 1782928800,  # 2026-07-01 18:00 UTC
                "main": {"temp_max": 33.0, "temp_min": 26.0, "humidity": 70, "feels_like": 35.0},
                "wind": {"speed": 3.5, "gust": 5.0},
                "rain": {"3h": 2.4},
                "pop": 0.6,
                "weather": [{"description": "light rain"}],
            },
            {
                "dt": 1782939600,  # 2026-07-01 21:00 UTC -> 2026-07-02 IST
                "main": {"temp_max": 28.0, "temp_min": 24.0, "humidity": 80, "feels_like": 29.0},
                "wind": {"speed": 6.0, "gust": 8.0},
                "rain": {"3h": 5.1},
                "pop": 0.85,
                "weather": [{"description": "moderate rain"}],
            },
            {
                "dt": 1782950400,  # 2026-07-02 00:00 UTC -> 2026-07-02 IST
                "main": {"temp_max": 31.0, "temp_min": 25.0, "humidity": 65, "feels_like": 33.0},
                "wind": {"speed": 4.0},
                "rain": {"3h": 1.2},
                "pop": 0.4,
                "weather": [{"description": "scattered clouds"}],
            },
            {
                "dt": 1782961200,  # 2026-07-02 03:00 UTC -> 2026-07-02 IST
                "main": {"temp_max": 30.0, "temp_min": 25.0, "humidity": 62, "feels_like": 32.0},
                "wind": {"speed": 3.0},
                "pop": 0.2,
                "weather": [{"description": "scattered clouds"}],
            },
        ]
    }
    days = group_forecast_by_ist_date(raw)
    assert len(days) == 2
    assert days[0]["rain_mm"] == 2.4
    assert days[1]["rain_mm"] == 6.3
    assert days[1]["high_c"] == 31.0
    assert days[1]["low_c"] == 24.0
    assert days[1]["max_wind_ms"] == 6.0
    assert days[1]["rain_chance_pct"] == 85
    # Severity-based summary should pick moderate rain over frequent scattered clouds
    assert days[1]["summary"] == "moderate rain"
    assert days[1]["is_partial_day"] is True
    assert days[1]["rain_window"] == "night"
    assert days[1]["humidity_avg_pct"] is not None


def test_pick_best_geo_item_prefers_karnataka():
    items = [
        {"name": "Bellary", "state": "Tamil Nadu", "lat": 10.0, "lon": 78.0},
        {"name": "Ballari", "state": "Karnataka", "lat": 15.14, "lon": 76.92},
    ]
    picked = _pick_best_geo_item(items)
    assert picked["state"] == "Karnataka"


def test_openmeteo_normalization_and_wmo_codes():
    today = datetime.now(IST).date()
    dates = [(today + timedelta(days=i)).isoformat() for i in range(7)]
    raw = {
        "current": {
            "temperature_2m": 29.4,
            "apparent_temperature": 31.0,
            "relative_humidity_2m": 60,
            "precipitation": 0.0,
            "wind_speed_10m": 12.2,
            "weather_code": 2,
        },
        "daily": {
            "time": dates,
            "temperature_2m_max": [31.0 + i * 0.5 for i in range(7)],
            "temperature_2m_min": [21.0] * 7,
            "apparent_temperature_max": [33.0] * 7,
            "precipitation_sum": [0.0, 4.5, 0.0, 18.0, 0.0, 0.0, 2.0],
            "precipitation_probability_max": [10, 75, 20, 90, 5, 10, 55],
            "wind_speed_10m_max": [12.0, 18.5, 10.0, 24.0, 9.0, 11.0, 16.0],
            "wind_gusts_10m_max": [22.0] * 7,
            "weather_code": [1, 61, 2, 65, 0, 1, 80],
        },
        "hourly": {
            "time": [f"{dates[1]}T15:00", f"{dates[1]}T16:00"],
            "precipitation_probability": [70, 75],
            "precipitation": [2.0, 2.5],
            "relative_humidity_2m": [78, 82],
            "wind_speed_10m": [16.0, 18.5],
        },
    }
    norm = normalize_openmeteo_response(raw, lat=12.97, lon=77.59, model_label="ecmwf_ifs025")
    assert len(norm["days"]) == 7
    assert norm["current"]["temp_c"] == 29.4
    assert norm["days"][1]["rain_window"] == "afternoon"
    assert norm["days"][3]["summary"] == wmo_code_to_summary(65)


def test_select_forecast_window_day_and_week():
    today = datetime.now(IST).date()
    days = [
        {
            "date": (today + timedelta(days=i)).isoformat(),
            "high_c": 30.0 + i,
            "low_c": 20.0,
            "rain_mm": 10.0 if i == 3 else 0.0,
            "rain_chance_pct": 80 if i == 3 else 10,
            "max_wind_kmh": 14.0,
            "summary": "light rain" if i == 3 else "clear sky",
        }
        for i in range(7)
    ]

    w_today = select_forecast_window(days, timeframe="today")
    assert w_today["mode"] == "single"
    assert w_today["focus_days"][0]["date"] == today.isoformat()

    w_dat = select_forecast_window(days, timeframe="day_after_tomorrow")
    assert w_dat["mode"] == "single"
    assert w_dat["focus_days"][0]["date"] == (today + timedelta(days=2)).isoformat()

    w_spec = select_forecast_window(days, timeframe="specific_day", target_date=(today + timedelta(days=4)).isoformat())
    assert w_spec["focus_days"][0]["date"] == (today + timedelta(days=4)).isoformat()

    w_week = select_forecast_window(days, timeframe="week", num_days=7)
    assert w_week["mode"] == "range"
    assert len(w_week["focus_days"]) == 7
    assert w_week["range_summary"]["total_rain_mm"] == 10.0
    assert w_week["range_summary"]["rainy_days_count"] == 1
    assert w_week["range_summary"]["peak_rain_date"] == (today + timedelta(days=3)).isoformat()


def test_telugu_numbers_and_format_weather_te():
    assert "నాలుగు పాయింట్ రెండు" == num_to_telugu_words(4.2)
    assert "డెబ్బై" == num_to_telugu_words(70)
    today = datetime.now(IST).date()
    days = [
        {
            "date": (today + timedelta(days=i)).isoformat(),
            "high_c": 31.5,
            "low_c": 22.0,
            "rain_mm": 4.2,
            "rain_chance_pct": 70,
            "max_wind_kmh": 18.0,
            "humidity_avg_pct": 65,
            "rain_window": "afternoon",
            "summary": "light rain",
        }
        for i in range(7)
    ]
    w_single = {
        "ok": True,
        "location": "Mysuru",
        "mode": "single",
        "focus_day": days[1],
        "focus_days": [days[1]],
        "range_summary": None,
        "advice_flags": compute_advice_flags([days[1]]),
    }
    disp, sp = format_weather_te(w_single)
    assert "31.5°C" in disp
    assert "4.2 మి.మీ." in disp
    assert has_disallowed_speech_chars(sp) is False
    assert validate_weather_numbers(disp, w_single) == []


def test_weather_number_safety_catches_hallucination():
    w = {
        "ok": True,
        "location": "Bengaluru",
        "mode": "single",
        "focus_day": {"high_c": 30.0, "low_c": 20.0, "rain_mm": 2.0, "rain_chance_pct": 40, "max_wind_kmh": 12.0},
        "focus_days": [{"high_c": 30.0, "low_c": 20.0, "rain_mm": 2.0, "rain_chance_pct": 40, "max_wind_kmh": 12.0}],
    }
    assert validate_weather_numbers("గరిష్ఠం 30°C, వర్షం 2 mm, అవకాశం 40%", w) == []
    violations = validate_weather_numbers("గరిష్ఠం 45°C, వర్షం 99 mm", w)
    assert len(violations) == 2


@pytest.mark.asyncio
async def test_weather_node_query_address_overrides_saved_gps():
    today = datetime.now(IST).date().isoformat()
    fake_forecast = {
        "days": [
            {
                "date": today,
                "high_c": 32.0,
                "low_c": 21.0,
                "rain_mm": 0.0,
                "rain_chance_pct": 10,
                "max_wind_kmh": 10.0,
                "summary": "clear sky",
            }
        ],
        "current": None,
        "source": "Open-Meteo",
        "cache_hit": False,
    }
    mock_geo = AsyncMock(return_value={"name": "Mysuru", "district": "Mysuru", "state": "Karnataka", "lat": 12.3, "lon": 76.64})
    mock_om = AsyncMock(return_value=fake_forecast)
    with (
        patch("app.agents.weather.geocode_village", new=mock_geo),
        patch("app.agents.weather.get_7day_forecast_openmeteo", new=mock_om),
    ):
        out = await weather_node(
            {
                "profile": {"lat": 12.97, "lon": 77.59, "village": "Bengaluru"},
                "extracted_location_query": "Mysuru",
                "timeframe": "today",
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )
    mock_geo.assert_awaited_once()
    mock_om.assert_awaited_once_with(12.3, 76.64, forecast_days=7)
    assert out["weather_result"]["location_source"] == "query_address"
    assert "Mysuru" in out["weather_result"]["location"]


@pytest.mark.asyncio
async def test_weather_node_unknown_explicit_address_does_not_fallback_to_gps():
    with patch("app.agents.weather.geocode_village", new=AsyncMock(return_value=None)):
        out = await weather_node(
            {
                "profile": {"lat": 12.97, "lon": 77.59, "village": "Bengaluru"},
                "extracted_location_query": "NonExistentPlaceXYZ",
                "timeframe": "tomorrow",
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )
    assert out["weather_result"]["ok"] is False
    assert out["weather_result"]["reason"] == "location_not_found"


@pytest.mark.asyncio
async def test_doctor_node_uses_vision_model_from_settings():
    fake_json = '{"image_clear": true, "likely_issue": "leaf spot", "confidence": "medium", "next_step": "visit KVK"}'
    mock_llm = AsyncMock(return_value=fake_json)
    with (
        patch("app.agents.doctor.llm", new=mock_llm),
        patch("app.agents.doctor.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_VISION_MODEL = "gemini-2.5-flash"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        out = await doctor_node(
            {
                "photo_bytes": b"fakejpeg",
                "photo_mime": "image/jpeg",
                "transcript": "check leaf",
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )
    assert mock_llm.call_args.kwargs["model"] == "gemini-2.5-flash"
    assert out["traces"][0]["model"] == "gemini-2.5-flash"


@pytest.mark.asyncio
async def test_writer_repairs_digits_in_speech_te_for_weather():
    today = datetime.now(IST).date().isoformat()
    w = {
        "ok": True,
        "location": "Mysuru",
        "mode": "single",
        "focus_day": {"date": today, "high_c": 31.0, "low_c": 21.0, "rain_mm": 3.5, "rain_chance_pct": 60, "max_wind_kmh": 14.0},
        "focus_days": [{"date": today, "high_c": 31.0, "low_c": 21.0, "rain_mm": 3.5, "rain_chance_pct": 60, "max_wind_kmh": 14.0}],
        "advice_flags": {"avoid_spray": True},
    }
    mock_llm = AsyncMock(
        return_value='{"display_te": "Mysuru: 31°C, 3.5 mm, 60%", "speech_te": "Mysuru 31°C 60%"}'
    )
    with (
        patch("app.agents.writer.llm", new=mock_llm),
        patch("app.agents.writer.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test-key"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        out = await writer_node(
            {"transcript": "ఈరోజు వాతావరణం", "weather_result": w, "agents_run": [], "traces": [], "errors": []}
        )
    assert has_disallowed_speech_chars(out["speech_te"]) is False


def test_safety_allows_matching_fertilizer_dose():
    fert = {
        "ok": True,
        "acres": 2.0,
        "per_acre": {"n_kg": 16.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
        "total": {"n_kg": 32.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
    }
    passed, violations = validate_answer_safety("2 ఎకరాలకు 32 kg నత్రజని వేయండి.", fert, None, ["fertilizer"])
    assert passed is True
    assert violations == []


def test_safety_rejects_hallucinated_fertilizer_dose():
    fert = {
        "ok": True,
        "acres": 2.0,
        "per_acre": {"n_kg": 16.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
        "total": {"n_kg": 32.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
    }
    passed, violations = validate_answer_safety("2 ఎకరాలకు 75 kg యూరియా వేయండి.", fert, None, ["fertilizer"])
    assert passed is False
    assert len(violations) > 0


def test_safety_rejects_pesticide_dose_from_doctor():
    doc = {"ok": True, "image_clear": True, "likely_issue": "leaf spot", "confidence": "medium", "next_step": "visit KVK"}
    passed, violations = validate_answer_safety("పురుగుమందు 5 ml పిచికారీ చేయండి.", None, doc, ["doctor"])
    assert passed is False
    assert len(violations) > 0


def test_audio_tag_helpers():
    assert len(ALLOWED_AUDIO_TAGS) == 13
    assert strip_audio_tags("<Excited> నమస్కారం! <Pauses> ఈరోజు వాతావరణం బాగుంది.") == "నమస్కారం! ఈరోజు వాతావరణం బాగుంది."
    sanitized = sanitize_speech_audio_tags("<clears throat> నమస్కారం! <pauses> <FakeTag> జాగ్రత్తగా ఉండండి <sigh>.")
    assert "<Clears throat>" in sanitized
    assert "<Pauses>" in sanitized
    assert "<Sigh>" in sanitized
    assert "<FakeTag>" not in sanitized
    assert has_disallowed_speech_chars(sanitized) is False


@pytest.mark.asyncio
async def test_writer_outputs_clean_display_and_tagged_speech():
    mock_llm = AsyncMock(
        return_value=(
            '{"display_te": "<Excited> నమస్కారం! ఈరోజు వాతావరణం బాగుంది.", '
            '"speech_te": "<clears throat> నమస్కారం! <giggle> <Unknown> ఈరోజు వాతావరణం చాలా బాగుంది. <sniffles> జాగ్రత్త."}'
        )
    )
    history_5 = [
        {"human": f"Q{i}", "ai": f"A{i}"}
        for i in range(1, 6)
    ]
    with (
        patch("app.agents.writer.llm", new=mock_llm),
        patch("app.agents.writer.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test-key"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        out = await writer_node(
            {
                "transcript": "నమస్కారం",
                "history": history_5,
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )

    sys_inst = mock_llm.call_args.kwargs["system_instruction"]
    for tag in ALLOWED_AUDIO_TAGS:
        assert tag in sys_inst
    prompt_sent = mock_llm.call_args.args[0]
    # Only the last 3 pairs (Q3/A3, Q4/A4, Q5/A5) should be sent
    assert "Q1" not in prompt_sent and "Q2" not in prompt_sent
    assert "Q3" in prompt_sent and "Q4" in prompt_sent and "Q5" in prompt_sent
    assert "<" not in out["display_te"]
    assert "<Clears throat>" in out["speech_te"]
    assert "<Giggle>" in out["speech_te"]
    assert "<Sniffles>" in out["speech_te"]
    assert "<Unknown>" not in out["speech_te"]


@pytest.mark.asyncio
async def test_router_includes_max_three_history_pairs():
    from app.agents.router import router_node

    mock_llm = AsyncMock(return_value='{"intents": ["weather"], "timeframe": "tomorrow"}')
    history_5 = [{"human": f"TurnH{i}", "ai": f"TurnA{i}"} for i in range(1, 6)]
    with (
        patch("app.agents.router.llm", new=mock_llm),
        patch("app.agents.router.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test-key"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        await router_node(
            {
                "transcript": "మరి రేపు?",
                "history": history_5,
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )

    prompt_sent = mock_llm.call_args.args[0]
    assert "TurnH1" not in prompt_sent and "TurnH2" not in prompt_sent
    assert "TurnH3" in prompt_sent and "TurnH4" in prompt_sent and "TurnH5" in prompt_sent
