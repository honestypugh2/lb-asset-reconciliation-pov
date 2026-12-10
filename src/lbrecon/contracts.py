"""Input data contracts for the three exports, written with **pydantic** (no pandera, no pandas here).

Each export row is validated against a pydantic model whose field aliases are the exact CSV headers.

* A **missing column** is a hard error: the run stops before any report is built (see ``io.py``).
* A **row that breaks a rule** (blank serial, unreadable date, blank status) is *not* fatal: historical
  records are expected to be messy, which is the point of this project. Each one is listed in the
  ``DQ_Input_Contract`` sheet so Asset Management can see it, and counted in the run manifest.

Contracts never change a value. Normalisation stays in ``normalize.py`` so results are unchanged.
pandera remains a possible alternative later; this module keeps the engine's validation in one library.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .models import Source

MAX_ISSUES_PER_FILE = 500


class _Row(BaseModel):
    """One CSV row. Extra columns are ignored; every value arrives as text."""

    model_config = ConfigDict(extra="ignore", frozen=True)


def _not_blank(v: str, what: str) -> str:
    if not v.strip():
        raise ValueError(f"blank {what}")
    return v


def _optional_date(v: str, fmt: str, what: str) -> str:
    if v.strip():
        try:
            dt.datetime.strptime(v.strip(), fmt)  # format check only; the value is not used
        except ValueError:
            raise ValueError(f"{what} is not {fmt.replace('%', '')}") from None
    return v


class AlmAssetRow(_Row):
    """Hardware-asset export columns, independent of its configured filename."""

    serial_number: str = Field(alias="serial_number")
    ci_name: str = Field(alias="ci.name")
    assigned_to: str = Field(alias="assigned_to")
    install_status: str = Field(alias="install_status")
    substatus: str = Field(alias="substatus")
    received_date: str = Field(alias="ref_alm_hardware.u_received_date")
    model_display_name: str = Field(alias="model.display_name")

    @field_validator("serial_number")
    @classmethod
    def _serial(cls, v: str) -> str:
        return _not_blank(v, "serial_number")

    @field_validator("install_status")
    @classmethod
    def _status(cls, v: str) -> str:
        return _not_blank(v, "install_status")

    @field_validator("received_date")
    @classmethod
    def _received(cls, v: str) -> str:
        return _optional_date(v, "%m/%d/%Y", "received_date")


class CmdbCiRow(_Row):
    """Configuration-item export columns, independent of its configured filename."""

    serial_number: str = Field(alias="serial_number")
    assigned_to: str = Field(alias="assigned_to")
    name: str = Field(alias="name")
    install_status: str = Field(alias="install_status")
    asset_substatus: str = Field(alias="asset.substatus")

    @field_validator("serial_number")
    @classmethod
    def _serial(cls, v: str) -> str:
        return _not_blank(v, "serial_number")


class S1LastLoggedRow(_Row):
    """Discovery export columns. A blank serial is reported in ``DQ_S1_Blank_Serial``."""

    name: str = Field(alias="Name")
    last_active: str = Field(alias="Last Active")
    last_logged_in_user: str = Field(alias="Last Logged in User")
    serial_number: str = Field(alias="Serial Number")

    @field_validator("last_active")
    @classmethod
    def _last_active(cls, v: str) -> str:
        if v.strip():
            try:
                dt.datetime.fromisoformat(v.strip())
            except ValueError:
                raise ValueError("Last Active is not an ISO 8601 timestamp") from None
        return v


CONTRACTS: dict[Source, type[_Row]] = {"alm": AlmAssetRow, "cmdb": CmdbCiRow, "s1": S1LastLoggedRow}


def required_columns(model: type[BaseModel]) -> tuple[str, ...]:
    """The CSV headers a contract needs (its field aliases)."""
    return tuple(info.alias or name for name, info in model.model_fields.items())


class ContractIssue(BaseModel):
    model_config = ConfigDict(frozen=True)

    snapshot: str
    source: Source
    csv_line: int = Field(ge=2, description="line in the CSV file; line 1 is the header")
    column: str
    problem: str
    value: str = ""


class ContractResult(BaseModel):
    snapshot: str
    source: Source
    rows_checked: int = Field(ge=0)
    rows_with_issues: int = Field(ge=0)
    issues: list[ContractIssue] = Field(default_factory=list[ContractIssue])
    truncated: bool = False


def check_rows(
    rows: Iterable[Mapping[Any, Any]],
    source: Source,
    snapshot: str,
    *,
    max_issues: int = MAX_ISSUES_PER_FILE,
) -> ContractResult:
    """Validate every row against its contract and collect (up to ``max_issues``) row-level problems."""
    model = CONTRACTS[source]
    checked = bad = 0
    issues: list[ContractIssue] = []
    truncated = False
    for i, row in enumerate(rows):
        checked += 1
        try:
            model.model_validate(row)
        except ValidationError as e:
            bad += 1
            for err in e.errors():
                if len(issues) >= max_issues:
                    truncated = True
                    break
                column = str(err["loc"][0]) if err["loc"] else ""
                raw = row.get(column, "")
                issues.append(
                    ContractIssue(
                        snapshot=snapshot,
                        source=source,
                        csv_line=i + 2,
                        column=column,
                        problem=str(err["msg"]).removeprefix("Value error, "),
                        value=str(raw)[:40],
                    )
                )
    return ContractResult(
        snapshot=snapshot,
        source=source,
        rows_checked=checked,
        rows_with_issues=bad,
        issues=issues,
        truncated=truncated,
    )
