"""Generating a continent map at the Standard level (docs/continent-maps.md, C2).

``generate`` builds every tile of a continent's Standard frame
(world/continents.py) and keeps it under the continent's record:

* **Reading the world.** The world's arrays, its configuration and what the
  tiles measure off its whole grid (world/continent_geology.py
  ``world_aids``) are read once. Each tile is handed the world cut to its
  footprint (world/continent_tiles.py).
* **The continent's yardsticks.** The erosion's relief is the continent's
  land's; its stream power is the 99th percentile of every tile's own on
  its first routing, gathered from all tiles before any is built (a short
  survey), so every tile cuts its valleys on one scale.
* **Tiles in a pool.** Tiles are built in worker processes, as many as the
  machine's spare memory and cores allow, each a pure function of the world,
  the frame and the tile (world/continent_terrain.py, continent_geology.py).
  Each is written as ``standard/<tile>.npz`` with fixed archive dates and
  the world's own field types, and its digest goes in the record, so the
  tiles are the same bytes on any number of workers in any order.
* **The water, once the ground is built** (phase C4). A second pass of the
  pool routes each tile's water on the ground every tile stored
  (world/continent_hydrology.py) and writes ``standard/water/<tile>.npz``;
  the continent's reach graph is traced from them (``standard/reaches.npz``).
  A change to the water's rules routes the water again on the same ground.
* **The surface and life, once the water is routed** (phase C5). A third
  pass classifies each tile's biomes, wetlands, soils, resources, dunes, wild
  life's realms and farming on the ground and water every tile stored
  (world/continent_surface.py) and writes ``standard/surface/<tile>.npz``.
* **Borders and routes, once the surface is classified** (phase C6). The
  realms', states' and counties' borders are settled onto the fine crests
  and rivers and the world's roads, railways and sea lanes laid on the fine
  ground, over the whole frame at once (world/continent_peoples.py), into
  ``standard/places.npz`` and ``standard/places.json``.
* **Resumable.** The record is written as each tile is finished. A cancelled
  or interrupted generation keeps its finished tiles and builds only the
  rest when asked again, while the world and the rules are unchanged.
* **Deleting** a continent map moves its folder to the continents' own
  Trash (``continents/.trash``), kept a week; the record is framed afresh.

The world is only read: no file outside ``continents/`` is written.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import time
import zipfile
from concurrent.futures import FIRST_COMPLETED, wait
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from . import continents as cn
from .continent_sculpt import SHEET_STROKES
from .windows_safe import rename_path, replace_file
from .ui_text import Text

#: Names the rules a tile is built by; a change to them is a new id, and a
#: continent built by another reads out of date. continent-tiles-2 (phase C3):
#: tiles carry the climate on their fine ground as well as the terrain and
#: geology of continent-terrain-1. continent-tiles-3: ground near the shore is
#: eased into its room above or below the datum, never clipped flat onto it,
#: and only the world's own hollows hold dry land below the datum.
#: continent-tiles-4 (phase C9): the erosion's yardsticks are taken to steps
#: of a sixteenth of an octave (:func:`yardstick`), and the strokes painted
#: on the continent are laid on the tiles they reach.
#: continent-tiles-5: a world cell's runoff is kept over its fine land, each
#: cell within its rain, and the evaporation is what the runoff leaves.
#: continent-tiles-6: the rivers' channels are cut into the stored heights
#: (kept with the water), each world cell keeping its mean, and the world's
#: lakes flood the fine ground below their level joined to them.
#: continent-tiles-7: each world lake stands behind a sill at its level
#: where the fine ground below its outlet lay lower.
#: continent-tiles-8: sculpt strokes' means are taken back smoothly per
#: world cell (no cell-sized blocks).
#: continent-tiles-9: a stroke keeps its footprint: the tiles read the world
#: with its fold taken out and lay it whole where it was painted.
#: continent-tiles-10: the sea floor keeps each world cell's mean smoothly
#: (no world-cell staircases along the shelves).
#: continent-tiles-11: the open sea's means are eased between the world's
#: cells, at most 150 m (continent_terrain.sea_floor_ease); coasts, shelves
#: and land are unchanged.
#: continent-tiles-12: a world cell whose cells free to take its mean's
#: correction are under a quarter of it (the coast forms hold the rest)
#: moves its held cells too (regional_refinement_geometry.release_pinned),
#: in the settle and as the world's means are put back: no single cell
#: takes a whole world cell's correction.
#: continent-tiles-13: no sea floor more than continent_terrain
#: .SEA_FLOOR_MARGIN_M below the deepest world cell round it (the world's
#: sea_floor_bound, kept by the settle, the means and the eased open sea):
#: trenches 4 to 7 km deeper than the world's are gone.
#: continent-tiles-14: that margin widened under a cell its neighbours
#: stand above (continent_terrain.sea_floor_margin, up to SEA_FLOOR_LIFT_CAP_M
#: more), so a shelf's edge slopes rather than stepping at world cells.
#: continent-tiles-15: the world's narrow straits stay open and its narrow
#: land bridges whole (continent_terrain.world_links): a band three fine
#: cells wide joins each such pair of world cells' centres.
#: continent-tiles-16: what the sea built (barriers, spits, cays at their
#: crests, lagoons and inlets at their depths) is never let go to share a
#: world cell's mean (release_pinned ``keep``): a barrier stays 1-3 m high.
#: continent-tiles-17: a stroke laid on a map coarser than the one it was
#: painted on, which leaves every cell on its side of the sea, is laid after
#: the world's means are put back, and the ridges and sea floor the tiles
#: read are measured on the world without the strokes' folds.
#: continent-tiles-18: the tiles hold the World map's drawn river courses
#: (continent_terrain.tile_boundary ``fixed``), not the links between its
#: cells' centres, as a region's first step does: a continent's great rivers
#: lie where the World map draws them.
#: continent-tiles-19: a low plain's mean is lifted a few metres towards the
#: ground round it (continent_terrain.low_plain_lift): no flat world-cell
#: blocks a metre above the sea.
#: continent-tiles-20: a world cell's mean moves with the coast the tile drew
#: between the world's cells (continent_terrain.moved_world_means), and a
#: shoal's mean sinks a few metres into the deeper sea round it
#: (continent_terrain.shoal_sink): no flat squares of shallow sea.
TERRAIN_ALGORITHM = "continent-tiles-20"
#: Steps per doubling the continent's yardsticks are taken to: about 4%
#: apart, so an edit that moves the land's relief or the busiest channels'
#: stream power by a fraction of that leaves every tile it does not reach
#: as it was, and the yardsticks stay a function of the world.
YARDSTICK_STEPS = 16
LEVEL = "standard"
#: Where a deleted continent map waits, inside the continents' cache, and
#: for how long.
TRASH_DIR = ".trash"
TRASH_DAYS = 7
#: A tile's archive: its window's fields, the cells it stores and where its
#: window lies on the frame.
TILE_SUFFIX = ".npz"
#: Where a level keeps its tiles' water archives.
WATER_DIR = "water"

#: The terrain and geology fields a tile keeps, with the world archive's type
#: for each (the climate's are world/continent_climate.py's).
TILE_FIELDS = {
    "elevation": np.float32, "land": np.bool_, "coast_kind": np.int8,
    "plate_id": np.int16, "boundary_type": np.int8, "plate_boundary_distance_km": np.float32,
    "boundary_intensity": np.float32, "continental_crust": np.bool_,
    "surface_crust_age_myr": np.float32, "terrain_slope_m_m": np.float32,
    "bedrock_id": np.int16, "lithology_id": np.int16, "rock_family_id": np.int16,
    "surface_cover_id": np.int16, "ridge_evidence": np.float32, "ridge_skeleton_id": np.int16,
    "landform": np.int8, "physiographic_region": np.int16,
}


def ground_fields() -> Dict[str, Any]:
    """The fields a tile's ground archive keeps: terrain, geology, climate."""
    from .continent_climate import TILE_FIELDS as CLIMATE_FIELDS
    return {**TILE_FIELDS, **CLIMATE_FIELDS}


def stored_fields() -> Dict[str, Any]:
    """Every field a tile keeps, with its type: its ground's, the water
    routed once every tile's ground is built (its water archive) and the
    surface classified on both (its surface archive)."""
    from .continent_hydrology import TILE_FIELDS as WATER_FIELDS
    from .continent_surface import TILE_FIELDS as SURFACE_FIELDS
    return {**ground_fields(), **WATER_FIELDS, **SURFACE_FIELDS}


#: Bins of the stream-power survey: log-spaced from 1e-7 to 1e4, so the
#: percentile read from them is good to half a percent.
SURVEY_BINS = np.geomspace(1e-7, 1e4, 2201)

#: Memory one tile worker takes beyond the parent, for the worker count:
#: measured at up to about 0.85 GB with the climate on a Quick world's
#: tiles; a margin over it.
WORKER_BYTES = 1200 * 1024 ** 2


class GenerationStopped(Exception):
    """The author stopped a continent's generation; finished tiles are kept."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def continent_dir(world_dir: str, number: int) -> str:
    return os.path.join(world_dir, cn.CACHE_DIR, str(int(number)))


def tile_path(world_dir: str, number: int, tile_id: str, level: str = LEVEL) -> str:
    return os.path.join(continent_dir(world_dir, number), level, f"{tile_id}{TILE_SUFFIX}")


def water_path(world_dir: str, number: int, tile_id: str, level: str = LEVEL) -> str:
    """A tile's water archive, beside its ground's (phase C4): written once
    every tile's ground is built, so the ground archives are only read."""
    return os.path.join(continent_dir(world_dir, number), level, WATER_DIR,
                        f"{tile_id}{TILE_SUFFIX}")


