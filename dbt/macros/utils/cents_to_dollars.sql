{#
    Convert an integer amount in cents into a fixed-precision dollar amount.

    Money is stored as integer cents upstream to avoid floating point errors
    (0.1 + 0.2 != 0.3). We convert once, in staging, to DECIMAL - never to DOUBLE.

    Usage: {{ cents_to_dollars('amount_cents') }}  ->  cast(amount_cents as decimal(18,2)) / 100
#}
{% macro cents_to_dollars(column_name, precision=2) -%}
    cast(cast({{ column_name }} as decimal(18, 0)) / 100 as decimal(18, {{ precision }}))
{%- endmacro %}
