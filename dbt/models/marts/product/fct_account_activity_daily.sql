{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key=['account_id', 'activity_date']
    )
}}

-- Daily engagement per account (feature source for churn models and health scores).
-- Incremental with an EVENT-TIME lookback window: each run recomputes the last
-- `events_lookback_days` days completely (delete+insert on the grain), so late events
-- inside the window correct the aggregates. Compare with fct_product_events, which
-- uses a load-time watermark. Aggregates need re-computation; append-only facts don't.

{% set lookback_days = var('events_lookback_days') | int %}

with events as (

    select * from {{ ref('fct_product_events') }}

    {% if is_incremental() %}
        where event_date >= (
                select {{ dbt.dateadd('day', -lookback_days, 'max(activity_date)') }}
                from {{ this }}
            )
    {% endif %}

)

select
    account_id,
    event_date as activity_date,
    count(*) as events,
    count(distinct user_id) as active_users,
    count(case when is_core_action then 1 end) as core_actions,
    count(case when event_name = 'api_call' then 1 end) as api_calls,
    max(occurred_at) as last_event_at
from events
group by 1, 2