def reaches_path(world_dir: str, number: int, level: str = LEVEL) -> str:
    """The continent's reach graph (world/continent_hydrology.py)."""
    return os.path.join(continent_dir(world_dir, number), level, f"reaches{TILE_SUFFIX}")


# ---------------------------------------------------------------------------
# Archives
# ---------------------------------------------------------------------------

def write_archive(path: str, arrays: Mapping[str, np.ndarray]) -> str:
    """An ``.npz`` readable by ``np.load``, the same bytes for the same
    arrays: members in name order, every date the zip format's first.
    Written whole and moved into place. Returns its SHA-256."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(arrays):
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            member = io.BytesIO()
            np.lib.format.write_array(member, np.ascontiguousarray(arrays[name]),
                                      allow_pickle=False)
            archive.writestr(info, member.getvalue(), compresslevel=6)
    body = buffer.getvalue()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.{os.getpid()}.tmp"
    with open(temporary, "wb") as handle:
        handle.write(body)
    replace_file(temporary, path)
    return hashlib.sha256(body).hexdigest()


def file_digest(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def detail_bytes(detail: Mapping[str, Any]) -> np.ndarray:
    """A tile's account of its detail, kept in its archive as JSON bytes."""
    text = json.dumps(dict(detail), sort_keys=True, separators=(",", ":"))
    return np.frombuffer(text.encode("utf-8"), dtype=np.uint8).copy()


def read_tile(path: str, names: Optional[Iterable[str]] = None) -> Dict[str, np.ndarray]:
    """A tile archive's arrays: every one, or only ``names`` (and the
    ``window`` and ``owned`` placing them), so a view reading one field does
    not inflate the rest."""
    with np.load(path, allow_pickle=False) as data:
        selected = None if names is None else set(names) | {"window", "owned"}
        wanted = data.files if selected is None else [name for name in data.files if name in selected]
        return {name: np.asarray(data[name]) for name in wanted}


# ---------------------------------------------------------------------------
# Reading the world once
# ---------------------------------------------------------------------------

def _world_inputs(world_dir: str, analysis, continent,
                  edits: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    return world_inputs(world_dir, analysis["grid"], analysis["labels"] == continent["label"],
                        edits)


def world_inputs(world_dir: str, grid, scale_land: np.ndarray,
                 edits: Sequence[Mapping[str, Any]] = (), *, ground_edges=None) -> Dict[str, Any]:
    """The world as every tile of a frame reads it: its arrays, its
    configuration and what the tiles measure off its whole grid. The
    erosion's relief is measured on the world's cells ``scale_land``
    (a continent's land; a region's). For a sub-cell region, the two
    index pairs in ``ground_edges`` extend its native edge elevations to
    surrounding samples after the sculpt folds have been removed.

    ``edits`` are the strokes painted on continent and region maps
    (``continent_sculpt.fold_records``). Their folds are taken out of the
    world's heights before anything is measured off them (:func:`hold_folds`),
    so the ridges and sea floor the tiles read are the world's without them;
    ``inputs["edits"]`` are the records marked to be laid where they were
    painted, then the stamps made on the World map, laid at the tiles' own
    detail (``continent_sculpt.world_stamps``)."""
    from .continent_climate import FIELDS as CLIMATE_FIELDS
    from .continent_climate import SEASONS, season_inputs
    from .continent_climate import world_aids as climate_aids
    from .continent_geology import FIELDS as GEOLOGY_FIELDS
    from .continent_geology import world_aids
    from .continent_hydrology import FIELDS as WATER_FIELDS
    from .continent_hydrology import order_law, world_deltas
    from .continent_hydrology import world_aids as water_aids
    from .continent_surface import FIELDS as SURFACE_FIELDS
    from .continent_surface import world_aids as surface_aids
    from .continent_terrain import FIELDS as TERRAIN_FIELDS
    from .continent_terrain import (SEA_FLOOR_BOUND_FIELD, SEA_FLOOR_EASE_FIELD,
                                    continent_scales, sea_floor_bound, sea_floor_ease)
    from .manifest import read_json
    frames = tuple(f"season_{s}_{q}" for s in SEASONS
                   for q in ("temperature", "precip_raw", "wind_u", "wind_v"))
    names = tuple(dict.fromkeys((*TERRAIN_FIELDS, *GEOLOGY_FIELDS, *CLIMATE_FIELDS, *frames,
                                 *WATER_FIELDS, *SURFACE_FIELDS, "terrain_slope_m_m",
                                 "aridity", "igneous_province_intensity")))
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    from .custom_biomes import normalise as biome_records, signature_ids
    if signature_ids(biome_records(config.get("custom_biomes"))):
        names += ("discharge_min_m3s",)
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in names if name in data.files}
    marked = hold_folds({"fields": fields, "grid": grid, "config": config}, edits)
    marked = marked + hold_world_stamps(world_dir, {"fields": fields, "grid": grid,
                                                    "config": config})
    if ground_edges is not None:
        halo, edge = ground_edges
        z, land = fields["elevation"], fields["land"]
        same = land[halo] == land[edge]
        z[halo] = np.where(same, z[edge], z[halo])
    ridge = read_json(os.path.join(world_dir, "ridge_skeleton.json"), {}) or {}
    physiography = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    thresholds = dict(physiography.get("landform_thresholds") or {})
    if not thresholds:
        from .physiography import landform_thresholds, local_relief
        land = np.asarray(fields["land"], dtype=bool)
        thresholds = landform_thresholds(fields["elevation"], land,
                                         local_relief(grid, fields["elevation"]))
    fields.update(world_aids(grid, fields, ridge, thresholds))
    weights, samples = season_inputs(world_dir)
    fields.update(climate_aids(fields, weights))
    # The half-resolution frames are read through the aids from here on.
    for name in frames:
        fields.pop(name, None)
    water = {"order_fit": list(order_law(fields)),
             "deltas": world_deltas(read_json(os.path.join(world_dir, "world_summary.json"), {})
                                    or {})}
    fields.update(water_aids(world_dir, fields))
    from .config import load_saved_config
    saved = load_saved_config(config)[0]
    fields.update(surface_aids(world_dir, grid, fields, saved))
    from .ringworld import saved_airless
    space = saved_airless(world_dir, saved)
    if space is not None:
        # A ring's strips beyond its field (world/ringworld.py ``airless``):
        # the tiles keep the air's climate and the vacuum's apart.
        fields["_airless"] = space
    # The open sea's means as the tiles keep them, eased between the world's
    # cells; the world's own fields stay as saved.
    sea_level = float(getattr(saved, "sea_level_m", 0.0))
    fields[SEA_FLOOR_EASE_FIELD] = sea_floor_ease(fields["elevation"], fields["land"], sea_level)
    # The deepest the tiles' sea floor may go, under the world's own.
    elevation = fields["elevation"]
    if ground_edges is None:
        bound = sea_floor_bound(elevation, sea_level)
    else:
        # An inland hollow has a local depth, but supplies no submarine
        # relief to the surrounding shelf on a sub-cell region.
        from .continent_terrain import SEA_FLOOR_MARGIN_M
        marine = np.where(fields["land"], sea_level, elevation)
        bound = np.minimum(sea_floor_bound(marine, sea_level), elevation - SEA_FLOOR_MARGIN_M)
    fields[SEA_FLOOR_BOUND_FIELD] = bound
    scales = continent_scales(fields, np.asarray(scale_land, dtype=bool))
    from .crisp_coasts import task_edges
    # The rivers as the World map draws them (world/river_course.py): the
    # tiles hold their great rivers along them, so a continent's or a
    # region's rivers lie where the World map's do
    # (continent_terrain.tile_boundary).
    from .continent_terrain import world_courses
    from .upsample import saved_river_reaches
    courses = world_courses(saved_river_reaches(world_dir, grid, as_lists=False), grid.h, grid.w)
    # The tepuis, tower karst, mesas, inselbergs and badlands the world
    # found, laid in the ground where a tile's cells resolve them.
    from .landform_relief import world_sites
    return {"grid": grid, "fields": fields, "config": config, "water": water, "edits": marked,
            "courses": courses, "landforms": world_sites(world_dir),
            "crisp_edges": task_edges(world_dir, fields["land"]),
            "ridge": {"scales": ridge.get("scales") or {},
                      "evidence_threshold": ridge.get("evidence_threshold"),
                      "height_floor_m": ridge.get("height_floor_m")},
            "landform_thresholds": thresholds, "relief_m": scales["relief_m"],
            "season_weights": [float(w) for w in weights], "season_samples": samples}


