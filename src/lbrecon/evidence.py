"""Private structured snapshot evidence, independent of report presentation."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .io import sha256
from .reports import Prepared


class SnapshotEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot: str
    has_alm: bool
    assigned_to: str
    observed_login: str
    install_status: str
    substatus: str
    discovered: bool
    last_active: str


class RecordEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    serial_number: str
    serial_key: str
    snapshots: list[SnapshotEvidence]


class ReportEvidence(BaseModel):
    schema_version: int = 1
    run_id: str
    report_sha256: str
    report_hashes: dict[str, str] = Field(default_factory=dict)
    records: list[RecordEvidence]


def build_records(prepared: Prepared) -> list[RecordEvidence]:
    records = []
    keys = sorted(set().union(*(set(frame.index) for frame in prepared.alm)))
    for key in keys:
        snapshots = []
        serial = ""
        for label, alm, discovery in zip(prepared.labels, prepared.alm, prepared.s1, strict=True):
            has_alm = key in alm.index
            seen = key in discovery.index
            if has_alm and not serial:
                serial = str(alm.loc[key, "serial_number"]).strip()
            snapshots.append(
                SnapshotEvidence(
                    snapshot=label,
                    has_alm=has_alm,
                    assigned_to=str(alm.loc[key, "assigned_to"]) if has_alm else "",
                    observed_login=str(discovery.loc[key, "Last Logged in User"]) if seen else "",
                    install_status=str(alm.loc[key, "install_status"]) if has_alm else "",
                    substatus=str(alm.loc[key, "substatus"]) if has_alm else "",
                    discovered=seen,
                    last_active=str(discovery.loc[key, "Last Active"]) if seen else "",
                )
            )
        records.append(
            RecordEvidence(serial_number=serial, serial_key=str(key), snapshots=snapshots)
        )
    return records


def write_evidence(run_dir: Path, run_id: str, records: list[RecordEvidence]) -> None:
    document = ReportEvidence(
        run_id=run_id,
        report_sha256=sha256(run_dir / "csv" / "1_User_Assignment.csv"),
        report_hashes={
            name: sha256(run_dir / "csv" / f"{name}.csv")
            for name in ("1_User_Assignment", "2_Status", "3_Mismatch")
            if (run_dir / "csv" / f"{name}.csv").is_file()
        },
        records=records,
    )
    (run_dir / "report_evidence.json").write_text(
        document.model_dump_json(indent=2), encoding="utf-8"
    )


def load_evidence(run_dir: Path) -> ReportEvidence:
    document = ReportEvidence.model_validate(
        json.loads((run_dir / "report_evidence.json").read_text(encoding="utf-8"))
    )
    if document.schema_version != 1:
        raise ValueError("Unsupported report evidence schema; regenerate the run.")
    if document.report_sha256 != sha256(run_dir / "csv" / "1_User_Assignment.csv"):
        raise ValueError("Report evidence does not match Report 1; regenerate the run.")
    for name, fingerprint in document.report_hashes.items():
        if name not in {"1_User_Assignment", "2_Status", "3_Mismatch"}:
            raise ValueError("Unexpected report evidence hash key.")
        if fingerprint != sha256(run_dir / "csv" / f"{name}.csv"):
            raise ValueError(
                "Report evidence does not match the standard reports; regenerate the run."
            )
    return document
