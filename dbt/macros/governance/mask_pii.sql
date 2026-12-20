{#
    Column-level PII masking applied when building marts.

    method:
      'hash'    -> md5 of the normalized value. Still joinable / countable, not readable.
      'partial' -> keeps just enough to be recognisable: a***@domain.example
      'redact'  -> constant '[REDACTED]'

    Set the var `pii_unmasked: true` ONLY in a restricted environment (e.g. a
    support-tools target with its own access controls):
        dbt build --vars '{pii_unmasked: true}'

    On a real warehouse prefer native *dynamic* masking (Snowflake masking policies,
    BigQuery policy tags, Unity Catalog column masks): data stays unmasked at rest
    and the policy is evaluated per querying role. See docs/08.
#}
{% macro mask_pii(column_name, method='hash') -%}
    {%- if var('pii_unmasked', false) -%}
        {{ column_name }}
    {%- elif method == 'hash' -%}
        md5(lower(trim({{ column_name }})))
    {%- elif method == 'partial' -%}
        case
            when {{ column_name }} is null then null
            else left({{ column_name }}, 1) || '***@' || split_part({{ column_name }}, '@', 2)
        end
    {%- elif method == 'redact' -%}
        case when {{ column_name }} is null then null else '[REDACTED]' end
    {%- else -%}
        {{ exceptions.raise_compiler_error("mask_pii: unknown method '" ~ method ~ "'") }}
    {%- endif -%}
{%- endmacro %}
