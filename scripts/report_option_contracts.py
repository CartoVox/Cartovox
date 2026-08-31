#!/usr/bin/env python3
"""Print the deterministic PlanetConfig option-governance report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world.setting_help import option_contract_report  # noqa: E402


def markdown(report: dict) -> str:
    summary = report["summary"]
    findings = report["findings"]
    rows = [
        "# Atlas option contract report",
        "",
        f"Contract schema: {report['contract_schema_version']}  ",
        f"Config schema: {report['config_schema_version']}",
        "",
        "| Measure | Count |",
        "| --- | ---: |",
    ]
    rows.extend(
        f"| {name.replace('_', ' ').title()} | {value} |"
        for name, value in summary.items()
    )
    rows.extend(["", "## Findings", ""])
    for key in (
        "zero_reader", "compatibility_only_exposed", "duplicate_label",
        "multi_owner", "unbounded_numeric",
    ):
        values = findings[key]
        rows.append(f"### {key.replace('_', ' ').title()} ({len(values)})")
        rows.append("")
        if not values:
            rows.append("None.")
        else:
            rows.extend(
                f"- `{value}`" if isinstance(value, str)
                else f"- `{json.dumps(value, sort_keys=True)}`"
                for value in values
            )
        rows.append("")
    rows.append("## Compatibility")
    rows.append("")
    rows.append(
        f"{len(report['compatibility']['readable_hidden_fields'])} hidden fields remain readable; "
        f"{len(report['compatibility']['retired_fields'])} retired fields have versioned metadata."
    )
    return "\n".join(rows).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Report zero-reader, multi-owner, duplicate-label, and unbounded Atlas options.")
    parser.add_argument("--format", choices=("markdown", "json"),
                        default="markdown")
    args = parser.parse_args()
    report = option_contract_report()
    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
