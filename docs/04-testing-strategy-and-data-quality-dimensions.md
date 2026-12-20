# 04 - Testing Strategy and the Dimensions of Data Quality

> Goal: be able to answer "how do you know your data is right?" with a structured,
> senior answer - a testing pyramid, the six data quality dimensions, where each test
> belongs, and how to avoid alert fatigue. Every example is a real test in `dbt/`.

## 1. Why data needs a different testing mindset

Software tests check that **code** is correct for known inputs. Data pipelines have a
second, larger failure surface: the **data itself** changes every day without any
code change. A perfect transformation still produces garbage if the billing export
starts sending negative amounts. So a data team needs two kinds of tests:

- **Logic tests** - "given these inputs, my SQL produces these outputs". Run in CI,
  on fixtures. (dbt unit tests, pytest.)
- **Data tests** - "the data that actually arrived satisfies these assertions". Run
  on every pipeline execution, on production data. (dbt data tests, contracts,
  observability checks.)

Most teams over-invest in the second and forget the first; good teams have both.

## 2. The data testing pyramid

```
                      /\
                     /  \     monitoring / observability (prod, continuous)
                    /----\    anomaly detection, freshness, volume, drift
                   /      \   -> src/saas_dq, dbt source freshness
                  /--------\  reconciliation & business-rule tests
                 /          \ -> tests/singular/*.sql (MRR bridge, money totals)
                /------------\ schema / generic data tests (every run)
               /              \ -> unique, not_null, relationships, accepted_values,
              /                \    is_positive, not_in_future, row_count_anomaly
             /------------------\ unit tests on logic (CI, fixtures)
            /                    \ -> dbt unit_tests, pytest (58 tests)
           /----------------------\ static checks (every commit)
                                    -> sqlfluff, ruff, dbt parse, contract lint
```

Bottom layers are cheap, fast and run often; top layers are expensive, run on real
data and catch what nobody thought to assert. Like the software pyramid, you want
many cheap tests at the bottom and fewer expensive ones on top.

### Layer 1: static checks

`make lint` runs `ruff` (Python), `sqlfluff` (SQL style and some anti-patterns), and
`python -m saas_dq validate-contracts`. `dbt parse` validates YAML, refs and semantic
definitions. They catch "typo-class" bugs in seconds, before any data is touched.

### Layer 2: unit tests

**dbt unit tests** (dbt 1.8+) mock a model's inputs and assert its output:

- `models/marts/finance/_finance__unit_tests.yml` feeds seven hand-written months
  into `fct_mrr_account_monthly` and expects exactly `new, expansion, contraction,
  retained, churn, reactivation` - and that the inactive month after churn is dropped.
- `models/staging/app/_app__unit_tests.yml` checks that `Active`/`cancelled` are
  normalized, that impossible dates are flagged, and that the dedupe keeps the
  latest version.

Run them with `dbt test -s test_type:unit`. They need no real data, so they belong
in CI on every PR. In production you can exclude them (`--exclude test_type:unit`):
their result does not depend on the data.

**pytest** covers the Python layer (`tests/`): z-score maths, freshness thresholds,
null drift, schema diff, contract parsing and validation, the loader's schema
evolution, and generator determinism. Pure functions (`evaluate_*`) are tested
without a database; the `run_*` wrappers against an in-memory DuckDB.

### Layer 3: generic (schema) data tests

Declared in YAML next to the model, executed on real data by `dbt build`:

```yaml
- name: invoice_id
  data_tests: [unique, not_null]
- name: invoice_status
  data_tests:
    - accepted_values:
        arguments: {values: ["paid", "open", "void", "uncollectible"]}
- name: account_id
  data_tests:
    - relationships:
        arguments: {to: ref('dim_accounts'), field: account_id}
```

A generic test is a parameterized SELECT that returns **failing rows**; zero rows
means pass. The four built-ins (`unique`, `not_null`, `accepted_values`,
`relationships`) cover a surprising amount. This repo adds custom generic tests in
`dbt/tests/generic/`:

