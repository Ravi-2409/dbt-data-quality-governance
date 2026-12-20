{% docs __overview__ %}
# Lumen Metrics - analytics engineering project

Fictional B2B SaaS company. Raw data from the app database, the billing provider and
the product event stream is landed in the `raw` schema (ELT), then transformed by dbt:

```
raw (sources) -> staging (clean, 1:1) -> intermediate (logic) -> marts (consume)
```

* **core**: conformed dimensions and facts (accounts, plans, invoices, payments)
* **finance**: MRR movements and the monthly SaaS metrics report
* **product**: product events and daily account activity

Start with the lineage graph (bottom-right button) from `rpt_saas_metrics_monthly`.
{% enddocs %}

{% docs account_id %}
Stable identifier of a customer account (a company, not a person), e.g. `acc_00042`.
Primary key of `dim_accounts`; foreign key everywhere else.
{% enddocs %}

{% docs stg_app__accounts %}
Latest version of every account from the app database. Cleaning applied:
deduplication on `account_id` (latest `updated_at` wins), email lower-casing and
validation (invalid -> NULL), country spelling upper-cased for mapping, empty
industry -> NULL.
{% enddocs %}

{% docs subscription_status %}
Normalized lifecycle status:

| status    | meaning                                         |
|-----------|-------------------------------------------------|
| active    | paying and in good standing                     |
| past_due  | last invoice could not be collected             |
| canceled  | ended; `canceled_at` is set                     |
| trialing  | in a free trial (not revenue)                   |

Upstream variants (`Active`, `ACTIVE `, `cancelled`) are mapped in staging.
{% enddocs %}

{% docs mrr %}
**Monthly Recurring Revenue (MRR)**: the normalized monthly value of all active
recurring contracts, measured on the last day of the month (or on the reporting date
for the current month). Annual invoices count 1/12 of their amount per month.
One-off fees, taxes, void and uncollectible invoices are excluded.
{% enddocs %}

{% docs arr %}
**Annual Recurring Revenue (ARR)** = MRR x 12. A run-rate, not a forecast and not
recognized revenue.
{% enddocs %}

{% docs mrr_movement %}
Classification of the month-over-month MRR change of one account: `new`,
`expansion`, `contraction`, `churn`, `reactivation` or `retained`. The MRR bridge
holds: `MRR(m) = MRR(m-1) + new + expansion + reactivation - contraction - churn`.
{% enddocs %}

{% docs logo_churn_rate %}
Customers lost in the month / customers paying at the start of the month.
"Logo" = customer count, as opposed to revenue churn.
{% enddocs %}

{% docs gross_mrr_churn_rate %}
(churned MRR + contraction MRR) / MRR at the start of the month. Never negative;
expansion cannot hide losses.
{% enddocs %}

{% docs net_mrr_retention %}
(starting MRR + expansion - contraction - churn) / starting MRR, for the cohort of
customers paying at the start of the month (new and reactivated revenue excluded).
Above 1.0 means the existing base grows on its own.
{% enddocs %}
