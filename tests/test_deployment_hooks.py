"""Test cloud output handling with a fake azd executable, never live Azure."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.unit


@pytest.mark.parametrize("missing_output", [False, True])
def test_cloud_hook_preserves_private_settings_and_fails_on_missing_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing_output: bool
) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "azd_postprovision.sh"
    shutil.copyfile(ROOT / "scripts/azd_postprovision.sh", script)
    private = tmp_path / ".env"
    private.write_text("OLLAMA_MODEL=synthetic-local\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "azd"
    fake.write_text(
        "#!/bin/sh\n"
        'case "$3" in\n'
        "AZURE_AI_PROJECT_ENDPOINT) echo https://synthetic.example/api/projects/test;;\n"
        "AZURE_AI_MODEL_DEPLOYMENT|TRIAGE_MODEL_DEPLOYMENT) echo synthetic-model;;\n"
        + (
            "APPLICATIONINSIGHTS_CONNECTION_STRING) exit 1;;\n"
            if missing_output
            else "APPLICATIONINSIGHTS_CONNECTION_STRING) echo synthetic-monitor;;\n"
        )
        + "*) exit 1;;\nesac\n",
        encoding="utf-8",
    )
    fake.chmod(0o700)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    shell = shutil.which("sh")
    assert shell is not None
    result = subprocess.run([shell, str(script)], capture_output=True, text=True, check=False)
    assert private.read_text() == "OLLAMA_MODEL=synthetic-local\n"
    output = tmp_path / ".env.azure"
    if missing_output:
        assert result.returncode != 0
        assert not output.exists()
    else:
        assert result.returncode == 0
        assert "AZURE_AI_MODEL_DEPLOYMENT=synthetic-model" in output.read_text()
        assert output.stat().st_mode & 0o777 == 0o600
