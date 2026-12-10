# Reconciliation rules

[config/rules.yaml](../config/rules.yaml) defines the default business rules.
[spec.py](../src/lbrecon/spec.py) defines the fixed report columns.
Review defaults against each customer's export vocabulary before using results.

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

| Report | Behavior |
|---|---|
| User assignment | Includes serials found in both ALM and discovery; compares assignment and observed login across snapshots |
| Multi-device users | Flags non-shared logins observed on at least `multi_device_threshold` devices; labels configured exceptions |
| Status | Evaluates install status and substatus independently against discovery |
| Mismatch | Compares ALM and CMDB CI name, assignment, status, and substatus; excludes full matches |
| Proposed assignments | Uses configured assignment rules first, then consistent single-login evidence; suggestions only |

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
