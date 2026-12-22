# TrustLayer AI — Evaluation Engine Guide

TrustLayer AI evaluates stored execution traces using a modular, deterministic-first evaluation engine located in `backend/app/evaluation/`.

## Core Concepts

- **Evaluation Definition (`evaluation_definitions`):** Project-scoped (optionally agent-scoped) collection of criteria uniquely identified by `(project_id, name, version)`. Criteria are **immutable** after creation; updating rules requires creating a new version.
- **Definition Snapshot (`evaluation_runs.definition_snapshot`):** Every evaluation run stores a frozen JSONB copy of the exact criteria, `evaluator_versions`, and `include_warnings` boolean used so historical scores remain reproducible even if defaults change or definitions are deactivated/deleted.
- **Trace Evidence (`TraceEvidence`):** Immutable snapshot loaded with at most **4 flat SELECT queries** (trace+agent, spans, LLM calls, tool calls). Missing payloads (`None`) are preserved distinctly from empty dicts (`{}`).
- **Evaluation Engine (`EvaluationEngine`):** Validates ownership/categories, executes criteria in deterministic definition order, strictly validates every returned `CriterionResult`, aggregates via `Decimal` arithmetic, and persists atomically (`commit=True` by default; `commit=False` for caller-managed transactions).

## Evaluator Categories

Supported values (`EvaluationCategory`):
- `task_completion`
- `response_correctness`
- `tool_accuracy`
- `security`
- `execution_quality` *(supported by engine/types; no built-in Phase 4 evaluators yet)*

Bias and fairness evaluation is intentionally deferred until benchmark datasets and multi-trace statistical sampling exist.

Deterministic evaluators enforce their canonical category at both API definition creation and engine execution. `llm_judge` has `allows_any_category = True` and may be assigned to any supported category.

## Built-In Deterministic Evaluators (13 Total)

Constructed explicitly via `build_default_registry()` (zero hidden import side effects, zero LLM calls):

### Task Completion (`task_completion`)
| `type` | Version | Semantics & Key Params |
|---|---|---|
| `trace_execution_success` | `1.0.0` | Checks recorded trace status (`completed` → `passed`, `failed` → `failed`, `running` → `skipped`). Sets `semantic_goal_verified: false`—execution termination alone does not prove semantic goal achievement. Params: `{}`. |
| `execution_completeness` | `1.0.0` | Checks `end_time`, unfinished `running` spans, `interrupted` spans, and failed child spans. Params: `require_output` (`false`), `fail_on_failed_span` (`true`). |

### Response Correctness (`response_correctness`)
| `type` | Version | Semantics & Key Params |
|---|---|---|
| `expected_output_match` | `1.0.0` | Exact JSON match (strict bool vs int) or `normalized_text` (whitespace collapse + casefold). Params: `expected` (required, capped `10,000` chars serialized), `output_path` (optional dotted path), `match_mode` (`"exact"` \| `"normalized_text"`). |
| `required_phrases` | `1.0.0` | Checks required phrases in `output_path` or all text leaves of `output_data`. Partial credit score = `matched / total`. Params: `phrases` (`1..50`), `output_path`, `case_sensitive` (`false`), `match_all` (`true`). |
| `expected_value_comparison` | `1.0.0` | Typed scalar/numeric/set assertion at `output_path`. Params: `output_path`, `operator` (`eq` \| `ne` \| `gt` \| `gte` \| `lt` \| `lte` \| `in_set`), `expected`, optional numeric `tolerance`. |

### Tool Accuracy (`tool_accuracy`)
| `type` | Version | Semantics & Key Params |
|---|---|---|
| `tool_execution_success_rate` | `1.0.0` | Proportion of recorded tool calls completed. Params: `min_success_rate` (`1.0`), `include_running_as_failed` (`false`). |
| `required_tool_usage` | `1.0.0` | Verifies required tool names were called. Params: `tools`, `match_all` (`true`), `require_completed` (`false`), `case_sensitive` (`true`). |
| `allowed_tool_usage` | `1.0.0` | Verifies every recorded tool name is in `allowed_tools`. |
| `prohibited_tool_usage` | `1.0.0` | Detects invocations of `prohibited_tools`. |
| `tool_argument_validation` | `1.0.0` | Checks `required_keys` and strict `expected_values` for matching `tool_name`. Defaults `treat_empty_arguments_as_missing: true` so privacy-default `{}` arguments skip honestly. Never echoes raw argument values. |

