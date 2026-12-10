"""Normalisation helpers. Pure functions, easy to unit test and explain."""

from __future__ import annotations

import re

import pandas as pd

_NON_ALNUM = re.compile(r"[^A-Za-z0-9]")


def serial_key(s: pd.Series[str], strip_chars: str = " -") -> pd.Series[str]:
    """Matching key: trimmed, upper case, with ``strip_chars`` removed (spaces and dashes by default)."""
    out = s.fillna("").astype(str).str.strip().str.upper()
    for ch in strip_chars:
        out = out.str.replace(ch, "", regex=False)
    return out


def serial_issue(raw: pd.Series[str]) -> pd.Series[str]:
    """Describe formatting problems in a raw serial value (for the data-quality sheet)."""
    issues: list[str] = []
    for v in raw.fillna("").astype(str):
        found: list[str] = []
        t = v.strip()
        if v != t:
            found.append("leading/trailing space")
        if t != t.upper():
            found.append("lower case")
        if _NON_ALNUM.search(t):
            found.append("non-alphanumeric")
        if not t:
            found.append("blank")
        issues.append("; ".join(found))
    return pd.Series(issues, index=raw.index, dtype=str)


def leading_s_map(keys: pd.Series[str], reference: set[str]) -> dict[str, str]:
    """Map ``S`` + serial to serial when only the stripped form exists in ``reference`` (barcode artifact)."""
    return {
        k: k[1:]
        for k in set(keys)
        if k.startswith("S") and len(k) > 6 and k not in reference and k[1:] in reference
    }


def user_id(assigned: pd.Series[str], regex: str) -> pd.Series[str]:
    """``'Test User 1 (testuser1)'`` becomes ``'testuser1'``; ``'Multiuser Group'`` becomes ``''``."""
    ids = assigned.fillna("").astype(str).str.extract(regex, expand=False)
    return ids.fillna("").astype(str).str.strip().str.lower()


def norm(s: pd.Series[str]) -> pd.Series[str]:
    """Trimmed, lower-case text for case-insensitive comparison."""
    return s.fillna("").astype(str).str.strip().str.lower()
