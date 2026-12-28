"""API tests with mocked Gnani, Gemini, OpenWeatherMap, and DB calls."""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint():
    with patch("app.main.check_db_health", new=AsyncMock(return_value=(True, None))):
        client = TestClient(app)
        r = client.get("/api/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["database_connected"] is True

        r_head = client.head("/api/health")
        assert r_head.status_code == 200


def test_ask_text_weather_mocked():
    fake_forecast = {
        "city": "Mysuru",
        "lat": 12.3,
        "lon": 76.64,
        "current": None,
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
        "cache_hit": False,
        "source": "Open-Meteo",
    }
    with (
        patch("app.agents.router.get_settings") as mock_router_settings,
        patch("app.agents.weather.geocode_village", new=AsyncMock(return_value={"name": "Mysuru", "district": "Mysuru", "lat": 12.3, "lon": 76.64})),
        patch("app.agents.weather.get_7day_forecast_openmeteo", new=AsyncMock(return_value=fake_forecast)),
        patch("app.main.create_request", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000001")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
        patch("app.agents.writer.get_settings") as mock_writer_settings,
        patch("app.main.get_settings") as mock_main_settings,
    ):
        mock_router_settings.return_value.GEMINI_API_KEY = ""
        mock_router_settings.return_value.GEMINI_MODEL = ""
        mock_writer_settings.return_value.GEMINI_API_KEY = ""
        mock_writer_settings.return_value.GEMINI_MODEL = ""
        mock_main_settings.return_value.RATE_LIMIT_REQUESTS = 100
        mock_main_settings.return_value.RATE_LIMIT_WINDOW_SECONDS = 60
        mock_main_settings.return_value.MAX_TEXT_CHARS = 1000
        mock_main_settings.return_value.GNANI_API_KEY = ""
        mock_main_settings.return_value.GNANI_TTS_VOICE = ""

        client = TestClient(app)
        r = client.post("/api/ask", data={"text": "రేపు వర్షం పడుతుందా?", "village": "Mysuru"})
        assert r.status_code == 200
        body = r.json()
        assert "weather" in body["agents"]
        assert body["safety_passed"] is True
        assert "4.2" in body["answer"]


def test_reverse_geocode_endpoint():
    fake_rgeo = {
        "village": "Mandya",
        "district": "Mandya",
        "state": "Karnataka",
        "lat": 12.5218,
        "lon": 76.8951,
        "source": "nominatim",
    }
    with patch("app.main.reverse_geocode", new=AsyncMock(return_value=fake_rgeo)):
        client = TestClient(app)
        r = client.get("/api/reverse-geocode?lat=12.5218&lon=76.8951")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["village"] == "Mandya"
        assert body["state"] == "Karnataka"


def test_ask_fertilizer_missing_stage_returns_followup():
    with (
        patch("app.agents.router.get_settings") as mock_router_settings,
        patch("app.main.create_request", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000002")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
        patch("app.main.get_settings") as mock_main_settings,
    ):
        mock_router_settings.return_value.GEMINI_API_KEY = ""
        mock_router_settings.return_value.GEMINI_MODEL = ""
        mock_main_settings.return_value.RATE_LIMIT_REQUESTS = 100
        mock_main_settings.return_value.RATE_LIMIT_WINDOW_SECONDS = 60
        mock_main_settings.return_value.MAX_TEXT_CHARS = 1000
        mock_main_settings.return_value.GNANI_API_KEY = ""
        mock_main_settings.return_value.GNANI_TTS_VOICE = ""

        client = TestClient(app)
        r = client.post("/api/ask", data={"text": "వరికి ఎంత ఎరువు వేయాలి?"})
        assert r.status_code == 200
        body = r.json()
        assert body["followup"] is True
        assert "దశ" in body["answer"]
