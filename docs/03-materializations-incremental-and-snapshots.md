# 03 - Materializations, Incremental Models and Snapshots

> Goal: choose the right materialization for each model, build incremental models that
> are *correct* (not just fast), and understand SCD Type 2 snapshots. This is the most
> common deep-dive topic in analytics engineering interviews.

## 1. What a materialization is

A dbt model is just a `SELECT`. The **materialization** decides what dbt wraps around
it:

| Materialization | DDL dbt generates | Data stored? |
|---|---|---|
| `view` | `create or replace view x as select ...` | no, query runs on read |
| `table` | `create table x as select ...` (swap) | yes, rebuilt fully |
| `ephemeral` | nothing; inlined as a CTE | no |
| `incremental` | first: `create table`; then `merge`/`insert` | yes, updated |
| `materialized_view` | warehouse-managed MV / dynamic table | yes, auto-refreshed |
| snapshot | special SCD2 table | yes, history |

### Choosing (the cost/latency/freshness triangle)

```
             cheap to build            cheap to query
 view  -------------------------->  (pays at every read)
 table   pays full rebuild each run  ------------------>  fast reads
 incr.   pays only for new data  --  fast reads  --  but complex & stateful
```

Rules used in this repo (`dbt/dbt_project.yml`):

- **staging -> view.** Light transformations over raw; always fresh, no storage.
  On a large warehouse you may switch heavy staging models (big dedups) to tables.
- **intermediate -> view**, except `int_accounts__enriched` (**ephemeral**, a tiny
  reusable join) and `int_billing__quarantine` (**table**, because humans query it).
- **marts -> table**, and **incremental** where the data is large and grows:
  `fct_invoices`, `fct_payments`, `fct_product_events`, `fct_account_activity_daily`.

Start with views/tables. Go incremental only when a full rebuild is too slow or too
expensive - incremental models are stateful, and state is where bugs live.

## 2. Incremental models: the mechanics

```sql
{{ config(materialized='incremental', incremental_strategy='merge',
          unique_key='invoice_id', on_schema_change='append_new_columns') }}

select ...
from {{ ref('int_billing__invoices_validated') }}
where dq_issue is null
{% if is_incremental() %}
  and loaded_at > (select coalesce(max(existing.loaded_at), '1900-01-01')
                   from {{ this }} as existing)
{% endif %}
```

`is_incremental()` is **true only if all three hold**: the model is configured as
incremental, the target table already exists, and the run is not `--full-refresh`.
So the *same* SQL builds the full table on the first run and only a delta afterwards.
`{{ this }}` is the relation of the model itself (the existing table).

What dbt does on an incremental run:

1. Runs your SELECT (with the filter) into a temporary relation.
2. Applies the **incremental strategy** to move the temp rows into the target.

### Strategies

| Strategy | Behaviour | Use when |
|---|---|---|
| `append` | insert all new rows | immutable events, no dupes possible |
| `merge` | update on `unique_key` match, else insert | rows change (status updates) |
| `delete+insert` | delete target rows matching keys, insert new | recompute whole groups |
| `insert_overwrite` | replace whole partitions | partitioned big tables (BQ, Spark) |
| `microbatch` | dbt splits by time into batches | very large time series (dbt 1.9+) |

In this repo:

- `fct_invoices` / `fct_payments` - **merge** on the id. An invoice that went
  `open -> paid` in batch 2 is updated in place. With `append` you would get two rows
  for the same invoice and double-counted revenue.
- `fct_product_events` - **merge** on `event_id`. Events are immutable, but delivery
  is at-least-once, so a re-delivered event must not create a duplicate.
- `fct_account_activity_daily` - **delete+insert** on `(account_id, activity_date)`
  with a lookback window: the last N days are completely recomputed, which is the
  right pattern for **aggregates** (you cannot "merge" a count of late events into an
  old count without recomputing it).

### The watermark: load time vs event time

The incremental filter decides which source rows are "new". Two options:

```
event time:  where occurred_at > (select max(occurred_at) from {{ this }})
load time :  where loaded_at   > (select max(loaded_at)   from {{ this }})
```

