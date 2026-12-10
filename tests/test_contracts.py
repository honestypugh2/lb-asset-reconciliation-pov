"""pydantic input contracts (synthetic rows only)."""

from __future__ import annotations

import pytest

from lbrecon.contracts import CONTRACTS, check_rows, required_columns
from lbrecon.io import REQUIRED

pytestmark = pytest.mark.contract

ALM_OK = {
    "serial_number": "AB12", "ci.name": "PC1", "assigned_to": "Test User 1 (testuser1)", "install_status": "In use",
    "substatus": "Deployed", "ref_alm_hardware.u_received_date": "06/28/2023",
    "model.display_name": "Dell Latitude 5520", "extra column": "ignored",
}  # fmt: skip
S1_OK = {"Name": "PC1", "Last Active": "2026-11-17T16:31:41.544651Z", "Last Logged in User": "testuser1",
         "Serial Number": "AB12"}  # fmt: skip


def test_required_columns_come_from_the_contracts() -> None:
    assert REQUIRED["alm"] == required_columns(CONTRACTS["alm"])
    assert "ref_alm_hardware.u_received_date" in REQUIRED["alm"]
    assert REQUIRED["cmdb"] == (
        "serial_number",
        "assigned_to",
        "name",
        "install_status",
        "asset.substatus",
    )
    assert REQUIRED["s1"] == ("Name", "Last Active", "Last Logged in User", "Serial Number")


def test_clean_rows_pass_and_extra_columns_are_ignored() -> None:
    r = check_rows([ALM_OK, ALM_OK], "alm", "2026-11-17")
    assert (r.rows_checked, r.rows_with_issues, r.issues) == (2, 0, [])
    assert check_rows([S1_OK], "s1", "2026-11-17").rows_with_issues == 0


def test_messy_rows_are_listed_not_fatal() -> None:
    bad = {**ALM_OK, "serial_number": "  ", "ref_alm_hardware.u_received_date": "2023-06-28"}
    r = check_rows([ALM_OK, bad], "alm", "2026-11-17")
    assert r.rows_with_issues == 1
    assert {(i.csv_line, i.column) for i in r.issues} == {
        (3, "serial_number"),
        (3, "ref_alm_hardware.u_received_date"),
    }
    assert any("blank serial_number" in i.problem for i in r.issues)


def test_s1_timestamp_and_blank_serial() -> None:
    r = check_rows([{**S1_OK, "Last Active": "yesterday", "Serial Number": ""}], "s1", "2026-11-17")
    assert [i.column for i in r.issues] == [
        "Last Active"
    ]  # a blank S1 serial is reported elsewhere


def test_issue_list_is_capped() -> None:
    rows = [{**ALM_OK, "serial_number": ""}] * 10
    r = check_rows(rows, "alm", "x", max_issues=3)
    assert (r.rows_with_issues, len(r.issues), r.truncated) == (10, 3, True)
