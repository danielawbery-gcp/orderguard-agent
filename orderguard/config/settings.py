"""Typed runtime configuration for OrderGuard Agent.

All model routing choices, session backends, compaction intervals, HITL
thresholds, and cloud integration toggles are centralized here so that no
magic constants or credentials are scattered across agent code.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Application settings loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="orderguard", description="Logical ADK application name.")
    environment: Literal["local", "staging", "production"] = Field(
        default="local",
        description="Deployment tier controlling external cloud integrations.",
    )

    # Strategic model routing: Flash for fast intake/lookup/critic, Pro for planning.
    fast_model: str = Field(
        default="gemini-2.5-flash",
        description="Low-latency model for routing, lookups, tool execution, and self-eval.",
    )
    reasoning_model: str = Field(
        default="gemini-2.5-pro",
        description="High-reasoning model reserved for multi-step resolution planning.",
    )

    # Google Cloud & Vertex AI configuration
    google_genai_use_vertexai: bool = Field(
        default=False,
        description="Use Vertex AI endpoints instead of Gemini Developer API.",
    )
    gcp_project_id: str = Field(
        default="",
        description="GCP project ID for Secret Manager, Cloud DLP, Cloud Trace, and Vertex AI.",
    )
    gcp_location: str = Field(
        default="us-central1",
        description="Default Google Cloud region for Vertex AI and Cloud Run.",
    )
    gemini_api_key_secret_name: str = Field(
        default="orderguard-gemini-api-key",
        description="Secret Manager secret ID storing the Gemini API key when not using Vertex AI.",
    )

    # Persistent Session, Memory, and Compaction
    session_backend: Literal["sqlite", "vertex"] = Field(
        default="sqlite",
        description="Persistent session storage backend.",
    )
    session_db_url: str = Field(
        default="sqlite+aiosqlite:///./.orderguard_data/sessions.db",
        description="SQLAlchemy async URL for DatabaseSessionService.",
    )
    knowledge_db_path: Path = Field(
        default=Path(".orderguard_data/knowledge.db"),
        description="Filesystem path for the persistent SQLite FTS5/vector knowledge store.",
    )
    vertex_agent_engine_id: str = Field(
        default="",
        description="Optional Vertex AI Agent Engine resource ID for managed sessions/memory.",
    )
    compaction_interval: int = Field(
        default=4,
        ge=1,
        le=50,
        description="Number of agent invocations between ADK sliding-window compactions.",
    )
    compaction_overlap_size: int = Field(
        default=1,
        ge=0,
        le=10,
        description="Number of recent invocations preserved verbatim across compaction windows.",
    )
    max_history_tokens: int = Field(
        default=6000,
        ge=500,
        description="Soft token budget threshold for context-bloat guardrails.",
    )

    # Human-in-the-Loop (HITL) and Policy Guardrails
    hitl_refund_threshold_usd: float = Field(
        default=50.0,
        ge=0.0,
        description="Refunds above this USD threshold require explicit human confirmation.",
    )
    model_armor_template_id: str = Field(
        default="",
        description="Optional Google Cloud Model Armor template resource name.",
    )

    # Observability, Distributed Tracing, and PII Redaction
    log_level: str = Field(default="INFO", description="Structured JSON log level.")
    enable_cloud_dlp: bool = Field(
        default=False,
        description="Enable Google Cloud DLP API de-identification in addition to local scrubbing.",
    )
    enable_cloud_trace: bool = Field(
        default=False,
        description="Export OpenTelemetry spans to Google Cloud Trace.",
    )
    otel_service_name: str = Field(
        default="orderguard-agent",
        description="OpenTelemetry service.name resource attribute.",
    )
    otel_exporter_otlp_endpoint: str = Field(
        default="",
        description="Optional OTLP collector endpoint for distributed trace export.",
    )


@lru_cache(maxsize=1)
def get_settings() -> AgentSettings:
    """Return a cached singleton of `AgentSettings`."""
    return AgentSettings()
