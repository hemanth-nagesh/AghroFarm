"""Quick evaluation script for weather providers (Karnataka locations) & Telugu numeric grounding."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.safety import validate_weather_numbers
from app.agents.weather import compute_advice_flags, select_forecast_window
from app.services.openmeteo import get_7day_forecast_openmeteo
from app.services.openweather import get_5day_forecast
from app.utils.telugu_numbers import format_weather_te, has_disallowed_speech_chars

KA_LOCATIONS = [
    ("Bengaluru", 12.9716, 77.5946),
    ("Mysuru", 12.2958, 76.6394),
    ("Ballari", 15.1394, 76.9214),
]


async def main() -> None:
    print("Evaluating weather providers across Karnataka sample locations...\n")
    for name, lat, lon in KA_LOCATIONS:
        om_days = []
        owm_days = []
        try:
            om = await get_7day_forecast_openmeteo(lat, lon, forecast_days=7)
            om_days = om.get("days", [])
            print(f"[OK] Open-Meteo ({name}): {len(om_days)} days ({om.get('source')})")
        except Exception as exc:
            print(f"[FAIL] Open-Meteo ({name}): {exc}")

        try:
            owm = await get_5day_forecast(lat, lon)
            owm_days = owm.get("days", [])
            print(f"[OK] OpenWeatherMap ({name}): {len(owm_days)} days")
        except Exception as exc:
            print(f"[SKIP/FAIL] OpenWeatherMap ({name}): {exc}")

        # Compare overlapping dates
        if om_days and owm_days:
            owm_map = {d["date"]: d for d in owm_days}
            diffs_hi, diffs_lo, diffs_rain = [], [], []
            for d in om_days:
                o = owm_map.get(d["date"])
                if not o:
                    continue
                diffs_hi.append(abs(float(d["high_c"]) - float(o["high_c"])))
                diffs_lo.append(abs(float(d["low_c"]) - float(o["low_c"])))
                diffs_rain.append(abs(float(d["rain_mm"]) - float(o["rain_mm"])))
            if diffs_hi:
                print(
                    f"     Spread (OM vs OWM) over {len(diffs_hi)} day(s): "
                    f"high={sum(diffs_hi)/len(diffs_hi):.1f}°C, "
                    f"low={sum(diffs_lo)/len(diffs_lo):.1f}°C, "
                    f"rain={sum(diffs_rain)/len(diffs_rain):.1f}mm"
                )

        # Verify Telugu formatting & zero-digit speech_te invariant for both day & week
        if om_days:
            for tf in ("today", "tomorrow", "week"):
                win = select_forecast_window(om_days, timeframe=tf)
                w_res = {
                    "ok": True,
                    "location": name,
                    "timeframe": tf,
                    "mode": win["mode"],
                    "focus_day": win["focus_days"][0] if win["focus_days"] else None,
                    "focus_days": win["focus_days"],
                    "range_summary": win["range_summary"],
                    "current": None,
                    "advice_flags": compute_advice_flags(win["focus_days"]),
                }
                disp, sp = format_weather_te(w_res)
                violations = validate_weather_numbers(disp, w_res)
                bad_speech = has_disallowed_speech_chars(sp)
                status = "OK" if (not violations and not bad_speech) else "FAIL"
                print(
                    f"     [{status}] {tf}: weather_violations={len(violations)} "
                    f"disallowed_speech_chars={bad_speech}"
                )
        print()


if __name__ == "__main__":
    asyncio.run(main())
