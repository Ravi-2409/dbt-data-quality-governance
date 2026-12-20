# 02 - dbt Fundamentals and Project Structure

> Goal: know what dbt actually does when you type `dbt build`, how a project is laid
> out, and the conventions that make a 500-model project still navigable. Every
> concept points at a file in `dbt/`.

## 1. What dbt is (and is not)

dbt ("data build tool") is a **compiler and a runner for SQL transformations**:

1. You write `SELECT` statements with a sprinkle of Jinja (`{{ ref('x') }}`).
2. dbt **parses** the whole project, resolves every `ref()`/`source()` into a
   dependency graph (a DAG), and **compiles** Jinja into plain SQL.
3. dbt **runs** the compiled SQL in DAG order, wrapping each `SELECT` in the DDL/DML
   needed for its materialization (`create view as`, `create table as`, `merge into`).
4. dbt **tests** the results by running more `SELECT`s that return failing rows.

What dbt is *not*: an ingestion tool, a scheduler (dbt Core has none; dbt Cloud does),
a storage engine, or a query engine. All compute happens in the warehouse - here
DuckDB via the `dbt-duckdb` adapter. Change the adapter and profile and the same
project runs on Snowflake, BigQuery, Databricks, Redshift or Postgres (modulo dialect).

```
                 parse                compile                  execute
 models/*.sql  -------->  manifest  ---------->  target/compiled  -------->  warehouse
 *.yml, macros            (DAG)                  (pure SQL)        adapter
                                                                    |
                          run_results.json  <-----------------------+
```

## 2. The two configuration files

### `dbt/dbt_project.yml` - what the project is

- `name`, `profile` (which connection profile to use), paths to each resource folder.
- `flags:` - here `send_anonymous_usage_stats: false` so CI makes no telemetry calls.
- `vars:` - project variables (`events_lookback_days`, `reporting_date`), overridable
  with `--vars '{...}'`.
- `on-run-end:` - a hook that calls the macro `log_run_results` after every run.
- Folder-level configs with `+` prefix: `staging: +materialized: view`,
  `marts: +materialized: table`, `+schema`, `+group`, `+persist_docs`.

Configuration precedence (most specific wins):
`config()` in the .sql file  >  model YAML `config:`  >  `dbt_project.yml` folder.

### `dbt/profiles.yml` - where to connect

Contains **targets** (`dev`, `ci`, `prod`). Every value comes from
`env_var('NAME', 'default')`, so no secrets live in git and the same file works on a
laptop, in CI and in production. Normally `profiles.yml` lives in `~/.dbt/`; we keep
it in the repo (with only env vars) and pass `--profiles-dir dbt`. The commented
Snowflake/BigQuery blocks show production-grade auth (key pair, OAuth/workload
identity) - never passwords in files.

## 3. Resource types used in this repo

| Resource | Where | Purpose |
|---|---|---|
| source | `models/staging/*/_*__sources.yml` | declare raw tables + freshness |
| model | `models/**.sql` | a SELECT dbt materializes |
| seed | `seeds/*.csv` | small static reference data |
| snapshot | `snapshots/*.yml` | SCD2 history of a mutable table |
| data test | YAML + `tests/` | assertions returning failing rows |
| macro | `macros/**.sql` | reusable Jinja functions |
| analysis | `analyses/*.sql` | compiled, never materialized |
| exposure | `models/exposures.yml` | downstream consumers (dashboards, ML) |
| group | `models/_groups.yml` | ownership for access control |
| semantic model / metric | `models/semantic/_semantic.yml` | semantic layer |

## 4. `ref()` and `source()` - the heart of dbt

```sql
select * from {{ source('billing', 'invoices') }}   -- raw table dbt did not build
select * from {{ ref('stg_billing__invoices') }}    -- a model dbt builds
```

They do three things:

1. **Resolve the physical name** for the current target:
   `ref('fct_invoices')` -> `"saas"."dev_marts"."fct_invoices"` in dev,
   `"saas"."marts"."fct_invoices"` in prod. You never hard-code schemas.
2. **Declare a dependency**, which builds the DAG. dbt runs parents before children,
   in parallel where possible (`threads`).
3. **Feed lineage and docs**: the docs site and every catalog that reads
   `manifest.json` can draw the graph from raw table to dashboard.

Never write `from dev_staging.stg_x` by hand. It breaks environments, lineage and
`--defer` (slim CI).

