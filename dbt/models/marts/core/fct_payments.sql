{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='payment_id',
        on_schema_change='sync_all_columns'
    )
}}

with payments as (

    select *
    from {{ ref('int_billing__payments_validated') }}
    where dq_issue is null

        {% if is_incremental() %}
            and loaded_at > (
                select coalesce(max(existing.loaded_at), '1900-01-01')
                from {{ this }} as existing
            )
        {% endif %}

)

select
    payment_id,
    invoice_id,
    account_id,
    amount_cents,
    amount_usd,
    payment_method,
    payment_status,
    payment_status = 'succeeded' as is_successful,
    paid_at,
    loaded_at
from payments
