"""Compare supported report findings between two exported runs, not source-record deltas.

    python scripts/diff_runs.py output/baseline output/candidate [--out output/diff-...]

Rows are classified as NEW, RESOLVED or CHANGED for tracked finding fields.
Missing or unsupported sheets are reported explicitly in diff_summary.csv.
Reads run CSVs only; never touches source systems.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

KEY = "serial_number"
REPORT_KEYS = {"3_Mismatch": "serial_number (alm)", "DQ_S1_Not_In_ALM": "Serial Number"}
TRACKED = ("review_flag", "reason", "mismatch_fields", "mismatched_fields", "finding")
log = logging.getLogger(__name__)


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def diff_sheet(old: pd.DataFrame, new: pd.DataFrame, *, key: str = KEY) -> pd.DataFrame:
    """NEW / RESOLVED / CHANGED rows between two versions of one sheet (first row per serial)."""
    o = old.drop_duplicates(key).set_index(key)
    n = new.drop_duplicates(key).set_index(key)
    tracked = [c for c in TRACKED if c in o.columns and c in n.columns]
    rows: list[dict[str, str]] = []
    for sn in n.index.difference(o.index):
        rows.append(
            {key: str(sn), "change": "NEW", **{f"new {c}": str(n.loc[sn, c]) for c in tracked}}
        )
    for sn in o.index.difference(n.index):
        rows.append(
            {key: str(sn), "change": "RESOLVED", **{f"old {c}": str(o.loc[sn, c]) for c in tracked}}
        )
    for sn in o.index.intersection(n.index):
        before = [str(o.loc[sn, c]) for c in tracked]
        after = [str(n.loc[sn, c]) for c in tracked]
        if before != after:
            row = {key: str(sn), "change": "CHANGED"}
            for c, b, a in zip(tracked, before, after, strict=True):
                row[f"old {c}"], row[f"new {c}"] = b, a
            rows.append(row)
    return (
        pd.DataFrame(rows).sort_values(["change", key])
        if rows
        else pd.DataFrame(columns=[key, "change"])
    )


def diff_runs(old_run: Path, new_run: Path, out: Path) -> pd.DataFrame:
    for run in (old_run, new_run):
        if not (run / "csv").is_dir():
            raise ValueError(f"Run CSV directory not found: {run / 'csv'}")
    old_files = {p.name: p for p in (old_run / "csv").glob("*.csv")}
    new_files = {p.name: p for p in (new_run / "csv").glob("*.csv")}
    if not old_files or not new_files:
        raise ValueError("Both runs must contain report CSVs.")
    out.mkdir(parents=True, exist_ok=True)
    summary: list[dict[str, object]] = []
    for name in sorted(old_files.keys() | new_files.keys()):
        sheet = Path(name).stem
        key = REPORT_KEYS.get(sheet, KEY)
        status = "COMPARED"
        counts: dict[str, int | None] = dict.fromkeys(("NEW", "RESOLVED", "CHANGED"))
        if name not in old_files:
            status = "MISSING_OLD"
        elif name not in new_files:
            status = "MISSING_NEW"
        else:
            old, new = _read(old_files[name]), _read(new_files[name])
            if key not in old.columns or key not in new.columns:
                status = "UNSUPPORTED_KEY"
            else:
                d = diff_sheet(old, new, key=key)
                d.to_csv(out / name, index=False, encoding="utf-8-sig")
                changes = d["change"].value_counts()
                counts = {k: int(changes.get(k, 0)) for k in counts}
                if not any(c in old.columns and c in new.columns for c in TRACKED):
                    status = "PRESENCE_ONLY"
        if status != "COMPARED":
            log.warning("Sheet %s: %s; not a full finding-field comparison.", sheet, status)
        summary.append({"sheet": sheet, "comparison_status": status, **counts})
    result = pd.DataFrame(
        summary, columns=["sheet", "comparison_status", "NEW", "RESOLVED", "CHANGED"]
    )
    result.to_csv(out / "diff_summary.csv", index=False, encoding="utf-8-sig")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("old_run", type=Path)
    ap.add_argument("new_run", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    out = a.out or a.new_run.parent / f"diff_{a.old_run.name}_vs_{a.new_run.name}"
    try:
        result = diff_runs(a.old_run, a.new_run, out)
    except (OSError, ValueError) as exc:
        print(f"Run comparison failed: {exc}", file=sys.stderr)
        return 1
    print(result.to_string(index=False))
    print(f"Diff written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
