-- Singular test (consistency across systems): an invoice marked 'paid' by billing
-- should have at least one successful payment. Warn only: a payment can be
-- quarantined (e.g. missing amount) while the invoice itself is fine.

{{ config(severity='warn') }}

select invoices.invoice_id
from {{ ref('fct_invoices') }} as invoices
left join {{ ref('fct_payments') }} as payments
    on invoices.invoice_id = payments.invoice_id
        and payments.is_successful
where invoices.invoice_status = 'paid'
    and payments.payment_id is null
