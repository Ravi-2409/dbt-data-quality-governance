with payments as (

    select * from {{ ref('stg_billing__payments') }}

),

invoices as (

    select
        invoice_id,
        account_id,
        dq_issue
    from {{ ref('int_billing__invoices_validated') }}

)

select
    payments.*,
    invoices.account_id,
    case
        when payments.amount_cents is null then 'missing_amount'
        when invoices.invoice_id is null then 'orphan_invoice'
        when payments.amount_cents < 0 then 'negative_amount'
        -- quarantine cascades: a payment of a quarantined invoice cannot be published
        -- without breaking referential integrity in the marts
        when invoices.dq_issue is not null then 'invoice_quarantined'
    end as dq_issue
from payments
left join invoices
    on payments.invoice_id = invoices.invoice_id
