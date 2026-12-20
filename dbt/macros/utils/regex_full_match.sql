{#
    Cross-database regex full match using adapter.dispatch: dbt picks
    `<adapter>__regex_full_match` if it exists, else `default__regex_full_match`.
    This is how packages like dbt_utils stay portable across warehouses.
#}
{% macro regex_full_match(expression, pattern) -%}
    {{ return(adapter.dispatch('regex_full_match')(expression, pattern)) }}
{%- endmacro %}

{% macro default__regex_full_match(expression, pattern) -%}
    regexp_like({{ expression }}, '^(' || '{{ pattern }}' || ')$')
{%- endmacro %}

{% macro duckdb__regex_full_match(expression, pattern) -%}
    regexp_full_match({{ expression }}, '{{ pattern }}')
{%- endmacro %}
