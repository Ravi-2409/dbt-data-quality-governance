"""GDPR "right to erasure" (Art. 17) for an ELT warehouse.

Deleting a person from an ELT stack is harder than ``delete from users``: the raw layer
is append-only (many versions of the row), incremental tables keep old rows, snapshots
keep history, and some records (invoices) must be retained for tax law. The policy
implemented here is the common, defensible one:

    raw.app_accounts        PII columns overwritten in EVERY version (pseudonymize -
                            the account row itself stays so invoices keep a valid FK)
    raw.product_events      deleted (behavioural data, no retention obligation)
    marts.fct_product_events deleted (incremental tables never forget on their own)
    marts.fct_account_activity_daily deleted
    raw.billing_*           RETAINED (legal obligation, contains no direct PII)

Every request is logged in observability.privacy_requests (who/what/when, row counts),
which is your evidence for the regulator. After running it, ``dbt build`` rebuilds
views and tables from the scrubbed raw data. Backups and snapshots need their own
expiry policy (documented in docs/08).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field

import duckdb

from saas_dq.checks.base import utcnow
from saas_dq.config import dbt_target, duckdb_path, resolve_table

PII_COLUMNS = {"email": "null", "account_name": "'[erased]'"}

AUDIT_DDL = """
create table if not exists observability.privacy_requests (
    request_id   varchar,
    subject_id   varchar,
    action       varchar,
    table_name   varchar,
    rows_changed bigint,
    executed_at  timestamp
)
"""


@dataclass
class ErasureReport:
    request_id: str
    subject_id: str
    actions: list[tuple[str, str, int]] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return sum(n for _, _, n in self.actions)


def _exists(con: duckdb.DuckDBPyConnection, table: str) -> bool:
    schema, name = table.split(".", 1)
    return bool(
        con.execute(
            "select count(*) from information_schema.tables "
            "where table_schema = ? and table_name = ?",
            [schema, name],
        ).fetchone()[0]
    )


def forget_account(
    con: duckdb.DuckDBPyConnection, account_id: str, request_id: str, target: str = "dev"
) -> ErasureReport:
    """Erase/pseudonymize one account everywhere it lives. Idempotent."""
    report = ErasureReport(request_id, account_id)

    def run(action: str, table: str, sql: str) -> None:
        if not _exists(con, table):
            return
        before = con.execute(f"select count(*) from {table} where account_id = ?", [account_id])
        n = before.fetchone()[0]
        con.execute(sql.format(table=table), [account_id])
        report.actions.append((action, table, n))

    sets = ", ".join(f"{col} = {value}" for col, value in PII_COLUMNS.items())
    run("pseudonymize", "raw.app_accounts", f"update {{table}} set {sets} where account_id = ?")
    for table in (
        "raw.product_events",
        resolve_table("marts.fct_product_events", target),
        resolve_table("marts.fct_account_activity_daily", target),
    ):
        run("delete", table, "delete from {table} where account_id = ?")

    con.execute("create schema if not exists observability")
    con.execute(AUDIT_DDL)
    now = utcnow()
    con.executemany(
        "insert into observability.privacy_requests values (?, ?, ?, ?, ?, ?)",
        [(request_id, account_id, a, t, n, now) for a, t, n in report.actions],
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Erase one account (GDPR Art. 17)")
    parser.add_argument("account_id")
    parser.add_argument("--request-id", required=True, help="ticket id of the request")
    parser.add_argument("--target", default=dbt_target())
    args = parser.parse_args()
    with duckdb.connect(duckdb_path()) as con:
        report = forget_account(con, args.account_id, args.request_id, args.target)
    for action, table, n in report.actions:
        print(f"{action:<13} {n:>6} rows  {table}")
    print("Now run `make build` so views/tables are rebuilt from the scrubbed raw data.")


if __name__ == "__main__":
    main()
