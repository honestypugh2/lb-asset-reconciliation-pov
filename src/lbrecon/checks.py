"""Reusable historical checks, defined in YAML: new checks need no code changes.

The standard reports are fixed by the project specification (``reports.py``). This module lets the same
engine answer *other* historical questions over the same exports, for example the Oct 29 categories
"bad configuration names" and "bad status", or any future data-quality question the customer writes down.

Three kinds of check, each validated with pydantic before any data is read:

``rule``      one source; list the rows that meet every condition
              (e.g. deployed assets with no assigned user).
``compare``   two sources joined on serial number; list the rows where any field pair differs
              (e.g. SentinelOne computer name vs. ALM configuration name).
``presence``  two sources; list left rows that are present (or absent) in the right source
              (e.g. CIs marked Pending Install that are active in discovery).

Results are added to the workbook as ``X_<check id>`` sheets and counted on the Summary sheet.
Every check is read-only and deterministic, like the rest of the engine.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Any, Literal

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .io import Snapshot
from .models import Source
from .normalize import norm, serial_key, user_id

#: The serial-number column in each export (the join key for compare and presence checks).
KEY_COLUMN: dict[Source, str] = {
    "alm": "serial_number",
    "cmdb": "serial_number",
    "s1": "Serial Number",
}
SHEET_PREFIX = "X_"


class CheckError(ValueError):
    """A check definition does not fit the data (for example a column that is not in the export)."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _lower_list(v: Any) -> Any:
    if isinstance(v, list):
        return [str(x).strip().lower() for x in v]  # pyright: ignore[reportUnknownVariableType]
    return v


class Condition(_Strict):
    """One test on one column. Values are compared trimmed and case-insensitively. Set exactly one test."""

    column: str
    in_: list[str] | None = Field(default=None, alias="in")
    not_in: list[str] | None = None
    blank: bool | None = None
    regex: str | None = None

    @field_validator("in_", "not_in", mode="before")
    @classmethod
    def _lower(cls, v: Any) -> Any:
        return _lower_list(v)

    @field_validator("regex")
    @classmethod
    def _compiles(cls, v: str | None) -> str | None:
        if v is not None:
            re.compile(v)
        return v

    @model_validator(mode="after")
    def _exactly_one(self) -> Condition:
        tests = [t for t in (self.in_, self.not_in, self.blank, self.regex) if t is not None]
        if len(tests) != 1:
            raise ValueError(
                f"condition on '{self.column}' must set exactly one of: in, not_in, blank, regex"
            )
        return self

    def describe(self) -> str:
        if self.in_ is not None:
            return f"{self.column} in {self.in_}"
        if self.not_in is not None:
            return f"{self.column} not in {self.not_in}"
        if self.blank is not None:
            return f"{self.column} is {'blank' if self.blank else 'not blank'}"
        return f"{self.column} matches /{self.regex}/"

    def mask(self, df: pd.DataFrame) -> pd.Series[bool]:
        values = norm(df[self.column])
        if self.in_ is not None:
            return values.isin(self.in_)
        if self.not_in is not None:
            return ~values.isin(self.not_in)
        if self.blank is not None:
            return (values == "") if self.blank else (values != "")
        return df[self.column].fillna("").astype(str).str.contains(self.regex or "", regex=True)


class Pair(_Strict):
    """Two columns that should hold the same value for the same device."""

    left: str
    right: str
    normalize: Literal["text", "user_id", "serial"] = "text"


_ID = re.compile(r"^[a-z0-9_]{2,29}$")  # X_ + id fits the 31-character sheet-name limit


class _CheckBase(_Strict):
    id: str
    title: str
    why: str = ""
    snapshot: Literal["latest", "all"] = "latest"
    show: list[str] = Field(default_factory=list[str])

    @field_validator("id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError(
                "id must be 2-29 characters: lower-case letters, digits and underscores"
            )
        return v