## 5. Project structure and naming conventions

```
dbt/
  dbt_project.yml, profiles.yml
  models/
    staging/                  one folder per SOURCE SYSTEM
      app/      _app__sources.yml  _app__models.yml  stg_app__accounts.sql ...
      billing/  stg_billing__invoices.sql  stg_billing__payments.sql
      product/  stg_product__events.sql
    intermediate/             int_<entity>__<verb/what>.sql
    marts/                    one folder per BUSINESS DOMAIN
      core/     dim_accounts, dim_plans, dim_subscriptions_history,
                fct_invoices, fct_payments
      finance/  fct_mrr_account_monthly, rpt_saas_metrics_monthly
      product/  fct_product_events, fct_account_activity_daily
    semantic/                 time spine + semantic models/metrics
    docs.md  exposures.yml  _groups.yml
  macros/   utils/  governance/
  tests/    generic/ (custom generic tests)  singular/ (one-off assertions)
  snapshots/  seeds/  analyses/
```

Naming conventions (dbt Labs style guide, used everywhere here):

| Prefix | Meaning | Example |
|---|---|---|
| `stg_<source>__<entity>` | staging, plural entity | `stg_billing__invoices` |
| `int_<entity>__<what>` | intermediate | `int_billing__invoices_validated` |
| `dim_` | dimension (who/what) | `dim_accounts` |
| `fct_` | fact (events/transactions) | `fct_invoices` |
| `rpt_` / `agg_` | report / aggregate | `rpt_saas_metrics_monthly` |
| `snap_` | snapshot | `snap_app__subscriptions` |
| `_<dir>__models.yml` | YAML per folder | `_core__models.yml` |

The double underscore separates the source/system from the entity, so
`stg_billing__invoices` reads "billing system, invoices table". Column conventions:
`<entity>_id` for keys, `is_`/`has_` for booleans, `_at` for timestamps (UTC),
`_date` for dates, `_usd`/`_cents` suffix for money with the unit in the name.

## 6. Environments and `generate_schema_name`

By default dbt builds a model configured with `schema: marts` into
`<target_schema>_marts` in *every* environment. This repo overrides the built-in macro
in `dbt/macros/utils/generate_schema_name.sql`:

```
target.name == 'prod'   ->  marts            (clean names for consumers)
any other target        ->  dev_marts, ci_marts  (isolated, disposable)
```

Every developer can have their own target schema (e.g. `dbt_jdoe`), CI gets `ci_*`,
and nobody overwrites production. The Python layer mirrors the rule in
`src/saas_dq/config.py::resolve_table` - a nice example of a convention that must be
shared across tools (and tested: `tests/test_results_and_runner.py`).

## 7. Jinja and macros

Jinja is a templating language: `{{ expression }}` prints, `{% statement %}` controls
flow. Macros are Jinja functions that return SQL text. Examples in this repo:

- `cents_to_dollars(col)` - one definition of money conversion
  (`macros/utils/cents_to_dollars.sql`). If finance decides on 4 decimals, change one
  file.
- `dedupe(relation, partition_by, order_by)` - the QUALIFY/row_number pattern used by
  every staging model.
- `month_spine(start, end)` - generates one row per month.
- `mask_pii(col, method)` - governance logic (`docs/08`).
- `reporting_date()` - the "as of" date, overridable with a var.
- `regex_full_match` - uses **`adapter.dispatch`**: dbt looks for
  `duckdb__regex_full_match` first, then `default__regex_full_match`. This is how
  packages like `dbt_utils` support many warehouses with one API.

Cross-database macros shipped with dbt (`dbt.dateadd`, `dbt.last_day`, `dbt.hash`,
`dbt.current_timestamp`) are used instead of dialect-specific functions where it
matters, keeping the project portable.

**Macro hygiene:** keep macros small, document arguments in a header comment, and do
not hide business logic in macros if a model would be clearer - readers should not
need to open five macros to understand one model.

### Packages

`packages.yml` + `dbt deps` installs community packages (dbt_utils,
dbt_expectations, elementary, dbt_project_evaluator). This repo intentionally uses
**none**: all generic tests and macros are written in-project so it runs offline and
so you can read how they work. In a real project, `dbt_utils` and
`dbt_project_evaluator` are almost always worth it; pin versions with ranges.

## 8. Commands you must know

