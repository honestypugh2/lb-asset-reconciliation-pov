"""Typed, validated business rules (``config/rules.yaml`` plus an optional local overlay).

Every value the engine relies on is declared here, so a typo in the YAML fails fast with a clear
field path instead of silently changing a report. Text values are normalised to lower case once.

Layering keeps the repository customer-neutral:

* ``config/rules.yaml`` is committed. It holds the generic rules and **no personal identifiers**.
* ``config/rules.local.yaml`` is git-ignored. It holds customer-specific exception ids and
  approved assignment rules. It is deep-merged over the base file when present.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import RulesSource

LOCAL_SUFFIX = ".local.yaml"


def _lower(v: Any) -> Any:
    """Lower-case a string or every string in a list; leave other values alone."""
    if isinstance(v, str):
        return v.strip().lower()
    if isinstance(v, list):
        return [str(x).strip().lower() for x in v]
    return v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MatchingRules(_Strict):
    strip_chars: str = " -"
    leading_s_fix: bool = True


class StatusPair(_Strict):
    install_status: str
    substatus: str = ""

    @field_validator("install_status", "substatus", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> str:
        return str(v or "").strip().lower()

    def as_tuple(self) -> tuple[str, str]:
        return self.install_status, self.substatus


class StatusRules(_Strict):
    expected_when_discovered: StatusPair
    discovery_basis: Literal["any_snapshot", "final_snapshot"] = "any_snapshot"
    unlisted_undiscovered: Literal["no_action", "review"] = "no_action"
    no_action_when_not_discovered: list[StatusPair] = Field(default_factory=list)
    high_priority_when_discovered: list[str] = Field(default_factory=list)

    @field_validator("high_priority_when_discovered", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> Any:
        return _lower(v)


class UserRules(_Strict):
    assigned_id_regex: str = r"\(([^()]+)\)\s*$"
    multiuser_prefix: str = "multiuser"
    shared_login_patterns: list[str] = Field(default_factory=list)
    multi_device_threshold: int = Field(default=2, ge=2)
    multi_device_exceptions: list[str] = Field(default_factory=list)

    @field_validator("assigned_id_regex")
    @classmethod
    def _one_group(cls, v: str) -> str:
        if re.compile(v).groups != 1:
            raise ValueError(
                "assigned_id_regex must contain exactly one capture group (the user id)"
            )
        return v

    @field_validator("shared_login_patterns")
    @classmethod
    def _compiles(cls, v: list[str]) -> list[str]:
        for pattern in v:
            re.compile(pattern)
        return v

    @field_validator("multi_device_exceptions", "multiuser_prefix", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> Any:
        return _lower(v)

    def shared_regexes(self) -> list[re.Pattern[str]]:
        return [re.compile(p, re.IGNORECASE) for p in self.shared_login_patterns]


class DeviceClassRules(_Strict):
    non_computer_model_patterns: list[str] = Field(default_factory=list)

    @field_validator("non_computer_model_patterns", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> Any:
        return _lower(v)


class LifecycleRules(_Strict):
    inactive_status: list[str] = Field(default_factory=list)
    inactive_substatus: list[str] = Field(default_factory=list)

    @field_validator("inactive_status", "inactive_substatus", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> Any:
        return _lower(v)


class KnownAssignmentRule(_Strict):
    """A decision Asset Management already made (used only to *suggest*, never to apply)."""

    suggest: str
    basis: str
    login_equals: str | None = None
    model_contains: str | None = None
    s1_site_contains: str = ""

    @field_validator("suggest", "login_equals", "model_contains", "s1_site_contains", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> Any:
        return _lower(v)


class SuggestionRules(_Strict):
    min_observations: int = Field(default=2, ge=1)
    require_single_login: bool = True


class RulesConfig(_Strict):
    """Root of ``config/rules.yaml``. ``rule_version`` is written to every run manifest."""

    rule_version: str
    matching: MatchingRules = MatchingRules()
    status: StatusRules
    users: UserRules = UserRules()
    device_class: DeviceClassRules = DeviceClassRules()
    lifecycle: LifecycleRules = LifecycleRules()
    known_assignment_rules: list[KnownAssignmentRule] = Field(default_factory=list)
    suggestion: SuggestionRules = SuggestionRules()


def overlay_path(path: Path) -> Path:
    """``config/rules.yaml`` -> ``config/rules.local.yaml`` (the git-ignored, Customer-specific overlay)."""
    return path.with_name(f"{path.stem}{LOCAL_SUFFIX}")


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """Merge ``over`` into ``base``: nested mappings merge, every other value (lists too) is replaced."""
    out = dict(base)
    for key, value in over.items():
        current = out.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            out[key] = deep_merge(cast(dict[str, Any], current), cast(dict[str, Any], value))
        else:
            out[key] = value
    return out


def _read_mapping(path: Path) -> dict[str, Any]:
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping at the top level")
    return cast(dict[str, Any], data)


def load_rules_with_sources(
    path: Path, overlay: Path | None = None, *, auto_overlay: bool = True
) -> tuple[RulesConfig, list[RulesSource]]:
    """Read, merge and validate the rules; also return each file's name and SHA-256 for the run manifest.

    ``overlay`` names an explicit overlay file. Otherwise ``<stem>.local.yaml`` next to ``path`` is used
    when it exists and ``auto_overlay`` is true. Raises ``pydantic.ValidationError`` naming the bad field.
    """
    files = [path]
    if overlay is None and auto_overlay and overlay_path(path).is_file():
        overlay = overlay_path(path)
    if overlay is not None:
        if not overlay.is_file():
            raise FileNotFoundError(f"Rules overlay not found: {overlay}")
        files.append(overlay)
    raw: dict[str, Any] = {}
    for f in files:
        raw = deep_merge(raw, _read_mapping(f))
    sources = [
        RulesSource(file=f.name, sha256=hashlib.sha256(f.read_bytes()).hexdigest()) for f in files
    ]
    return RulesConfig.model_validate(raw), sources


def load_rules(
    path: Path, overlay: Path | None = None, *, auto_overlay: bool = True
) -> RulesConfig:
    """Read, merge and validate the rules (see :func:`load_rules_with_sources`)."""
    return load_rules_with_sources(path, overlay, auto_overlay=auto_overlay)[0]


def rules_fingerprint(cfg: RulesConfig) -> str:
    """SHA-256 of the merged, validated rules. Two runs with the same fingerprint used the same rules."""
    canonical = json.dumps(
        cfg.model_dump(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
