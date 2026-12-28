"""Tests for parallel text + TTS streaming helpers and /api/ask/stream SSE endpoint."""

from __future__ import annotations

import asyncio
import base64
import json
import struct
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.gnani import parse_wav_header, wrap_pcm_as_wav
from app.services.streaming import stream_kisan_response
from app.utils.telugu_numbers import (
    SentenceSplitter,
    has_disallowed_speech_chars,
    normalize_for_speech_te,
)


def _parse_sse(raw_text: str) -> list[dict]:
    events = []
    for block in raw_text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_sentence_splitter_handles_decimals_and_abbreviations():
    splitter = SentenceSplitter(min_chars=8)
    out = []
    out.extend(splitter.feed("రేపు గుంటూరులో ఉష్ణోగ్రత 31.5°C ఉంటుంది. "))
    out.extend(splitter.feed("వర్షం 4.2 మి.మీ. పడే అవకాశం ఉంది! "))
    out.extend(splitter.feed("పంట జాగ్రత్తగా చూసుకోండి"))
    out.extend(splitter.flush())
    assert len(out) == 3
    assert "31.5°C" in out[0]
    assert "4.2 మి.మీ." in out[1]
    assert "పంట జాగ్రత్తగా" in out[2]


def test_normalize_for_speech_te_removes_digits_and_symbols():
    display = "రేపు ఉష్ణోగ్రత 31.5°C, వర్షం 4.2 మి.మీ., అవకాశం 70%, గాలి వేగం 18 కి.మీ./గం. (2099-01-01)."
    spoken = normalize_for_speech_te(display)
    assert not has_disallowed_speech_chars(spoken), f"Unexpected chars in: {spoken}"
    assert "డిగ్రీల సెల్సియస్" in spoken
    assert "మిల్లీమీటర్లు" in spoken
    assert "శాతం" in spoken
    assert "గంటకు" in spoken


def test_wav_header_roundtrip_and_streaming_marker():
    pcm = struct.pack("<8h", 0, 100, -100, 500, -500, 1000, -1000, 0)
    wav = wrap_pcm_as_wav(pcm, sample_rate=24000, channels=1, bits_per_sample=16)
    offset, sr, ch, bps = parse_wav_header(wav)
    assert offset == 44
    assert (sr, ch, bps) == (24000, 1, 16)
    assert wav[offset:] == pcm

    # Simulate Gnani SSE streaming WAV header with 0xFFFFFFFF placeholder length
    streaming_hdr = bytearray(wav[:44])
    struct.pack_into("<I", streaming_hdr, 4, 0xFFFFFFFF)
    struct.pack_into("<I", streaming_hdr, 40, 0xFFFFFFFF)
    offset2, sr2, ch2, bps2 = parse_wav_header(bytes(streaming_hdr) + pcm)
    assert offset2 == 44
    assert (sr2, ch2, bps2) == (24000, 1, 16)


