"""Tavily web search wrapper (used only as fallback when doc_chunks has no match)."""

from __future__ import annotations

from typing import Any

import httpx

from app.config import get_settings

TAVILY_SEARCH_URL = "https://api.tavily.com/search"


async def web_search(query: str, *, max_results: int = 3) -> list[dict[str, Any]]:
    """Run a concise Tavily search and return normalized results."""
    settings = get_settings()
    if not settings.TAVILY_API_KEY:
        raise RuntimeError("TAVILY_API_KEY is not configured.")

    async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
        r = await client.post(
            TAVILY_SEARCH_URL,
            json={
                "api_key": settings.TAVILY_API_KEY,
                "query": query,
                "search_depth": "basic",
                "max_results": max_results,
            },
        )
        r.raise_for_status()
        data = r.json()

    return [
        {
            "title": item.get("title", ""),
            "url": item.get("url", ""),
            "content": (item.get("content") or "")[:500],
        }
        for item in data.get("results", [])
    ]
