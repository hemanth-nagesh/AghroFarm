"""Tests for safety hardening, reliability fixes, parallel agents, history and language support."""

import asyncio
import base64
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import main as app_main
from app.agents.safety import (
    safety_node,
    validate_answer_safety,
    validate_weather_numbers_all,
)
from app.agents.writer import writer_node
from app.main import app
from app.utils.telugu_numbers import (
    has_disallowed_speech_chars,
    normalize_speech_preserving_tags,
    num_to_telugu_words,
    words_to_digits_te,
)

FERT = {
    "ok": True,
    "crop": "paddy",
    "stage": "tillering",
    "acres": 2.0,
    "per_acre": {"n_kg": 16.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
    "total": {"n_kg": 32.0, "p2o5_kg": 0.0, "k2o_kg": 0.0},
}

WEATHER = {
    "ok": True,
    "location": "Mysuru",
    "mode": "single",
    "focus_day": {"date": "2099-01-01", "high_c": 31.5, "low_c": 23.0, "rain_mm": 4.2, "rain_chance_pct": 70, "max_wind_kmh": 14.0},
    "focus_days": [{"date": "2099-01-01", "high_c": 31.5, "low_c": 23.0, "rain_mm": 4.2, "rain_chance_pct": 70, "max_wind_kmh": 14.0}],
    "advice_flags": {},
}


# ---------------- Telugu number words ----------------


@pytest.mark.parametrize("value", [0, 5, 12, 16, 32, 33.6, 75, 100, 105, 120, 250, 307, 999, 0.5, 1000])
def test_words_to_digits_roundtrips_num_to_telugu_words(value):
    words = num_to_telugu_words(value)
    out = words_to_digits_te(f"{words} కిలోగ్రాములు వేయండి.")
    expected = str(int(value)) if float(value).is_integer() else str(value)
    assert out == f"{expected} కిలోగ్రాములు వేయండి."


def test_words_to_digits_keeps_adjacent_numbers_separate():
    assert words_to_digits_te("పది ఇరవై") == "10 20"
    assert words_to_digits_te("నమస్కారం రైతు") == "నమస్కారం రైతు"


def test_normalize_speech_preserves_audio_tags():
    out = normalize_speech_preserving_tags("<Pauses> 2 ఎకరాలకు 32 kg నత్రజని <Slow> 31°C")
    assert "<Pauses>" in out and "<Slow>" in out
    assert has_disallowed_speech_chars(out) is False


# ---------------- safety: speech_te + word-form numbers ----------------


def test_safety_rejects_spoken_word_hallucinated_dose():
    ok, _ = validate_answer_safety("రెండు ఎకరాలకు ముప్పై రెండు కిలోగ్రాములు వేయండి.", FERT, None, ["fertilizer"])
    assert ok is True
    bad, violations = validate_answer_safety("రెండు ఎకరాలకు డెబ్బై ఐదు కిలోలు యూరియా వేయండి.", FERT, None, ["fertilizer"])
    assert bad is False and violations


def test_safety_checks_speech_te_not_just_display():
    passed, violations = validate_answer_safety(
        "సరైన మోతాదు వేయండి.",
        FERT,
        None,
        ["fertilizer"],
        speech_te="<Slow> రెండు ఎకరాలకు డెబ్బై ఐదు కిలోగ్రాములు యూరియా వేయండి.",
    )
    assert passed is False and violations


def test_kilometres_are_not_mistaken_for_kilogram_doses():
    passed, _ = validate_answer_safety("గాలి వేగం గంటకు పద్నాలుగు కిలోమీటర్లు.", None, None, ["weather"])
    assert passed is True
    assert validate_weather_numbers_all("", WEATHER, "గంటకు పద్నాలుగు కిలోమీటర్లు.") == []
    assert validate_weather_numbers_all("", WEATHER, "గంటకు తొంభై కిలోమీటర్లు.")


@pytest.mark.asyncio
async def test_safety_node_mixed_intent_weather_violation_rebuilds_display_and_speech():
    out = await safety_node(
        {
            "transcript": "వాతావరణం మరియు ఎరువు",
            "display_te": "రేపు 99 మి.మీ. వర్షం. 2 ఎకరాలకు 32 కి.గ్రా. వేయండి.",
            "speech_te": "తొంభై తొమ్మిది మిల్లీమీటర్లు వర్షం.",
            "weather_result": WEATHER,
            "fertilizer_result": FERT,
            "intents": ["weather", "fertilizer"],
            "agents_run": [],
            "traces": [],
        }
    )
    assert "99" not in out["display_te"]
    assert "4.2" in out["display_te"]  # grounded weather retained
    assert "32" in out["display_te"]  # fertilizer answer not dropped
    assert not has_disallowed_speech_chars(out["speech_te"])
    assert "తొంభై తొమ్మిది" not in out["speech_te"]
    assert out["safety_notes"]


# ---------------- writer: speech repair for every intent ----------------


@pytest.mark.asyncio
async def test_writer_repairs_speech_digits_for_fertilizer_and_keeps_tags():
    llm = AsyncMock(
        return_value=json.dumps(
            {"display_te": "2 ఎకరాలకు 32 కి.గ్రా.", "speech_te": "<Slow> 2 ఎకరాలకు 32 kg నత్రజని వేయండి."}
        )
    )
    with patch("app.agents.writer.llm", new=llm), patch("app.agents.writer.get_settings") as gs:
        gs.return_value.GEMINI_API_KEY = "k"
        gs.return_value.GEMINI_MODEL = "m"
        out = await writer_node(
            {"transcript": "ఎరువు", "fertilizer_result": FERT, "agents_run": [], "traces": [], "errors": []}
        )
    assert "<Slow>" in out["speech_te"]
    assert has_disallowed_speech_chars(out["speech_te"]) is False


# ---------------- graph: concurrent agents, deterministic merge ----------------


@pytest.mark.asyncio
async def test_agents_run_concurrently_and_merge_traces_in_order():
    from app import graph

    def make(name, key, delay=0.2, needs=None):
        async def node(state):
            if needs:
                assert state.get(needs), f"{name} must see {needs}"
            await asyncio.sleep(delay)
            return {
                key: {"ok": True},
                "agents_run": list(state.get("agents_run") or []) + [name],
                "traces": list(state.get("traces") or []) + [{"step": name}],
                "errors": list(state.get("errors") or []),
            }

        return node

    with (
        patch.object(graph, "weather_node", make("weather", "weather_result")),
        patch.object(graph, "crop_node", make("crop", "crop_result", needs="weather_result")),
        patch.object(graph, "fertilizer_node", make("fertilizer", "fertilizer_result")),
        patch.object(graph, "doctor_node", make("doctor", "doctor_result")),
        patch.object(graph, "web_node", make("web", "web_result")),
    ):
        t0 = time.perf_counter()
        out = await graph.run_agents_node(
            {
                "intents": ["crop", "fertilizer", "doctor", "web_research"],
                "agents_run": ["router"],
                "traces": [{"step": "router"}],
                "errors": [],
            }
        )
        elapsed = time.perf_counter() - t0

    # weather->crop chain (0.4s) runs alongside fertilizer/doctor/web (0.2s): well under the 1.0s serial total
    assert elapsed < 0.75
    assert out["agents_run"] == ["router", "weather", "crop", "fertilizer", "doctor", "web"]
    assert [t["step"] for t in out["traces"]] == ["router", "weather", "crop", "fertilizer", "doctor", "web"]
    for key in ("weather_result", "crop_result", "fertilizer_result", "doctor_result", "web_result"):
        assert out[key] == {"ok": True}


# ---------------- rate limiting ----------------


def _req(xff=None, client="9.9.9.9"):
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (client, 1234)})


