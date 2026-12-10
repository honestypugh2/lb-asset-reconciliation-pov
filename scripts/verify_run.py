"""Prove that a run reproduces a reference results workbook, sheet by sheet.

    # verify a run against a private reference fingerprint
    python scripts/verify_run.py output/candidate --expected expected/reference.json

    # create a fingerprint from a reference workbook (done once, when results are accepted)
    python scripts/verify_run.py --make-expected path/to/reference.xlsx --data data/raw --out expected/<run-id>.json

The fingerprint holds, per sheet, the column names, the row count and a SHA-256 of every cell value read
back from the workbook. It also holds the SHA-256 of each input CSV and of the effective rules. Hashes and
counts only, but filenames and hashes can identify a private run. Keep fingerprints in ignored
``expected/``. ``Read_Me`` is documentation and is not compared.

Exit code 0 = reproduced; 1 = something differs (the table says what); 2 = files missing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SKIP_SHEETS = frozenset({"Read_Me"})


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def fingerprint_workbook(xlsx: Path) -> dict[str, dict[str, Any]]:
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    sheets: dict[str, dict[str, Any]] = {}
    for ws in wb.worksheets:
        if ws.title in SKIP_SHEETS:
            continue
        h = hashlib.sha256()
        rows = 0
        columns: list[str] = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            values = [_cell(v) for v in row]
            while values and values[-1] == "":
                values.pop()
            if i == 0:
                columns = values
            else:
                rows += 1
            h.update(json.dumps(values, ensure_ascii=False).encode("utf-8"))
            h.update(b"\n")
        sheets[ws.title] = {"columns": columns, "rows": rows, "sha256": h.hexdigest()}
    wb.close()
    return sheets


def input_hashes(data_dir: Path) -> dict[str, str]:
    return {
        p.relative_to(data_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(data_dir.rglob("*.csv"))
    }


def make_expected(reference: Path, data_dir: Path, out: Path, rules_sha: str) -> None:
    payload = {
        "reference_workbook": reference.name,
        "reference_workbook_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
        "inputs": input_hashes(data_dir),
        "effective_rules_sha256": rules_sha,
        "sheets": fingerprint_workbook(reference),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out} ({len(payload['sheets'])} sheets, {len(payload['inputs'])} input files)")


def verify(run_dir: Path, expected_path: Path) -> int:
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    manifest_path = run_dir / "run_manifest.json"
    if not manifest_path.is_file():
        print(
            f"No workbook or run_manifest.json in {run_dir}. Run `make run RUN_ID=<run-id>` first."
        )
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if "run_id" in manifest:
        run_id = manifest["run_id"]
    else:
        print(
            "Legacy manifest has no run_id; using the run directory name for the standard workbook."
        )
        run_id = run_dir.name
    workbook = run_dir / f"Asset_Reconciliation_{run_id}.xlsx"
    if not workbook.is_file():
        print(f"No standard workbook in {run_dir}; review companions cannot replace it.")
        return 2
    results: list[tuple[str, str, str]] = []

    # 1. same input files (by content)
    got_inputs = {
        f"{label}/{f['file']}": f["sha256"]
        for label, files in manifest["snapshots"].items()
        for f in files.values()
    }
    for name, sha in expected["inputs"].items():
        ok = got_inputs.get(name) == sha
        results.append(("input", name, "PASS" if ok else "FAIL: different or missing file"))

    # 2. same effective rules (base rules + local overlay, merged)
    want_rules = expected.get("effective_rules_sha256", "")
    if want_rules:
        ok = manifest.get("effective_rules_sha256") == want_rules
        results.append(
            (
                "rules",
                "effective rules",
                "PASS" if ok else "FAIL: rules differ (check rules.local.yaml)",
            )
        )

    # 3. same sheets, columns, row counts and cell values
    got = fingerprint_workbook(workbook)
    for sheet, want in expected["sheets"].items():
        have = got.get(sheet)
        if have is None:
            results.append(("sheet", sheet, "FAIL: missing"))
        elif have["columns"] != want["columns"]:
            results.append(("sheet", sheet, "FAIL: columns differ"))
        elif have["rows"] != want["rows"]:
            results.append(("sheet", sheet, f"FAIL: {have['rows']} rows, expected {want['rows']}"))
        elif have["sha256"] != want["sha256"]:
            results.append(("sheet", sheet, f"FAIL: values differ ({have['rows']} rows)"))
        else:
            results.append(("sheet", sheet, f"PASS ({have['rows']} rows)"))
    for sheet in sorted(set(got) - set(expected["sheets"])):
        results.append(("sheet", sheet, "EXTRA (not in reference)"))

    width = max(len(r[1]) for r in results)
    for kind, name, status in results:
        print(f"{kind:6} {name:<{width}}  {status}")
    failed = [r for r in results if r[2].startswith("FAIL")]
    verdict = "REPRODUCED" if not failed else f"NOT REPRODUCED ({len(failed)} difference(s))"
    print(f"\n{workbook.name}: {verdict} against {expected['reference_workbook']}")
    return 0 if not failed else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("run_dir", nargs="?", type=Path, help="output/<run-id> folder to verify")
    ap.add_argument("--expected", type=Path, default=ROOT / "expected" / "reference.json")
    ap.add_argument("--make-expected", type=Path, metavar="REFERENCE_XLSX")
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "raw")
    ap.add_argument(
        "--rules-sha", default="", help="effective_rules_sha256 to record (from a run manifest)"
    )
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.make_expected:
        make_expected(a.make_expected, a.data, a.out or a.expected, a.rules_sha)
        return 0
    if a.run_dir is None:
        ap.error("give a run folder, or --make-expected")
    return verify(a.run_dir, a.expected)


if __name__ == "__main__":
    sys.exit(main())
