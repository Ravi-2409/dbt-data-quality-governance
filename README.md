![05-dbt-data-quality-governance](docs/cover.png)

# Analytics Engineering, Data Quality and Governance with dbt: Subscription SaaS

> **Printable guide:** this README, every learning doc and the interview prep are also bundled as one PDF in [docs/GUIDE.pdf](docs/GUIDE.pdf).

## What this is

A complete, runnable analytics engineering project that turns messy SaaS data into
trusted, governed business metrics - and teaches every concept along the way.
**Lumen Metrics**, a fictional B2B SaaS company, sells seat-based subscriptions
(Starter, Growth, Enterprise; monthly or annual). Leadership wants MRR, ARR, churn and
net retention every week; product wants engagement data for a churn model. The data
comes from three systems - an app database, a billing provider and a product event
stream - and arrives with real-world defects: duplicates, inconsistent spellings,
orphan records, negative amounts, future timestamps, late events, a surprise schema
change and a null spike after an SDK release. This repo builds the full answer:
ELT into DuckDB, a layered **dbt** project (sources with freshness, staging,
intermediate, marts, incremental models, an SCD2 snapshot, contracts, exposures,
a semantic layer), a **testing pyramid** (lint, unit tests, ~100 dbt data tests,
reconciliations), **data contracts** validated by Python, a **data observability**
layer (freshness, z-score volume anomalies, null-rate drift, schema-change detection,
results history), **governance** in code (owners, access levels, PII classification
and masking, a GDPR erasure procedure) and **CI/CD** with slim CI. It runs locally in
about a minute with no cloud account.

## Architecture

```
  SOURCES (simulated)          EL (ingest.py)          WAREHOUSE: DuckDB file
  -------------------          --------------          ------------------------------
  app DB: accounts, plans,     CSV extract   append    raw.*  (all VARCHAR,
          subscriptions   -->  ----------->  only  --> _loaded_at, _batch_id)
  billing: invoices,           schema evolution              |  dbt source() + freshness
           payments            (new cols added)              v
  product: events                                       staging  stg_<src>__<entity>
  (scripts/generate_data.py,                            views: cast, rename, dedupe,
   deliberate defects)                                  normalize            |
                                                             v               v
                                       snapshots: snap_app__subscriptions (SCD2)
                                                             |
                                                        intermediate  int_*
                                                        validation + quarantine,
                                                        MRR spread, month spine
                                                             |
                         +-----------------------+-----------+-----------+
                         v                       v                       v
                    marts/core              marts/finance           marts/product
                    dim_accounts (contract) fct_mrr_account_monthly fct_product_events
                    fct_invoices (incr.)    rpt_saas_metrics_monthly (incremental)
                    fct_payments (incr.)    (contract, public)      fct_account_
                    dim_subscriptions_hist.                         activity_daily
                         |                       |                       |
                         +---- semantic layer: metrics mrr, arr, churn --+
                         |                                               |
                    exposures: executive dashboard, churn ML features, DQ report

  QUALITY  : sqlfluff/ruff -> dbt unit tests + pytest -> dbt data tests -> singular
             reconciliations -> data contracts -> observability (saas_dq) -> dq_results
  GOVERNANCE: groups/owners, model access, PII meta + mask_pii, privacy.py (GDPR)
  CI/CD    : pre-commit; GitHub Actions: lint, test, full build, slim CI (state:modified+)
```

## Tech stack

| Tool | Why it's used | Alternatives |
|---|---|---|
| dbt Core 1.9+ | SQL transformations, tests, docs, lineage | SQLMesh, Dataform |
| DuckDB (dbt-duckdb) | free local warehouse, fast, CI-friendly | Snowflake, BigQuery |
| Python 3.11+ | loader, generator, observability, contracts | Spark jobs, Go |
| pytest | unit tests of the Python DQ layer | unittest |
| sqlfluff | SQL linting in pre-commit and CI | sqlfmt, SQLFluff dbt mode |
| ruff | Python lint + format | flake8 + black |
| pre-commit | checks before every commit | lefthook, husky |
| GitHub Actions | CI incl. slim CI | GitLab CI, dbt Cloud CI |
| YAML data contracts | producer/consumer agreements | ODCS tools, Soda contracts |
| MetricFlow YAML | semantic layer definitions | LookML, Cube |
| Docker Compose | one-command reproducible run | devcontainers |

## How it works (data flow)

1. **Generate** - `scripts/generate_data.py` simulates 18 months of the business
   (deterministic seed): accounts, subscriptions evolving at each renewal (expansion,
   contraction, upgrades, churn, reactivation), invoices and payments, 45 days of
   product events. It injects defects on purpose. **Batch 1** = history up to the day
   before the as-of date; **batch 2** = the as-of day's delta (renewals, open invoices
   now paid, subscription changes, new + late events, a new column, a null spike).
