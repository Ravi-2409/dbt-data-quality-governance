-- SCD Type 2 history of subscriptions, built from the dbt snapshot.
-- Each row is a version valid in [valid_from, valid_to). The current version has
-- valid_to = NULL. Use it to answer "which plan was this customer on last March?"

select
    {{ dbt.hash("subscription_id || cast(dbt_valid_from as varchar)") }} as subscription_version_id,
    subscription_id,
    account_id,
    plan_id,
    status,
    seats,
    started_at,
    canceled_at,
    dbt_valid_from as valid_from,
    dbt_valid_to as valid_to,
    dbt_valid_to is null as is_current_version,
    row_number() over (
        partition by subscription_id order by dbt_valid_from
    ) as version_number
from {{ ref('snap_app__subscriptions') }}
