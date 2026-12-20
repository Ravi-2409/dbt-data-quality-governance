# 12 - Glossary

> Short definitions of every term used in this repo, with a pointer to where it is
> explained or implemented. Alphabetical.

**Access (model access)** - dbt setting `private | protected | public` controlling
which models may `ref()` a model. Public models are interfaces. `docs/02`, `docs/08`.

**Accuracy** - data quality dimension: values match reality. Tested via
reconciliations (`assert_invoice_amounts_reconcile.sql`). `docs/04`.

**Active metadata** - metadata that triggers actions (tags applying policies, schema
changes opening tickets). `docs/07`.

**adapter.dispatch** - dbt mechanism to pick a warehouse-specific macro
implementation (`duckdb__x`, `default__x`). `macros/utils/regex_full_match.sql`.

**Analysis (dbt)** - SQL compiled but never materialized (`dbt/analyses/`).

**Analytics engineering** - applying software engineering practices (version control,
tests, CI, modularity, docs) to analytics transformations. `docs/01`.

**ARPA** - average revenue per account = MRR / active customers.

**ARR** - annual recurring revenue = MRR x 12. `docs/09`.

**Artifact (dbt)** - JSON output of a dbt command: `manifest.json`,
`run_results.json`, `catalog.json`, `sources.json`. `docs/02`.

**Blue/green deployment** - build a full new version aside, test it, then swap.
`docs/10`.

**Catalog** - searchable inventory of datasets and their metadata (DataHub,
OpenMetadata, Unity Catalog). `docs/07`.

**CDC (change data capture)** - streaming every insert/update/delete from a source
database's log (e.g. Debezium). Gives exact history, unlike snapshots.

**Circuit breaker** - a step that stops downstream publishing when quality checks
fail (`saas_dq run` exit code, quarantine-rate test). `docs/06`.

**Classification** - sensitivity label of a column: public, internal, confidential,
pii, restricted. `docs/08`.

**Completeness** - dimension: all expected records and values are present (nulls,
volume). `docs/04`.

**Consistency** - dimension: data agrees across tables/systems and uses one
vocabulary (relationships, `cancelled` -> `canceled`). `docs/04`.

**Contract (dbt model contract)** - `contract: enforced: true`; build fails if the
model's columns/types differ from YAML. `docs/05`.

**Contraction MRR** - MRR decrease from customers who stay. `docs/09`.

**Crypto-shredding** - encrypting personal data with a per-person key and deleting
the key to "forget" the person. `docs/08`.

**Data contract** - versioned agreement on schema, semantics, SLAs and ownership of a
dataset, enforced in CI and at runtime. `contracts/`, `docs/05`.

**Data diff** - comparing a model's output between two versions/environments
(Datafold, data-diff). `docs/10`.

**Data downtime** - periods when data is missing, late or wrong. `docs/06`.

**Data mesh** - organizational approach: domain ownership, data as a product,
self-serve platform, federated governance. `docs/08`.

**Data observability** - understanding data health from signals (freshness, volume,
distribution, schema, lineage) with history. `docs/06`.

**Data owner / steward / custodian** - accountable decider / curator of meaning and
quality / implementer of controls. `docs/08`.

**DAG** - directed acyclic graph of model dependencies built from `ref()`/`source()`.

**Dedupe** - keep one row per key (here with `QUALIFY row_number() ... = 1`).
`macros/utils/dedupe.sql`.

**Defer (`--defer`)** - resolve refs to unselected nodes against another
environment's relations (prod) using a state manifest. `docs/10`.

**Delete+insert** - incremental strategy: delete target rows matching the new rows'
keys, then insert. `fct_account_activity_daily`. `docs/03`.

**Docs block** - reusable Markdown in `{% docs name %}` used via `{{ doc('name') }}`.
`models/docs.md`.

**Dynamic masking** - masking policy evaluated at query time per role (Snowflake,
BigQuery policy tags, Unity Catalog). `docs/08`.

**ELT / ETL** - load raw then transform in the warehouse / transform before loading.
`docs/01`.

**Entity (semantic layer)** - a join key concept (e.g. `account`) shared by semantic
models. `docs/09`.

**Ephemeral** - materialization inlined as a CTE, never built. `docs/03`.

**Expansion MRR** - MRR increase from existing customers. `docs/09`.

**Exposure** - declared downstream consumer (dashboard, ML job) in the dbt DAG.
`models/exposures.yml`.

**Freshness** - age of the newest data versus an SLA (`dbt source freshness`,
`checks/freshness.py`). `docs/06`.

**Generic test** - parameterized dbt test applied in YAML (`unique`, `is_positive`).
`dbt/tests/generic/`.

**generate_schema_name** - macro deciding the schema a node is built in; overridden
here for prod vs dev/ci naming. `macros/utils/generate_schema_name.sql`.

