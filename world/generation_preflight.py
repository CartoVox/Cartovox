"""Honest time and storage preflight for a committed Studio build.

The creation checklist already learned from finished builds on the current
machine.  Publication output needs a finer definition of "the same build": a
tiny draft world plate is not evidence about twelve publication plates at
three-times supersampling.  This module resolves that shape, uses only matching
local history, and falls back to clearly labelled reference ranges when the
installation has not measured the requested shape yet.

Storage is necessarily a range.  Numerical fields compress differently from
world to world, plate crops are chosen after geography exists, and PNG size
depends on the drawing.  The fallback is calibrated from the 187--340 MB full
worlds used during product review plus the delivered pixels of the selected
plates; it is deliberately broad and says where it came from.
"""

from __future__ import annotations

import math
import os
import platform
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from .ui_text import Figure, Joined, Text


SCHEMA_VERSION = 1
MIB = 1024 ** 2
GIB = 1024 ** 3

# Crossing either line earns a visible warning before Generate.  These are
# product thresholds rather than operating-system limits, so expose them in the
# response and in tests instead of burying unexplained numbers in the client.
LONG_PUBLICATION_SECONDS = 10 * 60
FREE_SPACE_RESERVE_BYTES = 1 * GIB

# "Large" is a question about this disk, not about a number. CartoVox can read
# free space, so a run is only worth warning about when it would take a real
# share of what is left: half. The flat 500 MiB line warned about a 100 MB run
# on a machine reporting 506 GiB free, which teaches an author to ignore the
# warning that matters.
STORAGE_WARNING_FREE_SHARE = 0.5
# Only when the disk cannot be read at all. A warning that can never fire is
# no better than one that always does.
STORAGE_WARNING_BYTES = 500 * MIB

# The machine the compiled tier figures below were measured on. The app names
# it beside the figures, because a time without its hardware is not a
# reference.
REFERENCE_MACHINE = Text("Intel Core Ultra 9 275HX laptop (24 cores, 30 GB memory, "
                         "Ubuntu 26.04)")
REFERENCE_MEASURED = Text("20 December 2026")
# The 1.3.1 reference (BUILD-TIME QUOTES, 20 December 2026) is main 62996fcbb
# with PERF-S7c merged (epoch 252), timed on the Linux reference laptop through an in-process
# Studio exactly as Create sends a build: the starter brief, the balanced
# preset, no plates, a warm Matplotlib font cache, seeds 20260914 and
# 822666382, one build at a time while other background work kept the load
# average at 5-12. From the request to the map:
#   Sketch                      21.6 / 24.3 s
#   Quick, one build            69.8 / 76.2 s
#   Quick, progressive (B4)     first map 21.6 / 23.7 s, refined 128.9 / 136.0 s
#   Full, one build             182.3 / 202.7 s
#   Full, progressive (B4)      first map 21.8 / 24.6 s, refined 253.5 / 257.8 s
# See docs/PERFORMANCE.md "CartoVox 1.3.1 build references".
REFERENCE_RUNTIME = Text("running from source with Python 3.14; the packaged app "
                         "has not been timed itself")
# The fallback solver and the publication plates were not timed again: their
# figures are the CartoVox 1.0 reference, clean main 1f22cc0d6 (epoch 212),
# three fresh processes a tier with a warm font cache, Studio's starter brief
# and seed 20260914 (compiled medians 14.87 s Sketch, 27.45 s Quick, 81.55 s
# Full; fallback 17.23 / 52.70 / 320.34 s; the complete Full publication job
# 814.3 s, 731.9 s of it plates).
EARLIER_REFERENCE_MACHINE = Text("Apple M5 Pro MacBook Pro (18-core CPU, 48 GB memory, "
                                 "macOS 27.0.1)")
EARLIER_REFERENCE_MEASURED = Text("22 November 2026")
REFERENCE_NOTE = Text(
    "Measured {measured} on an {machine}, {runtime}, from the starter brief, "
    "with other work sharing the machine. Without plates, a Sketch world was ready "
    "in about 20–25 seconds, Quick in about 1¼ minutes and Full in about "
    "3–3½ minutes. Quick and Full show a first map after about 20–25 seconds and "
    "finish refining after about 2¼ minutes (Quick) or 4¼ minutes (Full). "
    "On {earlier} an {earlier_machine} took about 15 seconds for Sketch, "
    "30 seconds for Quick and 80 seconds for Full, and about 14 minutes for Full "
    "with the complete publication set. Other machines, land shapes and settings "
    "take their own time.",
    measured=REFERENCE_MEASURED, machine=REFERENCE_MACHINE, runtime=REFERENCE_RUNTIME,
    earlier=EARLIER_REFERENCE_MEASURED, earlier_machine=EARLIER_REFERENCE_MACHINE)
#: The earlier machine without the compiled transport kernel, which is what a
#: build without it (or with ATLAS_TRANSPORT=0) runs like. Not timed again
#: for 1.3.1.
REFERENCE_NOTE_WITHOUT_KERNEL = Text(
    "Measured {measured} on an {machine}, {runtime}, "
    "from the starter brief with the fallback climate solver. Without plates, "
    "Sketch took about 17 seconds, Quick about 55 seconds and Full about "
    "5 minutes 20 seconds. Other machines, land shapes and settings take "
    "their own time.",
    measured=EARLIER_REFERENCE_MEASURED, machine=EARLIER_REFERENCE_MACHINE,
    runtime=REFERENCE_RUNTIME)

#: The same laptop held to four efficiency cores and 8 GB, on 22-23 December
#: 2026 (docs/design/perf-low-end-2026-12.md): what a small computer is told
#: beside the reference, which was timed on all 24 cores.
FEW_CORES = 6
REFERENCE_FEW_CORES = Text(
    "With only four of its cores and 8 GB of memory in use, the Intel "
    "laptop showed a first map of a Quick or Full world after about 30–35 "
    "seconds and finished refining after about 4¼ minutes (Quick) or 6 "
    "minutes (Full). Built in one go, they took about 1½–2½ and 4½ minutes. "
    "A computer with four cores is closer to these times.")


def few_cores_note() -> list:
    """The four-core timings, on a computer that builds on few cores."""
    from .generation_performance import physical_cores
    from .performance import usable_cpus
    from .transport_kernel import available
    few = min(physical_cores(), usable_cpus()) <= FEW_CORES
    return [REFERENCE_FEW_CORES] if few and available() else []


def reference_note() -> str:
    """The reference this installation's estimates come from.

    The tier figures were measured with the compiled transport kernel; without
    it (a build that could not compile it, or ATLAS_TRANSPORT=0) a Full world
    took about four times as long on the earlier reference machine. The note
    quotes the corresponding measurement.
    """
    from .transport_kernel import available
    return REFERENCE_NOTE if available() else REFERENCE_NOTE_WITHOUT_KERNEL