Event-time watermarks **silently lose late-arriving data**: an event that happened
two days ago but arrived today is older than the max already in the table, so it is
skipped forever. Batch 2 of the generator deliberately delivers 150 such late events.
`fct_product_events` uses the **load-time** watermark (`_loaded_at` added by the
loader), so they are picked up. When no load timestamp exists, use event time **with
a lookback window** (`max(occurred_at) - interval 3 days`) and a merge/delete+insert
strategy so the overlap does not duplicate rows - exactly what
`fct_account_activity_daily` does with `var('events_lookback_days')`.

### `on_schema_change`

What happens when the SELECT returns a column the existing table does not have:

| Value | Effect |
|---|---|
| `ignore` (default) | new column silently NOT added |
| `fail` | run fails; you must decide |
| `append_new_columns` | add new columns, keep removed ones |
| `sync_all_columns` | add new, drop removed (types may change) |

Contract-enforced incremental models must use `append_new_columns` or `fail`.

### `incremental_predicates`

On huge targets, the MERGE itself scans the whole target to find matches. Adding
`incremental_predicates=["DBT_INTERNAL_DEST.event_date >= current_date - 7"]` limits
the scan to recent partitions. Only safe if updates never touch older rows - a classic
"faster but subtly wrong" trap.

## 3. Incremental pitfalls (interview gold)

1. **Duplicates from `append`** when the source re-sends rows. Use merge/unique_key,
   or dedupe in the SELECT.
2. **Late data lost** with an event-time watermark (see above).
3. **Filtered rows never revisited.** `fct_product_events` drops events with a future
   timestamp. Once the watermark passes their `loaded_at`, they are never looked at
   again, even if the timestamp gets fixed upstream (fixed rows arrive as *new* raw
   rows, so this case is fine; but a *logic* change in the filter needs a backfill).
4. **Logic changes don't apply to history.** Changing a CASE expression only affects
   newly processed rows. You must `--full-refresh` (or backfill a range). This repo hit
   it during development: after a new quarantine rule was added, old rows stayed in
   `fct_payments` until a full refresh - and the relationships test caught it.
5. **Deletes upstream are invisible.** A merge never deletes. Soft-delete flags, CDC
   tombstones or periodic full refreshes are needed.
6. **Non-unique `unique_key`.** If the delta contains two rows with the same key, MERGE
   fails ("duplicate key") or behaves non-deterministically. Dedupe first (staging
   does, with QUALIFY).
7. **Watermark ties.** `>` vs `>=`: with `>=` you reprocess the last batch (safe with
   merge, duplicates with append); with `>` and non-unique timestamps you can miss
   rows loaded in the same instant as the max. Load-batch timestamps avoid this.
8. **Concurrency.** Two runs of the same incremental model at once can double-process.
   Orchestrators should prevent overlapping runs.
9. **Full refresh cost.** Know what a full refresh costs before you need one at 3 am;
   some teams forbid it on huge tables (`full_refresh: false` config).

A good habit: periodically compare an incremental model with a full rebuild in a dev
schema (row counts, sums). The singular test
`tests/singular/assert_invoice_amounts_reconcile.sql` does a version of this: the sum
of valid invoices in the intermediate layer must equal the fact table.

### Microbatch (dbt 1.9+)

`incremental_strategy='microbatch'` with `event_time`, `batch_size='day'`,
`lookback=3` lets dbt generate the time filter for you and process (and retry, and
backfill with `--event-time-start/--event-time-end`) one batch at a time. It removes
the hand-written `is_incremental()` filter - but still assumes a reliable event-time
column, so late data beyond the lookback is still a design decision.

## 4. Snapshots and Slowly Changing Dimensions

### SCD types in one table

| Type | On change | History? |
|---|---|---|
| 0 | never update | no (fixed) |
| 1 | overwrite | no |
| 2 | close old row, insert new | full, row per version |
| 3 | keep "previous value" column | one step |

The app database is **SCD1** by nature: an `UPDATE subscriptions set seats = 6`
destroys the old value. If finance later asks "how many seats did this customer have
in March?", the answer is gone - unless you snapshotted it.

### The snapshot in this repo

`dbt/snapshots/snap_app__subscriptions.yml` (YAML syntax, dbt 1.9+):

```yaml
snapshots:
  - name: snap_app__subscriptions
    relation: ref('stg_app__subscriptions')
    config:
      unique_key: subscription_id
      strategy: timestamp
      updated_at: updated_at
      hard_deletes: invalidate
```

On each run dbt compares current rows with the latest stored version:

