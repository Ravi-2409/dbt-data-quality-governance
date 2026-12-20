# 06 - Data Observability

> Goal: understand the five pillars of data observability, the statistics behind
> anomaly detection, and how to turn checks into an operational practice (SLOs,
> circuit breakers, incident response). Implementation: `src/saas_dq/checks/`,
> `dq/checks.yml`, `observability.dq_results`, `dbt source freshness`.

## 1. Testing vs monitoring vs observability

- **Testing** asserts what you *know* must be true (`invoice_id` is unique). It finds
  known unknowns.
- **Monitoring** watches metrics you chose in advance and alerts on thresholds.
- **Observability** is the ability to understand the *state* of your data system from
  the signals it emits - enough history and metadata to detect and diagnose problems
  you did not anticipate (unknown unknowns): "events dropped 60% on Saturday", "the
  platform column became 40% NULL after a release".

Term origin: software observability (logs, metrics, traces). "Data downtime" -
periods when data is missing, wrong or late - is the data equivalent of an outage.

## 2. The five pillars

The widely used framing (popularized by Monte Carlo):

| Pillar | Question | In this repo |
|---|---|---|
| Freshness | is the data up to date? | `checks/freshness.py`, source freshness |
| Volume | is the amount of data expected? | `checks/volume.py`, row_count_anomaly |
| Distribution | are values in the expected range? | `checks/null_rate.py` |
| Schema | did the structure change? | `checks/schema_change.py` |
| Lineage | what is upstream/downstream? | dbt DAG, exposures, manifest |

```
        +-----------+   +--------+   +--------------+   +--------+   +---------+
 data ->| freshness |   | volume |   | distribution |   | schema |   | lineage |
        +-----+-----+   +---+----+   +------+-------+   +---+----+   +----+----+
              \_____________|_______________|_______________/            |
                            v                                            v
                 observability.dq_results (history)   ->   impact + root cause
                            v
                 alert / circuit breaker / dashboard
```

## 3. Freshness

**Definition**: `age = now - max(timestamp)`; compare with SLA thresholds.

Two places in this repo:

1. `dbt source freshness` - configured per source in `_app__sources.yml`:

   ```yaml
   config:
     loaded_at_field: _loaded_at
     freshness:
       warn_after: {count: 24, period: hour}
       error_after: {count: 48, period: hour}
   ```

   Event stream: warn after 6h. Plan catalog: `freshness: null` (static data has no
   SLA - alerting on it would be noise).
2. `checks/freshness.py` - the same idea for any table, plus edge cases:
   an empty table is FAIL ("no data is the stalest data"), and a timestamp in the
   future is WARN (clock skew is a data bug, not freshness).

**Which timestamp?** `_loaded_at` (when data arrived) measures the *pipeline*.
`max(occurred_at)` measures the *business process* (are events still happening?).
Both matter; they fail differently. A loader that runs but loads zero new rows keeps
`_loaded_at` fresh only if it writes a row - which is why volume is a separate pillar.

## 4. Volume and the z-score

**Question**: is today's row count normal compared with recent history?

The **z-score** standardizes a value against a distribution:

```
z = (x - mean) / stdev            history: last 28 daily counts
|z| >= 4.0  -> FAIL               x: count for the evaluated day
|z| >= 2.5  -> WARN
```

If counts were normally distributed, |z| >= 3 would happen ~0.3% of days by chance.
Real counts are not perfectly normal, so thresholds are tuned (here 2.5 / 4.0).

Worked example (from a real run): history mean 631.1, stdev 198.8, today 788:
`z = (788 - 631.1) / 198.8 = +0.79` -> PASS. If today had 40 rows:
`z = (40 - 631.1) / 198.8 = -2.97` -> WARN.

Implementation details in `evaluate_volume` that matter in practice:

- **Missing days count as 0.** A day with no rows does not appear in a
  `GROUP BY date` result; if you ignore it, the outage disappears from the history.
- **Minimum history** (`min_history_days`): with 3 data points stdev is meaningless;
  return WARN "insufficient history" rather than a confident verdict.
