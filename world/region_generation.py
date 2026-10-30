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
  the rest when asked again, while the world, the region and the rules are
  unchanged. A step whose inputs changed is built again from scratch, and
  so is every step below it.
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
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from . import continent_generation as cg
from . import region_maps as rm
from . import region_steps as rs
from .continent_hydrology import WATER_ALGORITHM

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
TILE_ALGORITHM = "region-tiles-7"
BUILD_NAME = "build.json"
#: The finest step's reach graph, in its step's folder.
REACHES_NAME = "reaches.npz"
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
    from .continents import generation_digest
    from .manifest import read_json
    stored = read_json(build_path(world_dir, spec["id"], level), None)
    if not isinstance(stored, Mapping) or stored.get("status") not in ("generated", "partial"):
        return {"status": "not_generated"}
    plan = plan or rm.plan_level(world_dir, spec, level)
    described = [_frame_part(sf.describe()) for sf in plan["steps"]]
    built = [_frame_part(s) for s in stored.get("steps") or []]
    # A stopped build holds the steps it reached; a finished one all of them.
    expected = described if stored.get("status") == "generated" else described[:len(built)]
    from .region_surface import ALGORITHM as SURFACE_ALGORITHM
    if ((stored.get("world") or {}).get("generation_digest") != generation_digest(world_dir)
            or stored.get("algorithm") != TILE_ALGORITHM
            or (stored.get("status") == "generated"
                and stored.get("surface") != SURFACE_ALGORITHM)
            or stored.get("framing") != rm.ALGORITHM
            or built != expected):
        return {"status": "out_of_date", "measured": stored.get("measured")}
    return {"status": str(stored["status"]), "measured": stored.get("measured"),
            "disk_bytes": _disk_bytes(stored.get("steps") or [])}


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


def _nested_tasks(world_dir: str, rid: str, level: str, steps: Sequence[rm.StepFrame], k: int,
                  inputs: Mapping[str, Any], scales, mode: str,
                  tiles: Sequence[Mapping[str, Any]], seed: int) -> List[Dict[str, Any]]:
    sf, above = steps[k], steps[k - 1]
    if (above.y_units - sf.y_units) % above.units or (sf.x_units - above.x_units) % above.units:
        raise RuntimeError("a region step does not nest in the step above")
    offset = [(above.y_units - sf.y_units) // above.units,
              (sf.x_units - above.x_units) // above.units]
    parents = _step_tiles(world_dir, rid, level, above)
    own = _step_tiles(world_dir, rid, level, sf)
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
                       "water_names": rs.parent_water_names(above.kind)},
            "crop": _crop_for_bounds(sf.frame, b, inputs["grid"], world),
            "config": inputs["config"], "seed": int(seed), "scales": dict(scales or {}),
            "season_weights": inputs["season_weights"],
            "season_samples": inputs["season_samples"],
            "path": tile_path(world_dir, rid, level, sf.step, tile["id"]), "detail": detail}
        if mode == "water":
            # The ground every tile of this step stored round the window.
            task["path"] = water_path(world_dir, rid, level, sf.step, tile["id"])
            task["water"] = dict(inputs.get("water") or {},
                                 world_seed=int(inputs["config"].get("seed") or 0),
                                 archives=[(t["id"], t["path"]) for t in own
                                           if t["bounds"][0] < b[1] and t["bounds"][1] > b[0]
                                           and t["bounds"][2] < b[3] and t["bounds"][3] > b[2]])
        out.append(task)
    return out


def _first_tasks(world_dir: str, rid: str, level: str, sf: rm.StepFrame, inputs, scales,
                 mode: str, tiles) -> List[Dict[str, Any]]:
    tasks = cg._tasks(world_dir, 0, sf, inputs, scales, mode, tiles,
                      path_for=lambda tile_id: tile_path(world_dir, rid, level, 0, tile_id),
                      water_for=lambda tile_id: water_path(world_dir, rid, level, 0, tile_id))
    detail = step_detail(sf)
    for task in tasks:
        task["detail"] = detail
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


def _read_world(world_dir: str, grid, first: rm.StepFrame) -> Dict[str, Any]:
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool)
    inputs = cg.world_inputs(world_dir, grid, _scale_land(grid, first, land))
    return inputs


