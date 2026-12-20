# 10 - CI/CD for Data: pre-commit, GitHub Actions and Slim CI

> Goal: explain how changes to a data project are validated and deployed safely,
> including slim CI with `state:modified+` and `--defer`, and the write-audit-publish
> pattern. Implementation: `.pre-commit-config.yaml`, `.sqlfluff`,
> `.github/workflows/ci.yml`, `Makefile`.

## 1. Why CI/CD for data is different

Application CI tests code against fixtures. A data project's code is only meaningful
*against data*: a model can compile, lint and pass unit tests and still produce wrong
numbers on real data, or take 3 hours on production volume. So data CI has to:

1. validate code statically (lint, parse, contract specs);
2. test logic in isolation (unit tests);
3. **build the changed models against realistic data in an isolated environment** and
   run data tests on the result;
4. do it fast and cheaply - rebuilding 2,000 models for every PR is not affordable.

Point 4 is what **slim CI** solves.

## 2. The stages in this repo

```
 developer laptop           pull request (GitHub Actions)              main
 ----------------           ------------------------------             ----
 pre-commit hooks   --->    lint  ----+                                deploy:
  ruff, sqlfluff,           test  ----+--> dbt-build (full, DuckDB)    orchestrator
  contract lint,                      +--> slim-ci (state:modified+)   runs prod build
  yaml, secrets                                                        on schedule
```

### Pre-commit (`.pre-commit-config.yaml`)

Runs on `git commit`, on staged files only:

- generic hygiene: trailing whitespace, YAML syntax, large files (no data dumps in
  git), **private key detection**;
- `ruff` lint + format for Python;
- `sqlfluff-lint` for models, singular tests and analyses;
- a local hook running `python -m saas_dq validate-contracts`.

`pre-commit install` once per clone; `pre-commit run --all-files` to check everything;
`pre-commit autoupdate` bumps hook versions.

### sqlfluff and the templater choice

SQL in dbt is Jinja, so the linter must render it first. sqlfluff offers two
templaters:

- `dbt` templater: renders with real dbt (exact), but needs a working profile and
  warehouse connection and is slow.
- `jinja` templater (used here): renders with dbt builtins emulated (`ref`, `source`,
  `config`, `var`, `is_incremental`) plus our macros (`load_macros_from_path`) and
  small Python stubs for `dbt.*` cross-db macros and `adapter.dispatch`
  (`.sqlfluff_libs/`). Fast and connection-free - right for pre-commit.

The config enforces lower-case keywords/functions, trailing commas, explicit aliases,
qualified references when a query has more than one table, and consistent
indentation. Style debates end once a linter decides.

### GitHub Actions (`.github/workflows/ci.yml`)

| Job | Does | Typical time |
|---|---|---|
| lint | ruff, sqlfluff, contract lint | < 1 min |
| test | pytest (60 tests) | < 1 min |
| dbt-build | generate -> load -> build -> freshness -> docs -> DQ -> day 2 | ~2 min |
| slim-ci | PRs only: build modified models + children | ~1 min |

Details worth explaining:

- `concurrency` cancels superseded runs on the same branch (saves minutes).
- `DBT_TARGET=ci` -> everything lands in `ci_*` schemas
  (`generate_schema_name` macro), never touching prod.
- `DO_NOT_TRACK=1` and `send_anonymous_usage_stats: false`: no telemetry calls.
- `dbt build` fails the job on any `error`-severity test; `warn` tests are reported.
- `python -m saas_dq run` exits 1 on any FAIL -> the job fails (circuit breaker in CI).
- Artifacts (`manifest.json`, `run_results.json`, `catalog.json`) are uploaded; on a
  real project, the manifest from `main` is the "state" for the next PR's slim CI.

DuckDB makes all of this free: the "warehouse" is a file inside the runner. On
Snowflake/BigQuery, CI uses a dedicated service account with access to a CI database
and a cost budget.

## 3. Slim CI in depth

### The idea

Only build what the PR changed, plus everything downstream that could be affected:

```
dbt build --select state:modified+ --defer --state path/to/prod-manifest
```

- `--state <dir>`: a directory with the **production** `manifest.json`.
- `state:modified`: nodes whose definition differs from that manifest - SQL body,
  configs, YAML properties, macros they use, seeds' contents, contracts. Sub-selectors
  exist: `state:modified.body`, `.configs`, `.contract`, `.macros`, plus `state:new`.
- `+` (trailing): and all their descendants - they may break because of the change.
- `--defer`: for any parent that is **not** selected (unchanged), resolve `ref()` to
  the **production** relation from the state manifest instead of the CI schema. So you
  do not rebuild 300 unchanged upstream models just to test one changed mart.

```
 prod:  stg_a -> int_b -> fct_c -> rpt_d          (already built in prod schemas)
 PR changes fct_c
 CI builds:            ci.fct_c -> ci.rpt_d       (state:modified+)
 ci.fct_c reads int_b from PROD                  (--defer)
```

`--favor-state` makes dbt prefer the state relation even if a CI relation with the
same name exists (useful on long-lived CI schemas).

