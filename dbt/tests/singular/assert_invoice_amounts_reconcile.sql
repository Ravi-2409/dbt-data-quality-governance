-- Singular test (accuracy): money must not appear or disappear between layers.
-- Total of valid invoices in staging == total in the fact table.

with staged as (

    select
        coalesce(sum(amount_cents), 0) as total_cents,
        count(*) as n
    from {{ ref('int_billing__invoices_validated') }}
    where dq_issue is null

),

fact as (

    select
        coalesce(sum(amount_cents), 0) as total_cents,
        count(*) as n
    from {{ ref('fct_invoices') }}

)

select
    staged.total_cents as staged_cents,
    fact.total_cents as fact_cents,
    staged.n as staged_rows,
    fact.n as fact_rows
from staged
cross join fact
where staged.total_cents != fact.total_cents
    or staged.n != fact.n
