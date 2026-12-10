"""Render private offline architecture/results HTML and generic SVGs from editable draw.io.

uv run python scripts/render_presentations.py --run-dir output/review --out output/review/presentations
uv run python scripts/render_presentations.py --export-previews
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import logging
import re
import textwrap
import xml.etree.ElementTree as ET
from importlib.resources import files
from pathlib import Path
from typing import TypedDict

import pandas as pd

from lbrecon.artifacts import load_run
from lbrecon.evidence import load_evidence
from lbrecon.models import RunManifest

ROOT = Path(__file__).resolve().parents[1]
ATLAS = ROOT / "docs/diagrams/review-architecture.drawio"
REFERENCE_ATLAS = ROOT / "docs/diagrams/reference-design.drawio"
REPORTS = ("1_User_Assignment", "2_Status", "3_Mismatch")
SUPPORT = ("1b_Multi_Device_Users", "3b_ALM_only", "3c_CMDB_only", "4_Proposed_Assignments")
LOG = logging.getLogger(__name__)


class PresentationMetrics(TypedDict):
    run_id: str
    engine_version: str
    rule_version: str
    snapshots: list[str]
    sources: list[dict[str, str | int]]
    reports: dict[str, int]
    spec_checks: int
    assignment_flags: dict[str, int]
    status_flags: dict[str, int]
    status_note: str
    noncomputer_status_rows: int
    status_pairs: list[list[str | int]]
    transitions: list[list[str | int]] | None
    hybrid: dict[str, object] | None


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_metrics(
    run: Path, baseline: Path | None = None, hybrid: Path | None = None
) -> PresentationMetrics:
    manifest, reports = load_run(run)
    notes = pd.read_excel(
        run / f"Asset_Reconciliation_{manifest.run_id}.xlsx", sheet_name="Read_Me", dtype=str
    )
    status_notes = notes.loc[notes["Topic"].eq("Status"), "Notes"]
    if len(status_notes) != 1:
        raise ValueError("Workbook must record exactly one status interpretation note.")
    r1, r2 = reports["1_User_Assignment"], reports["2_Status"]
    result: PresentationMetrics = {
        "run_id": manifest.run_id,
        "engine_version": manifest.engine_version,
        "rule_version": manifest.rule_version,
        "snapshots": list(manifest.snapshots),
        "sources": [
            {"snapshot": snapshot, "source": kind, "rows": source.rows, "sha256": source.sha256}
            for snapshot, sources in manifest.snapshots.items()
            for kind, source in sources.items()
        ],
        "reports": {name: manifest.row_counts[name] for name in (*REPORTS, *SUPPORT)},
        "spec_checks": len(reports["0_Spec_Check"]),
        "assignment_flags": {str(k): int(v) for k, v in r1.review_flag.value_counts().items()},
        "status_flags": {str(k): int(v) for k, v in r2.review_flag.value_counts().items()},
        "status_note": str(status_notes.iloc[0]),
        "noncomputer_status_rows": int(r2.device_class.ne("Computer").sum()),
        "status_pairs": [
            [str(status), str(substatus), int(count)]
            for status, substatus, count in r2.groupby(["status_check", "substatus_check"])
            .size()
            .reset_index()
            .itertuples(index=False, name=None)
        ],
        "transitions": None,
        "hybrid": None,
    }
    if baseline is not None:
        old_manifest, old_reports = load_run(baseline)
        if manifest.snapshots != old_manifest.snapshots:
            raise ValueError("Baseline and new run do not have identical source fingerprints.")
        old = old_reports["2_Status"]
        joined = old[["serial_number", "review_flag"]].merge(
            r2[["serial_number", "review_flag"]],
            on="serial_number",
            suffixes=("_old", "_new"),
            validate="one_to_one",
            how="outer",
        )
        if joined.isna().any().any():
            raise ValueError(
                "Status populations differ; do not present flag transitions as equivalent scope."
            )
        result["transitions"] = [
            [str(before), str(after), int(count)]
            for before, after, count in joined.groupby(["review_flag_old", "review_flag_new"])
            .size()
            .reset_index()
            .itertuples(index=False, name=None)
        ]
    if hybrid is not None:
        ai = json.loads((hybrid / "triage_manifest.json").read_text())
        csv = hybrid / "triage_results.csv"
        if _sha(csv) != ai["results_sha256"]:
            raise ValueError("Hybrid results hash differs from its manifest.")
        decisions = _read(csv)
        if not decisions.serial_number.is_unique or len(decisions) != ai["rows"]:
            raise ValueError("Hybrid coverage is not unique or does not match its manifest.")
        actions = {str(k): int(v) for k, v in decisions.ai_action.value_counts().items()}
        outcomes = {str(k): int(v) for k, v in decisions.outcome.value_counts().items()}
        allowed = {
            "SUGGEST_OBSERVED_USER",
            "KEEP_CURRENT_ASSIGNMENT",
            "SEND_TO_REVIEWER",
            "ABSTAIN",
        }
        if set(actions) - allowed or set(outcomes) - {"completed", "guardrail_override"}:
            raise ValueError("Hybrid contains unsupported actions or incomplete/error outcomes.")
        if actions != ai["action_counts"] or outcomes != ai["outcome_counts"]:
            raise ValueError("Hybrid action/outcome counts differ from the manifest.")
        selected = r1[r1.review_flag.str.startswith(("REVIEW", "DISCREPANCY"))]
        if len(selected) != len(decisions) or dict(
            zip(selected.serial_number, selected.review_flag, strict=True)
        ) != dict(zip(decisions.serial_number, decisions.engine_flag, strict=True)):
            raise ValueError(
                "Historical hybrid does not cover this run's selected assignment population."
            )
        source_run = hybrid.parent.parent
        if _sha(source_run / "csv/1_User_Assignment.csv") != ai["report_sha256"]:
            raise ValueError("Original hybrid assignment report integrity check failed.")
        old_evidence, evidence = load_evidence(source_run), load_evidence(run)
        source_manifest = RunManifest.model_validate_json(
            (source_run / "run_manifest.json").read_text()
        )
        if old_evidence.run_id != source_manifest.run_id:
            raise ValueError("Hybrid source run label does not match its original evidence.")
        if old_evidence.records != evidence.records:
            raise ValueError("Historical hybrid source evidence differs from the new run.")
        overrides = decisions[decisions.outcome.eq("guardrail_override")]
        if not overrides.ai_action.eq("SEND_TO_REVIEWER").all():
            raise ValueError("Safeguard overrides must be included in reviewer referrals.")
        telemetry_verified = False
        proof_path = hybrid / "telemetry_verification.json"
        if proof_path.exists():
            proof = json.loads(proof_path.read_text())
            telemetry_verified = (
                proof["ingestion_verified"] is True
                and proof["matches_local_manifest"] is True
                and proof["run_id"] == ai["run_id"]
                and proof["rows"] == len(decisions)
                and proof["failed_batch_spans"] == 0
                and proof["batch_spans"] == len(ai["calls"])
                and proof["completion_spans"] == 1
            )
            if not telemetry_verified:
                raise ValueError("Telemetry proof does not match the retained hybrid experiment.")
        result["hybrid"] = {
            "run_id": ai["run_id"],
            "source_run_id": old_evidence.run_id,
            "prompt_version": ai["prompt_version"],
            "rows": len(decisions),
            "actions": actions,
            "outcomes": outcomes,
            "overrides": len(overrides),
            "results_sha256": ai["results_sha256"],
            "population_and_evidence_match": True,
            "new_inference": False,
            "policy_context_revalidated": False,
            "metadata_ingestion_verified": telemetry_verified,
        }
    return result


def _style(cell: ET.Element, key: str, default: str) -> str:
    match = re.search(rf"(?:^|;){key}=([^;]+)", cell.get("style", ""))
    return match.group(1) if match else default


def _point(cell: ET.Element) -> tuple[float, float, float, float]:
    geom = cell.find("mxGeometry")
    if geom is None:
        raise ValueError("Diagram node has no geometry.")
    return (
        float(geom.get("x", "0")),
        float(geom.get("y", "0")),
        float(geom.get("width", "0")),
        float(geom.get("height", "0")),
    )


def _boundary(
    box: tuple[float, float, float, float], toward: tuple[float, float]
) -> tuple[float, float]:
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    ratio = max(abs(dx) / (w / 2), abs(dy) / (h / 2))
    return (cx + dx / ratio, cy + dy / ratio) if ratio else (cx, cy)


def render_diagrams(atlas: Path = ATLAS) -> list[tuple[str, str, str]]:
    """Render the atlas's native flat editable nodes/edges, not screenshots."""
    rendered: list[tuple[str, str, str]] = []
    xml = atlas.read_text()
    if re.search(r"<!DOCTYPE|<!ENTITY", xml, re.IGNORECASE):
        raise ValueError("Diagram DTD and entity declarations are not supported.")
    for diagram in ET.fromstring(xml).findall("diagram"):  # noqa: S314 - declarations rejected above
        page_id, name = diagram.attrib["id"], diagram.attrib["name"]
        model = diagram.find("mxGraphModel")
        if model is None:
            raise ValueError("Atlas must contain uncompressed draw.io pages.")
        cells = model.findall("./root/mxCell")
        vertices = [cell for cell in cells if cell.get("vertex") == "1"]
        nodes = {
            cell.attrib["id"]: cell for cell in vertices if _style(cell, "selectable", "1") != "0"
        }
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 850" role="group" aria-label="{html.escape(name)}">',
            f"<title>{html.escape(name)}</title>",
            f'<defs><marker id="arrow-{page_id}" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" fill="#64748b"/></marker></defs>',
        ]
        for cell in vertices:
            if _style(cell, "selectable", "1") != "0":
                continue
            x, y, w, h = _point(cell)
            parts.append(
                f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="14" '
                f'fill="{_style(cell, "fillColor", "#f1f5f9")}" stroke="none"/>'
                f'<text x="{x + w / 2:g}" y="{y + 25:g}" fill="#14243b" '
                f'font-family="system-ui,sans-serif" font-size="15" font-weight="bold" '
                f'text-anchor="middle">{html.escape(cell.get("value", ""))}</text>'
            )
        for cell in cells:
            if cell.get("edge") != "1":
                continue
            source, target = cell.attrib["source"], cell.attrib["target"]
            if source not in nodes or target not in nodes:
                raise ValueError(f"Unknown endpoint in diagram {page_id}.")
            source_box, target_box = _point(nodes[source]), _point(nodes[target])
            waypoints = [
                (float(p.attrib["x"]), float(p.attrib["y"]))
                for p in cell.findall("./mxGeometry/Array/mxPoint")
            ]
            sx, sy, sw, sh = source_box
            tx, ty, tw, th = target_box
            start = _boundary(source_box, waypoints[0] if waypoints else (tx + tw / 2, ty + th / 2))
            end = _boundary(target_box, waypoints[-1] if waypoints else (sx + sw / 2, sy + sh / 2))
            points = " ".join(f"{x:g},{y:g}" for x, y in (start, *waypoints, end))
            dash = 'stroke-dasharray="7 5"' if _style(cell, "dashed", "0") == "1" else ""
            parts.append(
                f'<polyline points="{points}" fill="none" stroke="#64748b" stroke-width="2" marker-end="url(#arrow-{page_id})" {dash}/>'
            )
        for node_id, cell in nodes.items():
            x, y, w, h = _point(cell)
            label, detail = cell.get("value", ""), cell.get("tooltip", "")
            lines = [line for part in label.splitlines() for line in textwrap.wrap(part, 37)]
            if len(lines) > 5:
                raise ValueError(f"Node label too long for diagram: {page_id}/{node_id}")
            parts.append(
                f'<g class="diagram-node" role="button" tabindex="0" data-node="{html.escape(node_id)}" '
                f'data-detail="{html.escape(detail, quote=True)}" aria-label="{html.escape(label, quote=True)}">'
                f'<title>{html.escape(detail)}</title><rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="14" '
                f'fill="{_style(cell, "fillColor", "#dbeafe")}" stroke="{_style(cell, "strokeColor", "#2563eb")}" stroke-width="2"/>'
                f'<text fill="#14243b" font-family="system-ui,sans-serif" font-size="15" text-anchor="middle">'
            )
            for i, line in enumerate(lines):
                parts.append(
                    f'<tspan x="{x + w / 2:g}" y="{y + h / 2 - (len(lines) - 1) * 10 + i * 20:g}">{html.escape(line)}</tspan>'
                )
            parts.append("</text></g>")
        parts.append("</svg>")
        rendered.append((page_id, name, "".join(parts)))
    if not rendered:
        raise ValueError("No diagrams found in atlas.")
    return rendered


