"""Command-line entry point (read-only; needs no network and no Azure).

    lbrecon --data data/raw --config config/rules.yaml --out output --run-id review
    lbrecon --check-config            # validate rules.yaml (+ rules.local.yaml if present) and exit

Customer-specific exception ids and approved assignment rules live in the git-ignored
``config/rules.local.yaml``, which is merged over ``config/rules.yaml`` automatically.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import logging
import platform
import sys
from contextlib import ExitStack
from importlib.resources import as_file
from importlib.resources import files as resource_files
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml
from pydantic import ValidationError

from . import __version__
from .checks import CheckError, CheckPack, load_checks, run_checks
from .config import RulesConfig, load_rules_with_sources, rules_fingerprint
from .evidence import build_records, write_evidence
from .io import InputError, InputFiles, Snapshot, load_all
from .models import RulesSource, RunManifest
from .reports import (
    compact,
    prepare,
    report_mismatch,
    report_status,
    report_user_assignment,
    summary,
)
from .spec import check_reports, checks_frame
from .writer import write_all

log = logging.getLogger("lbrecon")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="lbrecon", description="Customer hardware asset reconciliation (read-only)"
    )
    ap.add_argument(
        "--data",
        default=Path("data/raw"),
        type=Path,
        help="folder with one sub-folder per snapshot",
    )
    ap.add_argument(
        "--env-file",
        type=Path,
        help="input filename settings (default: .env in the working directory; process variables take precedence)",
    )
    ap.add_argument(
        "--config",
        default=None,
        type=Path,
        help="base rules (default: config/rules.yaml when present, otherwise bundled generic rules)",
    )
    ap.add_argument(
        "--rules-overlay",
        default=None,
        type=Path,
        help="Customer-specific overlay (default: <config stem>.local.yaml next to --config, when present)",
    )
    ap.add_argument(
        "--no-overlay", action="store_true", help="ignore any local overlay (base rules only)"
    )
    ap.add_argument("--out", default=Path("output"), type=Path)
    ap.add_argument("--run-id", default=None)
    ap.add_argument(
        "--compact",
        action="store_true",
        help="collapse per-snapshot columns into a change history (automatic above 3 snapshots, for the 12-week run)",
    )
    ap.add_argument(
        "--computers-only",
        action="store_true",
        help="drop records tagged as non-computers from Report 2",
    )
    ap.add_argument("--check-config", action="store_true", help="validate the rules file and exit")
    ap.add_argument(
        "--no-strict",
        action="store_true",
        help="write the workbook even if a specification check fails",
    )
    ap.add_argument(
        "--review-edition",
        action="store_true",
        help="write separate advisory review Excel and HTML companions",
    )
    ap.add_argument(
        "--checks-backend",
        choices=("pandas", "polars"),
        default="pandas",
        help="optional YAML-check backend; standard reports are unchanged",
    )
    ap.add_argument(
        "--checks",
        type=Path,
        action="append",
        default=[],
        help="YAML file of extra historical checks (repeatable); results become X_<id> sheets",
    )
    ap.add_argument(
        "--checks-only",
        action="store_true",
        help="run only the --checks files (no standard reports); writes Historical_Checks_<run-id>.xlsx",
    )
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return ap


def run(
    a: argparse.Namespace,
    cfg: RulesConfig,
    sources: list[RulesSource],
    packs: list[tuple[Path, CheckPack]] | None = None,
) -> int:
    started = dt.datetime.now(dt.UTC)
    run_id = a.run_id or started.strftime("%Y%m%dT%H%M%SZ")
    packs = packs or []

    snaps = load_all(a.data, InputFiles.from_env(a.env_file))
    log.info("Loaded %d snapshots: %s", len(snaps), ", ".join(s.label for s in snaps))
    check_sheets, check_summary = run_checks(
        [p for _, p in packs],
        snaps,
        strip_chars=cfg.matching.strip_chars,
        id_regex=cfg.users.assigned_id_regex,
        backend=a.checks_backend,
    )
    for row in check_summary.itertuples():
        log.info("check %-28s %6s rows  %s", row.check, row.rows, row.title)
    check_files = [RulesSource(file=path.name, sha256=_sha256(path)) for path, _ in packs]
    if a.checks_only:
        sheets = {"Checks_Summary": check_summary, **check_sheets}
        manifest = _manifest(
            a, cfg, sources, snaps, run_id, started, sheets, "N/A", check_files, check_summary
        )
        xlsx = write_all(
            a.out / run_id, run_id, sheets, manifest, prefix="Historical_Checks", rules=cfg
        )
        print(check_summary[["check", "rows", "title"]].to_string(index=False))
        print(f"Workbook: {xlsx}")
        return 0
    p = prepare(snaps, cfg)
    records = build_records(p)
    r1, r1b, r4 = report_user_assignment(p, cfg)
    r2 = report_status(p, cfg)
    if a.computers_only:
        r2 = r2[r2["device_class"] == "Computer"]
    r3, r3b, r3c = report_mismatch(p, cfg)
    summ = summary(p, r1, r1b, r2, r3, r3b, r3c, r4)
    use_compact = a.compact or len(snaps) > 3
    if use_compact:
        r1, r2 = compact(r1, p.labels), compact(r2, p.labels)

    reports = {"1_User_Assignment": r1, "2_Status": r2, "3_Mismatch": r3}
    checks = check_reports(reports, len(snaps), compact=use_compact)
    failed = [c for c in checks if c.status == "FAIL"]
    for c in checks:
        log.info("spec %-4s %s: %s", c.status, c.report, c.check)
    if failed and not a.no_strict:
        for c in failed:
            log.error("Specification check failed: %s / %s: %s", c.report, c.check, c.detail)
        return 2

    contract_rows = [i.model_dump() for s in snaps for r in s.contract.values() for i in r.issues]
    contract_cols = ["snapshot", "source", "csv_line", "column", "problem", "value"]
    # Input-contract findings get a sheet only when there are any (counts are always in the manifest).
    contract_sheet = (
        {"DQ_Input_Contract": pd.DataFrame(contract_rows, columns=contract_cols)}
        if contract_rows
        else {}
    )
    if len(check_summary):
        extra = pd.DataFrame(
            [
                (f"Check {check}: {title}", int(rows))
                for check, title, rows in check_summary[["check", "title", "rows"]].itertuples(
                    index=False, name=None
                )
            ],
            columns=list(summ.columns[:2]),
        )
        summ = pd.concat([summ, extra], ignore_index=True)
    sheets = {
        "0_Spec_Check": checks_frame(checks),
        "Summary": summ,
        **reports,
        "1b_Multi_Device_Users": r1b,
        "3b_ALM_only": r3b,
        "3c_CMDB_only": r3c,
        "4_Proposed_Assignments": r4,
        **p.dq,
        **contract_sheet,
        **check_sheets,
    }
    manifest = _manifest(
        a,
        cfg,
        sources,
        snaps,
        run_id,
        started,
        sheets,
        "FAIL" if failed else "PASS",
        check_files,
        check_summary,
    )
    xlsx = write_all(a.out / run_id, run_id, sheets, manifest, rules=cfg)
    write_evidence(a.out / run_id, run_id, records)
    if a.review_edition:
        from .review_edition import write_review_edition  # noqa: PLC0415 - optional companion

        write_review_edition(a.out / run_id)
    print(summ.to_string(index=False))
    print(f"\nSpecification checks: {len(checks) - len(failed)} of {len(checks)} passed")
    print(f"Workbook: {xlsx}")
    return 0


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(
    a: argparse.Namespace,
    cfg: RulesConfig,
    sources: list[RulesSource],
    snaps: list[Snapshot],
    run_id: str,
    started: dt.datetime,
    sheets: dict[str, pd.DataFrame],
    spec_check: Literal["PASS", "FAIL", "N/A"],
    check_files: list[RulesSource],
    check_summary: pd.DataFrame,
) -> RunManifest:
    return RunManifest(
        run_id=run_id,
        engine_version=__version__,
        rule_version=cfg.rule_version,
        rules_files=sources,
        started_utc=started,
        finished_utc=dt.datetime.now(dt.UTC),
        python=platform.python_version(),
        snapshots={s.label: s.files for s in snaps},
        options={
            "compact": bool(a.compact or len(snaps) > 3),
            "computers_only": bool(a.computers_only),
            "checks_only": bool(a.checks_only),
        },
        row_counts={k: len(v) for k, v in sheets.items()},
        input_contract={
            s.label: {k: r.rows_with_issues for k, r in s.contract.items()} for s in snaps
        },
        spec_check=spec_check,
        effective_rules_sha256=rules_fingerprint(cfg),
        checks_files=check_files,
        checks_backend=a.checks_backend,
        check_counts={
            str(check): int(rows)
            for check, rows in check_summary[["check", "rows"]].itertuples(index=False, name=None)
        },
    )


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO, format="%(levelname)s %(message)s"
    )
    config_path = a.config if a.config is not None else Path("config/rules.yaml")
    try:
        with ExitStack() as stack:
            auto_overlay = not a.no_overlay
            if a.config is None and not config_path.exists():
                config_path = stack.enter_context(
                    as_file(resource_files("lbrecon").joinpath("rules.yaml"))
                )
                auto_overlay = False
            cfg, sources = load_rules_with_sources(
                config_path, a.rules_overlay, auto_overlay=auto_overlay
            )
    except (ValidationError, ValueError, OSError, yaml.YAMLError) as e:
        log.error("Rules could not be loaded from %s:\n%s", config_path, e)
        return 1
    try:
        packs = [(path, load_checks(path)) for path in a.checks]
    except (ValidationError, OSError, yaml.YAMLError) as e:
        log.error("Checks file could not be loaded:\n%s", e)
        return 1
    if a.checks_only and (not packs or a.review_edition):
        log.error(
            "--checks-only needs a --checks file and cannot be combined with --review-edition"
        )
        return 1
    if a.check_config:
        files = " + ".join(s.file for s in sources)
        print(f"Rules are valid (rule_version {cfg.rule_version}; files: {files})")
        for path, pack in packs:
            print(f"Checks are valid: {path.name} ({len(pack.checks)} checks)")
        return 0
    if len(sources) == 1:
        log.warning(
            "No local overlay found: customer-specific exception ids and assignment rules are empty"
        )
    try:
        return run(a, cfg, sources, packs)
    except (InputError, CheckError, OSError, ValueError) as e:
        log.error("%s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
