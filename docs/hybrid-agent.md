# Foundry hybrid: current-state walkthrough

This path asks a versioned **Foundry Agent Service prompt agent** to suggest how
a person should review selected assignment findings. The engine first creates
the reports locally. A local Python runner replaces user identifiers with tokens,
sends independent batches to the cloud agent, checks the responses and saves
advisory results separately. Asset Management makes the final judgment.

The cloud agent has no tools, cross-batch memory, source-system credentials or
write permissions. It cannot run the engine or change its reports. It is separate
from both direct-model triage and the local Agent Framework human-review workflow.
A container-hosted Agent Framework orchestrator is a **future design**.

The policy-agent hybrid has historical execution evidence; private outputs hold
the deployment/run records. This guide is not a new check of the live environment.
Saved-decision evaluation adapters are implemented and synthetically tested,
but that is not evidence of a completed live managed evaluation. Live managed
evaluation, typed Decision scoring, native trace verification and hosted workflow
orchestration remain distinct items in the [completion roadmap](./foundry-completion-plan.md).

Read this guide in order for inputs, privacy, safeguards, execution and evaluation.
The [Foundry reference](../foundry/README.md) lists commands for other utilities.

## Provisioning, identity and execution location

[Infrastructure](../infra/main.bicep) defines a resource group, Log Analytics
workspace, Application Insights, an Entra-only Foundry resource, its project,
configurable model deployments and a conditional operator role assignment.
Model router and fallback chat deployments are template options, not proof of
what a particular run used. An extra model parameter does not implement a typed
Decision adapter. The project-to-Application-Insights connection is a separate
opt-in template setting, not proof that native portal traces are working.

Provisioning establishes the environment; it does not run reconciliation, create
review labels or evaluate model quality. Reuse an existing authorized environment
rather than provisioning a second copy. Deployment settings/endpoints remain in
ignored private environment configuration. See [operations](./operations.md) for
the separately authorized provisioning workflow.

The CLI runner executes locally. It authenticates to the approved project using
a pinned Azure CLI subscription, a pinned CLI tenant, or `DefaultAzureCredential`,
in that order. The model executes remotely through Agent Service. This ordinary
prompt agent is not a deployed Python container, a local web service or a
workflow that can contact the source asset systems. Service-side data retention,
residency and access policies must still be approved: tokenization is
pseudonymization, not a guarantee of anonymity.

## Data flow and authority

1. The offline engine produces the standard reports and structured evidence.
2. The runner verifies report integrity and the effective rules fingerprint.
3. An allowlist constructs token-only evidence and structured policy context.
4. An immutable prompt-agent version returns one decision per batch row.
5. Local code checks coverage, types, observed personal users, consistency,
   multi-device exceptions and approved assignment constraints.
6. Results/checkpoints are written separately; people record final decisions.

Standard report columns, flags and workbooks never change. The eligible scope is
all Report 1 `REVIEW` and `DISCREPANCY` families, bounded by `--max-rows`.
This is not only the narrower three-flag discrepancy/partial/multiuser subset.

### Actual inputs and preparation

The input set is the generated `run_manifest.json`, `csv/1_User_Assignment.csv`,
`report_evidence.json` and the matching effective rules. The original source
exports are ServiceNow Asset Lifecycle Management (ALM) assets, Configuration
Management Database (CMDB) configuration items (CIs), and SentinelOne discovery
CSVs for each snapshot.
They are read by the offline engine, not uploaded wholesale by this runner.
The runner refuses mismatched policy fingerprints before calling the service.
Structured evidence preserves the actual snapshots even when report columns
were compacted for presentation.

For each selected exception, local code resolves the latest actual ALM
assignment (including blank), account classification and applicable approved
assignment rule. It then builds a new row-local user-token map and an allowlisted
evidence record. Snapshot dates become ordinals; there is no lookup of a person's
identity by the model. The same token in two different records need not represent
the same account.

**No semantic document chunking, embeddings, vector index, RAG search, PDF
ingestion or model training occurs in this path.** A batch is a group of
independent structured records, not chunks of a document. Up to the configured
record count shares the same versioned instructions and policy context.

## Prompt and privacy

The complete versioned instructions are
[`INSTRUCTIONS`](../foundry/policy_triage.py); version `policy-grounded-v2`.
They explicitly explain:

> You receive a deliberately limited evidence record. Serial numbers and device
> names are omitted, and user identifiers are represented by tokens. Do not infer
> missing identities or assume access to customer correspondence. Deterministic
> flags and approved assignment decisions remain authoritative. Your response is
> advisory and requires human verification.

The code, not that paragraph, enforces data minimization. Each row has a fresh
token map. Only ordinal snapshot labels, presence/discovery booleans, assignment
and login tokens, account classifications, applicable approved-owner token,
exception booleans and engine flag are sent. Model/site strings, raw identifiers,
free-text reasons, rule match expressions and correspondence are not sent.
Only generic consistency settings and unresolved policy questions are shared.
The local report model/site fields are used only to evaluate existing approved
assignment rules with the same helper as the engine.

The request is a JSON object with `policy` and `records`. Policy includes allowed
actions, the minimum observation count, the single-login requirement and
explicit unresolved-policy questions. Each record contains:

| Field | Meaning |
|---|---|
| `row_id`, `engine_flag` | Local ordinal and authoritative deterministic finding |
| `snapshots` | Ordinal, `has_alm`, `discovered`, assigned token and observed-login token |
| `current_assignment`, `current_assignment_is_multiuser` | Latest actual ALM assignment token or null, plus classification |
| `accounts` | Observed token classification and approved multi-device-exception boolean |
| `approved_assignment`, `approved_assignment_rule_applies` | Applicable approved owner token or null, not raw match expressions |
| `observed_user_uses_multiple_devices` | Local evidence requiring a policy safeguard |

These are synthetic examples of a snapshot and account, not retained customer
payloads:

```json
{
  "snapshot": 1,
  "has_alm": true,
  "discovered": true,
  "assigned_user": "U001",
  "observed_login": "U002"
}
```

```json
{"U002": {"classification": "personal", "multi_device_exception": false}}
```

The four actions remain suggest observed user, keep current assignment, refer,
or abstain. An approved owner who was not observed is **not** invented as an
observed user: incompatible suggestions/keep actions are referred to a person.
Policy questions about status vocabulary, observation windows and CI equivalents
remain unresolved. Confidence is model-reported, not measured accuracy.

## LLM response, local safeguards and reviewer use

The versioned agent definition contains the instructions, selected deployment,
`tools=[]` and the strict `BatchDecisions` JSON schema. The runner verifies the
remote version's complete definition digest before using it. It invokes the
Responses API with an explicit `agent_reference`; a model deployment alone is
not the agent definition.

A synthetic response illustrates the format, not a measured result:

```json
{
  "decisions": [{
    "row_id": 0,
    "action": "SUGGEST_OBSERVED_USER",
    "suggested_user": "U002",
    "confidence": 0.84,
    "reason": "One consistent personal login; verify assignment with Asset Management."
  }]
}
```

Each decision must have a unique expected row ID, one of the four allowed
actions, a token or null, bounded confidence and a reason of at most 25 words
and 400 characters. Extra fields and unexpected/missing rows fail validation.
Local safeguards then reject unobserved, shared or conflicting personal
candidates, insufficient observations, unapproved multi-device suggestions,
conflicts with approved assignments and unsupported KEEP decisions. A
non-suggestion action must not nominate a user.

Invalid batches produce explicit `invalid_output` review outcomes. A structurally
valid but prohibited decision becomes `SEND_TO_REVIEWER`, confidence zero, with
a local guardrail reason; it is not counted as an accepted model recommendation.
Confidence is not used as an ownership-accuracy threshold.

Only local code maps permitted user tokens back to private identifiers.
`triage_results.csv` preserves original engine flags and adds advisory action,
suggested user, confidence, rationale, guardrail, outcome and batch latency.
The manifest records agent/version, hashes and request metadata; the progress
checkpoint preserves partial decisions for recovery. These files are private,
even though the prompts omit device and user identifiers.

The human workflow accepts a hash-validated tagged triage folder and writes
separate decisions/manual hand-off files. Asset Management can approve, reject
or edit a proposal after investigating technician activity, imaging, repairs
and lifecycle changes. It never writes an assignment back to a source system.

## Execution and recovery