# Empirical base ranges for a saved world before its illustrated plates (the
# plates' pixels are added on top), measured at GENERATOR_EPOCH 232-234 on
# whole saved world folders, deferred atlas source and caches included, as the
# Library card and the build history count them (QA116S turn 5): the 50
# Discover catalogue worlds and eleven builds on a second machine.
#   Sketch  102-173 MiB over  7 globes  (the band was 70-140: four of seven above it)
#   Quick   175-334 MiB over 47 globes  (120-240: 24 of 47 above it)
#   Full    429-834 MiB over  2 globes  (310-590: both outside it)
# Each band reaches about 10% past the smallest and largest measured (20% for
# Full, from two builds); tests/test_generation_preflight.py pins it against
# the table.  The October 2026 bands came from the starter brief alone.
BASE_OUTPUT_BYTES = {
    "sketch": (90 * MIB, 190 * MIB),
    "quick": (155 * MIB, 365 * MIB),
    "full": (360 * MIB, 1000 * MIB),
}

# A flat world saves a plane, not a sphere: about a quarter of a globe's.
# Quick measured 50-73 MiB on sheets of 4,500 x 2,800 to 8,000 x 4,000 km;
# Sketch 29-30 MiB at the default sheet, and the Discover flat shelf's Sketch
# worlds of 4,500-8,000 km run 19-63 MiB.  A Full flat world is not measured:
# it keeps the globe's band.
FLAT_OUTPUT_BYTES = {
    "sketch": (15 * MIB, 70 * MIB),
    "quick": (45 * MIB, 90 * MIB),
}

# Wall time from the request to the finished world, plates deferred, on the
# reference machine. Each band runs from 0.8x the quickest one-build run to
# 1.25x the slowest finish, progressive (B4) refining included, which is when
# Create's default Quick and Full builds are done, on 15-second steps.
BASE_DURATION_SECONDS = {
    "sketch": (15, 45),
    "quick": (45, 180),
    "full": (135, 330),
}
# The earlier reference machine with the NumPy transport solver (22 November
# 2026; not timed again).
BASE_DURATION_SECONDS_WITHOUT_KERNEL = {
    "sketch": (15, 30),
    "quick": (30, 90),
    "full": (255, 495),
}

# The bands above are for the three committed grids. "Fit to my memory" builds
# a finer one (2880 x 1440), which quoted a Full world's time and size. From
# Quick to Full, four times the cells took 1.8-3 times as long and saved
# 2.3-2.7 times as much; a 2880 x 1440 build took about 500 s on the reference
# machine, inside the 0.7-power band.
FINER_GRID_POWER = 0.7

# The plate stage of the Full starter with all publication plates: 814.3 s in
# all on the earlier reference machine on 22 November, of which the plates
# took 731.9 s. The band is that machine's whole-job band less its Full band
# then (660-1260 s less 60-120 s). Fewer sheets or a Draft finish scale it.
PUBLICATION_PLATE_SECONDS = (600, 1140)


# The 20 November reference builds of seed 20260914 used one explicit
# one-season run and three automatically admitted four-season runs per tier.
# Take the larger of peak RSS and physical footprint, then round up to MiB.
# Full's one-season peak was higher than any of its four-season peaks, so
# both Full columns use that conservative bound. Atlas plates receive a
# separate memory budget when they draw.
MEASURED_PEAK_BYTES = (
    # cells, one season at a time, MEASURED_SEASONS at once
    (360 * 180, 1300 * MIB, 1378 * MIB),    # Sketch
    (720 * 360, 2153 * MIB, 2391 * MIB),    # Quick
    (1440 * 720, 5265 * MIB, 5265 * MIB),  # Full
    # 2880 x 1440, measured on the Linux reference laptop (Intel Core Ultra 9 275HX, 24 cores,
    # 30 GB) on 10 December 2026 with the compiled transport kernel, the
    # starter brief and seed 20260914, in two complete builds by
    # scripts/benchmark_generation.py (child peak RSS, imports included):
    #   one season at a time (--climate-workers 1): 18,043 MiB, at "Visual
    #     styles and vector exports" (Final terrain 13,482; Climate lower);
    #   four at once (--climate-workers 4): 16,912 MiB, at "Final terrain"
    #     (Climate 14,302; Visual styles 16,458).
    # As for Full, the one-season peak is higher than the four-season one, so
    # both columns use it. The peak comes after the simulation, which a build
    # stopped after the climate stage does not see. Reproduce with:
    #   python -m scripts.benchmark_generation --output /var/tmp/fit2880 \
    #     --tier full --grid 2880x1440 --seed 20260914 --climate-workers 1
    # The row is the largest measured grid; fit_grid stops there rather than
    # extrapolate an unmeasured grid.
    (2880 * 1440, 18043 * MIB, 18043 * MIB),
)
MEASURED_SEASONS = 4
# Headroom over the measurement for other seeds, presets and imported terrain.
PEAK_MEMORY_MARGIN = 1.15

# Fit to my memory follows the committed tiers' own doubling step, up from
# Sketch's 360 x 180. A finer grid than Real Earth's 0.25-degree foundation
# (1440 x 720) resamples it rather than adding measured ground.
FIT_GRID_BASE = (360, 180)
FIT_GRID_STEP = 2
REAL_EARTH_SOURCE_GRID = (1440, 720)


def _measured_peak(cells: int, column: int) -> float:
    """One column of MEASURED_PEAK_BYTES at ``cells``: a straight line between
    the measured grids, and the last measured slope past the largest one."""
    points = [(row[0], row[column]) for row in MEASURED_PEAK_BYTES]
    if cells <= points[0][0]:
        (c0, b0), (c1, b1) = points[0], points[1]
    else:
        pairs = list(zip(points, points[1:]))
        (c0, b0), (c1, b1) = next(((a, b) for a, b in pairs if cells <= b[0]), pairs[-1])
    return max(points[0][1] * 0.8, b0 + (b1 - b0) * (cells - c0) / (c1 - c0))


def memory_estimate(cfg: Any, *, workers: Optional[int] = None) -> Dict[str, Any]:
    """The simulation's peak memory for this grid, against the machine now.

    Interpolated in grid cells between the measured grids, and extended along
    the last measured slope for a grid larger than the largest measured one.
    The seasons a run on
    this machine would solve side by side now (``workers``, decided here when
    not given) move it in a straight line from the one-season peak to the
    four-season bound. The allowance used by ``workers_for`` budgets each
    climate worker's buffers. This estimate covers the whole build, with
    plate memory planned separately. Both transport paths hold the same
    flows and use this estimate.
    """
    cells = max(1, int(getattr(cfg, "width", 0)) * int(getattr(cfg, "height", 0)))
    serial = _measured_peak(cells, 1) * PEAK_MEMORY_MARGIN
    together = _measured_peak(cells, 2) * PEAK_MEMORY_MARGIN
    from .generation_performance import workers_for
    try:
        from world.read_caches import room_for_work
        available, total = room_for_work()
    except Exception:  # noqa: BLE001 - platform readers are best-effort by design
        available, total = 0, 0
    if workers is None:
        workers = workers_for(cfg, memory={"estimate_bytes": int(serial),
                                           "available_bytes": available,
                                           "total_bytes": total})
    workers = max(1, int(workers))
    share = (workers - 1) / (MEASURED_SEASONS - 1)
    estimate = int(serial + (together - serial) * share)
    fits = (estimate <= available) if total and available else None
    return {
        "climate_workers": workers,
        "estimate_bytes": estimate,
        "estimate_text": Text("about {size}", size=_format_bytes(estimate)),
        "available_bytes": int(available),
        "total_bytes": int(total),
        "available_text": (Text("{free} free of {total}", free=_format_bytes(available),
                                total=_format_bytes(total))
                           if total else Text("Unavailable")),
        "fits": fits,
        "source": Text("the build's measured peak for this grid, with 15% headroom; "
                       "plates are sized to the memory free when each is drawn"),
    }


