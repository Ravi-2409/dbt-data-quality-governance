{{ config(materialized='table') }}

-- Conformed account dimension. Contract-enforced (see _core__models.yml): the build
-- fails if a column is missing or has the wrong type, BEFORE consumers see it.
-- PII is masked here: marts are widely readable, raw/staging are not.

with accounts as (

    select * from {{ ref('int_accounts__enriched') }}

),

subscriptions as (

    select
        account_id,
        min(started_at) as first_subscription_at,
        max(case when status in ('active', 'past_due') then 1 else 0 end) as is_current
    from {{ ref('stg_app__subscriptions') }}
    group by 1

)

select
    cast(accounts.account_id as varchar) as account_id,
    cast(accounts.account_name as varchar) as account_name,
    cast({{ mask_pii('accounts.email', 'hash') }} as varchar) as email_hash,
    cast({{ mask_pii('accounts.email', 'partial') }} as varchar) as email_masked,
    cast(accounts.country_code as varchar) as country_code,
    cast(accounts.region as varchar) as region,
    cast(accounts.industry as varchar) as industry,
    cast(accounts.segment as varchar) as segment,
    cast(accounts.created_at as timestamp) as created_at,
    cast(subscriptions.first_subscription_at as timestamp) as first_subscription_at,
    cast(coalesce(subscriptions.is_current, 0) = 1 as boolean) as is_current_customer,
    cast(accounts.updated_at as timestamp) as updated_at
from accounts
left join subscriptions
    on accounts.account_id = subscriptions.account_id
