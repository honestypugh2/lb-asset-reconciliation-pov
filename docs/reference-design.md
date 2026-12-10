# Reference architecture, workflows and alternatives

This is the customer-neutral reference design for the asset reconciliation
project. It preserves the five-lane system view, five named architecture
workflows, and baseline plus seven alternative patterns. It is broader than
the implemented system: optional integrations and future choices are labeled,
not presented as deployed capabilities.

**Editable source:** [seven-page draw.io atlas](./diagrams/reference-design.drawio).
The images below are generated native SVG previews, not screenshots. Open the
atlas locally in draw.io to edit components, connectors and component tooltips.
The [implementation architecture](./architecture.md) and
[solution patterns](./solution-patterns.md) provide the detailed code mappings.

## View index

| Reference/readout view | Repository diagram and explanation |
|---|---|
| Reference architecture | [Five-lane reference view](#five-lane-reference-view), page 01 |
| One time historical run | [Historical workflow](#one-time-historical-run), page 02 |
| Foundry assist | [Assistance workflow](#foundry-assist), page 03 |
| Human review and hand off | [Review workflow](#human-review-and-hand-off), page 04 |
| Measure and improve | [Evaluation workflow](#measure-and-improve), page 05 |
| Adopt and scale | [Adoption workflow](#adopt-and-scale), page 06 |
| Patterns and alternatives | [Baseline and alternatives R/A-G](#patterns-and-alternatives), page 07 |
| How exports become reports | [Engine workflow](#engine-and-execution-modes) and specification gate |
| Rules, hybrid and model providers | [Execution-mode diagrams](#engine-and-execution-modes) with separate provider and Agent Service paths |

## Five-lane reference view

![Five-lane reference architecture](./diagrams/previews/reference-overview.svg)

The lanes group responsibilities; they are not five automatically executed stages:

1. **Approved exports:** ServiceNow Asset Lifecycle Management (ALM) hardware
   assets, Configuration Management Database (CMDB) computer configuration items
   (CIs) and SentinelOne observations; approved private exceptions; a separately
   reviewed answer sample only if available.
2. **Secure workspace:** input contracts and normalization, deterministic rules,
   required reports, data-quality findings and run provenance.
3. **Microsoft Foundry / AI choices:** decision triage, evaluation, analyst
   exploration, local inference alternatives, aggregate explanation and
   path-specific monitoring. This is a logical grouping, not a physical cloud
   boundary: Foundry Local and Ollama remain on the approved device.
4. **People and process:** Asset Management verification, manual administration
   hand-off, and the decision about whether ongoing tooling is justified.
5. **Scale path - future:** scheduled delta analysis, Fabric IQ asset ontology,
   Content Understanding and a Copilot Studio/Teams reviewer experience.

Solid arrows show the core export/report flow. Dashed arrows show optional,
conditional or future relationships, not automatic orchestration. Component
tooltips in the editable source map the boxes to modules and guardrails.

### Capability boundaries

| Component | What the repository actually provides |
|---|---|
| Prior decisions/exceptions | Validated private rule overlays; no named people or customer exception lists in source control |
| Verified assignment sample | Optional private evaluation input; no answer key is bundled or assumed |
| Model router | Possible compatible approved backend; no routing service or router deployment is asserted |
| Decision triage | Separate direct-model and versioned Agent Service paths with local evidence/action guards |
| Evaluations | Saved policy-agent scoring supports local, managed Foundry, explicit fallback and both; no live managed run claimed |
| Policy agent versus analyst example | Existing versioned, tool-free policy-agent hybrid is the primary Foundry solution. Code Interpreter code is a separate undeployed example, not that agent |
| Local inference | Adapter for an existing compatible service; locality must be verified |
| Tracing | Agent Service metadata spans; no automatic native tracing in the engine or direct-model adapter |
| Administration request | Private local hand-off files; no ServiceNow ticket API or automatic correction |
| Scale services | Design alternatives only; no scheduler, Fabric integration, document analyzer or Teams app here |

The design deliberately does not claim that a verified answer set exists,
ownership accuracy has been measured, every AI path is traced, or all future
components have been implemented. Source systems remain read-only from this tool.

## One-time historical run

![One-time historical workflow](./diagrams/previews/reference-historical.svg)

Read matching dated exports and approved rules; validate schemas; normalize
matching keys; evaluate assignment and lifecycle evidence; enforce fixed report
contracts; write private reports and provenance. Data-quality findings and
source-only relationships remain visible instead of disappearing in joins.

Code: [input contracts](../src/lbrecon/contracts.py),
[normalization](../src/lbrecon/normalize.py),
[report builders](../src/lbrecon/reports.py),
[specification gate](../src/lbrecon/spec.py) and
[writer](../src/lbrecon/writer.py).

Status and Substatus are checked independently. The selected discovery time
basis is configuration, not proof of present activity. Latest ALM/CMDB
name, user, status and substatus differences are reported; all-equal pairs
are omitted. A successful structure check is not an ownership accuracy result.

## Foundry assist

![Optional Foundry assistance workflow](./diagrams/previews/reference-assist.svg)

Start from generated report evidence. Choose an explicitly approved cloud
or verified-local inference path; these are alternatives, not successive
mandatory hops. Tokenization and local guards precede any human decision.
Aggregate explanation is a separate path from row-level suggestions.

- [Direct triage](../foundry/triage.py) uses a compatible model endpoint.
- [Agent Service hybrid](../foundry/agent_hybrid.py) uses a versioned, tool-free
  prompt agent, isolated batches, policy guards and checkpoints.
- [Aggregate review](../foundry/ai_review.py) uses allowlisted totals.
- [Local providers](../foundry/llm.py) require an already-running endpoint.
- [Hybrid telemetry](../foundry/hybrid_telemetry.py) emits controlled metadata;
  verified ingestion is not proof of a native agent/model trace tree.

No model chooses the deterministic report flags or automatically resolves
technician, ownership or lifecycle exceptions.

## Human review and hand-off

![Human review and manual hand-off workflow](./diagrams/previews/reference-handoff.svg)

Reviewers inspect the evidence and any advisory suggestions, then approve,
reject or edit through the supported console review process. The
[local workflow](../workflows/review_workflow.py) persists private decisions
and hand-off records. Investigation can continue outside that workflow; there
is no separate console `defer` answer.

An administration ticket or source correction happens separately through
authorized organizational processes; this repository does not create tickets
or update ServiceNow. A review decision is not automatically a verified answer
for evaluation. Independently validated outcomes may form a future answer sample.

## Measure and improve

![Conditional evaluation workflow](./diagrams/previews/reference-measure.svg)

First obtain an independently reviewed private sample. For the existing policy
agent, use the [evaluation modes](./solution-patterns.md#policy-agent-foundry-hybrid-and-evaluations)
to score saved guarded outputs locally, in managed Foundry, as explicit fallback,
or in conjunction. The managed adapter submits row-local tokenized precomputed
decisions to deterministic graders without creating/rerunning an agent.
For deterministic engine outputs,
[score suggestions/flags locally](../foundry/evaluate.py), or
[compare matching provider runs](../foundry/compare_providers.py) with their
provenance intact. Inspect failures, coverage and guardrail interventions as
well as agreement and latency.

Without reviewed answers, report agreement and operational measures only:
not ownership precision or accuracy. Measure review effort before claiming
time savings. Implemented managed submission code is not evidence that a managed
run completed; retain and inspect service eval/run IDs and results.

## Adopt and scale

![Future adoption alternatives](./diagrams/previews/reference-scale.svg)

The readout is a human investment decision, not an automatic move to production.
The following branches remain future design work:

- **Scheduled delta runs:** define new/changed-record extraction, historical
  context, complete-snapshot semantics and scheduling. Merely filtering exports
  does not establish equivalent multi-snapshot or discovery results.
- **Copilot Studio front end:** design identity, result authorization, review
  controls, integration and licensing before a Teams experience.
- **Fabric IQ asset ontology:** establish governed landing data, entity
  relationships, permissions and integration before an enterprise asset model.
- **Content Understanding:** separately scope document access, grounded
  field extraction and human verification for financial-record proposals.

None of these services is provisioned or integrated by drawing this workflow.
They must not add source-system writes to the reconciliation engine.

## Patterns and alternatives

![Baseline and seven alternative patterns](./diagrams/previews/reference-patterns.svg)

| Pattern | Status and use | Detailed view or adoption gate |
|---|---|---|
| **R - Rules decide, Foundry assists, people approve** | Implemented deterministic engine and versioned policy-agent hybrid; inference requires authorization | [Agent Service workflow](./hybrid-agent.md) and [local/managed evaluation modes](./solution-patterns.md#policy-agent-foundry-hybrid-and-evaluations) |
| **A - Local and offline** | Implemented local adapters; existing compatible endpoint required | [Foundry Local](./solution-patterns.md#02-foundry-local), [Ollama](./solution-patterns.md#03-ollama) |
| **B - Review workflow with approval** | Implemented local request/resume and hand-off records | [Human workflow](./solution-patterns.md#07-human-workflow); managed approvals and ticket integration are not implemented |
| **C - Code Interpreter source example** | Not the existing policy agent; no deployment or execution claimed | [Example boundary](./solution-patterns.md#08-analyst-agent); not needed for hybrid or evaluations |
| **D - Copilot Studio front end** | Future authenticated reviewer surface | Requires result access, identity, authorization, licensing and integration design |
| **E - Scheduled delta runs** | Future recurring targeted analysis | Requires extraction semantics, historical context, scheduler and equivalence tests |
| **F - Fabric IQ asset ontology** | Future enterprise semantic model | Requires governed data, permissions, entities and integration |
| **G - Financial golden record** | Separate future document-processing scope | Requires analyzer schema, grounding, confidence review and manual authorized hand-off |

### Choosing a pattern

Start with **R**; select additional capabilities only when a requirement needs them:

- Data must remain on an approved device: consider **A**, verifying locality.
- Review dispositions need a local audit trail: use implemented **B**.
- Approved exploratory questions require a result-file tool: consider **C**.
- Teams, recurring analysis, shared semantics or document extraction are needed:
  assess **D**, **E**, **F** or **G** as separate future work.

These are architectural choices, not measured product ratings. There are no
invented speed, accuracy, cost or AI-leverage scores. Hosted workflows and other
future services need separate implementation and explicit deployment approval.

## Engine and execution modes

The readout's under-the-hood and execution-mode views map to existing native
draw.io diagrams, not a separate undocumented implementation.

### Engine / rules-only

![Engine and rules-only execution](./diagrams/previews/01-rules-only.svg)

[Editable solution atlas, page 01](./diagrams/solution-patterns.drawio).
The [component reference](./patterns.md) maps source modules to responsibilities.

### Hybrid

![Agent Service hybrid execution](./diagrams/previews/review-agent.svg)

[Editable review atlas, page 03](./diagrams/review-architecture.drawio).
The [direct-model architecture](./solution-patterns.md#04-direct-foundry)
is a different execution path; neither path changes the engine's flags.

### Providers

![Independent provider runs and comparison](./diagrams/previews/06-provider-comparison.svg)

[Editable solution atlas, page 06](./diagrams/solution-patterns.drawio).
Providers run independently on a matching frozen sample. A provider selector
does not prove locality, trace coverage, model quality or a completed comparison.

## Maintaining these views

The editable draw.io files are canonical; previews are generated from them:

```bash
uv run python scripts/render_presentations.py --export-previews
```

This exports both the reference-design and implementation-review atlases without
reading private run data or contacting a model/service. Edit native shapes and
tooltips, not generated SVGs. Keep generic design documentation in this folder;
private presentations, screenshots, run results and correspondence remain ignored.