CSS = files("lbrecon").joinpath("assets/presentation.css").read_text(encoding="utf-8")

JS = files("lbrecon").joinpath("assets/presentation.js").read_text(encoding="utf-8")


def _table(headers: tuple[str, ...], rows: list[tuple[str, ...]], caption: str) -> str:
    return (
        f'<div class="table-wrap"><table><caption>{html.escape(caption)}</caption><thead><tr>'
        + "".join(f'<th scope="col">{html.escape(h)}</th>' for h in headers)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join(f"<td>{html.escape(v)}</td>" for v in row) + "</tr>" for row in rows
        )
        + "</tbody></table></div>"
    )


def _diagram_panel(diagrams: list[tuple[str, str, str]]) -> str:
    return (
        '<div class="controls"><label for="workflow">View / workflow</label><select id="workflow">'
        + "".join(
            f'<option value="{key}">{html.escape(name)}</option>' for key, name, _ in diagrams
        )
        + '</select><button id="play" aria-pressed="false">Play workflow</button><button id="next">Next step</button>'
        '<button id="reset">Reset</button><span id="step-state" class="step" aria-live="polite"></span></div>'
        '<p class="muted">Select a component or use Enter/Space for its implementation and guardrail. '
        "Playback is an explanatory sequence, not a live execution or monitoring feed.</p>"
        '<div class="diagram-layout"><div>'
        + "".join(
            f'<div class="diagram-frame" data-diagram="{key}">{svg}</div>'
            for key, _, svg in diagrams
        )
        + '</div><aside class="card inspector" aria-live="polite"><h3 id="component-title">Component inspector</h3>'
        '<p id="component-detail">Select a component.</p></aside></div>'
    )


