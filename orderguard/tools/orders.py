"""Order history lookup and critical incident ticket tools with guided error recovery."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from orderguard.memory.knowledge_store import get_knowledge_store
from orderguard.schemas.tools import (
    IncidentTicketInput,
    IncidentTicketResult,
    OrderLookupInput,
    OrderLookupResult,
    ToolErrorResponse,
)

_SLA_HOURS_BY_SEVERITY: dict[str, int] = {
    "P1_CRITICAL": 2,
    "P2_HIGH": 8,
    "P3_MEDIUM": 24,
}


def lookup_customer_order_history(
    order_id: str,
    include_prior_tickets: bool = True,
) -> dict[str, Any]:
    """Retrieve verified order line items, delivery age, and prior support tickets.

    Use this tool before making any refund eligibility decision, SLA commitment,
    or incident escalation so all claims are grounded in persisted order data.

    Args:
        order_id: Canonical Northstar Goods order identifier matching `ORD-XXXXX`
            (for example, `ORD-10001`). Do not pass customer names or email addresses.
        include_prior_tickets: When True (default), returns historical incident
            ticket references linked to this order so duplicate escalations are avoided.

    Returns:
        A JSON dictionary conforming to `OrderLookupResult` on success
        (`status="ok"`, `order={...}`), or `ToolErrorResponse` (`status="error"`)
        with explicit `recovery_instructions` if the order ID format is invalid or
        not found in the database.
    """
    try:
        validated = OrderLookupInput(
            order_id=order_id,
            include_prior_tickets=include_prior_tickets,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_ORDER_ID_FORMAT",
            message=f"Invalid order_id '{order_id}': {exc.errors()[0]['msg']}.",
            recovery_instructions=(
                "Ask the customer to provide their 5-digit Northstar Goods order ID "
                "formatted as 'ORD-XXXXX' (for example, 'ORD-10001'), then retry "
                "lookup_customer_order_history."
            ),
            suggested_next_tool="lookup_customer_order_history",
            retryable=True,
        ).model_dump()

    store = get_knowledge_store()
    record = store.get_order(
        validated.order_id,
        include_prior_tickets=validated.include_prior_tickets,
    )
    if record is None:
        return ToolErrorResponse(
            error_code="ORDER_NOT_FOUND",
            message=f"No order record exists for '{validated.order_id}'.",
            recovery_instructions=(
                "Verify the order number with the customer—it may contain a typo. "
                "Do not fabricate order amounts or issue a refund without a verified "
                "order record. If the customer only has a general policy question, "
                "call search_refund_policy_knowledge_base instead."
            ),
            suggested_next_tool="search_refund_policy_knowledge_base",
            retryable=True,
        ).model_dump()

    return OrderLookupResult(order=record).model_dump()


def create_critical_incident_ticket(
    order_id: str,
    severity: str,
    category: str,
    summary: str,
) -> dict[str, Any]:
    """Create and persist an operations incident ticket for a verified order issue.

    Use this tool for damaged-on-arrival shipments, missing packages, duplicate
    card authorizations, or locked accounts after confirming the order exists via
    `lookup_customer_order_history`. Any accidental PII in `summary` is actively
    redacted before database persistence.

    Args:
        order_id: Verified order identifier matching `ORD-XXXXX` (e.g., `ORD-10001`).
        severity: Incident severity level — must be one of `P1_CRITICAL`, `P2_HIGH`,
            or `P3_MEDIUM`. Reserve `P1_CRITICAL` for VIP damaged/missing orders or
            active billing failures.
        category: Canonical incident category — one of `damaged_shipment`,
            `duplicate_charge`, `missing_package`, or `account_lock`.
        summary: Concise, PII-free technical description (10–300 characters)
            summarizing the verified evidence and customer impact.

    Returns:
        A JSON dictionary conforming to `IncidentTicketResult` containing the
        persisted `ticket_id` and guaranteed `sla_response_hours`, or a guided
        `ToolErrorResponse` explaining how to fix invalid arguments or missing orders.
    """
    try:
        validated = IncidentTicketInput(
            order_id=order_id,
            severity=severity,  # type: ignore[arg-type]
            category=category,  # type: ignore[arg-type]
            summary=summary,
        )
    except ValidationError as exc:
        first_err = exc.errors()[0]
        field_name = ".".join(str(p) for p in first_err.get("loc", ()))
        return ToolErrorResponse(
            error_code="INVALID_INCIDENT_PAYLOAD",
            message=f"Validation failed for '{field_name}': {first_err['msg']}.",
            recovery_instructions=(
                "Fix the invalid field and retry create_critical_incident_ticket. "
                "Allowed severity values: P1_CRITICAL, P2_HIGH, P3_MEDIUM. "
                "Allowed category values: damaged_shipment, duplicate_charge, "
                "missing_package, account_lock. Summary must be 10-300 characters."
            ),
            suggested_next_tool="create_critical_incident_ticket",
            retryable=True,
        ).model_dump()

    store = get_knowledge_store()
    if store.get_order(validated.order_id) is None:
        return ToolErrorResponse(
            error_code="UNVERIFIED_ORDER_FOR_INCIDENT",
            message=f"Cannot open an incident ticket for unknown order '{validated.order_id}'.",
            recovery_instructions=(
                "Call lookup_customer_order_history first to verify the order ID exists "
                "before opening an operations incident ticket."
            ),
            suggested_next_tool="lookup_customer_order_history",
            retryable=False,
        ).model_dump()

    ticket_id = store.create_incident_ticket(
        order_id=validated.order_id,
        severity=validated.severity,
        category=validated.category,
        summary=validated.summary,
    )
    return IncidentTicketResult(
        ticket_id=ticket_id,
        order_id=validated.order_id,
        severity=validated.severity,
        sla_response_hours=_SLA_HOURS_BY_SEVERITY[validated.severity],
    ).model_dump()
