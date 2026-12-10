"""Report rules on synthetic data only."""

from __future__ import annotations

import pandas as pd
import pytest

from builders import a_row, c_row, s_row, snap, three
from lbrecon.config import RulesConfig
from lbrecon.normalize import leading_s_map, serial_key, user_id
from lbrecon.reports import compact, prepare, report_mismatch, report_status, report_user_assignment

pytestmark = pytest.mark.unit


def test_serial_key_and_user_id(rules: RulesConfig) -> None:
    assert serial_key(pd.Series([" ab-12 3 "])).tolist() == ["AB123"]
    ids = user_id(
        pd.Series(["Test User 3 (testuser3)", "Multiuser Police"]), rules.users.assigned_id_regex
    )
    assert ids.tolist() == ["testuser3", ""]


def test_leading_s() -> None:
    assert leading_s_map(pd.Series(["SC02XK1ABCD", "ZZZ"]), {"C02XK1ABCD"}) == {
        "SC02XK1ABCD": "C02XK1ABCD"
    }


def test_user_assignment_validated_and_discrepancy(rules: RulesConfig) -> None:
    snaps = three(
        [a_row("AAA111", "Test User 1 (testuser1)"), a_row("BBB222", "Test User 2 (testuser2)")],
        [c_row("AAA111", "Test User 1 (testuser1)"), c_row("BBB222", "Test User 2 (testuser2)")],
        [s_row("AAA111", "TESTUSER1"), s_row("BBB222", "zzother", name="PC2")],
    )
    r1, _, _ = report_user_assignment(prepare(snaps, rules), rules)
    flags = dict(zip(r1.serial_number, r1.review_flag, strict=True))
    assert flags["AAA111"] == "VALIDATED"  # case-insensitive match
    assert flags["BBB222"] == "DISCREPANCY"


def test_report1_only_serials_in_both_alm_and_s1(rules: RulesConfig) -> None:
    snaps = three(
        [a_row("IN1", "A (a)"), a_row("ALMONLY", "B (b)")],
        [],
        [s_row("IN1", "a"), s_row("S1ONLY", "c")],
    )
    r1, _, _ = report_user_assignment(prepare(snaps, rules), rules)
    assert r1.serial_number.tolist() == ["IN1"]


def test_shared_login_and_multiuser(rules: RulesConfig) -> None:
    snaps = three(
        [
            a_row("CCC333", "Multiuser Police"),
            a_row("DDD444", "Test User 4 (testuser4)"),
            a_row("EEE555", "Test User 8 (testuser8)"),
        ],
        [],
        [
            s_row("CCC333", "jo"),
            s_row("DDD444", "administrator"),
            s_row("EEE555", "elevated-testuser8"),
        ],
    )
    r1, _, _ = report_user_assignment(prepare(snaps, rules), rules)
    flags = dict(zip(r1.serial_number, r1.review_flag, strict=True))
    assert flags["CCC333"] == "REVIEW - MULTIUSER"
    assert flags["DDD444"] == "SHARED LOGIN"
    assert flags["EEE555"] == "SHARED LOGIN"


def test_one_device_policy_and_exception_list(rules: RulesConfig) -> None:
    snaps = three(
        [a_row("M1", "Test User 7 (testuser7)"), a_row("M2", "Test User 7 (testuser7)"), a_row("J1", "J (exempt1)"), a_row("J2", "J (exempt1)")],
        [],
        [s_row("M1", "testuser7", "PC-A"), s_row("M2", "testuser7", "PC-B"), s_row("J1", "exempt1", "PC-C"),
         s_row("J2", "exempt1", "PC-D")],
    )  # fmt: skip
    _, r1b, _ = report_user_assignment(prepare(snaps, rules), rules)
    flagged = dict(zip(r1b.login, r1b.on_exception_list, strict=True))
    assert flagged == {"testuser7": "N", "exempt1": "Y"}


