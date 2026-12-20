# 07 - Lineage, Metadata and Data Catalogs

> Goal: explain what metadata and lineage are, how tools collect them, and compare the
> catalogs you will hear about in interviews (DataHub, OpenMetadata, Unity Catalog).
> Implementation: dbt's `manifest.json`/`catalog.json`, exposures, groups, column
> `meta`, and `scripts/lineage_report.py`.

## 1. Metadata: data about data

| Kind | Examples | Source in this repo |
|---|---|---|
| Technical | schemas, types, partitions, SQL | `catalog.json`, `manifest.json` |
| Operational | run times, row counts, freshness, test results | `run_results.json`, `dq_results` |
| Business | descriptions, glossary terms, metric definitions | YAML descriptions, `docs.md` |
| Governance | owner, classification (PII), access level | groups, `meta`, contracts |
| Social / usage | who queries what, popularity | warehouse query logs |

Without metadata, every question about data ("what does `arpa_usd` mean?", "who owns
`fct_invoices`?", "can I share this with a vendor?") becomes a Slack thread. A
**data catalog** collects metadata from every system into one searchable place.

## 2. Lineage

Lineage is the graph of how data flows: which datasets (and columns) are derived from
which, through which jobs.

```
raw.billing_invoices
   -> stg_billing__invoices
      -> int_billing__invoices_validated
         -> fct_invoices                       -> exposure: dq_observability_report
         -> int_invoices__monthly_revenue
            -> int_mrr__account_months
               -> fct_mrr_account_monthly
                  -> rpt_saas_metrics_monthly  -> exposure: executive_saas_dashboard
                  -> metric: mrr, arr
```

### Granularity

- **Table-level**: `fct_invoices` depends on `int_billing__invoices_validated`.
  dbt gives you this for free from `ref()`/`source()`.
- **Column-level**: `rpt_saas_metrics_monthly.arr_usd` comes from
  `fct_mrr_account_monthly.mrr_usd`, which comes from `billing_invoices.amount_cents`.
  Requires parsing SQL (dbt Cloud Explorer, SQLGlot-based tools, DataHub, Atlan).
  Essential for PII tracing: "where does `email` flow?"
- **Cross-system**: Postgres table -> Fivetran -> warehouse -> dbt -> Looker
  dashboard -> reverse-ETL to Salesforce. Exposures are dbt's way to add the
  "after dbt" part manually.

### How lineage is collected

1. **Static / declared**: parse code and configs (dbt manifest, Airflow DAGs, SQL
   parsing with SQLGlot). Available before anything runs; can miss dynamic SQL.
2. **Runtime / observed**: jobs emit events as they run. **OpenLineage** is the open
   standard (Linux Foundation): a run event says "job X read datasets A, B and wrote
   C" with facets (schema, row counts, column lineage). Airflow, Spark, dbt
   (`openlineage-dbt`), Flink and others emit it; Marquez is the reference backend.
3. **Query-log mining**: parse the warehouse's query history (Snowflake
   ACCESS_HISTORY, BigQuery INFORMATION_SCHEMA.JOBS). Catches ad-hoc and BI queries
   nothing else declares.

### What lineage is used for

- **Impact analysis**: "I'm changing `fct_invoices` - what breaks?" Slim CI's
  `state:modified+` is impact analysis automated (`docs/10`).
- **Root-cause analysis**: "the dashboard is wrong - which upstream step failed?"
- **Compliance**: GDPR requires knowing where personal data lives (record of
  processing). Column-level lineage from the `email` source column shows every copy.
- **Cost and cleanup**: find tables nobody reads downstream.
- **Trust**: consumers see where a number comes from and its test status.

Run it here:

```
make docs                                   # writes dbt/target/manifest.json
make lineage MODEL=stg_billing__invoices    # upstream + downstream + PII columns
dbt ls --project-dir dbt --profiles-dir dbt -s source:billing.invoices+
```

`scripts/lineage_report.py` is ~80 lines: it loads `manifest.json`, walks
`parent_map` (upstream) and `child_map` (downstream) breadth-first, and lists columns
whose `meta.classification` is `pii` with their masking policy. The output shows the
raw `email` in the source and staging (masking: none) and only masked variants in
`dim_accounts` - a governance audit generated from metadata.

## 3. dbt as a metadata producer

dbt is often the richest metadata source in a data platform:

```
manifest.json
  nodes:          models, tests, seeds, snapshots (+ compiled SQL, config, meta,
                  description, columns, group, access, contract)
  sources:        raw tables + freshness config
  exposures:      dashboards, ML jobs
  metrics / semantic_models
  parent_map / child_map:  the DAG
catalog.json:     actual column types and stats from the warehouse
run_results.json: status, timing, failures per node
```

Good metadata hygiene in this repo:

- every model has a description; key columns reuse **docs blocks**
  (`{{ doc('mrr') }}`) so the same definition appears everywhere;
- `persist_docs` writes descriptions into the warehouse as table/column comments, so
  tools that never read dbt (a SQL IDE, the warehouse UI) still show them;
- `meta` holds machine-readable tags (`classification`, `masking`, `owner`,
  `certified: true`) that a catalog can ingest as tags/terms;
- groups give every mart an owner with a contact;
- exposures connect marts to the dashboards and ML jobs that use them.

`dbt docs generate && dbt docs serve` builds a static catalog site with a lineage
graph - often the first catalog a team has.

