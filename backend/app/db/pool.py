"""Database connection pool management using asyncpg."""

from __future__ import annotations

import logging
from typing import Optional

import asyncpg

from app.config import get_settings

logger = logging.getLogger(__name__)

_pool: Optional[asyncpg.Pool] = None


async def init_pool() -> Optional[asyncpg.Pool]:
    """Initialize the asyncpg connection pool if DATABASE_URL is configured."""
    global _pool
    if _pool is not None:
        return _pool

    settings = get_settings()
    if not settings.DATABASE_URL:
        logger.warning("DATABASE_URL is not set; starting without database pool.")
        return None

    # Supabase session pooler works cleanly with small pool size on Render free tier.
    _pool = await asyncpg.create_pool(
        dsn=settings.DATABASE_URL,
        min_size=1,
        max_size=5,
        command_timeout=15.0,
        statement_cache_size=0,  # safe with PgBouncer session/transaction poolers
    )
    logger.info("Database pool initialized.")
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("Database pool closed.")


def get_pool() -> Optional[asyncpg.Pool]:
    return _pool


async def check_db_health() -> tuple[bool, Optional[str]]:
    """Run SELECT 1 to report DB status for /api/health."""
    pool = get_pool()
    if pool is None:
        return False, "DATABASE_URL not configured or pool not initialized"
    try:
        async with pool.acquire() as conn:
            val = await conn.fetchval("SELECT 1")
            return val == 1, None
    except Exception as exc:  # pragma: no cover - defensive runtime check
        return False, str(exc)
