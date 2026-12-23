"""Surface and life on a region's nested steps (docs/region-worlds.md, phase R3).

A region's steps (world/region_generation.py) keep their ground and water in
tiles. This module classifies the surface on them, the continent tiles' own
rules (world/continent_surface.py, phase C5) at every simulated step, and
derives it at the procedural steps below them:

* **The first step** runs the continent tiles' surface pass as a continent
  does, the world as its "world": biomes, wetlands and canopy from the fine
  climate and water, soils, resources, dunes, glacial legacy, karst, volcanic
  ground, wild life's realms and farming. Its archives go in
  ``step-0/surface/<tile>.npz``.
* **A finer simulated step** runs the same pass with the step above as its
  "world" (:class:`SurfaceCrop`): the step above's biomes (for the classes an
  author made and the deserts the world folded), its sand seas, deposits,
  karst, volcanic ground and realms of wild life, read at each of its cells.
  What the classifiers were calibrated on stays the world's, read between
  its cells: the slope their grades read, the catchment's cell, the coast's
  tides, salt pans, ice, permeability, the glacial record and the soils'
  distances to volcanic ground and old interiors; so does where farming
  came from.
* **A procedural step** keeps no surface: it is derived when read
  (:func:`procedural_surface`), as its climate is. Each fine cell takes the
  surface of one of the four finest simulated cells round it, through a
  smooth wander: the one whose climate is nearest its own (its temperature
  by the lapse rate on its own ground, its rain read between their
  centres), as a sharpened window's biomes are drawn, so a class's edge
  follows the fine relief and the climate, not the cells' rows; then its
  own ground and water speak:
  - above the tree line it is alpine, and ice where its warmest month (by
    the lapse rate on its own height) is below freezing; an alpine cell
    above whose own ground drops below the tree line takes the nearest host
    class of the step above (the forest or grass round the peak);
  - its own lakes are lake, and a lake above that the fine ground does not
    hold takes the nearest host class;
  - a wetland stays on low ground and beside the fine water, and a rise
    standing clear of the simulated cells' heights dries to the nearest host
    class;
  - its canopy is the simulated cell's, thinned or thickened by the tree
    line's taper on its own height;
  - fine sea is sea: the step above's sea class, or shelf and ocean by depth.

Tiles are a pure function of the step above, the world and the stored ground
and water, so they are the same bytes in any order on any number of workers.
"""

from __future__ import annotations

import os
import time
import zlib
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .continent_surface import SURFACE_DIR, TILE_FIELDS
from .region_steps import LevelCrop

#: Names the rules a region's surface is classified and derived by; a change
#: classifies every step's surface again on the ground and water already built.
#: region-surface-2: a finer simulated step's own ground shades the grade its
#: classes read (:data:`GRADE_TEXTURE`).
#: region-surface-3: the modern resource families (continent-surface-2).
#: region-surface-4: ice from Köppen's line, a warmest season below 0 °C
#: (biomes.ICE_CAP_WARMEST_C; continent-surface-3).
#: region-surface-5: a procedural step's classes are read by the climate
#: between the simulated cells as well as their weights (_climate_cost), so
#: an edge follows the climate's line, as a sharpened window's biomes do.
#: region-surface-6: a region map's rain-fed bogs follow the lie of the
#: ground between the world's cells (:func:`peat_ground`), and its canopy
#: ends where no month is warm enough for a tree (continent_surface.TREELESS_C).
ALGORITHM = "region-surface-6"
#: The same rules as a continent's finer detail reads them
#: (world/continent_detail.py), which is not a region map: its bogs are read
#: as they were.
CONTINENT_ALGORITHM = "region-surface-5"

#: The step above's ground a finer step's surface reads at each of its cells
#: (where no tile of the step stores a cell, and the folded deserts' aridity).
ABOVE_GROUND = ("elevation", "land", "aridity", "temp_annual", "temp_warmest", "temp_coldest",
                "precip_annual", "snowpack_mm", "bedrock_id",
                *(f"season_{s}_{q}" for s in ("midwinter", "spring", "midsummer", "autumn")
                  for q in ("temperature", "precip_mm")))
