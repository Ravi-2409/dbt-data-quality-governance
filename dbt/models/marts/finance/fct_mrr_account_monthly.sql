-- One row per account per month while the account is (or just stopped being) a
-- paying customer, with its MRR movement classification. Grain: account_id x month.
--
--   previous = 0, current > 0, never paid before -> new
--   previous = 0, current > 0, paid before       -> reactivation
--   previous > 0, current = 0                     -> churn
--   current  > previous > 0                       -> expansion
--   0 < current < previous                        -> contraction
--   current = previous > 0                        -> retained

with account_months as (

    select * from {{ ref('int_mrr__account_months') }}

),

with_history as (

    select
        account_id,
        month_start,
        mrr_usd,
        coalesce(
            lag(mrr_usd) over (partition by account_id order by month_start), 0
        ) as previous_mrr_usd,
        coalesce(
            max(mrr_usd) over (
                partition by account_id
                order by month_start
                rows between unbounded preceding and 1 preceding
            ),
            0
        ) > 0 as had_prior_revenue
    from account_months

),

classified as (

    select
        account_id || '|' || cast(month_start as varchar) as account_month_id,
        account_id,
        month_start,
        mrr_usd,
        previous_mrr_usd,
        mrr_usd - previous_mrr_usd as mrr_change_usd,
        case
            when previous_mrr_usd = 0 and mrr_usd > 0 and not had_prior_revenue then 'new'
            when previous_mrr_usd = 0 and mrr_usd > 0 then 'reactivation'
            when previous_mrr_usd > 0 and mrr_usd = 0 then 'churn'
            when mrr_usd > previous_mrr_usd then 'expansion'
            when mrr_usd < previous_mrr_usd then 'contraction'
            else 'retained'
        end as movement_type,
        mrr_usd > 0 as is_active_customer
    from with_history
    -- drop the long tail of months after a churned customer left
    where not (mrr_usd = 0 and previous_mrr_usd = 0)

)

select * from classified
