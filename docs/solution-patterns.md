# Solution patterns and alternatives

The broader [reference design](./reference-design.md#patterns-and-alternatives)
preserves the baseline and seven original alternatives (R/A-G), including
Copilot Studio, scheduled deltas, Fabric IQ and financial document extraction.
Its five-lane overview and five workflows are separate from the implementation
detail views below. Future design does not imply working integrations.

Start with the concise pattern cards and capability tables in the
[reference design](./reference-design.md#patterns-and-alternatives).
Detailed implementation diagrams are linked below instead of displayed as
large inline illustrations. Their [editable nine-page atlas](./diagrams/solution-patterns.drawio)
remains available for engineering detail.

**Primary Foundry solution:** the existing policy-triage prompt agent, executed by
[agent_hybrid.py](../foundry/agent_hybrid.py), is the hybrid solution—not the
Code Interpreter example. It uses no Code Interpreter, knowledge index or tools.
The [evaluation runner](../foundry/evaluate_agent.py) supports local, managed
Foundry, explicit local fallback and combined scoring of its saved decisions.
Implemented adapters do not establish that a live managed evaluation has run.
Decision application scoring and an LLM evaluation judge remain separate
capabilities; see the [remaining roadmap](./foundry-completion-plan.md).

## Choose a solution

### Recommendation: rules first, then Foundry assistance

**Rules decide. Foundry assists. People verify.** An earlier Ollama experiment
does not change that separation: Ollama and Foundry are assistance backends,
not replacements for confirmed policy or independent ownership evidence.

Keep export parsing, normalization, joins, policy checks and fixed reports in
the deterministic engine. Use the existing Foundry policy agent to suggest
review actions and explain selected exceptions; local safeguards and people
remain in control. This preserves reproducibility without paying model costs
or transmitting records for comparisons that ordinary code can perform exactly.

Foundry could later orchestrate the entire workflow by invoking the engine as
a controlled tool. That would not make every step an LLM task. This orchestration
is a future design, not the current tool-free agent's capability.
Do not replace working rules with model reasoning without a demonstrated benefit.
Compare Ollama and Foundry on equivalent frozen evidence and independently
reviewed labels; model agreement alone does not establish correctness.

| View | Status in this repository | Appropriate use |
|---|---|---|
| [01 Rules-only](#01-rules-only) | Implemented offline engine | Authoritative deterministic reports; no AI required |
| [02 Foundry Local](#02-foundry-local) | Implemented adapter; running compatible service required | Same-device advisory inference |
| [03 Ollama](#03-ollama) | Implemented adapter; running service required | Alternative local model/runtime |
| [04 Direct Foundry](#04-direct-foundry) | Implemented cloud client; approval required | Approved cloud inference without a gateway |
| [Policy-agent Foundry hybrid](#policy-agent-foundry-hybrid-and-evaluations) | Implemented versioned prompt-agent runner and evaluation adapters | Primary Foundry solution; evaluate retained agent output without creating another agent |
| [05 Aggregate AI review](#05-aggregate-ai-review) | Implemented optional advisory review | Requirement-cited explanation without sending row evidence |
| [06 Provider comparison](#06-provider-comparison) | Implemented local comparison | Compare matching samples across providers and models |
| [07 Human workflow](#07-human-workflow) | Implemented local Agent Framework workflow | Request/resume reviewer decisions |
| [08 Code Interpreter example](#08-analyst-agent) | Source example only; not the existing policy agent, no deployment claimed | Separate exploratory design, not required for this solution |
| [09 AI Gateway](#09-ai-gateway-alternative) | Proposed; no client integration or infrastructure here | Future centralized enterprise AI governance |

All views preserve the [requirements](./requirements.md), fixed report columns,
and the read-only engine. No model, agent, workflow or gateway writes to source
systems. Infrastructure approval is not approval for inference, uploads or telemetry.
Implementation status is not evidence of successful live execution.

The primary [Agent Service hybrid](./hybrid-agent.md) is not
depicted as another direct Chat Completions call in these nine views. It uses
a versioned, tool-free prompt agent with independent batches, local policy
enforcement and required custom metadata spans. See its tracing contract for
the distinction between Application Insights ingestion and a verified native
Foundry agent/model trace tree.
Its editable topology and execution steps are now included in the
[review architecture atlas](./diagrams/review-architecture.drawio), alongside
the rules/lifecycle and human-review flows. See the
[architecture guide](./architecture.md#interactive-private-presentations) for
offline interactive HTML generation from those same diagram components.

## Policy-agent Foundry hybrid and evaluations

The existing versioned policy agent supplies advisory decisions from independent,
row-tokenized structured evidence. The deterministic reports remain authoritative;
local safeguards run before Asset Management review. "AI optional" means the core
can run without inference; it must not label AI as optional *inside* the chosen
Foundry hybrid. Within that solution, Agent Service is an implemented component.

The [editable evaluation workflow](./diagrams/agent-evaluation.drawio) adds
evaluation as a separate stage after saved, locally guarded decisions:

1. Freeze the saved agent output, prompt/model/version and report hashes.
2. Obtain independently reviewed expected actions/users. Neither the agent nor
   an LLM judge creates its own ownership answer key.
3. Join labels locally; reject duplicate serial keys and mismatched report/result
   hashes. Replace user identifiers with fresh row-local tokens.
4. Choose one of the four explicit evaluation modes below.
5. Inspect failures, missing records, abstentions, guardrail interventions,
   precision and coverage; people decide whether changes are justified.

| Mode | Local evaluation | Managed Foundry evaluation | Failure behavior |
|---|---|---|---|
| `local`—standalone option | Runs without network/client creation | Not requested | Local failure stops the command |
| `foundry` | Not run | Required | Remote failure stops the command |
| `fallback` | Runs only after an eligible remote availability failure | Attempted first | Explicit `local_fallback`, warning and exit 2; never managed success |
| `both`—in conjunction | Runs on the same frozen labeled decisions | Required | Local results retained, but combined run fails if Foundry fails |

Managed scoring uses the Foundry project Evals API with precomputed inline
records and deterministic `string_check` graders for exact action and full
decision agreement. It **does not rerun or recreate the agent**, invoke an LLM
judge, upload raw CSVs, or require another inference deployment. Submitted
labels/decisions are still sensitive pseudonymized data and require
`--allow-cloud`. Eval/run IDs and service results are persisted privately.
Managed resource retention must be managed separately; nothing is silently deleted.

Fallback covers transport failures, HTTP 429 and server errors only. Invalid
labels, authentication/authorization failures, unsupported evaluators and
failed/canceled grading never become local success. Pending runs retain their
IDs for follow-up and are not resubmitted automatically.

```bash
# Repository root; use the ORIGINAL run and tag that own the saved agent output.
uv run python -m foundry.evaluate_agent --run-dir output/<original-run> \
  --tag <agent-tag> --truth data/truth/agent_review.csv --mode local

# After separate authorization to submit pseudonymized reviewed decisions:
uv run --env-file .env.azure python -m foundry.evaluate_agent \
  --run-dir output/<original-run> --tag <agent-tag> \
  --truth data/truth/agent_review.csv --mode both --allow-cloud
# Replace "both" with "foundry" or "fallback" for the other explicit modes.
```

Truth columns are `serial_number,expected_action,expected_user_id`.
Only `SUGGEST_OBSERVED_USER` has a nonblank expected user; other actions require
that field blank. The evaluator scores final **guarded** decisions, not raw
model proposals. Missing/error predictions count against overall action/decision
agreement. Suggestion precision is reported separately from suggestion rate.
The engine evaluator ([evaluate.py](../foundry/evaluate.py)) remains a different
local tool for deterministic engine suggestions/flag families.

Exact matches establish agreement with the reviewed sample, not fleet ownership
accuracy, rationale quality or prompt safety. LLM-as-judge criteria, agent-target
reevaluation and continuous monitoring require separately approved datasets,
rubrics and runs; this adapter does not pretend to implement those.

## 01 Rules-only

[Optional detailed diagram](./diagrams/previews/01-rules-only.svg).

Exports and effective rules feed the [engine](../src/lbrecon/cli.py). Contracts,
normalization, matching, data-quality findings and optional YAML checks precede
the specification gate. A passing standard run produces Excel, CSV, manifest
and snapshot evidence; optional [review companions](../src/lbrecon/review_edition.py)
remain separate. Asset Management verifies every proposed action.

Missing required columns or strict specification failure stops the run. An
explicit `--no-strict` diagnostic override does not turn a failed specification
into verified output. The [Polars pilot](../src/lbrecon/checks_polars.py) affects
optional checks only, not the standard report engine.

## 02 Foundry Local

[Optional detailed diagram](./diagrams/previews/02-foundry-local.svg).

[Triage](../foundry/triage.py) selects exceptions from an existing run, builds
snapshot evidence and tokenizes users before calling the already-running local
service. The local guard validates actions and observed users, then writes
tagged advisory output for human verification. Serial/device names are omitted
from the prompt; mappings remain private.

This repository uses a supported OpenAI-compatible endpoint. Native SDK
installation alone does not establish that interface, and this integration does
not start the runtime or acquire models. See [provider operations](./operations.md).

## 03 Ollama

[Optional detailed diagram](./diagrams/previews/03-ollama.svg).

Ollama is an alternative served-model endpoint behind the same
[model-client abstraction](../foundry/llm.py). The rules, selected evidence,
privacy transformation and guardrails do not change. Endpoint validation, not
the provider label, establishes locality. The engine requires neither local
runtime. Invalid replies and transport errors remain explicit review outcomes.

## 04 Direct Foundry

[Optional detailed diagram](./diagrams/previews/04-foundry-cloud.svg).

The engine, private exports, user-token mapping, validation and review remain on
the approved device. Only approved pseudonymized evidence crosses the cloud
boundary. Entra authentication and the scoped Foundry User role authorize access
to an approved model deployment; cloud row execution also requires approval and
`--allow-row-data`.

[Infrastructure](../infra/main.bicep) supports the Foundry account/project/models
and optional monitoring, not a hosted reconciliation application. Direct
inference is the simplest supported cloud topology; it does not require APIM.

## 05 Aggregate AI review

[Optional detailed diagram](./diagrams/previews/05-aggregate-review.svg).

[Historical AI review](../foundry/ai_review.py) allowlists Summary counts and
manifest booleans/counts. Source rows, filenames, snapshot labels and private
rules do not enter this prompt. The selected local or approved cloud model
returns advisory findings checked against supplied evidence and the immutable
REQ-01 to REQ-16 registry. Failure produces failed provenance, not a successful
review.

The provider box represents alternatives, not a cloud hop when a local model
is selected. Citation validation is not proof of correctness, per-device
ownership, or approved policy. Optional Azure Monitor integration emits fixed
status strings only and is off by default; it is not automatic prompt tracing.

## 06 Provider comparison

[Optional detailed diagram](./diagrams/previews/06-provider-comparison.svg).

Run providers separately against the same frozen sample, privacy configuration
and prompt. [Comparison](../foundry/compare_providers.py) checks input/result
provenance before reporting coverage, failures, guardrails, action/user agreement
and latency. Reviewed private truth is required for precision.

The provider box is a logical set of independent runs, not a new hosted service
or automatic failover. Agreement is not correctness. Different model outputs,
hardware and call failures must not be concealed by successful-looking metrics.

## 07 Human workflow

[Optional detailed diagram](./diagrams/previews/07-human-workflow.svg).

The [Agent Framework workflow](../workflows/review_workflow.py) reads Report 4
or hash-validated tagged triage, requests a console decision, and resumes with
approve/reject/edit. It writes isolated private decision and hand-off CSVs.
KEEP uses the latest actual ALM evidence, including blanks; blank proposals
cannot be approved.

Agent Framework is a local library here, not Foundry Agent Service, a deployed
agent, or an autonomous multi-agent orchestration. This review workflow itself
requires no model call. The security-pinned dependency baseline remains unchanged.

## 08 Analyst agent

[Optional detailed diagram](./diagrams/previews/08-analyst-agent.svg).

**Source example only—not a deployed component of the primary solution.**
The [analyst example](../foundry/analyst_agent.py) would use Foundry
agent versions, Responses and Code Interpreter over approved result files.
Summary-only and row uploads have distinct approvals. Tool network policy is
disabled, and cleanup callbacks cover temporary uploads, responses and agent
versions, including partial failures. Its presence in the repository does not
mean an operator created or deployed it. The existing policy agent does not
use this file or Code Interpreter. Do not select this example to evaluate that
agent; use the evaluation runner above.

This is more capable and more expensive than a bounded model call, with a
wider data boundary. It does not replace deterministic validation or certify
customer findings. Platform container retention still applies; local cleanup
is not a guarantee that all cloud copies immediately disappear.

## 09 AI Gateway alternative

[Optional detailed diagram](./diagrams/previews/09-ai-gateway.svg).

**Proposed only.** API Management could front approved Foundry backends with
authentication, token/rate limits, backend routing and managed-identity access.
Tokenization must still happen locally, and existing response guards, evidence
provenance and human decisions must remain intact.

Adoption requires client endpoint/authentication changes, gateway policies,
new IaC, appropriate RBAC, cost review, tests and explicit deployment approval.
It is not implemented by switching the current provider setting. No gateway,
gateway identity or gateway policy is provisioned by this repository.

For controlled model comparison, disable semantic caching and fix the selected
backend; automatic routing, retries or cache hits can otherwise confound results.
Keep prompt/body logging off. Validate policy and tier support before adopting
features: the unified model API is a preview capability, and gateway features
vary by service tier. Do not expose a device-local model to the cloud merely
to fit this topology.

## Recommendation

Use the deterministic reports as the baseline and the policy-agent hybrid as the
primary Foundry solution. Add reviewed evaluation using the explicitly selected
local, managed, fallback or combined path, retaining human verification.
Local/direct-cloud inference and aggregate review remain separate alternatives.
Do not represent the undeployed Code Interpreter source example as the existing
Foundry agent. Adopt a gateway
only when centralized governance justifies its added infrastructure and cost.

General multi-agent sequential/concurrent/group-chat/handoff/magentic designs are
not part of these nine project views. The Architecture Center guidance recommends
the lowest complexity that meets the requirements; this project does not need
multi-agent orchestration to produce its required workbook.

## Design references

- [Azure Architecture Center](https://learn.microsoft.com/en-us/azure/architecture/browse/):
  presentation and solution-selection conventions.
- [AI agent orchestration patterns](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/ai-agent-design-patterns):
  direct calls versus agents and orchestration.
- [Foundry Local overview](https://learn.microsoft.com/en-us/azure/foundry-local/what-is-foundry-local):
  on-device inference; not a guarantee of this adapter's runtime compatibility.
- [Agent Framework overview](https://learn.microsoft.com/en-us/agent-framework/overview/):
  library, workflow and provider distinctions.
- [API Management AI gateway capabilities](https://learn.microsoft.com/en-us/azure/api-management/genai-gateway-capabilities)
  and [AI Gateway Labs](https://azure-samples.github.io/AI-Gateway/):
  governance alternatives, not functionality already implemented here.
- [Azure architecture icons](https://learn.microsoft.com/en-us/azure/architecture/icons/)
  and the [draw.io icon library](https://github.com/jgraph/drawio/tree/dev/src/main/webapp/img/lib):
  Microsoft service artwork used for architecture illustrations; no Microsoft
  endorsement is implied. Other pictograms are original generic artwork.
