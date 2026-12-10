# Reusing the project

Use approved exports with the documented headers, review the default rules, and keep
customer values in private overlays. The core engine needs no Azure connection.

## More snapshots

Add one ISO-date folder per snapshot under `data/raw/`. Above three snapshots the
reports automatically collapse repeated values into change history.
Use `--compact` to request that view explicitly:

```bash
make run RUN_ID=historical
make run-12wk RUN_ID=extended
```

`run-12wk` is a convenience target for compact output; it does not schedule runs
or impose a twelve-week limit.

## Run-to-run differences

[diff_runs.py](../scripts/diff_runs.py) compares report CSVs and lists new, resolved,
and changed rows:

```bash
make diff OLD=baseline NEW=candidate
```

Outputs are written beneath `output/`. This is a report comparison, not an update
to the source systems.

Report 3 uses its explicit `serial_number (alm)` key. Finding-field comparisons
track `review_flag`, `reason`, `mismatch_fields`, YAML `mismatched_fields`, and
`finding` where present in both versions. Duplicate keys retain the first row.
The summary's `comparison_status` distinguishes `COMPARED`, `PRESENCE_ONLY`,
`MISSING_OLD`, `MISSING_NEW`, and `UNSUPPORTED_KEY`; non-full comparisons also
produce warnings. Missing/unsupported sheets have blank counts, not a misleading
zero-change result. Presence-only comparisons do not detect field changes.
This is not complete new/modified-source-record processing.

## Extra YAML checks

[config/checks/examples.yaml](../config/checks/examples.yaml) contains reusable examples.
Each check is validated before data is read and produces an `X_<id>` sheet.

| Kind | Behavior |
|---|---|
| `rule` | Rows from one source meeting every condition |
| `compare` | Serial-joined source rows whose field pairs differ |
| `presence` | Rows present or absent in another source |

Conditions support `in`, `not_in`, `blank`, and `regex`.
Compare normalizers are `text`, `user_id`, and `serial`.
Sources are `alm`, `cmdb`, and `s1`; snapshots can be `latest` or `all`.

```yaml
version: "1.0"
checks:
  - id: retired_but_active
    kind: presence
    title: Asset recorded as retired but active in discovery
    why: Review discovery evidence for a retired asset.
    left: alm
    right: s1
    where:
      - {column: install_status, in: [retired]}
    report_when: present
    show: [ci.name, substatus]
```

```bash
make checks RUN_ID=with-checks
make checks-only RUN_ID=extra-checks CHECKS=config/checks/examples.yaml
uv run lbrecon --check-config --checks config/checks/examples.yaml
```

Checks-only workbooks use `Historical_Checks_<run-id>.xlsx`. Additional checks do
not change the fixed standard report columns.

### Optional Polars check pilot

`--checks-backend polars` uses Polars filtering/joins for YAML checks only.
Normalization/condition semantics reuse the pandas contract, and outputs return
to pandas for the existing writer; empty outputs retain source-dependent pandas
column dtypes. This is not a pandas-free engine or a claimed speedup.

```bash
uv run lbrecon --data data/raw --out output --run-id pilot \
  --checks config/checks/examples.yaml --checks-backend polars
make benchmark
```

The benchmark generates synthetic exports in temporary storage, measures CSV
loading, preparation, standard reports, both check backends and an end-to-end
Excel run, then removes its temporary files. `python_peak_mib` is tracemalloc
Python allocations only; it excludes native/Rust allocations and is not total RSS.
`make synthetic-run RUN_ID=synthetic` keeps a small generated workbook/evidence run
under ignored output for subsequent approved provider tests; temporary raw exports
are still deleted. It never calls a model.

## Different customers or exports

The same source schemas need only new snapshot folders and an approved rule overlay.
Different schemas require changes to [contracts.py](../src/lbrecon/contracts.py)
and dependent readers, with synthetic contract tests.

See [rules](./rules.md) and [input layout](../data/raw/README.md).
Share only project files: never package private CSVs, overlays, reports, deployment
state, reference fingerprints, or engagement notes with the source.
