# OrderGuard — Synthetic Multi-Agent Support Operations Assistant (Google ADK)

> **Synthetic Demonstration Notice:** OrderGuard is a 100% synthetic example project for the fictional storefront *Northstar Goods*. It contains zero production data, zero customer information, and zero hardcoded credentials.

## Problem & Solution

**Problem:** E-commerce order and billing support teams spend significant manual effort cross-referencing order history, shipping SLAs, refund eligibility windows, and fraud policies—while facing high operational risk from accidental PII exposure in logs, prompt-injection attempts inside dispute text, and unauthorized high-value payouts.

**Solution:** **OrderGuard** is a production-structured multi-agent system built with the **Google Agent Development Kit (ADK for Python)** that automates end-to-end order triage, policy lookup, resolution planning, incident ticketing, and refund/compliance execution with:

- **Multi-agent orchestration** (`Coordinator` → `SequentialAgent` → `ParallelAgent` + `ResolutionPlanner` + `ActionExecutor` + `SelfEvalQualityCritic`)
- **Strategic model routing** (`gemini-2.5-flash` for low-latency intake/lookups/execution/critic vs. `gemini-2.5-pro` for multi-step resolution planning)
- **Human-in-the-Loop (HITL) stops** (`FunctionTool(..., require_confirmation=...)` + `tool_context.request_confirmation`) on refunds above `$50.00 USD` and all compliance escalations
- **Context compaction, persistent sessions, and non-blocking async memory consolidation**
- **Full AgentOps observability**: `structlog` JSON logs, paired **Intent vs. Outcome** events, OpenTelemetry distributed spans, and active **Cloud DLP + deterministic regex PII redaction**
- **Golden dataset evaluation suite**, GitHub Actions CI, Secret Manager integration, and Terraform IaC

---

## Architecture

```mermaid
flowchart TD
    U["Customer Request"] --> P["AgentOpsPolicyPlugin (BasePlugin)<br/>Prompt-Injection Guardrail · PII Scrubber · OTel Root Span"]
    P --> C["OrderGuardCoordinator<br/>(gemini-2.5-flash)"]
    C --> SEQ["OrderResolutionPipeline (SequentialAgent)"]

    subgraph SEQ["OrderResolutionPipeline (SequentialAgent)"]
        direction TB
        PAR["ParallelContextGatherer (ParallelAgent)"]
        PAR --> OH["OrderHistorySpecialist<br/>(gemini-2.5-flash)"]
        PAR --> PK["PolicyKnowledgeSpecialist<br/>(gemini-2.5-flash)"]
        OH --> PLAN["ResolutionPlanner<br/>(gemini-2.5-pro · output_schema=ResolutionPlan)"]
        PK --> PLAN
        PLAN --> EXEC["ActionExecutor<br/>(gemini-2.5-flash · HITL Tools)"]
        EXEC --> CRITIC["SelfEvalQualityCritic<br/>(gemini-2.5-flash · output_schema=SelfEvalVerdict)"]
    end

    OH -.-> DB[("Persistent SQLite / Vertex Session & Knowledge Store")]
    PK -.-> DB
    EXEC -.-> HITL{"HITL Gate<br/>Refund > $50 or Compliance?"}
    HITL -- Yes --> PAUSE["ADK ToolConfirmation Pause"]
    HITL -- No --> DB
    CRITIC -.-> ASYNC["AsyncMemoryConsolidator<br/>(asyncio.create_task · PII-Scrubbed)"]
    ASYNC -.-> DB
```

---

## Quickstart

### 1. Local Setup (Zero Secrets Required for Offline Tests & Evals)

```bash
git clone https://github.com/danielawbery-gcp/orderguard-agent.git
cd orderguard-agent
cp .env.example .env
uv sync
```

### 2. Run Full Verification Suite (Offline)

```bash
make lint          # ruff check (enforces zero print() in runtime code)
make typecheck     # mypy strict typing
make test          # unit + observability + HITL + golden dataset regression suite
make tf-validate   # terraform fmt -check + terraform validate
```

### 3. Run Interactive ADK Web UI or CLI (Requires Vertex AI or Secret Manager / `GEMINI_API_KEY`)

```bash
# Option A: Interactive ADK Dev UI
uv run adk web .

# Option B: CLI with persistent SQLite session state
uv run orderguard --user-id demo-01 --session-id sess-01 \
  --prompt "My VIP order ORD-10001 arrived water-damaged 4 days ago. Please open an incident ticket and refund $149.99."

# Option C: Live ADK Golden Dataset Evaluation
make eval-live
```

### 4. Provision & Deploy to Google Cloud

```bash
# 1. Provision least-privilege SA, Artifact Registry, Secret Manager, Cloud Run & log metrics
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
terraform -chdir=terraform init
terraform -chdir=terraform plan -var-file=terraform.tfvars
terraform -chdir=terraform apply -var-file=terraform.tfvars

# 2. Deploy using ADK CLI (Cloud Run or Vertex AI Agent Engine)
make deploy-cloud-run
# or
make deploy-agent-engine
```

