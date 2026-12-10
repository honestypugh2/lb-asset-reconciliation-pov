"""Report logic. Each function returns DataFrames; no I/O here.

Report definitions follow the project specification in spec.py.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from .config import RulesConfig
from .io import Snapshot
from .normalize import leading_s_map, norm, serial_issue, serial_key, user_id
from .spec import report_specs


@dataclass
class Prepared:
    labels: list[str]
    alm: list[pd.DataFrame]  # one per snapshot, keyed by 'key', de-duplicated
    cmdb: list[pd.DataFrame]
    s1: list[pd.DataFrame]
    dq: dict[str, pd.DataFrame]


# ---------------------------------------------------------------- preparation
def _dedupe(
    df: pd.DataFrame, label: str, source: str, sort_col: str | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = df[df["key"] != ""].copy()
    dups = d[d["key"].duplicated(keep=False)].copy()
    dups.insert(0, "snapshot", label)
    dups.insert(1, "source", source)
    if sort_col:
        d = d.sort_values(sort_col, ascending=False)
    d["dup_count"] = d.groupby("key")["key"].transform("size")
    return d.drop_duplicates("key", keep="first").set_index("key", drop=False), dups


def prepare(snaps: list[Snapshot], cfg: RulesConfig) -> Prepared:
    strip = cfg.matching.strip_chars
    rx = cfg.users.assigned_id_regex
    for s in snaps:
        s.alm["key"] = serial_key(s.alm["serial_number"], strip)
        s.cmdb["key"] = serial_key(s.cmdb["serial_number"], strip)
        s.s1["key"] = serial_key(s.s1["Serial Number"], strip)

    s1_keys: set[str] = set().union(*[set(s.s1["key"]) for s in snaps]) - {""}

    fixes: list[dict[str, str]] = []
    if cfg.matching.leading_s_fix:
        # Only SentinelOne (scanned by the agent, not by barcode) is used as the reference for the fix.
        getters: tuple[tuple[str, Callable[[Snapshot], pd.DataFrame]], ...] = (
            ("alm", lambda s: s.alm),
            ("cmdb", lambda s: s.cmdb),
        )
        for name, frame_get in getters:
            ref = s1_keys
            m: dict[str, str] = {}
            for s in snaps:
                m.update(leading_s_map(frame_get(s)["key"], ref))
            for s in snaps:
                df = frame_get(s)
                hit = df["key"].isin(m)
                for raw, k in zip(df.loc[hit, "serial_number"], df.loc[hit, "key"], strict=True):
                    fixes.append(
                        {
                            "snapshot": s.label,
                            "source": name,
                            "raw_serial": raw,
                            "matched_as": m[k],
                            "rule": "leading 'S' barcode artifact",
                        }
                    )
                df.loc[hit, "key"] = df.loc[hit, "key"].map(m)

    alm: list[pd.DataFrame] = []
    cmdb: list[pd.DataFrame] = []
    s1: list[pd.DataFrame] = []
    dups: list[pd.DataFrame] = []
    fmt: list[pd.DataFrame] = []
    for s in snaps:
        for src, df, col in (
            ("alm", s.alm, "serial_number"),
            ("cmdb", s.cmdb, "serial_number"),
            ("s1", s.s1, "Serial Number"),
        ):
            iss = serial_issue(df[col])
            bad = df[iss != ""][[col]].rename(columns={col: "raw_serial"})
            bad.insert(0, "source", src)
            bad.insert(0, "snapshot", s.label)
            bad["issue"] = iss[iss != ""]
            fmt.append(bad)
        s.alm["assigned_id"] = user_id(s.alm["assigned_to"], rx)
        s.cmdb["assigned_id"] = user_id(s.cmdb["assigned_to"], rx)
        s.s1["login"] = norm(s.s1["Last Logged in User"])
        s.s1["_ts"] = pd.to_datetime(s.s1["Last Active"], utc=True, errors="coerce")
        a, d1 = _dedupe(s.alm, s.label, "alm")
        c, d2 = _dedupe(s.cmdb, s.label, "cmdb")
        x, d3 = _dedupe(s.s1, s.label, "s1", sort_col="_ts")  # keep most recent activity
        alm.append(a)
        cmdb.append(c)
        s1.append(x)
        dups.extend([d1, d2, d3])

    latest = snaps[-1]
    alm_fixed = set().union(*[set(a.index) for a in alm])
    s1_not_alm = latest.s1[(latest.s1["key"] != "") & ~latest.s1["key"].isin(alm_fixed)]
    dq = {
        "DQ_Duplicate_Serials": pd.concat(dups, ignore_index=True).drop(
            columns=["_ts", "login", "assigned_id"], errors="ignore"
        ),
        "DQ_Serial_Format": pd.concat(fmt, ignore_index=True),
        "DQ_Leading_S_Matches": pd.DataFrame(fixes),
        "DQ_S1_Not_In_ALM": s1_not_alm[
            [
                "Name",
                "Serial Number",
                "Asset Type",
                "Last Logged in User",
                "Last Active",
                "Site Name",
            ]
        ],
        "DQ_S1_Blank_Serial": latest.s1[latest.s1["key"] == ""][
            ["Name", "Asset Type", "Last Logged in User", "Last Active"]
        ],
    }
    return Prepared([s.label for s in snaps], alm, cmdb, s1, dq)


# ---------------------------------------------------------------- helpers
def _is_shared(login: str, pats: list[re.Pattern[str]]) -> bool:
    return bool(login) and any(p.search(login) for p in pats)


def _device_class(model: str, pats: list[str]) -> str:
    m = (model or "").lower()
    return "Non-computer (tagged)" if any(p in m for p in pats) else "Computer"


def _get(df: pd.DataFrame, key: str, col: str) -> str:
    try:
        return str(df.loc[key, col])
    except KeyError:
        return ""


def spec_order(df: pd.DataFrame, sheet_key: str, n_snapshots: int) -> pd.DataFrame:
    """Put specification columns first, in their defined order; review columns follow."""
    first = [c for c in report_specs(n_snapshots)[sheet_key].columns if c in df.columns]
    return df[first + [c for c in df.columns if c not in first]]


# ---------------------------------------------------------------- report 1
def lifecycle(status: str, sub: str, cfg: RulesConfig) -> str:
    lc = cfg.lifecycle
    st, ss = (status or "").strip().lower(), (sub or "").strip().lower()
    return "Inactive" if st in lc.inactive_status or ss in lc.inactive_substatus else "Active"


def known_assignment(model: str, site: str, logins: list[str], cfg: RulesConfig) -> tuple[str, str]:
    for r in cfg.known_assignment_rules:
        if r.login_equals and r.login_equals in logins:
            return r.suggest, r.basis
        if (
            r.model_contains
            and r.model_contains in (model or "").lower()
            and r.s1_site_contains in (site or "").lower()
        ):
            return r.suggest, r.basis
    return "", ""


def report_user_assignment(
    p: Prepared, cfg: RulesConfig
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    ucfg, scfg = cfg.users, cfg.suggestion
    pats = ucfg.shared_regexes()
    exc = set(ucfg.multi_device_exceptions)
    n = len(p.labels)

    multi: dict[str, dict[str, int]] = {}
    for i, x in enumerate(p.s1):
        g = x[(x["login"] != "")].groupby("login")["key"].nunique()
        for login, cnt in g.items():
            if int(cnt) >= ucfg.multi_device_threshold and not _is_shared(str(login), pats):
                multi.setdefault(str(login), {})[p.labels[i]] = int(cnt)

    keys = sorted(
        (set().union(*[set(a.index) for a in p.alm])) & (set().union(*[set(x.index) for x in p.s1]))
    )
    rows: list[dict[str, str]] = []
    current_assignments: dict[str, str] = {}
    for k in keys:
        r = {
            "serial_number": next(
                (_get(a, k, "serial_number").strip() for a in p.alm if k in a.index), k
            ),
            "Name": next((_get(x, k, "Name") for x in p.s1 if k in x.index), ""),
        }
        assigned: list[tuple[str, str]] = []
        logins: list[str] = []
        matches: list[bool] = []
        cmdb_match = False
        for i in range(n):
            at, aid = _get(p.alm[i], k, "assigned_to"), _get(p.alm[i], k, "assigned_id")
            lg = _get(p.s1[i], k, "Last Logged in User")
            r[f"assigned_to ({i + 1})"] = at
            r[f"Last Logged in User ({i + 1})"] = lg
            r[f"Last Active ({i + 1})"] = _get(p.s1[i], k, "Last Active")
            assigned.append((at, aid))
            if lg:
                logins.append(lg.lower())
                matches.append(bool(aid) and aid == lg.lower())
                cid = _get(p.cmdb[i], k, "assigned_id")
                cmdb_match = cmdb_match or (bool(cid) and cid == lg.lower())
        r["received_date"] = next(
            (_get(a, k, "ref_alm_hardware.u_received_date") for a in p.alm if k in a.index), ""
        )
        li = max(i for i in range(n) if k in p.alm[i].index)
        model = _get(p.alm[li], k, "model.display_name")
        site = next((_get(x, k, "Site Name") for x in reversed(p.s1) if k in x.index), "")
        r["model"], r["S1 site"] = model, site
        r["lifecycle"] = lifecycle(
            _get(p.alm[li], k, "install_status"), _get(p.alm[li], k, "substatus"), cfg
        )
        r["assigned_to (cmdb, latest)"] = next(
            (_get(c, k, "assigned_to") for c in reversed(p.cmdb) if k in c.index), ""
        )
        r["cmdb matches login"] = "Y" if cmdb_match else "N"

        at_last, aid_last = assigned[li]
        current_assignments[r["serial_number"]] = at_last
        distinct = sorted(set(logins))
        shared = [lg for lg in distinct if _is_shared(lg, pats)]
        personal = [lg for lg in distinct if lg not in shared]
        if not logins:
            verdict, reason = "NOT OBSERVED", "Serial matched but no logged-in user recorded"
        elif at_last.lower().startswith(ucfg.multiuser_prefix):
            verdict, reason = (
                "REVIEW - MULTIUSER",
                f"Assigned to '{at_last}'; observed {', '.join(distinct)}",
            )
        elif shared and not personal:
            verdict, reason = (
                "SHARED LOGIN",
                f"Only generic/shared login(s) observed: {', '.join(shared)}",
            )
        elif not at_last:
            verdict, reason = (
                "REVIEW - UNASSIGNED",
                f"No assigned_to; observed {', '.join(distinct)}",
            )
        elif not aid_last:
            verdict, reason = (
                "REVIEW - NO USER ID",
                f"assigned_to '{at_last}' has no (userid) to compare",
            )
        elif all(matches):
            verdict, reason = "VALIDATED", f"Matched in {len(matches)} of {n} snapshots"
        elif cmdb_match:
            verdict, reason = (
                "DISCREPANCY - CMDB MATCHES",
                f"ALM {aid_last} differs; CMDB assigned user matches login",
            )
        elif any(matches):
            verdict, reason = (
                "DISCREPANCY - PARTIAL",
                f"Matched {sum(matches)} of {len(matches)} observations; observed {', '.join(distinct)}",
            )
        else:
            verdict, reason = "DISCREPANCY", f"Assigned {aid_last}; observed {', '.join(distinct)}"
        if len({a for a, _ in assigned if a}) > 1:
            reason += " | assigned_to changed during window"

        # Approved assignment rules take precedence over single-user evidence.
        sug, basis = known_assignment(model, site, distinct, cfg)
        conf = ""
        if sug:
            conf = "Rule"
        elif (
            verdict.startswith(("DISCREPANCY", "REVIEW - UNASSIGNED", "REVIEW - MULTIUSER"))
            and len(personal) == 1
            and (not scfg.require_single_login or len(distinct) == 1)
            and len(logins) >= scfg.min_observations
            and personal[0] not in multi
        ):
            sug = personal[0]
            basis = f"Only login observed in {len(logins)} of {n} snapshots"
            conf = "High" if len(logins) == n else "Medium"
        if sug and sug == aid_last:
            sug = basis = conf = ""
        r["suggested_assignee"], r["suggestion_basis"], r["suggestion_confidence"] = (
            sug,
            basis,
            conf,
        )

        md = [lg for lg in distinct if lg in multi]
        r["multi_device_user"] = "; ".join(
            f"{lg} ({max(multi[lg].values())} devices{' - exception list' if lg in exc else ''})"
            for lg in md
        )
        r["review_flag"], r["reason"] = verdict, reason
        rows.append(r)
    rep = spec_order(pd.DataFrame(rows), "r1", n) if rows else pd.DataFrame(rows)

    md_rows: list[dict[str, object]] = []
    for login, per in sorted(multi.items(), key=lambda kv: -max(kv[1].values())):
        devices = sorted(set().union(*[set(x.loc[x["login"] == login, "Name"]) for x in p.s1]))
        md_rows.append(
            {
                "login": login,
                "max_devices_in_a_snapshot": max(per.values()),
                **{f"devices ({p.labels.index(lb) + 1})": c for lb, c in per.items()},
                "on_exception_list": "Y" if login in exc else "N",
                "device_names": ", ".join(devices[:25]) + (" ..." if len(devices) > 25 else ""),
            }
        )

    upd = rep[rep["suggested_assignee"] != ""] if len(rep) else rep
    proposed = pd.DataFrame(
        {
            "serial_number": upd.get("serial_number", []),
            "Name": upd.get("Name", []),
            "current assigned_to (alm)": [
                current_assignments[serial] for serial in upd.get("serial_number", [])
            ],
            "assigned_to (cmdb, latest)": upd.get("assigned_to (cmdb, latest)", []),
            "suggested user id": upd.get("suggested_assignee", []),
            "basis": upd.get("suggestion_basis", []),
            "confidence": upd.get("suggestion_confidence", []),
            "lifecycle": upd.get("lifecycle", []),
            "Asset Management decision": "",
        }
    )
    return rep, pd.DataFrame(md_rows), proposed


# ---------------------------------------------------------------- report 2
def report_status(p: Prepared, cfg: RulesConfig) -> pd.DataFrame:
    st = cfg.status
    exp_s, exp_ss = st.expected_when_discovered.as_tuple()
    no_action = {d.as_tuple() for d in st.no_action_when_not_discovered}
    hi = set(st.high_priority_when_discovered)
    nc = cfg.device_class.non_computer_model_patterns
    n = len(p.labels)
    keys = sorted(set().union(*[set(a.index) for a in p.alm]))
    rows: list[dict[str, str]] = []
    for k in keys:
        r = {
            "serial_number": next(
                (_get(a, k, "serial_number").strip() for a in p.alm if k in a.index), k
            ),
            "Name": next((_get(x, k, "Name") for x in p.s1 if k in x.index), ""),
        }
        sts: list[str] = []
        subs: list[str] = []
        disc: list[bool] = []
        for i in range(n):
            s_, ss_ = _get(p.alm[i], k, "install_status"), _get(p.alm[i], k, "substatus")
            d_ = k in p.s1[i].index
            r[f"install_status ({i + 1})"], r[f"substatus ({i + 1})"] = s_, ss_
            sts.append(s_)
            subs.append(ss_)
            disc.append(d_)
        for i in range(n):
            r[f"Discovered Y/N ({i + 1})"] = "Y" if disc[i] else "N"
        for i in range(n):
            r[f"Last Active ({i + 1})"] = _get(p.s1[i], k, "Last Active")
        r["received_date"] = next(
            (_get(a, k, "ref_alm_hardware.u_received_date") for a in p.alm if k in a.index), ""
        )
        model = next(
            (_get(a, k, "model.display_name") for a in reversed(p.alm) if k in a.index), ""
        )
        r["model"] = model
        r["device_class"] = _device_class(model, nc)
        r["lifecycle"] = lifecycle(
            sts[max(i for i in range(n) if k in p.alm[i].index)],
            subs[max(i for i in range(n) if k in p.alm[i].index)],
            cfg,
        )

        # Evaluate on the latest snapshot in which the ALM record exists
        li = max(i for i in range(n) if k in p.alm[i].index)
        s_l, ss_l = sts[li].strip().lower(), subs[li].strip().lower()
        ever = any(disc)
        discovered = disc[-1] if st.discovery_basis == "final_snapshot" else ever
        if st.discovery_basis == "final_snapshot" and li != n - 1:
            chk_s = chk_ss = "n/a"
            flag, reason = (
                "REVIEW",
                "ALM record absent from final snapshot; latest lifecycle is uncertain",
            )
        elif discovered:
            chk_s = "OK" if s_l == exp_s else "MISMATCH"
            chk_ss = "OK" if ss_l == exp_ss else "MISMATCH"
            if chk_s == chk_ss == "OK":
                flag, reason = "OK", "Discovery evidence and configured status/substatus agree"
            elif s_l in hi:
                flag, reason = (
                    "REVIEW - HIGH",
                    f"Discovered but recorded '{sts[li]}' / '{subs[li] or '(blank)'}'",
                )
            else:
                flag, reason = (
                    "REVIEW",
                    f"Discovered; status {chk_s}, substatus {chk_ss} ('{sts[li]}' / '{subs[li] or '(blank)'}')",
                )
        else:
            chk_s = chk_ss = "n/a"
            if s_l == exp_s:
                flag, reason = (
                    "MANUAL VERIFY",
                    f"'{sts[li]}' / '{subs[li] or '(blank)'}' but not found in SentinelOne",
                )
            elif (s_l, ss_l) in no_action:
                flag, reason = (
                    "NO ACTION",
                    "Not discovered; configured no-action status/substatus pair",
                )
            elif st.unlisted_undiscovered == "review":
                flag, reason = (
                    "REVIEW",
                    f"Not discovered; '{sts[li]}' / '{subs[li] or '(blank)'}' has no approved no-action rule",
                )
            else:
                flag, reason = (
                    "NO ACTION",
                    f"No discovery-based exception identified; '{sts[li]}' / '{subs[li] or '(blank)'}' requires policy confirmation",
                )
        if st.discovery_basis == "final_snapshot":
            reason += (
                " | final-export presence is discovery evidence, not proof of current activity"
            )
        if (
            len({x.strip().lower() for x in sts if x}) > 1
            or len({x.strip().lower() for x in subs if x}) > 1
        ):
            reason += " | status/substatus changed during window"
        if ever and not all(disc):
            reason += f" | discovered in {sum(disc)} of {n} snapshots"
        r["status_check"], r["substatus_check"], r["review_flag"], r["reason"] = (
            chk_s,
            chk_ss,
            flag,
            reason,
        )
        rows.append(r)
    return spec_order(pd.DataFrame(rows), "r2", n) if rows else pd.DataFrame(rows)


# ---------------------------------------------------------------- report 3
PAIRS = [
    ("ci.name", "name", "CI name"),
    ("assigned_to", "assigned_to", "assigned_to"),
    ("install_status", "install_status", "install_status"),
    ("substatus", "asset.substatus", "substatus"),
]


def _mismatch(a: pd.DataFrame, c: pd.DataFrame) -> pd.DataFrame:
    j = a.merge(c, how="inner", left_index=True, right_index=True, suffixes=("_alm", "_cmdb"))
    fields = []
    for ca, cc, lbl in PAIRS:
        xa = ca + "_alm" if ca + "_alm" in j.columns else ca
        xc = cc + "_cmdb" if cc + "_cmdb" in j.columns else cc
        j[f"_{lbl}"] = norm(j[xa]) != norm(j[xc])
        fields.append(lbl)
    j["mismatch_fields"] = j[[f"_{f}" for f in fields]].apply(
        lambda r: ", ".join(f for f, v in zip(fields, r, strict=True) if v), axis=1
    )
    return j[j["mismatch_fields"] != ""]


def report_mismatch(
    p: Prepared, cfg: RulesConfig
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    n = len(p.labels)
    per = [_mismatch(p.alm[i], p.cmdb[i]) for i in range(n)]
    last = per[-1]
    a, c = p.alm[-1], p.cmdb[-1]
    out = pd.DataFrame(
        {
            "serial_number (alm)": last["serial_number_alm"].str.strip(),
            "serial_number (cmdb)": last["serial_number_cmdb"].str.strip(),
            "ci.name (alm)": last["ci.name"],
            "name (cmdb)": last["name"],
            "assigned_to (alm)": last["assigned_to_alm"],
            "assigned_to (cmdb)": last["assigned_to_cmdb"],
            "install_status (alm)": last["install_status_alm"],
            "install_status (cmdb)": last["install_status_cmdb"],
            "substatus (alm)": last["substatus"],
            "asset.substatus (cmdb)": last["asset.substatus"],
            "received_date": last["ref_alm_hardware.u_received_date"],
            "mismatch_fields": last["mismatch_fields"],
        }
    )
    aa, ac = norm(out["assigned_to (alm)"]), norm(out["assigned_to (cmdb)"])
    out["assigned_to_pattern"] = [
        ""
        if x == y
        else "ALM blank, CMDB populated"
        if not x
        else "CMDB blank, ALM populated"
        if not y
        else "both populated, differ"
        for x, y in zip(aa, ac, strict=True)
    ]
    out["serial_format_differs"] = [
        "Y" if x.strip() != y.strip() else ""
        for x, y in zip(out["serial_number (alm)"], out["serial_number (cmdb)"], strict=True)
    ]
    out["mismatch_in_snapshots"] = [f"{sum(k in m.index for m in per)} of {n}" for k in last.index]
    out["lifecycle"] = [
        lifecycle(x, y, cfg)
        for x, y in zip(out["install_status (alm)"], out["substatus (alm)"], strict=True)
    ]
    out["review_flag"] = "REVIEW"
    alm_only = a[~a.index.isin(c.index)][
        [
            "serial_number",
            "ci.name",
            "assigned_to",
            "install_status",
            "substatus",
            "model.display_name",
            "ref_alm_hardware.u_received_date",
        ]
    ]
    cmdb_only = c[~c.index.isin(a.index)][
        [
            "serial_number",
            "name",
            "assigned_to",
            "install_status",
            "asset.substatus",
            "asset.display_name",
        ]
    ]
    return (
        out.reset_index(drop=True),
        alm_only.reset_index(drop=True),
        cmdb_only.reset_index(drop=True),
    )


def summary(
    p: Prepared,
    r1: pd.DataFrame,
    r1b: pd.DataFrame,
    r2: pd.DataFrame,
    r3: pd.DataFrame,
    r3b: pd.DataFrame,
    r3c: pd.DataFrame,
    r4: pd.DataFrame | None = None,
) -> pd.DataFrame:
    rows: list[tuple[str, object]] = [("Snapshots", ", ".join(p.labels))]
    for i, lb in enumerate(p.labels):
        rows.append(
            (
                f"Unique serials {lb} (ALM / CMDB / S1)",
                f"{len(p.alm[i])} / {len(p.cmdb[i])} / {len(p.s1[i])}",
            )
        )
    for name, df in (("Report 1", r1), ("Report 2", r2)):
        for k, v in df["review_flag"].value_counts().items():
            rows.append((f"{name}: {k}", int(v)))
    rows += [
        ("Report 1b: users on multiple devices (non-shared)", len(r1b)),
        ("Report 3: ALM/CMDB records with mismatches (latest)", len(r3)),
        ("Report 3b: ALM serials with no CMDB record (latest)", len(r3b)),
        ("Report 3c: CMDB serials with no ALM record (latest)", len(r3c)),
    ]
    if r4 is not None:
        rows.append(("Report 4: proposed assignment updates (to verify)", len(r4)))
    if len(r3):
        rows.append(
            ("Report 3: mismatches on Active records", int((r3["lifecycle"] == "Active").sum()))
        )
        for f in ("CI name", "assigned_to", "install_status", "substatus"):
            rows.append(
                (
                    f"Report 3: mismatches involving {f}",
                    int(r3["mismatch_fields"].str.contains(f, regex=False).sum()),
                )
            )
    for k, v in p.dq.items():
        rows.append((k, len(v)))
    return pd.DataFrame(rows, columns=["metric", "value"])


# ---------------------------------------------------------------- compact view (12-week run)
def compact(df: pd.DataFrame, labels: list[str]) -> pd.DataFrame:
    """Collapse 'field (1)'..'field (n)' into one 'field' column: the value when unchanged, otherwise a
    change history like 'A -> B @2026-11-12'."""
    groups: dict[str, list[tuple[int, str]]] = {}
    for c in df.columns:
        m = re.match(r"^(.*) \((\d+)\)$", c)
        if m:
            groups.setdefault(m[1], []).append((int(m[2]), c))
    out = df.copy()
    for base, cols in groups.items():
        names = [c for _, c in sorted(cols)]
        hist: list[str] = []
        for vals in df[names].itertuples(index=False):
            seq: list[str] = []
            prev: object = None
            for i, v in enumerate(vals):
                if v != prev:
                    seq.append(str(v) if i == 0 else f"{v} @{labels[i]}")
                prev = v
            hist.append(" -> ".join(x if x else "(blank)" for x in seq))
        pos = int(out.columns.get_loc(names[0]))  # type: ignore[arg-type]
        out = out.drop(columns=names)
        out.insert(pos, base, hist)
    return out
