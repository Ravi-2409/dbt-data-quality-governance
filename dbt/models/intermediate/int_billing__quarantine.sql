{{ config(materialized='table') }}

-- Every billing record that failed validation, with the reason. Rebuilt on each run,
-- so a row disappears once it is fixed upstream. Monitored by a singular test.

select
    'invoice' as record_type,
    invoice_id as record_id,
    account_id,
    dq_issue,
    loaded_at,
    current_timestamp::timestamp as quarantined_at
from {{ ref('int_billing__invoices_validated') }}
where dq_issue is not null

union all

select
    'payment' as record_type,
    payment_id as record_id,
    account_id,
    dq_issue,
    loaded_at,
    current_timestamp::timestamp as quarantined_at
from {{ ref('int_billing__payments_validated') }}
where dq_issue is not null
