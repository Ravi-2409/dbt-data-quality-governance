# 11 - Great Expectations, Soda and the Data Quality Tooling Landscape

> Goal: be able to compare the main data quality tools, translate this repo's checks
> into each of them, and choose sensibly. This repo hand-builds its checks so you
> understand the internals; in a company you would often adopt one of these.

## 1. The landscape at a glance

| Tool | Style | Best at |
|---|---|---|
| dbt tests | SQL/YAML in the dbt project | tests next to transformations |
| dbt-expectations | dbt package (macros) | GE-style tests without leaving dbt |
| Elementary | dbt package + UI | dbt-native observability, anomaly tests |
| Great Expectations (GX) | Python library | rich expectations on any data source |
| Soda (Core / Cloud) | YAML checks language (SodaCL) | readable checks, many sources |
| Deequ / PyDeequ | Scala/Python on Spark | big data quality on Spark |
| Pandera | Python dataframe schemas | pandas/Polars validation in code |
| Monte Carlo, Bigeye... | SaaS observability | ML monitors, lineage, UI at scale |

They overlap a lot. The real differences are **where checks run** (inside the
transformation tool, as a separate step, or continuously from outside), **who writes
them** (analytics engineers in SQL/YAML, data engineers in Python, or nobody - ML
monitors), and **what happens after** (fail a build, alert, dashboard).

## 2. Great Expectations (GX Core)

### Concepts

- **Expectation**: a verifiable assertion, e.g.
  `ExpectColumnValuesToNotBeNull(column="invoice_id")`. 300+ built in.
- **Expectation Suite**: a named collection of expectations for a dataset.
- **Data Source / Data Asset / Batch Definition**: how GX connects (Postgres,
  Snowflake, Spark, pandas, files) and which slice of data ("today's partition") to
  validate.
- **Validation Definition**: suite + batch definition.
- **Checkpoint**: runs one or more validation definitions and triggers **Actions**
  (Slack alert, update **Data Docs** - a generated HTML quality report).
- **Data Context**: the project configuration holding all of the above.

### This repo's checks in GX (GX Core 1.x style)

```python
import great_expectations as gx

ctx = gx.get_context()
ds = ctx.data_sources.add_postgres("wh", connection_string="${WAREHOUSE_URL}")
asset = ds.add_table_asset("fct_invoices", table_name="fct_invoices")
batch_def = asset.add_batch_definition_whole_table("all")

suite = ctx.suites.add(gx.ExpectationSuite(name="fct_invoices"))
suite.add_expectation(gx.expectations.ExpectColumnValuesToBeUnique(
    column="invoice_id"))
suite.add_expectation(gx.expectations.ExpectColumnValuesToBeBetween(
    column="amount_usd", min_value=0, max_value=1_000_000))
suite.add_expectation(gx.expectations.ExpectColumnValuesToBeInSet(
    column="invoice_status", value_set=["paid", "open", "void", "uncollectible"]))
suite.add_expectation(gx.expectations.ExpectColumnValuesToMatchRegex(
    column="invoice_id", regex=r"^inv_[0-9]{7}$"))
suite.add_expectation(gx.expectations.ExpectTableRowCountToBeBetween(
    min_value=1000))

vd = ctx.validation_definitions.add(
    gx.ValidationDefinition(name="invoices", data=batch_def, suite=suite))
checkpoint = ctx.checkpoints.add(gx.Checkpoint(
    name="nightly", validation_definitions=[vd],
    actions=[gx.checkpoint.UpdateDataDocsAction(name="docs")]))
result = checkpoint.run()
```

Compare with `contracts/fct_invoices.yml`: the same rules, expressed as YAML and
validated by ~290 lines of `src/saas_dq/contracts.py`.

### Strengths and weaknesses

- (+) Very rich expectation library (distributions, KL divergence, column pair rules),
  works on pandas/Spark/SQL, Data Docs are good for stakeholders.
- (+) Python-native: fits Airflow tasks, notebooks, ML pipelines (validate training
  data before fitting).
- (-) Heavier setup and API churn across major versions (0.x -> 1.x changed a lot).
- (-) Checks live outside the transformation code, so they can drift from the models.

## 3. Soda (Soda Core + SodaCL)

Soda checks are written in **SodaCL**, a YAML-based language designed to be readable
by non-engineers, and run with `soda scan`.

### This repo's checks in SodaCL

```yaml
# checks/fct_invoices.yml   ->   soda scan -d warehouse -c config.yml checks/
checks for fct_invoices:
  - row_count > 1000
  - duplicate_count(invoice_id) = 0
  - missing_count(invoice_id) = 0
  - min(amount_usd) >= 0
  - invalid_count(invoice_status) = 0:
      valid values: [paid, open, void, uncollectible]
  - invalid_percent(invoice_id) = 0:
      valid regex: ^inv_[0-9]{7}$
  - freshness(loaded_at) < 48h
  - schema:
      fail:
        when required column missing: [invoice_id, amount_usd, invoice_status]
        when wrong column type:
          amount_usd: decimal

checks for product_events:
  - missing_percent(platform):
      warn: when > 2.5%
      fail: when > 5%
  - anomaly detection for row_count     # Soda Cloud: learns history
  - values in (account_id) must exist in dim_accounts (account_id)
```

