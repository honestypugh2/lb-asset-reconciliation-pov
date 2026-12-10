"""Fixed report columns and checks for report structure and consistency.

``check_reports`` checks the required leading columns, mismatch-only Report 3,
Report 1 serial uniqueness, and flag/reason presence. Results appear in
``0_Spec_Check``. PASS means these constraints passed, not that assignments or
ownership have been verified.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict


class ReportSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    sheet: str
    title: str
    purpose: str
    match_rule: str
    columns: tuple[str, ...]


def _per_snapshot(field: str, n: int) -> list[str]:
    return [f"{field} ({i})" for i in range(1, n + 1)]


def report_specs(n_snapshots: int) -> dict[str, ReportSpec]:
    """Return the three standard report definitions for the given snapshot count."""
    n = n_snapshots
    return {
        "r1": ReportSpec(
            sheet="1_User_Assignment",
            title="User Assignment Report",
            purpose="Primary user of each device; validated when assigned_to and Last Logged in User match "
            "consistently; One Device Policy exceptions highlighted.",
            match_rule="serial number in asset AND discovery exports",
            columns=(
                "serial_number",
                "Name",
                *_per_snapshot("assigned_to", n),
                *_per_snapshot("Last Logged in User", n),
                *_per_snapshot("Last Active", n),
                "received_date",
            ),
        ),
        "r2": ReportSpec(
            sheet="2_Status",
            title="Status Report",
            purpose="Validate Status and Substatus independently. Discovered devices should be In use / "
            "Deployed; Deployed devices not discovered are flagged for manual verification.",
            match_rule="every asset export record; discovery fields blank when not discovered",
            columns=(
                "serial_number",
                "Name",
                *_per_snapshot("install_status", n),
                *_per_snapshot("substatus", n),
                *_per_snapshot("Discovered Y/N", n),
                *_per_snapshot("Last Active", n),
                "received_date",
            ),
        ),
        "r3": ReportSpec(
            sheet="3_Mismatch",
            title="Mismatch Report",
            purpose="Broken or inconsistent asset / configuration-item relationships. Only records with at least one "
            "mismatch are included.",
            match_rule="serial number in asset AND configuration-item exports; compare CI name, assigned_to, "
            "install_status, substatus",
            columns=(
                "serial_number (alm)",
                "serial_number (cmdb)",
                "ci.name (alm)",
                "name (cmdb)",
                "assigned_to (alm)",
                "assigned_to (cmdb)",
                "install_status (alm)",
                "install_status (cmdb)",
                "substatus (alm)",
                "asset.substatus (cmdb)",
                "received_date",
            ),
        ),
    }


Status = Literal["PASS", "FAIL"]


class SpecCheck(BaseModel):
    report: str
    check: str
    status: Status
    detail: str


def check_reports(
    reports: Mapping[str, pd.DataFrame], n_snapshots: int, *, compact: bool = False
) -> list[SpecCheck]:
    """Verify the report frames against the specification. ``reports`` is keyed by sheet name."""
    out: list[SpecCheck] = []
    for spec in report_specs(n_snapshots).values():
        df = reports.get(spec.sheet)
        if df is None:
            out.append(
                SpecCheck(report=spec.title, check="present", status="FAIL", detail="sheet missing")
            )
            continue
        expected = list(spec.columns)
        if compact and spec.sheet != "3_Mismatch":
            # The compact view merges "field (1..n)" into one change-history column.
            # the 12-week run; verify the merged names instead.
            expected = list(
                dict.fromkeys(c.rsplit(" (", 1)[0] if c.endswith(")") else c for c in expected)
            )
        head = list(df.columns[: len(expected)])
        ok = head == expected
        out.append(
            SpecCheck(
                report=spec.title,
                check="required columns, in order",
                status="PASS" if ok else "FAIL",
                detail=f"{len(expected)} columns match the specification"
                if ok
                else f"expected {expected}, got {head}",
            )
        )
    r3 = reports.get("3_Mismatch")
    if r3 is not None and "mismatch_fields" in r3.columns:
        blanks = int((r3["mismatch_fields"].fillna("") == "").sum())
        out.append(
            SpecCheck(
                report="Mismatch Report",
                check="exception only (records where all fields match are excluded)",
                status="PASS" if blanks == 0 else "FAIL",
                detail="every row has at least one mismatched field"
                if blanks == 0
                else f"{blanks} rows with no mismatch",
            )
        )
    r1 = reports.get("1_User_Assignment")
    if r1 is not None and "serial_number" in r1.columns:
        dupes = int(r1["serial_number"].duplicated().sum())
        out.append(
            SpecCheck(
                report="User Assignment Report",
                check="one row per device",
                status="PASS" if dupes == 0 else "FAIL",
                detail="no duplicate serial numbers"
                if dupes == 0
                else f"{dupes} duplicate serial rows",
            )
        )
    for sheet, title in (
        ("1_User_Assignment", "User Assignment Report"),
        ("2_Status", "Status Report"),
    ):
        df = reports.get(sheet)
        if df is not None:
            missing = (
                int(
                    (
                        (
                            df.get("review_flag", pd.Series("", index=df.index))
                            .fillna("")
                            .str.strip()
                            == ""
                        )
                        | (
                            df.get("reason", pd.Series("", index=df.index)).fillna("").str.strip()
                            == ""
                        )
                    ).sum()
                )
                if len(df)
                else 0
            )
            out.append(
                SpecCheck(
                    report=title,
                    check="every record has a review flag and a reason",
                    status="PASS"
                    if missing == 0 and {"review_flag", "reason"} <= set(df.columns)
                    else "FAIL",
                    detail="all rows flagged with a reason"
                    if missing == 0
                    else f"{missing} rows without a flag or reason",
                )
            )
    return out


def checks_frame(checks: list[SpecCheck]) -> pd.DataFrame:
    return pd.DataFrame(
        [c.model_dump() for c in checks], columns=["report", "check", "status", "detail"]
    )
