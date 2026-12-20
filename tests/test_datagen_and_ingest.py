import csv
from datetime import date

import duckdb

from saas_dq.datagen import add_months, build_batch1, generate
from saas_dq.ingest import load_batch

AS_OF = date(2026, 6, 30)


def read(path):
    with path.open() as fh:
        return list(csv.DictReader(fh))


def test_add_months_clamps_day():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)


def test_generation_is_deterministic(tmp_path):
    generate(tmp_path / "a", seed=7, as_of=AS_OF, n_accounts=40, batch=1)
    generate(tmp_path / "b", seed=7, as_of=AS_OF, n_accounts=40, batch=1)
    for name in ("app_accounts", "billing_invoices", "product_events"):
        a = (tmp_path / "a" / "batch_1" / f"{name}.csv").read_bytes()
        b = (tmp_path / "b" / "batch_1" / f"{name}.csv").read_bytes()
        assert a == b


def test_quality_issues_are_injected():
    sim, issues = build_batch1(seed=42, as_of=AS_OF, n_accounts=120)
    for key in (
        "accounts_duplicate_id",
        "invoices_negative_amount",
        "invoices_future_date",
        "payments_orphan_invoice",
        "events_duplicate_id",
        "subscriptions_orphan_account",
    ):
        assert issues.get(key, 0) > 0, key
    ids = [r["account_id"] for r in sim.data.tables["app_accounts"]]
    assert len(ids) > len(set(ids))  # duplicates really are there
    assert any(int(r["amount_cents"]) < 0 for r in sim.data.tables["billing_invoices"])


def test_batch1_has_no_data_on_or_after_as_of():
    sim, _ = build_batch1(seed=42, as_of=AS_OF, n_accounts=60)
    normal = [
        r
        for r in sim.data.tables["billing_invoices"]
        if not r["invoice_date"].startswith(str(AS_OF.year + 1))
    ]
    assert all(r["invoice_date"] < AS_OF.isoformat() for r in normal)


def test_batch2_introduces_schema_drift(tmp_path):
    generate(tmp_path, seed=42, as_of=AS_OF, n_accounts=60, batch=2)
    header = next(csv.reader((tmp_path / "batch_2" / "product_events.csv").open()))
    assert header[-1] == "app_version"


def test_ingest_appends_and_evolves_schema(tmp_path):
    generate(tmp_path, seed=42, as_of=AS_OF, n_accounts=60, batch=1)
    generate(tmp_path, seed=42, as_of=AS_OF, n_accounts=60, batch=2)
    db = str(tmp_path / "w.duckdb")
    first = load_batch(db, tmp_path / "batch_1", 1, reset=True)
    second = load_batch(db, tmp_path / "batch_2", 2)
    with duckdb.connect(db) as con:
        cols = [r[0] for r in con.execute("describe raw.product_events").fetchall()]
        n = con.execute("select count(*) from raw.product_events").fetchone()[0]
        batches = con.execute(
            "select count(distinct _batch_id) from raw.product_events"
        ).fetchone()[0]
    assert "app_version" in cols and "_loaded_at" in cols
    assert n == first["product_events"] + second["product_events"]
    assert batches == 2
