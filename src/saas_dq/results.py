"""Persist check results to ``observability.dq_results`` (append-only history).

Keeping every result (not just the latest) is what turns checks into *observability*:
you can chart pass rates, compute time-to-detection and see when a metric started
drifting. A BI tool or the dbt project can read this table like any other source.
"""

from __future__ import annotations

import duckdb

from saas_dq.checks.base import CheckResult

DDL = """
create table if not exists observability.dq_results (
    run_id          varchar   not null,
    checked_at      timestamp not null,
    check_type      varchar   not null,
    check_name      varchar   not null,
    table_name      varchar   not null,
    column_name     varchar,
    status          varchar   not null,
    observed_value  double,
    threshold       varchar,
    message         varchar
)
"""

COLUMNS = [
    "run_id",
    "checked_at",
    "check_type",
    "check_name",
    "table_name",
    "column_name",
    "status",
    "observed_value",
    "threshold",
    "message",
]


def ensure_table(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("create schema if not exists observability")
    con.execute(DDL)


def write_results(con: duckdb.DuckDBPyConnection, results: list[CheckResult], run_id: str) -> int:
    """Append results; every row gets the same ``run_id``. Returns rows written."""
    ensure_table(con)
    rows = []
    for r in results:
        r.run_id = run_id
        d = r.as_dict()
        rows.append(tuple(d[c] for c in COLUMNS))
    if rows:
        placeholders = ", ".join("?" for _ in COLUMNS)
        con.executemany(
            f"insert into observability.dq_results ({', '.join(COLUMNS)}) values ({placeholders})",
            rows,
        )
    return len(rows)


def summary(con: duckdb.DuckDBPyConnection, run_id: str) -> dict[str, int]:
    rows = con.execute(
        "select status, count(*) from observability.dq_results where run_id = ? group by 1",
        [run_id],
    ).fetchall()
    return dict(rows)
