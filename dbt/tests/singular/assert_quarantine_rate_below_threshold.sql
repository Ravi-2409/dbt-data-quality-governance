-- Singular test (circuit breaker): if more than 2% of billing records are being
-- quarantined, something is wrong upstream - stop and investigate rather than
-- publishing finance numbers built on a fraction of the data.

{{ config(severity='error') }}

with quarantined as (

    select count(*) as n from {{ ref('int_billing__quarantine') }}

),

total as (

    select
        (select count(*) from {{ ref('stg_billing__invoices') }})
        + (select count(*) from {{ ref('stg_billing__payments') }}) as n

)

select
    quarantined.n as quarantined_rows,
    total.n as total_rows,
    quarantined.n * 1.0 / nullif(total.n, 0) as quarantine_rate
from quarantined
cross join total
where quarantined.n * 1.0 / nullif(total.n, 0) > 0.02
