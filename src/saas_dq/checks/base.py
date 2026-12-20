"""Common result type shared by every check and by the contract validator."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class Status(StrEnum):
    """Outcome of a check. Ordered by severity (see ``severity_rank``)."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    ERROR = "error"  # the check itself could not run (missing table, bad SQL...)


_RANK = {Status.PASS: 0, Status.WARN: 1, Status.FAIL: 2, Status.ERROR: 3}


def severity_rank(status: Status) -> int:
    return _RANK[status]


def utcnow() -> datetime:
    """Naive UTC timestamp (DuckDB TIMESTAMP has no time zone)."""
    return datetime.now(UTC).replace(tzinfo=None)


@dataclass
class CheckResult:
    """One row of ``observability.dq_results``."""

    check_name: str
    check_type: str
    table_name: str
    status: Status
    message: str
    column_name: str | None = None
    observed_value: float | None = None
    threshold: str | None = None
    checked_at: datetime = field(default_factory=utcnow)
    run_id: str = ""

    def as_dict(self) -> dict:
        row = asdict(self)
        row["status"] = str(self.status)
        return row
