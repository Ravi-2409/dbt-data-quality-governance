"""Freshness: is the newest record recent enough? (observability pillar #1)."""

from __future__ import annotations

from datetime import datetime

import duckdb

from saas_dq.checks.base import CheckResult, Status, utcnow


def evaluate_freshness(
    latest: datetime | None, now: datetime, warn_after_hours: float, error_after_hours: float
) -> tuple[Status, float | None, str]:
    """Classify the age of ``latest`` relative to ``now``.

    Returns (status, age_in_hours, message). A table with no rows at all is a FAIL:
    "no data" is the most stale a table can be.
    """
    if warn_after_hours > error_after_hours:
        raise ValueError("warn_after_hours must be <= error_after_hours")
    if latest is None:
        return Status.FAIL, None, "table is empty (no max timestamp)"
    age_h = (now - latest).total_seconds() / 3600
    if age_h < 0:
        # Clock skew or bad data: a timestamp in the future is not "fresh".
        return Status.WARN, age_h, f"latest timestamp is {-age_h:.1f}h in the future"
    if age_h >= error_after_hours:
        return Status.FAIL, age_h, f"data is {age_h:.1f}h old (error >= {error_after_hours}h)"
    if age_h >= warn_after_hours:
        return Status.WARN, age_h, f"data is {age_h:.1f}h old (warn >= {warn_after_hours}h)"
    return Status.PASS, age_h, f"data is {age_h:.1f}h old"


def run_freshness(
    con: duckdb.DuckDBPyConnection,
    name: str,
    table: str,
    column: str,
    warn_after_hours: float = 24,
    error_after_hours: float = 48,
    now: datetime | None = None,
) -> CheckResult:
    query = f'select max(try_cast("{column}" as timestamp)) from {table}'
    latest = con.execute(query).fetchone()[0]
    status, age, msg = evaluate_freshness(
        latest, now or utcnow(), warn_after_hours, error_after_hours
    )
    return CheckResult(
        check_name=name,
        check_type="freshness",
        table_name=table,
        column_name=column,
        status=status,
        observed_value=None if age is None else round(age, 3),
        threshold=f"warn>={warn_after_hours}h, error>={error_after_hours}h",
        message=msg,
    )
