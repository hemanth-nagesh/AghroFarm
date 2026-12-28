"""Unit tests for fertilizer dose calculation, weather IST grouping, and safety validation."""

from app.agents.fertilizer import compute_totals_for_area, missing_info_followup_te
from app.agents.safety import validate_answer_safety
from app.services.openweather import group_forecast_by_ist_date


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
                "main": {"temp_max": 33.0, "temp_min": 26.0},
                "wind": {"speed": 3.5},
                "rain": {"3h": 2.4},
                "pop": 0.6,
                "weather": [{"description": "light rain"}],
            },
            {
                "dt": 1782939600,  # 2026-07-01 21:00 UTC -> 2026-07-02 IST
                "main": {"temp_max": 28.0, "temp_min": 24.0},
                "wind": {"speed": 6.0},
                "rain": {"3h": 5.1},
                "pop": 0.85,
                "weather": [{"description": "moderate rain"}],
            },
            {
                "dt": 1782950400,  # 2026-07-02 00:00 UTC -> 2026-07-02 IST
                "main": {"temp_max": 31.0, "temp_min": 25.0},
                "wind": {"speed": 4.0},
                "rain": {"3h": 1.2},
                "pop": 0.4,
                "weather": [{"description": "light rain"}],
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
