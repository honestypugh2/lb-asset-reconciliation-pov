"""Link every HTML in a private run to a self-contained source/result provenance map.

Run after generating readouts: python -m scripts.link_readouts --run-dir output/<run>
"""

from __future__ import annotations

import argparse
import hashlib
import html
import re
from pathlib import Path

from lbrecon.artifacts import load_run

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/honestypugh2/lb-asset-reconciliation-pov"
MAP_NAME = "Source_Results_Map.html"
MARKER = "<!-- source-results-map -->"


def build_map(run: Path) -> Path:
    manifest, reports = load_run(run)
    source_paths = sorted(
        set((ROOT / "foundry").glob("*.py"))
        | {
            ROOT / path
            for path in (
                "src/lbrecon/cli.py",
                "src/lbrecon/io.py",
                "src/lbrecon/reports.py",
                "src/lbrecon/spec.py",
                "src/lbrecon/review_edition.py",
                "src/lbrecon/artifacts.py",
                "scripts/render_presentations.py",
                "scripts/link_readouts.py",
                "scripts/combine_readouts.py",
                "workflows/review_workflow.py",
                "infra/main.bicep",
            )
        }
    )
    sources = []
    for path in source_paths:
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        sources.append(
            f'<details id="{html.escape(path.stem)}"><summary>{html.escape(relative)}</summary>'
            f'<p><a href="{REPO}/blob/main/{relative}">Repository source</a> | '
            f"Snapshot SHA-256: <code>{digest}</code></p>"
            f"<pre><code>{html.escape(text)}</code></pre></details>"
        )
    rows = "".join(
        f'<tr><td><a href="csv/{name}.csv">{html.escape(name)}</a></td><td>{len(frame):,}</td>'
        f'<td><a href="{REPO}/blob/main/src/lbrecon/reports.py">report builders</a> / '
        f'<a href="{REPO}/blob/main/src/lbrecon/spec.py">fixed contract</a></td></tr>'
        for name, frame in reports.items()
    )
    execution = [
        (
            "Policy-agent inference",
            "foundry/agent_hybrid.py + policy_triage.py",
            "Primary Foundry path. Only an original saved triage manifest/results proves execution; this map does not invoke it.",
        ),
        (
            "Agent evaluations",
            "foundry/evaluate_agent.py",
            "Local, managed Foundry, explicit fallback, both. Adapter implemented/tested; no completed live managed run inferred.",
        ),
        (
            "Engine evaluation",
            "foundry/evaluate.py",
            "Local reviewed-answer scorer. Requires independent labels; not agent decision scoring.",
        ),
        (
            "Direct-provider alternatives",
            "foundry/triage.py + llm.py",
            "Separate baseline/provider experiment; a policy-agent run does not mean these providers also ran.",
        ),
        (
            "Provider comparison",
            "foundry/compare_providers.py",
            "Requires comparable saved experiments. Agreement is not accuracy.",
        ),
        (
            "Summary / aggregate review",
            "foundry/summarize.py + ai_review.py",
            "Separate aggregate-only model calls. No execution claim without their own completed output.",
        ),
        (
            "Code Interpreter example",
            "foundry/analyst_agent.py",
            "Retained and tested source example; NOT the existing policy agent. Not used in these historical results.",
        ),
        (
            "Shared infrastructure",
            "foundry/settings.py + hybrid_telemetry.py + telemetry.py",
            "Private configuration, primary runner spans and aggregate-review telemetry helper. Native trace trees require separate proof.",
        ),
    ]
    usage = "".join(
        f"<tr><td>{html.escape(title)}</td><td>{html.escape(code)}</td><td>{html.escape(status)}</td></tr>"
        for title, code, status in execution
    )
    readouts = "".join(
        f'<li><a href="{html.escape(path.relative_to(run).as_posix())}">{html.escape(path.relative_to(run).as_posix())}</a></li>'
        for path in sorted(run.rglob("*.html"))
        if path.name != MAP_NAME
    )
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Presentation to code to results</title><style>"
        "body{font:16px/1.6 system-ui;margin:0 auto;padding:1.5rem;max-width:1200px;color:#172b4d}"
        "table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.6rem;border-bottom:1px solid #ccc;vertical-align:top}"
        "pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6fa;padding:1rem;font-size:.8rem}"
        "code,a{overflow-wrap:anywhere}details{border:1px solid #ccc;padding:1rem;margin:1rem 0}"
        ".table{overflow:auto}summary{cursor:pointer;font-weight:bold}</style></head><body>"
        f"<h1>Presentation - source code - final results</h1><p>Run: <strong>{html.escape(manifest.run_id)}</strong>.</p>"
        "<p><strong>Rules decide. Foundry assists. People verify.</strong> The overall solution is hybrid. "
        "Only the rules-engine component and offline readouts are network-free; approved Foundry "
        "inference and managed evaluation communicate with cloud services.</p>"
        "<p>This map embeds the exact local source snapshot used to prepare this hand-off, with hashes. "
        "It is not proof that every module executed, or that historical runs used every line of the current source. "
        "Repository links target main and may differ or be unavailable until reviewed changes are pushed. "
        "Use the embedded snapshot for this hand-off and original run manifests for historical execution lineage.</p>"
        "<h2>Readouts</h2><ul>" + readouts + "</ul>"
        '<h2>Final deterministic results</h2><p><a href="run_manifest.json">Run manifest</a>; '
        "CSV links below contain private records. Counts are validated against the manifest and specification.</p>"
        '<div class="table"><table><tr><th>Report</th><th>Rows</th><th>Source / contract</th></tr>'
        + rows
        + "</table></div><h2>Foundry component execution boundaries</h2>"
        "<p>No new inference, uploads or deployment is performed by generating this map.</p>"
        '<div class="table"><table><tr><th>Stage</th><th>Source</th><th>Execution status / evidence required</th></tr>'
        + usage
        + "</table></div><h2>Exact source snapshot</h2>"
        + "".join(sources)
        + "</body></html>"
    )
    result = run / MAP_NAME
    result.write_text(document, encoding="utf-8")
    for path in run.rglob("*.html"):
        if path == result:
            continue
        text = path.read_text(encoding="utf-8")
        text = re.sub(
            r"<!-- source-results-map -->.*?<!-- /source-results-map -->", "", text, flags=re.S
        )
        depth = len(path.relative_to(run).parts) - 1
        href = "../" * depth + MAP_NAME
        addition = (
            MARKER + '<aside style="position:fixed;left:8px;bottom:8px;z-index:9998;'
            'padding:8px;background:#102b46;border-radius:6px;max-width:45vw;font:12px system-ui">'
            f'<a style="color:white" href="{href}" target="_blank" rel="noopener">'
            "Source code + final results</a></aside><!-- /source-results-map -->"
        )
        closing = "</body>" if "</body>" in text else "</html>"
        if closing not in text:
            raise ValueError(f"Readout has no closing document tag: {path.name}")
        path.write_text(text.replace(closing, addition + closing), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    args = parser.parse_args()
    print(build_map(args.run_dir))


if __name__ == "__main__":
    main()