def _sections(
    metrics: PresentationMetrics,
    diagrams: list[tuple[str, str, str]],
    architecture: bool,
    decisions: str,
) -> list[tuple[str, str, str]]:
    reports = metrics["reports"]
    overview = (
        '<p class="lead">Rules decide. AI advises. People verify.</p><div class="notice">'
        "Historical exports only, not a current inventory or a completed extended historical exercise. "
        "Configuration is not customer sign-off. Source systems are never connected to or updated.</div>"
        '<div class="grid">'
        + "".join(
            f'<div class="card kpi"><b>{int(count):,}</b><span>{html.escape(label)}</span></div>'
            for label, count in (
                ("Assignment devices", reports["1_User_Assignment"]),
                ("Status records", reports["2_Status"]),
                ("Latest mismatch records", reports["3_Mismatch"]),
                ("Structural checks PASS (not accuracy)", metrics["spec_checks"]),
            )
        )
        + '</div><div id="report-counts" class="table-wrap card"></div><p>Counts overlap across reports. '
        "The multi-device view counts users, not devices. Proposals are not applied updates.</p>"
    )
    decision_content = (
        '<div class="notice">Activity definition/cutoff, non-computer placement and undiscovered '
        "no-action policy require explicit approval. Do not automatically resolve technician/lifecycle exceptions.</div>"
        f"<p>This run retains {metrics['noncomputer_status_rows']:,} Status rows tagged non-computer. "
        "Tagging is not uniform exclusion across reports.</p>"
        '<h3>Effective status interpretation</h3><p id="status-note"></p>'
        + (
            f"<details open><summary>Private decision record supplied for this presentation</summary><pre>{html.escape(decisions)}</pre></details>"
            if decisions
            else "<p>No customer decision record supplied. No policy approval is inferred.</p>"
        )
        + "<h3>Acceptance and next steps</h3><p>Agree scope and evidence, assign review owners, record "
        "department/self-certification outcomes and review effort. Measure ownership accuracy only "
        "after independent reviewed answers exist. Any changed policy or population requires a new tagged run.</p>"
    )
    evidence = (
        f"<p>Run: <strong>{html.escape(str(metrics['run_id']))}</strong><br>"
        f"Engine: {html.escape(str(metrics['engine_version']))}; rules: {html.escape(str(metrics['rule_version']))}</p>"
        '<div id="sources" class="table-wrap card"></div><p>Original input hashes and rules fingerprints '
        "are recorded in the run manifest. Presentation metrics are derived from reports and checked "
        "against that manifest. This is report provenance, not a measured-accuracy claim.</p>"
    )
    hybrid = (
        '<div class="notice">Historical supplemental advice, not a new inference run or '
        "customer-approved policy evaluation. Original deterministic flags remain unchanged.</div>"
        '<div id="hybrid-results" class="table-wrap card"></div><p id="hybrid-note"></p>'
        "<p>Allowed actions: suggest observed user, keep current assignment, send to reviewer, abstain. "
        "Human decisions require independent evidence; model confidence is not calibrated ownership accuracy.</p>"
        '<p id="telemetry-note"></p><p>Serial/device names are omitted by the advisory payload boundary; '
        "user identifiers were tokenized. No tracing or cloud calls occur when viewing these pages.</p>"
    )
    if architecture:
        patterns = _table(
            ("Pattern", "Implementation boundary", "Evidence / status"),
            [
                (
                    "Rules-only",
                    "Offline deterministic Python engine",
                    "Produces authoritative report flags",
                ),
                (
                    "Agent Service hybrid",
                    "Versioned tool-free agent; local guards and checkpoints",
                    "Historical completed run, only when supplied and verified",
                ),
                (
                    "Direct cloud triage",
                    "Separate model adapter; no native tracing initialized",
                    "Not the Agent Service execution path",
                ),
                (
                    "Foundry Local / Ollama",
                    "Already-running compatible endpoint; locality must be checked",
                    "No provider comparison is claimed here",
                ),
                (
                    "Aggregate AI review",
                    "Allowlisted totals; separately approved cloud use",
                    "Not row-level assignment inference",
                ),
                (
                    "Human workflow",
                    "Local request/resume or spreadsheet review",
                    "Private manual hand-off, not automated source updates",
                ),
                (
                    "Analyst agent",
                    "Separate optional approved file-upload demonstration",
                    "Not required for standard reports",
                ),
                (
                    "Gateway / Fabric / managed approvals",
                    "Future design alternatives; separate authorization",
                    "Not implemented by this architecture atlas",
                ),
            ],
            "Supported patterns versus proposed alternatives",
        )
        trust = (
            '<div class="grid"><div class="card"><h3>Local and private</h3><p>Exports, rules overlays, reverse-token mappings, '
            "reports, evaluation and reviewer decisions. The engine is deterministic and network-free.</p></div>"
            '<div class="card"><h3>Optional cloud boundary</h3><p>Only approved limited evidence goes to inference. '
            "Infrastructure permission does not approve data transfer. The tool-free agent has no source-system connectors.</p></div>"
            '<div class="card"><h3>Telemetry distinction</h3><p>Engine: none. Direct triage: no tracing initialization. '
            "Agent Service: required custom metadata spans. Aggregate review: opt-in status logging. "
            "Ingestion does not certify native trace-tree correlation.</p></div></div>"
            "<h3>Adoption gates</h3><ol><li>Approve baseline interpretation and review ownership.</li>"
            "<li>Optionally execute an agreed extended one-time historical exercise.</li>"
            "<li>Evaluate workload, value and independently reviewed outcomes.</li>"
            "<li>Separately design recurring deltas, hosting, identity, retention and operational support.</li></ol>"
            "<p>Complete new/modified-only processing, scheduled jobs and automatic ticket creation are not implemented.</p>"
        )
        return [
            ("overview", "POV overview", overview),
            ("architecture", "Architecture and workflows", _diagram_panel(diagrams)),
            ("patterns", "Patterns and alternatives", patterns),
            ("trust", "Trust and adoption", trust),
            ("hybrid", "Historical hybrid", hybrid),
            ("decisions", "Interpretation and decisions", decision_content),
            ("evidence", "Run evidence", evidence),
        ]
    pairs = _table(
        ("ALM field", "CMDB field"),
        [
            ("ci.name", "name"),
            ("assigned_to", "assigned_to"),
            ("install_status", "install_status"),
            ("substatus", "asset.substatus"),
        ],
        "Exact four mismatch comparisons for matching normalized serials",
    )
    outcomes = (
        '<h3>Assignment outcomes</h3><div data-counts="assignment_flags" class="table-wrap card"></div>'
        "<p>VALIDATED means all available recorded logins matched their corresponding assignment; "
        "not continuous use, every-period evidence or certified ownership. Shared/admin logins and "
        "technician activity remain explicit human-review context.</p>"
        '<h3>Status outcomes</h3><div data-counts="status_flags" class="table-wrap card"></div>'
        '<div id="pairs" class="table-wrap card"></div>'
        "<p>Final-export presence is discovery evidence, not proof of current activity. Last Active "
        "and export filters still require interpretation. NO ACTION does not certify lifecycle correctness. "
        "Inspect the effective mode in Interpretation and decisions; historical any-snapshot mode remains available.</p>"
        '<div id="transitions" class="table-wrap card"></div>'
        + pairs
        + "<p>If all four pairs match, omit the record. Any difference is reported. Trim whitespace and "
        "ignore case; no semantic equivalence mapping is invented. Resolved historical mismatches are omitted. "
        "ALM-only and CMDB-only relationship gaps are separate views.</p>"
    )
    examples = [
        (
            "Independent fields",
            "SYNTHETIC: final discovery present; ALM In Use / blank substatus. Status check OK, Substatus check MISMATCH: REVIEW. Do not infer the record owner.",
        ),
        (
            "Retirement transition",
            "SYNTHETIC: discovery in an earlier period, final ALM Retired / Disposed, absent from final discovery. Under final-snapshot mode and an explicit no-action pair: NO ACTION. Earlier discovery is not final activity.",
        ),
        (
            "Retired and discovered",
            "SYNTHETIC: final ALM Retired / Disposed and present in final discovery. With Retired configured high-priority: REVIEW - HIGH. Examine Last Active and lifecycle timing; export presence is not proof of active use.",
        ),
        (
            "Unlisted undiscovered",
            "SYNTHETIC: final ALM In Stock / Available, absent from discovery, no explicit no-action pair. Conservative review mode: REVIEW. Historical no_action mode does not certify correctness.",
        ),
        (
            "Technician login",
            "SYNTHETIC: assigned user U001, observed U002 during repair. Surface the difference for human interpretation. Neither a model nor a two-source majority proves ownership.",
        ),
        (
            "Four-pair mismatch",
            "SYNTHETIC: matching serial, name/status/substatus equal, assigned_to differs. Include one mismatch row identifying assigned_to; all four equal would be excluded.",
        ),
    ]
    worked = (
        "<p>Illustrations only: synthetic identifiers and scenarios, not selected customer rows or "
        'additional measured results. Status examples name their required configuration.</p><div class="controls">'
        + "".join(
            f'<button data-example="{html.escape(text, quote=True)}" aria-pressed="false">{html.escape(label)}</button>'
            for label, text in examples
        )
        + '</div><div class="card" id="example-text" aria-live="polite">Choose a worked example.</div>'
    )
    guides = (
        _table(
            ("Workbook / sheet", "How to use it"),
            [
                (
                    "Standard / 0_Spec_Check",
                    "Confirm structural PASS; this does not prove accuracy",
                ),
                (
                    "Standard / Reports 1, 2, 3",
                    "Use the fixed leading source columns, flags and reasons",
                ),
                (
                    "Standard / supporting and DQ sheets",
                    "Inspect multi-device users, relationship gaps and input quality",
                ),
                (
                    "Standard / 4_Proposed_Assignments",
                    "Suggestions only; verify the latest actual ALM assignment",
                ),
                ("Review companion", "Plain-language dashboard and action list; findings overlap"),
                (
                    "Historical hybrid workbook / CSV",
                    "Advisory action, guardrail and blank human decision",
                ),
            ],
            "Workbook navigation",
        )
        + '<div class="controls"><label for="flags-select">Flag decoder</label><select id="flags-select">'
        '<option value="assignment_flags">Assignment</option><option value="status_flags">Status</option></select></div>'
        '<div id="flag-table" class="table-wrap"></div>'
        "<details><summary>What the flag families mean</summary><ul>"
        "<li>REVIEW / DISCREPANCY: compare source evidence and explain the exception.</li>"
        "<li>REVIEW - HIGH: prioritized discovery/lifecycle conflict, not a proven correction.</li>"
        "<li>MANUAL VERIFY: expected status without discovery evidence under the selected time basis.</li>"
        "<li>SHARED LOGIN / NOT OBSERVED: insufficient personal-ownership evidence.</li>"
        "<li>VALIDATED / OK / NO ACTION: scoped rule outcomes, not ownership or policy certifications.</li>"
        "</ul></details>"
    )
    return [
        ("overview", "Results in 60 seconds", overview),
        ("reports", "Reports and reconciliation", outcomes),
        ("workbooks", "Workbook and flag guide", guides),
        ("examples", "Worked examples", worked),
        ("architecture", "Engine and workflows", _diagram_panel(diagrams)),
        ("hybrid", "Completed historical hybrid", hybrid),
        ("decisions", "Interpretation and decisions", decision_content),
        ("evidence", "Evidence and limitations", evidence),
    ]


