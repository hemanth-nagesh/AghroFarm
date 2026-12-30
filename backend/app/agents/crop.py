"""Crop advisor agent: ranks crops from crop_rules + doc_chunks (pgvector) + weather.

Falls back to Tavily web search only when doc_chunks returns no matches.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.config import get_settings
from app.db.queries import find_crop_rules, search_doc_chunks
from app.services.gemini import embed_text, llm
from app.services.tavily import web_search
from app.state import KisanState

IST = ZoneInfo("Asia/Kolkata")


def infer_indian_season(now: Optional[datetime] = None) -> str:
    """Infer the active Indian agricultural season from the IST calendar month."""
    ref = now.astimezone(IST) if (now and now.tzinfo) else (now or datetime.now(IST))
    month = ref.month
    if 6 <= month <= 10:
        return "kharif"
    if month in (11, 12, 1, 2):
        return "rabi"
    return "summer"


class CropChoice(BaseModel):
    crop: str
    reason: str
    water_need: str = ""
    source_url: str = ""


class CropAdvice(BaseModel):
    recommendations: list[CropChoice] = Field(default_factory=list)
    used_web_fallback: bool = False


async def crop_node(state: KisanState) -> dict[str, Any]:
    t0 = time.perf_counter()
    traces = list(state.get("traces") or [])
    agents_run = list(state.get("agents_run") or [])
    errors = list(state.get("errors") or [])

    profile = state.get("profile") or {}
    district = state.get("extracted_district") or profile.get("district")
    season = state.get("extracted_season") or infer_indian_season()
    soil = state.get("extracted_soil") or profile.get("soil")
    water = state.get("extracted_water") or profile.get("water")
    transcript = state.get("transcript") or ""
    weather_result = state.get("weather_result")

    error_msg: Optional[str] = None
    settings = get_settings()
    model_used = settings.GEMINI_MODEL or "crop_rules"

    rules: list[dict[str, Any]] = []
    docs: list[dict[str, Any]] = []
    web_hits: list[dict[str, Any]] = []

    try:
        rules = await find_crop_rules(district=district, season=season, soil=soil)
        if not rules:
            rules = await find_crop_rules(season=season)

        # Vector search in advisory PDFs
        query_text = f"{transcript} district:{district or ''} season:{season} soil:{soil or ''} water:{water or ''}"
        if settings.GEMINI_API_KEY and settings.GEMINI_EMBED_MODEL:
            try:
                q_vec = await embed_text(query_text)
                docs = await search_doc_chunks(q_vec, limit=4, verified_only=True, query_text=query_text)
            except Exception as emb_exc:
                errors.append(f"crop_embed: {emb_exc}")

        # Use Tavily ONLY when doc_chunks returned nothing
        if not docs and settings.TAVILY_API_KEY:
            try:
                search_q = f"suitable crops {district or 'Karnataka'} {season} {soil or ''} soil university advisory"
                web_hits = await web_search(search_q, max_results=3)
            except Exception as tav_exc:
                errors.append(f"crop_tavily: {tav_exc}")

        # Rank up to 3 crops with Gemini if configured and we have any grounding context
        if settings.GEMINI_API_KEY and settings.GEMINI_MODEL and (rules or docs or web_hits):
            prompt = (
                "You are an agricultural crop advisor for Telugu-speaking farmers in Karnataka.\n"
                "Recommend up to 3 best-suited crops ONLY from the provided rules, advisory docs, or web snippets.\n"
                "Give a brief practical reason and exact source_url for each.\n\n"
                f"Farmer question: {transcript}\n"
                f"Context: district={district}, season={season}, soil={soil}, water={water}\n"
                f"Weather summary: {json.dumps(weather_result, ensure_ascii=False) if weather_result else 'none'}\n"
                f"crop_rules: {json.dumps(rules[:10], ensure_ascii=False)}\n"
                f"doc_chunks: {json.dumps(docs[:4], ensure_ascii=False)}\n"
                f"web_fallback: {json.dumps(web_hits[:3], ensure_ascii=False)}\n"
            )
            raw = await llm(prompt, schema=CropAdvice)
            parsed = CropAdvice.model_validate(json.loads(raw))
            result = {
                "ok": True,
                "recommendations": [r.model_dump() for r in parsed.recommendations[:3]],
                "used_docs": len(docs) > 0,
                "used_web_fallback": len(docs) == 0 and len(web_hits) > 0,
                "sources": list(
                    {
                        r.source_url
                        for r in parsed.recommendations
                        if r.source_url
                    }
                ),
            }
        elif rules:
            top = rules[:3]
            result = {
                "ok": True,
                "recommendations": [
                    {
                        "crop": r["crop"],
                        "reason": r.get("notes") or f"Matches {r.get('season')} / {r.get('soil')} soil.",
                        "water_need": r.get("water_need") or "",
                        "source_url": r.get("source_url") or "",
                    }
                    for r in top
                ],
                "used_docs": False,
                "used_web_fallback": False,
                "sources": [r.get("source_url", "") for r in top if r.get("source_url")],
            }
        else:
            result = {
                "ok": False,
                "reason": "no_data",
                "message_en": "No crop rules or advisory documents available yet.",
            }
    except Exception as exc:
        error_msg = str(exc)
        errors.append(f"crop: {error_msg}")
        result = {"ok": False, "reason": "service_error", "message_en": error_msg}

    latency = int((time.perf_counter() - t0) * 1000)
    traces.append({"step": "crop", "model": model_used, "latency_ms": latency, "error": error_msg})
    agents_run.append("crop")

    return {
        "crop_result": result,
        "agents_run": agents_run,
        "traces": traces,
        "errors": errors,
    }