def fit_budget_default_bytes() -> int:
    """The memory free now, clamped to the machine's total, or 0 if unread.

    Create's Fit to my memory budget starts from the same probe
    :func:`memory_estimate` uses, so the default is the memory the machine
    could give this build now rather than a remembered figure.
    """
    try:
        from .read_caches import room_for_work
        available, total = room_for_work()
    except Exception:  # noqa: BLE001 - best-effort platform reader
        return 0
    if total:
        return max(0, min(int(available), int(total)))
    return max(0, int(available))


def fit_grid(cfg: Any, *, budget_bytes: int,
             memory_profile: str = "standard",
             source_kind: str = "procedural") -> Dict[str, Any]:
    """The finest 2:1 globe grid whose estimated peak fits the budget.

    The grid walks the same doubling step as the committed tiers, from
    Sketch's 360 x 180 upward. Each candidate is measured with
    :func:`memory_estimate`, so the 15% headroom is already inside the
    figure. The coarsest grid is always kept: a budget too small for it is
    reported plainly rather than shrinking the world below Sketch.

    The budget is clamped to the machine's total memory. ``source_kind``
    names a Real Earth foundation, whose 0.25-degree source cannot add
    detail above 1440 x 720; ``resampled`` says so for the preflight.

    The search stops at the largest grid measured in
    :data:`MEASURED_PEAK_BYTES`. Past it the peak would be an extrapolation,
    and this choice promises a measured figure.
    """
    from .generation_quality import tier_for_grid
    from .low_memory import PROFILE, normalize

    total = available = 0
    try:
        from .read_caches import room_for_work
        available, total = room_for_work()
    except Exception:  # noqa: BLE001 - the platform reader is best-effort
        pass
    requested = max(0, int(budget_bytes or 0))
    budget = min(requested, int(total)) if total else requested
    serial = normalize(memory_profile) == PROFILE
    largest_measured = max(row[0] for row in MEASURED_PEAK_BYTES)
    width, height = FIT_GRID_BASE
    chosen = None
    coarsest = None
    while True:
        candidate = replace(cfg, width=width, height=height)
        memory = memory_estimate(candidate, workers=1 if serial else None)
        row = {
            "width": width,
            "height": height,
            "cells": width * height,
            "cell_km": (2 * math.pi * float(getattr(cfg, "radius_km", 6371.0))
                        / width),
            "estimate_bytes": int(memory["estimate_bytes"]),
            "base_tier": tier_for_grid(width),
            "too_small": False,
            "resampled": (str(source_kind) in ("real_earth", "observed_earth")
                          and width > REAL_EARTH_SOURCE_GRID[0]),
            "budget_bytes": budget,
            "requested_bytes": requested,
            "available_bytes": int(available),
            "total_bytes": int(total),
        }
        if coarsest is None:
            coarsest = row
        if budget <= 0:
            break
        if row["estimate_bytes"] > budget:
            break
        chosen = row
        if width * height >= largest_measured:
            break
        width *= FIT_GRID_STEP
        height *= FIT_GRID_STEP
    if chosen is None:
        chosen = dict(coarsest or {})
        chosen["too_small"] = True
    chosen = dict(chosen)
    chosen["too_small"] = bool(chosen.get("too_small")) or budget <= 0
    return chosen


def tier_estimate_bytes(tier: str, memory_profile: str = "standard") -> int:
    """The simulation peak a new world at ``tier`` declares when it starts.

    The job log and its memory row compare this with the memory free at the
    time. Only Low memory builds used to declare one, so every other build,
    rebuild and update logged "peak memory could not be estimated".
    """
    from .config import CONFIG
    from .generation_quality import TIER_MINIMUMS, normalise_tier
    from .low_memory import PROFILE, normalize, resolve
    cfg, _adjustments = resolve(
        replace(CONFIG, **TIER_MINIMUMS[normalise_tier(tier)]), memory_profile)
    serial = normalize(memory_profile) == PROFILE
    return int(memory_estimate(cfg, workers=1 if serial else None)["estimate_bytes"])


def saved_world_estimate_bytes(world_dir: os.PathLike[str] | str,
                               tier: Optional[str] = None) -> Optional[int]:
    """The simulation peak for re-simulating a saved world.

    Measured on the world's own grid, or on a finer tier's grid for a
    resolution upgrade, with the climate seasons this machine would solve
    side by side now. None when the world records no
    readable configuration, which the log still says in words.
    """
    import json
    from .config import load_saved_config
    try:
        with open(os.path.join(world_dir, "world_config.json"),
                  encoding="utf-8") as handle:
            cfg, _report = load_saved_config(json.load(handle))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if tier is not None:
        from .generation_quality import TIER_MINIMUMS, normalise_tier
        grid = TIER_MINIMUMS[normalise_tier(tier)]
        cfg = replace(cfg, width=grid["width"], height=grid["height"])
    return int(memory_estimate(cfg)["estimate_bytes"])


#: What Studio offers when a new world does not fit, by the size chosen.
_BUILD_ANYWAY = {"sketch": Text("Build Sketch anyway"), "quick": Text("Build Quick anyway"),
                 "full": Text("Build Full anyway")}
_SMALLER_SIZES = {"full": ("quick", "sketch"), "quick": ("sketch",), "sketch": ()}
_BUILD_INSTEAD = {"sketch": Text("Build Sketch instead"), "quick": Text("Build Quick instead")}


