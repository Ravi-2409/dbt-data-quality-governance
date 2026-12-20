from saas_dq.checks import Status, diff_schemas, run_schema_change


def test_diff_detects_all_change_kinds():
    old = {"id": "VARCHAR", "amount": "INTEGER", "legacy": "VARCHAR"}
    new = {"ID": "varchar", "amount": "BIGINT", "app_version": "VARCHAR"}
    diff = diff_schemas(old, new)
    assert diff.added == ["app_version"]
    assert diff.removed == ["legacy"]
    assert diff.type_changed == {"amount": ("INTEGER", "BIGINT")}
    assert diff.is_breaking


def test_identical_schemas():
    diff = diff_schemas({"a": "INT"}, {"A": "int"})
    assert diff.is_empty and not diff.is_breaking


def test_lifecycle_baseline_then_additive_then_breaking(con):
    con.execute("create schema raw")
    con.execute("create table raw.events (event_id varchar, platform varchar)")

    first = run_schema_change(con, "events_schema", "raw.events")
    assert first.status is Status.PASS and "baseline" in first.message

    assert run_schema_change(con, "events_schema", "raw.events").status is Status.PASS

    con.execute("alter table raw.events add column app_version varchar")
    added = run_schema_change(con, "events_schema", "raw.events")
    assert added.status is Status.WARN and "app_version" in added.message

    con.execute("alter table raw.events drop column platform")
    removed = run_schema_change(con, "events_schema", "raw.events")
    assert removed.status is Status.FAIL and "platform" in removed.message


def test_missing_table_is_an_error(con):
    assert run_schema_change(con, "x", "main.does_not_exist").status is Status.ERROR
