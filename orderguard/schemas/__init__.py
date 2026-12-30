"""Strict Pydantic v2 schemas for tools and structured agent outputs."""

from orderguard.schemas.agents import (
    PlannedAction,
    ResolutionPlan,
    SelfEvalVerdict,
    TriageAssessment,
)
from orderguard.schemas.tools import (
    ComplianceEscalationInput,
    ComplianceEscalationResult,
    IncidentTicketInput,
    IncidentTicketResult,
    OrderLookupInput,
    OrderLookupResult,
    OrderRecord,
    PolicySearchInput,
    PolicySearchResult,
    PolicySnippet,
    RefundExecutionInput,
    RefundExecutionResult,
    ToolErrorResponse,
)

__all__ = [
    "ComplianceEscalationInput",
    "ComplianceEscalationResult",
    "IncidentTicketInput",
    "IncidentTicketResult",
    "OrderLookupInput",
    "OrderLookupResult",
    "OrderRecord",
    "PlannedAction",
    "PolicySearchInput",
    "PolicySearchResult",
    "PolicySnippet",
    "RefundExecutionInput",
    "RefundExecutionResult",
    "ResolutionPlan",
    "SelfEvalVerdict",
    "ToolErrorResponse",
    "TriageAssessment",
]
