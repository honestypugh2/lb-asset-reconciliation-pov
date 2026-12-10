"""OPTIONAL: plain-language executive summary of a run via Microsoft Foundry (model router by default),
Foundry Local or Ollama.

Privacy design: ONLY the aggregate metrics in Summary.csv (counts per flag) are sent to the model.
No serial numbers, device names, user names or user IDs leave the machine. The prompt instructs the
model to use only the numbers provided.

    pip install -r requirements-foundry.txt
    cp .env.example .env   # set LLM_PROVIDER and the matching endpoint
    az login
    python -m foundry.summarize --manifest-dir output/<run-id>
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

SYSTEM = (
    "You write concise briefings for a customer IT asset management lead. Use ONLY the metrics provided. "
    "Do not invent numbers, causes or recommendations beyond what the metrics support. Last logged-in user "
    "is evidence of use, not ownership. Output: 5 bullet findings, then 3 suggested review priorities."
)
SAFE = re.compile(r"^[\w\s:/(),.&'-]+$")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest-dir", required=True, type=Path)
    ap.add_argument(
        "--provider", help="foundry | foundry_local | ollama (default: LLM_PROVIDER or foundry)"
    )
    a = ap.parse_args()
    summ = pd.read_csv(a.manifest_dir / "csv" / "Summary.csv", dtype=str)
    if not all(SAFE.match(f"{m} {v}") for m, v in zip(summ.metric, summ.value, strict=True)):
        raise SystemExit("Summary contains unexpected characters; refusing to send.")
    metrics = "\n".join(f"- {m}: {v}" for m, v in zip(summ.metric, summ.value, strict=True))

    from foundry.llm import get_llm

    llm = get_llm(a.provider)
    text = llm.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": metrics}])
    out = a.manifest_dir / "executive_summary.md"
    out.write_text(
        "> AI-generated from aggregate counts only. Verify against the Summary sheet.\n\n" + text
    )
    print(text)
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
