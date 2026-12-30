"""Persistent policy knowledge base retrieval tool with guided recovery."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from orderguard.memory.knowledge_store import get_knowledge_store
from orderguard.schemas.tools import (
    PolicySearchInput,
    PolicySearchResult,
    ToolErrorResponse,
)


def search_refund_policy_knowledge_base(
    query: str,
    top_k: int = 3,
) -> dict[str, Any]:
    """Search the persistent Northstar Goods policy database for eligibility and SLA rules.

    Use this tool to ground refund windows, Human-in-the-Loop approval thresholds
    ($50.00 USD), damaged-shipment SLAs, duplicate billing procedures, and data
    privacy requirements before drafting a resolution plan.

    Args:
        query: Natural-language search phrase or keywords describing the policy
            question (3–200 characters, e.g., `'damaged shipment refund window'`).
        top_k: Maximum number of ranked policy sections to retrieve (1–10; default 3).

    Returns:
        A JSON dictionary conforming to `PolicySearchResult` containing ranked
        `PolicySnippet` citations, or `ToolErrorResponse` with recovery guidance
        when the query is invalid or yields zero matches.
    """
    try:
        validated = PolicySearchInput(query=query, top_k=top_k)
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_POLICY_QUERY",
            message=f"Invalid policy search input: {exc.errors()[0]['msg']}.",
            recovery_instructions=(
                "Provide a concise search query between 3 and 200 characters and set "
                "top_k between 1 and 10, then retry search_refund_policy_knowledge_base."
            ),
            suggested_next_tool="search_refund_policy_knowledge_base",
            retryable=True,
        ).model_dump()

    store = get_knowledge_store()
    matches = store.search_policies(validated.query, top_k=validated.top_k)
    if not matches:
        return ToolErrorResponse(
            error_code="NO_MATCHING_POLICY",
            message=f"No policy documents matched query '{validated.query}'.",
            recovery_instructions=(
                "Broaden your keywords using domain terms such as 'refund window', "
                "'damaged', 'duplicate billing', 'chargeback', or 'PII', and retry "
                "search_refund_policy_knowledge_base."
            ),
            suggested_next_tool="search_refund_policy_knowledge_base",
            retryable=True,
        ).model_dump()

    return PolicySearchResult(query=validated.query, matches=matches).model_dump()
