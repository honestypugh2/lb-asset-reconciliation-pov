"""The rules file is validated before any data is read."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from lbrecon.config import (
    RulesConfig,
    deep_merge,
    load_rules,
    load_rules_with_sources,
    overlay_path,
)

pytestmark = pytest.mark.unit

RULES = Path(__file__).resolve().parents[1] / "config" / "rules.yaml"
TEST_OVERLAY = Path(__file__).resolve().parent / "fixtures" / "rules.test.yaml"


def test_shipped_rules_are_valid(rules: RulesConfig) -> None:
    assert rules.status.expected_when_discovered.as_tuple() == ("in use", "deployed")
    assert "exempt1" in rules.users.multi_device_exceptions
    assert rules.users.multi_device_threshold >= 2


def test_overlay_merges_nested_and_replaces_lists(
    base_rules: RulesConfig, rules: RulesConfig
) -> None:
    assert base_rules.users.multi_device_exceptions == []
    assert rules.users.multi_device_exceptions == ["exempt1"]
    # untouched siblings survive the merge
    assert rules.users.shared_login_patterns == base_rules.users.shared_login_patterns
    assert [r.suggest for r in rules.known_assignment_rules] == [
        "pdowner",
        "fireowner",
        "fireowner",
    ]


def test_deep_merge_is_pure() -> None:
    base = {"a": {"x": 1, "y": [1]}, "b": 2}
    merged = deep_merge(base, {"a": {"y": [9]}})
    assert merged == {"a": {"x": 1, "y": [9]}, "b": 2}
    assert base == {"a": {"x": 1, "y": [1]}, "b": 2}


def test_overlay_is_found_next_to_the_base_file(tmp_path: Path) -> None:
    base = tmp_path / "rules.yaml"
    base.write_text(RULES.read_text(encoding="utf-8"), encoding="utf-8")
    overlay_path(base).write_text(TEST_OVERLAY.read_text(encoding="utf-8"), encoding="utf-8")
    cfg, sources = load_rules_with_sources(base)
    assert [s.file for s in sources] == ["rules.yaml", "rules.local.yaml"]
    assert all(len(s.sha256) == 64 for s in sources)
    assert cfg.users.multi_device_exceptions == ["exempt1"]
    _, only_base = load_rules_with_sources(base, auto_overlay=False)
    assert [s.file for s in only_base] == ["rules.yaml"]


def test_missing_explicit_overlay_fails(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_rules(RULES, tmp_path / "nope.yaml")


def _with(**patch: object) -> dict[str, object]:
    raw = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    raw.update(patch)
    return raw


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RulesConfig.model_validate(_with(typo_section={"x": 1}))


def test_regex_must_have_one_group() -> None:
    raw = _with()
    original = raw["users"]
    assert isinstance(original, dict)
    users = {str(key): value for key, value in original.items()}
    users["assigned_id_regex"] = r"\w+"
    with pytest.raises(ValidationError):
        RulesConfig.model_validate({**raw, "users": users})


def test_values_are_lower_cased(tmp_path: Path) -> None:
    raw = _with()
    raw["status"] = {
        "expected_when_discovered": {"install_status": " In Use ", "substatus": "DEPLOYED"}
    }
    p = tmp_path / "r.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert load_rules(p).status.expected_when_discovered.as_tuple() == ("in use", "deployed")


@pytest.mark.parametrize("field", ["discovery_basis", "unlisted_undiscovered"])
def test_unknown_status_assessment_mode_is_rejected(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        RulesConfig.model_validate(
            _with(
                status={
                    "expected_when_discovered": {"install_status": "in use"},
                    field: "unsupported",
                }
            )
        )
