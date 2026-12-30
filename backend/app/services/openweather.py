"""OpenWeatherMap geocoding/reverse-geocoding + 5-day/3-hour forecast (IST) with Nominatim fallback."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from app.config import get_settings
from app.db.queries import get_cache, set_cache
from app.services.http_client import get_shared_http_client

IST = ZoneInfo("Asia/Kolkata")
OWM_GEO_URL = "https://api.openweathermap.org/geo/1.0/direct"
OWM_REVERSE_GEO_URL = "https://api.openweathermap.org/geo/1.0/reverse"
OWM_FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"

PREFERRED_STATES = ("karnataka", "andhra pradesh", "telangana")


def _state_rank(state: str) -> int:
    s = (state or "").strip().lower()
    if s in PREFERRED_STATES:
        return len(PREFERRED_STATES) - PREFERRED_STATES.index(s)
    return 0


def _hour_bucket(hour: int) -> str:
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


def _weather_severity_rank(description: str) -> int:
    d = (description or "").lower()
    if "thunderstorm" in d or "storm" in d:
        return 60
    if "heavy" in d and "rain" in d:
        return 50
    if "moderate rain" in d or "shower" in d:
        return 40
    if "rain" in d:
        return 35
    if "drizzle" in d:
        return 30
    if "mist" in d or "fog" in d or "haze" in d:
        return 20
    if "overcast" in d or "broken clouds" in d:
        return 15
    if "cloud" in d:
        return 10
    return 1


def group_forecast_by_ist_date(forecast_json: dict[str, Any]) -> list[dict[str, Any]]:
    """Group OpenWeatherMap 3-hour forecast slots by Indian date (IST).

    For each day, compute total rain (mm), high/low temp (°C), strongest wind (m/s & km/h),
    gusts, average humidity, feels-like max, max rain probability (pop), peak rain window,
    partial-day indicator, and severity-ranked weather description.
    """
    buckets: dict[str, list[tuple[datetime, dict[str, Any]]]] = defaultdict(list)
    for slot in forecast_json.get("list", []):
        dt_utc = datetime.fromtimestamp(slot["dt"], tz=timezone.utc)
        dt_ist = dt_utc.astimezone(IST)
        buckets[dt_ist.date().isoformat()].append((dt_ist, slot))

    daily: list[dict[str, Any]] = []
    for day in sorted(buckets.keys()):
        items = buckets[day]
        slots = [s for _, s in items]
        total_rain_mm = sum(float((s.get("rain") or {}).get("3h", 0.0)) for s in slots)
        high_c = max(float(s["main"]["temp_max"]) for s in slots)
        low_c = min(float(s["main"]["temp_min"]) for s in slots)
        max_wind_ms = max(float((s.get("wind") or {}).get("speed", 0.0)) for s in slots)
        gusts = [float((s.get("wind") or {}).get("gust", 0.0)) for s in slots if (s.get("wind") or {}).get("gust") is not None]
        max_gust_kmh = round(max(gusts) * 3.6, 1) if gusts else None
        hums = [float(s["main"]["humidity"]) for s in slots if s.get("main", {}).get("humidity") is not None]
        humidity_avg = round(sum(hums) / len(hums)) if hums else None
        feels = [float(s["main"]["feels_like"]) for s in slots if s.get("main", {}).get("feels_like") is not None]
        feels_max = round(max(feels), 1) if feels else None
        max_pop = max(float(s.get("pop", 0.0)) for s in slots)

        # Peak rain window across IST time-of-day buckets
        window_rain: dict[str, float] = defaultdict(float)
        window_pop: dict[str, list[float]] = defaultdict(list)
        rain_slots = 0
        for dt_ist, s in items:
            w = _hour_bucket(dt_ist.hour)
            r3 = float((s.get("rain") or {}).get("3h", 0.0))
            pop = float(s.get("pop", 0.0))
            window_rain[w] += r3
            window_pop[w].append(pop)
            if r3 >= 0.2 or pop >= 0.4:
                rain_slots += 1

        window_scores: list[tuple[float, float, str]] = []
        for w in ("morning", "afternoon", "evening", "night"):
            wr = window_rain.get(w, 0.0)
            wp = max(window_pop.get(w, [0.0]))
            if wr >= 0.2 or wp >= 0.3:
                window_scores.append((wr, wp, w))
        rain_window: Optional[str] = None
        if window_scores:
            window_scores.sort(key=lambda t: (t[0], t[1]), reverse=True)
            rain_window = window_scores[0][2]

        descriptions = [
            w.get("description", "")
            for s in slots
            for w in (s.get("weather") or [])
            if w.get("description")
        ]
        summary = max(descriptions, key=_weather_severity_rank) if descriptions else "clear sky"

        entry: dict[str, Any] = {
            "date": day,
            "rain_mm": round(total_rain_mm, 1),
            "high_c": round(high_c, 1),
            "low_c": round(low_c, 1),
            "max_wind_ms": round(max_wind_ms, 1),
            "max_wind_kmh": round(max_wind_ms * 3.6, 1),
            "rain_chance_pct": round(max_pop * 100),
            "summary": summary,
            "rain_window": rain_window,
            "rain_slots": rain_slots,
            "humidity_avg_pct": humidity_avg,
            "is_partial_day": len(slots) < 8,
            "slots": len(slots),
        }
        if max_gust_kmh is not None:
            entry["max_gust_kmh"] = max_gust_kmh
        if feels_max is not None:
            entry["feels_like_max_c"] = feels_max
        daily.append(entry)
    return daily


def _pick_best_geo_item(items: list[dict[str, Any]]) -> dict[str, Any]:
    return max(items, key=lambda item: _state_rank(item.get("state") or ""))


async def _nominatim_search(query: str) -> Optional[dict[str, Any]]:
    settings = get_settings()
    headers = {"User-Agent": "KisanVoiceAgreFarm/1.0"}
    try:
        client = get_shared_http_client()
        r = await client.get(
            NOMINATIM_SEARCH_URL,
            params={"q": query, "format": "jsonv2", "limit": 5, "countrycodes": "in", "addressdetails": 1},
            headers=headers,
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        r.raise_for_status()
        items = r.json()
        if not items:
            return None

        def _score(it: dict[str, Any]) -> int:
            addr = it.get("address") or {}
            return _state_rank(addr.get("state") or "")

        top = max(items, key=_score)
        addr = top.get("address") or {}
        name = (
            addr.get("village")
            or addr.get("town")
            or addr.get("city")
            or addr.get("suburb")
            or addr.get("county")
            or top.get("name")
            or query
        )
        return {
            "name": name,
            "district": addr.get("state_district") or addr.get("county") or "",
            "state": addr.get("state") or "",
            "lat": float(top["lat"]),
            "lon": float(top["lon"]),
        }
    except Exception:
        return None


async def geocode_village(village: str, district: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Resolve village/address (+ optional district) in India to lat/lon, preferring Karnataka."""
    settings = get_settings()
    clean_v = (village or "").strip()
    clean_d = (district or "").strip() or None
    if not clean_v:
        return None

    query = f"{clean_v}, {clean_d}, IN" if clean_d else f"{clean_v}, IN"
    cache_key = f"geo:v2:{query.lower().strip()}"
    cached = await get_cache(cache_key)
    if cached:
        return cached

    result: Optional[dict[str, Any]] = None
    if settings.OPENWEATHERMAP_API_KEY:
        try:
            client = get_shared_http_client()
            r = await client.get(
                OWM_GEO_URL,
                params={"q": query, "limit": 5, "appid": settings.OPENWEATHERMAP_API_KEY},
                timeout=settings.HTTP_TIMEOUT_SECONDS,
            )
            r.raise_for_status()
            items = r.json()
            if not items and clean_d:
                r = await client.get(
                    OWM_GEO_URL,
                    params={"q": f"{clean_v}, IN", "limit": 5, "appid": settings.OPENWEATHERMAP_API_KEY},
                    timeout=settings.HTTP_TIMEOUT_SECONDS,
                )
                r.raise_for_status()
                items = r.json()
            if items:
                top = _pick_best_geo_item(items)
                result = {
                    "name": top.get("name", clean_v),
                    "district": clean_d or "",
                    "state": top.get("state", ""),
                        "lat": float(top["lat"]),
                        "lon": float(top["lon"]),
                    }
        except Exception:
            result = None

    # Fallback to Nominatim for detailed addresses, mandals, or pincodes
    if result is None:
        nom_query = f"{clean_v}, {clean_d}, India" if clean_d else f"{clean_v}, India"
        result = await _nominatim_search(nom_query)

    if result is not None:
        await set_cache(cache_key, result, ttl_seconds=30 * 24 * 3600)
    return result


