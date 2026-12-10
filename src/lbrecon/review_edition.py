"""Offline, run-derived review companions; never a replacement for official reports."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import re
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path

import pandas as pd
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from pydantic import ValidationError

from .artifacts import RunArtifactError as ReviewEditionError
from .artifacts import load_run as _load_run
from .artifacts import read_json as _read_json
from .evidence import load_evidence
from .models import RunManifest
from .requirements import REQUIREMENTS
from .writer import _style  # pyright: ignore[reportPrivateUsage]

HTML_PREVIEW_ROWS = 200
NOTICE = (
    "PRIVATE unless independently verified synthetic. Offline exported evidence only; "
    "no source systems are changed. All findings and assignments are suggestions for "
    "Asset Management to verify, not confirmed ownership or disposal instructions. "
    "Queue entries are source findings, not unique devices. OK/VALIDATED/NO ACTION rows "
    "remain in official reports. HTML tables preview at most 200 rows; Excel contains all rows."
)


def _safe_cell(value: object) -> str:
    text = str(value)
    if len(text) > 32766:
        raise ReviewEditionError("A cell exceeds the Excel text limit; use the original CSV.")
    if ILLEGAL_CHARACTERS_RE.search(text):
        raise ReviewEditionError("An exported value contains control characters invalid in Excel.")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def _latest_alm(
    run_dir: Path, manifest: RunManifest, sheets: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    columns = [
        "serial_number",
        "serial_key",
        "snapshot",
        "assigned_to",
        "install_status",
        "substatus",
        "observed_login",
        "discovered",
        "last_active",
        "evidence_basis",
    ]
    path = run_dir / "report_evidence.json"
    rows: list[dict[str, str]] = []
    labels = list(manifest.snapshots)
    if path.exists():
        _read_json(path)
        try:
            evidence = load_evidence(run_dir)
        except (ValidationError, ValueError) as exc:
            raise ReviewEditionError(f"Invalid structured evidence: {exc}") from exc
        if evidence.run_id != manifest.run_id:
            raise ReviewEditionError("Structured evidence run_id does not match this run.")
        seen: set[str] = set()
        for record in evidence.records:
            if not record.serial_key or record.serial_key in seen:
                raise ReviewEditionError(
                    "Structured evidence requires unique nonblank serial keys."
                )
            seen.add(record.serial_key)
            snapshots = {s.snapshot: s for s in record.snapshots}
            if len(snapshots) != len(record.snapshots) or set(snapshots) - set(labels):
                raise ReviewEditionError("Evidence snapshots must be unique labels from this run.")
            if set(snapshots) != set(labels):
                raise ReviewEditionError("Structured evidence must cover all run snapshot labels.")
            actual = [snapshots[label] for label in labels if snapshots[label].has_alm]
            if not actual:
                continue
            latest = actual[-1]
            rows.append(
                {
                    "serial_number": record.serial_number,
                    "serial_key": record.serial_key,
                    "snapshot": latest.snapshot,
                    "assigned_to": latest.assigned_to,
                    "install_status": latest.install_status,
                    "substatus": latest.substatus,
                    "observed_login": latest.observed_login,
                    "discovered": "Y" if latest.discovered else "N",
                    "last_active": latest.last_active,
                    "evidence_basis": "Structured actual ALM snapshot",
                }
            )
        covered = {row["serial_number"] for row in rows}
        expected = set(sheets["2_Status"]["serial_number"])
        if expected - covered:
            raise ReviewEditionError(
                "Structured evidence does not cover every Report 2 ALM serial."
            )
    else:
        if manifest.options.get("compact", False):
            raise ReviewEditionError(
                "Compact review requires report_evidence.json (schema_version 1); regenerate "
                "the run with structured evidence before compacting. Display histories are not source values."
            )
        r2 = sheets["2_Status"]
        r1 = sheets["1_User_Assignment"].set_index("serial_number")
        for record in r2.to_dict(orient="records"):
            # Legacy reports lack an ALM presence bit. A nonblank independent status/substatus
            # is the only safe available presence evidence; entirely blank rows stay unresolved.
            indices = [
                i
                for i in range(1, len(labels) + 1)
                if record.get(f"install_status ({i})", "") or record.get(f"substatus ({i})", "")
            ]
            serial = str(record["serial_number"])
            i = indices[-1] if indices else None
            assigned = str(r1.loc[serial, f"assigned_to ({i})"]) if i and serial in r1.index else ""
            rows.append(
                {
                    "serial_number": serial,
                    "serial_key": "",
                    "snapshot": labels[i - 1] if i else "",
                    "assigned_to": assigned,
                    "install_status": str(record.get(f"install_status ({i})", "")),
                    "substatus": str(record.get(f"substatus ({i})", "")),
                    "observed_login": "",
                    "discovered": str(record.get(f"Discovered Y/N ({i})", "")),
                    "last_active": str(record.get(f"Last Active ({i})", "")),
                    "evidence_basis": "Legacy numeric columns; ALM presence inferred from status/substatus, verify blanks",
                }
            )
    return pd.DataFrame(rows, columns=columns)


def _queue(sheets: dict[str, pd.DataFrame], latest: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, str]] = []
    authority = {
        str(record["serial_number"]): record for record in latest.to_dict(orient="records")
    }
    for name, frame in sheets.items():
        if name in {"1_User_Assignment", "2_Status"}:
            selected = frame[~frame["review_flag"].isin(["OK", "VALIDATED", "NO ACTION"])]
        elif name in {
            "3_Mismatch",
            "3b_ALM_only",
            "3c_CMDB_only",
            "1b_Multi_Device_Users",
            "4_Proposed_Assignments",
        } or name.startswith("DQ_"):
            selected = frame
        else:
            continue
        for index, record in enumerate(selected.to_dict(orient="records"), 1):
            serial = str(
                record.get(
                    "serial_number",
                    record.get(
                        "serial_number (alm)",
                        record.get("Serial Number", record.get("raw_serial", "")),
                    ),
                )
            )
            alm = authority.get(serial, {})
            rows.append(
                {
                    "source_report": name,
                    "source_finding": str(index),
                    "serial_number": serial,
                    "latest_actual_alm_assignment": str(alm.get("assigned_to", "")),
                    "latest_alm_snapshot": str(alm.get("snapshot", "")),
                    "authority_basis": str(
                        alm.get("evidence_basis", "No mapped ALM evidence; verify original exports")
                    ),
                    "review_flag": str(record.get("review_flag", "MANUAL VERIFY")),
                    "suggestion": "Verify this exported finding before considering any change.",
                    "reason": str(record.get("reason", record.get("issue", ""))),
                    "exported_evidence": json.dumps(record, ensure_ascii=False, sort_keys=True),
                }
            )
    return pd.DataFrame(
        rows,
        columns=[
            "source_report",
            "source_finding",
            "serial_number",
            "latest_actual_alm_assignment",
            "latest_alm_snapshot",
            "authority_basis",
            "review_flag",
            "suggestion",
            "reason",
            "exported_evidence",
        ],
    )


def _requirements(sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows: list[dict[str, str]] = []
    for requirement in REQUIREMENTS:
        available = [
            f"{name}: {len(sheets[name])} rows" for name in requirement.evidence if name in sheets
        ]
        rows.append(
            {
                "requirement_id": requirement.id,
                "title": requirement.title,
                "ask": requirement.ask,
                "evidence": "; ".join(available) or "No corresponding artifact in this single run.",
                "review_status": "POLICY UNRESOLVED"
                if requirement.unresolved_policy
                else "EVIDENCE AVAILABLE - VERIFY"
                if available
                else "NOT DEMONSTRATED",
                "limitation": requirement.unresolved_policy
                or "Artifact presence is not proof that the requirement is fulfilled.",
            }
        )
    return pd.DataFrame(rows)


FLAG_GUIDE = {
    "VALIDATED": (
        "Assigned and observed user IDs agree under the configured snapshot rules.",
        "Retain the evidence; this is not independent proof of ownership.",
    ),
    "DISCREPANCY": (
        "Assigned and observed user IDs disagree.",
        "Confirm the current user against the historical evidence before any correction.",
    ),
    "DISCREPANCY - PARTIAL": (
        "Assignment and login agree in some snapshots but not others.",
        "Check whether the device changed hands and verify the current assignment.",
    ),
    "DISCREPANCY - CMDB MATCHES": (
        "CMDB assignment agrees with an observed login while ALM assignment differs.",
        "Compare all three sources; corroboration is not authorization to update ALM.",
    ),
    "REVIEW - MULTIUSER": (
        "A multiuser assignment needs interpretation against individual login evidence.",
        "Confirm whether the device should remain shared or have an individual assignee.",
    ),
    "REVIEW - UNASSIGNED": (
        "ALM has no assigned user for comparison.",
        "Verify the observed usage and obtain an approved assignment.",
    ),
    "REVIEW - NO USER ID": (
        "The assignment has text but no comparable user ID.",
        "Resolve the identity from approved records; do not infer a person from display text.",
    ),
    "SHARED LOGIN": (
        "Observed logins match configured shared, generic or admin patterns.",
        "Do not infer personal ownership from these accounts.",
    ),
    "NOT OBSERVED": (
        "No usable login evidence is available for this matched device.",
        "Seek additional evidence if an ownership decision is required.",
    ),
    "OK": (
        "Discovery and the configured expected status/substatus agree.",
        "No correction is suggested by these checks.",
    ),
    "NO ACTION": (
        "Undiscovered and treated as not expected in discovery, including the fallback for other undiscovered states.",
        "Confirm policy for the actual status/substatus pair; this is not disposal confirmation.",
    ),
    "MANUAL VERIFY": (
        "Exported status and absence from discovery require manual investigation.",
        "Check other approved evidence; absence does not prove retirement or loss.",
    ),
    "REVIEW - HIGH": (
        "Discovery conflicts with a state configured for high-priority review.",
        "Investigate the status/substatus conflict first; verify before updating.",
    ),
    "REVIEW": (
        "A status/substatus expectation is not satisfied, a no-action policy is absent, or final ALM evidence is missing.",
        "Inspect the reason and independent checks; n/a is not a successful check.",
    ),
}


def _html_document(run_id: str, sheets: dict[str, pd.DataFrame], manifest: RunManifest) -> str:
    def esc(value: object) -> str:
        return html.escape(str(value), quote=True)

    def table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
        return (
            '<div class="table-wrap"><table><thead><tr>'
            + "".join(f'<th scope="col">{esc(header)}</th>' for header in headers)
            + "</tr></thead><tbody>"
            + "".join(
                "<tr>" + "".join(f"<td>{esc(value)}</td>" for value in row) + "</tr>"
                for row in rows
            )
            + "</tbody></table></div>"
        )

    r1, r2 = sheets["1_User_Assignment"], sheets["2_Status"]
    flags = r1["review_flag"].value_counts()
    eligible = int(r1["review_flag"].str.startswith(("REVIEW", "DISCREPANCY")).sum())
    narrow = int(
        r1["review_flag"].isin(["DISCREPANCY", "DISCREPANCY - PARTIAL", "REVIEW - MULTIUSER"]).sum()
    )
    excluded = len(r1) - eligible
    counts = [
        ("Assignment devices", len(r1), "Report 1: devices matched between ALM and discovery"),
        (
            "Rules-validated",
            int(flags.get("VALIDATED", 0)),
            "Assignment/login agreement, not certified ownership",
        ),
        ("Hybrid eligible", eligible, "All Report 1 REVIEW / DISCREPANCY families"),
        ("Status records", len(r2), "Report 2: exported ALM scope"),
        (
            "ALM / CMDB mismatches",
            len(sheets["3_Mismatch"]),
            "Report 3: exception records, not all matched records",
        ),
        (
            "Proposed assignments",
            len(sheets["4_Proposed_Assignments"]),
            "Rules suggestions only; not approved updates",
        ),
    ]
    cards = "".join(
        f'<article class="card"><span>{esc(label)}</span><strong>{count:,}</strong>'
        f"<p>{esc(note)}</p></article>"
        for label, count, note in counts
    )
    flag_rows = []
    scope_rows = []
    for flag, count in flags.items():
        meaning, action = FLAG_GUIDE.get(
            str(flag), ("Run-derived finding.", "Read the row reason and verify source evidence.")
        )
        flag_rows.append([str(flag), f"{count:,}", meaning, action])
        scope_rows.append(
            [
                str(flag),
                f"{count:,}",
                "INCLUDED" if str(flag).startswith(("REVIEW", "DISCREPANCY")) else "EXCLUDED",
            ]
        )
    status_rows = [
        [
            str(flag),
            f"{count:,}",
            *FLAG_GUIDE.get(str(flag), ("Read row reason.", "Verify evidence.")),
        ]
        for flag, count in r2["review_flag"].value_counts().items()
    ]
    inventory = [
        [
            label,
            {"alm": "ALM assets", "cmdb": "CMDB configuration items", "s1": "Discovery logins"}.get(
                source, source
            ),
            entry.file,
            f"{entry.rows:,}",
            entry.encoding,
        ]
        for label, sources in manifest.snapshots.items()
        for source, entry in sources.items()
    ]
    checks = [
        [row["report"], row["check"], row["status"], row["detail"]]
        for row in sheets["0_Spec_Check"].to_dict(orient="records")
    ]
    requirements = _requirements(sheets)
    policy_rows = [
        [row["requirement_id"], row["title"], row["limitation"]]
        for row in requirements.to_dict(orient="records")
        if row["review_status"] == "POLICY UNRESOLVED"
    ]
    bars = "".join(
        f'<div class="bar-row"><span>{esc(flag)}</span><meter min="0" max="{max(len(r1), 1)}" '
        f'value="{count}">{count:,}</meter><b>{count:,}</b></div>'
        for flag, count in flags.items()
    )
    chapters = [
        '<section id="overview"><p class="eyebrow">Historical exported evidence</p>'
        "<h1>Asset validation, explained</h1>"
        f'<p class="lead">What the exports show, what needs a person, and where AI can help.</p>'
        f'<p class="run">Run: {esc(run_id)} | Engine: {esc(manifest.engine_version)} | '
        f"Rules: {esc(manifest.rule_version)}</p>"
        '<div class="notice">Read-only and advisory. No source systems were changed. '
        "Last logged-in user is evidence of use, not proof of ownership. "
        "This page explains rules-only findings; no completed hybrid results are claimed.</div>"
        f'<div class="cards">{cards}</div>'
        "<p>These are different populations. Do not add report totals: one device can "
        "appear in multiple reports and queue findings are not unique devices.</p></section>",
        '<section id="start"><h2>1. What to do with these results</h2>'
        '<div class="steps"><article><h3>First: inspect conflicts</h3><p>Start with '
        "Report 2 REVIEW - HIGH and Report 1 DISCREPANCY - CMDB MATCHES. Compare the "
        "exported evidence before considering a correction.</p></article>"
        "<article><h3>Then: resolve assignments</h3><p>Review discrepancies, unassigned "
        "and multiuser devices. Keep shared/admin logins separate from person identities.</p></article>"
        "<article><h3>Finally: record decisions</h3><p>Use the Excel Review_Queue and "
        "Latest_ALM_Evidence. Record approval, rejection or an evidence-backed edit. "
        "Use the latest actual ALM value, even when blank.</p></article></div>"
        "<p>Do not retire an asset because it is absent from discovery. Confirm policy "
        "choices below before signing off.</p></section>",
        '<section id="assignment"><h2>2. Who uses each device?</h2>'
        "<p>Report 1 compares ALM assignment with discovery login evidence across snapshots. "
        "User IDs are compared case-insensitively; configured shared/admin patterns are "
        "not treated as personal ownership evidence.</p>"
        f'<div class="chart" aria-label="Report 1 flag counts">{bars}</div>'
        + table(["Flag", "Devices", "What it means", "What a reviewer should do"], flag_rows)
        + "</section>",
        '<section id="status"><h2>3. Do status and configuration agree?</h2>'
        "<h3>Report 2: status and substatus</h3><p>These are evaluated independently. "
        "The current expected discovered state is read from the effective rules; see "
        "each row for the actual status_check and substatus_check. Vocabulary remains "
        "a policy-confirmation item.</p>"
        + table(["Flag", "Records", "What it means", "Next step"], status_rows)
        + "<h3>Report 3: ALM versus CMDB</h3><p>For matched serials, compare CI name, "
        "assigned user, install status and substatus. Only exceptions are listed. "
        "A mismatch identifies disagreement, not which source is correct.</p>"
        + table(
            ["Supporting report", "Rows", "How to use it"],
            [
                [
                    "1b_Multi_Device_Users",
                    f"{len(sheets['1b_Multi_Device_Users']):,}",
                    "Review logins using multiple devices and private exception flags.",
                ],
                [
                    "3b_ALM_only",
                    f"{len(sheets['3b_ALM_only']):,}",
                    "Investigate asset records with no matched CI.",
                ],
                [
                    "3c_CMDB_only",
                    f"{len(sheets['3c_CMDB_only']):,}",
                    "Investigate CIs with no matched asset.",
                ],
                [
                    "4_Proposed_Assignments",
                    f"{len(sheets['4_Proposed_Assignments']):,}",
                    "Verify rules-based suggestions; these are not AI results or approvals.",
                ],
            ],
        )
        + "</section>",
        '<section id="hybrid"><h2>4. Why this hybrid scope?</h2>'
        f'<p class="lead">{eligible:,} of {len(r1):,} Report 1 devices are eligible.</p>'
        "<p>The default scope includes every flag beginning REVIEW or DISCREPANCY. "
        "It does not include all exports or the other reports. All historical snapshot "
        "evidence for each selected device is considered.</p>"
        + table(["Report 1 flag", "Devices", "Default hybrid scope"], scope_rows)
        + f"<p><b>{eligible:,} included + {excluded:,} excluded = {len(r1):,}.</b> "
        f"The narrower three-flag scope (plain discrepancy, partial discrepancy and "
        f"multiuser) is {narrow:,}; it is not the full default scope.</p>"
        '<div class="flow" aria-label="Hybrid workflow">Rules flag the row '
        "&rarr; tokenized snapshot evidence &rarr; model suggestion "
        "&rarr; evidence guardrail &rarr; human decision</div>"
        + table(
            ["Model action", "What it tells the reviewer"],
            [
                [
                    "SUGGEST_OBSERVED_USER",
                    "Suggest a login observed in the supplied evidence; verify before assigning.",
                ],
                [
                    "KEEP_CURRENT_ASSIGNMENT",
                    "Suggest no assignment change; resolve against latest actual ALM, including a blank value.",
                ],
                [
                    "SEND_TO_REVIEWER",
                    "The model refers the decision to a person; this is not an automated resolution.",
                ],
                ["ABSTAIN", "The model does not offer a decision from the supplied evidence."],
            ],
        )
        + "<p>Each output row retains the serial and original engine flag locally, with "
        "AI action, suggested user if any, model-reported confidence, reason, guardrail "
        "outcome, error type, latency and a blank human-decision field. Serials and device "
        "names are not sent; user IDs are tokenized for model evidence.</p>"
        '<div class="notice">Hybrid completion is separate from this rules-only page. '
        "Invalid replies, invented users and transport failures remain visible as review "
        "fallbacks. They must not be counted as successful AI decisions. Confidence and "
        "agreement do not prove accuracy. No reviewed-truth accuracy is established here.</div>"
        "<p>Final hybrid results will show action distribution, referral/abstention rates, "
        "invalid/error/guardrail counts and latency. They do not prove ownership, authorize "
        "updates, validate all status/mismatch rows, or replace human approval.</p></section>",
        '<section id="inputs"><h2>5. Which exports were used?</h2>'
        f"<p>{len(inventory)} CSV exports across {len(manifest.snapshots)} snapshot folders. "
        "Each date supplies ALM assets, CMDB configuration items and discovery logins. "
        "The counts below are raw source rows, not deduplicated report populations.</p>"
        + table(["Snapshot", "Source", "Export file", "Source rows", "Encoding"], inventory)
        + "<p>Input fingerprints and effective rules are recorded in run_manifest.json. "
        "Matching uses normalized serial keys; source values are not rewritten.</p></section>",
        '<section id="checks"><h2>6. What do the specification checks prove?</h2>'
        + table(["Report", "Check", "Result", "Detail"], checks)
        + "<p>These checks verify structure and listed report invariants. They do not "
        "prove customer truth, correct ownership, live system state or AI accuracy. "
        "Private reference-fingerprint comparison is a separate verification step.</p></section>",
        '<section id="policies"><h2>7. Before sign-off</h2>'
        + table(["Requirement", "Policy area", "Confirmation needed"], policy_rows)
        + "<h3>Read the deliverables</h3><ul>"
        "<li><b>Standard workbook:</b> fixed report columns, full report rows, Summary and 0_Spec_Check.</li>"
        "<li><b>Review workbook:</b> Review_Queue, Latest_ALM_Evidence, Requirements and Provenance, "
        "plus the standard reports. Queue findings can overlap.</li>"
        "<li><b>This HTML:</b> a guided explanation with bounded evidence previews, not the full dataset.</li>"
        "<li><b>Hybrid outputs:</b> separate tagged suggestions and provenance; human decisions remain separate.</li>"
        "</ul><p>Keep this page and the workbooks private. Nothing on this page is an "
        "instruction to change a source system without verification.</p></section>",
    ]
    sections: list[str] = []
    for name, frame in sheets.items():
        count = len(frame)
        headings = "".join(f"<th>{html.escape(str(c))}</th>" for c in frame.columns)
        rows = "".join(
            "<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in row) + "</tr>"
            for row in frame.head(HTML_PREVIEW_ROWS).itertuples(index=False, name=None)
        )
        sections.append(
            f'<details data-sheet="{html.escape(name, quote=True)}" data-row-count="{count}">'
            f"<summary>{html.escape(name)} ({count:,} rows)</summary>"
            f"<p>Showing {min(count, HTML_PREVIEW_ROWS)} of {count} rows; full evidence in Excel/CSV.</p>"
            f'<div class="table-wrap"><table><thead><tr>{headings}</tr></thead>'
            f"<tbody>{rows}</tbody></table></div></details>"
        )
    navigation = [
        ("overview", "Results at a glance"),
        ("start", "Where to start"),
        ("assignment", "Assignment flags"),
        ("status", "Status and mismatches"),
        ("hybrid", "Hybrid scope and outputs"),
        ("inputs", "Source exports"),
        ("checks", "Seven checks"),
        ("policies", "Before sign-off"),
        ("evidence", "Evidence previews"),
    ]
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Asset reconciliation review {html.escape(run_id)}</title>"
        f"<style>{files('lbrecon').joinpath('assets/review.css').read_text(encoding='utf-8')}</style></head><body>"
        '<a class="skip" href="#content">Skip to results</a><div class="layout"><nav aria-label="Report sections">'
        "<h2>Asset validation</h2><p>Historical review<br>Rules decide. AI suggests. People approve.</p>"
        + "".join(f'<a href="#{anchor}">{esc(label)}</a>' for anchor, label in navigation)
        + '</nav><main id="content">'
        + "".join(chapters)
        + '<section id="evidence"><h2>8. Evidence previews</h2>'
        + f"<p>{esc(NOTICE)}</p>"
        + "".join(sections)
        + "</section><footer>Generated locally from this run's exported reports and manifest. "
        "No external scripts, fonts, analytics or model requests are used by this page.</footer></main></div></body></html>"
    )


def write_review_explanation(run_dir: Path) -> Path:
    """Write a separate guided HTML without modifying artifacts used by an active AI run."""
    manifest, sheets = _load_run(run_dir)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", manifest.run_id):
        raise ReviewEditionError("Review run ID must be a safe filename component.")
    latest = _latest_alm(run_dir, manifest, sheets)
    sheets = {"Review_Queue": _queue(sheets, latest), "Latest_ALM_Evidence": latest, **sheets}
    sheets["Requirements"] = _requirements(sheets)
    path = run_dir / f"Asset_Reconciliation_{manifest.run_id}_Explained.html"
    path.write_text(_html_document(manifest.run_id, sheets, manifest), encoding="utf-8")
    return path


def write_review_edition(run_dir: Path, run_id: str | None = None) -> tuple[Path, Path]:
    """Generate separate Excel/HTML from a complete standard run, with no input-system I/O."""
    manifest, official = _load_run(run_dir)
    chosen_id = run_id or manifest.run_id
    if chosen_id != manifest.run_id or not re.fullmatch(r"[A-Za-z0-9_.-]+", chosen_id):
        raise ReviewEditionError(
            "Review run ID must match the manifest and be a safe filename component."
        )
    latest = _latest_alm(run_dir, manifest, official)
    queue = _queue(official, latest)
    excluded = [name for name in official if name.startswith("X_")]
    notes = [
        ("Purpose and handling", NOTICE),
        (
            "Scope",
            "Includes R1/R2 actionable flags, all R3, relationship gaps, multi-device users, proposed assignments and every DQ row.",
        ),
        (
            "Excluded optional queues",
            ", ".join(excluded) or "None; optional checks are preserved as separate sheets.",
        ),
        (
            "Filters",
            "computers_only="
            + str(manifest.options.get("computers_only", False))
            + "; filtered devices are outside Report 2/its queue. Completeness beyond these exported artifacts is not claimed.",
        ),
        (
            "ALM evidence",
            "Use queue latest_actual_alm_assignment, not exported Report 4 current assignment (which may be historical). Latest actual ALM snapshot retains blank assignment; CI assignment is never substituted. Legacy absence/blank status remains ambiguous.",
        ),
        (
            "Policies",
            "Status vocabulary, observed-vs-all snapshots and CI equivalents remain unresolved until policy confirmation.",
        ),
        (
            "AI advisory",
            "Optional AI review output exists; advisory only, not used to upgrade requirements."
            if (run_dir / "ai_review.json").is_file()
            or any(run_dir.glob("ai_review/*/ai_review.json"))
            else "No optional AI review attached; deterministic evidence only.",
        ),
        (
            "Provenance",
            "Engine "
            + manifest.engine_version
            + "; effective rules SHA256 "
            + manifest.effective_rules_sha256,
        ),
    ]
    sheets = {
        "Read_Me": pd.DataFrame(notes, columns=["Topic", "Notes"]),
        "Review_Queue": queue,
        "Latest_ALM_Evidence": latest,
        **official,
    }
    provenance = [
        {
            "artifact": f"{label}/{source}/{entry.file}",
            "rows": str(entry.rows),
            "sha256": entry.sha256,
            "basis": "Manifest input hash; original input not reopened",
        }
        for label, sources in manifest.snapshots.items()
        for source, entry in sources.items()
    ] + [
        {
            "artifact": f"csv/{name}.csv",
            "rows": str(len(frame)),
            "sha256": hashlib.sha256((run_dir / "csv" / f"{name}.csv").read_bytes()).hexdigest(),
            "basis": "Current run report hash",
        }
        for name, frame in official.items()
    ]
    sheets["Provenance"] = pd.DataFrame(provenance)
    sheets["Requirements"] = _requirements(sheets)
    xlsx = run_dir / f"Asset_Reconciliation_{chosen_id}_Review.xlsx"
    html_path = run_dir / f"Asset_Reconciliation_{chosen_id}_Review.html"
    safe = {
        name: frame.map(_safe_cell).rename(columns=_safe_cell) for name, frame in sheets.items()
    }
    document = _html_document(chosen_id, sheets, manifest)
    with pd.ExcelWriter(xlsx, engine="openpyxl") as writer:
        for name, frame in safe.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            _style(writer.sheets[name], frame)
    html_path.write_text(document, encoding="utf-8")
    return xlsx, html_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument(
        "--explanation-only",
        action="store_true",
        help="write a separate guided HTML without modifying existing workbooks or review HTML",
    )
    args = parser.parse_args(argv)
    try:
        if args.explanation_only:
            print(f"Explained HTML: {write_review_explanation(args.run_dir)}")
            return 0
        xlsx, html_path = write_review_edition(args.run_dir)
    except (ReviewEditionError, OSError) as exc:
        logging.getLogger(__name__).error("Review companion generation failed: %s", exc)
        return 2
    print(f"Review workbook: {xlsx}")
    print(f"Review HTML: {html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
