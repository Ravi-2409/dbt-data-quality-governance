-- Analyses are compiled (dbt compile) but never materialized: a place for ad-hoc SQL
-- that should still use ref() and live in version control.
-- Compiled SQL: target/compiled/saas_analytics/analyses/mrr_by_segment.sql

select
    movements.month_start,
    accounts.segment,
    sum(movements.mrr_usd) as mrr_usd,
    count(case when movements.is_active_customer then 1 end) as customers
from {{ ref('fct_mrr_account_monthly') }} as movements
inner join {{ ref('dim_accounts') }} as accounts
    on movements.account_id = accounts.account_id
group by 1, 2
order by 1, 2
