"""saas_dq - ingestion, data-quality and observability layer for the SaaS dbt project.

Modules:
    datagen    deterministic raw data generator (with deliberate quality issues)
    ingest     "EL" step: loads raw CSV extracts into DuckDB's ``raw`` schema
    checks     observability checks (freshness, volume, null-rate drift, schema change)
    contracts  data-contract YAML parsing + validation against the warehouse
    results    persistence of check results into ``observability.dq_results``
    runner     CLI entrypoint: ``python -m saas_dq run``
"""

__version__ = "1.0.0"
