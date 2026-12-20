{#
    Environment-aware schema naming (overrides dbt's built-in macro).

    - prod target : a model configured with schema 'marts' is built in `marts`
    - other target: it is built in `<target.schema>_marts`  (dev_marts, ci_marts)
    - no custom schema configured: `<target.schema>`

    Why: developers and CI get isolated, disposable schemas while production keeps
    clean names. The Python observability layer mirrors this rule in
    src/saas_dq/config.py::resolve_table.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- set default_schema = target.schema -%}
    {%- if custom_schema_name is none -%}
        {{ default_schema }}
    {%- elif target.name == 'prod' -%}
        {{ custom_schema_name | trim }}
    {%- else -%}
        {{ default_schema }}_{{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
