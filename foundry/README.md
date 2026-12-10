# Foundry assistance: component and command reference

**Rules decide. Foundry assists. People verify.**

This repository implements a rules-first, Foundry-assisted reconciliation
solution. The existing policy-agent hybrid is its primary Foundry path.
Rules produce the authoritative reports, Foundry supplies guarded advisory
decisions, and Asset Management verifies every proposed change.

The **rules-engine component** (`src/lbrecon`) is deterministic, network-free
and independently runnable. The **whole hybrid solution is not offline**:
approved agent execution and managed evaluation communicate with Foundry.
This separation prevents model output from silently changing deterministic
flags or writing to ServiceNow/SentinelOne; it does not make Foundry hypothetical.
For provisioning boundaries, data preparation, the versioned prompt, model
response, local safeguards and evaluation usage, start with the
[current-state Foundry walkthrough](../docs/hybrid-agent.md).
This page is the command/reference catalog. Optional dependencies let the engine
run independently; they do not imply that an existing tested Foundry hybrid is
only a future design.

| Component | Script | Data boundary |
|---|---|---|
| Summary | `summarize.py` | Aggregate counts only |
| Historical AI review | `ai_review.py` | Allowlisted Summary counts and manifest booleans/counts only; explicit execution |
| Triage | `triage.py` | Pseudonymized evidence; cloud use requires approval and `--allow-row-data` |
| Policy-grounded Agent Service hybrid | `agent_hybrid.py` | Token-only independent batches, approved policy safeguards, required metadata-only tracing; `--allow-row-data` required |
| Evaluation | `evaluate.py` | Local deterministic scoring only; legacy `--log-to-foundry` fails before reading/uploading |
| Saved policy-agent evaluation | `evaluate_agent.py` | Local, Foundry Evals, explicit fallback or both; managed submission requires `--allow-cloud`; no new agent/inference |
| Retained Code Interpreter example—not used in historical results | `analyst_agent.py` | Separate execution/upload approval required; not the existing policy agent |

