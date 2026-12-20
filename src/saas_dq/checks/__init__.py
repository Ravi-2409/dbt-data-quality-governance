"""Observability checks. Each module has a *pure* evaluation function (easy to unit
test, no database needed) and a thin ``run_*`` wrapper that queries DuckDB."""

from saas_dq.checks.base import CheckResult, Status
from saas_dq.checks.freshness import evaluate_freshness, run_freshness
from saas_dq.checks.null_rate import evaluate_null_drift, run_null_rate_drift
from saas_dq.checks.schema_change import SchemaDiff, diff_schemas, run_schema_change
from saas_dq.checks.volume import evaluate_volume, run_volume

__all__ = [
    "CheckResult",
    "SchemaDiff",
    "Status",
    "diff_schemas",
    "evaluate_freshness",
    "evaluate_null_drift",
    "evaluate_volume",
    "run_freshness",
    "run_null_rate_drift",
    "run_schema_change",
    "run_volume",
]
