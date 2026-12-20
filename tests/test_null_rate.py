from datetime import date, timedelta

from saas_dq.checks import Status, evaluate_null_drift, run_null_rate_drift


def test_stable_rate_passes():
    assert evaluate_null_drift(0.02, 0.025, max_abs_increase=0.05)[0] is Status.PASS


def test_small_increase_warns():
    status, msg = evaluate_null_drift(0.02, 0.06, max_abs_increase=0.05)
    assert status is Status.WARN
    assert "+4.0 pp" in msg


def test_spike_fails():
    assert evaluate_null_drift(0.0, 0.40, max_abs_increase=0.05)[0] is Status.FAIL


def test_decrease_is_fine():
    assert evaluate_null_drift(0.30, 0.01)[0] is Status.PASS


def test_missing_windows_warn():
    assert evaluate_null_drift(None, 0.1)[0] is Status.WARN
    assert evaluate_null_drift(0.1, None)[0] is Status.WARN


def test_run_null_rate_drift_detects_sdk_bug(con):
    con.execute("create table events (platform varchar, occurred_at varchar)")
    latest = date.today() - timedelta(days=1)
    rows = []
    for i in range(1, 15):
        d = latest - timedelta(days=i)
        rows += [("web", f"{d} 08:00:00")] * 50
    # today: 40% of events lose their platform; empty string counts as null too
    rows += [("web", f"{latest} 08:00:00")] * 30
    rows += [("", f"{latest} 08:00:00")] * 10 + [(None, f"{latest} 08:00:00")] * 10
    con.executemany("insert into events values (?, ?)", rows)
    result = run_null_rate_drift(con, "platform_drift", "events", "platform", "occurred_at")
    assert result.status is Status.FAIL
    assert result.observed_value == 0.4
