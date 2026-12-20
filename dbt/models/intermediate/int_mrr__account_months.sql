-- Densify: one row per account per month from its first revenue month until the
-- current month, with 0 where there was no revenue. Without this spine, a churned
-- customer simply has no row - and you cannot count what is not there.

with revenue as (

    select
        account_id,
        month_start,
        sum(mrr_usd) as mrr_usd
    from {{ ref('int_invoices__monthly_revenue') }}
    group by 1, 2

),

bounds as (

    select
        account_id,
        min(month_start) as first_month
    from revenue
    group by 1

),

months as (

    {{ month_spine("(select min(month_start) from revenue)", reporting_date()) }}

)

select
    bounds.account_id,
    months.month_start,
    coalesce(revenue.mrr_usd, 0) as mrr_usd
from bounds
inner join months
    on bounds.first_month <= months.month_start
left join revenue
    on bounds.account_id = revenue.account_id
        and months.month_start = revenue.month_start