def test_client_ip_uses_trusted_proxy_hops():
    r = _req("1.1.1.1, 2.2.2.2")
    assert app_main._client_ip(r, SimpleNamespace(TRUSTED_PROXY_HOPS=1)) == "2.2.2.2"
    assert app_main._client_ip(r, SimpleNamespace(TRUSTED_PROXY_HOPS=2)) == "1.1.1.1"
    assert app_main._client_ip(r, SimpleNamespace(TRUSTED_PROXY_HOPS=0)) == "9.9.9.9"
    assert app_main._client_ip(_req(), SimpleNamespace(TRUSTED_PROXY_HOPS=1)) == "9.9.9.9"


def test_rate_limiter_evicts_idle_clients():
    app_main._rate_buckets.clear()
    app_main._rate_buckets["stale"].append(time.monotonic() - 1000)
    app_main._rate_calls = app_main._RATE_SWEEP_EVERY - 1
    with patch("app.main.get_settings") as gs:
        gs.return_value.RATE_LIMIT_WINDOW_SECONDS = 60
        gs.return_value.RATE_LIMIT_REQUESTS = 100
        app_main._check_rate_limit("fresh")
    assert "stale" not in app_main._rate_buckets
    assert "fresh" in app_main._rate_buckets
    app_main._rate_buckets.clear()


