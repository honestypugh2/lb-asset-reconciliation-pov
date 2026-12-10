# Reproducing a reference run

The engine writes an Excel workbook, per-sheet CSV files, and `run_manifest.json`.
The manifest records input hashes, effective rules, snapshot counts, and the
specification result. Reuse the same exports, rules, and dependency lockfile when
checking reproducibility.

Reference fingerprints contain filenames, columns, row counts, and content hashes.
They may identify a private run even though they do not contain raw cell values.
Keep them in ignored `expected/`, not in a shareable repository.

## Preserve private rules when anonymizing

Making the public configuration generic must not change approved customer rules.
Keep customer-specific login prefixes, exception IDs, and assignment decisions in
ignored `config/rules.local.yaml`. Do not rewrite exported login values to match
generic placeholders.

When overriding `users.shared_login_patterns`, supply the complete approved list:
overlay lists replace the base list rather than append to it. A missing shared-login
pattern can change assignment flags, multi-device findings, and proposed assignments.
For an approved historical baseline, preserve its effective `rule_version` in the
private overlay as well.

Run `make check-config`, regenerate into a new run directory, and verify against
the existing fingerprint. Do not replace that fingerprint merely to hide a rule
change. Previously generated triage results remain tied to their original run;
they cannot be relabeled as results for the corrected baseline.

## Create a reference

After reviewing a run, create its fingerprint:

```bash
make run RUN_ID=reference
uv run python scripts/verify_run.py \
  --make-expected output/reference/Asset_Reconciliation_reference.xlsx \
  --data data/raw \
  --rules-sha "<effective_rules_sha256 from output/reference/run_manifest.json>" \
  --out expected/reference.json
```

The rules hash must come from that reference run's manifest. Omitting it skips the
effective-rules comparison; use it when verifying a complete reference baseline.

## Verify another run

```bash
make run RUN_ID=candidate
make verify RUN_ID=candidate EXPECTED=expected/reference.json
```

`make reproduce RUN_ID=candidate EXPECTED=expected/reference.json` runs the engine
and verification together. The reference must already exist.

Verification compares input hashes, the recorded effective rules hash, and each
reference sheet's columns, row count, and cell-value hash. `Read_Me` is excluded
because it is documentation. Additional sheets are listed as `EXTRA`.
Manifest timestamps and workbook binary metadata are not compared.

| Exit code | Meaning |
|---|---|
| 0 | Reference inputs, rules, and sheets match |
| 1 | A reference input, rule hash, or sheet differs |
| 2 | The candidate workbook or manifest is missing |

Review differences before replacing a reference. Tests in
[test_verify_run.py](../tests/test_verify_run.py) use synthetic workbooks only.