def render_html(
    metrics: PresentationMetrics,
    diagrams: list[tuple[str, str, str]],
    *,
    architecture: bool,
    decisions: str = "",
) -> str:
    title = (
        "Asset Integrity - Architecture and Workflows"
        if architecture
        else "Asset Validation - Results Explained"
    )
    sections = _sections(metrics, diagrams, architecture, decisions)
    encoded = base64.b64encode(ATLAS.read_bytes()).decode()
    payload = json.dumps(metrics, ensure_ascii=True).replace("<", "\\u003c")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{title}</title><style>{CSS}</style></head><body>"
        f"<header><div><strong>{title}</strong><small>Private run-derived readout | {html.escape(str(metrics['run_id']))}</small></div>"
        '<span class="badge">Review edition - not acceptance</span><div class="actions">'
        '<button id="theme" aria-pressed="false">Light theme</button><button id="print">Print / PDF</button>'
        f'<a download="review-architecture.drawio" href="data:application/xml;base64,{encoded}">Download editable draw.io</a></div></header>'
        '<div class="shell"><nav aria-label="Presentation sections">'
        + "".join(
            f'<a href="#{key}">{i}. {html.escape(label)}</a>'
            for i, (key, label, _) in enumerate(sections, 1)
        )
        + "</nav><main>"
        + "".join(
            f'<section id="{key}"><h1>{html.escape(label)}</h1>{body}</section>'
            for key, label, body in sections
        )
        + '</main></div><noscript><p class="notice">JavaScript is disabled. Read the static sections and diagrams; dynamic count tables require JavaScript.</p></noscript>'
        + f'<script type="application/json" id="run-data">{payload}</script><script>{JS}</script></body></html>\n'
    )


