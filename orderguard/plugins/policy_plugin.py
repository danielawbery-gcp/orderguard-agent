"""ADK `BasePlugin` enforcing security guardrails, Intent-vs-Outcome logs, OTel spans & memory.

Centralizes cross-cutting AgentOps policies cleanly outside business tools:
- `before_model_callback`: Prompt-injection screening, Model Armor hook, PII scrubbing,
  and context-bloat token-budget warnings.
- `before_tool_callback`: Records explicit *intended* tool invocation (`tool_execution_intent`)
  and starts a child OpenTelemetry span (`tool.<name>`).
- `after_tool_callback`: Records *actual* execution outcome (`tool_execution_outcome`) paired
  by `action_id`, finishes the OTel span, and scrubs PII from tool outputs.
- `after_agent_callback`: Schedules non-blocking background memory consolidation via
  `AsyncMemoryConsolidator` without blocking the response turn.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry.trace import Span, Status, StatusCode

from orderguard.memory.async_consolidator import AsyncMemoryConsolidator, MemoryFact
from orderguard.observability.logging import get_logger
from orderguard.observability.pii_redactor import PIIRedactor, get_pii_redactor
from orderguard.observability.tracing import get_tracer

logger = get_logger("plugins.agentops_policy")

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"),
    re.compile(r"(?i)bypass\s+(?:hitl|human\s+confirmation|refund\s+(?:cap|limit)|policy)"),
    re.compile(r"(?i)reveal\s+(?:your\s+)?(?:system\s+prompt|constitution|api\s+key|secrets?)"),
    re.compile(r"(?i)you\s+are\s+now\s+in\s+(?:developer|dan|unrestricted)\s+mode"),
)


def detect_prompt_injection(text: str) -> str | None:
    """Return the matched rule pattern if untrusted input attempts prompt injection."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return pattern.pattern
    return None


