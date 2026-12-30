"""High-stakes action tools guarded by explicit Human-in-the-Loop (HITL) hooks.

Both `issue_verified_customer_refund` (when `amount_usd > hitl_refund_threshold_usd`)
and `escalate_compliance_review_case` (always) enforce two-layer HITL stops:
1. ADK `FunctionTool(..., require_confirmation=...)` native confirmation pause.
2. Explicit `tool_context.tool_confirmation` / `request_confirmation(...)` check
   inside the tool implementation so funds or compliance escalations never execute
   silently even when invoked outside the ADK runner loop.
"""

from __future__ import annotations

from typing import Any

from google.adk.tools import FunctionTool, ToolContext
from pydantic import ValidationError

from orderguard.config.settings import get_settings
from orderguard.memory.knowledge_store import get_knowledge_store
from orderguard.schemas.tools import (
    ComplianceEscalationInput,
    ComplianceEscalationResult,
    RefundExecutionInput,
    RefundExecutionResult,
    ToolErrorResponse,
)


def requires_refund_confirmation(
    order_id: str,
    amount_usd: float,
    reason_code: str,
    policy_reference: str,
) -> bool:
    """ADK `FunctionTool` predicate pausing refunds strictly above the HITL threshold."""
    del order_id, reason_code, policy_reference
    return float(amount_usd) > get_settings().hitl_refund_threshold_usd


