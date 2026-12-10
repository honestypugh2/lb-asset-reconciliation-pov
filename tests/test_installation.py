"""Installed defaults and module entry points work without pytest's import paths."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from openpyxl import load_workbook

from builders import a_row, c_row, s_row, write_snapshot_folder
from lbrecon.cli import main
from lbrecon.config import RulesConfig

ROOT = Path(__file__).resolve().parents[1]


def _environment(scratch: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["TMPDIR"] = str(scratch)
    return env


@pytest.fixture(scope="module")
def installed_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    scratch = tmp_path_factory.mktemp("installation")
    env = _environment(scratch)
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(scratch / "dist")],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    wheel = next((scratch / "dist").glob("*.whl"))
    target = scratch / "installed"
    subprocess.run(
        ["uv", "pip", "install", "--no-deps", "--target", str(target), str(wheel)],
        cwd=scratch,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return target


def _installed_cli(target: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import runpy, sys; from pathlib import Path; "
            "target = sys.argv.pop(1); sys.path.insert(0, target); "
            "runpy.run_path(str(Path(target) / 'bin' / 'lbrecon'), run_name='__main__')",
            str(target),
            *args,
        ],
        cwd=cwd,
        env=_environment(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def test_installed_defaults_outside_checkout(installed_wheel: Path, tmp_path: Path) -> None:
    result = _installed_cli(installed_wheel, tmp_path, "--check-config")
    assert result.returncode == 0, result.stderr
    assert "files: rules.yaml)" in result.stdout

    missing = _installed_cli(
        installed_wheel, tmp_path, "--check-config", "--config", "missing.yaml"
    )
    assert missing.returncode == 1
    assert "missing.yaml" in missing.stderr


def test_installed_engine_and_review_edition(installed_wheel: Path, tmp_path: Path) -> None:
    data = tmp_path / "synthetic-data"
    write_snapshot_folder(
        data,
        "2026-11-01",
        [a_row("SYNTHETIC-001", "synthetic1")],
        [c_row("SYNTHETIC-001", "synthetic1")],
        [s_row("SYNTHETIC-001", "synthetic1")],
    )
    result = _installed_cli(
        installed_wheel,
        tmp_path,
        "--data",
        str(data),
        "--out",
        str(tmp_path / "reports"),
        "--run-id",
        "synthetic-installation",
        "--review-edition",
    )
    assert result.returncode == 0, result.stderr
    run = tmp_path / "reports" / "synthetic-installation"
    prefix = "Asset_Reconciliation_synthetic-installation"
    workbook = load_workbook(run / f"{prefix}.xlsx", read_only=True)
    try:
        rows = list(workbook["0_Spec_Check"].values)
        status = rows[0].index("status")
        assert rows[1:]
        assert all(row[status] == "PASS" for row in rows[1:])
    finally:
        workbook.close()
    assert (run / f"{prefix}_Review.xlsx").is_file()
    html = (run / f"{prefix}_Review.html").read_text(encoding="utf-8")
    assert "<style>" in html
    assert (installed_wheel / "lbrecon" / "assets" / "review.css").read_text(
        encoding="utf-8"
    ) in html


def test_checkout_defaults_keep_local_overlay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    base_rules: RulesConfig,
) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "rules.yaml").write_text(yaml.safe_dump(base_rules.model_dump()), encoding="utf-8")
    (config / "rules.local.yaml").write_text("rule_version: synthetic-overlay\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert main(["--check-config"]) == 0
    output = capsys.readouterr().out
    assert "rule_version synthetic-overlay" in output
    assert "files: rules.yaml + rules.local.yaml)" in output

    assert main(["--check-config", "--no-overlay"]) == 0
    assert "synthetic-overlay" not in capsys.readouterr().out


def test_bundled_defaults_allow_only_explicit_overlay(
    installed_wheel: Path, tmp_path: Path
) -> None:
    implicit = installed_wheel / "lbrecon" / "rules.local.yaml"
    implicit.write_text("rule_version: implicit-overlay\n", encoding="utf-8")
    explicit = tmp_path / "override.yaml"
    explicit.write_text("rule_version: explicit-overlay\n", encoding="utf-8")
    try:
        result = _installed_cli(installed_wheel, tmp_path, "--check-config")
        assert result.returncode == 0, result.stderr
        assert "implicit-overlay" not in result.stdout

        result = _installed_cli(
            installed_wheel, tmp_path, "--check-config", "--rules-overlay", str(explicit)
        )
        assert result.returncode == 0, result.stderr
        assert "rule_version explicit-overlay" in result.stdout
        assert "files: rules.yaml + override.yaml)" in result.stdout
    finally:
        implicit.unlink()


@pytest.mark.parametrize(
    "module",
    [
        "foundry.agent_hybrid",
        "foundry.triage",
        "foundry.summarize",
        "foundry.ai_review",
        "foundry.analyst_agent",
        "foundry.compare_providers",
        "workflows.review_workflow",
    ],
)
def test_module_help_without_pytest_import_paths(module: str, tmp_path: Path) -> None:
    pytest.importorskip("openai")
    pytest.importorskip("azure.ai.projects")
    pytest.importorskip("azure.monitor.opentelemetry.exporter")
    result = subprocess.run(
        [sys.executable, "-m", module, "--help"],
        cwd=ROOT,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
