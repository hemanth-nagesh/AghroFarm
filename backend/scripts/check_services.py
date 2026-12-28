"""Phase 0 smoke test script: tests each configured external service individually."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db.pool import check_db_health, close_pool, init_pool
from app.services.gemini import embed_text, llm
from app.services.gnani import stt, tts
from app.services.openweather import geocode_village, get_5day_forecast
from app.services.tavily import web_search


async def main() -> None:
    s = get_settings()
    missing = s.missing_keys()
    print("Configured env check:")
    if missing:
        print(f"  MISSING: {', '.join(missing)}")
    else:
        print("  All required keys present.")

    # 1. Gemini text
    if s.GEMINI_API_KEY and s.GEMINI_MODEL:
        try:
            out = await llm("Reply with the single Telugu word for 'Hello'.")
            print(f"[OK] Gemini LLM ({s.GEMINI_MODEL}): {out.strip()[:60]}")
        except Exception as e:
            print(f"[FAIL] Gemini LLM: {e}")
    else:
        print("[SKIP] Gemini LLM (set GEMINI_API_KEY and GEMINI_MODEL)")

    # 2. Gemini embeddings (768 dims)
    if s.GEMINI_API_KEY and s.GEMINI_EMBED_MODEL:
        try:
            vec = await embed_text("వరి పంట ఎరువులు", output_dimensionality=768)
            print(f"[OK] Gemini Embed ({s.GEMINI_EMBED_MODEL}): dim={len(vec)}")
        except Exception as e:
            print(f"[FAIL] Gemini Embed: {e}")
    else:
        print("[SKIP] Gemini Embed (set GEMINI_EMBED_MODEL)")

    # 3. Gnani TTS + STT round-trip (Telugu)
    tts_audio: bytes | None = None
    if s.GNANI_API_KEY:
        tts_voice = s.GNANI_TTS_VOICE or "Shubham"
        tts_model = s.GNANI_TTS_MODEL or "timbre-v3.0"
        sample_te = "నమస్కారం, మీరు ఎలా ఉన్నారు?"
        try:
            tts_audio = await tts(
                sample_te,
                language="te-IN",
                model=tts_model,
                voice=tts_voice,
                container="wav",
            )
            out_wav = Path(__file__).resolve().parent / "speech.wav"
            out_wav.write_bytes(tts_audio)
            print(f"[OK] Gnani TTS ({tts_model}, {tts_voice}, wav): {len(tts_audio)} bytes -> {out_wav}")
        except Exception as e:
            print(f"[FAIL] Gnani TTS ({tts_model}, {tts_voice}, wav): {e}")

        # 4. Gnani STT (transcribe the generated Telugu WAV, or a user-provided speech.wav)
        stt_wav_path = Path(__file__).resolve().parent / "speech.wav"
        stt_bytes = tts_audio if tts_audio else (stt_wav_path.read_bytes() if stt_wav_path.exists() else None)
        if stt_bytes:
            try:
                transcript = await stt(stt_bytes, language_code="te-IN")
                print(f"[OK] Gnani STT ({s.GNANI_STT_MODEL}, te-IN): {transcript}")
            except Exception as e:
                print(f"[FAIL] Gnani STT ({s.GNANI_STT_MODEL}, te-IN): {e}")
        else:
            print("[SKIP] Gnani STT (no WAV audio available — TTS failed and no backend/scripts/speech.wav found)")
    else:
        print("[SKIP] Gnani TTS/STT (set GNANI_API_KEY)")

    # 4. OpenWeatherMap
    if s.OPENWEATHERMAP_API_KEY:
        try:
            geo = await geocode_village("Guntur", "Guntur")
            assert geo is not None, "Geocoding returned no results"
            fc = await get_5day_forecast(geo["lat"], geo["lon"])
            print(f"[OK] OpenWeatherMap: {geo['name']} -> {len(fc['days'])} IST days")
        except Exception as e:
            print(f"[FAIL] OpenWeatherMap: {e}")
    else:
        print("[SKIP] OpenWeatherMap (set OPENWEATHERMAP_API_KEY)")

    # 5. Tavily
    if s.TAVILY_API_KEY:
        try:
            hits = await web_search("ANGRAU paddy kharif fertilizer advisory", max_results=1)
            print(f"[OK] Tavily: {len(hits)} result(s)")
        except Exception as e:
            print(f"[FAIL] Tavily: {e}")
    else:
        print("[SKIP] Tavily (set TAVILY_API_KEY)")

    # 6. Supabase Postgres
    if s.DATABASE_URL:
        try:
            await init_pool()
            ok, err = await check_db_health()
            print(f"[{'OK' if ok else 'FAIL'}] Supabase Postgres: {err or 'SELECT 1 succeeded'}")
        except Exception as e:
            print(f"[FAIL] Supabase Postgres: {e}")
        finally:
            await close_pool()
    else:
        print("[SKIP] Supabase Postgres (set DATABASE_URL)")


if __name__ == "__main__":
    asyncio.run(main())