def hold_folds(inputs: Dict[str, Any], edits: Sequence[Mapping[str, Any]]
               ) -> List[Dict[str, Any]]:
    """The world as the tiles read it with the strokes' folds taken out of
    its heights, in place, and the edits marked to be laid where they were
    painted (world/continent_sculpt.py ``held_folds``)."""
    from .config import load_saved_config
    from .coast_lasso import is_lasso
    from .continent_sculpt import held_folds
    if not edits:
        return list(edits)
    fields = inputs["fields"]
    sea_level = float(getattr(load_saved_config(inputs["config"])[0], "sea_level_m", 0.0))
    world = fields["elevation"]
    held, marked = held_folds(edits, inputs["grid"], world, sea_level, for_fine_ground=True)
    if np.any(held):
        for name in ("elevation", "hydrology_routing_elevation_m"):
            if name in fields:
                value = np.asarray(fields[name])
                fields[name] = (value.astype(np.float64) - held).astype(value.dtype)
        # A lasso is applied again on the finished fine surface. Its parent
        # footprint starts from the shore before the fold, even when the
        # world grid was coarse enough for the edit to move a cell across it.
        if any(is_lasso(op) for op in marked):
            before = fields["elevation"] > sea_level
            moved_shore = before != (world > sea_level)
            if moved_shore.any():
                fields["land"] = np.where(moved_shore, before, fields["land"])
    return marked


