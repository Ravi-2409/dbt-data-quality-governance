-- MRR contribution of each invoice to each reporting month.
--
-- MRR is a point-in-time measure. We measure it on the last day of each month (or on
-- the reporting date for the current, incomplete month). An invoice contributes to a
-- month if its service period covers that measurement day; annual invoices contribute
-- 1/12 of their amount.
--
--   invoice  2026-03-15 .. 2027-03-15  $1,200 (annual)
--   covers   2026-03-31, 2026-04-30, ... 2027-02-28  -> 12 months x $100 MRR
--
-- Measuring at month end (instead of "month of the invoice date") avoids fake churn
-- for customers whose renewal day falls late in the month.

with invoices as (

    select *
    from {{ ref('int_billing__invoices_validated') }}
    where dq_issue is null
        and invoice_status in ('paid', 'open') -- void/uncollectible is not revenue

),

months as (

    {{ month_spine("(select min(period_start) from invoices)", reporting_date()) }}

),

measurement_days as (

    select
        month_start,
        least(
            cast({{ dbt.last_day('month_start', 'month') }} as date),
            {{ reporting_date() }}
        ) as measured_on
    from months

)

select
    invoices.invoice_id,
    invoices.account_id,
    invoices.subscription_id,
    measurement_days.month_start,
    measurement_days.measured_on,
    invoices.billing_months,
    cast(invoices.amount_usd / invoices.billing_months as decimal(18, 2)) as mrr_usd
from invoices
inner join measurement_days
    on invoices.period_start <= measurement_days.measured_on
        and invoices.period_end > measurement_days.measured_on
