"""Provider preflight checks never invoke real services in tests."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from foundry import llm

import check_env

pytestmark = pytest.mark.unit


@pytest.fixture
def local_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setattr(check_env.shutil, "which", lambda tool: f"/synthetic/{tool}")
    monkeypatch.setattr(
        check_env.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("Local preflight must not query Azure."),
    )


def test_local_skip_model_needs_no_azure_or_inference(
    local_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        check_env.shutil,
        "which",
        lambda tool: None if tool in {"az", "azd"} else f"/synthetic/{tool}",
    )
    monkeypatch.setattr(llm, "get_llm", lambda *args: pytest.fail("Inference must be skipped."))
    assert check_env.main(["--provider", "ollama", "--skip-model"]) == 0


def test_preflight_returns_failure_for_missing_tools_or_old_python(
    local_environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check_env.shutil, "which", lambda tool: None)
    monkeypatch.setattr(check_env.sys, "version_info", (3, 11, 0))
    assert check_env.main(["--skip-model"]) == 1
    assert "Python 3.12+ required" in capsys.readouterr().out


@pytest.mark.parametrize("failure", [False, True])
def test_model_result_controls_exit_status(
    local_environment: None, monkeypatch: pytest.MonkeyPatch, failure: bool
) -> None:
    def chat(*args: object) -> str:
        if failure:
            raise RuntimeError("synthetic model failure")
        return "ready"

    monkeypatch.setattr(
        llm,
        "get_llm",
        lambda provider: SimpleNamespace(
            provider=provider,
            model="synthetic",
            chat=chat,
        ),
    )
    assert check_env.main([]) == int(failure)


def test_cloud_signin_failure_is_not_a_successful_skip(
    local_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AZURE_AI_PROJECT_ENDPOINT", "https://synthetic.example/api/projects/test")
    monkeypatch.setattr(
        check_env.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args=[], returncode=1),
    )
    assert check_env.main(["--provider", "foundry", "--skip-model"]) == 1
