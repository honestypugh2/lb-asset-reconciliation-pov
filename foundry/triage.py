"""Optional direct-model suggestions for selected Report 1 review findings.

The engine has already assigned flags. This script selects all REVIEW and
DISCREPANCY families by default and asks a chat model for one permitted action
per row. These flags are review questions, not proven assignment errors.
Suggestions are saved separately; engine review_flag values and source systems
are never changed. This is not the versioned Agent Service policy-agent runner.

Select an approved deployed model explicitly. Model-reported confidence is not a calibrated quality
measurement; compare suggestions against reviewed truth before using them to prioritize work.

Privacy controls (on by default):
  * User ids are replaced with tokens (U001, U002 ...) and mapped back locally.
    --no-pseudonymize disables tokenization; device names and serials are omitted either way.
    Rows are referenced by a row number.
  * Row-level data goes to a CLOUD provider only with --allow-row-data (needs customer approval, see docs/patterns.md).
    Local providers (foundry_local, ollama) do not need the flag.

    python -m foundry.triage --run-dir output/<run-id> --max-rows 50 [--provider ollama] [--allow-row-data]

Output: output/<run-id>/triage/<tag>/triage_results.csv (+ triage_manifest.json).
Without --tag, files go directly under triage/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from foundry.llm import get_llm
from openai import APIError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lbrecon.evidence import RecordEvidence, load_evidence

log = logging.getLogger(__name__)

ACTIONS = {
    "SUGGEST_OBSERVED_USER": "The same single interactive user is observed consistently; suggest that user for review.",
    "KEEP_CURRENT_ASSIGNMENT": "Evidence is consistent with the current ServiceNow assignment (e.g. shared or admin logins only).",
    "SEND_TO_REVIEWER": "Evidence conflicts or the device looks shared; a person must decide.",
    "ABSTAIN": "Not enough evidence to say anything useful.",
}
Action = Literal["SUGGEST_OBSERVED_USER", "KEEP_CURRENT_ASSIGNMENT", "SEND_TO_REVIEWER", "ABSTAIN"]


class TriageDecision(BaseModel):
    """The only shape a model answer may take. Anything else is treated as SEND_TO_REVIEWER."""

    model_config = ConfigDict(extra="ignore")

    action: Action
    suggested_user: str | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="", max_length=400)


def parse_decision(raw: str) -> TriageDecision:
    """Validate a model reply; invalid or malformed output falls back to a person deciding."""
    try:
        return TriageDecision.model_validate_json(raw)
    except ValidationError as e:
        return TriageDecision(
            action="SEND_TO_REVIEWER", reason=f"invalid model output ({e.error_count()} errors)"
        )


def guard(decision: TriageDecision, allowed_users: set[str]) -> tuple[TriageDecision, str]:
    """A suggested user must be one of the observed logins in the evidence; otherwise send to a reviewer."""
    if decision.action == "SUGGEST_OBSERVED_USER" and decision.suggested_user not in allowed_users:
        return (
            TriageDecision(
                action="SEND_TO_REVIEWER", confidence=decision.confidence, reason=decision.reason
            ),
            "suggestion not in evidence; overridden",
        )
    return decision, ""


DEFAULT_FLAGS = ["REVIEW - MULTIUSER", "DISCREPANCY", "DISCREPANCY - PARTIAL"]
UID = re.compile(r"\(([^()]+)\)\s*$")

SYSTEM = (
    "You triage hardware asset records for a customer's Asset Management team. Last logged-in user is evidence of use, "
    "not proof of ownership. Shared, generic, admin and numeric badge logins are not people. Choose exactly ONE action "
    "from the allowed list. If you suggest a user, it MUST be one of the observed login tokens in the record; never "
    "invent one. Prefer SEND_TO_REVIEWER or ABSTAIN when evidence conflicts. Reply as JSON: "
    '{"action": str, "suggested_user": str|null, "confidence": number 0-1, "reason": str (max 25 words)}.'
)


def uid(v: str) -> str:
    m = UID.search(v or "")
    return (m.group(1) if m else (v or "")).strip().lower()


class Tokenizer:
    def __init__(self) -> None:
        self.fwd: dict[str, str] = {}
        self.back: dict[str, str] = {}

    def __call__(self, v: str) -> str:
        if not v:
            return ""
        if v not in self.fwd:
            t = f"U{len(self.fwd) + 1:03d}"
            self.fwd[v], self.back[t] = t, v
        return self.fwd[v]


def evidence(row: pd.Series, n: int, tok: Callable[[str], str]) -> dict[str, object]:
    snaps = []
    for i in range(1, n + 1):
        snaps.append(
            {
                "snapshot": i,
                "assigned_user": tok(uid(row.get(f"assigned_to ({i})", ""))) or None,
                "observed_login": tok(
                    (row.get(f"Last Logged in User ({i})", "") or "").strip().lower()
                )
                or None,
            }
        )
    return {
        "snapshots": snaps,
        "cmdb_assigned_user": tok(uid(row.get("assigned_to (cmdb, latest)", ""))) or None,
        "engine_flag": row.get("review_flag", ""),
        "lifecycle": row.get("lifecycle", ""),
        "model_family": (row.get("model", "") or "").split(" ")[0],
        "observed_user_uses_multiple_devices": bool(row.get("multi_device_user", "")),
    }


def structured_evidence(
    row: pd.Series, record: RecordEvidence, tok: Callable[[str], str]
) -> dict[str, object]:
    result = evidence(row, 0, tok)
    result["snapshots"] = [
        {
            "snapshot": snapshot.snapshot,
            "assigned_user": tok(uid(snapshot.assigned_to)) or None,
            "observed_login": tok(snapshot.observed_login.strip().lower()) or None,
        }
        for snapshot in record.snapshots
    ]
    return result


OUTPUT_COLUMNS = [
    "serial_number",
    "engine_flag",
    "ai_action",
    "ai_suggested_user",
    "ai_confidence",
    "ai_reason",
    "guardrail",
    "outcome",
    "error_type",
    "latency_ms",
    "Asset Management decision",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--provider")
    ap.add_argument(
        "--model",
        help="Deployment / model name override (e.g. your Microsoft-Decision-1.1 deployment)",
    )
    ap.add_argument(
        "--flags",
        nargs="*",
        default=None,
        help="exact flags; default includes all REVIEW/DISCREPANCY families",
    )
    ap.add_argument("--max-rows", type=int, default=50)
    ap.add_argument(
        "--request-interval",
        type=float,
        default=0,
        help="Minimum seconds between row request starts; use the approved deployment's rate limit",
    )
    ap.add_argument("--resume", action="store_true", help="Resume a matching saved checkpoint")
    ap.add_argument(
        "--allow-row-data",
        action="store_true",
        help="Required to send row evidence to a cloud model",
    )
    ap.add_argument("--no-pseudonymize", action="store_true")
    ap.add_argument("--tag", default="", help="isolated provider/model run name")
    a = ap.parse_args()
    if a.max_rows < 0:
        ap.error("--max-rows must be nonnegative")
    if not math.isfinite(a.request_interval) or a.request_interval < 0:
        ap.error("--request-interval must be finite and nonnegative")
    if a.tag and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", a.tag):
        ap.error("--tag must be a simple name, not a path")
    report_path = a.run_dir / "csv" / "1_User_Assignment.csv"
    r1 = pd.read_csv(report_path, dtype=str, keep_default_na=False)
    n = len([c for c in r1.columns if re.fullmatch(r"Last Logged in User \(\d+\)", c)])
    selected = (
        r1["review_flag"].isin(a.flags)
        if a.flags is not None
        else r1["review_flag"].str.startswith(("REVIEW", "DISCREPANCY"))
    )
    todo = r1[selected].head(a.max_rows)
    records = {}
    if (a.run_dir / "report_evidence.json").is_file():
        records = {record.serial_number: record for record in load_evidence(a.run_dir).records}
        if any(serial not in records for serial in todo["serial_number"]):
            raise SystemExit("Selected rows have no structured evidence; regenerate the run.")
    elif n == 0 and not todo.empty:
        raise SystemExit(
            "Compact report has no structured evidence; regenerate the run with the current engine."
        )
    llm = get_llm(a.provider, a.model) if not todo.empty else None
    if llm is not None and not llm.is_local and not a.allow_row_data:
        raise SystemExit("Cloud row evidence requires customer approval and --allow-row-data.")
    tokenizer = Tokenizer()
    tok: Callable[[str], str] = (lambda v: v) if a.no_pseudonymize else tokenizer

    od = a.run_dir / "triage" / a.tag if a.tag else a.run_dir / "triage"
    checkpoint = od / "triage_progress.json"
    if not a.resume and any(
        (od / name).exists()
        for name in ("triage_progress.json", "triage_results.csv", "triage_manifest.json")
    ):
        raise SystemExit("Triage output already exists; use --resume or a new tag.")
    evidence_payloads = []
    for _, row in todo.iterrows():
        ev = (
            structured_evidence(row, records[row["serial_number"]], tok)
            if records
            else evidence(row, n, tok)
        )
        evidence_payloads.append(ev)
    provenance = {
        "provider": llm.provider if llm else a.provider,
        "model": llm.model if llm else a.model,
        "tag": a.tag,
        "flags": a.flags,
        "pseudonymized": not a.no_pseudonymize,
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "sample_sha256": hashlib.sha256(
            json.dumps(todo["serial_number"].tolist()).encode()
        ).hexdigest(),
        "evidence_sha256": hashlib.sha256(
            json.dumps(evidence_payloads, sort_keys=True).encode()
        ).hexdigest(),
        "prompt_sha256": hashlib.sha256(SYSTEM.encode()).hexdigest(),
    }
    out = []
    if a.resume:
        if not checkpoint.is_file():
            raise SystemExit("No checkpoint to resume; use a new tag without --resume.")
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        if saved["provenance"] != provenance:
            raise SystemExit("Checkpoint provenance differs; use the original run or a new tag.")
        out = saved["results"]
        if (
            saved["results_sha256"]
            != hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()
        ):
            raise SystemExit("Checkpoint results hash mismatch; no calls made.")
        if len(out) > len(todo) or any(
            set(result) != set(OUTPUT_COLUMNS)
            or result["serial_number"] != row["serial_number"]
            or result["engine_flag"] != row["review_flag"]
            for result, (_, row) in zip(out, todo.iterrows(), strict=False)
        ):
            raise SystemExit("Checkpoint rows do not match the selected report.")
    od.mkdir(parents=True, exist_ok=True)

    def save_progress(status: str) -> None:
        temporary = checkpoint.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "status": status,
                    "updated_utc": datetime.now(UTC).isoformat(),
                    "expected_rows": len(todo),
                    "completed_rows": len(out),
                    "provenance": provenance,
                    "results": out,
                    "results_sha256": hashlib.sha256(
                        json.dumps(out, sort_keys=True).encode()
                    ).hexdigest(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        temporary.replace(checkpoint)

    save_progress("RUNNING")
    next_request = time.monotonic()
    remaining = todo.iloc[len(out) :]
    for (_, row), ev in zip(remaining.iterrows(), evidence_payloads[len(out) :], strict=True):
        snaps = ev["snapshots"]
        assert isinstance(snaps, list)
        allowed_users = {str(x["observed_login"]) for x in snaps if x["observed_login"]}
        msg = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps({"allowed_actions": ACTIONS, "record": ev})},
        ]
        outcome, error_type, guard_note = "completed", "", ""
        delay = next_request - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        next_request = time.monotonic() + a.request_interval
        started = time.perf_counter()
        assert llm is not None
        try:
            decision = parse_decision(llm.chat(msg, json_mode=True))
            if decision.reason.startswith("invalid model output"):
                outcome, guard_note = "invalid_output", "invalid model output; overridden"
        except (APIError, OSError, RuntimeError) as e:
            log.error(
                "Model transport failed (%s); row remains for human review.", type(e).__name__
            )
            outcome, error_type = "transport_error", type(e).__name__
            decision = TriageDecision(
                action="SEND_TO_REVIEWER", reason=f"model error: {type(e).__name__}"
            )
        decision, user_guard = guard(decision, allowed_users)
        if user_guard:
            outcome, guard_note = "guardrail_override", user_guard
        sugg = decision.suggested_user if decision.action == "SUGGEST_OBSERVED_USER" else None
        if not a.no_pseudonymize and sugg:
            sugg = tokenizer.back.get(sugg, sugg)
        out.append(
            {
                "serial_number": row["serial_number"],
                "engine_flag": row["review_flag"],
                "ai_action": decision.action,
                "ai_suggested_user": sugg or "",
                "ai_confidence": decision.confidence,
                "ai_reason": decision.reason,
                "guardrail": guard_note,
                "outcome": outcome,
                "error_type": error_type,
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                "Asset Management decision": "",
            }
        )
        save_progress("RUNNING")
        print(f"Triage progress: {len(out)}/{len(todo)} rows recorded.", flush=True)

    if hashlib.sha256(report_path.read_bytes()).hexdigest() != provenance["report_sha256"]:
        raise RuntimeError("Report changed during triage; results cannot be finalized.")
    output = pd.DataFrame(out, columns=OUTPUT_COLUMNS)
    output.to_csv(od / "triage_results.csv", index=False)
    (od / "triage_manifest.json").write_text(
        json.dumps(
            {
                "created_utc": datetime.now(UTC).isoformat(),
                **provenance,
                "rows": len(out),
                "results_sha256": hashlib.sha256(
                    (od / "triage_results.csv").read_bytes()
                ).hexdigest(),
                "request_interval_seconds": a.request_interval,
                "writes_to_source_systems": False,
                "note": "AI triage is advisory. review_flag values from the deterministic engine are unchanged.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    save_progress(
        "COMPLETE"
        if all(result["outcome"] == "completed" for result in out)
        else "COMPLETE_WITH_REVIEW_ERRORS"
    )
    print(output["ai_action"].value_counts().to_string())
    print(f"Saved {od / 'triage_results.csv'}")


if __name__ == "__main__":
    main()
