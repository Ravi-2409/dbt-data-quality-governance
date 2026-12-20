{#
    Custom generic test: non-null values must fully match a regular expression
    (validity dimension: emails, ids, codes). Uses the dispatched regex_full_match macro.
#}
{% test matches_regex(model, column_name, regex) %}
    select {{ column_name }} as failing_value
    from {{ model }}
    where {{ column_name }} is not null
      and not {{ regex_full_match(column_name, regex) }}
{% endtest %}
