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
import hashlib
import dataclasses
import math
import os
import platform
from typing import Any, Dict, List, Mapping, Optional
from .config import omit_unused_ring_choices

#: 2  adds the atlas finish, supersampling, sheet selection and plate counts
#:    that tell a real publication batch from a tiny test plate
#: 3  adds `atlas_source` — whether the run also saved the deferred-atlas
#:    source. Measured at 16.3 MB against a 70 MB world, so a run that writes
#:    one is a different size from a run that does not, and a shape that
#:    cannot say which it was is not evidence about either.
#: 4  adds atlas label output, because a both-version batch writes twice as
#:    many illustrated PNGs as a named-only or no-label batch.
#: 5 separates parallel climate execution and deferred city drawing in estimates.
#: 6 adds effective recipe, generator/runtime/machine identity and build kind
#:   for timing. Older records remain useful for geometry-based storage.
SCHEMA_VERSION = 6

#: Kept short deliberately, for new worlds and for rebuilds alike. The useful
#: signal is what this machine does *now* — an old record from before a
#: hardware change or a slow stage being optimised makes the estimate worse,
#: not better.
MAX_ROWS = 40

FILENAME = "build_history.json"


def timing_machine() -> dict:
    """Local execution identity; a copied data directory is not this hardware."""
    import numpy as np
    return {'platform': platform.platform(), 'architecture': platform.machine(),
            'host': platform.node(), 'cpus': os.cpu_count(),
            'python': platform.python_version(), 'numpy': np.__version__}


def workload(cfg: Any, *, memory_profile: str = 'standard',
             source_kind: str = 'procedural', build_kind: str = 'generation') -> dict:
    """Describe compatible fresh build work without turning a seed into a cost.

    All resolved settings matter conservatively, including terrain morphology,
    physics/solver budgets and drawing. External source bytes and saved authored
    edits are not described by config alone, so those runs cannot teach a fresh
    procedural estimate. A rebuild/upgrade may resume and has different overhead.
    """
    from .build_stamp import current_stamp
    from .low_memory import saved
    values = omit_unused_ring_choices(dataclasses.asdict(cfg)) if dataclasses.is_dataclass(cfg) else dict(vars(cfg))
    if values.get('real_earth'):
        source_kind = 'observed_earth' if values['real_earth'] == 'observed' else 'real_earth'
    else:
        # Preserve the identities of recipes recorded before Real Earth.
        values.pop('real_earth', None)
    external = any(values.get(name) for name in (
        'terrain_heightmap_path', 'geologic_foundation_path', 'tectonic_intent_path'))
    eligible = build_kind == 'generation' and source_kind == 'procedural' and not external
    identity = {key: value for key, value in values.items()
                if key not in ('seed', 'story_seed', 'out_dir')}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()
    return {'schema_version': 1, 'recipe_sha256': digest,
            'generator': current_stamp(), 'machine': timing_machine(),
            'memory_profile': saved(memory_profile), 'build_kind': build_kind,
            'source_kind': source_kind, 'eligible': eligible}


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
            if isinstance(row, dict) and type(row.get("seconds")) in (int, float)
            and math.isfinite(row['seconds'])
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


