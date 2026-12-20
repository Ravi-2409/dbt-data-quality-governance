#!/usr/bin/env python3
"""Explore lineage and governance metadata straight from dbt's manifest.json.

This is what catalogs (DataHub, OpenMetadata, Unity Catalog ingestion) do with dbt
artifacts: read the graph, owners, descriptions and column tags.

    make docs                                    # produces dbt/target/manifest.json
    python scripts/lineage_report.py fct_invoices
    python scripts/lineage_report.py --pii       # every column classified as PII
"""

from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "dbt" / "target" / "manifest.json"


def load_manifest(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"{path} not found - run `make docs` (or any dbt command) first")
    return json.loads(path.read_text(encoding="utf-8"))


def walk(start: str, edges: dict[str, list[str]]) -> list[str]:
    """Breadth-first traversal; returns every node reachable from ``start``."""
    seen, queue, order = {start}, deque([start]), []
    while queue:
        for nxt in edges.get(queue.popleft(), []):
            if nxt not in seen:
                seen.add(nxt)
                order.append(nxt)
                queue.append(nxt)
    return order


def find_node(manifest: dict, name: str) -> str:
    for uid in list(manifest["nodes"]) + list(manifest["sources"]):
        if uid.split(".")[-1] == name or uid == name:
            return uid
    raise SystemExit(f"node '{name}' not found")


def short(uid: str) -> str:
    kind, *_, name = uid.split(".")
    return f"{kind:<15} {name}"


def report_lineage(manifest: dict, name: str) -> None:
    uid = find_node(manifest, name)
    node = manifest["nodes"].get(uid) or manifest["sources"][uid]
    print(f"{uid}\n  owner/group : {node.get('group') or node.get('meta', {}).get('owner')}")
    print(f"  description : {(node.get('description') or '')[:100]}")
    print("\nUPSTREAM (root-cause analysis):")
    for up in walk(uid, manifest["parent_map"]):
        print("  " + short(up))
    print("\nDOWNSTREAM (impact analysis):")
    for down in walk(uid, manifest["child_map"]):
        if not down.startswith(("test.", "unit_test.")):
            print("  " + short(down))


def report_pii(manifest: dict) -> None:
    print("Columns classified as PII (meta.classification = pii):")
    for uid, node in sorted({**manifest["nodes"], **manifest["sources"]}.items()):
        for col, spec in (node.get("columns") or {}).items():
            meta = spec.get("meta") or {}
            if meta.get("classification") == "pii":
                masking = meta.get("masking", "none (raw value!)")
                label = f"{short(uid)}.{col}"
                print(f"  {label:<45} masking={masking}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", nargs="?", default="fct_invoices")
    parser.add_argument("--pii", action="store_true", help="list PII columns instead")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    manifest = load_manifest(args.manifest)
    if args.pii:
        report_pii(manifest)
    else:
        report_lineage(manifest, args.model)


if __name__ == "__main__":
    main()
