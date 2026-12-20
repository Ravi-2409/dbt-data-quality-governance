with source as (

    {{ dedupe(source('billing', 'payments'), 'payment_id', '_loaded_at desc') }}

)

select
    cast(payment_id as varchar) as payment_id,
    cast(invoice_id as varchar) as invoice_id,
    -- try_cast: an empty string becomes NULL instead of failing the whole model
    try_cast(nullif(amount_cents, '') as bigint) as amount_cents,
    {{ cents_to_dollars("try_cast(nullif(amount_cents, '') as bigint)") }} as amount_usd,
    lower(trim(method)) as payment_method,
    lower(trim(status)) as payment_status,
    cast(paid_at as timestamp) as paid_at,
    _loaded_at as loaded_at
from source
