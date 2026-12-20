{#
    Custom generic test: a boolean SQL expression must hold for every row.
    Works at model level or column level (then `column_name` is available).

      data_tests:
        - expression_is_true:
            arguments:
              expression: "period_end > period_start"
#}
{% test expression_is_true(model, expression, column_name=none) %}
    select *
    from {{ model }}
    where not ({{ expression }})
{% endtest %}
