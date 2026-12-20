-- Singular test (accuracy/consistency): the MRR bridge must reconcile every month.
--   MRR(m) = MRR(m-1) + new + expansion + reactivation - contraction - churn
-- Returns the months where it does not (allowing 1 cent per customer for rounding).

with metrics as (

    select
        month_start,
        mrr_usd,
        starting_mrr_usd,
        net_new_mrr_usd,
        active_customers + starting_customers as customers_touched,
        lag(mrr_usd) over (order by month_start) as previous_month_mrr_usd
    from {{ ref('rpt_saas_metrics_monthly') }}

)

select *
from metrics
where abs(mrr_usd - starting_mrr_usd - net_new_mrr_usd) > 0.01 * customers_touched
    or (
        previous_month_mrr_usd is not null
        and abs(starting_mrr_usd - previous_month_mrr_usd) > 0.01 * customers_touched
    )