# ---------------- API: health, history, language, TTS cache ----------------


def test_health_does_not_leak_database_error():
    with patch("app.main.check_db_health", new=AsyncMock(return_value=(False, "postgres://user:pw@host/db failed"))):
        body = TestClient(app).get("/api/health").json()
    assert body["status"] == "degraded"
    assert "database_error" not in body
    assert "postgres://" not in json.dumps(body)


def test_history_endpoint_returns_turns_and_validates_uuid():
    sid = "00000000-0000-0000-0000-0000000000aa"
    rows = [{"id": "r1", "transcript": "రేపు వర్షమా?", "answer": "అవును.", "created_at": "2026-01-01T00:00:00"}]
    with patch("app.main.get_conversation_history", new=AsyncMock(return_value=rows)):
        client = TestClient(app)
        body = client.get(f"/api/history/{sid}?limit=5").json()
        assert body["turns"][0]["answer"] == "అవును."
        assert client.get("/api/history/not-a-uuid").status_code == 400


def _parse_sse(text):
    return [json.loads(b[5:].strip()) for b in text.split("\n\n") if b.strip().startswith("data:")]


def test_ask_fast_passes_language_and_skips_cache_for_long_answers():
    captured = {}

    async def fake_mp3(_text, **kwargs):
        captured.update(kwargs)
        yield b"\xff\xfb\x94\xc4chunk"

    forecast = {
        "city": "Mysuru", "lat": 12.3, "lon": 76.64, "current": None, "cache_hit": False, "source": "Open-Meteo",
        "days": [{"date": "2099-01-01", "rain_mm": 4.2, "high_c": 31.5, "low_c": 23.0, "max_wind_kmh": 18.0,
                  "rain_chance_pct": 70, "summary": "light rain", "rain_window": "afternoon", "humidity_avg_pct": 65}],
    }
    with (
        patch("app.agents.router.get_settings") as rs,
        patch("app.agents.writer.get_settings") as ws,
        patch("app.agents.weather.geocode_village", new=AsyncMock(return_value={"name": "Mysuru", "district": "Mysuru", "lat": 12.3, "lon": 76.64})),
        patch("app.agents.weather.get_7day_forecast_openmeteo", new=AsyncMock(return_value=forecast)),
        patch("app.main.create_request", new=AsyncMock(return_value="x")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
        patch("app.main.tts_stream_mp3", new=fake_mp3),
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
        ms.return_value.GNANI_API_KEY = "k"
        ms.return_value.GNANI_TTS_VOICE = "v"
        ms.return_value.GNANI_TTS_MODEL = "m"
        r = TestClient(app).post("/api/ask/fast", data={"text": "రేపు వర్షం పడుతుందా?", "village": "Mysuru", "lang": "kn"})
    events = _parse_sse(r.text)
    assert any(e["type"] == "audio_chunk" for e in events)
    assert captured["language"] == "kn-IN"
    assert captured["use_cache"] is False  # long dynamic answer: no Supabase cache round-trip


@pytest.mark.asyncio
async def test_tts_stream_mp3_use_cache_false_skips_storage_reads_and_writes():
    from contextlib import asynccontextmanager

    from app.services import gnani

    mp3 = b"\xff\xfb\x94\xc4" + b"\x11" * 1600
    line = f'data: {json.dumps({"audio": base64.b64encode(mp3).decode(), "is_final": True})}'

    class Resp:
        status_code = 200

        async def aiter_lines(self):
            yield line

    class Client:
        @asynccontextmanager
        async def stream(self, *_a, **_k):
            yield Resp()

    get_cached = AsyncMock(return_value=b"CACHED")
    put_cached = AsyncMock(return_value=None)
    with (
        patch("app.services.gnani.get_cached_audio_bytes", new=get_cached),
        patch("app.services.gnani.put_cached_audio_bytes", new=put_cached),
        patch("app.services.gnani.get_shared_http_client", return_value=Client()),
        patch("app.services.gnani.get_settings") as gs,
    ):
        gs.return_value.GNANI_API_KEY = "k"
        gs.return_value.GNANI_TTS_VOICE = "v"
        gs.return_value.GNANI_TTS_MODEL = "m"
        chunks = [c async for c in gnani.tts_stream_mp3("హలో", use_cache=False)]
        await asyncio.sleep(0)
    assert b"".join(chunks) == mp3
    get_cached.assert_not_awaited()
    put_cached.assert_not_called()
