"""The "EL" in ELT: land raw CSV extracts into DuckDB's ``raw`` schema.

This module plays the role a managed connector (Fivetran, Airbyte, Stitch, a CDC
pipeline...) plays in a real stack:

* every column lands as VARCHAR - typing is the job of dbt staging models;
* two metadata columns are added: ``_loaded_at`` (load timestamp, used by source
  freshness and incremental watermarks) and ``_batch_id``;
* loads are **append-only** - a changed record arrives as a new row, so the raw
  layer keeps full history and staging deduplicates to the latest version;
* new columns in the extract are added to the table (schema evolution) instead of
  failing the load. The observability layer then flags the change.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from saas_dq.config import REPO_ROOT, duckdb_path


def _existing_columns(con: duckdb.DuckDBPyConnection, table: str) -> list[str]:
    rows = con.execute(
        "select column_name from information_schema.columns "
        "where table_schema = 'raw' and table_name = ? order by ordinal_position",
        [table],
    ).fetchall()
    return [r[0] for r in rows]


def load_csv(
    con: duckdb.DuckDBPyConnection, csv_path: Path, batch_id: int, loaded_at: datetime
) -> int:
    """Append one CSV file to ``raw.<file stem>``. Returns the number of rows loaded."""
    table = csv_path.stem
    src = (
        f"read_csv('{csv_path.as_posix()}', header = true, all_varchar = true, auto_detect = true)"
    )
    con.execute("create schema if not exists raw")
    existing = _existing_columns(con, table)
    if not existing:
        con.execute(
            f"create table raw.{table} as select *, "
            "cast(null as timestamp) as _loaded_at, cast(null as integer) as _batch_id "
            f"from {src} limit 0"
        )
        existing = _existing_columns(con, table)
    incoming = [r[0] for r in con.execute(f"describe select * from {src}").fetchall()]
    for column in incoming:
        if column not in existing:  # schema evolution: add the new column, never fail
            con.execute(f'alter table raw.{table} add column "{column}" varchar')
    cols = ", ".join(f'"{c}"' for c in incoming)
    before = con.execute(f"select count(*) from raw.{table}").fetchone()[0]
    con.execute(
        f"insert into raw.{table} ({cols}, _loaded_at, _batch_id) "
        f"select {cols}, ?::timestamp, ? from {src}",
        [loaded_at.replace(tzinfo=None), batch_id],
    )
    after = con.execute(f"select count(*) from raw.{table}").fetchone()[0]
    return after - before


def load_batch(
    db_path: str,
    batch_dir: Path,
    batch_id: int,
    reset: bool = False,
    loaded_at: datetime | None = None,
) -> dict[str, int]:
    """Load every CSV in ``batch_dir``. ``reset`` drops the raw schema first."""
    loaded_at = loaded_at or datetime.now(UTC)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    with duckdb.connect(db_path) as con:
        if reset:
            con.execute("drop schema if exists raw cascade")
        for csv_path in sorted(batch_dir.glob("*.csv")):
            counts[csv_path.stem] = load_csv(con, csv_path, batch_id, loaded_at)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Load raw CSV extracts into DuckDB")
    parser.add_argument("--batch", type=int, choices=[1, 2], default=1)
    parser.add_argument("--raw-dir", type=Path, default=REPO_ROOT / "data" / "raw")
    parser.add_argument("--reset", action="store_true", help="drop raw schema first")
    args = parser.parse_args()
    counts = load_batch(
        duckdb_path(), args.raw_dir / f"batch_{args.batch}", args.batch, reset=args.reset
    )
    for table, n in counts.items():
        print(f"loaded {n:>7} rows into raw.{table}")


if __name__ == "__main__":
    main()
