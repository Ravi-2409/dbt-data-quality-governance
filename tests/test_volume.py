from datetime import date, timedelta

import pytest

from saas_dq.checks import Status, evaluate_volume, run_volume

DAY = date(2026, 6, 30)


def history(values: list[int], end: date = DAY) -> dict[date, int]:
    """values[-1] is the evaluation day; earlier values are the preceding days."""
    start = end - timedelta(days=len(values) - 1)
    return {start + timedelta(days=i): v for i, v in enumerate(values)}


def test_normal_day_passes():
    status, z, _ = evaluate_volume(history([100, 102, 98, 101, 99, 100, 103, 101]), DAY)
    assert status is Status.PASS
    assert abs(z) < 1


def test_volume_drop_fails():
    status, z, msg = evaluate_volume(history([100, 102, 98, 101, 99, 100, 103, 10]), DAY)
    assert status is Status.FAIL
    assert z < -4
    assert "z=" in msg


def test_moderate_spike_warns():
    counts = history([100, 110, 90, 105, 95, 100, 108, 92, 127])
    status, z, _ = evaluate_volume(counts, DAY, warn_z=2.5, fail_z=4.0)
    assert status is Status.WARN
    assert 2.5 <= z < 4.0


def test_missing_days_count_as_zero():
    counts = history([100] * 10)
    del counts[DAY - timedelta(days=3)]  # a silent day inside the history window
    status, _, msg = evaluate_volume(counts, DAY)
    assert "sd" in msg  # stdev > 0 because the gap became a 0
    assert status is Status.PASS


def test_constant_history():
    assert evaluate_volume(history([50] * 8), DAY)[0] is Status.PASS
    status, z, _ = evaluate_volume(history([50] * 7 + [51]), DAY)
    assert status is Status.FAIL and z == float("inf")


def test_insufficient_history_warns():
    status, z, msg = evaluate_volume(history([100, 100, 100]), DAY, min_history=7)
    assert status is Status.WARN and z is None
    assert "history points" in msg


def test_same_weekday_catches_what_global_zscore_misses():
    # Weekdays ~1000 rows, weekends ~100. On Saturday 2026-06-27 we get 1000 rows
    # (e.g. bot traffic). Against ALL days that looks normal; against Saturdays only
    # it is a huge anomaly. Weekly seasonality hides incidents from naive z-scores.
    saturday = date(2026, 6, 27)
    counts = {}
    for i in range(1, 43):
        d = saturday - timedelta(days=i)
        counts[d] = (100 + i % 3) if d.weekday() >= 5 else (1000 + i % 7)
    counts[saturday] = 1000
    assert evaluate_volume(counts, saturday)[0] is Status.PASS
    status, z, _ = evaluate_volume(counts, saturday, same_weekday=True, min_history=4)
    assert status is Status.FAIL and z > 4


def test_invalid_thresholds():
    with pytest.raises(ValueError):
        evaluate_volume(history([1, 2, 3]), DAY, warn_z=5, fail_z=3)


def test_run_volume_against_duckdb(con):
    con.execute("create table events (occurred_at varchar)")
    rows = []
    for i in range(20):
        d = DAY - timedelta(days=20 - i)
        rows += [(f"{d} 10:00:00",)] * 100
    rows += [(f"{DAY} 09:00:00",)] * 5  # the incident: almost nothing today
    con.executemany("insert into events values (?)", rows)
    result = run_volume(con, "events_volume", "events", "occurred_at", evaluation_day=DAY)
    assert result.status is Status.FAIL
    assert result.check_type == "volume"
