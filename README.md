![Hardware Asset Reconciliation: rules decide, Foundry assists, people verify.](./docs/assets/header-banner.svg)

# Hardware Asset Reconciliation

**Rules decide. Foundry assists. People verify.**

This tool compares exported hardware inventory records and produces Excel and
CSV reports for Asset Management to review. It reads dated ServiceNow Asset
Lifecycle Management (ALM) asset exports, Configuration Management Database
(CMDB) configuration-item exports, and SentinelOne discovery exports.
It helps reviewers find assignment differences, lifecycle questions, missing
relationships and input-quality issues.

**It reads files, not live asset systems. It never connects to or updates
ServiceNow or SentinelOne.** A flag is a review finding, not a proven error.
Last logged-in user is evidence of use, not proof of ownership.

| Who or what | Responsibility |
|---|---|
| Local rules engine | Apply configured rules consistently and produce the baseline reports; no network or model required |
| Existing Foundry policy agent | Optionally suggest review actions from approved, minimized evidence; local checks reject unsupported suggestions |
| Asset Management | Investigate findings, verify proposed changes and decide what to hand off through normal administration processes |

The Foundry path uses cloud services; the rules engine and offline readouts do
not. The current agent is a versioned prompt agent with no tools. A hosted
Agent Framework workflow that calls the engine is a **future design**, not the
current agent's execution model.

## What the reports mean

| Report | Review question | Sheets |
|---|---|---|
| 1 — User assignment | Does recorded assignment agree with available login observations across snapshots? Which users appear on multiple devices? | `1_User_Assignment`, `1b_Multi_Device_Users` |
| 2 — Status | Do install status and substatus independently agree with the configured discovery rules? | `2_Status` |
| 3 — Mismatch | Which latest-snapshot ALM/CMDB field pairs differ, and which serials occur in only one source? | `3_Mismatch`, `3b_ALM_only`, `3c_CMDB_only` |
| 4 — Proposed assignments | What assignment might be appropriate under configured rules or consistent login evidence, subject to verification? | `4_Proposed_Assignments` |
| Data quality | What input issues, duplicate serials or formatting artifacts need investigation? | `DQ_*` |

Start with `0_Spec_Check`, then `Summary` and the relevant report's `review_flag`
and `reason`. All specification checks must be PASS for a normal deliverable;
they check report structure and consistency, **not ownership accuracy**.
`VALIDATED` means available assignment/login observations matched.
`NO ACTION` means no discovery-based exception was raised under the selected
rules; it does not certify the asset's state.

