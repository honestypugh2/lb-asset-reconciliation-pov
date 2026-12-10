"""Synthetic aggregate review tests: no models, credentials or network."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from foundry.ai_review import REQUIREMENTS, TOPICS, load_grounding, parse_review, review_run
from foundry.llm import LLM, is_local_endpoint
from foundry.telemetry import configure_telemetry

pytestmark = pytest.mark.unit


def _run(path: Path) -> Path:
    (path / "csv").mkdir()
    (path / "csv" / "Summary.csv").write_text(
        "metric,value\nReport 1: MATCH,2\nReport 1: MANUAL VERIFY,3\n"
        "Report 3b: ALM serials with no CMDB record (latest),1\n"
        "DQ_Serial_Format,0\nCheck arbitrary-private-name,9\nSnapshots,private-snapshot-label\n",
        encoding="utf-8",
    )
    (path / "run_manifest.json").write_text(
        json.dumps(
            {
                "run_id": "private-id",
                "snapshots": {"private-label": {"alm": {"file": "private-name.csv"}}},
                "writes_to_source_systems": False,
                "spec_check": "PASS",
                "row_counts": {"1_User_Assignment": 2},
                "options": {"compact": True},
            }
        ),
        encoding="utf-8",
    )
    return path


def _reply() -> dict[str, Any]:
    return {
        "status": "advisory",
        "covered_topics": list(TOPICS),
        "findings": [
            {
                "topic": "report1",
                "requirement_ids": ["REQ-02"],
                "observation": "Matching assignments counted.",
                "citations": [{"metric": "Report 1: MATCH", "value": "2"}],
                "suggested_verification": "Verify assignment evidence manually.",
            }
        ],
        "requirements": [
            {
                "requirement_id": r.id,
                "status": "policy_unresolved" if r.unresolved_policy else "not_demonstrated",
                "limitation": "Counts cannot prove row-level correctness.",
            }
            for r in REQUIREMENTS
        ],
        "limitations": [
            f"{topic}: aggregate evidence alone cannot demonstrate correctness." for topic in TOPICS
        ],
    }


class FakeLLM:
    provider, model, is_local = "ollama", "synthetic", True

    def __init__(self, reply: str) -> None:
        self.reply, self.sent = reply, ""

    def chat(self, messages: list[dict[str, str]], **_: Any) -> str:
        self.sent = json.dumps(messages)
        return self.reply


def test_review_is_aggregate_grounded_and_isolated(tmp_path: Path) -> None:
    rd = _run(tmp_path)
    original = (rd / "csv" / "Summary.csv").read_bytes()
    fake = FakeLLM(json.dumps(_reply()))
    first = review_run(rd, provider="ollama", model="synthetic", llm=fake)
    second = review_run(rd, provider="ollama", model="synthetic", llm=fake)
    assert first != second and first.exists() and second.exists()
    assert "private" not in fake.sent
    assert (rd / "csv" / "Summary.csv").read_bytes() == original
    provenance = json.loads((first.parent / "provenance.json").read_text())
    assert provenance["status"] == "advisory" and provenance["data_boundary"] == "aggregate-only"
    assert set(provenance["inputs_sha256"]) == {"Summary.csv", "run_manifest.json"}
    assert len(provenance["prompt_sha256"]) == 64


def test_manual_verification_is_grounded_requirement_evidence(tmp_path: Path) -> None:
    payload, _ = load_grounding(_run(tmp_path))
    reply = _reply()
    reply["findings"][0].update(
        requirement_ids=["REQ-08"],
        observation="Manual verification cases remain advisory.",
        citations=[{"metric": "Report 1: MANUAL VERIFY", "value": "3"}],
    )
    assert parse_review(json.dumps(reply), payload["metrics"]).findings[0].citations[0].value == "3"


@pytest.mark.parametrize(
    "mutation", ["metric", "value", "requirement", "policy", "coverage", "assessment"]
)
def test_review_rejects_invented_or_incomplete_evidence(tmp_path: Path, mutation: str) -> None:
    payload, _ = load_grounding(_run(tmp_path))
    reply = _reply()
    if mutation == "metric":
        reply["findings"][0]["citations"][0]["metric"] = "Report 1: INVENTED"
    elif mutation == "value":
        reply["findings"][0]["citations"][0]["value"] = "999"
    elif mutation == "requirement":
        reply["findings"][0]["requirement_ids"] = ["REQ-99"]
    elif mutation == "policy":
        reply["requirements"][-1]["status"] = "aggregate_evidence_only"
    elif mutation == "coverage":
        reply["covered_topics"].pop()
    else:
        reply["requirements"].pop()
    with pytest.raises(ValueError):
        parse_review(json.dumps(reply), payload["metrics"])


@pytest.mark.parametrize("reply", ["", "not json", '{"status":"success"}'])
def test_failed_model_never_produces_success_artifact(tmp_path: Path, reply: str) -> None:
    rd = _run(tmp_path)
    with pytest.raises(RuntimeError, match="no advisory"):
        review_run(rd, provider="ollama", model="synthetic", llm=FakeLLM(reply))
    assert not list(rd.rglob("ai_review.json"))
    failures = list(rd.rglob("provenance.json"))
    assert len(failures) == 1 and json.loads(failures[0].read_text())["status"] == "failed"


@pytest.mark.parametrize("error_type", [OSError, RuntimeError, ValueError])
def test_expected_model_errors_preserve_failed_provenance(
    tmp_path: Path,
    error_type: type[Exception],
) -> None:
    class FailingLLM(FakeLLM):
        def chat(self, *_: Any, **__: Any) -> str:
            raise error_type("synthetic failure")

    rd = _run(tmp_path)
    with pytest.raises(RuntimeError, match="no advisory") as exc:
        review_run(rd, provider="ollama", model="synthetic", llm=FailingLLM(""))
    assert isinstance(exc.value.__cause__, error_type)
    assert not list(rd.rglob("ai_review.json"))
    assert (
        json.loads(next(rd.rglob("provenance.json")).read_text())["error_type"]
        == error_type.__name__
    )


def test_api_error_preserves_failed_provenance(tmp_path: Path) -> None:
    import httpx2
    from openai import APIError

    class FailingLLM(FakeLLM):
        def chat(self, *_: Any, **__: Any) -> str:
            raise APIError(
                "synthetic failure",
                request=httpx2.Request("POST", "https://synthetic.example"),
                body=None,
            )

    rd = _run(tmp_path)
    with pytest.raises(RuntimeError, match="no advisory") as exc:
        review_run(rd, provider="ollama", model="synthetic", llm=FailingLLM(""))
    assert isinstance(exc.value.__cause__, APIError)
    assert json.loads(next(rd.rglob("provenance.json")).read_text())["status"] == "failed"


@pytest.mark.parametrize("bad_request", [True, False])
def test_temperature_retry_is_only_for_bad_request(bad_request: bool) -> None:
    import httpx2
    from openai import APIConnectionError, BadRequestError

    request = httpx2.Request("POST", "https://synthetic.example")
    error = (
        BadRequestError(
            "temperature unsupported", response=httpx2.Response(400, request=request), body=None
        )
        if bad_request
        else APIConnectionError(message="temperature connection problem", request=request)
    )
    attempts: list[dict[str, Any]] = []

    def create(**kwargs: Any) -> Any:
        attempts.append(kwargs)
        if len(attempts) == 1:
            raise error
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content="synthetic"),
                )
            ]
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    llm = LLM(client, "synthetic", "ollama")
    if bad_request:
        assert llm.chat([]) == "synthetic"
        assert len(attempts) == 2 and "temperature" not in attempts[1]
        assert llm.chat([]) == "synthetic"
        assert len(attempts) == 3 and "temperature" not in attempts[2]
    else:
        with pytest.raises(APIConnectionError):
            llm.chat([])
        assert len(attempts) == 1


def test_local_evaluation_scores_explicit_record_fields(monkeypatch: Any, tmp_path: Path) -> None:
    from foundry import evaluate

    rd = _run(tmp_path)
    (rd / "csv" / "1_User_Assignment.csv").write_text(
        "serial_number,review_flag,suggested_assignee\nSYN-1,MANUAL VERIFY,synthetic\n",
        encoding="utf-8",
    )
    truth = rd / "synthetic_truth.csv"
    truth.write_text(
        "serial_number,expected_user_id,expected_flag\nSYN-1,SYNTHETIC,MANUAL VERIFY\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["evaluate", "--run-dir", str(rd), "--truth", str(truth)])
    evaluate.main()
    metrics = json.loads((rd / "evaluation.json").read_text())
    assert metrics["suggestion_precision"] == 1 and metrics["flag_agreement"] == 1
    assert metrics["suggestions_scored"] == 1 and metrics["truth_rows_not_in_report"] == 0


def test_local_evaluation_separates_precision_coverage_and_missing_rows(
    monkeypatch: Any, tmp_path: Path
) -> None:
    from foundry import evaluate

    rd = _run(tmp_path)
    (rd / "csv/1_User_Assignment.csv").write_text(
        "serial_number,review_flag,suggested_assignee\nSYN1,DISCREPANCY,synthetic\nSYN2,REVIEW,\n",
        encoding="utf-8",
    )
    truth = tmp_path / "truth.csv"
    truth.write_text(
        "serial_number,expected_user_id,expected_flag\n"
        " syn-1 ,SYNTHETIC,DISCREPANCY\nSYN2,synthetic,REVIEW\nSYN3,synthetic,REVIEW\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["evaluate", "--run-dir", str(rd), "--truth", str(truth)])
    evaluate.main()
    metrics = json.loads((rd / "evaluation.json").read_text())
    assert metrics["suggestion_precision"] == 1
    assert metrics["suggestions_scored"] == 1 and metrics["no_suggestion_rows"] == 1
    assert metrics["suggestion_coverage"] == pytest.approx(1 / 3)
    assert metrics["truth_rows_not_in_report"] == 1 and metrics["flag_agreement"] == 1
    truth.write_text(
        "serial_number,expected_user_id\nSYN-1,synthetic\nSYN1,other\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="unique, nonblank"):
        evaluate.build_rows(rd, truth)


def test_cloud_requires_explicit_approval_before_reading_or_resolving(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="allow-cloud"):
        review_run(tmp_path, provider="foundry", model="synthetic")
    fake = FakeLLM(json.dumps(_reply()))
    fake.is_local = False
    with pytest.raises(ValueError, match="allow-cloud"):
        review_run(_run(tmp_path), provider="ollama", model="synthetic", llm=fake)
    assert not fake.sent


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [
        ("http://127.0.0.1:11434/v1", True),
        ("http://[::1]:8080/v1", True),
        ("http://localhost:8080/v1", True),
        ("https://remote.example/v1", False),
        ("http://localhost.evil.example/v1", False),
        ("http://user:password@localhost/v1", False),
    ],
)
def test_locality_uses_endpoint_not_label(endpoint: str, expected: bool) -> None:
    assert is_local_endpoint(endpoint) is expected


def test_explicit_trusted_host_and_disabled_telemetry() -> None:
    assert is_local_endpoint("http://host.internal:8080/v1", ("host.internal",))
    assert configure_telemetry() is False
    with pytest.raises(ValueError, match="explicit"):
        configure_telemetry(enabled=True)


def test_telemetry_disables_automatic_content_capture(monkeypatch: Any) -> None:
    telemetry_module = pytest.importorskip("azure.monitor.opentelemetry")
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        telemetry_module, "configure_azure_monitor", lambda **kw: captured.update(kw)
    )
    assert configure_telemetry(enabled=True, connection_string="synthetic-test-only")
    assert (
        captured["disable_tracing"]
        and captured["disable_metrics"]
        and captured["disable_offline_storage"]
    )
    assert not captured["enable_live_metrics"]
    assert all(not value["enabled"] for value in captured["instrumentation_options"].values())
    assert captured["logger_name"] == "lbrecon.ai.metadata"


@pytest.mark.parametrize(
    ("finish", "content"),
    [
        ("length", "partial"),
        ("content_filter", ""),
        ("stop", ""),
        (None, "partial"),
    ],
)
def test_llm_rejects_incomplete_or_empty_model_results(finish: str | None, content: str) -> None:
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish,
                message=SimpleNamespace(content=content),
            )
        ]
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=lambda **_: response),
        )
    )
    with pytest.raises(RuntimeError, match="no advisory"):
        LLM(client, "synthetic", "ollama").chat([])


def test_analyst_refuses_cloud_without_approval(monkeypatch: Any, tmp_path: Path) -> None:
    from foundry import analyst_agent

    monkeypatch.setattr(
        sys, "argv", ["analyst", "--run-dir", str(tmp_path), "--question", "Count findings"]
    )
    with pytest.raises(SystemExit) as exc:
        analyst_agent.main()
    assert exc.value.code == 2


@pytest.mark.parametrize("response_status", ["completed", "failed"])
def test_analyst_uses_current_version_response_api_and_cleans_up(
    monkeypatch: Any,
    tmp_path: Path,
    response_status: str,
) -> None:
    projects = pytest.importorskip("azure.ai.projects")
    identity = pytest.importorskip("azure.identity")
    from foundry import analyst_agent

    _run(tmp_path)
    calls: list[Any] = []

    class Context:
        def __init__(self, **kwargs: Any) -> None:
            self.__dict__.update(kwargs)

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_: Any) -> None:
            pass

    def create_version(**kwargs: Any) -> Any:
        calls.append(("version", kwargs))
        return SimpleNamespace(name="synthetic-agent", version="1")

    def create_response(**kwargs: Any) -> Any:
        calls.append(("response", kwargs))
        return SimpleNamespace(
            id="synthetic-response", status=response_status, output_text="Synthetic advisory"
        )

    client = Context(
        files=SimpleNamespace(
            create=lambda **_: SimpleNamespace(id="synthetic-file"),
            delete=lambda file_id: calls.append(("delete-file", file_id)),
        ),
        responses=SimpleNamespace(
            create=create_response,
            delete=lambda response_id: calls.append(("delete-response", response_id)),
        ),
    )
    project = Context(
        agents=SimpleNamespace(
            create_version=create_version,
            delete_version=lambda name, version: calls.append(("delete-version", name, version)),
        ),
        get_openai_client=lambda **_: client,
    )
    monkeypatch.setattr(projects, "AIProjectClient", lambda **_: project)
    monkeypatch.setattr(identity, "DefaultAzureCredential", object)
    monkeypatch.setenv("AZURE_AI_PROJECT_ENDPOINT", "https://synthetic.example/projects/test")
    monkeypatch.setenv("AZURE_AI_MODEL_DEPLOYMENT", "synthetic")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "analyst",
            "--run-dir",
            str(tmp_path),
            "--question",
            "Count findings",
            "--summary-only",
            "--allow-cloud",
        ],
    )
    if response_status == "completed":
        analyst_agent.main()
    else:
        with pytest.raises(RuntimeError, match="incomplete"):
            analyst_agent.main()
    definition = next(call[1]["definition"] for call in calls if call[0] == "version")
    assert definition.model == "synthetic"
    assert definition.tools[0].container.file_ids == ["synthetic-file"]
    reference = next(
        call[1]["extra_body"]["agent_reference"] for call in calls if call[0] == "response"
    )
    assert reference == {"type": "agent_reference", "name": "synthetic-agent", "version": "1"}
    assert ("delete-file", "synthetic-file") in calls
    assert ("delete-version", "synthetic-agent", "1") in calls
    assert ("delete-response", "synthetic-response") in calls