def build_presentations(
    run: Path,
    out: Path,
    *,
    baseline: Path | None = None,
    hybrid: Path | None = None,
    decision_record: Path | None = None,
) -> list[Path]:
    metrics = load_metrics(run, baseline, hybrid)
    diagrams = render_diagrams()
    decisions = decision_record.read_text() if decision_record else ""
    names = ("Asset_Integrity_Architecture.html", "Asset_Validation_Results_Explained.html")
    if out.exists() and any((out / name).exists() for name in names):
        raise FileExistsError(
            "Use a new presentation directory; existing HTMLs are not overwritten."
        )
    out.mkdir(parents=True, exist_ok=True)
    outputs = []
    for architecture, name in zip((True, False), names, strict=True):
        path = out / name
        path.write_text(
            render_html(metrics, diagrams, architecture=architecture, decisions=decisions)
        )
        outputs.append(path)
    return outputs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--baseline-run", type=Path)
    ap.add_argument("--hybrid-run", type=Path)
    ap.add_argument("--decision-record", type=Path)
    ap.add_argument("--export-previews", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.export_previews:
            for atlas, prefix in ((ATLAS, "review"), (REFERENCE_ATLAS, "reference")):
                for key, _, svg in render_diagrams(atlas):
                    path = ROOT / f"docs/diagrams/previews/{prefix}-{key}.svg"
                    path.write_text(svg + "\n")
                    print(path)
        else:
            if args.run_dir is None or args.out is None:
                ap.error("--run-dir and --out are required unless --export-previews is used.")
            for path in build_presentations(
                args.run_dir,
                args.out,
                baseline=args.baseline_run,
                hybrid=args.hybrid_run,
                decision_record=args.decision_record,
            ):
                print(path)
    except (OSError, ValueError, ET.ParseError, KeyError) as exc:
        LOG.error("Presentation generation failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
