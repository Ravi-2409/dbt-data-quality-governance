{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='event_id',
        on_schema_change='append_new_columns'
    )
}}

-- Clean, attributable product events. Incremental with a LOAD-TIME watermark:
-- late-arriving events (occurred 2 days ago, delivered today) are still picked up,
-- because we filter on when the row was loaded, not on when the event happened.

with events as (

    select * from {{ ref('stg_product__events') }}
    where account_id is not null
        -- Pitfall to know: a row rejected here (future timestamp) is never revisited
        -- once the watermark moves past it. See docs/03, "incremental pitfalls".
        and occurred_at <= current_timestamp

        {% if is_incremental() %}
            and loaded_at > (
                select coalesce(max(existing.loaded_at), '1900-01-01')
                from {{ this }} as existing
            )
        {% endif %}

),

taxonomy as (

    select * from {{ ref('event_taxonomy') }}

)

select
    events.event_id,
    events.account_id,
    events.user_id,
    events.event_name,
    taxonomy.event_category,
    taxonomy.is_core_action,
    events.platform,
    events.occurred_at,
    events.event_date,
    events.loaded_at
from events
left join taxonomy
    on events.event_name = taxonomy.event_name
