"""Schema change detection (pillar #4, schema).

The current column list of a table is compared with the last snapshot stored in
``observability.schema_snapshots``:

* removed column or changed type -> FAIL (breaking for every consumer)
* added column                   -> WARN (usually safe, but someone should know)
* first observation              -> PASS (baseline captured)
"""

from __future__ import annotations

from dataclasses import dataclass, field

import duckdb

from saas_dq.checks.base import CheckResult, Status, utcnow


@dataclass
class SchemaDiff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    type_changed: dict[str, tuple[str, str]] = field(default_factory=dict)

    @property
    def is_breaking(self) -> bool:
        return bool(self.removed or self.type_changed)

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.type_changed)


def diff_schemas(old: dict[str, str], new: dict[str, str]) -> SchemaDiff:
    """Compare two {column_name: data_type} mappings (names compared case-insensitively)."""
    o = {k.lower(): v.upper() for k, v in old.items()}
    n = {k.lower(): v.upper() for k, v in new.items()}
    return SchemaDiff(
        added=sorted(set(n) - set(o)),
        removed=sorted(set(o) - set(n)),
        type_changed={c: (o[c], n[c]) for c in sorted(set(o) & set(n)) if o[c] != n[c]},
    )


SNAPSHOT_DDL = """
create table if not exists observability.schema_snapshots (
    table_name  varchar,
    column_name varchar,
    data_type   varchar,
    ordinal     integer,
    captured_at timestamp
)
"""


def current_schema(con: duckdb.DuckDBPyConnection, table: str) -> dict[str, str]:
    schema, name = table.split(".", 1)
    rows = con.execute(
        "select column_name, data_type from information_schema.columns "
        "where table_schema = ? and table_name = ? order by ordinal_position",
        [schema, name],
    ).fetchall()
    return dict(rows)


def last_snapshot(con: duckdb.DuckDBPyConnection, table: str) -> dict[str, str]:
    rows = con.execute(
        """
        select column_name, data_type from observability.schema_snapshots
        where table_name = ?
          and captured_at = (select max(captured_at) from observability.schema_snapshots
                             where table_name = ?)
        """,
        [table, table],
    ).fetchall()
    return dict(rows)


def run_schema_change(con: duckdb.DuckDBPyConnection, name: str, table: str) -> CheckResult:
    con.execute("create schema if not exists observability")
    con.execute(SNAPSHOT_DDL)
    new = current_schema(con, table)
    if not new:
        return CheckResult(name, "schema_change", table, Status.ERROR, "table not found")
    old = last_snapshot(con, table)
    diff = diff_schemas(old, new) if old else SchemaDiff()
    if not old or not diff.is_empty:
        now = utcnow()
        con.executemany(
            "insert into observability.schema_snapshots values (?, ?, ?, ?, ?)",
            [(table, c, t, i, now) for i, (c, t) in enumerate(new.items(), start=1)],
        )
    if not old:
        return CheckResult(
            name,
            "schema_change",
            table,
            Status.PASS,
            f"baseline captured ({len(new)} columns)",
            observed_value=float(len(new)),
        )
    parts = []
    if diff.added:
        parts.append(f"added={diff.added}")
    if diff.removed:
        parts.append(f"removed={diff.removed}")
    if diff.type_changed:
        parts.append(f"type_changed={diff.type_changed}")
    if diff.is_breaking:
        status = Status.FAIL
    elif diff.added:
        status = Status.WARN
    else:
        status = Status.PASS
    msg = "; ".join(parts) if parts else f"no change ({len(new)} columns)"
    return CheckResult(name, "schema_change", table, status, msg, observed_value=float(len(new)))
