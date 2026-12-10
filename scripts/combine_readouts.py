"""Consolidate private readouts inside an existing interactive architecture shell."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


def inner(document: str, tag: str, element_id: str | None = None) -> str:
    """Extract a balanced generated element without reserializing the original layout."""
    for opening in re.finditer(rf"<{tag}\b[^>]*>", document, re.IGNORECASE):
        if element_id is not None and not re.search(
            rf'\bid=["\']{re.escape(element_id)}["\']', opening[0]
        ):
            continue
        depth = 1
        for token in re.finditer(rf"</?{tag}\b[^>]*>", document[opening.end() :], re.IGNORECASE):
            depth += -1 if token[0].startswith("</") else 1
            if depth == 0:
                return document[opening.end() : opening.end() + token.start()]
        raise ValueError(f"Unclosed {tag} element: {element_id}")
    raise ValueError(f"Missing {tag} element: {element_id}")


def variable(document: str, name: str) -> object:
    match = re.search(rf"var {re.escape(name)}=([^\n]*?);(?=\n| var )", document)
    if match is None:
        raise ValueError(f"Results template lacks structured {name} content")
    return json.loads(match[1])


def table(headers: list[str], rows: list[list[object]]) -> str:
    return (
        '<div class="combined-table"><table><thead><tr>'
        + "".join(f"<th>{html.escape(value)}</th>" for value in headers)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in row) + "</tr>"
            for row in rows
        )
        + "</tbody></table></div>"
    )


def relocate(fragment: str, source: Path, destination: Path) -> str:
    def replace(match: re.Match[str]) -> str:
        href = html.unescape(match[2])
        target = urlsplit(href)
        if target.scheme or target.netloc or not target.path:
            return match[0]
        path = (source.parent / unquote(target.path)).resolve()
        if path.suffix.lower() == ".html":
            name = path.name.lower()
            section = (
                "provenance"
                if "map" in name
                else "foundry"
                if "foundry" in name
                else "arch"
                if "architecture" in name
                else "results"
            )
            result = "#v-" + section
        else:
            if not path.is_relative_to(destination.parent.resolve()):
                raise ValueError(f"Readout link leaves the output folder: {href}")
            result = path.relative_to(destination.parent.resolve()).as_posix()
            if target.fragment:
                result += "#" + target.fragment
        return f"{match[1]}{html.escape(result, quote=True)}{match[3]}"

    chunks = re.split(
        r"(<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>)",
        fragment,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for index in range(0, len(chunks), 2):
        chunks[index] = re.sub(r"""(\bhref=["'])(.*?)(["'])""", replace, chunks[index])
    return "".join(chunks)


def namespace(fragment: str, prefix: str) -> str:
    ids = re.findall(r'\bid="([^"]+)"', fragment)
    for name in sorted(ids, key=len, reverse=True):
        fragment = fragment.replace(f'id="{name}"', f'id="{prefix}{name}"')
        fragment = fragment.replace(f'href="#{name}"', f'href="#{prefix}{name}"')
        fragment = fragment.replace(
            f'aria-labelledby="{name}"', f'aria-labelledby="{prefix}{name}"'
        )
    return fragment


def build_combined(
    architecture: Path, results: Path, walkthrough: Path, source_map: Path, output: Path
) -> Path:
    if output.exists():
        raise FileExistsError(f"Existing combined readout is not overwritten: {output}")
    originals = [architecture, results, walkthrough, source_map]
    documents = [path.read_text(encoding="utf-8") for path in originals]
    shell, result_doc, guide_doc, map_doc = documents
    for token in ('<nav id="nav">', '<div class="stage" id="stage">', '</div><aside id="insp">'):
        if shell.count(token) != 1:
            raise ValueError(f"Architecture shell must contain exactly one {token}")
    sections: list[tuple[str, str, str]] = []
    result_data = json.loads(inner(result_doc, "script", "run-data"))
    report_rows = [[name, count] for name, count in result_data["reports"].items()]
    reports = table(["Report", "Rows (not additive unique-device totals)"], report_rows)
    reports += (
        '<div class="card"><h3>How to interpret these results</h3>'
        "<p>The same historical export snapshots underpin the rules and current-policy "
        "advisory inference. Report families overlap; counts are not additive unique devices. "
        "Rule matches do not certify ownership or current activity.</p><p>"
        + html.escape(result_data["status_note"])
        + "</p></div>"
    )
    report_guides = variable(result_doc, "REPORTS")
    if not isinstance(report_guides, list):
        raise ValueError("REPORTS must be a list")
    for report in report_guides:
        reports += (
            '<div class="card"><h3>'
            + html.escape(report["t"])
            + "</h3><p>"
            + html.escape(report["q"])
            + "</p><p>"
            + html.escape(report["rule"])
            + "</p>"
            + table(
                ["Outcome", "Count"],
                [
                    [
                        str(row[0]).replace(
                            "Selected historical hybrid exceptions",
                            "Selected current-policy agent exceptions",
                        ),
                        row[1],
                    ]
                    for row in report["ans"]
                ],
            )
            + "</div>"
        )
    flags = variable(result_doc, "FLAGS")
    if not isinstance(flags, dict):
        raise ValueError("FLAGS must be an object")
    for name, group in flags.items():
        reports += (
            '<details class="card"><summary>'
            + html.escape(name)
            + " flag decoder</summary>"
            + table(
                ["Flag", "Count", "Disposition", "Meaning", "Reviewer action", "Evidence boundary"],
                group["rows"],
            )
            + "</details>"
        )
    sections.append(("results", "Results and flag decoder", reports))
    workbook_guide = ""
    sheets = variable(result_doc, "SHEETS")
    if not isinstance(sheets, dict):
        raise ValueError("SHEETS must be an object")
    for name, rows in sheets.items():
        workbook_guide += (
            '<details class="card"><summary>'
            + html.escape(name.title())
            + " workbook guide</summary>"
            + table(["Sheet", "Type", "How to use it"], rows)
            + "</details>"
        )
    examples = variable(result_doc, "EXAMPLES")
    if not isinstance(examples, list):
        raise ValueError("EXAMPLES must be a list")
    for example in examples:
        workbook_guide += (
            '<div class="card"><h3>'
            + html.escape(example["t"])
            + "</h3><p>"
            + html.escape(example["k"])
            + "</p>"
            + table(["Field", "Value"], [row[:2] for row in example["cells"]])
            + "<ol>"
            + "".join("<li>" + html.escape(step) + "</li>" for step in example["walk"])
            + "</ol></div>"
        )
    sections.append(("workbooks", "Workbook guide and examples", workbook_guide))
    guide_sections = {
        key: inner(guide_doc, "section", key)
        for key in ("evidence", "interpretation", "flow", "guide", "prompt", "schema", "next")
    }
    foundry = "".join(
        f'<div class="card" id="{key}">' + guide_sections[key] + "</div>"
        for key in ("evidence", "interpretation", "flow", "guide", "prompt", "schema")
    )
    foundry = namespace(relocate(foundry, walkthrough, output), "foundry-")
    foundry += (
        '<div class="card"><h3>Reusable input-file configuration</h3>'
        "<p>The CLI selects each source by role rather than a customer filename. "
        "Set filename-only CSV patterns in a private, ignored .env file:</p>"
        "<pre>LBRECON_ALM_FILE=assets*.csv\n"
        "LBRECON_CMDB_FILE=configuration_items*.csv\n"
        "LBRECON_DISCOVERY_FILE=discovery*.csv</pre>"
        "<p>Use <code>lbrecon --env-file .env --data data/raw</code>. Process variables "
        "override the env file. Each snapshot must have exactly one distinct matching "
        "CSV per source; required column contracts remain unchanged. This does not rename "
        "exports, modify policy, or supply Foundry credentials. Library callers can pass "
        "<code>InputFiles</code> explicitly without reading ambient environment settings.</p></div>"
    )
    sections.append(("foundry", "Foundry: complete walkthrough", foundry))
    evaluation = namespace(
        relocate('<div id="next">' + guide_sections["next"] + "</div>", walkthrough, output),
        "evaluation-",
    )
    sections.append(
        (
            "evaluations",
            "Evaluations and remaining gates",
            '<div class="card">' + evaluation + "</div>",
        )
    )
    verification = inner(shell, "section", "final-verification-update")
    shell = re.sub(r'<section id="final-verification-update".*?</section>', "", shell, flags=re.S)
    sections.append(
        (
            "verification",
            "Run verification and deliverables",
            '<div class="card">' + relocate(verification, architecture, output) + "</div>",
        )
    )
    sources = inner(map_doc, "body")
    sources = re.sub(r"<h2>Readouts</h2>.*?(?=<h2>)", "", sources, count=1, flags=re.S)
    sources = re.sub(
        r'<section id="final-verification-update".*?</section>', "", sources, flags=re.S
    )
    sources = namespace(relocate(sources, source_map, output), "source-")
    sections.append(
        (
            "provenance",
            "Source code and report crosswalk",
            '<div class="card">' + sources + "</div>",
        )
    )
    for marker in ("source-results-map",):
        shell = re.sub(rf"<!-- {marker} -->.*?<!-- /{marker} -->", "", shell, flags=re.S)
    shell = re.sub(r'<a\b[^>]*class="foundry-walkthrough-link"[^>]*>.*?</a>', "", shell, flags=re.S)
    shell = relocate(shell, architecture, output)
    shell = shell.replace(
        "reference design and actual capability status",
        "single readout: architecture, verified results, Foundry and source evidence",
    )
    buttons = '<div class="grp">Results and implementation</div>' + "".join(
        f'<button data-v="{key}"><span class="n">{index}</span>{html.escape(title)}</button>'
        for index, (key, title, _) in enumerate(sections, 10)
    )
    shell = shell.replace("</nav>", buttons + "</nav>", 1)
    panels = "".join(
        f'<section class="view combined" id="v-{key}" aria-labelledby="h-{key}">'
        f'<h2 id="h-{key}">{html.escape(title)}</h2>{body}</section>'
        for key, title, body in sections
    )
    shell = shell.replace('</div><aside id="insp">', panels + '</div><aside id="insp">', 1)
    shell = re.sub(
        r"<title>.*?</title>",
        "<title>Asset reconciliation - complete architecture, results and Foundry guide</title>",
        shell,
        count=1,
    )
    styles = (
        "<style>.combined{line-height:1.6}.combined .card{margin:14px 0}"
        ".combined table{display:block;max-width:100%;overflow-x:auto;border-collapse:collapse}"
        ".combined th,.combined td{padding:9px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}"
        ".combined-table{max-width:100%;overflow:auto}.combined summary{cursor:pointer;font-weight:600}"
        ".combined code,.combined a{overflow-wrap:anywhere}.combined pre{white-space:pre-wrap;overflow-wrap:anywhere}"
        ".combined details{padding:14px}.combined h3{margin-top:16px}"
        "@media print{body{height:auto}.main,.main.noinsp{display:block}.stage{overflow:visible}"
        ".combined details>*{display:block}.combined-table{overflow:visible}}</style>"
    )
    shell = shell.replace("</head>", styles + "</head>", 1)
    navigation = """<script>(()=>{"use strict";
function reveal(){let id;try{id=decodeURIComponent(location.hash.slice(1))}catch(e){console.warn("Invalid section link",e);return}
const target=document.getElementById(id);if(!target)return;
const view=target.closest(".view");if(!view)return;
const button=[...document.querySelectorAll("nav button[data-v]")].find(b=>"v-"+b.dataset.v===view.id);
if(button)button.click();requestAnimationFrame(()=>target.scrollIntoView({block:"start"}))}
addEventListener("hashchange",reveal);reveal();
addEventListener("beforeprint",()=>document.querySelectorAll(".combined details").forEach(d=>{d.dataset.printOpen=d.open?"1":"0";d.open=true}));
addEventListener("afterprint",()=>document.querySelectorAll(".combined details").forEach(d=>{d.open=d.dataset.printOpen==="1"}));
})();</script>"""
    shell = shell.replace("</body>", navigation + "</body>", 1)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(shell, encoding="utf-8")
    provenance = {
        "output": output.name,
        "layout": "Original supplied architecture shell, CSS and runtime retained; added sections use the same shell.",
        "input_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in originals
        },
        "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "new_inference_or_evaluation": False,
    }
    output.with_suffix(".provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--walkthrough", type=Path, required=True)
    parser.add_argument("--source-map", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(
        build_combined(args.architecture, args.results, args.walkthrough, args.source_map, args.out)
    )


if __name__ == "__main__":
    main()