Use Python 3.12 and the locked optional dependencies. Configure the approved
project, model deployment, tenant authentication and
`APPLICATIONINSIGHTS_CONNECTION_STRING` in private configuration.
On multi-account workstations, `AZURE_CLI_SUBSCRIPTION_ID` selects the exact CLI
account and takes precedence over the tenant-only pin; neither changes CLI defaults.
Creation is explicit and incurs Azure usage:

```bash
uv run --env-file .env.azure python -m foundry.agent_hybrid \
  --run-dir output/<run-id> --tag agent-policy-v2-preflight \
  --create-agent --max-rows 10 --allow-row-data
```

The checkpoint/manifest records the created immutable agent version.
Reuse that version for the full selected population:

```bash
make hybrid-agent RUN_ID=<run-id> TAG=agent-policy-v2 \
  AGENT_VERSION=<version> ROWS=<eligible-count> ALLOW_ROW_DATA=1
```

Resume an interrupted run with the **same settings** and tag, adding `--resume`
to the Python command and omitting `--create-agent`. Saved inference batches
are not replayed; pending metadata exports are recovered separately.
Changed policy, prompt, evidence, selection, agent definition or batch settings
requires a new tag. A local checksum detects accidental checkpoint corruption;
it is not a digital signature or tamper-proof audit store.

Malformed, duplicate, missing, extra-row or overlong-reason batches produce
explicit review-error outcomes for every row in that batch. Transport failures
stop the run and preserve its completed prefix. A failed or partial run is not
a completed customer deliverable.

## Tracing and performance

Tracing is required and enabled by default for this path. Explicit OpenTelemetry
spans cover preflight, batches, metadata recovery and completion. They export
synchronously to Application Insights, without global HTTP/model instrumentation,
prompt/response capture, exception text, machine/user resource detection, customer
identifiers, or offline telemetry storage. Trace context is forwarded to the
Agent Service request. Traces include generic agent/model/version, a random run
correlation ID, row/action/guardrail counts and actual token usage when returned.
The local manifest retains response IDs and trace IDs for investigation.

Export failure stops the run, retaining the already-saved model results.
Successful export is **not** proof of ingestion: verify the specific run ID in
Application Insights before claiming monitoring is operational. Foundry service
retention/access settings are separate from client telemetry controls.

These are custom client batch spans, not automatic SDK/model instrumentation.
Their ingestion does not establish that Foundry's native Traces page shows a
complete agent/model span tree or response-level correlation. Verify that portal
experience separately for the selected project, resource and run before claiming
end-to-end native tracing. Forwarding `traceparent` alone is not that verification.
Missing historical detail cannot be recovered by changing display settings.

For example, query the approved Application Insights resource with the random run
ID from its private checkpoint/manifest:

```kusto
union dependencies, requests
| where timestamp > ago(24h)
| where tostring(customDimensions["gen_ai.agent.name"]) == "asset-recon-policy-v2"
| where tostring(customDimensions["hybrid.run_id"]) == "<run-id>"
| project timestamp, name, duration, success, operation_Id, customDimensions
| order by timestamp asc
```

Batch error spans contain only the exception class, not exception text. SDK
internal retry counts are not currently exposed as separate spans or metrics.

Up to ten independent rows share one request to amortize prompt/request overhead.
Defaults are ten rows and a 30-second minimum between request starts; these are
not universal quota guarantees. SDK retries and other consumers also use quota.
Benchmark actual token use/latency and adjust to the approved deployment limits.
Agent Service adds orchestration; it does not increase model quota. No extra model,
capacity increase or quota request is automatic.

`latency_ms` repeats batch latency for each member row; it is not isolated
single-row latency. Use manifest `calls` for actual request/token totals and
amortized throughput. Never sum repeated row latencies as total run duration.

## Evaluation and pilot gates

Evaluation answers a different question from "did the code run?" Schema checks
and local safeguards reject certain unsupported outputs; they cannot establish
who owns a device. Use independently reviewed answers to score quality, and
keep these evidence types separate:

