#!/usr/bin/env python3
"""Inspect Atlas saved-field invariants and analytical reference contracts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from world.reference_worlds import catalog
from world.scientific_validation import (validate_saved_archive,
                                         validate_saved_world)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path,
                        help="world_data.npz to validate")
    parser.add_argument("--world", type=Path,
                        help="saved world folder: archive, moisture budget, "
                             "hydrology graph, and settlement routes")
    parser.add_argument("--references", action="store_true",
                        help="include the nine analytical reference contracts")
    parser.add_argument("--output", type=Path,
                        help="optional JSON report destination")
    args = parser.parse_args(argv)
    if not args.archive and not args.references and not args.world:
        parser.error("choose --archive, --world, and/or --references")
    report = {"schema_version": 1, "kind": "atlas-scientific-validation"}
    passed = True
    if args.archive:
        saved = validate_saved_archive(args.archive)
        report["saved_archive"] = saved
        passed = passed and saved["passed"]
    if args.world:
        world = validate_saved_world(args.world)
        report["saved_world"] = world
        passed = passed and world["passed"]
    if args.references:
        report["reference_worlds"] = catalog()
    encoded = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
