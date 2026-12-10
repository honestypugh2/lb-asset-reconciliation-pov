"""Turn a reviewed reference sample into the evaluation truth file.

Input: CSV or XLSX with a serial column and a verified user column (names are auto-detected, or pass
--serial-col / --user-col). Output: data/truth/known_answers.csv (git-ignored) with
serial_number, expected_user_id used by foundry/evaluate.py.

    python scripts/make_golden.py <private-reference.xlsx>
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

UID = re.compile(r"\(([^()]+)\)\s*$")


def user_id(value: object) -> str:
    text = str(value)
    match = UID.search(text)
    return (match.group(1) if match else text).strip().lower()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("--serial-col")
    ap.add_argument("--user-col")
    ap.add_argument("--out", type=Path, default=Path("data/truth/known_answers.csv"))
    a = ap.parse_args()
    df = (
        pd.read_excel(a.source, dtype=str)
        if a.source.suffix.lower() in {".xlsx", ".xls"}
        else pd.read_csv(a.source, dtype=str, encoding_errors="replace")
    ).fillna("")
    cols = {c.lower(): c for c in df.columns}
    sc = a.serial_col or next(
        (cols[c] for c in cols if "serial" in c or c in {"sn"}), df.columns[0]
    )
    uc = a.user_col or next(
        (cols[c] for c in cols if any(k in c for k in ("name_id", "user", "assigned", "verified"))),
        df.columns[1],
    )
    t = pd.DataFrame(
        {
            "serial_number": df[sc].str.strip().str.upper().str.replace(r"[\s-]", "", regex=True),
            "expected_user_id": df[uc].map(user_id),
        }
    )
    t = t[(t.serial_number != "") & (t.expected_user_id != "")].drop_duplicates("serial_number")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    t.to_csv(a.out, index=False)
    print(f"{len(t)} known answers -> {a.out}  (columns used: {sc!r}, {uc!r})")


if __name__ == "__main__":
    main()
