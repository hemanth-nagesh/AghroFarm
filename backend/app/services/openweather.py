"""OpenWeatherMap geocoding + 5-day/3-hour forecast (no One Call API) with IST grouping & api_cache."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from app.config import get_settings
from app.db.queries import get_cache, set_cache

IST = ZoneInfo("Asia/Kolkata")
OWM_GEO_URL = "https://api.openweathermap.org/geo/1.0/direct"
OWM_FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"


def group_forecast_by_ist_date(forecast_json: dict[str, Any]) -> list[dict[str, Any]]:
    """Group OpenWeatherMap 3-hour forecast slots by Indian date (IST).

    For each day, compute total rain (mm), high/low temp (°C), strongest wind (m/s),
    max rain probability (pop), and dominant weather description.
    """
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for slot in forecast_json.get("list", []):
        dt_utc = datetime.fromtimestamp(slot["dt"], tz=timezone.utc)
        ist_date = dt_utc.astimezone(IST).date().isoformat()
        buckets[ist_date].append(slot)

    daily: list[dict[str, Any]] = []
    for day in sorted(buckets.keys()):
        slots = buckets[day]
        total_rain_mm = sum(float((s.get("rain") or {}).get("3h", 0.0)) for s in slots)
        high_c = max(float(s["main"]["temp_max"]) for s in slots)
        low_c = min(float(s["main"]["temp_min"]) for s in slots)
        max_wind_ms = max(float((s.get("wind") or {}).get("speed", 0.0)) for s in slots)
        max_pop = max(float(s.get("pop", 0.0)) for s in slots)

        descriptions = [
            w.get("description", "")
            for s in slots
            for w in (s.get("weather") or [])
            if w.get("description")
        ]
        summary = max(set(descriptions), key=descriptions.count) if descriptions else "clear"

        daily.append(
            {
                "date": day,
                "rain_mm": round(total_rain_mm, 1),
                "high_c": round(high_c, 1),
                "low_c": round(low_c, 1),
                "max_wind_ms": round(max_wind_ms, 1),
                "max_wind_kmh": round(max_wind_ms * 3.6, 1),
                "rain_chance_pct": round(max_pop * 100),
                "summary": summary,
                "slots": len(slots),
            }
        )
    return daily


async def geocode_village(village: str, district: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Resolve village (+ optional district) in India to lat/lon, cached in api_cache for 30 days."""
    settings = get_settings()
    if not settings.OPENWEATHERMAP_API_KEY:
        raise RuntimeError("OPENWEATHERMAP_API_KEY is not configured.")

    query = f"{village}, {district}, IN" if district else f"{village}, IN"
    cache_key = f"geo:{query.lower().strip()}"
    cached = await get_cache(cache_key)
    if cached:
        return cached

    async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
        r = await client.get(
            OWM_GEO_URL,
            params={"q": query, "limit": 1, "appid": settings.OPENWEATHERMAP_API_KEY},
        )
        r.raise_for_status()
        items = r.json()
        if not items:
            # Retry with just village, IN
            if district:
                r = await client.get(
                    OWM_GEO_URL,
                    params={"q": f"{village}, IN", "limit": 1, "appid": settings.OPENWEATHERMAP_API_KEY},
                )
                r.raise_for_status()
                items = r.json()
            if not items:
                return None

    top = items[0]
    result = {
        "name": top.get("name", village),
        "state": top.get("state", ""),
        "lat": float(top["lat"]),
        "lon": float(top["lon"]),
    }
    await set_cache(cache_key, result, ttl_seconds=30 * 24 * 3600)
    return result


async def get_5day_forecast(lat: float, lon: float) -> dict[str, Any]:
    """Fetch 5-day/3-hour forecast (cached 1 hour in api_cache) and group by IST date."""
    settings = get_settings()
    if not settings.OPENWEATHERMAP_API_KEY:
        raise RuntimeError("OPENWEATHERMAP_API_KEY is not configured.")

    # Round coordinates to ~1km grid for better cache reuse
    rlat, rlon = round(lat, 2), round(lon, 2)
    cache_key = f"owm:forecast:{rlat}:{rlon}"
    cached = await get_cache(cache_key)
    if cached:
        return {**cached, "cache_hit": True}

    async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
        r = await client.get(
            OWM_FORECAST_URL,
            params={
                "lat": lat,
                "lon": lon,
                "units": "metric",
                "appid": settings.OPENWEATHERMAP_API_KEY,
            },
        )
        r.raise_for_status()
        raw = r.json()

    daily = group_forecast_by_ist_date(raw)
    result = {
        "city": (raw.get("city") or {}).get("name", ""),
        "lat": lat,
        "lon": lon,
        "days": daily,
        "fetched_at": datetime.now(IST).isoformat(),
    }
    await set_cache(cache_key, result, ttl_seconds=3600)
    return {**result, "cache_hit": False}
