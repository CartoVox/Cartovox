"""Sculpting a region map: a region world's home map is sculpted as a
continent's is (world/continent_sculpt.py, continent maps C9), through the
world's one edit list.

**Where a stroke is painted.** A region is built in nested steps
(world/region_maps.py). A brush paints at the region's finest simulated
step (where its climate and water are solved), or at a finer step when the
view is zoomed in to it (:func:`paint_step`).

**Region to world.** The stroke is applied to that step's stored ground; its
change, averaged over each world cell's cells of the step, is the record's
``fold``, the world's edit, exactly as a continent stroke's is. A world
cell the step holds only part of (a small region lies in one or two) takes
the stroke's volume over all of its area (``world_counts``). The record is
an ``elevation_nudges`` stroke with ``mode: "fold"`` and ``made_on`` naming
the region, its detail level and the step it was painted at.

**World to region.** The world is rebuilt with the fold in its place in the
list; the region's steps are then brought up to date
(world/region_generation.py). The world holds the fold where it was painted,
unworn (world/continent_sculpt.py ``world_layer``). Every step, from the
first (refined from the world) to the finest, is built from the world or the
step above with the stroke's mean taken out of it, and lays the stroke whole
where it was painted, before the erosion; each cell above is then kept to
its own height, the stroke's mean included (rule 1 at every level). A step
coarser than the one it was painted on holds the stroke's mean where it
lies, measured at the detail it was painted at, after its erosion. So the
ground away from the stroke is built from what it was built from, and only
the tiles the stroke reaches, or whose world or ground above moved by more
than it is read to (world/region_generation.py ``task_reads``), are built
again; the region's peoples are then settled again where the ground changed
(world/region_peoples.py).

Nothing here writes a file.
"""

from __future__ import annotations

import base64
import math
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np

from . import continent_sculpt as cs
from . import region_maps as rm
from . import sculpt_terrace
from .sculpt_sheet import stroke_sheet


def paint_step(steps: Sequence[rm.StepFrame], requested: Optional[int] = None) -> int:
    """The step a stroke is painted at: the finest simulated step, or a
    finer one asked for (the step the view is at), never a coarser one."""
    simulated = [sf.step for sf in steps if sf.kind == "simulated"]
    base = simulated[-1] if simulated else 0
    if requested is None:
        return base
    try:
        asked = int(requested)
    except (TypeError, ValueError):
        return base
    return max(base, min(asked, len(steps) - 1))


def finest_offset(steps: Sequence[rm.StepFrame], sf: rm.StepFrame) -> tuple:
    """Where a step's cell (0, 0) lies on the finest step's cells (the
    viewer's), and how many finest cells one of its cells spans."""
    finest = steps[-1]
    row0 = (finest.y_units - sf.y_units) // finest.units
    col0 = (sf.x_units - finest.x_units) // finest.units
    return row0, col0, sf.units // finest.units


def _cell_centres(frame, rows: slice, cols: slice):
    r = np.arange(rows.start, rows.stop)
    c = np.arange(cols.start, cols.stop)
    x = frame.x_min_km + (c + 0.5) * frame.cell_km
    y = frame.y_max_km - (r + 0.5) * frame.cell_km
    lat, lon = frame.inverse_km(*np.meshgrid(x, y))
    return np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)


def stored_ground(world_dir: str, rid: str, level: str, sf: rm.StepFrame,
                  bounds: Sequence[int]):
    """A step's stored heights over ``bounds`` and which cells are stored."""
    from .region_generation import _step_tiles
    from .region_steps import read_window
    fields, known = read_window(_step_tiles(world_dir, rid, level, sf), bounds, ["elevation"])
    z = fields.get("elevation", np.zeros(known.shape, dtype=np.float32)).astype(np.float64)
    return z, known


def world_counts(world_dir: str, rid: str, level: str, sf: rm.StepFrame, grid) -> np.ndarray:
    """How many of a step's cells each world cell's mean is taken over: its
    stored cells where the step holds the whole world cell, else as many as
    its area holds (``continent_sculpt.held_counts``)."""
    frame = sf.frame
    _z, known = stored_ground(world_dir, rid, level, sf, (0, frame.h, 0, frame.w))
    lat, lon = np.nan_to_num(frame.lat_deg), np.nan_to_num(frame.lon_deg)
    known = known & np.isfinite(frame.lat_deg) & np.isfinite(frame.lon_deg)
    every = cs.world_cells(grid, lat, lon)
    return cs.held_counts(grid, frame, np.bincount(every[known], minlength=grid.w * grid.h))


