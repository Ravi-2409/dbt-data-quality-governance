-- Staging: one row per account (latest version), typed, renamed, normalized.
-- Rules for staging models: 1:1 with a source table, no joins, no business logic,
-- only cleaning (casting, renaming, trimming, deduplication). Materialized as views.

with source as (

    {{ dedupe(source('app', 'accounts'), 'account_id',
              'try_cast(updated_at as timestamp) desc, _loaded_at desc') }}

),

cleaned as (

    select
        cast(account_id as varchar) as account_id,
        trim(account_name) as account_name,
        -- validity: normalize first, then null-out values that are not emails
        case
            when {{ regex_full_match('lower(trim(email))',
                                     '[a-z0-9._%+-]+@[a-z0-9.-]+[.][a-z]+') }}
                then lower(trim(email))
        end as email,
        upper(trim(country_code)) as country_alias,
        nullif(lower(trim(industry)), '') as industry,
        lower(trim(segment)) as segment,
        cast(created_at as timestamp) as created_at,
        cast(updated_at as timestamp) as updated_at,
        _loaded_at as loaded_at
    from source

)

select * from cleaned
