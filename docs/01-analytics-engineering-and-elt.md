# 01 - Analytics Engineering and ELT

> Goal of this doc: understand *why* the modern data stack looks the way it does, what
> an analytics engineer does, and how this repo maps onto that picture. No prior
> knowledge assumed; by the end you should be able to defend ELT vs ETL in an interview.

## 1. The problem we are solving

Lumen Metrics (our fictional company) sells a B2B analytics product on a subscription.
Leadership asks simple questions every Monday:

- "What is our MRR and ARR, and how did it move this month?"
- "How many customers churned, and how much revenue did we lose with them?"
- "Are customers who use reports more often less likely to churn?"

The data needed to answer them lives in **three different systems**:

| System | What it holds | Shape |
|---|---|---|
| App database (Postgres) | accounts, plans, subscriptions | mutable rows, current state |
| Billing provider | invoices, payments | append + status updates |
| Product SDKs | click/usage events | huge, append-only, at-least-once |

None of these systems was designed for analytics. The app DB stores only the *current*
state of a subscription (history is lost on update), the billing export re-sends rows
when a status changes, and the event stream duplicates events. Somebody has to turn
this into **trustworthy, documented, tested tables** that a dashboard can read. That
somebody is the analytics engineer, and the tables are what this repo builds.

## 2. ETL vs ELT

**ETL (Extract, Transform, Load)** was the default for decades: a dedicated server
(Informatica, SSIS, Talend, custom Python) extracted data, transformed it *outside* the
warehouse, then loaded the finished result. Warehouses were expensive and small, so you
only loaded what you had already cleaned.

**ELT (Extract, Load, Transform)** flips the last two steps: land the raw data in the
warehouse first, *then* transform it with SQL inside the warehouse. It became the
default once cloud warehouses (Snowflake, BigQuery, Redshift, Databricks SQL) made
storage cheap and compute elastic.

```
ETL:  source --extract--> [transform server] --load--> warehouse (clean only)

ELT:  source --extract--> warehouse.raw --transform (SQL, in-warehouse)--> marts
                           ^ keeps everything        ^ dbt lives here
```

Why ELT won:

1. **Raw data is kept.** If a transformation was wrong, you fix the SQL and rebuild.
   With ETL the raw data may be gone.
2. **One engine.** The warehouse is already massively parallel; no extra cluster to
   size, patch and pay for.
3. **SQL is the lingua franca.** Analysts can read and contribute to transformations.
4. **Decoupling.** The "EL" can be bought (Fivetran, Airbyte, Stitch, a CDC pipeline)
   and the "T" owned in-house. Teams evolve independently.

Where ETL (or "ETLT") still wins: PII that must never land unmasked (mask in flight),
heavy non-SQL work (ML feature extraction from images), or streaming with sub-second
latency. Interviewers like hearing that it is a trade-off, not a religion.

### How this repo implements ELT

```
scripts/generate_data.py       -> CSV extracts (plays the source systems)
src/saas_dq/ingest.py          -> "EL": load CSVs as-is into raw.* (all VARCHAR)
dbt/models/**                  -> "T": SQL transformations inside DuckDB
src/saas_dq/runner.py          -> observability + contracts on the result
```

`ingest.py` deliberately behaves like a managed connector:

- every column lands as `VARCHAR` (typing is a transformation concern);
- it adds `_loaded_at` and `_batch_id` metadata columns;
- it is **append-only**: a changed invoice arrives as a *new row*, history is kept;
- when a new column appears (batch 2 adds `app_version`) it runs `ALTER TABLE ADD
  COLUMN` instead of failing - the same "schema evolution" behaviour Fivetran or
  Airbyte offer.

## 3. What an analytics engineer does

The role sits between data engineering (moving data reliably) and analysis (answering
questions). The analytics engineer applies **software engineering practices** to
analytics code:

| Practice | In this repo |
|---|---|
| Version control | everything is code; no clicking in a BI tool |
| Modularity | staging -> intermediate -> marts, small models, `ref()` |
| Testing | 96 dbt tests + pytest + data contracts |
| Documentation | YAML descriptions, docs blocks, `dbt docs generate` |
| Code review / CI | GitHub Actions, slim CI, sqlfluff, pre-commit |
| Environments | dev / ci / prod targets with isolated schemas |

A useful one-liner for interviews: *"Data engineers make data available; analytics
engineers make it usable and trustworthy; analysts make it meaningful."* In smaller
companies one person does all three - which is exactly why a data engineer with 4
years of experience is expected to know dbt and data quality deeply.

## 4. The layered architecture (medallion, by another name)

Almost every serious dbt project uses three layers. Databricks calls them bronze,
silver, gold ("medallion architecture"); dbt Labs calls them staging, intermediate,
marts. The idea is identical.

```
 raw (bronze)          staging (silver-)        intermediate (silver)     marts (gold)
 -------------         ---------------          --------------------      ------------
 as delivered          1:1 with a source        joins, business rules     what people
 all VARCHAR           typed, renamed,          reusable building         query: facts,
 duplicates, junk      deduplicated, cleaned    blocks, validation        dims, metrics
 append-only           views                    views / ephemeral         tables / incr.
```

Rules of thumb used in this repo (see `docs/02` for naming):

- **Staging** never joins and never contains business logic. It casts, renames,
  trims, normalizes vocabularies (`cancelled` -> `canceled`) and deduplicates.
