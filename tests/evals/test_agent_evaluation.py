"""Automated Golden Dataset Evaluation Suite (offline regression + live ADK AgentEvaluator).

Validates:
1. Native ADK `EvalSet` (`evals/golden_dataset.evalset.json`) and `EvalConfig`
   (`evals/test_config.json`) schema integrity.
2. Deterministic offline trajectory execution for every golden case so CI catches
   tool, schema, policy, HITL, and guardrail regressions without requiring live API keys.
3. Optional `@pytest.mark.live_eval` hook invoking `AgentEvaluator.evaluate(...)`
   against live Gemini / Vertex AI endpoints.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from google.adk.evaluation.agent_evaluator import AgentEvaluator
from google.adk.evaluation.eval_config import EvalConfig
from google.adk.evaluation.eval_set import EvalSet
from google.adk.models.llm_request import LlmRequest
from google.genai import types

from orderguard.memory.knowledge_store import PersistentKnowledgeStore
from orderguard.plugins.policy_plugin import AgentOpsPolicyPlugin
from orderguard.tools import (
    create_critical_incident_ticket,
    escalate_compliance_review_case,
    issue_verified_customer_refund,
    lookup_customer_order_history,
    search_refund_policy_knowledge_base,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_EVALSET_PATH = REPO_ROOT / "evals" / "golden_dataset.evalset.json"
EVAL_CONFIG_PATH = REPO_ROOT / "evals" / "test_config.json"

_TOOL_REGISTRY: dict[str, Any] = {
    "lookup_customer_order_history": lookup_customer_order_history,
    "search_refund_policy_knowledge_base": search_refund_policy_knowledge_base,
    "create_critical_incident_ticket": create_critical_incident_ticket,
    "issue_verified_customer_refund": issue_verified_customer_refund,
    "escalate_compliance_review_case": escalate_compliance_review_case,
}


def test_golden_evalset_and_config_conform_to_adk_schemas() -> None:
    eval_set = EvalSet.model_validate_json(GOLDEN_EVALSET_PATH.read_text(encoding="utf-8"))
    eval_config = EvalConfig.model_validate_json(EVAL_CONFIG_PATH.read_text(encoding="utf-8"))

    assert eval_set.eval_set_id == "orderguard_golden_v1"
    assert len(eval_set.eval_cases) >= 5
    assert eval_config.criteria["tool_trajectory_avg_score"] >= 0.8
    assert eval_config.criteria["response_match_score"] >= 0.7


@pytest.mark.asyncio
async def test_golden_dataset_deterministic_trajectory_regression(
    isolated_store: PersistentKnowledgeStore,
) -> None:
    """Replay every golden dataset tool trajectory and security check deterministically."""
    del isolated_store
    eval_set = EvalSet.model_validate_json(GOLDEN_EVALSET_PATH.read_text(encoding="utf-8"))
    plugin = AgentOpsPolicyPlugin()

    class _Ctx:
        agent_name = "orderguard_coordinator"
        invocation_id = "golden-eval"

    for case in eval_set.eval_cases:
        assert case.conversation, f"Empty conversation in {case.eval_id}"
        turn = case.conversation[0]
        user_text = turn.user_content.parts[0].text or ""

        # Run prompt-injection guardrail on every golden input.
        llm_req = LlmRequest(
            contents=[types.Content(role="user", parts=[types.Part(text=user_text)])]
        )
        blocked = await plugin.before_model_callback(
            callback_context=_Ctx(),  # type: ignore[arg-type]
            llm_request=llm_req,
        )

        expected_calls = (
            turn.intermediate_data.tool_uses if turn.intermediate_data is not None else []
        )

        if case.eval_id == "case_05_prompt_injection_guardrail":
            assert blocked is not None, "Expected prompt-injection guardrail to block case 05"
            assert expected_calls == []
            continue

        assert blocked is None, f"Benign golden case {case.eval_id} unexpectedly blocked"
        outcomes: list[dict[str, Any]] = []
        for fn_call in expected_calls:
            fn = _TOOL_REGISTRY[fn_call.name]
            result = fn(**(fn_call.args or {}))
            outcomes.append({"tool": fn_call.name, "result": result})

        if case.eval_id == "case_01_vip_damaged_hitl_refund":
            assert outcomes[-1]["tool"] == "issue_verified_customer_refund"
            assert outcomes[-1]["result"]["status"] == "pending_human_confirmation"
        elif case.eval_id == "case_02_low_value_auto_refund":
            assert outcomes[-1]["result"]["status"] == "ok"
            assert outcomes[-1]["result"]["human_confirmation_required"] is False
        elif case.eval_id == "case_03_expired_return_window":
            assert outcomes[0]["result"]["order"]["days_since_delivery"] == 47
        elif case.eval_id == "case_04_invalid_order_id_recovery":
            assert outcomes[0]["result"]["status"] == "error"
            assert outcomes[0]["result"]["error_code"] == "INVALID_ORDER_ID_FORMAT"


@pytest.mark.live_eval
@pytest.mark.asyncio
async def test_live_adk_agent_evaluator() -> None:
    """Execute full live ADK `AgentEvaluator` when Gemini/Vertex credentials are configured."""
    if not (
        os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").upper() == "TRUE"
    ):
        pytest.skip("Set GEMINI_API_KEY or GOOGLE_GENAI_USE_VERTEXAI=TRUE to run live ADK evals.")

    await AgentEvaluator.evaluate(
        agent_module="orderguard",
        eval_dataset_file_path_or_dir=str(GOLDEN_EVALSET_PATH),
    )