`settings.py` loads private settings only when explicitly constructing a client.
Imports and deterministic runs do not invoke models or configure telemetry.
The [evaluation modes and truth contract](../docs/solution-patterns.md#policy-agent-foundry-hybrid-and-evaluations)
describe how to evaluate the existing policy agent. The Code Interpreter file is
a retained source example—not evidence of a second deployed agent or a component
that ran in the historical hybrid.
The direct-provider adapter defaults to a local provider; that default is not
the selection for the separate policy-agent hybrid. Entra ID authentication is used for
cloud Foundry. No model downloads, service startup, deployment or live validation
are performed automatically.

## Setup and use

Run the model/workflow helpers from the repository root with `python -m foundry.<module>`
or the documented Make targets. They are repository tools, not part of the core
wheel's CLI surface; the core wheel remains independently usable outside a checkout.
Direct `python foundry/<script>.py` execution is not the supported import contract.

`make setup` installs optional extras. For cloud resources, follow
[optional provider operations](../docs/operations.md) only after obtaining authorization
and estimating costs. For local inference, start a model service and configure its
provider and endpoint in private `.env`.

Foundry Local SDK 2.5 uses native `FoundryLocalManager.initialize(Configuration)`
and sessions, not the removed `foundry_local.FoundryLocalManager(alias)` API.
This bounded integration deliberately uses an **already-running, supported
OpenAI-compatible endpoint** rather than starting native models. Set
`FOUNDRY_LOCAL_ENDPOINT` including the service's API path and
`FOUNDRY_LOCAL_MODEL` to its served model ID. If the selected native runtime does
not expose that interface, use its supported server or choose Ollama; no
compatibility with legacy endpoints is assumed. Ollama uses
`OLLAMA_BASE_URL` (default `http://localhost:11434/v1`) and `OLLAMA_MODEL`.

Locality requires a loopback endpoint, not a provider label. An explicitly
approved same-device Windows/WSL host may be configured with
`TRUSTED_LOCAL_HOSTS='["host.internal"]'`; approving a remote host does **not**
make it device-local. Keep this trust configuration private and verify it.
Cloud deployment names are user-selected existing deployments; no model router,
decision model or local model is claimed available. `--model` takes precedence;
cloud triage otherwise uses `TRIAGE_MODEL_DEPLOYMENT`, then
`AZURE_AI_MODEL_DEPLOYMENT`. Different models may reject JSON output or token
limits; failures are explicit, never converted into successful reviews.

## Explicit one-time historical AI review

The deterministic review companion is separate from this optional model review.
From an existing exported run:

```bash
python -m foundry.ai_review --run-dir output/synthetic-run \
  --provider ollama --model local-served-model --tag historical
# Only after approval to send aggregate evidence to an existing cloud deployment:
python -m foundry.ai_review --run-dir output/synthetic-run \
  --provider foundry --model approved-deployment --allow-cloud
```

Review reads only `csv/Summary.csv` and `run_manifest.json`. It does not read
source rows, input filenames, snapshot labels, private rules, or row-level
`report_evidence.json` into the prompt. Unknown/custom Summary metric titles are
excluded; allowlisted counts must be nonnegative integers. Report counts and
specification/read-only booleans from the manifest are allowed. Inputs are
bounded to two megabytes each; output to 100,000 characters and 32 findings;
model calls have a 120-second timeout, one transport retry and an 8,192-token
completion limit. A transport retry does not imply deterministic model output.

Typed JSON covers Reports 1, 2, 3, missing relationships and data quality, with
an assessment for every immutable `REQ-01`–`REQ-16` requirement. Each finding
cites exact supplied metric names and values. Unknown evidence, fabricated
requirement references, missing coverage, invalid JSON, refused/incomplete
responses and model failures fail closed. Arbitrary model prose still requires
human review: citation validation is not proof of correctness or entailment.

Every invocation writes to a distinct
`output/<run>/ai_review/<provider-model-tag-unique>/` directory. Successful output
is `ai_review.json`, always advisory. `provenance.json` records input hashes,
prompt hash, provider/model/tag and status. Failure writes only failed
provenance, not a success-shaped review. Original reports are never overwritten.
No per-device correctness, ownership, live Azure/customer findings, cross-run change
or approved policy can be established from one historical aggregate run.

Requirements include assignment/presence/lifecycle, exact reports, independent
status/substatus, compact histories, mismatch pairs and manual verification.
`REQ-14` requires confirmation of configured status/substatus expectations against
approved export vocabulary, `REQ-15` preserves observed-login versus every-required-period matching policy,
and `REQ-16` preserves unapproved CI equivalence policy. Counts cannot resolve
these ambiguities; the model must retain `policy_unresolved`.

## Workflow, analyst demo and telemetry

See the [tracing contract](../docs/hybrid-agent.md#tracing-and-performance) for the
Agent Service path. Custom metadata span ingestion does not verify a native
Foundry agent/model trace tree or response-level correlation.

The console review workflow uses the installed Agent Framework 1.26.0 unified
`Workflow.run(..., stream=True)` events and `run(responses=..., stream=True)`
resume API. Keep the exact framework/core dependency hold. It reads the fixed
proposed-assignment fields `serial_number`, `suggested user id`, and `basis`.
Only `approve`, `reject`, or `edit:<nonblank-user-id>` are accepted; invalid
answers re-prompt. Decisions and approved/edit hand-offs go to isolated
`review/<unique>/` CSVs, never source systems. Human approval is not permission
for automated updates.
Use `make hybrid-review RUN_ID=review TAG=<triage-tag> ROWS=50` to review the
actual tagged AI output instead of deterministic Report 4 proposals. Input report
and result hashes are checked before review. KEEP decisions use latest actual ALM
assignment evidence, including genuine blank values; they never resurrect an older
nonblank assignment.

The cloud analyst uses Projects 2.11 agent versions, OpenAI files, Code
Interpreter with disabled network policy, and the Responses API. It requires
explicit cloud/row approval before any upload. Temporary uploaded files,
response and agent version receive cleanup callbacks, including partial-failure
paths; service containers/retention remain subject to the platform's policies.
These API paths are inspected locally, not evidence of a successful live demo.

The [Agent Service hybrid](../docs/hybrid-agent.md) requires metadata-only
Application Insights tracing by default; it does not change baseline behavior.
For aggregate historical review, telemetry is off by default. `--telemetry --allow-cloud` explicitly opts the
historical review into `configure_azure_monitor` using
`APPLICATIONINSIGHTS_CONNECTION_STRING`. It logs only fixed started/failed/
advisory status strings through a dedicated logger. Automatic HTTP/SDK
instrumentation, tracing, metrics, live metrics, performance counters and
offline storage are disabled; no row IDs, prompt contents or exception text
are emitted by this integration. The optional dependency requires
`azure-monitor-opentelemetry>=1.8.12,<2` for this inspected API.

After a local engine run:

```bash
make foundry-summary RUN_ID=review
make foundry-triage RUN_ID=review
make foundry-eval RUN_ID=review
make workflow-demo RUN_ID=review
```

Triage defaults to at most 50 rows; the workflow demo defaults to 5.
Cloud triage will refuse row-level processing without the approval flag.
Evaluation requires an approved private sample at `data/truth/known_answers.csv`.
Use `scripts/make_golden.py` to convert a reviewed CSV or workbook into that sample.

Keep evaluation inputs, reports, decision logs, `.env`, and deployment state private.
The engine has no Azure usage cost. Remote model calls, monitoring, and Code
Interpreter sessions may incur costs.
