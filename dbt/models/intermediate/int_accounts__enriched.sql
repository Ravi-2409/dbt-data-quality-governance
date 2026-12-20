{{ config(materialized='ephemeral') }}

-- Ephemeral: never built in the warehouse; dbt inlines it as a CTE in every model that
-- refs it. Good for small reusable logic, bad for debugging (you can't query it).

with accounts as (

    select * from {{ ref('stg_app__accounts') }}

),

countries as (

    select * from {{ ref('country_codes') }}

)

select
    accounts.account_id,
    accounts.account_name,
    accounts.email,
    countries.iso2 as country_code,
    coalesce(countries.region, 'UNKNOWN') as region,
    coalesce(accounts.industry, 'unknown') as industry,
    accounts.segment,
    accounts.created_at,
    accounts.updated_at,
    accounts.loaded_at
from accounts
left join countries
    on accounts.country_alias = countries.alias
