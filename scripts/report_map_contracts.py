#!/usr/bin/env python3
"""Print the deterministic map contract report for one saved world."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world.map_catalog import build_map_catalog  # noqa: E402


def markdown(report: dict) -> str:
    rows = [
        "# CartoVox map contract report",
        "",
        f"Contract schema: {report['contract_schema_version']}  ",
        f"Catalog schema: {report['catalog_schema_version']}",
        "",
        "| Measure | Count |",
        "| --- | ---: |",
    ]
    rows.extend(
        f"| {name.replace('_', ' ').title()} | {value} |"
        for name, value in report["summary"].items()
    )
    rows.extend(["", "## Findings", ""])
    for key, values in report["findings"].items():
        rows.append(f"### {key.replace('_', ' ').title()} ({len(values)})")
        rows.append("")
        rows.extend(f"- `{value}`" for value in values)
        if not values:
            rows.append("None.")
        rows.append("")
    return "\n".join(rows).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Report completeness findings for one CartoVox map catalogue.")
    parser.add_argument("world_dir", type=Path,
                        help="Saved world directory to inspect")
    parser.add_argument("--world-id", default="contract-report")
    parser.add_argument("--format", choices=("markdown", "json"),
                        default="markdown")
    args = parser.parse_args()
    catalog = build_map_catalog(args.world_id, str(args.world_dir.resolve()))
    report = catalog["contract_report"]
    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
