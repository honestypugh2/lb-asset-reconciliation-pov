"""Opt-in Polars filtering/join pilot; reuse the established normalization contract."""

from __future__ import annotations

import pandas as pd
import polars as pl

from .checks import (
    KEY_COLUMN,
    CheckDef,
    CompareCheck,
    Condition,
    RuleCheck,
    normalized_values,
    require_columns,
    run_check,
    source_frame,
    unique_columns,
)
from .io import Snapshot
from .normalize import serial_key


def _convert(frame: pd.DataFrame) -> pl.DataFrame:
    return pl.DataFrame(
        {
            str(c): pl.Series(str(c), frame[c].fillna("").astype(str).tolist(), dtype=pl.String)
            for c in frame.columns
        }
    )


def _filter(frame: pd.DataFrame, where: list[Condition]) -> pl.DataFrame:
    out = _convert(frame)
    if where:
        mask = pd.Series(True, index=frame.index)
        for condition in where:
            mask &= condition.mask(frame)
        out = out.filter(pl.Series(mask.tolist(), dtype=pl.Boolean))
    return out


def _key(frame: pd.DataFrame, column: str, strip_chars: str) -> pl.DataFrame:
    return _convert(frame).with_columns(
        pl.Series("_key", serial_key(frame[column], strip_chars).tolist(), dtype=pl.String)
    )


def _snapshot(check: CheckDef, snap: Snapshot, strip_chars: str, id_regex: str) -> pd.DataFrame:
    if isinstance(check, RuleCheck):
        source = source_frame(snap, check.source)
        columns = unique_columns(
            [KEY_COLUMN[check.source]], check.show, [w.column for w in check.where]
        )
        require_columns(source, check.source, columns, check.id)
        result = (
            _filter(source, check.where)
            .select(columns)
            .with_columns(pl.lit("; ".join(w.describe() for w in check.where)).alias("finding"))
        )
    else:
        left, right = source_frame(snap, check.left), source_frame(snap, check.right)
        columns = unique_columns(
            [KEY_COLUMN[check.left]],
            check.show,
            [p.left for p in check.pairs] if isinstance(check, CompareCheck) else [],
            [w.column for w in check.where],
        )
        require_columns(left, check.left, columns, check.id)
        right_columns = unique_columns(
            [KEY_COLUMN[check.right]],
            [p.right for p in check.pairs] if isinstance(check, CompareCheck) else [],
        )
        require_columns(right, check.right, right_columns, check.id)
        left_keyed = _key(left, KEY_COLUMN[check.left], strip_chars)
        if check.where:
            mask = pd.Series(True, index=left.index)
            for condition in check.where:
                mask &= condition.mask(left)
            left_keyed = left_keyed.filter(pl.Series(mask.tolist(), dtype=pl.Boolean))
        left_keyed = left_keyed.filter(pl.col("_key") != "")
        right_keyed = _key(right, KEY_COLUMN[check.right], strip_chars).filter(pl.col("_key") != "")
        if isinstance(check, CompareCheck):
            renamed = {p.right: f"{check.right}.{p.right}" for p in check.pairs}
            joined = left_keyed.join(
                right_keyed.unique("_key", keep="first", maintain_order=True)
                .select(["_key", *renamed])
                .rename(renamed),
                on="_key",
                how="inner",
                maintain_order="left",
            )
            labels: list[pl.Expr] = []
            for pair in check.pairs:
                lv = normalized_values(
                    pd.Series(joined[pair.left].to_list(), dtype=str),
                    pair.normalize,
                    id_regex,
                    strip_chars,
                )
                rv = normalized_values(
                    pd.Series(joined[f"{check.right}.{pair.right}"].to_list(), dtype=str),
                    pair.normalize,
                    id_regex,
                    strip_chars,
                )
                diff_name = f"_diff_{len(labels)}"
                joined = joined.with_columns(
                    pl.Series(diff_name, (lv != rv).tolist(), dtype=pl.Boolean)
                )
                labels.append(
                    pl.when(pl.col(diff_name))
                    .then(pl.lit(f"{pair.left} vs {pair.right}"))
                    .otherwise(pl.lit(""))
                )
            joined = joined.with_columns(
                pl.concat_list(labels)
                .list.eval(pl.element().filter(pl.element() != ""))
                .list.join("; ")
                .alias("mismatched_fields")
            ).filter(pl.col("mismatched_fields") != "")
            pair_columns = [c for p in check.pairs for c in (p.left, f"{check.right}.{p.right}")]
            result = joined.select(
                unique_columns([KEY_COLUMN[check.left]], check.show, pair_columns)
            ).rename({p.left: f"{check.left}.{p.left}" for p in check.pairs})
            result = result.with_columns(joined["mismatched_fields"])
        else:
            result = (
                left_keyed.join(
                    right_keyed.select("_key").unique(),
                    on="_key",
                    how="semi" if check.report_when == "present" else "anti",
                    maintain_order="left",
                )
                .select(columns)
                .with_columns(
                    pl.lit("Y" if check.report_when == "present" else "N").alias(
                        f"in_{check.right}"
                    )
                )
            )
    if result.is_empty():
        # Preserve pandas' source-dependent empty-column dtypes at the writer boundary.
        return run_check(check, [snap], strip_chars=strip_chars, id_regex=id_regex).drop(
            columns="snapshot"
        )
    return pd.DataFrame(result.to_dict(as_series=False), dtype=str)


def run_check_polars(
    check: CheckDef, snaps: list[Snapshot], *, strip_chars: str, id_regex: str
) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for snap in snaps[-1:] if check.snapshot == "latest" else snaps:
        result = _snapshot(check, snap, strip_chars, id_regex)
        result.insert(0, "snapshot", snap.label)
        frames.append(result)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
