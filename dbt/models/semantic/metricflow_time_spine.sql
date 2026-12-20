-- Daily time spine required by the dbt Semantic Layer (MetricFlow) to compute
-- metrics over time (cumulative windows, gaps filled with zeros, granularities).

select cast(day as date) as date_day
from range(date '2024-01-01', date '2028-01-01', interval 1 day) as t (day)