def test_status_rules(rules: RulesConfig) -> None:
    snaps = three(
        [
            a_row("E1", "", "In use", "Deployed"),
            a_row("E2", "", "Retired", "Disposed"),
            a_row("E3", "", "In use", "Deployed"),
            a_row("E4", "", "Retired", "Disposed"),
            a_row("E5", "", "In use", ""),
            a_row("E6", "", "IN STOCK", "Available"),
        ],
        [],
        [s_row("E1", "x"), s_row("E2", "y"), s_row("E5", "z"), s_row("E6", "w")],
    )
    r2 = report_status(prepare(snaps, rules), rules)
    f = dict(zip(r2.serial_number, r2.review_flag, strict=True))
    assert f["E1"] == "OK"
    assert f["E2"] == "REVIEW - HIGH"  # retired but active
    assert f["E3"] == "MANUAL VERIFY"  # in use, not discovered
    assert f["E4"] == "NO ACTION"
    assert f["E5"] == "REVIEW"  # substatus evaluated independently
    assert f["E6"] == "REVIEW - HIGH"  # status casing does not hide an issue
    row = r2[r2.serial_number == "E5"].iloc[0]
    assert (row.status_check, row.substatus_check) == ("OK", "MISMATCH")
    assert r2[r2.serial_number == "E3"].iloc[0]["Discovered Y/N (1)"] == "N"


def test_mismatch_excludes_full_matches(rules: RulesConfig) -> None:
    snaps = three(
        [a_row("F1", "Test User 1 (an)"), a_row("F2", "Test User 1 (an)", name="X")],
        [c_row("F1", "test user 1 (AN)"), c_row("F2", "Test User 1 (an)", name="Y")],
        [],
    )
    r3, _, _ = report_mismatch(prepare(snaps, rules), rules)
    assert r3["serial_number (alm)"].tolist() == ["F2"]
    assert r3["mismatch_fields"].iloc[0] == "CI name"


def test_final_snapshot_discovery_preserves_lifecycle_context(rules: RulesConfig) -> None:
    cfg = rules.model_copy(
        update={"status": rules.status.model_copy(update={"discovery_basis": "final_snapshot"})}
    )
    snapshots = [
        snap(
            "2026-01-01",
            [a_row(k, "User (user)") for k in ("RETIRED", "LIVE", "STALE")],
            [],
            [s_row(k, "user") for k in ("RETIRED", "LIVE", "STALE")],
        ),
        snap(
            "2026-01-02",
            [a_row(k, "User (user)", "Retired", "Disposed") for k in ("RETIRED", "LIVE")],
            [],
            [s_row("LIVE", "user"), s_row("STALE", "user")],
        ),
    ]
    report = report_status(prepare(snapshots, cfg), cfg).set_index("serial_number")
    assert report.loc["RETIRED", "review_flag"] == "NO ACTION"
    assert report.loc["LIVE", "review_flag"] == "REVIEW - HIGH"
    assert report.loc["STALE", "review_flag"] == "REVIEW"
    assert report.loc["STALE", "status_check"] == "n/a"
    assert "ALM record absent" in str(report.loc["STALE", "reason"])
    assert "not proof of current activity" in str(report.loc["LIVE", "reason"])
    legacy = report_status(prepare(snapshots, rules), rules).set_index("serial_number")
    assert legacy.loc["RETIRED", "review_flag"] == "REVIEW - HIGH"


def test_unapproved_undiscovered_states_can_require_review(rules: RulesConfig) -> None:
    cfg = rules.model_copy(
        update={
            "status": rules.status.model_copy(
                update={"unlisted_undiscovered": "review", "discovery_basis": "final_snapshot"}
            )
        }
    )
    snapshots = three(
        [
            a_row("STOCK", "", "In Stock", "Available"),
            a_row("RETIRED", "", "Retired", "Disposed"),
            a_row("EXPECTED", "", "In use", "Other"),
        ],
        [],
        [],
    )
    report = report_status(prepare(snapshots, cfg), cfg).set_index("serial_number")
    assert report.loc["STOCK", "review_flag"] == "REVIEW"
    assert report.loc["RETIRED", "review_flag"] == "NO ACTION"
    assert report.loc["EXPECTED", "review_flag"] == "MANUAL VERIFY"
    legacy = report_status(prepare(snapshots, rules), rules).set_index("serial_number")
    assert legacy.loc["STOCK", "review_flag"] == "NO ACTION"


