with source as (

    {{ dedupe(source('app', 'plans'), 'plan_id', '_loaded_at desc') }}

)

select
    cast(plan_id as varchar) as plan_id,
    trim(plan_name) as plan_name,
    lower(trim(tier)) as tier,
    lower(trim(billing_period)) as billing_period,
    cast(price_cents as bigint) as price_per_seat_cents,
    {{ cents_to_dollars('price_cents') }} as price_per_seat_usd,
    case lower(trim(billing_period)) when 'annual' then 12 else 1 end as billing_months,
    upper(trim(currency)) as currency
from source