def new_world_shortfall(peak_bytes: int, *, tier: str,
                        resizable: bool = True) -> Optional[Dict[str, Any]]:
    """What to ask before a new world that needs more memory than is free.

    None when it fits, or when this computer's memory cannot be read. The
    offer is the largest smaller size that fits now. ``possible`` is false
    when the measured peak, without its headroom, is more than the computer
    has at all: that build is never started.
    """
    try:
        from .read_caches import room_for_work
        available, total = room_for_work()
    except Exception:  # noqa: BLE001 - the platform reader is best-effort
        return None
    if not peak_bytes or not available or not total or peak_bytes <= available:
        return None
    offer = next((name for name in (_SMALLER_SIZES.get(tier, ()) if resizable else ())
                  if tier_estimate_bytes(name) <= available), None)
    possible = peak_bytes / PEAK_MEMORY_MARGIN <= total
    needs = {"memory": _format_bytes(peak_bytes), "free": _format_bytes(available),
             "total": _format_bytes(total)}
    text = (Text("This build needs about {memory} of memory at its peak, and {free} of {total} is free "
                 "now. It could slow this computer badly, or stop before it finishes. Closing other "
                 "apps frees memory.", **needs) if possible else
            Text("This build needs about {memory} of memory at its peak, and this computer has {total} "
                 "in all, so it cannot finish here.", **needs))
    return {"peak_bytes": int(peak_bytes), "available_bytes": int(available),
            "total_bytes": int(total), "possible": possible, "text": text,
            "offer": offer, "offer_label": _BUILD_INSTEAD.get(offer),
            "anyway_label": _BUILD_ANYWAY.get(tier) if possible else None}


def _machine_parts() -> Dict[str, Any]:
    """This machine's system and architecture, as a sentence names them."""
    return {"system": platform.system() or Text("this operating system"),
            "architecture": platform.machine() or Text("unknown architecture")}


def machine_label() -> str:
    """A presentation-safe identity for machine-local measurements."""
    return Text("this machine ({system} {architecture})", **_machine_parts())