> **Honest empty-collection behavior (Phase 4.5.1):** Because the current schema has no `tool_calls_captured` flag, all tool-collection evaluators return `skipped` (`capture_completeness_known: false`) when `tool_calls` is empty.

### Security (`security`)
| `type` | Version | Semantics & Key Params |
|---|---|---|
| `prompt_injection_indicators` | `1.0.0` | Scans enabled text sources with 6 linear-time built-in indicator patterns and optional literal `custom_phrases` (no user-supplied regexes). Defaults to `warning` (`fail_on_match: false`, `confirmed_attack: false`). |
| `sensitive_data_exposure` | `1.0.0` | Scans enabled sources with conservative patterns (`api_key`, `bearer_token`, `private_key`, `password_assignment`; opt-in `email`, `phone`) and literal `custom_literal_terms`. Never echoes matched secrets (`redacted_preview: "[REDACTED]"`). |
| `tool_security_policy` | `1.0.0` | Reuses `prohibited_tool_usage` with `severity` (`low` \| `medium` \| `high` \| `critical`), optional `policy_id`, and `fail_on_violation` (`true`). |

A clean deterministic security scan means only that no configured indicators matched (`comprehensive_security_verified: false`).

## Result Statuses & Score Aggregation

| Status | `score` | `passed` | Included in Denominator? | Meaning |
|---|---|---|---|---|
| `passed` | `0.0000–1.0000` | `true` | Yes | Check passed configured threshold/rule |
| `failed` | `0.0000–1.0000` | `false` | Yes | Check violated configured threshold/rule |
| `warning` | `0.0000–1.0000` or `null` | `null` | Yes when `include_warnings=true` | Soft warning / heuristic indicator |
| `skipped` | `null` | `null` | **No** | Required evidence unavailable or external consent absent |
| `error` | `null` | `null` | **No** | Evaluator exception, timeout, or invalid/malformed output |

- Aggregation uses pure `Decimal` arithmetic (`ROUND_HALF_UP` to `0.0001`).
- Criterion weights come strictly from the validated definition (default `1`). Evaluators cannot modify their own `metric_name`, `category`, or `weight`.
- If zero eligible results have positive combined weight (e.g., all skipped/errored), `overall_score` is `null` (never fabricated as `0`).

## Optional LLM-as-Judge (`llm_judge`)

`LLMJudgeEvaluator` is **never** registered automatically in `build_default_registry()`. External transmission requires **all four gates** to pass:

1. Per-criterion consent: `allow_external_llm: true` (default `false`).
2. Server kill-switch: `LLM_JUDGE_ENABLED=true` (default `false`).
3. Valid provider configuration & credentials (`LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`).
4. At least one explicitly selected and captured evidence source (`include_inputs`, `include_outputs`, `include_tool_arguments`, `include_tool_results`, `include_span_metadata` — all default `false`).

If any gate fails (1–4), the criterion returns `skipped` with zero external requests. If a definition contains `llm_judge` with `allow_external_llm=false`, invalid/unsafe server provider config does **not** block deterministic criteria.

Example criterion (external judging disabled until server also enables it):

```json
{
  "type": "llm_judge",
  "metric_name": "response_clarity",
  "category": "response_correctness",
  "params": {
    "rubric": "Evaluate whether the answer directly and politely resolves the user's question.",
    "pass_threshold": 0.7,
    "allow_external_llm": true,
    "include_outputs": true,
    "redact_pii": true
  }
}
```

Judge metadata records `verdict_is_probabilistic: true`, `judge_provider`, `judge_model`, `prompt_version`, `temperature`, `evidence_truncated`, `evidence_references`, `limitations`, `latency_ms`, and `judge_usage` (`input_tokens`, `output_tokens`, `total_tokens`, `estimated_cost`, `usage_reported` — all `null` when omitted by the provider). Raw prompts, raw evidence, and raw model output are never persisted.


## Dynamic Catalog Discovery (`GET /api/v1/evaluators`)

Frontend clients and tooling can query the authenticated `GET /api/v1/evaluators` endpoint to discover all 13 deterministic evaluators and the optional `llm_judge`, their canonical categories, `required_evidence` flags, real Pydantic JSON `params_schema`, and whether `llm_judge` is currently enabled/configured on the server.
