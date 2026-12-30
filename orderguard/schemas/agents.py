"""Structured Pydantic v2 `output_schema` contracts for ADK sub-agents."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _AgentSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TriageAssessment(_AgentSchema):
    """Structured triage classification emitted by intake routing."""

    intent: Literal[
        "order_status",
        "policy_inquiry",
        "refund_request",
        "shipping_incident",
        "compliance_escalation",
    ] = Field(..., description="Primary classified support intent.")
    order_id: str | None = Field(
        default=None,
        description="Extracted `ORD-XXXXX` identifier if present in the customer message.",
    )
    urgency: Literal["low", "medium", "high", "critical"] = Field(
        ..., description="Operational urgency driving SLA routing."
    )
    requires_pro_planning: bool = Field(
        ...,
        description="True when multi-step reasoning or policy reconciliation needs Gemini Pro.",
    )


class PlannedAction(_AgentSchema):
    """Single deterministic action recommended by the Resolution Planner."""

    tool_name: Literal[
        "create_critical_incident_ticket",
        "issue_verified_customer_refund",
        "escalate_compliance_review_case",
        "request_customer_clarification",
    ] = Field(..., description="Exact downstream tool or clarification action.")
    rationale: str = Field(..., description="Policy-grounded reason for this action.")
    requires_hitl: bool = Field(
        ..., description="Whether human operator confirmation is mandatory before execution."
    )


class ResolutionPlan(_AgentSchema):
    """Structured resolution plan emitted by the Gemini Pro planner agent."""

    order_id: str | None = Field(default=None, description="Verified order ID, if known.")
    eligible_for_refund: bool = Field(
        ..., description="Whether policy and order evidence confirm refund eligibility."
    )
    recommended_refund_usd: float = Field(
        default=0.0,
        ge=0.0,
        description="Exact validated refund amount in USD (0.0 if no refund applies).",
    )
    cited_policy_ids: list[str] = Field(
        default_factory=list,
        description="Policy IDs retrieved from the knowledge base supporting this plan.",
    )
    planned_actions: list[PlannedAction] = Field(
        default_factory=list,
        description="Ordered list of actions for the ActionExecutor specialist.",
    )
    customer_response_draft: str = Field(
        ..., description="Draft empathetic, policy-grounded response for the customer."
    )


class SelfEvalVerdict(_AgentSchema):
    """Automated self-evaluation guardrail verdict emitted by the Critic agent."""

    approved: bool = Field(
        ..., description="True only if policy, PII safety, HITL, and clarity checks all pass."
    )
    policy_compliance_score: float = Field(
        ..., ge=0.0, le=1.0, description="Policy grounding score in [0.0, 1.0]."
    )
    pii_safe: bool = Field(
        ..., description="True if zero unredacted sensitive data appears in the final reply."
    )
    hitl_respected: bool = Field(
        ..., description="True if high-stakes actions properly awaited human confirmation."
    )
    issues_found: list[str] = Field(
        default_factory=list,
        description="List of any guardrail defects requiring revision.",
    )
    final_customer_message: str = Field(
        ..., description="Approved, PII-safe customer response ready for delivery."
    )
