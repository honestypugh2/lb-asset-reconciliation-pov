"""Load and validate the three CSV exports for each snapshot (read-only)."""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

import pandas as pd
from dotenv import dotenv_values

from .contracts import CONTRACTS, ContractResult, check_rows, required_columns
from .models import InputFile, Source

log = logging.getLogger(__name__)

#: Columns each export must contain, taken from the pydantic contracts. Extra columns are ignored.
REQUIRED: dict[Source, tuple[str, ...]] = {
    kind: required_columns(model) for kind, model in CONTRACTS.items()
}
#: ServiceNow exports arrive as Windows-1252, SentinelOne as UTF-8 with a byte-order mark.
ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")


class InputError(ValueError):
    """A snapshot folder or file does not match the expected export format."""


@dataclass(frozen=True)
class InputFiles:
    """Filename-only CSV patterns, independent of report rules and column contracts."""

    alm: str = "assets*.csv"
    cmdb: str = "configuration_items*.csv"
    s1: str = "discovery*.csv"

    def __post_init__(self) -> None:
        for kind, pattern in self.patterns().items():
            if (
                not pattern.strip()
                or pattern != pattern.strip()
                or "/" in pattern
                or "\\" in pattern
                or not pattern.lower().endswith(".csv")
            ):
                raise InputError(
                    f"{kind}: input pattern must be a nonblank CSV filename or glob, without a directory"
                )

    def patterns(self) -> dict[Source, str]:
        return {"alm": self.alm, "cmdb": self.cmdb, "s1": self.s1}

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> InputFiles:
        """Process variables override the explicit env file, or .env in the working directory."""
        path = env_file if env_file is not None else Path(".env")
        if env_file is not None and not path.is_file():
            raise InputError(f"Input environment file not found: {path}")
        values = dotenv_values(path, interpolate=False) if path.is_file() else {}
        defaults = cls()

        def setting(name: str, default: str) -> str:
            value = os.environ.get(name) if name in os.environ else values.get(name, default)
            if value is None:
                raise InputError(f"{name}: input filename must have a value")
            return value

        return cls(
            alm=setting("LBRECON_ALM_FILE", defaults.alm),
            cmdb=setting("LBRECON_CMDB_FILE", defaults.cmdb),
            s1=setting("LBRECON_DISCOVERY_FILE", defaults.s1),
        )


@dataclass
class Snapshot:
    label: str
    alm: pd.DataFrame
    cmdb: pd.DataFrame
    s1: pd.DataFrame
    files: dict[Source, InputFile] = field(default_factory=dict[Source, InputFile])
    contract: dict[Source, ContractResult] = field(default_factory=dict[Source, ContractResult])


def read_csv_any(path: Path) -> tuple[pd.DataFrame, str]:
    """Read every column as text, trying the encodings the customer's exports use."""
    for enc in ENCODINGS:
        try:
            return pd.read_csv(path, dtype=str, keep_default_na=False, encoding=enc), enc
        except UnicodeDecodeError:
            continue
    raise InputError(f"Could not decode {path.name} as any of {ENCODINGS}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find(folder: Path, kind: Source, inputs: InputFiles | None = None) -> Path:
    pattern = (inputs or InputFiles()).patterns()[kind]
    hits = [
        p for p in folder.rglob("*") if p.is_file() and fnmatchcase(p.name.lower(), pattern.lower())
    ]
    if len(hits) != 1:
        raise InputError(
            f"{folder}: expected exactly one {kind} CSV matching {pattern!r}, found {len(hits)}"
        )
    return hits[0]


def load_snapshot(folder: Path, inputs: InputFiles | None = None) -> Snapshot:
    frames: dict[Source, pd.DataFrame] = {}
    files: dict[Source, InputFile] = {}
    contract: dict[Source, ContractResult] = {}
    kinds: tuple[Source, ...] = ("alm", "cmdb", "s1")
    paths: dict[Source, Path] = {kind: find(folder, kind, inputs) for kind in kinds}
    if len({path.resolve() for path in paths.values()}) != len(kinds):
        raise InputError(f"{folder}: input patterns must select a different CSV for each source")
    for kind, path in paths.items():
        df, enc = read_csv_any(path)
        missing = [c for c in REQUIRED[kind] if c not in df.columns]
        if missing:
            raise InputError(f"{path.name}: missing required columns {missing}")
        frames[kind] = df
        contract[kind] = check_rows(df.to_dict("records"), kind, folder.name)
        if contract[kind].rows_with_issues:
            log.info(
                "%s %s: %d rows break the input contract (see DQ_Input_Contract)",
                folder.name,
                path.name,
                contract[kind].rows_with_issues,
            )
        files[kind] = InputFile(file=path.name, rows=len(df), encoding=enc, sha256=sha256(path))
        log.info("%s %s: %d rows (%s)", folder.name, path.name, len(df), enc)
    return Snapshot(
        label=folder.name,
        alm=frames["alm"],
        cmdb=frames["cmdb"],
        s1=frames["s1"],
        files=files,
        contract=contract,
    )


def load_all(data_dir: Path, inputs: InputFiles | None = None) -> list[Snapshot]:
    """Each sub-folder of ``data_dir`` is one snapshot; folders sort by name (use YYYY-MM-DD)."""
    if not data_dir.is_dir():
        raise InputError(f"Data folder not found: {data_dir}")
    folders = sorted(p for p in data_dir.iterdir() if p.is_dir())
    if not folders:
        raise InputError(f"No snapshot folders in {data_dir}. See data/raw/README.md")
    return [load_snapshot(f, inputs) for f in folders]
