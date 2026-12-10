"""Reusable input discovery and env-file settings, using synthetic exports only."""

from pathlib import Path

import pandas as pd
import pytest

from builders import a_row, c_row, s_row, write_snapshot_folder
from lbrecon.cli import main
from lbrecon.io import InputError, InputFiles, find, load_snapshot

pytestmark = pytest.mark.unit


def test_renamed_inputs_produce_identical_report_csvs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "raw"
    write_snapshot_folder(
        data,
        "2026-01-01",
        [a_row("SYN1", "Test User (test1)")],
        [c_row("SYN1", "Test User (test1)")],
        [s_row("SYN1", "test1")],
    )
    args = ["--data", str(data), "--out", str(tmp_path / "out"), "--no-overlay"]
    assert main([*args, "--run-id", "before"]) == 0
    names = {
        "assets_2026-01-01.csv": "hardware report.CSV",
        "configuration_items_2026-01-01.csv": "ci-export.csv",
        "discovery_2026-01-01.csv": "endpoints.csv",
    }
    for original, renamed in names.items():
        (data / "2026-01-01" / original).rename(data / "2026-01-01" / renamed)
    env = tmp_path / "inputs.env"
    env.write_text(
        "LBRECON_ALM_FILE=hardware report.csv\n"
        "LBRECON_CMDB_FILE=ci-*.csv\n"
        "LBRECON_DISCOVERY_FILE=endpoints.csv\n"
    )
    for key in ("LBRECON_ALM_FILE", "LBRECON_CMDB_FILE", "LBRECON_DISCOVERY_FILE"):
        monkeypatch.delenv(key)
    assert main([*args, "--run-id", "after", "--env-file", str(env)]) == 0
    before = tmp_path / "out/before/csv"
    after = tmp_path / "out/after/csv"
    assert {p.name: p.read_bytes() for p in before.iterdir()} == {
        p.name: p.read_bytes() for p in after.iterdir()
    }
    spec = pd.read_csv(after / "0_Spec_Check.csv")
    assert spec.status.eq("PASS").all()


def test_env_settings_use_working_directory_and_process_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LBRECON_CMDB_FILE")
    (tmp_path / ".env").write_text(
        "LBRECON_ALM_FILE=file-assets.csv\nLBRECON_CMDB_FILE=items.csv\n"
    )
    monkeypatch.setenv("LBRECON_ALM_FILE", "process-assets.csv")
    settings = InputFiles.from_env()
    assert settings.alm == "process-assets.csv" and settings.cmdb == "items.csv"
    monkeypatch.setenv("LBRECON_ALM_FILE", "")
    with pytest.raises(InputError, match="nonblank"):
        InputFiles.from_env()
    with pytest.raises(InputError, match="not found"):
        InputFiles.from_env(tmp_path / "missing.env")


@pytest.mark.parametrize(
    "pattern", ["", "../export.csv", "/tmp/export.csv", r"folder\export.csv", "*.xlsx"]
)
def test_input_patterns_reject_invalid_names(pattern: str) -> None:
    with pytest.raises(InputError, match="CSV filename"):
        InputFiles(alm=pattern)


def test_missing_ambiguous_and_overlapping_files_fail(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="found 0"):
        find(tmp_path, "alm")
    for name in ("assets-one.csv", "assets-two.csv"):
        (tmp_path / name).write_text("serial_number\nSYN1\n")
    with pytest.raises(InputError, match="found 2"):
        find(tmp_path, "alm")
    with pytest.raises(InputError, match="different CSV"):
        load_snapshot(
            tmp_path, InputFiles(alm="assets-one.csv", cmdb="assets-one.csv", s1="assets-one.csv")
        )


def test_synthetic_benchmark_ignores_private_input_patterns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os

    from scripts.benchmark import main as benchmark

    monkeypatch.setenv("LBRECON_ALM_FILE", "private-export.csv")
    monkeypatch.setattr("sys.argv", ["benchmark", "--rows", "1", "--snapshots", "1"])
    assert benchmark() == 0
    assert os.environ["LBRECON_ALM_FILE"] == "private-export.csv"
