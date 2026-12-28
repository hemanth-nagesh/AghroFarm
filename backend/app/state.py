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
    photo_bytes: Optional[bytes]
    photo_mime: Optional[str]
    profile: dict[str, Any]

    # Router output
    intents: list[str]  # subset of ["weather", "fertilizer", "crop", "doctor", "general"]
    router_source: str  # "rules" | "gemini"
    extracted_crop: Optional[str]
    extracted_stage: Optional[str]
    extracted_acres: Optional[float]
    extracted_village: Optional[str]
    extracted_district: Optional[str]
    extracted_soil: Optional[str]
    extracted_water: Optional[str]
    extracted_season: Optional[str]
    timeframe: Optional[str]  # "today" | "tomorrow" | "5day"

    # Follow-up short-circuit
    followup_question_te: Optional[str]

    # Agent results
    weather_result: Optional[dict[str, Any]]
    fertilizer_result: Optional[dict[str, Any]]
    crop_result: Optional[dict[str, Any]]
    doctor_result: Optional[dict[str, Any]]

    # Final writing & safety
    display_te: str
    speech_te: str
    safety_passed: bool
    safety_notes: list[str]

    # Execution metadata
    agents_run: list[str]
    traces: list[TraceEntry]
    errors: list[str]
