"""Bounded, specification-checked artifact loading for offline run companions."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import ValidationError

from .models import RunManifest
from .spec import check_reports

REQUIRED = (
    "0_Spec_Check",
    "Summary",
    "1_User_Assignment",
    "2_Status",
    "3_Mismatch",
    "1b_Multi_Device_Users",
    "3b_ALM_only",
    "3c_CMDB_only",
    "4_Proposed_Assignments",
    "DQ_Duplicate_Serials",
    "DQ_Serial_Format",
    "DQ_Leading_S_Matches",
    "DQ_S1_Not_In_ALM",
    "DQ_S1_Blank_Serial",
)


MAX_ARTIFACT_BYTES = 100_000_000


MAX_TOTAL_ROWS = 250_000


class RunArtifactError(ValueError):
    """A run is incomplete, inconsistent or unsafe to use for review."""


def read_json(path: Path) -> Any:
    if not path.is_file():
        raise RunArtifactError(f"Missing expected artifact: {path.name}; regenerate the run.")
    if path.stat().st_size > MAX_ARTIFACT_BYTES:
        raise RunArtifactError(f"Artifact exceeds review size limit: {path.name}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise RunArtifactError(f"Invalid JSON artifact: {path.name}; regenerate the run.") from exc


def load_run(run_dir: Path) -> tuple[RunManifest, dict[str, pd.DataFrame]]:
    raw = read_json(run_dir / "run_manifest.json")
    try:
        manifest = RunManifest.model_validate(raw)
    except ValidationError as exc:
        raise RunArtifactError("Invalid run manifest; regenerate the run.") from exc
    if manifest.spec_check != "PASS" or manifest.options.get("checks_only", False):
        raise RunArtifactError("Review requires a standard run with specification PASS.")
    if not manifest.snapshots:
        raise RunArtifactError("Review requires at least one exported snapshot.")
    missing_counts = set(REQUIRED) - manifest.row_counts.keys()
    if missing_counts:
        raise RunArtifactError(f"Missing manifest row counts: {sorted(missing_counts)}")
    sheets: dict[str, pd.DataFrame] = {}
    hashes = raw.get("report_hashes", {})
    total = 0
    for name, count in manifest.row_counts.items():
        if count < 0 or total + count > MAX_TOTAL_ROWS:
            raise RunArtifactError(
                "Run exceeds bounded review row limit or has invalid row counts."
            )
        if (
            not re.fullmatch(r"[A-Za-z0-9_]+", name)
            or len(name) > 31
            or name
            in {"Read_Me", "Review_Queue", "Latest_ALM_Evidence", "Requirements", "Provenance"}
        ):
            raise RunArtifactError(f"Unsafe report name: {name!r}")
        path = run_dir / "csv" / f"{name}.csv"
        if not path.is_file():
            raise RunArtifactError(f"Missing expected report: csv/{name}.csv; regenerate the run.")
        if path.stat().st_size > MAX_ARTIFACT_BYTES:
            raise RunArtifactError(f"Report exceeds review size limit: {name}")
        expected_hash = hashes.get(name, hashes.get(f"csv/{name}.csv"))
        if expected_hash and hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            raise RunArtifactError(f"Report hash mismatch: {name}")
        try:
            frame = pd.read_csv(
                path,
                dtype=str,
                keep_default_na=False,
                encoding="utf-8-sig",
                nrows=MAX_TOTAL_ROWS + 1,
            )
        except pd.errors.EmptyDataError:
            frame = pd.DataFrame()
        except (UnicodeError, pd.errors.ParserError) as exc:
            raise RunArtifactError(f"Invalid CSV report: {name}; regenerate the run.") from exc
        if name == "1b_Multi_Device_Users":
            for column in frame.columns:
                if column == "max_devices_in_a_snapshot" or re.fullmatch(
                    r"devices \(\d+\)", column
                ):
                    frame[column] = frame[column].str.replace(r"^(\d+)\.0+$", r"\1", regex=True)
        if count < 0 or len(frame) != count:
            raise RunArtifactError(
                f"Row count mismatch: {name}: manifest {count}, CSV {len(frame)}"
            )
        total += count
        if len(frame.columns) > 16384:
            raise RunArtifactError(f"Report exceeds Excel column limit: {name}")
        sheets[name] = frame
    spec = sheets["0_Spec_Check"]
    if spec.empty or "status" not in spec or not spec["status"].eq("PASS").all():
        raise RunArtifactError("0_Spec_Check must contain only PASS checks.")
    checks = check_reports(
        sheets, len(manifest.snapshots), compact=manifest.options.get("compact", False)
    )
    if any(check.status != "PASS" for check in checks):
        raise RunArtifactError("Current CSV reports fail specification checks; regenerate the run.")
    for name in ("1_User_Assignment", "2_Status"):
        frame = sheets[name]
        if "review_flag" not in frame or "reason" not in frame:
            raise RunArtifactError(f"Missing review evidence columns: {name}")
        if len(frame) and (
            frame["review_flag"].str.strip().eq("").any()
            or frame["reason"].str.strip().eq("").any()
        ):
            raise RunArtifactError(f"Blank review flag or reason: {name}")
    if "mismatch_fields" not in sheets["3_Mismatch"]:
        raise RunArtifactError("Report 3 requires exception-only mismatch_fields evidence.")
    if sheets["3_Mismatch"]["mismatch_fields"].str.strip().eq("").any():
        raise RunArtifactError("Report 3 contains a row without mismatch evidence.")
    if not {"status_check", "substatus_check"} <= set(sheets["2_Status"].columns):
        raise RunArtifactError(
            "Report 2 requires independent status_check and substatus_check evidence."
        )
    return manifest, sheets
