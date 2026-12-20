"""Data contracts: a YAML agreement between a data producer and its consumers.

A contract file (see ``contracts/*.yml``) states *what consumers can rely on*: the
schema (names + types), semantics (required, unique, allowed values, ranges, patterns),
governance metadata (owner, PII classification, masking) and service levels (freshness,
minimum volume). This module does two separate things:

1. ``parse_contract``     - validates the contract *document* itself (is it well formed?)
2. ``validate_contract``  - validates the *data* in the warehouse against the contract

The format is a simplified version of the Open Data Contract Standard (ODCS).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import yaml

from saas_dq.checks.base import CheckResult, Status, utcnow
from saas_dq.checks.freshness import evaluate_freshness

CLASSIFICATIONS = {"public", "internal", "confidential", "pii", "restricted"}
MASKING = {"none", "hash", "partial", "redact"}
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
TYPE_ALIASES = {
    "string": "VARCHAR",
    "text": "VARCHAR",
    "varchar": "VARCHAR",
    "int": "INTEGER",
    "integer": "INTEGER",
    "bigint": "BIGINT",
    "float": "DOUBLE",
    "double": "DOUBLE",
    "boolean": "BOOLEAN",
    "bool": "BOOLEAN",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}


class ContractSpecError(ValueError):
    """The contract document is malformed. ``problems`` lists every issue found."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class ColumnSpec:
    name: str
    type: str
    required: bool = False
    unique: bool = False
    classification: str = "internal"
    masking: str = "none"
    allowed_values: list[Any] | None = None
    min: float | None = None
    max: float | None = None
    pattern: str | None = None
    description: str = ""


@dataclass
class Contract:
    id: str
    version: str
    owner: str
    table: str  # logical name, e.g. marts.fct_invoices
    columns: list[ColumnSpec]
    freshness_column: str | None = None
    max_age_hours: float | None = None
    min_row_count: int | None = None
    raw: dict = field(default_factory=dict, repr=False)


def normalize_type(data_type: str) -> str:
    """'decimal(18, 2)' -> 'DECIMAL(18,2)', 'string' -> 'VARCHAR'."""
    t = data_type.strip().lower().replace(" ", "")
    return TYPE_ALIASES.get(t, t.upper())


def parse_contract(doc: dict) -> Contract:
    """Validate the structure of a contract document and return a typed object."""
    problems: list[str] = []
    if not isinstance(doc, dict):
        raise ContractSpecError(["contract must be a YAML mapping"])
    if doc.get("kind") != "DataContract":
        problems.append("kind must be 'DataContract'")
    for key in ("apiVersion", "id", "info", "dataset", "columns"):
        if key not in doc:
            problems.append(f"missing top-level key '{key}'")
    info = doc.get("info") or {}
    for key in ("title", "version", "owner"):
        if not info.get(key):
            problems.append(f"info.{key} is required")
    if info.get("version") and not SEMVER.match(str(info["version"])):
        problems.append(f"info.version '{info['version']}' is not semantic (x.y.z)")
    dataset = doc.get("dataset") or {}
    if "." not in str(dataset.get("table", "")):
        problems.append("dataset.table must look like 'schema.table'")

    columns: list[ColumnSpec] = []
    seen: set[str] = set()
    raw_cols = doc.get("columns") or []
    if not raw_cols:
        problems.append("columns must be a non-empty list")
    for i, col in enumerate(raw_cols):
        where = f"columns[{i}]"
        if not isinstance(col, dict) or not col.get("name") or not col.get("type"):
            problems.append(f"{where} needs 'name' and 'type'")
            continue
        name = col["name"]
        if name in seen:
            problems.append(f"{where} duplicate column '{name}'")
        seen.add(name)
        cls = col.get("classification", "internal")
        if cls not in CLASSIFICATIONS:
            problems.append(f"{where} classification '{cls}' not in {sorted(CLASSIFICATIONS)}")
        masking = col.get("masking", "none")
        if masking not in MASKING:
            problems.append(f"{where} masking '{masking}' not in {sorted(MASKING)}")
        if cls == "pii" and masking == "none":
            problems.append(f"{where} '{name}' is PII and must declare a masking policy")
        if col.get("pattern"):
            try:
                re.compile(col["pattern"])
            except re.error as exc:
                problems.append(f"{where} invalid regex: {exc}")
        known = {f for f in ColumnSpec.__dataclass_fields__}
        unknown = set(col) - known
        if unknown:
            problems.append(f"{where} unknown keys {sorted(unknown)}")
            continue
        columns.append(ColumnSpec(**col))

    sla = doc.get("sla") or {}
    fresh = sla.get("freshness") or {}
    if fresh and (fresh.get("column") not in seen or not fresh.get("max_age_hours")):
        problems.append("sla.freshness needs a contract column and max_age_hours")
    if problems:
        raise ContractSpecError(problems)
    return Contract(
        id=doc["id"],
        version=str(info["version"]),
        owner=info["owner"],
        table=dataset["table"],
        columns=columns,
        freshness_column=fresh.get("column"),
        max_age_hours=fresh.get("max_age_hours"),
        min_row_count=sla.get("min_row_count"),
        raw=doc,
    )


