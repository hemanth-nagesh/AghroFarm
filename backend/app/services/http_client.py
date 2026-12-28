"""Shared pooled httpx.AsyncClient with safe event-loop scoping for keep-alive TLS reuse."""

from __future__ import annotations

import asyncio
from typing import Optional

import httpx

_client: Optional[httpx.AsyncClient] = None
_client_loop: Optional[asyncio.AbstractEventLoop] = None


def get_shared_http_client() -> httpx.AsyncClient:
    """Return a reusable keep-alive AsyncClient bound to the current running event loop."""
    global _client, _client_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if _client is None or _client.is_closed or (_client_loop is not None and _client_loop is not loop):
        limits = httpx.Limits(max_keepalive_connections=12, max_connections=24, keepalive_expiry=60.0)
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=10.0, read=30.0),
            limits=limits,
        )
        _client_loop = loop
    return _client


async def close_shared_http_client() -> None:
    """Close the shared AsyncClient cleanly on FastAPI shutdown."""
    global _client, _client_loop
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
    _client_loop = None
