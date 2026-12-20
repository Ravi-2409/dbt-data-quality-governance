# Interview Prep - Analytics Engineering, Data Quality and Governance with dbt

> How to present this project, defend its design, and answer the hard questions.
> Replace every `[placeholder]` with your own real experience - never claim things you
> did not do. Numbers below come from running this repo (`make run`, `make day2`).

---

## 1. Two-minute walkthrough (say it aloud)

"This project is an analytics engineering platform for a fictional B2B SaaS company.
The business question is simple - what is our MRR, ARR and churn, and can we trust
those numbers - but the raw data is messy: an app database with duplicates and
inconsistent statuses, a billing export that re-sends invoices when their status
changes, and a product event stream with duplicates, nulls and late arrivals.

I built it as ELT on DuckDB with dbt. A Python loader lands raw extracts as
append-only VARCHAR tables with load metadata, like Fivetran would. dbt then cleans
them in staging views, applies validation and business logic in an intermediate
layer - including a quarantine for bad billing records - and publishes marts:
contract-enforced dimensions and facts, incremental fact tables using merge, an SCD2
snapshot of subscriptions, and a metrics-ready mart with the full MRR bridge, ARR,
logo churn and net retention. Those metrics are also defined in the dbt semantic
layer.

Quality is layered like a pyramid: linting and unit tests in CI, about a hundred dbt
data tests including custom generic tests, singular reconciliation tests like 'the MRR
bridge must balance', data contracts in YAML validated by Python, and an observability
layer that checks freshness, volume with z-scores, null-rate drift and schema changes,
storing every result in a history table. Governance is in code: owners via dbt groups,
model access levels, PII classification and masking, and a tested GDPR erasure
procedure. CI on GitHub Actions runs everything on DuckDB for free, including slim CI
with state:modified-plus and defer. When I simulate the next day's data, the
incremental models merge status changes, the snapshot records new versions, and the
observability layer catches a schema change and a 39-point null spike that no dbt test
would have caught."

---

## 2. Ten-minute deep dive (with drawing cues)

**[0:00 - 1:00] Context.** Business: subscription SaaS, leadership wants MRR/ARR/churn
weekly. Pain: three sources, each with defects; metrics defined differently in every
dashboard. Goal: one trusted, tested, governed source of metrics.

**[1:00 - 3:00] Architecture. >> DRAW the diagram now.**

```
 sources (CSV extracts)       raw (append-only)   staging    intermediate     marts
 app_db, billing, events -->  raw.* VARCHAR   --> stg_* -->  int_* -------->  dim/fct/rpt
   scripts/generate_data.py   +_loaded_at        views      validation,      tables,
   (deliberate defects)       ingest.py                     quarantine,      incremental,
                                                            MRR spread       contracts
                                     snapshots: snap_app__subscriptions (SCD2)
 quality: lint | unit tests | dbt data tests | contracts | observability -> dq_results
 governance: groups/owners, access, PII meta + masking, GDPR erasure, audit tables
 CI: GitHub Actions (lint, pytest, full build, slim CI state:modified+ --defer)
```

Say: "ELT - land raw untyped and append-only so nothing is lost and loads never fail
on bad values; all typing and logic in version-controlled dbt."

**[3:00 - 5:00] Data flow - follow one invoice.** Open in batch 1 -> raw row ->
staging (dedupe latest by updated_at) -> validated (dq_issue null) -> fct_invoices
(incremental merge) -> spread into MRR at month-end measurement -> account-month spine
-> movement classification -> monthly metrics. Batch 2 re-sends it as paid: raw has 2
rows, staging 1, fact table updated in place by MERGE, not duplicated.

**[5:00 - 7:00] Key decisions.**
1. Load-time watermark for incrementals - late events are not lost.
2. Merge vs delete+insert - merge for entity facts, delete+insert with a lookback for
   aggregates.
3. MRR measured at a point in time (month end / yesterday) - no fake churn for
   customers renewing late in the month.
4. Quarantine instead of filter, with a cascade to payments and a circuit-breaker
   test on the quarantine rate.
5. Contracts on public models only - public = API.
6. Environment-aware schema naming so slim CI can defer to prod in the same database.

**[7:00 - 8:30] Failures handled.** Duplicates (dedupe), casing/vocabulary (normalize),
orphans (relationships warn + quarantine), negative/future amounts (quarantine), late
events (load-time watermark), schema evolution (loader adds columns; explicit column
lists in staging; schema check warns), null spike (drift check fails), stale data
(freshness), erasure requests (privacy module + rebuild). >> Point at the diagram
layer where each is handled.

