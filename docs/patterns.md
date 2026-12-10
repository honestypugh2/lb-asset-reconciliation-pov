# Rules-first hybrid: component responsibilities

**Rules decide. Foundry assists. People verify.** The engine determines flags
from explicit rules. The primary Foundry policy-agent path supplies guarded
advisory decisions; evaluation and human verification complete the quality loop.
Other providers and exploratory utilities are separate selectable capabilities,
not proof that all paths executed in one run.
Nothing writes to ServiceNow or SentinelOne.

See [architecture and draw.io diagrams](./architecture.md) for data flows and trust
boundaries. This page is the implementation-to-responsibility reference.

For Azure-style views of each project solution and the proposed AI Gateway,
see [solution patterns and alternatives](./solution-patterns.md) and the
[editable nine-page draw.io atlas](./diagrams/solution-patterns.drawio).
Those views distinguish implemented components from optional demos and
unimplemented alternatives; they are not live-execution evidence.

```text
CSV snapshot folders + rules + optional YAML checks
  -> input contracts
  -> normalization and serial matching
  -> deterministic reports and data-quality checks
  -> specification gate
  -> Excel + CSV + run manifest
                    |
                    +-> Foundry policy-agent assistance -> evaluation -> human verification
                    +-> separate provider/aggregate/analyst experiments, if authorized
```

| Component | Implementation | Role |
|---|---|---|
| Engine | `src/lbrecon/` | Read-only local reconciliation |
| Extra checks | `src/lbrecon/checks.py` | Validated YAML rule, comparison, and presence checks |
| Summary | `foundry/summarize.py` | Briefing from aggregate counts |
| Triage | `foundry/triage.py` | Validated advisory actions for ambiguous rows |
| Agent Service hybrid | `foundry/agent_hybrid.py` | Versioned tool-free prompt agent, batched policy-grounded suggestions and required metadata-only tracing |
| Evaluation | `foundry/evaluate.py` | Agreement with a reviewed known-answer sample |
| Analyst agent | `foundry/analyst_agent.py` | Optional Code Interpreter demo over approved result files |
| Review workflow | `workflows/review_workflow.py` | Human approval of Report 4 or hash-validated tagged AI suggestions |
| Historical AI review | `foundry/ai_review.py` | Aggregate-grounded requirement review; separate advisory findings |
| Provider comparison | `foundry/compare_providers.py` | Manifest-validated model samples, coverage, latency and reviewed truth |
| Review companions | `src/lbrecon/review_edition.py` | Run-derived Excel/HTML interpretation; never replaces required reports |
| Infrastructure | `infra/` | Optional Foundry, model deployments, monitoring, and role assignments |

The presence of code or infrastructure templates does not establish live deployment,
customer approval, or production readiness. The agent and workflow are demonstrations,
not source-system update integrations.

The customer's asks are retained as generic requirement IDs in
`src/lbrecon/requirements.py` and documented in [requirements](./requirements.md).
AI evidence citations refer to those IDs; AI cannot mark unresolved policy choices
as approved or change the standard column specification.

## Data boundaries

| Component | Data used remotely |
|---|---|
| Engine and YAML checks | None |
| Summary | Aggregate counts only |
| Triage | Pseudonymized row evidence; cloud use requires approval and `--allow-row-data` |
| Evaluation | None; legacy `--log-to-foundry` fails explicitly without uploading |
| Analyst agent | Approved report CSVs, or summary only with `--summary-only` |

`foundry/llm.py` supports cloud Foundry, Foundry Local, and Ollama.
Configure the provider in private `.env`. Local providers still require their own
running inference service; the core engine requires no model service.

See [Foundry components](../foundry/README.md), [operations](./operations.md),
and [reconciliation rules](./rules.md).