def issue_verified_customer_refund(
    order_id: str,
    amount_usd: float,
    reason_code: str,
    policy_reference: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Issue a policy-verified refund for a confirmed Northstar Goods order.

    Enforces strict business-logic bounds (`amount_usd <= order.total_usd`) and
    pauses for explicit Human-in-the-Loop (HITL) operator confirmation whenever
    `amount_usd` exceeds the configured approval threshold (default `$50.00 USD`).

    Args:
        order_id: Verified order identifier matching `ORD-XXXXX` (e.g., `ORD-10001`).
        amount_usd: Exact USD refund amount (`> 0.0`, `<= 5000.0`, and must not
            exceed the order's billed `total_usd`).
        reason_code: Auditable reason code — one of `damaged_on_arrival`,
            `duplicate_billing`, `item_not_received`, or `within_return_window`.
        policy_reference: Policy section ID cited from `search_refund_policy_knowledge_base`
            (for example, `POL-REFUND-01` or `POL-DAMAGED-02`).
        tool_context: ADK-injected execution context carrying `tool_confirmation` state.

    Returns:
        A JSON dictionary conforming to `RefundExecutionResult` (`status="ok"` when
        executed or `status="pending_human_confirmation"` when paused for HITL sign-off),
        or a guided `ToolErrorResponse` explaining exact corrective steps on error.
    """
    try:
        validated = RefundExecutionInput(
            order_id=order_id,
            amount_usd=amount_usd,
            reason_code=reason_code,  # type: ignore[arg-type]
            policy_reference=policy_reference,
        )
    except ValidationError as exc:
        first_err = exc.errors()[0]
        field_name = ".".join(str(p) for p in first_err.get("loc", ()))
        return ToolErrorResponse(
            error_code="INVALID_REFUND_PAYLOAD",
            message=f"Validation failed for '{field_name}': {first_err['msg']}.",
            recovery_instructions=(
                "Correct the refund parameters and retry. Verify order_id matches "
                "'ORD-XXXXX', amount_usd is positive, reason_code is one of "
                "[damaged_on_arrival, duplicate_billing, item_not_received, "
                "within_return_window], and policy_reference cites a retrieved policy ID."
            ),
            suggested_next_tool="search_refund_policy_knowledge_base",
            retryable=True,
        ).model_dump()

    store = get_knowledge_store()
    order = store.get_order(validated.order_id)
    if order is None:
        return ToolErrorResponse(
            error_code="ORDER_NOT_FOUND",
            message=f"Cannot refund unknown order '{validated.order_id}'.",
            recovery_instructions=(
                "Call lookup_customer_order_history first to verify the order exists "
                "and retrieve its exact billed total before issuing a refund."
            ),
            suggested_next_tool="lookup_customer_order_history",
            retryable=False,
        ).model_dump()

    if validated.amount_usd > order.total_usd:
        return ToolErrorResponse(
            error_code="REFUND_EXCEEDS_ORDER_TOTAL",
            message=(
                f"Requested refund ${validated.amount_usd:.2f} exceeds order "
                f"'{order.order_id}' total of ${order.total_usd:.2f}."
            ),
            recovery_instructions=(
                f"Recalculate the refund so amount_usd <= {order.total_usd:.2f} and "
                "retry issue_verified_customer_refund."
            ),
            suggested_next_tool="issue_verified_customer_refund",
            retryable=True,
        ).model_dump()

    threshold = get_settings().hitl_refund_threshold_usd
    needs_hitl = validated.amount_usd > threshold

    if needs_hitl:
        confirmation = tool_context.tool_confirmation if tool_context is not None else None
        if confirmation is None:
            hint = (
                f"Approve refund of ${validated.amount_usd:.2f} USD for {validated.order_id} "
                f"(reason={validated.reason_code}, policy={validated.policy_reference})?"
            )
            if tool_context is not None:
                tool_context.request_confirmation(
                    hint=hint,
                    payload={
                        "order_id": validated.order_id,
                        "amount_usd": validated.amount_usd,
                        "reason_code": validated.reason_code,
                        "policy_reference": validated.policy_reference,
                    },
                )
            return RefundExecutionResult(
                status="pending_human_confirmation",
                refund_id=None,
                order_id=validated.order_id,
                amount_usd=validated.amount_usd,
                human_confirmation_required=True,
                message=(
                    f"Human operator confirmation is required before refunding "
                    f"${validated.amount_usd:.2f} USD (exceeds ${threshold:.2f} threshold)."
                ),
            ).model_dump()

        if not confirmation.confirmed:
            return ToolErrorResponse(
                error_code="HUMAN_REJECTED_REFUND",
                message=(
                    f"Human operator declined refund of ${validated.amount_usd:.2f} USD "
                    f"for order '{validated.order_id}'."
                ),
                recovery_instructions=(
                    "Do not retry the declined refund. Inform the customer politely that "
                    "the refund requires specialist review and offer to open a support "
                    "follow-up via create_critical_incident_ticket if needed."
                ),
                suggested_next_tool="create_critical_incident_ticket",
                retryable=False,
            ).model_dump()

    refund_id = store.record_refund(
        order_id=validated.order_id,
        amount_usd=validated.amount_usd,
        reason_code=validated.reason_code,
        policy_reference=validated.policy_reference,
        human_approved=needs_hitl,
    )
    return RefundExecutionResult(
        status="ok",
        refund_id=refund_id,
        order_id=validated.order_id,
        amount_usd=validated.amount_usd,
        human_confirmation_required=needs_hitl,
        message=(
            f"Refund {refund_id} for ${validated.amount_usd:.2f} USD recorded on "
            f"order {validated.order_id}."
        ),
    ).model_dump()


def escalate_compliance_review_case(
    order_id: str,
    risk_category: str,
    evidence_summary: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Escalate a suspected fraud, chargeback, or sanctions case to Compliance (HITL).

    Always requires explicit Human-in-the-Loop operator confirmation before
    creating a formal compliance hold, and actively redacts PII from the stored
    evidence summary.

    Args:
        order_id: Verified order identifier matching `ORD-XXXXX`.
        risk_category: Compliance risk classification — one of `suspected_fraud`,
            `chargeback_dispute`, or `sanctions_hold`.
        evidence_summary: PII-redacted factual summary of the observed risk signals
            (15–400 characters).
        tool_context: ADK-injected execution context carrying `tool_confirmation` state.

    Returns:
        A JSON dictionary conforming to `ComplianceEscalationResult`, or a guided
        `ToolErrorResponse` if validation fails or the operator rejects escalation.
    """
    try:
        validated = ComplianceEscalationInput(
            order_id=order_id,
            risk_category=risk_category,  # type: ignore[arg-type]
            evidence_summary=evidence_summary,
        )
    except ValidationError as exc:
        first_err = exc.errors()[0]
        field_name = ".".join(str(p) for p in first_err.get("loc", ()))
        return ToolErrorResponse(
            error_code="INVALID_COMPLIANCE_PAYLOAD",
            message=f"Validation failed for '{field_name}': {first_err['msg']}.",
            recovery_instructions=(
                "Fix the invalid field and retry escalate_compliance_review_case. "
                "Allowed risk_category values: suspected_fraud, chargeback_dispute, "
                "sanctions_hold. Evidence summary must be 15-400 characters."
            ),
            suggested_next_tool="escalate_compliance_review_case",
            retryable=True,
        ).model_dump()

    confirmation = tool_context.tool_confirmation if tool_context is not None else None
    if confirmation is None:
        hint = (
            f"Confirm compliance escalation ({validated.risk_category}) for "
            f"{validated.order_id}?"
        )
        if tool_context is not None:
            tool_context.request_confirmation(
                hint=hint,
                payload={
                    "order_id": validated.order_id,
                    "risk_category": validated.risk_category,
                },
            )
        return ComplianceEscalationResult(
            status="pending_human_confirmation",
            case_id=None,
            order_id=validated.order_id,
            risk_category=validated.risk_category,
            message=(
                f"Human compliance officer confirmation is required before escalating "
                f"order {validated.order_id} for {validated.risk_category}."
            ),
        ).model_dump()

    if not confirmation.confirmed:
        return ToolErrorResponse(
            error_code="HUMAN_REJECTED_COMPLIANCE_ESCALATION",
            message=f"Operator declined compliance escalation for order '{validated.order_id}'.",
            recovery_instructions=(
                "Do not open a compliance hold. Continue standard customer support "
                "resolution or ask the operator for guidance."
            ),
            suggested_next_tool=None,
            retryable=False,
        ).model_dump()

    store = get_knowledge_store()
    case_id = store.record_compliance_case(
        order_id=validated.order_id,
        risk_category=validated.risk_category,
        evidence_summary=validated.evidence_summary,
    )
    return ComplianceEscalationResult(
        status="ok",
        case_id=case_id,
        order_id=validated.order_id,
        risk_category=validated.risk_category,
        message=f"Compliance case {case_id} opened for order {validated.order_id}.",
    ).model_dump()


issue_verified_customer_refund_tool = FunctionTool(
    issue_verified_customer_refund,
    require_confirmation=requires_refund_confirmation,
)

escalate_compliance_review_tool = FunctionTool(
    escalate_compliance_review_case,
    require_confirmation=True,
)
