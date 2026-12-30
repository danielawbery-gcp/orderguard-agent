"""Tests for Category 4 (Observability: JSON logs, Intent vs. Outcome, OTel, PII Redaction)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orderguard.observability.pii_redactor import PIIRedactor
from orderguard.observability.tracing import traced_span
from orderguard.plugins.policy_plugin import AgentOpsPolicyPlugin


@dataclass
class _FakeTool:
    name: str


@dataclass
class _FakeToolContext:
    agent_name: str = "action_executor"
    invocation_id: str = "inv-obs-01"


@pytest.mark.asyncio
async def test_intent_vs_outcome_structured_json_logs_and_otel_spans(
    captured_json_logs: list[dict[str, Any]],
    span_exporter: InMemorySpanExporter,
) -> None:
    plugin = AgentOpsPolicyPlugin()
    tool = _FakeTool(name="issue_verified_customer_refund")
    tool_ctx = _FakeToolContext()

    with traced_span("orderguard.request", attributes={"orderguard.session_id": "sess-obs"}):
        await plugin.before_tool_callback(
            tool=tool,  # type: ignore[arg-type]
            tool_args={
                "order_id": "ORD-10001",
                "amount_usd": 149.99,
                "customer_email": "vip@example.com",
            },
            tool_context=tool_ctx,  # type: ignore[arg-type]
        )
        scrubbed_output = await plugin.after_tool_callback(
            tool=tool,  # type: ignore[arg-type]
            tool_args={"order_id": "ORD-10001"},
            tool_context=tool_ctx,  # type: ignore[arg-type]
            result={
                "status": "pending_human_confirmation",
                "human_confirmation_required": True,
                "message": "Contact vip@example.com once approved (SSN 123-45-6789).",
            },
        )

    assert scrubbed_output is not None
    assert "vip@example.com" not in scrubbed_output["message"]
    assert "123-45-6789" not in scrubbed_output["message"]

    intent_logs = [e for e in captured_json_logs if e["event"] == "tool_execution_intent"]
    outcome_logs = [e for e in captured_json_logs if e["event"] == "tool_execution_outcome"]
    assert len(intent_logs) == 1
    assert len(outcome_logs) == 1

    # Intent and outcome MUST share an explicit action_id and OTel trace_id.
    assert intent_logs[0]["action_id"] == outcome_logs[0]["action_id"]
    assert intent_logs[0]["trace_id"] == outcome_logs[0]["trace_id"]
    assert outcome_logs[0]["actual_status"] == "pending_human_confirmation"
    assert outcome_logs[0]["human_confirmation_required"] is True
    assert "vip@example.com" not in str(intent_logs[0])

    # OpenTelemetry exported both root request span and child tool span under the same trace.
    spans = span_exporter.get_finished_spans()
    span_names = {s.name for s in spans}
    assert "orderguard.request" in span_names
    assert "tool.issue_verified_customer_refund" in span_names
    trace_ids = {s.context.trace_id for s in spans if s.context is not None}
    assert len(trace_ids) == 1


def test_pii_redactor_scrubs_all_pii_types_and_supports_cloud_dlp_client() -> None:
    class _MockDlpItem:
        def __init__(self, value: str) -> None:
            self.value = value

    class _MockDlpResponse:
        def __init__(self, value: str) -> None:
            self.item = _MockDlpItem(value)

    class _MockDlpClient:
        def __init__(self) -> None:
            self.called = False

        def deidentify_content(self, *, request: dict[str, Any]) -> _MockDlpResponse:
            self.called = True
            raw = str(request["item"]["value"])
            return _MockDlpResponse(raw.replace("4532-1111-2222-3333", "[CREDIT_CARD_NUMBER]"))

    mock_dlp = _MockDlpClient()
    redactor = PIIRedactor(
        gcp_project_id="synthetic-orderguard-demo",
        enable_cloud_dlp=True,
        dlp_client=mock_dlp,
    )
    sample = (
        "Email alice@example.com, phone 415-555-0199, SSN 123-45-6789, "
        "card 4532-1111-2222-3333, IP 10.20.30.40, token Bearer abcdefghijklmnopqrstuvwx"
    )
    scrubbed = redactor.redact_text(sample)
    assert mock_dlp.called is True
    for leaked in (
        "alice@example.com",
        "415-555-0199",
        "123-45-6789",
        "4532-1111-2222-3333",
        "10.20.30.40",
        "abcdefghijklmnopqrstuvwx",
    ):
        assert leaked not in scrubbed
