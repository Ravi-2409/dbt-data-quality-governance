select
    plan_id,
    plan_name,
    tier,
    billing_period,
    billing_months,
    price_per_seat_usd,
    cast(price_per_seat_usd / billing_months as decimal(18, 2)) as monthly_price_per_seat_usd,
    currency
from {{ ref('stg_app__plans') }}
