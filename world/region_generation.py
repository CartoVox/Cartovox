"""Generating a region map (docs/region-worlds.md, phase R1).

``generate`` builds a region's detail level step by step (world/region_maps.py
frames them) and keeps each step's tiles under
``regions/<id>/<level>/step-<k>/``:

* **The first step reads the world** with the continent tiles' own engine
  (world/continent_generation.py ``run_tile``): terrain, geology and the
  climate on the fine ground, each world cell's mean kept.
* **Every later step reads the step above** (world/region_steps.py): the
  same terrain engine on parent blocks that are the step above's own cells,
  each cell's mean kept exactly, bounded by the step above's water; down
  to about 1 km the climate is solved on it too, below that only the
  ground is kept.
* **Water.** Once a simulated step's ground is built, its water is routed
  tile by tile by the continent tiles' water pass (world/continent_hydrology.py)
  on the ground every tile stored, with the world (the first step) or the
  step above at every tile edge, into ``step-<k>/water/<tile>.npz``. A
  procedural step carries the step above's rivers and lakes down with its
  ground (world/region_steps.py ``carry_water``).
* **Surface and life** (phase R3, world/region_surface.py). Once a
  simulated step's water is routed, its surface is classified tile by tile
  by the continent tiles' surface pass, with the world (the first step) or
  the step above as its world, into ``step-<k>/surface/<tile>.npz``. A
  procedural step's surface is derived when read (``level_fields``).
* **Each step's erosion has one yardstick for the region**: a survey of up
  to ``region_maps.SURVEY_TILES`` of its tiles, before any is built.
* **Resumable and cancellable.** ``build.json`` is written as each tile is
  finished, with its digest; a stopped build keeps its tiles and builds only
  the rest when asked again. Each tile is kept while what it reads holds
  (``task_reads``): its rules and the strokes painted on region and
  continent maps that reach it exactly, its cut of the world and what it
  reads of the step above within a tolerance of what it read when built
  (kept beside it, ``step-<k>/inputs/``). A world rebuilt after an edit far
  away moves every cell a little and keeps every tile. A step framed or
  made by other rules is built again from scratch.
* **Sculpted strokes** (world/region_sculpt.py): every step reads the world
  or the step above with the strokes' folds taken out, and lays each stroke
  whole on the tiles it reaches, where it was painted (after the erosion and
  the means, as its mean, on a step coarser than the one it was painted
  on); each cell above is kept to its own height, the stroke's mean
  included. A moved island is laid less its mean over each cell of the step
  above. A simulated tile built again for strokes keeps its change to a
  window round them, past which it is the archive it was last built whole
  from (world/region_confine.py), so the finer tiles away from a stroke are
  kept.
* **Deleting** a region moves its folder to the regions' own Trash
  (``regions/.trash``), kept a week.

The world is only read: no file outside ``regions/`` is written.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import zipfile
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from . import continent_generation as cg
from . import disc_shape
from . import region_confine as rcf
from . import region_maps as rm
from . import region_steps as rs
from .continent_hydrology import WATER_ALGORITHM
from .continent_sculpt import SHEET_STROKES
from .flat_closer import sheet_for
from .windows_safe import rename_path
from .ui_text import Text

#: Names the rules a region's tiles are built by; a change is a new id, and a
#: level built by other rules reads out of date. region-tiles-2: every step
#: below the first is bounded by the step above's water, simulated steps
#: route their own (continent phase C4's water pass) and procedural steps
#: carry the step above's rivers and lakes down. region-tiles-3: the
#: continent-tiles-3 ground (no flat squares at the shore), and a procedural
#: step's rivers are joined across its tiles' seams once all are built.
#: region-tiles-4: a finer step's fjords reach inland only across the step
#: above's coastal band.
#: region-tiles-5: the continent-tiles-5 runoff, and a procedural step's
#: rivers carry the nearest river above's flow per km² of catchment.
#: region-tiles-6: every step's rivers are cut into its heights, each cell
#: above keeping its mean, and the lakes of the step above flood the fine
#: ground below their level joined to them.
#: region-tiles-7: the continent-tiles-7 outlet sills, on every step.
#: region-tiles-8: the strokes painted on a region or continent map are laid
#: on every step's tiles they reach, the yardsticks are taken to steps
#: (continent_generation.yardstick), and each tile is kept while its own
#: task is unchanged.
#: region-tiles-9: a stroke's mean is taken back smoothly over each cell
#: above, so sculpted raises and moved islands leave no cell-sized blocks.
#: region-tiles-10: a stroke keeps its footprint: every step's ground is built
#: from the world or the step above with the stroke's mean taken out, and
#: the stroke is laid whole where it was painted (a step coarser than the
#: one it was painted on holds its mean where it lies, after the erosion).
#: region-tiles-11: the continent-tiles-10 sea floor.
#: region-tiles-12: a step's tiles are near-equal (region_maps.tile_sides),
#: so a frame a little over one tile wide is not one tile and slivers.
#: region-tiles-13: the continent-tiles-11 open sea on the first step.
#: region-tiles-14: the continent-tiles-12 means on every step: a cell above
#: whose sea the coast forms hold nearly whole shares its correction over
#: all its cells, not one or two (no lone pits or towers kilometres tall).
#: region-tiles-15: the continent-tiles-13 sea floor on every step, under
#: the world's own deepest cells (read from the world, not the step above).
#: region-tiles-16: the continent-tiles-14 margin, wider under a cell its
#: neighbours stand above: a shelf's edge slopes, not world-cell steps.
#: region-tiles-17: the continent-tiles-15 links on every step: the step
#: above's narrow straits stay open and its land bridges whole.
#: region-tiles-18: the continent-tiles-16 forms on every step: barriers,
#: lagoons and inlets keep their own heights while the means are put back.
#: region-tiles-19: the first step holds the World map's drawn river courses, not the
#: links between its cells' centres: a region's rivers lie where the World map's do.
#: region-tiles-20: a simulated tile built again for strokes keeps its change
#: to a window round them and is its anchor past a blended border
#: (world/region_confine.py), and the continent-tiles-17 late strokes; an
#: island moved on a region or continent map keeps its own rocks.
#: region-tiles-21: the continent-tiles-19 low plains on the first step.
#: region-tiles-22: a procedural step's own streams (region_steps.own_streams),
#: from a catchment as many of its cells as the step above's rivers start on.
#: region-tiles-23: a procedural step's flats along a shore gather their
#: streams to natural outlets (the continent-water-4 rule).
#: region-tiles-24: water on even slopes is scattered and turned by a grain of
#: the step's own size (the continent-water-5 rule), on every step.
#: region-tiles-25: a finer step holds the step above's rivers along bends
#: through its cells (continent_terrain.bent_links), not along the straight
#: links between their centres.
#: region-tiles-26: a low coast's gentle slopes gather their water to a few
#: mouths (the continent-water-6 rule), on every step.
#: region-tiles-27: a procedural step's own streams hold ponds in the hollows
#: they cross or fill them, never cut trenches through them, and no stream
#: crosses another (region_steps.stream_ponds, uncrossed).
#: region-tiles-28: a finer step draws its own coast across the step above's
#: cells (regional_coasts.free_shore), its land kept per 3 x 3 of them and
#: its islands and straits joined as theirs are; no staircase.
#: region-tiles-29: a finer step lays the step above's rivers on the cells
#: they cross and gives them valleys on the finished ground, their floors
#: held while the means are put back (continent_terrain.course_valleys).
#: region-tiles-30: a finer step's means move with the coast it drew
#: (continent_terrain.moved_shore_means), and its dry hollows are read
#: between the step above's cells: no squares of shallow sea or low land.
#: region-tiles-31: the continent-tiles-20 means on the first step: they move
#: with the coast drawn between the world's cells, and shoals sink.
#: region-tiles-32: on finer steps, coast-form water over the step above's
#: sea keeps that kind in the means, so a lagoon no longer lifts the sea round
#: it; a moved island's old site stays sea.
#: region-tiles-33: a procedural step's carried rivers leave the window where
#: their courses do, cross a hollow along its floor and pick their line
#: across the course's floor (region_steps.course_exits, floor_flood).
#: region-tiles-34: carried valley floors come from parent levels, including
#: off-window ends; discharge shapes their incision between fixed junctions.
#: region-tiles-35: bound native terrain reads at the edge of sub-cell regions.
#: region-tiles-36: refresh saved water anchored to retired lake or basin IDs.
#: region-tiles-37: preserve the built-ground boundary on carried streams.
#: region-tiles-38: preserve the original valley floor across river excursions.
TILE_ALGORITHM = "region-tiles-38"
BUILD_NAME = "build.json"


def tile_algorithm(world_dir: str) -> str:
    """The rules a world's region tiles are built by: a disc world's also
    name how its hub is read from its globe (world/disc_shape.py
    ``HUB_READING``), so a change to that builds a disc's tiles again and
    leaves every globe's as they are."""
    from .manifest import read_json
    from .disc_shape import HUB_READING
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if str(config.get("world_shape") or "globe") == "disc":
        return f"{TILE_ALGORITHM}+{HUB_READING}"
    return TILE_ALGORITHM
#: The finest step's reach graph, in its step's folder.
REACHES_NAME = "reaches.npz"
#: A procedural step's tiles as built, before the seams are joined.
UNJOINED_DIR = "unjoined"
TRASH_DIR = ".trash"
TRASH_DAYS = 7


class RegionRefused(Exception):
    """A level that will not fit this machine's disk or memory."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def level_dir(world_dir: str, rid: str, level: str) -> str:
    if level not in rm.DETAIL_LEVELS:
        raise rm.RegionError(f"Unknown detail level {level!r}")
    return os.path.join(rm.region_dir(world_dir, rid), level)


def build_path(world_dir: str, rid: str, level: str) -> str:
    return os.path.join(level_dir(world_dir, rid, level), BUILD_NAME)


#: The level as its map is drawn while an update brings it up to date
#: (:func:`shown_record`).
VIEW_NAME = "view.json"


def view_path(world_dir: str, rid: str, level: str) -> str:
    return os.path.join(level_dir(world_dir, rid, level), VIEW_NAME)


def shown_record(world_dir: str, rid: str, level: str) -> Optional[Dict[str, Any]]:
    """The build record a map of the level is drawn from: its own once it
    is built; while an update brings a built level up to date (an edit
    applied), the record it was built as with each of its finest tiles
    taken from the update as that tile lands (:func:`generate`), so the map
    comes up to date tile by tile rather than all at once at the end. None
    when the level has neither."""
    from .manifest import read_json
    record = read_json(build_path(world_dir, rid, level), None)
    if isinstance(record, Mapping) and record.get("status") == "generated":
        return dict(record)
    shown = read_json(view_path(world_dir, rid, level), None)
    if isinstance(shown, Mapping) and shown.get("status") == "generated":
        return dict(shown)
    return None


def _show(world_dir: str, rid: str, level: str, shown: Optional[Mapping[str, Any]]) -> None:
    """Keep (or, with None, let go) the record the level's map is drawn
    from while it is updated."""
    from .manifest import atomic_write_json
    path = view_path(world_dir, rid, level)
    if shown is not None:
        atomic_write_json(path, shown)
    elif os.path.lexists(path):
        os.remove(path)


def step_dir(world_dir: str, rid: str, level: str, step: int) -> str:
    return os.path.join(level_dir(world_dir, rid, level), f"step-{int(step)}")


def tile_path(world_dir: str, rid: str, level: str, step: int, tile_id: str) -> str:
    return os.path.join(step_dir(world_dir, rid, level, step), f"{tile_id}{cg.TILE_SUFFIX}")


def reaches_path(world_dir: str, rid: str, level: str, step: int) -> str:
    """A step's reach graph (``region_steps.trace_reaches``), beside its tiles."""
    return os.path.join(step_dir(world_dir, rid, level, step), REACHES_NAME)


def water_path(world_dir: str, rid: str, level: str, step: int, tile_id: str) -> str:
    """A simulated step's tile's water archive, beside its ground's."""
    return os.path.join(step_dir(world_dir, rid, level, step), cg.WATER_DIR,
                        f"{tile_id}{cg.TILE_SUFFIX}")


# ---------------------------------------------------------------------------
# What each step's tiles hold
# ---------------------------------------------------------------------------

TERRAIN = ("elevation", "land", "coast_kind")


def step_detail(sf: rm.StepFrame) -> Dict[str, Any]:
    """Which of a step's fields are simulated, procedural, derived on the
    fine ground, inherited from the step above, or read on demand: kept in
    every tile, so maps can say which detail is which."""
    from .continent_climate import TILE_FIELDS as CLIMATE
    from .continent_hydrology import TILE_FIELDS as WATER
    climate = sorted(CLIMATE)
    # The water archive's heights are the terrain's, with the channels cut.
    water = sorted(name for name in WATER if name not in TERRAIN)
    geology = sorted(name for name in cg.TILE_FIELDS if name not in TERRAIN)
    base = {"step": sf.step, "kind": sf.kind, "cell_km": round(sf.frame.cell_km, 9),
            "procedural": list(TERRAIN)}
    if sf.step == 0:
        return {**base, "from": "world", "simulated": climate + water, "derived": geology,
                "routing": "the world's rivers laid in as corridors; the water routed on "
                           "the fine ground with the world at every tile edge"}
    if sf.kind == "simulated":
        return {**base, "from": f"step-{sf.step - 1}", "simulated": climate + water,
                "derived": ["terrain_slope_m_m"],
                "inherited": [name for name in geology if name != "terrain_slope_m_m"],
                "routing": "the step above's rivers laid in as corridors; the water routed "
                           "on the fine ground with the step above at every tile edge"}
    carried = sorted(rs.CARRIED_FIELDS)
    return {**base, "from": f"step-{sf.step - 1}",
            "derived": carried,
            "routing": "the step above's rivers and lakes carried down: its rivers along "
                       "the drainage this step's valleys were cut on, its lakes at their "
                       "level",
            "on_demand": climate + geology + [name for name in water if name not in carried],
            "on_demand_from": "the finest simulated step: temperatures by the lapse rate "
                              "on this step's ground, kept per simulated cell; the rest "
                              "read from the simulated cell above"}