| Test | Dimension | Example use |
|---|---|---|
| `is_positive` | validity | `amount_cents`, `seats` |
| `not_in_future` | validity / timeliness | `invoice_date`, `occurred_at` |
| `row_count_anomaly` | completeness (volume) | `source product.events` |
| `unique_combination_of_columns` | uniqueness (grain) | account x month |
| `expression_is_true` | consistency | `period_end > period_start` |
| `matches_regex` | validity | email format |

Writing your own is easy - look at `is_positive.sql`, it is 6 lines:

```sql
{% test is_positive(model, column_name, allow_zero=false) %}
    select {{ column_name }} as failing_value
    from {{ model }}
    where {{ column_name }} is not null
      and {{ column_name }} {{ '<' if allow_zero else '<=' }} 0
{% endtest %}
```

### Layer 4: singular tests (business rules, reconciliation)

A `.sql` file in `dbt/tests/singular/` that returns failing rows:

- `assert_mrr_bridge_reconciles.sql` - `MRR(m) = MRR(m-1) + new + expansion +
  reactivation - contraction - churn`, every month. If someone changes the movement
  logic and breaks the bridge, finance never sees the wrong number.
- `assert_invoice_amounts_reconcile.sql` - money must not appear or disappear between
  the validated intermediate layer and `fct_invoices` (catches incremental bugs).
- `assert_quarantine_rate_below_threshold.sql` - a **circuit breaker**: if more than
  2% of billing rows are quarantined, fail loudly instead of publishing numbers built
  on partial data.
- `assert_paid_invoices_have_payment.sql` - cross-system consistency (warn only).

### Layer 5: observability

Tests check what you *expected* to go wrong. Observability catches what you did not:
freshness, volume anomalies, distribution drift, schema changes - over time, with
history. See `docs/06` and `src/saas_dq/checks/`.

## 3. The six dimensions of data quality

The DAMA framework describes quality along dimensions. Know them by name and have one
concrete example of each - this is a favourite interview question.

| Dimension | Question | Test in this repo |
|---|---|---|
| Accuracy | does it match reality? | money reconciliation, MRR bridge |
| Completeness | is everything there? | not_null, volume z-score, null drift |
| Consistency | does it agree across places? | relationships, paid has payment |
| Timeliness | is it fresh enough? | source freshness, freshness checks |
| Validity | does it follow the rules/format? | accepted_values, regex, is_positive |
| Uniqueness | is each thing there once? | unique, grain tests |

Notes for depth:

- **Accuracy** is the hardest: you need a trusted reference. Reconciling against the
  source system's totals (or another system - billing vs ledger) is the practical
  approach. Pure constraints (not null, positive) cannot prove accuracy.
- **Completeness** has two levels: *column* completeness (nulls) and *record*
  completeness (missing rows - only volume monitoring or reconciliation finds those).