Counts describe report rows or findings, not a deduplicated device total.
The same device can appear in several sheets; multi-device sheets count users,
and data-quality sheets can contain repeated source/snapshot findings.
Explicitly labeled unique-serial metrics are separate. See the
[report and flag guide](./docs/rules.md#reports) for populations and limitations.

## Quick start

For an offline operator run, use Python 3.12 and uv. No Azure account, AI
dependencies, development tools or model service is required:

```bash
uv sync --frozen --no-dev
uv run --no-dev lbrecon --check-config --no-overlay
uv run --no-dev lbrecon --data data/raw --out output --run-id review --no-overlay
```

1. Put each snapshot's three CSVs in an ISO-date folder under `data/raw/`.
   Copy [`.env.example`](./.env.example) to ignored `.env` and set
   `LBRECON_ALM_FILE`, `LBRECON_CMDB_FILE`, and `LBRECON_DISCOVERY_FILE` to your
   filenames or filename globs. Generic defaults work without an env file.
   See the [input layout and headers](./data/raw/README.md).
2. Review [default rules](./docs/rules.md). For customer-specific exceptions, copy
   [the overlay template](./config/rules.local.example.yaml) to ignored
   `config/rules.local.yaml`. Omit `--no-overlay` to use it.
3. Open `output/review/Asset_Reconciliation_review.xlsx` and follow the report
   guide above. Failed specification checks stop workbook creation by default.

Outputs include a workbook, per-sheet CSVs, and `run_manifest.json`.
Standard report columns and sheet names are fixed by [spec.py](./src/lbrecon/spec.py).
The offline engine uses pandas, openpyxl, PyYAML, pydantic, and python-dotenv.
`python -m pip install .` (or `-r requirements.txt`) installs the project into
an isolated Python 3.12 environment using dependency ranges, not the uv lock.
An installed wheel includes generic default rules. Outside a checkout, use
`--config /path/to/rules.yaml` for explicit configuration and its private overlay;
missing explicit files are errors. No customer overlay is bundled.
Contributors use `make setup`
(`uv sync --frozen --all-extras --group dev`) and `make validate`; see
[contributing](./CONTRIBUTING.md).

## Documentation

- [Runbook](./docs/runbook.md): the operator path, from exports to human review.
- [Architecture](./docs/architecture.md): the architecture entry point and diagram catalog.
- [Foundry hybrid walkthrough](./docs/hybrid-agent.md): current data, prompt, output, safeguards and evaluation boundaries.
- [Foundry + Agent Framework orchestration target](./docs/hybrid-agent.md#target-foundry-hosted-agent-framework-orchestration): how a hosted workflow calls the rules engine and scales without giving models authority over reports.
- [Documentation index](./docs/README.md): rules, contracts, reference views and engineering references.

## Quality gates

```bash
make validate
make dependency-scan
make sbom
```

See [contributing](./CONTRIBUTING.md) and [security](./SECURITY.md).
Tests use synthetic data only. Passing tests, valid model responses and local
policy checks show code behavior, not accurate real-world ownership. Accuracy
measurement requires independently reviewed labels. The saved-agent evaluation
adapters support local and managed scoring, but implemented options are not
evidence that a live managed evaluation ran. Optional Azure resources require
separate authorization; they are not required to run or test the engine.

## Sharing and data handling

**Share project files only, not the entire working directory.** Private exports,
reports, truth samples, rule overlays, `.env`, azd state, reference fingerprints,
and engagement notes are excluded from source control.
Local agent instructions, original prompts and generation history are excluded too;
they are not part of the project documentation. Keep them in ignored local
configuration or `project-authoring/`, not in files intended for sharing.
Git ignore rules do not exclude files from a manually created ZIP.

Keep engagement notes outside `docs/`, in ignored `engagement-notes/`.
Do not commit personal names, customer identifiers, user ids, or secrets.
Fictional test users are represented by generic identifiers, not personal names.
Product names, source-system fields, and the required license notice are retained.

## Historical AI review and review companions

The three required deterministic reports remain the authoritative baseline. Models
can explain findings and propose verification steps, but cannot certify ownership,
change flags, approve their own suggestions, or update source systems.

```bash
# Produce required reports plus separate run-derived Excel/HTML review companions.
uv run lbrecon --data data/raw --out output --run-id review --no-overlay --review-edition

# Optional aggregate-only historical AI review (requires a running model).
make ai-review RUN_ID=review PROVIDER=ollama MODEL=<installed-model>

# Row-level advisory triage, isolated by provider/model tag.
make foundry-triage RUN_ID=review PROVIDER=ollama MODEL=<installed-model> TAG=ollama-model
make foundry-triage RUN_ID=review PROVIDER=foundry_local MODEL=<served-model> TAG=local-model

# Compare matching tagged samples after model runs finish.
make compare-llm RUN_ID=review

# Synthetic, measured pandas/Polars pilot; never uses private exports.
make benchmark
```

Cloud aggregate AI review requires explicit `ALLOW_CLOUD=1`; cloud row triage
requires explicit `ALLOW_ROW_DATA=1` after customer authorization. Neither is
enabled automatically. See [Foundry components](./foundry/README.md) for model
selection, evaluation, telemetry and advisory output contracts.
The [policy-grounded Agent Service hybrid](./docs/hybrid-agent.md) adds versioned
prompt-agent execution, validated batches and default metadata-only tracing while
preserving the direct-model/provider baseline.

Structured private snapshot evidence is preserved independently of compact report
columns. Regenerate older compact runs before AI triage. Generated companions and
AI outputs remain private even when their headings are generic.

Polars is an optional YAML-check pilot (`--checks-backend polars`), not a replacement
of the standard report algorithms. Pandas remains the default until equivalence
and representative benchmarks justify a broader migration.

## Project layout

| Path | Purpose |
|---|---|
| [src/lbrecon/](./src/lbrecon/) | Contracts, normalization, checks, reports, CLI, and writer |
| [config/](./config/) | Generic rules, overlay template, and YAML check examples |
| [tests/](./tests/) | Synthetic regression, contract, and security tests |
| [scripts/](./scripts/) | Staging, verification, comparisons, setup, and sharing checks |
| [foundry/](./foundry/) | Optional model integrations; advisory only |
| [workflows/](./workflows/) | Local human-review request/resume and private hand-off |
| [infra/](./infra/) | Optional Azure Bicep templates |
| [docs/](./docs/) | Codebase and project documentation only |
