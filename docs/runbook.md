# Running a reconciliation

Use this workflow to turn approved CSV exports into a private review workbook.
The tool does not connect to ServiceNow or SentinelOne. Findings guide human
investigation; they are not instructions to correct a record automatically.

1. Prepare Python 3.12 and install the core environment with
   `uv sync --frozen --no-dev`. See the [quick start](../README.md#quick-start).
2. Place approved exports in one ISO-date folder per snapshot under `data/raw/`,
   following the [input contract](../data/raw/README.md). ZIP exports can be staged
   with `make stage ZIPS="path/to/exports.zip"`.
   Set your source filenames or globs in ignored `.env` using
   `LBRECON_ALM_FILE`, `LBRECON_CMDB_FILE`, and `LBRECON_DISCOVERY_FILE`.
   Use `--env-file /private/path/inputs.env` for a different file.
3. Review [default rules](./rules.md). Supply a private overlay only when needed.
4. Validate configuration and run:

   ```bash
   uv run --no-dev lbrecon --check-config
   uv run --no-dev lbrecon --data data/raw --out output --run-id review
   ```

5. Open `output/review/Asset_Reconciliation_review.xlsx`. Start with
   `0_Spec_Check`, then `Summary` and the data-quality sheets.
   The engine refuses to write a workbook when specification checks fail unless
   explicitly overridden with `--no-strict`. That override is diagnostic, not
   acceptance of a failed workbook; a normal deliverable requires all PASS.
6. Filter `review_flag` and inspect `reason`. Check source evidence for proposed
   assignments; Asset Management verifies every suggestion. Use the
   [report populations and flag guide](./rules.md#reports), not the flag alone,
   to interpret a finding.
7. Retain the manifest with the workbook. It records input hashes, rules sources,
   effective rules hash, snapshot details, and `writes_to_source_systems: false`.
   Confirm the listed rules sources match the intended configuration.
8. Use approved channels and retention policies for reports and raw exports.
   Remove only the specific local copies authorized for deletion.

For more snapshots, extra YAML checks, or run-to-run comparisons, see [reuse](./reuse.md).
For reference verification, see [reproducibility](./reproducibility.md).
Azure and AI are optional; no model access is needed for the steps above.

Do not add sheet totals as a device total. Counts describe report rows/findings;
the same serial can appear in several sheets, and the multi-device sheet counts
users. `VALIDATED`, `OK` and `NO ACTION` describe the rules' assessment of available
exports, not verified ownership or proof of the current live asset state.

## Maintainer verification before enabling additional modes

The core operator path above does not need all AI/development dependencies.
Maintainers use the full frozen environment before enabling model workflows:

```bash
uv sync --frozen --all-extras --group dev
make validate
make test-modes
make benchmark
# Retain a small, synthetic workbook/evidence run for authorized model tests:
make synthetic-run RUN_ID=synthetic
```

Mode tests use synthetic three-, four-, and six-snapshot exports and fake model
clients. They check workbook cell values/specification, input immutability,
pseudonymized evidence, three provider paths, comparison/truth scoring, and human
approval of tagged AI suggestions. They do not establish live model quality.

## Hybrid and provider comparison

This section runs **direct-model triage**, not the versioned Agent Service
policy agent. Use the [Agent Service walkthrough](./hybrid-agent.md#execution-and-recovery)
for that separate path. Neither path is the future hosted Agent Framework
orchestrator; today the engine and command runners execute locally.

Generate a run first, then configure already-running local endpoints privately:

```bash
make triage-ollama RUN_ID=review ROWS=50 MODEL=<served-model>
make triage-foundry-local RUN_ID=review ROWS=50 MODEL=<served-model>
# Only after separate approval for row-level cloud processing:
make triage-foundry RUN_ID=review ROWS=50 MODEL=<approved-deployment> ALLOW_ROW_DATA=1
make compare-llm RUN_ID=review
# Optional verified private truth:
make compare-llm RUN_ID=review TRUTH=data/truth/known_answers.csv
make hybrid-review RUN_ID=review TAG=ollama ROWS=50
```

Use identical row limits/filters across providers. Comparison rejects different
report/sample/evidence hashes. It reports coverage, errors, guardrails, latency,
agreement and optional suggestion precision; agreement is not correctness.
Human decisions go to a separate private review directory; source reports and
systems remain unchanged. No fixed customer row count is assumed.
Reviewed labels are required for quality scoring. A successful call, valid JSON
or a passed local safeguard is not a measured correct assignment.

For long authorized cloud runs, inspect the deployment's request-per-minute limit
and pace row requests accordingly. For example, a 10-request/minute limit needs
at least 6 seconds between starts; allow additional headroom:

```bash
uv run --env-file .env.azure python -m foundry.triage \
  --run-dir output/review --provider foundry --tag cloud-full \
  --max-rows <approved-row-limit> --request-interval 6.5 --allow-row-data
# After interruption, repeat the same command with --resume.
```

`triage_progress.json` is atomically updated after every row and contains private
partial results. Resume validates report/sample/evidence/prompt/provider/model
provenance and preserves recorded rows, including explicit error outcomes.
Changed inputs require a new tag. Completed CSV/manifest files appear only after
the loop finishes; partial checkpoints are not completed evaluations.
Existing tags require `--resume` or a new tag, never silent overwrite.
The cloud SDK makes up to five retries for transient errors, honoring supported
retry headers. An unsupported temperature parameter is retried once without it
and omitted for subsequent calls on that client. Errors remaining after retries
stay visible as human-review fallbacks, not successful AI decisions.

For separate explanatory companions and aggregate-only AI review, see
[modes](./modes.md) and [Foundry components](../foundry/README.md).
For the separately versioned prompt-agent path with required metadata-only
Application Insights tracing, policy safeguards and independent batches, see
[Agent Service hybrid](./hybrid-agent.md). Use a new tag; never change the prompt
inside an active baseline run.
Review HTML includes a run-derived results dashboard, flag meanings and next
steps, hybrid selection breakdown, source-export inventory, specification checks
and policy limitations. Full evidence tables are collapsed previews; Excel
retains all rows. It does not claim that a hybrid run has completed.

To generate a separate guided explanation without rewriting workbooks or the
existing review HTML (for example during an active hybrid run):

```bash
uv run python -m lbrecon.review_edition output/review --explanation-only
```

This writes `Asset_Reconciliation_<run-id>_Explained.html`. It is offline and
script-free; counts come from the selected run rather than a historical template.

## Clarify an existing customer readout

For a plain-language revision of an existing presentation, use:

```bash
uv run python -m scripts.clarify_readout \
  --run-dir output/<run> \
  --source output/<run>/existing-customer-readout.html \
  --agent-verification output/<run>/triage/<tag>/Execution_Verification.json \
  --out output/<revision>/Asset_Reconciliation_Complete.html
```

`--source` is required to preserve the original styling, detailed flag meanings
and saved prompt/schema. `--agent-verification` is optional; supply it only for
the saved run it verifies. The command writes a separate customer-facing
presentation with numbered workflows and refuses to overwrite an existing
output. It does not call a model or rerun reconciliation. A readability revision
is not new inference, policy revalidation or an ownership-accuracy evaluation.

## One customer presentation

When consolidating existing approved private readouts, use the architecture HTML
as the **layout template**, not a new presentation theme:

```bash
uv run python -m scripts.link_readouts --run-dir output/review
uv run python -m scripts.combine_readouts \
  --architecture output/review/templates/architecture.html \
  --results output/review/templates/results.html \
  --walkthrough output/review/foundry.html \
  --source-map output/review/Source_Results_Map.html \
  --out output/review/Asset_Reconciliation_Complete.html
```

The combiner expects the generated interactive architecture shell and structured
results template, not arbitrary HTML. It retains the architecture CSS, navigation,
inspector, diagrams and controls, adding results, workbook/flag guides, examples,
the complete Foundry walkthrough, evaluation boundaries, verification and embedded
source snapshots as sections of **one** document. Existing outputs are not overwritten.
Source snapshots describe the code at packaging time; original run hashes remain
the evidence for execution. Combining does not invoke models or evaluate accuracy.

Distribute only the combined HTML plus referenced CSV/XLSX/JSON evidence. Exclude
superseded HTMLs and private service checkpoints/manifests from the customer ZIP.
Keep earlier templates in ignored local archival storage, not project documentation.
The HTML's presentation assets are embedded; report downloads require the extracted
package, and public repository links require internet.

For authorized infrastructure provisioning, see [operations](./operations.md).
Use `RUN_ID=synthetic` for later live provider tests without private customer exports.
Creating a synthetic run does not invoke a model or authorize a cloud call.