#: The step above's surface it reads, under the names the world's are read by.
ABOVE_SURFACE = {"biome_id": "biome_id", "dune_type_id": "dune_type_id",
                 "dune_drift_deg": "dune_drift_deg", "dune_height_m": "dune_height_m",
                 "dune_sand_thickness_m": "dune_sand_thickness_m",
                 "glacial_intensity": "glacial_intensity", "bio_realm": "bio_realm",
                 "sinkhole_potential": "_sinkhole_potential",
                 "cave_potential": "_cave_potential", "volcanic_ground": "_volcanic_ground",
                 **{name: name for name in TILE_FIELDS if name.startswith("resource_")
                    and name not in ("resource_primary_id", "resource_prospectivity",
                                     "resource_diversity", "resource_development_potential")}}
#: The world's own fields a finer step's surface reads, at the step above's
#: cells: the nearest world cell's, or smoothly between them. Where farming
#: came from is the world's: the step above names it only where its own
#: crops grow.
WORLD_NEAREST = ("salt_pan", "substrate_permeability", "farming_origin")
WORLD_SMOOTH = ("coastal_tidal_range_m", "ice_fraction", "glacial_erosion_m",
                "glacial_deposition_m", "glacial_lake_potential", "_volcanic_km",
                "_old_interior", "terrain_slope_m_m")

#: Simulated cells searched round a procedural window for the nearest host
#: class (a forest beside an alpine peak, the dry ground beside a marsh).
SEARCH_CELLS = 6
#: A wetland's fine cell standing more than this above the simulated cells'
#: heights read between their centres, and not beside fine water, is a rise
#: clear of the wet ground.
WETLAND_RISE_M = 6.0
#: A tidal wetland's fine cell above this height is clear of the tides (the
#: classifier's own fallback height for a tidal coast, world/biomes.py).
TIDAL_MAX_M = 12.0
#: How much a finer simulated step's own ground shades the world's grade
#: its classes read (continent_surface.ground_texture): its flats and
#: slopes, a cell above across, place the bogs and the forests, so their
#: edges follow the land rather than arcs between the world's cells
#: (docs/scientific-evidence/view-quality-2026-10-30).
GRADE_TEXTURE = 0.6
#: How unevenly the ground holds its rain, as :func:`peat_ground` draws it:
#: patches this many of the world's cells across and their share of the
#: whole, the spread of the rain a patch keeps and of the grade it stays wet
#: on (natural logarithms) and of its summer's warmth (°C: a sheltered hollow
#: beside an open rise), and how much less the common ground keeps, so the
#: country's share of bog stays the world's while its edges break up.
PEAT_PATCHES = ((0.5, 0.7), (0.4, 0.3), (0.3, 0.12), (0.2, 0.05))
PEAT_WETNESS = 0.2
PEAT_GRADE = 0.5
PEAT_WARMTH_C = 0.6
PEAT_COMMON = 0.15
#: The spread of the patches' sum above, so the two numbers are its own.
_PEAT_SPREAD = 0.314
#: Surface fields that read this off the land (the rest read zero).
OFF_LAND = {"bio_realm": -1, "farming_origin": -1}


# ---------------------------------------------------------------------------
# Paths and records
# ---------------------------------------------------------------------------

def surface_path(world_dir: str, rid: str, level: str, step: int, tile_id: str) -> str:
    """A simulated step's tile's surface archive, beside its water's."""
    from .continent_generation import TILE_SUFFIX
    from .region_generation import step_dir
    return os.path.join(step_dir(world_dir, rid, level, step), SURFACE_DIR,
                        f"{tile_id}{TILE_SUFFIX}")