> **Agent Starter Pack Compatibility:** This repository follows the standard root-importable ADK package convention (`orderguard/agent.py` exporting `app` and `root_agent`) and can be paired with [`agent-starter-pack`](https://github.com/GoogleCloudPlatform/agent-starter-pack) (`uvx agent-starter-pack enhance`) or deployed directly via `adk deploy cloud_run` / `adk deploy agent_engine`.

---

## AgentOps Code Review Matrix (19/19 Traceability)

| Category | Criterion | Implementation Evidence |
| :--- | :--- | :--- |
| **1. Tool & Interface Design** | **Comprehensive Tool Docstrings** | Google-style purpose, usage, parameter, return & recovery docstrings in [`orderguard/tools/orders.py`](orderguard/tools/orders.py), [`orderguard/tools/knowledge.py`](orderguard/tools/knowledge.py), [`orderguard/tools/actions.py`](orderguard/tools/actions.py) |
| | **Descriptive Naming** | Action-specific verb-noun names: `lookup_customer_order_history`, `search_refund_policy_knowledge_base`, `create_critical_incident_ticket`, `issue_verified_customer_refund`, `escalate_compliance_review_case` |
| | **Explicit JSON Schemas** | Strict Pydantic v2 `extra="forbid"` input/output models in [`orderguard/schemas/tools.py`](orderguard/schemas/tools.py) and sub-agent `output_schema` (`ResolutionPlan`, `SelfEvalVerdict`) in [`orderguard/schemas/agents.py`](orderguard/schemas/agents.py) |
| | **Guided Error Handling** | Every tool catches validation and business errors and returns `ToolErrorResponse` with `error_code`, `recovery_instructions`, `suggested_next_tool`, and `retryable` |
| **2. Context & Memory** | **Robust System Instructions** | Explicit operational constitution (identity, safety/privacy invariants, HITL authority, guided recovery, role specs) in [`orderguard/prompts/constitution.py`](orderguard/prompts/constitution.py) |
| | **History Compaction** | ADK `EventsCompactionConfig` (`compaction_interval`, `overlap_size`, `token_threshold`, `event_retention_size`) + `ContextCacheConfig` in [`orderguard/memory/session_factory.py`](orderguard/memory/session_factory.py) wired into `App` in [`orderguard/agent.py`](orderguard/agent.py) |
| | **Persistent Session State** | ADK `DatabaseSessionService` (SQLite/PostgreSQL) + `VertexAiSessionService` switch in [`orderguard/memory/session_factory.py`](orderguard/memory/session_factory.py) and SQLite FTS/cosine knowledge & order database in [`orderguard/memory/knowledge_store.py`](orderguard/memory/knowledge_store.py) |
| | **Async Memory Operations** | Non-blocking `asyncio.create_task` + `asyncio.to_thread` background consolidation in [`orderguard/memory/async_consolidator.py`](orderguard/memory/async_consolidator.py), triggered from `after_agent_callback` |
| **3. Orchestration & Logic** | **Multi-Agent Patterns** | Coordinator (`LlmAgent`) → `SequentialAgent` (`ParallelAgent` context gatherer → Planner → Executor → Critic) in [`orderguard/agent.py`](orderguard/agent.py) |
| | **Strategic Model Routing** | `gemini-2.5-flash` for routing/lookups/execution/self-eval vs. `gemini-2.5-pro` for `ResolutionPlanner` in [`orderguard/config/settings.py`](orderguard/config/settings.py) & [`orderguard/agent.py`](orderguard/agent.py) |
| | **Guardrails & Policy Plugins** | `AgentOpsPolicyPlugin(BasePlugin)` (prompt-injection blocker, Model Armor hook, PII scrubber, token budget check) in [`orderguard/plugins/policy_plugin.py`](orderguard/plugins/policy_plugin.py) + `SelfEvalQualityCritic` |
| | **Human-in-the-Loop Hooks** | `FunctionTool(..., require_confirmation=requires_refund_confirmation)` (`> $50`) and `require_confirmation=True` (compliance), `ResumabilityConfig(is_resumable=True)`, and `tool_context.request_confirmation(...)` in [`orderguard/tools/actions.py`](orderguard/tools/actions.py) |
| **4. Observability & Tracing** | **Structured JSON Logging** | `structlog` JSON renderer in [`orderguard/observability/logging.py`](orderguard/observability/logging.py) with Ruff `T20` banning `print()` in runtime code |
| | **Intent vs. Outcome Capture** | Paired `tool_execution_intent` / `tool_execution_outcome` (linked by `action_id` + `duration_ms`) and `agent_execution_intent` / `agent_execution_outcome` in [`orderguard/plugins/policy_plugin.py`](orderguard/plugins/policy_plugin.py) |
| | **Distributed Tracing** | OpenTelemetry `TracerProvider`, OTLP/Cloud Trace export, linked request/agent/tool/memory spans, and W3C `trace_id`/`span_id` log correlation in [`orderguard/observability/tracing.py`](orderguard/observability/tracing.py) |
| | **PII Redaction** | Google Cloud DLP (`DlpServiceClient.deidentify_content`) + always-on regex scrubber in [`orderguard/observability/pii_redactor.py`](orderguard/observability/pii_redactor.py), applied across logs, model inputs, tool outputs, and memory writes |
| **5. Infrastructure & CI/CD** | **Automated Evaluation Suites** | Native ADK golden dataset [`evals/golden_dataset.evalset.json`](evals/golden_dataset.evalset.json), [`evals/test_config.json`](evals/test_config.json), [`tests/evals/test_agent_evaluation.py`](tests/evals/test_agent_evaluation.py), and [`.github/workflows/ci.yml`](.github/workflows/ci.yml) |
| | **Infrastructure as Code** | Validated Terraform configuration in [`terraform/`](terraform/) (APIs, least-privilege SA, Artifact Registry, Secret Manager, Cloud Run v2, log-based metrics) + `adk deploy` targets in [`Makefile`](Makefile) |
| | **Secure Secret Management** | [`orderguard/config/secrets.py`](orderguard/config/secrets.py) (`SecretManagerServiceClient` + Cloud Run secret env mounts), [`terraform/secrets.tf`](terraform/secrets.tf), [`.env.example`](.env.example), and static secret hygiene tests |
