from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from saas_dq.checks import Status
from saas_dq.contracts import (
    ContractSpecError,
    load_contract,
    normalize_type,
    parse_contract,
    validate_contract,
)

ROOT = Path(__file__).resolve().parents[1]

VALID = {
    "apiVersion": "v1",
    "kind": "DataContract",
    "id": "test.orders",
    "info": {"title": "Orders", "version": "1.0.0", "owner": "team-x"},
    "dataset": {"table": "marts.orders"},
    "columns": [
        {
            "name": "order_id",
            "type": "varchar",
            "required": True,
            "unique": True,
            "pattern": "ord_[0-9]+",
        },
        {"name": "amount", "type": "decimal(18,2)", "min": 0},
        {"name": "status", "type": "string", "allowed_values": ["new", "done"]},
        {"name": "email", "type": "varchar", "classification": "pii", "masking": "hash"},
        {"name": "loaded_at", "type": "timestamp"},
    ],
    "sla": {"min_row_count": 2, "freshness": {"column": "loaded_at", "max_age_hours": 24}},
}


def test_repo_contracts_are_valid():
    paths = sorted((ROOT / "contracts").glob("*.yml"))
    assert paths, "expected contract files in contracts/"
    for path in paths:
        contract = load_contract(path)
        assert contract.columns and contract.owner


def test_parse_valid_contract():
    c = parse_contract(deepcopy(VALID))
    assert c.id == "test.orders" and len(c.columns) == 5
    assert c.max_age_hours == 24


@pytest.mark.parametrize(
    ("mutate", "expected_problem"),
    [
        (lambda d: d.update(kind="Contract"), "kind must be"),
        (lambda d: d["info"].update(version="v1"), "not semantic"),
        (lambda d: d["info"].pop("owner"), "info.owner"),
        (lambda d: d["dataset"].update(table="orders"), "schema.table"),
        (lambda d: d["columns"][3].update(masking="none"), "must declare a masking"),
        (lambda d: d["columns"][0].update(classification="secret"), "classification"),
        (lambda d: d["columns"].append({"name": "order_id", "type": "int"}), "duplicate"),
        (lambda d: d["columns"][0].update(pattern="("), "invalid regex"),
        (lambda d: d["columns"][0].update(nullable=False), "unknown keys"),
        (lambda d: d["sla"]["freshness"].update(column="nope"), "sla.freshness"),
    ],
)
def test_spec_errors(mutate, expected_problem):
    doc = deepcopy(VALID)
    mutate(doc)
    with pytest.raises(ContractSpecError) as exc:
        parse_contract(doc)
    assert any(expected_problem in p for p in exc.value.problems)


def test_all_problems_reported_at_once():
    doc = deepcopy(VALID)
    doc["kind"] = "x"
    doc["info"]["version"] = "1"
    with pytest.raises(ContractSpecError) as exc:
        parse_contract(doc)
    assert len(exc.value.problems) >= 2


def test_normalize_type():
    assert normalize_type("decimal(18, 2)") == "DECIMAL(18,2)"
    assert normalize_type("string") == normalize_type("VARCHAR") == "VARCHAR"
    assert normalize_type("int") == "INTEGER"


def make_table(con, rows):
    con.execute("create schema marts")
    con.execute("""create table marts.orders (order_id varchar, amount decimal(18,2),
                   status varchar, email varchar, loaded_at timestamp)""")
    con.executemany("insert into marts.orders values (?, ?, ?, ?, now()::timestamp)", rows)


def test_validate_clean_data_passes(con):
    make_table(con, [("ord_1", 10, "new", "h1"), ("ord_2", 0, "done", "h2")])
    results = validate_contract(con, parse_contract(deepcopy(VALID)), "marts.orders")
    bad = [r for r in results if r.status is not Status.PASS]
    assert not bad, [r.message for r in bad]


def test_validate_detects_violations(con):
    make_table(
        con, [("ord_1", -5, "new", None), ("ord_1", 3, "lost", None), ("BAD", 1, "done", None)]
    )
    results = {
        r.check_name: r
        for r in validate_contract(con, parse_contract(deepcopy(VALID)), "marts.orders")
    }
    assert results["test.orders:order_id:unique"].status is Status.FAIL
    assert results["test.orders:order_id:pattern"].observed_value == 1
    assert results["test.orders:amount:min"].status is Status.FAIL
    assert results["test.orders:status:allowed_values"].status is Status.FAIL


def test_validate_detects_schema_drift(con):
    con.execute("create schema marts")
    con.execute("create table marts.orders (order_id varchar, amount double, extra int)")
    results = validate_contract(con, parse_contract(deepcopy(VALID)), "marts.orders")
    messages = {
        (r.column_name, r.status): r.message for r in results if r.check_name.endswith(":schema")
    }
    assert messages[("amount", Status.FAIL)].startswith("type DOUBLE")
    assert messages[("status", Status.FAIL)] == "column missing"
    assert "extra" in messages[(None, Status.WARN)]


def test_validate_missing_table(con):
    results = validate_contract(con, parse_contract(deepcopy(VALID)), "marts.orders")
    assert results[0].status is Status.ERROR


def test_contract_yaml_roundtrip(tmp_path):
    path = tmp_path / "c.yml"
    path.write_text(yaml.safe_dump(VALID))
    assert load_contract(path).id == "test.orders"