**[8:30 - 10:00] At scale.** Snowflake/BigQuery/Databricks with the same project;
incremental predicates and partition/cluster keys on big facts; microbatch for events;
Elementary or a commercial tool instead of hand-built checks; DataHub/OpenMetadata
ingesting dbt artifacts; dynamic masking policies instead of static masking;
orchestration with Airflow/Dagster with the DQ step as a circuit breaker; write-audit-
publish with blue/green swaps; production manifest in object storage for slim CI.

---

## 3. Design decisions and trade-offs

**D1. ELT with untyped, append-only raw tables**
- Choice: loader writes every column as VARCHAR + `_loaded_at`, appends forever.
- Alternatives: typed loads; upsert/merge in the loader; ETL in Python.
- Why: loads never fail on bad values; full history for replays; typing/testing in
  dbt.
- Alternative wins when: volume makes storing every version too costly (then CDC with
  compaction), or when PII must be masked before landing.

**D2. Staging = views, marts = tables/incremental**
- Alternatives: everything tables; everything views.
- Why: staging is cheap and always fresh; marts are read often.
- Alternative wins when: staging dedupes billions of rows (make it a table/incremental)
  or marts are tiny and rarely read (views).

**D3. Merge on unique keys for entity facts; delete+insert + lookback for aggregates**
- Alternatives: append-only; full rebuild; insert_overwrite by partition.
- Why: invoices change status (merge); daily aggregates must be recomputed when late
  events arrive.
- Alternative wins when: data is immutable and duplicate-free (append, cheapest) or
  partitioned at huge scale (insert_overwrite on BigQuery/Spark).

**D4. Load-time watermark instead of event-time**
- Alternative: `occurred_at > max(occurred_at)` with or without lookback.
- Why: late events have old event time but new load time.
- Alternative wins when: no reliable load timestamp exists (then event time with a
  lookback window + idempotent strategy), or with microbatch.

**D5. MRR from invoices measured at month end**
- Alternatives: MRR from subscription table (current state only); invoice-month
  attribution.
- Why: invoices hold history; point-in-time measurement avoids fake churn.
- Alternative wins when: the billing system provides MRR movements directly
  (ChartMogul-style) or proration invoices make subscription-event modelling more
  accurate.

**D6. Quarantine instead of filtering**
- Alternative: `where amount > 0` in the mart, or fail the build.
- Why: visibility, countability, auto-recovery; build continues for good data.
- Alternative wins when: any bad row invalidates the whole dataset (regulatory
  reporting) - then fail hard.

