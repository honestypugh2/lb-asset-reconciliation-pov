"""End-to-end mode contracts using synthetic exports and fake model clients only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from foundry import triage
from foundry.compare_providers import main as compare
from openpyxl import load_workbook
from workflows.review_workflow import load_rows
from workflows.review_workflow import run as review

from builders import a_row, c_row, s_row, write_snapshot_folder
from lbrecon.cli import main
from verify_run import fingerprint_workbook, make_expected, verify

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.unit


def test_workbook_guidance_uses_effective_status_configuration(tmp_path: Path) -> None:
    raw = yaml.safe_load((ROOT / "config/rules.yaml").read_text())
    raw["status"]["expected_when_discovered"] = {
        "install_status": "operational",
        "substatus": "assigned",
    }
    config = tmp_path / "rules.yaml"
    config.write_text(yaml.safe_dump(raw))
    data = tmp_path / "raw"
    write_snapshot_folder(
        data,
        "2026-01-01",
        [a_row("SYN001", "Test User (synthetic)", st="operational", sub="assigned")],
        [c_row("SYN001", "Test User (synthetic)", st="operational", sub="assigned")],
        [s_row("SYN001", "synthetic")],
    )
    assert (
        main(
            [
                "--data",
                str(data),
                "--config",
                str(config),
                "--no-overlay",
                "--out",
                str(tmp_path / "out"),
                "--run-id",
                "synthetic",
            ]
        )
        == 0
    )
    notes = pd.read_excel(
        tmp_path / "out/synthetic/Asset_Reconciliation_synthetic.xlsx", sheet_name="Read_Me"
    )
    by_topic = dict(zip(notes.Topic, notes.Notes, strict=True))
    assert "operational" in by_topic["Status"] and "assigned" in by_topic["Status"]
    assert "3 weeks" not in by_topic["Discovery window"]
    assert "not inferred" in by_topic["Discovery window"]


@pytest.mark.parametrize("snapshots", [3, 4, 6])
def test_rules_hybrid_comparison_and_human_review_preserve_source_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snapshots: int
) -> None:
    data = tmp_path / "raw"
    for i in range(snapshots):
        write_snapshot_folder(
            data,
            f"2026-11-{i + 1:02d}",
            [
                a_row("SYN-A", "Test User 1 (synthetic1)", name="PRIVATE-DEVICE"),
                a_row("SYN-B", "Multiuser Group"),
                a_row("SYN-C", "Test User 1 (synthetic1)"),
            ],
            [c_row("SYN-A", "Test User 1 (synthetic1)")],
            [
                s_row("SYN-A", "synthetic2"),
                s_row("SYN-B", "synthetic2"),
                s_row("SYN-C", "synthetic1" if i == 0 else "synthetic2"),
            ],
        )
    before = {p: p.read_bytes() for p in data.rglob("*.csv")}
    base = [
        "--data",
        str(data),
        "--config",
        str(ROOT / "config/rules.yaml"),
        "--no-overlay",
        "--run-id",
        "synthetic",
        "--review-edition",
    ]
    for output in ("first", "second"):
        assert main([*base, "--out", str(tmp_path / output)]) == 0
    run = tmp_path / "first/synthetic"
    other = tmp_path / "second/synthetic"
    workbook = run / "Asset_Reconciliation_synthetic.xlsx"
    assert fingerprint_workbook(workbook) == fingerprint_workbook(
        other / "Asset_Reconciliation_synthetic.xlsx"
    )
    spec = pd.read_csv(run / "csv/0_Spec_Check.csv")
    assert (spec["status"] == "PASS").all()
    manifest = json.loads((run / "run_manifest.json").read_text())
    expected = tmp_path / "expected/reference.json"
    make_expected(workbook, data, expected, manifest["effective_rules_sha256"])
    companion = other / "Asset_Reconciliation_synthetic_Review.xlsx"
    advisory_book = load_workbook(companion)
    advisory_book["1_User_Assignment"]["A2"] = "SYNTHETIC-ADVISORY-ONLY"
    advisory_book.save(companion)
    advisory_book.close()
    assert verify(other, expected) == 0
    (other / "Asset_Reconciliation_synthetic.xlsx").unlink()
    assert verify(other, expected) == 2
    report = run / "csv/1_User_Assignment.csv"
    original_report = report.read_bytes()
    payloads: dict[str, list[str]] = {}

    class FakeModel:
        model = "synthetic-model"

        def __init__(self, provider: str) -> None:
            self.provider = provider
            self.is_local = provider != "foundry"
            payloads[provider] = []

        def chat(self, messages: list[dict[str, str]], **_: object) -> str:
            content = messages[-1]["content"]
            payloads[self.provider].append(content)
            evidence = json.loads(content)["record"]["snapshots"]
            observed = next(
                (s["observed_login"] for s in reversed(evidence) if s["observed_login"]), None
            )
            return json.dumps({"action": "SUGGEST_OBSERVED_USER", "suggested_user": observed})

    monkeypatch.setattr(triage, "get_llm", lambda provider, model: FakeModel(provider))
    for provider in ("ollama", "foundry_local", "foundry"):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "triage",
                "--run-dir",
                str(run),
                "--provider",
                provider,
                "--model",
                "synthetic-model",
                "--tag",
                provider,
                "--max-rows",
                "100",
                "--allow-row-data",
            ],
        )
        triage.main()
    assert payloads["ollama"] == payloads["foundry_local"] == payloads["foundry"]
    for content in payloads["ollama"]:
        assert all(
            value not in content
            for value in ("synthetic1", "synthetic2", "PRIVATE-DEVICE", "SYN-A")
        )
        assert len(json.loads(content)["record"]["snapshots"]) == snapshots
    truth = tmp_path / "truth.csv"
    pd.DataFrame(
        {"serial_number": ["SYNA", "SYNB", "SYNC"], "expected_user_id": ["synthetic2"] * 3}
    ).to_csv(truth, index=False)
    assert compare(["--run-dir", str(run), "--truth", str(truth)]) == 0
    summary = pd.read_csv(run / "triage/comparison/summary.csv")
    assert (summary["missing_rows"] == 0).all()
    assert (summary["suggestion_precision"] == 1).all()
    assert summary["median_latency_ms"].notna().all()
    triage_bytes = (run / "triage/ollama/triage_results.csv").read_bytes()
    result = asyncio.run(review(run, 100, triage_tag="ollama", answer_provider=lambda _: "approve"))
    decisions = pd.read_csv(result)
    assert len(decisions) == len(payloads["ollama"])
    assert (decisions["approved_user_id"] == "synthetic2").all()
    assert report.read_bytes() == original_report
    assert (run / "triage/ollama/triage_results.csv").read_bytes() == triage_bytes
    assert {p: p.read_bytes() for p in data.rglob("*.csv")} == before
    assert manifest["writes_to_source_systems"] is False
    assert (
        hashlib.sha256(original_report).hexdigest()
        == json.loads((run / "triage/ollama/triage_manifest.json").read_text())["report_sha256"]
    )
    with (run / "triage/ollama/triage_results.csv").open("a") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="match their manifest"):
        asyncio.run(review(run, 100, triage_tag="ollama", answer_provider=lambda _: "approve"))


def test_hybrid_keep_does_not_resurrect_historical_alm_assignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "raw"
    for i in range(3):
        write_snapshot_folder(
            data,
            f"2026-11-{i + 1:02d}",
            [a_row("SYN-A", "Test User (synthetic1)" if i < 2 else "")],
            [c_row("SYN-A", "Test User (synthetic1)")],
            [s_row("SYN-A", "synthetic2")],
        )
    assert (
        main(
            [
                "--data",
                str(data),
                "--out",
                str(tmp_path / "output"),
                "--run-id",
                "synthetic",
                "--config",
                str(ROOT / "config/rules.yaml"),
                "--no-overlay",
            ]
        )
        == 0
    )
    run = tmp_path / "output/synthetic"

    class KeepModel:
        provider, model, is_local = "ollama", "synthetic", True

        def chat(self, *_: object, **__: object) -> str:
            return '{"action":"KEEP_CURRENT_ASSIGNMENT"}'

    monkeypatch.setattr(triage, "get_llm", lambda *_: KeepModel())
    monkeypatch.setattr(sys, "argv", ["triage", "--run-dir", str(run), "--tag", "keep"])
    triage.main()
    requests = load_rows(run, 5, "keep")
    assert len(requests) == 1
    assert requests[0].suggestion == ""
    answers = iter(["approve", "reject"])
    decisions = asyncio.run(
        review(run, 5, triage_tag="keep", answer_provider=lambda _: next(answers))
    )
    assert pd.read_csv(decisions).loc[0, "decision"] == "reject"
    assert pd.read_csv(decisions.parent / "approved_assignments.csv").empty
