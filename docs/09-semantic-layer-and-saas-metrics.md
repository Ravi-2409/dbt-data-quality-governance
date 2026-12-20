# 09 - The Semantic Layer and SaaS Metrics (MRR, ARR, Churn)

> Goal: compute subscription metrics correctly, understand why "the same metric gives
> different numbers in two dashboards", and know what a semantic layer is. Implementation:
> `int_invoices__monthly_revenue`, `int_mrr__account_months`,
> `fct_mrr_account_monthly`, `rpt_saas_metrics_monthly`, `models/semantic/_semantic.yml`.

## 1. The SaaS metric vocabulary

| Metric | Definition |
|---|---|
| MRR | normalized monthly value of active recurring contracts |
| ARR | MRR x 12 (a run-rate, not revenue recognized) |
| New MRR | MRR from customers paying for the first time |
| Expansion MRR | increase from existing customers (seats, upgrades) |
| Contraction MRR | decrease from customers who stay |
| Churned MRR | MRR lost from customers who left |
| Reactivation MRR | MRR from returning former customers |
| Net new MRR | new + expansion + reactivation - contraction - churn |
| Logo churn rate | churned customers / customers at start of month |
| Gross MRR churn | (churn + contraction) / starting MRR |
| Net MRR retention | (start + expansion - contraction - churn) / start |
| ARPA | MRR / active customers |

Two identities to remember:

```
MRR bridge:   MRR(m) = MRR(m-1) + new + expansion + reactivation - contraction - churn
ARR       :   ARR = 12 x MRR
```

The bridge is tested every run by `tests/singular/assert_mrr_bridge_reconciles.sql`.
Gross churn can never be negative; net retention above 100% means the existing base
grows without new customers - a key health signal for SaaS investors (often written
NRR or NDR; GRR is the gross version capped at 100%).

## 2. Computing MRR correctly

### Step 1 - normalize each invoice to a monthly amount

An annual invoice of $1,200 is $100 of MRR for 12 months - not $1,200 in the month it
was issued. `billing_months` (1 or 12) comes from the plan.

### Step 2 - measure at a point in time

MRR is a **stock** (a level at a moment), not a flow. This repo measures it on the
**last day of each month**, or on the reporting date for the current month:

```
invoice period [2026-11-25, 2026-12-25)  monthly, $300
month 2026-11: measured on 2026-11-30 -> inside the period -> $300
month 2026-12: measured on 2026-12-31 -> covered by the NEXT invoice [12-25, 01-25)
```

`int_invoices__monthly_revenue` joins every valid paid/open invoice to the month spine
where `period_start <= measured_on < period_end`.

The naive alternative - "assign the invoice amount to the month of the invoice date" -
breaks in the current month: a customer whose renewal is on the 25th has no invoice
yet on the 19th, so they look **churned** until the renewal arrives. Measuring at
month end (and at "yesterday" for the running month, `reporting_date()` macro) avoids
that fake churn.

### Step 3 - densify (the spine)

A churned customer simply has *no invoice* - so no row. You cannot count churn from
rows that don't exist. `int_mrr__account_months` cross joins each account with every
month from its first revenue month to the reporting month (`month_spine` macro) and
fills 0. Now "previous > 0 and current = 0" is visible.

### Step 4 - classify movements

`fct_mrr_account_monthly` uses `lag()` for the previous month and a running max for
"ever paid before":

```
prev = 0, curr > 0, never paid -> new
prev = 0, curr > 0, paid before -> reactivation
prev > 0, curr = 0             -> churn
curr > prev > 0                -> expansion
0 < curr < prev                -> contraction
curr = prev > 0                -> retained
```

The dbt unit test `test_mrr_movement_classification` feeds one account through every
case. Rows after churn with 0/0 are dropped (they are not "customers").

### Step 5 - aggregate into the metrics mart

`rpt_saas_metrics_monthly` sums movements per month, counts customers, derives ARR,
rates and ARPA. It is contract-enforced and `access: public`: dashboards read *this*,
never re-implement the logic.

## 3. Definition decisions you must make explicit

Every company defines these slightly differently. Write the decision down (docs
blocks in `models/docs.md`) and test it.

- **Which invoices count?** Here paid + open; void and uncollectible excluded. An
  uncollectible month shows as churn then reactivation (**involuntary churn**) -
  some companies keep failed-payment customers in MRR for a grace period.
- **Discounts**: MRR after discount (what customers pay) is the norm.
- **One-off fees, usage overages, taxes**: excluded from MRR (not recurring).
- **Trials**: excluded until the first paid invoice.
- **Currency**: convert at a fixed (budget) rate, otherwise FX moves look like
  expansion/contraction.
- **Cancellation timing**: churn when the cancellation is *requested* (bookings view)
  or when the paid period *ends* (this repo)? Finance usually wants the latter.
- **Mid-cycle upgrades**: with proration invoices, MRR moves immediately; without,
  at the next renewal (this generator).

## 4. Additivity - why metrics break in BI tools