def ground_window(world_dir: str, rid: str, level: str, bounds: Sequence[Any],
                  step: Optional[int] = None) -> Dict[str, Any]:
    """The stored ground of the step a stroke is painted at
    (:func:`paint_step`) over ``bounds``, given in the finest step's cells
    (the viewer's), with each cell's place and where the window lies on the
    finest step: what the browser paints a stroke on under the pointer
    before :func:`fold` measures it. Reads only."""
    from .craters import world_gravity_ms2
    from .region_generation import level_status
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    if level_status(world_dir, spec, level, plan)["status"] != "generated":
        raise LookupError("Build this region map before sculpting on it")
    steps = plan["steps"]
    k = paint_step(steps, step)
    sf = steps[k]
    frame = sf.frame
    row0, col0, span = finest_offset(steps, sf)
    try:
        f0, f1, g0, g1 = (float(v) for v in bounds)
    except (TypeError, ValueError) as exc:
        raise ValueError("Ask for the ground as row0, row1, col0 and col1") from exc
    r0, r1, c0, c1 = cs.window_bounds(
        ((f0 - row0) / span, math.ceil((f1 - row0) / span),
         (g0 - col0) / span, math.ceil((g1 - col0) / span)), frame.h, frame.w)
    z, known = stored_ground(world_dir, rid, level, sf, (r0, r1, c0, c1))
    lat, lon = _cell_centres(frame, slice(r0, r1), slice(c0, c1))
    reached = known & np.isfinite(lat) & np.isfinite(lon)
    return {"row0": row0 + r0 * span, "col0": col0 + c0 * span, "rows": r1 - r0,
            "cols": c1 - c0, "cells": int(span), "step": int(k),
            "cell_km": float(frame.cell_km),
            "planet_radius_km": float(plan["grid"].radius_km),
            "gravity_ms2": world_gravity_ms2(world_dir),
            # A flat sheet's chart, so the live brush measures as the fold
            # will (world/sculpt_sheet.py stroke_sheet).
            **({"sheet": list(sheet)} if (sheet := stroke_sheet()) else {}),
            **cs.packed_ground(z, lat, lon, reached)}