@pytest.mark.asyncio
async def test_stream_serializes_tts_requests_and_keeps_order():
    """Never run two Gnani TTS requests concurrently (prevents HTTP 429 skipping sentence 0)."""
    in_flight = 0
    max_in_flight = 0
    call_order: list[str] = []

    async def fake_stream_writer(_state):
        async def _gen():
            yield "Jalapura ఈరోజు వాతావరణం: ప్రస్తుతం 25.7°C. "
            await asyncio.sleep(0.01)
            yield "గరిష్ఠం 30.5°C, కనిష్ఠం 20.7°C."

        return "fake-llm", _gen()

    async def fake_tts_stream(text, **_kwargs):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        call_order.append(text)
        try:
            await asyncio.sleep(0.03)
            if "Jalapura" in text:
                yield b"\x01\x00\x02\x00", 24000, 1
            else:
                yield b"\x03\x00\x04\x00", 24000, 1
        finally:
            in_flight -= 1

    async def fake_router(_state):
        return {"intents": ["general"], "agents_run": ["router"], "traces": []}

    async def fake_agents(_state):
        return {}

    with (
        patch("app.services.streaming.router_node", new=fake_router),
        patch("app.services.streaming.run_agents_node", new=fake_agents),
        patch("app.services.streaming.stream_writer_display_te", new=fake_stream_writer),
        patch("app.services.streaming.tts_stream_pcm", new=fake_tts_stream),
        patch("app.services.streaming.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test"
        mock_settings.return_value.GEMINI_MODEL = "fake-llm"
        mock_settings.return_value.GNANI_API_KEY = "test"
        mock_settings.return_value.GNANI_TTS_VOICE = "Shubham"
        mock_settings.return_value.GNANI_TTS_MODEL = "timbre-v3.0"

        chunks = []
        async for sse in stream_kisan_response(
            initial_state={
                "request_id": "req-1",
                "session_id": None,
                "transcript": "వాతావరణం చెప్పండి",
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        ):
            chunks.append(sse)

    assert max_in_flight == 1, f"Expected max 1 concurrent TTS call, got {max_in_flight}"
    assert "Jalapura" in call_order[0]
    events = _parse_sse("".join(chunks))
    audio_events = [e for e in events if e["type"] == "audio_chunk"]
    assert [e["seq"] for e in audio_events] == [0, 1]
    assert base64.b64decode(audio_events[0]["pcm_base64"]) == b"\x01\x00\x02\x00"
    assert base64.b64decode(audio_events[1]["pcm_base64"]) == b"\x03\x00\x04\x00"
    done = events[-1]
    assert done["type"] == "done"
    assert done["safety_passed"] is True
    assert "Jalapura" in done["answer"]


@pytest.mark.asyncio
async def test_tts_stream_pcm_retries_on_429_before_emitting():
    """Verify HTTP 429 from Gnani SSE retries cleanly and yields PCM audio."""
    from contextlib import asynccontextmanager

    from app.services import gnani

    pcm = struct.pack("<4h", 10, 20, -10, -20)
    wav_chunk = gnani.wrap_pcm_as_wav(pcm, sample_rate=24000, channels=1)
    sse_line = f'data: {json.dumps({"chunk_index": 0, "audio": base64.b64encode(wav_chunk).decode("ascii"), "is_final": True})}'

    attempts = 0

    class FakeResp:
        def __init__(self, status_code: int, lines: list[str] | None = None):
            self.status_code = status_code
            self._lines = lines or []

        async def aread(self):
            return b'{"detail":{"error_code":"RATE_LIMITED"}}'

        async def aiter_lines(self):
            for ln in self._lines:
                yield ln

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        @asynccontextmanager
        async def stream(self, *_args, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                yield FakeResp(429)
            else:
                yield FakeResp(200, [sse_line])

    with (
        patch("app.services.gnani.get_cached_audio_bytes", new=AsyncMock(return_value=None)),
        patch("app.services.gnani.put_cached_audio_bytes", new=AsyncMock(return_value=None)),
        patch("app.services.gnani.httpx.AsyncClient", new=FakeClient),
        patch("app.services.gnani.asyncio.sleep", new=AsyncMock(return_value=None)),
        patch("app.services.gnani.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GNANI_API_KEY = "test"
        mock_settings.return_value.GNANI_TTS_VOICE = "Shubham"
        mock_settings.return_value.GNANI_TTS_MODEL = "timbre-v3.0"

        out = [chunk async for chunk in gnani.tts_stream_pcm("Jalapura ఈరోజు వాతావరణం.")]

    assert attempts == 2
    assert len(out) == 1
    assert out[0][0] == pcm
    assert out[0][1] == 24000
    assert out[0][2] == 1


@pytest.mark.asyncio
async def test_stream_replaces_unsafe_fertilizer_dose_before_tts():
    """Ungrounded dose in streamed sentence triggers replace_text and blocks unsafe TTS."""
    spoken_texts: list[str] = []

    async def fake_stream_writer(_state):
        async def _gen():
            yield "మీ పొలానికి 99 కిలోల యూరియా వేయండి. "
            yield "ఇది మంచి ఫలితం ఇస్తుంది."

        return "fake-llm", _gen()

    async def fake_tts_stream(text, **_kwargs):
        spoken_texts.append(text)
        yield b"\x01\x00\x02\x00", 24000, 1

    async def fake_router(_state):
        return {"intents": ["fertilizer"], "agents_run": ["router"], "traces": []}

    async def fake_agents(_state):
        return {}

    with (
        patch("app.services.streaming.router_node", new=fake_router),
        patch("app.services.streaming.run_agents_node", new=fake_agents),
        patch("app.services.streaming.stream_writer_display_te", new=fake_stream_writer),
        patch("app.services.streaming.tts_stream_pcm", new=fake_tts_stream),
        patch("app.services.streaming.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test"
        mock_settings.return_value.GEMINI_MODEL = "fake-llm"
        mock_settings.return_value.GNANI_API_KEY = "test"
        mock_settings.return_value.GNANI_TTS_VOICE = "Shubham"
        mock_settings.return_value.GNANI_TTS_MODEL = "timbre-v3.0"

        chunks = []
        async for sse in stream_kisan_response(
            initial_state={
                "request_id": "req-2",
                "session_id": None,
                "transcript": "యూరియా ఎంత వేయాలి?",
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        ):
            chunks.append(sse)

    events = _parse_sse("".join(chunks))
    assert any(e["type"] == "replace_text" for e in events)
    assert all("99" not in t and "తొంభై" not in t for t in spoken_texts)
    done = events[-1]
    assert done["safety_passed"] is False
    assert "భద్రతా తనిఖీ" in done["answer"]


def test_api_ask_stream_endpoint_weather_mocked():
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

    async def fake_tts_stream(_text, **_kwargs):
        yield b"\x00\x00\x10\x00", 24000, 1

    with (
        patch("app.agents.router.get_settings") as mock_router_settings,
        patch("app.agents.weather.geocode_village", new=AsyncMock(return_value={"name": "Mysuru", "district": "Mysuru", "lat": 12.3, "lon": 76.64})),
        patch("app.agents.weather.get_7day_forecast_openmeteo", new=AsyncMock(return_value=fake_forecast)),
        patch("app.main.create_request", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000003")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
        patch("app.services.streaming.tts_stream_pcm", new=fake_tts_stream),
        patch("app.services.streaming.get_settings") as mock_stream_settings,
        patch("app.main.get_settings") as mock_main_settings,
    ):
        mock_router_settings.return_value.GEMINI_API_KEY = ""
        mock_router_settings.return_value.GEMINI_MODEL = ""
        mock_stream_settings.return_value.GEMINI_API_KEY = ""
        mock_stream_settings.return_value.GEMINI_MODEL = ""
        mock_stream_settings.return_value.GNANI_API_KEY = "test"
        mock_stream_settings.return_value.GNANI_TTS_VOICE = "Shubham"
        mock_stream_settings.return_value.GNANI_TTS_MODEL = "timbre-v3.0"
        mock_main_settings.return_value.RATE_LIMIT_REQUESTS = 100
        mock_main_settings.return_value.RATE_LIMIT_WINDOW_SECONDS = 60
        mock_main_settings.return_value.MAX_TEXT_CHARS = 1000
        mock_main_settings.return_value.GNANI_API_KEY = "test"
        mock_main_settings.return_value.GNANI_TTS_VOICE = "Shubham"

        client = TestClient(app)
        r = client.post("/api/ask/stream", data={"text": "రేపు వర్షం పడుతుందా?", "village": "Mysuru"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse(r.text)
        types = [e["type"] for e in events]
        assert "start" in types
        assert "transcript" in types
        assert "text_delta" in types
        assert "sentence_ready" in types
        assert "audio_chunk" in types
        assert events[-1]["type"] == "done"
        assert "4.2" in events[-1]["answer"]
        assert events[-1]["safety_passed"] is True


@pytest.mark.asyncio
async def test_tts_stream_mp3_retries_429_and_streams_chunks():
    from contextlib import asynccontextmanager

    from app.services import gnani

    mp3_bytes = b"\xff\xfb\x94\xc4" + (b"\x11" * 1600)
    sse_line = f'data: {json.dumps({"chunk_index": 1, "audio": base64.b64encode(mp3_bytes).decode("ascii"), "is_final": True})}'
    attempts = 0

    class FakeResp:
        def __init__(self, status_code: int, lines: list[str] | None = None):
            self.status_code = status_code
            self._lines = lines or []

        async def aread(self):
            return b'{"detail":{"error_code":"RATE_LIMITED"}}'

        async def aiter_lines(self):
            for ln in self._lines:
                yield ln

    class FakeClient:
        @asynccontextmanager
        async def stream(self, *_args, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                yield FakeResp(429)
            else:
                yield FakeResp(200, [sse_line])

    with (
        patch("app.services.gnani.get_cached_audio_bytes", new=AsyncMock(return_value=None)),
        patch("app.services.gnani.put_cached_audio_bytes", new=AsyncMock(return_value=None)),
        patch("app.services.gnani.get_shared_http_client", return_value=FakeClient()),
        patch("app.services.gnani.asyncio.sleep", new=AsyncMock(return_value=None)),
        patch("app.services.gnani.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GNANI_API_KEY = "test"
        mock_settings.return_value.GNANI_TTS_VOICE = "Shubham"
        mock_settings.return_value.GNANI_TTS_MODEL = "timbre-v3.0"

        chunks = [c async for c in gnani.tts_stream_mp3("<Excited> నమస్కారం!")]

    assert attempts == 2
    assert b"".join(chunks) == mp3_bytes


@pytest.mark.asyncio
async def test_router_fastpath_and_model_overrides():
    from app.agents.router import router_node

    mock_llm = AsyncMock(return_value='{"intents": ["weather"], "location_query": "Guntur", "timeframe": "tomorrow"}')
    with (
        patch("app.agents.router.llm", new=mock_llm),
        patch("app.agents.router.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        mock_settings.return_value.GEMINI_ROUTER_MODEL = "gemini-2.5-flash"

        # 1. Pure short greeting -> skips LLM (~1ms fast-path)
        out_greet = await router_node({"transcript": "హలో, ఎలా ఉన్నారు?", "agents_run": [], "traces": [], "errors": []})
        assert out_greet["router_source"] == "rules_fastpath"
        assert mock_llm.await_count == 0

        # 2. Local weather with saved GPS and no place cue -> skips LLM
        out_local = await router_node({
            "transcript": "రేపు వర్షం పడుతుందా?",
            "profile": {"lat": 16.3, "lon": 80.4},
            "agents_run": [],
            "traces": [],
            "errors": [],
        })
        assert out_local["router_source"] == "rules_fastpath"
        assert mock_llm.await_count == 0

        # 3. Weather with place name -> calls override GEMINI_ROUTER_MODEL
        out_place = await router_node({
            "transcript": "గుంటూరులో రేపు వర్షం పడుతుందా?",
            "profile": {"lat": 16.3, "lon": 80.4},
            "agents_run": [],
            "traces": [],
            "errors": [],
        })
        assert out_place["router_source"] == "gemini"
        assert mock_llm.await_count == 1
        assert mock_llm.call_args.kwargs["model"] == "gemini-2.5-flash"


def test_api_ask_fast_streams_answer_then_mp3_chunks():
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

    async def fake_mp3_stream(_text, **_kwargs):
        yield b"\xff\xfb\x94\xc4chunk1"
        yield b"chunk2"

    with (
        patch("app.agents.router.get_settings") as mock_router_settings,
        patch("app.agents.writer.get_settings") as mock_writer_settings,
        patch("app.agents.weather.geocode_village", new=AsyncMock(return_value={"name": "Mysuru", "district": "Mysuru", "lat": 12.3, "lon": 76.64})),
        patch("app.agents.weather.get_7day_forecast_openmeteo", new=AsyncMock(return_value=fake_forecast)),
        patch("app.main.create_request", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000004")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
        patch("app.main.tts_stream_mp3", new=fake_mp3_stream),
        patch("app.main.get_settings") as mock_main_settings,
    ):
        mock_router_settings.return_value.GEMINI_API_KEY = ""
        mock_router_settings.return_value.GEMINI_MODEL = ""
        mock_router_settings.return_value.GEMINI_ROUTER_MODEL = ""
        mock_writer_settings.return_value.GEMINI_API_KEY = ""
        mock_writer_settings.return_value.GEMINI_MODEL = ""
        mock_writer_settings.return_value.GEMINI_WRITER_MODEL = ""
        mock_main_settings.return_value.RATE_LIMIT_REQUESTS = 100
        mock_main_settings.return_value.RATE_LIMIT_WINDOW_SECONDS = 60
        mock_main_settings.return_value.MAX_TEXT_CHARS = 1000
        mock_main_settings.return_value.GNANI_API_KEY = "test"
        mock_main_settings.return_value.GNANI_TTS_VOICE = "Shubham"
        mock_main_settings.return_value.GNANI_TTS_MODEL = "timbre-v3.0"

        client = TestClient(app)
        r = client.post("/api/ask/fast", data={"text": "రేపు వర్షం పడుతుందా?", "village": "Mysuru"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse(r.text)
        types = [e["type"] for e in events]
        assert types.index("answer") < types.index("audio_chunk")
        assert "audio_end" in types
        assert events[-1]["type"] == "done"
        audio_events = [e for e in events if e["type"] == "audio_chunk"]
        assert len(audio_events) == 2
        assert audio_events[0]["content_type"] == "audio/mpeg"
        assert base64.b64decode(audio_events[0]["mp3_base64"]) == b"\xff\xfb\x94\xc4chunk1"
