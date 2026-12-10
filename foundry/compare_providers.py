"""Compare isolated advisory model runs; agreement is not accuracy."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from pathlib import Path

import pandas as pd

PROVENANCE = ("report_sha256", "sample_sha256", "evidence_sha256", "prompt_sha256", "pseudonymized")


def keyed(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["serial_number"] = (
        out["serial_number"].str.strip().str.upper().str.replace(r"[\s-]", "", regex=True)
    )
    if (out["serial_number"] == "").any() or out["serial_number"].duplicated().any():
        raise ValueError("Blank or duplicate normalized serial keys cannot be compared.")
    return out


def load(run_dir: Path, tags: set[str] | None = None) -> dict[str, pd.DataFrame]:
    runs = {}
    reference = None
    report_hash = hashlib.sha256(
        (run_dir / "csv" / "1_User_Assignment.csv").read_bytes()
    ).hexdigest()
    for path in sorted((run_dir / "triage").glob("*/triage_results.csv")):
        if path.parent.name == "comparison":
            continue
        if tags is not None and path.parent.name not in tags:
            continue
        manifest = json.loads((path.parent / "triage_manifest.json").read_text(encoding="utf-8"))
        values = tuple(manifest[key] for key in PROVENANCE)
        if reference is not None and values != reference:
            raise ValueError(
                "Provider runs must use identical reports, samples, evidence, prompts and privacy settings."
            )
        reference = values
        if manifest["report_sha256"] != report_hash:
            raise ValueError("Provider runs do not match the current report.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["results_sha256"]:
            raise ValueError("Provider results do not match their manifest.")
        runs[path.parent.name] = pd.read_csv(path, dtype=str, keep_default_na=False)
    if tags is not None and runs.keys() != tags:
        raise ValueError("Requested tagged triage output is missing.")
    return runs


def summarize(
    runs: dict[str, pd.DataFrame], truth: pd.DataFrame | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    normalized = {tag: keyed(frame) for tag, frame in runs.items()}
    serials = sorted(set().union(*(set(frame["serial_number"]) for frame in normalized.values())))
    side = pd.DataFrame({"serial_number": pd.Series(serials, dtype=str)})
    if truth is not None:
        if "expected_user_id" not in truth.columns:
            raise ValueError("Truth must contain expected_user_id.")
        truth = keyed(truth)
        truth = truth[truth["expected_user_id"].str.strip() != ""]
    rows = []
    valid = {}
    for tag, frame in normalized.items():
        outcome = frame.get("outcome", pd.Series("completed", index=frame.index))
        completed = frame[~outcome.isin(["transport_error", "invalid_output"])]
        valid[tag] = completed
        side = side.merge(
            frame[["serial_number", "ai_action", "ai_suggested_user"]].rename(
                columns={"ai_action": f"{tag} action", "ai_suggested_user": f"{tag} user"}
            ),
            on="serial_number",
            how="left",
            validate="one_to_one",
        )
        latency = pd.to_numeric(frame.get("latency_ms", pd.Series(dtype=float)), errors="raise")
        row = {
            "provider": tag,
            "rows": len(frame),
            "comparison_population": len(serials),
            "missing_rows": len(serials) - len(frame),
            "completed_rows": len(completed),
            "transport_errors": int((outcome == "transport_error").sum()),
            "invalid_outputs": int((outcome == "invalid_output").sum()),
            "guardrail_interventions": int((frame["guardrail"] != "").sum())
            if "guardrail" in frame
            else None,
            "median_latency_ms": float(latency.median()) if latency.notna().any() else None,
            "p95_latency_ms": float(latency.quantile(0.95)) if latency.notna().any() else None,
            "suggestions_scored": None,
            "suggestion_precision": None,
        }
        row.update(
            {
                str(action): int(count)
                for action, count in completed["ai_action"].value_counts().items()
            }
        )
        if truth is not None:
            scored = completed.merge(
                truth[["serial_number", "expected_user_id"]],
                on="serial_number",
                validate="one_to_one",
            )
            suggestions = scored[scored["ai_action"] == "SUGGEST_OBSERVED_USER"]
            row["suggestions_scored"] = len(suggestions)
            row["suggestion_precision"] = (
                float(
                    (
                        suggestions["ai_suggested_user"].str.strip().str.lower()
                        == suggestions["expected_user_id"].str.strip().str.lower()
                    ).mean()
                )
                if len(suggestions)
                else None
            )
        rows.append(row)
    pairs = []
    for left, right in itertools.combinations(normalized, 2):
        joined = valid[left].merge(
            valid[right], on="serial_number", suffixes=("_a", "_b"), validate="one_to_one"
        )
        same = joined["ai_action_a"] == joined["ai_action_b"]
        suggestions = joined[same & (joined["ai_action_a"] == "SUGGEST_OBSERVED_USER")]
        pairs.append(
            {
                "pair": f"{left} vs {right}",
                "rows": len(joined),
                "same_action": float(same.mean()) if len(joined) else None,
                "same_user_when_both_suggest": float(
                    (
                        suggestions["ai_suggested_user_a"].str.strip().str.lower()
                        == suggestions["ai_suggested_user_b"].str.strip().str.lower()
                    ).mean()
                )
                if len(suggestions)
                else None,
            }
        )
    return pd.DataFrame(rows), pd.DataFrame(pairs), side


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--truth", type=Path)
    args = parser.parse_args(argv)
    runs = load(args.run_dir)
    if len(runs) < 2:
        parser.error("At least two tagged triage runs are required.")
    truth = (
        pd.read_csv(args.truth, dtype=str, keep_default_na=False)
        if args.truth is not None
        else None
    )
    summary, pairwise, side = summarize(runs, truth)
    output = args.run_dir / "triage" / "comparison"
    output.mkdir(parents=True, exist_ok=True)
    for name, frame in (("summary", summary), ("pairwise", pairwise), ("side_by_side", side)):
        frame.to_csv(output / f"{name}.csv", index=False)
    print(summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