**Grain** - what one row represents (one invoice; one account per month). Test it.

**Group (dbt)** - named owner of a set of models, used with access. `_groups.yml`.

**Hard deletes (snapshot)** - how a snapshot handles rows deleted at the source
(`ignore`, `invalidate`, `new_record`). `docs/03`.

**High-water mark / watermark** - max value of a column (load time or event time) in
the target, used to select new rows. `docs/03`.

**HMAC / keyed hash** - hash with a secret key; pseudonymization resistant to
dictionary attacks. `docs/08`.

**Idempotent** - running twice gives the same result as once (`privacy.py`, merge).

**Incremental model** - model that processes only new/changed rows after the first
build. `docs/03`.

**`is_incremental()`** - Jinja macro, true when the target exists, the model is
incremental and not full-refreshed.

**Late-arriving data** - records delivered after newer records of the same stream.

**Lineage** - graph of how data flows between datasets/columns. `docs/07`.

**Logo churn** - share of customers lost in a period. `docs/09`.

**Manifest** - `manifest.json`, the full parsed dbt project graph.

**Materialization** - how dbt persists a model: view, table, incremental, ephemeral,
materialized view, snapshot. `docs/03`.

**Medallion architecture** - bronze/silver/gold layering (raw/staging/marts).

**Merge** - incremental strategy updating matches on `unique_key` and inserting the
rest. `fct_invoices`.

**MetricFlow** - the engine behind the dbt Semantic Layer. `docs/09`.

**Microbatch** - dbt 1.9+ incremental strategy processing time batches
automatically.

**MRR** - monthly recurring revenue, measured at month end. `docs/09`.

**MRR bridge** - MRR(m) = MRR(m-1) + new + expansion + reactivation - contraction -
churn.

**Net MRR retention (NRR)** - (start + expansion - contraction - churn) / start.

**Null-rate drift** - change in the share of NULLs versus a baseline window.
`checks/null_rate.py`.

**ODCS** - Open Data Contract Standard. `docs/05`.

**on_schema_change** - incremental setting for new/removed columns: ignore, fail,
append_new_columns, sync_all_columns.

**OpenLineage** - open standard for runtime lineage events. `docs/07`.

**Pseudonymization** - replacing identifiers so data cannot be attributed without
extra information; still personal data under GDPR. `docs/08`.

**PSI (population stability index)** - drift statistic comparing two distributions.

**Quarantine** - routing invalid rows to a separate table with a reason instead of
dropping them. `int_billing__quarantine`. `docs/04`.

**RBAC / ABAC** - role-based / attribute-based access control. `docs/08`.

**`ref()` / `source()`** - Jinja functions referencing dbt models / declared raw
tables; build the DAG. `docs/02`.

**Reactivation MRR** - MRR from returning former customers.

**Right to be forgotten** - GDPR Art. 17 erasure right. `src/saas_dq/privacy.py`.

**Row-level security** - policy filtering rows per user attributes.

**SCD (slowly changing dimension)** - types 0, 1, 2, 3 of handling attribute changes.
`docs/03`.

**Schema change detection** - diffing a table's columns against a stored snapshot.
`checks/schema_change.py`.

**Seed** - small static CSV loaded by `dbt seed` (reference data only).

**Semantic layer** - single definition of metrics/dimensions queried by name.
`docs/09`.

**Semi-additive measure** - summable across categories but not time (MRR, balances).

**Severity / warn_if / error_if** - dbt test outcome configuration and thresholds.

**Singular test** - one-off SQL test file returning failing rows.
`dbt/tests/singular/`.

**Slim CI** - building only `state:modified+` with `--defer`. `docs/10`.

**SLI / SLO / SLA** - indicator / internal objective / external agreement.

**Snapshot** - dbt resource capturing SCD2 history. `snapshots/`.

**Spine** - generated series of dates/months to densify sparse data.
`macros/utils/month_spine.sql`.

**Staging model** - 1:1 cleaned view over a source table (`stg_<source>__<entity>`).

**State (`--state`)** - directory with a previous `manifest.json` used for
comparison/deferral.

**store_failures** - persist failing test rows in an audit schema.

**Time spine** - one row per day required by MetricFlow.

**Timeliness** - dimension: data is available when needed. `docs/04`.

**Unique key** - column(s) identifying a row for merge/delete+insert/snapshots.

**Unit test (dbt)** - YAML test with mocked inputs and expected outputs for a model's
logic. `_finance__unit_tests.yml`.

**Uniqueness** - dimension: each entity is represented once.

**Validity** - dimension: values conform to formats, ranges and allowed sets.

**Volume anomaly** - unexpected change in row counts, here via z-score.
`checks/volume.py`.

**Write-audit-publish (WAP)** - write to an isolated place, audit, then publish.
`docs/10`.

**Z-score** - (x - mean) / stdev; number of standard deviations from the mean.
`docs/06`.
