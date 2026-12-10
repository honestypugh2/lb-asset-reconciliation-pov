# Foundry roadmap: remaining validation and future capabilities

The existing baseline has a provisioned Azure foundation and a completed
Agent Service prompt-agent run. This roadmap separates additional evidence
needed for that baseline from new capabilities that still need implementation.
It is not a live environment inventory or authorization to perform the steps.

The distinction is:

- **Provisioned:** Foundry resource and project, Application Insights and
  Log Analytics.
- **Tested:** the versioned prompt-agent hybrid with local policy guards and
  saved run evidence. Custom metadata ingestion was verified.
- **Added code:** saved policy-agent evaluation supports local, managed Foundry
  deterministic grading, explicit local fallback, and combined scoring.
- **Remaining execution/extension work:** independently reviewed labels and an
  authorized live managed evaluation, Microsoft Decision typed-API integration,
  and separate verification of native agent/model trace correlation.
  Model-router use also requires execution-path verification.

**Optional means selectable, not hypothetical:** the rules engine can run without
AI. Selecting the Foundry hybrid adds its cloud execution, data approvals and
costs. A completed inference run does not establish ownership accuracy or a
completed managed evaluation.

The deterministic engine, fixed reports and human verification remain
authoritative. This guide does not authorize additional resource changes,
inference, evaluation uploads or deployments, and is not a fresh live inventory
check. Environment identifiers and deployment evidence remain private.

## What exists and what is missing

