"""Review companions are tested with synthetic exported runs only."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from builders import a_row, c_row, s_row, snap
from lbrecon.config import RulesConfig, StatusPair, StatusRules
from lbrecon.evidence import build_records, write_evidence
from lbrecon.io import Snapshot
from lbrecon.models import InputFile, RunManifest
from lbrecon.reports import (
    compact,
    prepare,
    report_mismatch,
    report_status,
    report_user_assignment,
    summary,
)
from lbrecon.requirements import REQUIREMENTS
from lbrecon.review_edition import (
    ReviewEditionError,
    write_review_edition,
    write_review_explanation,
)
from lbrecon.spec import check_reports, checks_frame
from lbrecon.writer import write_all


def test_module_command_writes_both_companions(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "lbrecon.review_edition", str(run)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Review workbook:" in result.stdout
    assert "Review HTML:" in result.stdout
    assert len(list(run.glob("*_Review.xlsx"))) == 1
    assert len(list(run.glob("*_Review.html"))) == 1


def test_explanation_is_run_derived_and_preserves_existing_artifacts(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    write_review_edition(run)
    original = {path: path.read_bytes() for path in run.rglob("*") if path.is_file()}
    explanation = write_review_explanation(run)
    text = explanation.read_text()
    report = pd.read_csv(run / "csv/1_User_Assignment.csv", dtype=str, keep_default_na=False)
    eligible = int(report["review_flag"].str.startswith(("REVIEW", "DISCREPANCY")).sum())
    assert f"{eligible:,} of {len(report):,} Report 1 devices are eligible." in text
    assert "9 CSV exports across 3 snapshot folders" in text
    assert "12 columns match the specification" in text
    assert "SUGGEST_OBSERVED_USER" in text and "KEEP_CURRENT_ASSIGNMENT" in text
    assert "no completed hybrid results are claimed" in text
    assert 'id="inputs"' in text and 'id="checks"' in text and "<nav " in text
    assert "<script" not in text and "https://" not in text
    for path, before in original.items():
        assert path.read_bytes() == before


def test_no_action_explanation_discloses_unconfigured_fallback(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path, unseen_status="custom")
    status = pd.read_csv(run / "csv/2_Status.csv")
    assert status.loc[status.serial_number == "D4", "review_flag"].tolist() == ["NO ACTION"]
    text = write_review_explanation(run).read_text()
    assert "including the fallback for other undiscovered states" in text
    assert "compatible with a configured no-action state" not in text


def synthetic_run(
    root: Path, *, compact_mode: bool = False, evidence: bool = True, unseen_status: str = "In use"
) -> Path:
    cfg = RulesConfig(
        rule_version="synthetic",
        status=StatusRules(
            expected_when_discovered=StatusPair(install_status="In use", substatus="Deployed")
        ),
    )
    count = 4 if compact_mode else 3
    snapshots: list[Snapshot] = []
    for i in range(count):
        # The final actual ALM row has a genuinely blank assignment. In four-snapshot
        # runs the last snapshot has no ALM row for that serial.
        assignment = (
            "Historical (historical)" if i == 0 else "Intermediate (intermediate)" if i == 1 else ""
        )
        alm = [a_row("A1", assignment)] if i < 3 else []
        alm += [
            a_row("B2", "Other (other)"),
            a_row("C3", "Other (other)"),
            a_row("D4", "Missing (missing)", st=unseen_status),
        ]
        cmdb = [
            c_row("A1", "CI-only (ci)"),
            c_row("B2", "Other (other)"),
            c_row("C3", "Other (other)"),
            c_row("E5", "CI orphan (orphan)"),
        ]
        discovery = [
            s_row("A1", "single", name="=<script>alert('synthetic')</script>"),
            s_row("B2", "multiple", name="Device B"),
            s_row("C3", "multiple", name="Device C"),
            s_row("F6", "discovery-only"),
        ]
        snapshots.append(snap(f"Snapshot-{i + 1}", alm, cmdb, discovery))
    prepared = prepare(snapshots, cfg)
    r1, multi, proposed = report_user_assignment(prepared, cfg)
    r2 = report_status(prepared, cfg)
    r3, alm_only, cmdb_only = report_mismatch(prepared, cfg)
    overview = summary(prepared, r1, multi, r2, r3, alm_only, cmdb_only, proposed)
    if compact_mode:
        r1, r2 = compact(r1, prepared.labels), compact(r2, prepared.labels)
    official = {"1_User_Assignment": r1, "2_Status": r2, "3_Mismatch": r3}
    sheets = {
        "0_Spec_Check": checks_frame(check_reports(official, count, compact=compact_mode)),
        "Summary": overview,
        **official,
        "1b_Multi_Device_Users": multi,
        "3b_ALM_only": alm_only,
        "3c_CMDB_only": cmdb_only,
        "4_Proposed_Assignments": proposed,
        **prepared.dq,
    }
    now = datetime.now(UTC)
    manifest = RunManifest(
        run_id="SYNTHETIC",
        engine_version="synthetic",
        rule_version="synthetic",
        started_utc=now,
        finished_utc=now,
        python="3.12",
        snapshots={
            s.label: {
                "alm": InputFile(
                    file="alm.csv", rows=len(s.alm), encoding="utf-8", sha256="0" * 64
                ),
                "cmdb": InputFile(
                    file="cmdb.csv", rows=len(s.cmdb), encoding="utf-8", sha256="0" * 64
                ),
                "s1": InputFile(file="s1.csv", rows=len(s.s1), encoding="utf-8", sha256="0" * 64),
            }
            for s in snapshots
        },
        options={"compact": compact_mode},
        row_counts={name: len(frame) for name, frame in sheets.items()},
    )
    write_all(root, manifest.run_id, sheets, manifest)
    if evidence:
        write_evidence(root, manifest.run_id, build_records(prepared))
    return root


@pytest.mark.parametrize("compact_mode", [False, True])
def test_companions_preserve_reports_and_aggregate_all_queues(
    tmp_path: Path, compact_mode: bool
) -> None:
    run = synthetic_run(tmp_path, compact_mode=compact_mode)
    original = {path.name: path.read_bytes() for path in (run / "csv").glob("*.csv")}
    xlsx, html_path = write_review_edition(run)
    assert xlsx.name == "Asset_Reconciliation_SYNTHETIC_Review.xlsx"
    assert html_path.name == "Asset_Reconciliation_SYNTHETIC_Review.html"
    book = load_workbook(xlsx)
    queue = list(book["Review_Queue"].values)
    headers = [str(value) for value in queue[0]]
    findings = [dict(zip(headers, row, strict=True)) for row in queue[1:]]
    assert len(findings) == 10
    assert sum(row["source_report"] == "3c_CMDB_only" for row in findings) == (
        2 if compact_mode else 1
    )
    sources = {str(row["source_report"]) for row in findings}
    assert {
        "1_User_Assignment",
        "2_Status",
        "3b_ALM_only",
        "3c_CMDB_only",
        "1b_Multi_Device_Users",
        "4_Proposed_Assignments",
        "DQ_S1_Not_In_ALM",
    } <= sources
    if not compact_mode:
        assert "3_Mismatch" in sources
    a1 = next(row for row in findings if row["source_report"] == "4_Proposed_Assignments")
    assert a1["latest_actual_alm_assignment"] is None  # blank ALM, never old/CI value
    assert a1["latest_alm_snapshot"] == "Snapshot-3"
    latest = list(book["Latest_ALM_Evidence"].values)
    assert next(row for row in latest[1:] if row[0] == "A1")[3] is None
    content = html_path.read_text()
    assert f'data-sheet="Review_Queue" data-row-count="{len(findings)}"' in content
    assert "&lt;script&gt;" in content
    assert "<script>" not in content and "https://" not in content and "<script " not in content
    # Both copied report cells and JSON evidence are rendered as literal spreadsheet text.
    name_col = list(next(book["1_User_Assignment"].values)).index("Name") + 1
    assert str(book["1_User_Assignment"].cell(2, name_col).value).startswith("'=")
    assert book["1_User_Assignment"].cell(2, name_col).data_type != "f"
    for name, before in original.items():
        assert (run / "csv" / name).read_bytes() == before
        frame = (
            pd.read_csv(run / "csv" / name, keep_default_na=False)
            if before.decode("utf-8-sig").strip()
            else pd.DataFrame()
        )
        assert book[Path(name).stem].max_row == max(len(frame) + 1, 1)
    requirements = list(book["Requirements"].values)
    assert len(requirements) == len(REQUIREMENTS) + 1
    for row in requirements[-3:]:
        assert row[4] == "POLICY UNRESOLVED"


def test_legacy_numeric_only_is_qualified_and_never_reads_ci_assignment(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path, evidence=False)
    xlsx, _ = write_review_edition(run)
    latest = list(load_workbook(xlsx)["Latest_ALM_Evidence"].values)
    a1 = next(row for row in latest[1:] if row[0] == "A1")
    assert a1[2] == "Snapshot-3" and a1[3] is None
    assert "Legacy numeric columns" in str(a1[-1])


def test_companion_normalizes_only_device_counts_not_numeric_user_ids(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    path = run / "csv/1b_Multi_Device_Users.csv"
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    frame["login"] = "00123"
    frame["devices (1)"] = "2.0"
    frame.to_csv(path, index=False)
    xlsx, html_path = write_review_edition(run)
    book = load_workbook(xlsx, read_only=True, data_only=True)
    values = list(book["1b_Multi_Device_Users"].values)
    headers = list(values[0])
    assert values[1][headers.index("login")] == "00123"
    assert values[1][headers.index("devices (1)")] == "2"
    book.close()
    assert "<td>00123</td>" in html_path.read_text()


def test_compact_without_evidence_fails_actionably(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path, compact_mode=True, evidence=False)
    with pytest.raises(ReviewEditionError, match=r"Compact review requires report_evidence\.json"):
        write_review_edition(run)
    assert not list(run.glob("*_Review.*"))


@pytest.mark.parametrize(
    "report", ["3_Mismatch", "3b_ALM_only", "4_Proposed_Assignments", "DQ_S1_Not_In_ALM"]
)
def test_missing_report_is_not_silently_excluded(tmp_path: Path, report: str) -> None:
    run = synthetic_run(tmp_path)
    (run / "csv" / f"{report}.csv").unlink()
    with pytest.raises(ReviewEditionError, match="Missing expected report"):
        write_review_edition(run)


def test_manifest_counts_and_current_spec_are_checked(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    path = run / "run_manifest.json"
    manifest = json.loads(path.read_text())
    manifest["row_counts"]["3_Mismatch"] += 1
    path.write_text(json.dumps(manifest))
    with pytest.raises(ReviewEditionError, match="Row count mismatch"):
        write_review_edition(run)
    manifest["row_counts"]["3_Mismatch"] -= 1
    path.write_text(json.dumps(manifest))
    report = run / "csv" / "2_Status.csv"
    frame = pd.read_csv(report, keep_default_na=False)
    frame = frame.rename(columns={"serial_number": "wrong_order"})
    frame.to_csv(report, index=False)
    with pytest.raises(ReviewEditionError, match="fail specification checks"):
        write_review_edition(run)


def test_evidence_hash_and_snapshot_membership_are_checked(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    path = run / "report_evidence.json"
    document = json.loads(path.read_text())
    document["report_sha256"] = "1" * 64
    path.write_text(json.dumps(document))
    with pytest.raises(ReviewEditionError, match="does not match Report 1"):
        write_review_edition(run)
    document["report_sha256"] = hashlib.sha256(
        (run / "csv" / "1_User_Assignment.csv").read_bytes()
    ).hexdigest()
    document["records"][0]["snapshots"][-1]["snapshot"] = "Unknown"
    path.write_text(json.dumps(document))
    with pytest.raises(ReviewEditionError, match="unique labels from this run"):
        write_review_edition(run)


def test_failed_spec_and_unresolved_registry(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    spec = run / "csv" / "0_Spec_Check.csv"
    frame = pd.read_csv(spec)
    frame.loc[0, "status"] = "FAIL"
    frame.to_csv(spec, index=False)
    with pytest.raises(ReviewEditionError, match="only PASS"):
        write_review_edition(run)
    with pytest.raises(FrozenInstanceError):
        REQUIREMENTS[0].title = "Changed"  # type: ignore[misc]


def test_html_preview_discloses_full_count_and_handles_formula_whitespace(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    path = run / "run_manifest.json"
    manifest = json.loads(path.read_text())
    name = "DQ_Synthetic"
    frame = pd.DataFrame({"issue": [" \t=1+1"] * 201, "raw_serial": ["synthetic"] * 201})
    frame.to_csv(run / "csv" / f"{name}.csv", index=False)
    manifest["row_counts"][name] = len(frame)
    path.write_text(json.dumps(manifest))
    xlsx, html_path = write_review_edition(run)
    assert load_workbook(xlsx)[name].cell(2, 1).value == "' \t=1+1"
    content = html_path.read_text()
    assert f'data-sheet="{name}" data-row-count="201"' in content
    assert "Showing 200 of 201 rows" in content


def test_structured_latest_actual_alm_retains_blank_status_and_assignment(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path, compact_mode=True)
    path = run / "report_evidence.json"
    document = json.loads(path.read_text())
    latest = document["records"][0]["snapshots"][2]
    latest["install_status"] = ""
    latest["substatus"] = ""
    path.write_text(json.dumps(document))
    xlsx, _ = write_review_edition(run)
    rows = list(load_workbook(xlsx)["Latest_ALM_Evidence"].values)
    a1 = next(row for row in rows[1:] if row[0] == "A1")
    assert a1[2] == "Snapshot-3"
    assert a1[3:6] == (None, None, None)


@pytest.mark.parametrize("nested", [False, True])
def test_optional_check_queue_exclusions_and_ai_are_disclosed_without_upgrading(
    tmp_path: Path,
    nested: bool,
) -> None:
    run = synthetic_run(tmp_path)
    path = run / "run_manifest.json"
    manifest = json.loads(path.read_text())
    manifest["row_counts"]["X_Optional"] = 1
    manifest["options"]["computers_only"] = True
    path.write_text(json.dumps(manifest))
    pd.DataFrame({"issue": ["Synthetic advisory"]}).to_csv(
        run / "csv" / "X_Optional.csv", index=False
    )
    # Advisory content is deliberately not parsed, copied or used as fulfillment evidence.
    ai_dir = run / "ai_review" / "synthetic-model-unique" if nested else run
    ai_dir.mkdir(parents=True, exist_ok=True)
    (ai_dir / "ai_review.json").write_text('{"claim":"Everything fulfilled <script>"}')
    xlsx, html_path = write_review_edition(run)
    book = load_workbook(xlsx)
    assert book["X_Optional"].max_row == 2
    assert "X_Optional" not in {str(row[0]) for row in list(book["Review_Queue"].values)[1:]}
    text = html_path.read_text()
    assert "computers_only=True" in text
    assert "advisory only" in text and "Everything fulfilled" not in text
    assert list(book["Requirements"].values)[-1][4] == "POLICY UNRESOLVED"


@pytest.mark.parametrize(
    "problem", ["run_id", "schema_version", "missing_snapshot", "missing_record"]
)
def test_evidence_identity_and_coverage_are_checked(tmp_path: Path, problem: str) -> None:
    run = synthetic_run(tmp_path)
    path = run / "report_evidence.json"
    document = json.loads(path.read_text())
    if problem == "run_id":
        document["run_id"] = "OTHER-RUN"
    elif problem == "schema_version":
        document["schema_version"] = 2
    elif problem == "missing_snapshot":
        document["records"][0]["snapshots"].pop()
    else:
        document["records"].pop()
    path.write_text(json.dumps(document))
    with pytest.raises(ReviewEditionError):
        write_review_edition(run)
    assert not list(run.glob("*_Review.*"))


def test_independent_status_checks_must_be_retained(tmp_path: Path) -> None:
    run = synthetic_run(tmp_path)
    path = run / "csv" / "2_Status.csv"
    frame = pd.read_csv(path, keep_default_na=False).drop(columns=["substatus_check"])
    frame.to_csv(path, index=False)
    with pytest.raises(ReviewEditionError, match="independent status_check"):
        write_review_edition(run)