class RuleCheck(_CheckBase):
    kind: Literal["rule"]
    source: Source
    where: list[Condition] = Field(min_length=1)


class CompareCheck(_CheckBase):
    kind: Literal["compare"]
    left: Source
    right: Source
    pairs: list[Pair] = Field(min_length=1)
    where: list[Condition] = Field(default_factory=list[Condition])


class PresenceCheck(_CheckBase):
    kind: Literal["presence"]
    left: Source
    right: Source
    report_when: Literal["present", "absent"]
    where: list[Condition] = Field(default_factory=list[Condition])


CheckDef = Annotated[RuleCheck | CompareCheck | PresenceCheck, Field(discriminator="kind")]


class CheckPack(_Strict):
    """Root of a checks YAML file."""

    version: str
    checks: list[CheckDef] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> CheckPack:
        ids = [c.id for c in self.checks]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate check ids: {dupes}")
        return self


def load_checks(path: Path) -> CheckPack:
    """Read and validate a checks file. Raises ``pydantic.ValidationError`` naming the bad field."""
    return CheckPack.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


# ------------------------------------------------------------------ engine
def source_frame(snap: Snapshot, source: Source) -> pd.DataFrame:
    df: pd.DataFrame = getattr(snap, source)
    return df


def require_columns(df: pd.DataFrame, source: Source, columns: list[str], check_id: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise CheckError(
            f"check '{check_id}': column(s) {missing} not found in the {source} export. "
            f"Available: {sorted(map(str, df.columns))}"
        )


def _filtered(df: pd.DataFrame, where: list[Condition]) -> pd.DataFrame:
    if not where:
        return df
    mask = pd.Series(True, index=df.index)
    for cond in where:
        mask &= cond.mask(df)
    return df[mask]


def _keyed(df: pd.DataFrame, source: Source, strip_chars: str) -> pd.DataFrame:
    out = df.copy()
    out["_key"] = serial_key(out[KEY_COLUMN[source]], strip_chars)
    return out[out["_key"] != ""]


def normalized_values(
    values: pd.Series[str], how: str, id_regex: str, strip_chars: str
) -> pd.Series[str]:
    if how == "user_id":
        ids = user_id(values, id_regex)
        plain = norm(values)
        return ids.where(ids != "", plain)  # a bare login (S1) compares as itself
    if how == "serial":
        return serial_key(values, strip_chars)
    return norm(values)


def unique_columns(*groups: list[str]) -> list[str]:
    seen: list[str] = []
    for group in groups:
        for c in group:
            if c not in seen:
                seen.append(c)
    return seen


def _run_rule(c: RuleCheck, snap: Snapshot) -> pd.DataFrame:
    df = source_frame(snap, c.source)
    cols = unique_columns([KEY_COLUMN[c.source]], c.show, [w.column for w in c.where])
    require_columns(df, c.source, cols, c.id)
    hit = _filtered(df, c.where)[cols].copy()
    hit["finding"] = "; ".join(w.describe() for w in c.where)
    return hit


def _run_compare(c: CompareCheck, snap: Snapshot, strip_chars: str, id_regex: str) -> pd.DataFrame:
    left, right = source_frame(snap, c.left), source_frame(snap, c.right)
    lcols = unique_columns(
        [KEY_COLUMN[c.left]], c.show, [p.left for p in c.pairs], [w.column for w in c.where]
    )
    require_columns(left, c.left, lcols, c.id)
    require_columns(
        right, c.right, unique_columns([KEY_COLUMN[c.right]], [p.right for p in c.pairs]), c.id
    )
    lk = _keyed(_filtered(left, c.where), c.left, strip_chars)
    rk = _keyed(right, c.right, strip_chars).drop_duplicates("_key")
    rcols = {p.right: f"{c.right}.{p.right}" for p in c.pairs}
    joined = lk.merge(rk[["_key", *rcols]].rename(columns=rcols), on="_key", how="inner")
    differs = pd.Series(False, index=joined.index)
    which: list[pd.Series[str]] = []
    for p in c.pairs:
        lv = normalized_values(joined[p.left], p.normalize, id_regex, strip_chars)
        rv = normalized_values(joined[f"{c.right}.{p.right}"], p.normalize, id_regex, strip_chars)
        d = lv != rv
        differs |= d
        which.append(d.map({True: f"{p.left} vs {p.right}", False: ""}))
    out = joined[differs].copy()
    keep = unique_columns([KEY_COLUMN[c.left]], c.show)
    pair_cols: list[str] = []
    for p in c.pairs:
        pair_cols += [p.left, f"{c.right}.{p.right}"]
    out = out[unique_columns(keep, pair_cols)].rename(
        columns={p.left: f"{c.left}.{p.left}" for p in c.pairs}
    )
    labels = pd.concat(which, axis=1).loc[differs] if which else pd.DataFrame(index=out.index)
    out["mismatched_fields"] = (
        labels.apply(lambda r: "; ".join(x for x in r if x), axis=1) if len(out) else ""
    )
    return out


def _run_presence(c: PresenceCheck, snap: Snapshot, strip_chars: str) -> pd.DataFrame:
    left, right = source_frame(snap, c.left), source_frame(snap, c.right)
    cols = unique_columns([KEY_COLUMN[c.left]], c.show, [w.column for w in c.where])
    require_columns(left, c.left, cols, c.id)
    require_columns(right, c.right, [KEY_COLUMN[c.right]], c.id)
    lk = _keyed(_filtered(left, c.where), c.left, strip_chars)
    right_keys = set(_keyed(right, c.right, strip_chars)["_key"])
    present = lk["_key"].isin(right_keys)
    hit = lk[present if c.report_when == "present" else ~present]
    out = hit[cols].copy()
    out[f"in_{c.right}"] = "Y" if c.report_when == "present" else "N"
    return out


def run_check(
    check: CheckDef, snaps: list[Snapshot], *, strip_chars: str, id_regex: str
) -> pd.DataFrame:
    targets = snaps[-1:] if check.snapshot == "latest" else snaps
    frames: list[pd.DataFrame] = []
    for snap in targets:
        if isinstance(check, RuleCheck):
            df = _run_rule(check, snap)
        elif isinstance(check, CompareCheck):
            df = _run_compare(check, snap, strip_chars, id_regex)
        else:
            df = _run_presence(check, snap, strip_chars)
        df.insert(0, "snapshot", snap.label)
        frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def run_checks(
    packs: list[CheckPack],
    snaps: list[Snapshot],
    *,
    strip_chars: str,
    id_regex: str,
    backend: Literal["pandas", "polars"] = "pandas",
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Run every check; return ``{sheet name: rows}`` and a one-row-per-check summary."""
    if backend not in ("pandas", "polars"):
        raise CheckError(f"Unknown checks backend: {backend}")
    runner = run_check
    if backend == "polars":
        from .checks_polars import run_check_polars

        runner = run_check_polars
    sheets: dict[str, pd.DataFrame] = {}
    summary: list[dict[str, object]] = []
    for pack in packs:
        for c in pack.checks:
            rows = runner(c, snaps, strip_chars=strip_chars, id_regex=id_regex)
            sheet = f"{SHEET_PREFIX}{c.id}"[:31]
            if sheet in sheets:
                raise CheckError(f"check id '{c.id}' is used in more than one checks file")
            sheets[sheet] = rows
            summary.append({"check": c.id, "kind": c.kind, "title": c.title, "why": c.why,
                            "snapshot": c.snapshot, "rows": len(rows), "sheet": sheet})  # fmt: skip
    return sheets, pd.DataFrame(
        summary, columns=["check", "kind", "title", "why", "snapshot", "rows", "sheet"]
    )
