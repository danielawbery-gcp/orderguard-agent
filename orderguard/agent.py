"""Multi-agent ADK orchestration with strategic model routing, compaction, and policy plugins.

Architecture topology:
    OrderGuardCoordinator (`gemini-2.5-flash` — intake & delegation)
      └── OrderResolutionPipeline (`SequentialAgent`)
            ├── ParallelContextGatherer (`ParallelAgent`)
            │     ├── OrderHistorySpecialist (`gemini-2.5-flash`)
            │     └── PolicyKnowledgeSpecialist (`gemini-2.5-flash`)
            ├── ResolutionPlanner (`gemini-2.5-pro` — complex reasoning, `output_schema`)
            ├── ActionExecutor (`gemini-2.5-flash` — HITL-gated tools)
            └── SelfEvalQualityCritic (`gemini-2.5-flash` — self-eval guardrail, `output_schema`)
"""

from __future__ import annotations

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.apps import App

from orderguard.config.settings import AgentSettings, get_settings
from orderguard.memory.async_consolidator import AsyncMemoryConsolidator
from orderguard.memory.knowledge_store import get_knowledge_store
from orderguard.memory.session_factory import (
    build_compaction_config,
    build_context_cache_config,
    build_resumability_config,
)
from orderguard.observability.logging import configure_logging
from orderguard.observability.pii_redactor import get_pii_redactor
from orderguard.observability.tracing import configure_tracing
from orderguard.plugins.policy_plugin import AgentOpsPolicyPlugin
from orderguard.prompts.constitution import (
    ACTION_EXECUTOR_INSTRUCTIONS,
    COORDINATOR_INSTRUCTIONS,
    ORDER_HISTORY_SPECIALIST_INSTRUCTIONS,
    POLICY_KNOWLEDGE_SPECIALIST_INSTRUCTIONS,
    RESOLUTION_PLANNER_INSTRUCTIONS,
    SELF_EVAL_CRITIC_INSTRUCTIONS,
)
from orderguard.schemas.agents import ResolutionPlan, SelfEvalVerdict
from orderguard.tools.actions import (
    escalate_compliance_review_tool,
    issue_verified_customer_refund_tool,
)
from orderguard.tools.knowledge import search_refund_policy_knowledge_base
from orderguard.tools.orders import (
    create_critical_incident_ticket,
    lookup_customer_order_history,
)


def build_agent_hierarchy(settings: AgentSettings) -> LlmAgent:
    """Construct the OrderGuard multi-agent graph with explicit Flash/Pro model routing."""
    order_history_specialist = LlmAgent(
        name="order_history_specialist",
        model=settings.fast_model,
        description="Retrieves verified order line items, delivery age, and prior tickets.",
        instruction=ORDER_HISTORY_SPECIALIST_INSTRUCTIONS,
        tools=[lookup_customer_order_history],
        output_key="order_context",
    )

    policy_knowledge_specialist = LlmAgent(
        name="policy_knowledge_specialist",
        model=settings.fast_model,
        description="Retrieves applicable refund, SLA, and compliance policies from SQLite/RAG.",
        instruction=POLICY_KNOWLEDGE_SPECIALIST_INSTRUCTIONS,
        tools=[search_refund_policy_knowledge_base],
        output_key="policy_context",
    )

    parallel_context_gatherer = ParallelAgent(
        name="parallel_context_gatherer",
        description="Concurrently gathers order history and policy rules to minimize latency.",
        sub_agents=[order_history_specialist, policy_knowledge_specialist],
    )

    resolution_planner = LlmAgent(
        name="resolution_planner",
        model=settings.reasoning_model,  # Strategic routing: Gemini Pro for complex planning
        description="Synthesizes order & policy evidence into an auditable ResolutionPlan.",
        instruction=(
            RESOLUTION_PLANNER_INSTRUCTIONS
            + "\n\nOrder evidence:\n{order_context?}\n\nPolicy citations:\n{policy_context?}"
        ),
        output_schema=ResolutionPlan,
        output_key="resolution_plan",
    )

    action_executor = LlmAgent(
        name="action_executor",
        model=settings.fast_model,
        description="Executes verified tickets, HITL refunds, and HITL compliance escalations.",
        instruction=(
            ACTION_EXECUTOR_INSTRUCTIONS
            + "\n\nApproved resolution plan:\n{resolution_plan?}"
        ),
        tools=[
            create_critical_incident_ticket,
            issue_verified_customer_refund_tool,
            escalate_compliance_review_tool,
        ],
        output_key="execution_summary",
    )

    self_eval_quality_critic = LlmAgent(
        name="self_eval_quality_critic",
        model=settings.fast_model,
        description="Self-evaluation guardrail auditing policy compliance, PII safety, and HITL.",
        instruction=(
            SELF_EVAL_CRITIC_INSTRUCTIONS
            + "\n\nResolution plan:\n{resolution_plan?}\n\nExecution summary:\n{execution_summary?}"
        ),
        output_schema=SelfEvalVerdict,
        output_key="self_eval_verdict",
    )

    order_resolution_pipeline = SequentialAgent(
        name="order_resolution_pipeline",
        description=(
            "End-to-end sequential workflow: parallel evidence gathering, Gemini Pro planning, "
            "HITL-guarded action execution, and automated self-eval quality verification."
        ),
        sub_agents=[
            parallel_context_gatherer,
            resolution_planner,
            action_executor,
            self_eval_quality_critic,
        ],
    )

    return LlmAgent(
        name="orderguard_coordinator",
        model=settings.fast_model,  # Fast intake routing on Flash
        description="Front-door coordinator routing simple lookups vs. full resolution pipelines.",
        instruction=COORDINATOR_INSTRUCTIONS,
        tools=[lookup_customer_order_history, search_refund_policy_knowledge_base],
        sub_agents=[order_resolution_pipeline],
    )


def build_app(settings: AgentSettings | None = None) -> App:
    """Build the full ADK `App` wired with compaction, context cache, resumability, and plugins."""
    cfg = settings or get_settings()
    redactor = get_pii_redactor(
        gcp_project_id=cfg.gcp_project_id,
        enable_cloud_dlp=cfg.enable_cloud_dlp,
    )
    configure_logging(level=cfg.log_level, redactor=redactor)
    configure_tracing(
        service_name=cfg.otel_service_name,
        otlp_endpoint=cfg.otel_exporter_otlp_endpoint,
        enable_cloud_trace=cfg.enable_cloud_trace,
        gcp_project_id=cfg.gcp_project_id,
    )

    consolidator = AsyncMemoryConsolidator(
        store=get_knowledge_store(),
        redactor=redactor,
    )
    policy_plugin = AgentOpsPolicyPlugin(
        redactor=redactor,
        consolidator=consolidator,
        max_history_tokens=cfg.max_history_tokens,
        model_armor_template_id=cfg.model_armor_template_id,
    )

    return App(
        name=cfg.app_name,
        root_agent=build_agent_hierarchy(cfg),
        plugins=[policy_plugin],
        events_compaction_config=build_compaction_config(cfg),
        context_cache_config=build_context_cache_config(),
        resumability_config=build_resumability_config(),
    )


# Canonical ADK discovery exports (`adk web`, `adk run orderguard`, `adk eval orderguard ...`)
app = build_app()
root_agent = app.root_agent
