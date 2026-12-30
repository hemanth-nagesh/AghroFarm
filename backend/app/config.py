"""Backend configuration loaded from environment / .env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import BaseModel

# Load .env from repo root (when running locally) or backend/
_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
_BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV)
elif _BACKEND_ENV.exists():
    load_dotenv(_BACKEND_ENV)
else:
    load_dotenv()


REQUIRED_KEYS = (
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_EMBED_MODEL",
    "GNANI_API_KEY",
    "GNANI_STT_MODEL",
    "GNANI_TTS_MODEL",
    "GNANI_TTS_VOICE",
    "OPENWEATHERMAP_API_KEY",
    "TAVILY_API_KEY",
    "DATABASE_URL",
    "SUPABASE_URL",
    "SUPABASE_SERVICE_ROLE_KEY",
)


class Settings(BaseModel):
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = ""
    GEMINI_ROUTER_MODEL: str = ""
    GEMINI_WRITER_MODEL: str = ""
    GEMINI_VISION_MODEL: str = ""
    GEMINI_EMBED_MODEL: str = ""
    GNANI_API_KEY: str = ""
    GNANI_STT_MODEL: str = "prisma-v3.0"
    GNANI_TTS_MODEL: str = "timbre-v3.0"
    GNANI_TTS_VOICE: str = ""
    GNANI_TTS_CONTAINER: str = "mp3"
    GNANI_TTS_SAMPLE_RATE: int = 24000
    OPENWEATHERMAP_API_KEY: str = ""
    WEATHER_PROVIDER: str = "openmeteo_primary"
    WEATHER_CACHE_TTL_SECONDS: int = 1800
    TAVILY_API_KEY: str = ""
    WEB_CACHE_PRICE_TTL_SECONDS: int = 3600
    WEB_CACHE_GENERAL_TTL_SECONDS: int = 86400
    DATABASE_URL: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""

    # Runtime limits suited for Render free plan (512 MB RAM)
    MAX_AUDIO_BYTES: int = 8 * 1024 * 1024
    MAX_PHOTO_BYTES: int = 2 * 1024 * 1024
    MAX_TEXT_CHARS: int = 1000
    RATE_LIMIT_REQUESTS: int = 20
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    LLM_TIMEOUT_SECONDS: float = 25.0
    HTTP_TIMEOUT_SECONDS: float = 20.0
    TTS_CACHE_BUCKET: str = "tts-cache"
    # Number of reverse-proxy hops in front of the app (Render = 1). Used to pick the real client IP
    # from X-Forwarded-For; set 0 to ignore the header entirely.
    TRUSTED_PROXY_HOPS: int = 1
    TTS_CACHE_MAX_CHARS: int = 160  # only cache short/reusable utterances in Supabase Storage
    HOUSEKEEPING_INTERVAL_SECONDS: int = 6 * 3600
    TRACE_RETENTION_DAYS: int = 30

    @classmethod
    def from_env(cls, *, strict: bool = False) -> "Settings":
        values = {
            "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY", "").strip(),
            "GEMINI_MODEL": os.getenv("GEMINI_MODEL", "").strip(),
            "GEMINI_ROUTER_MODEL": os.getenv("GEMINI_ROUTER_MODEL", "").strip(),
            "GEMINI_WRITER_MODEL": os.getenv("GEMINI_WRITER_MODEL", "").strip(),
            "GEMINI_VISION_MODEL": os.getenv("GEMINI_VISION_MODEL", "").strip(),
            "GEMINI_EMBED_MODEL": os.getenv("GEMINI_EMBED_MODEL", "").strip(),
            "GNANI_API_KEY": os.getenv("GNANI_API_KEY", "").strip(),
            "GNANI_STT_MODEL": os.getenv("GNANI_STT_MODEL", "prisma-v3.0").strip() or "prisma-v3.0",
            "GNANI_TTS_MODEL": os.getenv("GNANI_TTS_MODEL", "timbre-v3.0").strip() or "timbre-v3.0",
            "GNANI_TTS_VOICE": os.getenv("GNANI_TTS_VOICE", "").strip(),
            "GNANI_TTS_CONTAINER": (os.getenv("GNANI_TTS_CONTAINER", "mp3").strip() or "mp3").lower(),
            "GNANI_TTS_SAMPLE_RATE": int(os.getenv("GNANI_TTS_SAMPLE_RATE", "24000").strip() or "24000"),
            "OPENWEATHERMAP_API_KEY": os.getenv("OPENWEATHERMAP_API_KEY", "").strip(),
            "WEATHER_PROVIDER": (os.getenv("WEATHER_PROVIDER", "openmeteo_primary").strip() or "openmeteo_primary").lower(),
            "WEATHER_CACHE_TTL_SECONDS": int(os.getenv("WEATHER_CACHE_TTL_SECONDS", "1800").strip() or "1800"),
            "TAVILY_API_KEY": os.getenv("TAVILY_API_KEY", "").strip(),
            "WEB_CACHE_PRICE_TTL_SECONDS": int(os.getenv("WEB_CACHE_PRICE_TTL_SECONDS", "3600").strip() or "3600"),
            "WEB_CACHE_GENERAL_TTL_SECONDS": int(os.getenv("WEB_CACHE_GENERAL_TTL_SECONDS", "86400").strip() or "86400"),
            "DATABASE_URL": os.getenv("DATABASE_URL", "").strip(),
            "SUPABASE_URL": os.getenv("SUPABASE_URL", "").strip(),
            "SUPABASE_SERVICE_ROLE_KEY": os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
            "TRUSTED_PROXY_HOPS": int(os.getenv("TRUSTED_PROXY_HOPS", "1").strip() or "1"),
            "TTS_CACHE_MAX_CHARS": int(os.getenv("TTS_CACHE_MAX_CHARS", "160").strip() or "160"),
            "TRACE_RETENTION_DAYS": int(os.getenv("TRACE_RETENTION_DAYS", "30").strip() or "30"),
        }
        settings = cls(**values)
        if strict:
            settings.validate_required()
        return settings

    def missing_keys(self) -> list[str]:
        return [k for k in REQUIRED_KEYS if not getattr(self, k)]

    def validate_required(self, keys: Optional[list[str]] = None) -> None:
        check = keys if keys is not None else list(REQUIRED_KEYS)
        missing = [k for k in check if not getattr(self, k)]
        if missing:
            raise RuntimeError(
                f"Missing required environment variables: {', '.join(missing)}. "
                "Copy .env.example to .env and fill in all values."
            )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance (non-strict so unit tests & Phase 1 health can boot)."""
    strict = os.getenv("STRICT_CONFIG", "false").lower() in {"1", "true", "yes"}
    return Settings.from_env(strict=strict)


def clear_settings_cache() -> None:
    get_settings.cache_clear()