**D7. Snapshot the staging view, not raw**
- Alternative: snapshot raw (dbt's classic guidance), or derive SCD2 from CDC.
- Why: raw is append-only with duplicates and inconsistent casing; staging is thin.
- Alternative wins when: staging logic changes often (history would mix logic
  versions), or CDC is available (exact history).

**D8. Static masking in marts (md5 / partial)**
- Alternatives: dynamic masking policies; tokenization; keyed hash.
- Why: engine-agnostic, demonstrable on DuckDB.
- Alternative wins when: on Snowflake/BigQuery/Unity Catalog (dynamic masking, one
  copy, per-role access) and always a keyed hash/tokenization in real production.

**D9. Hand-built observability vs Elementary/Soda/GX**
- Why: learning, zero dependencies, offline CI.
- Alternative wins when: many tables, need UI/alert routing/ML thresholds - buy or
  adopt open-source.

**D10. Contracts on public models only**
- Alternative: contracts everywhere.
- Why: contracts add friction; value is highest at team boundaries.
- Alternative wins when: a regulated domain needs every table stable.

**D11. No dbt packages**
- Alternative: dbt_utils, dbt_expectations, elementary.
- Why: offline CI, readable internals.
- Alternative wins when: in real teams - packages are maintained and battle-tested.

---

## 4. Tough questions with model answers

### Fundamentals

**Q1. ELT vs ETL - why did the industry move to ELT?**
Cloud warehouses made storage cheap and compute elastic, so it became cheaper to land
raw data and transform in place with SQL. Benefits: raw data is retained (fix and
replay), one engine, SQL accessible to analysts, EL and T decoupled. ETL still makes
sense for masking before landing, heavy non-SQL processing, or low-latency streaming.
*Follow-up: "What do you lose with ELT?"* - Raw PII lands in the warehouse (needs
access control and erasure processes), storage of all versions costs money, and
transformations are bound to the warehouse's SQL dialect and pricing.

**Q2. What does `ref()` do beyond inserting a table name?**
Resolves the environment-specific relation, registers a DAG edge so dbt orders and
parallelizes execution, and feeds lineage/docs. It also enables `--defer`: refs to
unbuilt nodes resolve to another environment.

**Q3. Explain dbt materializations and how you choose.**
View (cheap build, pays on read), table (full rebuild, fast reads), ephemeral (CTE),
incremental (process deltas, stateful), materialized view (warehouse-managed). Start
with views/tables; go incremental only when rebuild cost/time demands it, because
incremental adds state and failure modes.

**Q4. When is `is_incremental()` true?**
Only when the model is materialized incremental, the target exists, and the run isn't
`--full-refresh`. So the first run builds the full table with the same SQL.

**Q5. What are the six dimensions of data quality? Give a test for each.**
Accuracy (reconcile totals to source; MRR bridge), completeness (not_null, volume
anomaly), consistency (relationships, cross-system checks), timeliness (freshness),
validity (accepted values, regex, ranges), uniqueness (unique, grain tests).
*Follow-up: "Which is hardest to test?"* - Accuracy: constraints can't prove values
match reality; you need an independent reference like the source system's totals.

**Q6. What is SCD Type 2 and how does a dbt snapshot implement it?**
Keep every version of a record with validity intervals. dbt compares the current
source row to the latest stored version (by `updated_at` or by a column list), closes
the old version by setting `dbt_valid_to`, inserts a new one. Pitfalls: not
rebuildable, changes between runs are lost, duplicate keys corrupt it.

**Q7. dbt model contract vs data contract?**
Model contract: build-time enforcement of column names/types (and constraints) for a
dbt model. Data contract: an agreement including semantics, SLAs, ownership,
classification and versioning, validated on the data at runtime, applicable to any
dataset. Complementary - this repo uses both on the same public models.

**Q8. What are the five pillars of data observability?**
Freshness, volume, distribution, schema, lineage. The first four detect; lineage
tells you impact and root cause.

### This project's design

**Q9. Why did you load everything as VARCHAR?**
So a malformed value can never fail the load; typing is a transformation with tests.
Staging uses `cast` where values must be valid and `try_cast` where invalid values are
expected (`stg_billing__payments.amount_cents`), turning them into NULLs a test can
count.

**Q10. How do you compute MRR, and what was tricky?**
From invoices: normalize to a monthly amount (annual / 12), attribute to months whose
measurement day (month end or yesterday for the running month) falls inside the
service period, densify account x month with a spine, then classify movements with
`lag`. Tricky parts: fake churn with invoice-month attribution, the spine for churn
visibility, semi-additivity, and definition choices (void/uncollectible excluded ->
involuntary churn shows as churn + reactivation).
*Follow-up: "How do you know the numbers are right?"* - A unit test covers each
movement type, the singular test checks the MRR bridge every month, and invoice totals
reconcile between layers.

**Q11. Why merge for `fct_invoices` but delete+insert for the daily activity table?**
Invoices are entities that change (status) - update by key. Daily activity is an
aggregate; late events change past days' counts, which requires recomputing whole
(account, day) groups - delete+insert over a lookback window.

**Q12. How do late-arriving events get handled?**
`fct_product_events` filters on `_loaded_at` (load time), so an event that happened
two days ago but arrived today is still new. The aggregate table recomputes a 3-day
event-time lookback. Batch 2 includes 150 such events to prove it.
*Follow-up: "And events later than 3 days?"* - They land in the event fact but not in
the aggregate until a backfill; options are a longer lookback (more cost), periodic
full refresh of the aggregate, or triggering recomputation for affected dates (collect
distinct event dates of the new batch).

**Q13. What does the quarantine give you that a WHERE clause doesn't?**
Visibility and accountability: reasons per row, counts for alerting, a circuit
breaker on the quarantine rate, automatic flow-through when upstream fixes the data.
A WHERE clause silently hides the problem.

**Q14. How is PII protected?**
Classified in column `meta` and in contracts (contract lint rejects PII without a
masking policy). Raw/staging hold the raw email; marts expose only `email_hash` and
`email_masked` via the `mask_pii` macro. The lineage script audits where PII flows. In
production: restricted access to raw/staging, keyed hashing or tokenization, dynamic
masking policies.

**Q15. Walk me through a GDPR erasure request in this system.**
`make forget ACCOUNT=... REQUEST=...`: overwrite PII in every raw version of the
account (keeping the key for invoice integrity), delete behavioural events in raw and
in incremental marts (which never forget by themselves), retain invoices for legal
reasons, log every action in `observability.privacy_requests`, then `dbt build`
rebuilds views/tables. Remaining concerns: snapshots, time travel, backups, exports -
handled by retention policies or crypto-shredding.

### Debugging and failure scenarios

**Q16. The dbt job is 3x slower today. What do you do?**
1) Check `run_results.json` / `observability.dbt_run_results` to find which nodes
slowed - is it one model or everything? 2) Everything slower: warehouse contention,
smaller warehouse size, queueing, concurrent jobs - check the warehouse's query
history. 3) One model: did its input volume spike (volume check), did an incremental
model fall back to a full build (new table, `--full-refresh`, schema change), did a
join start fanning out (row counts), did the query plan change (stats, clustering
lost)? 4) Fix, then add a guard: volume check on its input, a grain test, a
duration-based alert.

