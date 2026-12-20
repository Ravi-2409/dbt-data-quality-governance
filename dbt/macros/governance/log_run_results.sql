{#
    on-run-end hook (see dbt_project.yml): append one row per executed node to
    observability.dbt_run_results. This is a tiny, home-made version of what
    dbt Cloud, Elementary or a metadata platform collect from run_results.json.

    `results` is the list of RunResult objects dbt exposes in on-run-end context.
#}
{% macro log_run_results(results) %}
    {% if execute and results | length > 0 %}
        {% do run_query("create schema if not exists observability") %}
        {% do run_query("
            create table if not exists observability.dbt_run_results (
                invocation_id   varchar,
                target_name     varchar,
                unique_id       varchar,
                resource_type   varchar,
                status          varchar,
                failures        integer,
                execution_secs  double,
                logged_at       timestamp
            )") %}
        {% set rows = [] %}
        {% for r in results %}
            {% set failures = r.failures if r.failures is not none else 'null' %}
            {% do rows.append(
                "('" ~ invocation_id ~ "', '" ~ target.name ~ "', '"
                ~ r.node.unique_id ~ "', '" ~ r.node.resource_type ~ "', '"
                ~ r.status ~ "', " ~ failures ~ ", "
                ~ (r.execution_time | round(3)) ~ ", current_timestamp::timestamp)"
            ) %}
        {% endfor %}
        {% do run_query(
            "insert into observability.dbt_run_results values " ~ rows | join(", ")
        ) %}
    {% endif %}
    select 1
{% endmacro %}
