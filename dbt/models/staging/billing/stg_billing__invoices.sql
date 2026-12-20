-- The same invoice arrives again when its status changes (open -> paid),
-- and the extractor occasionally re-sends identical rows: keep the latest.

with source as (

    {{ dedupe(source('billing', 'invoices'), 'invoice_id',
              'try_cast(updated_at as timestamp) desc, _loaded_at desc') }}

)

select
    cast(invoice_id as varchar) as invoice_id,
    cast(subscription_id as varchar) as subscription_id,
    cast(account_id as varchar) as account_id,
    cast(invoice_date as date) as invoice_date,
    cast(period_start as date) as period_start,
    cast(period_end as date) as period_end,
    cast(amount_cents as bigint) as amount_cents,
    {{ cents_to_dollars('amount_cents') }} as amount_usd,
    upper(trim(currency)) as currency,
    lower(trim(status)) as invoice_status,
    cast(updated_at as timestamp) as updated_at,
    _loaded_at as loaded_at
from source
