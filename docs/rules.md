# Reconciliation rules

[config/rules.yaml](../config/rules.yaml) defines the default business rules.
[spec.py](../src/lbrecon/spec.py) defines the fixed report columns.
Review defaults against each customer's export vocabulary before using results.

ALM means Asset Lifecycle Management: the asset records exported from ServiceNow.
CMDB means Configuration Management Database: the related configuration-item
(CI) records. SentinelOne provides discovery and login observations. ALM supplies
assignment authority; CMDB and observed logins are comparison evidence.

## Matching and input quality

- Serial keys are trimmed, upper-cased, and stripped of configured characters.
- The optional leading-`S` correction applies to ALM and CMDB serials only when the
  stripped serial exists in SentinelOne. Each correction is reported.
- Blank serials and duplicate keys are surfaced in data-quality sheets. ALM and CMDB
  comparisons use the first duplicate; SentinelOne uses the most recent activity.
- Assignment user ids are extracted from parentheses and compared case-insensitively.
- Missing required export columns stop the run; invalid row values appear in
  `DQ_Input_Contract`.

## Reports

| Report | Population and behavior |
|---|---|
| User assignment (`1_User_Assignment`) | Includes serial keys present in ALM and discovery somewhere in the supplied window, not necessarily in the same snapshot; compares assignment and observed login per snapshot |
| Multi-device users (`1b_Multi_Device_Users`) | One row per non-shared login meeting `multi_device_threshold` in at least one snapshot; labels configured exceptions |
| Status (`2_Status`) | Includes ALM serial keys across the window, subject to `--computers-only`; evaluates install status and substatus independently against the configured discovery basis |
| Mismatch (`3_Mismatch`) | Compares latest-snapshot ALM and CMDB CI name, assignment, status, and substatus; includes only matched serial keys with at least one differing field |
| Relationship gaps (`3b_ALM_only`, `3c_CMDB_only`) | Latest-snapshot serial keys present in only one of ALM or CMDB |
| Proposed assignments | Uses configured assignment rules first, then consistent single-login evidence; suggestions only |

Counts refer to each report's rows, not a unique fleet total. The same serial can
appear in several reports, one mismatch row can involve several fields, and
data-quality rows can repeat a serial across sources or snapshots. The
multi-device report counts users, not devices. Only metrics explicitly labeled
unique serials should be read that way.

### Reading flags

| Flag or check | What it means — and what it does not mean |
|---|---|
| `VALIDATED` | All available nonblank login observations matched the assignment recorded for their snapshots; missing observations are not checked and ownership is not proven |
| `DISCREPANCY` and its variants | Assignment and observed login differ in the recorded evidence; inspect the reason and history before deciding whether a correction is needed |
| `REVIEW` and its variants | A rule requires investigation, for example an unassigned record, multiuser assignment or lifecycle conflict; this is not a proven error |
| `NOT OBSERVED` / `SHARED LOGIN` | No login was recorded, or only shared/generic logins were observed; neither identifies an owner |
| `OK` | Discovery evidence and both configured lifecycle expectations agree; the configuration still needs policy approval |
| `MANUAL VERIFY` | The asset has the expected install status but is absent from the chosen discovery scope; check export coverage and actual lifecycle |
| `NO ACTION` | No discovery-based exception was raised under the chosen routing; inspect the pair and reason, including the fallback described below |
| `0_Spec_Check`: `PASS` | The checked report structure and consistency constraints passed; this is not an ownership or live-system accuracy check |

`review_flag` is the overall routing label; `reason` explains the row.
Report 2 also has separate `status_check` and `substatus_check` fields.
These are `n/a` when not independently assessed, not silently passed.

The current assignment shown in new proposed-assignment outputs comes from the
latest snapshot containing an actual ALM record, including blank assignments.
It does not fall back to an older nonblank value. Preserve historical outputs
and generate a new version when adopting this correction.

Default discovered-computer values are install status `in use` and substatus
`deployed`. Configured retired/disposed and missing/lost combinations can require no
action when not discovered. Discovery of records marked retired, missing, in stock,
or in transit requires high-priority review.

Status comparisons do not map different ALM and CMDB vocabularies to one another.
Absence from discovery means absent from the supplied export, not proof of retirement.
The discovery window depends on how the customer generated the export.
The workbook records effective configured expectations, not an assumed export
window or an assertion that the configuration is approved policy. The NO ACTION
flag also covers the current fallback for other undiscovered states; verify the
actual pair instead of assuming every such record matches an explicit no-action
configuration entry.

Shared, generic, and administrator logins are labeled, not used as ownership proof.
The default elevated-account example is `^elevated-`. Configure any customer-specific
prefixes in a private overlay; version `0.2.1` replaces the legacy customer-specific prefix.
Overriding `shared_login_patterns` replaces the entire base list.
Department prefixes, named operational accounts and concrete badge examples are
not public defaults. Migrate the complete effective list to the private overlay
before adopting generic defaults; do not silently change existing classifications.
Non-computers are tagged; `--computers-only` filters them from Report 2.
Inactive lifecycle labels use configured status and substatus lists.

## Status assessment modes

The backward-compatible defaults are `status.discovery_basis: any_snapshot` and
`status.unlisted_undiscovered: no_action`. They preserve historical routing.
Select `final_snapshot` in an approved overlay to compare final-period discovery
with final-period ALM lifecycle values. If the ALM record is absent from that
period, the result is REVIEW with independent checks `n/a`, not a current-state
claim based on older ALM data. All snapshot history columns remain available.

Export presence is discovery evidence, not proof of current activity. Inspect
Last Active and agree export filters or an activity cutoff before describing a
device as currently active. Earlier discovery followed by retirement is not
itself a final-period discovery conflict.

Select `status.unlisted_undiscovered: review` to refer undiscovered combinations
without an explicit no-action pair. Expected install status still yields MANUAL
VERIFY even if substatus differs. Explicit no-action pairs remain NO ACTION;
neither outcome certifies correctness. Configure engagement decisions privately
and distinguish provisional operator settings from customer-approved policy.

`VALIDATED` means assignment matched available recorded login observations.
Missing logins do not prove a mismatch, continuous usage, or ownership. Known
technician/shared logins remain evidence requiring human interpretation; do not
automatically dismiss assignment differences or expand advisory AI scope.

## Customer-specific configuration

Copy [rules.local.example.yaml](../config/rules.local.example.yaml) to the ignored
`config/rules.local.yaml` and supply approved exception ids or assignment rules.
Nested mappings merge; lists replace base lists. `--no-overlay` runs base rules only.

```bash
uv run lbrecon --check-config
uv run lbrecon --check-config --no-overlay
```

Every manifest records rules filenames, their hashes, and the effective rules hash.
Do not commit customer values. Increment `rule_version` for business-rule changes,
update this document, and validate with synthetic tests.

## Interpretation

Every proposed change requires Asset Management verification. Last logged-in user
is evidence of use, not proof of assignment. No report or optional AI component
updates ServiceNow or SentinelOne.