**Q17. The CFO says December MRR dropped 15% overnight. How do you investigate?**
First check pipeline health: freshness of billing sources (did invoices stop
arriving?), volume checks, quarantine rate. Then decompose with the MRR bridge: is
the drop churn, contraction, or a "missing" batch? Compare with the source system's
totals. If billing data is late, MRR for the running month shows customers without a
renewal invoice - the reporting-date design minimizes this, but a late extract still
causes it. Communicate early, label the dashboard, fix and backfill.
*Follow-up: "How do you prevent it next time?"* - Circuit breaker: if freshness or
volume of billing fails, don't publish the metrics mart; keep yesterday's numbers.

**Q18. A `unique` test on `fct_invoices` fails. Likely causes?**
Duplicate rows inside one incremental batch (merge with non-unique source keys),
an `append` strategy or missing `unique_key`, a join fan-out introduced upstream
(e.g. a dimension with duplicate keys), or a backfill that inserted overlapping data.
Inspect stored failures (`dev_dbt_test__audit`), find the duplicate ids, trace
upstream with lineage, fix, `--full-refresh` if the table is polluted.

**Q19. Observability reports a null-rate spike on `platform`. What next?**
Check the scope: which date/batch, which other columns (shared root cause like an SDK
release?), and the schema check (a new `app_version` column appeared at the same
time -> SDK change). Impact via lineage: which marts/exposures use `platform`.
Mitigate (annotate dashboards, exclude affected rows if needed), notify the producer
team with evidence, agree a fix and a contract rule (`platform` required) so it fails
at their CI next time.

**Q20. A relationships test fails between `fct_payments` and `fct_invoices` after
you added a new quarantine rule. Why?**
Payments of newly quarantined invoices were already in the incremental `fct_payments`
from earlier runs - incremental models never re-evaluate old rows. Fix the logic
(quarantine cascade) and `--full-refresh` the payments model. This actually happened
while building the project; the test caught it.

**Q21. Source freshness warns every Monday morning. Real problem?**
Probably not: the source doesn't produce data on weekends, so the SLA is unrealistic.
Options: business-hours SLA, a different `loaded_at_field`, or excluding weekends -
don't train people to ignore warnings.

### Scale scenarios

**Q22. Events grow 100x (billions of rows). What changes?**
Partition/cluster `fct_product_events` by `event_date` (and account), use
`incremental_predicates` or `insert_overwrite` by partition to avoid full MERGE scans,
consider microbatch with a lookback, move dedupe of raw into an incremental staging
table, run expensive tests only on recent partitions (`where:`), aggregate early
(daily activity) for downstream use, possibly stream ingestion (Kafka -> Iceberg/
Delta) with compaction. Observability checks query metadata/partitions rather than
scanning tables.
*Follow-up: "MERGE is now the bottleneck - options?"* - Restrict the target scan with
predicates on partition columns, switch to insert_overwrite of affected partitions,
or append + periodic dedupe if duplicates are rare and tolerable briefly.

**Q23. 10x more models and 5 teams. How does the project scale?**
Domain ownership with groups and access, possibly dbt Mesh (multiple projects with
public models and contracts between them), CODEOWNERS on folders, slim CI to keep PR
builds fast, `dbt_project_evaluator` to enforce conventions, a catalog for discovery,
and a semantic layer so metrics are defined once.

