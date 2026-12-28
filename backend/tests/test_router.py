"""Unit tests for Telugu keyword router across 50 representative farmer sentences."""

from unittest.mock import AsyncMock, patch

import pytest

from app.agents.router import route_by_rules, router_node

CASES_50 = [
    # Weather (12)
    ("రేపు వర్షం పడుతుందా?", "weather"),
    ("ఈరోజు వాతావరణం ఎలా ఉంటుంది?", "weather"),
    ("మా ఊరిలో వాన వస్తుందా?", "weather"),
    ("రేపు ఎండ ఎక్కువగా ఉంటుందా?", "weather"),
    ("వచ్చే 5 రోజుల్లో వర్షం అవకాశం ఉందా?", "weather"),
    ("ఈ వారం గాలి వేగం ఎంత?", "weather"),
    ("ఉష్ణోగ్రత ఎంత ఉంటుంది రేపు?", "weather"),
    ("తుఫాను హెచ్చరిక ఏమైనా ఉందా?", "weather"),
    ("ఆకాశం మేఘాలు కమ్మాయి వాన పడుతుందా", "weather"),
    ("నేడు చలి ఎక్కువగా ఉందా?", "weather"),
    ("Will it rain tomorrow in Guntur?", "weather"),
    ("repu varsham padutunda?", "weather"),
    # Fertilizer (14)
    ("రెండు ఎకరాల వరి పిలక దశకు ఎంత యూరియా వేయాలి?", "fertilizer"),
    ("పత్తి దుక్కిలో ఎంత ఎరువు వేయాలి?", "fertilizer"),
    ("వరికి డిఏపి ఎంత మోతాదు వేయాలి?", "fertilizer"),
    ("మూడు ఎకరాలకు పొటాష్ ఎంత అవసరం?", "fertilizer"),
    ("వరి చిరుపొట్ట దశకు నత్రజని ఎంత వేయాలి?", "fertilizer"),
    ("పత్తి పూత దశలో ఎరువులు ఎంత వేయాలి?", "fertilizer"),
    ("ఒక ఎకరం వరికి సూపర్ ఎంత వేయాలి?", "fertilizer"),
    ("2 acres paddy tillering fertilizer dose?", "fertilizer"),
    ("how much urea for cotton flowering?", "fertilizer"),
    ("కాంప్లెక్స్ ఎరువు మోతాదు చెప్పండి", "fertilizer"),
    ("వరికి భాస్వరం ఎంత వేయాలి?", "fertilizer"),
    ("పత్తి పెరుగుదల దశకు యూరియా ఎంత వేయాలి?", "fertilizer"),
    ("NPK dose for paddy basal stage", "fertilizer"),
    ("eruvu enta veyali vari ki?", "fertilizer"),
    # Crop advisor (12)
    ("మా ప్రాంతంలో ఏ పంట వేయడం మంచిది?", "crop"),
    ("నల్లరేగడి నేలలో ఖరీఫ్ లో ఏ పంట వేయాలి?", "crop"),
    ("ఎర్ర నేలకు మంచి పంట సూచించు", "crop"),
    ("తక్కువ నీటితో ఏ పంట సాగు చేయాలి?", "crop"),
    ("రబీలో ఏ పంట విత్తుకోవాలి?", "crop"),
    ("వర్షాధార భూమికి ఏ పంట ఎంచుకోవాలి?", "crop"),
    ("గుంటూరు జిల్లాలో ఈ సీజన్లో మంచి పంట ఏది?", "crop"),
    ("ఏ పంట వేస్తే మంచి లాభం వస్తుంది సలహా ఇవ్వండి", "crop"),
    ("Which crop should I sow in black soil?", "crop"),
    ("Recommend best crop for Warangal kharif", "crop"),
    ("మొక్కజొన్న లేదా కంది లో ఏ పంట వేయాలి?", "crop"),
    ("వానాకాలంలో ఏ పంట సాగు చేయాలి?", "crop"),
    # Crop doctor (12)
    ("వరి ఆకులపై మచ్చలు వచ్చాయి", "doctor"),
    ("పత్తి ఆకులు పసుపు రంగులోకి మారుతున్నాయి", "doctor"),
    ("మిరప పంటకు పురుగు పట్టింది", "doctor"),
    ("నా పంటకు తెగులు సోకింది", "doctor"),
    ("మొక్కలు ఎండిపోతున్నాయి ఏం చేయాలి?", "doctor"),
    ("ఆకులు ముడుత పడ్డాయి", "doctor"),
    ("వేరు కుళ్లి పోతోంది", "doctor"),
    ("పత్తి ఆకు ఫోటో చూడండి", "doctor"),
    ("Leaf spots on my paddy crop", "doctor"),
    ("Cotton leaves turning yellow", "doctor"),
    ("There is a pest attack on chilli", "doctor"),
    ("patti aakulu machalu purugu", "doctor"),
]


def test_fifty_cases_count():
    assert len(CASES_50) == 50


@pytest.mark.parametrize("text,expected_intent", CASES_50)
def test_router_rules_50_telugu_sentences(text: str, expected_intent: str):
    res = route_by_rules(text)
    assert expected_intent in res["intents"], f"Expected {expected_intent!r} in {res['intents']} for {text!r}"


def test_router_extracts_crop_stage_acres():
    res = route_by_rules("రెండు ఎకరాల వరి పిలక దశకు ఎంత యూరియా వేయాలి?")
    assert res["crop"] == "paddy"
    assert res["stage"] == "tillering"
    assert res["acres"] == 2.0

    res2 = route_by_rules("3.5 acres cotton flowering fertilizer")
    assert res2["crop"] == "cotton"
    assert res2["stage"] == "flowering"
    assert res2["acres"] == 3.5


def test_router_rules_week_and_day_after_tomorrow():
    w = route_by_rules("ఈ వారం వాతావరణం ఎలా ఉంటుంది?")
    assert w["timeframe"] == "week"
    assert w["num_days"] == 7

    d = route_by_rules("ఎల్లుండి వర్షం పడుతుందా?")
    assert d["timeframe"] == "day_after_tomorrow"


@pytest.mark.asyncio
async def test_router_node_calls_llm_dynamically_even_with_keywords():
    fake_llm_json = (
        '{"intents": ["weather"], "location_query": "Mysuru", "village": "Mysuru", '
        '"district": "Mysuru", "timeframe": "week", "num_days": 7}'
    )
    mock_llm = AsyncMock(return_value=fake_llm_json)
    with (
        patch("app.agents.router.llm", new=mock_llm),
        patch("app.agents.router.get_settings") as mock_settings,
    ):
        mock_settings.return_value.GEMINI_API_KEY = "test-key"
        mock_settings.return_value.GEMINI_MODEL = "gemma-4-31b-it"
        out = await router_node(
            {"transcript": "మైసూరులో ఈ వారం వర్షం పడుతుందా?", "agents_run": [], "traces": []}
        )
    mock_llm.assert_awaited_once()
    assert out["router_source"] == "gemini"
    assert out["extracted_location_query"] == "Mysuru"
    assert out["timeframe"] == "week"
    assert out["num_days"] == 7
