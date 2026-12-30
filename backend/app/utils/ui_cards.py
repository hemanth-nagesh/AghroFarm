"""Structured UI card builder derived strictly from grounded, safety-passed agent state."""

from __future__ import annotations

from typing import Any


def _clean_dict(source: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: source[k] for k in keys if k in source and source[k] is not None}


def build_ui_cards(state: dict[str, Any]) -> dict[str, Any]:
    """Build compact, frontend-ready visual card payloads from final graph state.

    Returns `{}` immediately if `safety_passed` is False so unverified or unsafe
    structured data can never leak into UI cards.
    """
    if state.get("safety_passed") is False:
        return {}

    cards: dict[str, Any] = {}

    # 1. Weather card
    weather = state.get("weather_result")
    if isinstance(weather, dict) and weather.get("ok"):
        w_card: dict[str, Any] = {
            "location": weather.get("location") or "",
            "mode": weather.get("mode") or "single",
            "timeframe": weather.get("timeframe") or "tomorrow",
            "advice_flags": dict(weather.get("advice_flags") or {}),
        }
        focus_day = weather.get("focus_day")
        if isinstance(focus_day, dict):
            w_card["focus_day"] = _clean_dict(
                focus_day,
                (
                    "date",
                    "high_c",
                    "low_c",
                    "rain_mm",
                    "rain_chance_pct",
                    "max_wind_kmh",
                    "humidity_avg_pct",
                    "rain_window",
                    "summary",
                ),
            )
        range_summary = weather.get("range_summary")
        if isinstance(range_summary, dict):
            w_card["range_summary"] = dict(range_summary)
        current = weather.get("current")
        if isinstance(current, dict):
            w_card["current"] = _clean_dict(current, ("temp_c", "summary", "humidity_pct"))
        cards["weather"] = w_card

    # 2. Fertilizer card (or quick-tap follow-up chips)
    fert = state.get("fertilizer_result")
    if isinstance(fert, dict):
        if fert.get("ok"):
            f_card: dict[str, Any] = {
                "crop": fert.get("crop"),
                "stage": fert.get("stage"),
                "acres": fert.get("acres"),
                "per_acre": dict(fert.get("per_acre") or {}),
                "total": dict(fert.get("total") or {}),
                "reviewed": bool(fert.get("reviewed", False)),
                "source_url": fert.get("source_url") or "",
            }
            if isinstance(fert.get("bags"), dict):
                f_card["bags"] = fert["bags"]
            if fert.get("inferred_das") is not None:
                f_card["inferred_das"] = fert["inferred_das"]
            cards["fertilizer"] = f_card
        elif fert.get("reason") == "missing_crop_or_stage":
            profile = state.get("profile") or {}
            crop = state.get("extracted_crop") or profile.get("crop")
            stage = state.get("extracted_stage")
            if not crop and not stage:
                kind = "crop_and_stage"
            elif not crop:
                kind = "crop"
            else:
                kind = "stage"
            cards["followup"] = {"kind": kind, "crop": crop or None}

    # 3. Crop advisor card (up to 3 recommendations)
    crop_res = state.get("crop_result")
    if isinstance(crop_res, dict) and crop_res.get("ok"):
        recs = crop_res.get("recommendations") or []
        if recs:
            cards["crop"] = {
                "recommendations": [
                    {
                        "crop": r.get("crop") or "",
                        "reason": r.get("reason") or "",
                        "water_need": r.get("water_need") or "",
                        "source_url": r.get("source_url") or "",
                    }
                    for r in recs[:3]
                    if isinstance(r, dict) and r.get("crop")
                ]
            }

    # 4. Crop doctor card
    doc = state.get("doctor_result")
    if isinstance(doc, dict) and doc.get("ok") and not doc.get("followup_on_previous_diagnosis"):
        cards["doctor"] = {
            "image_clear": bool(doc.get("image_clear", True)),
            "likely_issue": doc.get("likely_issue") or "",
            "confidence": doc.get("confidence") or "low",
            "next_step": doc.get("next_step") or "",
            "ask_retake_reason": doc.get("ask_retake_reason") or None,
        }

    # 5. Web research metadata card
    web = state.get("web_result")
    if isinstance(web, dict) and web.get("ok"):
        cards["web"] = {
            "topic": web.get("topic") or "general",
            "commodity": web.get("commodity") or None,
            "district": web.get("district") or None,
            "has_trusted_sources": bool(web.get("has_trusted_sources", False)),
            "used_open_web": bool(web.get("used_open_web", False)),
        }

    return cards
