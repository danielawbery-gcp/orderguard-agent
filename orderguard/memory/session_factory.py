"""Factories for ADK persistent sessions, memory bank, compaction, and context caching."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps.app import EventsCompactionConfig, ResumabilityConfig
from google.adk.memory import BaseMemoryService, InMemoryMemoryService, VertexAiMemoryBankService
from google.adk.sessions import BaseSessionService, DatabaseSessionService, VertexAiSessionService

from orderguard.config.settings import AgentSettings


def build_compaction_config(settings: AgentSettings) -> EventsCompactionConfig:
    """Configure ADK sliding-window + token-threshold history compaction.

    Compacts older conversation events into concise summaries once either
    `compaction_interval` invocations or `token_threshold` is reached, while
    retaining `overlap_size` recent turns verbatim.
    """
    return EventsCompactionConfig(
        compaction_interval=settings.compaction_interval,
        overlap_size=settings.compaction_overlap_size,
        token_threshold=settings.max_history_tokens,
        event_retention_size=settings.compaction_overlap_size + 2,
    )


def build_context_cache_config() -> ContextCacheConfig:
    """Enable Vertex/Gemini context caching for the shared constitutional system instructions."""
    return ContextCacheConfig(
        min_tokens=1024,
        ttl_seconds=600,
        cache_intervals=5,
    )


def build_resumability_config() -> ResumabilityConfig:
    """Enable ADK resumability so HITL `ToolConfirmation` pauses can resume cleanly."""
    return ResumabilityConfig(is_resumable=True)


def build_session_service(settings: AgentSettings) -> BaseSessionService:
    """Instantiate a persistent session backend (SQLite/PostgreSQL or Vertex AI)."""
    if settings.session_backend == "vertex" and settings.gcp_project_id:
        kwargs: dict[str, Any] = {
            "project": settings.gcp_project_id,
            "location": settings.gcp_location,
        }
        if settings.vertex_agent_engine_id:
            kwargs["agent_engine_id"] = settings.vertex_agent_engine_id
        return VertexAiSessionService(**kwargs)

    db_url = settings.session_db_url
    if db_url.startswith("sqlite") and ":///" in db_url:
        raw_path = db_url.split(":///", 1)[1]
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
    return DatabaseSessionService(db_url=db_url)


def build_memory_service(settings: AgentSettings) -> BaseMemoryService:
    """Instantiate Vertex AI Memory Bank when configured, else ADK local memory service."""
    if settings.gcp_project_id and settings.vertex_agent_engine_id:
        return VertexAiMemoryBankService(
            project=settings.gcp_project_id,
            location=settings.gcp_location,
            agent_engine_id=settings.vertex_agent_engine_id,
        )
    return InMemoryMemoryService()
