"""Runtime configuration, resolved from environment variables (12-factor style)."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Schemas that are NOT managed by dbt keep their names in every environment.
UNMANAGED_SCHEMAS = {"raw", "observability", "main"}


def duckdb_path() -> str:
    """Path of the DuckDB warehouse file (same env var the dbt profile reads)."""
    return os.environ.get("DUCKDB_PATH", str(REPO_ROOT / "warehouse" / "saas.duckdb"))


def dbt_target() -> str:
    """dbt target name: dev (default), ci or prod."""
    return os.environ.get("DBT_TARGET", "dev")


def resolve_table(logical_name: str, target: str | None = None) -> str:
    """Translate a logical ``schema.table`` into the physical relation for a target.

    This mirrors ``dbt/macros/utils/generate_schema_name.sql``:
    in ``prod`` a model configured with schema ``marts`` lands in ``marts``; in any
    other target it lands in ``<target>_marts`` (e.g. ``dev_marts``, ``ci_marts``),
    so developers and CI never overwrite production tables.
    """
    target = target or dbt_target()
    if "." not in logical_name:
        raise ValueError(f"expected 'schema.table', got {logical_name!r}")
    schema, table = logical_name.split(".", 1)
    if schema in UNMANAGED_SCHEMAS or target == "prod":
        return f"{schema}.{table}"
    return f"{target}_{schema}.{table}"
