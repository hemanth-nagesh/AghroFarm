"""Open-Meteo 7-day forecast service (free, no API key) with IST hourly aggregation & api_cache."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from app.config import get_settings
from app.db.queries import get_cache, set_cache
from app.services.http_client import get_shared_http_client

IST = ZoneInfo("Asia/Kolkata")
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

WMO_DESCRIPTIONS: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "dense freezing drizzle",
    61: "light rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "moderate snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "light snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}


def wmo_code_to_summary(code: Optional[int]) -> str:
    if code is None:
        return "clear sky"
    return WMO_DESCRIPTIONS.get(int(code), "partly cloudy")


def _hour_bucket(hour: int) -> str:
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


def _compute_hourly_stats(hourly: dict[str, Any]) -> dict[str, dict[str, Any]]:
    times = hourly.get("time") or []
    pops = hourly.get("precipitation_probability") or []
    precs = hourly.get("precipitation") or []
    hums = hourly.get("relative_humidity_2m") or []
    winds = hourly.get("wind_speed_10m") or []

    by_day: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "hums": [],
            "rain_by_window": defaultdict(float),
            "pop_by_window": defaultdict(list),
            "rain_hours": 0,
            "wind_max": 0.0,
        }
    )

    for i, ts in enumerate(times):
        if not ts or "T" not in ts:
            continue
        day_s, time_s = ts.split("T", 1)
        try:
            hour = int(time_s.split(":", 1)[0])
        except ValueError:
            continue
        bucket = _hour_bucket(hour)
        entry = by_day[day_s]

        pop = pops[i] if i < len(pops) and pops[i] is not None else 0
        prec = precs[i] if i < len(precs) and precs[i] is not None else 0.0
        hum = hums[i] if i < len(hums) and hums[i] is not None else None
        wind = winds[i] if i < len(winds) and winds[i] is not None else 0.0

        if hum is not None:
            entry["hums"].append(float(hum))
        entry["rain_by_window"][bucket] += float(prec)
        entry["pop_by_window"][bucket].append(float(pop))
        if float(prec) >= 0.2 or float(pop) >= 40:
            entry["rain_hours"] += 1
        entry["wind_max"] = max(entry["wind_max"], float(wind))

    out: dict[str, dict[str, Any]] = {}
    for day_s, entry in by_day.items():
        hums_list = entry["hums"]
        humidity_avg = round(sum(hums_list) / len(hums_list)) if hums_list else None

        # Pick peak rain window if meaningful rain/probability exists
        window_scores: list[tuple[float, float, str]] = []
        for w in ("morning", "afternoon", "evening", "night"):
            w_rain = entry["rain_by_window"].get(w, 0.0)
            w_pops = entry["pop_by_window"].get(w, [])
            w_pop_max = max(w_pops) if w_pops else 0.0
            if w_rain >= 0.2 or w_pop_max >= 30:
                window_scores.append((w_rain, w_pop_max, w))
        rain_window: Optional[str] = None
        if window_scores:
            window_scores.sort(key=lambda t: (t[0], t[1]), reverse=True)
            rain_window = window_scores[0][2]

        out[day_s] = {
            "humidity_avg_pct": humidity_avg,
            "rain_window": rain_window,
            "rain_hours": entry["rain_hours"],
            "hourly_wind_max_kmh": round(entry["wind_max"], 1),
        }
    return out


def normalize_openmeteo_response(raw: dict[str, Any], *, lat: float, lon: float, model_label: str) -> dict[str, Any]:
    """Normalize Open-Meteo JSON into the shared Kisan Voice weather schema."""
    now_ist = datetime.now(IST)
    today_s = now_ist.date().isoformat()

    current_raw = raw.get("current") or {}
    current: Optional[dict[str, Any]] = None
    if current_raw.get("temperature_2m") is not None:
        current = {
            "temp_c": round(float(current_raw["temperature_2m"]), 1),
            "feels_like_c": round(float(current_raw.get("apparent_temperature", current_raw["temperature_2m"])), 1),
            "humidity_pct": round(float(current_raw["relative_humidity_2m"])) if current_raw.get("relative_humidity_2m") is not None else None,
            "rain_mm": round(float(current_raw.get("precipitation") or 0.0), 1),
            "wind_kmh": round(float(current_raw.get("wind_speed_10m") or 0.0), 1),
            "summary": wmo_code_to_summary(current_raw.get("weather_code")),
            "time": current_raw.get("time"),
        }

    hourly_stats = _compute_hourly_stats(raw.get("hourly") or {})
    daily_raw = raw.get("daily") or {}
    dates = daily_raw.get("time") or []
    t_max = daily_raw.get("temperature_2m_max") or []
    t_min = daily_raw.get("temperature_2m_min") or []
    p_sum = daily_raw.get("precipitation_sum") or []
    p_prob = daily_raw.get("precipitation_probability_max") or []
    w_max = daily_raw.get("wind_speed_10m_max") or []
    g_max = daily_raw.get("wind_gusts_10m_max") or []
    a_max = daily_raw.get("apparent_temperature_max") or []
    codes = daily_raw.get("weather_code") or []

    days: list[dict[str, Any]] = []
    for i, day_s in enumerate(dates):
        if day_s < today_s:
            continue
        hs = hourly_stats.get(day_s, {})
        high_c = float(t_max[i]) if i < len(t_max) and t_max[i] is not None else 0.0
        low_c = float(t_min[i]) if i < len(t_min) and t_min[i] is not None else 0.0
        rain_mm = float(p_sum[i]) if i < len(p_sum) and p_sum[i] is not None else 0.0
        pop_pct = round(float(p_prob[i])) if i < len(p_prob) and p_prob[i] is not None else 0
        wind_kmh = float(w_max[i]) if i < len(w_max) and w_max[i] is not None else float(hs.get("hourly_wind_max_kmh") or 0.0)
        gust_kmh = float(g_max[i]) if i < len(g_max) and g_max[i] is not None else None
        feels_max = float(a_max[i]) if i < len(a_max) and a_max[i] is not None else None
        code = codes[i] if i < len(codes) else None

        day_obj: dict[str, Any] = {
            "date": day_s,
            "rain_mm": round(rain_mm, 1),
            "high_c": round(high_c, 1),
            "low_c": round(low_c, 1),
            "max_wind_kmh": round(wind_kmh, 1),
            "rain_chance_pct": max(0, min(100, pop_pct)),
            "summary": wmo_code_to_summary(code),
            "rain_window": hs.get("rain_window"),
            "rain_hours": hs.get("rain_hours", 0),
            "humidity_avg_pct": hs.get("humidity_avg_pct"),
            "is_partial_day": day_s == today_s and now_ist.hour >= 10,
        }
        if gust_kmh is not None:
            day_obj["max_gust_kmh"] = round(gust_kmh, 1)
        if feels_max is not None:
            day_obj["feels_like_max_c"] = round(feels_max, 1)
        days.append(day_obj)

    return {
        "city": "",
        "lat": lat,
        "lon": lon,
        "current": current,
        "days": days,
        "fetched_at": now_ist.isoformat(),
        "source": f"Open-Meteo ({model_label})",
    }


async def get_7day_forecast_openmeteo(lat: float, lon: float, *, forecast_days: int = 7) -> dict[str, Any]:
    """Fetch 7-day forecast from Open-Meteo (ECMWF IFS 0.25° with best_match fallback)."""
    settings = get_settings()
    rlat, rlon = round(lat, 2), round(lon, 2)
    cache_key = f"om:forecast:{forecast_days}:{rlat}:{rlon}"
    today_s = datetime.now(IST).date().isoformat()

    cached = await get_cache(cache_key)
    if cached:
        fresh_days = [d for d in cached.get("days", []) if d.get("date", "") >= today_s]
        if len(fresh_days) >= min(forecast_days, 5):
            return {**cached, "days": fresh_days, "cache_hit": True}

    base_params: dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,wind_speed_10m,weather_code",
        "daily": (
            "temperature_2m_max,temperature_2m_min,apparent_temperature_max,"
            "precipitation_sum,precipitation_probability_max,"
            "wind_speed_10m_max,wind_gusts_10m_max,weather_code"
        ),
        "hourly": "temperature_2m,precipitation_probability,precipitation,wind_speed_10m,relative_humidity_2m",
        "timezone": "Asia/Kolkata",
        "forecast_days": forecast_days,
    }

    last_err: Optional[Exception] = None
    client = get_shared_http_client()
    for model_name in ("ecmwf_ifs025", None):
        params = dict(base_params)
        if model_name:
            params["models"] = model_name
        try:
            r = await client.get(OPEN_METEO_URL, params=params, timeout=settings.HTTP_TIMEOUT_SECONDS)
            r.raise_for_status()
            raw = r.json()
            daily_times = (raw.get("daily") or {}).get("time") or []
            if not daily_times:
                raise RuntimeError("Open-Meteo returned empty daily forecast.")
            result = normalize_openmeteo_response(
                raw,
                lat=lat,
                lon=lon,
                model_label=model_name or "best_match",
            )
            await set_cache(cache_key, result, ttl_seconds=settings.WEATHER_CACHE_TTL_SECONDS)
            return {**result, "cache_hit": False}
        except Exception as exc:
            last_err = exc
            continue

    assert last_err is not None
    raise last_err
