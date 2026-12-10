# Architecture

**Rules decide. Foundry assists. People verify.** The local engine reads approved
CSV exports, compares them using configured rules, and writes the baseline
workbook and CSV reports. Optional Foundry assistance reads minimized evidence
from those saved results and writes separate suggestions. Asset Management
investigates the findings and verifies proposed changes.

The inputs are ServiceNow Asset Lifecycle Management (ALM) assets,
Configuration Management Database (CMDB) configuration items and SentinelOne
discovery observations. The engine is deterministic and network-free; Foundry
calls cross a separately approved cloud boundary. Nothing connects to or updates
the asset systems. This is not a hosted application, automated remediation
service or continuous synchronization pipeline.

The implemented cloud agent is a **tool-free prompt agent** called by a local
runner. The local Agent Framework console workflow records human review.
Neither is the **future hosted Agent Framework orchestrator** described below.

## Architecture diagrams

This is the single architecture entry point. Use the four-page
[implementation atlas](./diagrams/review-architecture.drawio) for current behavior;
the reference and pattern atlases below provide deeper design alternatives,
not competing implementation specifications. The
[component map](./patterns.md) is a source-code lookup, not another design guide.
Draw.io is the editable source of truth. SVGs are review previews; private HTML
readouts are run snapshots. Do not edit generated previews to change a design.
The three smaller legacy draw.io views remain compatibility illustrations for
existing links; use the implementation atlas for new implementation changes.
The [saved policy-agent evaluation workflow](./diagrams/agent-evaluation.drawio)
defines local-only, managed Foundry, explicit local fallback and combined scoring.

