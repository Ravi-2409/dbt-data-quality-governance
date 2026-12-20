{{ config(materialized='table') }}

-- The "metrics-ready" mart: one row per month with the SaaS KPIs leadership reads.
-- Contract-enforced and access: public - this is an API for dashboards/notebooks.
-- Definitions live in docs blocks (models/docs.md) so every tool shows the same text.

with movements as (

    select * from {{ ref('fct_mrr_account_monthly') }}

),

monthly as (

    select
        month_start,
        sum(mrr_usd) as mrr_usd,
        sum(previous_mrr_usd) as starting_mrr_usd,
        sum(case when movement_type = 'new' then mrr_change_usd else 0 end) as new_mrr_usd,
        sum(
            case when movement_type = 'expansion' then mrr_change_usd else 0 end
        ) as expansion_mrr_usd,
        sum(
            case when movement_type = 'reactivation' then mrr_change_usd else 0 end
        ) as reactivation_mrr_usd,
        -sum(
            case when movement_type = 'contraction' then mrr_change_usd else 0 end
        ) as contraction_mrr_usd,
        -sum(case when movement_type = 'churn' then mrr_change_usd else 0 end) as churned_mrr_usd,
        count(case when mrr_usd > 0 then 1 end) as active_customers,
        count(case when previous_mrr_usd > 0 then 1 end) as starting_customers,
        count(case when movement_type = 'new' then 1 end) as new_customers,
        count(case when movement_type = 'churn' then 1 end) as churned_customers,
        count(case when movement_type = 'reactivation' then 1 end) as reactivated_customers
    from movements
    group by 1

)

select
    cast(month_start as date) as month_start,
    cast(mrr_usd as decimal(18, 2)) as mrr_usd,
    cast(mrr_usd * 12 as decimal(18, 2)) as arr_usd,
    cast(starting_mrr_usd as decimal(18, 2)) as starting_mrr_usd,
    cast(new_mrr_usd as decimal(18, 2)) as new_mrr_usd,
    cast(expansion_mrr_usd as decimal(18, 2)) as expansion_mrr_usd,
    cast(reactivation_mrr_usd as decimal(18, 2)) as reactivation_mrr_usd,
    cast(contraction_mrr_usd as decimal(18, 2)) as contraction_mrr_usd,
    cast(churned_mrr_usd as decimal(18, 2)) as churned_mrr_usd,
    cast(
        new_mrr_usd + expansion_mrr_usd + reactivation_mrr_usd
        - contraction_mrr_usd - churned_mrr_usd
        as decimal(18, 2)
    ) as net_new_mrr_usd,
    cast(active_customers as integer) as active_customers,
    cast(starting_customers as integer) as starting_customers,
    cast(new_customers as integer) as new_customers,
    cast(churned_customers as integer) as churned_customers,
    cast(reactivated_customers as integer) as reactivated_customers,
    cast(churned_customers / nullif(starting_customers, 0) as double) as logo_churn_rate,
    cast(
        (churned_mrr_usd + contraction_mrr_usd) / nullif(starting_mrr_usd, 0) as double
    ) as gross_mrr_churn_rate,
    cast(
        (starting_mrr_usd + expansion_mrr_usd - contraction_mrr_usd - churned_mrr_usd)
        / nullif(starting_mrr_usd, 0) as double
    ) as net_mrr_retention,
    cast(mrr_usd / nullif(active_customers, 0) as decimal(18, 2)) as arpa_usd
from monthly
