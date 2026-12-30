"""Tests for Karnataka agronomic datasets, 50kg bag math, DAS stage inference, hybrid RAG, and context-aware doctor."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from app.agents.crop import infer_indian_season
from app.agents.doctor import doctor_node
from app.agents.fertilizer import (
    compute_fertilizer_bags,
    compute_totals_for_area,
    fertilizer_node,
    infer_stage_from_sowing_date,
)
from app.agents.safety import validate_answer_safety
from app.agents.web import web_node
from app.db.seed import _chunk_by_headings, _extract_doc_text
from app.services.openweather import _pick_best_geo_item
from app.utils.ui_cards import build_ui_cards

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
IST = ZoneInfo("Asia/Kolkata")


def test_dose_table_and_crop_rules_integrity():
    dose_path = DATA_DIR / "dose_table.csv"
    rules_path = DATA_DIR / "crop_rules.csv"

    with dose_path.open(encoding="utf-8") as f:
        doses = list(csv.DictReader(f))
    assert len(doses) >= 30
    for r in doses:
        assert "REPLACE_WITH_EXACT" not in r["source_url"]
        assert r["source_url"].startswith("https://")
        assert r["reviewed"].strip().lower() == "false"
    crops = {r["crop"] for r in doses}
    assert {"paddy", "cotton", "maize", "redgram", "groundnut", "chilli", "jowar", "millets"}.issubset(crops)

    with rules_path.open(encoding="utf-8") as f:
        rules = list(csv.DictReader(f))
    assert len(rules) >= 50
    districts = {r["district"] for r in rules}
    assert {"Raichur", "Ballari", "Kalaburagi", "Dharwad", "Mysuru", "Mandya", "Belagavi"}.issubset(districts)
    assert {"Guntur", "Warangal", "Anantapur"}.issubset(districts)
    for r in rules:
        assert r["source_url"].startswith("https://")


def test_compute_fertilizer_bags_50kg_standard():
    # Maize basal example: 15 N, 30 P2O5, 16 K2O
    # DAP = 30 / 0.46 = 65.2 kg -> credits 65.2 * 0.18 = 11.736 N -> remaining N = 3.264 -> Urea = 7.1 kg
    # MOP = 16 / 0.60 = 26.7 kg
    bags = compute_fertilizer_bags(15, 30, 16)
    assert bags["bag_weight_kg"] == 50
    assert bags["dap_kg"] == pytest.approx(65.2, abs=0.1)
    assert bags["dap_bags"] == pytest.approx(65.2 / 50.0, abs=0.02)
    assert bags["urea_kg"] == pytest.approx(7.1, abs=0.1)
    assert bags["mop_kg"] == pytest.approx(26.7, abs=0.1)

    # Zero P and K -> DAP & MOP are 0
    bags_n_only = compute_fertilizer_bags(23, 0, 0)
    assert bags_n_only["dap_kg"] == 0.0
    assert bags_n_only["mop_kg"] == 0.0
    assert bags_n_only["urea_kg"] == 50.0
    assert bags_n_only["urea_bags"] == 1.0


def test_safety_allows_grounded_bag_counts_and_blocks_invented():
    row = {
        "crop": "paddy",
        "stage": "basal",
        "n_kg_acre": 16,
        "p2o5_kg_acre": 16,
        "k2o_kg_acre": 8,
        "source_url": "https://uasraichur.edu.in/",
        "reviewed": False,
    }
    fert = {"ok": True, **compute_totals_for_area(row, 1.0)}
    tot_b = fert["bags"]["total"]
    safe_reply = (
        f"వరి దుక్కికి నత్రజని {fert['total']['n_kg']} కి.గ్రా, "
        f"డిఏపి {tot_b['dap_kg']} కి.గ్రా ({tot_b['dap_bags']} బస్తాలు), "
        f"యూరియా {tot_b['urea_kg']} కి.గ్రా, పొటాష్ {tot_b['mop_kg']} కి.గ్రా వేయండి."
    )
    ok, violations = validate_answer_safety(safe_reply, fert, None, ["fertilizer"])
    assert ok is True, f"Unexpected violations: {violations}"

    bad_reply = "వరి దుక్కికి 999 కి.గ్రా యూరియా వేయండి."
    ok_bad, _ = validate_answer_safety(bad_reply, fert, None, ["fertilizer"])
    assert ok_bad is False


def test_infer_stage_from_sowing_date_and_node_skips_followup():
    ref = date(2026, 8, 1)
    assert infer_stage_from_sowing_date("paddy", ref - timedelta(days=10), today=ref) == ("basal", 10)
    assert infer_stage_from_sowing_date("paddy", ref - timedelta(days=25), today=ref) == ("tillering", 25)
    assert infer_stage_from_sowing_date("paddy", ref - timedelta(days=45), today=ref) == ("panicle_initiation", 45)
    assert infer_stage_from_sowing_date("cotton", ref - timedelta(days=30), today=ref) == ("vegetative", 30)
    assert infer_stage_from_sowing_date("redgram", ref - timedelta(days=40), today=ref) == ("basal", 40)
    assert infer_stage_from_sowing_date("paddy", ref + timedelta(days=5), today=ref) == (None, None)


@pytest.mark.asyncio
async def test_fertilizer_node_auto_infers_stage_from_profile_sowing_date():
    sown = (datetime.now(IST).date() - timedelta(days=25)).isoformat()
    fake_rows = [
        {
            "crop": "paddy",
            "stage": "tillering",
            "n_kg_acre": 8,
            "p2o5_kg_acre": 0,
            "k2o_kg_acre": 4,
            "source_url": "https://uasraichur.edu.in/",
            "reviewed": False,
        }
    ]
    with patch("app.agents.fertilizer.find_doses", new=AsyncMock(return_value=fake_rows)):
        out = await fertilizer_node(
            {
                "intents": ["fertilizer"],
                "profile": {"crop": "paddy", "acres": 2, "sowing_date": sown},
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )
    fert = out["fertilizer_result"]
    assert fert["ok"] is True
    assert fert["stage"] == "tillering"
    assert fert["inferred_das"] == 25
    assert fert["stage_inferred_from_sowing_date"] is True
    assert "followup_question_te" not in out
    cards = build_ui_cards({"safety_passed": True, "fertilizer_result": fert})
    assert cards["fertilizer"]["bags"]["total"]["bag_weight_kg"] == 50
    assert cards["fertilizer"]["inferred_das"] == 25


def test_infer_indian_season():
    assert infer_indian_season(datetime(2026, 7, 15, tzinfo=IST)) == "kharif"
    assert infer_indian_season(datetime(2026, 12, 10, tzinfo=IST)) == "rabi"
    assert infer_indian_season(datetime(2026, 1, 20, tzinfo=IST)) == "rabi"
    assert infer_indian_season(datetime(2026, 4, 5, tzinfo=IST)) == "summer"


def test_openweather_state_priority_karnataka_ap_telangana():
    items = [
        {"name": "Dev", "state": "Maharashtra"},
        {"name": "Dev", "state": "Telangana"},
        {"name": "Dev", "state": "Andhra Pradesh"},
        {"name": "Dev", "state": "Karnataka"},
    ]
    assert _pick_best_geo_item(items)["state"] == "Karnataka"
    assert _pick_best_geo_item(items[:3])["state"] == "Andhra Pradesh"
    assert _pick_best_geo_item(items[:2])["state"] == "Telangana"


def test_heading_aware_chunking_on_karnataka_markdown():
    md_path = DATA_DIR / "advisories" / "Karnataka Fertilizers, Crops, and Diseases.md"
    assert md_path.exists()
    text = _extract_doc_text(md_path)
    chunks = _chunk_by_headings(text, md_path.stem)
    assert len(chunks) >= 30
    # Verify metadata header is prepended and section headings are preserved
    sample_titles = [t for t, _ in chunks]
    assert any("Classification of Fertilizers" in t or "Soil Health Card" in t for t in sample_titles)
    assert all(body.startswith("[Section:") for _, body in chunks)


@pytest.mark.asyncio
async def test_web_node_uses_local_verified_file_doc_chunks_without_tavily():
    settings = MagicMock(
        GEMINI_API_KEY="k",
        GEMINI_EMBED_MODEL="emb-model",
        TAVILY_API_KEY="tavily-k",
    )
    hits = [
        {
            "title": "Karnataka Guide > Leaf Reddening",
            "source_url": "file://Karnataka Fertilizers, Crops, and Diseases.md",
            "content": "Apply MgSO4 to manage leaf reddening in Bt cotton.",
            "similarity": 0.90,
        }
    ]
    mock_tavily = AsyncMock()
    with (
        patch("app.agents.web.get_settings", return_value=settings),
        patch("app.agents.web.embed_text", new=AsyncMock(return_value=[0.1] * 8)),
        patch("app.agents.web.search_doc_chunks", new=AsyncMock(return_value=hits)),
        patch("app.agents.web.tavily_search", new=mock_tavily),
    ):
        out = await web_node(
            {
                "transcript": "cotton leaf reddening management",
                "web_topic": "general",
                "profile": {"district": "Raichur"},
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )
    mock_tavily.assert_not_awaited()
    assert out["web_result"]["ok"] is True
    assert out["web_result"]["source_type"] == "doc_cache"
    assert out["sources"][0]["url"].startswith("file://")


@pytest.mark.asyncio
async def test_doctor_node_includes_history_weather_and_rag():
    settings = MagicMock(
        GEMINI_API_KEY="k",
        GEMINI_MODEL="gemini-test",
        GEMINI_VISION_MODEL="gemini-vision-test",
        GEMINI_EMBED_MODEL="emb-model",
    )
    fake_diag = json.dumps(
        {
            "image_clear": True,
            "likely_issue": "Early leaf blight",
            "confidence": "medium",
            "next_step": "Remove badly affected leaves and consult KVK.",
        }
    )
    mock_llm = AsyncMock(return_value=fake_diag)
    rag_hits = [
        {
            "title": "Tomato Disease Guide",
            "source_url": "file://Karnataka Fertilizers, Crops, and Diseases.md",
            "content": "Balanced calcium and potassium improve resistance to fungal blight.",
            "similarity": 0.84,
        }
    ]
    history = [{"human": f"H{i}", "ai": f"A{i}"} for i in range(1, 7)]
    weather = {
        "ok": True,
        "location": "Raichur",
        "focus_day": {"high_c": 34.0, "rain_mm": 6.5, "rain_chance_pct": 70, "humidity_avg_pct": 85},
        "advice_flags": {"avoid_spray": True},
    }
    with (
        patch("app.agents.doctor.get_settings", return_value=settings),
        patch("app.agents.doctor.llm", new=mock_llm),
        patch("app.agents.doctor.embed_text", new=AsyncMock(return_value=[0.1] * 8)),
        patch("app.agents.doctor.search_doc_chunks", new=AsyncMock(return_value=rag_hits)),
    ):
        out = await doctor_node(
            {
                "transcript": "ఇది ఏ తెగులు?",
                "photo_bytes": b"\xff\xd8\xfffake",
                "photo_mime": "image/jpeg",
                "profile": {"crop": "tomato", "district": "Raichur", "soil": "red"},
                "history": history,
                "weather_result": weather,
                "agents_run": [],
                "traces": [],
                "errors": [],
            }
        )
    prompt_sent = mock_llm.call_args.args[0][0]
    assert "H1" not in prompt_sent  # only last 5 turns
    for i in range(2, 7):
        assert f"H{i}" in prompt_sent
    assert "humidity=85%" in prompt_sent
    assert "Raichur" in prompt_sent
    doc = out["doctor_result"]
    assert doc["ok"] is True
    assert len(doc["advisory_notes"]) == 1
    assert out["sources"][0]["url"].startswith("file://")
