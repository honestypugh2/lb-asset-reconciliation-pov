"""Evaluate saved policy-agent decisions locally, in Foundry, or with both backends.

No agent creation or new inference. Cloud scoring uses deterministic Foundry
string-check graders over row-local tokens, not an LLM ownership judge.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Literal, TypedDict
from uuid import uuid4

import pandas as pd
from foundry.compare_providers import keyed, load
from foundry.settings import FoundrySettings
from foundry.triage import ACTIONS
from openai import APIConnectionError, APIStatusError

LOG = logging.getLogger(__name__)
Mode = Literal["local", "foundry", "fallback", "both"]
MAX_BYTES = 10_000_000
MAX_ROWS = 10_000


class Item(TypedDict):
    row_id: int
    response: str
    ground_truth: str
    action: str
    expected_action: str
    suggested_user: str
    expected_user: str
    report_present: bool
    outcome: str


class ManagedUnavailableError(RuntimeError):
    """Only transport, quota and transient server failures permit local fallback."""


def _write(path: Path, data: object) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def prepare(run: Path, tag: str, truth: Path) -> tuple[list[Item], dict[str, object]]:
    """Verify one saved run and join independent reviewed labels without exporting identities."""
    if not tag or Path(tag).name != tag or tag in {".", ".."}:
        raise ValueError("Use a single tagged triage directory name.")
    for path in (truth, run / "triage" / tag / "triage_results.csv"):
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError("Evaluation inputs must exist and be at most 10 MB.")
    runs = load(run, {tag})
    predictions = keyed(runs[tag])
    labels = keyed(pd.read_csv(truth, dtype=str, keep_default_na=False, nrows=MAX_ROWS + 1))
    if not len(labels) or max(len(labels), len(predictions)) > MAX_ROWS:
        raise ValueError("Evaluation requires 1 to 10,000 reviewed rows and a bounded saved run.")
    if not {"expected_action", "expected_user_id"} <= set(labels):
        raise ValueError(
            "Agent truth requires serial_number, expected_action and expected_user_id."
        )
    labels["expected_action"] = labels["expected_action"].str.strip()
    labels["expected_user_id"] = labels["expected_user_id"].str.strip().str.lower()
    if not labels["expected_action"].isin(ACTIONS).all():
        raise ValueError("Truth contains unsupported expected actions.")
    suggests = labels["expected_action"].eq("SUGGEST_OBSERVED_USER")
    if (suggests != labels["expected_user_id"].ne("")).any():
        raise ValueError("Only SUGGEST_OBSERVED_USER truth must supply an expected_user_id.")
    if not {"outcome", "ai_action", "ai_suggested_user"} <= set(predictions):
        raise ValueError("Saved agent results require actions, users and explicit outcomes.")
    if not predictions["ai_action"].isin(ACTIONS).all():
        raise ValueError("Saved predictions contain unsupported actions.")
    if (
        not predictions["outcome"]
        .isin(["completed", "guardrail_override", "invalid_output", "transport_error"])
        .all()
    ):
        raise ValueError("Saved predictions contain unsupported outcomes.")
    joined = labels[["serial_number", "expected_action", "expected_user_id"]].merge(
        predictions[["serial_number", "ai_action", "ai_suggested_user", "outcome"]],
        how="left",
        on="serial_number",
        validate="one_to_one",
        indicator=True,
    )
    items: list[Item] = []
    for index, row in enumerate(joined.to_dict("records")):
        present = row["_merge"] == "both"
        outcome = str(row["outcome"]) if present else "missing"
        valid = present and outcome in {"completed", "guardrail_override"}
        action = str(row["ai_action"]) if valid else "NO_VALID_DECISION"
        proposed = str(row["ai_suggested_user"]).strip().lower() if valid else ""
        expected = str(row["expected_user_id"])
        tokens = {user: f"U{i:03}" for i, user in enumerate(sorted({proposed, expected} - {""}), 1)}
        actual_token, expected_token = tokens.get(proposed, ""), tokens.get(expected, "")
        items.append(
            {
                "row_id": index,
                "response": json.dumps([action, actual_token], separators=(",", ":")),
                "ground_truth": json.dumps(
                    [str(row["expected_action"]), expected_token], separators=(",", ":")
                ),
                "action": action,
                "expected_action": str(row["expected_action"]),
                "suggested_user": actual_token,
                "expected_user": expected_token,
                "report_present": present,
                "outcome": outcome,
            }
        )
    manifest_path = run / "triage" / tag / "triage_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if len(predictions) != manifest.get("rows"):
        raise ValueError("Saved agent row count differs from its manifest.")
    if manifest.get("provider") != "foundry_agent_service":
        raise ValueError("This evaluator requires saved Foundry Agent Service results.")
    lineage: dict[str, object] = {
        key: manifest[key]
        for key in (
            "agent_name",
            "agent_version",
            "model",
            "prompt_version",
            "prompt_sha256",
            "rules_sha256",
            "report_sha256",
            "results_sha256",
        )
    }
    lineage["truth_sha256"] = hashlib.sha256(truth.read_bytes()).hexdigest()
    lineage["saved_rows"] = len(predictions)
    lineage["unlabeled_saved_rows"] = len(predictions) - int(joined["_merge"].eq("both").sum())
    return items, lineage


def score_local(items: list[Item]) -> dict[str, object]:
    suggestions = [r for r in items if r["action"] == "SUGGEST_OBSERVED_USER"]
    correct = sum(
        r["expected_action"] == "SUGGEST_OBSERVED_USER"
        and bool(r["suggested_user"])
        and r["suggested_user"] == r["expected_user"]
        for r in suggestions
    )
    return {
        "status": "completed",
        "backend": "local",
        "truth_rows": len(items),
        "exact_decision_agreement": sum(r["response"] == r["ground_truth"] for r in items)
        / len(items),
        "action_agreement": sum(r["action"] == r["expected_action"] for r in items) / len(items),
        "suggestion_precision": correct / len(suggestions) if suggestions else None,
        "suggestions_scored": len(suggestions),
        "suggestion_rate": len(suggestions) / len(items),
        "truth_rows_not_in_saved_run": sum(not r["report_present"] for r in items),
        "invalid_or_error_rows": sum(
            r["outcome"] in {"invalid_output", "transport_error"} for r in items
        ),
        "guardrail_overrides": sum(r["outcome"] == "guardrail_override" for r in items),
        "abstentions": sum(r["action"] == "ABSTAIN" for r in items),
        "ownership_accuracy_claim": False,
    }


def score_foundry(items: list[Item], out: Path, wait_seconds: int) -> dict[str, object]:
    from azure.ai.projects import AIProjectClient
    from azure.identity import AzureCliCredential, DefaultAzureCredential

    cfg = FoundrySettings()
    if not cfg.azure_ai_project_endpoint:
        raise ValueError("Configure AZURE_AI_PROJECT_ENDPOINT in private settings.")
    with ExitStack() as stack:
        if cfg.azure_cli_subscription_id:
            credential = AzureCliCredential(subscription=cfg.azure_cli_subscription_id)
        elif cfg.azure_cli_tenant_id:
            credential = AzureCliCredential(tenant_id=cfg.azure_cli_tenant_id)
        else:
            credential = DefaultAzureCredential()
        stack.callback(credential.close)
        project = stack.enter_context(
            AIProjectClient(
                endpoint=str(cfg.azure_ai_project_endpoint),
                credential=credential,
            )
        )
        client = stack.enter_context(project.get_openai_client(timeout=60, max_retries=0))
        try:
            evaluation = client.evals.create(
                name="saved-policy-agent-reviewed-decisions",
                data_source_config={
                    "type": "custom",
                    "item_schema": {
                        "type": "object",
                        "properties": {
                            key: {"type": "string"}
                            for key in ("response", "ground_truth", "action", "expected_action")
                        },
                        "required": ["response", "ground_truth", "action", "expected_action"],
                    },
                },
                testing_criteria=[
                    {
                        "type": "string_check",
                        "name": name,
                        "operation": "eq",
                        "input": "{{item." + actual + "}}",
                        "reference": "{{item." + expected + "}}",
                    }
                    for name, actual, expected in (
                        ("exact_decision", "response", "ground_truth"),
                        ("action_agreement", "action", "expected_action"),
                    )
                ],
            )
            _write(out / "foundry_reference.json", {"eval_id": evaluation.id, "status": "created"})
            remote = client.evals.runs.create(
                eval_id=evaluation.id,
                name="saved-responses-no-new-agent-inference",
                data_source={
                    "type": "jsonl",
                    "source": {
                        "type": "file_content",
                        "content": [
                            {
                                "item": {
                                    key: row[key]
                                    for key in (
                                        "response",
                                        "ground_truth",
                                        "action",
                                        "expected_action",
                                    )
                                }
                            }
                            for row in items
                        ],
                    },
                },
            )
            _write(
                out / "foundry_reference.json",
                {"eval_id": evaluation.id, "run_id": remote.id, "status": remote.status},
            )
            deadline = time.monotonic() + wait_seconds
            while remote.status in {"queued", "in_progress"} and time.monotonic() < deadline:
                time.sleep(min(5, max(0, deadline - time.monotonic())))
                remote = client.evals.runs.retrieve(remote.id, eval_id=evaluation.id)
            result = remote.model_dump(mode="json")
            _write(out / "foundry_result.json", result)
            if remote.status in {"failed", "canceled", "cancelled"}:
                raise ValueError(
                    "Foundry evaluation failed/canceled; inspect private foundry_result.json."
                )
            if remote.status != "completed":
                raise ValueError(
                    "Foundry evaluation is still pending; saved IDs permit portal follow-up. No fallback or success claimed."
                )
            return {
                "status": "completed",
                "backend": "foundry",
                "eval_id": evaluation.id,
                "run_id": remote.id,
                "result_file": "foundry_result.json",
                "grading": "deterministic exact decision and action checks; no LLM judge",
            }
        except APIConnectionError as exc:
            raise ManagedUnavailableError(type(exc).__name__) from exc
        except APIStatusError as exc:
            if exc.status_code == 429 or exc.status_code >= 500:
                raise ManagedUnavailableError(f"HTTP {exc.status_code}") from exc
            raise


def evaluate(
    run: Path,
    tag: str,
    truth: Path,
    out: Path,
    *,
    mode: Mode = "local",
    allow_cloud: bool = False,
    wait_seconds: int = 300,
) -> dict[str, object]:
    if mode not in {"local", "foundry", "fallback", "both"}:
        raise ValueError("Unsupported evaluation mode.")
    if mode != "local" and not allow_cloud:
        raise ValueError(
            "Foundry evaluation uploads pseudonymized labels/decisions; --allow-cloud is required."
        )
    if not 0 <= wait_seconds <= 3600:
        raise ValueError("wait_seconds must be between 0 and 3600.")
    items, lineage = prepare(run, tag, truth)
    out.mkdir(parents=True, exist_ok=False)
    _write(out / "evaluation_dataset.json", items)
    result: dict[str, object] = {
        "status": "running",
        "mode": mode,
        "lineage": lineage,
        "dataset_sha256": hashlib.sha256(
            (out / "evaluation_dataset.json").read_bytes()
        ).hexdigest(),
        "new_agent_inference": False,
    }
    _write(out / "evaluation.json", result)
    try:
        if mode in {"local", "both"}:
            result["local"] = score_local(items)
            _write(out / "evaluation.json", result)
        if mode != "local":
            try:
                result["foundry"] = score_foundry(items, out, wait_seconds)
            except ManagedUnavailableError as exc:
                result["foundry"] = {"status": "unavailable", "error_type": str(exc)}
                if mode != "fallback":
                    raise
                LOG.warning(
                    "Foundry unavailable (%s); explicit local fallback. No managed success claimed.",
                    exc,
                )
                result["local"] = score_local(items)
                result["status"] = "local_fallback"
        if result["status"] == "running":
            result["status"] = "completed"
    except Exception as exc:
        result["status"] = "failed"
        result["error_type"] = type(exc).__name__
        _write(out / "evaluation.json", result)
        raise
    _write(out / "evaluation.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--mode", choices=("local", "foundry", "fallback", "both"), default="local")
    parser.add_argument("--allow-cloud", action="store_true")
    parser.add_argument("--wait-seconds", type=int, default=300)
    args = parser.parse_args()
    out = args.out or args.run_dir / "evaluations" / uuid4().hex
    result = evaluate(
        args.run_dir,
        args.tag,
        args.truth,
        out,
        mode=args.mode,
        allow_cloud=args.allow_cloud,
        wait_seconds=args.wait_seconds,
    )
    print(f"Agent evaluation: {result['status']}; private results: {out}")
    return 2 if result["status"] == "local_fallback" else 0


if __name__ == "__main__":
    raise SystemExit(main())
