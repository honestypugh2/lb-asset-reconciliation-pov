"""Immutable, customer-neutral review requirements available to optional agents."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Requirement:
    id: str
    title: str
    ask: str
    evidence: tuple[str, ...]
    unresolved_policy: str = ""


REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(
        "REQ-01",
        "Source presence and discovery",
        "Review source presence and observed activity; absence from an export is not proof of retirement.",
        ("2_Status", "3b_ALM_only", "3c_CMDB_only", "DQ_S1_Not_In_ALM"),
    ),
    Requirement(
        "REQ-02",
        "Assignment consistency",
        "Compare ALM assignments with observed logins across snapshots; login evidence is not ownership.",
        ("1_User_Assignment",),
    ),
    Requirement(
        "REQ-03",
        "User-to-device exceptions",
        "Highlight multi-device users and configured shared-user or approved exceptions for verification.",
        ("1b_Multi_Device_Users", "1_User_Assignment"),
    ),
    Requirement(
        "REQ-04",
        "ALM authority",
        "Use the latest actual ALM record, including blank values, as assignment authority; never substitute CI assignment.",
        ("Latest_ALM_Evidence", "4_Proposed_Assignments"),
    ),
    Requirement(
        "REQ-05",
        "Lifecycle and no-action review",
        "Retain lifecycle and no-action evidence; absence in discovery alone does not authorize disposal.",
        ("1_User_Assignment", "2_Status"),
    ),
    Requirement(
        "REQ-06",
        "Discovery conflict priority",
        "Preserve engine high-priority discovery/lifecycle conflicts as suggestions to verify.",
        ("2_Status", "Review_Queue"),
    ),
    Requirement(
        "REQ-07",
        "Device tagging",
        "Retain computer/tablet and non-computer tags and disclose computers-only exclusions.",
        ("1_User_Assignment", "2_Status"),
    ),
    Requirement(
        "REQ-08",
        "Read-only manual verification",
        "Read exported run artifacts only; every proposed change requires Asset Management verification.",
        ("Read_Me", "Review_Queue"),
    ),
    Requirement(
        "REQ-09",
        "Standard three reports",
        "Retain the three official reports in specified column order and require all specification checks to PASS.",
        ("0_Spec_Check", "1_User_Assignment", "2_Status", "3_Mismatch"),
    ),
    Requirement(
        "REQ-10",
        "Independent status and substatus",
        "Retain independent status_check and substatus_check evidence.",
        ("2_Status",),
    ),
    Requirement(
        "REQ-11",
        "Compact snapshot histories",
        "Support more than three snapshots without interpreting compact display strings as source values.",
        ("Latest_ALM_Evidence",),
    ),
    Requirement(
        "REQ-12",
        "Mismatch pairs and latest exceptions",
        "Retain all four ALM/CI comparison pairs and latest exception-only mismatch evidence plus relationship gaps.",
        ("3_Mismatch", "3b_ALM_only", "3c_CMDB_only"),
    ),
    Requirement(
        "REQ-13",
        "Run differences",
        "Support separately generated run differences; a single run cannot demonstrate change between runs.",
        ("Run_Diff",),
    ),
    Requirement(
        "REQ-14",
        "Status vocabulary policy",
        "Confirm the configured status and substatus expectations against approved export vocabulary before interpreting them as policy.",
        ("2_Status",),
        "NOT RESOLVED: configured status/substatus expectations require policy-owner confirmation; configuration alone does not establish approval.",
    ),
    Requirement(
        "REQ-15",
        "Snapshot matching policy",
        "Confirm the required historical observation window and whether assignment consistency requires every snapshot or only snapshots with an observed login.",
        ("1_User_Assignment",),
        "NOT RESOLVED: observed snapshots versus every required period needs policy confirmation.",
    ),
    Requirement(
        "REQ-16",
        "CI equivalence policy",
        "Confirm approved CI status and substatus equivalents independently.",
        ("3_Mismatch",),
        "NOT RESOLVED: configured CI equivalents are not customer-approved equivalence claims.",
    ),
)