```
day 1  sub_041 seats=2 updated_at=2025-11-04  -> insert v1 [2025-11-04, null)
day 2  sub_041 seats=6 updated_at=2026-12-18  -> close v1 [2025-11-04, 2026-12-18)
                                                 insert v2 [2026-12-18, null)
```

dbt adds `dbt_valid_from`, `dbt_valid_to` (NULL = current), `dbt_scd_id`,
`dbt_updated_at`. `dim_subscriptions_history` turns that into analyst-friendly columns
(`valid_from`, `valid_to`, `is_current_version`, `version_number`) and tests that
versions don't overlap. Point-in-time query:

```sql
select *
from dev_marts.dim_subscriptions_history
where subscription_id = 'sub_000041'
  and timestamp '2026-03-15' >= valid_from
  and (valid_to is null or timestamp '2026-03-15' < valid_to);
```

### Strategies

- **timestamp**: compare `updated_at`. Cheap and precise, needs a trustworthy
  `updated_at` maintained by the source.
- **check**: compare a list of columns (`check_cols: [plan_id, seats, status]` or
  `all`). Works without `updated_at`, but `dbt_valid_from` becomes the snapshot run
  time, not the real change time.

### Snapshot pitfalls

- **Snapshots are not rebuildable.** They are the only copy of history. Back them up,
  never drop them casually, and do not run `--full-refresh` thinking it is harmless.
- **Changes between runs are lost.** Two updates between snapshots collapse into one
  version. For exact history use CDC (Debezium) into an append-only raw table and
  derive SCD2 from it.
- **Snapshot as close to the source as possible**, with minimal transformation (dbt's
  traditional guidance). Here we snapshot the *staging* view because the raw table is
  append-only with duplicates and inconsistent casing; staging is a thin, stable
  cleaning layer. If staging logic changes, historic versions are not re-cleaned -
  that is the trade-off.
- **Duplicate keys** in the snapshot source corrupt history (multiple "current" rows).
  Deduplicate first; test `unique` on the source of the snapshot.
- **Time zones**: compare timestamps in UTC everywhere.
- **Hard deletes**: by default a deleted source row stays "current" forever.
  `hard_deletes: invalidate` closes it; `new_record` adds a deletion row.

## 5. Worked example: run it yourself

```
make run      # day 1: full build, snapshot v1 for every subscription
make day2     # loads batch 2, rebuilds incrementally
```

What to look for in the day-2 log:

- `snapshotted dev_snapshots.snap_app__subscriptions ... OK 14` - 14 subscriptions
  changed (seat changes, cancellations) and got a new version.
- `fct_invoices ... OK 36` - 36 rows merged: new renewal invoices *and* updates of
  previously open invoices that are now paid.
- `fct_account_activity_daily` - last 3 days recomputed with delete+insert.

Then query:

```sql
select invoice_status, count(*) from dev_marts.fct_invoices group by 1;
select subscription_id, seats, dbt_valid_from, dbt_valid_to
from dev_snapshots.snap_app__subscriptions
where subscription_id in (
  select subscription_id from dev_snapshots.snap_app__subscriptions
  group by 1 having count(*) > 1)
order by 1, 3;
```

## Check yourself

1. When is `is_incremental()` false even though the model is incremental?
2. Why does `fct_invoices` use `merge` and not `append`?
3. Why is a load-time watermark safer than an event-time watermark?
4. Why does `fct_account_activity_daily` use `delete+insert` with a lookback window?
5. You changed the definition of a column in an incremental model. What must you do?
6. Timestamp vs check snapshot strategy: one advantage of each.
7. Why can't you "just rebuild" a snapshot?

**Answers**

1. When the target table does not exist yet, or when running with `--full-refresh`.
2. Invoices change status after creation; merge on `invoice_id` updates the existing
   row. Append would insert a second row and double-count revenue.
3. Late-arriving rows have old event times but new load times; an event-time filter
   skips them permanently.
4. It stores aggregates; late events change counts of past days, so those days must
   be recomputed entirely, and delete+insert on the grain replaces them cleanly.
5. Run a `--full-refresh` (or a targeted backfill) so historical rows get the new
   logic; check downstream consumers and contracts.
6. Timestamp: cheap and records the real change time. Check: works without a
   reliable `updated_at`.
7. The source keeps only current state; past versions exist only in the snapshot
   table, so dropping it loses history permanently.
