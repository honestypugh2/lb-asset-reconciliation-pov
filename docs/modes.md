# Validation modes

All modes preserve the [requirements](./requirements.md). The engine reads exports
only; Asset Management verifies suggestions. Neither rules nor AI update source
systems.

## Rules only

The three source types are Asset Lifecycle Management (ALM) assets,
Configuration Management Database (CMDB) configuration items and SentinelOne
discovery observations, with one folder per historical snapshot.
Input contracts report bad/missing values; normalization and approved
rules determine serial matches, report flags and reasons. Standard columns/order
are checked before Excel/CSV output. Some rows belong in supporting or data-quality
sheets rather than Report 1. No model is called.

Flags identify review findings, not proven errors. Counts describe report rows
or findings, not unique devices across sheets. See [flag meanings](./rules.md#reading-flags).

Same inputs, effective rules, options and engine version reproduce report cell
values. XLSX bytes and timestamped manifest metadata are not promised identical.
`make reproduce-v3` is a compatibility alias for `make reproduce`: it needs an
approved private reference fingerprint, not a built-in customer workbook. Reference
verification excludes `Read_Me` and reports extra sheets separately. See
[reproducibility](./reproducibility.md).

## Hybrid

There are two implemented inference paths: direct-model triage through a selected
provider, and the separate [versioned Foundry policy prompt agent](./hybrid-agent.md).
Both start with saved engine reports and leave their flags unchanged.
The hosted Agent Framework workflow that would call the engine as a tool is
[future work](./hybrid-agent.md#target-foundry-hosted-agent-framework-orchestration).

Rules remain authoritative. Triage selects all `REVIEW`/`DISCREPANCY` families by
default; explicit `--flags` can restrict this. `ROWS` limits the sample, default 50.
The population comes from the run, not an assumed customer-specific count.

Per-snapshot assignment/login evidence is pseudonymized; serials and device names
are not sent. Compact runs retain structured evidence independently of display
columns. The model may suggest an observed user, keep the current assignment,
send to a reviewer, or abstain. Invented users and malformed replies become human
review; transport failures are logged distinctly.

Tagged AI outputs never change rules flags. `make hybrid-review TAG=<tag>` reads
hash-validated triage results, prompts for approve/reject/edit, and writes separate
decision/hand-off CSVs. KEEP suggestions use actual latest ALM evidence; a blank
assignment or abstention cannot be approved as an assignment. A reviewer must
verify evidence or explicitly edit. This is not an automated source-system update.

## Foundry, Foundry Local and Ollama

The shared client supports OpenAI-compatible chat endpoints. Cloud Foundry uses
Entra authentication and a deployed model. Local providers require an already
running compatible endpoint; the native Foundry Local SDK alone does not guarantee
that endpoint. No model service, model download or GPU VM starts automatically.

`LLM_PROVIDER` selects a provider unless overridden by `--provider`. Configure
endpoints privately. Locality is verified from the endpoint, not its provider name;
trusted Windows/WSL hosts require explicit device-local verification.

Run `triage-ollama`, `triage-foundry-local`, and `triage-foundry` on matching samples,
then `compare-llm`. Different served models are allowed; evidence/prompts/privacy
must match. Comparison includes missing rows, invalid/failed outputs, guardrails,
median/p95 latency, and pairwise action/user agreement. Suggestion precision needs
reviewed private truth; unknown metrics stay unavailable. Model confidence and
provider agreement do not prove correctness.

Cloud row processing requires separate authorization and `ALLOW_ROW_DATA=1`.
Infrastructure approval does not authorize data transfer or model invocation.

## Historical explanation and AI review

`--review-edition` writes separate run-derived Excel/HTML companions. Optional
`ai-review` sends allowlisted aggregates only and validates metric/requirement
citations. It cannot certify individual ownership, resolve policy ambiguities or
approve changes. It requires an explicit provider/model and cloud approval where
applicable. Outputs are isolated, advisory and private.

## Test evidence

`make validate` is the local quality gate. `make test-modes` exercises synthetic
rules-only workbooks, fake-provider hybrid triage, guardrails, provenance, comparison
and real human-workflow request/resume APIs. Live inference/quality is a separate,
authorized test. Historical customer counts and encrypted reference workbook
contents are not established by synthetic tests.

See the [runbook](./runbook.md) for executable commands.
