"""Saved-agent evaluation tests use synthetic labels and fake managed services only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import httpx2 as httpx
import pandas as pd
import pytest
from foundry import evaluate_agent as ev
from openai import AuthenticationError

pytestmark = pytest.mark.unit


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Path, Path]:
    run = tmp_path / "run"
    (run / "csv").mkdir(parents=True)
    report = run / "csv/1_User_Assignment.csv"
    report.write_text("serial_number\nSYN1\nSYN2\n")
    folder = run / "triage/policy"
    folder.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "serial_number": "SYN1",
                "ai_action": "SUGGEST_OBSERVED_USER",
                "ai_suggested_user": "synthetic-person",
                "outcome": "completed",
            },
            {
                "serial_number": "SYN2",
                "ai_action": "ABSTAIN",
                "ai_suggested_user": "",
                "outcome": "completed",
            },
        ]
    ).to_csv(folder / "triage_results.csv", index=False)
    manifest: dict[str, object] = dict.fromkeys(
        ["prompt_sha256", "sample_sha256", "evidence_sha256", "rules_sha256"], "synthetic"
    )
    manifest.update(
        provider="foundry_agent_service",
        agent_name="synthetic-agent",
        agent_version="1",
        model="synthetic-model",
        prompt_version="synthetic-prompt",
        rows=2,
        pseudonymized=True,
        report_sha256=hashlib.sha256(report.read_bytes()).hexdigest(),
        results_sha256=hashlib.sha256((folder / "triage_results.csv").read_bytes()).hexdigest(),
    )
    (folder / "triage_manifest.json").write_text(json.dumps(manifest))
    truth = tmp_path / "truth.csv"
    truth.write_text(
        "serial_number,expected_action,expected_user_id\n"
        "syn-1,SUGGEST_OBSERVED_USER,SYNTHETIC-PERSON\nSYN2,ABSTAIN,\n"
    )
    return run, truth


def test_local_evaluation_never_constructs_cloud_client(
    sample: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ev, "score_foundry", lambda *a: pytest.fail("No network in local mode"))
    run, truth = sample
    result = ev.evaluate(run, "policy", truth, tmp_path / "evaluation")
    assert result["local"]["suggestion_precision"] == 1  # type: ignore[index]
    assert result["local"]["exact_decision_agreement"] == 1  # type: ignore[index]
    text = (tmp_path / "evaluation/evaluation_dataset.json").read_text()
    assert "synthetic-person" not in text and "SYN1" not in text
    assert '"U001"' in text
    with pytest.raises(FileExistsError):
        ev.evaluate(run, "policy", truth, tmp_path / "evaluation")


@pytest.mark.parametrize("mode", ["foundry", "both", "fallback"])
def test_remote_modes_require_approval_before_input_read(mode: Any, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="allow-cloud"):
        ev.evaluate(tmp_path, "policy", tmp_path / "missing", tmp_path / "out", mode=mode)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("mode", ["local", "both", "fallback"])
def test_explicit_modes_and_visible_fallback(
    mode: Any, sample: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(*_: object) -> dict[str, object]:
        raise ev.ManagedUnavailableError("synthetic transport outage")

    monkeypatch.setattr(ev, "score_foundry", unavailable)
    run, truth = sample
    if mode == "both":
        with pytest.raises(ev.ManagedUnavailableError):
            ev.evaluate(run, "policy", truth, tmp_path / "out", mode=mode, allow_cloud=True)
        failed = json.loads((tmp_path / "out/evaluation.json").read_text())
        assert failed["status"] == "failed" and failed["local"]["status"] == "completed"
    else:
        result = ev.evaluate(run, "policy", truth, tmp_path / "out", mode=mode, allow_cloud=True)
        assert result["status"] == ("local_fallback" if mode == "fallback" else "completed")


def test_truth_missing_records_and_invalid_keys_are_not_successful_predictions(
    sample: tuple[Path, Path],
) -> None:
    run, truth = sample
    with truth.open("a") as f:
        f.write("SYN3,SEND_TO_REVIEWER,\n")
    rows, _ = ev.prepare(run, "policy", truth)
    score = ev.score_local(rows)
    assert score["truth_rows_not_in_saved_run"] == 1
    assert score["exact_decision_agreement"] == pytest.approx(2 / 3)
    with truth.open("a") as f:
        f.write("SYN-1,ABSTAIN,\n")
    with pytest.raises(ValueError, match="duplicate"):
        ev.prepare(run, "policy", truth)


def test_authentication_errors_do_not_trigger_fallback(
    sample: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*_: object) -> dict[str, object]:
        response = httpx.Response(401, request=httpx.Request("POST", "https://synthetic.example"))
        raise AuthenticationError("synthetic", response=response, body=None)

    monkeypatch.setattr(ev, "score_foundry", denied)
    run, truth = sample
    with pytest.raises(AuthenticationError):
        ev.evaluate(run, "policy", truth, tmp_path / "out", mode="fallback", allow_cloud=True)
    assert json.loads((tmp_path / "out/evaluation.json").read_text())["status"] == "failed"


@pytest.mark.parametrize("status", ["completed", "failed", "in_progress"])
def test_managed_adapter_uses_precomputed_grading_not_agent_inference(
    sample: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    import azure.ai.projects
    import azure.identity

    monkeypatch.setenv("AZURE_AI_PROJECT_ENDPOINT", "https://synthetic.example/api/projects/test")
    client = MagicMock()
    client.evals.create.return_value = SimpleNamespace(id="eval-synthetic")
    completed = SimpleNamespace(
        id="run-synthetic",
        status=status,
        model_dump=lambda **_: {"id": "run-synthetic", "status": status},
    )
    client.evals.runs.create.return_value = completed
    project = MagicMock()
    project.__enter__.return_value = project
    project.get_openai_client.return_value.__enter__.return_value = client
    monkeypatch.setattr(azure.ai.projects, "AIProjectClient", lambda **_: project)
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", MagicMock())
    monkeypatch.setattr(azure.identity, "AzureCliCredential", MagicMock())
    run, truth = sample
    if status == "completed":
        result = ev.evaluate(run, "policy", truth, tmp_path / "out", mode="both", allow_cloud=True)
        assert result["status"] == "completed" and "local" in result and "foundry" in result
    else:
        with pytest.raises(ValueError, match=r"failed/canceled|still pending"):
            ev.evaluate(
                run,
                "policy",
                truth,
                tmp_path / "out",
                mode="fallback",
                allow_cloud=True,
                wait_seconds=0,
            )
        assert json.loads((tmp_path / "out/evaluation.json").read_text())["status"] == "failed"
        assert (
            json.loads((tmp_path / "out/foundry_reference.json").read_text())["run_id"]
            == "run-synthetic"
        )
    criteria = client.evals.create.call_args.kwargs["testing_criteria"]
    assert all(c["type"] == "string_check" and c["operation"] == "eq" for c in criteria)
    payload = client.evals.runs.create.call_args.kwargs["data_source"]
    assert payload["source"]["type"] == "file_content"
    assert "synthetic-person" not in json.dumps(payload) and "SYN1" not in json.dumps(payload)
    client.responses.create.assert_not_called()
    project.agents.create_version.assert_not_called()