async def reverse_geocode(lat: float, lon: float) -> Optional[dict[str, Any]]:
    """Convert GPS coordinates into a human-readable village/town and district."""
    settings = get_settings()
    rlat, rlon = round(float(lat), 3), round(float(lon), 3)
    cache_key = f"rgeo:v1:{rlat}:{rlon}"
    cached = await get_cache(cache_key)
    if cached:
        return cached

    result: Optional[dict[str, Any]] = None
    # Prefer Nominatim first for Indian village/mandal/district granularity
    try:
        headers = {"User-Agent": "KisanVoiceAgreFarm/1.0"}
        client = get_shared_http_client()
        r = await client.get(
            NOMINATIM_REVERSE_URL,
            params={"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 14, "addressdetails": 1},
            headers=headers,
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        r.raise_for_status()
        data = r.json()
        addr = data.get("address") or {}
        village = (
            addr.get("village")
            or addr.get("suburb")
            or addr.get("hamlet")
            or addr.get("town")
            or addr.get("city")
            or addr.get("county")
            or ""
        )
        district = addr.get("state_district") or addr.get("county") or addr.get("city") or ""
        state = addr.get("state") or ""
        if village or district:
            result = {
                "village": village or district,
                "district": district.replace(" District", "").strip(),
                "state": state,
                "lat": float(lat),
                "lon": float(lon),
                "source": "nominatim",
            }
    except Exception:
        result = None

    if result is None and settings.OPENWEATHERMAP_API_KEY:
        try:
            client = get_shared_http_client()
            r = await client.get(
                OWM_REVERSE_GEO_URL,
                params={"lat": lat, "lon": lon, "limit": 1, "appid": settings.OPENWEATHERMAP_API_KEY},
                timeout=settings.HTTP_TIMEOUT_SECONDS,
            )
            r.raise_for_status()
            items = r.json()
            if items:
                top = items[0]
                result = {
                    "village": top.get("name", ""),
                    "district": "",
                    "state": top.get("state", ""),
                    "lat": float(lat),
                    "lon": float(lon),
                    "source": "openweathermap",
                }
        except Exception:
            result = None

    if result is not None:
        await set_cache(cache_key, result, ttl_seconds=30 * 24 * 3600)
    return result


async def get_5day_forecast(lat: float, lon: float) -> dict[str, Any]:
    """Fetch 5-day/3-hour forecast (cached) and group by IST date, filtering stale days."""
    settings = get_settings()
    if not settings.OPENWEATHERMAP_API_KEY:
        raise RuntimeError("OPENWEATHERMAP_API_KEY is not configured.")

    today_s = datetime.now(IST).date().isoformat()
    # Round coordinates to ~1km grid for better cache reuse
    rlat, rlon = round(lat, 2), round(lon, 2)
    cache_key = f"owm:forecast:{rlat}:{rlon}"
    cached = await get_cache(cache_key)
    if cached:
        fresh_days = [d for d in cached.get("days", []) if d.get("date", "") >= today_s]
        if fresh_days:
            return {**cached, "days": fresh_days, "cache_hit": True}

    client = get_shared_http_client()
    r = await client.get(
        OWM_FORECAST_URL,
        params={
            "lat": lat,
            "lon": lon,
            "units": "metric",
            "appid": settings.OPENWEATHERMAP_API_KEY,
        },
        timeout=settings.HTTP_TIMEOUT_SECONDS,
    )
    r.raise_for_status()
    raw = r.json()

    daily = [d for d in group_forecast_by_ist_date(raw) if d.get("date", "") >= today_s]
    result = {
        "city": (raw.get("city") or {}).get("name", ""),
        "lat": lat,
        "lon": lon,
        "days": daily,
        "fetched_at": datetime.now(IST).isoformat(),
        "source": "OpenWeatherMap 5-day/3-hour forecast",
    }
    await set_cache(cache_key, result, ttl_seconds=settings.WEATHER_CACHE_TTL_SECONDS)
    return {**result, "cache_hit": False}
