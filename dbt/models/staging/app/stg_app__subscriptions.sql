with source as (

    {{ dedupe(source('app', 'subscriptions'), 'subscription_id',
              'try_cast(updated_at as timestamp) desc, _loaded_at desc') }}

),

cleaned as (

    select
        cast(subscription_id as varchar) as subscription_id,
        cast(account_id as varchar) as account_id,
        cast(plan_id as varchar) as plan_id,
        -- consistency: 'Active', 'ACTIVE ', 'cancelled' (UK spelling) -> one vocabulary
        case lower(trim(status))
            when 'cancelled' then 'canceled'
            else lower(trim(status))
        end as status,
        cast(seats as integer) as seats,
        cast(started_at as timestamp) as started_at,
        cast(nullif(canceled_at, '') as timestamp) as canceled_at,
        cast(updated_at as timestamp) as updated_at,
        _loaded_at as loaded_at
    from source

)

select
    *,
    -- flag (don't drop) logically impossible rows; marts decide what to do with them
    coalesce(canceled_at < started_at, false) as has_invalid_dates
from cleaned
