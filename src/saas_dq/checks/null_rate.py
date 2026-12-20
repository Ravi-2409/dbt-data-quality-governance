"""Null-rate drift: did a column suddenly become (much) emptier? (pillar #3, quality)

Compares the null rate of a recent window with a baseline window. Absolute increase is
used instead of a ratio because ratios explode near zero (0.1% -> 0.3% is "3x" but
harmless; 1% -> 41% is the real incident).
"""

from __future__ import annotations

from datetime import timedelta

import duckdb

from saas_dq.checks.base import CheckResult, Status, utcnow


def evaluate_null_drift(
    baseline_rate: float | None,
    current_rate: float | None,
    max_abs_increase: float = 0.05,
    warn_ratio: float = 0.5,
) -> tuple[Status, str]:
    """FAIL when the null rate grew by more than ``max_abs_increase`` (e.g. 0.05 = 5
    percentage points); WARN when it grew by more than ``warn_ratio`` of that budget."""
    if current_rate is None:
        return Status.WARN, "no rows in the current window"
    if baseline_rate is None:
        return Status.WARN, f"no baseline rows; current null rate {current_rate:.2%}"
    delta = current_rate - baseline_rate
    msg = f"null rate {baseline_rate:.2%} -> {current_rate:.2%} ({delta * 100:+.1f} pp)"
    if delta > max_abs_increase:
        return Status.FAIL, msg
    if delta > max_abs_increase * warn_ratio:
        return Status.WARN, msg
    return Status.PASS, msg


def _rate(
    con: duckdb.DuckDBPyConnection, table: str, column: str, date_column: str, start: str, end: str
) -> float | None:
    total, nulls = con.execute(
        f"""
        select count(*),
               count(*) filter (where nullif(trim(cast("{column}" as varchar)), '') is null)
        from {table}
        where cast(try_cast("{date_column}" as timestamp) as date) >= cast(? as date)
          and cast(try_cast("{date_column}" as timestamp) as date) <= cast(? as date)
        """,
        [start, end],
    ).fetchone()
    return None if total == 0 else nulls / total


def run_null_rate_drift(
    con: duckdb.DuckDBPyConnection,
    name: str,
    table: str,
    column: str,
    date_column: str,
    recent_days: int = 1,
    baseline_days: int = 14,
    max_abs_increase: float = 0.05,
) -> CheckResult:
    today = utcnow().date()
    latest = con.execute(
        f'select max(cast(try_cast("{date_column}" as timestamp) as date)) from {table} '
        f'where cast(try_cast("{date_column}" as timestamp) as date) <= ?',
        [today],
    ).fetchone()[0]
    if latest is None:
        return CheckResult(
            name, "null_rate_drift", table, Status.FAIL, "no dated rows", column_name=column
        )
    recent_start = latest - timedelta(days=recent_days - 1)
    base_end = recent_start - timedelta(days=1)
    base_start = base_end - timedelta(days=baseline_days - 1)
    baseline = _rate(con, table, column, date_column, str(base_start), str(base_end))
    current = _rate(con, table, column, date_column, str(recent_start), str(latest))
    status, msg = evaluate_null_drift(baseline, current, max_abs_increase)
    return CheckResult(
        check_name=name,
        check_type="null_rate_drift",
        table_name=table,
        column_name=column,
        status=status,
        observed_value=None if current is None else round(current, 4),
        threshold=f"abs increase <= {max_abs_increase:.0%}",
        message=msg,
    )
