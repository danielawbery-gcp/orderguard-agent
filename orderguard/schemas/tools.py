"""Strict Pydantic v2 input/output schemas and guided error contracts for tools.

Every tool validates arguments with `extra="forbid"` and returns typed JSON
envelopes. Failures return `ToolErrorResponse` containing step-by-step recovery
instructions for the LLM instead of raising unhandled exceptions.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictSchema(BaseModel):
    """Base schema rejecting unexpected properties to constrain LLM tool calls."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolErrorResponse(StrictSchema):
    """Guided error envelope returned to the LLM on recoverable tool failures."""

    status: Literal["error"] = "error"
    error_code: str = Field(
        ...,
        description="Machine-readable error code (e.g., ORDER_NOT_FOUND, INVALID_INPUT).",
    )
    message: str = Field(..., description="Human-readable summary of what failed.")
    recovery_instructions: str = Field(
        ...,
        description="Actionable step-by-step guidance telling the LLM how to recover.",
    )
    suggested_next_tool: str | None = Field(
        default=None,
        description="Optional name of the next tool the LLM should invoke to recover.",
    )
    retryable: bool = Field(
        default=False,
        description="Whether retrying the same call after parameter correction may succeed.",
    )


class OrderLookupInput(StrictSchema):
    """Validated input schema for `lookup_customer_order_history`."""

    order_id: str = Field(
        ...,
        pattern=r"^ORD-\d{5}$",
        description="Synthetic order identifier matching `ORD-XXXXX` (e.g., `ORD-10001`).",
    )
    include_prior_tickets: bool = Field(
        default=True,
        description="Whether to include historical support tickets linked to this order.",
    )


class OrderRecord(StrictSchema):
    """Normalized order summary returned by `lookup_customer_order_history`."""

    order_id: str = Field(..., description="Unique order identifier.")
    customer_tier: Literal["standard", "plus", "vip"] = Field(
        ..., description="Synthetic loyalty tier affecting SLA priority."
    )
    item_summary: str = Field(..., description="Short description of purchased items.")
    total_usd: float = Field(..., ge=0.0, description="Total billed order amount in USD.")
    order_status: Literal["processing", "shipped", "delivered", "cancelled", "refunded"] = Field(
        ..., description="Current fulfillment lifecycle status."
    )
    days_since_delivery: int | None = Field(
        default=None,
        ge=0,
        description="Days elapsed since delivery (None if not yet delivered).",
    )
    prior_tickets: list[str] = Field(
        default_factory=list,
        description="IDs and short titles of prior support tickets on this order.",
    )


class OrderLookupResult(StrictSchema):
    """Success envelope returned by `lookup_customer_order_history`."""

    status: Literal["ok"] = "ok"
    order: OrderRecord = Field(..., description="Verified synthetic order details.")


class PolicySearchInput(StrictSchema):
    """Validated input schema for `search_refund_policy_knowledge_base`."""

    query: str = Field(
        ...,
        min_length=3,
        max_length=200,
        description="Natural-language policy question or keywords (e.g., 'damaged item refund').",
    )
    top_k: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Maximum number of policy sections to return.",
    )


class PolicySnippet(StrictSchema):
    """Single policy document match from the persistent knowledge store."""

    policy_id: str = Field(..., description="Canonical policy section identifier.")
    title: str = Field(..., description="Human-readable policy section heading.")
    excerpt: str = Field(..., description="Relevant policy rules and thresholds.")
    relevance_score: float = Field(..., ge=0.0, le=1.0, description="Normalized relevance score.")


class PolicySearchResult(StrictSchema):
    """Success envelope returned by `search_refund_policy_knowledge_base`."""

    status: Literal["ok"] = "ok"
    query: str = Field(..., description="Executed search query.")
    matches: list[PolicySnippet] = Field(..., description="Ranked policy matches.")


class IncidentTicketInput(StrictSchema):
    """Validated input schema for `create_critical_incident_ticket`."""

    order_id: str = Field(
        ...,
        pattern=r"^ORD-\d{5}$",
        description="Affected order identifier matching `ORD-XXXXX`.",
    )
    severity: Literal["P1_CRITICAL", "P2_HIGH", "P3_MEDIUM"] = Field(
        ...,
        description="Incident severity tier based on customer impact and SLA.",
    )
    category: Literal["damaged_shipment", "duplicate_charge", "missing_package", "account_lock"] = (
        Field(..., description="Canonical operations incident category.")
    )
    summary: str = Field(
        ...,
        min_length=10,
        max_length=300,
        description="PII-free technical summary of the verified issue.",
    )


class IncidentTicketResult(StrictSchema):
    """Success envelope returned by `create_critical_incident_ticket`."""

    status: Literal["ok"] = "ok"
    ticket_id: str = Field(..., description="Newly persisted synthetic incident ticket ID.")
    order_id: str = Field(..., description="Linked order ID.")
    severity: str = Field(..., description="Assigned severity level.")
    sla_response_hours: int = Field(..., ge=1, description="Guaranteed operations response SLA.")


class RefundExecutionInput(StrictSchema):
    """Validated input schema for `issue_verified_customer_refund`."""

    order_id: str = Field(
        ...,
        pattern=r"^ORD-\d{5}$",
        description="Order identifier matching `ORD-XXXXX`.",
    )
    amount_usd: float = Field(
        ...,
        gt=0.0,
        le=5000.0,
        description="Verified refund amount in USD (must not exceed order total).",
    )
    reason_code: Literal[
        "damaged_on_arrival",
        "duplicate_billing",
        "item_not_received",
        "within_return_window",
    ] = Field(..., description="Auditable refund reason code.")
    policy_reference: str = Field(
        ...,
        min_length=3,
        max_length=60,
        description="Cited policy ID justifying eligibility (e.g., `POL-REFUND-01`).",
    )


class RefundExecutionResult(StrictSchema):
    """Success envelope returned by `issue_verified_customer_refund`."""

    status: Literal["ok", "pending_human_confirmation"] = Field(
        ...,
        description="Execution status; `pending_human_confirmation` pauses high-value refunds.",
    )
    refund_id: str | None = Field(
        default=None, description="Assigned refund transaction ID when executed."
    )
    order_id: str = Field(..., description="Linked order ID.")
    amount_usd: float = Field(..., description="Approved or pending refund amount in USD.")
    human_confirmation_required: bool = Field(
        default=False,
        description="True when refund exceeded the HITL threshold and required approval.",
    )
    message: str = Field(..., description="Confirmation or pending-approval summary.")


class ComplianceEscalationInput(StrictSchema):
    """Validated input schema for `escalate_compliance_review_case`."""

    order_id: str = Field(
        ...,
        pattern=r"^ORD-\d{5}$",
        description="Order identifier matching `ORD-XXXXX`.",
    )
    risk_category: Literal["suspected_fraud", "chargeback_dispute", "sanctions_hold"] = Field(
        ..., description="Compliance risk classification."
    )
    evidence_summary: str = Field(
        ...,
        min_length=15,
        max_length=400,
        description="PII-redacted factual evidence supporting compliance escalation.",
    )


class ComplianceEscalationResult(StrictSchema):
    """Success envelope returned by `escalate_compliance_review_case`."""

    status: Literal["ok", "pending_human_confirmation"] = Field(
        ..., description="Status indicating whether human compliance sign-off is pending."
    )
    case_id: str | None = Field(default=None, description="Compliance case ID once approved.")
    order_id: str = Field(..., description="Linked order ID.")
    risk_category: str = Field(..., description="Escalated compliance risk category.")
    message: str = Field(..., description="Audit trail message for operator review.")