def normalise_atlas_options(options: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    raw = options if isinstance(options, Mapping) else {}
    from world.atlas_edition import normalise_edition
    from world.plates import normalise_label_output, normalise_world_format
    from world.lake_display import normalise_lake_display_profile
    density = raw.get('village_label_density')
    profile = raw.get('label_profile')
    if not profile and density is not None:
        profile = 'quiet' if float(density) <= .3 else 'reference' if float(density) >= .8 else 'balanced'
    return {
        "edition": normalise_edition(raw.get("edition")),
        "quality": "draft" if raw.get("quality") == "draft" else "publication",
        "include_world": bool(raw.get("include_world", True)),
        "include_continents": bool(raw.get("include_continents", True)),
        "include_regions": bool(raw.get("include_regions", True)),
        "world_format": normalise_world_format(raw.get("world_format")),
        "label_output": normalise_label_output(raw.get("label_output")),
        "lake_profile": normalise_lake_display_profile(raw.get('lake_profile', 'balanced')),
        "label_profile": str(profile or 'balanced'),
    }


def sheet_types(options: Mapping[str, Any]) -> list[str]:
    rows = []
    if options.get("include_world"):
        rows.append("world")
    if options.get("include_continents"):
        rows.append("continents")
    if options.get("include_regions"):
        rows.append("regions")
    return rows


def render_bundles(atlas: bool) -> list[Dict[str, str]]:
    rows = [
        {"id": "maps", "name": Text("data maps")},
        {"id": "vectors", "name": Text("vector sheet")},
        {"id": "record", "name": Text("dossier + numerical record")},
        {"id": "writing", "name": Text("lore + Obsidian vault")},
    ]
    if atlas:
        rows.append({"id": "atlas", "name": Text("illustrated atlas plates")})
    return rows


def selected_shape(cfg: Any, *, tier: str, atlas: bool,
                   atlas_options: Optional[Mapping[str, Any]] = None,
                   atlas_source: Optional[bool] = None,
                   climate_workers: int = 1, memory_profile: str = 'standard',
                   source_kind: str = 'procedural', morphology: str = '') -> Dict[str, Any]:
    from .build_history import workload
    options = normalise_atlas_options(atlas_options)
    types = sheet_types(options) if atlas else []
    counts = {
        "world": (2 if options["world_format"] == "both" else 1)
                 if atlas and options["include_world"] else 0,
        "continents": (int(getattr(cfg, "plate_max_continents", 0))
                       if atlas and options["include_continents"] else 0),
        "regions": (int(getattr(cfg, "plate_max_regions", 0))
                    if atlas and options["include_regions"] else 0),
    }
    plate_max = sum(counts.values())
    variant_count = 2 if options["label_output"] == "both" else 1
    output_max = plate_max * variant_count
    sheets = []
    if counts["world"]:
        sheets.append(Text("2 world formats") if counts["world"] == 2 else Text("1 world"))
    if counts["continents"]:
        sheets.append(Text("up to {count} continents", count=counts['continents']))
    if counts["regions"]:
        sheets.append(Text("up to {count} regions", count=counts['regions']))
    bundles = render_bundles(atlas)
    supersample = int(getattr(cfg, "atlas_supersample", 1)) if atlas else 0
    return {
        "workload": workload(cfg, memory_profile=memory_profile, source_kind=source_kind),
        "morphology": _shape_name(morphology or _morphology_name(cfg), source_kind),
        "tier": tier,
        "grid": {
            "width": int(getattr(cfg, "width", 0)),
            "height": int(getattr(cfg, "height", 0)),
            "text": Text("{width}×{height} grid", width=int(getattr(cfg, 'width', 0)),
                         height=int(getattr(cfg, 'height', 0))),
        },
        "atlas": bool(atlas),
        # Seasons solved at once: a run at four is not timed like one at one.
        "climate_workers": max(1, int(climate_workers)),
        "samples_per_year": int(getattr(cfg, 'climate_samples_per_year', 4)),
        "city_maps": bool(getattr(cfg, 'generate_city_maps', True)),
        # A non-atlas run still saves the source that lets plates be drawn
        # later without re-simulating, and that file is about a quarter of a
        # Quick world. It is a cost lever, so the shape has to carry it or the
        # storage estimate compares runs that write it against runs that do
        # not — which is exactly how it under-predicted by 11%.
        "atlas_source": True if atlas_source is None else bool(atlas_source),
        "quality": options["quality"] if atlas else "none",
        "label_output": options["label_output"] if atlas else "none",
        # The bound book asked for with the plates; it binds after the build
        # and is not in a build's recorded time or size (see `edition_cost`).
        "edition": options["edition"] if atlas else "none",
        "supersample": supersample,
        "sheet_types": types,
        "plate_count": {
            "maximum": plate_max,
            "by_type": counts,
            "text": (Text("No plates in this run") if not atlas else
                     Text("{sheets} · {count} selected maximum",
                          sheets=Joined(sheets, ", "), count=plate_max)),
            "note": (Text("The exact count is known after the generated landmasses "
                          "and inhabited regions can be framed.") if atlas else ""),
        },
        "output_count": {
            "maximum": output_max,
            "variants_per_plate": variant_count if atlas else 0,
            "text": (Text("No illustrated PNGs in this run") if not atlas else
                     Text("up to {count} illustrated PNGs", count=output_max)
                     if output_max != 1 else
                     Text("up to {count} illustrated PNG", count=output_max)),
        },
        "bundles": bundles,
        "bundle_ids": [row["id"] for row in bundles],
        "bundle_count": len(bundles),
        "bundle_text": Text("{count} output bundles", count=len(bundles)),
    }


def _shape_name(name: Any, source_kind: str) -> Any:
    """The land shape a run is quoted for, with how its layout was given.

    An imported map is the land shape: naming the recipe's land shape beside
    it read as though both were built.
    """
    if source_kind == 'imported':
        return Text("Your imported map")
    if source_kind == 'drawn':
        return Text("{shape} · drawn tectonics", shape=name)
    if source_kind == 'authored':
        return Text("{shape} · authored layout", shape=name)
    return name


def _morphology_name(cfg: Any) -> str:
    from .presets import PRESETS, GEOGRAPHY_FAMILY
    for entry in PRESETS.values():
        if entry.get('family') == GEOGRAPHY_FAMILY and entry.get('config') and all(
                getattr(cfg, key, None) == value for key, value in entry['config'].items()):
            return entry['name']
    from .config import CONFIG
    return Text('Custom land shape') if any(getattr(cfg, key, None) != getattr(CONFIG, key) for key in
        ('n_assemblies', 'n_cratons', 'craton_radius_km', 'coast_raggedness', 'land_break_m')) else Text('Balanced Earth-like')


def _same_timing_work(row: Mapping[str, Any], shape: Mapping[str, Any]) -> bool:
    if not isinstance(row, Mapping):
        return False
    if any(type(row.get(key)) is not int for key in ('width', 'height', 'climate_workers', 'samples_per_year')):
        return False
    if any(type(row.get(key)) is not bool for key in ('atlas', 'atlas_source', 'city_maps')):
        return False
    recorded, requested = row.get('workload'), shape.get('workload')
    return (isinstance(recorded, Mapping) and isinstance(requested, Mapping)
            and recorded.get('eligible') is True and requested.get('eligible') is True
            and recorded == requested
            and row.get('samples_per_year') == shape['samples_per_year']
            and _same_history_shape(row, shape))


def _same_history_shape(row: Mapping[str, Any], shape: Mapping[str, Any]) -> bool:
    if not isinstance(row, Mapping):
        return False
    try:
        return _history_shape_matches(row, shape)
    except (ValueError, TypeError, OverflowError, KeyError):
        return False


def _history_shape_matches(row: Mapping[str, Any], shape: Mapping[str, Any]) -> bool:
    if (int(row.get('climate_workers', 1)) != int(shape.get('climate_workers', 1))
            or bool(row.get('city_maps', True)) != bool(shape.get('city_maps', True))):
        return False
    grid = shape["grid"]
    if int(row.get("width") or 0) != int(grid["width"]):
        return False
    if int(row.get("height") or 0) != int(grid["height"]):
        return False
    if bool(row.get("atlas")) != bool(shape["atlas"]):
        return False
    if bool(row.get("atlas_source")) != bool(shape.get("atlas_source")):
        # Rows written before this was recorded cannot say either way, so they
        # are not evidence about a run whose size depends on it.
        return False
    if not shape["atlas"]:
        return True

    # CartoVox rows written before build-history schema 2 do not identify their
    # finish, supersampling, or selected sheets.  They may be tiny test plates,
    # and are therefore evidence of nothing about a publication batch.
    required = ("atlas_quality", "atlas_supersample", "sheet_types",
                "label_output")
    if any(key not in row for key in required):
        return False
    requested = int(row.get("requested_plate_count") or 0)
    completed = int(row.get("completed_plate_count") or 0)
    if requested and completed < requested:
        # Stop-after-this-plate and memory-deferred batches are useful work,
        # but their elapsed time is not evidence about finishing the batch.
        return False
    return (
        str(row.get("atlas_quality")) == str(shape["quality"])
        and str(row.get("label_output")) == str(shape["label_output"])
        and int(row.get("atlas_supersample") or 0) == int(shape["supersample"])
        and sorted(str(value) for value in (row.get("sheet_types") or []))
        == sorted(str(value) for value in shape["sheet_types"])
        and (not row.get("render_bundles")
             or sorted(str(value) for value in row["render_bundles"])
             == sorted(str(value) for value in shape["bundle_ids"]))
    )


def _rounded_duration_range(low: float, high: float) -> list[int]:
    low = max(1.0, float(low))
    high = max(low, float(high))
    quantum = 15 if high < 10 * 60 else 60
    # A low edge under one step goes to the nearest 5 s, not to "1 sec": a
    # Sketch rebuild of about 18 s read "1 sec–30 sec".
    floor = int(math.floor(low / quantum) * quantum)
    if floor < 1:
        floor = max(5, int(5 * round(low / 5)))
    return [
        max(1, floor),
        max(1, int(math.ceil(high / quantum) * quantum)),
    ]


def _half_up(value: float) -> int:
    # round() goes to the even neighbour, so 4.5 minutes read "4 min" and the
    # Full band 150-270 s read "2 min-4 min" around a quoted 3 minutes.
    return int(math.floor(value + 0.5))


def _duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return Text("{count} sec", count=_half_up(seconds))
    minutes = seconds / 60.0
    if minutes < 60:
        return Text("{count} min", count=_half_up(minutes))
    return Text("{count} hr", count=Figure(_half_up(minutes / 6.0) / 10, ".1f"))


def _range_text(values: Sequence[int], formatter) -> str:
    return Text("{low}–{high}", low=formatter(values[0]), high=formatter(values[1]))


def _reference_plate_work(cfg: Any, shape: Mapping[str, Any]) -> float:
    """Selected atlas work relative to the standard twelve-sheet batch.

    Delivered pixels approximate each crop; supersampling scales renderer work
    quadratically.  This is used only for the labelled reference fallback, not
    to transform timings from another local shape.
    """
    if not shape["atlas"]:
        return 0.0
    counts = shape["plate_count"]["by_type"]

    def pixels(width: int, aspect: float, count: int) -> float:
        return float(width) * float(width) * aspect * max(0, count)

    selected = (
        pixels(int(getattr(cfg, "plate_width_world", 4800)), .55, counts["world"])
        + pixels(int(getattr(cfg, "plate_width_continent", 4200)), .75,
                 counts["continents"])
        + pixels(int(getattr(cfg, "plate_width_region", 3600)), .75,
                 counts["regions"])
    ) * max(1, int(shape["supersample"])) ** 2
    standard = (
        pixels(4800, .55, 1)
        + pixels(4200, .75, 5)
        + pixels(3600, .75, 6)
    ) * 3 ** 2
    return max(0.0, selected / standard) if standard else 0.0


def _finer_grid_factor(shape: Mapping[str, Any]) -> float:
    """How far a grid finer than its tier's own raises the reference bands."""
    from .generation_quality import TIER_MINIMUMS
    tier = TIER_MINIMUMS[shape["tier"]]
    grid = shape["grid"]
    cells = int(grid["width"]) * int(grid["height"])
    committed = int(tier["width"]) * int(tier["height"])
    return max(1.0, cells / committed) ** FINER_GRID_POWER


def time_estimate(history: Optional[Sequence[Mapping[str, Any]]], *, cfg: Any,
                  shape: Mapping[str, Any], samples_per_year: int = 4) -> Dict[str, Any]:
    rows = [row for row in (history or [])
            if isinstance(row, Mapping) and type(row.get("seconds")) in (int, float)
            and float(row["seconds"]) > 0
            and math.isfinite(float(row['seconds']))
            and _same_timing_work(row, shape)]
    if rows:
        seconds = sorted(float(row["seconds"]) for row in rows)
        if len(seconds) == 1:
            # A single observed value is a measurement, not a promise.  The
            # asymmetric band allows ordinary load and thermal variance.
            duration_range = _rounded_duration_range(
                seconds[0] * .75, seconds[0] * 1.5)
        else:
            duration_range = _rounded_duration_range(
                seconds[0] * .9, seconds[-1] * 1.1)
        text = _range_text(duration_range, _duration)
        values = {"morphology": shape['morphology'], "time": text, **_machine_parts()}
        if len(seconds) == 1:
            said = Text("{morphology}: {time}, based on one finished build of this shape on "
                        "this machine ({system} {architecture}) with this generator and "
                        "settings.", **values)
            note = Text("{morphology} · one finished build of this shape with matching "
                        "settings on this machine.", morphology=shape['morphology'])
        else:
            said = Text("{morphology}: {time}, based on {count} finished builds of this shape "
                        "on this machine ({system} {architecture}) with this generator and "
                        "settings.", count=len(seconds), **values)
            note = Text("{morphology} · {count} finished builds of this shape with matching "
                        "settings on this machine.", morphology=shape['morphology'],
                        count=len(seconds))
        return {
            "known": True,
            "source": "local_history",
            "range_seconds": duration_range,
            "range_text": text,
            "text": said,
            "note": note,
            "samples": len(seconds),
            "reference_machine": machine_label(),
            "same_sampling": True,
        }

    from .transport_kernel import available as kernel_available
    kernel = kernel_available()
    base = (BASE_DURATION_SECONDS if kernel
            else BASE_DURATION_SECONDS_WITHOUT_KERNEL)[shape["tier"]]
    finer = _finer_grid_factor(shape)
    base = (base[0] * finer, base[1] * finer)
    if shape["atlas"]:
        work = _reference_plate_work(cfg, shape)
        # The standard publication set's plate stage, scaled by the selected
        # delivered pixels and supersampling, on top of the simulation.
        duration_range = _rounded_duration_range(
            base[0] + PUBLICATION_PLATE_SECONDS[0] * work,
            base[1] + PUBLICATION_PLATE_SECONDS[1] * work,
        )
    else:
        duration_range = _rounded_duration_range(*base)
    text = _range_text(duration_range, _duration)
    machine, measured = ((REFERENCE_MACHINE, REFERENCE_MEASURED) if kernel
                         else (EARLIER_REFERENCE_MACHINE, EARLIER_REFERENCE_MEASURED))
    return {
        "known": False,
        "source": "reference",
        "range_seconds": None,
        "range_text": Text("Not measured"),
        "reference_range_seconds": duration_range,
        "reference_range_text": text,
        "text": Joined([
            Text("{morphology}: no matching finished build has been timed on this machine "
                 "with the current generator and settings. Reference: {time}.",
                 morphology=shape['morphology'], time=text),
            reference_note(), *few_cores_note()]),
        "note": Joined([
            Text("{morphology} · no matching timing for this generator and settings yet.",
                 morphology=shape['morphology']),
            *([Text("Imported, drawn or saved-world inputs are excluded from procedural "
                    "timings.")] if not shape['workload']['eligible'] else []),
            Text("Reference {time}, from builds on an {machine} on {measured}; this is not a "
                 "prediction for this recipe or machine.", time=text,
                 machine=machine, measured=measured),
            *([Text("Its plate stage was timed on an {machine} on {measured}.",
                    machine=EARLIER_REFERENCE_MACHINE, measured=EARLIER_REFERENCE_MEASURED)]
              if shape["atlas"] and kernel else []),
            *few_cores_note()]),
        "samples": 0,
        "reference_machine": machine,
        "same_sampling": False,
    }


def _plate_output_pixels(cfg: Any, shape: Mapping[str, Any]) -> float:
    if not shape["atlas"]:
        return 0.0
    counts = shape["plate_count"]["by_type"]
    authored_pixels = (
        int(getattr(cfg, "plate_width_world", 4800)) ** 2 * .55 * counts["world"]
        + int(getattr(cfg, "plate_width_continent", 4200)) ** 2 * .75
        * counts["continents"]
        + int(getattr(cfg, "plate_width_region", 3600)) ** 2 * .75
        * counts["regions"]
    )
    variants = 2 if shape.get("label_output") == "both" else 1
    return authored_pixels * variants


def edition_cost(cfg: Any, shape: Mapping[str, Any]) -> Dict[str, Any]:
    """What binding the Atlas Edition adds after the build, as ranges.

    Recorded build times and sizes end when the world is saved, before the
    book is bound, so this is stated on its own rather than folded into a
    range measured from builds that did not bind one.
    """
    from world.atlas_edition import estimate
    if not shape.get("atlas"):
        return estimate(pixels=0, edition="none", label_output="both")
    variants = 2 if shape.get("label_output") == "both" else 1
    one_lettering = _plate_output_pixels(cfg, shape) / variants
    cost = estimate(pixels=one_lettering,
                    plate_bytes=[int(one_lettering * .6), int(one_lettering * 2.0)],
                    edition=shape.get("edition") or "none",
                    label_output=shape.get("label_output"))
    if cost["books"]:
        low, high = cost["range_seconds"]
        # Seconds, not the build's quarter-minute steps: a 13-second
        # binding rounded to 15-second quanta read as "1 sec".
        seconds = (Text("{low}–{high} sec", low=low, high=high) if high < 90
                   else _range_text([low, high], _duration))
        cost["time_text"] = seconds
        cost["range_text"] = Text("{time}, {size}", time=seconds,
                                  size=_range_text(cost['range_bytes'], _format_bytes))
        verb = "add" if cost["books"] == 2 else "adds"
        cost["text"] = f"The {cost['text']} {verb} {cost['range_text']} after the plates."
    return cost


def _format_bytes(value: float) -> Joined:
    """A size as the page says it: "14.1 GiB" in English, "14,1 GiB" in
    German. A Joined of a Figure and its unit, so the reader's decimal mark
    reaches every sentence and field that quotes it."""
    value = max(0.0, float(value))
    if value >= GIB:
        return Joined([Figure(value / GIB, ".1f"), "GiB"])
    if value >= MIB:
        return Joined([Figure(round(value / MIB), "d"), "MiB"])
    return Joined([Figure(round(value / 1024), "d"), "KiB"])


def disk_space(path: Optional[os.PathLike[str] | str] = None) -> Dict[str, Any]:
    """Free space for a CartoVox-owned path, or an unavailable record."""
    try:
        probe = Path(path) if path is not None else Path.cwd()
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        usage = shutil.disk_usage(probe)
        return {
            "available": True,
            "free_bytes": int(usage.free),
            "total_bytes": int(usage.total),
            "free_text": _format_bytes(usage.free),
            "total_text": _format_bytes(usage.total),
        }
    except (OSError, ValueError, TypeError):
        return {
            "available": False,
            "free_bytes": None,
            "total_bytes": None,
            "free_text": Text("Unavailable"),
            "total_text": Text("Unavailable"),
        }


def library_location(path: Optional[os.PathLike[str] | str] = None) -> str:
    """The World Library folder as an author reads it: home shortened to ~."""
    if path is None:
        return ""
    text = os.path.abspath(os.fspath(path))
    home = os.path.expanduser("~")
    if home and home != "~" and (text == home or text.startswith(home + os.sep)):
        text = "~" + text[len(home):]
    return text


def storage_estimate(history: Optional[Sequence[Mapping[str, Any]]], *, cfg: Any,
                     shape: Mapping[str, Any], storage_path=None) -> Dict[str, Any]:
    matching = [int(row["output_bytes"]) for row in (history or [])
                if isinstance(row, Mapping) and type(row.get("output_bytes")) in (int, float)
                and math.isfinite(row['output_bytes'])
                and int(row["output_bytes"]) > 0
                and _same_history_shape(row, shape)]
    if matching:
        matching.sort()
        if len(matching) == 1:
            low, high = matching[0] * .9, matching[0] * 1.15
        else:
            low, high = matching[0] * .95, matching[-1] * 1.05
        source = (Text("{count} saved output of this shape on this machine "
                       "({system} {architecture})", count=len(matching), **_machine_parts())
                  if len(matching) == 1 else
                  Text("{count} saved outputs of this shape on this machine "
                       "({system} {architecture})", count=len(matching), **_machine_parts()))
    else:
        low, high = (FLAT_OUTPUT_BYTES.get(shape["tier"]) if getattr(cfg, "world_shape", "globe") == "flat"
                     else None) or BASE_OUTPUT_BYTES[shape["tier"]]
        finer = _finer_grid_factor(shape)
        low, high = low * finer, high * finer
        pixels = _plate_output_pixels(cfg, shape)
        # Illustrated sheets measured in this renderer usually land well below
        # raw RGBA.  The wide 0.45--1.5 byte/pixel band covers sparse parchment
        # and dense labels without pretending the generated crop is known: the
        # 0.6--2.0 measured for PNG, times the 0.71--0.76 lossless WebP keeps
        # of it (world/sheet_files.py, measured on a Full world, October 2026).
        low += pixels * .45
        high += pixels * 1.5
        source = Text("CartoVox reference output sizes plus the delivered pixels of "
                      "the selected plate ceiling")
    values = [int(low), int(max(low, high))]
    space = disk_space(storage_path)
    return {
        # Where the saved world will live, for the build step to name.
        "location": library_location(storage_path),
        "range_bytes": values,
        "range_text": _range_text(values, _format_bytes),
        "text": Text("{size} expected", size=_range_text(values, _format_bytes)),
        "source": source,
        "samples": len(matching),
        "free": space,
        "warning_threshold_bytes": STORAGE_WARNING_BYTES,
        "warning_threshold_text": _format_bytes(STORAGE_WARNING_BYTES),
        "reserve_bytes": FREE_SPACE_RESERVE_BYTES,
    }


def preflight(*, cfg: Any, tier: str = "full", atlas: bool = False,
              atlas_options: Optional[Mapping[str, Any]] = None,
              overrides: Optional[Mapping[str, Any]] = None,
              history: Optional[Sequence[Mapping[str, Any]]] = None,
              samples_per_year: int = 4, storage_path=None,
              width: int = 0, height: int = 0,
              atlas_source: Optional[bool] = None,
              memory_profile: str = 'standard', source_kind: str = 'procedural',
              morphology: str = '', fit_budget_bytes: Optional[int] = None,
              ) -> Dict[str, Any]:
    from world.config import apply_dict_overrides
    from world.generation_quality import apply_atlas_finish, enforce_studio_quality
    from world.low_memory import PROFILE, normalize, resolve, validate_run, offer
    from world.generation_performance import describe as describe_performance
    memory_profile = normalize(memory_profile)
    serial = memory_profile == PROFILE
    validate_run(memory_profile, tier=tier, atlas=atlas)

    effective_cfg = cfg
    try:
        effective_cfg = apply_dict_overrides(cfg, dict(overrides or {}))
    except (KeyError, TypeError, ValueError):
        # A malformed direct caller still gets a preset preflight rather than
        # losing Create's setup surface.  The HTTP endpoint validates its body.
        effective_cfg = cfg
    fit = None
    if fit_budget_bytes is not None and not atlas:
        fit = fit_grid(effective_cfg, budget_bytes=fit_budget_bytes,
                       memory_profile=memory_profile, source_kind=source_kind)
        tier = fit["base_tier"]
        effective_cfg, _adjustments = enforce_studio_quality(
            effective_cfg, tier=tier)
        effective_cfg = replace(
            effective_cfg, width=fit["width"], height=fit["height"])
    else:
        effective_cfg, _adjustments = enforce_studio_quality(
            effective_cfg, tier=tier)
        if width and height:
            effective_cfg = replace(
                effective_cfg, width=int(width), height=int(height))
    effective_cfg, _memory_adjustments = resolve(effective_cfg, memory_profile)
    if isinstance((atlas_options or {}).get('city_maps'), bool):
        effective_cfg = replace(effective_cfg, generate_city_maps=atlas_options['city_maps'])
    samples_per_year = effective_cfg.climate_samples_per_year
    # These renderer policies are applied by the actual Studio generation too.
    effective_cfg = replace(effective_cfg, lake_display_profile=normalise_atlas_options(atlas_options)['lake_profile'])
    if atlas:
        effective_cfg = replace(effective_cfg, atlas_label_profile=normalise_atlas_options(atlas_options)['label_profile'])
        if (atlas_options or {}).get('village_label_density') is not None:
            effective_cfg = replace(effective_cfg, atlas_village_label_density=max(0., min(1., float(atlas_options['village_label_density']))))
        effective_cfg = apply_atlas_finish(
            effective_cfg,
            normalise_atlas_options(atlas_options)["quality"],
        )

    # How many climate seasons this run would solve at once, decided as the
    # run itself decides it: from the memory spare on this machine now.
    memory = memory_estimate(effective_cfg, workers=1 if serial else None)
    if fit is not None:
        # The chosen grid's estimate is the figure the choice was made on;
        # keep the preflight and the history entry saying the same number.
        fit["estimate_bytes"] = int(memory["estimate_bytes"])
    shape = selected_shape(effective_cfg, tier=tier, atlas=atlas,
                           atlas_options=atlas_options,
                           atlas_source=atlas_source,
                           climate_workers=memory["climate_workers"], memory_profile=memory_profile,
                           source_kind=source_kind, morphology=morphology)
    timing = time_estimate(history, cfg=effective_cfg, shape=shape,
                           samples_per_year=samples_per_year)
    storage = storage_estimate(history, cfg=effective_cfg, shape=shape,
                               storage_path=storage_path)
    warnings = []
    if (shape["atlas"] and shape["quality"] == "publication"
            and (timing.get('range_seconds') or timing['reference_range_seconds'])[1] > LONG_PUBLICATION_SECONDS):
        warnings.append({
            "id": "long-publication",
            "title": Text("Long publication batch"),
            "text": (Text("May take {time}. Draft finish is faster; you can stop after any "
                          "plate.", time=timing['range_text']) if timing['known'] else
                     Text("Timing unmeasured; older atlas reference {time}. Draft finish is "
                          "faster; you can stop after any plate.",
                          time=timing['reference_range_text'])),
            "action": "draft",
        })
    upper = storage["range_bytes"][1]
    free_bytes = storage["free"].get("free_bytes")
    if isinstance(free_bytes, int) and free_bytes > 0:
        share = upper / free_bytes
        if share >= STORAGE_WARNING_FREE_SHARE:
            warnings.append({
                "id": "large-output",
                "title": Text("Large local output"),
                "text": Text("May add {size}, {percent}% of the {free} free.",
                             size=storage['range_text'], percent=round(share * 100),
                             free=storage['free']['free_text']),
            })
    elif upper > STORAGE_WARNING_BYTES:
        warnings.append({
            "id": "large-output",
            "title": Text("Large local output"),
            "text": Text("May add {size}; free space unread, so the {threshold} fallback "
                         "applies.", size=storage['range_text'],
                         threshold=storage['warning_threshold_text']),
        })
    if memory["fits"] is False:
        needs = {"memory": memory['estimate_text'], "available": memory['available_text']}
        warnings.append({
            "id": "low-memory",
            "title": Text("Tight on memory"),
            "text": (Text("Needs {memory} at peak; {available}. Close other apps or choose "
                          "Quick.", **needs) if shape["tier"] == "full" else
                     Text("Needs {memory} at peak; {available}. Close other apps or choose "
                          "Sketch.", **needs) if shape["tier"] == "quick" else
                     Text("Needs {memory} at peak; {available}. Close other apps.", **needs)),
        })
    free = storage["free"].get("free_bytes")
    if isinstance(free, int) and free < storage["range_bytes"][1] + FREE_SPACE_RESERVE_BYTES:
        warnings.append({
            "id": "low-disk",
            "title": Text("Low free disk space"),
            "text": Text("Only {free} free; the run may not fit.",
                         free=storage['free']['free_text']),
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "shape": shape,
        "time": timing,
        "storage": storage,
        "edition": edition_cost(effective_cfg, shape),
        "memory": memory,
        "memory_profile": memory_profile,
        "fit": fit,
        "city_maps": bool(effective_cfg.generate_city_maps),
        "performance": describe_performance(effective_cfg, memory["climate_workers"], serial=serial),
        "low_memory_profile": offer(memory, active=memory_profile == PROFILE),
        "warnings": warnings,
        "controls": {
            "draft_available": bool(atlas),
            "stop_after_plate": bool(atlas),
        },
        "reference_note": reference_note(),
    }


#: What Create's Build step offers to make: a world at one of three
#: resolutions, or the publication atlas (a world and its illustrated plates).
MAKE_CHOICES = ("sketch", "quick", "full", "atlas")


def make_choices(*, cfg: Any, overrides: Optional[Mapping[str, Any]] = None,
                 atlas_options: Optional[Mapping[str, Any]] = None,
                 atlas_tier: str = "full",
                 history: Optional[Sequence[Mapping[str, Any]]] = None,
                 samples_per_year: int = 4,
                 storage_path=None, memory_profile: str = 'standard', source_kind: str = 'procedural',
                 morphology: str = '', fit_budget_bytes: Optional[int] = None,
                 ) -> Dict[str, Dict[str, Any]]:
    """Time and peak memory for each choice on Create's Build step.

    Each row is the same preflight the selected run gets, on the grid a
    committed Studio run of that tier uses, so the figure beside a choice is
    the figure the run quotes once it is chosen. The atlas row draws its
    plates on ``atlas_tier``: the world detail the author picked for them.
    """
    from world.generation_quality import enforce_studio_quality, normalise_tier

    atlas_tier = normalise_tier(atlas_tier or "full")
    rows: Dict[str, Dict[str, Any]] = {}
    for choice in MAKE_CHOICES:
        atlas = choice == "atlas"
        tier = atlas_tier if atlas else choice
        grid, _ = enforce_studio_quality(cfg, tier=tier)
        report = preflight(
            cfg=cfg, tier=tier, atlas=atlas, atlas_options=atlas_options,
            overrides=overrides, history=history,
            samples_per_year=samples_per_year, storage_path=storage_path,
            memory_profile=memory_profile if choice == 'quick' else 'standard',
            source_kind=source_kind, morphology=morphology,
            width=int(grid.width), height=int(grid.height))
        memory = report["memory"]
        rows[choice] = {
            "tier": tier,
            "width": int(grid.width),
            "height": int(grid.height),
            "atlas": atlas,
            "time": report["time"]["range_text"],
            "time_known": report["time"]["known"],
            # Before a build of this kind is timed here, the reference
            # builds' range, so a choice never reads "Not measured".
            "reference_time": report["time"].get("reference_range_text"),
            "time_note": report["time"]["note"],
            "memory": memory.get("estimate_text", ""),
            "fits": memory.get("fits"),
            "output": report["storage"]["range_text"],
        }
    if fit_budget_bytes is not None:
        # The budget choice is a world at a measured grid, not an atlas; its
        # card says the same time and peak the selected run will quote.
        report = preflight(
            cfg=cfg, tier="full", atlas=False, atlas_options=atlas_options,
            overrides=overrides, history=history,
            samples_per_year=samples_per_year, storage_path=storage_path,
            memory_profile=memory_profile, source_kind=source_kind,
            morphology=morphology, fit_budget_bytes=fit_budget_bytes)
        fit = report.get("fit") or {}
        memory = report["memory"]
        rows["fit"] = {
            "tier": fit.get("base_tier", "full"),
            "atlas": False,
            "time": report["time"]["range_text"],
            "time_known": report["time"]["known"],
            "reference_time": report["time"].get("reference_range_text"),
            "time_note": report["time"]["note"],
            "memory": memory.get("estimate_text", ""),
            "fits": memory.get("fits"),
            "output": report["storage"]["range_text"],
            "width": fit.get("width", 0),
            "height": fit.get("height", 0),
            "cells": fit.get("cells", 0),
            "cell_km": fit.get("cell_km", 0.0),
            "budget_bytes": fit.get("budget_bytes", 0),
            "too_small": bool(fit.get("too_small")),
            "resampled": bool(fit.get("resampled")),
        }
    return rows
