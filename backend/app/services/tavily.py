"""Tavily web search service with trusted-domain filtering, freshness controls, and api_cache."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Optional
from urllib.parse import urlparse

from app.config import get_settings
from app.db.queries import get_cache, set_cache
from app.services.http_client import get_shared_http_client

logger = logging.getLogger(__name__)

TAVILY_SEARCH_URL = "https://api.tavily.com/search"

# Verified official Indian & Karnataka agricultural portals
TRUSTED_DOMAINS: tuple[str, ...] = (
    "agmarknet.gov.in",
    "enam.gov.in",
    "kvk.icar.gov.in",
    "icar.org.in",
    "ppqs.gov.in",  # CIB&RC registered label claims & approved products
    "karnataka.gov.in",
    "raitamitra.karnataka.gov.in",
    "pmkisan.gov.in",
    "myscheme.gov.in",
    "uasd.edu",  # UAS Dharwad
    "uasbangalore.edu.in",  # UAS Bangalore
    "uasraichur.edu.in",  # UAS Raichur
    "uahs.edu.in",  # KSNUAHS Shivamogga
)

_MAX_SNIPPET_CHARS = 900


def is_trusted_url(url: str, domains: tuple[str, ...] = TRUSTED_DOMAINS) -> bool:
    """Return True only when the URL hostname exactly matches or is a subdomain of a trusted domain."""
    if not url:
        return False
    try:
        host = (urlparse(url.strip()).hostname or "").lower().rstrip(".")
    except Exception:
        return False
    if not host:
        return False
    return any(host == d or host.endswith("." + d) for d in domains)


def _build_cache_key(
    *,
    query: str,
    include_domains: Optional[list[str]],
    topic: str,
    time_range: Optional[str],
    days: Optional[int],
    search_depth: str,
    max_results: int,
    include_answer: bool,
) -> str:
    payload = {
        "q": " ".join((query or "").lower().split()),
        "domains": sorted(d.lower().strip() for d in (include_domains or []) if d.strip()),
        "topic": topic,
        "time_range": time_range,
        "days": days,
        "depth": search_depth,
        "max": max_results,
        "ans": include_answer,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    return f"tavily:{digest}"


def _freshness_to_tavily_params(freshness: Optional[str], topic: str) -> tuple[Optional[str], Optional[int]]:
    """Map semantic freshness ('today'/'this_week'/'general') to Tavily's time_range / days params.

    Tavily accepts `time_range` for general searches and `days` specifically when `topic='news'`.
    """
    f = (freshness or "general").lower().strip()
    if f == "today":
        return ("day", 3) if topic == "news" else ("day", None)
    if f in {"this_week", "recent", "week"}:
        return ("week", 7) if topic == "news" else ("week", None)
    return None, None


async def tavily_search(
    query: str,
    *,
    search_depth: str = "advanced",
    max_results: int = 8,
    include_answer: bool = True,
    include_domains: Optional[list[str]] = None,
    topic: str = "general",
    freshness: Optional[str] = None,
    days: Optional[int] = None,
    time_range: Optional[str] = None,
    cache_ttl_seconds: Optional[int] = None,
) -> dict[str, Any]:
    """Run a Tavily search with optional domain restriction, freshness window, and Postgres caching."""
    settings = get_settings()
    if not settings.TAVILY_API_KEY:
        raise RuntimeError("TAVILY_API_KEY is not configured.")

    eff_topic = topic if topic in {"general", "news"} else "general"
    eff_time_range = time_range
    eff_days = days
    if freshness and eff_time_range is None and eff_days is None:
        eff_time_range, eff_days = _freshness_to_tavily_params(freshness, eff_topic)
    if eff_topic != "news":
        # Tavily documents `days` for topic="news"; use `time_range` for general web search.
        if eff_days is not None and eff_time_range is None:
            eff_time_range = "day" if eff_days <= 2 else ("week" if eff_days <= 7 else "month")
        eff_days = None

    cache_key = _build_cache_key(
        query=query,
        include_domains=include_domains,
        topic=eff_topic,
        time_range=eff_time_range,
        days=eff_days,
        search_depth=search_depth,
        max_results=max_results,
        include_answer=include_answer,
    )

    if cache_ttl_seconds and cache_ttl_seconds > 0:
        try:
            cached = await get_cache(cache_key)
            if cached:
                return {**cached, "cache_hit": True}
        except Exception as exc:
            logger.debug("Tavily cache read failed: %s", exc)

    body: dict[str, Any] = {
        "api_key": settings.TAVILY_API_KEY,
        "query": query,
        "search_depth": search_depth,
        "max_results": max_results,
        "include_answer": include_answer,
        "topic": eff_topic,
    }
    if include_domains:
        body["include_domains"] = include_domains
    if eff_time_range:
        body["time_range"] = eff_time_range
    if eff_days is not None:
        body["days"] = int(eff_days)

    client = get_shared_http_client()
    r = await client.post(TAVILY_SEARCH_URL, json=body, timeout=settings.HTTP_TIMEOUT_SECONDS)
    r.raise_for_status()
    data = r.json()

    results: list[dict[str, Any]] = []
    for item in data.get("results") or []:
        url = (item.get("url") or "").strip()
        content = " ".join((item.get("content") or "").split())[:_MAX_SNIPPET_CHARS]
        results.append(
            {
                "title": (item.get("title") or "").strip(),
                "url": url,
                "content": content,
                "text": content,
                "score": float(item.get("score") or 0.0),
                "trusted": is_trusted_url(url),
                "source_type": "web",
            }
        )

    payload = {
        "query": query,
        "answer": (data.get("answer") or "").strip(),
        "results": results,
        "pass": "trusted" if include_domains else "open",
        "cache_hit": False,
    }

    if cache_ttl_seconds and cache_ttl_seconds > 0 and results:
        try:
            await set_cache(cache_key, payload, ttl_seconds=int(cache_ttl_seconds))
        except Exception as exc:
            logger.debug("Tavily cache write failed: %s", exc)

    return payload


async def web_search(
    query: str,
    *,
    max_results: int = 3,
    search_depth: str = "basic",
    include_domains: Optional[list[str]] = None,
    include_answer: bool = False,
    cache_ttl_seconds: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Backward-compatible helper returning normalized result dicts (used by crop.py & scripts)."""
    res = await tavily_search(
        query,
        search_depth=search_depth,
        max_results=max_results,
        include_answer=include_answer,
        include_domains=include_domains,
        cache_ttl_seconds=cache_ttl_seconds,
    )
    return res["results"]