| Activity | Current behavior | What it establishes |
|---|---|---|
| Synthetic regression tests and local safeguards | Tests exercise known cases; runtime checks enforce response and policy constraints | Checked code behavior and allowed suggestions, not ownership accuracy |
| Local deterministic evaluation | `foundry.evaluate` scores engine suggestions and flag families against reviewed truth | Precision/coverage only on the supplied labeled sample |
| Advisory provider comparison | `foundry.compare_providers` validates comparable tagged runs and optionally scores suggested users against truth | Advisory agreement, coverage, errors/guardrails, latency and available labeled precision |
| Managed Foundry evaluation | Saved-output Evals adapter with exact-match deterministic graders, explicit cloud approval and persisted IDs | After a completed run, agreement with independently reviewed action/user labels; implemented submission code alone establishes no quality result |

Use the local evaluator after Asset Management creates an independently reviewed
CSV with a unique, nonblank `serial_number` and `expected_user_id` and/or
`expected_flag`. It normalizes serials using the core default matching helper
and rejects duplicate normalized keys, preventing many-to-many inflation.
Use canonical report serial keys if a run used custom serial stripping.

Suggestion precision is **correct suggestions / scored nonblank suggestions**,
not correct suggestions / all truth labels. `suggestion_coverage` divides the
scored suggestions by all user-labeled truth rows, including missing report
records. Separate counts identify labeled matched rows without a suggestion,
suggestions without a user label and truth rows absent from the report.
`report_coverage` measures matched truth rows. Flag-family agreement is scored
only for matching report rows with a flag label.
Undefined metrics are null, not zero or a success-shaped default.

For example, one correct suggestion and one abstention with two user labels
means precision 1.0 and coverage 0.5; it does not mean 50% suggestion precision.
No labels means accuracy is unmeasured. Inter-model agreement, schema validity,
guardrail compliance and an ingested trace are not ownership correctness.
The engine evaluator's JSON/JSONL stays local. Its legacy `--log-to-foundry`
flag fails explicitly before reading/uploading inputs; that flag does not create
a managed experiment. The separate agent evaluator supports approved cloud
submission.

For a live managed evaluation, obtain reviewed labels, freeze report/policy/
prompt/model lineage and explicitly authorize the submitted tokenized dataset.
The implemented adapter submits precomputed decisions inline to the approved
project; separate dataset registration is not required by that path. Compare the
guarded advisory output with truth and report failure/abstention/coverage as
well as precision. Do not have the same model generate its own ownership truth.
The [completion roadmap](./foundry-completion-plan.md) defines those acceptance
gates and the distinct Decision application-scoring versus evaluation-judge APIs.

