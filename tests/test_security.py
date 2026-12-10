"""Security invariants: read-only engine, customer-neutral repository, guarded secrets."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from lbrecon.config import RulesConfig
from scan_public import scan

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[1]
GOOD_IGNORE = ".env\n.env.azure\nconfig/*.local.yaml\ndata/raw/**\noutput/**\nexpected/**\nengagement-notes/**\ndata/**/*.html\ndata/private/**\n"
GOOD_IGNORE += (
    ".env*\n!.env.example\nconfig/*.local.*\n"
    "project-authoring/**\nAGENTS.md\nCLAUDE.md\n.agents/**\n.copilot/**\n.claude/**\n"
    ".github/copilot-instructions.md\n.github/instructions/**\n.github/prompts/**\n"
    ".github/agents/**\n.github/skills/**\n"
)
FORBIDDEN_IN_ENGINE = {
    "requests", "httpx", "aiohttp", "urllib", "http", "socket", "smtplib", "ftplib", "azure", "openai", "pysnow",
}  # fmt: skip


def test_base_rules_hold_no_personal_ids(base_rules: RulesConfig) -> None:
    assert base_rules.users.multi_device_exceptions == []
    assert base_rules.known_assignment_rules == []


def test_engine_cannot_reach_the_network_or_source_systems() -> None:
    imported: set[str] = set()
    for py in (ROOT / "src" / "lbrecon").glob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(FORBIDDEN_IN_ENGINE), imported & FORBIDDEN_IN_ENGINE


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in {".gitignore": GOOD_IGNORE, **files}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


def test_scan_passes_on_a_clean_tree(tmp_path: Path) -> None:
    root = _tree(
        tmp_path, {"README.md": "Read-only reconciliation.\n", "tests/fixtures/sample.csv": "a,b\n"}
    )
    assert scan(root) == []


def test_scan_excludes_private_reference_and_engagement_files(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            "expected/reference.json": "contact someone@" + "example.gov\n",
            "engagement-notes/notes.md": "contact someone@" + "example.gov\n",
        },
    )
    assert scan(root) == []


def test_scan_rejects_private_files_if_included_by_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _tree(tmp_path, {"expected/reference.json": "{}"})
    monkeypatch.setattr("scan_public.candidate_files", lambda _: [root / "expected/reference.json"])
    assert [(f.path, f.rule) for f in scan(root)] == [
        ("expected/reference.json", "private reference fingerprint or engagement note")
    ]


def test_scan_flags_planted_problems(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            "config/rules.local.yaml": "users:\n  multi_device_exceptions: [zzperson1]\n",
            "docs/notes.md": "owner is zzperson1\ncontact someone@" + "example.gov\n",
            "export.csv": "serial,user\n",
            "settings.txt": "AccountKey=" + "A" * 30 + "\n",
        },
    )
    rules = {(f.path, f.rule) for f in scan(root)}
    assert ("docs/notes.md", "personal user id from the local overlay") in rules
    assert ("docs/notes.md", "customer e-mail address") in rules
    assert ("export.csv", "data file outside tests/fixtures") in rules
    assert ("settings.txt", "secret: storage account key") in rules
    assert not any(
        path.startswith("config/rules.local") for path, _ in rules
    )  # the overlay itself is ignored


def test_scan_requires_protective_gitignore(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
    assert {f.rule for f in scan(tmp_path)} >= {
        "must ignore .env",
        "must ignore config/*.local.yaml",
    }


@pytest.mark.parametrize("domain", ["example.gov", "agency.example.gov", "EXAMPLE.GOV"])
def test_scan_flags_customer_email_without_customer_specific_domain(
    tmp_path: Path, domain: str
) -> None:
    root = _tree(tmp_path, {"docs/notes.md": f"contact someone@{domain}\n"})
    assert [(f.path, f.rule) for f in scan(root)] == [("docs/notes.md", "customer e-mail address")]


def test_scan_allows_non_customer_example_email(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"docs/notes.md": "contact someone@example.com\n"})
    assert scan(root) == []


def test_this_repository_is_customer_neutral() -> None:
    assert [str(f) for f in scan(ROOT)] == []


def test_scan_rejects_customer_html_if_included_by_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _tree(tmp_path, {"data/review.html": "<p>Private device evidence</p>"})
    monkeypatch.setattr("scan_public.candidate_files", lambda _: [root / "data/review.html"])
    assert len(scan(root)) == 1


def test_cloud_environment_is_private_even_if_git_includes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _tree(tmp_path, {".env.azure": "PRIVATE_SETTING=synthetic\n"})
    assert scan(root) == []
    monkeypatch.setattr("scan_public.candidate_files", lambda _: [root / ".env.azure"])
    assert [(f.path, f.rule) for f in scan(root)] == [
        (".env.azure", "private environment configuration")
    ]


@pytest.mark.parametrize(
    "relative",
    [
        "AGENTS.md",
        "CLAUDE.md",
        "project-authoring/original-request.md",
        ".agents/skills/local/SKILL.md",
        ".copilot/session.md",
        ".claude/settings.json",
        ".github/copilot-instructions.md",
        ".github/instructions/authoring.instructions.md",
        ".github/prompts/create.prompt.md",
        ".github/agents/build.agent.md",
        ".github/skills/local/SKILL.md",
    ],
)
def test_authoring_files_are_excluded_and_rejected_if_git_tracks_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: str
) -> None:
    root = _tree(tmp_path, {relative: "Synthetic local authoring instructions\n"})
    assert scan(root) == []
    monkeypatch.setattr("scan_public.candidate_files", lambda _: [root / relative])
    assert [(f.path, f.rule) for f in scan(root)] == [
        (relative, "local authoring instructions or generation history")
    ]


def test_project_documentation_and_diagrams_remain_shareable(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            "docs/architecture.md": "# Read-only exported-evidence architecture\n",
            "docs/runbook.md": "# Operating the reconciliation engine\n",
            "docs/diagrams/system-architecture.drawio": "<mxfile><diagram/></mxfile>\n",
        },
    )
    assert scan(root) == []


@pytest.mark.parametrize(
    "relative",
    [
        "output/report_evidence.json",
        "data/raw/export.json",
        "data/truth/answers.json",
        ".azure/state.json",
        "config/rules.local.yaml",
        ".env.production",
        "private.json.gz",
        "private-review.html",
    ],
)
def test_scan_rejects_protected_paths_even_when_force_tracked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: str
) -> None:
    root = _tree(tmp_path, {relative: "{}"})
    monkeypatch.setattr("scan_public.candidate_files", lambda _: [root / relative])
    assert any(f.path == relative for f in scan(root))


def test_scan_checks_private_terms_and_non_reserved_email_domains(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            "config/sharing-deny.local.txt": "# Private terms\nExample Customer Unit\n",
            "docs/notes.md": "Example Customer Unit\ncontact person@" + "customer.invalid\n",
        },
    )
    findings = scan(root)
    assert {(f.path, f.line) for f in findings} == {("docs/notes.md", 1), ("docs/notes.md", 2)}
    assert all("Example Customer Unit" not in str(f) and "person@" not in str(f) for f in findings)
