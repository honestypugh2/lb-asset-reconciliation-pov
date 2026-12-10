"""Private presentation metrics and editable architecture exports use synthetic runs."""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest

from builders import a_row, c_row, s_row, write_snapshot_folder
from lbrecon.cli import main
from render_presentations import build_presentations, load_metrics, render_diagrams

pytestmark = pytest.mark.unit


@pytest.fixture
def presentation_run(tmp_path: Path) -> Path:
    for day in (1, 2, 3):
        write_snapshot_folder(
            tmp_path / "raw",
            f"2026-01-0{day}",
            [a_row("SYN1", "Test User (synthetic1)")],
            [c_row("SYN1", "Test User (synthetic2)")],
            [s_row("SYN1", "synthetic2")],
        )
    assert (
        main(
            [
                "--data",
                str(tmp_path / "raw"),
                "--out",
                str(tmp_path / "output"),
                "--run-id",
                "synthetic",
                "--no-overlay",
            ]
        )
        == 0
    )
    return tmp_path / "output/synthetic"


def test_presentations_use_verified_metrics_and_preserve_existing_output(
    presentation_run: Path, tmp_path: Path
) -> None:
    decision_record = tmp_path / "decisions.md"
    decision_record.write_text("Provisional review. <script>not executable</script>")
    before = {p: p.read_bytes() for p in presentation_run.rglob("*") if p.is_file()}
    out = tmp_path / "presentations"
    paths = build_presentations(presentation_run, out, decision_record=decision_record)
    assert len(paths) == 2
    for path in paths:
        content = path.read_text()
        assert "&lt;script&gt;not executable&lt;/script&gt;" in content
        assert 'id="workflow"' in content and "Download editable draw.io" in content
        assert '"1_User_Assignment": 1' in content
        assert "No verified hybrid run supplied" in content
        assert 'src="http' not in content and 'href="http' not in content
    assert all(p.read_bytes() == value for p, value in before.items())
    with pytest.raises(FileExistsError, match="not overwritten"):
        build_presentations(presentation_run, out)


def test_source_map_links_nested_readouts_and_embeds_exact_code(presentation_run: Path) -> None:
    from scripts.link_readouts import build_map

    readout = presentation_run / "nested/readout.html"
    readout.parent.mkdir()
    original = "<html><body><h1>synthetic</h1></body></html>"
    readout.write_text(original)
    result = build_map(presentation_run)
    source_map = result.read_text()
    assert "foundry/evaluate_agent.py" in source_map
    assert "Snapshot SHA-256" in source_map and "Not used in these historical results" in source_map
    assert 'href="../Source_Results_Map.html"' in readout.read_text()
    build_map(presentation_run)
    assert readout.read_text().count("<!-- source-results-map -->") == 1


def test_combined_readout_retains_architecture_shell_and_internalizes_html_links(
    tmp_path: Path,
) -> None:
    from scripts.combine_readouts import build_combined

    templates = tmp_path / "templates"
    templates.mkdir()
    architecture = templates / "architecture.html"
    original_script = '<script>const link = `<a href="${source.url}">Source</a>`;</script>'
    architecture.write_text(
        "<html><head><title>Original</title><style>:root{--acc:blue}</style></head>"
        '<body><nav id="nav"></nav><a href="../csv/results.csv">CSV</a>'
        '<div class="stage" id="stage">'
        '<section class="view" id="v-mission">Original architecture</section>'
        '</div><aside id="insp"></aside><section id="final-verification-update">'
        '<a href="foundry.html">Guide</a></section>' + original_script + "</body></html>"
    )
    results = tmp_path / "results.html"
    data = {"reports": {"1_User_Assignment": 1}, "status_note": "Synthetic status"}
    variables = {"REPORTS": [], "FLAGS": {}, "SHEETS": {}, "EXAMPLES": []}
    results.write_text(
        '<script id="run-data" type="application/json">'
        + json.dumps(data)
        + "</script>"
        + "".join(f"var {key}={json.dumps(value)};\n" for key, value in variables.items())
    )
    guide = tmp_path / "foundry.html"
    guide.write_text(
        "".join(
            f'<section id="{key}"><h2>{key}</h2><p>Verified &amp; bounded</p>'
            '<a href="#prompt">Prompt</a></section>'
            for key in ("evidence", "interpretation", "flow", "guide", "prompt", "schema", "next")
        )
    )
    sources = tmp_path / "map.html"
    sources.write_text(
        "<html><body><h2>Readouts</h2><ul><li>Old pages</li></ul>"
        "<h2>Code</h2><pre>&lt;script&gt;plain source&lt;/script&gt;"
        "reference design and actual capability status</pre></body></html>"
    )
    output = tmp_path / "complete.html"
    inputs = {path: path.read_bytes() for path in (architecture, results, guide, sources)}
    build_combined(architecture, results, guide, sources, output)
    content = output.read_text()
    assert ":root{--acc:blue}" in content and "Original architecture" in content
    assert original_script in content
    assert 'id="v-foundry"' in content and 'id="v-results"' in content
    assert 'id="foundry-prompt"' in content and 'href="#foundry-prompt"' in content
    assert 'href="#v-foundry"' in content and 'href="foundry.html"' not in content
    assert "&lt;script&gt;plain source&lt;/script&gt;" in content
    assert "reference design and actual capability status" in content
    assert "Old pages" not in content and "<iframe" not in content
    assert 'href="csv/results.csv"' in content
    assert "LBRECON_ALM_FILE=assets*.csv" in content
    assert all(path.read_bytes() == value for path, value in inputs.items())
    assert output.with_suffix(".provenance.json").is_file()
    with pytest.raises(FileExistsError, match="not overwritten"):
        build_combined(architecture, results, guide, sources, output)