- **Intermediate** holds logic that more than one mart needs or that is too complex to
  read inline: validation verdicts (`int_billing__invoices_validated`), the MRR spread
  (`int_invoices__monthly_revenue`), densified spines (`int_mrr__account_months`).
- **Marts** are organized by business domain (`core`, `finance`, `product`), have an
  owner, documentation, tests, and for the important ones an enforced contract.

Why bother? Because the alternative - one 600-line SQL file per dashboard - leads to
the same business rule implemented five slightly different ways, and to five
different MRR numbers in five meetings.

## 5. ELT in the data platform: where dbt fits

dbt is **only the T**. It does not extract, does not schedule (dbt Core), does not
store data. A typical production platform around it:

```
 sources          ingestion            warehouse / lakehouse         consumers
 -------          ---------            ---------------------         ---------
 Postgres  --CDC--> Fivetran/  --->  raw  --dbt-->  marts  --->  BI (Looker, Tableau)
 Stripe    --API--> Airbyte/          |                |  --->  reverse ETL (Hightouch)
 SDK events -----> Kafka/Kinesis      |                |  --->  ML features / notebooks
                                      v                v
                       orchestrator (Airflow, Dagster, dbt Cloud) schedules both
                       observability (Monte Carlo, Elementary, this repo's saas_dq)
                       catalog (DataHub, OpenMetadata, Unity Catalog) reads metadata
```

In this repo the orchestrator is the `Makefile` (`make run`, `make day2`) and CI.
In production you would typically run `dbt build` from Airflow/Dagster after the
ingestion task succeeds, then run the observability suite, and stop downstream
publishing if it fails (a "circuit breaker", see `docs/06`).

## 6. Worked example: one invoice through the stack

1. Batch 1: billing exports `inv_0001234` with status `open`. `ingest.py` appends it
   to `raw.billing_invoices` with `_loaded_at = T1`.
2. `stg_billing__invoices` casts types and keeps the latest version per id.
3. `int_billing__invoices_validated` checks it: amount positive, date not in the
   future, subscription exists -> `dq_issue = NULL` (valid).
4. `fct_invoices` (incremental, merge) inserts it.
5. Batch 2: the invoice is paid. The billing export sends `inv_0001234` again with
   status `paid`. Raw now has two rows for it (history preserved).
6. Staging picks the newer row; `fct_invoices` sees `loaded_at = T2 > max(T1)` and
   MERGEs it - the existing row is **updated**, not duplicated.
7. `int_invoices__monthly_revenue` spreads it into MRR; `rpt_saas_metrics_monthly`
   recomputes the month; the singular test `assert_mrr_bridge_reconciles` proves the
   numbers add up.

You can watch this happen: `make run` then `make day2`, then query
`dev_marts.fct_invoices` for an id whose status changed.

## 7. Common pitfalls

- **Transforming in the EL tool.** Light filters are fine; business logic in the
  connector is invisible to lineage and untestable. Keep it in dbt.
- **Typing too early.** If the loader casts `amount` to integer and a row contains
  `"12.5"`, the whole load fails at 3am. Land as text, cast in staging with
  `try_cast` where appropriate (`stg_billing__payments` does exactly that).
- **Using seeds to load raw data.** Seeds (`dbt seed`) are for small, static,
  version-controlled reference data (country codes, the event tracking plan). Loading
  100k rows through seeds is slow, untracked and mixes data with code.
- **No layer discipline.** A mart that reads `raw.*` directly bypasses cleaning and
  breaks lineage. Every raw table should be read exactly once, by its staging model.
- **Treating ELT as "load everything forever".** Raw history costs money and can hold
  PII. Retention and deletion still need a policy (`docs/08`).

## 8. Best practices summary

- Land raw data immutable and append-only, with load metadata.
- One staging model per source table; all downstream reads go through it.
- Name things consistently; organize marts by business domain; give every mart an
  owner.
- Test at every layer (see the testing pyramid in `docs/04`).
- Make every environment reproducible from code: `make clean && make run`.

## Check yourself

1. Give two reasons ELT replaced ETL as the default.
2. Why does `ingest.py` load every column as VARCHAR?
3. Which layer is allowed to join tables: staging, intermediate or marts?
4. An invoice changes from `open` to `paid`. How many rows exist for it in `raw`, in
   `stg_billing__invoices` and in `fct_invoices` after batch 2?
5. When would you still choose ETL over ELT?
6. Why is loading raw data with `dbt seed` a bad idea?

**Answers**

1. Cheap/elastic in-warehouse compute; raw data is retained so transformations can be
   fixed and replayed; one engine instead of a separate transform server; SQL is
   accessible to more people; EL and T can evolve independently.
2. To make loads robust (a bad value cannot fail the load) and to keep typing,
   cleaning and its tests in version-controlled dbt models.
3. Intermediate and marts. Staging is 1:1 with a source and never joins; even the
   country mapping (a join to a seed) happens in `int_accounts__enriched`.
4. Raw: 2 (append-only history). Staging: 1 (latest version). Fact: 1 (merged/updated).
5. When data must be masked/filtered before it lands (strict PII rules), for heavy
   non-SQL processing, or for very low-latency streaming use cases.
6. Seeds are meant for tiny static reference tables; they are slow for volume, mix data
   into the code repo, have no load metadata, and bypass the EL tool's incremental
   and schema-evolution features.
