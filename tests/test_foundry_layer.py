"""Synthetic tests for the Foundry layer: no network, no customer data."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

pytestmark = pytest.mark.unit


class FakeLLM:
    provider, model, is_local = "ollama", "fake", True

    def __init__(self, reply: dict[str, Any] | str) -> None:
        self.reply = reply
        self.sent: list[str] = []

    def chat(self, messages: list[dict[str, str]], **_: Any) -> str:
        self.sent.append(messages[-1]["content"])
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


def _run_dir(tmp_path: Path) -> Path:
    rd = tmp_path / "run"
    (rd / "csv").mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "serial_number": "ABC123",
                "Name": "PC-SECRET-NAME",
                "assigned_to (1)": "Test User 1 (testuser1)",
                "Last Logged in User (1)": "testuser2",
                "assigned_to (2)": "Test User 1 (testuser1)",
                "Last Logged in User (2)": "testuser2",
                "assigned_to (cmdb, latest)": "Test User 1 (testuser1)",
                "review_flag": "DISCREPANCY",
                "reason": "ALM testuser1 differs",
                "lifecycle": "Active",
                "model": "Dell Latitude",
                "multi_device_user": "",
            }
        ]
    ).to_csv(rd / "csv" / "1_User_Assignment.csv", index=False)
    return rd


def _triage(
    monkeypatch: Any, tmp_path: Path, reply: dict[str, Any] | str
) -> tuple[FakeLLM, pd.DataFrame]:
    from foundry import triage

    fake = FakeLLM(reply)
    monkeypatch.setattr(triage, "get_llm", lambda *a, **k: fake)
    rd = _run_dir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["triage", "--run-dir", str(rd)])
    triage.main()
    return fake, pd.read_csv(rd / "triage" / "triage_results.csv", dtype=str, keep_default_na=False)


@pytest.mark.security
def test_triage_pseudonymizes_and_maps_back(monkeypatch: Any, tmp_path: Path) -> None:
    fake, out = _triage(
        monkeypatch,
        tmp_path,
        {
            "action": "SUGGEST_OBSERVED_USER",
            "suggested_user": "U002",
            "confidence": 0.9,
            "reason": "consistent",
        },
    )
    sent = fake.sent[0]
    assert (
        "testuser1" not in sent
        and "testuser2" not in sent
        and "PC-SECRET-NAME" not in sent
        and "ABC123" not in sent
    )
    assert (
        out.loc[0, "ai_action"] == "SUGGEST_OBSERVED_USER"
        and out.loc[0, "ai_suggested_user"] == "testuser2"
    )


@pytest.mark.security
def test_triage_blocks_invented_user(monkeypatch: Any, tmp_path: Path) -> None:
    _, out = _triage(
        monkeypatch,
        tmp_path,
        {
            "action": "SUGGEST_OBSERVED_USER",
            "suggested_user": "U999",
            "confidence": 0.99,
            "reason": "guess",
        },
    )
    assert out.loc[0, "ai_action"] == "SEND_TO_REVIEWER" and out.loc[0, "guardrail"]


def test_make_golden(monkeypatch: Any, tmp_path: Path) -> None:
    import make_golden

    src = tmp_path / "v.csv"
    pd.DataFrame(
        {"Serial Number": [" ab-12 ", "X9"], "name_id": ["Test User 1 (TESTUSER1)", "testuser2"]}
    ).to_csv(src, index=False)
    out = tmp_path / "k.csv"
    monkeypatch.setattr(sys, "argv", ["mg", str(src), "--out", str(out)])
    make_golden.main()
    k = pd.read_csv(out, dtype=str)
    assert list(k.serial_number) == ["AB12", "X9"] and list(k.expected_user_id) == [
        "testuser1",
        "testuser2",
    ]


@pytest.mark.security
def test_triage_rejects_malformed_model_output(monkeypatch: Any, tmp_path: Path) -> None:
    _, out = _triage(monkeypatch, tmp_path, "not json at all")
    assert out.loc[0, "ai_action"] == "SEND_TO_REVIEWER"


@pytest.mark.security
def test_triage_rejects_unknown_action(monkeypatch: Any, tmp_path: Path) -> None:
    _, out = _triage(monkeypatch, tmp_path, {"action": "UPDATE_SERVICENOW", "confidence": 1})
    assert out.loc[0, "ai_action"] == "SEND_TO_REVIEWER"


def test_decision_confidence_is_bounded() -> None:
    from foundry import triage

    assert (
        triage.parse_decision('{"action": "ABSTAIN", "confidence": 7}').action == "SEND_TO_REVIEWER"
    )


def test_empty_triage_writes_headers_without_calling_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from foundry import triage

    run = _run_dir(tmp_path)
    monkeypatch.setattr(
        triage, "get_llm", lambda *_: pytest.fail("empty sample must not construct a model")
    )
    monkeypatch.setattr(
        sys, "argv", ["triage", "--run-dir", str(run), "--max-rows", "0", "--tag", "empty"]
    )
    triage.main()
    results = pd.read_csv(run / "triage" / "empty" / "triage_results.csv")
    assert results.empty
    assert list(results.columns) == triage.OUTPUT_COLUMNS


def test_triage_resumes_without_replaying_completed_rows_and_rejects_changed_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from foundry import triage

    run = _run_dir(tmp_path)
    report = run / "csv/1_User_Assignment.csv"
    frame = pd.read_csv(report, dtype=str, keep_default_na=False)
    second = frame.copy()
    second["serial_number"] = "DEF456"
    pd.concat([frame, second], ignore_index=True).to_csv(report, index=False)

    class InterruptedLLM(FakeLLM):
        def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> str:
            if self.sent:
                raise KeyboardInterrupt
            return super().chat(messages, **kwargs)

    interrupted = InterruptedLLM({"action": "ABSTAIN"})
    monkeypatch.setattr(triage, "get_llm", lambda *_: interrupted)
    args = ["triage", "--run-dir", str(run), "--tag", "resumable"]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(KeyboardInterrupt):
        triage.main()
    folder = run / "triage/resumable"
    checkpoint = json.loads((folder / "triage_progress.json").read_text())
    assert checkpoint["completed_rows"] == 1
    assert not (folder / "triage_results.csv").exists()
    resumed = FakeLLM({"action": "ABSTAIN"})
    monkeypatch.setattr(triage, "get_llm", lambda *_: resumed)
    monkeypatch.setattr(sys, "argv", [*args, "--resume"])
    triage.main()
    assert len(resumed.sent) == 1
    results = pd.read_csv(folder / "triage_results.csv")
    assert list(results["serial_number"]) == ["ABC123", "DEF456"]
    assert json.loads((folder / "triage_progress.json").read_text())["status"] == "COMPLETE"
    triage.main()
    assert len(resumed.sent) == 1
    with report.open("a") as handle:
        handle.write("\n")
    with pytest.raises(SystemExit, match="provenance differs"):
        triage.main()
    assert len(resumed.sent) == 1


def test_triage_paces_row_requests(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from foundry import triage

    run = _run_dir(tmp_path)
    report = run / "csv/1_User_Assignment.csv"
    frame = pd.read_csv(report, dtype=str, keep_default_na=False)
    second = frame.copy()
    second["serial_number"] = "DEF456"
    pd.concat([frame, second], ignore_index=True).to_csv(report, index=False)
    fake = FakeLLM({"action": "ABSTAIN"})
    monkeypatch.setattr(triage, "get_llm", lambda *_: fake)
    monkeypatch.setattr(triage.time, "monotonic", lambda: 10.0)
    sleeps: list[float] = []
    monkeypatch.setattr(triage.time, "sleep", sleeps.append)
    monkeypatch.setattr(sys, "argv", ["triage", "--run-dir", str(run), "--request-interval", "6.5"])
    triage.main()
    assert sleeps == [6.5]
    assert len(fake.sent) == 2


def test_compact_triage_uses_structured_snapshot_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from foundry import triage

    from lbrecon.evidence import RecordEvidence, SnapshotEvidence, write_evidence
    from lbrecon.reports import compact

    run = _run_dir(tmp_path)
    path = run / "csv" / "1_User_Assignment.csv"
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    compact(frame, ["date1", "date2"]).to_csv(path, index=False)
    snapshots = [
        SnapshotEvidence(
            snapshot=f"date{i}",
            has_alm=True,
            assigned_to="Test User 1 (testuser1)",
            observed_login="testuser2",
            install_status="in use",
            substatus="deployed",
            discovered=True,
            last_active="",
        )
        for i in (1, 2)
    ]
    write_evidence(
        run,
        "run",
        [RecordEvidence(serial_number="ABC123", serial_key="ABC123", snapshots=snapshots)],
    )
    fake = FakeLLM({"action": "SUGGEST_OBSERVED_USER", "suggested_user": "U002"})
    monkeypatch.setattr(triage, "get_llm", lambda *_: fake)
    monkeypatch.setattr(sys, "argv", ["triage", "--run-dir", str(run), "--tag", "local"])
    triage.main()
    sent = json.loads(fake.sent[0])["record"]
    assert len(sent["snapshots"]) == 2
    assert all(snapshot["observed_login"] == "U002" for snapshot in sent["snapshots"])


def test_provider_comparison_preserves_coverage_and_unknown_metrics() -> None:
    from foundry.compare_providers import summarize

    def result(serial: str) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "serial_number": serial,
                    "ai_action": "SUGGEST_OBSERVED_USER",
                    "ai_suggested_user": "TESTUSER1",
                }
            ]
        )

    summary, pairs, side = summarize({"local1": result(" ab-12 "), "local2": result("OTHER")})
    assert len(side) == 2
    assert list(summary["missing_rows"]) == [1, 1]
    assert summary["median_latency_ms"].isna().all()
    assert pairs["same_action"].isna().all()
    truth = pd.DataFrame([{"serial_number": "AB12", "expected_user_id": "testuser1"}])
    summary, _, _ = summarize({"local1": result(" ab-12 ")}, truth)
    assert summary.loc[0, "suggestion_precision"] == 1


def test_provider_comparison_rejects_duplicate_truth() -> None:
    from foundry.compare_providers import summarize

    frame = pd.DataFrame([{"serial_number": "A1", "ai_action": "ABSTAIN", "ai_suggested_user": ""}])
    truth = pd.DataFrame(
        [
            {"serial_number": "A1", "expected_user_id": "testuser1"},
            {"serial_number": "a-1", "expected_user_id": "testuser2"},
        ]
    )
    with pytest.raises(ValueError, match="duplicate"):
        summarize({"one": frame}, truth)


@pytest.mark.parametrize("tamper", [None, "evidence_sha256", "results"])
def test_tagged_comparison_validates_run_provenance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tamper: str | None
) -> None:
    from foundry import triage
    from foundry.compare_providers import main

    run = _run_dir(tmp_path)
    fake = FakeLLM({"action": "ABSTAIN", "confidence": 0.5})
    monkeypatch.setattr(triage, "get_llm", lambda *_: fake)
    for tag in ("first", "second"):
        monkeypatch.setattr(sys, "argv", ["triage", "--run-dir", str(run), "--tag", tag])
        triage.main()
    second = run / "triage" / "second"
    if tamper == "results":
        with (second / "triage_results.csv").open("a") as handle:
            handle.write("\n")
    elif tamper is not None:
        path = second / "triage_manifest.json"
        manifest = json.loads(path.read_text())
        manifest[tamper] = "different-evidence"
        path.write_text(json.dumps(manifest))
    if tamper is not None:
        with pytest.raises(ValueError, match=r"identical|match their manifest"):
            main(["--run-dir", str(run)])
        assert not (run / "triage" / "comparison").exists()
    else:
        assert main(["--run-dir", str(run)]) == 0
        comparison = run / "triage" / "comparison"
        pairs = pd.read_csv(comparison / "pairwise.csv")
        assert pairs.loc[0, "same_action"] == 1
        summary = pd.read_csv(comparison / "summary.csv")
        assert list(summary["missing_rows"]) == [0, 0]
        assert summary["suggestion_precision"].isna().all()
