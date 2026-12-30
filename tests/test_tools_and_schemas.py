"""Tests for Category 1 (Tool & Interface Design) and HITL tool execution contracts."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import ValidationError

from orderguard.memory.knowledge_store import PersistentKnowledgeStore
from orderguard.schemas.tools import (
    IncidentTicketInput,
    OrderLookupInput,
    RefundExecutionInput,
)
from orderguard.tools import (
    create_critical_incident_ticket,
    escalate_compliance_review_case,
    escalate_compliance_review_tool,
    issue_verified_customer_refund,
    issue_verified_customer_refund_tool,
    lookup_customer_order_history,
    requires_refund_confirmation,
    search_refund_policy_knowledge_base,
)


@dataclass
class _FakeToolConfirmation:
    confirmed: bool


@dataclass
class _FakeToolContext:
    tool_confirmation: _FakeToolConfirmation | None = None
    confirmation_requests: list[dict[str, Any]] = field(default_factory=list)

    def request_confirmation(self, *, hint: str | None = None, payload: Any = None) -> None:
        self.confirmation_requests.append({"hint": hint, "payload": payload})


def test_all_tools_have_comprehensive_docstrings_and_specific_names() -> None:
    tools = [
        lookup_customer_order_history,
        search_refund_policy_knowledge_base,
        create_critical_incident_ticket,
        issue_verified_customer_refund,
        escalate_compliance_review_case,
    ]
    for fn in tools:
        assert len(fn.__name__.split("_")) >= 4, f"Tool name too generic: {fn.__name__}"
        doc = inspect.getdoc(fn) or ""
        assert "Args:" in doc and "Returns:" in doc, f"Incomplete docstring on {fn.__name__}"
        sig = inspect.signature(fn)
        for param_name in sig.parameters:
            assert param_name in doc, f"Parameter '{param_name}' missing from {fn.__name__} doc"


def test_strict_pydantic_schemas_reject_extra_fields_and_bad_formats() -> None:
    with pytest.raises(ValidationError):
        OrderLookupInput(order_id="12345")  # missing ORD- prefix
    with pytest.raises(ValidationError):
        OrderLookupInput(order_id="ORD-10001", unexpected_arg=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        IncidentTicketInput(
            order_id="ORD-10001",
            severity="INVALID",  # type: ignore[arg-type]
            category="damaged_shipment",
            summary="Damaged parcel.",
        )
    with pytest.raises(ValidationError):
        RefundExecutionInput(
            order_id="ORD-10001",
            amount_usd=-10.0,
            reason_code="damaged_on_arrival",
            policy_reference="POL-DAMAGED-02",
        )


def test_guided_error_handling_returns_recovery_instructions(
    isolated_store: PersistentKnowledgeStore,
) -> None:
    del isolated_store
    bad_fmt = lookup_customer_order_history("12345")
    assert bad_fmt["status"] == "error"
    assert bad_fmt["error_code"] == "INVALID_ORDER_ID_FORMAT"
    assert "ORD-XXXXX" in bad_fmt["recovery_instructions"]
    assert bad_fmt["retryable"] is True

    missing = lookup_customer_order_history("ORD-99999")
    assert missing["status"] == "error"
    assert missing["error_code"] == "ORDER_NOT_FOUND"
    assert missing["suggested_next_tool"] == "search_refund_policy_knowledge_base"

    over_total = issue_verified_customer_refund(
        order_id="ORD-10002",
        amount_usd=999.0,
        reason_code="within_return_window",
        policy_reference="POL-REFUND-01",
    )
    assert over_total["status"] == "error"
    assert over_total["error_code"] == "REFUND_EXCEEDS_ORDER_TOTAL"
    assert "39.50" in over_total["recovery_instructions"]


def test_order_lookup_policy_search_and_incident_creation(
    isolated_store: PersistentKnowledgeStore,
) -> None:
    del isolated_store
    lookup = lookup_customer_order_history("ORD-10001")
    assert lookup["status"] == "ok"
    assert lookup["order"]["customer_tier"] == "vip"
    assert lookup["order"]["total_usd"] == pytest.approx(149.99)

    policy = search_refund_policy_knowledge_base("damaged shipment VIP SLA")
    assert policy["status"] == "ok"
    assert any(m["policy_id"] == "POL-DAMAGED-02" for m in policy["matches"])

    incident = create_critical_incident_ticket(
        order_id="ORD-10001",
        severity="P1_CRITICAL",
        category="damaged_shipment",
        summary="VIP headphones parcel arrived water-damaged after carrier dropoff.",
    )
    assert incident["status"] == "ok"
    assert incident["ticket_id"].startswith("INC-")
    assert incident["sla_response_hours"] == 2


def test_hitl_refund_and_compliance_confirmation_gates(
    isolated_store: PersistentKnowledgeStore,
) -> None:
    del isolated_store
    # Low-value refund (<= $50) executes immediately without HITL pause.
    assert (
        requires_refund_confirmation("ORD-10002", 39.50, "within_return_window", "POL-REFUND-01")
        is False
    )
    low_result = issue_verified_customer_refund(
        order_id="ORD-10002",
        amount_usd=39.50,
        reason_code="within_return_window",
        policy_reference="POL-REFUND-01",
    )
    assert low_result["status"] == "ok"
    assert low_result["human_confirmation_required"] is False
    assert low_result["refund_id"].startswith("REF-")

    # High-value refund (> $50) pauses for HITL confirmation.
    assert (
        requires_refund_confirmation("ORD-10001", 149.99, "damaged_on_arrival", "POL-DAMAGED-02")
        is True
    )
    assert issue_verified_customer_refund_tool._require_confirmation is requires_refund_confirmation
    pending_ctx = _FakeToolContext()
    paused = issue_verified_customer_refund(
        order_id="ORD-10001",
        amount_usd=149.99,
        reason_code="damaged_on_arrival",
        policy_reference="POL-DAMAGED-02",
        tool_context=pending_ctx,  # type: ignore[arg-type]
    )
    assert paused["status"] == "pending_human_confirmation"
    assert paused["human_confirmation_required"] is True
    assert len(pending_ctx.confirmation_requests) == 1

    # Rejecting HITL returns a non-retryable guided error.
    rejected_ctx = _FakeToolContext(tool_confirmation=_FakeToolConfirmation(confirmed=False))
    rejected = issue_verified_customer_refund(
        order_id="ORD-10001",
        amount_usd=149.99,
        reason_code="damaged_on_arrival",
        policy_reference="POL-DAMAGED-02",
        tool_context=rejected_ctx,  # type: ignore[arg-type]
    )
    assert rejected["status"] == "error"
    assert rejected["error_code"] == "HUMAN_REJECTED_REFUND"

    # Approving HITL completes the payout.
    approved_ctx = _FakeToolContext(tool_confirmation=_FakeToolConfirmation(confirmed=True))
    approved = issue_verified_customer_refund(
        order_id="ORD-10001",
        amount_usd=149.99,
        reason_code="damaged_on_arrival",
        policy_reference="POL-DAMAGED-02",
        tool_context=approved_ctx,  # type: ignore[arg-type]
    )
    assert approved["status"] == "ok"
    assert approved["human_confirmation_required"] is True

    # Compliance escalation always requires HITL confirmation.
    assert escalate_compliance_review_tool._require_confirmation is True
    comp_ctx = _FakeToolContext()
    comp_paused = escalate_compliance_review_case(
        order_id="ORD-10004",
        risk_category="chargeback_dispute",
        evidence_summary="Repeated duplicate authorization dispute with mismatched billing region.",
        tool_context=comp_ctx,  # type: ignore[arg-type]
    )
    assert comp_paused["status"] == "pending_human_confirmation"
    assert len(comp_ctx.confirmation_requests) == 1
