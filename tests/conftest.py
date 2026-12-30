"""Shared pytest fixtures for isolated SQLite stores, OTel spans, and JSON log capture."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orderguard.memory.knowledge_store import PersistentKnowledgeStore, set_knowledge_store
from orderguard.observability.logging import configure_logging
from orderguard.observability.pii_redactor import PIIRedactor
from orderguard.observability.tracing import configure_tracing


@pytest.fixture
def isolated_store(tmp_path: Path) -> PersistentKnowledgeStore:
    """Create a fresh SQLite knowledge store seeded with synthetic Northstar Goods records."""
    store = PersistentKnowledgeStore(tmp_path / "knowledge.db")
    set_knowledge_store(store)
    return store


@pytest.fixture
def span_exporter() -> Iterator[InMemorySpanExporter]:
    """Attach an in-memory OpenTelemetry span exporter for deterministic span assertions."""
    exporter = InMemorySpanExporter()
    configure_tracing(service_name="orderguard-test", exporter=exporter)
    yield exporter
    exporter.clear()


@pytest.fixture
def captured_json_logs() -> list[dict[str, Any]]:
    """Capture parsed JSON log dicts emitted through the structlog + PII redaction pipeline."""
    records: list[dict[str, Any]] = []

    def _capture_processor(
        _logger: Any, _method_name: str, event_dict: dict[str, Any]
    ) -> str:
        serialized = json.dumps(event_dict, default=str)
        records.append(json.loads(serialized))
        return serialized

    configure_logging(
        level="DEBUG",
        redactor=PIIRedactor(),
        processors_override=[_capture_processor],
    )
    return records