- **Consistency** includes referential integrity (every invoice's subscription exists),
  cross-system agreement, and consistent vocabularies (`cancelled` vs `canceled`).
- **Timeliness** is about the *business* need: a 6-hour-old event stream is a problem
  (`warn_after: 6h` on `product.events`), a day-old price list is not (plans have no
  freshness SLA at all).
- Some frameworks add **integrity** (relationships) and **conformity** (formats); they
  map onto consistency/validity above.

## 4. Where to put each test

```
 source  ->  staging  ->  intermediate  ->  marts  ->  exposures
 detect      enforce      verify logic     guarantee   (consumers)
 upstream    cleaning     (joins, grain)   the API
 issues      worked
 (warn)      (error)                        (error + contract)
```

- **Sources**: test what you *receive* - not_null keys, volume anomalies, freshness.
  Use `severity: warn` for known upstream issues you handle downstream: you want
  visibility, not a broken pipeline.
- **Staging**: test that cleaning worked - unique after dedupe, accepted values after
  normalization. Known defects (negative amounts, orphans) are `warn` here because
  the next layer quarantines them.
- **Intermediate**: test grain and join logic (fan-out is the classic bug - a join
  that duplicates rows).
- **Marts**: strict. Primary keys unique and not null, relationships to dims,
  contracts enforced. Anything failing here is a real incident: `severity: error`.

Test the **primary key of every model** (`unique` + `not_null` or a grain test). It
catches fan-out joins, dedupe bugs and incremental duplicates - the three most
common data bugs.

## 5. Severity, thresholds and storing failures

```yaml
- not_null:
    config:
      severity: error
      warn_if: ">0"
      error_if: ">20"     # completeness budget: up to 20 invalid emails tolerated
```

- `severity: warn` - reported, never fails the run. `error` (default) fails the node
  and, in `dbt build`, skips its descendants.
- `warn_if` / `error_if` - thresholds on the number of failing rows. Real data is
  never perfect; a budget beats an all-or-nothing rule.
- `where:` - test a subset (`where: "logo_churn_rate is not null"`).
- `store_failures: true` (set project-wide in `dbt_project.yml`) - failing rows are
  saved to `<target>_dbt_test__audit.<test_name>` so you can `select *` them instead
  of re-running the test SQL. The build log prints the exact query.

## 6. The quarantine pattern

Instead of silently filtering bad rows (`where amount > 0`) - which hides problems -
this repo **labels** them:

```
stg_billing__invoices --> int_billing__invoices_validated (dq_issue column)
                               |                     |
                    dq_issue is null          dq_issue is not null
                               v                     v
                         fct_invoices        int_billing__quarantine
                                             (record_type, record_id, dq_issue)
```

Benefits: nothing disappears silently, the quarantine table is queryable and countable
(the circuit-breaker test uses it), and a fix upstream makes the row flow through on
the next run automatically. Note the **cascade**: a payment of a quarantined invoice is
itself quarantined (`invoice_quarantined`), otherwise `fct_payments` would reference
invoices missing from `fct_invoices` - the relationships test caught exactly this
during development.

## 7. Avoiding alert fatigue

The fastest way to kill a data quality program is 200 failing tests nobody reads.

- Every test needs an **owner** and an **action**. If nobody would act on a failure,
  delete the test or make it `warn`.
- Use **thresholds** and `warn` for known, tolerated issues.
- Route alerts by ownership (group owners in `_groups.yml`), not to one channel.
- Prefer few strong tests on marts (PK, FKs, reconciliations) over hundreds of
  `not_null` on every column of every staging model.
- Track test results over time (`observability.dbt_run_results`) and review flaky
  tests like flaky software tests.

## 8. Cost of testing

Each test is a query. On a big warehouse, `unique` on a 10-billion-row table is a full
scan. Techniques: test only recent partitions with `where:` on incremental models,
sample in dev, run expensive reconciliations daily rather than hourly, and use
`--exclude test_type:unit` in production.

## Check yourself

1. What is the difference between a unit test and a data test?
2. Name the six data quality dimensions and one test for each.
3. Why are known upstream defects tested with `severity: warn` at the source/staging
   layer but strict tests used on marts?
4. What does `store_failures` give you?
5. Why quarantine bad rows instead of filtering them?
6. Which single test catches the most bugs per line of YAML?

**Answers**

1. A unit test checks transformation logic on fixed mock inputs (independent of real
   data); a data test checks assertions on the actual data that arrived.
2. Accuracy (MRR bridge / money reconciliation), completeness (not_null, volume
   anomaly), consistency (relationships), timeliness (source freshness), validity
   (accepted_values, regex, is_positive), uniqueness (unique / grain test).
3. Upstream issues are expected and handled (quarantined) downstream, so they need
   visibility, not a broken pipeline; marts are the published API, so any violation
   there is a genuine incident.
4. Failing rows persisted in an audit schema, queryable for debugging and trending.
5. Nothing disappears silently, issues are countable and alertable, and rows flow
   through automatically once fixed.
6. A primary-key test (unique + not_null or a grain test) - it detects fan-out joins,
   dedupe failures and incremental duplicates.
