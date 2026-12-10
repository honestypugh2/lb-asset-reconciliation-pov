"""Write the Excel workbook, per-report CSVs and the run manifest."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .config import RulesConfig
from .models import RunManifest

FILL = {
    "PASS": "E2F0D9",
    "FAIL": "F8CBAD",
    "OK": "E2F0D9",
    "VALIDATED": "E2F0D9",
    "NO ACTION": "EDEDED",
    "REVIEW - HIGH": "F8CBAD",
    "DISCREPANCY - CMDB": "FCE4D6",
    "DISCREPANCY": "F8CBAD",
    "MANUAL VERIFY": "FFE699",
    "REVIEW": "FFE699",
}

README = [
    (
        "Purpose",
        "One-time historical validation of ServiceNow hardware asset data against SentinelOne discovery. "
        "Read-only: nothing in ServiceNow or SentinelOne is changed.",
    ),
    (
        "How to use",
        "Filter each report on review_flag. Rows flagged REVIEW / DISCREPANCY / MANUAL VERIFY need "
        "Asset Management review. OK / VALIDATED / NO ACTION are current rule outcomes, not ownership "
        "or policy certifications; confirm their scope and fallback behavior.",
    ),
    ("Snapshot numbering", "(1), (2), (3) follow snapshot folder order; see Summary for dates."),
    (
        "Matching",
        "Serial numbers are trimmed, upper-cased and stripped of spaces/dashes. A leading 'S' "
        "(Apple barcode artifact) is matched to the un-prefixed serial when that exists in discovery; "
        "each case is listed in DQ_Leading_S_Matches.",
    ),
    (
        "Users",
        "assigned_to user id (inside parentheses) is compared case-insensitively with SentinelOne Last Logged "
        "in User. Last logged-in user is evidence of use, not proof of ownership.",
    ),
    (
        "Discovery window",
        "The discovery window is determined by the supplied exports and is not inferred by this tool. "
        "Confirm the export filters and dates. Absence from discovery does not prove retirement.",
    ),
    (
        "Status",
        "install_status and substatus are evaluated independently (status_check, substatus_check). "
        "Expected values come from the effective rules; confirm them against approved export vocabulary.",
    ),
    (
        "Spec check",
        "0_Spec_Check proves each report starts with the exact fields in the project specification, "
        "Report 3 contains only mismatches, and every row has a flag and a reason.",
    ),
    (
        "Lifecycle",
        "Active vs Inactive (Retired / Disposed / Pending Disposal / Sold) so reviews can start with Active "
        "records.",
    ),
    (
        "Suggested assignee",
        "Report 4 lists suggestions only: approved assignment rules or a single "
        "consistent login across snapshots. Asset Management verifies every row before any update.",
    ),
]


CONTRACT_NOTE = (
    "Input contract",
    "Every export row is validated with pydantic contracts (src/lbrecon/contracts.py). A missing column stops "
    "the run; a blank serial, unreadable date or blank status is listed in DQ_Input_Contract and never changes "
    "a report value.",
)
CHECKS_NOTE = (
    "Extra checks",
    "X_ sheets come from optional YAML checks (config/checks/). They are not part of the standard report "
    "specification; see Checks_Summary or Summary for what each one looks for and why.",
)


def readme_rows(sheet_names: list[str], rules: RulesConfig | None = None) -> list[tuple[str, str]]:
    """Read_Me notes; the contract and checks notes appear only when those sheets are present."""
    rows = list(README)
    if rules is not None:
        expected = rules.status.expected_when_discovered
        rows = [
            (
                topic,
                notes
                + f" Effective discovered expectations: install_status={expected.install_status!r}; "
                f"substatus={expected.substatus!r}. Discovery basis={rules.status.discovery_basis}; "
                f"unlisted undiscovered routing={rules.status.unlisted_undiscovered}. "
                "Export presence is evidence of discovery, not proof of current activity. "
                "Final-snapshot mode refers missing final ALM records for review.",
            )
            if topic == "Status"
            else (topic, notes)
            for topic, notes in rows
        ]
    if "DQ_Input_Contract" in sheet_names:
        rows.append(CONTRACT_NOTE)
    if any(n.startswith("X_") for n in sheet_names):
        rows.append(CHECKS_NOTE)
    return rows


def _style(ws: Worksheet, df: pd.DataFrame) -> None:
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
    ws.freeze_panes = "A2"
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0F6CBD")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, col in enumerate(df.columns, 1):
        width = min(max([len(str(col))] + [len(str(v)) for v in df[col].head(300)]) + 2, 60)
        ws.column_dimensions[get_column_letter(i)].width = width
    flag_col = (
        "review_flag" if "review_flag" in df.columns else "status" if "status" in df.columns else ""
    )
    if flag_col and len(df):
        ci = list(df.columns).index(flag_col) + 1
        for row in ws.iter_rows(min_row=2, min_col=ci, max_col=ci):
            for cell in row:
                for k, color in FILL.items():
                    if str(cell.value).startswith(k):
                        cell.fill = PatternFill("solid", fgColor=color)
                        break
    ws.auto_filter.ref = ws.dimensions


def write_all(
    out_dir: Path,
    run_id: str,
    sheets: dict[str, pd.DataFrame],
    manifest: RunManifest,
    *,
    prefix: str = "Asset_Reconciliation",
    rules: RulesConfig | None = None,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    xlsx = out_dir / f"{prefix}_{run_id}.xlsx"
    readme = pd.DataFrame(readme_rows(list(sheets), rules), columns=["Topic", "Notes"])
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xw:
        readme.to_excel(xw, sheet_name="Read_Me", index=False)
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name[:31], index=False)
        for name in xw.sheets:
            src = sheets.get(name) if name in sheets else readme
            _style(xw.sheets[name], src)  # type: ignore[arg-type]
    csv_dir = out_dir / "csv"
    csv_dir.mkdir(exist_ok=True)
    for name, df in sheets.items():
        df.to_csv(csv_dir / f"{name}.csv", index=False, encoding="utf-8-sig")
    (out_dir / "run_manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return xlsx