## 4. Data catalogs compared

### DataHub

- Origin: LinkedIn, open source (Apache 2.0); commercial SaaS by Acryl Data.
- Architecture: a **metadata graph** (entities, aspects, relationships) backed by a
  relational store + Elasticsearch + a graph index; changes flow as events over
  Kafka (Metadata Change Proposals) so other systems can react in real time.
- Ingestion: push (emitters, OpenLineage) and pull (100+ connectors via a Python
  ingestion framework with YAML "recipes"). The dbt source reads `manifest.json`,
  `catalog.json`, `run_results.json` and maps dbt `meta` to tags, terms and owners.
- Strengths: scale, event-driven "active metadata", column-level lineage, flexible
  model. Trade-off: operationally heavy to self-host.

### OpenMetadata

- Origin: team behind Uber's Databook; open source; commercial SaaS by Collate.
- Architecture: a **unified metadata schema** (JSON Schema based) with an API server,
  MySQL/Postgres + Elasticsearch; ingestion via Airflow-based connectors.
- Built in: data quality tests and profiler, glossary, lineage (incl. column-level),
  collaboration (conversations, tasks), data contracts support.
- Strengths: batteries included, simpler to run than DataHub. Trade-off: less of an
  event-streaming backbone.

### Unity Catalog (Databricks)

- Not just a catalog: a **governance layer** of the lakehouse. Three-level namespace
  `catalog.schema.table`; manages tables, volumes (files), ML models, functions.
- Enforces **access control** (GRANTs on catalogs/schemas/tables, row filters, column
  masks), captures **lineage automatically at runtime** (table- and column-level for
  queries run on Databricks compute), audit logs, and Delta Sharing for external
  sharing. Open-sourced (Unity Catalog OSS) in 2024.
- Strength: catalog and enforcement in one place. Trade-off: richest inside
  Databricks; outside it you rely on its open APIs.

| | DataHub | OpenMetadata | Unity Catalog |
|---|---|---|---|
| Primary role | metadata graph | metadata platform | lakehouse governance |
| Enforces access | no (documents) | no (documents) | yes |
| Lineage | ingest + OpenLineage | ingest + parsing | runtime, automatic |
| Built-in DQ | assertions | tests + profiler | via Lakehouse Monitoring |

Others to recognize: **Amundsen** (Lyft, search-first, open source), **Atlan**,
**Collibra**, **Alation** (commercial, governance/stewardship workflows), **Microsoft
Purview**, **Google Dataplex** / BigQuery data catalog, **AWS Glue Data Catalog**
(technical metastore for Athena/EMR, plus Lake Formation for permissions), **Snowflake
Horizon**.

### How you would connect this repo to a catalog

```
 dbt build / docs generate --> target/*.json --> catalog ingestion (dbt source)
 saas_dq results           --> custom emitter / API --> assertion results on datasets
 openlineage-dbt wrapper   --> OpenLineage events --> Marquez / DataHub / OM
 warehouse (DuckDB here)   --> catalog connector  --> schemas, profiles
```

Map `meta.classification: pii` to a PII tag, `group` owner to dataset owner, docs
blocks to glossary terms, `certified: true` to a certification badge, and exposures
to dashboard entities.

## 5. Active metadata

Classic catalogs are passive (a place to look things up). "Active metadata" means
metadata triggers actions: a schema change event opens a ticket for downstream owners,
a PII tag automatically applies a masking policy, a failed assertion marks the
dashboard as untrusted, usage stats drive deprecation of unused tables. The Python
checks writing to `dq_results` and the CI using `manifest.json` are small examples.

## 6. Pitfalls

- A catalog without ownership and descriptions is an empty search box. Metadata
  quality is a process (definition of done: description + owner + tests).
- Lineage that stops at dbt. Add exposures; ingest BI metadata.
- Stale metadata: ingest on every deploy, not once a quarter.
- Treating a catalog as access control - DataHub/OpenMetadata *document* policies;
  the warehouse (or Unity Catalog, Lake Formation) *enforces* them.

## Check yourself

1. Give one example each of technical, operational, business and governance metadata.
2. Table-level vs column-level lineage: which one do you need to trace PII?
3. What is OpenLineage and how does it differ from parsing `manifest.json`?
4. Which of DataHub, OpenMetadata, Unity Catalog actually enforces permissions?
5. What does `persist_docs` do and why is it useful?
6. Which dbt files would a catalog ingest, and what does each provide?

**Answers**

1. Technical: column types (`catalog.json`). Operational: run duration/test status
   (`run_results.json`, `dq_results`). Business: the MRR definition (docs block).
   Governance: owner group, `classification: pii`.
2. Column-level - PII travels in specific columns, possibly renamed or transformed.
3. An open standard for runtime lineage events emitted by jobs as they run (inputs,
   outputs, facets). Manifest parsing is static/declared and dbt-only; OpenLineage is
   observed and cross-tool.
4. Unity Catalog (DataHub/OpenMetadata document and can propagate tags, but the
   engine enforces access).
5. Writes model/column descriptions into the warehouse as comments, so any tool that
   reads warehouse metadata shows them, not only dbt docs.
6. `manifest.json` (graph, configs, descriptions, meta, owners, exposures),
   `catalog.json` (warehouse column types/stats), `run_results.json` (test/run
   outcomes), `sources.json` (freshness).
