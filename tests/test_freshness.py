from datetime import datetime, timedelta

import pytest

from saas_dq.checks import Status, evaluate_freshness, run_freshness

NOW = datetime(2026, 6, 30, 12, 0, 0)


@pytest.mark.parametrize(
    ("age_hours", "expected"),
    [
        (1, Status.PASS),
        (23.9, Status.PASS),
        (24, Status.WARN),
        (47, Status.WARN),
        (48, Status.FAIL),
        (500, Status.FAIL),
    ],
)
def test_thresholds(age_hours, expected):
    status, age, _ = evaluate_freshness(NOW - timedelta(hours=age_hours), NOW, 24, 48)
    assert status is expected
    assert age == pytest.approx(age_hours)


def test_empty_table_is_a_failure():
    status, age, msg = evaluate_freshness(None, NOW, 24, 48)
    assert status is Status.FAIL and age is None and "empty" in msg


def test_future_timestamp_warns():
    status, age, _ = evaluate_freshness(NOW + timedelta(hours=3), NOW, 24, 48)
    assert status is Status.WARN and age < 0


def test_warn_must_not_exceed_error():
    with pytest.raises(ValueError):
        evaluate_freshness(NOW, NOW, 48, 24)


def test_run_freshness(con):
    con.execute("create table t (_loaded_at timestamp)")
    con.execute("insert into t values (?)", [NOW - timedelta(hours=30)])
    result = run_freshness(con, "t_fresh", "t", "_loaded_at", 24, 48, now=NOW)
    assert result.status is Status.WARN
    assert result.observed_value == pytest.approx(30)