| Type | Can you SUM it across...? | Example |
|---|---|---|
| Additive | any dimension, including time | new MRR, invoice amount |
| Semi-additive | categories yes, **time no** | MRR, active customers |
| Non-additive | nothing; recompute from parts | churn rate, ARPA, NRR |

Summing MRR across three months gives a meaningless number; averaging monthly churn
rates weighted equally gives the wrong quarterly churn. Ratios must be computed as
`sum(numerator) / sum(denominator)` at the requested grain. This is the #1 reason
for "two dashboards, two numbers" - and the reason semantic layers exist.

## 5. What a semantic layer is

A **semantic layer** is a single place where metrics, dimensions and the joins between
entities are defined **once**, and every consumer (BI tools, notebooks, spreadsheets,
LLM agents, APIs) queries metrics *by name*. The semantic layer generates the SQL.

```
                 +----------------------------+
 BI / notebook ->|  semantic layer            |-> SQL with correct joins,
 "mrr by        |  metrics: mrr, churn_rate  |   grain and aggregation
  segment"      |  entities, dimensions      |-> warehouse
                 +----------------------------+
```

Approaches:

- **Metrics-ready marts** (this repo's `rpt_saas_metrics_monthly`): precomputed at a
  fixed grain. Simple, fast, works with every tool - but only answers the questions
  you anticipated (monthly, company-wide). Slicing by segment needs another mart.
- **Semantic layer engines**: dbt Semantic Layer (MetricFlow), LookML (Looker), Cube,
  AtScale, Power BI semantic models, Databricks/Snowflake metric views. Answer
  arbitrary slices consistently, at the cost of another component.

Most mature teams do both: semantic definitions for flexibility, certified marts for
the handful of numbers presented to the board.

## 6. dbt Semantic Layer / MetricFlow in this repo

`models/semantic/_semantic.yml` defines:

- a **time spine** (`metricflow_time_spine`, one row per day) - MetricFlow joins
  metrics onto it to fill gaps and roll up to week/month/quarter;
- **semantic models** on top of dbt models:
  - `account_mrr` on `fct_mrr_account_monthly`: entities (`account_month` primary,
    `account` foreign), dimensions (`month_start` time, `movement_type`), measures
    (`mrr_usd`, `active_customers`, `churned_customers`, `starting_customers`);
  - `accounts` on `dim_accounts`: entity `account`, dimensions `segment`, `region`,
    `industry`;
- **metrics**:
  - `mrr` (simple), `active_customers` (simple)
  - `arr` (**derived**: `mrr * 12`)
  - `logo_churn_rate` (**ratio**: churned_customers / starting_customers - computed
    as ratio of sums at any grain, never an average of ratios)

Because both semantic models share the `account` entity, MetricFlow can join them:

```
mf query --metrics mrr,logo_churn_rate \
         --group-by metric_time__month,account__segment
```

dbt-core validates these definitions during `dbt parse` (it did, in this repo); running
queries needs MetricFlow (`pip install dbt-metricflow`) or dbt Cloud's Semantic Layer
APIs (JDBC/GraphQL) used by BI integrations. Other metric types worth knowing:
**cumulative** (running totals, rolling windows like 7-day active users) and
**conversion** (funnel: trial -> paid within 14 days).

Caveat for semi-additive measures: `mrr_usd` summed over `metric_time__quarter` would
be wrong. MetricFlow supports `non_additive_dimension` on a measure (e.g. take the
last day's value per period) to handle balances like MRR correctly - production
definitions should declare it.

## 7. Pitfalls

- Defining MRR in the BI tool per dashboard.
- Averaging ratios (monthly churn rates) instead of ratio of sums.
- Counting the partial current month as a full month.
- Ignoring the spine: churn invisible.
- Recognized revenue (accounting, GAAP/IFRS 15) vs MRR (operational) confusion -
  they are different numbers by design; label them.

## Check yourself

1. Why is MRR semi-additive? Give one valid and one invalid aggregation.
2. An annual invoice of $2,400 starts on 2026-03-10. What MRR does it contribute in
   March 2026 and in March 2027?
3. Why does the model measure MRR at month end instead of using the invoice month?
4. Why is the month spine necessary for churn?
5. Compute net MRR retention: start 100k, expansion 8k, contraction 3k, churn 4k,
   new 10k.
6. Metrics-ready mart vs semantic layer - when would you choose each?

**Answers**

1. It is a balance at a point in time: summing across segments for one month is
   valid; summing across months is not (take the end-of-period value instead).
2. $200 in March 2026 (measured 2026-03-31 inside [03-10, 2027-03-10)); $0 from that
   invoice in March 2027 (2027-03-31 is after period end) - the renewal invoice would
   cover it.
3. A customer renewing later in the month has no invoice yet; invoice-month logic
   shows them as churned in the running month. A point-in-time measure is stable.
4. Churned customers have no revenue rows; without densifying to account x month,
   there is no row where previous > 0 and current = 0.
5. (100 + 8 - 3 - 4) / 100 = 101% (new MRR is excluded from retention).
6. Mart: a few certified, fixed-grain KPIs, any BI tool, max performance and
   simplicity. Semantic layer: many consumers slicing metrics by many dimensions who
   must get consistent definitions; worth the extra component at scale.
