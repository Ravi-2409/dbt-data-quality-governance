"""CLI: run the observability suite and the data contracts, store results, set exit code.

    python -m saas_dq run --config dq/checks.yml --target dev
    python -m saas_dq validate-contracts contracts/      # spec-only, no database

Exit code is 1 when a result is at or above ``--fail-on`` (default: fail), so the
command can gate a CI job or an orchestrator task (circuit breaker pattern).
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

import duckdb
import yaml

from saas_dq.checks import run_freshness, run_null_rate_drift, run_schema_change, run_volume
from saas_dq.checks.base import CheckResult, Status, severity_rank
from saas_dq.config import REPO_ROOT, dbt_target, duckdb_path, resolve_table
from saas_dq.contracts import ContractSpecError, load_contract, validate_contract
from saas_dq.results import write_results

RUNNERS: dict[str, Callable[..., CheckResult]] = {
    "freshness": run_freshness,
    "volume": run_volume,
    "null_rate_drift": run_null_rate_drift,
    "schema_change": run_schema_change,
}


def run_suite(
    con: duckdb.DuckDBPyConnection, config: dict, target: str, base_dir: Path
) -> list[CheckResult]:
    """Run every check and contract listed in ``config``. Never raises for a single
    broken check: it becomes an ERROR result so the rest of the suite still runs."""
    results: list[CheckResult] = []
    for spec in config.get("checks", []):
        spec = dict(spec)
        name, kind = spec.pop("name"), spec.pop("type")
        table = resolve_table(spec.pop("table"), target)
        try:
            results.append(RUNNERS[kind](con, name=name, table=table, **spec))
        except Exception as exc:
            results.append(CheckResult(name, kind, table, Status.ERROR, f"{exc}"))
    for rel_path in config.get("contracts", []):
        path = base_dir / rel_path
        try:
            contract = load_contract(path)
            results.extend(validate_contract(con, contract, resolve_table(contract.table, target)))
        except (ContractSpecError, duckdb.Error, OSError) as exc:
            results.append(
                CheckResult(f"contract:{path.name}", "contract", str(path), Status.ERROR, str(exc))
            )
    return results


def print_report(results: list[CheckResult]) -> None:
    width = max((len(r.check_name) for r in results), default=10)
    print(f"{'STATUS':<6}  {'CHECK':<{width}}  MESSAGE")
    for r in sorted(results, key=lambda x: (-severity_rank(x.status), x.check_name)):
        print(f"{r.status.upper():<6}  {r.check_name:<{width}}  {r.message[:90]}")
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    print("summary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))


def cmd_run(args: argparse.Namespace) -> int:
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    run_id = uuid.uuid4().hex[:12]
    with duckdb.connect(args.db) as con:
        results = run_suite(con, config, args.target, REPO_ROOT)
        write_results(con, results, run_id)
    print(f"run_id={run_id} target={args.target} db={args.db}")
    print_report(results)
    if args.fail_on == "never":
        return 0
    limit = severity_rank(Status(args.fail_on))
    return 1 if any(severity_rank(r.status) >= limit for r in results) else 0


def cmd_validate_contracts(args: argparse.Namespace) -> int:
    paths = sorted(args.path.glob("*.yml")) if args.path.is_dir() else [args.path]
    bad = 0
    for path in paths:
        try:
            c = load_contract(path)
            print(f"OK    {path.name}: {c.id} v{c.version} ({len(c.columns)} columns)")
        except ContractSpecError as exc:
            bad += 1
            print(f"ERROR {path.name}:")
            for p in exc.problems:
                print(f"      - {p}")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="saas_dq")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run checks + contracts against the warehouse")
    run.add_argument("--config", type=Path, default=REPO_ROOT / "dq" / "checks.yml")
    run.add_argument("--db", default=duckdb_path())
    run.add_argument("--target", default=None, help="dbt target (dev, ci, prod)")
    run.add_argument("--fail-on", choices=["warn", "fail", "error", "never"], default="fail")
    run.set_defaults(func=cmd_run)
    val = sub.add_parser("validate-contracts", help="lint contract YAML files")
    val.add_argument("path", type=Path, nargs="?", default=REPO_ROOT / "contracts")
    val.set_defaults(func=cmd_validate_contracts)
    args = parser.parse_args(argv)
    if args.command == "run" and args.target is None:
        args.target = dbt_target()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
