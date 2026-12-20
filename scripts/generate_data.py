#!/usr/bin/env python3
"""CLI: generate raw CSV extracts for the fictional SaaS company.

Examples:
    python scripts/generate_data.py --batch 1            # history up to yesterday
    python scripts/generate_data.py --batch 2            # today's delta extract
    python scripts/generate_data.py --batch 1 --as-of 2026-06-30 --seed 7
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from saas_dq.datagen import generate  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--batch", type=int, choices=[1, 2], default=1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--accounts", type=int, default=400)
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=datetime.now(UTC).date() - timedelta(days=1),
        help="business date of the delta extract (default: yesterday, "
        "UTC = the last complete day). Batch 1 holds everything before it.",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "raw")
    args = parser.parse_args()

    summary = generate(args.out, args.seed, args.as_of, args.accounts, args.batch)
    print(f"Generated batch {args.batch} as of {args.as_of} into {args.out}/batch_{args.batch}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