def stored_names(kind: str) -> tuple:
    if kind == "simulated":
        return tuple(cg.stored_fields())
    return (*rs.PROCEDURAL_FIELDS, *rs.CARRIED_FIELDS)


def water_names(kind: str) -> tuple:
    """The fields a step keeps in its tiles' water archives (a simulated
    step's; a procedural step keeps its carried water with its ground)."""
    from .continent_hydrology import TILE_FIELDS as WATER
    return tuple(WATER) if kind == "simulated" else ()


# ---------------------------------------------------------------------------
# Seeds and keys
# ---------------------------------------------------------------------------

def region_seed(world_seed: int, rid: str) -> int:
    digest = hashlib.sha256(f"{int(world_seed)}:{rid}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little") % (2 ** 63)


def step_seed(seed: int, step: int) -> int:
    return (int(seed) * 0x9E3779B1 + int(step) * 0x85EBCA77 + 0x27D4EB2F) % (2 ** 63)


def _key(*parts: Any) -> str:
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def level_status(world_dir: str, spec: Mapping[str, Any], level: str,
                 plan: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """not_generated, partial, generated or out_of_date, and what the build
    measured."""
    from .manifest import read_json
    stored = read_json(build_path(world_dir, spec["id"], level), None)
    if not isinstance(stored, Mapping) or stored.get("status") not in ("generated", "partial"):
        return {"status": "not_generated"}
    if stored.get("whole") is False:
        # Built only where the author looked (Finer detail here): drawn over
        # the level below it where it is current, and Generate builds the rest.
        return {"status": "partial", "measured": stored.get("measured"),
                "disk_bytes": _disk_bytes(stored.get("steps") or []),
                "coverage": coverage(stored), "current": record_current(world_dir, stored)}
    plan = plan or rm.plan_level(world_dir, spec, level)
    described = [_frame_part(sf.describe()) for sf in plan["steps"]]
    built = [_frame_part(s) for s in stored.get("steps") or []]
    # A stopped build holds the steps it reached; a finished one all of them.
    expected = described if stored.get("status") == "generated" else described[:len(built)]
    if (not record_current(world_dir, stored) or built != expected
            or _round_strokes(world_dir, stored)):
        return {"status": "out_of_date", "measured": stored.get("measured")}
    status = str(stored["status"])
    if status == "generated" and missing_files(world_dir, stored):
        # Some of its tiles were removed (the cache limit, a cleanup):
        # Generate builds those again and keeps the rest.
        status = "partial"
    return {"status": status, "measured": stored.get("measured"),
            "disk_bytes": _disk_bytes(stored.get("steps") or [])}


def _round_strokes(world_dir: str, stored: Mapping[str, Any]) -> bool:
    """Whether a flat world's region build laid closer-map strokes on a
    sphere, before eca734527 (world/continents.py ``_round_strokes``): only
    one whose tiles laid strokes; its Update lays them round."""
    if sheet_for(world_dir) is None:
        return False
    from .continent_sculpt import sheet_strokes_held
    tiles = [tile for step in stored.get("steps") or () for tile in (step or {}).get("tiles") or ()]
    return sheet_strokes_held(stored.get("sheet_strokes"), tiles)


def coverage(stored: Mapping[str, Any]) -> Dict[str, int]:
    """How many of the finest step's tiles a build record holds, of those
    listed."""
    steps = stored.get("steps") or []
    tiles = (steps[-1].get("tiles") or []) if steps else []
    return {"tiles": sum(1 for t in tiles if t.get("digest")), "tile_count": len(tiles)}


def record_current(world_dir: str, stored: Mapping[str, Any]) -> bool:
    """Whether a build record was made from the world as it is now, by the
    rules this build runs (the frame aside, which only a new world grid
    changes, and that changes the world's arrays too)."""
    from .continent_sculpt import digest as edits_digest
    from .continent_sculpt import fold_records
    from .continents import generation_digest
    from .region_surface import ALGORITHM as SURFACE_ALGORITHM
    return ((stored.get("world") or {}).get("generation_digest") == generation_digest(world_dir)
            and (stored.get("status") != "generated"
                 or stored.get("edits") == edits_digest(fold_records(world_dir)))
            and stored.get("algorithm") == tile_algorithm(world_dir)
            and (stored.get("status") != "generated"
                 or stored.get("surface") == SURFACE_ALGORITHM)
            and stored.get("framing") == rm.ALGORITHM)


def missing_files(world_dir: str, stored: Mapping[str, Any]) -> int:
    """How many of the archives a build record lists are not on disk: its
    tiles' ground, water and surface, and the finest step's reach graph."""
    from .region_surface import surface_path
    rid, level = str(stored.get("region") or ""), str(stored.get("level") or "")
    missing = 0
    for step in stored.get("steps") or []:
        k = int(step.get("step") or 0)
        for tile in step.get("tiles") or []:
            tile_id = str(tile.get("id"))
            paths = [tile_path(world_dir, rid, level, k, tile_id) if tile.get("digest") else None,
                     water_path(world_dir, rid, level, k, tile_id)
                     if tile.get("water_digest") else None,
                     surface_path(world_dir, rid, level, k, tile_id)
                     if tile.get("surface_digest") else None]
            missing += sum(1 for path in paths if path and not os.path.isfile(path))
        if (step.get("reaches") or {}).get("digest") and not os.path.isfile(
                reaches_path(world_dir, rid, level, k)):
            missing += 1
    return missing


def _disk_bytes(steps: Iterable[Mapping[str, Any]]) -> int:
    """What a build's tiles take on disk: their ground, water and surface
    archives."""
    return int(sum(int(t.get("bytes") or 0) + int(t.get("water_bytes") or 0)
                   + int(t.get("surface_bytes") or 0)
                   for s in steps for t in s.get("tiles") or []))


def _frame_part(step: Mapping[str, Any]) -> Dict[str, Any]:
    keys = ("step", "kind", "factor", "cell_km", "width", "height", "x_units", "y_units",
            "units", "tile_count")
    return {k: step.get(k) for k in keys}


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def _frame_task(sf: rm.StepFrame) -> Dict[str, Any]:
    f = sf.frame
    return {"lat0": f.lat0, "lon0": f.lon0, "cell_km": f.cell_km, "width": f.w,
            "height": f.h, "radius_km": f.radius_km, "x_min_km": f.x_min_km,
            "y_max_km": f.y_max_km}


def _crop_for_bounds(frame, bounds: Sequence[int], grid, fields: Mapping[str, np.ndarray]):
    """The world round a window's rows and columns, read from a lattice of
    points over it (a tile's window holds no world cell this misses)."""
    from .continent_tiles import WORLD_MARGIN, WorldCrop, crop_extent
    r0, r1, c0, c1 = bounds
    rows = np.linspace(r0, r1, 17)
    cols = np.linspace(c0, c1, 17)
    x = frame.x_min_km + cols * frame.cell_km
    y = frame.y_max_km - rows * frame.cell_km
    lat, lon = frame.inverse_km(*np.meshgrid(x, y))
    lat, lon = np.nan_to_num(lat), np.nan_to_num(lon)
    row0, row1, col0, ncols = crop_extent(grid.h, grid.w, lat, lon, WORLD_MARGIN + 1)
    cut = {name: WorldCrop.cut(value, row0, row1, col0, ncols) for name, value in fields.items()
           if np.ndim(value) == 2 and np.shape(value) == (grid.h, grid.w)}
    return {"height": grid.h, "width": grid.w, "radius_km": float(grid.radius_km),
            "row0": row0, "row1": row1, "col0": col0, "ncols": ncols, "fields": cut}


class RegionLayout:
    """Where a built level keeps each step's archives: a region's
    ``regions/<id>/<level>/step-<k>/``. A continent's finer detail
    (world/continent_detail.py) gives its own, so its finer levels are
    built by the same tasks over the continent's Standard tiles."""

    def __init__(self, world_dir: str, rid: str, level: str):
        self.world_dir, self.rid, self.level = world_dir, rid, level

    def step_tiles(self, sf: rm.StepFrame) -> list:
        return _step_tiles(self.world_dir, self.rid, self.level, sf)

    def tile_path(self, sf: rm.StepFrame, tile_id: str) -> str:
        return tile_path(self.world_dir, self.rid, self.level, sf.step, tile_id)

    def water_path(self, sf: rm.StepFrame, tile_id: str) -> str:
        return water_path(self.world_dir, self.rid, self.level, sf.step, tile_id)

    def surface_path(self, sf: rm.StepFrame, tile_id: str) -> str:
        from .region_surface import surface_path
        return surface_path(self.world_dir, self.rid, self.level, sf.step, tile_id)


def _nested_tasks(world_dir: str, rid: str, level: str, steps: Sequence[rm.StepFrame], k: int,
                  inputs: Mapping[str, Any], scales, mode: str,
                  tiles: Sequence[Mapping[str, Any]], seed: int,
                  edits: Sequence[Mapping[str, Any]] = (),
                  layout: Optional[RegionLayout] = None) -> List[Dict[str, Any]]:
    """One task per tile of a finer step. ``edits`` are the strokes painted
    on region and continent maps (world/continent_sculpt.py): a ground or
    survey task carries those reaching its window, laid on its ground less
    their mean over each cell of the step above. ``layout`` says where the
    steps' archives are (the region level's by default)."""
    from .continent_sculpt import reaching
    from .craters import keeps_lake
    layout = layout or RegionLayout(world_dir, rid, level)
    sf, above = steps[k], steps[k - 1]
    radius_km = float(inputs["grid"].radius_km)
    if (above.y_units - sf.y_units) % above.units or (sf.x_units - above.x_units) % above.units:
        raise RuntimeError("a region step does not nest in the step above")
    offset = [(above.y_units - sf.y_units) // above.units,
              (sf.x_units - above.x_units) // above.units]
    parents = layout.step_tiles(above)
    own = layout.step_tiles(sf)
    world = {name: value for name, value in inputs["fields"].items()
             if name in rs.world_names(sf.kind)}
    names = rs.parent_names(above.kind, sf.kind)
    detail = step_detail(sf)
    ring = rs.WATER_MARGIN_BLOCKS
    out = []
    for tile in tiles:
        b = rs.window_bounds(tile, sf.factor)
        f = sf.factor
        # The window's blocks and the ring of the step above's water round them.
        need = [offset[0] + b[0] // f - ring, offset[0] + b[1] // f + ring,
                offset[1] + b[2] // f - ring, offset[1] + b[3] // f + ring]
        under = [p for p in parents
                 if p["bounds"][0] < need[1] and p["bounds"][1] > need[0]
                 and p["bounds"][2] < need[3] and p["bounds"][3] > need[2]]
        task = {
            "mode": mode, "kind": sf.kind, "tile": dict(tile), "frame": _frame_task(sf),
            "factor": f, "reach_km": sf.reach_km,
            "parent": {"offset": offset, "names": names, "tiles": under, "kind": above.kind,
                       "factor": above.factor,
                       "water_names": rs.parent_water_names(above.kind, sf.kind)},
            "crop": _crop_for_bounds(sf.frame, b, inputs["grid"], world),
            "config": inputs["config"], "seed": int(seed), "scales": dict(scales or {}),
            "season_weights": inputs["season_weights"],
            "season_samples": inputs["season_samples"],
            "path": layout.tile_path(sf, tile["id"]), "detail": detail,
            "edits": reaching(edits, sf.frame, b[0], b[1], b[2], b[3], radius_km)
            if edits and mode in ("build", "survey") else []}
        if task["edits"] and getattr(inputs["grid"], "plane", False):
            # Laid in a flat sheet's km: a tile laid on a sphere before is
            # built again (continent_sculpt.SHEET_STROKES).
            task["sheet_strokes"] = SHEET_STROKES
        if mode == "water":
            # The ground every tile of this step stored round the window.
            task["path"] = layout.water_path(sf, tile["id"])
            task["water"] = dict(inputs.get("water") or {},
                                 world_seed=int(inputs["config"].get("seed") or 0),
                                 archives=[(t["id"], t["path"]) for t in own
                                           if t["bounds"][0] < b[1] and t["bounds"][1] > b[0]
                                           and t["bounds"][2] < b[3] and t["bounds"][3] > b[2]])
        if mode == "build" and inputs.get("crisp_edges"):
            # A crisp island's edge is the tile's coast (world/crisp_coasts.py).
            task["crisp_edges"] = inputs["crisp_edges"]
        if mode == "build" and inputs.get("landforms"):
            # The world's landforms this step's cells resolve
            # (world/landform_relief.py).
            from .landform_relief import reaching as landforms_reaching
            near = landforms_reaching(inputs["landforms"], sf.frame, b[0], b[1], b[2], b[3])
            if near:
                task["landforms"] = near
        if mode == "water" and edits:
            # The stamped lakes whose bowls the ground holds hold their water.
            kept_lakes = [op for op in reaching(edits, sf.frame, b[0], b[1], b[2], b[3],
                                                radius_km) if keeps_lake(op)]
            if kept_lakes:
                task["kept_lakes"] = kept_lakes
        out.append(task)
    return out


def _first_tasks(world_dir: str, rid: str, level: str, sf: rm.StepFrame, inputs, scales,
                 mode: str, tiles, edits: Sequence[Mapping[str, Any]] = ()
                 ) -> List[Dict[str, Any]]:
    tasks = cg._tasks(world_dir, 0, sf, inputs, scales, mode, tiles,
                      path_for=lambda tile_id: tile_path(world_dir, rid, level, 0, tile_id),
                      water_for=lambda tile_id: water_path(world_dir, rid, level, 0, tile_id),
                      edits=edits)
    detail = step_detail(sf)
    for task in tasks:
        task["detail"] = detail
        task["subcell_relief"] = "native_ground_m" in inputs
        # A region's tiles are near-equal, not the continent's squares.
        task["tile_cells"] = list(sf.tile_cells)
    return tasks


def _with_drawing(tasks: List[Dict[str, Any]], drawing: Optional[Mapping[str, Any]]
                  ) -> List[Dict[str, Any]]:
    """Tasks of a region built from the author's own map carry where it is."""
    if drawing:
        for task in tasks:
            task["drawing"] = dict(drawing)
    return tasks


def _scale_land(grid, sf: rm.StepFrame, land: np.ndarray) -> np.ndarray:
    """The world's land cells whose centres lie on the first step's frame,
    or within two world cells of it (a region smaller than a world cell
    still takes its relief from the cells round it)."""
    f = sf.frame
    margin = 2.0 * rm.world_cell_km(grid)
    x, y = f.forward_km(grid.lat2d_deg, grid.lon2d_deg)
    with np.errstate(invalid="ignore"):
        inside = ((x >= f.x_min_km - margin) & (x < f.x_min_km + f.w * f.cell_km + margin)
                  & (y <= f.y_max_km + margin) & (y > f.y_max_km - f.h * f.cell_km - margin))
    return np.asarray(land, dtype=bool) & inside


def _small_region_ground(grid, first, shape):
    """Return native indices for a sub-cell region and its boundary halo.

    A region narrower than a native cell can lie wholly between native
    centres. Its height samples are the cells it intersects. Extend the edge
    heights into the solver halo on the same side of the shoreline.
    """
    if shape is None or shape.side_km >= rm.world_cell_km(grid):
        return None
    # At the pole longitudes converge. The disc and polar-cap solver owns
    # those reads and keeps its grouped means.
    if abs(shape.lat0) + 2 * 180 / grid.h >= 90:
        return None
    x0, x1, y0, y1 = shape.bounds_km
    lat, lon = first.frame.inverse_km(*np.meshgrid(np.linspace(x0, x1, 17),
                                                   np.linspace(y0, y1, 17)))
    rows = np.clip(np.floor((90 - lat) * grid.h / 180).astype(int), 0, grid.h - 1)
    lon = shape.lon0 + (lon - shape.lon0 + 180) % 360 - 180
    cols = np.floor((lon + 180) * grid.w / 360).astype(int)
    # Include the crop margin, the working blocks outside the frame and
    # the wider index range of longitude cells at high latitudes.
    pad = 12
    xpad = min(grid.w // 2, int(np.ceil(pad / np.cos(np.deg2rad(np.max(np.abs(lat)))))))
    rr = np.arange(max(0, rows.min() - pad), min(grid.h, rows.max() + pad + 1))
    # Each destination column occurs once, including across the dateline.
    c0 = max(cols.min() - xpad, (cols.min() + cols.max() - grid.w + 1) // 2)
    cc = np.arange(c0, min(cols.max() + xpad + 1, c0 + grid.w))
    return np.ix_(rr, cc % grid.w), np.ix_(rr.clip(rows.min(), rows.max()),
                                            cc.clip(cols.min(), cols.max()) % grid.w)


def _read_world(world_dir: str, grid, first: rm.StepFrame,
                edits: Sequence[Mapping[str, Any]] = (), shape=None) -> Dict[str, Any]:
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool)
    edges = _small_region_ground(grid, first, shape)
    inputs = cg.world_inputs(world_dir, grid, _scale_land(grid, first, land), edits,
                             ground_edges=edges)
    if edges is not None:
        # Keep the few actual native samples separate from the padded
        # stencil so a change of world ground can be told from a stroke
        # painted on the region. Folds were already taken out of these.
        rows, cols = edges[1]
        inputs["native_ground_m"] = inputs["fields"]["elevation"][
            np.ix_(np.unique(rows), np.unique(cols))].ravel().tolist()
    # A disc's hub is its globe's pole: its climate and ground read
    # smoothed round it.
    from .config import load_saved_config
    from .disc_shape import (HUB_GROUP_FIELD, hub_groups, is_disc, round_hub_water,
                             smooth_ground_round_pole, smooth_round_pole)
    cfg = load_saved_config(inputs["config"])[0]
    smooth_round_pole(inputs["fields"], cfg)
    smooth_ground_round_pole(inputs["fields"], cfg)
    # Its small lakes and salt pans there are drawn round, not as slivers,
    # and its slivers' means are held together.
    round_hub_water(inputs["fields"], cfg, float(grid.radius_km))
    if is_disc(cfg):
        inputs["fields"][HUB_GROUP_FIELD] = hub_groups(int(grid.h), int(grid.w))
    return inputs


# ---------------------------------------------------------------------------
# Generating
# ---------------------------------------------------------------------------

def _save(world_dir: str, rid: str, level: str, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(build_path(world_dir, rid, level), record)


# ---------------------------------------------------------------------------
# What a tile reads, and when that has changed
# ---------------------------------------------------------------------------
#
# A world rebuilt after any edit, however far away, moves every cell's
# climate and water a little (its climate is solved over the whole planet):
# rain by under a millimetre in thousands, heights by a millimetre, the
# world's statistics (its law of stream order, its landform thresholds) by
# a fifth of a percent, and it numbers its aquifers again
# (docs/scientific-evidence/region-local-2026-10-30). A tile is kept while
# what it reads moves less than the tolerances below; its frame, rules,
# seed, yardsticks and strokes, which cells the step above stores and the
# ground of its own step's tiles must not move at all.

#: Heights a tile reads are unchanged while every cell moves less than this
#: (or two of the height steps the procedural tile above keeps them to, when
#: coarser: built again, it may keep them to other steps of a new range).
HEIGHT_TOLERANCE_M = 0.02
HEIGHT_FIELDS = frozenset({"elevation", "hydrology_routing_elevation_m", "_lake_level_m",
                           "_ridge_broad_m", "_sea_floor_bound_m"})
#: Every other measure is unchanged while each cell moves less than this
#: share of its own size plus a tenth of the largest the read holds. A far
#: edit moves the world's groundwater and rivers by up to a tenth of it.
RELATIVE_TOLERANCE = 0.01
FLOOR_SHARE = 0.1
#: The world's own statistics a tile reads, unchanged within this share.
STATISTICS_TOLERANCE = 0.01
#: A class (a river, a flow direction, land) is unchanged while no more than
#: this share of the read's cells change it: a flat cell's direction flipping
#: on ground that moved a fraction of a millimetre. A small read (the
#: world's cells round a tile) holds its classes exactly.
CLASS_SHARE = 1e-4
#: Aquifer grouping numbers can be normalized within a read. Water feature
#: IDs cannot: a tile stores and publishes its parent's actual identity.
#: Stable basin/lake anchors must be compared exactly, even when a new
#: feature occupies the same footprint as the one that disappeared.
LABEL_FIELDS = frozenset({"aquifer_id"})
IDENTITY_FIELDS = frozenset({"lake_id", "depression_id", "drainage_basin_id"})
#: Each tile's reads as it was last built, per pass, under its step's folder.
INPUTS_DIR = "inputs"


def inputs_path(world_dir: str, rid: str, level: str, step: int, mode: str,
                tile_id: str) -> str:
    """What a tile's ``mode`` pass (build, water, surface) read when it last
    ran: the reference its reads are measured against. A survey reads what
    its tile's build reads, and is measured against the build's."""
    return os.path.join(step_dir(world_dir, rid, level, step), INPUTS_DIR, mode,
                        f"{tile_id}{cg.TILE_SUFFIX}")


def _labels(value: np.ndarray) -> np.ndarray:
    """Labels by their rank among the read's own: the same cells sharing
    the same labels in the same order read the same."""
    return np.unique(value, return_inverse=True)[1].reshape(value.shape).astype(np.int64)


def _numbers(value: Any, path: str, out: Dict[str, float]) -> Any:
    """``value`` with every number moved into ``out`` (by its path), leaving
    the shape and the words."""
    if isinstance(value, Mapping):
        return {k: _numbers(v, f"{path}.{k}", out) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_numbers(v, f"{path}[{i}]", out) for i, v in enumerate(value)]
    if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
        out[path] = float(value)
        return "#"
    return value


def _near_deltas(task: Mapping[str, Any], deltas: Sequence[Mapping[str, float]]) -> list:
    """The world's deltas a tile's water can lay on its ground: those whose
    mouth lies within its window and the reach the water pass looks
    (``continent_hydrology._delta_plains``), with room to spare."""
    from .frames import LAEAFrame
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    factor = int(task["factor"])
    r0, r1, c0, c1 = rs.window_bounds(task["tile"], factor)
    near = 2.0 * factor * frame.cell_km
    out = []
    for delta in deltas:
        x, y = frame.forward_km(np.array(delta["lat"]), np.array(delta["lon"]))
        x, y = float(x), float(y)
        if not (np.isfinite(x) and np.isfinite(y)):
            continue
        if (frame.x_min_km + c0 * frame.cell_km - near <= x
                <= frame.x_min_km + c1 * frame.cell_km + near
                and frame.y_max_km - r1 * frame.cell_km - near <= y
                <= frame.y_max_km - r0 * frame.cell_km + near):
            out.append(dict(delta))
    return out


def _above_window(task: Mapping[str, Any], reader=rs.read_tile_fields):
    """What a finer step's tile reads of the step above: its ground, water
    and surface under the tile's window's parent blocks and the ring of them
    its water reads."""
    parent = task["parent"]
    f = int(task["factor"])
    b = rs.window_bounds(task["tile"], f)
    ring = rs.WATER_MARGIN_BLOCKS
    off_r, off_c = (int(v) for v in parent["offset"])
    need = [off_r + b[0] // f - ring, off_r + b[1] // f + ring,
            off_c + b[2] // f - ring, off_c + b[3] // f + ring]
    names = tuple(dict.fromkeys(["elevation", "land", *parent["names"],
                                 *(parent.get("water_names") or ())]))
    if parent.get("kind") == "procedural":
        names += (rs.HEIGHT_STEP_FIELD,)
    return rs.read_window(parent["tiles"], need, names, reader=reader)


#: A step keeps the yardstick it was built with while the one measured now is
#: within this many of continent_generation.yardstick's steps of it.
YARDSTICK_HOLD_STEPS = 1


def held_yardstick(measured: float, held: Any) -> float:
    """The yardstick a step builds with: the one it was built with, while the
    one measured now is within :data:`YARDSTICK_HOLD_STEPS` of it, else the
    one measured.

    A yardstick is part of every tile's exact key, so a stroke beside a tile
    that moved the step's yardstick by one step (a 99th percentile of stream
    power, the spread of the heights) built every tile of the step again,
    and every finer tile under them. Held, the tiles the stroke does not reach
    are kept. The yardstick is still the one measured to within a step, so
    edits cannot drift it away; taking the edit away gives the measured one
    back, and with it the region's bytes.
    """
    try:
        held = float(held)
    except (TypeError, ValueError):
        return measured
    if not (measured > 0.0 and held > 0.0 and np.isfinite(held)):
        return measured
    apart = abs(np.log2(measured / held)) * cg.YARDSTICK_STEPS
    return held if apart <= YARDSTICK_HOLD_STEPS + 1e-6 else measured


def _dilate(mask: np.ndarray, rows: int, cols, wrap: bool) -> np.ndarray:
    """``mask`` grown ``rows`` cells up and down and ``cols`` (one count, or
    one a row) along each row, the columns wrapping round a whole ring."""
    out = mask.copy()
    for d in range(1, int(rows) + 1):
        out[d:] |= mask[:-d]
        out[:-d] |= mask[d:]
    reach = np.broadcast_to(np.asarray(cols, dtype=np.int64), (mask.shape[0],))
    grown = out.copy()
    for d in range(1, int(reach.max(initial=0)) + 1):
        if wrap:
            east, west = np.roll(out, d, axis=1), np.roll(out, -d, axis=1)
        else:
            east, west = np.zeros_like(out), np.zeros_like(out)
            east[:, d:], west[:, :-d] = out[:, :-d], out[:, d:]
        far = reach >= d
        grown[far] |= east[far] | west[far]
    return grown


def world_footprint(task: Mapping[str, Any]) -> Optional[np.ndarray]:
    """The world cells of a first-step ground or survey task's crop its tile
    reads, or None when that is the whole crop.

    A tile that reaches round a pole crops every column of the world's rows
    there (continent_tiles.crop_extent): each of a disc's four first-step
    tiles cut the whole polar cap, so an edit anywhere on the disc moved
    what all four read, and all four were built again after every edit. A
    tile reads the world at its fine cells and its parent blocks' centres
    (continent_tiles.world_crop_for) and in the 3 x 3 neighbourhoods round
    them; this is those cells grown by the margin a crop that does not ring
    the pole keeps (continent_tiles.WORLD_MARGIN, and one more), and on a
    disc's hub every group whose means are held together
    (disc_shape.hub_groups) whole, with the groups beside along its row that
    its ramps read (continent_terrain._ramp_groups), grown by the margin
    again to whole groups. A tile built from the same reads there is the
    same tile (docs/scientific-evidence/disc-tile-footprint-2026-11-13).

    A finer step's tile (one with a ``parent``) reads the world only at its
    parent blocks' centres and at the ring of blocks round them its water
    reads (region_steps._world_fields, water_crop; region_surface.surface_crop),
    each at its own cell or between it and the next: those cells and one
    more all round, however wide the crop's margin is. Its world cut to them,
    a World-map edit beside a small region that leaves the step above as it
    was keeps the finer tiles (docs/scientific-evidence/region-world-footprint-2026-11-13)."""
    if task.get("parent") is not None:
        return _nested_footprint(task)
    if task.get("mode") not in ("build", "survey"):
        return None
    from .continent_tiles import WORLD_MARGIN, TileWindow, WorldCrop
    from .disc_shape import HUB_GROUP_FIELD
    from .frames import LAEAFrame
    c = task["crop"]
    crop = WorldCrop(c["height"], c["width"], c["radius_km"], c["row0"], c["row1"],
                     c["col0"], c["ncols"], {})
    if not crop.full:
        # A crop not round a pole is the footprint and its margin already.
        return None
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    row, col = crop.cell_of(np.r_[window.lat.ravel(), window.coarse_lat.ravel()],
                            np.r_[window.lon.ravel(), window.coarse_lon.ravel()])
    read = np.zeros(crop.shape, dtype=bool)
    read[row, col] = True
    margin = WORLD_MARGIN + 1
    read = _dilate(read, margin, margin, wrap=True)
    groups = c["fields"].get(HUB_GROUP_FIELD)
    if groups is not None:
        groups = np.asarray(groups)
        spans = np.array([np.unique(r, return_counts=True)[1].max() for r in groups])
        for _ in range(2):
            read |= np.isin(groups, np.unique(groups[read]))
            read = _dilate(read, 0, spans, wrap=True)
        read |= np.isin(groups, np.unique(groups[read]))
        read = _dilate(read, margin, margin, wrap=True)
        read |= np.isin(groups, np.unique(groups[read]))
    return None if read.all() else read


def _nested_footprint(task: Mapping[str, Any]) -> Optional[np.ndarray]:
    """The world cells a finer step's tile reads (:func:`world_footprint`),
    or None when that is its whole crop."""
    from .continent_tiles import TileWindow, WorldCrop
    from .frames import LAEAFrame
    c = task.get("crop")
    if not c:
        return None
    crop = WorldCrop(c["height"], c["width"], c["radius_km"], c["row0"], c["row1"],
                     c["col0"], c["ncols"], {})
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    # The ring holds the parent blocks' own centres.
    lat, lon = rs._ring_points(window, rs.WATER_MARGIN_BLOCKS)
    row, col = crop.cell_of(np.r_[lat.ravel(), window.coarse_lat.ravel()],
                            np.r_[lon.ravel(), window.coarse_lon.ravel()])
    read = np.zeros(crop.shape, dtype=bool)
    read[row, col] = True
    # Read between a cell and the next (WorldCrop.bilinear), either way.
    read = _dilate(read, 1, 1, wrap=crop.full)
    return None if read.all() else read


def _outside_cleared(value: np.ndarray, footprint: np.ndarray) -> np.ndarray:
    """``value`` with the cells its tile does not read set alike (NaN, or
    the type's least value), so they never read as moved."""
    value = np.asarray(value)
    if value.dtype.kind in "fc":
        fill = np.nan
    elif value.dtype.kind == "b":
        fill = False
    else:
        fill = np.iinfo(value.dtype).min
    return np.where(footprint, value, np.asarray(fill).astype(value.dtype)).astype(value.dtype)


def task_reads(task: Mapping[str, Any], own: Optional[Mapping[str, Optional[str]]] = None,
               *, parent_reader=rs.read_tile_fields
               ) -> Dict[str, Any]:
    """What one tile's pass reads, split in two: ``key``, a digest of what
    must hold exactly (the frame, rules, seed, yardsticks and strokes, which
    cells the step above stores, and ``own``: the digests of its own step's
    archives a water or surface pass reads, by tile id), and ``arrays`` and
    ``statistics``, read within a tolerance (:func:`reads_hold`): the
    world's fields cut to its window and the step above's under it (labels
    by their order, :func:`_labels`), and the world's statistics. A ground or
    survey pass leaves out what only the water reads
    (``continent_generation.water_only_fields``)."""
    digest = hashlib.sha256()
    routed = task.get("mode") in ("water", "surface")
    skipped = frozenset() if routed else cg.water_only_fields()
    statistics: Dict[str, float] = {}
    arrays: Dict[str, np.ndarray] = {}
    plain = {k: v for k, v in task.items()
             if k not in ("path", "crop", "water", "surface", "parent", "config", "ridge",
                          "landform_thresholds")}
    # Where the world lies is not what it holds: a copied world keeps its tiles.
    # A two-sided disc's settings count only when they differ from every
    # other world's, so no saved tile's key moves (world/disc_faces.py).
    plain["config"] = disc_shape.without_face_defaults(
        {k: v for k, v in (task.get("config") or {}).items() if k != "out_dir"})
    for name in ("ridge", "landform_thresholds"):
        if name in task:
            plain[name] = _numbers(task[name], name, statistics)
    if routed and task.get("water") is not None:
        water = {k: v for k, v in task["water"].items() if k not in ("archives", "deltas")}
        water["order_fit"] = _numbers(list(water.get("order_fit") or []), "order_fit",
                                      statistics)
        deltas = _near_deltas(task, task["water"].get("deltas") or [])
        water["deltas"] = [{"lat": d["lat"], "lon": d["lon"]} for d in deltas]
        for i, delta in enumerate(deltas):
            statistics[f"deltas[{i}].reach_km"] = float(delta["reach_km"])
        plain["water"] = water
    crop = task["crop"]
    plain["crop"] = {k: crop[k] for k in ("height", "width", "radius_km", "row0", "row1",
                                          "col0", "ncols")}
    known = None
    # Only the world cells the tile reads (world_footprint) are measured.
    footprint = world_footprint(task)
    fields = {f"crop/{name}": value if footprint is None else _outside_cleared(value, footprint)
              for name, value in crop["fields"].items() if name not in skipped}
    if task.get("parent") is not None:
        parent = task["parent"]
        # Where the step above's archives lie is not what they hold.
        plain["parent"] = {**{k: v for k, v in parent.items() if k != "tiles"},
                           "tiles": [{k: v for k, v in tile.items()
                                      if k not in ("path", "water", "surface")}
                                     for tile in parent["tiles"]]}
        above, known = _above_window(task, parent_reader)
        fields.update({f"above/{name}": value for name, value in above.items()})
    for name, value in fields.items():
        value = np.asarray(value)
        arrays[name] = _labels(value) if name.split("/", 1)[1] in LABEL_FIELDS else value
    digest.update(json.dumps(plain, sort_keys=True, default=cg._plain).encode("utf-8"))
    if known is not None:
        digest.update(np.packbits(np.ascontiguousarray(known)).tobytes())
        digest.update(json.dumps(list(known.shape)).encode("utf-8"))
    if own is not None:
        digest.update(json.dumps(sorted(own.items())).encode("utf-8"))
    return {"key": digest.hexdigest(), "arrays": arrays, "statistics": statistics}


def _tolerance(name: str, held: np.ndarray) -> np.ndarray:
    """How far each cell of a measure may move and read the same."""
    held = held.astype(np.float64)
    finite = np.isfinite(held)
    if name.split("/", 1)[1] in HEIGHT_FIELDS:
        span = float(np.ptp(held[finite])) if finite.any() else 0.0
        return np.full(held.shape, max(HEIGHT_TOLERANCE_M, 2.0 * span / rs.HEIGHT_STEPS))
    size = float(np.abs(held[finite]).max()) if finite.any() else 0.0
    return RELATIVE_TOLERANCE * (np.abs(np.where(finite, held, 0.0)) + FLOOR_SHARE * size)


def reads_hold(path: str, reads: Mapping[str, Any], same_key: bool = True) -> bool:
    """Whether a tile's reads are those it was last built from
    (``path``, :func:`write_reads`): the same key (unless not ``same_key``:
    a survey against its tile's build), every measure within its tolerance
    of the one it read then, and every class but a few cells
    (:data:`CLASS_SHARE`) the same. A reference that is not there holds
    nothing."""
    moved = reads_moved(path, reads, same_key=same_key)
    if moved is None:
        return False
    for name, cells in moved.items():
        if name.rsplit("/", 1)[-1] not in IDENTITY_FIELDS \
                and np.asarray(reads["arrays"][name]).dtype.kind not in "fc" \
                and np.count_nonzero(cells) <= CLASS_SHARE * cells.size:
            continue
        if cells.any():
            return False
    return True


def reads_moved(path: str, reads: Mapping[str, Any], same_key: bool = True
                ) -> Optional[Dict[str, np.ndarray]]:
    """Where each of a tile's reads moved from the reference at ``path``
    (:func:`write_reads`): per read, the cells past its tolerance (a class:
    the cells that changed it). None when the reference is not there or
    cannot stand for these reads at all: another key (unless not
    ``same_key``), other statistics or statistics past their tolerance,
    other reads, shapes or types."""
    if not os.path.isfile(path):
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            held = {name: np.asarray(data[name]) for name in data.files}
    except (OSError, ValueError, zipfile.BadZipFile):
        return None
    meta = json.loads(bytes(held.pop("_reads", np.zeros(0, np.uint8))).decode("utf-8") or "{}")
    if (same_key and meta.get("key") != reads["key"]) or set(meta.get("statistics") or {}) \
            != set(reads["statistics"]) or set(held) != set(reads["arrays"]):
        return None
    for name, then in (meta.get("statistics") or {}).items():
        now = reads["statistics"][name]
        if abs(now - then) > STATISTICS_TOLERANCE * max(abs(now), abs(then)):
            return None
    step = f"above/{rs.HEIGHT_STEP_FIELD}"
    out: Dict[str, np.ndarray] = {}
    for name, now in reads["arrays"].items():
        then = held[name]
        if then.shape != np.shape(now) or then.dtype != np.asarray(now).dtype:
            return None
        if name == step:
            # How finely the heights above are kept, not what they are.
            continue
        if then.dtype.kind not in "fc":
            out[name] = then != now
            continue
        now = np.asarray(now, dtype=np.float64)
        then64 = then.astype(np.float64)
        finite = np.isfinite(now)
        moved = finite != np.isfinite(then64)
        tolerance = _tolerance(name, then)
        if name == "above/elevation" and step in held:
            tolerance = np.maximum(tolerance, 2.0 * np.maximum(
                held[step], np.asarray(reads["arrays"][step])))
        out[name] = moved | (np.abs(np.where(finite, now - then64, 0.0)) > tolerance)
    return out


def write_reads(path: str, reads: Mapping[str, Any]) -> None:
    """Keep what a tile's pass read, as the reference its next reads are
    measured against."""
    meta = json.dumps({"key": reads["key"], "statistics": reads["statistics"]},
                      sort_keys=True).encode("utf-8")
    cg.write_archive(path, {**reads["arrays"], "_reads": np.frombuffer(meta, dtype=np.uint8)})


def _own_reads(task: Mapping[str, Any]) -> List[str]:
    """The ids of the tiles of its own step a water or surface task reads."""
    if task.get("mode") == "water":
        return [tile_id for tile_id, _path in (task.get("water") or {}).get("archives") or []]
    if task.get("mode") == "surface":
        return [tile_id for tile_id, _path in (task.get("surface") or {}).get("archives") or []]
    return []


def unjoined_path(world_dir: str, rid: str, level: str, step: int, tile_id: str) -> str:
    """A procedural tile's ground as it was built, before its rivers were
    joined across the step's seams: kept tiles start from it again."""
    return os.path.join(step_dir(world_dir, rid, level, step), UNJOINED_DIR,
                        f"{tile_id}{cg.TILE_SUFFIX}")


def _all_held(world_dir: str, rid: str, level: str, steps: Sequence[rm.StepFrame],
              stored: Mapping[str, Any]) -> bool:
    """Whether every archive a finished build recorded is as it recorded."""
    stored_steps = stored.get("steps") or []
    if len(stored_steps) != len(steps):
        return False
    for sf, entry in zip(steps, stored_steps):
        tiles = {t["id"]: t for t in entry.get("tiles") or []}
        for tile in sf.tiles:
            held = tiles.get(tile["id"]) or {}
            if not held.get("digest") or cg.file_digest(
                    tile_path(world_dir, rid, level, sf.step, tile["id"])) != held["digest"]:
                return False
            if sf.kind == "simulated":
                # Water routed by other rules is routed again.
                if held.get("water_algorithm") != WATER_ALGORITHM:
                    return False
                if cg.file_digest(water_path(world_dir, rid, level, sf.step, tile["id"])) \
                        != held.get("water_digest"):
                    return False
                from .region_surface import surface_path
                if cg.file_digest(surface_path(world_dir, rid, level, sf.step, tile["id"])) \
                        != held.get("surface_digest"):
                    return False
    return True


def _anchor_key(task, native_basis, current_key):
    """A stroke can blend into a saved tile built on the same native ground."""
    # The tile's ground with no strokes laid (nor the sheet's measure of them).
    bare = {**{k: v for k, v in task.items() if k != "sheet_strokes"}, "edits": []}
    base = task_reads(bare)["key"] if task.get("edits") else current_key
    return _key(base, native_basis) if native_basis else base


def _changes_kept_local(here: str, sf: rm.StepFrame, tasks: Sequence[Mapping[str, Any]],
                        built: Mapping[str, Mapping[str, Any]], planet_radius_km: float,
                        native_basis: Optional[str] = None) -> bool:
    """Whether every tile of a simulated step (its folder ``here``) that
    ``tasks`` would build again (its key or reads moved from those of its
    ``built`` record) keeps its change to a window round strokes
    (world/region_confine.py), and one does."""
    local = False
    for task in tasks:
        tile_id = task["tile"]["id"]
        reads = task_reads(task)
        record = built.get(tile_id) or {}
        reference = os.path.join(here, INPUTS_DIR, "build", f"{tile_id}{cg.TILE_SUFFIX}")
        if record.get("key") == reads["key"] and reads_hold(reference, reads):
            continue
        if rcf.seeds(here, sf, task, reads, _anchor_key(task, native_basis, reads["key"]),
                     planet_radius_km) is None:
            return False
        local = True
    return local


def _blocks_of(sf: rm.StepFrame, path: str, grid) -> np.ndarray:
    """The blocks an archive's cells keep their mean over (region_confine.mean_blocks)."""
    return rcf.mean_blocks(sf, cg.read_tile(path, ["window"])["window"], grid)


def _water_identity_key(reads: Mapping[str, Any]) -> str:
    """Exact native and parent feature IDs inside this water tile's footprint."""
    digest = hashlib.sha256()
    for name, field in sorted(reads["arrays"].items()):
        if name.rsplit("/", 1)[-1] in IDENTITY_FIELDS:
            value = np.ascontiguousarray(field)
            digest.update(json.dumps([name, value.shape, value.dtype.str]).encode())
            digest.update(value)
    return digest.hexdigest()


def _confine_pass(world_dir: str, rid: str, level: str, sf: rm.StepFrame, tile_id: str,
                  kind: str, tile: Dict[str, Any], grid, *,
                  identity_key: Optional[str] = None) -> None:
    """A simulated tile's water or surface (``kind``), just made again whole,
    kept to the window its ground (and water) is kept to, grown where it
    turned a river or a lake, when there is one (world/region_confine.py);
    else taken whole as its anchor. ``tile`` is its build record, updated."""
    from .region_surface import surface_path
    here = step_dir(world_dir, rid, level, sf.step)
    path = (water_path if kind == "water" else surface_path)(world_dir, rid, level, sf.step,
                                                             tile_id)
    field = f"{kind}_digest"
    kept_to = None
    if rcf.anchored(here, tile_id, kind, identity_key=identity_key):
        kept_to = rcf.confine(here, tile_id, kind, path, None, sf.frame.cell_km,
                              _blocks_of(sf, path, grid))
    if kept_to is not None:
        tile[field] = kept_to["digest"]
        tile[f"{kind}_bytes"] = kept_to["bytes"]
    else:
        rcf.adopt(here, tile_id, kind, path, tile.get(field), identity_key=identity_key)


# ---------------------------------------------------------------------------
# High and Ultra where the author looks
# ---------------------------------------------------------------------------
#
# Finer detail here, on a region map: a finer level is built under the view
# only, as a continent's Fine and Finest are (world/continent_detail.py),
# within the same kind of disk budget, and drawn over the level below it
# where it is built (world/region_views.py). Free finer detail moves the
# level to the Trash (:func:`delete`).

#: The region's own finer-detail record, beside its region.json: the disk
#: budget the author chose.
DETAIL_NAME = "detail.json"
#: The levels a region builds under a window.
FINER = rm.LEVEL_ORDER[1:]


def detail_path(world_dir: str, rid: str) -> str:
    return os.path.join(rm.region_dir(world_dir, rid), DETAIL_NAME)


def budget_bytes(world_dir: str, rid: str) -> int:
    """The disk the region's finer levels may take under windows."""
    from .continent_detail import DEFAULT_BUDGET_BYTES
    from .manifest import read_json
    stored = read_json(detail_path(world_dir, rid), None)
    value = stored.get("budget_bytes") if isinstance(stored, Mapping) else None
    return int(value) if isinstance(value, int) and value > 0 else DEFAULT_BUDGET_BYTES


def set_budget(world_dir: str, rid: str, budget_mb: Any) -> int:
    """Keep the author's finer-detail budget for the region (one of
    continent_detail.BUDGET_CHOICES_MB)."""
    from .continent_detail import clean_budget
    from .manifest import atomic_write_json
    rm.read_spec(world_dir, rid)
    budget = clean_budget(budget_mb)
    atomic_write_json(detail_path(world_dir, rid), {"budget_bytes": budget})
    return budget


def finer_disk_bytes(world_dir: str, rid: str) -> int:
    """What the region's High and Ultra levels take on disk."""
    from .manifest import read_json
    total = 0
    for level in FINER:
        stored = read_json(build_path(world_dir, rid, level), None)
        if isinstance(stored, Mapping):
            total += _disk_bytes(stored.get("steps") or [])
    return total


def plan_window(world_dir: str, rid: str, level: str, window: Sequence[float],
                budget: Optional[int] = None, *, plan: Optional[Mapping[str, Any]] = None,
                stored: Any = False) -> Dict[str, Any]:
    """What a build of ``level`` under ``window`` (``[x0, x1, y0, y1]`` km on
    the region's plane) takes: the finest step's tiles there, nearest its
    middle first, each with the tiles of the steps above it reads, while the
    tiles not yet built fit the region's finer-detail budget (``budget``
    bytes; the one the author chose by default). ``steps`` are the level's
    steps with those tiles (region_maps.under_window); ``new`` counts the
    tiles not built yet, ``left_out`` the tiles the budget leaves out."""
    from .manifest import read_json
    if plan is None:
        plan = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)
    if stored is False:
        stored = read_json(build_path(world_dir, rid, level), None)
    steps = plan["steps"]
    budget = budget_bytes(world_dir, rid) if budget is None else int(budget)
    have: List[set] = [set() for _ in steps]
    if isinstance(stored, Mapping) and record_current(world_dir, {**stored,
                                                                  "status": "generated"}):
        for k, entry in enumerate((stored.get("steps") or [])[:len(steps)]):
            have[k] = {t["id"] for t in entry.get("tiles") or [] if t.get("digest")}
    room = budget - finer_disk_bytes(world_dir, rid)
    wanted = rm.tiles_under(steps[-1], window)
    chosen: List[str] = []
    taken: List[set] = [set() for _ in steps]
    left_out = 0
    for tile_id in wanted:
        chain = rm.under_window(steps, [tile_id])
        new = [[t for t in sf.tiles if t["id"] not in have[k] and t["id"] not in taken[k]]
               for k, sf in enumerate(chain)]
        cost = sum(rm._core_cells(tiles) * rm.DISK_BYTES_PER_CELL[rm.cost_kind(sf)]
                   for tiles, sf in zip(new, chain))
        if cost > room:
            left_out += 1
            continue
        room -= cost
        chosen.append(tile_id)
        for k, tiles in enumerate(new):
            taken[k].update(t["id"] for t in tiles)
    return {"steps": rm.under_window(steps, chosen), "wanted": len(wanted),
            "chosen": len(chosen), "left_out": left_out,
            "new": sum(len(ids) for ids in taken), "budget_bytes": budget}


def _asked(asked: Mapping[str, Any]) -> Dict[str, int]:
    return {k: int(asked[k]) for k in ("wanted", "chosen", "left_out", "new", "budget_bytes")}


def generate(world_dir: str, rid: str, level: str, *,
             progress: Optional[Callable[[float, str], None]] = None,
             stop: Optional[Callable[[], bool]] = None, log: Optional[Callable[[str], None]] = None,
             workers: Optional[int] = None, room: Optional[Mapping[str, int]] = None,
             window: Optional[Sequence[float]] = None,
             budget_bytes: Optional[int] = None,
             preview: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """Build (or finish building, or bring up to date) a region's detail
    ``level``. Raises :class:`RegionRefused` when the level will not fit
    this machine. Returns the build record.

    A level built before keeps every tile whose reads hold
    (:func:`task_reads`, :func:`reads_hold`: its rules and strokes exactly,
    its cut of the world and what it reads of the step above within a
    tolerance of what it read when built), step by step down to the finest;
    a step's water is routed again where the ground it reads was built
    again. A stroke on a small region reaches every tile of its simulated
    steps; each is solved again whole and keeps its change to a window round
    the stroke (world/region_confine.py), its yardsticks held while every
    tile built again does, so the finer tiles away from it read the ground
    they were built from and are kept
    (docs/scientific-evidence/region-stroke-window-2026-11-10).

    Under ``window`` (``[x0, x1, y0, y1]`` km on the region's plane) only
    the finest step's tiles there are built, nearest its middle first and
    within the region's finer-detail disk budget (:func:`plan_window`), and
    on every step above the tiles they read; the level's other tiles are
    kept as they were. Its record then says it is not ``whole``.

    ``preview`` receives the pictures of the region as it is built
    (:func:`_live_frames`), as a globe's build hands on its stages
    (world/live_preview.py); they are drawn beside the build and settled
    before this returns, however it ends."""
    from . import live_preview as lp
    finished = False
    try:
        from . import continent_generation as cg
        with cg.shared_tile_workers():
            record = _generate(world_dir, rid, level, progress=progress, stop=stop, log=log,
                               workers=workers, room=room, window=window,
                               budget_bytes=budget_bytes, preview=preview)
        finished = True
        return record
    finally:
        if preview is not None:
            lp.settle(world_dir, cancel=not finished)


#: A picture of the tiles landing is drawn at most this often (seconds),
#: and only once the one before is on disk.
LIVE_EVERY_SECONDS = 8.0
#: The view each picture of a region's build is drawn in: its ground as
#: the tiles leave it, and its natural colour once its surface and life are
#: classified (the stages of world/live_preview.py FRAMES). Its rain is a
#: chart's colours, not a picture of the place, so it is not shown.
LIVE_VIEWS = {"relief": "relief", "biomes": "natural_colour"}


def _live_frames(world_dir: str, rid: str, level: str, plan: Mapping[str, Any],
                 preview: Optional[Callable[[Dict[str, Any]], None]]):
    """``offer(stage, reached, force=False)``: hand the build window a
    picture of the region drawn from its steps up to ``reached``
    (region_views.live_picture), at most every :data:`LIVE_EVERY_SECONDS`
    unless ``force``; a no-op without ``preview``. The pictures are drawn
    on one thread beside the build, from the tiles on disk, and a picture
    that cannot be drawn is skipped: it never fails the build."""
    from . import live_preview as lp
    from .region_views import LIVE_LONG_PX, LIVE_SHORT_PX, live_picture, live_step, picture_size
    if preview is None:
        return lambda *_args, **_kwargs: None
    finest = plan["steps"][-1].frame
    sides = picture_size(finest.w, finest.h, LIVE_SHORT_PX, LIVE_LONG_PX)
    # (stage, step drawn from) of the pictures of finer steps: one that would
    # be drawn from the same step again shows nothing new.
    seen = set()

    def draw(stage, values):
        image = live_picture(world_dir, rid, level, plan, values["reached"], LIVE_VIEWS[stage])
        # A new name for each: the window loads a picture again only when
        # its name changes (live_preview.numbered_picture).
        return lp.numbered_picture(world_dir, "region", image)

    emit = lp.emitter(world_dir, preview, fields=False, draw=draw)
    last = {"at": None}

    def offer(stage: str, reached: int, force: bool = False) -> None:
        if reached > 0:
            key = (stage, live_step(plan["steps"], *sides, reached).step)
            if key in seen or key[1] == 0:
                return
            seen.add(key)
        now = time.monotonic()
        if not force and (not emit.idle() or (last["at"] is not None
                                              and now - last["at"] < LIVE_EVERY_SECONDS)):
            return
        last["at"] = now
        emit(stage, reached=int(reached))

    return offer


def _build_new_procedural_tile(task):
    # An unbuilt procedural tile has no old inputs to compare. Its worker
    # keeps the new reference alongside the tile before the parent publishes
    # either. This bounds live input grids by the number of running workers.
    reference = task.get("new_reference")
    if reference is None:
        return rs.run_nested_tile(task)
    task = dict(task)
    del task["new_reference"]
    result = rs.run_nested_tile(task)
    reads = task_reads(task)
    write_reads(reference, reads)
    return {**result, "reads_key": reads["key"]}


def _generate(world_dir: str, rid: str, level: str, *, progress, stop, log, workers, room,
              window, budget_bytes, preview) -> Dict[str, Any]:
    """:func:`generate`'s build."""
    from . import region_surface as rsf
    from .continent_sculpt import digest as edits_digest
    from .continent_sculpt import fold_records
    from .continents import generation_digest
    from .manifest import read_json
    progress = progress or (lambda _fraction, _label: None)
    stop = stop or (lambda: False)
    log = log or (lambda _line: None)
    started = time.perf_counter()
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    steps: List[rm.StepFrame] = plan["steps"]
    stored = read_json(build_path(world_dir, rid, level), None)
    asked = None
    if window is not None:
        if isinstance(stored, Mapping) and not record_current(world_dir,
                                                              {**stored, "status": "generated"}):
            # Built from another world or by other rules: nothing of it is
            # kept, or the tiles outside the window would stand stale.
            shutil.rmtree(level_dir(world_dir, rid, level), ignore_errors=True)
            stored = None
        asked = plan_window(world_dir, rid, level, window, budget_bytes, plan=plan,
                            stored=stored)
        steps = asked["steps"]
    # Each pool of workers reads this machine's memory again as it starts,
    # unless the caller said what room there is.
    fresh_room = room is None
    room = rm.machine_room(world_dir) if room is None else room
    est = rm.estimate(steps, room)
    if not est["fits"]:
        raise RegionRefused(est["refusal"]["message"])
    digest = generation_digest(world_dir)
    edits = fold_records(world_dir)
    stamp = edits_digest(edits)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = region_seed(int(config.get("seed") or 0), rid)
    algorithm = tile_algorithm(world_dir)
    # Pictures of a whole level as it builds; Finer detail here, built
    # under a window of a level already open, shows that level instead.
    offer = _live_frames(world_dir, rid, level, plan, preview if asked is None else None)
    stored_steps = (stored.get("steps") or []) if isinstance(stored, Mapping) else []
    if (isinstance(stored, Mapping) and stored.get("status") == "generated"
            and (stored.get("world") or {}).get("generation_digest") == digest
            and stored.get("edits") == stamp and stored.get("algorithm") == algorithm
            and stored.get("surface") == rsf.ALGORITHM
            and not _round_strokes(world_dir, stored)
            and _all_held(world_dir, rid, level, steps, stored)):
        # Built from this world and these strokes: nothing to do.
        progress(1.0, Text("The region map is ready"))
        return {**stored, "window": _asked(asked)} if asked else dict(stored)
    record: Dict[str, Any] = {
        "schema_version": rm.SCHEMA_VERSION, "algorithm": algorithm,
        "framing": rm.ALGORITHM, "surface": rsf.ALGORITHM, "region": rid, "level": level,
        "world": {"generation_digest": digest}, "edits": stamp, "seed": seed,
        "status": "partial",
        **({"sheet_strokes": SHEET_STROKES} if sheet_for(world_dir) is not None else {}),
        "estimate": {k: est[k] for k in ("seconds", "disk_bytes", "peak_bytes_per_worker",
                                            "peak_bytes", "workers")},
        "steps": [], "timings": {}}
    # A built level is drawn as it was built while it is updated, each of
    # its finest tiles taken in as it lands (shown_record); a build under a
    # window leaves the rest of the level as it was and is drawn over it.
    shown = shown_record(world_dir, rid, level) if asked is None else None
    if shown is not None:
        _show(world_dir, rid, level, shown)
    weights = [rm.solved_cells(sf) * rm.SECONDS_PER_CELL[rm.cost_kind(sf)] for sf in steps]
    # The seams, reach graph and checks after the tiles keep their share of
    # the bar, so the time left read from it is not spent before them.
    total_weight = max(sum(weights) + steps[-1].cells * rm.FINISH_SECONDS_PER_CELL, 1e-9)
    inputs: Optional[Dict[str, Any]] = None
    # What every step's tiles share whatever the world holds: the framing,
    # the rules, the seed and the extent. Each tile is then kept or built
    # again by its own task.
    from .region_drawing import ALGORITHM as DRAWING_ALGORITHM, task_drawing
    # A region built from the author's own map holds it at every step.
    drawing = task_drawing(world_dir, spec)
    frame_key = _key(rm.ALGORITHM, algorithm, seed, level, spec["extent"],
                     *([DRAWING_ALGORITHM, drawing["digest"]] if drawing else []))
    built_all: List[Dict[str, Any]] = []
    counts_by_step: List[Dict[str, int]] = []
    # Whether this update kept every simulated tile it built again to a
    # window round its strokes (world/region_confine.py): the finer steps'
    # changes then lie under those windows, and their yardsticks hold.
    windows = {"kept": False, "whole": False}
    native_basis = None
    for k, sf in enumerate(steps):
        before = sum(weights[:k]) / total_weight
        share = weights[k] / total_weight
        detail = step_detail(sf)
        key = _key(frame_key, sf.describe(), detail)
        old = stored_steps[k] if k < len(stored_steps) else None
        same = isinstance(old, Mapping) and old.get("inputs") == key
        candidates: Dict[str, Dict[str, Any]] = {}
        surveys: Dict[str, Dict[str, Any]] = {}
        if same:
            for tile in old.get("tiles") or []:
                if isinstance(tile.get("survey"), Mapping):
                    surveys[tile["id"]] = dict(tile["survey"])
                if tile.get("key") and tile.get("digest"):
                    candidates[tile["id"]] = dict(tile)
        else:
            # Framed or made by other rules: nothing of it is reused, and
            # the level is no longer drawn as it was.
            shutil.rmtree(step_dir(world_dir, rid, level, sf.step), ignore_errors=True)
            if shown is not None:
                shown = None
                _show(world_dir, rid, level, None)
        routed = sf.kind == "simulated"
        procedural = sf.kind == "procedural"
        finest = k == len(steps) - 1
        tiles_by_id = {t["id"]: {**t, "digest": None} for t in sf.listed}
        if same and asked:
            # Under a window, the tiles it does not take stay as they were.
            taken = {t["id"] for t in sf.tiles}
            for tile in old.get("tiles") or []:
                if tile.get("id") in tiles_by_id and tile["id"] not in taken:
                    tiles_by_id[tile["id"]] = dict(tile)
        entry = {**sf.describe(), "detail": detail, "inputs": key, "scales": None,
                 "surface_detail": rsf.surface_detail(sf),
                 "tiles": [tiles_by_id[t["id"]] for t in sf.listed]}
        record["steps"].append(entry)

        def publish():
            entry["tiles"] = [tiles_by_id[t["id"]] for t in sf.listed]
            _save(world_dir, rid, level, record)
            if shown is not None and finest:
                # Each of the finest step's tiles that has landed whole (its
                # ground, and a simulated step's water and surface) is drawn
                # from now on; the others as they were built. The steps above
                # are all built by now.
                then = ({t["id"]: t for t in shown["steps"][k].get("tiles") or []}
                        if k < len(shown.get("steps") or []) else {})
                tiles = []
                for t in sf.listed:
                    now = tiles_by_id[t["id"]]
                    landed = bool(now.get("digest")) and (not routed
                                                          or bool(now.get("surface_digest")))
                    tiles.append(now if landed or t["id"] not in then else then[t["id"]])
                _show(world_dir, rid, level, {**shown, "steps": [*record["steps"][:k],
                                                                 {**entry, "tiles": tiles}]})

        if inputs is None:
            progress(before + 0.01 * share, Text("Reading the world for the region map…"))
            # The strokes' folds are taken out of the world's heights the
            # tiles read, and laid whole where they were painted.
            inputs = _read_world(world_dir, plan["grid"], steps[0], edits, plan["shape"])
            native = inputs.get("native_ground_m")
            if native is not None:
                last = (stored or {}).get("native_ground_m", [])
                held = len(last) == len(native) and np.allclose(last, native, rtol=0.0,
                                                                atol=HEIGHT_TOLERANCE_M)
                record["native_ground_m"] = last if held else native
                native_basis = _key(record["native_ground_m"])
            inputs["seed"] = step_seed(seed, 0)
            edits = inputs["edits"]
            record["timings"]["read_seconds"] = round(time.perf_counter() - started, 3)
        if native_basis:
            entry["native_ground_key"] = native_basis
        seed_k = step_seed(seed, sf.step)

        def pool(tiles_now):
            """Workers for ``tiles_now`` of this step's tiles: the count
            asked for, else as many as the cores and the memory free now
            allow (region_maps.step_workers, as the estimate counts them)."""
            if workers is not None:
                return workers
            return rm.step_workers(sf, tiles_now,
                                   rm.machine_room(world_dir) if fresh_room else room)[0]

        runner = cg.run_tile if sf.step == 0 else rs.run_nested_tile

        def tasks_for(mode, tiles, scales_now):
            if sf.step == 0:
                out = _first_tasks(world_dir, rid, level, sf, {**inputs, "seed": seed_k},
                                   scales_now, mode, tiles, edits)
            else:
                out = _nested_tasks(world_dir, rid, level, steps, k, inputs, scales_now, mode,
                                    tiles, seed_k, edits)
            return _with_drawing(out, drawing)

        held_reads: Dict[tuple, Dict[str, Any]] = {}
        parent_reader = rs.ParentTileReader()

        def key_of(mode, task, own=None):
            # What the pass reads (task_reads), kept until it has run. ``own``:
            # the archives of this step it reads (water, surface), by digest.
            reads = task_reads(task, own, parent_reader=parent_reader)
            held_reads[(mode, task["tile"]["id"])] = reads
            return reads["key"]

        def holds(mode, tile_id):
            # Its reads within their tolerance of those it was last built
            # from (a survey's, of those its tile's ground was built from).
            survey = mode == "survey"
            matched = reads_hold(inputs_path(world_dir, rid, level, sf.step,
                                             "build" if survey else mode, tile_id),
                                 held_reads[(mode, tile_id)], same_key=not survey)
            if matched and mode in ("water", "surface"):
                del held_reads[(mode, tile_id)]
            return matched

        def keep_reads(mode, tile_id):
            write_reads(inputs_path(world_dir, rid, level, sf.step, mode, tile_id),
                        held_reads.pop((mode, tile_id)))

        # -- the step's erosion yardsticks, from a sample of its tiles -------
        # Each sampled tile's survey is kept with it under what it was
        # surveyed from, and the yardsticks are taken to steps
        # (continent_generation.yardstick), so an edit leaves them as they
        # were unless it moves them by a step.
        clock = time.perf_counter()
        same_ground = same and old.get("native_ground_key") == native_basis
        built_with = (old.get("scales") or {}) if same_ground else {}
        # A build under a window keeps the yardsticks the step was first
        # built with, and so does the build that finishes a level built
        # under windows: its tiles are all worn alike, and those built
        # where the author looked are kept.
        windowed = bool(asked) or (isinstance(stored, Mapping) and stored.get("whole") is False)
        reuse = windowed and bool(built_with.get("power"))
        sample = [] if reuse else rs.survey_sample(sf.tiles, rm.SURVEY_TILES)
        first_scales = {"relief_m": held_yardstick(cg.yardstick(inputs["relief_m"]),
                                                   built_with.get("relief_m"))
                        } if sf.step == 0 else {}
        survey_keys: Dict[str, str] = {}
        unsurveyed = []
        for task in tasks_for("survey", sample, first_scales):
            tile_id = task["tile"]["id"]
            survey_keys[tile_id] = key_of("survey", task)
            held = surveys.get(tile_id)
            if held and ((held.get("key") == survey_keys[tile_id] and holds("survey", tile_id))
                         or (procedural and windows["kept"] and not windows["whole"])):
                # A procedural step under the windows of a stroke keeps the
                # surveys its yardsticks were taken from, as the simulated
                # steps keep theirs (_changes_kept_local).
                tiles_by_id[tile_id]["survey"] = held
                held_reads.pop(("survey", tile_id))
            else:
                unsurveyed.append(task)
        count = pool(len(sf.tiles))
        surveyed: List[str] = []

        def surveyed_one(result):
            counts = np.asarray(result["counts"])
            bins = np.flatnonzero(counts)
            tiles_by_id[result["id"]]["survey"] = {
                "key": survey_keys[result["id"]], "below": int(result["below"]),
                "bins": bins.astype(int).tolist(), "counts": counts[bins].astype(int).tolist(),
                "relief_m": result.get("relief_m")}
            held_reads.pop(("survey", result["id"]))
            surveyed.append(result["id"])
            progress(before + share * 0.1 * len(surveyed) / max(1, len(unsurveyed)),
                     Text("Measuring the ground of step {step} of {steps}", step=sf.step + 1,
                          steps=len(steps)))

        cg._run_all(unsurveyed, count, surveyed_one, stop, log, runner=runner)
        if reuse:
            scales = {"relief_m": built_with.get("relief_m"), "power": built_with["power"]}
        else:
            counts = np.zeros(cg.SURVEY_BINS.size - 1, dtype=np.int64)
            below = 0
            reliefs = []
            for tile in sample:
                survey = tiles_by_id[tile["id"]]["survey"]
                np.add.at(counts, np.asarray(survey["bins"], dtype=np.int64),
                          np.asarray(survey["counts"], dtype=np.int64))
                below += int(survey["below"])
                reliefs.append({"relief_m": survey.get("relief_m")})
            relief = first_scales["relief_m"] if sf.step == 0 else held_yardstick(
                cg.yardstick(rs.tile_relief(reliefs)), built_with.get("relief_m"))
            scales = {"relief_m": relief,
                      "power": held_yardstick(cg.yardstick(cg._percentile(counts, below, 99.0)),
                                              built_with.get("power"))}
        here = step_dir(world_dir, rid, level, sf.step)
        if routed and same_ground and scales != {name: built_with.get(name) for name in scales}:
            # A step whose every tile built again is a stroke's change kept to
            # a window round it (world/region_confine.py) keeps the
            # yardsticks it was built with: the rest of its ground was worn
            # by them, and a river a stroke turns on the step above moved a
            # one-tile step's stream power by more than a step.
            try:
                then = {name: float(built_with[name]) for name in scales}
            except (KeyError, TypeError, ValueError):
                then = None
            if then is not None and _changes_kept_local(
                    here, sf, tasks_for("build", sf.tiles, then), candidates,
                    float(plan["grid"].radius_km), native_basis):
                scales = then
        entry["scales"] = scales
        entry["survey_seconds"] = round(time.perf_counter() - clock, 3)
        entry["tiles_surveyed"] = len(unsurveyed)
        for tile in sf.tiles:
            if tile["id"] not in survey_keys:
                tiles_by_id[tile["id"]].pop("survey", None)

        # -- the step's tiles: those whose reads moved ----------------------
        build_tasks = {task["tile"]["id"]: task for task in tasks_for("build", sf.tiles, scales)}
        new_procedural = set(build_tasks).difference(candidates) if procedural else set()
        keys = {tile_id: key_of("build", task) for tile_id, task in build_tasks.items()
                if tile_id not in new_procedural}
        kept: Dict[str, Dict[str, Any]] = {}
        for tile_id, tile in candidates.items():
            if tile.get("key") != keys.get(tile_id):
                continue
            # A procedural tile is kept as it was built, before its seams.
            held = (cg.file_digest(unjoined_path(world_dir, rid, level, sf.step, tile_id))
                    == tile.get("unjoined_digest")) if procedural else (
                cg.file_digest(tile_path(world_dir, rid, level, sf.step, tile_id))
                == tile.get("digest"))
            # A procedural tile whose joined archive was removed (the cache
            # limit, a cleanup) is built again, whatever it reads; a simulated
            # tile's water and surface are made again by their own passes.
            if procedural and not os.path.isfile(tile_path(world_dir, rid, level, sf.step,
                                                           tile_id)):
                held = False
            if held and holds("build", tile_id):
                kept[tile_id] = tile
                held_reads.pop(("build", tile_id))
        for tile_id, tile in kept.items():
            survey = tiles_by_id[tile_id].get("survey")
            tiles_by_id[tile_id] = {k_: v for k_, v in tile.items() if k_ != "survey"}
            if survey is not None:
                tiles_by_id[tile_id]["survey"] = survey
        publish()
        todo = [build_tasks[t["id"]] for t in sf.tiles if t["id"] not in kept]
        for tile_id in new_procedural:
            build_tasks[tile_id]["new_reference"] = inputs_path(
                world_dir, rid, level, sf.step, "build", tile_id)
        clock = time.perf_counter()
        built: List[Dict[str, Any]] = []
        ground_share = 0.5 if routed else 0.9

        def built_one(result):
            tile = tiles_by_id[result["id"]]
            # Its water and surface are made again on the new ground.
            for name in ("water_digest", "water_key", "water_bytes", "water_seconds",
                         "surface_digest", "surface_key", "surface_bytes", "surface_seconds"):
                tile.pop(name, None)
            tile.update({key_: result[key_] for key_ in
                         ("digest", "bytes", "cells", "land_cells", "solved_cells", "seconds",
                          "peak_rss_bytes")})
            tile["key"] = (result["reads_key"] if result["id"] in new_procedural
                           else keys[result["id"]])
            tile["edits"] = len(build_tasks[result["id"]].get("edits") or [])
            if result["id"] not in new_procedural:
                keep_reads("build", result["id"])
            if procedural:
                tile["unjoined_digest"] = result["digest"]
                unjoined = unjoined_path(world_dir, rid, level, sf.step, result["id"])
                os.makedirs(os.path.dirname(unjoined), exist_ok=True)
                shutil.copyfile(tile_path(world_dir, rid, level, sf.step, result["id"]), unjoined)
            built.append(result)
            publish()
            if k == 0:
                # The first step's ground, tile by tile as it lands.
                offer("relief", 0)
            done = len(kept) + len(built)
            progress(before + share * (0.1 + ground_share * done / max(1, len(sf.tiles))),
                     Text("Building step {step} of {steps}: tile {done} of {tiles}", step=sf.step + 1,
                          steps=len(steps), done=done, tiles=len(sf.tiles)))

        # A simulated tile built again for strokes keeps its change to a
        # window round them (world/region_confine.py): where it must
        # change, worked out before its reads are kept.
        base_keys: Dict[str, str] = {}
        confine_seeds: Dict[str, tuple] = {}
        if routed:
            for task in todo:
                tile_id = task["tile"]["id"]
                base_keys[tile_id] = _anchor_key(task, native_basis, keys[tile_id])
                seed_cells = rcf.seeds(here, sf, task, held_reads[("build", tile_id)],
                                       base_keys[tile_id], float(plan["grid"].radius_km))
                if seed_cells is not None:
                    confine_seeds[tile_id] = seed_cells
        count = pool(len(todo))
        try:
            cg._run_all(todo, count, built_one, stop, log,
                        runner=_build_new_procedural_tile if new_procedural else runner)
        finally:
            entry["build_seconds"] = round(time.perf_counter() - clock, 3)
            entry["workers"] = int(count)
            publish()
        if routed:
            for result in built:
                tile_id = result["id"]
                path = tile_path(world_dir, rid, level, sf.step, tile_id)
                kept_to = None
                if tile_id in confine_seeds:
                    look, follow, exact = confine_seeds[tile_id]
                    kept_to = rcf.confine(here, tile_id, "ground", path, look,
                                          sf.frame.cell_km, _blocks_of(sf, path, plan["grid"]),
                                          follow=follow, exact=exact)
                if kept_to is not None:
                    windows["kept"] = True
                    tiles_by_id[tile_id].update(digest=kept_to["digest"],
                                                bytes=kept_to["bytes"],
                                                window_cells=kept_to["window_cells"])
                else:
                    windows["whole"] = True
                    tiles_by_id[tile_id].pop("window_cells", None)
                    rcf.adopt(here, tile_id, "ground", path, tiles_by_id[tile_id]["digest"],
                              edits=build_tasks[tile_id].get("edits") or [],
                              base_key=base_keys[tile_id],
                              reads=inputs_path(world_dir, rid, level, sf.step, "build",
                                                tile_id))
            publish()
        if k == 0:
            offer("relief", 0, force=True)
        built_all.extend(built)
        done_here = {"built": len(built), "kept": len(kept), "water": 0, "surface": 0}

        # -- the step's water, once every tile's ground is stored ------------
        if routed:
            clock = time.perf_counter()
            reads = cg.neighbours(sf) if sf.step == 0 else None
            water_tasks = {task["tile"]["id"]: task
                           for task in tasks_for("water", sf.tiles, scales)}
            water_keys = {}
            for tile_id, task in water_tasks.items():
                around = reads[tile_id] if reads is not None else _own_reads(task)
                water_keys[tile_id] = key_of("water", task, {
                    other: tiles_by_id[other].get("digest") for other in around})
            thirsty = [t for t in sf.tiles
                       if not (tiles_by_id[t["id"]].get("water_key") == water_keys[t["id"]]
                               and tiles_by_id[t["id"]].get("water_algorithm") == WATER_ALGORITHM
                               and cg.file_digest(water_path(world_dir, rid, level, sf.step,
                                                             t["id"]))
                               == tiles_by_id[t["id"]].get("water_digest")
                               and holds("water", t["id"]))]
            for tile in thirsty:
                for name in ("water_digest", "surface_digest", "surface_key"):
                    tiles_by_id[tile["id"]].pop(name, None)
            identities = {t["id"]: _water_identity_key(held_reads["water", t["id"]])
                          for t in thirsty}
            routed_now: List[Dict[str, Any]] = []

            def watered_one(result):
                tile = tiles_by_id[result["id"]]
                tile.update({"water_digest": result["digest"], "water_bytes": result["bytes"],
                             "water_seconds": result["seconds"],
                             "water_algorithm": WATER_ALGORITHM,
                             "water_key": water_keys[result["id"]]})
                keep_reads("water", result["id"])
                routed_now.append(result)
                publish()
                done = len(sf.tiles) - len(thirsty) + len(routed_now)
                progress(before + share * (0.6 + 0.25 * done / max(1, len(sf.tiles))),
                         Text("Routing the rivers of step {step} of {steps}: tile {done} of {tiles}",
                              step=sf.step + 1, steps=len(steps), done=done, tiles=len(sf.tiles)))

            try:
                cg._run_all([water_tasks[t["id"]] for t in thirsty], pool(len(thirsty)),
                            watered_one, stop,
                            log, runner=runner)
            finally:
                entry["water_seconds"] = round(time.perf_counter() - clock, 3)
                publish()
            for result in routed_now:
                tile_id = result["id"]
                _confine_pass(world_dir, rid, level, sf, tile_id, "water", tiles_by_id[tile_id],
                              plan["grid"], identity_key=identities[tile_id])
            publish()
            built_all.extend(routed_now)
            done_here["water"] = len(routed_now)

        # -- the step's surface and life, once its water is routed (R3) -----
        if routed:
            clock = time.perf_counter()
            reads = cg.neighbours(sf) if sf.step == 0 else None
            surface_tasks = {task["tile"]["id"]: task
                             for task in _with_drawing(rsf.tasks(
                                 world_dir, rid, level, steps, k, inputs, scales, sf.tiles,
                                 seed_k), drawing)}
            surface_keys = {}
            for tile_id, task in surface_tasks.items():
                around = reads[tile_id] if reads is not None else _own_reads(task)
                surface_keys[tile_id] = key_of("surface", task, {
                    other: f"{tiles_by_id[other].get('digest')}|"
                           f"{tiles_by_id[other].get('water_digest')}" for other in around})
            bare = [t for t in sf.tiles
                    if not (tiles_by_id[t["id"]].get("surface_key") == surface_keys[t["id"]]
                            and cg.file_digest(rsf.surface_path(world_dir, rid, level, sf.step,
                                                                t["id"]))
                            == tiles_by_id[t["id"]].get("surface_digest")
                            and holds("surface", t["id"]))]
            for tile in bare:
                tiles_by_id[tile["id"]].pop("surface_digest", None)
            classified: List[Dict[str, Any]] = []

            def surfaced_one(result):
                tiles_by_id[result["id"]].update({
                    "surface_digest": result["digest"], "surface_bytes": result["bytes"],
                    "surface_seconds": result["seconds"],
                    "surface_key": surface_keys[result["id"]]})
                keep_reads("surface", result["id"])
                classified.append(result)
                publish()
                done = len(sf.tiles) - len(bare) + len(classified)
                progress(before + share * (0.85 + 0.15 * done / max(1, len(sf.tiles))),
                         Text("Classifying the ground and life of step {step} of {steps}: tile {done} of {tiles}",
                              step=sf.step + 1, steps=len(steps), done=done, tiles=len(sf.tiles)))

            # As many workers as the tiles still bare need (all of them when
            # only the surface is missing).
            try:
                cg._run_all([surface_tasks[t["id"]] for t in bare], pool(len(bare)),
                            surfaced_one, stop,
                            log, runner=rsf.runner(k))
            finally:
                entry["surface_seconds"] = round(time.perf_counter() - clock, 3)
                publish()
            for result in classified:
                _confine_pass(world_dir, rid, level, sf, result["id"], "surface",
                              tiles_by_id[result["id"]], plan["grid"])
            publish()
            # Its natural colour: the first step's, and a finer step's once
            # it is whole, where the picture is drawn from it.
            offer("biomes", k, force=True)
            built_all.extend(classified)
            done_here["surface"] = len(classified)

        # -- a procedural step's rivers joined across its tiles' seams ------
        # Every tile starts again from its ground as built, so the seams are
        # joined as a fresh build joins them, whichever tiles were kept.
        if procedural:
            seams_held = isinstance(old, Mapping) and same and old.get("seams") is not None
            if built or not seams_held:
                clock = time.perf_counter()
                built_ids = {r["id"] for r in built}
                # Every tile built, under a window those it did not take too.
                joined = [t for t in sf.listed
                          if tiles_by_id[t["id"]].get("unjoined_digest")
                          and os.path.isfile(unjoined_path(world_dir, rid, level, sf.step,
                                                           t["id"]))]
                for tile in joined:
                    if tile["id"] not in built_ids:
                        shutil.copyfile(unjoined_path(world_dir, rid, level, sf.step, tile["id"]),
                                        tile_path(world_dir, rid, level, sf.step, tile["id"]))
                        tiles_by_id[tile["id"]]["digest"] = tiles_by_id[tile["id"]][
                            "unjoined_digest"]
                seams = rs.close_river_seams(_step_tiles(world_dir, rid, level, sf),
                                             (sf.frame.h, sf.frame.w),
                                             airless=_airless_over(world_dir, sf.frame))
                for tile_id, new_digest in sorted(seams.pop("rewritten").items()):
                    tiles_by_id[tile_id]["digest"] = new_digest
                for tile in joined:
                    tiles_by_id[tile["id"]]["bytes"] = os.path.getsize(
                        tile_path(world_dir, rid, level, sf.step, tile["id"]))
                entry["seams"] = {**seams, "seconds": round(time.perf_counter() - clock, 3)}
            else:
                entry["seams"] = old["seams"]
            publish()
        # -- the finest step's reach graph ----------------------------------
        if finest:
            old_reaches = old.get("reaches") if isinstance(old, Mapping) and same else None
            unchanged = (isinstance(old_reaches, Mapping)
                         and [t.get("digest") for t in old.get("tiles") or []]
                         == [tiles_by_id[t["id"]].get("digest") for t in sf.listed]
                         and [t.get("water_digest") for t in old.get("tiles") or []]
                         == [tiles_by_id[t["id"]].get("water_digest") for t in sf.listed]
                         and cg.file_digest(reaches_path(world_dir, rid, level, k))
                         == old_reaches.get("digest"))
            if unchanged:
                entry["reaches"] = old_reaches
            else:
                clock = time.perf_counter()
                arrays, summary = rs.trace_reaches(_step_tiles(world_dir, rid, level, sf),
                                                   sf.frame)
                entry["reaches"] = {**summary, "digest": cg.write_archive(
                    reaches_path(world_dir, rid, level, k), arrays),
                    "seconds": round(time.perf_counter() - clock, 3)}
            publish()
        counts_by_step.append(done_here)
        log(f"[region] step {sf.step + 1} of {len(steps)} ({sf.kind}, "
            f"{sf.frame.cell_km * 1000:.0f} m): {len(built)} tiles built, {len(kept)} kept"
            + (f", {done_here['water']} watered, {done_here['surface']} surfaced"
               if routed else ""))
    record["timings"]["total_seconds"] = round(time.perf_counter() - started, 3)
    peaks = [r["peak_rss_bytes"] for r in built_all if r.get("peak_rss_bytes")]
    record["measured"] = {
        "tiles_built": sum(1 for r in built_all if "cells" in r),
        "by_step": counts_by_step,
        "seconds": record["timings"]["total_seconds"],
        "worker_peak_rss_bytes": max(peaks) if peaks else None,
        "disk_bytes": _disk_bytes(record["steps"]),
        "cells": steps[-1].cells}
    record["whole"] = all(t.get("digest") for s in record["steps"] for t in s["tiles"])
    if asked:
        record["window"] = _asked(asked)
    if record["whole"]:
        # The checks read the whole level: a level built under windows is
        # checked once it is whole.
        progress(0.995, Text("Checking the region map"))
        clock = time.perf_counter()
        record["validation"] = validation(world_dir, rid, level)
        record["timings"]["validation_seconds"] = round(time.perf_counter() - clock, 3)
        for line in record["validation"]["warnings"]:
            log(f"[region] warning: {line}")
    record["status"] = "generated"
    _save(world_dir, rid, level, record)
    _show(world_dir, rid, level, None)
    progress(1.0, Text("The region map is ready"))
    return record


def validation(world_dir: str, rid: str, level: str, *, peoples: bool = False,
               settled: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The built level's checks (world/tile_validation.py), with its
    peoples' when ``peoples``: warnings only, so a check that cannot run
    says so and the map stands."""
    from . import tile_validation as tv
    try:
        if not peoples:
            return tv.validate_region(world_dir, rid, level)
        return tv.report({}, tv.peoples_checks(world_dir, rid, level, settled))
    except Exception as exc:  # noqa: BLE001 - a check never fails a build
        return {"checks": [], "counts": {}, "warnings": [f"The checks could not run: {exc}"]}


#: The share of a job's progress the tiles take when the peoples follow.
TILES_SHARE = 0.85


def _back_with(world_dir: str, rid: str) -> Optional[str]:
    """The back of a two-sided disc whose front is ``rid`` (built with it),
    or None."""
    from .disc_worlds import disc_of, two_sided
    disc = disc_of(world_dir)
    if not two_sided(disc) or disc.get("region") != rid or not disc.get("back_region"):
        return None
    try:
        rm.read_spec(world_dir, str(disc["back_region"]))
    except (KeyError, OSError, ValueError):
        return None
    return str(disc["back_region"])


def run_job(handle, world_dir: str, rid: str, level: str, peoples: Optional[bool] = None,
            window: Optional[Sequence[float]] = None) -> None:
    """The background job behind ``POST …/region-maps/{id}/generate``. A
    region world's own region (or one asked for with ``peoples``) is then
    settled: its towns, roads and divisions (world/region_peoples.py). Under
    ``window`` (km on the region's plane) only the finer level's tiles there
    are built (Finer detail here), and nothing is settled."""
    from . import region_peoples as rp
    from .disc_worlds import disc_of
    from .jobs import GenerationCancelled
    peoples = False if window is not None else (
        rp.wanted(world_dir, rid) if peoples is None else bool(peoples))
    share = TILES_SHARE if peoples else 1.0
    # A disc world's map is its disc: the build dock says so
    # (web/job-presentation.js reads the job's subject), not "region map".
    disc = disc_of(world_dir) is not None
    if disc:
        handle.update(subject="disc")

    def said(label):
        return "The disc map is ready" if disc and label == "The region map is ready" else label

    # A two-sided disc's back is built with its front, in the same job
    # (world/disc_faces.py): each face takes half the bar.
    back = _back_with(world_dir, rid) if window is None else None
    half = 0.5 if back else 1.0

    from .live_preview import discard_numbered
    started = time.perf_counter()
    try:
        record = generate(world_dir, rid, level, log=handle.log, stop=handle.stop_requested,
                          progress=lambda f, label: handle.progress(half * f * share, said(label)),
                          window=window,
                          # Pictures of the region as its tiles land, carried
                          # on the job the build window already polls.
                          preview=lambda frame: handle.update(live_preview=frame))
        settled = None
        if peoples:
            settled = rp.build(world_dir, rid, level, log=handle.log, progress=lambda f, label:
                               handle.progress(half * (share + (1.0 - share) * f), label))
        if back:
            handle.log(f"[region] building the disc's back, region map {back}")
            generate(world_dir, back, level, log=handle.log, stop=handle.stop_requested,
                     progress=lambda f, label: handle.progress(0.5 + 0.5 * f * share, said(label)),
                     preview=lambda frame: handle.update(live_preview=frame))
            if peoples:
                rp.build(world_dir, back, level, log=handle.log, progress=lambda f, label:
                         handle.progress(0.5 + 0.5 * (share + (1.0 - share) * f), label))
    except (GenerationCancelled, cg.GenerationStopped) as exc:
        handle.cancelled(exc, Text("Stopped; the finished tiles are kept"),
                         "[region] stopped; the finished tiles are kept")
        return
    except Exception as exc:
        handle.fail(exc, Text("The disc map failed: {error}", error=str(exc)) if disc
                    else Text("The region map failed: {error}", error=str(exc)))
        return
    finally:
        # The pictures of the build go with it: a finished region opens on
        # its own card (region_worlds.save_card), and a stopped one on the
        # tiles it kept.
        handle.update(live_preview=None)
        discard_numbered(world_dir, "region")
    if window is None:
        # A region world's home region is its build: the Library's figure.
        from .region_worlds import record_home_build
        if record_home_build(world_dir, rid, level, time.perf_counter() - started):
            # Its card too: the planet had none while its region was looked for.
            from .world_collection import issue_missing
            try:
                issue_missing(world_dir)
            except (OSError, ValueError, RuntimeError) as exc:
                handle.log(f"[collection] Card will be made at the next change: {exc}")
    outputs = {"region": rid, "level": level, "status": record["status"],
               "steps": len(record["steps"]), "measured": record.get("measured")}
    warnings = list((record.get("validation") or {}).get("warnings") or [])
    if settled is not None:
        outputs["peoples"] = {"places": settled["measured"]["places_by_class"],
                              "divisions": settled["measured"]["divisions"],
                              "seconds": settled["timings"]["total_seconds"]}
        checked = validation(world_dir, rid, level, peoples=True, settled=settled)
        record = {**record, "peoples_validation": checked}
        _save(world_dir, rid, level, record)
        warnings += checked["warnings"]
        for line in checked["warnings"]:
            handle.log(f"[region] warning: {line}")
    outputs["warnings"] = warnings
    asked = record.get("window") if window is not None else None
    if asked:
        outputs["window"] = asked
        message = ("The finer detail is ready" if not asked["left_out"] else
                   "The finer detail is ready; the disk budget left out "
                   f"{asked['left_out']} of {asked['wanted']} tiles")
        handle.complete(message, outputs=outputs)
        return
    handle.complete(said("The region map is ready"), outputs=outputs)


# ---------------------------------------------------------------------------
# Deleting
# ---------------------------------------------------------------------------

def delete(world_dir: str, rid: str, level: Optional[str] = None, *,
           now: Optional[float] = None) -> Dict[str, Any]:
    """Move a region (or one of its built levels) to the regions' Trash,
    ``regions/.trash/<id>[-<level>]-<time>``, kept :data:`TRASH_DAYS` days."""
    rm.read_spec(world_dir, rid)
    now = time.time() if now is None else float(now)
    source = rm.region_dir(world_dir, rid) if level is None else level_dir(world_dir, rid, level)
    trash = os.path.join(rm.regions_dir(world_dir), TRASH_DIR)
    moved = None
    if os.path.isdir(source):
        os.makedirs(trash, exist_ok=True)
        name = f"{rid}-{level}-{int(now)}" if level else f"{rid}-{int(now)}"
        destination = os.path.join(trash, name)
        suffix = 1
        while os.path.exists(destination):
            suffix += 1
            destination = os.path.join(trash, f"{name}-{suffix}")
        rename_path(source, destination)
        moved = os.path.relpath(destination, world_dir)
    cleared = []
    for name in sorted(os.listdir(trash)) if os.path.isdir(trash) else []:
        # <id>-<time>, or <id>-<level>-<time>, perhaps with a -<n> after.
        parts = name.split("-")
        stamp = next((part for part in parts[1:] if part.isdigit()), "")
        if stamp and now - int(stamp) >= TRASH_DAYS * 86400:
            shutil.rmtree(os.path.join(trash, name), ignore_errors=True)
            cleared.append(name)
    return {"region": rid, "level": level, "moved_to": moved, "cleared": cleared}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def _step_tiles(world_dir: str, rid: str, level: str, sf: rm.StepFrame) -> list:
    """A step's tiles as ``region_steps.read_window`` reads them: each
    archive (a simulated step's water archive too) and its window."""
    from .region_surface import surface_path
    simulated = sf.kind == "simulated"
    # Every listed tile that is built: a level built under windows holds
    # only some (region_maps.under_window).
    return [{"id": t["id"], "path": tile_path(world_dir, rid, level, sf.step, t["id"]),
             "water": water_path(world_dir, rid, level, sf.step, t["id"]) if simulated else None,
             "surface": (surface_path(world_dir, rid, level, sf.step, t["id"])
                         if simulated else None),
             "bounds": rs.window_bounds(t, sf.factor), "core": list(t["core"])}
            for t in sf.listed
            if os.path.isfile(tile_path(world_dir, rid, level, sf.step, t["id"]))]


#: Smooth passes a procedural step's measure takes to its simulated cells'
#: means before the last of it goes on each cell
#: (``regional_refinement_geometry.conserve``).
MEAN_PASSES = 8


#: Fields read on demand at a procedural step by the lapse rate on its ground.
def _lapsed(name: str) -> bool:
    return name.startswith("temp_") or (name.startswith("season_") and name.endswith("_temperature"))


def level_fields(world_dir: str, rid: str, level: str, names: Iterable[str], *,
                 step: Optional[int] = None, window: Optional[Sequence[int]] = None,
                 plan: Optional[Mapping[str, Any]] = None) -> Dict[str, np.ndarray]:
    """A built level's fields ``names`` on one step's frame (the finest by
    default), over ``window`` (``[r0, r1, c0, c1]`` of its cells; the whole
    frame by default). Cells no tile stores read zero.

    At a procedural step the climate and geology are read from the finest
    simulated step: temperatures move with the lapse rate on this step's
    ground; every other measure is read between the simulated cells'
    centres; each keeps its simulated cell's mean, put back smoothly
    (``regional_refinement_geometry.conserve``), so none shows the
    simulated cells' squares (a measure never negative stays so, a little
    over its mean beside a cell of none). A class (a whole number) is its
    simulated cell's own.
    """
    from . import downscale as ds
    from .config import load_saved_config
    from .manifest import read_json
    spec = rm.read_spec(world_dir, rid)
    plan = plan or rm.plan_level(world_dir, spec, level)
    steps = plan["steps"]
    sf = steps[-1 if step is None else int(step)]
    r0, r1, c0, c1 = window or (0, sf.frame.h, 0, sf.frame.w)
    names = list(dict.fromkeys(names))
    own = stored_names(sf.kind)
    direct = [n for n in names if n in own]
    out: Dict[str, np.ndarray] = {}
    if direct:
        fields, _known = rs.read_window(_step_tiles(world_dir, rid, level, sf), (r0, r1, c0, c1),
                                        direct)
        for name in direct:
            out[name] = fields.get(name, np.zeros((r1 - r0, c1 - c0),
                                                  dtype=cg.stored_fields().get(name, np.float32)))
    rest = [n for n in names if n not in own]
    if sf.kind == "procedural" and rest:
        # Its surface, derived from the simulated step and its own ground.
        from .region_surface import TILE_FIELDS as SURFACE
        from .region_surface import procedural_surface
        derived = [n for n in rest if n in SURFACE]
        if derived:
            out.update(procedural_surface(world_dir, rid, level, sf, (r0, r1, c0, c1), derived,
                                          plan))
            rest = [n for n in rest if n not in SURFACE]
    if not rest:
        return out
    simulated = [s for s in steps[:sf.step + 1] if s.kind == "simulated"][-1]
    ratio = simulated.units // sf.units
    off_r = (simulated.y_units - sf.y_units) // sf.units
    off_c = (sf.x_units - simulated.x_units) // sf.units
    # The window grown to whole simulated cells, and one more all round
    # inside the simulated step's frame, so a reading between their centres
    # is the same in any window.
    s0 = max((r0 + off_r) // ratio - 1, 0)
    s1 = min(-(-(r1 + off_r) // ratio) + 1, simulated.frame.h)
    t0 = max((c0 + off_c) // ratio - 1, 0)
    t1 = min(-(-(c1 + off_c) // ratio) + 1, simulated.frame.w)
    above = level_fields(world_dir, rid, level, [*rest, "elevation"], step=simulated.step,
                         window=(s0, s1, t0, t1), plan=plan)
    cut = (slice(r0 + off_r - s0 * ratio, r1 + off_r - s0 * ratio),
           slice(c0 + off_c - t0 * ratio, c1 + off_c - t0 * ratio))
    if any(_lapsed(n) for n in rest):
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        cfg, _report = load_saved_config(config)
        sea = float(getattr(cfg, "sea_level_m", 0.0))
        lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.2))
        fine = level_fields(world_dir, rid, level, ["elevation"], step=sf.step,
                            window=(s0 * ratio - off_r, s1 * ratio - off_r,
                                    t0 * ratio - off_c, t1 * ratio - off_c), plan=plan)
        lifted = (np.maximum(fine["elevation"].astype(float), sea)
                  - np.maximum(ds._bilinear(above["elevation"].astype(float), ratio), sea)) / 1000.0
    from .regional_refinement_geometry import conserve
    sides = _strip_sides(world_dir, simulated, (s0, s1, t0, t1), ratio)

    def between(coarse, name):
        value = ds._bilinear(coarse, ratio)
        if _lapsed(name):
            value = value - lapse * lifted
        return conserve(value, coarse, ratio, iterations=MEAN_PASSES)

    for name in rest:
        coarse = above[name]
        if not np.issubdtype(np.asarray(coarse).dtype, np.floating):
            out[name] = ds._expand(coarse, ratio)[cut]
            continue
        coarse = coarse.astype(float)
        if sides is None:
            value = between(coarse, name)
        else:
            # Each side of a ring's field read from its own side's cells, so
            # neither the vacuum's cold nor the air's rain crosses it (as a
            # continent tile's climate, world/continent_climate.py).
            fine_space, air_rows, strip_from = sides
            value = np.where(fine_space, between(coarse[strip_from], name),
                             between(coarse[air_rows], name))
        if not _lapsed(name) and bool(np.all(coarse >= 0.0)):
            # A measure never negative (rain, snow, a share) stays so: beside
            # a cell of none, its mean is a little over its cell's.
            value = np.maximum(value, 0.0)
        out[name] = value[cut].astype(np.float32)
    return out


def _airless_over(world_dir: str, frame):
    """A ring's strip beyond its field over a window ``[r0, r1, c0, c1]``
    of ``frame``'s cells; None where the world has no strip."""
    from .ringworld import frame_airless, saved_world_airless
    if saved_world_airless(world_dir) is None:
        return None
    return lambda bounds: frame_airless(world_dir, frame, np.arange(bounds[0], bounds[1]),
                                        np.arange(bounds[2], bounds[3]))


def _strip_sides(world_dir: str, simulated, window: Sequence[int], ratio: int):
    """Where a ring's strip beyond its field crosses a simulated step's
    ``window`` (whole rows of it): the strip on the finer cells, and for
    each row the nearest row of the air's side and of the strip's; None
    where the window lies on one side."""
    from . import downscale as ds
    from .continent_climate import _nearest_rows
    from .ringworld import frame_airless
    whole = frame_airless(world_dir, simulated.frame)
    if whole is None:
        return None
    s0, s1, t0, t1 = window
    strip_rows = whole[s0:s1, t0:t1].any(axis=1)
    if strip_rows.all() or not strip_rows.any():
        return None
    space = np.repeat(strip_rows[:, None], t1 - t0, axis=1)
    return (ds._expand(space, ratio).astype(bool), _nearest_rows(strip_rows),
            _nearest_rows(~strip_rows))


def read_detail(path: str) -> Dict[str, Any]:
    """The account of its detail a tile keeps."""
    with np.load(path, allow_pickle=False) as data:
        if "detail" not in data.files:
            return {}
        return json.loads(bytes(np.asarray(data["detail"], dtype=np.uint8)).decode("utf-8"))


def available_fields(kind: str) -> tuple:
    """Every field a step of this kind gives (stored or read on demand)."""
    return tuple(dict.fromkeys((*stored_names(kind), *cg.stored_fields())))
