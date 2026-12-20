{#
    A month spine: one row per month between two date expressions (inclusive).
    Spines turn "absence of data" into explicit rows - essential for churn, where the
    signal IS the month with no revenue.

    Usage: select * from ({{ month_spine("date '2025-01-01'", "current_date") }})
#}
{% macro month_spine(start_date_expr, end_date_expr) -%}
    select cast(month_start as date) as month_start
    from range(
        date_trunc('month', {{ start_date_expr }}),
        date_trunc('month', {{ end_date_expr }}) + interval 1 month,
        interval 1 month
    ) as t (month_start)
{%- endmacro %}
