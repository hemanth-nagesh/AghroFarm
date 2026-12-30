"""Tests for structured UI card payloads and their inclusion in /api/ask and /api/ask/fast."""

import json
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.utils.ui_cards import build_ui_cards


def _parse_sse(text: str) -> list[dict]:
    return [json.loads(b[5:].strip()) for b in text.split("\n\n") if b.strip().startswith("data:")]


def test_build_ui_cards_safety_gate_returns_empty():
    state = {
        "safety_passed": False,
        "weather_result": {"ok": True, "location": "Raichur", "focus_day": {"high_c": 35}},
        "fertilizer_result": {"ok": True, "crop": "paddy", "stage": "basal", "acres": 2, "per_acre": {}, "total": {}},
    }
    assert build_ui_cards(state) == {}


def test_build_ui_cards_weather_single_and_range():
    single = build_ui_cards(
        {
            "safety_passed": True,
            "weather_result": {
                "ok": True,
                "location": "Raichur",
                "mode": "single",
                "timeframe": "tomorrow",
                "focus_day": {
                    "date": "2099-01-01",
                    "high_c": 33.0,
                    "low_c": 22.0,
                    "rain_mm": 6.4,
                    "rain_chance_pct": 80,
                    "max_wind_kmh": 19.5,
                    "humidity_avg_pct": 70,
                    "rain_window": "evening",
                    "summary": "moderate rain",
                    "extra_unused": "skip_me",
                },
                "advice_flags": {"avoid_spray": True, "heavy_rain_alert": False, "heat_stress": False},
            },
        }
    )
    assert "weather" in single
    assert single["weather"]["location"] == "Raichur"
    assert single["weather"]["focus_day"]["rain_window"] == "evening"
    assert "extra_unused" not in single["weather"]["focus_day"]
    assert single["weather"]["advice_flags"]["avoid_spray"] is True

    rng = build_ui_cards(
        {
            "weather_result": {
                "ok": True,
                "location": "Mysuru",
                "mode": "range",
                "timeframe": "week",
                "range_summary": {"num_days": 7, "total_rain_mm": 24.0, "rainy_days_count": 3},
                "advice_flags": {"heavy_rain_alert": True},
            }
        }
    )
    assert rng["weather"]["mode"] == "range"
    assert rng["weather"]["range_summary"]["num_days"] == 7


def test_build_ui_cards_fertilizer_and_followups():
    ok = build_ui_cards(
        {
            "fertilizer_result": {
                "ok": True,
                "crop": "paddy",
                "stage": "tillering",
                "acres": 2.0,
                "per_acre": {"n_kg": 16.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
                "total": {"n_kg": 32.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
                "reviewed": False,
                "source_url": "https://example.org",
            }
        }
    )
    assert ok["fertilizer"]["total"]["n_kg"] == 32.0
    assert ok["fertilizer"]["reviewed"] is False

    # Missing both
    f_both = build_ui_cards(
        {
            "fertilizer_result": {"ok": False, "reason": "missing_crop_or_stage"},
            "profile": {},
        }
    )
    assert f_both["followup"] == {"kind": "crop_and_stage", "crop": None}

    # Missing crop only
    f_crop = build_ui_cards(
        {
            "fertilizer_result": {"ok": False, "reason": "missing_crop_or_stage"},
            "extracted_stage": "basal",
            "profile": {},
        }
    )
    assert f_crop["followup"] == {"kind": "crop", "crop": None}

    # Missing stage only (crop from profile)
    f_stage = build_ui_cards(
        {
            "fertilizer_result": {"ok": False, "reason": "missing_crop_or_stage"},
            "profile": {"crop": "paddy"},
        }
    )
    assert f_stage["followup"] == {"kind": "stage", "crop": "paddy"}


def test_build_ui_cards_crop_doctor_and_web():
    cards = build_ui_cards(
        {
            "crop_result": {
                "ok": True,
                "recommendations": [
                    {"crop": "groundnut", "reason": "Drought tolerant", "water_need": "low", "source_url": "u1"},
                    {"crop": "redgram", "reason": "Good for red soil", "water_need": "low", "source_url": "u2"},
                    {"crop": "maize", "reason": "Moderate rain", "water_need": "medium", "source_url": "u3"},
                    {"crop": "cotton", "reason": "Extra trimmed", "water_need": "medium", "source_url": "u4"},
                ],
            },
            "doctor_result": {
                "ok": True,
                "image_clear": False,
                "likely_issue": "unknown",
                "confidence": "low",
                "next_step": "retake",
                "ask_retake_reason": "blurry",
            },
            "web_result": {
                "ok": True,
                "topic": "price",
                "commodity": "redgram",
                "district": "Raichur",
                "has_trusted_sources": True,
                "used_open_web": False,
            },
        }
    )
    assert len(cards["crop"]["recommendations"]) == 3
    assert cards["doctor"]["image_clear"] is False
    assert cards["doctor"]["ask_retake_reason"] == "blurry"
    assert cards["web"]["topic"] == "price"
    assert cards["web"]["has_trusted_sources"] is True


def test_api_ask_and_fast_include_cards():
    forecast = {
        "city": "Mysuru",
        "lat": 12.3,
        "lon": 76.64,
        "current": None,
        "cache_hit": False,
        "source": "Open-Meteo",
        "days": [
            {
                "date": "2099-01-01",
                "rain_mm": 4.2,
                "high_c": 31.5,
                "low_c": 23.0,
                "max_wind_kmh": 18.0,
                "rain_chance_pct": 70,
                "summary": "light rain",
                "rain_window": "afternoon",
                "humidity_avg_pct": 65,
            }
        ],
    }

    with (
        patch("app.agents.router.get_settings") as rs,
        patch("app.agents.writer.get_settings") as ws,
        patch(
            "app.agents.weather.geocode_village",
            new=AsyncMock(return_value={"name": "Mysuru", "district": "Mysuru", "lat": 12.3, "lon": 76.64}),
        ),
        patch("app.agents.weather.get_7day_forecast_openmeteo", new=AsyncMock(return_value=forecast)),
        patch("app.main.create_request", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000010")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
        patch("app.main.get_settings") as ms,
    ):
        for s in (rs, ws):
            s.return_value.GEMINI_API_KEY = ""
            s.return_value.GEMINI_MODEL = ""
            s.return_value.GEMINI_ROUTER_MODEL = ""
            s.return_value.GEMINI_WRITER_MODEL = ""
        ms.return_value.RATE_LIMIT_REQUESTS = 100
        ms.return_value.RATE_LIMIT_WINDOW_SECONDS = 60
        ms.return_value.MAX_TEXT_CHARS = 1000
        ms.return_value.GNANI_API_KEY = ""
        ms.return_value.GNANI_TTS_VOICE = ""

        client = TestClient(app)

        r_sync = client.post("/api/ask", data={"text": "రేపు వర్షం పడుతుందా?", "village": "Mysuru"})
        assert r_sync.status_code == 200
        body = r_sync.json()
        assert body["cards"]["weather"]["location"] == "Mysuru"
        assert body["cards"]["weather"]["advice_flags"]["avoid_spray"] is True

        r_fast = client.post("/api/ask/fast", data={"text": "రేపు వర్షం పడుతుందా?", "village": "Mysuru"})
        assert r_fast.status_code == 200
        events = _parse_sse(r_fast.text)
        ans_evt = next(e for e in events if e["type"] == "answer")
        done_evt = next(e for e in events if e["type"] == "done")
        assert ans_evt["cards"]["weather"]["location"] == "Mysuru"
        assert done_evt["cards"]["weather"]["focus_day"]["rain_mm"] == 4.2
