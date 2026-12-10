"""Pydantic models for run metadata (what was read, what was produced, with which rules)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["alm", "cmdb", "s1"]


class InputFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    file: str
    rows: int = Field(ge=0)
    encoding: str
    sha256: str = Field(min_length=64, max_length=64)


class RulesSource(BaseModel):
    """A rules file that shaped the run. Only the name and hash are recorded, never the contents."""

    model_config = ConfigDict(frozen=True)

    file: str
    sha256: str = Field(min_length=64, max_length=64)


class RunManifest(BaseModel):
    """Written next to every run as ``run_manifest.json``. Contains file names and counts only."""

    run_id: str
    engine_version: str
    rule_version: str
    rules_files: list[RulesSource] = Field(default_factory=list[RulesSource])
    started_utc: datetime
    finished_utc: datetime
    python: str
    snapshots: dict[str, dict[Source, InputFile]]
    options: dict[str, bool] = Field(default_factory=dict)
    row_counts: dict[str, int] = Field(default_factory=dict)
    #: rows that broke the pydantic input contract, per snapshot and source (details in DQ_Input_Contract)
    input_contract: dict[str, dict[Source, int]] = Field(default_factory=dict)
    #: SHA-256 of the merged, validated rules (independent of comments and file layout)
    effective_rules_sha256: str = ""
    #: optional YAML checks that ran (file name + SHA-256) and their row counts
    checks_files: list[RulesSource] = Field(default_factory=list[RulesSource])
    check_counts: dict[str, int] = Field(default_factory=dict)
    checks_backend: Literal["pandas", "polars"] = "pandas"
    spec_check: Literal["PASS", "FAIL", "N/A"] = "PASS"
    writes_to_source_systems: Literal[False] = False
