"""Measure synthetic stages only; Python allocation peaks exclude native/Rust memory."""

from __future__ import annotations

import argparse
import json
import sys
import time
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lbrecon.checks import load_checks, run_checks
from lbrecon.cli import main as reconcile
from lbrecon.config import load_rules
from lbrecon.io import InputFiles, load_all
from lbrecon.reports import prepare, report_mismatch, report_status, report_user_assignment

ROOT = Path(__file__).resolve().parents[1]


def measure[T](stage: str, action: Callable[[], T]) -> T:
    tracemalloc.start()
    started = time.perf_counter()
    try:
        result = action()
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(
        json.dumps(
            {
                "stage": stage,
                "seconds": round(seconds, 4),
                "python_peak_mib": round(peak / 1024**2, 3),
            }
        )
    )
    return result


def main() -> int:
    sys.path.insert(0, str(ROOT / "tests"))
    from builders import a_row, c_row, s_row, write_snapshot_folder

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--snapshots", type=int, default=3)
    parser.add_argument(
        "--keep-run", type=Path, help="retain the synthetic report run at this path"
    )
    args = parser.parse_args()
    if args.rows < 1 or not 1 <= args.snapshots <= 28:
        parser.error("rows must be positive; snapshots must be between 1 and 28.")
    inputs = InputFiles()
    with (
        TemporaryDirectory(prefix="synthetic-benchmark-") as temp,
        patch.dict(
            "os.environ",
            {
                "LBRECON_ALM_FILE": inputs.alm,
                "LBRECON_CMDB_FILE": inputs.cmdb,
                "LBRECON_DISCOVERY_FILE": inputs.s1,
            },
        ),
    ):
        root = Path(temp)
        data = root / "raw"
        for i in range(args.snapshots):
            write_snapshot_folder(
                data,
                f"2026-11-{i + 1:02d}",
                [
                    a_row(f"SYN{j:08d}", f"Test User ({'synthetic' + str(j % 50)})")
                    for j in range(args.rows)
                ],
                [c_row(f"SYN{j:08d}", f"synthetic{j % 50}") for j in range(args.rows)],
                [s_row(f"SYN{j:08d}", f"synthetic{(j + i) % 50}") for j in range(args.rows)],
            )
        rules = load_rules(ROOT / "config/rules.yaml", auto_overlay=False)
        snaps = measure("csv_load", lambda: load_all(data))
        prepared = measure("prepare", lambda: prepare(snaps, rules))
        measure(
            "standard_reports",
            lambda: (
                report_user_assignment(prepared, rules),
                report_status(prepared, rules),
                report_mismatch(prepared, rules),
            ),
        )
        packs = [load_checks(ROOT / "config/checks/examples.yaml")]
        for backend in ("pandas", "polars"):
            measure(
                f"checks_{backend}",
                lambda backend=backend: run_checks(
                    packs,
                    snaps,
                    strip_chars=rules.matching.strip_chars,
                    id_regex=rules.users.assigned_id_regex,
                    backend=backend,
                ),
            )
        run_path = args.keep_run or root / "output/benchmark"
        rc = measure(
            "end_to_end_including_excel",
            lambda: reconcile(
                [
                    "--data",
                    str(data),
                    "--out",
                    str(run_path.parent),
                    "--run-id",
                    run_path.name,
                    "--config",
                    str(ROOT / "config/rules.yaml"),
                    "--no-overlay",
                ]
            ),
        )
        if rc != 0:
            raise RuntimeError(f"Synthetic end-to-end benchmark failed with exit code {rc}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
