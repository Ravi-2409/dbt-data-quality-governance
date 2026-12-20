{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='invoice_id',
        on_schema_change='append_new_columns'
    )
}}

-- Incremental fact table with MERGE semantics.
--   First run (or --full-refresh): build the whole table.
--   Later runs: process only rows whose latest version arrived after the high-water
--   mark, and MERGE them on invoice_id - an invoice that went open -> paid is UPDATED,
--   a new invoice is INSERTED. Append would create duplicates; see docs/03.

with invoices as (

    select *
    from {{ ref('int_billing__invoices_validated') }}
    where dq_issue is null

        {% if is_incremental() %}
            -- high-water mark on LOAD time (not business time): late-arriving and
            -- updated records are picked up no matter how old their invoice_date is.
            and loaded_at > (
                select coalesce(max(existing.loaded_at), '1900-01-01')
                from {{ this }} as existing
            )
        {% endif %}

)

select
    cast(invoice_id as varchar) as invoice_id,
    cast(subscription_id as varchar) as subscription_id,
    cast(account_id as varchar) as account_id,
    cast(plan_id as varchar) as plan_id,
    cast(invoice_date as date) as invoice_date,
    cast(period_start as date) as period_start,
    cast(period_end as date) as period_end,
    cast(billing_months as integer) as billing_months,
    cast(amount_cents as bigint) as amount_cents,
    cast(amount_usd as decimal(18, 2)) as amount_usd,
    cast(currency as varchar) as currency,
    cast(invoice_status as varchar) as invoice_status,
    cast(updated_at as timestamp) as updated_at,
    cast(loaded_at as timestamp) as loaded_at
from invoices