# ---------------------------------------------------------------------------
# Generating
# ---------------------------------------------------------------------------

def _save(world_dir: str, rid: str, level: str, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(build_path(world_dir, rid, level), record)


def generate(world_dir: str, rid: str, level: str, *,
             progress: Optional[Callable[[float, str], None]] = None,
             stop: Optional[Callable[[], bool]] = None, log: Optional[Callable[[str], None]] = None,
             workers: Optional[int] = None, room: Optional[Mapping[str, int]] = None
             ) -> Dict[str, Any]:
    """Build (or finish building) a region's detail ``level``. Raises
    :class:`RegionRefused` when the level will not fit this machine.
    Returns the build record."""
    from . import region_surface as rsf
    from .continents import generation_digest
    from .manifest import read_json
    progress = progress or (lambda _fraction, _label: None)
    stop = stop or (lambda: False)
    log = log or (lambda _line: None)
    started = time.perf_counter()
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    steps: List[rm.StepFrame] = plan["steps"]
    room = rm.machine_room(world_dir) if room is None else room
    est = rm.estimate(steps, room)
    if not est["fits"]:
        raise RegionRefused(est["refusal"]["message"])
    digest = generation_digest(world_dir)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = region_seed(int(config.get("seed") or 0), rid)
    stored = read_json(build_path(world_dir, rid, level), None)
    stored_steps = (stored.get("steps") or []) if isinstance(stored, Mapping) else []
    record: Dict[str, Any] = {
        "schema_version": rm.SCHEMA_VERSION, "algorithm": TILE_ALGORITHM,
        "framing": rm.ALGORITHM, "surface": rsf.ALGORITHM, "region": rid, "level": level,
        "world": {"generation_digest": digest}, "seed": seed, "status": "partial",
        "estimate": {k: est[k] for k in ("seconds", "disk_bytes", "peak_bytes_per_worker")},
        "steps": [], "timings": {}}
    weights = [rm.solved_cells(sf) * rm.SECONDS_PER_CELL[rm.cost_kind(sf)] for sf in steps]
    total_weight = max(sum(weights), 1e-9)
    inputs: Optional[Dict[str, Any]] = None
    chain_key = _key(digest, rm.ALGORITHM, TILE_ALGORITHM, seed, level, spec["extent"])
    # A step's surface reads the step above's: its key carries theirs.
    surface_chain = _key(chain_key, rsf.ALGORITHM)
    built_all: List[Dict[str, Any]] = []
    for k, sf in enumerate(steps):
        before = sum(weights[:k]) / total_weight
        share = weights[k] / total_weight
        detail = step_detail(sf)
        key = _key(chain_key, sf.describe(), detail)
        old = stored_steps[k] if k < len(stored_steps) else None
        kept: Dict[str, Dict[str, Any]] = {}
        scales = None
        if isinstance(old, Mapping) and old.get("inputs") == key:
            scales = old.get("scales")
            for tile in old.get("tiles") or []:
                d = tile.get("digest")
                if d and cg.file_digest(tile_path(world_dir, rid, level, sf.step, tile["id"])) == d:
                    kept[tile["id"]] = dict(tile)
        else:
            shutil.rmtree(step_dir(world_dir, rid, level, sf.step), ignore_errors=True)
        # A simulated step's water is routed once all its ground is built
        # (the continent tiles' water pass); a tile keeps its water while
        # the rules are the same and its archive is unchanged.
        routed = sf.kind == "simulated"
        watered = {tile_id for tile_id, tile in kept.items()
                   if tile.get("water_algorithm") == WATER_ALGORITHM and tile.get("water_digest")
                   and cg.file_digest(water_path(world_dir, rid, level, sf.step, tile_id))
                   == tile["water_digest"]} if routed else set()
        # Its surface is kept while its water is, the rules are the same and
        # the step above's surface is unchanged.
        surface_key = _key(surface_chain, key)
        surfaced = rsf.kept_tiles(world_dir, rid, level, sf, old, surface_key,
                                  watered) if routed else set()
        for tile_id, tile in kept.items():
            if tile_id not in surfaced:
                for name in ("surface_digest", "surface_bytes", "surface_seconds"):
                    tile.pop(name, None)
        tiles_by_id = {t["id"]: {**t, "digest": None} for t in sf.tiles}
        tiles_by_id.update(kept)
        entry = {**sf.describe(), "detail": detail, "inputs": key, "scales": scales,
                 "surface_detail": rsf.surface_detail(sf),
                 "surface_inputs": surface_key if routed else None,
                 "tiles": [tiles_by_id[t["id"]] for t in sf.tiles]}
        record["steps"].append(entry)

        def publish():
            entry["tiles"] = [tiles_by_id[t["id"]] for t in sf.tiles]
            _save(world_dir, rid, level, record)

        def step_key():
            # The next step reads this one's ground and water.
            return _key(key, [[t["digest"], t.get("water_digest")] for t in entry["tiles"]])

        def surface_step_key():
            # The next step's surface reads this one's.
            return _key(surface_key, [t.get("surface_digest") for t in entry["tiles"]])

        finest = k == len(steps) - 1
        old_seams = old.get("seams") if isinstance(old, Mapping) else None
        old_reaches = old.get("reaches") if isinstance(old, Mapping) else None
        if (scales is not None and len(kept) == len(sf.tiles)
                and (not routed or len(surfaced) == len(sf.tiles))
                and (sf.kind != "procedural" or old_seams is not None)
                and (not finest or (isinstance(old_reaches, Mapping)
                                    and cg.file_digest(reaches_path(world_dir, rid, level, k))
                                    == old_reaches.get("digest")))):
            for name in ("survey_seconds", "build_seconds", "water_seconds", "surface_seconds",
                         "workers", "seams", "reaches"):
                if isinstance(old, Mapping) and name in old:
                    entry[name] = old[name]
            chain_key = step_key()
            surface_chain = surface_step_key()
            continue
        if inputs is None:
            progress(before + 0.01 * share, "Reading the world for the region map…")
            inputs = _read_world(world_dir, plan["grid"], steps[0])
            inputs["seed"] = step_seed(seed, 0)
            record["timings"]["read_seconds"] = round(time.perf_counter() - started, 3)
        seed_k = step_seed(seed, sf.step)
        peak = rm.PEAK_BYTES_PER_WORKER[rm.cost_kind(sf)]
        count = workers if workers is not None else cg.worker_count(
            len(sf.tiles) - len(kept), worker_bytes=peak)
        runner = cg.run_tile if sf.step == 0 else rs.run_nested_tile

        def tasks_for(mode, tiles, scales_now):
            if sf.step == 0:
                return _first_tasks(world_dir, rid, level, sf, {**inputs, "seed": seed_k},
                                    scales_now, mode, tiles)
            return _nested_tasks(world_dir, rid, level, steps, k, inputs, scales_now, mode,
                                 tiles, seed_k)

        # -- the step's erosion yardsticks, from a sample of its tiles -------
        if scales is None:
            clock = time.perf_counter()
            sample = rs.survey_sample(sf.tiles, rm.SURVEY_TILES)
            counts = np.zeros(cg.SURVEY_BINS.size - 1, dtype=np.int64)
            below = 0
            results: List[Dict[str, Any]] = []

            def surveyed(result):
                nonlocal counts, below
                counts = counts + result["counts"]
                below += int(result["below"])
                results.append(result)
                progress(before + share * 0.1 * len(results) / max(1, len(sample)),
                         f"Measuring the ground of step {sf.step + 1} of {len(steps)}")

            first_scales = {"relief_m": inputs["relief_m"]} if sf.step == 0 else {}
            cg._run_all(tasks_for("survey", sample, first_scales), count, surveyed, stop, log,
                        runner=runner)
            relief = inputs["relief_m"] if sf.step == 0 else rs.tile_relief(results)
            scales = {"relief_m": relief, "power": cg._percentile(counts, below, 99.0)}
            entry["scales"] = scales
            entry["survey_seconds"] = round(time.perf_counter() - clock, 3)
            publish()

        # -- the step's tiles -------------------------------------------------
        todo = [t for t in sf.tiles if t["id"] not in kept]
        clock = time.perf_counter()
        built: List[Dict[str, Any]] = []
        ground_share = 0.5 if routed else 0.9

        def built_one(result):
            tile = tiles_by_id[result["id"]]
            tile.update({key_: result[key_] for key_ in
                         ("digest", "bytes", "cells", "land_cells", "solved_cells", "seconds",
                          "peak_rss_bytes")})
            built.append(result)
            publish()
            done = len(kept) + len(built)
            progress(before + share * (0.1 + ground_share * done / max(1, len(sf.tiles))),
                     f"Building step {sf.step + 1} of {len(steps)}: tile {done} of "
                     f"{len(sf.tiles)}")

        try:
            cg._run_all(tasks_for("build", todo, scales), count, built_one, stop, log,
                        runner=runner)
        finally:
            entry["build_seconds"] = round(time.perf_counter() - clock, 3)
            entry["workers"] = int(count)
            publish()
        built_all.extend(built)

        # -- the step's water, once every tile's ground is stored ------------
        if routed:
            clock = time.perf_counter()
            thirsty = [t for t in sf.tiles if t["id"] not in watered]
            for tile in thirsty:
                tiles_by_id[tile["id"]].pop("water_digest", None)
                surfaced.discard(tile["id"])
            routed_now: List[Dict[str, Any]] = []

            def watered_one(result):
                tile = tiles_by_id[result["id"]]
                tile.update({"water_digest": result["digest"], "water_bytes": result["bytes"],
                             "water_seconds": result["seconds"],
                             "water_algorithm": WATER_ALGORITHM})
                routed_now.append(result)
                publish()
                done = len(sf.tiles) - len(thirsty) + len(routed_now)
                progress(before + share * (0.6 + 0.25 * done / max(1, len(sf.tiles))),
                         f"Routing the rivers of step {sf.step + 1} of {len(steps)}: tile "
                         f"{done} of {len(sf.tiles)}")

            try:
                cg._run_all(tasks_for("water", thirsty, scales), count, watered_one, stop, log,
                            runner=runner)
            finally:
                entry["water_seconds"] = round(time.perf_counter() - clock, 3)
                publish()
            built_all.extend(routed_now)

        # -- the step's surface and life, once its water is routed (R3) -----
        if routed:
            clock = time.perf_counter()
            bare = [t for t in sf.tiles if t["id"] not in surfaced]
            for tile in bare:
                tiles_by_id[tile["id"]].pop("surface_digest", None)
            classified: List[Dict[str, Any]] = []

            def surfaced_one(result):
                tiles_by_id[result["id"]].update({
                    "surface_digest": result["digest"], "surface_bytes": result["bytes"],
                    "surface_seconds": result["seconds"]})
                classified.append(result)
                publish()
                done = len(sf.tiles) - len(bare) + len(classified)
                progress(before + share * (0.85 + 0.15 * done / max(1, len(sf.tiles))),
                         f"Classifying the ground and life of step {sf.step + 1} of "
                         f"{len(steps)}: tile {done} of {len(sf.tiles)}")

            # As many workers as the tiles still bare need (all of them when
            # only the surface is missing).
            pool = workers if workers is not None else cg.worker_count(len(bare),
                                                                       worker_bytes=peak)
            try:
                cg._run_all(rsf.tasks(world_dir, rid, level, steps, k, inputs, scales, bare,
                                      seed_k), pool, surfaced_one, stop, log,
                            runner=rsf.runner(k))
            finally:
                entry["surface_seconds"] = round(time.perf_counter() - clock, 3)
                publish()
            built_all.extend(classified)
            surface_chain = surface_step_key()

        # -- a procedural step's rivers joined across its tiles' seams ------
        if sf.kind == "procedural":
            clock = time.perf_counter()
            seams = rs.close_river_seams(_step_tiles(world_dir, rid, level, sf),
                                         (sf.frame.h, sf.frame.w))
            for tile_id, new_digest in sorted(seams.pop("rewritten").items()):
                tiles_by_id[tile_id]["digest"] = new_digest
                tiles_by_id[tile_id]["bytes"] = os.path.getsize(
                    tile_path(world_dir, rid, level, sf.step, tile_id))
            entry["seams"] = {**seams, "seconds": round(time.perf_counter() - clock, 3)}
            publish()
        # -- the finest step's reach graph ----------------------------------
        if finest:
            clock = time.perf_counter()
            arrays, summary = rs.trace_reaches(_step_tiles(world_dir, rid, level, sf), sf.frame)
            entry["reaches"] = {**summary, "digest": cg.write_archive(
                reaches_path(world_dir, rid, level, k), arrays),
                "seconds": round(time.perf_counter() - clock, 3)}
            publish()
        chain_key = step_key()
        log(f"[region] step {sf.step + 1} of {len(steps)} ({sf.kind}, "
            f"{sf.frame.cell_km * 1000:.0f} m): {len(built)} tiles in {entry['build_seconds']} s"
            + (f", water in {entry['water_seconds']} s, surface in "
               f"{entry['surface_seconds']} s" if routed else ""))
    record["timings"]["total_seconds"] = round(time.perf_counter() - started, 3)
    peaks = [r["peak_rss_bytes"] for r in built_all if r.get("peak_rss_bytes")]
    record["measured"] = {
        "tiles_built": sum(1 for r in built_all if "cells" in r),
        "seconds": record["timings"]["total_seconds"],
        "worker_peak_rss_bytes": max(peaks) if peaks else None,
        "disk_bytes": _disk_bytes(record["steps"]),
        "cells": steps[-1].cells}
    progress(0.995, "Checking the region map")
    clock = time.perf_counter()
    record["validation"] = validation(world_dir, rid, level)
    record["timings"]["validation_seconds"] = round(time.perf_counter() - clock, 3)
    for line in record["validation"]["warnings"]:
        log(f"[region] warning: {line}")
    record["status"] = "generated"
    _save(world_dir, rid, level, record)
    progress(1.0, "The region map is ready")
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


def run_job(handle, world_dir: str, rid: str, level: str, peoples: Optional[bool] = None) -> None:
    """The background job behind ``POST …/region-maps/{id}/generate``. A
    region world's own region (or one asked for with ``peoples``) is then
    settled: its towns, roads and divisions (world/region_peoples.py)."""
    from . import region_peoples as rp
    from .jobs import GenerationCancelled
    peoples = rp.wanted(world_dir, rid) if peoples is None else bool(peoples)
    share = TILES_SHARE if peoples else 1.0
    try:
        record = generate(world_dir, rid, level, log=handle.log, stop=handle.stop_requested,
                          progress=lambda f, label: handle.progress(f * share, label))
        settled = None
        if peoples:
            settled = rp.build(world_dir, rid, level, log=handle.log, progress=lambda f, label:
                               handle.progress(share + (1.0 - share) * f, label))
    except (GenerationCancelled, cg.GenerationStopped) as exc:
        handle.cancelled(exc, "Stopped; the finished tiles are kept",
                         "[region] stopped; the finished tiles are kept")
        return
    except Exception as exc:
        handle.fail(exc, f"The region map failed: {exc}")
        return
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
    handle.complete("The region map is ready", outputs=outputs)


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
        os.replace(source, destination)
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
    return [{"id": t["id"], "path": tile_path(world_dir, rid, level, sf.step, t["id"]),
             "water": water_path(world_dir, rid, level, sf.step, t["id"]) if simulated else None,
             "surface": (surface_path(world_dir, rid, level, sf.step, t["id"])
                         if simulated else None),
             "bounds": rs.window_bounds(t, sf.factor), "core": list(t["core"])}
            for t in sf.tiles]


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
    ground and keep each simulated cell's mean; the rest are the simulated
    cell's own value.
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
    # The window grown to whole simulated cells.
    s0, s1 = (r0 + off_r) // ratio, -(-(r1 + off_r) // ratio)
    t0, t1 = (c0 + off_c) // ratio, -(-(c1 + off_c) // ratio)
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
    for name in rest:
        coarse = above[name]
        if _lapsed(name):
            value = ds._bilinear(coarse.astype(float), ratio) - lapse * lifted
            value += ds._expand(coarse.astype(float) - ds._block_mean(value, ratio), ratio)
            out[name] = value[cut].astype(np.float32)
        else:
            out[name] = ds._expand(coarse, ratio)[cut]
    return out


def read_detail(path: str) -> Dict[str, Any]:
    """The account of its detail a tile keeps."""
    with np.load(path, allow_pickle=False) as data:
        if "detail" not in data.files:
            return {}
        return json.loads(bytes(np.asarray(data["detail"], dtype=np.uint8)).decode("utf-8"))


def available_fields(kind: str) -> tuple:
    """Every field a step of this kind gives (stored or read on demand)."""
    return tuple(dict.fromkeys((*stored_names(kind), *cg.stored_fields())))