def test_observed_assignment_mismatch_remains_visible(rules: RulesConfig) -> None:
    snapshots = [
        snap("2026-01-01", [a_row("SYN1", "User (user)")], [], [s_row("SYN1", "user")]),
        snap("2026-01-02", [a_row("SYN1", "User (user)")], [], [s_row("SYN1", "administrator")]),
        snap("2026-01-03", [a_row("SYN1", "User (user)")], [], []),
    ]
    report, _, _ = report_user_assignment(prepare(snapshots, rules), rules)
    assert report.iloc[0]["review_flag"] == "DISCREPANCY - PARTIAL"
    assert report.iloc[0]["suggested_assignee"] == ""


def test_resolved_historical_mismatch_is_not_reported(rules: RulesConfig) -> None:
    snapshots = [
        snap("2026-01-01", [a_row("SYN1", "", "In Stock")], [c_row("SYN1", "")], []),
        snap("2026-01-02", [a_row("SYN1", "")], [c_row("SYN1", "")], []),
    ]
    report, _, _ = report_mismatch(prepare(snapshots, rules), rules)
    assert report.empty


def test_mismatch_lists_missing_relationships(rules: RulesConfig) -> None:
    snaps = three(
        [a_row("A1", "x (x)"), a_row("A2", "x (x)")],
        [c_row("A1", "x (x)"), c_row("C9", "y (y)")],
        [],
    )
    _, alm_only, cmdb_only = report_mismatch(prepare(snaps, rules), rules)
    assert alm_only.serial_number.tolist() == ["A2"]
    assert cmdb_only.serial_number.tolist() == ["C9"]


def test_cmdb_parity_and_suggestion(rules: RulesConfig) -> None:
    snaps = three(
        [a_row("G1", "Test User 5 (testuser5)")],
        [c_row("G1", "Test User 6 (testuser6)")],
        [s_row("G1", "testuser6")],
    )
    r1, _, r4 = report_user_assignment(prepare(snaps, rules), rules)
    assert r1.review_flag.iloc[0] == "DISCREPANCY - CMDB MATCHES"
    assert r4["suggested user id"].tolist() == ["testuser6"]
    assert r4["confidence"].iloc[0] == "High"
    assert (r4["Asset Management decision"] == "").all()  # suggestions only; a person decides


@pytest.mark.parametrize(
    ("latest_assignment", "present_in_final"),
    [("", True), ("Current User (current)", False), ("", False)],
)
def test_proposals_use_latest_actual_alm_assignment(
    rules: RulesConfig, latest_assignment: str, present_in_final: bool
) -> None:
    snapshots = [
        snap(
            "2026-01-01",
            [a_row("SYN001", "Previous User (previous)")],
            [],
            [s_row("SYN001", "observed")],
        ),
        snap("2026-01-02", [a_row("SYN001", latest_assignment)], [], [s_row("SYN001", "observed")]),
        snap(
            "2026-01-03",
            [a_row("SYN001", latest_assignment)] if present_in_final else [],
            [],
            [s_row("SYN001", "observed")],
        ),
    ]
    report, _, proposed = report_user_assignment(prepare(snapshots, rules), rules)
    assert len(proposed) == 1
    assert proposed.iloc[0]["current assigned_to (alm)"] == latest_assignment
    assert report.iloc[0][f"assigned_to ({3 if present_in_final else 2})"] == latest_assignment


def test_known_toughbook_rule(rules: RulesConfig) -> None:
    snaps = three([a_row("T1", "", model="Panasonic Toughbook CF-33")], [], [s_row("T1", "900001")])
    for sn in snaps:
        sn.s1["Site Name"] = "Police"
    r1, _, r4 = report_user_assignment(prepare(snaps, rules), rules)
    assert r1.review_flag.iloc[0] == "SHARED LOGIN"
    assert r4["suggested user id"].tolist() == ["pdowner"]


def test_compact() -> None:
    df = pd.DataFrame({"x (1)": ["a", "a"], "x (2)": ["a", "b"], "x (3)": ["a", "b"]})
    assert compact(df, ["d1", "d2", "d3"])["x"].tolist() == ["a", "a -> b @d2"]
