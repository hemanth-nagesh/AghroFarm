"""Weather agent: dynamic day/week forecast using Open-Meteo (7-day) with OpenWeatherMap fallback."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.services.openmeteo import get_7day_forecast_openmeteo
from app.services.openweather import geocode_village, get_5day_forecast
from app.state import KisanState

IST = ZoneInfo("Asia/Kolkata")


def pick_forecast_day(days: list[dict[str, Any]], timeframe: str) -> Optional[dict[str, Any]]:
    """Backward-compatible helper picking a single focus day from forecast list."""
    window = select_forecast_window(days, timeframe=timeframe)
    focus_days = window.get("focus_days") or []
    return focus_days[0] if focus_days else None


def select_forecast_window(
    days: list[dict[str, Any]],
    *,
    timeframe: str = "tomorrow",
    num_days: Optional[int] = None,
    target_date: Optional[str] = None,
) -> dict[str, Any]:
    """Select the exact day or multi-day/week slice requested by the user + range summary."""
    if not days:
        return {"focus_days": [], "range_summary": None, "mode": "single"}

    today = datetime.now(IST).date()
    today_s = today.isoformat()
    tomorrow_s = (today + timedelta(days=1)).isoformat()
    day_after_s = (today + timedelta(days=2)).isoformat()

    fresh_days = [d for d in days if d.get("date", "") >= today_s]
    pool = fresh_days if fresh_days else days

    tf = (timeframe or "tomorrow").lower()
    if tf == "5day":
        tf = "multi_day"
        num_days = num_days or 5

    # Multi-day / week queries
    if tf in {"week", "7day", "this_week", "next_7_days", "multi_day"} or (num_days and num_days > 1):
        count = int(num_days) if num_days else (7 if tf in {"week", "7day", "this_week", "next_7_days"} else 5)
        count = max(2, min(count, len(pool)))
        sliced = pool[:count]
        range_summary = compute_range_summary(sliced)
        return {"focus_days": sliced, "range_summary": range_summary, "mode": "range"}

    # Specific target date
    if tf == "specific_day" and target_date:
        for d in pool:
            if d.get("date") == target_date:
                return {"focus_days": [d], "range_summary": None, "mode": "single"}

    if tf == "today":
        for d in pool:
            if d.get("date") == today_s:
                return {"focus_days": [d], "range_summary": None, "mode": "single"}
        return {"focus_days": [pool[0]], "range_summary": None, "mode": "single"}

    if tf == "day_after_tomorrow":
        for d in pool:
            if d.get("date") == day_after_s:
                return {"focus_days": [d], "range_summary": None, "mode": "single"}
        return {"focus_days": [pool[min(2, len(pool) - 1)]], "range_summary": None, "mode": "single"}

    # Default: tomorrow
    for d in pool:
        if d.get("date") == tomorrow_s:
            return {"focus_days": [d], "range_summary": None, "mode": "single"}
    for d in pool:
        if d.get("date", "") > today_s:
            return {"focus_days": [d], "range_summary": None, "mode": "single"}
    return {"focus_days": [pool[min(1, len(pool) - 1)]], "range_summary": None, "mode": "single"}


def compute_range_summary(days: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not days:
        return None
    total_rain = round(sum(float(d.get("rain_mm") or 0.0) for d in days), 1)
    rainy_days = sum(1 for d in days if float(d.get("rain_mm") or 0.0) >= 1.0 or int(d.get("rain_chance_pct") or 0) >= 50)
    peak_day = max(days, key=lambda d: (float(d.get("rain_mm") or 0.0), int(d.get("rain_chance_pct") or 0)))
    return {
        "start_date": days[0]["date"],
        "end_date": days[-1]["date"],
        "num_days": len(days),
        "total_rain_mm": total_rain,
        "rainy_days_count": rainy_days,
        "peak_rain_date": peak_day["date"],
        "peak_rain_mm": round(float(peak_day.get("rain_mm") or 0.0), 1),
        "peak_rain_chance_pct": int(peak_day.get("rain_chance_pct") or 0),
        "temp_max_c": round(max(float(d.get("high_c") or 0.0) for d in days), 1),
        "temp_min_c": round(min(float(d.get("low_c") or 0.0) for d in days), 1),
        "max_wind_kmh": round(max(float(d.get("max_wind_kmh") or 0.0) for d in days), 1),
    }


def compute_advice_flags(focus_days: list[dict[str, Any]]) -> dict[str, bool]:
    """Compute deterministic agricultural weather advisories."""
    if not focus_days:
        return {"avoid_spray": False, "heavy_rain_alert": False, "heat_stress": False}
    primary = focus_days[0]
    avoid_spray = (
        float(primary.get("max_wind_kmh") or 0.0) >= 15.0
        or int(primary.get("rain_chance_pct") or 0) >= 50
        or float(primary.get("rain_mm") or 0.0) >= 2.0
    )
    heavy_rain = any(float(d.get("rain_mm") or 0.0) >= 15.0 for d in focus_days)
    heat_stress = any(float(d.get("high_c") or 0.0) >= 38.0 for d in focus_days)
    return {
        "avoid_spray": avoid_spray,
        "heavy_rain_alert": heavy_rain,
        "heat_stress": heat_stress,
    }


def _blend_forecasts(primary: dict[str, Any], secondary: dict[str, Any]) -> dict[str, Any]:
    """Blend overlapping days from Open-Meteo and OpenWeatherMap for smoother estimates."""
    sec_by_date = {d["date"]: d for d in secondary.get("days", [])}
    blended_days: list[dict[str, Any]] = []
    for d in primary.get("days", []):
        other = sec_by_date.get(d["date"])
        if not other:
            blended_days.append(d)
            continue
        merged = dict(d)
        merged["high_c"] = round((float(d["high_c"]) + float(other["high_c"])) / 2, 1)
        merged["low_c"] = round((float(d["low_c"]) + float(other["low_c"])) / 2, 1)
        merged["rain_mm"] = round((float(d["rain_mm"]) + float(other["rain_mm"])) / 2, 1)
        merged["rain_chance_pct"] = round((int(d["rain_chance_pct"]) + int(other["rain_chance_pct"])) / 2)
        merged["max_wind_kmh"] = round((float(d["max_wind_kmh"]) + float(other["max_wind_kmh"])) / 2, 1)
        blended_days.append(merged)
    return {
        **primary,
        "days": blended_days,
        "source": f"{primary.get('source', 'Open-Meteo')} + {secondary.get('source', 'OpenWeatherMap')}",
    }


async def _fetch_forecast(lat: float, lon: float, provider: str) -> tuple[dict[str, Any], str]:
    """Fetch forecast respecting WEATHER_PROVIDER with automatic fallback."""
    mode = (provider or "openmeteo_primary").lower()
    if mode == "owm_only":
        return await get_5day_forecast(lat, lon), "openweathermap"

    if mode == "blend":
        om_res = await get_7day_forecast_openmeteo(lat, lon, forecast_days=7)
        try:
            owm_res = await get_5day_forecast(lat, lon)
            return _blend_forecasts(om_res, owm_res), "openmeteo+openweathermap"
        except Exception:
            return om_res, "openmeteo"

    # Default: openmeteo_primary with automatic OpenWeatherMap fallback
    try:
        return await get_7day_forecast_openmeteo(lat, lon, forecast_days=7), "openmeteo"
    except Exception:
        return await get_5day_forecast(lat, lon), "openweathermap_fallback"


async def weather_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    settings = get_settings()
    profile = state.get("profile") or {}

    # Strict separation: extracted_* comes ONLY from the current user message (via router).
    query_location = (state.get("extracted_location_query") or "").strip() or None
    query_village = (state.get("extracted_village") or "").strip() or None
    query_district = (state.get("extracted_district") or "").strip() or None
    has_explicit_query_location = bool(query_location or query_village or query_district)

    timeframe = state.get("timeframe") or "tomorrow"
    num_days = state.get("num_days")
    target_date = state.get("target_date")

    result: Optional[dict[str, Any]] = None
    error_msg: Optional[str] = None
    provider_used = settings.WEATHER_PROVIDER

    try:
        lat: Optional[float] = None
        lon: Optional[float] = None
        location_label: Optional[str] = None
        location_source = "profile_gps"

        if has_explicit_query_location:
            # Explicit place mentioned in the user's question ALWAYS overrides saved GPS.
            search_text = query_location or query_village or query_district or ""
            search_dist = query_district if query_district and query_district != search_text else None
            geo = await geocode_village(search_text, search_dist)
            if not geo:
                result = {
                    "ok": False,
                    "reason": "location_not_found",
                    "requested_location": search_text,
                    "message_en": f"Could not find coordinates for '{search_text}'. Please share the village/district name clearly or enable GPS.",
                }
            else:
                lat, lon = float(geo["lat"]), float(geo["lon"])
                dist_label = geo.get("district") or query_district or ""
                location_label = geo.get("name") or search_text
                if dist_label and dist_label.lower() not in location_label.lower():
                    location_label = f"{location_label}, {dist_label}"
                location_source = "query_address"
        else:
            p_lat = profile.get("lat")
            p_lon = profile.get("lon")
            p_village = (profile.get("village") or "").strip() or None
            p_district = (profile.get("district") or "").strip() or None

            if p_lat is not None and p_lon is not None:
                lat, lon = float(p_lat), float(p_lon)
                location_label = p_village or p_district
                location_source = "profile_gps"
            elif p_village or p_district:
                geo = await geocode_village(p_village or p_district or "", p_district if p_village else None)
                if geo:
                    lat, lon = float(geo["lat"]), float(geo["lon"])
                    location_label = geo.get("name") or p_village or p_district
                    location_source = "profile_village"

        if result is None:
            if lat is None or lon is None:
                result = {
                    "ok": False,
                    "reason": "missing_location",
                    "message_en": "Location is not set. Please share GPS or enter your village name.",
                }
            else:
                forecast, provider_used = await _fetch_forecast(lat, lon, settings.WEATHER_PROVIDER)
                days = forecast.get("days", [])
                window = select_forecast_window(
                    days,
                    timeframe=timeframe,
                    num_days=num_days,
                    target_date=target_date,
                )
                focus_days = window["focus_days"]
                focus_day = focus_days[0] if focus_days else None
                result = {
                    "ok": True,
                    "location": location_label or forecast.get("city") or f"{lat:.3f},{lon:.3f}",
                    "location_source": location_source,
                    "timeframe": timeframe,
                    "mode": window["mode"],
                    "focus_day": focus_day,
                    "focus_days": focus_days,
                    "range_summary": window["range_summary"],
                    "current": forecast.get("current") if timeframe == "today" else None,
                    "advice_flags": compute_advice_flags(focus_days),
                    "days": days[:7],
                    "cache_hit": forecast.get("cache_hit", False),
                    "source": forecast.get("source", provider_used),
                }
    except Exception as exc:
        error_msg = str(exc)
        errors.append(f"weather: {error_msg}")
        result = {"ok": False, "reason": "service_error", "message_en": error_msg}

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "weather", "model": provider_used, "latency_ms": latency, "error": error_msg})
    agents_run.append("weather")

    return {
        "weather_result": result,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