@pytest.mark.parametrize("report", ["2_Status", "4_Proposed_Assignments"])
def test_metrics_reject_report_tampering(presentation_run: Path, report: str) -> None:
    path = presentation_run / f"csv/{report}.csv"
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    pd.concat([frame, frame], ignore_index=True).to_csv(path, index=False)
    with pytest.raises(ValueError, match="Row count mismatch"):
        load_metrics(presentation_run)


def test_historical_hybrid_is_verified_not_relabelled(presentation_run: Path) -> None:
    hybrid = presentation_run / "triage/synthetic"
    hybrid.mkdir(parents=True)
    report_path = presentation_run / "csv/1_User_Assignment.csv"
    report = pd.read_csv(report_path, dtype=str)
    csv = hybrid / "triage_results.csv"
    pd.DataFrame(
        [
            {
                "serial_number": "SYN1",
                "engine_flag": report.iloc[0].review_flag,
                "ai_action": "SEND_TO_REVIEWER",
                "outcome": "completed",
            }
        ]
    ).to_csv(csv, index=False)
    manifest = {
        "results_sha256": hashlib.sha256(csv.read_bytes()).hexdigest(),
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "rows": 1,
        "action_counts": {"SEND_TO_REVIEWER": 1},
        "outcome_counts": {"completed": 1},
        "run_id": "synthetic-inference",
        "prompt_version": "synthetic-prompt",
        "calls": [],
    }
    (hybrid / "triage_manifest.json").write_text(json.dumps(manifest))
    data = load_metrics(presentation_run, hybrid=hybrid)
    assert data["hybrid"] is not None
    assert data["hybrid"]["new_inference"] is False
    assert data["hybrid"]["policy_context_revalidated"] is False
    assert data["hybrid"]["source_run_id"] == "synthetic"
    assert data["hybrid"]["metadata_ingestion_verified"] is False
    proof = {
        "ingestion_verified": True,
        "matches_local_manifest": True,
        "run_id": "synthetic-inference",
        "rows": 1,
        "failed_batch_spans": 0,
        "batch_spans": 0,
        "completion_spans": 1,
    }
    proof_path = hybrid / "telemetry_verification.json"
    proof_path.write_text(json.dumps(proof))
    verified = load_metrics(presentation_run, hybrid=hybrid)["hybrid"]
    assert verified is not None and verified["metadata_ingestion_verified"] is True
    proof["run_id"] = "different-inference"
    proof_path.write_text(json.dumps(proof))
    with pytest.raises(ValueError, match="Telemetry proof"):
        load_metrics(presentation_run, hybrid=hybrid)
    proof_path.unlink()
    csv.write_text(csv.read_text() + "\n")
    with pytest.raises(ValueError, match="hash differs"):
        load_metrics(presentation_run, hybrid=hybrid)


def test_drawio_previews_have_selectable_components_and_no_external_images() -> None:
    diagrams = render_diagrams()
    assert len(diagrams) == 4
    for _, _, svg in diagrams:
        assert 'class="diagram-node"' in svg
        assert 'role="button" tabindex="0"' in svg
        assert "data-detail=" in svg
        assert "<image" not in svg and "<foreignObject" not in svg


def test_drawio_entity_declarations_are_rejected(tmp_path: Path) -> None:
    atlas = tmp_path / "unsafe.drawio"
    atlas.write_text('<!DOCTYPE mxfile [<!ENTITY x "unsafe">]><mxfile/>')
    with pytest.raises(ValueError, match="declarations"):
        render_diagrams(atlas)


def test_drawio_lane_background_is_behind_edges_and_not_an_interactive_step(
    tmp_path: Path,
) -> None:
    atlas = tmp_path / "lanes.drawio"
    atlas.write_text(
        '<mxfile><diagram id="lane" name="Lane"><mxGraphModel><root>'
        '<mxCell id="group" vertex="1" value="Approved exports" '
        'style="selectable=0;fillColor=#e7effe;"><mxGeometry x="0" y="0" width="600" height="800"/></mxCell>'
        '<mxCell id="one" vertex="1" value="CSV" tooltip="Read only">'
        '<mxGeometry x="30" y="100" width="200" height="100"/></mxCell>'
        '<mxCell id="two" vertex="1" value="Engine" tooltip="Offline">'
        '<mxGeometry x="300" y="100" width="200" height="100"/></mxCell>'
        '<mxCell id="link" edge="1" source="one" target="two"/>'
        "</root></mxGraphModel></diagram></mxfile>"
    )
    _, _, svg = render_diagrams(atlas)[0]
    root = ET.fromstring(svg)
    ns = {"s": "http://www.w3.org/2000/svg"}
    assert len(root.findall(".//s:g[@class='diagram-node']", ns)) == 2
    assert svg.index('fill="#e7effe"') < svg.index("<polyline") < svg.index('data-node="one"')
    assert "Approved exports" in svg and 'data-node="group"' not in svg
