{#
    Keep the latest version of each key from an append-only raw table.

    Raw tables are append-only (every extract adds rows), so the same id can appear
    several times. This macro keeps one row per `partition_by`, ordered by
    `order_by` (newest first). DuckDB/Snowflake/BigQuery all support QUALIFY.

    Usage:
        {{ dedupe(source('billing', 'invoices'), 'invoice_id', 'updated_at desc, _loaded_at desc') }}
#}
{% macro dedupe(relation, partition_by, order_by) -%}
    select *
    from {{ relation }}
    qualify row_number() over (partition by {{ partition_by }} order by {{ order_by }}) = 1
{%- endmacro %}
