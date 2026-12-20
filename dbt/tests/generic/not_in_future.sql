{#
    Custom generic test: timestamps/dates must not be later than "now" (+ tolerance).
    Catches device clock skew, timezone bugs and typo'd years. Timeliness/validity.
#}
{% test not_in_future(model, column_name, tolerance_hours=0) %}
    select {{ column_name }} as failing_value
    from {{ model }}
    where cast({{ column_name }} as timestamp)
        > cast({{ dbt.dateadd('hour', tolerance_hours, dbt.current_timestamp()) }} as timestamp)
{% endtest %}
