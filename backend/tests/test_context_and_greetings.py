"""Tests for greeting suppression (especially in speech_te audio) and multi-turn context."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.agents.doctor import doctor_node
from app.agents.router import _can_skip_llm_router, route_by_rules
from app.agents.writer import (
    _deterministic_fallback_te,
    build_writer_context,
    build_writer_system_instruction,
    is_first_conversation_turn,
    strip_leading_greeting,
    user_greeted,
    writer_node,
)
from app.main import _history_cache, app
from app.utils.ui_cards import build_ui_cards


def test_user_greeted_multilingual():
    assert user_greeted("నమస్కారం")
    assert user_greeted("నమస్తే అండీ, రేపు వర్షం పడుతుందా?")
    assert user_greeted("ನಮಸ್ಕಾರ, ಇಂದು ಹವಾಮಾನ ಹೇಗಿದೆ?")
    assert user_greeted("Hello, what crop should I grow?")
    assert user_greeted("Hi there")
    assert not user_greeted("రేపు వర్షం పడుతుందా?")
    assert not user_greeted("రెండు ఎకరాల వరికి ఎంత యూరియా?")
    assert not user_greeted("this crop has spots")  # 'hi' inside 'this' must NOT match


def test_is_first_conversation_turn():
    now_iso = datetime.now(timezone.utc).isoformat()
    old_iso = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat()
    recent_iso = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()

    assert is_first_conversation_turn([]) is True
    assert is_first_conversation_turn(None) is True
    assert is_first_conversation_turn([{"human": "hi", "ai": "hello", "created_at": recent_iso}]) is False
    assert is_first_conversation_turn([{"human": "hi", "ai": "hello", "created_at": now_iso}]) is False
    assert is_first_conversation_turn([{"human": "hi", "ai": "hello", "created_at": old_iso}]) is True
    # No timestamp means active history in-flight -> not first turn
    assert is_first_conversation_turn([{"human": "hi", "ai": "hello"}]) is False


def test_strip_leading_greeting_preserves_audio_tags():
    assert (
        strip_leading_greeting("<Excited> నమస్కారం! <Pauses> రేపు వర్షం పడే అవకాశం ఉంది.")
        == "<Excited> <Pauses> రేపు వర్షం పడే అవకాశం ఉంది."
    )
    assert (
        strip_leading_greeting("<Clears throat> నమస్కారం రైతు మిత్రా! వరి పంటకు నీరు పెట్టండి.")
        == "<Clears throat> వరి పంటకు నీరు పెట్టండి."
    )
    assert (
        strip_leading_greeting("నమస్కారం అండీ, గుంటూరులో రేపు ఎండ ఉంటుంది.")
        == "గుంటూరులో రేపు ఎండ ఉంటుంది."
    )
    assert (
        strip_leading_greeting("<Excited> ನಮಸ್ಕಾರ ರೈತ ಮಿತ್ರರೇ! ನಾಳೆ ಮಳೆ ಬರುವ ಸಾಧ್ಯತೆ ಇದೆ.")
        == "<Excited> ನಾಳೆ ಮಳೆ ಬರುವ ಸಾಧ್ಯತೆ ಇದೆ."
    )
    # Standalone greeting stays intact (guard: >= 6 non-tag chars must remain)
    assert strip_leading_greeting("నమస్కారం!") == "నమస్కారం!"
    assert strip_leading_greeting("<Excited> నమస్కారం!") == "<Excited> నమస్కారం!"
    # Non-greeting text is untouched
    assert strip_leading_greeting("రేపు వర్షం పడే అవకాశం ఉంది.") == "రేపు వర్షం పడే అవకాశం ఉంది."


def test_build_writer_context_and_prompt_rules():
    long_old_ai = "నమస్కారం! " + ("అ" * 300)
    history = [
        {"human": "q1", "ai": long_old_ai, "created_at": datetime.now(timezone.utc).isoformat()},
        {"human": "q2", "ai": "నమస్కారం! రేపు ఎండగా ఉంటుంది.", "created_at": datetime.now(timezone.utc).isoformat()},
        {"human": "q3", "ai": "పత్తికి నీరు పెట్టండి.", "created_at": datetime.now(timezone.utc).isoformat()},
    ]
    ctx = build_writer_context(
        {
            "transcript": "మరి వర్షం?",
            "history": history,
            "profile": {"village": "Raichur", "crop": "cotton", "acres": 3, "extra_ignored": "x"},
        }
    )
    assert ctx["conversation_state"]["turn_number"] == 4
    assert ctx["conversation_state"]["is_first_turn"] is False
    assert ctx["conversation_state"]["user_greeted"] is False
    assert ctx["conversation_state"]["allow_greeting"] is False
    assert ctx["farm_profile"] == {"village": "Raichur", "crop": "cotton", "acres": 3}
    # Prior AI greetings stripped & oldest reply compacted
    assert not ctx["conversation_history"][0]["ai"].startswith("నమస్కారం")
    assert ctx["conversation_history"][0]["ai"].endswith("…")
    assert len(ctx["conversation_history"][0]["ai"]) <= 240
    assert not ctx["conversation_history"][1]["ai"].startswith("నమస్కారం")

    sys_inst = build_writer_system_instruction(streaming=False)
    assert "allow_greeting" in sys_inst
    assert "NEVER invent extra greetings" in sys_inst


@pytest.mark.asyncio
async def test_writer_node_greeting_rules_turn1_turn2_turn3():
    fake_llm_reply = json.dumps(
        {
            "display_te": "నమస్కారం! రేపు రాయచూరులో వర్షం పడే అవకాశం లేదు.",
            "speech_te": "<Excited> నమస్కారం అండీ! <Pauses> రేపు రాయచూరులో వర్షం పడే అవకాశం లేదు.",
        },
        ensure_ascii=False,
    )
    settings = MagicMock(GEMINI_API_KEY="k", GEMINI_MODEL="gemma-test", GEMINI_WRITER_MODEL="")
    now_iso = datetime.now(timezone.utc).isoformat()

    with (
        patch("app.agents.writer.get_settings", return_value=settings),
        patch("app.agents.writer.llm", new=AsyncMock(return_value=fake_llm_reply)),
    ):
        # Turn 1: greeting allowed
        out1 = await writer_node({"transcript": "రేపు వర్షం పడుతుందా?", "history": []})
        assert out1["display_te"].startswith("నమస్కారం!")
        assert "నమస్కారం అండీ!" in out1["speech_te"]

        # Turn 2: no greeting in user message -> stripped from BOTH display_te and speech_te
        out2 = await writer_node(
            {
                "transcript": "రేపు వర్షం పడుతుందా?",
                "history": [{"human": "ముందు ప్రశ్న", "ai": "ముందు సమాధానం", "created_at": now_iso}],
            }
        )
        assert not out2["display_te"].startswith("నమస్కారం")
        assert "నమస్కారం" not in out2["speech_te"]
        assert out2["speech_te"].startswith("<Excited> <Pauses> రేపు రాయచూరులో")

        # Turn 3: user explicitly greets -> greeting allowed again
        out3 = await writer_node(
            {
                "transcript": "నమస్కారం, రేపు వర్షం పడుతుందా?",
                "history": [{"human": "ముందు ప్రశ్న", "ai": "ముందు సమాధానం", "created_at": now_iso}],
            }
        )
        assert out3["display_te"].startswith("నమస్కారం!")
        assert "నమస్కారం అండీ!" in out3["speech_te"]


def test_deterministic_fallback_skips_greeting_after_turn1():
    now_iso = datetime.now(timezone.utc).isoformat()
    d1, s1 = _deterministic_fallback_te({"transcript": "ఏం చేయగలవు?", "history": []})
    assert d1.startswith("నమస్కారం!")
    assert "నమస్కారం!" in s1

    d2, s2 = _deterministic_fallback_te(
        {
            "transcript": "సరే చెప్పు",
            "history": [{"human": "hi", "ai": "hello", "created_at": now_iso}],
        }
    )
    assert not d2.startswith("నమస్కారం")
    assert "నమస్కారం" not in s2


def test_can_skip_llm_router_respects_history():
    profile = {"lat": 16.2, "lon": 77.35}
    w_rules = route_by_rules("రేపు వర్షం పడుతుందా?")
    assert _can_skip_llm_router("రేపు వర్షం పడుతుందా?", w_rules, profile, False, has_history=False) is True
    assert _can_skip_llm_router("రేపు వర్షం పడుతుందా?", w_rules, profile, False, has_history=True) is False

    web_rules = route_by_rules("కంది ధర ఎంత?")
    assert _can_skip_llm_router("కంది ధర ఎంత?", web_rules, profile, False, has_history=False) is True
    assert _can_skip_llm_router("కంది ధర ఎంత?", web_rules, profile, False, has_history=True) is False


@pytest.mark.asyncio
async def test_doctor_followup_and_ui_cards_skip_synthetic_card():
    out = await doctor_node(
        {
            "transcript": "దీనికి ఎన్ని రోజులు పడుతుంది?",
            "photo_bytes": None,
            "history": [{"human": "ఆకు ఫోటో", "ai": "ఆకు మచ్చ తెగులు కావచ్చు.", "agents": ["router", "doctor", "writer"]}],
            "agents_run": [],
            "traces": [],
            "errors": [],
        }
    )
    doc = out["doctor_result"]
    assert doc["ok"] is True
    assert doc["followup_on_previous_diagnosis"] is True
    cards = build_ui_cards({"safety_passed": True, "doctor_result": doc})
    assert "doctor" not in cards


def test_ask_fast_persists_before_tts_and_populates_history_cache():
    sid = str(uuid.uuid4())
    _history_cache.pop(sid, None)
    order: list[str] = []
    seen_histories: list[list[dict]] = []

    async def fake_ainvoke(state):
        seen_histories.append(list(state.get("history") or []))
        return {
            "display_te": "గుంటూరులో రేపు ఎండ ఉంటుంది.",
            "speech_te": "గుంటూరులో రేపు ఎండ ఉంటుంది.",
            "agents_run": ["router", "weather", "writer", "safety"],
            "traces": [],
            "safety_passed": True,
            "sources": [],
        }

    async def fake_create_request(*_args, **_kwargs):
        order.append("create_request")
        return str(uuid.uuid4())

    async def fake_tts_stream(*_args, **_kwargs):
        order.append("tts_start")
        # Turn must already be in memory cache BEFORE TTS finishes streaming
        assert len(_history_cache.get(sid) or []) >= 1
        yield b"FAKE_MP3"

    mock_settings = MagicMock(
        RATE_LIMIT_REQUESTS=100,
        RATE_LIMIT_WINDOW_SECONDS=60,
        MAX_TEXT_CHARS=1000,
        MAX_AUDIO_BYTES=5_000_000,
        MAX_PHOTO_BYTES=2_000_000,
        GNANI_API_KEY="gnani-test",
        GNANI_TTS_VOICE="voice-test",
        GNANI_TTS_MODEL="timbre-v3.0",
        TTS_CACHE_MAX_CHARS=160,
        TRUSTED_PROXY_HOPS=1,
    )

    try:
        with (
            patch("app.main.get_settings", return_value=mock_settings),
            patch("app.main.get_farm_profile", new=AsyncMock(return_value={})),
            patch("app.main.get_recent_conversation", new=AsyncMock(return_value=[])),
            patch("app.main.kisan_graph.ainvoke", new=AsyncMock(side_effect=fake_ainvoke)),
            patch("app.main.create_request", new=AsyncMock(side_effect=fake_create_request)),
            patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
            patch("app.main.tts_stream_mp3", side_effect=fake_tts_stream),
        ):
            client = TestClient(app)
            r1 = client.post("/api/ask/fast", data={"session_id": sid, "text": "గుంటూరు వాతావరణం"})
            assert r1.status_code == 200
            assert "create_request" in order

            r2 = client.post("/api/ask/fast", data={"session_id": sid, "text": "మరి రేపు?"})
            assert r2.status_code == 200

        assert seen_histories[0] == []
        assert len(seen_histories[1]) == 1
        assert seen_histories[1][0]["human"] == "గుంటూరు వాతావరణం"
        assert "weather" in seen_histories[1][0]["agents"]
    finally:
        _history_cache.pop(sid, None)
