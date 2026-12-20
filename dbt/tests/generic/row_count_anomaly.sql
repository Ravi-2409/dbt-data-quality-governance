{#
    Custom generic (model-level) test: volume anomaly detection inside dbt.

    Computes daily row counts, then the z-score of the most recent complete day against
    the previous `lookback_days`. Fails when |z| >= z_threshold and there are at least
    `min_history_days` of history. Usually configured with severity: warn.

    The Python layer (src/saas_dq/checks/volume.py) implements the same idea with
    extra options (zero-filling missing days, same-weekday seasonality).
#}
{% test row_count_anomaly(model, date_column, lookback_days=28, z_threshold=3,
                          min_history_days=7) %}
    with daily as (
        select
            cast({{ date_column }} as date) as day,
            count(*) as n_rows
        from {{ model }}
        where cast({{ date_column }} as date) < cast({{ dbt.current_timestamp() }} as date)
        group by 1
    ),

    latest as (
        select max(day) as day from daily
    ),

    history as (
        select daily.n_rows
        from daily
        cross join latest
        where daily.day < latest.day
          and daily.day >= {{ dbt.dateadd('day', -lookback_days, 'latest.day') }}
    ),

    stats as (
        select
            avg(n_rows) as mean_rows,
            stddev_pop(n_rows) as sd_rows,
            count(*) as n_days
        from history
    ),

    scored as (
        select
            daily.day,
            daily.n_rows,
            stats.mean_rows,
            stats.sd_rows,
            stats.n_days,
            (daily.n_rows - stats.mean_rows) / nullif(stats.sd_rows, 0) as z_score
        from daily
        inner join latest on daily.day = latest.day
        cross join stats
    )

    select *
    from scored
    where n_days >= {{ min_history_days }}
      and abs(z_score) >= {{ z_threshold }}
{% endtest %}