Each line maps one-to-one onto something in this repo: `row_count` and anomaly
detection = `checks/volume.py`, `freshness` = `checks/freshness.py`,
`missing_percent` warn/fail = `checks/null_rate.py` (Soda checks the level; our drift
check compares against history), `schema` = `checks/schema_change.py` + the contract's
schema part, reference check = dbt `relationships`.

### Strengths and weaknesses

- (+) Very readable YAML; quick to adopt; many connectors; warn/fail thresholds per
  check; Soda Cloud adds history, anomaly detection, incidents, data contracts.
- (+) Runs anywhere (CLI, Airflow, CI), independent of dbt.
- (-) Advanced features (anomaly detection, contracts UI, alert routing) are in the
  commercial cloud product.
- (-) Like GX, checks live in a separate place from transformations.

## 4. dbt-native options

- **Built-in tests** (`unique`, `not_null`, `accepted_values`, `relationships`) +
  custom generic and singular tests - this repo's main layer.
- **dbt-utils**: `unique_combination_of_columns`, `expression_is_true`,
  `accepted_range`, `recency`, `equal_rowcount`... (re-implemented here in
  `dbt/tests/generic/` so you can read them).
- **dbt-expectations**: a port of many GX expectations as dbt macros
  (`expect_column_values_to_be_between`, `expect_table_row_count_to_be_between`,
  distribution tests).
- **Elementary**: dbt package that stores run/test results in your warehouse,
  adds anomaly tests (volume, freshness, column metrics with seasonality), schema
  change tests, and a UI/report plus alerts. Conceptually the closest to what
  `src/saas_dq` + the `log_run_results` hook do by hand.
- **Unit tests** (dbt 1.8+) for logic, as in `_finance__unit_tests.yml`.

The advantage of dbt-native: tests sit next to the model, are versioned with it, run
in `dbt build` (failures skip children), and appear in lineage and docs.

## 5. Comparison

| Criterion | dbt tests | Great Expectations | Soda |
|---|---|---|---|
| Language | SQL + YAML | Python | YAML (SodaCL) |
| Runs | in `dbt build` | separate step | separate step |
| Non-SQL data | no | pandas, Spark | Spark, some files |
| Anomaly detection | Elementary pkg | limited | Soda Cloud |
| Stakeholder report | dbt docs | Data Docs | Soda Cloud UI |

Notes:

- **Deequ** (AWS, Spark): metrics computation + constraint verification +
  anomaly detection on huge datasets with Spark, incremental metrics via a repository
  - natural in EMR/Glue/Databricks pipelines.
- **Pandera / Pydantic**: validate dataframes or records *in application code* -
  great for Python ingestion jobs and ML feature pipelines (validate before writing).

## 6. Choosing (a decision framework)

1. **Most transformations in dbt?** Start with dbt tests + a package (dbt-utils,
   dbt-expectations or Elementary). Lowest friction, best placement.
2. **Validating data outside dbt** (Spark jobs, raw files, ML training sets, many
   warehouses)? GX (Python-heavy teams) or Soda (YAML, broader audience).
3. **Hundreds/thousands of tables, nobody can write checks for all?** Commercial
   observability with automatic ML monitors and lineage; keep explicit tests for
   critical business rules.
4. **Contracts between teams?** A contract spec (ODCS) validated by whichever engine
   you already run - Soda and datacontract-cli can execute contract YAML directly.

Avoid running three overlapping tools with three alert channels. Pick one layer for
build-time tests, one for runtime observability, and route both to the same owners.

## 7. Why this repo builds its own

- **Learning**: a z-score volume monitor, a schema-diff, a contract validator and a
  results table are each < 150 lines - after writing them, every vendor feature is
  "oh, that's the volume check with seasonality".
- **Zero dependencies / offline CI**: the repo runs on a fresh runner with
  `pip install` of dbt and DuckDB only.
- **Interview value**: you can explain the internals, the statistics, and the
  trade-offs of buying vs building.

In a real team: keep the dbt tests and contracts, replace `src/saas_dq/checks/` with
Elementary or Soda unless there is a specific need, and spend the saved time on
ownership and alert routing.

## Check yourself

1. Translate "amount_usd must be between 0 and 1,000,000" into a dbt test, a GX
   expectation and a SodaCL check.
2. What is a GX Checkpoint?
3. Main advantage of dbt-native tests over external tools?
4. When would you pick Deequ?
5. Which tool would you use to validate an ML training dataframe before fitting, and
   why?
6. What is the risk of adopting GX, Soda and Elementary at the same time?

**Answers**

1. dbt: a custom `accepted_range`-style generic test or `expression_is_true` with
   `amount_usd between 0 and 1000000`; GX:
   `ExpectColumnValuesToBeBetween(column="amount_usd", min_value=0,
   max_value=1000000)`; SodaCL: `min(amount_usd) >= 0` and `max(amount_usd) <=
   1000000` (or `invalid_count` with `valid min/max`).
2. The object that runs one or more validation definitions (suite + batch) and then
   executes actions such as alerts and Data Docs updates.
3. Tests live and version with the model, run inside `dbt build` so failures stop
   downstream models, and show up in lineage/docs.
4. Large Spark-based pipelines (EMR, Glue, Databricks) where data never sits in a SQL
   warehouse, or when you need incremental metric computation at big-data scale.
5. Pandera or GX: both validate pandas/Spark dataframes in Python where the ML code
   runs; Pandera is lighter for schema/value checks inside code.
6. Overlapping checks, duplicated alerts and unclear ownership - alert fatigue and
   cost without more coverage.
