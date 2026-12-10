"""Score the reconciliation against a known-answer sample locally without any model.

Ground truth options (any CSV with serial_number + expected values):
  * Asset Management review decisions on a sample of report rows (recommended), or
  * an approved reference list (serial_number, verified user id).

    pip install -r requirements-foundry.txt
    python -m foundry.evaluate --run-dir output/<run-id> --truth data/truth/known_answers.csv

Truth CSV columns: serial_number, expected_user_id (optional), expected_flag (optional)
Only serials, flags and match booleans are evaluated. Nothing is sent to a model.
The unsupported legacy --log-to-foundry option fails before any input is read or uploaded.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from lbrecon.normalize import serial_key


class SuggestionCorrect:
    """Custom evaluator: does the engine's suggested user id equal the reviewer's answer?"""

    def __call__(
        self, *, suggested_user_id: str, expected_user_id: str, **_: object
    ) -> dict[str, float | None]:
        if not expected_user_id.strip() or not suggested_user_id.strip():
            return {"suggestion_correct": None}
        return {
            "suggestion_correct": float(
                suggested_user_id.strip().lower() == expected_user_id.strip().lower()
            )
        }


class FlagAgreement:
    """Custom evaluator: does the engine's review flag family agree with the reviewer?"""

    def __call__(self, *, review_flag: str, expected_flag: str, **_):
        if not expected_flag.strip():
            return {"flag_agreement": None}
        fam = lambda f: (f or "").split(" - ")[0].strip().upper()  # noqa: E731
        return {"flag_agreement": float(fam(review_flag) == fam(expected_flag))}


def build_rows(run_dir: Path, truth: Path) -> pd.DataFrame:
    r1 = pd.read_csv(run_dir / "csv" / "1_User_Assignment.csv", dtype=str, keep_default_na=False)
    t = pd.read_csv(truth, dtype=str, keep_default_na=False)
    for label, frame in (("truth", t), ("report", r1)):
        if "serial_number" not in frame:
            raise ValueError(f"{label} requires serial_number.")
        frame["serial_number"] = serial_key(frame["serial_number"])
        if frame["serial_number"].eq("").any() or frame["serial_number"].duplicated().any():
            raise ValueError(f"{label} requires unique, nonblank normalized serial numbers.")
    if not {"expected_user_id", "expected_flag"} & set(t):
        raise ValueError("Truth requires expected_user_id or expected_flag.")
    j = t.merge(
        r1[["serial_number", "review_flag", "suggested_assignee"]],
        on="serial_number",
        how="left",
        validate="one_to_one",
        indicator=True,
    ).fillna("")
    return pd.DataFrame(
        {
            "serial_number": j["serial_number"],
            "review_flag": j["review_flag"],
            "suggested_user_id": j["suggested_assignee"],
            "expected_user_id": j.get("expected_user_id", ""),
            "expected_flag": j.get("expected_flag", ""),
            "report_present": j["_merge"].eq("both"),
        }
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--truth", required=True, type=Path)
    ap.add_argument("--log-to-foundry", action="store_true")
    a = ap.parse_args()
    if a.log_to_foundry:
        ap.error(
            "--log-to-foundry is unsupported by this local deterministic evaluator. "
            "No evaluation rows were uploaded. Use a separately approved current Foundry evaluation workflow."
        )
    try:
        rows = build_rows(a.run_dir, a.truth)
    except ValueError as exc:
        ap.error(str(exc))
    data = a.run_dir / "eval_input.jsonl"
    rows.to_json(data, orient="records", lines=True)

    records = rows.to_dict("records")
    s = [
        SuggestionCorrect()(
            suggested_user_id=str(r["suggested_user_id"]),
            expected_user_id=str(r["expected_user_id"]),
        )
        for r in records
        if r["report_present"]
    ]
    f = [
        FlagAgreement()(review_flag=str(r["review_flag"]), expected_flag=str(r["expected_flag"]))
        for r in records
        if r["report_present"]
    ]
    sv = [x["suggestion_correct"] for x in s if x["suggestion_correct"] is not None]
    fv = [x["flag_agreement"] for x in f if x["flag_agreement"] is not None]
    labeled_users = rows["expected_user_id"].str.strip().ne("")
    has_suggestion = rows["suggested_user_id"].str.strip().ne("")
    present = rows["report_present"]
    metrics = {
        "suggestion_precision": sum(sv) / len(sv) if sv else None,
        "suggestions_scored": len(sv),
        "suggestion_coverage": len(sv) / int(labeled_users.sum()) if labeled_users.any() else None,
        "user_labeled_truth_rows": int(labeled_users.sum()),
        "no_suggestion_rows": int((present & labeled_users & ~has_suggestion).sum()),
        "unlabeled_suggestions": int((present & ~labeled_users & has_suggestion).sum()),
        "flag_agreement": sum(fv) / len(fv) if fv else None,
        "flags_scored": len(fv),
        "truth_rows": len(rows),
        "report_coverage": float(present.mean()) if len(rows) else None,
        "truth_rows_not_in_report": int((~present).sum()),
    }
    (a.run_dir / "evaluation.json").write_text(json.dumps(metrics, indent=2, default=str))
    print(json.dumps(metrics, indent=2, default=str))


if __name__ == "__main__":
    main()