**Q24. How would you run this on Snowflake in production?**
Change adapter and profile (key-pair auth, roles TRANSFORMER/REPORTER), `grants`
config for access, masking policies and row access policies for PII, warehouses sized
per workload, Airflow/Dagster or dbt Cloud jobs, manifest stored per prod run for
slim CI, zero-copy clones for CI, Time Travel for rollback, query tags for cost
attribution.

**Q25. Your DQ checks themselves become slow and expensive. What do you do?**
Compute metrics incrementally (only new partitions), use warehouse metadata (row
counts, last modified) instead of scans, sample for distribution checks, consolidate
many column checks into one scan, run heavy reconciliations daily not hourly, and
drop checks nobody acts on.

### Follow-up probes

**Q26. Why not use dbt_utils and Great Expectations instead of writing your own?**
In a real team I would - dbt_utils/dbt_expectations/Elementary are maintained and
tested. Here, writing them made the internals clear (each is a few lines) and kept CI
offline. I can explain exactly what the package versions do and their limits.

**Q27. Your z-score uses mean and stdev. What's wrong with that?**
Sensitive to outliers (one past outage inflates stdev and masks the next one),
assumes stationarity, ignores seasonality and trend. Improvements: median/MAD, the
same-weekday option already implemented, seasonal decomposition or forecasting,
minimum-history guards (implemented), and zero-filling missing days (implemented).

**Q28. How do you avoid alert fatigue?**
Owners and actions per check, warn vs error thresholds, budgets (`warn_if`/
`error_if`), routing by domain owner, review of flaky checks, fewer stronger tests on
marts, and observability history to tune thresholds.

**Q29. Slim CI - what can go wrong?**
Stale prod manifest, environment-dependent configs marking everything modified,
incremental models building fully in CI, deleted models not detected, and deferral to
prod objects that don't match the manifest. Mitigate by uploading the manifest on
every prod run and keeping configs environment-independent.

**Q30. How would you introduce data contracts in an organization that has none?**
Start with 2-3 critical datasets at team boundaries (billing -> finance metrics),
write the contract with producer and consumer together, enforce it in the producer's
CI and at runtime, version it, and show value through prevented incidents. Then
template and automate (contract lint in pre-commit, catalog integration).

---

## 5. Mini system design: "Design data quality monitoring for a company's warehouse"

**Prompt:** 2,000 tables, 50 TB, dbt + Snowflake, 8 domain teams. Leadership wants to
detect broken data before executives see it.

**Requirements**
- Functional: freshness, volume, schema, distribution checks; business-rule tests on
  critical tables; alerting to owners; history and dashboards; block publishing of
  critical marts on failure.
- Non-functional: detection within 1 hour of load; < 5% of warehouse spend; low false
  positives; self-serve for teams.

**Estimates**
- 2,000 tables x 4 metadata checks hourly = 8,000 checks/h -> must use metadata
  (information_schema row counts, last-altered) not scans.
- Distribution checks on ~200 critical tables, on the new partition only: ~200 small
  queries per load.
- Results: ~200k rows/day -> one partitioned results table, 13-month retention.

**Architecture**

```
 loads/dbt runs --> events (run_results, OpenLineage) --+
 warehouse metadata (information_schema, query history) -+--> monitor service
 dbt tests + contracts (critical marts, in dbt build) ---+     (scheduler, rules,
                                                               anomaly models)
                                                                  |
                     results table (partitioned) <---------------+
                       |              |                 |
                  dashboards     alert router       circuit breaker
                                 (owner from       (orchestrator sensor
                                  catalog/groups)   gates publishing)
 catalog (DataHub/OM): owners, tiers, lineage -> impact in alerts
```

**Data model**
- `dq_results(run_id, checked_at, check_type, check_name, dataset, column, status,
  observed_value, threshold, message)` - partitioned by date.
- `dq_monitors(monitor_id, dataset, type, config_json, owner, tier, enabled)`.
- `incidents(incident_id, opened_at, dataset, severity, status, resolved_at, cause)`.

**Key design points**
- Tiering: tier-1 datasets get contracts + blocking checks; tier-3 only metadata
  monitors.
- Anomaly detection: seasonal baselines (same weekday, holidays), robust statistics,
  per-monitor sensitivity, minimum history.
- Ownership from the catalog; lineage to attach impacted exposures to alerts.

