-- Events are delivered at-least-once: the same event_id can arrive twice.
-- For immutable facts the FIRST arrival wins (order by _loaded_at asc).
-- Note the explicit column list: when the SDK starts sending a new column
-- (app_version, batch 2) nothing downstream breaks - adopting it is a deliberate change.

with source as (

    {{ dedupe(source('product', 'events'), 'event_id', '_loaded_at asc') }}

)

select
    cast(event_id as varchar) as event_id,
    nullif(trim(account_id), '') as account_id,
    nullif(trim(user_id), '') as user_id,
    lower(trim(event_name)) as event_name,
    nullif(lower(trim(platform)), '') as platform,
    cast(occurred_at as timestamp) as occurred_at,
    cast(cast(occurred_at as timestamp) as date) as event_date,
    _loaded_at as loaded_at
from source
