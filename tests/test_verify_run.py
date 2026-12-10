"""The reproduction proof: a run is compared with a reference workbook, sheet by sheet."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from verify_run import fingerprint_workbook, main, make_expected, verify

pytestmark = pytest.mark.contract


def _run_dir(root: Path, flag: str) -> Path:
    run = root / "R"
    (run / "csv").mkdir(parents=True)
    with pd.ExcelWriter(run / "Asset_Reconciliation_R.xlsx", engine="openpyxl") as xw:
        pd.DataFrame({"Topic": ["x"]}).to_excel(xw, sheet_name="Read_Me", index=False)
        pd.DataFrame({"serial_number": ["A1", "A2"], "review_flag": ["OK", flag]}).to_excel(
            xw, sheet_name="2_Status", index=False
        )
    data = root / "raw" / "2026-11-01"
    data.mkdir(parents=True)
    (data / "alm_asset.csv").write_text("serial_number\nA1\n", encoding="utf-8")
    import hashlib

    sha = hashlib.sha256((data / "alm_asset.csv").read_bytes()).hexdigest()
    manifest = {"snapshots": {"2026-11-01": {"alm": {"file": "alm_asset.csv", "sha256": sha}}},
                "effective_rules_sha256": "r1"}  # fmt: skip
    (run / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return run


def test_identical_run_is_reproduced(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, "REVIEW")
    expected = tmp_path / "expected.json"
    make_expected(run / "Asset_Reconciliation_R.xlsx", tmp_path / "raw", expected, "r1")
    assert "Read_Me" not in fingerprint_workbook(run / "Asset_Reconciliation_R.xlsx")
    assert verify(run, expected) == 0


def test_changed_value_is_caught(tmp_path: Path) -> None:
    ref = _run_dir(tmp_path / "a", "REVIEW")
    expected = tmp_path / "expected.json"
    make_expected(ref / "Asset_Reconciliation_R.xlsx", tmp_path / "a" / "raw", expected, "r1")
    other = _run_dir(tmp_path / "b", "OK")
    assert verify(other, expected) == 1


def test_cli_verifies_a_customer_supplied_reference(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, "REVIEW")
    expected = tmp_path / "expected" / "reference.json"
    assert (
        main(
            [
                "--make-expected",
                str(run / "Asset_Reconciliation_R.xlsx"),
                "--data",
                str(tmp_path / "raw"),
                "--rules-sha",
                "r1",
                "--out",
                str(expected),
            ]
        )
        == 0
    )
    assert main([str(run), "--expected", str(expected)]) == 0
