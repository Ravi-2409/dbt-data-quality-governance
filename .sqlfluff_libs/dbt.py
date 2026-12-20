"""Stubs for dbt's cross-database macros (dbt.dateadd, dbt.hash, ...) so sqlfluff's
jinja templater can render models without a warehouse connection. Linting only."""


def dateadd(datepart, interval, from_date_or_timestamp):
    return f"date_add({from_date_or_timestamp}, interval ({interval}) {datepart})"


def hash(field):  # noqa: A001 - mirrors dbt.hash
    return f"md5(cast({field} as varchar))"


def last_day(date, datepart):
    return f"last_day({date})"


def current_timestamp():
    return "current_timestamp"
