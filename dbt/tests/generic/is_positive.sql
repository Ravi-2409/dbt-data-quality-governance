{#
    Custom generic test: every non-null value must be > 0 (or >= 0 with allow_zero).
    A generic test is a SELECT that returns the *failing* rows; 0 rows = pass.

    columns:
      - name: amount_usd
        data_tests:
          - is_positive:
              arguments: {allow_zero: true}
#}
{% test is_positive(model, column_name, allow_zero=false) %}
    select {{ column_name }} as failing_value
    from {{ model }}
    where {{ column_name }} is not null
      and {{ column_name }} {{ '<' if allow_zero else '<=' }} 0
{% endtest %}
