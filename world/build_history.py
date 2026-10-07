"""How long this machine's builds actually took.

UX1's review step and UX3 both ask for a runtime estimate before an author
commits to a run that may take the better part of an hour. CartoVox had nothing to
estimate from: the elapsed time was printed into the run log and then thrown
away, so every figure anyone could have shown would have been either a guess or
a number copied from somebody else's computer.

So a finished build now records what it took, and the estimate is read back
from that. Three properties keep it honest:

* **It is this machine.** A build time is mostly a fact about the hardware, and
  a figure from a developer's laptop is not information about the author's.
* **It records the shape, not just the seconds.** Half resolution and the
  illustrated atlas are the two levers big enough to change the answer by an
  order of magnitude, so a run is only compared with runs of the same shape.
* **It says when it does not know.** Until a build finishes, the estimate says
  there is nothing to measure — which is the honest answer and, unlike a
  guess, becomes a real one on its own.

The file is small and bounded, lives beside the data root rather than inside
any world, and is never required: every read and write is best-effort, because
a timing record is a convenience and must never be able to fail a build.
"""

from __future__ import annotations

import json
import os
import platform
from typing import Any, Dict, List, Mapping, Optional

#: 2  adds the atlas finish, supersampling, sheet selection and plate counts
#:    that tell a real publication batch from a tiny test plate
#: 3  adds `atlas_source` — whether the run also saved the deferred-atlas
#:    source. Measured at 16.3 MB against a 70 MB world, so a run that writes
#:    one is a different size from a run that does not, and a shape that
#:    cannot say which it was is not evidence about either.
#: 4  adds atlas label output, because a both-version batch writes twice as
#:    many illustrated PNGs as a named-only or no-label batch.
#: 5 separates parallel climate execution and deferred city drawing in estimates.
SCHEMA_VERSION = 5

#: Kept short deliberately. The useful signal is what this machine does *now* —
#: an old record from before a hardware change or a slow stage being optimised
#: makes the estimate worse, not better.
MAX_ROWS = 40

FILENAME = "build_history.json"


def _path(data_root: Optional[str] = None) -> str:
    if data_root is None:
        from world.paths import data_root as resolve_root
        data_root = str(resolve_root())
    return os.path.join(data_root, FILENAME)


def load(data_root: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every recorded build, oldest first. Never raises."""
    try:
        with open(_path(data_root), encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return []
    if not isinstance(payload, dict):
        return []
    rows = payload.get("builds")
    if not isinstance(rows, list):
        return []
    # One malformed record must not lose the rest — the same per-record
    # resilience B13 taught, applied to a file nothing depends on.
    return [row for row in rows
            if isinstance(row, dict) and isinstance(row.get("seconds"), (int, float))
            and row["seconds"] > 0]


def directory_size(path: str) -> int:
    """Best-effort byte total for one finished world directory."""
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    continue
    except OSError:
        return 0
    return int(total)


def step_durations(step_log: List[Dict[str, Any]], total_seconds: float,
                   limit: int = 40) -> List[Dict[str, Any]]:
    """Turn 'this step began at t' announcements into how long each took."""
    rows = []
    entries = [row for row in (step_log or [])
               if isinstance(row, dict) and isinstance(row.get("at"), (int, float))]
    for index, row in enumerate(entries):
        end = (entries[index + 1]["at"] if index + 1 < len(entries)
               else float(total_seconds))
        rows.append({"label": str(row.get("label") or "step"),
                     "seconds": round(max(0.0, float(end) - float(row["at"])), 1)})
    return rows[:limit]


def record(seconds: float, *, tier: str = "full", atlas: bool = False,
           width: int = 0, height: int = 0, samples_per_year: int = 4,
           atlas_quality: str = "", atlas_supersample: int = 0,
           label_output: str = "both",
           sheet_types: Optional[List[str]] = None,
           requested_plate_count: int = 0, completed_plate_count: int = 0,
           render_bundles: Optional[List[str]] = None,
           output_bytes: int = 0,
           atlas_source: bool = False,
           climate_workers: int = 1, city_maps: bool = True,
           phases: Optional[List[Dict[str, Any]]] = None,
           data_root: Optional[str] = None) -> bool:
    """Add one finished build. Returns whether it was written.

    Best-effort by design: a full-disk or read-only data root loses a timing
    record, which is a shame, and must not lose the world that was just built.
    """
    try:
        rows = load(data_root)
        row = {
            "seconds": round(float(seconds), 1),
            "tier": str(tier),
            "atlas": bool(atlas),
            "width": int(width),
            "height": int(height),
            "samples_per_year": int(samples_per_year),
            "climate_workers": max(1, int(climate_workers)),
            "city_maps": bool(city_maps),
            "output_bytes": max(0, int(output_bytes)),
            # Whether the run also saved `atlas_source.json`, which is what
            # lets plates be drawn later without re-simulating. It is roughly a
            # quarter of a Quick world on its own, so a run that writes one is
            # not the same shape as a run that does not — measured at 16.3 MB
            # against a 70 MB world, which is what made the estimate miss.
            "atlas_source": bool(atlas_source),
            "machine": {
                "platform": platform.system() or "unknown",
                "architecture": platform.machine() or "unknown",
            },
            "render_bundles": list(render_bundles or []),
            # Where the time went, phase by phase, so an estimate can say
            # which stage will be the long one rather than only the total.
            "phases": [
                {"key": str(row.get("key")), "seconds": round(float(row.get("seconds") or 0.0), 1)}
                for row in (phases or []) if isinstance(row, dict)],
        }
        if atlas:
            from world.plates import LABEL_OUTPUTS
            lettering = str(label_output or "").strip().lower()
            if lettering not in (*LABEL_OUTPUTS, "mixed"):
                lettering = "both"
            row.update({
                "atlas_quality": ("draft" if atlas_quality == "draft"
                                  else "publication"),
                "atlas_supersample": max(1, int(atlas_supersample)),
                "label_output": lettering,
                "sheet_types": sorted(str(value) for value in (sheet_types or [])),
                "requested_plate_count": max(0, int(requested_plate_count)),
                "completed_plate_count": max(0, int(completed_plate_count)),
            })
        rows.append(row)
        payload = {"schema_version": SCHEMA_VERSION, "builds": rows[-MAX_ROWS:]}
        from world.manifest import atomic_write_json
        atomic_write_json(_path(data_root), payload)
        return True
    except (OSError, ValueError, TypeError):
        return False


def summary(data_root: Optional[str] = None) -> Dict[str, Any]:
    """What the history knows, for a client that wants to say so."""
    rows = load(data_root)
    return {
        "schema_version": SCHEMA_VERSION,
        "count": len(rows),
        "builds": rows,
        "note": "Timings from finished builds on this machine. Nothing is "
                "sent anywhere; the file sits beside your worlds.",
    }
