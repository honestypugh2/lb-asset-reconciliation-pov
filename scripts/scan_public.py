"""Customer-neutrality and secret scan. Run before every commit (pre-commit) and in CI (`make secret-scan`).

Fails (exit 1) when anything that would be committed contains:

* a data file (csv, xlsx, zip, parquet ...) outside ``tests/fixtures/``;
* an e-mail address outside reserved example domains and the project bot address;
* a personal user id listed in the git-ignored ``config/rules.local.yaml`` (or in ``--deny`` files);
* a private reference fingerprint or engagement note included by git;
* a secret: private key, storage key, SAS signature, API key or password literal;
* a ``.gitignore`` that no longer protects data, outputs, the local overlay or ``.env``.

Findings name the file, line and rule only; the matched value is never printed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = frozenset({
    ".git", ".venv", "data", "output", "artifacts", "__pycache__", ".pytest_cache", ".ruff_cache",
    ".mypy_cache", "node_modules", ".azure", "expected", "engagement-notes",
    "project-authoring", ".agents", ".copilot", ".claude",
})  # fmt: skip
DATA_SUFFIXES = frozenset(
    {
        ".csv",
        ".tsv",
        ".xlsx",
        ".xlsm",
        ".xls",
        ".zip",
        ".parquet",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".tar",
    }
)
PRIVATE_PREFIXES = (
    "output/",
    "data/",
    "expected/",
    "engagement-notes/",
    ".azure/",
    "artifacts/",
)
SHAREABLE_PRIVATE_PATHS = frozenset({"output/.gitkeep", "data/raw/README.md"})
FIXTURES = "tests/fixtures/"
REQUIRED_IGNORES = (
    ".env",
    ".env.azure",
    ".env*",
    "!.env.example",
    "project-authoring/**",
    "AGENTS.md",
    "CLAUDE.md",
    ".agents/**",
    ".copilot/**",
    ".claude/**",
    ".github/copilot-instructions.md",
    ".github/instructions/**",
    ".github/prompts/**",
    ".github/agents/**",
    ".github/skills/**",
    "config/*.local.yaml",
    "config/*.local.*",
    "data/raw/**",
    "output/**",
    "expected/**",
    "engagement-notes/**",
    "data/**/*.html",
    "data/private/**",
)
SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "storage account key": re.compile(r"AccountKey=[A-Za-z0-9+/=]{20,}"),
    "SAS signature": re.compile(r"[?&]sig=[A-Za-z0-9%+/=]{20,}"),
    "API key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "credential literal": re.compile(
        r"(?i)\b(api[_-]?key|client[_-]?secret|password|passwd)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
    ),
}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", re.IGNORECASE)
EXAMPLE_DOMAINS = frozenset({"example.com", "example.org", "example.net", "example.test"})


def is_authoring_file(rel: str) -> bool:
    return rel in {"AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md"} or rel.startswith(
        (
            "project-authoring/",
            ".agents/",
            ".copilot/",
            ".claude/",
            ".github/instructions/",
            ".github/prompts/",
            ".github/agents/",
            ".github/skills/",
        )
    )


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}"


def candidate_files(root: Path) -> list[Path]:
    """Files that would be committed: git's view when this is a repo, otherwise a filtered walk."""
    if (root / ".git").exists():
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],  # noqa: S607  # git from PATH
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        return [root / line for line in out.splitlines() if line and (root / line).is_file()]
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]) or not path.is_file():
            continue
        if (path.name.startswith(".env") and path.name != ".env.example") or (
            ".local." in path.name and ".local.example." not in path.name
        ):
            continue  # git-ignored by design
        if is_authoring_file(rel.as_posix()):
            continue
        files.append(path)
    return files


