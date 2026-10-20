#!/usr/bin/env python3
"""Run CartoVox's reproducible structural calibration cohorts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from world.calibration import COHORTS, run_calibration
from world.calibration_world import WORLD_COHORTS, run_world_calibration


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", choices=sorted(set(COHORTS) | set(WORLD_COHORTS)), default="fast")
    parser.add_argument("--preset", default="balanced")
    parser.add_argument("--out", type=Path, default=Path("out/calibration"))
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--drift-note", default="")
    parser.add_argument("--write-baseline", type=Path)
    parser.add_argument("--worlds", action="store_true",
                        help="generate compact saved worlds and record the "
                             "full climate/hydrology/ecology/society/health/"
                             "performance collectors instead of the fast "
                             "structural preview")
    parser.add_argument("--keep-worlds", action="store_true",
                        help="keep the generated cohort worlds on disk")
    parser.add_argument("--seeds", type=int, nargs="*",
                        help="override the cohort seeds (full-world runs only)")
    args = parser.parse_args(argv)
    if args.cohort not in COHORTS and not args.worlds:
        parser.error("The full-resolution cohort requires --worlds.")
    if args.seeds is not None and (
            not args.worlds or not args.seeds or len(set(args.seeds)) != len(args.seeds)):
        parser.error("Use a nonempty list of distinct --seeds with --worlds.")

    if args.worlds:
        result = run_world_calibration(
            args.cohort, preset=args.preset, out_dir=args.out,
            baseline_path=args.baseline, drift_note=args.drift_note,
            keep_worlds=args.keep_worlds, seeds=args.seeds)
    else:
        result = run_calibration(
            args.cohort, preset=args.preset, out_dir=args.out,
            baseline_path=args.baseline, drift_note=args.drift_note)
    print(Path(result["human_summary"]).read_text(encoding="utf-8"), end="")
    print(f"Raw JSON: {result['raw']}")
    print(f"Contact sheet: {result['contact_sheet']}")
    if result["summary"]["failure_count"]:
        print("Failed seeds are retained as evidence; no baseline was replaced.")
        return 1
    if result["summary"].get("source_unchanged") is False:
        print("Calibration source or runtime changed during the cohort; "
              "diagnostics are retained but this run cannot qualify.")
        return 1
    if result["requires_explanation"]:
        print("Material drift requires --drift-note before acceptance.")
        return 2
    if args.write_baseline and ((result["summary"].get("source") or {}).get("dirty")
                               or result["summary"].get("source_unchanged") is False):
        print("A baseline requires the committed clean source candidate.")
        return 1
    if args.write_baseline:
        args.write_baseline.parent.mkdir(parents=True, exist_ok=True)
        args.write_baseline.write_text(
            json.dumps(result["baseline"], indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
