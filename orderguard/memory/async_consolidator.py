"""Asynchronous background memory consolidation to prevent UI/response blocking.

Expensive fact extraction, PII redaction, and persistent memory writes are
scheduled onto the asyncio event loop via `asyncio.create_task` inside
`after_agent_callback` so customer-facing turns return immediately.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from orderguard.memory.knowledge_store import PersistentKnowledgeStore
from orderguard.observability.logging import get_logger
from orderguard.observability.pii_redactor import PIIRedactor, get_pii_redactor
from orderguard.observability.tracing import traced_span

logger = get_logger("memory.async_consolidator")


@dataclass(frozen=True)
class MemoryFact:
    """Normalized durable fact queued for background persistence."""

    user_id: str
    session_id: str
    summary: str
    tags: list[str] = field(default_factory=list)


class AsyncMemoryConsolidator:
    """Non-blocking background worker for PII-scrubbed session memory consolidation."""

    def __init__(
        self,
        store: PersistentKnowledgeStore,
        *,
        redactor: PIIRedactor | None = None,
        simulated_consolidation_delay_s: float = 0.0,
    ) -> None:
        self._store = store
        self._redactor = redactor or get_pii_redactor()
        self._delay_s = simulated_consolidation_delay_s
        self._pending_tasks: set[asyncio.Task[str | None]] = set()

    def schedule_consolidation(self, fact: MemoryFact) -> asyncio.Task[str | None]:
        """Schedule memory consolidation as a background `asyncio.Task` without blocking."""
        task: asyncio.Task[str | None] = asyncio.create_task(
            self._consolidate(fact),
            name=f"memory-consolidate-{fact.session_id}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        logger.info(
            "memory_consolidation_scheduled",
            user_id=fact.user_id,
            session_id=fact.session_id,
            tags=fact.tags,
            pending_tasks=len(self._pending_tasks),
        )
        return task

    async def _consolidate(self, fact: MemoryFact) -> str | None:
        """Run PII scrubbing and persist the consolidated fact off the hot path."""
        with traced_span(
            "memory.async_consolidate",
            attributes={
                "orderguard.user_id": fact.user_id,
                "orderguard.session_id": fact.session_id,
            },
        ):
            if self._delay_s > 0:
                await asyncio.sleep(self._delay_s)

            scrubbed_summary = self._redactor.redact_text(fact.summary).strip()
            if not scrubbed_summary:
                return None

            # Offload blocking SQLite I/O to a worker thread to keep the event loop responsive.
            memory_id = await asyncio.to_thread(
                self._store.save_memory_fact,
                user_id=fact.user_id,
                session_id=fact.session_id,
                fact_text=scrubbed_summary,
                tags=fact.tags,
            )
            logger.info(
                "memory_consolidation_completed",
                memory_id=memory_id,
                user_id=fact.user_id,
                session_id=fact.session_id,
            )
            return memory_id

    @property
    def pending_count(self) -> int:
        """Return the number of background memory tasks still in flight."""
        return len(self._pending_tasks)

    async def drain(self, timeout_s: float = 5.0) -> list[Any]:
        """Await all in-flight background consolidation tasks (used on shutdown/tests)."""
        if not self._pending_tasks:
            return []
        tasks = list(self._pending_tasks)
        return list(await asyncio.wait_for(asyncio.gather(*tasks), timeout=timeout_s))