**Failure handling**
- Monitor failures are themselves monitored (a check that didn't run is an alert).
- Missing metadata -> fallback to light scans; idempotent re-runs.
- Circuit breaker only on tier-1 to avoid blocking everything on a noisy monitor.

**Trade-offs**
- Build vs buy: commercial tools give ML monitors and UI quickly; building keeps cost
  and data in-house. Hybrid is common: Elementary/Soda for checks + catalog for
  ownership.
- Blocking vs alerting: blocking protects consumers but can halt the business on false
  positives - reserve it for high-confidence checks.
- Frequency vs cost: hourly metadata checks, daily heavy reconciliations.

---

## 6. Tie it to your experience (STAR prompts)

Fill these with real events. If you have no matching story, say how you *would*
apply the pattern - don't invent.

1. **Data quality incident.** Situation: "In [your pipeline], [consumer] reported
   [symptom]." Task: "I had to find the root cause and restore trust within [time]."
   Action: "I traced lineage from [table] to [source], found [cause], added
   [test/check] and [circuit breaker/quarantine]." Result: "[metric: incidents per
   month, detection time] and [what changed in the team]."
2. **Incremental model bug.** "Our [table] used [strategy]; [late data/duplicates]
   caused [impact]. I changed the watermark to [load time / lookback], added a
   [reconciliation test], backfilled [N days] in [time]."
3. **Metric definition conflict.** "[Team A] and [Team B] reported different
   [metric]. I documented the definition with [stakeholders], centralized it in
   [mart/semantic layer], and added [test]."
4. **Governance / PII.** "We found [PII field] in [location]. I [classified/masked/
   restricted] it using [mechanism] and set up [process] for deletion requests."
5. **CI/CD for data.** "PR builds took [time]. I introduced [slim CI / defer / clone],
   reducing it to [time] and cost by [x%]."
6. **Schema change from upstream.** "A producer [renamed/added] [column]. Detection was
   [how]. Afterwards I introduced [contract / schema check / producer CI hook]."

---

## 7. Red flags vs signals of seniority

**Red flags to avoid**
- "We test with `not_null` on every column" (quantity over relevance).
- "Incremental is always better" or not knowing what happens to late data.
- "We hash emails, so it's anonymized."
- Saying a catalog "secures" data.
- "MRR = sum of invoice amounts this month."
- Blaming the upstream team without proposing a contract or detection mechanism.
- Not knowing what `--full-refresh` does to an incremental table or a snapshot.

**Phrases that signal seniority**
- "Which grain is this model? Let's test the primary key first."
- "That's a semi-additive measure - we can't sum it over time."
- "I'd rather publish yesterday's correct number than today's wrong one - circuit
  breaker."
- "Watermark on load time, not event time, or we lose late data."
- "Public models are APIs: contract, versioning, deprecation window."
- "Every check needs an owner and an action, otherwise it's noise."
- "Hashing without a key is pseudonymization; it's still personal data."
- "Let me check the blast radius in lineage before changing it."

---

## 8. One-page cheat sheet

**Commands**

```
make run | make day2 | make test | make lint | make dq | make lineage
dbt build -s state:modified+ --defer --state prod-artifacts
dbt build -s +exposure:executive_saas_dashboard
dbt build --full-refresh -s fct_payments
dbt test -s test_type:unit       dbt source freshness       dbt docs generate
python -m saas_dq run --target dev --fail-on fail
python -m saas_dq validate-contracts contracts
make forget ACCOUNT=acc_00042 REQUEST=REQ-1
```

**Numbers from this repo**
- 22 models, 1 snapshot, 2 seeds, 6 sources, 3 exposures, 6 metrics.
- ~98 dbt tests (incl. 2 unit tests), 60 pytest tests, 2 data contracts.
- Batch 1: ~400 accounts, ~2.8k invoices, ~2.7k payments, ~29k events.
- Day 2 detects: schema change WARN (`app_version`), platform null drift FAIL
  (~0% -> ~39%).
- Volume thresholds: |z| >= 2.5 WARN, >= 4.0 FAIL; null drift FAIL > 5 pp.

**Definitions**
- MRR bridge: `MRR(m) = MRR(m-1) + new + expansion + reactivation - contraction -
  churn`.
- NRR = (start + expansion - contraction - churn) / start; ARR = 12 x MRR.
- z = (x - mean) / stdev.
- `is_incremental()` = incremental + table exists + not full refresh.
- SCD2 = version rows with valid_from / valid_to.
- Quality dimensions: accuracy, completeness, consistency, timeliness, validity,
  uniqueness.
- Observability pillars: freshness, volume, distribution, schema, lineage.
- Incremental strategies: append, merge, delete+insert, insert_overwrite, microbatch.
- on_schema_change: ignore, fail, append_new_columns, sync_all_columns.
- Model access: private < protected < public.
