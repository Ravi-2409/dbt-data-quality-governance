{#
    Custom generic (model-level) test: the combination of columns is unique.
    Use it to assert the GRAIN of a model, e.g. one row per account per month.
#}
{% test unique_combination_of_columns(model, combination_of_columns) %}
    select
        {{ combination_of_columns | join(', ') }},
        count(*) as n_records
    from {{ model }}
    group by {{ combination_of_columns | join(', ') }}
    having count(*) > 1
{% endtest %}
