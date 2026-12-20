from saas_dq.privacy import forget_account


def setup_tables(con):
    con.execute("create schema raw")
    con.execute("create schema dev_marts")
    con.execute(
        "create table raw.app_accounts (account_id varchar, email varchar, account_name varchar)"
    )
    con.execute(
        "insert into raw.app_accounts values ('acc_1', 'a@x.example', 'A Inc'), "
        "('acc_1', 'old@x.example', 'A Inc'), ('acc_2', 'b@y.example', 'B Inc')"
    )
    con.execute("create table raw.product_events (event_id varchar, account_id varchar)")
    con.execute("insert into raw.product_events values ('e1', 'acc_1'), ('e2', 'acc_2')")
    con.execute("create table dev_marts.fct_product_events as select * from raw.product_events")


def test_forget_account_scrubs_every_version_and_logs(con):
    setup_tables(con)
    report = forget_account(con, "acc_1", "REQ-1", target="dev")

    emails = con.execute(
        "select email, account_name from raw.app_accounts where account_id = 'acc_1'"
    ).fetchall()
    assert emails == [(None, "[erased]"), (None, "[erased]")]  # all historic versions
    assert (
        con.execute(
            "select count(*) from raw.product_events where account_id = 'acc_1'"
        ).fetchone()[0]
        == 0
    )
    assert (
        con.execute(
            "select count(*) from dev_marts.fct_product_events where account_id = 'acc_1'"
        ).fetchone()[0]
        == 0
    )
    # other customers untouched
    assert (
        con.execute("select email from raw.app_accounts where account_id = 'acc_2'").fetchone()[0]
        == "b@y.example"
    )
    # audit trail, skipping tables that don't exist (activity table)
    logged = con.execute(
        "select table_name, rows_changed from observability.privacy_requests order by 1"
    ).fetchall()
    assert logged == [
        ("dev_marts.fct_product_events", 1),
        ("raw.app_accounts", 2),
        ("raw.product_events", 1),
    ]
    assert report.total_rows == 4


def test_forget_account_is_idempotent(con):
    setup_tables(con)
    forget_account(con, "acc_1", "REQ-1")
    second = forget_account(con, "acc_1", "REQ-1")
    assert [a for a in second.actions if a[0] == "delete" and a[2]] == []