The [saved-agent evaluation modes](./solution-patterns.md#policy-agent-foundry-hybrid-and-evaluations)
are implemented in [evaluate_agent.py](../foundry/evaluate_agent.py): `local`,
`foundry`, `fallback` and `both`. They evaluate the **existing** tagged policy-agent
output, not a Code Interpreter agent. The managed path uses the project Evals API
and deterministic graders; no new model inference occurs. This is intentionally
narrower than LLM-as-judge rationale evaluation or continuous monitoring.
The older engine-only `--log-to-foundry` flag remains unsupported; use the explicit
agent-evaluation command rather than silently changing the meaning of that flag.

## Code-to-evidence map and staged integration

| Module | Purpose | Connection to the policy-agent story |
|---|---|---|
| [agent_hybrid.py](../foundry/agent_hybrid.py) | Versioned Agent Service execution | Primary inference path; saves guarded decisions and request lineage |
| [policy_triage.py](../foundry/policy_triage.py) | Exact prompt, evidence and guards | Used by the primary agent; not an independently deployed service |
| [hybrid_telemetry.py](../foundry/hybrid_telemetry.py) | Metadata-only spans | Used by the primary runner; native portal trace trees need separate verification |
| [settings.py](../foundry/settings.py) | Private runtime settings | Shared client configuration; no model invocation on import |
| [triage.py](../foundry/triage.py) | Direct-provider baseline and shared token/action helpers | Helpers are reused; direct-model experiments are alternative executions |
| [llm.py](../foundry/llm.py) | Direct-provider adapter | Used by direct triage, summary and aggregate review, not Agent Service Responses |
| [evaluate_agent.py](../foundry/evaluate_agent.py) | Saved-agent local/managed/fallback/combined scoring | Main evaluation stage; requires independent reviewed labels |
| [evaluate.py](../foundry/evaluate.py) | Engine suggestions and flag scoring | Local deterministic baseline, not the agent's decision evaluator |
| [compare_providers.py](../foundry/compare_providers.py) | Comparable saved direct-provider runs | Optional experiment; never fabricate a second run for a comparison |
| [summarize.py](../foundry/summarize.py) | Aggregate briefing | Separately authorized optional presentation aid |
| [ai_review.py](../foundry/ai_review.py) | Requirement-cited aggregate explanation | Separate aggregate input/prompt, not the policy-agent inference |
| [analyst_agent.py](../foundry/analyst_agent.py) | Code Interpreter source example | Retained and tested; not deployed/run unless explicitly authorized |

Using every module does not mean invoking every alternative on customer records.
Imports, synthetic tests, source examples, live inference and completed managed
evaluation are distinct evidence states. Presentation links must identify which
state is actually supported, rather than implying all utilities ran.

For staged integration, first run synthetic tests and local scoring, then obtain
independently reviewed labels for the saved policy-agent output. Present the
exact pseudonymized decision/label fields, selected project and managed evaluation
cost/retention assumptions before a cloud run. If a meeting needs exploratory
analysis beyond the saved reports, separately approve the Analyst example:
start with Summary-only, state exactly which aggregate CSV is uploaded, the
selected existing deployment and the question, and obtain an approved cost cap.
That run creates a temporary separate Code Interpreter agent; it must never be
misrepresented as execution of the existing tool-free policy agent. Raw-row
uploads require additional row-data approval. Only completed output/provenance
may be added to final results, and it remains advisory.

Synthetic tests cover privacy, policy enforcement, batch coverage, prompt/version
pinning, interruption recovery and exception-safe telemetry. They do not measure
customer ownership accuracy. Reviewed labels are still required for that.
Different prompt/evidence versions are different experiments; the direct provider
comparison intentionally rejects mixed provenance.

Before pilot/production: use managed/workload identity instead of an interactive
CLI session, approve retention/residency/RBAC and monitoring cost, complete the
policy decisions, obtain reviewed truth, evaluate decision quality, and define
operational SLOs and recovery tests. This command-line proof of value does not
itself supply a production scheduler, incremental change engine or approval UI.
This remote prompt agent has no local HTTP server; hosted-agent F5/Inspector
server configurations are therefore not applicable.

## Target: Foundry-hosted Agent Framework orchestration

**Requested next architecture, not current deployed behavior.** Foundry becomes
the hosted entry point for an application built with Microsoft Agent Framework.
Its workflow calls the deterministic engine as a restricted tool. The current
versioned policy agent remains a separate advisory stage; it is not silently
converted into a hosted agent or given unrestricted tools.

Open the [editable orchestration diagram](./diagrams/foundry-orchestration.drawio).
The intended sequence is:

1. **Authorize a job.** An authenticated user selects an approved export set and
   versioned rules profile. Server-side authorization binds an opaque job ID to
   the tenant, input fingerprints, approved options and output location. The
   model cannot supply arbitrary paths, accounts, credentials or rules.
2. **Run the rules-engine tool.** An Agent Framework workflow executor calls a
   narrow `run_reconciliation(job_id)` application function. The trusted adapter
   resolves the authorized job, stages approved exports and invokes the existing
   [CLI](../src/lbrecon/cli.py) in a bounded worker. It is not a generic shell,
   Python execution or Code Interpreter tool. Never expose `--no-strict`, private
   rule editing or source-system write operations through model arguments.
3. **Enforce the specification gate.** A trusted executor validates the manifest,
   input/rules hashes, report hashes and all-PASS specification result using the
   existing [artifact reader](../src/lbrecon/artifacts.py). Failure stops the
   successful workflow; it cannot become a plausible model summary or trigger
   downstream inference on invalid reports.
4. **Request approved Foundry assistance.** If the job separately authorizes
   inference, reuse [policy evidence and safeguards](../foundry/policy_triage.py)
   and the [versioned policy-agent runner](../foundry/agent_hybrid.py). Only
   allowlisted, row-tokenized evidence reaches the model. The orchestrator
   receives artifact handles, status and aggregate counts, not raw reports in
   chat context. Model suggestions remain separate from engine reports.
5. **Evaluate explicitly.** Local evaluation is available when reviewed labels
   exist; managed or combined evaluation additionally requires cloud-data
   approval. Reuse [saved-decision scoring](../foundry/evaluate_agent.py).
   No labels means quality is unmeasured, not passed. Evaluation records its own
   status; a completed report is not a completed evaluation or reviewed finding.
6. **Wait for human review.** Reuse the request/response pattern in the
   [console workflow](../workflows/review_workflow.py), but replace console input
   with an authenticated review API/UI. Persist the pending request before
   ending a request/worker lifetime. Only an authorized reviewer can approve,
   reject or edit; an agent cannot approve its own suggestions.
7. **Deliver private artifacts.** A status endpoint returns authorized artifact
   references and human dispositions. Download authorization is checked per
   user/tenant. Reports and suggested hand-offs never update ServiceNow or
   SentinelOne.

### Workflow, not an unconstrained model loop

Use Agent Framework **workflow executors** for the mandatory sequence and gates.
A conversational agent can help a user choose an already-authorized job and
explain its state, but it does not decide whether validation or human review can
be skipped. A tool request still passes application authorization and validation
even when its arguments satisfy a JSON schema.

The proposed job API exposes only start/status/artifact operations over opaque,
authorized IDs. Dataset registration, rule-profile administration and reviewer
decisions are separate authenticated application operations, not model tools.
Raw exports stored in approved cloud storage are still a new data-processing
decision even when the LLM never receives them; approve that movement before
hosting the engine remotely. Keep the existing local deployment option when
exports must remain on an approved device.

### Adoption and scale

Start with one tested workflow and one bounded engine-worker execution per job.
Keep large CSV processing outside model context; retain the engine's exact
algorithms rather than distributing joins into independent LLM calls.

For production scale, put a durable job queue between intake and isolated
workers, with per-tenant concurrency limits and per-deployment model throttles.
Use durable workflow/checkpoint storage and a real job ledger; an in-memory
Agent Framework workflow or the existing console demo is not a distributed job
scheduler. Persist input/rules/code fingerprints, stage state, attempt IDs,
artifact hashes and review identities in private storage.

Engine retries use the same frozen inputs and a new isolated attempt directory;
atomically publish only a validated complete attempt. Cloud inference retries
must respect the existing checkpoints, request IDs and explicit cost limits:
neither a queue redelivery nor a model tool retry may silently duplicate
billable work. Review approval must be idempotent and bound to the exact
artifact/suggestion version. Define cancellation, timeouts, dead-letter handling,
retention, failure visibility and recovery tests before unattended operation.

The hosted identity needs only scoped input-read/output-write/state permissions
and approved Foundry access, never asset-system write credentials. Pin the
existing policy-agent version, isolate customer data and redact prompts/raw
identifiers from telemetry. Hosting/runtime, storage, queue and model costs are
separate from rules execution and require an approved budget.

### Implementation stages and acceptance gates

| Stage | Required work | Exit evidence |
|---|---|---|
| 1. Local orchestration | Add the workflow and restricted engine-tool adapter under `workflows/` / `foundry/`; reuse core CLI, artifact validation, policy guards, evaluation and review contracts | Synthetic end-to-end job; unauthorized IDs/paths rejected; spec failure prevents inference; duplicate job does not duplicate work; no new imports/network in the core |
| 2. Hosted pilot | Create a **new** hosted-agent service; select the approved project/model/runtime; add managed identity, private data staging, bounded execution, checkpoint storage and authenticated review | Separately approved deployment/data/cost plan, compatible runtime/SDK checks, verified hosted invocation and durable pause/resume; unchanged report values on a frozen sample |
| 3. Shared service | Add durable queue/worker isolation, tenant authorization, limits, monitoring and lifecycle management | Cross-tenant negative tests, restart/redelivery/cancellation tests, load/cost measurements and independently reviewed quality results |

The repository currently implements neither the restricted engine tool nor this
hosted orchestration service. Existing Bicep provisions the Foundry foundation,
not the queue, worker service, review UI or hosted Agent Framework runtime.
Documenting this target does not deploy resources, upload exports, rerun models
or change the historical results.

Official references:
[Agent Framework workflows](https://learn.microsoft.com/agent-framework/workflows/),
[human-in-the-loop](https://learn.microsoft.com/agent-framework/workflows/human-in-the-loop),
[checkpoints](https://learn.microsoft.com/agent-framework/workflows/checkpoints),
[Foundry hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents).