def hold_world_stamps(world_dir: str, inputs: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The stamps made on the World map, marked to be laid whole on the
    tiles' fine cells at their own detail, with what they changed the
    world's cells by taken out of its heights, in place, as
    :func:`hold_folds` takes out the folds (world/continent_sculpt.py
    ``world_stamps``, ``held_world_stamps``)."""
    from .config import load_saved_config
    from .continent_sculpt import held_world_stamps, world_stamps
    fields = inputs["fields"]
    stamps = world_stamps(world_dir, inputs["grid"], fields["elevation"])
    if not stamps:
        return []
    cfg = load_saved_config(inputs["config"])[0]
    held, marked = held_world_stamps(stamps, inputs["grid"], fields["elevation"],
                                     float(getattr(cfg, "sea_level_m", 0.0)), cfg.gravity)
    if np.any(held):
        for name in ("elevation", "hydrology_routing_elevation_m"):
            if name in fields:
                value = np.asarray(fields[name])
                fields[name] = (value.astype(np.float64) - held).astype(value.dtype)
    return marked


def kept_lakes_reaching(edits: Sequence[Mapping[str, Any]], frame, window,
                        radius_km: float) -> List[Dict[str, Any]]:
    """The edits laid on a tile's window that keep a lake's bowl
    (world/craters.py ``keeps_lake``), for its water pass."""
    from .continent_sculpt import reaching
    from .craters import keeps_lake
    lakes = [op for op in edits if keeps_lake(op)]
    if not lakes:
        return []
    return reaching(lakes, frame, window.row0, window.row1, window.col0, window.col1,
                    radius_km)


def continent_seed(world_seed: int, number: int) -> int:
    """The continent's own noise stream: the world's seed and its number."""
    return (int(world_seed) * 0x9E3779B1 + int(number) * 0x85EBCA77 + 0xC2B2AE3D) % (2 ** 63)


def _tasks(world_dir: str, number: int, cf, inputs, scales, mode: str,
           tiles: Sequence[Mapping[str, Any]],
           path_for: Optional[Callable[[str], str]] = None,
           water_for: Optional[Callable[[str], str]] = None,
           edits: Sequence[Mapping[str, Any]] = ()) -> List[Dict[str, Any]]:
    """One self-contained task per tile: the world cut to its footprint.
    ``path_for(tile_id)`` is where each tile's ground is written and
    ``water_for(tile_id)`` its water (by default the continent's Standard
    tiles; a region's first step passes its own). A water task (``mode``
    "water") names the overlapping tiles' ground archives round
    its window; a surface task (``mode`` "surface") its ground and water
    archives. ``edits`` are the strokes painted on continent maps
    (world/continent_sculpt.py); each ground task carries those reaching
    its window, laid on its ground."""
    from .continent_sculpt import reaching
    from .continent_surface import surface_path
    from .continent_terrain import courses_near
    from .continent_tiles import TileWindow, world_crop_for
    grid = inputs["grid"]
    frame = cf.frame
    # Which tile owns a cell is the whole listing's, whichever tiles a
    # region's build under a window takes (region_maps.under_window).
    listed = [tile["id"] for tile in getattr(cf, "listed", cf.tiles)]
    if path_for is None:
        def path_for(tile_id):
            return tile_path(world_dir, number, tile_id)
    if water_for is None:
        def water_for(tile_id):
            return water_path(world_dir, number, tile_id)
    # Water and surface read only the windows that meet this tile. Keep the
    # same neighbour order for ownership along a shared edge.
    adjacent = neighbours(cf) if mode in ("water", "surface") else {}
    out = []
    for tile in tiles:
        window = TileWindow(frame, cf.factor, tile, cf.reach_km)
        crop = world_crop_for(window, grid.h, grid.w, float(grid.radius_km), inputs["fields"])
        laid = reaching(edits, frame, window.row0, window.row1, window.col0, window.col1,
                        float(grid.radius_km)) if edits and mode in ("build", "survey") else []
        out.append({
            "mode": mode, "number": int(number), "tile": dict(tile), "listed": listed,
            "tile_cells": int(cn.TILE_CELLS),
            "frame": {"lat0": frame.lat0, "lon0": frame.lon0, "cell_km": frame.cell_km,
                      "width": frame.w, "height": frame.h, "radius_km": frame.radius_km,
                      "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km},
            "factor": int(cf.factor), "reach_km": float(cf.reach_km),
            "crop": {"height": grid.h, "width": grid.w, "radius_km": float(grid.radius_km),
                     "row0": crop.row0, "row1": crop.row1, "col0": crop.col0,
                     "ncols": crop.ncols, "fields": crop.fields},
            "config": inputs["config"], "seed": int(inputs["seed"]), "scales": dict(scales),
            "ridge": inputs["ridge"], "landform_thresholds": inputs["landform_thresholds"],
            "season_weights": inputs["season_weights"], "season_samples": inputs["season_samples"],
            "path": (water_for(tile["id"]) if mode == "water"
                     else surface_path(world_dir, number, tile["id"]) if mode == "surface"
                     else path_for(tile["id"])),
            "edits": laid,
            # Laid in a flat sheet's km (continent_sculpt.SHEET_STROKES): a
            # tile laid on a sphere before is built again.
            **({"sheet_strokes": SHEET_STROKES} if laid and getattr(grid, "plane", False) else {}),
            "water": dict(inputs.get("water") or {},
                          world_seed=int(inputs["config"].get("seed") or 0),
                          archives=[(tid, path_for(tid)) for tid in adjacent[tile["id"]]]
                          if mode == "water" else []),
            "surface": {"archives": [(tid, path_for(tid)) for tid in adjacent[tile["id"]]],
                        "water_archives": [(tid, water_for(tid)) for tid in adjacent[tile["id"]]]} if mode == "surface" else {},
        })
        if mode == "build" and inputs.get("crisp_edges"):
            # A crisp island's edge is the tile's coast (world/crisp_coasts.py).
            out[-1]["crisp_edges"] = inputs["crisp_edges"]
        if mode == "build" and inputs.get("landforms"):
            # The world's landforms its cells resolve (world/landform_relief.py).
            from .landform_relief import reaching as landforms_reaching
            near = landforms_reaching(inputs["landforms"], frame, window.row0, window.row1,
                                      window.col0, window.col1)
            if near:
                out[-1]["landforms"] = near
        if mode == "water" and edits:
            # The stamped lakes whose bowls the tile's ground holds hold
            # their water as well (world/craters.py ``kept_on``).
            kept_lakes = kept_lakes_reaching(edits, frame, window, float(grid.radius_km))
            if kept_lakes:
                out[-1]["kept_lakes"] = kept_lakes
        if mode != "surface":
            # Its rivers are held along the World map's drawn courses.
            courses = courses_near(inputs.get("courses"), crop.row0, crop.row1, crop.col0,
                                   crop.ncols)
            if courses is not None:
                out[-1]["courses"] = courses
    return out


# ---------------------------------------------------------------------------
# One tile (run in a worker process)
# ---------------------------------------------------------------------------

def _peak_rss_bytes() -> Optional[int]:
    from .process_memory import peak_rss_mb

    try:
        return int(peak_rss_mb() * 1024 ** 2)
    except (OSError, ValueError):
        return None


def owned_fields(fields, dtypes, owned):
    """Pack each tile field once, leaving a zero at cells stored by its neighbour."""
    complete = owned.all()
    arrays = {}
    for name, dtype in dtypes.items():
        value = np.asarray(fields[name])
        if dtype == np.float16:
            value = np.clip(value, -65000.0, 65000.0)
        if complete and value.shape == owned.shape:
            arrays[name] = value.astype(dtype, copy=False)
        else:
            output = np.zeros(owned.shape, dtype=dtype)
            np.copyto(output, value, where=owned, casting="unsafe")
            arrays[name] = output
    return arrays


def run_tile(task: Mapping[str, Any]) -> Dict[str, Any]:
    """Survey or build one tile (``task["mode"]``). A build writes the tile's
    archive and returns its digest; a survey returns the histogram of its
    stored land cells' stream power on its first routing."""
    from .allocator import release_freed_blocks
    from .config import load_saved_config
    from .continent_climate import tile_climate
    from .continent_geology import tile_geology
    from .continent_terrain import survey_power, tile_ground
    from .continent_tiles import TileWindow, WorldCrop
    from .frames import LAEAFrame
    # The tile this worker built before is freed: its blocks are handed back
    # (world/allocator.py), or a worker's peak climbs with every tile it builds.
    release_freed_blocks()
    started = time.perf_counter()
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    c = task["crop"]
    crop = WorldCrop(c["height"], c["width"], c["radius_km"], c["row0"], c["row1"],
                     c["col0"], c["ncols"], c["fields"], courses=task.get("courses"))
    owned = window.ownership(crop, task["listed"], task["tile_cells"])
    cfg, _report = load_saved_config(task["config"])
    timings: Dict[str, float] = {"window": round(time.perf_counter() - started, 4)}
    if task["mode"] == "water":
        return _run_water(task, window, crop, owned, cfg, started, timings)
    if task["mode"] == "surface":
        from .continent_surface import run_surface
        return run_surface(task, window, crop, owned, cfg, started, timings)
    if task["mode"] == "survey":
        power = survey_power(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                             owned=owned, edits=task.get("edits"),
                             subcell_relief=task.get("subcell_relief", False))
        counts, _edges = np.histogram(power, bins=SURVEY_BINS)
        below = int((power < SURVEY_BINS[0]).sum())
        return {"id": task["tile"]["id"], "counts": counts.astype(np.int64), "below": below,
                "seconds": round(time.perf_counter() - started, 3)}
    ground = tile_ground(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                         timings=timings, edits=task.get("edits"), drawing=task.get("drawing"),
                         crisp_edges=task.get("crisp_edges"),
                         subcell_relief=task.get("subcell_relief", False),
                         landforms=task.get("landforms"))
    clock = time.perf_counter()
    geology = tile_geology(window, crop, ground, seed=task["seed"], ridge_report=task["ridge"],
                           landform_thresholds=task["landform_thresholds"])
    if task.get("edits"):
        # A moved island keeps its own rocks (world/region_island_moves.py).
        from .region_island_moves import lay_rocks
        lay_rocks(task["edits"], window.lat, window.lon, ground["land"], geology)
    release_freed_blocks()
    timings["geology"] = round(time.perf_counter() - clock, 4)
    clock = time.perf_counter()
    shore = crop
    if task.get("drawing"):
        from .earth_region_ground import shore_climate
        shore = shore_climate(crop, task["drawing"], cfg)
    climate = tile_climate(window, shore, ground, cfg, season_samples=task["season_samples"],
                           weights=task["season_weights"])
    release_freed_blocks()
    timings["climate"] = round(time.perf_counter() - clock, 4)
    arrays = {"owned": owned,
              "window": np.array([window.row0, window.row1, window.col0, window.col1,
                                  window.factor], dtype=np.int64)}
    if task.get("detail") is not None:
        # What of the tile is simulated, procedural or derived (a region's
        # first step, world/region_generation.py), so maps can say so.
        arrays["detail"] = detail_bytes(task["detail"])
    merged = {**ground, **geology, **climate}
    arrays.update(owned_fields(merged, ground_fields(), owned))
    clock = time.perf_counter()
    digest = write_archive(task["path"], arrays)
    timings["write"] = round(time.perf_counter() - clock, 4)
    land = owned & ground["land"]
    return {"id": task["tile"]["id"], "digest": digest,
            "bytes": os.path.getsize(task["path"]), "cells": int(owned.sum()),
            "land_cells": int(land.sum()), "solved_cells": int(window.shape[0] * window.shape[1]),
            "seconds": round(time.perf_counter() - started, 3), "timings": timings,
            "peak_rss_bytes": _peak_rss_bytes(),
            "coast_forms": ground.get("coast_forms")}


def _run_water(task, window, crop, owned, cfg, started, timings) -> Dict[str, Any]:
    """Route one tile's water on the ground every tile stored and write its
    water archive (world/continent_hydrology.py)."""
    from .allocator import release_freed_blocks
    from .continent_hydrology import TILE_FIELDS as WATER_FIELDS
    from .continent_hydrology import assemble, tile_water
    water = task["water"]
    clock = time.perf_counter()
    ground = assemble(window, crop, water["archives"])
    release_freed_blocks()
    timings["assemble"] = round(time.perf_counter() - clock, 4)
    kept = None
    if task.get("kept_lakes"):
        from .craters import kept_on
        kept = kept_on(task["kept_lakes"], window.lat, window.lon, crop.radius_km)
    result = tile_water(window, crop, ground, cfg, seed=water["world_seed"],
                        corridor_seed=task["seed"],
                        order_fit=water["order_fit"], deltas=water["deltas"],
                        weights=task["season_weights"], samples=task["season_samples"],
                        timings=timings, kept=kept, earth=task.get("drawing"))
    if task.get("lasso_scope") and os.path.isfile(task["path"]):
        from .coast_lasso import mask_on
        # Water still reroutes on the edited coast. Channel incision outside
        # the lasso must leave the height the map had before the edit.
        try:
            previous = read_tile(task["path"], ("elevation", "owned"))
        except (OSError, ValueError, KeyError):
            previous = {}
        if np.shape(previous.get("elevation")) == np.shape(previous.get("owned")) == owned.shape:
            editable = mask_on(task["lasso_scope"], window.lat, window.lon,
                               window.cell_km, crop.radius_km)
            keep = ~editable & owned & previous["owned"]
            result["elevation"][keep] = previous["elevation"][keep]
    if task.get("drawing"):
        # A region's drawn rivers run where the author drew them.
        from .region_drawing import tile_rivers
        drawn = tile_rivers(task["drawing"], window)
        if drawn is not None:
            result["is_river"] = np.asarray(result["is_river"], dtype=bool) | (
                drawn & np.asarray(ground["land"], dtype=bool)
                & ~np.asarray(result["sealed_runoff_mask"], dtype=bool))
    arrays = {"owned": owned,
              "window": np.array([window.row0, window.row1, window.col0, window.col1,
                                  window.factor], dtype=np.int64)}
    arrays.update(owned_fields(result, WATER_FIELDS, owned))
    clock = time.perf_counter()
    digest = write_archive(task["path"], arrays)
    timings["write"] = round(time.perf_counter() - clock, 4)
    lakes = [r for r in result["lake_records"] if owned.flat[r["pit"]]]
    return {"id": task["tile"]["id"], "digest": digest, "bytes": os.path.getsize(task["path"]),
            "seconds": round(time.perf_counter() - started, 3), "timings": timings,
            "peak_rss_bytes": _peak_rss_bytes(),
            "hollow_lakes": {"open": sum(r["regime"] == "open" for r in lakes),
                             "closed": sum(r["regime"] != "open" for r in lakes)}}


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------

#: The tile workers together may hold at most this share of the memory
#: installed. macOS counts inactive pages as available, and an app's
#: inactive pages are given up only by compressing or swapping them: on an
#: 8 GB laptop with a browser open, "available" can read 5 GB that a build
#: cannot have without the machine swapping.
WORKERS_TOTAL_SHARE = 0.5


def tile_workers(tiles: int, worker_bytes: int, available: int, total: int = 0,
                 cpus: Optional[int] = None) -> int:
    """Tile workers to run at once: no more than the cores less one, the
    tiles, and what this machine's memory holds at ``worker_bytes`` each:
    the memory available now less a reserve (the larger of 2 GB and a
    fifth), and at most :data:`WORKERS_TOTAL_SHARE` of the memory installed
    (``total``; 0 when unknown). One when the memory cannot be read."""
    from .generation_performance import RESERVE_BYTES
    from .generation_performance import foreground_cores
    cores = int(cpus if cpus is not None else foreground_cores())
    requested = min(max(1, int(tiles)), max(1, cores - 1))
    if requested <= 1 or available <= 0:
        return 1
    spare = max(0, int(available) - max(RESERVE_BYTES, int(available) // 5))
    if total > 0:
        spare = min(spare, int(WORKERS_TOTAL_SHARE * int(total)))
    return max(1, min(requested, spare // max(1, int(worker_bytes))))


def worker_count(tiles: int, *, limit: Optional[int] = None,
                 worker_bytes: int = WORKER_BYTES) -> int:
    """Tile workers to run at once on this machine now (:func:`tile_workers`),
    and no more than ``limit``."""
    from .read_caches import room_for_work
    if limit is not None:
        tiles = min(max(1, int(tiles)), max(1, int(limit)))
    from .generation_performance import foreground_cores
    if min(max(1, int(tiles)), max(1, foreground_cores() - 1)) <= 1:
        return 1
    available, total = room_for_work()
    return tile_workers(tiles, worker_bytes, available, total)


#: The tile workers one build shares across its phases (shared_tile_workers).
_SHARED_POOL: ContextVar = ContextVar("continent_shared_pool", default=None)


@contextmanager
def shared_tile_workers():
    """One set of tile worker processes for every phase of a build.

    Each phase (survey, build, water, surface) started its own pool and
    waited for it to wind down: 4.9 of a continent's 11 s on an M5 Pro
    (GPU1, 6 Dec 2026), and starting processes costs Windows far more.
    Inside this scope :func:`_run_all` keeps the first pool it starts and
    hands it the later phases whose worker cap it fits; a phase capped
    lower (for memory) still gets its own. The pool winds down when the
    scope ends, however it ends. Results are the same: each task is built
    by the same function from the same inputs, in whichever worker."""
    holder = {"pool": None, "size": 0}
    token = _SHARED_POOL.set(holder)
    try:
        yield holder
    finally:
        _SHARED_POOL.reset(token)
        if holder["pool"] is not None:
            holder["pool"].shutdown(wait=True, cancel_futures=True)


def _drain(pool, tasks, runner, deliver, stop):
    pending = {pool.submit(runner, task) for task in tasks}
    try:
        while pending:
            finished, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            for future in finished:
                deliver(future.result())
            if stop():
                for future in pending:
                    future.cancel()
                for future in pending:
                    if not future.cancelled():
                        try:
                            deliver(future.result())
                        except Exception:  # a tile cut short is built again next time
                            pass
                raise GenerationStopped("Stopped by the author")
    finally:
        for future in pending:
            future.cancel()


def _run_all(tasks: Sequence[Mapping[str, Any]], workers: int,
             done: Callable[[Dict[str, Any]], None], stop: Callable[[], bool],
             log: Callable[[str], None] = lambda _line: None,
             runner: Callable[[Mapping[str, Any]], Dict[str, Any]] = None) -> None:
    """Run every task, calling ``done`` with each result as it arrives (in any
    order), on ``workers`` processes (here, for one). ``stop`` is asked
    between results; when it says so the queued tasks are dropped, those
    running are let finish and kept, and :class:`GenerationStopped` is raised.
    A pool that cannot run (a worker that could not start) leaves the rest
    to be built here, one after another, to the same bytes. ``runner``
    builds one task (default :func:`run_tile`; a module-level function, so
    a worker process can import it)."""
    runner = run_tile if runner is None else runner
    from .planar_grid import current_sheet
    if current_sheet() is not None:
        # A flat world's closer map: every tile, here or in a worker
        # process, is built on the sheet (world/flat_closer.py).
        import functools
        from .flat_closer import on_sheet
        runner = functools.partial(on_sheet, current_sheet(), runner)
    finished_ids = set()

    def deliver(result):
        finished_ids.add(result["id"])
        done(result)

    def serially(remaining):
        for task in remaining:
            if stop():
                raise GenerationStopped("Stopped by the author")
            deliver(runner(task))

    if workers <= 1:
        serially(tasks)
        return
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool
    from .generation_performance import start_subworker
    context = multiprocessing.get_context("spawn")
    holder = _SHARED_POOL.get()
    try:
        if holder is not None and (holder["pool"] is None
                                   or min(len(tasks), holder["size"]) <= workers):
            if holder["pool"] is None:
                holder["pool"] = ProcessPoolExecutor(max_workers=workers, mp_context=context,
                                                     initializer=start_subworker)
                holder["size"] = workers
            try:
                _drain(holder["pool"], tasks, runner, deliver, stop)
            except BrokenProcessPool:
                broken, holder["pool"], holder["size"] = holder["pool"], None, 0
                broken.shutdown(wait=False, cancel_futures=True)
                raise
        else:
            with ProcessPoolExecutor(max_workers=workers, mp_context=context,
                                     initializer=start_subworker) as pool:
                _drain(pool, tasks, runner, deliver, stop)
    except BrokenProcessPool as exc:
        log(f"[continent] the tile workers stopped ({exc}); building the rest here")
        serially([task for task in tasks if task["tile"]["id"] not in finished_ids])


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def _inputs_key(analysis, record: Mapping[str, Any], seed: int, edits: str = "") -> str:
    """What a generated continent depends on, as a digest: the world's
    arrays, the strokes painted on it (``edits``, their stamp), the frame,
    the rules and the noise seed."""
    key = {"world": analysis["digest"], "edits": str(edits), "frame": _frame_key(record, seed)}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()


def _frame_key(record: Mapping[str, Any], seed: int) -> str:
    """What a continent's tiles share whatever the world holds: the frame,
    the rules and the noise seed. While it stands, the continent's
    yardsticks are kept and each tile is built again only when its own
    share of the world changes (:func:`task_key`)."""
    level = record["levels"][LEVEL]
    key = {"frame": record["frame"],
           "level": {k: level[k] for k in ("factor", "cell_km", "width", "height")},
           "framing": cn.ALGORITHM, "terrain": TERRAIN_ALGORITHM, "seed": int(seed)}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()


def _plain(value):
    return value.tolist() if hasattr(value, "tolist") else str(value)


def water_only_fields() -> frozenset:
    """The world's fields only a tile's water reads (and the water's aids):
    its ground, geology and climate never do, so a change to them (a
    watershed reaching another terminal after an edit) leaves a tile's
    ground as it was."""
    from .continent_climate import AID_FIELDS as CLIMATE_AIDS
    from .continent_climate import FIELDS as CLIMATE_FIELDS
    from .continent_geology import FIELDS as GEOLOGY_FIELDS
    from .continent_hydrology import FIELDS as WATER_FIELDS
    from .continent_terrain import FIELDS as TERRAIN_FIELDS
    ground = {*TERRAIN_FIELDS, *GEOLOGY_FIELDS, *CLIMATE_FIELDS, *CLIMATE_AIDS,
              "terrain_slope_m_m"}
    return frozenset({*WATER_FIELDS, "_lake_level_m", "_endorheic"} - ground)


def task_key(task: Mapping[str, Any], ground: Optional[Mapping[str, Optional[str]]] = None
             ) -> str:
    """What one tile's archive is made from, as a digest: everything its task
    carries (the world cut to its window with its arrays' bytes, the frame,
    the yardsticks, the rules and the strokes laid on it), and for a water
    task the digests of the ground archives it reads (``ground``, by tile
    id). A ground or survey task leaves out what only the water reads
    (:func:`water_only_fields`). Equal keys build the same bytes, so a tile
    whose key holds is kept."""
    digest = hashlib.sha256()
    crop = task["crop"]
    routed = task.get("mode") in ("water", "surface")
    skipped = frozenset() if routed else water_only_fields()
    plain = {k: v for k, v in task.items() if k not in ("path", "crop", "water", "surface")}
    if isinstance(plain.get("drawing"), Mapping):
        # A drawn region's sheet is named by its digest, wherever it lies.
        plain["drawing"] = {k: v for k, v in plain["drawing"].items() if k != "path"}
    plain["crop"] = {k: crop[k] for k in ("height", "width", "radius_km", "row0", "row1",
                                          "col0", "ncols")}
    if routed:
        plain["water"] = {k: v for k, v in (task.get("water") or {}).items() if k != "archives"}
    digest.update(json.dumps(plain, sort_keys=True, default=_plain).encode("utf-8"))
    for name in sorted(crop["fields"]):
        if name in skipped:
            continue
        value = np.ascontiguousarray(crop["fields"][name])
        digest.update(f"|{name}|{value.dtype.str}|{value.shape}|".encode("utf-8"))
        digest.update(value)
    if ground is not None:
        digest.update(json.dumps(sorted(ground.items())).encode("utf-8"))
    return digest.hexdigest()


def _window_box(tile: Mapping[str, Any], factor: int) -> tuple:
    """The fine rows and columns a tile solves (``TileWindow``'s window)."""
    from .continent_tiles import MARGIN_BLOCKS
    f = max(1, int(factor))
    r0, r1, c0, c1 = (int(v) for v in tile["halo"])
    grow = MARGIN_BLOCKS * f
    return ((r0 // f) * f - grow, -(-r1 // f) * f + grow,
            (c0 // f) * f - grow, -(-c1 // f) * f + grow)


def neighbours(cf) -> Dict[str, List[str]]:
    """Each tile's id -> the tiles whose windows overlap its own (itself
    too): the ground archives its water reads."""
    boxes = {tile["id"]: _window_box(tile, cf.factor) for tile in cf.tiles}
    out = {}
    for tile_id, (r0, r1, c0, c1) in boxes.items():
        out[tile_id] = [other for other, (s0, s1, d0, d1) in boxes.items()
                        if r0 < s1 and s0 < r1 and c0 < d1 and d0 < c1]
    return out


def _save(world_dir: str, number: int, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(cn.record_path(world_dir, number), record)
    if record.get("status") == "generated":
        # Validation read the partial record. Cache the final status while
        # the analysis is warm, so the first Fine request is a pure reader
        # of Standard, even after Studio releases the analysis.
        cn.continent_record(world_dir, number)


def generate(world_dir: str, number: int, *, progress: Optional[Callable[[float, str], None]] = None,
             stop: Optional[Callable[[], bool]] = None, log: Optional[Callable[[str], None]] = None,
             workers: Optional[int] = None) -> Dict[str, Any]:
    """Build (or finish building, or bring up to date) continent ``number``'s
    Standard tiles.

    A continent generated before keeps every tile whose share of the world
    and whose painted strokes are unchanged (:func:`task_key`): after a
    sculpt, only the tiles the edit reaches are built again, and their water
    and the tiles' whose water reads them routed again. ``progress(fraction,
    label)`` and ``log(line)`` report; ``stop()`` asks whether to stop
    (finished tiles are kept). ``workers`` caps the tile workers (default:
    :func:`worker_count`). Returns the record.
    """
    with shared_tile_workers():
        return _generate(world_dir, number, progress=progress, stop=stop, log=log,
                         workers=workers)


def _generate(world_dir: str, number: int, *, progress, stop, log, workers) -> Dict[str, Any]:
    from .coast_lasso import edited_loops, is_lasso
    from .continent_hydrology import WATER_ALGORITHM
    from .continent_sculpt import digest as edits_digest
    from .continent_peoples import build as lay_places
    from .continent_peoples import held as places_held
    from .continent_sculpt import fold_records
    from .manifest import read_json
    progress = progress or (lambda _fraction, _label: None)
    stop = stop or (lambda: False)
    log = log or (lambda _line: None)
    started = time.perf_counter()
    analysis = cn.analyse(world_dir)
    continent = cn._find(analysis, number)
    cf = continent["frames"][LEVEL]
    fresh = cn.build_record(world_dir, analysis, continent)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = continent_seed(int(config.get("seed") or 0), number)
    edits = fold_records(world_dir)
    plane = getattr(analysis["grid"], "plane", False)
    key = _inputs_key(analysis, fresh, seed,
                      edits_digest(edits) + (f"+{SHEET_STROKES}" if plane and edits else ""))
    frame_key = _frame_key(fresh, seed)
    stored = read_json(cn.record_path(world_dir, number), None)
    candidates: Dict[str, Dict[str, Any]] = {}
    surveys: Dict[str, Dict[str, Any]] = {}
    same_frame = isinstance(stored, Mapping) and (
        stored.get("generation") or {}).get("frame_key") == frame_key
    if same_frame:
        for tile in (stored.get("levels") or {}).get(LEVEL, {}).get("tiles") or []:
            if isinstance(tile.get("survey"), Mapping):
                surveys[tile["id"]] = dict(tile["survey"])
            digest = tile.get("digest")
            if digest and file_digest(tile_path(world_dir, number, tile["id"])) == digest:
                candidates[tile["id"]] = dict(tile)
    else:
        # Nothing of an older build is reused: its tiles were framed on other
        # land, or made by other rules.
        shutil.rmtree(os.path.join(continent_dir(world_dir, number), LEVEL), ignore_errors=True)

    def water_held(tile):
        return (tile.get("water_algorithm") == WATER_ALGORITHM and bool(tile.get("water_digest"))
                and file_digest(water_path(world_dir, number, tile["id"])) == tile["water_digest"])

    reaches_kept = same_frame and bool(
        (stored.get("generation") or {}).get("reaches", {}).get("digest")) and file_digest(
        reaches_path(world_dir, number)) == stored["generation"]["reaches"]["digest"]
    from .continent_surface import SURFACE_ALGORITHM, surface_path

    def surface_held(tile):
        return (tile.get("surface_algorithm") == SURFACE_ALGORITHM
                and bool(tile.get("surface_digest"))
                and file_digest(surface_path(world_dir, number, tile["id"]))
                == tile["surface_digest"])

    if (same_frame and stored["generation"].get("inputs") == key
            and stored["generation"].get("scales") is not None
            and len(candidates) == len(cf.tiles) and reaches_kept
            and all(water_held(tile) and surface_held(tile) for tile in candidates.values())):
        # Every tile is built from this world and these strokes: nothing to do
        # but lay the borders and routes again when the world's files changed.
        record = {**stored, "status": "generated", "generated_levels": [LEVEL]}
        if not places_held(world_dir, number, record):
            progress(0.5, Text("Laying the continent's roads and borders"))
            record["generation"] = {**record["generation"],
                                    "places": lay_places(world_dir, number, record)}
            _save(world_dir, number, record)
        elif stored.get("status") != "generated":
            _save(world_dir, number, record)
        progress(1.0, Text("The continent map is ready"))
        return record
    progress(0.01, Text("Reading the world for the continent map…"))
    inputs = _world_inputs(world_dir, analysis, continent, edits)
    inputs["seed"] = seed
    edits = inputs["edits"]
    read_seconds = round(time.perf_counter() - started, 3)
    record = dict(fresh)
    record["status"] = "partial"
    record["generated_levels"] = []
    generation = {"algorithm": TERRAIN_ALGORITHM, "level": LEVEL, "inputs": key,
                  "frame_key": frame_key, "seed": seed, "scales": None,
                  "edits": len(edits), "timings": {"read_seconds": read_seconds},
                  **({"sheet_strokes": SHEET_STROKES} if plane else {})}
    lasso_scope = []
    lassos = [op for op in edits if is_lasso(op)]
    if lassos:
        generation["coast_lassos"] = lassos
        if same_frame and len(lassos) == len(edits):
            old = stored["generation"].get("coast_lassos") or []
            if len(old) == stored["generation"].get("edits", 0):
                # Preserve the unfinished scope if the previous run stopped
                # between writing a new terrain tile and routing its water.
                lasso_scope = ((stored["generation"].get("coast_lasso_scope") or [])
                               + edited_loops(old, lassos))
                if lasso_scope:
                    generation["coast_lasso_scope"] = lasso_scope
    record["generation"] = generation
    tiles_by_id = {tile["id"]: dict(tile) for tile in record["levels"][LEVEL]["tiles"]}

    def publish():
        record["levels"][LEVEL]["tiles"] = [tiles_by_id[t["id"]] for t in cf.tiles]
        _save(world_dir, number, record)

    count = workers if workers is not None else worker_count(len(cf.tiles))

    # -- the continent's stream power, from every tile's first routing -----
    # Each tile's histogram is kept with it, under what it was surveyed from:
    # after an edit only the tiles whose share of the world changed are
    # surveyed again, and the yardsticks stay a function of the world.
    survey_started = time.perf_counter()
    survey_keys = {}
    unsurveyed = []
    # The yardsticks it was built with hold while the world's stay within a
    # step of them (region_generation.held_yardstick).
    from .region_generation import held_yardstick
    built_with = ((stored.get("generation") or {}).get("scales") or {}) if same_frame else {}
    relief_m = held_yardstick(yardstick(inputs["relief_m"]), built_with.get("relief_m"))
    for task in _tasks(world_dir, number, cf, inputs, {"relief_m": relief_m},
                       "survey", cf.tiles, edits=edits):
        tile_id = task["tile"]["id"]
        survey_keys[tile_id] = task_key(task)
        held = surveys.get(tile_id)
        if held and held.get("key") == survey_keys[tile_id]:
            tiles_by_id[tile_id]["survey"] = held
        else:
            tiles_by_id[tile_id].pop("survey", None)
            unsurveyed.append(task)
    surveyed = []

    def surveyed_one(result):
        counts = np.asarray(result["counts"])
        bins = np.flatnonzero(counts)
        tiles_by_id[result["id"]]["survey"] = {
            "key": survey_keys[result["id"]], "below": int(result["below"]),
            "bins": bins.astype(int).tolist(), "counts": counts[bins].astype(int).tolist()}
        surveyed.append(result["id"])
        done = len(cf.tiles) - len(unsurveyed) + len(surveyed)
        progress(0.02 + 0.08 * done / max(1, len(cf.tiles)),
                 Text("Measuring the continent's rivers: tile {done} of {total}", done=done, total=len(cf.tiles)))

    _run_all(unsurveyed, count, surveyed_one, stop, log)
    counts = np.zeros(SURVEY_BINS.size - 1, dtype=np.int64)
    below = 0
    for tile in cf.tiles:
        survey = tiles_by_id[tile["id"]]["survey"]
        np.add.at(counts, np.asarray(survey["bins"], dtype=np.int64),
                  np.asarray(survey["counts"], dtype=np.int64))
        below += int(survey["below"])
    scales = {"relief_m": relief_m,
              "power": held_yardstick(yardstick(_percentile(counts, below, 99.0)),
                                      built_with.get("power"))}
    generation["scales"] = scales
    generation["timings"]["survey_seconds"] = round(time.perf_counter() - survey_started, 3)
    generation["timings"]["tiles_surveyed"] = len(unsurveyed)

    # -- the tiles: those whose share of the world or strokes changed -------
    build_tasks = {task["tile"]["id"]: task
                   for task in _tasks(world_dir, number, cf, inputs, scales, "build", cf.tiles,
                                      edits=edits)}
    keys = {tile_id: task_key(task) for tile_id, task in build_tasks.items()}
    kept = {tile_id: tile for tile_id, tile in candidates.items()
            if tile.get("key") == keys.get(tile_id)}
    for tile_id, tile in kept.items():
        tiles_by_id[tile_id] = {**tile, "survey": tiles_by_id[tile_id]["survey"]}
    log(f"[continent] read the world in {read_seconds:.1f} s; "
        f"{len(cf.tiles)} tiles, {len(kept)} kept")
    publish()
    todo = [build_tasks[tile["id"]] for tile in cf.tiles if tile["id"] not in kept]
    build_started = time.perf_counter()
    built: List[Dict[str, Any]] = []

    def built_one(result):
        tile = tiles_by_id[result["id"]]
        # Its water is routed again on the new ground.
        for name in ("water_digest", "water_routed_digest", "water_key"):
            tile.pop(name, None)
        tile.update({"digest": result["digest"], "bytes": result["bytes"],
                     "cells": result["cells"], "land_cells": result["land_cells"],
                     "solved_cells": result["solved_cells"], "seconds": result["seconds"],
                     "peak_rss_bytes": result["peak_rss_bytes"], "key": keys[result["id"]],
                     "edits": len(build_tasks[result["id"]]["edits"])})
        built.append(result)
        publish()
        done = len(kept) + len(built)
        progress(0.1 + 0.4 * done / max(1, len(cf.tiles)),
                 Text("Building the continent map: tile {done} of {total}", done=done, total=len(cf.tiles)))

    try:
        _run_all(todo, count, built_one, stop, log)
    except GenerationStopped:
        generation["timings"]["build_seconds"] = round(time.perf_counter() - build_started, 3)
        publish()
        raise
    generation["timings"]["build_seconds"] = round(time.perf_counter() - build_started, 3)

    # -- the water, once every tile's ground is stored -----------------------
    water_started = time.perf_counter()
    reads = neighbours(cf)
    water_tasks = {task["tile"]["id"]: task
                   for task in _tasks(world_dir, number, cf, inputs, scales, "water", cf.tiles,
                                      edits=edits)}
    water_keys = {tile_id: task_key(task, {other: tiles_by_id[other].get("digest")
                                           for other in reads[tile_id]})
                  for tile_id, task in water_tasks.items()}
    if lasso_scope:
        for task in water_tasks.values():
            task["lasso_scope"] = lasso_scope
    thirsty = {tile["id"] for tile in cf.tiles
               if not (water_held(tiles_by_id[tile["id"]])
                       and tiles_by_id[tile["id"]].get("water_key") == water_keys[tile["id"]])}
    if thirsty:
        # A tile the last tracing carried a river into holds that river in
        # its water; it is routed afresh with the rest, so the tracing
        # starts from what each tile routed.
        thirsty |= {tile["id"] for tile in cf.tiles
                    if tiles_by_id[tile["id"]].get("water_digest")
                    != tiles_by_id[tile["id"]].get("water_routed_digest")}
    water_results: List[Dict[str, Any]] = []

    def watered_one(result):
        tile = tiles_by_id[result["id"]]
        tile.update({"water_digest": result["digest"], "water_routed_digest": result["digest"],
                     "water_bytes": result["bytes"], "water_seconds": result["seconds"],
                     "water_algorithm": WATER_ALGORITHM, "water_key": water_keys[result["id"]]})
        water_results.append(result)
        publish()
        done = len(cf.tiles) - len(thirsty) + len(water_results)
        progress(0.5 + 0.25 * done / max(1, len(cf.tiles)),
                 Text("Routing the continent's rivers and lakes: tile {done} of {total}",
                      done=done, total=len(cf.tiles)))

    try:
        _run_all([water_tasks[tile["id"]] for tile in cf.tiles if tile["id"] in thirsty],
                 count, watered_one, stop, log)
    except GenerationStopped:
        generation["timings"]["water_seconds"] = round(time.perf_counter() - water_started, 3)
        publish()
        raise
    generation["timings"]["water_seconds"] = round(time.perf_counter() - water_started, 3)
    clock = time.perf_counter()
    if thirsty or not reaches_kept:
        progress(0.76, Text("Tracing the continent's rivers"))
        generation["reaches"] = write_reaches(world_dir, number, cf)
        for tile_id, digest in generation["reaches"].pop("rewritten").items():
            tiles_by_id[tile_id]["water_digest"] = digest
            tiles_by_id[tile_id]["water_bytes"] = os.path.getsize(water_path(world_dir, number,
                                                                             tile_id))
    else:
        generation["reaches"] = dict(stored["generation"]["reaches"])
    generation["timings"]["reaches_seconds"] = round(time.perf_counter() - clock, 3)

    # -- the surface and life, once the water is routed ----------------------
    # A tile's surface is kept while what it is classified on is: its cut of
    # the world and the ground and water archives round it.
    surface_started = time.perf_counter()
    surface_tasks = {task["tile"]["id"]: task
                     for task in _tasks(world_dir, number, cf, inputs, scales, "surface",
                                        cf.tiles)}
    surface_keys = {tile_id: task_key(task, {
        other: f"{tiles_by_id[other].get('digest')}|{tiles_by_id[other].get('water_digest')}"
        for other in reads[tile_id]}) for tile_id, task in surface_tasks.items()}
    surfaced = {tile["id"] for tile in cf.tiles
                if surface_held(tiles_by_id[tile["id"]])
                and tiles_by_id[tile["id"]].get("surface_key") == surface_keys[tile["id"]]}
    bare = [tile for tile in cf.tiles if tile["id"] not in surfaced]
    for tile_id in [t["id"] for t in bare]:
        tiles_by_id[tile_id].pop("surface_digest", None)
    surface_results: List[Dict[str, Any]] = []

    def surfaced_one(result):
        tile = tiles_by_id[result["id"]]
        tile.update({"surface_digest": result["digest"], "surface_bytes": result["bytes"],
                     "surface_seconds": result["seconds"],
                     "surface_algorithm": SURFACE_ALGORITHM,
                     "surface_key": surface_keys[result["id"]]})
        surface_results.append(result)
        publish()
        done = len(cf.tiles) - len(bare) + len(surface_results)
        progress(0.77 + 0.22 * done / max(1, len(cf.tiles)),
                 Text("Growing the continent's forests, soils and farmland: tile {done} of {total}",
                      done=done, total=len(cf.tiles)))

    try:
        _run_all([surface_tasks[tile["id"]] for tile in bare], count, surfaced_one, stop, log)
    except GenerationStopped:
        generation["timings"]["surface_seconds"] = round(
            time.perf_counter() - surface_started, 3)
        publish()
        raise
    generation["timings"]["surface_seconds"] = round(time.perf_counter() - surface_started, 3)

    # -- the borders and the routes, once the surface is classified ---------
    # Laid on every tile's ground and water at once (world/continent_peoples.py)
    # and kept while those and the world's files they read are unchanged.
    places_started = time.perf_counter()
    publish()
    previous = ((stored.get("generation") or {}).get("places")
                if same_frame and isinstance(stored, Mapping) else None)
    if previous and places_held(world_dir, number,
                                {**record, "generation": {**generation, "places": previous}}):
        generation["places"] = previous
    else:
        progress(0.993, Text("Laying the continent's roads and borders"))
        generation["places"] = lay_places(world_dir, number, record)
    generation["timings"]["places_seconds"] = round(time.perf_counter() - places_started, 3)
    generation["timings"]["total_seconds"] = round(time.perf_counter() - started, 3)
    peaks = [r["peak_rss_bytes"] for r in built if r.get("peak_rss_bytes")]
    peaks += [r["peak_rss_bytes"] for r in water_results if r.get("peak_rss_bytes")]
    peaks += [r["peak_rss_bytes"] for r in surface_results if r.get("peak_rss_bytes")]
    generation["workers"] = int(count)
    generation["measured"] = {
        "tiles_built": len(built),
        "tiles_kept": len(kept),
        "water_routed": len(water_results),
        "tile_seconds": [min((r["seconds"] for r in built), default=0.0),
                         max((r["seconds"] for r in built), default=0.0)],
        "water_tile_seconds": [min((r["seconds"] for r in water_results), default=0.0),
                               max((r["seconds"] for r in water_results), default=0.0)],
        "surface_tile_seconds": [min((r["seconds"] for r in surface_results), default=0.0),
                                 max((r["seconds"] for r in surface_results), default=0.0)],
        "worker_peak_rss_bytes": max(peaks) if peaks else None,
        "disk_bytes": int(sum(int(t.get("bytes") or 0) + int(t.get("water_bytes") or 0)
                              + int(t.get("surface_bytes") or 0)
                              for t in tiles_by_id.values())
                          + int(generation["places"].get("bytes") or 0)),
    }
    progress(0.995, Text("Checking the continent map"))
    clock = time.perf_counter()
    generation["validation"] = validation(world_dir, number)
    generation["timings"]["validation_seconds"] = round(time.perf_counter() - clock, 3)
    for line in generation["validation"]["warnings"]:
        log(f"[continent] warning: {line}")
    generation.pop("coast_lasso_scope", None)
    record["status"] = "generated"
    record["generated_levels"] = [LEVEL]
    publish()
    progress(1.0, Text("The continent map is ready"))
    return record


def yardstick(value: float) -> float:
    """``value`` to the nearest step of :data:`YARDSTICK_STEPS` per doubling
    (0 stays 0)."""
    value = float(value)
    if not (value > 0.0 and np.isfinite(value)):
        return 0.0
    return float(round(2.0 ** (round(np.log2(value) * YARDSTICK_STEPS) / YARDSTICK_STEPS), 9))


def validation(world_dir: str, number: int) -> Dict[str, Any]:
    """The built continent's checks (world/tile_validation.py): warnings
    only, so a check that cannot run says so and the map stands."""
    from .tile_validation import validate_continent
    try:
        return validate_continent(world_dir, number)
    except Exception as exc:  # noqa: BLE001 - a check never fails a build
        return {"checks": [], "counts": {}, "warnings": [f"The checks could not run: {exc}"]}


def _percentile(counts: np.ndarray, below: int, q: float) -> float:
    """The ``q`` percentile of the surveyed stream power, read off the bins
    (the upper edge of the bin it falls in)."""
    total = int(counts.sum()) + int(below)
    if total == 0:
        return 0.0
    rank = q / 100.0 * total - below
    if rank <= 0:
        return float(SURVEY_BINS[0])
    at = int(np.searchsorted(np.cumsum(counts), rank))
    return float(SURVEY_BINS[min(at + 1, SURVEY_BINS.size - 1)])


def run_job(handle, world_dir: str, number: int) -> None:
    """The background job behind ``POST …/continents/{n}/generate``."""
    from .continent_detail import has_detail as detail_built
    from .continent_detail import update as update_detail
    from .jobs import GenerationCancelled
    try:
        # The finer detail built on it follows (world/continent_detail.py):
        # Standard takes most of the job, the finer tiles it moved the rest.
        has_detail = detail_built(world_dir, number)
        share = 0.8 if has_detail else 1.0
        record = generate(world_dir, number, log=handle.log, stop=handle.stop_requested,
                          progress=lambda f, label: handle.progress(f * share, label))
        if has_detail:
            update_detail(world_dir, number, log=handle.log, stop=handle.stop_requested,
                          progress=lambda f, label: handle.progress(
                              share + (1.0 - share) * f, label))
    except (GenerationCancelled, GenerationStopped) as exc:
        handle.cancelled(exc, Text("Stopped; the finished tiles are kept"),
                         "[continent] stopped; the finished tiles are kept")
        return
    except Exception as exc:
        handle.fail(exc, Text("The continent map failed: {error}", error=str(exc)))
        return
    level = record["levels"][LEVEL]
    handle.complete(Text("The continent map is ready"), outputs={
        "continent": int(number), "status": record["status"], "level": LEVEL,
        "tiles": len(level["tiles"]), "cells": level["cells"],
        "measured": (record.get("generation") or {}).get("measured"),
        "warnings": list(((record.get("generation") or {}).get("validation") or {})
                         .get("warnings") or [])})
    # Its first open reads its description and names kept on disk.
    from .continent_gazetteer import warm_in_background
    warm_in_background(world_dir, number, log=handle.log)


# ---------------------------------------------------------------------------
# Deleting
# ---------------------------------------------------------------------------

def delete(world_dir: str, number: int, *, now: Optional[float] = None) -> Dict[str, Any]:
    """Move continent ``number``'s map to the continents' Trash.

    The folder (its record and tiles) goes to ``continents/.trash/<n>-<time>``
    and is kept :data:`TRASH_DAYS` days; older entries are cleared. Reading
    the continent again frames it afresh, not generated.
    """
    cn._find(cn.analyse(world_dir), number)
    now = time.time() if now is None else float(now)
    source = continent_dir(world_dir, number)
    trash = os.path.join(world_dir, cn.CACHE_DIR, TRASH_DIR)
    moved = None
    # A folder holding only the framed record (nothing generated) is the
    # cache's own and stays: there is nothing to keep in the Trash.
    generated = os.path.isdir(source) and any(
        os.path.isdir(os.path.join(source, level)) for level in cn.LEVEL_ORDER)
    if generated:
        os.makedirs(trash, exist_ok=True)
        name = f"{int(number)}-{int(now)}"
        destination = os.path.join(trash, name)
        suffix = 1
        while os.path.exists(destination):
            suffix += 1
            destination = os.path.join(trash, f"{name}-{suffix}")
        rename_path(source, destination)
        moved = os.path.relpath(destination, world_dir)
    cleared = _prune_trash(trash, now)
    return {"number": int(number), "moved_to": moved, "cleared": cleared}


def _prune_trash(trash: str, now: float) -> List[str]:
    if not os.path.isdir(trash):
        return []
    cleared = []
    for name in sorted(os.listdir(trash)):
        stamp = name.split("-")[1] if name.count("-") >= 1 else ""
        if not stamp.isdigit() or now - int(stamp) < TRASH_DAYS * 86400:
            continue
        shutil.rmtree(os.path.join(trash, name), ignore_errors=True)
        cleared.append(name)
    return cleared


def generated_fields(world_dir: str, number: int, names: Iterable[str]) -> Dict[str, np.ndarray]:
    """Continent ``number``'s generated fields ``names`` on its Standard
    frame: each tile's stored cells, and the world's value at every other
    cell, resampled smoothly (bilinear for measures, the land where the
    world's land share is half or more, the nearest world cell for classes;
    zero for a field the world does not save)."""
    from .continent_tiles import WorldCrop
    analysis = cn.analyse(world_dir)
    cf = cn.map_frame(world_dir, number, LEVEL)
    frame = cf.frame
    names = list(names)
    grid = analysis["grid"]
    out: Dict[str, np.ndarray] = {}
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        # Only the world's fields on its own grid stand in where no tile
        # stores a cell (a half-resolution seasonal frame does not).
        world = {}
        for name in names:
            if name in data.files:
                field = data[name]
                if field.shape == (grid.h, grid.w):
                    world[name] = field
    crop = WorldCrop(grid.h, grid.w, float(grid.radius_km), 0, grid.h, 0, grid.w, world)
    lat = np.nan_to_num(frame.lat_deg)
    lon = np.nan_to_num(frame.lon_deg)
    row, col = crop.cell_of(lat, lon)
    fy, fx = crop.local(lat, lon)
    kept = stored_fields()
    for name in names:
        # A field the tiles do not keep takes the world's own type, so a
        # class such as a realm id is read from its nearest cell, never
        # blended into ids that do not exist.
        dtype = np.dtype(kept.get(name, world[name].dtype if name in world else np.float32))
        if name not in world:
            out[name] = np.zeros(frame.shape, dtype=dtype)
        elif dtype == np.bool_:
            out[name] = crop.bilinear(world[name].astype(np.float32), fy, fx) >= 0.5
        elif np.issubdtype(dtype, np.floating):
            out[name] = crop.bilinear(world[name], fy, fx).astype(dtype)
        else:
            out[name] = world[name][row, col].astype(dtype)
    from .continent_surface import surface_path
    for tile in cf.tiles:
        for path in (tile_path(world_dir, number, tile["id"]),
                     water_path(world_dir, number, tile["id"]),
                     surface_path(world_dir, number, tile["id"])):
            try:
                _lay_tile(path, names, out, frame)
            except FileNotFoundError:
                # Not built yet, or gone since: a build that framed the land
                # afresh clears the old tiles while the open map still reads
                # them (continents.map_frame). The world stands in, as for a
                # tile never built; continents.missing_files says a
                # generated map lost tiles (status partial).
                continue
    return out


def _lay_tile(path: str, names: Sequence[str], out: Dict[str, np.ndarray], frame) -> None:
    """Lay one tile archive's cells of ``names`` into ``out`` (frame-sized)."""
    with np.load(path, allow_pickle=False) as data:
        wanted = [name for name in names if name in data.files]
        if not wanted:
            return
        r0, r1, c0, c1, _factor = (int(v) for v in data["window"])
        owned = np.asarray(data["owned"])
        # The window may reach past the frame's edge; only cells on it count.
        rr0, cc0 = max(r0, 0), max(c0, 0)
        rr1, cc1 = min(r1, frame.h), min(c1, frame.w)
        part = owned[rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]
        for name in wanted:
            target = out[name][rr0:rr1, cc0:cc1]
            target[part] = np.asarray(data[name])[rr0 - r0:rr1 - r0,
                                                  cc0 - c0:cc1 - c0][part]


def tile_owner(world_dir: str, number: int) -> np.ndarray:
    """Which tile (by its place in the frame's list) stores each cell of the
    Standard frame, -1 none."""
    cf = cn.map_frame(world_dir, number)
    owner = np.full(cf.frame.shape, -1, dtype=np.int32)
    for k, tile in enumerate(cf.tiles):
        path = tile_path(world_dir, number, tile["id"])
        if not os.path.isfile(path):
            continue
        with np.load(path, allow_pickle=False) as data:
            r0, r1, c0, c1, _factor = (int(v) for v in data["window"])
            owned = np.asarray(data["owned"])
        rr0, cc0 = max(r0, 0), max(c0, 0)
        rr1, cc1 = min(r1, cf.frame.h), min(c1, cf.frame.w)
        region = owner[rr0:rr1, cc0:cc1]
        region[owned[rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]] = k
    return owner


def write_reaches(world_dir: str, number: int, cf) -> Dict[str, Any]:
    """The continent's reach graph from its tiles' rivers, written beside
    them; returns its summary and digest.

    Where two tiles routed a flat differently and a river runs into the
    next tile's cell that tile did not make a river, the river is carried
    on along that tile's own flow to water or the next river
    (``continent_hydrology.carry_across_tiles``) and the tiles' water
    archives keep it; ``rewritten`` names their new digests."""
    from .continent_hydrology import carry_across_tiles, reach_graph
    fields = generated_fields(world_dir, number, ["is_river", "lake", "land", "flow_direction",
                                                  "stream_order", "discharge_mean_m3s",
                                                  "drainage_km2"])
    # Cells no tile stores (the world's, resampled) carry no river of the map's.
    owner = tile_owner(world_dir, number)
    fields["flow_direction"] = np.where(owner >= 0, fields["flow_direction"], -1)
    fields["is_river"] = fields["is_river"] & (owner >= 0)
    carried = carry_across_tiles(fields, owner)
    rewritten = {}
    if carried.any():
        fields["is_river"] = fields["is_river"] | carried
        for k in np.unique(owner[carried]).tolist():
            tile = cf.tiles[int(k)]
            path = water_path(world_dir, number, tile["id"])
            arrays = read_tile(path)
            r0, r1, c0, c1, _factor = (int(v) for v in arrays["window"])
            rr0, cc0 = max(r0, 0), max(c0, 0)
            rr1, cc1 = min(r1, cf.frame.h), min(c1, cf.frame.w)
            mine = carried[rr0:rr1, cc0:cc1] & (owner[rr0:rr1, cc0:cc1] == k)
            region = arrays["is_river"][rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]
            region |= mine
            rewritten[tile["id"]] = write_archive(path, arrays)
    arrays, summary = reach_graph(cf.frame, fields, owner)
    digest = write_archive(reaches_path(world_dir, number), arrays)
    return {**summary, "carried_across_tiles": int(carried.sum()), "rewritten": rewritten,
            "digest": digest}
