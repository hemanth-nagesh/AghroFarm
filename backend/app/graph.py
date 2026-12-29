"""LangGraph workflow: router -> weather/fertilizer/crop/doctor/web -> writer -> safety."""

from __future__ import annotations

from typing import Any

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


async def run_agents_node(state: KisanState) -> dict[str, Any]:
    """Execute requested specialist agents in deterministic order.

    Weather and fertilizer run first (plain code). Crop advisor runs AFTER weather
    so it can use the forecast. Crop doctor runs when a photo/pest intent is active.
    """
    intents = state.get("intents") or ["general"]
    has_photo = bool(state.get("photo_bytes"))
    merged: dict[str, Any] = dict(state)
    updates: dict[str, Any] = {}

    if "weather" in intents or "crop" in intents:
        # Crop advisor runs after weather, so fetch weather for crop recommendations too.
        w_out = await weather_node(merged)  # type: ignore[arg-type]
        merged.update(w_out)
        updates.update(w_out)

    if "fertilizer" in intents:
        f_out = await fertilizer_node(merged)  # type: ignore[arg-type]
        merged.update(f_out)
        updates.update(f_out)

    if "crop" in intents:
        c_out = await crop_node(merged)  # type: ignore[arg-type]
        merged.update(c_out)
        updates.update(c_out)

    if "doctor" in intents or has_photo:
        d_out = await doctor_node(merged)  # type: ignore[arg-type]
        merged.update(d_out)
        updates.update(d_out)

    if "web_research" in intents:
        web_out = await web_node(merged)  # type: ignore[arg-type]
        merged.update(web_out)
        updates.update(web_out)

    return updates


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