2. **Load (EL)** - `src/saas_dq/ingest.py` appends CSVs to `raw.*` as VARCHAR with
   `_loaded_at`/`_batch_id`, evolving the schema when new columns appear.
3. **Transform (dbt)** - `dbt build` runs seeds, staging views, intermediate logic,
   the snapshot, marts and all tests in DAG order; failing tests skip descendants.
   Invalid billing rows are labelled and routed to `int_billing__quarantine`.
4. **Metrics** - invoices are normalized to monthly amounts, measured at month end,
   densified per account-month, classified into MRR movements, aggregated into
   `rpt_saas_metrics_monthly` (MRR, ARR, bridge, churn, NRR, ARPA).
5. **Observe** - `python -m saas_dq run` executes `dq/checks.yml` (freshness, volume,
   null drift, schema change) and the rules of `contracts/*.yml`, appends results to
   `observability.dq_results`, and exits non-zero on failure (circuit breaker).
6. **Day 2** - `make day2` loads batch 2: incremental models MERGE status changes,
   the snapshot records new versions, and observability flags the incidents.

## Quickstart

### Without Docker (Python 3.11+)

```bash
python3 -m venv .venv && source .venv/bin/activate
make setup                 # pip install -r requirements*.txt
cp .env.example .env       # optional; defaults work out of the box
make run                   # data -> load -> seed -> build -> freshness -> docs -> dq
make day2                  # next day's delta: incremental + snapshot + incidents
make test                  # 60 pytest tests
make lint                  # ruff + sqlfluff
make docs-serve            # dbt docs + lineage graph on http://localhost:8080
```

Expected output (abridged):

```
make run
  loaded   28919 rows into raw.product_events            (row counts vary by date)
  Done. PASS=113 WARN=10 ERROR=0 SKIP=0 NO-OP=3 TOTAL=126   <- dbt build
  5 of 5 PASS freshness of product.events                    <- source freshness
  summary: pass=48                                           <- saas_dq run
make day2
  OK snapshotted dev_snapshots.snap_app__subscriptions ... OK 14
  OK created sql incremental model dev_marts.fct_invoices ... OK 36
  FAIL  raw_events_platform_null_drift   null rate 0.00% -> 39.12% (+39.1 pp)
  WARN  raw_events_schema                added=['app_version']
```

The 10 WARNs are intentional: they are tests on known upstream defects
(`severity: warn`) whose rows are cleaned or quarantined downstream.

### With Docker

```bash
make up            # docker compose up --build: full pipeline + tests in a container
make down
```

### Useful extras

```bash
make lineage MODEL=rpt_saas_metrics_monthly    # upstream/downstream + PII audit
make forget ACCOUNT=acc_00042 REQUEST=REQ-1 && make build   # GDPR erasure demo
dbt test --project-dir dbt --profiles-dir dbt -s test_type:unit
python scripts/generate_data.py --batch 1 --as-of 2026-06-30   # reproducible date
```

## Repository structure

```
.
|-- README.md, LICENSE, Makefile, Dockerfile, docker-compose.yml
|-- requirements.txt / requirements-dev.txt / pyproject.toml (ruff, pytest)
|-- .env.example              env vars read by dbt profile and Python
|-- .pre-commit-config.yaml   ruff, sqlfluff, yaml, secrets, contract lint
|-- .sqlfluff, .sqlfluffignore, .sqlfluff_libs/   SQL lint config + jinja stubs
|-- .github/workflows/ci.yml  lint, test, dbt-build, slim-ci
|-- scripts/
|   |-- generate_data.py      CLI for the deterministic data generator
|   `-- lineage_report.py     lineage + PII audit from manifest.json
|-- src/saas_dq/
|   |-- datagen.py            business simulation + defect injection
|   |-- ingest.py             EL: append-only raw loads, schema evolution
|   |-- checks/               freshness, volume (z-score), null drift, schema change
|   |-- contracts.py          data contract parsing + validation
|   |-- results.py            observability.dq_results writer
|   |-- privacy.py            GDPR right-to-erasure procedure
|   `-- runner.py             CLI: run suite / validate contracts, exit codes
|-- contracts/                fct_invoices.yml, dim_accounts.yml (data contracts)
|-- dq/checks.yml             observability suite configuration
|-- dbt/
|   |-- dbt_project.yml, profiles.yml (env vars, dev/ci/prod targets)
|   |-- models/staging/       sources (+freshness), stg_* views, unit tests
|   |-- models/intermediate/  validation, quarantine, MRR spread, spine
|   |-- models/marts/         core / finance / product (+ contracts, unit tests)
|   |-- models/semantic/      time spine, semantic models, metrics
|   |-- models/docs.md, exposures.yml, _groups.yml
|   |-- macros/               utils (schema naming, money, spine, dedupe, dispatch),
|   |                         governance (mask_pii, log_run_results)
|   |-- tests/generic/        is_positive, not_in_future, row_count_anomaly, ...
|   |-- tests/singular/       MRR bridge, money reconciliation, quarantine breaker
|   |-- snapshots/            snap_app__subscriptions (SCD2, YAML syntax)
|   |-- seeds/                country_codes, event_taxonomy (reference data)
|   `-- analyses/             mrr_by_segment.sql
|-- tests/                    pytest suite (60 tests)
`-- docs/                     12 learning docs + INTERVIEW_PREP.md
```

