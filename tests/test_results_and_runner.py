from datetime import timedelta

from saas_dq.checks import CheckResult, Status
from saas_dq.checks.base import utcnow
from saas_dq.config import resolve_table
from saas_dq.results import summary, write_results
from saas_dq.runner import main, run_suite


def test_resolve_table_mirrors_dbt_schema_macro():
    assert resolve_table("marts.fct_invoices", "dev") == "dev_marts.fct_invoices"
    assert resolve_table("marts.fct_invoices", "ci") == "ci_marts.fct_invoices"
    assert resolve_table("marts.fct_invoices", "prod") == "marts.fct_invoices"
    assert resolve_table("raw.billing_invoices", "dev") == "raw.billing_invoices"


def test_write_results_appends_history(con):
    r1 = CheckResult("c1", "freshness", "raw.t", Status.PASS, "ok")
    r2 = CheckResult("c2", "volume", "raw.t", Status.FAIL, "drop", observed_value=-5.2)
    assert write_results(con, [r1, r2], "run-a") == 2
    assert write_results(con, [r1], "run-b") == 1
    assert summary(con, "run-a") == {"pass": 1, "fail": 1}
    total = con.execute("select count(*) from observability.dq_results").fetchone()[0]
    assert total == 3


def test_run_suite_isolates_broken_checks(con):
    con.execute("create schema raw")
    con.execute("create table raw.t (_loaded_at timestamp)")
    con.execute("insert into raw.t values (?)", [utcnow() - timedelta(hours=1)])
    config = {
        "checks": [
            {"name": "fresh", "type": "freshness", "table": "raw.t", "column": "_loaded_at"},
            {"name": "broken", "type": "freshness", "table": "raw.missing", "column": "x"},
        ]
    }
    results = {r.check_name: r.status for r in run_suite(con, config, "dev", None)}
    assert results == {"fresh": Status.PASS, "broken": Status.ERROR}


def test_cli_exit_code_reflects_failures(tmp_path):
    import duckdb

    db = tmp_path / "w.duckdb"
    with duckdb.connect(str(db)) as c:
        c.execute("create schema raw")
        c.execute("create table raw.t (_loaded_at timestamp)")
        c.execute("insert into raw.t values (timestamp '2000-01-01')")  # very stale
    cfg = tmp_path / "checks.yml"
    cfg.write_text("checks:\n  - {name: f, type: freshness, table: raw.t, column: _loaded_at}\n")
    args = ["run", "--config", str(cfg), "--db", str(db), "--target", "dev"]
    assert main(args) == 1
    assert main([*args, "--fail-on", "never"]) == 0
