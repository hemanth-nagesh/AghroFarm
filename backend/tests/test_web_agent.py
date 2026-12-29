"""Tests for web research agent, router fast-path, two-pass Tavily, Agmarknet, safety guardrails, and KB ingestion."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.agents.router import route_by_rules, router_node
from app.agents.safety import (
    SAFE_MSG_KN,
    SAFE_MSG_TE,
    safety_node,
    validate_answer_safety,
)
from app.agents.web import build_search_queries, web_node
from app.db.queries import _extract_sources_from_steps
from app.main import _maybe_ingest_web_kb, app
from app.services.tavily import is_trusted_url, tavily_search


# ---------------- Router fast-path & multilingual web intents ----------------


@pytest.mark.parametrize(
    "text,expected_topic,expected_commodity",
    [
        ("ఈ వారం పప్పుధాన్యాల రేటు ఎంత?", "price", "pulses"),
        ("ಟರ್ ಬೆಲೆ ಎಷ್ಟು?", "price", "redgram"),
        ("రాయచూరు కంది ధర ఎంత?", "price", "redgram"),
        ("cotton mandi rate today in Raichur", "price", "cotton"),
        ("is there a new drip subsidy?", "scheme", None),
        ("పీఎం కిసాన్ పథకం వివరాలు చెప్పండి", "scheme", None),
        ("PM-KISAN ಹೊಸ ಯೋಜನೆ ವಿವರ", "scheme", None),
        ("pink bollworm outbreak alert in Raichur", "alert", None),
        ("పత్తిలో మట్టి పురుగు హెచ్చరిక ఉందా?", "alert", None),
        ("what medicine for leaf spot?", "medicine", None),
        ("వరి ఆకు మచ్చ తెగులుకు ఏ మందు వాడాలి?", "medicine", None),
        ("ಎಲೆ ಚುಕ್ಕೆ ರೋಗಕ್ಕೆ ಯಾವ ಔಷಧಿ?", "medicine", None),
    ],
)
def test_router_web_research_keywords(text: str, expected_topic: str, expected_commodity: str | None):
    res = route_by_rules(text)
    assert "web_research" in res["intents"]
    assert res["web_topic"] == expected_topic
    if expected_commodity is not None:
        assert res["commodity"] == expected_commodity


def test_router_kannada_tur_boundary_does_not_match_litre():
    res = route_by_rules("ಒಂದು ಲೀಟರ್‌ಗೆ ಎಷ್ಟು?")
    assert res["commodity"] != "redgram"


def test_router_medicine_without_photo_skips_doctor_and_llm():
    res = route_by_rules("what medicine for leaf spot?", has_photo=False)
    assert res["intents"] == ["web_research"]
    assert res["web_topic"] == "medicine"


def test_router_medicine_with_photo_runs_doctor_and_web():
    res = route_by_rules("ఈ ఆకుకు ఏ మందు వేయాలి?", has_photo=True)
    assert "doctor" in res["intents"]
    assert "web_research" in res["intents"]


@pytest.mark.asyncio
async def test_router_node_fastpaths_web_research_without_llm():
    mock_llm = AsyncMock()
    with (
        patch("app.agents.router.llm", new=mock_llm),
        patch("app.agents.router.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test-key"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        mock_settings.return_value.GEMINI_ROUTER_MODEL = ""
        out = await router_node(
            {"transcript": "ఈ వారం పప్పుధాన్యాల రేటు ఎంత?", "agents_run": [], "traces": []}
        )
    mock_llm.assert_not_awaited()
    assert out["router_source"] == "rules_fastpath"
    assert out["intents"] == ["web_research"]
    assert out["web_topic"] == "price"
    assert out["extracted_commodity"] == "pulses"
    assert out["freshness"] == "this_week"


# ---------------- Tavily trusted domains, params, and cache ----------------


def test_is_trusted_url_strict_hostname_check():
    assert is_trusted_url("https://agmarknet.gov.in/SearchCmmMkt.aspx") is True
    assert is_trusted_url("https://www.icar.org.in/advisory") is True
    assert is_trusted_url("https://kvk.icar.gov.in/district") is True
    assert is_trusted_url("https://raitamitra.karnataka.gov.in/scheme") is True
    assert is_trusted_url("https://uasraichur.edu.in/pop") is True
    assert is_trusted_url("https://uasbangalore.edu.in/advisory") is True
    assert is_trusted_url("https://uasd.edu/bulletin") is True
    assert is_trusted_url("https://uahs.edu.in/news") is True
    assert is_trusted_url("https://ppqs.gov.in/divisions/cibrc") is True
    assert is_trusted_url("https://evil-icar.org.in.attacker.com/page") is False
    assert is_trusted_url("https://randomblog.com/paddy") is False
    assert is_trusted_url("") is False


@pytest.mark.asyncio
async def test_tavily_search_uses_advanced_cache_and_proper_freshness():
    fake_resp = MagicMock()
    fake_resp.raise_for_status = MagicMock()
    fake_resp.json.return_value = {
        "answer": "Drip subsidy is active in Karnataka.",
        "results": [
            {
                "title": "Raita Mitra Drip Subsidy",
                "url": "https://raitamitra.karnataka.gov.in/drip",
                "content": "Subsidy details for micro irrigation in Karnataka.",
                "score": 0.91,
            }
        ],
    }
    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=fake_resp)
    mock_set_cache = AsyncMock()

    with (
        patch("app.services.tavily.get_settings") as mock_settings,
        patch("app.services.tavily.get_shared_http_client", return_value=mock_client),
        patch("app.services.tavily.get_cache", new=AsyncMock(return_value=None)),
        patch("app.services.tavily.set_cache", new=mock_set_cache),
    ):
        mock_settings.return_value.TAVILY_API_KEY = "tvly-test"
        mock_settings.return_value.HTTP_TIMEOUT_SECONDS = 10.0

        res = await tavily_search(
            "Karnataka drip irrigation subsidy",
            include_domains=["raitamitra.karnataka.gov.in"],
            freshness="this_week",
            cache_ttl_seconds=86400,
        )

    assert res["cache_hit"] is False
    assert res["results"][0]["trusted"] is True
    posted = mock_client.post.call_args.kwargs["json"]
    assert posted["search_depth"] == "advanced"
    assert posted["max_results"] == 8
    assert posted["include_answer"] is True
    assert posted["time_range"] == "week"
    assert "days" not in posted  # days is news-only in Tavily
    mock_set_cache.assert_awaited_once()


# ---------------- Web agent orchestration ----------------


@pytest.mark.asyncio
async def test_build_search_queries_rewrites_with_gemini():
    mock_llm = AsyncMock(
        return_value=json.dumps(
            {
                "queries": [
                    "tur dal price Raichur APMC market rate today",
                    "current tur market price Karnataka December 2026",
                ]
            }
        )
    )
    with (
        patch("app.agents.web.llm", new=mock_llm),
        patch("app.agents.web.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test"
        mock_settings.return_value.GEMINI_ROUTER_MODEL = "gemini-2.5-flash"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"

        qs = await build_search_queries(
            "ಈ ವారం ಟರ್ ಬೆಲೆ ಎಷ್ಟು?",
            {"district": "Raichur"},
            topic="price",
            commodity="redgram",
            freshness="this_week",
        )
    assert len(qs) == 2
    assert "Raichur" in qs[0]


@pytest.mark.asyncio
async def test_web_node_two_pass_skips_open_web_when_trusted_hits_found():
    trusted_payload = {
        "query": "drip subsidy",
        "answer": "Karnataka provides micro-irrigation subsidy.",
        "results": [
            {
                "title": "Raita Mitra Micro Irrigation",
                "url": "https://raitamitra.karnataka.gov.in/micro-irrigation",
                "content": "Karnataka Krishi Bhagya and micro-irrigation subsidy information for farmers.",
                "text": "Karnataka Krishi Bhagya and micro-irrigation subsidy information for farmers.",
                "score": 0.9,
                "trusted": True,
                "source_type": "web",
            }
        ],
        "pass": "trusted",
        "cache_hit": False,
    }
    mock_tavily = AsyncMock(return_value=trusted_payload)
    with (
        patch("app.agents.web.get_settings") as mock_settings,
        patch("app.agents.web.build_search_queries", new=AsyncMock(return_value=["Karnataka drip subsidy"])),
        patch("app.agents.web.tavily_search", new=mock_tavily),
    ):
        mock_settings.return_value.TAVILY_API_KEY = "tvly-key"
        mock_settings.return_value.GEMINI_API_KEY = ""
        mock_settings.return_value.GEMINI_EMBED_MODEL = ""
        mock_settings.return_value.WEB_CACHE_GENERAL_TTL_SECONDS = 86400
        mock_settings.return_value.WEB_CACHE_PRICE_TTL_SECONDS = 3600

        out = await web_node(
            {
                "transcript": "is there a new drip subsidy?",
                "web_topic": "scheme",
                "freshness": "this_week",
                "profile": {"district": "Raichur"},
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )

    assert mock_tavily.await_count == 1  # Pass 2 skipped!
    assert out["web_result"]["ok"] is True
    assert out["web_result"]["used_open_web"] is False
    assert out["web_result"]["cacheable_to_kb"] is True
    assert out["sources"][0]["url"] == "https://raitamitra.karnataka.gov.in/micro-irrigation"
    extracted = _extract_sources_from_steps(out["traces"])
    assert extracted[0]["trusted"] is True
    assert extracted[0]["url"] == "https://raitamitra.karnataka.gov.in/micro-irrigation"


@pytest.mark.asyncio
async def test_web_node_falls_back_to_open_web_when_trusted_empty():
    empty_trusted = {"query": "q", "answer": "", "results": [], "pass": "trusted", "cache_hit": False}
    open_hit = {
        "query": "q",
        "answer": "Recent info",
        "results": [
            {
                "title": "Agri News",
                "url": "https://example.org/agri-news",
                "content": "Detailed recent update on pink bollworm outbreak advisory for cotton farmers.",
                "text": "Detailed recent update on pink bollworm outbreak advisory for cotton farmers.",
                "score": 0.7,
                "trusted": False,
                "source_type": "web",
            }
        ],
        "pass": "open",
        "cache_hit": False,
    }
    mock_tavily = AsyncMock(side_effect=[empty_trusted, open_hit])
    with (
        patch("app.agents.web.get_settings") as mock_settings,
        patch("app.agents.web.build_search_queries", new=AsyncMock(return_value=["pink bollworm alert"])),
        patch("app.agents.web.tavily_search", new=mock_tavily),
    ):
        mock_settings.return_value.TAVILY_API_KEY = "tvly-key"
        mock_settings.return_value.GEMINI_API_KEY = ""
        mock_settings.return_value.GEMINI_EMBED_MODEL = ""
        mock_settings.return_value.WEB_CACHE_PRICE_TTL_SECONDS = 3600
        mock_settings.return_value.WEB_CACHE_GENERAL_TTL_SECONDS = 86400

        out = await web_node(
            {
                "transcript": "pink bollworm outbreak",
                "web_topic": "alert",
                "freshness": "this_week",
                "profile": {},
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )

    assert mock_tavily.await_count == 2
    assert out["web_result"]["used_open_web"] is True
    assert out["web_result"]["has_trusted_sources"] is False
    assert out["web_result"]["cacheable_to_kb"] is False
    assert out["traces"][0]["model"] == "tavily_open"
    assert mock_tavily.call_args_list[0].kwargs["days"] == 7
    assert mock_tavily.call_args_list[0].kwargs["topic"] == "news"


@pytest.mark.asyncio
async def test_web_node_price_uses_tavily_trusted_domains_with_short_ttl():
    price_payload = {
        "query": "tur dal price Raichur APMC market rate today",
        "answer": "Raichur tur dal modal price is ₹7,200 per quintal.",
        "results": [
            {
                "title": "Agmarknet Raichur Mandi Prices",
                "url": "https://agmarknet.gov.in/SearchCmmMkt.aspx",
                "content": "Raichur APMC red gram (tur) modal price Rs 7200 per quintal on 29 Dec 2026.",
                "text": "Raichur APMC red gram (tur) modal price Rs 7200 per quintal on 29 Dec 2026.",
                "score": 0.94,
                "trusted": True,
                "source_type": "web",
            }
        ],
        "pass": "trusted",
        "cache_hit": False,
    }
    mock_tavily = AsyncMock(return_value=price_payload)
    with (
        patch("app.agents.web.get_settings") as mock_settings,
        patch("app.agents.web.build_search_queries", new=AsyncMock(return_value=["tur dal price Raichur APMC market rate today"])),
        patch("app.agents.web.tavily_search", new=mock_tavily),
    ):
        mock_settings.return_value.TAVILY_API_KEY = "tvly-key"
        mock_settings.return_value.GEMINI_API_KEY = ""
        mock_settings.return_value.GEMINI_EMBED_MODEL = ""
        mock_settings.return_value.WEB_CACHE_PRICE_TTL_SECONDS = 3600
        mock_settings.return_value.WEB_CACHE_GENERAL_TTL_SECONDS = 86400

        out = await web_node(
            {
                "transcript": "ರಾಯಚೂರು ಟರ್ ಬೆಲೆ ಎಷ್ಟು?",
                "web_topic": "price",
                "extracted_commodity": "redgram",
                "extracted_district": "Raichur",
                "freshness": "today",
                "profile": {},
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )

    assert mock_tavily.await_count == 1
    assert mock_tavily.call_args.kwargs["cache_ttl_seconds"] == 3600
    assert "agmarknet.gov.in" in mock_tavily.call_args.kwargs["include_domains"]
    assert out["web_result"]["source_type"] == "web"
    assert out["web_result"]["cacheable_to_kb"] is False  # volatile daily prices never frozen in doc_chunks
    assert out["traces"][0]["model"] == "tavily_trusted"
    assert out["sources"][0]["url"] == "https://agmarknet.gov.in/SearchCmmMkt.aspx"
    assert out["sources"][0]["trusted"] is True


# ---------------- Safety guardrails (web medicine, Kannada/Telugu) ----------------


@pytest.mark.parametrize(
    "unsafe_reply",
    [
        "వరి ఆకు మచ్చకు 5 ml per litre స్ప్రే చేయండి.",
        "200 g/acre కలిపి పిచికారీ చేయండి.",
        "లీటరుకు 2 మి.లీ. ఫంగిసైడ్ వాడండి.",
        "ఎకరాకు 2 ప్యాకెట్లు స్ప్రే చేయండి.",
        "ಒಂದು ಲೀಟರ್‌ಗೆ 2 ಮಿ.ಲೀ ಮದ್ದು ಸಿಂಪಡಿಸಿ.",
        "ఈ మందును tank-mix చేసి పిచికారీ చేయండి.",
    ],
)
def test_safety_blocks_web_medicine_dosages_and_tank_mix(unsafe_reply: str):
    web = {"ok": True, "topic": "medicine", "source_type": "web", "results": []}
    passed, violations = validate_answer_safety(unsafe_reply, None, None, ["web_research"], web_result=web)
    assert passed is False, f"Expected block for: {unsafe_reply}"
    assert len(violations) > 0


def test_safety_allows_safe_medicine_and_scheme_and_price_replies():
    med_web = {"ok": True, "topic": "medicine", "source_type": "web", "results": []}
    ok_med, v_med = validate_answer_safety(
        "వరి ఆకు మచ్చ తెగులుకు KVK రాయచూరు అజోక్సిస్ట్రోబిన్ తరగతి ఫంగిసైడ్‌ను నమోదిత పంటల కోసం సూచిస్తుంది. ఖచ్చితమైన మోతాదు కోసం మీ వ్యవసాయ అధికారిని సంప్రదించండి.",
        None,
        None,
        ["web_research"],
        web_result=med_web,
    )
    assert ok_med is True and v_med == []

    scheme_web = {"ok": True, "topic": "scheme", "source_type": "web", "results": []}
    # Ensure e.g. "2026 guidelines" and "2025 loan" don't trip 'g'/'l' regexes!
    ok_scheme, v_scheme = validate_answer_safety(
        "2026 guidelines ప్రకారం డ్రిప్ సబ్సిడీ 90% అందుబాటులో ఉంది. 2025 loan పథకం వివరాలు రైతమిత్రలో ఉన్నాయి.",
        None,
        None,
        ["web_research"],
        web_result=scheme_web,
    )
    assert ok_scheme is True and v_scheme == []

    price_web = {
        "ok": True,
        "topic": "price",
        "source_type": "web",
        "results": [],
    }
    ok_price, v_price = validate_answer_safety(
        "రాయచూరు మండిలో కంది ధర క్వింటాల్ (100 kg) కు ₹7,200 ఉంది.",
        None,
        None,
        ["web_research"],
        web_result=price_web,
    )
    assert ok_price is True and v_price == []


@pytest.mark.asyncio
async def test_safety_node_returns_kannada_message_for_kannada_web_violation():
    out = await safety_node(
        {
            "transcript": "ಎಲೆ ಚುಕ್ಕೆ ರೋಗಕ್ಕೆ ಯಾವ ಔಷಧಿ?",
            "display_te": "ಒಂದು ಲೀಟರ್‌ಗೆ 2 ಮಿ.ಲೀ ಮದ್ದು ಸಿಂಪಡಿಸಿ.",
            "speech_te": "ಒಂದು ಲೀಟರ್‌ಗೆ ಎರಡು ಮಿ.ಲೀ.",
            "web_result": {"ok": True, "topic": "medicine", "source_type": "web"},
            "intents": ["web_research"],
            "agents_run": [],
            "traces": [],
        }
    )
    assert out["safety_passed"] is False
    assert out["display_te"] == SAFE_MSG_KN

    out_te = await safety_node(
        {
            "transcript": "వరి ఆకు మచ్చకు ఏ మందు?",
            "display_te": "లీటరుకు 2 మి.లీ. స్ప్రే చేయండి.",
            "speech_te": "లీటరుకు రెండు మి.లీ.",
            "web_result": {"ok": True, "topic": "medicine", "source_type": "web"},
            "intents": ["web_research"],
            "agents_run": [],
            "traces": [],
        }
    )
    assert out_te["safety_passed"] is False
    assert out_te["display_te"] == SAFE_MSG_TE


# ---------------- KB ingestion & API provenance ----------------


@pytest.mark.asyncio
async def test_web_kb_ingestion_saves_only_safe_durable_trusted_chunks():
    mock_embed = AsyncMock(return_value=[0.1] * 768)
    mock_insert = AsyncMock(return_value=42)
    trusted_web = {
        "ok": True,
        "topic": "scheme",
        "cacheable_to_kb": True,
        "sources": [{"url": "https://pmkisan.gov.in/", "title": "PM-KISAN Portal", "trusted": True}],
    }
    answer = "PM-KISAN పథకం ద్వారా అర్హులైన రైతులకు సంవత్సరానికి మూడు విడతల్లో ఆర్థిక సహాయం అందుతుంది."

    with (
        patch("app.main.get_settings") as mock_settings,
        patch("app.main.embed_text", new=mock_embed),
        patch("app.main.insert_doc_chunk", new=mock_insert),
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test"
        mock_settings.return_value.GEMINI_EMBED_MODEL = "text-embedding-004"

        # Unsafe -> skipped
        await _maybe_ingest_web_kb("PM-KISAN?", answer, trusted_web, safety_passed=False)
        mock_insert.assert_not_awaited()

        # Non-cacheable (e.g. price) -> skipped
        await _maybe_ingest_web_kb("tur price?", answer, {**trusted_web, "cacheable_to_kb": False}, safety_passed=True)
        mock_insert.assert_not_awaited()

        # Safe + durable + trusted -> saved with verified=False
        await _maybe_ingest_web_kb("PM-KISAN?", answer, trusted_web, safety_passed=True)
        mock_insert.assert_awaited_once()
        assert mock_insert.call_args.kwargs["verified"] is False
        assert mock_insert.call_args.kwargs["source_url"] == "https://pmkisan.gov.in/"


def test_api_ask_returns_web_provenance_sources():
    fake_web_out = {
        "web_result": {
            "ok": True,
            "topic": "price",
            "source_type": "web",
            "commodity": "redgram",
            "results": [
                {
                    "title": "Agmarknet Raichur Mandi Prices",
                    "url": "https://agmarknet.gov.in/SearchCmmMkt.aspx",
                    "text": "Raichur APMC red gram (tur) modal price Rs 7200 per quintal.",
                    "trusted": True,
                    "source_type": "web",
                }
            ],
            "cacheable_to_kb": False,
            "sources": [
                {
                    "url": "https://agmarknet.gov.in/SearchCmmMkt.aspx",
                    "title": "Agmarknet Raichur Mandi Prices",
                    "trusted": True,
                    "source_type": "web",
                }
            ],
        },
        "sources": [
            {
                "url": "https://agmarknet.gov.in/SearchCmmMkt.aspx",
                "title": "Agmarknet Raichur Mandi Prices",
                "trusted": True,
                "source_type": "web",
            }
        ],
        "agents_run": ["router", "web"],
        "traces": [
            {"step": "router", "model": "keyword_rules", "latency_ms": 1, "error": None},
            {"step": "web", "model": "tavily_trusted", "latency_ms": 12, "error": None},
            {"step": "web_source", "model": "trusted|https://agmarknet.gov.in/SearchCmmMkt.aspx", "latency_ms": 0, "error": None},
        ],
        "errors": [],
    }
    with (
        patch("app.agents.router.get_settings") as mock_router_settings,
        patch("app.agents.writer.get_settings") as mock_writer_settings,
        patch("app.graph.web_node", new=AsyncMock(return_value=fake_web_out)),
        patch("app.main.create_request", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000010")),
        patch("app.main.insert_trace_logs", new=AsyncMock(return_value=None)),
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
        r = client.post("/api/ask", data={"text": "ఈ వారం కంది రేటు ఎంత?"})

    assert r.status_code == 200
    body = r.json()
    assert "web" in body["agents"]
    assert body["safety_passed"] is True
    assert "7200" in body["answer"]
    assert body["sources"][0]["url"] == "https://agmarknet.gov.in/SearchCmmMkt.aspx"
    assert body["sources"][0]["trusted"] is True
