"""Volume anomaly detection with a z-score over daily row counts (pillar #2).

    z = (x_today - mean(history)) / stdev(history)

|z| >= fail_z -> FAIL, |z| >= warn_z -> WARN. With ``same_weekday=True`` the history
only contains the same weekday (Mondays are compared with Mondays), which removes
weekly seasonality - the biggest source of false positives for product data.
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta

import duckdb

from saas_dq.checks.base import CheckResult, Status, utcnow


def evaluate_volume(
    daily_counts: dict[date, int],
    evaluation_day: date,
    warn_z: float = 2.5,
    fail_z: float = 4.0,
    min_history: int = 7,
    same_weekday: bool = False,
) -> tuple[Status, float | None, str]:
    """Return (status, z_score, message) for ``evaluation_day``'s row count.

    Days with no rows inside the history window count as 0 - a silent day is
    exactly the kind of incident volume monitoring exists to catch.
    """
    if warn_z > fail_z:
        raise ValueError("warn_z must be <= fail_z")
    current = daily_counts.get(evaluation_day, 0)
    history_days = [d for d in daily_counts if d < evaluation_day]
    if not history_days:
        return Status.WARN, None, "no history to compare against"
    first = min(history_days)
    span = [first + timedelta(days=i) for i in range((evaluation_day - first).days)]
    if same_weekday:
        span = [d for d in span if d.weekday() == evaluation_day.weekday()]
    history = [daily_counts.get(d, 0) for d in span]
    if len(history) < min_history:
        return Status.WARN, None, f"only {len(history)} history points (< {min_history})"
    mean = statistics.fmean(history)
    stdev = statistics.pstdev(history)
    if stdev == 0:
        if current == mean:
            return Status.PASS, 0.0, f"{current} rows, identical to constant history"
        return Status.FAIL, float("inf"), f"{current} rows vs constant history of {mean:.0f}"
    z = (current - mean) / stdev
    msg = f"{current} rows vs mean {mean:.1f} (sd {stdev:.1f}), z={z:+.2f}"
    if abs(z) >= fail_z:
        return Status.FAIL, z, msg
    if abs(z) >= warn_z:
        return Status.WARN, z, msg
    return Status.PASS, z, msg


def run_volume(
    con: duckdb.DuckDBPyConnection,
    name: str,
    table: str,
    date_column: str,
    lookback_days: int = 28,
    warn_z: float = 2.5,
    fail_z: float = 4.0,
    min_history_days: int = 7,
    same_weekday: bool = False,
    evaluation_day: date | None = None,
) -> CheckResult:
    today = utcnow().date()
    rows = con.execute(
        f"""
        select cast(try_cast("{date_column}" as timestamp) as date) as d, count(*) as n
        from {table}
        where try_cast("{date_column}" as timestamp) is not null
        group by 1
        """
    ).fetchall()
    counts = {d: n for d, n in rows if d is not None and d <= today}
    if not counts:
        return CheckResult(
            name, "volume", table, Status.FAIL, "table has no dated rows", column_name=date_column
        )
    day = evaluation_day or max(counts)
    window = {d: n for d, n in counts.items() if day - timedelta(days=lookback_days) <= d <= day}
    status, z, msg = evaluate_volume(window, day, warn_z, fail_z, min_history_days, same_weekday)
    return CheckResult(
        check_name=name,
        check_type="volume",
        table_name=table,
        column_name=date_column,
        status=status,
        observed_value=None if z is None else round(z, 3),
        threshold=f"|z| warn>={warn_z}, fail>={fail_z}",
        message=f"{day}: {msg}",
    )
