-- Attach a data-quality verdict to every invoice instead of silently filtering.
-- Valid rows flow to fct_invoices; invalid rows go to int_billing__quarantine where
-- someone can investigate them (the "quarantine" or "dead-letter" pattern).

with invoices as (

    select * from {{ ref('stg_billing__invoices') }}

),

subscriptions as (

    select
        subscription_id,
        account_id,
        plan_id
    from {{ ref('stg_app__subscriptions') }}

),

accounts as (

    select account_id from {{ ref('stg_app__accounts') }}

),

plans as (

    select
        plan_id,
        billing_months
    from {{ ref('stg_app__plans') }}

)

select
    invoices.*,
    subscriptions.plan_id,
    coalesce(plans.billing_months, 1) as billing_months,
    case
        when invoices.amount_cents < 0 then 'negative_amount'
        when invoices.invoice_date > current_date then 'invoice_date_in_future'
        when subscriptions.subscription_id is null then 'orphan_subscription'
        when accounts.account_id is null then 'orphan_account'
    end as dq_issue
from invoices
left join subscriptions
    on invoices.subscription_id = subscriptions.subscription_id
left join accounts
    on invoices.account_id = accounts.account_id
left join plans
    on subscriptions.plan_id = plans.plan_id
