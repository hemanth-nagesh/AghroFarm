"""Weather agent: plain code using OpenWeatherMap geocoding + 5-day/3-hour forecast (IST)."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app.services.openweather import geocode_village, get_5day_forecast
from app.state import KisanState

IST = ZoneInfo("Asia/Kolkata")


def pick_forecast_day(days: list[dict[str, Any]], timeframe: str) -> Optional[dict[str, Any]]:
    if not days:
        return None
    now_ist = datetime.now(IST).date()
    today_s = now_ist.isoformat()

    if timeframe == "today":
        for d in days:
            if d["date"] == today_s:
                return d
        return days[0]

    # Default: tomorrow
    for d in days:
        if d["date"] > today_s:
            return d
    return days[min(1, len(days) - 1)]


async def weather_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    profile = state.get("profile") or {}
    lat = profile.get("lat")
    lon = profile.get("lon")
    village = state.get("extracted_village") or profile.get("village")
    district = state.get("extracted_district") or profile.get("district")
    timeframe = state.get("timeframe") or "tomorrow"

    result: Optional[dict[str, Any]] = None
    error_msg: Optional[str] = None
    try:
        if (lat is None or lon is None) and village:
            geo = await geocode_village(village, district)
            if geo:
                lat, lon = geo["lat"], geo["lon"]
                village = geo.get("name", village)

        if lat is None or lon is None:
            result = {
                "ok": False,
                "reason": "missing_location",
                "message_en": "Location is not set. Please share GPS or enter your village name.",
            }
        else:
            forecast = await get_5day_forecast(float(lat), float(lon))
            days = forecast.get("days", [])
            focus = pick_forecast_day(days, timeframe)
            result = {
                "ok": True,
                "location": village or forecast.get("city") or f"{lat:.2f},{lon:.2f}",
                "timeframe": timeframe,
                "focus_day": focus,
                "days": days[:5],
                "cache_hit": forecast.get("cache_hit", False),
                "source": "OpenWeatherMap 5-day/3-hour forecast",
            }
    except Exception as exc:
        error_msg = str(exc)
        errors.append(f"weather: {error_msg}")
        result = {"ok": False, "reason": "service_error", "message_en": error_msg}

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "weather", "model": "openweathermap", "latency_ms": latency, "error": error_msg})
    agents_run.append("weather")

    return {
        "weather_result": result,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