| Command | What it does |
|---|---|
| `dbt debug` | check profile + connection |
| `dbt parse` | build the manifest, validate YAML |
| `dbt compile` | render Jinja to SQL in `target/compiled` |
| `dbt run` | materialize models |
| `dbt test` | run data tests |
| `dbt seed` / `dbt snapshot` | load seeds / take snapshots |
| `dbt build` | seed + run + snapshot + test, in DAG order |
| `dbt source freshness` | check source SLAs |
| `dbt docs generate` | write `catalog.json` + docs site |
| `dbt retry` | re-run only what failed last time |
| `dbt ls -s <selector>` | list what a selector matches |

`dbt build` is the one to use in production and CI: it runs each model's tests right
after the model, and **skips children of a failing node**, so bad data does not
propagate downstream. `dbt run && dbt test` builds everything first and tests after -
too late.

## 9. Node selection

```
dbt build -s stg_billing__invoices        # one model
dbt build -s +fct_invoices                # model and all ancestors
dbt build -s fct_invoices+                # model and all descendants
dbt build -s @fct_invoices                # descendants + their ancestors
dbt build -s marts.finance                # a folder (path:)
dbt build -s tag:nightly                  # by tag
dbt build -s source:billing+              # everything fed by a source
dbt build -s +exposure:executive_saas_dashboard
dbt build -s state:modified+ --state prod-artifacts   # slim CI (docs/10)
dbt test  -s test_type:singular
dbt build --exclude resource_type:snapshot
```

## 10. Artifacts

Every invocation writes JSON files to `dbt/target/`:

- `manifest.json` - the full project graph, configs, compiled SQL. Used by slim CI
  (`--state`), catalogs (DataHub, OpenMetadata), and `dbt docs`.
- `run_results.json` - status and timing of each node. This repo also writes a
  compact version into `observability.dbt_run_results` via the `on-run-end` hook.
- `catalog.json` - column names/types from the warehouse (`dbt docs generate`).
- `sources.json` - results of `dbt source freshness`.

These artifacts are the API that the whole metadata ecosystem builds on.

## 11. Model governance features

- **Groups + access** (`models/_groups.yml`): each mart folder belongs to a group with
  an owner. `access: private` models can be ref'd only inside their group;
  `protected` (default) inside the project; `public` from other projects (dbt Mesh).
  `rpt_saas_metrics_monthly`, `dim_accounts` and `fct_invoices` are `public`: they are
  the API of this project.
- **Contracts** (`contract: enforced: true`): the build fails if the model's columns or
  types differ from YAML. See `docs/05`.
- **Versions** (`versions:` in YAML): publish `fct_invoices_v2` next to v1 during a
  breaking migration, with a deprecation date. Not used here but explained in `docs/05`.

## 12. Common pitfalls

- Hard-coding schema names instead of `ref()`.
- Business logic in staging (makes the source-conformed layer opinionated).
- Giant models: if a CTE is reused or exceeds ~50 lines of logic, promote it to an
  intermediate model.
- Forgetting that `ephemeral` models cannot be queried for debugging.
- Using `dbt run` + `dbt test` in production instead of `dbt build`.
- Using `{{ this }}` outside `is_incremental()` blocks.
- Not pinning `require-dbt-version` - a new dbt version can change parsing.

## Check yourself

1. What three things does `ref()` do?
2. Why does `dbt build` protect downstream models better than `dbt run && dbt test`?
3. What does the custom `generate_schema_name` change, and why is the Python layer
   affected?
4. What is `adapter.dispatch` for?
5. Which artifact does slim CI need, and why?
6. Write a selector for "the executive dashboard and everything it depends on".

**Answers**

1. Resolves the environment-specific relation name, registers a DAG dependency, and
   feeds lineage/documentation.
2. `build` tests each node right after building it and skips descendants of failures;
   `run && test` builds everything before any test runs.
3. In prod, custom schemas are used as-is (`marts`); elsewhere they are prefixed with
   the target schema (`dev_marts`). The Python checks must resolve the same physical
   names, so `resolve_table` mirrors the macro.
4. Picking an adapter-specific implementation of a macro (`duckdb__x`) with a
   `default__x` fallback, for cross-warehouse portability.
5. `manifest.json` of the production run: dbt compares it with the current project to
   find modified nodes and to resolve unbuilt parents with `--defer`.
6. `dbt build -s +exposure:executive_saas_dashboard`.
