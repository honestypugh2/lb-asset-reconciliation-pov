"""Synthetic record builders. Never add customer data to the tests folder."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from lbrecon.io import Snapshot

ALM_COLS = [
    "serial_number", "asset_tag", "ci.name", "department", "assigned_to", "model.display_name", "location",
    "install_status", "substatus", "ref_alm_hardware.u_received_date",
]  # fmt: skip
CMDB_COLS = [
    "serial_number", "asset.asset_tag", "asset.display_name", "assigned_to", "name", "install_status",
    "asset.substatus", "department", "model_id", "location",
]  # fmt: skip
S1_COLS = [
    "Name", "Asset Type", "Last Active", "Account Name", "Site Name", "Domain Name", "OS Name Version",
    "Last Logged in User", "Network Status", "First Seen", "Serial Number",
]  # fmt: skip


def frame(cols: list[str], rows: list[list[str]]) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(cols, r, strict=True)) for r in rows], columns=cols)


def a_row(sn: str, user: str, st: str = "In use", sub: str = "Deployed", name: str = "PC1",
          model: str = "Dell Inc. Latitude 5520") -> list[str]:  # fmt: skip
    return [sn, sn, name, "", user, model, "", st, sub, "01/01/2024"]


def c_row(
    sn: str, user: str, st: str = "In use", sub: str = "Deployed", name: str = "PC1"
) -> list[str]:
    return [sn, "", "", user, name, st, sub, "", "", ""]


def s_row(sn: str, login: str, name: str = "PC1", ts: str = "2026-11-01T00:00:00Z") -> list[str]:
    return [name, "Windows laptop", ts, "", "", "", "", login, "", "", sn]


def snap(label: str, a: list[list[str]], c: list[list[str]], s: list[list[str]]) -> Snapshot:
    return Snapshot(
        label=label, alm=frame(ALM_COLS, a), cmdb=frame(CMDB_COLS, c), s1=frame(S1_COLS, s)
    )


def three(a: list[list[str]], c: list[list[str]], s: list[list[str]]) -> list[Snapshot]:
    return [snap(f"2026-11-0{i}", a, c, s) for i in (1, 2, 3)]


def write_snapshot_folder(
    root: Path, label: str, a: list[list[str]], c: list[list[str]], s: list[list[str]]
) -> None:
    """Write CSVs the way the customer exports them (ServiceNow cp1252, SentinelOne UTF-8 with BOM)."""
    d = root / label
    d.mkdir(parents=True)
    frame(ALM_COLS, a).to_csv(d / f"assets_{label}.csv", index=False, encoding="cp1252")
    frame(CMDB_COLS, c).to_csv(
        d / f"configuration_items_{label}.csv", index=False, encoding="cp1252"
    )
    frame(S1_COLS, s).to_csv(d / f"discovery_{label}.csv", index=False, encoding="utf-8-sig")