def load_contract(path: Path) -> Contract:
    with path.open(encoding="utf-8") as fh:
        return parse_contract(yaml.safe_load(fh))


def _sql_literal(value: Any) -> str:
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def validate_contract(
    con: duckdb.DuckDBPyConnection, contract: Contract, physical_table: str
) -> list[CheckResult]:
    """Run every rule of ``contract`` against ``physical_table``."""
    results: list[CheckResult] = []

    def add(
        rule: str,
        status: Status,
        msg: str,
        column: str | None = None,
        observed: float | None = None,
    ) -> None:
        results.append(
            CheckResult(
                check_name=f"{contract.id}:{column or 'table'}:{rule}",
                check_type="contract",
                table_name=physical_table,
                column_name=column,
                status=status,
                message=msg,
                observed_value=observed,
                threshold=f"contract v{contract.version}",
            )
        )

    schema, name = physical_table.split(".", 1)
    actual = dict(
        con.execute(
            "select column_name, data_type from information_schema.columns "
            "where table_schema = ? and table_name = ?",
            [schema, name],
        ).fetchall()
    )
    if not actual:
        add("exists", Status.ERROR, "table not found")
        return results

    # 1) schema: every promised column exists with the promised type
    for col in contract.columns:
        if col.name not in actual:
            add("schema", Status.FAIL, "column missing", col.name)
        elif normalize_type(actual[col.name]) != normalize_type(col.type):
            add("schema", Status.FAIL, f"type {actual[col.name]} != contract {col.type}", col.name)
    undocumented = sorted(set(actual) - {c.name for c in contract.columns})
    add(
        "schema",
        Status.WARN if undocumented else Status.PASS,
        f"undocumented columns: {undocumented}" if undocumented else "schema matches",
    )

    # 2) semantics, one query per rule (cheap on a columnar engine)
    for col in contract.columns:
        if col.name not in actual:
            continue
        q = f'"{col.name}"'
        rules: list[tuple[str, str]] = []
        if col.required:
            rules.append(("required", f"{q} is null"))
        if col.allowed_values is not None:
            values = ", ".join(_sql_literal(v) for v in col.allowed_values)
            rules.append(("allowed_values", f"{q} is not null and {q} not in ({values})"))
        if col.min is not None:
            rules.append(("min", f"{q} < {col.min}"))
        if col.max is not None:
            rules.append(("max", f"{q} > {col.max}"))
        if col.pattern:
            rules.append(
                (
                    "pattern",
                    f"{q} is not null and not regexp_full_match("
                    f"cast({q} as varchar), {_sql_literal(col.pattern)})",
                )
            )
        for rule, predicate in rules:
            bad = con.execute(
                f"select count(*) from {physical_table} where {predicate}"
            ).fetchone()[0]
            add(
                rule,
                Status.FAIL if bad else Status.PASS,
                f"{bad} violating rows",
                col.name,
                float(bad),
            )
        if col.unique:
            dupes = con.execute(
                f"select count(*) from (select {q} from {physical_table} "
                f"where {q} is not null group by 1 having count(*) > 1)"
            ).fetchone()[0]
            add(
                "unique",
                Status.FAIL if dupes else Status.PASS,
                f"{dupes} duplicated keys",
                col.name,
                float(dupes),
            )

    # 3) service levels
    n = con.execute(f"select count(*) from {physical_table}").fetchone()[0]
    if contract.min_row_count is not None:
        ok = n >= contract.min_row_count
        add(
            "min_row_count",
            Status.PASS if ok else Status.FAIL,
            f"{n} rows (min {contract.min_row_count})",
            observed=float(n),
        )
    if contract.freshness_column in actual and contract.max_age_hours:
        latest = con.execute(
            f'select max(try_cast("{contract.freshness_column}" as timestamp)) '
            f"from {physical_table}"
        ).fetchone()[0]
        status, age, msg = evaluate_freshness(
            latest, utcnow(), contract.max_age_hours, contract.max_age_hours
        )
        add("freshness", status, msg, contract.freshness_column, age)
    return results
