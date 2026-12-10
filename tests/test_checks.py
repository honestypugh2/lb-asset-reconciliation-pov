"""Reusable YAML checks and run-to-run diffs (synthetic data only)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

from builders import a_row, c_row, s_row, three, write_snapshot_folder
from diff_runs import diff_runs, diff_sheet
from lbrecon.checks import CheckError, CheckPack, load_checks, run_checks
from lbrecon.cli import main

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
REGEX = r"\(([^()]+)\)\s*$"


def _pack(*checks: dict[str, object]) -> CheckPack:
    return CheckPack.model_validate({"version": "t", "checks": list(checks)})


def _run(pack: CheckPack, snaps: list) -> dict[str, pd.DataFrame]:  # type: ignore[type-arg]
    sheets, _ = run_checks([pack], snaps, strip_chars=" -", id_regex=REGEX)
    return sheets


def test_shipped_example_checks_are_valid() -> None:
    pack = load_checks(ROOT / "config" / "checks" / "examples.yaml")
    assert {c.kind for c in pack.checks} == {"rule", "compare", "presence"}


def test_rule_check_lists_matching_rows() -> None:
    snaps = three(
        [a_row("A1", ""), a_row("A2", "Test User 1 (test user 1)"), a_row("A3", "", st="Retired")],
        [],
        [],
    )
    pack = _pack({"id": "no_user", "kind": "rule", "title": "t", "source": "alm",
                  "where": [{"column": "install_status", "in": ["In Use"]}, {"column": "assigned_to", "blank": True}]})  # fmt: skip
    rows = _run(pack, snaps)["X_no_user"]
    assert rows["serial_number"].tolist() == ["A1"]
    assert (rows["snapshot"] == "2026-11-03").all()  # latest snapshot by default


def test_compare_check_lists_only_differences() -> None:
    snaps = three([a_row("A1", "", name="PC-1"), a_row("A2", "", name="WRONG")], [],
                  [s_row("A1", "x", name="pc-1"), s_row("A-2", "y", name="PC-2")])  # fmt: skip
    pack = _pack({"id": "names", "kind": "compare", "title": "t", "left": "s1", "right": "alm",
                  "pairs": [{"left": "Name", "right": "ci.name"}]})  # fmt: skip
    rows = _run(pack, snaps)["X_names"]
    assert rows["Serial Number"].tolist() == [
        "A-2"
    ]  # A1 matches case-insensitively; A-2 joins to A2
    assert rows["mismatched_fields"].tolist() == ["Name vs ci.name"]


def test_compare_user_ids_across_formats() -> None:
    snaps = three([a_row("A1", "Test User 1 (TESTUSER1)")], [], [s_row("A1", "testuser1")])
    pack = _pack({"id": "users", "kind": "compare", "title": "t", "left": "alm", "right": "s1",
                  "pairs": [{"left": "assigned_to", "right": "Last Logged in User", "normalize": "user_id"}]})  # fmt: skip
    assert _run(pack, snaps)["X_users"].empty


def test_presence_check_and_all_snapshots() -> None:
    snaps = three(
        [],
        [c_row("C1", "", st="Pending Install"), c_row("C2", "", st="Pending Install")],
        [s_row("C1", "u")],
    )
    pack = _pack({"id": "pending_active", "kind": "presence", "title": "t", "left": "cmdb", "right": "s1",
                  "where": [{"column": "install_status", "in": ["pending install"]}],
                  "report_when": "present", "snapshot": "all"})  # fmt: skip
    rows = _run(pack, snaps)["X_pending_active"]
    assert rows["serial_number"].tolist() == ["C1", "C1", "C1"]
    assert rows["snapshot"].nunique() == 3


def test_bad_definitions_fail_before_reading_data() -> None:
    with pytest.raises(ValidationError):
        _pack({"id": "x1", "kind": "rule", "title": "t", "source": "alm",
               "where": [{"column": "a", "in": ["b"], "blank": True}]})  # fmt: skip
    with pytest.raises(ValidationError):
        _pack(
            {
                "id": "Bad Id",
                "kind": "rule",
                "title": "t",
                "source": "alm",
                "where": [{"column": "a", "blank": True}],
            }
        )
    with pytest.raises(ValidationError):
        _pack({"id": "x2", "kind": "unknown", "title": "t"})


def test_unknown_column_names_the_available_ones() -> None:
    pack = _pack(
        {
            "id": "oops",
            "kind": "rule",
            "title": "t",
            "source": "alm",
            "where": [{"column": "nope", "blank": True}],
        }
    )
    with pytest.raises(CheckError, match="not found in the alm export"):
        _run(pack, three([a_row("A1", "")], [], []))


def test_cli_checks_only_writes_a_separate_workbook(tmp_path: Path) -> None:
    data = tmp_path / "raw"
    write_snapshot_folder(
        data, "2026-11-01", [a_row("A1", "")], [c_row("A1", "")], [s_row("A1", "u")]
    )
    out = tmp_path / "out"
    rc = main(["--data", str(data), "--config", str(ROOT / "config/rules.yaml"), "--no-overlay",
               "--checks", str(ROOT / "config/checks/examples.yaml"), "--checks-only", "--out", str(out), "--run-id", "C"])  # fmt: skip
    assert rc == 0
    assert (out / "C" / "Historical_Checks_C.xlsx").is_file()
    assert (out / "C" / "csv" / "X_deployed_no_user.csv").is_file()


def test_diff_classifies_new_resolved_changed() -> None:
    old = pd.DataFrame({"serial_number": ["A", "B", "C"], "review_flag": ["OK", "REVIEW", "OK"]})
    new = pd.DataFrame(
        {"serial_number": ["B", "C", "D"], "review_flag": ["REVIEW", "DISCREPANCY", "OK"]}
    )
    d = diff_sheet(old, new)
    assert dict(zip(d["serial_number"], d["change"], strict=True)) == {
        "A": "RESOLVED",
        "C": "CHANGED",
        "D": "NEW",
    }


def test_diff_includes_mismatch_report_and_field_changes(tmp_path: Path) -> None:
    old = pd.DataFrame(
        {
            "serial_number (alm)": ["A", "B", "C"],
            "review_flag": ["MISMATCH"] * 3,
            "mismatch_fields": ["assigned_to"] * 3,
        }
    )
    new = pd.DataFrame(
        {
            "serial_number (alm)": ["B", "C", "D"],
            "review_flag": ["MISMATCH"] * 3,
            "mismatch_fields": ["assigned_to", "install_status", "CI name"],
        }
    )
    for label, frame in (("old", old), ("new", new)):
        folder = tmp_path / label / "csv"
        folder.mkdir(parents=True)
        frame.to_csv(folder / "3_Mismatch.csv", index=False)
    result = diff_runs(tmp_path / "old", tmp_path / "new", tmp_path / "diff")
    assert result.iloc[0]["sheet"] == "3_Mismatch"
    assert result.iloc[0]["comparison_status"] == "COMPARED"
    assert result.iloc[0][["NEW", "RESOLVED", "CHANGED"]].tolist() == [1, 1, 1]
    changed = pd.read_csv(tmp_path / "diff/3_Mismatch.csv", keep_default_na=False)
    assert changed.loc[changed["change"] == "CHANGED", "old mismatch_fields"].tolist() == [
        "assigned_to"
    ]
    assert changed.loc[changed["change"] == "CHANGED", "new mismatch_fields"].tolist() == [
        "install_status"
    ]


def test_diff_reports_missing_and_unsupported_sheets(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for label in ("old", "new"):
        folder = tmp_path / label / "csv"
        folder.mkdir(parents=True)
        pd.DataFrame({"metric": ["count"], "value": ["1"]}).to_csv(
            folder / "Summary.csv", index=False
        )
    pd.DataFrame({"serial_number": ["A"]}).to_csv(tmp_path / "old/csv/old_only.csv", index=False)
    pd.DataFrame({"serial_number": ["B"]}).to_csv(tmp_path / "new/csv/new_only.csv", index=False)
    result = diff_runs(tmp_path / "old", tmp_path / "new", tmp_path / "diff").set_index("sheet")
    assert result["comparison_status"].to_dict() == {
        "Summary": "UNSUPPORTED_KEY",
        "new_only": "MISSING_OLD",
        "old_only": "MISSING_NEW",
    }
    assert result[["NEW", "RESOLVED", "CHANGED"]].isna().all().all()
    assert "Summary" in caplog.text and "old_only" in caplog.text and "new_only" in caplog.text


@pytest.mark.parametrize("empty", [False, True])
def test_polars_pilot_preserves_check_values_order_and_empty_shapes(empty: bool) -> None:
    pytest.importorskip("polars")
    snaps = three(
        []
        if empty
        else [
            a_row(" a-1 ", "Test User 1 (TESTUSER1)", name=" PC-1 "),
            a_row("A2", "", name="bad"),
            a_row("A2", "", name="second"),
            a_row("", "", name="blank"),
        ],
        [] if empty else [c_row("A1", "testuser1"), c_row("C3", "", st="Pending Install")],
        []
        if empty
        else [
            s_row("A1", "testuser1", name="pc-1"),
            s_row("A2", "testuser2", name="PC-2"),
            s_row("A2", "ignored", name="ignored"),
            s_row("", "", name="blank"),
        ],
    )
    pack = load_checks(ROOT / "config/checks/examples.yaml")
    extra = _pack(
        {
            "id": "regex",
            "kind": "rule",
            "title": "regex",
            "source": "alm",
            "snapshot": "all",
            "where": [{"column": "ci.name", "regex": "(?i)^bad$"}],
        },
        {
            "id": "users",
            "kind": "compare",
            "title": "users",
            "left": "alm",
            "right": "s1",
            "snapshot": "all",
            "pairs": [
                {"left": "assigned_to", "right": "Last Logged in User", "normalize": "user_id"}
            ],
        },
        {
            "id": "absent",
            "kind": "presence",
            "title": "absent",
            "left": "cmdb",
            "right": "s1",
            "snapshot": "all",
            "report_when": "absent",
        },
    )
    pandas_sheets, pandas_summary = run_checks(
        [pack, extra], snaps, strip_chars=" -", id_regex=REGEX
    )
    polars_sheets, polars_summary = run_checks(
        [pack, extra], snaps, strip_chars=" -", id_regex=REGEX, backend="polars"
    )
    pd.testing.assert_frame_equal(pandas_summary, polars_summary)
    assert pandas_sheets.keys() == polars_sheets.keys()
    for name in pandas_sheets:
        pd.testing.assert_frame_equal(
            pandas_sheets[name].reset_index(drop=True), polars_sheets[name].reset_index(drop=True)
        )