| Design component | Existing baseline | Work still required |
|---|---|---|
| Azure foundation | Provisioned Foundry resource/project and monitoring; [infrastructure source](../infra/main.bicep) | Reuse the existing environment; add or change resources only where an extension requires it and approval is granted |
| Deterministic reports | [Engine](../src/lbrecon/reports.py), [specification](../src/lbrecon/spec.py) | Preserve behavior and fixed output contracts |
| Agent Service hybrid | Completed run using the [versioned prompt agent](../foundry/agent_hybrid.py) and [policy guards](../foundry/policy_triage.py) | Evaluate approved policy context with independently reviewed cases; this is additional validation, not first implementation |
| Microsoft Decision triage | No typed decision-API adapter | Separate optional adapter, bounded choices, thresholds, guards and comparison |
| Foundry evaluations | [Saved-agent local/managed/fallback/both adapter](../foundry/evaluate_agent.py), plus separate [engine scoring](../foundry/evaluate.py) and [provider comparison](../foundry/compare_providers.py) | Approve independent labels and cloud submission; verify live eval/run results. LLM-judge rubrics/continuous evaluation remain separate extensions |
| Model router | Generic optional model deployment parameters in [infrastructure](../infra/main.bicep), not router orchestration | Verify catalog/region availability and actual compatible backend use; deployment alone is not integration evidence |
| Monitoring | [Agent metadata spans](../foundry/hybrid_telemetry.py) | Verify native agent/model correlation separately and instrument any new adapter |
| Human review | [Local request/resume workflow](../workflows/review_workflow.py) | Managed UI, tickets and source updates are not implemented |
| Foundry-hosted Agent Framework orchestration | [Target architecture and phased acceptance gates](./hybrid-agent.md#target-foundry-hosted-agent-framework-orchestration); existing console workflow supplies only a reusable review pattern | Implement a new hosted workflow and restricted rules-engine tool, authenticated job/approval APIs, durable state and isolated execution; validate locally before separately approved deployment |

The requested adoption/scaling direction is the hosted orchestration target
above. It does not require replacing exact rules with an LLM, creating a Code
Interpreter Analyst, or implementing Decision scoring first. The numbered
evaluation/Decision extensions below are independent work, not prerequisites
for documenting or locally building that orchestrator.

## 1. Choose the Decision model's role

The names and APIs are not interchangeable:

- **Microsoft-Decision-1.1 for application decisions:** the documented typed
  decision API returns selected options/probabilities, not generated prose or
  a written rationale. It is not the Chat Completions or prompt-agent JSON
  response interface used by the current hybrid.
- **Microsoft-Decision-1 for an evaluation judge:** Microsoft documents a
  preview decision-judge integration. Its documentation explicitly says
  Decision 1.1 is not supported as that judge. A supported generative judge is
  another option; an evaluation judge need not be the production triage model.

**Exit check:** record whether the objective is application triage, evaluation
judging, or both. Confirm the exact model/version, API, supported evaluators,
regional availability, processing geography, cost and permissions. Do not treat
an optional model deployment parameter as working application integration.

References: [Decision 1.1 API and deployment](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision),
[Decision evaluation judge and limitations](https://learn.microsoft.com/azure/foundry/observability/how-to/decision-model-judge).

## 2. Freeze policy and acceptance criteria

Agree the source period, discovery definition, activity cutoff if needed,
device-class handling and undiscovered no-action pairs. Keep confirmed business
answers distinct from provisional operator settings.

Define separate acceptance measures for:

- Structural report correctness and unchanged deterministic flags.
- Allowed action/candidate validity, policy compliance and privacy.
- Referral/abstention handling, explicit failures, coverage and latency.
- Ownership precision only when independently reviewed answers exist.
- Review effort only when actual reviewer time/outcomes have been recorded.

**Exit check:** a versioned rubric and acceptance thresholds approved by the
appropriate reviewers. Do not invent accuracy targets or claim customer
acceptance from a successful code/specification check.

## 3. Prepare an evaluation dataset without changing Azure

Build a synthetic regression set first, including absent evidence, shared
logins, changing assignments, multi-device patterns, technician/lifecycle
context, invented candidates, malformed responses and service failures.
Synthetic labels validate behavior, not customer ownership accuracy.

For business accuracy, obtain a separately reviewed private sample. Preserve
the record/evidence fingerprint, expected action, allowed candidate tokens,
reviewer disposition and policy version. Separate threshold-development cases
from held-out evaluation cases; do not score on the same examples used to tune.

Export only the approved minimum fields: query/context, precomputed response,
applicable expected labels and required evaluator mappings. Tokenization is
not anonymization; status/model/site context can still be sensitive.

**Exit check:** local dataset validation, privacy review, version/hash, split
definition and explicit cloud-upload approval. No private data belongs in Git.

## 4. Add Decision triage alongside the existing prompt agent

Keep the current prompt-agent path intact as the baseline. Add the new adapter
under [foundry/](../foundry/), never inside the network-free engine. This extends
the existing hybrid; it does not replace or invalidate the completed experiment.

1. Use the documented decision endpoint and supported authentication, not a
   deployment-name substitution in the existing Chat Completions client.
2. Supply bounded action/candidate options derived only from approved observed
   evidence. Model suggestions may never invent a user or relax policy.
3. Validate response shape, selected option, probability values and row
   association. Preserve scores and model identity as advisory evidence.
4. Choose referral/abstention thresholds on labeled development cases. These
   are calibrated application decisions, not proof of correct ownership.
5. Apply the existing local policy guards after scoring. Produce an explicitly
   application-derived explanation; do not attribute a generated rationale
   to a model that returns none.
6. Preserve tagging, fingerprints, checkpoints, action schema, private token
   maps, human decision fields and explicit error outcomes.
7. Test with synthetic/fake responses, including invalid candidates, missing
   scores, policy overrides and service failures.

**Exit check:** focused tests plus `make validate`; no changed report flags,
no new network dependency for rules-only users, and no inferred live success.
Any SDK dependency change requires a reviewed optional manifest/lock update.

## 5. Add managed Foundry evaluation

Use the [current cloud dataset evaluation workflow](https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-datasets)
to evaluate precomputed responses. This avoids silently regenerating the
baseline model answers.

1. Verify the SDK baseline against the current supported workflow; review any
   optional dependency upgrade rather than copying an incompatible snippet.
2. Define the dataset schema and explicit mappings for every evaluator input.
3. Make task-specific checks primary: permitted action, observed candidate,
   policy consistency, appropriate referral, evidence fidelity and unchanged
   engine flags. General fluency/coherence is not ownership correctness.
4. Select supported custom evaluation mechanisms and/or applicable built-in
   evaluators. Mark missing required evidence `not_applicable`, not a pass.
5. If using the preview Decision judge, use the documented supported Decision 1
   deployment and evaluators. Do not assume Decision 1.1 compatibility.
6. Version the evaluation definition, dataset, policy, model, schema and
   thresholds. Keep the held-out sample fixed for comparisons.
7. After explicit approval, create the evaluation, start a tagged run, wait for
   terminal status, and save aggregate/per-case results and the portal report
   reference privately. Inspect failures, exclusions and overrides.

**Exit check:** a completed managed evaluation with verifiable lineage and an
appropriate reviewed interpretation. A local `evaluate.py` result, package
installation or judge score alone does not satisfy this gate.

## 6. Verify tracing and any model-router branch

For new inference and evaluation paths, record metadata-only run/model/schema
identity, latency, usage, status and provenance. Do not log prompts, responses,
user mappings, serials or raw records.

Verify actual resource destination and run/response correlation. Separately
inspect a native agent/model trace tree where the chosen integration supports
it. Do not infer native trace visibility from custom-span ingestion.

If a model router is retained for aggregate explanation, validate its supported
generative interface independently. It is not a substitute for the typed
Decision endpoint. Freeze backend/routing behavior during controlled model
comparisons, or record routing as an experimental variable.

**Exit check:** saved redacted verification evidence for the actual execution
path, not just a configured monitoring connection or diagram box.

## 7. Approve a bounded extension pilot in the existing environment

Start with the provisioned environment; do not recreate the Foundry foundation
just to follow this plan. Add a compatible model deployment or other resource
only if the selected extension requires it.

Before additional resource changes or calls, obtain explicit authorization for
budget, regional data processing, row evidence, dataset upload, evaluation
judge, retention and telemetry. Existing infrastructure permission does not
automatically authorize new data uses or executions.

Use a new model/deployment or agent version/tag as appropriate; retain the
historical baseline unchanged. Begin with synthetic smoke cases, then the
approved small sample. Compare failures, action mix, guard overrides, latency,
usage/cost and reviewed precision where available. Resolve disagreements with
Asset Management; do not autonomously interpret operational exceptions.

**Exit check:** reviewed pilot evidence and an explicit proceed/adjust/stop
decision. Disabling the optional path must leave rules-only reports usable.

## 8. Update the readout from evidence

Replace planned labels only after their exit checks pass. Distinguish:
application Decision scoring, managed evaluations, router-based explanation,
custom telemetry and verified native traces. Preserve no-action/accuracy/scope
caveats and leave customer-specific readouts in ignored output paths.

Scheduled deltas, Copilot Studio/Teams, Fabric IQ, document extraction and
automatic ticketing remain separate work; completing evaluations does not
implement them.