## What you'll learn

Read the docs in order; each ends with a "Check yourself" quiz.

1. [Analytics engineering and ELT](docs/01-analytics-engineering-and-elt.md) - why
   ELT, layers, the role.
2. [dbt fundamentals and project structure](docs/02-dbt-fundamentals-and-project-structure.md)
   - ref/source, DAG, configs, naming, selectors, artifacts.
3. [Materializations, incremental models and snapshots](docs/03-materializations-incremental-and-snapshots.md)
   - strategies, watermarks, late data, pitfalls, SCD2.
4. [Testing strategy and data quality dimensions](docs/04-testing-strategy-and-data-quality-dimensions.md)
   - the pyramid, six dimensions, severity, quarantine.
5. [Data contracts](docs/05-data-contracts.md) - spec, enforcement, versioning,
   breaking changes.
6. [Data observability](docs/06-data-observability.md) - five pillars, z-scores,
   drift, schema changes, circuit breakers.
7. [Lineage, metadata and catalogs](docs/07-lineage-metadata-and-catalogs.md) -
   OpenLineage, DataHub, OpenMetadata, Unity Catalog.
8. [Data governance: PII, masking, access, GDPR](docs/08-data-governance-pii-and-access.md)
   - ownership, classification, masking, right to be forgotten.
9. [Semantic layer and SaaS metrics](docs/09-semantic-layer-and-saas-metrics.md) -
   MRR/ARR/churn done right, MetricFlow.
10. [CI/CD for data](docs/10-ci-cd-for-data.md) - pre-commit, GitHub Actions, slim CI,
    write-audit-publish.
11. [Great Expectations, Soda and tooling](docs/11-great-expectations-soda-and-tooling.md)
    - comparison and translations of this repo's checks.
12. [Glossary](docs/12-glossary.md)
13. [Interview prep](docs/INTERVIEW_PREP.md)

## Production considerations

- **Scale**: the same dbt project runs on Snowflake/BigQuery/Databricks by switching
  adapter and profile. For large facts add partitioning/clustering,
  `incremental_predicates` or `insert_overwrite`, consider `microbatch` for events,
  and run expensive tests on recent partitions only (`where:` config).
- **Cost**: views for staging, incremental for big facts, slim CI with `--defer`
  (and zero-copy `dbt clone`) for PRs, metadata-based observability instead of full
  scans, retention policies on raw history.
- **Security**: secrets only via env vars/secret stores (key-pair or OIDC auth),
  least-privilege roles per layer (`grants` config), raw/staging restricted, dynamic
  masking policies and keyed hashing/tokenization for PII, audit logs for erasure.
- **Monitoring**: `dq_results` and `dbt_run_results` history, alert routing to group
  owners, SLOs per tier-1 dataset, circuit breaker before publishing, incident
  runbook (docs/06).
- **Orchestration**: run `ingest -> dbt build -> saas_dq run -> publish` in Airflow/
  Dagster/dbt Cloud; upload `manifest.json` after each prod run for slim CI.

## Next steps / extensions

- Replace the hand-written checks with Elementary or Soda and compare the output.
- Add `dbt_project_evaluator` and `dbt_utils`; turn on model versions for a v2 of
  `fct_invoices`.
- Run MetricFlow locally (`dbt-metricflow`) and query `mrr` by segment.
- Emit OpenLineage events and view them in Marquez; ingest artifacts into DataHub or
  OpenMetadata.
- Port to Snowflake with masking policies and `grants`; use `dbt clone` in CI.
- Add a churn-prediction notebook that reads the `churn_prediction_features` exposure
  models.

## How to talk about this in an interview

Lead with the business problem and the trust gap ("three systems, defective data,
conflicting metric definitions"), then the layered design, then the quality and
governance mechanisms with one concrete incident each (the null spike the dbt tests
missed, the incremental quarantine bug the relationships test caught). Close with
what you would change at 100x scale. Scripts, 30 model answers, a system design
question and a cheat sheet are in [docs/INTERVIEW_PREP.md](docs/INTERVIEW_PREP.md).
