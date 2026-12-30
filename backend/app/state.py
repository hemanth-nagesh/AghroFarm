"""Shared state definition for the LangGraph agricultural assistant workflow."""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class TraceEntry(TypedDict, total=False):
    step: str
    model: str
    latency_ms: int
    error: Optional[str]


class KisanState(TypedDict, total=False):
    request_id: str
    session_id: Optional[str]
    transcript: str
    lang: str  # reply/speech language: "te" (default) or "kn"
    photo_bytes: Optional[bytes]
    photo_mime: Optional[str]
    profile: dict[str, Any]
    history: list[dict[str, str]]  # up to 3 recent {"human": ..., "ai": ...} pairs

    # Router output
    intents: list[str]  # subset of ["weather", "fertilizer", "crop", "doctor", "web_research", "general"]
    router_source: str  # "rules" | "rules_fastpath" | "rules_fallback" | "gemini"
    extracted_crop: Optional[str]
    extracted_stage: Optional[str]
    extracted_acres: Optional[float]
    extracted_village: Optional[str]
    extracted_district: Optional[str]
    extracted_location_query: Optional[str]
    extracted_soil: Optional[str]
    extracted_water: Optional[str]
    extracted_season: Optional[str]
    web_topic: Optional[str]  # "price" | "scheme" | "alert" | "medicine" | "general"
    extracted_commodity: Optional[str]
    freshness: Optional[str]  # "today" | "this_week" | "general"
    timeframe: Optional[str]  # "today" | "tomorrow" | "day_after_tomorrow" | "multi_day" | "week" | "specific_day"
    num_days: Optional[int]
    target_date: Optional[str]

    # Follow-up short-circuit
    followup_question_te: Optional[str]

    # Agent results
    weather_result: Optional[dict[str, Any]]
    fertilizer_result: Optional[dict[str, Any]]
    crop_result: Optional[dict[str, Any]]
    doctor_result: Optional[dict[str, Any]]
    web_result: Optional[dict[str, Any]]
    sources: list[dict[str, Any]]

    # Final writing & safety
    display_te: str
    speech_te: str
    safety_passed: bool
    safety_notes: list[str]

    # Execution metadata
    agents_run: list[str]
    traces: list[TraceEntry]
    errors: list[str]