def surface_detail(sf) -> Dict[str, Any]:
    """What of a step's surface is classified and what derived, for the
    build record: so maps can say which detail is which."""
    names = sorted(TILE_FIELDS)
    if sf.kind == "simulated":
        above = "the world" if sf.step == 0 else f"step-{sf.step - 1}"
        return {"classified": names, "from": above,
                "rules": "the world's classifiers on this step's climate, ground and water"}
    return {"derived": names, "from": "the finest simulated step",
            "rules": "the simulated cell's surface, with this step's own tree line, snow "
                     "line, lakes and wetland ground"}


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def tasks(world_dir: str, rid: str, level: str, steps: Sequence, k: int,
          inputs: Mapping[str, Any], scales, tiles: Sequence[Mapping[str, Any]],
          seed: int, layout=None) -> List[Dict[str, Any]]:
    """One surface task per tile of step ``k``: the first step's as a
    continent tile's (world/continent_generation.py ``_tasks``), a finer
    step's reading the step above. ``layout`` says where a finer step's
    archives are (region_generation.RegionLayout, the region level's by
    default)."""
    from . import continent_generation as cg
    from . import region_generation as rg
    sf = steps[k]
    # A region map's own (a continent's finer detail gives its layout).
    region = layout is None or isinstance(layout, rg.RegionLayout)
    grid = inputs["grid"]
    peat = {"world_cell_km": float(np.pi * grid.radius_km / grid.h), "seed": int(seed)}
    if k == 0:
        out = cg._tasks(world_dir, 0, sf, {**inputs, "seed": seed}, scales or {}, "surface",
                        tiles,
                        path_for=lambda tile_id: rg.tile_path(world_dir, rid, level, 0, tile_id),
                        water_for=lambda tile_id: rg.water_path(world_dir, rid, level, 0, tile_id))
        for task in out:
            task["path"] = surface_path(world_dir, rid, level, 0, task["tile"]["id"])
            # A region's tiles are near-equal, not the continent's squares:
            # read with the continent's size, a fine cell is given to the
            # tile its world cell would lie in on 512-cell squares, and a
            # step whose tiles are much smaller loses whole tiles' surface.
            task["tile_cells"] = list(sf.tile_cells)
            # Its rules are among what it reads: a change classifies it again.
            task["algorithm"] = ALGORITHM
            task["peat"] = peat
        return out
    from . import region_steps as rs
    above = steps[k - 1]
    offset = [(above.y_units - sf.y_units) // above.units,
              (sf.x_units - above.x_units) // above.units]
    layout = layout or rg.RegionLayout(world_dir, rid, level)
    parents = layout.step_tiles(above)
    own = layout.step_tiles(sf)
    world = {name: value for name, value in inputs["fields"].items()
             if name in (*WORLD_NEAREST, *WORLD_SMOOTH)}
    names = (*ABOVE_GROUND, *ABOVE_SURFACE)
    out = []
    for tile in tiles:
        b = rs.window_bounds(tile, sf.factor)
        f = sf.factor
        need = [offset[0] + b[0] // f, offset[0] + b[1] // f,
                offset[1] + b[2] // f, offset[1] + b[3] // f]
        under = [p for p in parents
                 if p["bounds"][0] < need[1] and p["bounds"][1] > need[0]
                 and p["bounds"][2] < need[3] and p["bounds"][3] > need[2]]
        near = [t for t in own if t["bounds"][0] < b[1] and t["bounds"][1] > b[0]
                and t["bounds"][2] < b[3] and t["bounds"][3] > b[2]]
        out.append({
            "mode": "surface", "kind": sf.kind, "tile": dict(tile), "frame": rg._frame_task(sf),
            # Its rules are among what it reads: a change classifies it again.
            "algorithm": ALGORITHM if region else CONTINENT_ALGORITHM,
            **({"peat": peat} if region else {}),
            "factor": f, "reach_km": sf.reach_km,
            "parent": {"offset": offset, "names": names, "tiles": under},
            "crop": rg._crop_for_bounds(sf.frame, b, inputs["grid"], world),
            "config": inputs["config"], "seed": int(seed),
            "season_weights": inputs["season_weights"],
            "season_samples": inputs["season_samples"], "texture": GRADE_TEXTURE,
            "path": layout.surface_path(sf, tile["id"]),
            "surface": {"archives": [(t["id"], t["path"]) for t in near],
                        "water_archives": [(t["id"], t["water"]) for t in near]}})
    return out


def runner(k: int):
    """The worker function for step ``k``'s surface tasks."""
    if k == 0:
        from .continent_generation import run_tile
        return run_tile
    return run_nested_surface


# ---------------------------------------------------------------------------
# A finer simulated step's tile (run in a worker process)
# ---------------------------------------------------------------------------

class SurfaceCrop(LevelCrop):
    """The step above under a tile's window, as the surface rules read the
    world: its cells and fields, with each row's catchment counted in the
    world's cells (``cell_area_km2``), as the soil rules were calibrated."""

    def __init__(self, window, fields: Mapping[str, np.ndarray], world_cell_km2: np.ndarray):
        super().__init__(window, fields)
        self.world_cell_km2 = np.asarray(world_cell_km2, dtype=float)

    def with_fields(self, fields: Mapping[str, np.ndarray]) -> "SurfaceCrop":
        return SurfaceCrop(self.window, fields, self.world_cell_km2)

    def cell_area_km2(self) -> np.ndarray:
        return self.world_cell_km2


def surface_crop(task: Mapping[str, Any], window) -> SurfaceCrop:
    """The step above and the world at the step above's cells under a tile's
    window, as the continent surface reads a world crop."""
    from .region_steps import _parent_window, _world_crop
    fields = _parent_window(task, window, task["parent"]["names"])
    for name, alias in ABOVE_SURFACE.items():
        if name in fields and alias != name:
            fields[alias] = fields.pop(name)
    fields["land"] = np.asarray(fields["land"], dtype=bool)
    world = _world_crop(task)
    lat, lon = window.coarse_lat, window.coarse_lon
    row, col = world.cell_of(lat, lon)
    fy, fx = world.local(lat, lon)
    for name in WORLD_NEAREST:
        if name in world.fields:
            fields[name] = np.asarray(world.fields[name])[row, col]
    for name in WORLD_SMOOTH:
        if name in world.fields:
            fields[name] = world.bilinear(np.asarray(world.fields[name], dtype=float), fy, fx)
    area = world.cell_area_km2()[row].mean(axis=1)
    return SurfaceCrop(window, fields, area)


def run_nested_surface(task: Mapping[str, Any]) -> Dict[str, Any]:
    """Classify one tile of a finer simulated step's surface on the ground
    and water its step stored, with the step above as its world, and write
    its surface archive."""
    from .allocator import release_freed_blocks
    from .config import load_saved_config
    from .continent_surface import run_surface
    from .continent_tiles import TileWindow
    from .frames import LAEAFrame
    from .region_steps import _owned
    # The tile this worker classified before is freed: its blocks are handed
    # back (world/allocator.py).
    release_freed_blocks()
    started = time.perf_counter()
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    crop = surface_crop(task, window)
    cfg, _report = load_saved_config(task["config"])
    timings = {"window": round(time.perf_counter() - started, 4)}
    return run_surface(task, window, crop, _owned(window), cfg, started, timings)


# ---------------------------------------------------------------------------
# A procedural step's surface, derived when read
# ---------------------------------------------------------------------------

def _nearest_index(known: np.ndarray, reach: int) -> np.ndarray:
    """Each cell's nearest ``known`` cell within ``reach`` cells, as a flat
    index: its own where it is known or none is that near. Offsets are tried
    nearest first and ties in a fixed order, so the answer is the cell's
    own, whatever window it is read in."""
    known = np.asarray(known, dtype=bool)
    height, width = known.shape
    flat = np.arange(known.size).reshape(known.shape)
    out = np.where(known, flat, -1)
    pending = ~known
    offsets = sorted(((dy, dx) for dy in range(-reach, reach + 1)
                      for dx in range(-reach, reach + 1) if dy or dx),
                     key=lambda o: (o[0] * o[0] + o[1] * o[1], o[0], o[1]))
    rows = np.arange(height)[:, None]
    cols = np.arange(width)[None, :]
    for dy, dx in offsets:
        if not pending.any():
            break
        r, c = rows + dy, cols + dx
        inside = (r >= 0) & (r < height) & (c >= 0) & (c < width)
        there = np.clip(r, 0, height - 1) * width + np.clip(c, 0, width - 1)
        hit = pending & inside & known.ravel()[there]
        out = np.where(hit, there, out)
        pending &= ~hit
    return np.where(out < 0, flat, out)


def _smoothstep(edge0: float, edge1: float, x) -> np.ndarray:
    t = np.clip((np.asarray(x, dtype=float) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


#: How far a class's edge wanders from the simulated cells' squares, in
#: simulated cells, at a wavelength of three cells, of one and of a quarter
#: of one: the longest bends an edge the simulated cells ran straight along.
WANDER_CELLS = ((0.5, 3.0), (0.4, 1.0), (0.15, 0.25))


def _lattice_noise(rows: np.ndarray, cols: np.ndarray, spacing: float, seed: int) -> np.ndarray:
    """Smooth noise in [-1, 1] over absolute fine rows and columns: hashed
    values on a lattice ``spacing`` cells apart, eased between, so it is the
    same at a cell whatever window it is read in."""
    gy = np.asarray(rows, dtype=float) / spacing
    gx = np.asarray(cols, dtype=float) / spacing
    y0 = np.floor(gy).astype(np.int64)
    x0 = np.floor(gx).astype(np.int64)
    ty = _smoothstep(0.0, 1.0, gy - y0)[:, None]
    tx = _smoothstep(0.0, 1.0, gx - x0)[None, :]

    def corner(y, x):
        h = (y.astype(np.uint64)[:, None] * np.uint64(0x9E3779B97F4A7C15)) \
            ^ (x.astype(np.uint64)[None, :] * np.uint64(0xC2B2AE3D27D4EB4F)) \
            ^ np.uint64(seed & 0xFFFFFFFF)
        h ^= h >> np.uint64(29)
        h *= np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(32)
        return (h >> np.uint64(11)).astype(np.float64) / float(1 << 53) * 2.0 - 1.0

    top = corner(y0, x0) * (1.0 - tx) + corner(y0, x0 + 1) * tx
    bottom = corner(y0 + 1, x0) * (1.0 - tx) + corner(y0 + 1, x0 + 1) * tx
    return top * (1.0 - ty) + bottom * ty


def peat_ground(window, peat: Mapping[str, Any]) -> tuple:
    """How much of its rain each cell of a region map's ground keeps and
    how steep it may be and still stay wet, as factors on what the bog rule
    reads, and how much warmer its warmest month is, °C
    (``biomes.wetland_classes``).

    A bog grows where the rain is a half more than the air takes, the
    ground is flatter than a set grade and a month reaches 5 °C. All three
    were read smoothly between the world's cells, fifty kilometres apart,
    and a smooth field cut at a line follows the cells it was read from:
    West Jutland's bog was a brown rectangle.
    Real ground sheds and gathers its rain in patches, wet hollows beside
    drained rises, so a bog starts in the hollows before the line and gives
    out on the rises past it. The patches are the plane's own, so every tile
    and every step reads the same ones."""
    cell_km = float(peat["world_cell_km"])
    seed = zlib.crc32(b"peat") ^ (int(peat["seed"]) & 0xFFFFFFFF)
    patches = sum(share * _lattice_noise(-np.asarray(window.y_km), np.asarray(window.x_km),
                                         cells * cell_km, seed + 7919 * k)
                  for k, (share, cells) in enumerate(PEAT_PATCHES)) / _PEAT_SPREAD
    return (np.exp(PEAT_WETNESS * patches - PEAT_COMMON),
            np.exp(PEAT_GRADE * patches - PEAT_COMMON), PEAT_WARMTH_C * patches)


def _wander(rows: np.ndarray, cols: np.ndarray, ratio: int, seed: int) -> np.ndarray:
    """A class edge's wander, in simulated cells (:data:`WANDER_CELLS`)."""
    return sum(amplitude * _lattice_noise(rows, cols, max(ratio * cells, 1.0), seed + 7919 * k)
               for k, (amplitude, cells) in enumerate(WANDER_CELLS))


#: How far a fine cell's own ground, above or below the simulated cells'
#: heights read between their centres, leans its class toward the higher or
#: the lower of the simulated cells round it, in their reading's weights: a
#: ridge takes the upland's class and a hollow the lowland's, so a class's
#: edge follows the fine ground rather than the simulated cells.
GROUND_LEAN = 0.35
#: The least spread of the simulated cells' heights round a fine cell the
#: lean is measured against: on flat ground a metre's bump does not choose.
GROUND_LEAN_SPREAD_M = 10.0


def _read_between(rows: np.ndarray, cols: np.ndarray, ratio: int, seed: int,
                  classes: np.ndarray, heights: np.ndarray, fine_z: np.ndarray,
                  s0: int, t0: int, climate: Optional[Mapping[str, np.ndarray]] = None) -> tuple:
    """Each fine cell's simulated cell, as a flat index into the coarse
    window (``classes`` and ``heights`` its simulated cells', from row
    ``s0`` and column ``t0``): of the four whose centres surround it, read
    through the class edge's wander, the one whose class weighs most, each
    weighted as a reading between cell centres is and leaned by the fine
    ground's height (:data:`GROUND_LEAN`). A class's edge then runs between
    the simulated cells' centres, round their corners rather than along
    their sides, over the fine ridges and hollows; a cell whose four agree
    keeps its own class. Also returns the simulated cells' heights read
    there.

    Given its ``climate`` (:func:`_climate_cost`), each class weighs less
    by how far its nearest corner's climate is from the fine cell's own
    (:data:`CLIMATE_LEAN`), as a sharpened window's biomes are chosen by
    their climate: read by weight alone, a class's edge ran along a row of
    simulated cells for kilometres, bent only by the wander; read by the
    climate between their centres it follows the climate's own line, which
    crosses the rows, and the fine ground's warmth and cold."""
    height, width = classes.shape
    y = (rows[:, None] + 0.5) / ratio - 0.5 + _wander(rows, cols, ratio, seed)
    x = (cols[None, :] + 0.5) / ratio - 0.5 + _wander(rows, cols, ratio, seed + 1)
    i0 = np.floor(y).astype(np.int64)
    j0 = np.floor(x).astype(np.int64)
    fy = y - i0
    fx = x - j0
    corners = []
    for dy, dx, weight in ((0, 0, (1.0 - fy) * (1.0 - fx)), (0, 1, (1.0 - fy) * fx),
                           (1, 0, fy * (1.0 - fx)), (1, 1, fy * fx)):
        r = np.clip(i0 + dy - s0, 0, height - 1)
        c = np.clip(j0 + dx - t0, 0, width - 1)
        corners.append((r * width + c, weight))
    flat = np.stack([index for index, _weight in corners])
    weight = np.stack([w for _index, w in corners])
    z = heights.ravel()[flat]
    kind = classes.ravel()[flat]
    smooth = (weight * z).sum(axis=0)
    spread = np.maximum(z.max(axis=0) - z.min(axis=0), GROUND_LEAN_SPREAD_M)
    lean = np.tanh((np.asarray(fine_z, dtype=float) - smooth) / spread)
    score = weight + GROUND_LEAN * lean * (z - smooth) / spread
    # The corners of one class weigh together; within the winning class,
    # the corner that weighs most.
    total = sum(np.where(kind == kind[k], score[k], 0.0) for k in range(4))
    if climate is not None:
        # Less the climate's distance of the class's nearest corner.
        apart = _climate_cost(climate, flat)
        nearest = np.stack([np.where(kind == kind[k], apart, np.inf).min(axis=0)
                            for k in range(4)])
        total = total - CLIMATE_LEAN * nearest
    best = np.argmax(total + 1e-6 * score, axis=0)
    return np.take_along_axis(flat, best[None], axis=0)[0], smooth


#: How much a class weighs less, against its corners' reading weights (which
#: sum to one), for each unit of :func:`_climate_cost` its nearest corner's
#: climate stands from the fine cell's.
CLIMATE_LEAN = 2.0
#: The least spread of the simulated cells' climates round a fine cell its
#: distance is measured against, in degrees and in the log of the rain:
#: cells whose climates are the same within these choose by weight alone.
CLIMATE_SPREAD_C = 0.25
CLIMATE_SPREAD_LOG_RAIN = 0.03
#: A fine cell of the other kind (land or sea) than a simulated cell is no
#: analogue of it, whatever its climate.
CLIMATE_OTHER_GROUND = 100.0


def _climate_cost(climate: Mapping[str, np.ndarray], corners: np.ndarray) -> np.ndarray:
    """How far a fine cell's climate is from each of the simulated cells
    round it (``corners``, flat indices into the simulated cells' window,
    stacked), as a sharpened window weighs a parent biome by its climate
    (regional_refinement_simulation._downscale_biomes): the annual
    temperature (the fine cell's by the lapse rate on its own ground) and
    the log of the rain, each over the spread of the corners' own (no less
    than :data:`CLIMATE_SPREAD_C`, :data:`CLIMATE_SPREAD_LOG_RAIN`), so a
    class's edge follows the climate's line between cells a fraction of a
    degree apart. ``climate`` holds the fine cells' ``temp``, ``rain`` and
    ``land`` and the simulated cells' ``coarse_temp``, ``coarse_rain`` and
    ``coarse_land``."""
    temp = np.asarray(climate["coarse_temp"], dtype=float).ravel()[corners]
    rain = np.log(np.maximum(np.asarray(climate["coarse_rain"], dtype=float).ravel()[corners],
                             1.0))
    land = np.asarray(climate["coarse_land"], dtype=bool).ravel()[corners]
    temp_spread = np.maximum(np.ptp(temp, axis=0), CLIMATE_SPREAD_C)
    rain_spread = np.maximum(np.ptp(rain, axis=0), CLIMATE_SPREAD_LOG_RAIN)
    cost = ((np.asarray(climate["temp"], dtype=float) - temp) / temp_spread) ** 2
    cost = cost + ((np.log(np.maximum(np.asarray(climate["rain"], dtype=float), 1.0)) - rain)
                   / rain_spread) ** 2
    return cost + np.where(land == np.asarray(climate["land"], dtype=bool), 0.0,
                           CLIMATE_OTHER_GROUND)


def procedural_surface(world_dir: str, rid: str, level: str, sf, window: Sequence[int],
                       names: Sequence[str], plan: Mapping[str, Any]) -> Dict[str, np.ndarray]:
    """The surface fields ``names`` of procedural step ``sf`` over ``window``
    (``[r0, r1, c0, c1]`` of its cells), derived from the finest simulated
    step and the step's own ground and water (see the module's account)."""
    from .biomes import BIOME_INDEX, WETLAND_CLASSES
    from .config import load_saved_config
    from .manifest import read_json
    from .regional_refinement_geometry import _neighbourhood
    from .region_generation import level_fields
    steps = plan["steps"]
    simulated = [s for s in steps[:sf.step + 1] if s.kind == "simulated"][-1]
    # One fine cell more all round, so a cell's water beside it is seen in
    # any window it is read in.
    r0, r1, c0, c1 = (int(v) + grow for v, grow in zip(window, (-1, 1, -1, 1)))
    ratio = simulated.units // sf.units
    off_r = (simulated.y_units - sf.y_units) // sf.units
    off_c = (sf.x_units - simulated.x_units) // sf.units
    ring = SEARCH_CELLS
    s0, s1 = (r0 + off_r) // ratio - ring, -(-(r1 + off_r) // ratio) + ring
    t0, t1 = (c0 + off_c) // ratio - ring, -(-(c1 + off_c) // ratio) + ring
    wanted = [*names, "biome_id", "canopy", "elevation", "land", "temp_annual",
              "precip_annual"]
    coarse = level_fields(world_dir, rid, level, list(dict.fromkeys(wanted)),
                          step=simulated.step, window=(s0, s1, t0, t1), plan=plan)
    fine = level_fields(world_dir, rid, level,
                        ["elevation", "land", "lake", "is_river", "temp_warmest",
                         "temp_annual", "precip_annual"],
                        step=sf.step, window=(r0, r1, c0, c1), plan=plan)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(config)
    # Each fine cell's simulated cell, as a flat index into the coarse window:
    # the one its surface is read from (``parent``): of the four whose
    # centres surround it, the one whose climate is nearest its own, its
    # temperature by the lapse rate on its own ground (:func:`_read_between`,
    # :func:`_climate_cost`), so a class's edge follows the fine relief and
    # the climate between the simulated cells, not their rows.
    width = t1 - t0
    rows = np.arange(r0, r1) + off_r
    cols = np.arange(c0, c1) + off_c
    seed = zlib.crc32(str(rid).encode("utf-8"))
    biome_c = np.asarray(coarse["biome_id"], dtype=np.int64)
    land_c = np.asarray(coarse["land"], dtype=bool)
    z_c = np.asarray(coarse["elevation"], dtype=float)
    climate = {"temp": fine["temp_annual"], "rain": fine["precip_annual"],
               "land": fine["land"], "coarse_temp": coarse["temp_annual"],
               "coarse_rain": coarse["precip_annual"], "coarse_land": land_c}
    parent, z_between = _read_between(rows, cols, ratio, seed, biome_c, z_c, fine["elevation"],
                                      s0, t0, climate=climate)
    idx = BIOME_INDEX
    wet_ids = [idx[key] for key in (*WETLAND_CLASSES, "flooded_grassland")]
    host = land_c & ~np.isin(biome_c, [idx[key] for key in (
        "lake", "salt_pan", "alpine", "ice_cap", "built_ground")] + wet_ids)
    near_land = _nearest_index(land_c, ring).ravel()
    near_host = _nearest_index(host, ring).ravel()

    z = np.asarray(fine["elevation"], dtype=float)
    land = np.asarray(fine["land"], dtype=bool)
    lake = np.asarray(fine["lake"], dtype=bool) & land
    river = np.asarray(fine["is_river"], dtype=bool) & land
    warmest = np.asarray(fine["temp_warmest"], dtype=float)
    frame = sf.frame
    x = frame.x_min_km + (np.arange(c0, c1) + 0.5) * frame.cell_km
    y = frame.y_max_km - (np.arange(r0, r1) + 0.5) * frame.cell_km
    lat, _lon = frame.inverse_km(*np.meshgrid(x, y))
    from .disc_shape import treeline_lat_deg
    treeline = cfg.treeline_base_m - cfg.treeline_fall_m_per_deg * treeline_lat_deg(
        np.nan_to_num(lat), cfg)
    grows = treeline > 300.0
    # A summer too warm for a tree line (biomes.ALPINE_SUMMER_MARGIN_C).
    from .biomes import ALPINE_SUMMER_MARGIN_C, biome_lines
    treeline = np.where(warmest >= biome_lines(cfg)["tundra"] + ALPINE_SUMMER_MARGIN_C,
                        np.inf, treeline)

    # Where a fine land cell's surface comes from: its simulated cell, or the
    # nearest land cell above where the fine coast reaches past that one's.
    source = np.where(land_c.ravel()[parent], parent, near_land[parent])
    biome = biome_c.ravel()[source]
    origin = source.copy()
    # A lake the fine ground does not hold.
    origin = np.where((biome == idx["lake"]) & ~lake, near_host[source], origin)
    # Alpine ground above whose own fine ground lies below the tree line.
    above = land & grows & (z > treeline)
    parent_above = z_c.ravel()[source] > treeline
    alpine = np.isin(biome_c.ravel()[origin], [idx["alpine"], idx["ice_cap"]])
    origin = np.where(alpine & parent_above & ~above & grows, near_host[origin], origin)
    # A wetland's rise clear of the wet ground.
    kind = biome_c.ravel()[origin]
    wet = np.isin(kind, wet_ids)
    tidal = np.isin(kind, [idx["salt_marsh"], idx["mangrove"]])
    by_water = _neighbourhood(lake | river, np.max)
    # Measured from the simulated cells' heights read between their centres:
    # against its own cell's mean a rise's edge was that cell's square.
    rise = z - z_between > WETLAND_RISE_M
    dried = wet & ~by_water & np.where(tidal, z > TIDAL_MAX_M, rise)
    origin = np.where(dried, near_host[origin], origin)
    biome = biome_c.ravel()[origin]
    # The fine ground's own tree line and snow line.
    fixed = np.isin(biome, [idx[key] for key in ("lake", "salt_pan", "built_ground",
                                                 "sand_dunes", "montane_grassland")])
    polar_ice = (biome == idx["ice_cap"]) & ~parent_above
    lift = above & ~fixed & ~polar_ice
    biome = np.where(lift, idx["alpine"], biome)
    # The world's own ice line (Rules of the world; Köppen's 0 °C).
    from .biomes import biome_lines
    biome = np.where(lift & (warmest < biome_lines(cfg)["ice"]), idx["ice_cap"], biome)
    biome = np.where(lake, idx["lake"], biome)
    # Fine sea: the step above's sea class, or shelf and ocean by depth.
    sea_parent = ~land_c.ravel()[parent]
    by_depth = np.where(z > -float(cfg.shelf_sea_depth_m), idx["shelf"], idx["ocean"])
    biome = np.where(land, biome, np.where(sea_parent, biome_c.ravel()[parent], by_depth))

    from .ringworld import frame_airless
    space = frame_airless(world_dir, frame, np.arange(r0, r1), np.arange(c0, c1))
    if space is not None:
        # A ring's strip beyond its field: bare rock, nothing grows (the
        # world's class for it, world/flat_climate.py), whatever cell above
        # the fine coast borrowed its ground from.
        space = space & land
        biome = np.where(space, idx["polar_desert"], biome)
    out: Dict[str, np.ndarray] = {}
    for name in names:
        dtype = TILE_FIELDS[name]
        if name == "biome_id":
            value = biome
        elif name == "canopy":
            # The simulated cell's canopy, with the tree line's taper on the
            # fine cell's height in place of its own.
            taper_above = _smoothstep(0.0, 700.0, treeline - z_c.ravel()[origin])
            potential = np.clip(np.asarray(coarse["canopy"], dtype=float).ravel()[origin]
                                / np.maximum(taper_above, 0.05), 0.0, 1.0)
            value = potential * _smoothstep(0.0, 700.0, treeline - z)
            bare = ~land | lake | np.isin(biome, [idx["ice_cap"], idx["alpine"]])
            value = np.where(bare, 0.0, np.where(grows, value,
                                                 np.asarray(coarse["canopy"]).ravel()[origin]))
            if space is not None:
                value = np.where(space, 0.0, value)
        elif name == "volcanic_ground":
            value = np.asarray(coarse[name]).ravel()[parent]
        else:
            value = np.where(land, np.asarray(coarse[name]).ravel()[source],
                             OFF_LAND.get(name, 0))
        out[name] = np.asarray(value)[1:-1, 1:-1].astype(dtype)
    return out
