"""Call a versioned Foundry prompt agent with minimized report evidence.

The local runner validates policy, responses and suggestions, saves resumable
checkpoints, and exports metadata-only traces. The cloud agent has no tools;
it does not run reconciliation or update source systems. This is separate from
direct-model triage and the future hosted Agent Framework orchestrator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import re
import time
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

import pandas as pd
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import (
    PromptAgentDefinition,
    PromptAgentDefinitionTextOptions,
    TextResponseFormatJsonSchema,
)
from azure.identity import AzureCliCredential, DefaultAzureCredential
from foundry.hybrid_telemetry import HybridTelemetry
from foundry.policy_triage import (
    INSTRUCTIONS,
    PROMPT_VERSION,
    BatchDecisions,
    batch_payload,
    enforce_policy,
    parse_batch,
    policy_evidence,
)
from foundry.settings import FoundrySettings
from foundry.triage import OUTPUT_COLUMNS

from lbrecon.config import load_rules, rules_fingerprint
from lbrecon.evidence import load_evidence

log = logging.getLogger(__name__)


class BatchCall(TypedDict):
    response_id: str
    trace_id: str
    trace_exported: bool
    rows: int
    latency_ms: float
    input_tokens: int
    output_tokens: int


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def atomic_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def definition(model: str) -> PromptAgentDefinition:
    return PromptAgentDefinition(
        model=model,
        instructions=INSTRUCTIONS,
        tools=[],
        text=PromptAgentDefinitionTextOptions(
            format=TextResponseFormatJsonSchema(
                name="asset_triage_batch",
                schema=BatchDecisions.model_json_schema(),
                strict=True,
            )
        ),
    )


def execute(a: argparse.Namespace) -> Path:
    if not a.allow_row_data:
        raise ValueError("Agent Service row evidence requires approval and --allow-row-data.")
    cfg = FoundrySettings()
    if not cfg.azure_ai_project_endpoint:
        raise ValueError("Set AZURE_AI_PROJECT_ENDPOINT.")
    rules = load_rules(a.rules)
    run_manifest = json.loads((a.run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    if rules_fingerprint(rules) != run_manifest["effective_rules_sha256"]:
        raise ValueError("Effective policy differs from the deterministic run; no calls made.")
    evidence = load_evidence(a.run_dir)
    records = {r.serial_number: r for r in evidence.records}
    report_path = a.run_dir / "csv" / "1_User_Assignment.csv"
    report_hash = hashlib.sha256(report_path.read_bytes()).hexdigest()
    report = pd.read_csv(report_path, dtype=str, keep_default_na=False)
    selected = report[report["review_flag"].str.startswith(("REVIEW", "DISCREPANCY"))].head(
        a.max_rows
    )
    rows = [
        {str(key): str(value) for key, value in row.items()} for row in selected.to_dict("records")
    ]
    if not rows or selected["serial_number"].duplicated().any():
        raise ValueError("Select a nonempty population of unique Report 1 records.")
    payloads, mappings = [], []
    for i, row in enumerate(rows):
        ev, mapping = policy_evidence(row, records[row["serial_number"]], rules, i)
        payloads.append(ev)
        mappings.append(mapping)
    model = a.model or cfg.triage_model_deployment or cfg.azure_ai_model_deployment
    agent_definition = definition(model)
    provenance = {
        "provider": "foundry_agent_service",
        "model": model,
        "project_endpoint": str(cfg.azure_ai_project_endpoint),
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": hashlib.sha256(INSTRUCTIONS.encode()).hexdigest(),
        "definition_sha256": digest(agent_definition.as_dict()),
        "rules_sha256": rules_fingerprint(rules),
        "report_sha256": report_hash,
        "sample_sha256": digest(selected["serial_number"].tolist()),
        "evidence_sha256": digest([batch_payload(payloads, rules)]),
        "agent_name": a.agent_name,
        "batch_size": a.batch_size,
        "request_interval_seconds": a.request_interval,
        "pseudonymized": True,
        "tag": a.tag,
    }
    out_dir = a.run_dir / "triage" / a.tag
    checkpoint = out_dir / "triage_progress.json"
    results: list[dict[str, object]] = []
    calls: list[BatchCall] = []
    run_id = uuid4().hex
    version = a.agent_version
    if a.resume:
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        if (
            saved["provenance"] != provenance
            or saved["results_sha256"] != digest(saved["results"])
            or saved["calls_sha256"] != digest(saved["calls"])
        ):
            raise ValueError("Checkpoint provenance or result hash differs; no calls made.")
        results, calls, run_id = saved["results"], saved["calls"], saved["run_id"]
        if version and version != saved["agent_version"]:
            raise ValueError("Resume must use the saved immutable agent version.")
        version = saved["agent_version"]
        if len(results) > len(rows) or any(
            set(result) != set(OUTPUT_COLUMNS)
            or result["serial_number"] != row["serial_number"]
            or result["engine_flag"] != row["review_flag"]
            for result, row in zip(results, rows, strict=False)
        ):
            raise ValueError("Checkpoint rows do not match selected reports.")
    elif out_dir.exists():
        raise ValueError("Tag already exists; choose a new tag or --resume.")
    if not a.create_agent and not version:
        raise ValueError("Supply --agent-version, --resume, or explicit --create-agent.")
    if a.create_agent and a.resume:
        raise ValueError("Do not create another agent version while resuming.")
    out_dir.mkdir(parents=True, exist_ok=True)

    def save(status: str) -> None:
        atomic_json(
            checkpoint,
            {
                "status": status,
                "updated_utc": datetime.now(UTC).isoformat(),
                "run_id": run_id,
                "expected_rows": len(rows),
                "completed_rows": len(results),
                "agent_version": version,
                "provenance": provenance,
                "results": results,
                "results_sha256": digest(results),
                "calls": calls,
                "calls_sha256": digest(calls),
            },
        )

    with ExitStack() as stack:
        telemetry = HybridTelemetry(cfg.applicationinsights_connection_string)
        stack.callback(telemetry.close)
        if cfg.azure_cli_subscription_id:
            credential = AzureCliCredential(
                subscription=cfg.azure_cli_subscription_id, process_timeout=60
            )
        elif cfg.azure_cli_tenant_id:
            credential = AzureCliCredential(tenant_id=cfg.azure_cli_tenant_id, process_timeout=60)
        else:
            credential = DefaultAzureCredential()
        stack.callback(credential.close)
        project = stack.enter_context(
            AIProjectClient(endpoint=str(cfg.azure_ai_project_endpoint), credential=credential)
        )
        if a.create_agent:
            agent = project.agents.create_version(
                agent_name=a.agent_name, definition=agent_definition
            )
            version = agent.version
        else:
            agent = project.agents.get_version(a.agent_name, version)
        if digest(agent.definition.as_dict()) != provenance["definition_sha256"]:
            raise ValueError("Agent definition differs from local versioned instructions/schema.")
        save("RUNNING")
        client = stack.enter_context(project.get_openai_client(timeout=180, max_retries=2))
        common = {
            "gen_ai.agent.name": a.agent_name,
            "gen_ai.agent.id": f"{a.agent_name}:{version}",
            "gen_ai.request.model": model,
            "hybrid.run_id": run_id,
            "hybrid.prompt_version": PROMPT_VERSION,
        }
        next_request = time.monotonic()
        try:
            with telemetry.span("hybrid.preflight", common):
                pass
            for call in calls:
                if not call["trace_exported"]:
                    with telemetry.span(
                        "hybrid.batch.recovered",
                        {
                            **common,
                            "hybrid.batch_rows": int(call["rows"]),
                            "hybrid.original_latency_ms": float(call["latency_ms"]),
                            "gen_ai.usage.input_tokens": int(call["input_tokens"]),
                            "gen_ai.usage.output_tokens": int(call["output_tokens"]),
                        },
                    ) as recovered:
                        call["trace_id"] = f"{recovered.get_span_context().trace_id:032x}"
                    call["trace_exported"] = True
                    save("RUNNING")
            while len(results) < len(rows):
                start = len(results)
                batch = payloads[start : start + a.batch_size]
                delay = next_request - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                next_request = time.monotonic() + a.request_interval
                started = time.perf_counter()
                with telemetry.span(
                    "hybrid.batch",
                    {
                        **common,
                        "gen_ai.operation.name": "invoke_agent",
                        "hybrid.batch_index": len(calls),
                        "hybrid.batch_rows": len(batch),
                    },
                ) as span:
                    response = client.responses.create(
                        input=batch_payload(batch, rules),
                        store=False,
                        extra_body={
                            "agent_reference": {
                                "type": "agent_reference",
                                "name": a.agent_name,
                                "version": version,
                            }
                        },
                        extra_headers={
                            "traceparent": (
                                f"00-{span.get_span_context().trace_id:032x}-"
                                f"{span.get_span_context().span_id:016x}-01"
                            )
                        },
                    )
                    if response.status != "completed" or not response.output_text:
                        raise RuntimeError("Agent response incomplete or refused; resume required.")
                    decisions, invalid = parse_batch(
                        response.output_text, [int(ev["row_id"]) for ev in batch]
                    )
                    elapsed = round((time.perf_counter() - started) * 1000, 3)
                    for proposed, ev in zip(decisions, batch, strict=True):
                        decision, note = enforce_policy(proposed, ev, rules)
                        i = decision.row_id
                        results.append(
                            {
                                "serial_number": rows[i]["serial_number"],
                                "engine_flag": rows[i]["review_flag"],
                                "ai_action": decision.action,
                                "ai_suggested_user": mappings[i].get(
                                    decision.suggested_user or "", ""
                                ),
                                "ai_confidence": decision.confidence,
                                "ai_reason": decision.reason,
                                "guardrail": note,
                                "outcome": "invalid_output"
                                if invalid
                                else ("guardrail_override" if note else "completed"),
                                "error_type": "InvalidBatch" if invalid else "",
                                "latency_ms": elapsed,
                                "Asset Management decision": "",
                            }
                        )
                    trace_id = f"{span.get_span_context().trace_id:032x}"
                    call: BatchCall = {
                        "response_id": response.id,
                        "trace_id": trace_id,
                        "trace_exported": False,
                        "rows": len(batch),
                        "latency_ms": elapsed,
                        "input_tokens": response.usage.input_tokens if response.usage else 0,
                        "output_tokens": response.usage.output_tokens if response.usage else 0,
                    }
                    calls.append(call)
                    span.set_attribute("gen_ai.usage.input_tokens", call["input_tokens"])
                    span.set_attribute("gen_ai.usage.output_tokens", call["output_tokens"])
                    span.set_attribute(
                        "hybrid.guardrail_count",
                        sum(r["outcome"] != "completed" for r in results[start:]),
                    )
                    for action, count in Counter(r["ai_action"] for r in results[start:]).items():
                        span.set_attribute(f"hybrid.actions.{action}", count)
                    # Checkpoint before synchronous export: export failure must not replay inference.
                    save("RUNNING")
                call["trace_exported"] = True
                save("RUNNING")
                print(
                    f"Agent hybrid: {len(results)}/{len(rows)} rows; batch {elapsed:.0f} ms.",
                    flush=True,
                )
            with telemetry.span(
                "hybrid.run.completed",
                {
                    **common,
                    "hybrid.rows": len(results),
                    "hybrid.batches": len(calls),
                    "hybrid.review_error_count": sum(r["outcome"] != "completed" for r in results),
                },
            ):
                pass
            load_evidence(a.run_dir)
            if hashlib.sha256(report_path.read_bytes()).hexdigest() != report_hash:
                raise RuntimeError("Report changed during hybrid; cannot finalize.")
            if rules_fingerprint(load_rules(a.rules)) != provenance["rules_sha256"]:
                raise RuntimeError("Rules changed during hybrid; cannot finalize.")
            pd.DataFrame(results, columns=OUTPUT_COLUMNS).to_csv(
                out_dir / "triage_results.csv", index=False
            )
            atomic_json(
                out_dir / "triage_manifest.json",
                {
                    **provenance,
                    "agent_version": version,
                    "run_id": run_id,
                    "rows": len(results),
                    "calls": calls,
                    "results_sha256": hashlib.sha256(
                        (out_dir / "triage_results.csv").read_bytes()
                    ).hexdigest(),
                    "action_counts": dict(Counter(r["ai_action"] for r in results)),
                    "outcome_counts": dict(Counter(r["outcome"] for r in results)),
                    "telemetry": "metadata traces exported; ingestion must be verified separately",
                    "latency_semantics": "batch latency repeated per row; amortized throughput uses calls",
                    "writes_to_source_systems": False,
                    "reviewed_truth_accuracy": None,
                },
            )
            save(
                "COMPLETE"
                if all(r["outcome"] == "completed" for r in results)
                else "COMPLETE_WITH_REVIEW_ERRORS"
            )
        except Exception as exc:
            save("FAILED")
            log.error("Agent hybrid stopped (%s); checkpoint retained.", type(exc).__name__)
            raise RuntimeError(
                f"Agent hybrid stopped ({type(exc).__name__}); checkpoint retained. "
                "Inspect authentication/service health and resume with the same tag."
            ) from None
    return out_dir


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--rules", type=Path, default=Path("config/rules.yaml"))
    ap.add_argument("--tag", required=True)
    ap.add_argument("--model")
    ap.add_argument("--agent-name", default="asset-recon-policy-v2")
    ap.add_argument("--agent-version")
    ap.add_argument("--create-agent", action="store_true")
    ap.add_argument("--allow-row-data", action="store_true")
    ap.add_argument("--max-rows", type=int, default=50)
    ap.add_argument("--batch-size", type=int, default=10)
    ap.add_argument("--request-interval", type=float, default=30)
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", a.tag):
        ap.error("--tag must be a simple isolated name.")
    if not 1 <= a.batch_size <= 10 or a.max_rows < 1:
        ap.error("--batch-size must be 1..10 and --max-rows must be positive.")
    if not math.isfinite(a.request_interval) or a.request_interval < 0:
        ap.error("--request-interval must be finite and nonnegative.")
    print(f"Saved {execute(a)}")


if __name__ == "__main__":
    main()
