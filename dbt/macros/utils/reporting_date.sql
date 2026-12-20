{#
    The date metrics are "as of". Defaults to yesterday (the last COMPLETE day): a
    partial day makes MRR, DAU and volume checks look like incidents.
    Pin it for reproducible backfills/tests:  dbt build --vars '{reporting_date: 2026-06-30}'
#}
{% macro reporting_date() -%}
    {%- if var('reporting_date', none) -%}
        cast('{{ var("reporting_date") }}' as date)
    {%- else -%}
        cast({{ dbt.dateadd('day', -1, 'current_date') }} as date)
    {%- endif -%}
{%- endmacro %}