- **Constant history** (stdev 0): any deviation is infinitely anomalous; handled
  explicitly to avoid division by zero.
- **Seasonality** (`same_weekday: true`): product usage is weekly-seasonal
  (weekends ~40% of weekdays). A Saturday compared with all days looks low but
  normal; worse, a Saturday with *weekday* volume (bot traffic) looks normal too. The
  test `test_same_weekday_catches_what_global_zscore_misses` shows a case the global
  z-score passes and the same-weekday z-score fails.
- **Evaluate complete days.** A partial "today" always looks like a drop. The
  generator's batch 2 represents *yesterday*, and `reporting_date()` defaults to
  yesterday for the same reason.

Beyond z-scores (know they exist):

- **Robust statistics**: median and MAD (median absolute deviation) instead of mean
  and stdev - one past outage no longer inflates the stdev and hides the next one.
- **IQR fences**: flag values outside `[Q1 - 1.5 IQR, Q3 + 1.5 IQR]`.
- **Forecasting models** (Prophet, ARIMA, seasonal decomposition) for trend +
  seasonality; what commercial tools mostly use.
- **Relative change** (`|today/yesterday - 1| > 50%`) - simple, noisy.

The dbt generic test `row_count_anomaly` is the same z-score inside dbt (no zero
filling, no seasonality) - good enough as a build-time guard on sources.

## 5. Distribution: null-rate drift

Distribution checks ask whether the *values* changed, not just their count. The
cheapest, highest-value one is **null rate**:

```
baseline = null rate over the 14 days before the recent window
current  = null rate over the last N days (here 1)
FAIL if current - baseline > 5 percentage points; WARN above half of that
```

Why absolute percentage points and not a ratio: ratios explode near zero
(0.1% -> 0.3% is "3x" and harmless), while 1% -> 41% is the real incident. Empty
strings count as NULL (`nullif(trim(col), '')`), because raw VARCHAR data rarely uses
real NULLs consistently.

In batch 2 the simulated SDK release sets `platform` to empty for 40% of events.
`make day2` reports:

```
FAIL  raw_events_platform_null_drift  null rate 0.00% -> 39.12% (+39.1 pp)
```

Note the dbt test `accepted_values` on `platform` still **passes** (NULLs are ignored
by accepted_values), and `not_null` was never declared on it - exactly the "unknown
unknown" observability exists for.

Other distribution metrics to know: distinct count (cardinality collapse - all events
suddenly from one account), min/max/mean/percentiles of numeric columns, share of
each category, and drift statistics such as **PSI** (population stability index) and
the **Kolmogorov-Smirnov** test - common in ML feature monitoring.

## 6. Schema change detection

`checks/schema_change.py` stores each observed schema in
`observability.schema_snapshots` and diffs the current one against the last:

| Change | Status | Why |
|---|---|---|
| column added | WARN | usually safe, someone should know |
| column removed | FAIL | breaks every consumer of it |
| type changed | FAIL | silent truncation / cast errors |
| first observation | PASS | baseline captured |

Day 2 adds `app_version` to the event extract. The loader evolves the raw table, the
staging model is unaffected (explicit column list), and the check reports
`WARN raw_events_schema added=['app_version']`. Adopting the column is now a
deliberate change: add it to staging, the mart, its docs and its contract.

The snapshot is only written when something changed, so the table stays small and
doubles as a **schema history** ("when did this column appear?").

## 7. Lineage - the fifth pillar

Lineage does not detect anything by itself; it makes the other four actionable:

- **Impact analysis** (downstream): `platform` broke in `raw.product_events` -> which
  models and exposures read it? `dbt ls -s source:product.events+` lists them; the
  exposures show the dashboard and the churn model are affected.
- **Root cause** (upstream): `rpt_saas_metrics_monthly` looks wrong -> walk `+` up to
  the first node whose checks failed.

See `docs/07` for column-level lineage and catalogs.

## 8. Storing results: `observability.dq_results`

Every run of `python -m saas_dq run` appends rows:

```
run_id | checked_at | check_type | check_name | table_name | column_name | status |
observed_value | threshold | message
```

