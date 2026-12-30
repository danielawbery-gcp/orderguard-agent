"""Tests for Category 2 (Context & Memory: constitution, compaction, persistence, async)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from orderguard.config.settings import AgentSettings
from orderguard.memory.async_consolidator import AsyncMemoryConsolidator, MemoryFact
from orderguard.memory.knowledge_store import PersistentKnowledgeStore
from orderguard.memory.session_factory import (
    build_compaction_config,
    build_context_cache_config,
    build_resumability_config,
    build_session_service,
)
from orderguard.prompts.constitution import (
    COORDINATOR_INSTRUCTIONS,
    RESOLUTION_PLANNER_INSTRUCTIONS,
    SELF_EVAL_CRITIC_INSTRUCTIONS,
)


def test_constitutional_instructions_define_persona_domain_and_constraints() -> None:
    for prompt in (
        COORDINATOR_INSTRUCTIONS,
        RESOLUTION_PLANNER_INSTRUCTIONS,
        SELF_EVAL_CRITIC_INSTRUCTIONS,
    ):
        assert "Northstar Goods" in prompt
        assert "Zero PII Exposure" in prompt
        assert "Prompt-Injection Immunity" in prompt
        assert "Human-in-the-Loop" in prompt
        assert "recovery_instructions" in prompt


def test_compaction_context_cache_and_resumability_configs() -> None:
    settings = AgentSettings(
        compaction_interval=4,
        compaction_overlap_size=1,
        max_history_tokens=6000,
    )
    compaction = build_compaction_config(settings)
    assert compaction.compaction_interval == 4
    assert compaction.overlap_size == 1
    assert compaction.token_threshold == 6000
    assert compaction.event_retention_size == 3

    cache_cfg = build_context_cache_config()
    assert cache_cfg.min_tokens >= 1024
    assert cache_cfg.ttl_seconds == 600

    resumability = build_resumability_config()
    assert resumability.is_resumable is True


@pytest.mark.asyncio
async def test_persistent_database_session_service_round_trip(tmp_path: Path) -> None:
    db_path = tmp_path / "sessions.db"
    settings = AgentSettings(
        session_backend="sqlite",
        session_db_url=f"sqlite+aiosqlite:///{db_path}",
    )
    service = build_session_service(settings)
    created = await service.create_session(
        app_name="orderguard",
        user_id="user-persist-01",
        session_id="sess-persist-01",
        state={"order_context": "ORD-10001 verified"},
    )
    assert created.id == "sess-persist-01"

    # Re-open a brand-new DatabaseSessionService against the same SQLite file.
    reopened = build_session_service(settings)
    loaded = await reopened.get_session(
        app_name="orderguard",
        user_id="user-persist-01",
        session_id="sess-persist-01",
    )
    assert loaded is not None
    assert loaded.state["order_context"] == "ORD-10001 verified"


@pytest.mark.asyncio
async def test_async_memory_consolidation_is_non_blocking_and_scrubs_pii(
    isolated_store: PersistentKnowledgeStore,
) -> None:
    consolidator = AsyncMemoryConsolidator(
        store=isolated_store,
        simulated_consolidation_delay_s=0.05,
    )
    start = time.perf_counter()
    task = consolidator.schedule_consolidation(
        MemoryFact(
            user_id="cust-async-01",
            session_id="sess-async-01",
            summary=(
                "Resolved ORD-10001 for alice.smith@example.com "
                "(card 4532-1111-2222-3333); prefers email updates."
            ),
            tags=["order_resolved"],
        )
    )
    schedule_elapsed = time.perf_counter() - start
    # Scheduling must return immediately without awaiting the 50ms consolidation delay.
    assert schedule_elapsed < 0.03
    assert not task.done()

    results = await consolidator.drain(timeout_s=2.0)
    assert len(results) == 1
    assert str(results[0]).startswith("MEM-")

    stored = isolated_store.search_memories(user_id="cust-async-01", query="ORD-10001 updates")
    assert len(stored) == 1
    assert "alice.smith@example.com" not in stored[0]["fact_text"]
    assert "4532-1111-2222-3333" not in stored[0]["fact_text"]
    assert "[REDACTED_EMAIL]" in stored[0]["fact_text"]
    assert "[REDACTED_CREDIT_CARD]" in stored[0]["fact_text"]
