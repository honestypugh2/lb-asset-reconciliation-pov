# Project documentation

This documentation describes how the reconciliation tool works, how to run it,
and how to interpret its outputs. It is not a record of prompts, repository
creation, customer engagements, deployment outcomes, or private inventory.

## Start here: one path per task

1. **Run and review exports:** follow the [runbook](./runbook.md).
2. **Understand the implementation:** start at [architecture](./architecture.md).
3. **Understand the existing Foundry hybrid end to end:** read the
   [current-state walkthrough](./hybrid-agent.md). Commands for the other model
   utilities remain in the [Foundry command reference](../foundry/README.md).
4. **Plan additional Foundry capabilities:** use the separate
   [completion roadmap](./foundry-completion-plan.md), not the current-state guide.

## Reading the results

The engine compares exported evidence; it does not discover live inventory or
prove ownership. A report flag asks for review, not an automatic correction.
Specification PASS and synthetic tests check the implementation, not business
accuracy. Counts are report rows/findings unless explicitly labeled otherwise;
do not sum sheets as unique devices.

Use [rules and flag meanings](./rules.md#reports) to interpret a workbook.
Use [evaluation boundaries](./hybrid-agent.md#evaluation-and-pilot-gates) to
distinguish tested code, saved inference and quality measured against reviewed
answers. The current Foundry prompt agent and local console-review workflow
are separate from the [future hosted workflow](./hybrid-agent.md#target-foundry-hosted-agent-framework-orchestration).

The table below is a reference catalog, not a second onboarding sequence.

| Document | Audience and purpose |
|---|---|
| [Architecture](./architecture.md) | Components, trust boundaries, data flow and editable draw.io diagrams |
| [Reference design and workflows](./reference-design.md) | Five-lane reference view, five named workflows, R/A-G patterns, implementation/future boundaries and embedded diagrams |
| [Solution patterns](./solution-patterns.md) | Nine Azure-style views, implementation status and solution trade-offs |
| [Runbook](./runbook.md) | Operators: prepare exports, run checks, inspect reports and review suggestions |
| [Modes](./modes.md) | Rules-only, hybrid, model comparison and aggregate AI review |
| [Agent Service hybrid](./hybrid-agent.md) | Policy-grounded prompt-agent batches, safeguards and the metadata-only tracing contract |
| [Foundry completion plan](./foundry-completion-plan.md) | Steps and acceptance gates for typed Decision scoring, managed evaluations, model routing and trace verification |
| [Rules](./rules.md) | Rule owners: matching, duplicate handling, lifecycle and assignment semantics |
| [Requirements](./requirements.md) | Reviewers: fixed report contracts, evidence coverage and unresolved policies |
| [Reproducibility](./reproducibility.md) | Compare a candidate with an approved private workbook reference |
| [Reuse](./reuse.md) | More snapshots, YAML checks, run differences and optional Polars pilot |
| [Operations](./operations.md) | Optional providers, Azure infrastructure, configuration and authorization |
| [Engineering standards](./engineering-standards.md) | Maintainers: dependency baseline, tests, code boundaries and contracts |
| [Component reference](./patterns.md) | Map architectural responsibilities to source modules |

Additional references: [input contract](../data/raw/README.md),
[model components](../foundry/README.md), [contributing](../CONTRIBUTING.md),
and [security](../SECURITY.md).

## Documentation and sharing policy

Keep the documents above in source control: they support the product and its users.
Keep the following out of the shareable repository:

- Original prompts, scaffold instructions, agent customization and generation
  transcripts: ignored `project-authoring/` or local tool configuration.
- Customer correspondence and engagement notes: ignored `engagement-notes/`.
- Exports, truth samples, reports and fingerprints: ignored data/output/expected paths.
- Credentials, deployment settings and resource-specific deployment records:
  ignored `.env`, `.env.azure`, and `.azure/`.

Local `AGENTS.md`, `CLAUDE.md`, agent skills and GitHub prompt/instruction folders
are ignored; the sharing scanner rejects them if Git nevertheless tracks them.
Contributor documentation, CI workflows and the pull-request template are
product-maintenance assets, not generation transcripts.

Non-README guides use lowercase kebab-case filenames. Keep references consistent
when renaming guides; `README.md` retains the conventional index filename.

Ignore rules do not remove already-tracked files and do not filter manual ZIPs.
Run `make secret-scan` and inspect the intended file list before sharing.
The scanner rejects force-tracked private directories, local configurations and
compressed exports regardless of the ignore rules. It rejects non-reserved email
domains; synthetic examples use `example.com`, `example.org`, `example.net` or
`example.test`. A git-ignored `config/sharing-deny.local.txt` can hold additional
organization terms/domains, one per line; it is loaded automatically. The `--deny`
option accepts additional private lists. Never put real names into scanner code
or test fixtures. An ordinary commit does not erase previously committed content:
review the Git history before distributing the repository itself.
The scanner enforces known exclusions and secret patterns; it cannot recognize
every arbitrary personal name or authoring transcript. Human review is still required.

### Why the sharing scanner is a script

[scan_public.py](../scripts/scan_public.py) is a small repository-specific policy
check, **already executed in CI** by the [GitHub Actions workflow](../.github/workflows/ci.yml)
and locally by [pre-commit](../.pre-commit-config.yaml) and `make validate`.
CI is the execution/enforcement layer; the script defines the rules. Generic
secret scanners can detect credentials but do not know that this project forbids
private output files, customer exception lists or organization terms. Azure
deployment services cannot replace a source-repository sharing gate.

Keep both: enable GitHub secret scanning/push protection where available and
require the Validate status check through repository rulesets. Those settings are
administrator actions, not automatically enabled by committing workflow YAML.
CI runs after a push and cannot undo a disclosure; local hooks, history review and
appropriate push protections remain necessary. None guarantees that every
arbitrary personal name is detected.