Keeping history (not just the latest result) enables:

```sql
-- pass rate per check over time
select check_name, count(*) filter (where status = 'pass') * 1.0 / count(*) as pass_rate
from observability.dq_results group by 1 order by 2;

-- when did the platform drift start?
select checked_at, observed_value from observability.dq_results
where check_name = 'raw_events_platform_null_drift' order by 1;
```

The dbt side writes `observability.dbt_run_results` from the `on-run-end` hook
(`macros/governance/log_run_results.sql`): status and duration of every model and
test per invocation - enough to chart "slowest models" or "tests failing most often".

## 9. From checks to operations

### SLIs, SLOs, SLAs for data

- **SLI** (indicator): measured value - "hours since last load of fct_invoices".
- **SLO** (objective): internal target - "fct_invoices is < 24h old 99% of days".
- **SLA** (agreement): promise to consumers with consequences - in the data contract.

### Circuit breaker

The CLI exits with code 1 when any result reaches `--fail-on` (default `fail`). In an
orchestrator:

```
ingest -> dbt build -> saas_dq run --fail-on fail -> publish (BI extract, reverse ETL)
                              |
                         exit 1 = stop here; yesterday's data stays published
```

Showing yesterday's correct numbers is better than today's wrong ones. The singular
test `assert_quarantine_rate_below_threshold` is a circuit breaker inside dbt.

### Incident response runbook (short version)

1. **Detect**: alert with check name, table, observed value, threshold, owner.
2. **Triage**: severity by impact - use lineage/exposures to see who is affected.
3. **Communicate**: tell consumers early ("MRR dashboard stale, investigating").
4. **Mitigate**: stop propagation (circuit breaker), roll back, or quarantine.
5. **Fix** root cause; backfill (`--full-refresh` or targeted reprocessing).
6. **Learn**: blameless post-mortem; add the test/check that would have caught it.

Metrics for the program itself: number of incidents, **time to detection** (TTD),
**time to resolution** (TTR), and the share detected by checks vs by humans.

## 10. Tools landscape

| Tool | Type |
|---|---|
| Monte Carlo, Bigeye, Metaplane, Anomalo | commercial observability (ML monitors) |
| Elementary | open-source dbt-native observability package |
| Soda, Great Expectations | check frameworks (see `docs/11`) |
| re_data, dbt source freshness | open-source / built-in basics |
| Datadog Data Jobs, OpenLineage + Marquez | pipeline/lineage observability |

What this repo builds by hand is a miniature of these: checks + result history +
exit codes. In an interview, say you know how it works inside *and* when you would
buy instead of build (many tables, ML-based thresholds, column-level lineage, UI).

## Check yourself

1. Name the five pillars and the question each answers.
2. Compute the z-score: mean 1000, stdev 100, today 620. What status?
3. Why must missing days be counted as 0 in volume history?
4. Why does `accepted_values` not catch the platform incident?
5. Why is a removed column FAIL but an added column only WARN?
6. What is a circuit breaker and why is stale-but-correct better than fresh-but-wrong?
7. One weakness of mean/stdev z-scores, and an alternative.

**Answers**

1. Freshness (up to date?), volume (expected amount?), distribution (values as
   expected?), schema (structure changed?), lineage (what's affected / where from?).
2. z = (620 - 1000) / 100 = -3.8 -> WARN with thresholds 2.5/4.0 (FAIL at 4.0).
3. `GROUP BY date` omits days with no rows; ignoring them hides exactly the outages you
   are trying to detect and biases the mean upward.
4. `accepted_values` ignores NULLs, and no `not_null` test exists on `platform`; only a
   distribution check comparing against history notices the jump.
5. Removal breaks every consumer that selects the column; an addition is invisible to
   consumers using explicit column lists, but should be known and adopted
   deliberately.
6. A step that stops downstream publication when checks fail. Consumers keep the last
   good data and decisions are not made on wrong numbers; wrong data that was already
   acted on is far costlier than a delay.
7. Outliers in history inflate the stdev and mask later anomalies; use median/MAD,
   IQR, or a seasonal forecasting model.
