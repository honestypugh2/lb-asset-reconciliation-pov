"""Local console workflow for reviewing saved assignment suggestions.

Reads Report 4 proposals or hash-validated tagged AI results; it does not call
a model. Agent Framework pauses for a human approve/reject/edit answer, then
resumes to save decisions and approved/edited rows in separate CSV hand-offs.
It never changes source systems or the engine's reports. This is not the future
Foundry-hosted orchestration service.

Uses the installed Agent Framework 1.26.0 run/events/response API, tested with synthetic inputs only.

    uv sync --frozen --all-extras --group dev
    python -m workflows.review_workflow --run-dir output/<run-id> --max-rows 5
"""

import argparse
import asyncio
import csv
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


@dataclass
class ReviewRequest:
    serial_number: str
    engine_flag: str
    reason: str
    suggestion: str
    ai_action: str = ""


def load_rows(run_dir: Path, n: int, triage_tag: str | None = None) -> list[ReviewRequest]:
    if n < 0:
        raise ValueError("max-rows must be nonnegative.")
    if triage_tag is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", triage_tag):
            raise ValueError("triage-tag must be a simple name, not a path.")
        from foundry.compare_providers import keyed, load
        from foundry.triage import uid

        from lbrecon.evidence import load_evidence

        frame = load(run_dir, {triage_tag})[triage_tag]
        required = {"serial_number", "engine_flag", "ai_action", "ai_suggested_user", "ai_reason"}
        if not required <= set(frame.columns):
            raise ValueError("Tagged triage output is missing required review columns.")
        keyed(frame)
        current = {}
        if (run_dir / "report_evidence.json").is_file():
            for record in load_evidence(run_dir).records:
                alm = [s for s in record.snapshots if s.has_alm]
                current[record.serial_number] = uid(alm[-1].assigned_to) if alm else ""
        requests: list[ReviewRequest] = []
        columns = ["serial_number", "engine_flag", "ai_action", "ai_suggested_user", "ai_reason"]
        for row in frame[columns].head(n).itertuples(index=False, name=None):
            serial, flag, action, suggested, reason = map(str, row)
            suggestion = (
                suggested
                if action == "SUGGEST_OBSERVED_USER"
                else (current.get(serial, "") if action == "KEEP_CURRENT_ASSIGNMENT" else "")
            )
            requests.append(ReviewRequest(serial, flag, reason, suggestion, action))
        return requests
    p = run_dir / "csv" / "4_Proposed_Assignments.csv"
    with p.open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"serial_number", "basis", "suggested user id"}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError(
                "Proposed assignments must contain serial_number, basis, suggested user id."
            )
        from itertools import islice

        rows = list(islice(reader, n))
    return [
        ReviewRequest(
            r["serial_number"], r.get("review_flag", ""), r["basis"], r["suggested user id"]
        )
        for r in rows
    ]


def parse_answer(answer: str, suggestion: str) -> tuple[str, str]:
    answer = answer.strip()
    if answer == "approve":
        if not suggestion.strip():
            raise ValueError("An empty suggestion cannot be approved.")
        return "approve", suggestion
    if answer == "reject":
        return "reject", ""
    if answer.startswith("edit:"):
        user_id = answer[5:].strip()
        if (
            user_id
            and not any(c.isspace() or c in ":,\r\n" for c in user_id)
            and len(user_id) <= 128
        ):
            return "edit", user_id
    raise ValueError("Answer must be approve, reject, or edit:<nonblank-user-id>.")


async def run(
    run_dir: Path,
    n: int,
    *,
    answer_provider: Callable[[str], str] = input,
    triage_tag: str | None = None,
) -> Path:
    from agent_framework import (
        Executor,
        WorkflowBuilder,
        WorkflowContext,
        handler,
        response_handler,
    )

    decisions: list[dict] = []

    class Reviewer(Executor):
        def __init__(self, queue: list[ReviewRequest]):
            super().__init__(id="reviewer")
            self.queue = queue

        @handler
        async def start(self, _: str, ctx: WorkflowContext[str, str]) -> None:
            await self._next(ctx)

        async def _next(self, ctx) -> None:
            if not self.queue:
                await ctx.yield_output(f"{len(decisions)} decisions recorded")
                return
            await ctx.request_info(request_data=self.queue[0], response_type=str)

        @response_handler
        async def on_decision(
            self, original: ReviewRequest, answer: str, ctx: WorkflowContext[str, str]
        ) -> None:
            action, approved_user = parse_answer(answer, original.suggestion)
            decisions.append(
                {
                    "serial_number": original.serial_number,
                    "suggestion": original.suggestion,
                    "decision": action,
                    "approved_user_id": approved_user,
                    "basis": original.reason,
                    "ai_action": original.ai_action,
                }
            )
            self.queue.pop(0)
            await self._next(ctx)

    wf = WorkflowBuilder(start_executor=Reviewer(load_rows(run_dir, n, triage_tag))).build()
    # Console stand-in for the reviewer UI (Teams / Copilot Studio / Power Apps in a real deployment).
    pending = None
    async for ev in wf.run("start", stream=True):
        if ev.type in {"failed", "error", "executor_failed"}:
            raise RuntimeError("Review workflow failed; no hand-off produced.")
        if ev.type == "request_info":
            pending = ev
    while pending is not None:
        req = pending.data
        while True:
            ans = answer_provider(
                f"{req.serial_number} | {req.engine_flag} | {req.ai_action} | suggest {req.suggestion!r} -> approve/reject/edit:<id> ? "
            )
            try:
                parse_answer(ans, req.suggestion)
            except ValueError as exc:
                print(exc)
                continue
            break
        nxt = None
        async for ev in wf.run(responses={pending.request_id: ans}, stream=True):
            if ev.type in {"failed", "error", "executor_failed"}:
                raise RuntimeError("Review workflow failed; no hand-off produced.")
            if ev.type == "request_info":
                nxt = ev
        pending = nxt
    out_dir = run_dir / "review" / uuid4().hex
    out_dir.mkdir(parents=True, exist_ok=False)
    out = out_dir / "review_decisions.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "serial_number",
                "suggestion",
                "decision",
                "approved_user_id",
                "basis",
                "ai_action",
            ],
        )
        w.writeheader()
        w.writerows(decisions)
    with (out_dir / "approved_assignments.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["serial_number", "suggested user id", "basis"])
        writer.writeheader()
        writer.writerows(
            {
                "serial_number": d["serial_number"],
                "suggested user id": d["approved_user_id"],
                "basis": d["basis"],
            }
            for d in decisions
            if d["decision"] in {"approve", "edit"}
        )
    print(f"Saved {out}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--max-rows", type=int, default=5)
    ap.add_argument("--triage-tag", help="review an isolated AI triage run instead of Report 4")
    a = ap.parse_args()
    asyncio.run(run(a.run_dir, a.max_rows, triage_tag=a.triage_tag))