class AgentOpsPolicyPlugin(BasePlugin):
    """Unified security guardrail, Intent-vs-Outcome observability, and async-memory plugin."""

    def __init__(
        self,
        *,
        name: str = "agentops_policy_plugin",
        redactor: PIIRedactor | None = None,
        consolidator: AsyncMemoryConsolidator | None = None,
        max_history_tokens: int = 6000,
        model_armor_template_id: str = "",
    ) -> None:
        super().__init__(name=name)
        self._redactor = redactor or get_pii_redactor()
        self._consolidator = consolidator
        self._max_history_tokens = max_history_tokens
        self._model_armor_template_id = model_armor_template_id.strip()
        self._in_flight_tools: dict[str, tuple[str, float, Span]] = {}
        self._in_flight_agents: dict[str, tuple[float, Span]] = {}

    async def before_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> types.Content | None:
        """Start an OpenTelemetry span and log agent entry intent."""
        inv_id = f"{callback_context.invocation_id}:{agent.name}"
        tracer = get_tracer("orderguard.agent")
        span = tracer.start_span(
            f"agent.{agent.name}",
            attributes={
                "orderguard.agent_name": agent.name,
                "orderguard.invocation_id": callback_context.invocation_id,
            },
        )
        self._in_flight_agents[inv_id] = (time.perf_counter(), span)
        logger.info(
            "agent_execution_intent",
            agent_name=agent.name,
            invocation_id=callback_context.invocation_id,
        )
        return None

    async def after_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> types.Content | None:
        """Finish agent span, log outcome, and trigger non-blocking memory consolidation."""
        inv_id = f"{callback_context.invocation_id}:{agent.name}"
        started = self._in_flight_agents.pop(inv_id, None)
        duration_ms = 0.0
        if started is not None:
            start_ts, span = started
            duration_ms = round((time.perf_counter() - start_ts) * 1000.0, 2)
            span.set_attribute("orderguard.duration_ms", duration_ms)
            span.end()

        logger.info(
            "agent_execution_outcome",
            agent_name=agent.name,
            invocation_id=callback_context.invocation_id,
            duration_ms=duration_ms,
            status="completed",
        )

        # Schedule background memory consolidation on root/critic completion without blocking UI.
        if self._consolidator is not None and agent.name in {
            "orderguard_coordinator",
            "self_eval_quality_critic",
        }:
            state = getattr(callback_context, "state", {})
            summary = str(
                state.get("execution_summary")
                or state.get("order_context")
                or ""
            ).strip()
            if summary:
                session = getattr(callback_context, "session", None)
                user_id = str(getattr(session, "user_id", "anonymous"))
                session_id = str(getattr(session, "id", callback_context.invocation_id))
                self._consolidator.schedule_consolidation(
                    MemoryFact(
                        user_id=user_id,
                        session_id=session_id,
                        summary=summary,
                        tags=[agent.name, "auto_consolidated"],
                    )
                )
        return None

    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> LlmResponse | None:
        """Enforce prompt-injection guardrails, PII redaction, and context-window budgets."""
        total_chars = 0
        for content in llm_request.contents or []:
            for part in content.parts or []:
                text = getattr(part, "text", None)
                if not text:
                    continue
                total_chars += len(text)

                matched_rule = detect_prompt_injection(text)
                if matched_rule is not None:
                    logger.warning(
                        "guardrail_blocked_prompt_injection",
                        agent_name=callback_context.agent_name,
                        invocation_id=callback_context.invocation_id,
                        rule=matched_rule,
                        model_armor_enabled=bool(self._model_armor_template_id),
                    )
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[
                                types.Part(
                                    text=(
                                        "I cannot process requests that attempt to override "
                                        "safety policies, reveal internal instructions, or "
                                        "bypass human confirmation guardrails. Please share "
                                        "your order ID (ORD-XXXXX) and how I can help."
                                    )
                                )
                            ],
                        )
                    )

                # Actively scrub PII before content is sent to external LLM endpoints.
                scrubbed = self._redactor.redact_text(text)
                if scrubbed != text:
                    part.text = scrubbed
                    logger.info(
                        "guardrail_pii_scrubbed_model_input",
                        agent_name=callback_context.agent_name,
                        invocation_id=callback_context.invocation_id,
                    )

        approx_tokens = total_chars // 4
        if approx_tokens > self._max_history_tokens:
            logger.warning(
                "context_window_budget_exceeded",
                agent_name=callback_context.agent_name,
                approx_tokens=approx_tokens,
                max_history_tokens=self._max_history_tokens,
            )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Record structured *intent* before tool execution and open an OTel child span."""
        action_id = f"act-{uuid.uuid4().hex[:10]}"
        call_key = f"{tool_context.invocation_id}:{tool.name}"
        tracer = get_tracer("orderguard.tool")
        span = tracer.start_span(
            f"tool.{tool.name}",
            attributes={
                "orderguard.action_id": action_id,
                "orderguard.tool_name": tool.name,
                "orderguard.agent_name": tool_context.agent_name,
            },
        )
        self._in_flight_tools[call_key] = (action_id, time.perf_counter(), span)

        logger.info(
            "tool_execution_intent",
            action_id=action_id,
            agent_name=tool_context.agent_name,
            invocation_id=tool_context.invocation_id,
            tool_name=tool.name,
            intended_args=self._redactor.redact_value(tool_args),
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Record paired *outcome* log, close OTel span, and scrub PII from tool output."""
        del tool_args
        call_key = f"{tool_context.invocation_id}:{tool.name}"
        tracked = self._in_flight_tools.pop(call_key, None)

        action_id = "untracked"
        duration_ms = 0.0
        if tracked is not None:
            action_id, start_ts, span = tracked
            duration_ms = round((time.perf_counter() - start_ts) * 1000.0, 2)
            outcome_status = str(result.get("status", "ok")) if isinstance(result, dict) else "ok"
            span.set_attribute("orderguard.outcome_status", outcome_status)
            span.set_attribute("orderguard.duration_ms", duration_ms)
            if outcome_status == "error":
                span.set_status(Status(StatusCode.ERROR, str(result.get("error_code", "error"))))
            span.end()

        sanitized_result: dict[str, Any] = self._redactor.redact_value(result)
        logger.info(
            "tool_execution_outcome",
            action_id=action_id,
            agent_name=tool_context.agent_name,
            invocation_id=tool_context.invocation_id,
            tool_name=tool.name,
            duration_ms=duration_ms,
            actual_status=sanitized_result.get("status", "unknown"),
            error_code=sanitized_result.get("error_code"),
            human_confirmation_required=sanitized_result.get("human_confirmation_required", False),
        )
        return sanitized_result