def personal_ids(root: Path, deny_files: Iterable[Path] = ()) -> set[str]:
    """User ids that must never appear in committed files (from the local overlay and deny lists)."""
    ids: set[str] = set()
    overlay = root / "config" / "rules.local.yaml"
    if overlay.is_file():
        data: Any = yaml.safe_load(overlay.read_text(encoding="utf-8")) or {}
        users: Any = data.get("users") or {}
        ids.update(str(x) for x in users.get("multi_device_exceptions") or [])
        for rule in data.get("known_assignment_rules") or []:
            ids.update(str(rule[k]) for k in ("suggest", "login_equals") if rule.get(k))
    for deny in deny_files:
        ids.update(line.strip() for line in deny.read_text(encoding="utf-8").splitlines())
    return {
        i.strip().lower()
        for i in ids
        if len(i.strip()) >= 4 and not i.strip().startswith(("<", "#"))
    }


def private_email(line: str) -> bool:
    for match in EMAIL.finditer(line):
        domain = match.group(1).lower()
        if domain == "users.noreply.github.com":
            continue
        if any(domain == allowed or domain.endswith("." + allowed) for allowed in EXAMPLE_DOMAINS):
            continue
        return True
    return False


def _lines(path: Path) -> Iterator[tuple[int, str]]:
    text = path.read_bytes().decode("utf-8", errors="replace")
    yield from enumerate(text.splitlines(), start=1)


def scan(root: Path, deny_files: Iterable[Path] = ()) -> list[Finding]:
    findings: list[Finding] = []
    ignore = root / ".gitignore"
    ignore_lines = (
        {ln.strip() for ln in ignore.read_text(encoding="utf-8").splitlines()}
        if ignore.is_file()
        else set()
    )
    findings += [
        Finding(".gitignore", 0, f"must ignore {req}")
        for req in REQUIRED_IGNORES
        if req not in ignore_lines
    ]

    default_deny = root / "config/sharing-deny.local.txt"
    ids = personal_ids(root, [*deny_files, *([default_deny] if default_deny.is_file() else [])])
    id_patterns = [
        re.compile(rf"(?<![A-Za-z0-9]){re.escape(i)}(?![A-Za-z0-9])", re.IGNORECASE)
        for i in sorted(ids)
    ]
    for path in candidate_files(root):
        rel = path.relative_to(root).as_posix()
        if is_authoring_file(rel):
            findings.append(Finding(rel, 0, "local authoring instructions or generation history"))
            continue
        if path.name.startswith(".env") and path.name != ".env.example":
            findings.append(Finding(rel, 0, "private environment configuration"))
            continue
        if rel.startswith(("expected/", "engagement-notes/", "data/private/")):
            findings.append(Finding(rel, 0, "private reference fingerprint or engagement note"))
            continue
        if (
            (rel.startswith(PRIVATE_PREFIXES) and rel not in SHAREABLE_PRIVATE_PATHS)
            or (
                rel.startswith("config/")
                and ".local." in path.name
                and ".local.example." not in path.name
            )
            or (
                path.suffix.lower() in {".html", ".htm"}
                and ("/" not in rel or rel.startswith("data/"))
            )
        ):
            findings.append(Finding(rel, 0, "private output, input or local configuration"))
            continue
        if any(
            path.name.lower().endswith(suffix) for suffix in DATA_SUFFIXES
        ) and not rel.startswith(FIXTURES):
            findings.append(Finding(rel, 0, "data file outside tests/fixtures"))
            continue
        for no, line in _lines(path):
            if private_email(line):
                findings.append(Finding(rel, no, "customer e-mail address"))
            findings += [
                Finding(rel, no, f"secret: {name}")
                for name, rx in SECRET_PATTERNS.items()
                if rx.search(line)
            ]
            if any(rx.search(line) for rx in id_patterns):
                findings.append(Finding(rel, no, "personal user id from the local overlay"))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument(
        "--deny",
        type=Path,
        action="append",
        default=[],
        help="private terms, names or ids (one per line); config/sharing-deny.local.txt is loaded automatically",
    )
    a = ap.parse_args(argv)
    findings = scan(a.root.resolve(), a.deny)
    for f in findings:
        print(f)
    print(
        f"customer-neutrality scan: {'FAIL' if findings else 'PASS'} ({len(findings)} finding(s))"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
