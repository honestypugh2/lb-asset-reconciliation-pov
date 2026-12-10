"""Shared fixtures. Tests use the committed base rules plus a synthetic overlay, never the customer overlay."""

from __future__ import annotations

from pathlib import Path

import pytest

from lbrecon.config import RulesConfig, load_rules

ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "config" / "rules.yaml"
TEST_OVERLAY = Path(__file__).resolve().parent / "fixtures" / "rules.test.yaml"


@pytest.fixture(autouse=True)
def isolate_input_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "LBRECON_ALM_FILE": "assets*.csv",
        "LBRECON_CMDB_FILE": "configuration_items*.csv",
        "LBRECON_DISCOVERY_FILE": "discovery*.csv",
    }.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def rules() -> RulesConfig:
    return load_rules(RULES_PATH, TEST_OVERLAY)


@pytest.fixture
def base_rules() -> RulesConfig:
    return load_rules(RULES_PATH, auto_overlay=False)
