# Exported-evidence review requirements

This guide explains what the reports and review companions can demonstrate,
and which questions still need a policy decision or human investigation.
"Evidence available" means there is material to review, not that the requirement
has automatically been met.

ALM is Asset Lifecycle Management; CMDB is Configuration Management Database.
Their exports describe recorded assets and configuration items (CIs).
SentinelOne supplies discovery observations. None is a live connection here.
In the table, R1, R2 and R3 refer to the three fixed standard reports;
R3b/c are the supporting ALM-only and CMDB-only sheets. DQ means data quality.

## Requirement registry

`lbrecon.requirements.REQUIREMENTS` is an immutable tuple of frozen `Requirement`
records (`id`, `title`, `ask`, `evidence`, `unresolved_policy`). Optional advisory
agents can import it without networking or reading row-level records.

| ID | Preserved ask | Run evidence / limitation |
|---|---|---|
| REQ-01 | Source presence and active discovery | R2, R3b/c and discovery DQ; absence does not establish retirement |
| REQ-02 | Assignment consistency | Official R1; login is use evidence, not ownership |
| REQ-03 | User-to-device exceptions | R1 and multi-device users, including exported exception tags |
| REQ-04 | ALM assignment authority | Latest actual ALM evidence and queue authority columns, including genuine blanks |
| REQ-05 | Lifecycle and no-action review | Official lifecycle/flags remain available, including no-action rows |
| REQ-06 | High-priority discovery conflicts | R2 engine flags retained in queue |
| REQ-07 | Computer/tablet tagging | Official device tags retained; computers-only exclusion disclosed |
| REQ-08 | Read-only manual verification | All queue findings are suggestions to verify; no source writes |
| REQ-09 | Three standard reports and exact columns | Current CSVs rechecked using `spec.py`; recorded checks must all PASS |
| REQ-10 | Independent status and substatus | R2 independent checks retained |
| REQ-11 | Compact histories / more than three snapshots | Structured evidence required; display histories never parsed as source values |
| REQ-12 | Four mismatch pairs, latest exceptions and gaps | R3 preserved unchanged, plus R3b/c |
| REQ-13 | Run differences | Separate diff workflow; a single run does **not** demonstrate run changes |
| REQ-14 | Confirm configured status/substatus expectations against approved export vocabulary | **Unresolved** until the policy owner confirms the mapping; configuration is not approval |
| REQ-15 | Observed-login snapshots versus every required period of the agreed historical window | **Unresolved** policy decision |
| REQ-16 | Approved CI status equivalents | **Unresolved** policy decision |

The generated Requirements sheet reports **EVIDENCE AVAILABLE - VERIFY**,
**NOT DEMONSTRATED**, or **POLICY UNRESOLVED**, never automatic fulfillment.
An optional `ai_review.json` is mentioned only if present; it cannot upgrade these
statuses. No customer-specific people, vocabulary approvals or live-system results
are encoded in this registry.

## Integration

```python
from pathlib import Path
from lbrecon.review_edition import write_review_edition

xlsx, html = write_review_edition(Path("output/SYNTHETIC"))
```

Run this after the standard CSV/manifest writer and structured evidence writer.
Files are separate companions:
`Asset_Reconciliation_<run_id>_Review.xlsx` and
`Asset_Reconciliation_<run_id>_Review.html`. Existing reports and manifest are
read-only and unchanged. Artifacts remain **PRIVATE unless independently verified
synthetic**; this API does not publish, deploy, or connect to source systems.

Every report in manifest `row_counts` must exist and have the stated row count.
The standard three reports, spec checks, summary, multi-device users,
relationship gaps, proposed assignments and the five standard DQ sheets must be
declared, including empty DQ sheets. Current column order
and exception checks are recomputed, not inferred from a historical PASS claim.
Provenance lists manifest input hashes without reopening original inputs, and
computed hashes of current report CSVs.

`report_evidence.json` is loaded through `lbrecon.evidence.load_evidence`, which
checks schema version and Report 1 hash. Its run ID and snapshot labels must match
the manifest. Each record has `serial_number`, `serial_key` and per-snapshot
`snapshot`, `has_alm`, `assigned_to`, `observed_login`, `install_status`,
`substatus`, `discovered`, `last_active`. Latest ALM authority means the last
snapshot with `has_alm=True`, **not** the last nonempty assignment. CI assignment
never supplies authority. Use the queue's `latest_actual_alm_assignment`, not the
display value from older Report 4 outputs that could reflect a historical fallback.
New Report 4 outputs preserve the latest actual ALM assignment, including blanks.

Legacy noncompact runs use only explicitly numbered status/substatus and
assignment columns; status/substatus presence is inferred and clearly qualified.
Entirely blank ALM status and absent ALM are ambiguous in that legacy format.
Compact runs without structured evidence fail with regeneration guidance.

## Queue scope and bounded rendering

The unified queue brings findings from several reports into one review list;
it is not a deduplicated asset inventory. A flag signals a review question, not
a proven source-system error.

The unified queue includes actionable R1/R2 flags, all mismatch/relationship rows,
multi-device users, proposed assignments and **all** DQ rows. Counts are findings,
not deduplicated devices. OK/VALIDATED/NO ACTION rows remain in official sheets.
Optional `X_` checks remain separate sheets and are explicitly excluded from this
queue; computers-only filtering is also disclosed. No completeness beyond the
exported run artifacts is claimed.

Excel contains every included row; self-contained HTML previews at most 200 rows
per section and states the full count. It contains no scripts or external
resources. HTML escapes every field; Excel neutralizes formula-like strings,
including leading whitespace and report headers. Oversized artifacts (100 MB),
runs (250,000 source-report rows), illegal Excel control characters and oversized
cells fail rather than silently discarding evidence.
