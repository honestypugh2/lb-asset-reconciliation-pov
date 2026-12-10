"""Synthetic policy, batch isolation, telemetry privacy and durable Agent Service tests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from foundry import agent_hybrid, hybrid_telemetry
from foundry.policy_triage import AgentDecision, enforce_policy, parse_batch, policy_evidence
from opentelemetry.sdk.trace.export import SpanExportResult

from builders import a_row, c_row, s_row, write_snapshot_folder
from lbrecon.cli import main
from lbrecon.config import RulesConfig
from lbrecon.evidence import RecordEvidence, SnapshotEvidence

pytestmark = pytest.mark.unit


def record(login: str = "synthetic2") -> RecordEvidence:
    return RecordEvidence(
        serial_number="PRIVATE-SERIAL",
        serial_key="PRIVATESERIAL",
        snapshots=[
            SnapshotEvidence(
                snapshot=f"2026-01-0{i}",
                has_alm=True,
                assigned_to="Test User (synthetic1)",
                observed_login=login,
                install_status="In use",
                substatus="Deployed",
                discovered=True,
                last_active="",
            )
            for i in range(1, 4)
        ],
    )


def suggestion(token: str = "U002") -> AgentDecision:
    return AgentDecision(
        row_id=0,
        action="SUGGEST_OBSERVED_USER",
        suggested_user=token,
        confidence=0.9,
        reason="Consistent personal account observed.",
    )


@pytest.mark.security
def test_policy_payload_is_allowlisted_and_excludes_private_rule_text(
    base_rules: RulesConfig,
) -> None:
    rules = base_rules.model_copy(update={"known_assignment_rules": []})
    row = {
        "review_flag": "DISCREPANCY",
        "Name": "PRIVATE-DEVICE",
        "model": "PRIVATE-MODEL",
        "S1 site": "PRIVATE-SITE",
        "reason": "PRIVATE-PERSON",
        "multi_device_user": "",
    }
    ev, mapping = policy_evidence(row, record(), rules, 0)
    text = json.dumps(ev)
    for private in (
        "PRIVATE-SERIAL",
        "PRIVATE-DEVICE",
        "PRIVATE-MODEL",
        "PRIVATE-SITE",
        "PRIVATE-PERSON",
        "synthetic1",
        "synthetic2",
        "Test User",
    ):
        assert private not in text
    assert mapping["U002"] == "synthetic2"
    other, other_mapping = policy_evidence(row, record("synthetic3"), rules, 1)
    assert other["accounts"] == ev["accounts"]
    assert other_mapping["U002"] == "synthetic3"
    assert enforce_policy(suggestion(), ev, rules)[0].action == "SUGGEST_OBSERVED_USER"


@pytest.mark.security
def test_shared_and_approved_assignment_constraints_are_enforced(base_rules: RulesConfig) -> None:
    from lbrecon.config import KnownAssignmentRule

    rules = base_rules.model_copy(
        update={
            "known_assignment_rules": [
                KnownAssignmentRule(
                    suggest="approved-owner",
                    basis="PRIVATE-CORRESPONDENCE",
                    login_equals="synthetic2",
                )
            ],
        }
    )
    ev, _ = policy_evidence({"review_flag": "DISCREPANCY"}, record(), rules, 0)
    assert ev["approved_assignment"] == "U003"
    assert "PRIVATE-CORRESPONDENCE" not in json.dumps(ev)
    assert enforce_policy(suggestion(), ev, rules)[0].action == "SEND_TO_REVIEWER"
    keep = suggestion().model_copy(
        update={"action": "KEEP_CURRENT_ASSIGNMENT", "suggested_user": None}
    )
    assert enforce_policy(keep, ev, rules)[0].action == "SEND_TO_REVIEWER"
    shared, _ = policy_evidence(
        {"review_flag": "REVIEW - MULTIUSER"}, record("12345"), base_rules, 0
    )
    assert enforce_policy(suggestion(), shared, base_rules)[0].action == "SEND_TO_REVIEWER"
    assert enforce_policy(suggestion("U999"), ev, rules)[0].action == "SEND_TO_REVIEWER"


@pytest.mark.parametrize("kind", ["duplicate", "missing", "extra", "too_many_words", "malformed"])
def test_invalid_batches_refer_every_expected_row(kind: str) -> None:
    first = suggestion().model_dump()
    second = {**first, "row_id": 1}
    decisions = [first, second]
    if kind == "duplicate":
        decisions = [first, first]
    elif kind == "missing":
        decisions = [first]
    elif kind == "extra":
        decisions.append({**first, "row_id": 9})
    elif kind == "too_many_words":
        decisions[0] = {**first, "reason": "word " * 26}
    raw = "invalid" if kind == "malformed" else json.dumps({"decisions": decisions})
    parsed, invalid = parse_batch(raw, [0, 1])
    assert invalid and [d.row_id for d in parsed] == [0, 1]
    assert all(d.action == "SEND_TO_REVIEWER" for d in parsed)
    ordered, invalid = parse_batch(json.dumps({"decisions": [second, first]}), [0, 1])
    assert not invalid and [d.row_id for d in ordered] == [0, 1]


def fake_exporter(monkeypatch: pytest.MonkeyPatch, *, fail_batch_once: bool = False) -> list[Any]:
    spans: list[Any] = []
    pending_failure = [fail_batch_once]

    class Exporter:
        def __init__(self, **kwargs: Any) -> None:
            assert kwargs["disable_offline_storage"] is True

        def export(self, batch: Any) -> SpanExportResult:
            spans.extend(batch)
            if pending_failure[0] and any(s.name == "hybrid.batch" for s in batch):
                pending_failure[0] = False
                return SpanExportResult.FAILURE
            return SpanExportResult.SUCCESS

        def shutdown(self) -> None:
            pass

    monkeypatch.setattr(hybrid_telemetry, "AzureMonitorTraceExporter", Exporter)
    return spans


@pytest.mark.security
def test_telemetry_is_required_and_never_records_exception_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="CONNECTION_STRING"):
        hybrid_telemetry.HybridTelemetry(None)
    spans = fake_exporter(monkeypatch)
    telemetry = hybrid_telemetry.HybridTelemetry("synthetic")
    with (
        pytest.raises(RuntimeError, match="PRIVATE"),
        telemetry.span("hybrid.batch", {"hybrid.batch_rows": 2}),
    ):
        raise RuntimeError("PRIVATE-SERIAL CUSTOMER-RESPONSE SECRET")
    telemetry.close()
    assert len(spans) == 1
    assert spans[0].status.status_code.name == "ERROR"
    assert not spans[0].events
    assert "PRIVATE" not in spans[0].to_json()
    assert set(spans[0].resource.attributes) == {"service.name", "service.version"}


def synthetic_run(tmp_path: Path) -> tuple[Path, Path]:
    for i in range(1, 4):
        write_snapshot_folder(
            tmp_path / "raw",
            f"2026-01-0{i}",
            [a_row(f"PRIVATE-SERIAL-{n}", "Test User (synthetic1)") for n in range(3)],
            [c_row(f"PRIVATE-SERIAL-{n}", "Test User (synthetic1)") for n in range(3)],
            [s_row(f"PRIVATE-SERIAL-{n}", f"synthetic{n + 2}") for n in range(3)],
        )
    root = Path(__file__).resolve().parents[1]
    rules_path = tmp_path / "rules.yaml"
    rules_path.write_bytes((root / "config/rules.yaml").read_bytes())
    assert (
        main(
            [
                "--data",
                str(tmp_path / "raw"),
                "--out",
                str(tmp_path / "output"),
                "--config",
                str(rules_path),
                "--no-overlay",
                "--run-id",
                "synthetic",
            ]
        )
        == 0
    )
    return tmp_path / "output/synthetic", rules_path


@pytest.mark.parametrize("failure_mode", ["transport", "telemetry"])
def test_agent_service_checkpoints_resume_without_replaying_and_pin_definition(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
) -> None:
    run, rules = synthetic_run(tmp_path)
    original = (run / "csv/1_User_Assignment.csv").read_bytes()
    spans = fake_exporter(monkeypatch, fail_batch_once=failure_mode == "telemetry")
    sent: list[dict[str, Any]] = []
    fail = [True]
    created: list[str] = []
    model = "synthetic-model"

    class Project:
        def __init__(self, **_: Any) -> None:
            self.agents = SimpleNamespace(create_version=self.create, get_version=self.get)

        def create(self, **kwargs: Any) -> SimpleNamespace:
            created.append(kwargs["agent_name"])
            return self.get()

        def get(self, *_: Any) -> SimpleNamespace:
            return SimpleNamespace(version="1", definition=agent_hybrid.definition(model))

        def get_openai_client(self, **_: Any) -> Project:
            self.responses = SimpleNamespace(create=self.respond)
            return self

        def respond(self, **kwargs: Any) -> SimpleNamespace:
            if sent and fail[0] and failure_mode == "transport":
                raise TimeoutError("PRIVATE RESPONSE DATA")
            sent.append(kwargs)
            records = json.loads(kwargs["input"])["records"]
            return SimpleNamespace(
                id=f"resp-{len(sent)}",
                status="completed",
                usage=SimpleNamespace(input_tokens=100, output_tokens=20),
                output_text=json.dumps(
                    {
                        "decisions": [
                            {**suggestion().model_dump(), "row_id": r["row_id"]}
                            for r in reversed(records)
                        ]
                    }
                ),
            )

        def __enter__(self) -> Project:
            return self

        def __exit__(self, *_: Any) -> None:
            pass

    monkeypatch.setattr(agent_hybrid, "AIProjectClient", Project)
    monkeypatch.setattr(
        agent_hybrid, "DefaultAzureCredential", lambda: SimpleNamespace(close=lambda: None)
    )
    monkeypatch.setattr(
        agent_hybrid,
        "FoundrySettings",
        lambda: SimpleNamespace(
            azure_ai_project_endpoint="https://synthetic.example/api/projects/test",
            azure_cli_tenant_id=None,
            azure_cli_subscription_id=None,
            applicationinsights_connection_string="synthetic",
            triage_model_deployment=None,
            azure_ai_model_deployment=model,
        ),
    )
    args = argparse.Namespace(
        run_dir=run,
        rules=rules,
        tag="policy-v2",
        model=None,
        agent_name="synthetic-agent",
        agent_version=None,
        create_agent=True,
        allow_row_data=True,
        max_rows=3,
        batch_size=2,
        request_interval=0,
        resume=False,
    )
    with pytest.raises(RuntimeError, match="Agent hybrid stopped") as error:
        agent_hybrid.execute(args)
    assert "PRIVATE" not in str(error.value)
    checkpoint = run / "triage/policy-v2/triage_progress.json"
    assert json.loads(checkpoint.read_text())["completed_rows"] == 2
    fail[0] = False
    args.resume, args.create_agent = True, False
    result_dir = agent_hybrid.execute(args)
    assert created == ["synthetic-agent"] and len(sent) == 2
    assert len(json.loads(sent[1]["input"])["records"]) == 1
    assert all(not call["store"] and "agent_reference" in call["extra_body"] for call in sent)
    assert all(
        "PRIVATE-SERIAL" not in call["input"] and "synthetic1" not in call["input"] for call in sent
    )
    out = pd.read_csv(result_dir / "triage_results.csv", keep_default_na=False)
    assert len(out) == 3 and (out["ai_action"] == "SUGGEST_OBSERVED_USER").all()
    assert (out["Asset Management decision"] == "").all()
    assert (run / "csv/1_User_Assignment.csv").read_bytes() == original
    assert all("PRIVATE" not in span.to_json() for span in spans)
    if failure_mode == "telemetry":
        assert any(s.name == "hybrid.batch.recovered" for s in spans)
    args.batch_size = 1
    with pytest.raises(ValueError, match="provenance"):
        agent_hybrid.execute(args)
