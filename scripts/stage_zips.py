"""Unpack dated ZIP exports (e.g. 11.9.26.zip) into data/raw/<YYYY-MM-DD>/.

python scripts/stage_zips.py path/to/11.9.26.zip path/to/11.12.26.zip path/to/11.17.26.zip
"""

import datetime as dt
import re
import sys
import zipfile
from pathlib import Path

dest = Path(__file__).resolve().parents[1] / "data" / "raw"
for z in sys.argv[1:]:
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{2})", Path(z).stem)
    if not m:
        sys.exit(f"Cannot read a date from {z}; expected M.D.YY.zip")
    d = dt.date(2000 + int(m[3]), int(m[1]), int(m[2])).isoformat()
    out = dest / d
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(z) as zf:
        for info in zf.infolist():
            if info.filename.lower().endswith(".csv"):
                (out / Path(info.filename).name).write_bytes(zf.read(info))
    print(f"{z} -> {out}")
