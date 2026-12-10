"""End to end: CSV folders in, workbook out, and the report columns match the customer's specification."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from builders import a_row, c_row, s_row, write_snapshot_folder
from lbrecon.cli import main
from lbrecon.spec import check_reports, report_specs

pytestmark = pytest.mark.contract

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "tests" / "fixtures" / "rules.test.yaml"


def _data(tmp_path: Path, n: int = 3) -> Path:
    data = tmp_path / "raw"
    a = [
        a_row("AAA111", "Test User 1 (testuser1)"),
        a_row("BBB222", "Test User 2 (testuser2)", name="X"),
        a_row("CCC3", ""),
    ]
    c = [
        c_row("AAA111", "Test User 1 (testuser1)"),
        c_row("BBB222", "Test User 2 (testuser2)", name="Y"),
    ]
    s = [s_row("AAA111", "testuser1"), s_row("BBB222", "other", name="PC2")]
    for i in range(1, n + 1):
        write_snapshot_folder(data, f"2026-11-{i:02d}", a, c, s)
    return data


def _run(tmp_path: Path, n: int = 3) -> Path:
    out = tmp_path / "out"
    rc = main(["--data", str(_data(tmp_path, n)), "--config", str(ROOT / "config/rules.yaml"),
               "--rules-overlay", str(OVERLAY), "--out", str(out), "--run-id", "T"])  # fmt: skip
    assert rc == 0
    return out / "T"


def test_reports_match_specification_exactly(tmp_path: Path) -> None:
    run = _run(tmp_path)
    assert (run / "Asset_Reconciliation_T.xlsx").is_file()
    for spec in report_specs(3).values():
        cols = list(
            pd.read_csv(run / "csv" / f"{spec.sheet}.csv", nrows=0, encoding="utf-8-sig").columns
        )
        assert cols[: len(spec.columns)] == list(spec.columns), spec.title
    check = pd.read_csv(run / "csv" / "0_Spec_Check.csv", encoding="utf-8-sig")
    assert set(check.status) == {"PASS"}


@pytest.mark.security
def test_manifest_is_read_only_and_traceable(tmp_path: Path) -> None:
    m = json.loads((_run(tmp_path) / "run_manifest.json").read_text(encoding="utf-8"))
    assert m["writes_to_source_systems"] is False
    assert [r["file"] for r in m["rules_files"]] == ["rules.yaml", "rules.test.yaml"]
    assert m["spec_check"] == "PASS"
    assert len(m["snapshots"]) == 3
    assert all(len(f["sha256"]) == 64 for s in m["snapshots"].values() for f in s.values())


@pytest.mark.parametrize("n", [4, 6])
def test_twelve_week_style_run_uses_compact_view(tmp_path: Path, n: int) -> None:
    run = _run(tmp_path, n)
    cols = list(
        pd.read_csv(run / "csv" / "1_User_Assignment.csv", nrows=0, encoding="utf-8-sig").columns
    )
    assert cols[:6] == [
        "serial_number",
        "Name",
        "assigned_to",
        "Last Logged in User",
        "Last Active",
        "received_date",
    ]


def test_spec_check_detects_wrong_columns() -> None:
    bad = {"1_User_Assignment": pd.DataFrame(columns=["serial_number", "oops"])}
    results = check_reports(bad, 3)
    assert any(c.status == "FAIL" for c in results)


def test_spec_check_rejects_blank_reason() -> None:
    frame = pd.DataFrame([{"serial_number": "SYNTH1", "review_flag": "VALIDATED", "reason": " "}])
    checks = check_reports({"1_User_Assignment": frame}, 3)
    assert any(
        check.status == "FAIL" and check.check == "every record has a review flag and a reason"
        for check in checks
    )


def test_bad_input_folder_fails_cleanly(tmp_path: Path) -> None:
    assert (
        main(
            [
                "--data",
                str(tmp_path / "missing"),
                "--config",
                str(ROOT / "config/rules.yaml"),
                "--no-overlay",
            ]
        )
        == 1
    )


def test_invalid_rules_fail_before_any_data_is_read(tmp_path: Path) -> None:
    bad = tmp_path / "rules.yaml"
    bad.write_text("rule_version: '1'\nstatus: {expected_when_discovered: {}}\n", encoding="utf-8")
    assert main(["--check-config", "--config", str(bad)]) == 1


def test_check_config_accepts_base_rules_alone() -> None:
    assert (
        main(["--check-config", "--config", str(ROOT / "config/rules.yaml"), "--no-overlay"]) == 0
    )


def test_excel_preserves_formula_like_source_strings_as_text(tmp_path: Path) -> None:
    data = tmp_path / "raw"
    name = "=1+1"
    write_snapshot_folder(
        data,
        "2026-11-01",
        [a_row("SYNTH1", "", name=name)],
        [c_row("SYNTH1", "", name=name)],
        [s_row("SYNTH1", "testuser1", name=name)],
    )
    assert (
        main(
            [
                "--data",
                str(data),
                "--config",
                str(ROOT / "config/rules.yaml"),
                "--no-overlay",
                "--out",
                str(tmp_path / "out"),
                "--run-id",
                "formula",
            ]
        )
        == 0
    )
    wb = load_workbook(
        tmp_path / "out" / "formula" / "Asset_Reconciliation_formula.xlsx", data_only=False
    )
    cells = [
        cell for row in wb["1_User_Assignment"].iter_rows() for cell in row if cell.value == name
    ]
    assert cells and all(cell.data_type == "s" for cell in cells)
    wb.close()
