#!/usr/bin/env python3
"""Print Atlas Studio's deterministic endpoint/action contract report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world.endpoint_contract import endpoint_contract_report  # noqa: E402


def markdown(report: dict) -> str:
    rows = [
        "# Atlas endpoint contract report",
        "",
        f"Contract schema: {report['schema_version']}",
        "",
        f"Orphan meaning: {report['semantics']['orphan_endpoint']}",
        "",
        "| Measure | Count |",
        "| --- | ---: |",
    ]
    rows.extend(
        f"| {key.replace('_', ' ').title()} | {value} |"
        for key, value in report["summary"].items()
    )
    rows.extend(["", "## Findings", ""])
    for key, values in report["findings"].items():
        rows.extend([
            f"### {key.replace('_', ' ').title()} ({len(values)})", "",
        ])
        rows.extend(f"- `{value}`" for value in values)
        if not values:
            rows.append("None.")
        rows.append("")
    return "\n".join(rows).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("markdown", "json"),
                        default="markdown")
    args = parser.parse_args()
    report = endpoint_contract_report(ROOT)
    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
