"""LangGraph workflow: router -> weather/fertilizer/crop/doctor/web -> writer -> safety."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from langgraph.graph import END, START, StateGraph

from app.agents.crop import crop_node
from app.agents.doctor import doctor_node
from app.agents.fertilizer import fertilizer_node
from app.agents.router import router_node
from app.agents.safety import safety_node
from app.agents.weather import weather_node
from app.agents.web import web_node
from app.agents.writer import writer_node
from app.state import KisanState

# Keys every node returns as a *full copy* of the running list (base + its own entries).
_LIST_KEYS = ("agents_run", "traces", "errors")

NodeFn = Callable[[Any], Awaitable[dict[str, Any]]]


def _merge_outputs(base: dict[str, Any], outputs: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge outputs of nodes that ran concurrently from the same `base` state.

    Each node returns `agents_run`/`traces`/`errors` as base + its own appended items, so a naive
    dict.update() would drop every other node's entries. Instead we append only each node's *new*
    items (in the given, deterministic order) and overlay all other keys.
    """
    merged: dict[str, Any] = {}
    lists: dict[str, list[Any]] = {k: list(base.get(k) or []) for k in _LIST_KEYS}
    sources_merged: list[dict[str, Any]] = list(base.get("sources") or [])
    seen_urls: set[str] = {str(s.get("url") or "").strip() for s in sources_merged if isinstance(s, dict)}
    for out in outputs:
        for key, val in out.items():
            if key in _LIST_KEYS:
                lists[key].extend(list(val or [])[len(base.get(key) or []) :])
            elif key == "sources":
                for src in list(val or []):
                    if not isinstance(src, dict):
                        continue
                    url = str(src.get("url") or "").strip()
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        sources_merged.append(src)
            else:
                merged[key] = val
    merged.update(lists)
    if sources_merged:
        merged["sources"] = sources_merged
    return merged


async def _weather_then_dependents(
    state: dict[str, Any],
    intents: list[str],
    *,
    run_doctor_after_weather: bool = False,
) -> list[dict[str, Any]]:
    """Weather first (crop advisor and weather-aware doctor use the forecast), then dependents."""
    chain: dict[str, Any] = {}
    working = dict(state)
    if "weather" in intents or "crop" in intents:
        w_out = await weather_node(working)  # type: ignore[arg-type]
        chain.update(w_out)
        working.update(w_out)
    if "crop" in intents:
        c_out = await crop_node(working)  # type: ignore[arg-type]
        chain.update(c_out)
        working.update(c_out)
    if run_doctor_after_weather:
        d_out = await doctor_node(working)  # type: ignore[arg-type]
        chain.update(d_out)
    return [chain]


async def run_agents_node(state: KisanState) -> dict[str, Any]:
    """Run the requested specialist agents concurrently.

    Dependencies: crop advisor (and doctor when weather is also requested) need the weather forecast,
    so they chain after weather_node; fertilizer, standalone doctor, and web research run in parallel.
    Outputs are merged in a fixed order so traces/agents_run/sources stay deterministic.
    """
    intents = state.get("intents") or ["general"]
    has_photo = bool(state.get("photo_bytes"))
    wants_doctor = "doctor" in intents or has_photo
    doctor_after_weather = wants_doctor and "weather" in intents
    base: dict[str, Any] = dict(state)

    tasks: list[Awaitable[list[dict[str, Any]]]] = []

    if "weather" in intents or "crop" in intents:
        tasks.append(
            _weather_then_dependents(
                base,
                list(intents),
                run_doctor_after_weather=doctor_after_weather,
            )
        )

    async def _single(fn: NodeFn) -> list[dict[str, Any]]:
        return [await fn(base)]

    if "fertilizer" in intents:
        tasks.append(_single(fertilizer_node))  # type: ignore[arg-type]
    if wants_doctor and not doctor_after_weather:
        tasks.append(_single(doctor_node))  # type: ignore[arg-type]
    if "web_research" in intents:
        tasks.append(_single(web_node))  # type: ignore[arg-type]

    if not tasks:
        return {}

    results = await asyncio.gather(*tasks)
    flat = [out for group in results for out in group]
    return _merge_outputs(base, flat)


def build_graph():
    builder = StateGraph(KisanState)
    builder.add_node("router", router_node)
    builder.add_node("agents", run_agents_node)
    builder.add_node("writer", writer_node)
    builder.add_node("safety", safety_node)

    builder.add_edge(START, "router")
    builder.add_edge("router", "agents")
    builder.add_edge("agents", "writer")
    builder.add_edge("writer", "safety")
    builder.add_edge("safety", END)
    return builder.compile()


kisan_graph = build_graph()