def _latest_of_each_kind(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The newest MAX_ROWS new worlds and the newest MAX_ROWS rebuilds, in
    order: an author who rebuilds one world forty times keeps the new worlds'
    timings Create quotes from."""
    def kind(row: Mapping[str, Any]) -> str:
        workload = row.get("workload")
        built = workload.get("build_kind") if isinstance(workload, Mapping) else None
        return "generation" if built in (None, "generation", "unknown") else "rebuild"

    kept, counts = [], {}
    for row in reversed(rows):
        family = kind(row)
        if counts.get(family, 0) < MAX_ROWS:
            counts[family] = counts.get(family, 0) + 1
            kept.append(row)
    return kept[::-1]


def record(seconds: float, *, tier: str = "full", atlas: bool = False,
           width: int = 0, height: int = 0, samples_per_year: int = 4,
           atlas_quality: str = "", atlas_supersample: int = 0,
           label_output: str = "both",
           sheet_types: Optional[List[str]] = None,
           requested_plate_count: int = 0, completed_plate_count: int = 0,
           drawn_plate_count: Optional[int] = None,
           render_bundles: Optional[List[str]] = None,
           output_bytes: int = 0,
           atlas_source: bool = False,
           climate_workers: int = 1, city_maps: bool = True,
           phases: Optional[List[Dict[str, Any]]] = None,
           cfg: Any = None, memory_profile: str = 'standard',
           build_kind: str = 'unknown', source_kind: str = 'procedural',
           data_root: Optional[str] = None) -> bool:
    """Add one finished build. Returns whether it was written.

    Best-effort by design: a full-disk or read-only data root loses a timing
    record, which is a shame, and must not lose the world that was just built.
    """
    try:
        if not math.isfinite(float(seconds)) or float(seconds) <= 0:
            return False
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
        if cfg is not None:
            row['workload'] = workload(cfg, memory_profile=memory_profile,
                                       build_kind=build_kind, source_kind=source_kind)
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
                # Drawn, not kept from the last build: what the plate stage
                # timed (world/build_estimate.plate_pace).
                "drawn_plate_count": max(0, int(completed_plate_count if drawn_plate_count is None
                                                else drawn_plate_count)),
            })
        rows.append(row)
        payload = {"schema_version": SCHEMA_VERSION, "builds": _latest_of_each_kind(rows)}
        from world.manifest import atomic_write_json
        atomic_write_json(_path(data_root), payload)
        return True
    except (OSError, ValueError, TypeError, OverflowError):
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


# ---------------------------------------------------------------------------
# Each world's own builds, kept in its manifest (world.json)
# ---------------------------------------------------------------------------
#
# The history above belongs to this machine and does not say which world a
# row was. The Library asks the other question -- how long did *this* world
# take -- so every publication also writes its wall time into the world's
# manifest, which copies, backups and kept versions carry with it. A world
# published before this record existed has none and shows none.

#: What made the build: a new world, a rebuild of all of it, a rebuild of the
#: area an edit reached (world/local_rebuild.py), an update to this version
#: (world/version_update.py), or a finer-tier copy (world/resolution_upgrade.py).
WORLD_BUILD_KINDS = ("new", "whole_rebuild", "local_rebuild", "update",
                     "resolution_upgrade")

#: Enough for the Library's short history; the newest is the card's figure.
WORLD_BUILDS_KEPT = 8


def _world_build(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, Mapping) or row.get("kind") not in WORLD_BUILD_KINDS:
        return None
    seconds, finished = row.get("seconds"), row.get("finished_at")
    if (type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0
            or type(finished) not in (int, float) or not math.isfinite(finished)):
        return None
    return {"seconds": round(float(seconds), 1), "kind": row["kind"],
            "tier": str(row.get("tier") or ""), "finished_at": int(finished)}


def world_builds(manifest: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """A world's recorded builds, newest first; empty when it has none."""
    rows = (manifest or {}).get("builds")
    if not isinstance(rows, list):
        return []
    kept = [row for row in map(_world_build, rows) if row is not None]
    return kept[::-1][:WORLD_BUILDS_KEPT]


def record_world(world_dir: str, seconds: float, *, kind: str, tier: str) -> bool:
    """Add one published build to the world's manifest. Returns whether it was.

    Only a world that already has a manifest is written: a folder built from
    the command line is not a Library world, and inventing a manifest for it
    would make it one. Best-effort like :func:`record`.
    """
    from .manifest import load_manifest, update_manifest, utc_timestamp
    try:
        row = _world_build({"seconds": seconds, "kind": kind, "tier": tier,
                            "finished_at": utc_timestamp()})
        manifest = load_manifest(world_dir)
        if row is None or manifest is None:
            return False
        rows = world_builds(manifest)[::-1] + [row]
        update_manifest(world_dir, {"builds": rows[-WORLD_BUILDS_KEPT:]})
        return True
    except (OSError, ValueError, TypeError):
        return False