### How this repo's slim-ci job works

On a real project you would download the prod manifest from an artifact store (S3,
GCS, dbt Cloud) - prod is already built. Here "prod" does not exist, so the job
manufactures it, inside one DuckDB file:

1. Load raw data.
2. `git worktree add $RUNNER_TEMP/base origin/<base branch>` and
   `dbt build --target prod --target-path $RUNNER_TEMP/prod-state` on the base branch
   - this creates prod schemas (`staging`, `marts`, ...) and the prod manifest.
3. On the PR branch: `dbt build --target ci --select state:modified+ --defer --state
   $RUNNER_TEMP/prod-state`.

Because the custom schema macro gives prod and ci different schema names in the same
database, the deferral is real: unchanged parents are read from `marts.*`, changed
models are written to `ci_marts.*`. Verified locally: changing only
`rpt_saas_metrics_monthly` builds 1 model and its 5 tests (instead of ~125 nodes),
with parents deferred to prod.

### Pitfalls

- **Stale state**: if the prod manifest is days old, many nodes look modified, or a
  deferred relation may not match the manifest. Upload the manifest on every prod run.
- **Environment-dependent configs** (e.g. `materialized='table' if target.name ==
  'prod'`) make everything "modified" when comparing ci vs prod. Keep configs
  environment-independent, or use `state:modified.body` deliberately.
- **Macro changes** mark every model using the macro as modified - correct, but
  potentially large.
- **Incremental models in CI**: the CI schema has no existing table, so the model
  builds as a *full* table (`is_incremental()` false). Use `dbt clone` (zero-copy
  clone of prod tables on Snowflake/Databricks/BigQuery) first to test the incremental
  path, or limit data in CI.
- **Deleted models** are not "modified" - downstream breakage from a removal must be
  caught by parse errors or by exposures/contracts.

## 4. Continuous deployment

Merging to `main` is the deployment. Common patterns:

- **Scheduled production jobs** (Airflow/Dagster/dbt Cloud) always run `main`. No
  separate deploy step besides publishing docs and the manifest.
- **Blue/green**: build the whole project into a new schema/database ("green"),
  test it, then swap (Snowflake `ALTER DATABASE ... SWAP WITH`, BigQuery dataset
  views). Consumers never see a half-built state.
- **Write-Audit-Publish (WAP)**: write new data to a staging location (or a branch in
  lakeFS / Iceberg / Nessie / Delta), audit it with tests and observability checks,
  and only then publish (swap, fast-forward, or `INSERT` into prod). In this repo the
  combination of `dbt build` (tests gate children) + `saas_dq run` (exit code) +
  "publish step only on success" is a lightweight WAP.
- **Rollback**: code rollback is `git revert`; *data* rollback needs time travel
  (Snowflake, Delta, Iceberg) or re-running the previous version - plan for it.

## 5. More good practices

- **Data diff on PRs**: compare a changed model's output in CI vs prod (row counts,
  per-column differences) and post it to the PR. Tools: Datafold, `data-diff`,
  dbt-audit-helper's `compare_relations`. Reviewers then see "this change alters 3% of
  MRR rows" instead of reading SQL only.
- **Limit data in dev/CI**: `{% if target.name != 'prod' %} where event_date >=
  current_date - 3 {% endif %}` keeps development cheap (careful: it can hide bugs that
  appear only on full history).
- **Secrets**: CI secrets in the platform's secret store, short-lived credentials
  (OIDC federation to AWS/GCP instead of static keys), never in `profiles.yml`.
- **Branch protection**: require the CI checks and one review; CODEOWNERS per domain
  folder so the finance group reviews `marts/finance/`.
- **One command interface**: the `Makefile` gives the same verbs locally, in Docker
  (`make up`) and in CI - fewer "works on my machine" problems.
- **`dbt retry`** after a failed production run re-executes only failed and skipped
  nodes, using `run_results.json`.

## Check yourself

1. What do `state:modified+`, `--defer` and `--state` each do?
2. Why does deferral need prod and CI relations to have different names?
3. Why might an incremental model behave differently in CI than in production?
4. Jinja vs dbt templater in sqlfluff: one advantage of each.
5. Describe write-audit-publish in three steps.
6. A PR changes a macro used by 40 models. What does slim CI build?

**Answers**

1. `state:modified` selects nodes changed versus the state manifest, `+` adds their
   descendants; `--state` points to the directory with the prod `manifest.json`;
   `--defer` makes unselected parents resolve to prod relations.
2. Otherwise CI would overwrite (or read its own) prod objects; isolation comes from
   different schemas (`ci_marts` vs `marts`) or databases.
3. The CI schema has no existing table, so `is_incremental()` is false and it builds
   fully; the incremental branch of the SQL is not exercised unless you clone prod
   tables first.
4. Jinja: fast, no connection, fine for pre-commit. dbt: exact rendering of all
   macros/adapters, fewer false positives.
5. Write to an isolated location; audit with tests/checks; publish (swap/merge) only if
   the audit passes.
6. The 40 models (marked modified because their macro changed) and all their
   descendants, with other parents deferred to prod.