def fold(world_dir: str, rid: str, level: str, raw: Mapping[str, Any],
         pending: Sequence[Mapping[str, Any]] = (), step: Optional[int] = None
         ) -> Dict[str, Any]:
    """A stroke painted on region ``rid`` at ``level``, made into the
    world's edit.

    The stroke is applied to the painting step's stored ground as it stands,
    with the strokes still pending before it (earlier records this
    returned) laid on first, in their order; its change, averaged over each
    world cell's cells of the step, is the record's ``fold``. Returns the
    record, the change over the box it reaches for the pending preview (in
    the step's cells, placed on the finest step's) and what it comes to on
    both maps. Reads only."""
    from .region_generation import level_status
    if not isinstance(raw, Mapping):
        raise ValueError("A region edit is an object")
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    status = level_status(world_dir, spec, level, plan)["status"]
    if status != "generated":
        raise LookupError("Update this region map before sculpting on it"
                          if status == "out_of_date"
                          else "Build this region map before sculpting on it")
    steps = plan["steps"]
    grid = plan["grid"]
    k = paint_step(steps, step)
    if raw.get("fill") == "whole":
        raw = {**raw, "terrace_area": sculpt_terrace.region_area(plan["shape"], steps[k].frame.sheet)}
        # Use a stored step that fits the measurement budget for the entire
        # extent, even when zoomed in to a finer procedural step.
        fitting = [sf.step for sf in steps[:k + 1]
                   if sf.frame.h * sf.frame.w <= cs.MAX_BOX_CELLS]
        if fitting:
            k = fitting[-1]
    sf = steps[k]
    frame = sf.frame
    where = {"map": "region", "region": rid, "level": level, "step": int(k),
             "detail_km": round(float(frame.cell_km), 6)}
    from .craters import world_gravity_ms2
    gravity = world_gravity_ms2(world_dir)
    params = cs.stroke_params({**raw, "mode": "stroke", "made_on": where}, grid.radius_km,
                              gravity)
    pad = 0
    if params["tool"] == "smooth":
        pad = int(math.ceil(params["radius_km"] * cs.SMOOTH_LENGTH_SHARE * 2.0
                            / frame.cell_km)) + 1
    box = cs.box_on(frame, params, 0, frame.h, 0, frame.w, pad_cells=pad)
    if box is None:
        raise ValueError("The stroke does not reach this region map")
    rows, cols = box
    if (rows.stop - rows.start) * (cols.stop - cols.start) > cs.MAX_BOX_CELLS:
        raise ValueError("The stroke reaches too far at this detail: paint it in parts, "
                         "or zoom out")
    z, known = stored_ground(world_dir, rid, level, sf, (rows.start, rows.stop,
                                                         cols.start, cols.stop))
    lat, lon = _cell_centres(frame, rows, cols)
    reached = known & np.isfinite(lat) & np.isfinite(lon)
    lat, lon = np.nan_to_num(lat), np.nan_to_num(lon)
    for earlier in list(pending)[:cs.MAX_PENDING]:
        if not cs.is_fold(earlier):
            continue
        before = cs.edit_params(earlier, grid.radius_km, gravity)
        if cs.box_on(frame, before, rows.start, rows.stop, cols.start, cols.stop) is None:
            continue
        z, _set_down = cs.lay_record(before, z, lat, lon, frame.cell_km, reached=reached)
    raw, params = cs.snap_caldera(raw, params, z, lat, lon, reached)
    raw, params = cs.pin_stamp_level(raw, params, z, lat, lon, reached)
    after = cs.stroke_ground(params, z, lat, lon, frame.cell_km, reached=reached)
    change = np.where(reached, after - z, 0.0)
    counts = world_counts(world_dir, rid, level, sf, grid)
    every = cs.world_cells(grid, lat, lon)
    cells, means = cs.fold_change(change, np.where(reached, every, 0), counts)
    from .coast_lasso import clip_fold
    cells, means = clip_fold(grid, raw, cells, means)
    if cells.size > cs.MAX_FOLD_CELLS:
        raise ValueError("The stroke changes too much of the world: paint it in parts")
    edit = {key: value for key, value in dict(raw).items()
            if key not in {"fold", "made_on", "mode", "id", "schema_version"}}
    edit.update({
        "mode": cs.FOLD_MODE, "domain": "terrain", "action": "reshape",
        "made_on": where,
        "fold": {"grid": [int(grid.h), int(grid.w)], "cells": cells.astype(int).tolist(),
                 "delta_m": [float(v) for v in means]},
    })
    supplied = str(raw.get("id") or "")
    edit["id"] = supplied if supplied.startswith("edit_") \
        else cs._edit_id(edit).replace("edit_continent_", "edit_region_")
    row0, col0, span = finest_offset(steps, sf)
    moved = np.abs(change) > 0.5
    return {
        "record": edit,
        "preview": {"row0": row0 + rows.start * span, "col0": col0 + cols.start * span,
                    "rows": rows.stop - rows.start, "cols": cols.stop - cols.start,
                    "cells": int(span),
                    "delta_f32": base64.b64encode(change.astype("<f4").tobytes()).decode("ascii")},
        "summary": {
            "fine_cells": int(moved.sum()),
            "fine_raised_m": round(float(change.max()), 1) if change.size else 0.0,
            "fine_lowered_m": round(float(-change.min()), 1) if change.size else 0.0,
            "world_cells": int(cells.size),
            "world_raised_m": round(float(means.max()), 2) if means.size else 0.0,
            "world_lowered_m": round(float(-means.min()), 2) if means.size else 0.0,
            "detail_km": round(float(frame.cell_km), 4),
            "step": int(k), "steps": len(steps),
            "world_cell_km": round(math.pi * float(grid.radius_km) / grid.h, 1),
        },
    }