For the requested next architecture, see
[Foundry-hosted Agent Framework orchestration](./hybrid-agent.md#target-foundry-hosted-agent-framework-orchestration)
and its [editable tool/workflow diagram](./diagrams/foundry-orchestration.drawio).
That target moves workflow control into a hosted service while retaining the
rules engine as a controlled tool. It is not implemented by the current
tool-free prompt agent or local console-review workflow.

For the complete five-lane design, five named workflows and original R/A-G
pattern choices, start with the
[reference architecture and workflows](./reference-design.md).
Those views preserve the broader reference topology while labeling supported,
optional and future components. They do not replace the implementation views below.

![Five-lane reference architecture](./diagrams/previews/reference-overview.svg)

Start with the [four-page review architecture atlas](./diagrams/review-architecture.drawio)
for the implemented system and its workflow boundaries:

| Editable atlas page | Preview | Code / behavior |
|---|---|---|
| 01 Reference architecture | [System and trust boundaries](./diagrams/previews/review-reference.svg) | Offline rules component, primary Foundry policy-agent path, private artifacts, local guards and manual hand-off |
| 02 Rules and lifecycle workflow | [Rules workflow](./diagrams/previews/review-rules.svg) | Assignment observations, configurable discovery basis, independent fields, undiscovered routing and latest mismatches |
| 03 Agent Service hybrid workflow | [Agent workflow](./diagrams/previews/review-agent.svg) | Approval, isolated token evidence, tool-free agent, batch validation, policy guards, checkpoints and metadata spans |
| 04 Human review and adoption boundaries | [Review workflow](./diagrams/previews/review-review.svg) | Human dispositions, baseline acceptance and explicitly future adoption gates |

Each component has an editable label and tooltip explaining its implementation
and guardrail. Dashed connectors/boxes identify optional or future paths; neither
an icon nor a workflow animation proves a deployment or execution.

See [solution patterns and alternatives](./solution-patterns.md) for nine
Azure-style component views with embedded service icons, numbered flows,
implementation status and SVG previews. Their editable source is the
[solution atlas](./diagrams/solution-patterns.drawio).

These editable draw.io files use generic components and contain no customer data,
deployment identifiers, credentials or external images:

- [System architecture](./diagrams/system-architecture.drawio): local engine,
  private outputs, optional inference providers and cloud boundary.
- [Rules-only workflow](./diagrams/rules-workflow.drawio): validation, matching,
  reports, specification gate and output generation.
- [Hybrid review workflow](./diagrams/hybrid-workflow.drawio): approved model
  evidence, decision guardrails, comparison and human verification
  ([SVG preview](./diagrams/previews/hybrid-workflow.svg)).

Open a `.drawio` file with the draw.io VS Code extension or diagrams.net desktop.
Use a local editor for private adaptations. Keep all shape labels editable;
do not replace the diagrams with screenshots. The files describe supported
architecture, not proof of a particular deployment or successful model call.

## Interactive private presentations

The [offline renderer](../scripts/render_presentations.py) uses the same native
draw.io nodes/edges for selectable component inspectors and step/play/reset
workflow controls in two private HTMLs. It does not depend on diagrams.net,
JavaScript CDNs or a network connection. The HTMLs embed the editable atlas for
download. Light/dark themes, workbook/flag navigation, synthetic worked examples,
run-derived counts and print views support a meeting readout.
Both it and workbook review companions use the same bounded
[run artifact reader](../src/lbrecon/artifacts.py): manifest validation,
counts, available hashes, specification checks and required evidence columns.
Their separate presentation products remain intentional. Static CSS/JavaScript
lives in [packaged assets](../src/lbrecon/assets/) and is embedded in generated
HTML, preserving self-contained offline delivery without a frontend framework.

```bash
# Update shareable previews after editing the atlas.
uv run python scripts/render_presentations.py --export-previews

# Read a validated run; write new private presentations without inference.
uv run python scripts/render_presentations.py \
  --run-dir output/review --out output/review/presentations
```

Optional `--baseline-run` requires identical source fingerprints and status
populations before displaying transitions. Optional `--hybrid-run` accepts a
completed tagged directory under its original run's `triage/` folder; it verifies
the results hash, actions/outcomes, selected population and structured evidence.
Historical hybrid output is never relabeled as new inference or policy
revalidation. Optional `--decision-record` embeds an escaped private text record.
Missing hybrid evidence is displayed as unavailable, not zero recommendations.

The renderer refuses to replace existing presentation HTMLs. Keep generated
presentations under ignored `output/`; root-level HTML drafts are ignored too.
Do not move customer readouts into `docs/`. Only the generic atlas, previews,
renderer and tests belong in the repository. SVG previews are generated from
the draw.io source, not a second hand-maintained architecture.

After generating all readouts, add an offline source/results crosswalk:

```bash
uv run python -m scripts.link_readouts --run-dir output/review
```

This embeds a hashed snapshot of the relevant generic source, links all HTML
readouts to it, and links report counts to final CSVs and their implementation.
It preserves existing HTML layout/runtime and is safe to repeat. It does not
reconcile data or invoke models. Repository links may differ until changes are
pushed; the embedded hand-off snapshot and historical manifests remain distinct.
The resulting source map is private because it links to private outputs.

## Local deterministic engine

1. [CLI](../src/lbrecon/cli.py) loads effective rules and snapshot exports.
2. [Input contracts](../src/lbrecon/contracts.py) and [reader](../src/lbrecon/io.py)
   validate the three source schemas. Missing required columns stop a run;
   row-level problems become data-quality findings.
3. [Normalization](../src/lbrecon/normalize.py) and
   [report preparation](../src/lbrecon/reports.py) create serial matching keys,
   apply configured corrections and select duplicate records.
4. [Report builders](../src/lbrecon/reports.py) determine assignment, lifecycle,
   discovery conflicts, ALM/CMDB mismatches, relationships and suggestions.
5. [Specification checks](../src/lbrecon/spec.py) enforce fixed standard report
   columns/order and exception reasons before the
   [writer](../src/lbrecon/writer.py) produces Excel/CSV output.
6. [Structured evidence](../src/lbrecon/evidence.py) preserves original
   per-snapshot authority independently of compact presentation.

The engine has no network client. It never connects to ServiceNow or SentinelOne.
The input exports remain unchanged. Determinism means reproducible report values
with matching inputs, rules, options and code/dependency baseline; XLSX bytes and
timestamped metadata are not promised identical.

## Output and interpretation

| Artifact | Purpose |
|---|---|
| Standard workbook and `csv/` sheets | Required reports, supporting evidence and data-quality findings |
| `run_manifest.json` | Input/rule hashes, scope, row counts, options and specification result |
| `report_evidence.json` | Private per-record/per-snapshot evidence, with report integrity hashes |
| Review Excel/HTML companions | Separate run-derived interpretation and unified review queue |
| Tagged triage and comparison CSVs | Advisory suggestions and model-comparison metrics |
| Isolated human-review CSVs | Decisions and manual hand-off; never source-system updates |
| Isolated historical AI review JSON | Aggregate-grounded, requirement-cited advisory explanation |

Report 1 contains serial keys found somewhere in both the ALM and discovery
window, not every input row or necessarily a same-snapshot match. Supporting
relationship and data-quality (DQ) sheets expose other findings. Report and
queue counts are rows/findings, not a deduplicated device total; some sheets
count users or repeated source/snapshot issues. A flag is a request for review,
not proof that a source record is wrong. Specification PASS verifies the checked
output contracts, not ownership accuracy. See [rules](./rules.md#reports) for flag
meanings and [requirements](./requirements.md) for queue scope.

## Optional checks and AI

YAML [checks](../src/lbrecon/checks.py) produce separate `X_` sheets. Pandas is the
default; the [Polars pilot](../src/lbrecon/checks_polars.py) changes only those
checks' filtering/joins and reuses established normalization/writer contracts.
It is not a replacement for the standard report engine.

[Direct-model triage](../foundry/triage.py) reads already-generated Report 1 exceptions and
snapshot evidence, tokenizes users, omits serial/device names from the prompt,
and validates one permitted action. Guardrails redirect invalid outputs and
invented users to a reviewer. Original engine flags never change.

The [Agent Service hybrid](./hybrid-agent.md) is a separate, versioned prompt-agent
path. It processes independent token-only batches with policy safeguards and
required metadata-only Application Insights spans. It is not the direct-model
adapter, human-review workflow or Code Interpreter analyst demonstration.

[Comparison](../foundry/compare_providers.py) requires matching report, sample,
evidence, prompt and privacy provenance. It distinguishes coverage, failures,
guardrails, agreement, latency and optional reviewed-truth precision.
Agreement is not correctness.

[Human review](../workflows/review_workflow.py) consumes Report 4 or hash-validated
tagged triage. A person approves, rejects or edits. KEEP uses the latest actual
ALM assignment, including blanks; a blank suggestion cannot be approved.
Outputs are private hand-offs for verification, not live updates.

[Historical AI review](../foundry/ai_review.py) uses allowlisted aggregate evidence,
not source rows. Citation validation cannot establish ownership or resolve the
unapproved policies in the [requirements registry](../src/lbrecon/requirements.py).
The optional [analyst agent](../foundry/analyst_agent.py) is a separate Code
Interpreter demonstration with explicit upload approval, not the engine.

## Trust boundaries and infrastructure

- **Approved local device:** exports, overlays, reports, pseudonymization mapping,
  comparison and human decisions stay private.
- **Local inference:** Foundry Local or Ollama must expose an already-running
  compatible endpoint. A provider label alone does not establish locality.
- **Cloud inference:** Foundry uses Entra authentication. Aggregate and row-level
  execution require distinct approvals; infrastructure approval grants neither.
- **Monitoring:** the engine has no telemetry; direct-model triage initializes no
  tracing. Aggregate AI review has opt-in status-only logging. The Agent Service
  hybrid requires explicit metadata-only spans. See the
  [tracing contract](./hybrid-agent.md#tracing-and-performance) for verification
  boundaries; custom span ingestion is not proof of a native Foundry trace tree.

[Infrastructure](../infra/main.bicep) provisions an optional resource group,
Foundry account/project/model deployment, monitoring and a resource-scoped
Foundry User role. Account child operations are serialized. The CLI and reviewer
workflow still run locally; no web app, GPU host or source-system credentials
are provisioned. See [operations](./operations.md) for parameters and safe checks.
