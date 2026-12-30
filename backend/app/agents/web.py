"""Web research agent: query rewrite, two-pass trusted Tavily search, and verified KB cache."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.config import get_settings
from app.db.queries import search_doc_chunks
from app.services.gemini import embed_text, llm
from app.services.tavily import TRUSTED_DOMAINS, tavily_search
from app.state import KisanState

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

_DURABLE_KB_TOPICS = frozenset({"scheme", "medicine", "general"})
_MIN_USEFUL_SNIPPET_CHARS = 40
_DOC_CACHE_MIN_SIMILARITY = 0.82
_MAX_RESULTS_FOR_WRITER = 8
_MAX_PROVENANCE_URLS = 5

_DISTRICT_TO_STATE: dict[str, str] = {
    # Karnataka
    "raichur": "Karnataka",
    "dharwad": "Karnataka",
    "ballari": "Karnataka",
    "bellary": "Karnataka",
    "kalaburagi": "Karnataka",
    "gulbarga": "Karnataka",
    "yadgir": "Karnataka",
    "koppal": "Karnataka",
    "bidar": "Karnataka",
    "mysuru": "Karnataka",
    "mysore": "Karnataka",
    "mandya": "Karnataka",
    "gadag": "Karnataka",
    "haveri": "Karnataka",
    "shivamogga": "Karnataka",
    "shimoga": "Karnataka",
    "vijayapura": "Karnataka",
    "bijapur": "Karnataka",
    "bagalkot": "Karnataka",
    "belagavi": "Karnataka",
    "belgaum": "Karnataka",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "tumakuru": "Karnataka",
    "chitradurga": "Karnataka",
    "davanagere": "Karnataka",
    "hassan": "Karnataka",
    "kolar": "Karnataka",
    # Andhra Pradesh
    "guntur": "Andhra Pradesh",
    "kurnool": "Andhra Pradesh",
    "anantapur": "Andhra Pradesh",
    "krishna": "Andhra Pradesh",
    "prakasam": "Andhra Pradesh",
    "nellore": "Andhra Pradesh",
    "chittoor": "Andhra Pradesh",
    "kadapa": "Andhra Pradesh",
    "visakhapatnam": "Andhra Pradesh",
    "srikakulam": "Andhra Pradesh",
    "vizianagaram": "Andhra Pradesh",
    "east godavari": "Andhra Pradesh",
    "west godavari": "Andhra Pradesh",
    "nandyal": "Andhra Pradesh",
    "palnadu": "Andhra Pradesh",
    # Telangana
    "warangal": "Telangana",
    "karimnagar": "Telangana",
    "nizamabad": "Telangana",
    "khammam": "Telangana",
    "nalgonda": "Telangana",
    "adilabad": "Telangana",
    "mahbubnagar": "Telangana",
    "medak": "Telangana",
    "rangareddy": "Telangana",
    "hyderabad": "Telangana",
    "siddipet": "Telangana",
    "suryapet": "Telangana",
}


def infer_state_from_district(district: Optional[str]) -> Optional[str]:
    if not district:
        return None
    return _DISTRICT_TO_STATE.get(district.strip().lower())


class SearchQueries(BaseModel):
    queries: list[str] = Field(default_factory=list)


def _fallback_search_queries(
    transcript: str,
    profile: dict[str, Any],
    *,
    topic: Optional[str] = None,
    commodity: Optional[str] = None,
    location: Optional[str] = None,
    freshness: Optional[str] = None,
) -> list[str]:
    """Build concise English search queries deterministically when Gemini is unavailable."""
    loc = (location or profile.get("district") or profile.get("village") or "Karnataka").strip()
    state = infer_state_from_district(loc) or "Karnataka"
    month_year = datetime.now(IST).strftime("%B %Y")
    recent = freshness in {"today", "this_week"}

    if topic == "price":
        comm = (commodity or "pulses").replace("redgram", "tur dal red gram")
        return [
            f"{comm} price {loc} APMC market rate today",
            f"current {comm} market price {state} {month_year}",
        ]
    if topic == "scheme":
        ascii_words = " ".join(re.findall(r"[A-Za-z0-9-]+", transcript or "")).strip()
        subject = ascii_words or "agriculture drip subsidy scheme"
        return [
            f"{subject} {state} government scheme eligibility",
            f"{subject} India farmer portal {month_year}",
        ]
    if topic == "alert":
        ascii_words = " ".join(re.findall(r"[A-Za-z0-9-]+", transcript or "")).strip()
        subject = ascii_words or "crop pest outbreak advisory"
        return [
            f"{subject} {loc} {state} KVK ICAR advisory {month_year}",
            f"{subject} agriculture department alert {month_year}",
        ]
    if topic == "medicine":
        ascii_words = " ".join(re.findall(r"[A-Za-z0-9-]+", transcript or "")).strip()
        subject = ascii_words or "crop leaf disease management"
        return [
            f"{subject} KVK ICAR recommended fungicide pesticide approved label claim",
            f"{subject} {state} agricultural university advisory CIBRC",
        ]

    ascii_words = " ".join(re.findall(r"[A-Za-z0-9-]+", transcript or "")).strip()
    q_core = ascii_words or "agriculture farming advisory"
    suffix = f" {month_year}" if recent else ""
    return [
        f"{q_core} {loc} {state}{suffix}".strip(),
        f"{q_core} ICAR KVK India{suffix}".strip(),
    ]


async def build_search_queries(
    transcript: str,
    profile: dict[str, Any],
    *,
    topic: Optional[str] = None,
    commodity: Optional[str] = None,
    location: Optional[str] = None,
    freshness: Optional[str] = None,
    history: Optional[list[dict[str, Any]]] = None,
) -> list[str]:
    """Rewrite a Telugu/Kannada/English farmer question into 2 concise English search queries."""
    settings = get_settings()
    eff_model = (getattr(settings, "GEMINI_ROUTER_MODEL", "") or settings.GEMINI_MODEL or "").strip()
    if not settings.GEMINI_API_KEY or not eff_model:
        return _fallback_search_queries(
            transcript, profile, topic=topic, commodity=commodity, location=location, freshness=freshness
        )

    loc = (location or profile.get("district") or profile.get("village") or "").strip()
    state = infer_state_from_district(loc) or ""
    crop = (commodity or profile.get("crop") or "").strip()
    month_year = datetime.now(IST).strftime("%B %Y")
    today_iso = datetime.now(IST).date().isoformat()
    needs_fresh = freshness in {"today", "this_week"} or topic in {"price", "alert", "scheme"}

    history_block = ""
    recent_turns = list(history or [])[-2:]
    if recent_turns:
        lines: list[str] = []
        for turn in recent_turns:
            h = str(turn.get("human") or "").strip()[:180]
            a = str(turn.get("ai") or "").strip()[:200]
            if h or a:
                lines.append(f"Human: {h}\nAI: {a}")
        if lines:
            history_block = (
                "Recent conversation (resolve references like 'this', 'that', 'దీనికి', 'ಇದಕ್ಕೆ' from here):\n"
                + "\n---\n".join(lines)
                + "\n"
            )

    prompt = (
        "Rewrite this farmer question (which may be in Telugu, Kannada, or English) into "
        "exactly 2 concise English web-search queries.\n"
        f"Current date: {today_iso} ({month_year}).\n"
        f"Topic: {topic or 'general'}\n"
        f"Commodity/Crop hint: {crop or 'unknown'}\n"
        f"District/Village from profile or query: {loc or 'not specified'}\n"
        f"State hint: {state or 'Karnataka (unless district clearly belongs to AP/Telangana/another state)'}\n"
        f"Freshness needed: {freshness or 'general'}\n"
        f"{history_block}"
        "RULES:\n"
        "- Output clean English keywords only (no Telugu/Kannada script, no quotes).\n"
        "- Add the district/state when relevant.\n"
        f"- If freshness is needed ({needs_fresh}), include a freshness qualifier like 'today' or '{month_year}'.\n"
        "- For medicine/disease queries, ask for KVK/ICAR/CIBRC approved management or registered products "
        "(do NOT ask for dosage numbers).\n"
        "- For price queries, include APMC / mandi / market rate.\n"
        f"Farmer question: {transcript}"
    )

    try:
        raw = await llm(prompt, schema=SearchQueries, model=eff_model)
        parsed = SearchQueries.model_validate(json.loads(raw))
        clean = [q.strip() for q in parsed.queries if q and q.strip()][:2]
        if clean:
            return clean
    except Exception as exc:
        logger.warning("Query rewrite failed, using fallback queries: %s", exc)

    return _fallback_search_queries(
        transcript, profile, topic=topic, commodity=commodity, location=location, freshness=freshness
    )


def _dedupe_and_rank(items: list[dict[str, Any]], *, limit: int = _MAX_RESULTS_FOR_WRITER) -> list[dict[str, Any]]:
    seen_urls: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for item in items:
        url = (item.get("url") or "").strip()
        text = (item.get("text") or item.get("content") or "").strip()
        if not text:
            continue
        norm_url = url.rstrip("/").lower()
        if norm_url and norm_url in seen_urls:
            continue
        if norm_url:
            seen_urls.add(norm_url)
        cleaned.append(
            {
                "title": (item.get("title") or "").strip(),
                "url": url,
                "text": text,
                "trusted": bool(item.get("trusted", False)),
                "score": float(item.get("score") or 0.0),
                "source_type": item.get("source_type") or "web",
            }
        )
    # Prefer trusted domains first, then higher relevance score.
    cleaned.sort(key=lambda r: (1 if r["trusted"] else 0, r["score"]), reverse=True)
    return cleaned[:limit]


def _build_sources_list(results: list[dict[str, Any]], *, limit: int = _MAX_PROVENANCE_URLS) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in results:
        url = (r.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(
            {
                "url": url,
                "title": (r.get("title") or "").strip(),
                "trusted": bool(r.get("trusted", False)),
                "source_type": r.get("source_type") or "web",
            }
        )
        if len(out) >= limit:
            break
    return out


def _append_source_traces(traces: list[dict[str, Any]], sources: list[dict[str, Any]]) -> None:
    for s in sources:
        src_type = s.get("source_type") or "web"
        if src_type == "web":
            tag = "trusted" if s.get("trusted") else "open"
        else:
            tag = src_type
        traces.append(
            {
                "step": "web_source",
                "model": f"{tag}|{s['url']}",
                "latency_ms": 0,
                "error": None,
            }
        )


def _is_useful_pass(results: list[dict[str, Any]], answers: list[str]) -> bool:
    meaningful = [r for r in results if len((r.get("text") or r.get("content") or "").strip()) >= _MIN_USEFUL_SNIPPET_CHARS]
    if meaningful:
        return True
    return bool(answers and any(len(a.strip()) >= 30 for a in answers) and results)


async def web_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    settings = get_settings()
    transcript = state.get("transcript") or ""
    profile = state.get("profile") or {}
    topic = (state.get("web_topic") or "general").strip().lower()
    commodity = state.get("extracted_commodity") or (state.get("extracted_crop") if topic == "price" else None)
    location = (
        (state.get("extracted_district") or "").strip()
        or (state.get("extracted_location_query") or "").strip()
        or (profile.get("district") or "").strip()
        or (profile.get("village") or "").strip()
        or None
    )
    freshness = (
        state.get("freshness")
        or ("today" if topic == "price" else ("this_week" if topic == "alert" else "general"))
    )

    model_used = "tavily_trusted"
    error_msg: Optional[str] = None
    result: dict[str, Any]
    sources: list[dict[str, Any]] = []

    try:
        # 1. Durable knowledge queries: check verified pgvector cache before hitting Tavily.
        if topic in _DURABLE_KB_TOPICS and settings.GEMINI_API_KEY and settings.GEMINI_EMBED_MODEL:
            try:
                q_vec = await embed_text(transcript)
                hits = await search_doc_chunks(
                    q_vec,
                    limit=3,
                    min_similarity=_DOC_CACHE_MIN_SIMILARITY,
                    verified_only=True,
                    query_text=transcript,
                )
                # Accept both verified web URLs and local verified file:// advisory docs
                doc_hits = [h for h in hits if str(h.get("source_url") or "").strip()]
                if doc_hits:
                    kb_results = [
                        {
                            "title": h.get("title") or "Verified Advisory",
                            "url": h.get("source_url") or "",
                            "text": h.get("content") or "",
                            "trusted": True,
                            "score": float(h.get("similarity") or 0.0),
                            "source_type": "doc_cache",
                        }
                        for h in doc_hits
                    ]
                    sources = _build_sources_list(kb_results)
                    model_used = "doc_cache"
                    result = {
                        "ok": True,
                        "topic": topic,
                        "source_type": "doc_cache",
                        "queries": [],
                        "summary_answer": "",
                        "results": kb_results,
                        "has_trusted_sources": True,
                        "used_open_web": False,
                        "cache_hit": True,
                        "cacheable_to_kb": False,
                        "sources": sources,
                    }
                    latency = int((time.perf_counter() - t0) * 1000)
                    traces.append({"step": "web", "model": model_used, "latency_ms": latency, "error": None})
                    _append_source_traces(traces, sources)
                    agents_run.append("web")
                    return {
                        "web_result": result,
                        "sources": sources,
                        "agents_run": agents_run,
                        "traces": traces,
                        "errors": errors,
                    }
            except Exception as kb_exc:
                errors.append(f"web_doc_cache: {kb_exc}")

        # 2. Query rewrite + two-pass Tavily search (covers prices, schemes, alerts, medicine, general)
        if not settings.TAVILY_API_KEY:
            result = {
                "ok": False,
                "reason": "missing_tavily_key",
                "topic": topic,
                "message_en": "Web search is not configured (TAVILY_API_KEY missing).",
                "cacheable_to_kb": False,
                "sources": [],
            }
            model_used = "unconfigured"
        else:
            queries = await build_search_queries(
                transcript,
                profile,
                topic=topic,
                commodity=commodity,
                location=location,
                freshness=freshness,
                history=state.get("history"),
            )
            ttl = (
                int(getattr(settings, "WEB_CACHE_PRICE_TTL_SECONDS", 3600) or 3600)
                if topic in {"price", "alert"}
                else int(getattr(settings, "WEB_CACHE_GENERAL_TTL_SECONDS", 86400) or 86400)
            )
            tavily_topic = "news" if topic == "alert" else "general"
            search_days = 7 if (tavily_topic == "news" and freshness in {"today", "this_week"}) else None

            # Pass 1 — trusted official domains only (incl. agmarknet.gov.in, enam.gov.in, KVK/ICAR, UAS, govt portals)
            pass1_res = await asyncio.gather(
                *[
                    tavily_search(
                        q,
                        search_depth="advanced",
                        max_results=8,
                        include_answer=True,
                        include_domains=list(TRUSTED_DOMAINS),
                        topic=tavily_topic,
                        freshness=freshness,
                        days=search_days,
                        cache_ttl_seconds=ttl,
                    )
                    for q in queries
                ],
                return_exceptions=True,
            )

            pass1_items: list[dict[str, Any]] = []
            pass1_answers: list[str] = []
            cache_hit_any = False
            for r in pass1_res:
                if isinstance(r, Exception):
                    errors.append(f"web_tavily_trusted: {r}")
                    continue
                cache_hit_any = cache_hit_any or bool(r.get("cache_hit"))
                if r.get("answer"):
                    pass1_answers.append(str(r["answer"]))
                pass1_items.extend(r.get("results") or [])

            used_open_web = False
            all_items = list(pass1_items)
            all_answers = list(pass1_answers)

            # Pass 2 — open web ONLY if Pass 1 returned nothing useful
            if not _is_useful_pass(pass1_items, pass1_answers):
                used_open_web = True
                pass2_res = await asyncio.gather(
                    *[
                        tavily_search(
                            q,
                            search_depth="advanced",
                            max_results=8,
                            include_answer=True,
                            include_domains=None,
                            topic=tavily_topic,
                            freshness=freshness,
                            days=search_days,
                            cache_ttl_seconds=ttl,
                        )
                        for q in queries
                    ],
                    return_exceptions=True,
                )
                for r in pass2_res:
                    if isinstance(r, Exception):
                        errors.append(f"web_tavily_open: {r}")
                        continue
                    cache_hit_any = cache_hit_any or bool(r.get("cache_hit"))
                    if r.get("answer"):
                        all_answers.append(str(r["answer"]))
                    all_items.extend(r.get("results") or [])

            ranked = _dedupe_and_rank(all_items, limit=_MAX_RESULTS_FOR_WRITER)
            sources = _build_sources_list(ranked, limit=_MAX_PROVENANCE_URLS)
            has_trusted = any(r.get("trusted") for r in ranked)

            if ranked:
                model_used = "tavily_open" if used_open_web else "tavily_trusted"
                result = {
                    "ok": True,
                    "topic": topic,
                    "source_type": "web",
                    "commodity": commodity,
                    "district": location,
                    "queries": queries,
                    "summary_answer": " ".join(all_answers[:2]).strip(),
                    "results": ranked,
                    "has_trusted_sources": has_trusted,
                    "used_open_web": used_open_web,
                    "cache_hit": cache_hit_any,
                    "cacheable_to_kb": (topic in _DURABLE_KB_TOPICS and has_trusted),
                    "sources": sources,
                }
            else:
                model_used = "tavily_empty"
                result = {
                    "ok": False,
                    "reason": "no_results",
                    "topic": topic,
                    "queries": queries,
                    "message_en": "No reliable web results found for this question.",
                    "has_trusted_sources": False,
                    "used_open_web": used_open_web,
                    "cacheable_to_kb": False,
                    "sources": [],
                }
    except Exception as exc:
        error_msg = str(exc)
        errors.append(f"web: {error_msg}")
        model_used = "web_error"
        result = {
            "ok": False,
            "reason": "service_error",
            "topic": topic,
            "message_en": error_msg,
            "cacheable_to_kb": False,
            "sources": [],
        }

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "web", "model": model_used, "latency_ms": latency, "error": error_msg})
    _append_source_traces(traces, sources)
    agents_run.append("web")

    return {
        "web_result": result,
        "sources": sources,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
