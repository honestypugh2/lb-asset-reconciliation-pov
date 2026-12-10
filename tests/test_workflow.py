"""Exercise current installed framework human request/resume API with synthetic rows."""

from __future__ import annotations

import asyncio
import csv
from pathlib import Path

import pytest
from workflows.review_workflow import load_rows, parse_answer, run

pytestmark = pytest.mark.unit


def _proposals(path: Path) -> Path:
    (path / "csv").mkdir()
    source = path / "csv" / "4_Proposed_Assignments.csv"
    with source.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["serial_number", "suggested user id", "basis"])
        writer.writeheader()
        writer.writerows(
            {
                "serial_number": f"SYN-{i}",
                "suggested user id": f"synthetic{i}",
                "basis": "Observed synthetic evidence",
            }
            for i in range(3)
        )
    return source


def test_current_workflow_resume_validates_answers_and_separates_hand_off(tmp_path: Path) -> None:
    pytest.importorskip("agent_framework")
    source = _proposals(tmp_path)
    before = source.read_bytes()
    answers = iter(["bad decision", "approve", "reject", "edit:verified"])
    out = asyncio.run(run(tmp_path, 3, answer_provider=lambda _: next(answers)))
    assert out.parent.parent == tmp_path / "review"
    with out.open() as handle:
        decisions = list(csv.DictReader(handle))
    assert [d["decision"] for d in decisions] == ["approve", "reject", "edit"]
    assert [d["approved_user_id"] for d in decisions] == ["synthetic0", "", "verified"]
    with (out.parent / "approved_assignments.csv").open() as handle:
        handoff = list(csv.DictReader(handle))
    assert [d["suggested user id"] for d in handoff] == ["synthetic0", "verified"]
    assert source.read_bytes() == before


@pytest.mark.parametrize(
    "answer", ["", "accept", "edit:", "edit:user name", "edit:a:b", "approve:other"]
)
def test_invalid_decision_is_not_silently_approved(answer: str) -> None:
    with pytest.raises(ValueError):
        parse_answer(answer, "synthetic")


def test_proposal_columns_and_limits_are_not_guessed(tmp_path: Path) -> None:
    _proposals(tmp_path)
    rows = load_rows(tmp_path, 1)
    assert rows[0].suggestion == "synthetic0" and rows[0].reason == "Observed synthetic evidence"
    assert not load_rows(tmp_path, 0)
    with pytest.raises(ValueError, match="nonnegative"):
        load_rows(tmp_path, -1)
    with pytest.raises(ValueError, match="empty"):
        parse_answer("approve", "")
