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
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from . import continents as cn

#: Names the rules a tile is built by; a change to them is a new id, and a
#: continent built by another reads out of date. continent-tiles-2 (phase C3):
#: tiles carry the climate on their fine ground as well as the terrain and
#: geology of continent-terrain-1. continent-tiles-3: ground near the shore is
#: eased into its room above or below the datum, never clipped flat onto it,
#: and only the world's own hollows hold dry land below the datum.
TERRAIN_ALGORITHM = "continent-tiles-3"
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
    os.replace(temporary, path)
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
        wanted = data.files if names is None else [
            name for name in data.files if name in set(names) | {"window", "owned"}]
        return {name: np.asarray(data[name]) for name in wanted}


# ---------------------------------------------------------------------------
# Reading the world once
# ---------------------------------------------------------------------------

def _world_inputs(world_dir: str, analysis, continent) -> Dict[str, Any]:
    return world_inputs(world_dir, analysis["grid"], analysis["labels"] == continent["label"])


def world_inputs(world_dir: str, grid, scale_land: np.ndarray) -> Dict[str, Any]:
    """The world as every tile of a frame reads it: its arrays, its
    configuration and what the tiles measure off its whole grid. The
    erosion's relief is measured on the world's cells ``scale_land``
    (a continent's land; a region's)."""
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
    from .continent_terrain import continent_scales
    from .manifest import read_json
    frames = tuple(f"season_{s}_{q}" for s in SEASONS
                   for q in ("temperature", "precip_raw", "wind_u", "wind_v"))
    names = tuple(dict.fromkeys((*TERRAIN_FIELDS, *GEOLOGY_FIELDS, *CLIMATE_FIELDS, *frames,
                                 *WATER_FIELDS, *SURFACE_FIELDS, "terrain_slope_m_m",
                                 "aridity", "igneous_province_intensity")))
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in names if name in data.files}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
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
    fields.update(surface_aids(world_dir, grid, fields, load_saved_config(config)[0]))
    scales = continent_scales(fields, np.asarray(scale_land, dtype=bool))
    return {"grid": grid, "fields": fields, "config": config, "water": water,
            "ridge": {"scales": ridge.get("scales") or {},
                      "evidence_threshold": ridge.get("evidence_threshold"),
                      "height_floor_m": ridge.get("height_floor_m")},
            "landform_thresholds": thresholds, "relief_m": scales["relief_m"],
            "season_weights": [float(w) for w in weights], "season_samples": samples}


def continent_seed(world_seed: int, number: int) -> int:
    """The continent's own noise stream: the world's seed and its number."""
    return (int(world_seed) * 0x9E3779B1 + int(number) * 0x85EBCA77 + 0xC2B2AE3D) % (2 ** 63)


def _tasks(world_dir: str, number: int, cf, inputs, scales, mode: str,
           tiles: Sequence[Mapping[str, Any]],
           path_for: Optional[Callable[[str], str]] = None,
           water_for: Optional[Callable[[str], str]] = None) -> List[Dict[str, Any]]:
    """One self-contained task per tile: the world cut to its footprint.
    ``path_for(tile_id)`` is where each tile's ground is written and
    ``water_for(tile_id)`` its water (by default the continent's Standard
    tiles; a region's first step passes its own). A water task (``mode``
    "water") also names every tile's ground archive, which it reads round
    its window; a surface task (``mode`` "surface") its ground and water
    archives."""
    from .continent_surface import surface_path
    from .continent_tiles import TileWindow, world_crop_for
    grid = inputs["grid"]
    frame = cf.frame
    listed = [tile["id"] for tile in cf.tiles]
    if path_for is None:
        def path_for(tile_id):
            return tile_path(world_dir, number, tile_id)
    if water_for is None:
        def water_for(tile_id):
            return water_path(world_dir, number, tile_id)
    out = []
    for tile in tiles:
        window = TileWindow(frame, cf.factor, tile, cf.reach_km)
        crop = world_crop_for(window, grid.h, grid.w, float(grid.radius_km), inputs["fields"])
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
            "water": dict(inputs.get("water") or {},
                          world_seed=int(inputs["config"].get("seed") or 0),
                          archives=[(t["id"], path_for(t["id"]))
                                    for t in cf.tiles] if mode == "water" else []),
            "surface": {"archives": [(t["id"], path_for(t["id"]))
                                     for t in cf.tiles],
                        "water_archives": [(t["id"], water_for(t["id"]))
                                           for t in cf.tiles]} if mode == "surface" else {},
        })
    return out


# ---------------------------------------------------------------------------
# One tile (run in a worker process)
# ---------------------------------------------------------------------------

def _peak_rss_bytes() -> Optional[int]:
    try:
        import resource
    except ImportError:  # Windows: no getrusage
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux counts kilobytes, macOS bytes.
    return int(peak) if os.uname().sysname == "Darwin" else int(peak) * 1024


def run_tile(task: Mapping[str, Any]) -> Dict[str, Any]:
    """Survey or build one tile (``task["mode"]``). A build writes the tile's
    archive and returns its digest; a survey returns the histogram of its
    stored land cells' stream power on its first routing."""
    from .config import load_saved_config
    from .continent_climate import tile_climate
    from .continent_geology import tile_geology
    from .continent_terrain import survey_power, tile_ground
    from .continent_tiles import TileWindow, WorldCrop
    from .frames import LAEAFrame
    started = time.perf_counter()
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    c = task["crop"]
    crop = WorldCrop(c["height"], c["width"], c["radius_km"], c["row0"], c["row1"],
                     c["col0"], c["ncols"], c["fields"])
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
                             owned=owned)
        counts, _edges = np.histogram(power, bins=SURVEY_BINS)
        below = int((power < SURVEY_BINS[0]).sum())
        return {"id": task["tile"]["id"], "counts": counts.astype(np.int64), "below": below,
                "seconds": round(time.perf_counter() - started, 3)}
    ground = tile_ground(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                         timings=timings)
    clock = time.perf_counter()
    geology = tile_geology(window, crop, ground, seed=task["seed"], ridge_report=task["ridge"],
                           landform_thresholds=task["landform_thresholds"])
    timings["geology"] = round(time.perf_counter() - clock, 4)
    clock = time.perf_counter()
    climate = tile_climate(window, crop, ground, cfg, season_samples=task["season_samples"],
                           weights=task["season_weights"])
    timings["climate"] = round(time.perf_counter() - clock, 4)
    arrays = {"owned": owned,
              "window": np.array([window.row0, window.row1, window.col0, window.col1,
                                  window.factor], dtype=np.int64)}
    if task.get("detail") is not None:
        # What of the tile is simulated, procedural or derived (a region's
        # first step, world/region_generation.py), so maps can say so.
        arrays["detail"] = detail_bytes(task["detail"])
    merged = {**ground, **geology, **climate}
    for name, dtype in ground_fields().items():
        value = np.asarray(merged[name])
        if dtype == np.float16:
            value = np.clip(value, -65000.0, 65000.0)
        value = value.astype(dtype)
        # Cells another tile stores are left out of this one (zero packs to
        # almost nothing).
        arrays[name] = np.where(owned, value, np.zeros((), dtype=dtype)).astype(dtype)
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
    from .continent_hydrology import TILE_FIELDS as WATER_FIELDS
    from .continent_hydrology import assemble, tile_water
    water = task["water"]
    clock = time.perf_counter()
    ground = assemble(window, crop, water["archives"])
    timings["assemble"] = round(time.perf_counter() - clock, 4)
    result = tile_water(window, crop, ground, cfg, seed=water["world_seed"],
                        corridor_seed=task["seed"],
                        order_fit=water["order_fit"], deltas=water["deltas"],
                        weights=task["season_weights"], samples=task["season_samples"],
                        timings=timings)
    arrays = {"owned": owned,
              "window": np.array([window.row0, window.row1, window.col0, window.col1,
                                  window.factor], dtype=np.int64)}
    for name, dtype in WATER_FIELDS.items():
        value = np.asarray(result[name])
        if dtype == np.float16:
            value = np.clip(value, -65000.0, 65000.0)
        value = value.astype(dtype)
        arrays[name] = np.where(owned, value, np.zeros((), dtype=dtype)).astype(dtype)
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

def worker_count(tiles: int, *, limit: Optional[int] = None,
                 worker_bytes: int = WORKER_BYTES) -> int:
    """Tile workers to run at once: no more than the cores, the tiles, and
    what the machine's spare memory holds at ``worker_bytes`` each."""
    from .generation_performance import RESERVE_BYTES
    from .plate_memory import machine_memory
    requested = min(max(1, int(tiles)), max(1, (os.cpu_count() or 2) - 1))
    if limit is not None:
        requested = min(requested, max(1, int(limit)))
    if requested <= 1:
        return 1
    available, _total = machine_memory()
    if available <= 0:
        return 1
    spare = max(0, available - max(RESERVE_BYTES, available // 5))
    return max(1, min(requested, spare // max(1, int(worker_bytes))))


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
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    from concurrent.futures.process import BrokenProcessPool
    context = multiprocessing.get_context("spawn")
    try:
        with ProcessPoolExecutor(max_workers=workers, mp_context=context) as pool:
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
    except BrokenProcessPool as exc:
        log(f"[continent] the tile workers stopped ({exc}); building the rest here")
        serially([task for task in tasks if task["tile"]["id"] not in finished_ids])


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def _inputs_key(analysis, record: Mapping[str, Any], seed: int) -> str:
    """What a generated tile depends on, as a digest: the world's arrays, the
    frame, the rules and the noise seed."""
    level = record["levels"][LEVEL]
    key = {"world": analysis["digest"], "frame": record["frame"],
           "level": {k: level[k] for k in ("factor", "cell_km", "width", "height")},
           "framing": cn.ALGORITHM, "terrain": TERRAIN_ALGORITHM, "seed": int(seed)}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()


def _save(world_dir: str, number: int, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(cn.record_path(world_dir, number), record)


def generate(world_dir: str, number: int, *, progress: Optional[Callable[[float, str], None]] = None,
             stop: Optional[Callable[[], bool]] = None, log: Optional[Callable[[str], None]] = None,
             workers: Optional[int] = None) -> Dict[str, Any]:
    """Build (or finish building) continent ``number``'s Standard tiles.

    ``progress(fraction, label)`` and ``log(line)`` report; ``stop()`` asks
    whether to stop (finished tiles are kept). ``workers`` caps the tile
    workers (default: :func:`worker_count`). Returns the record.
    """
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
    key = _inputs_key(analysis, fresh, seed)
    stored = read_json(cn.record_path(world_dir, number), None)
    kept: Dict[str, Dict[str, Any]] = {}
    scales: Optional[Dict[str, float]] = None
    if isinstance(stored, Mapping) and (stored.get("generation") or {}).get("inputs") == key:
        generation = stored["generation"]
        scales = generation.get("scales")
        for tile in (stored.get("levels") or {}).get(LEVEL, {}).get("tiles") or []:
            digest = tile.get("digest")
            if digest and file_digest(tile_path(world_dir, number, tile["id"])) == digest:
                kept[tile["id"]] = dict(tile)
    else:
        # Nothing of an older build is reused: its tiles were made from
        # another world or by other rules.
        shutil.rmtree(os.path.join(continent_dir(world_dir, number), LEVEL), ignore_errors=True)
    from .continent_hydrology import WATER_ALGORITHM
    watered = {tile_id for tile_id, tile in kept.items()
               if tile.get("water_algorithm") == WATER_ALGORITHM and tile.get("water_digest")
               and file_digest(
                   water_path(world_dir, number, tile_id)) == tile["water_digest"]}
    reaches_kept = len(watered) == len(cf.tiles) and isinstance(stored, Mapping) and bool(
        (stored.get("generation") or {}).get("reaches", {}).get("digest")) and file_digest(
        reaches_path(world_dir, number)) == stored["generation"]["reaches"]["digest"]
    from .continent_surface import SURFACE_ALGORITHM, surface_path
    # A tile's surface is kept while its water is: it was classified on it.
    surfaced = {tile_id for tile_id, tile in kept.items()
                if tile_id in watered and reaches_kept
                and tile.get("surface_algorithm") == SURFACE_ALGORITHM
                and tile.get("surface_digest")
                and file_digest(surface_path(world_dir, number, tile_id)) == tile["surface_digest"]}
    if (scales is not None and len(kept) == len(cf.tiles) and len(watered) == len(cf.tiles)
            and reaches_kept and len(surfaced) == len(cf.tiles) and isinstance(stored, Mapping)):
        # Every tile is built and unchanged: nothing to read or do.
        record = {**stored, "status": "generated", "generated_levels": [LEVEL]}
        if stored.get("status") != "generated":
            _save(world_dir, number, record)
        progress(1.0, "The continent map is ready")
        return record
    progress(0.01, "Reading the world for the continent map…")
    inputs = _world_inputs(world_dir, analysis, continent)
    inputs["seed"] = seed
    read_seconds = round(time.perf_counter() - started, 3)
    log(f"[continent] read the world in {read_seconds:.1f} s; "
        f"{len(cf.tiles)} tiles, {len(kept)} already built")
    count = workers if workers is not None else worker_count(len(cf.tiles) - len(kept))
    record = dict(fresh)
    record["status"] = "partial"
    record["generated_levels"] = []
    generation = {"algorithm": TERRAIN_ALGORITHM, "level": LEVEL, "inputs": key, "seed": seed,
                  "scales": scales, "workers": int(count),
                  "timings": {"read_seconds": read_seconds}}
    record["generation"] = generation
    tiles_by_id = {tile["id"]: dict(tile) for tile in record["levels"][LEVEL]["tiles"]}
    for tile_id, tile in kept.items():
        tiles_by_id[tile_id] = tile
    record["levels"][LEVEL]["tiles"] = [tiles_by_id[t["id"]] for t in cf.tiles]

    def publish():
        record["levels"][LEVEL]["tiles"] = [tiles_by_id[t["id"]] for t in cf.tiles]
        _save(world_dir, number, record)

    # -- the continent's stream power, from every tile's first routing -----
    if scales is None:
        survey_started = time.perf_counter()
        counts = np.zeros(SURVEY_BINS.size - 1, dtype=np.int64)
        below = 0
        tasks = _tasks(world_dir, number, cf, inputs, {"relief_m": inputs["relief_m"]},
                       "survey", cf.tiles)
        surveyed = []

        def surveyed_one(result):
            nonlocal counts, below
            counts = counts + result["counts"]
            below += int(result["below"])
            surveyed.append(result["id"])
            progress(0.02 + 0.08 * len(surveyed) / max(1, len(tasks)),
                     f"Measuring the continent's rivers: tile {len(surveyed)} of {len(tasks)}")

        _run_all(tasks, count, surveyed_one, stop, log)
        scales = {"relief_m": inputs["relief_m"],
                  "power": _percentile(counts, below, 99.0)}
        generation["scales"] = scales
        generation["timings"]["survey_seconds"] = round(time.perf_counter() - survey_started, 3)
        publish()

    # -- the tiles ---------------------------------------------------------
    todo = [tile for tile in cf.tiles if tile["id"] not in kept]
    build_started = time.perf_counter()
    built: List[Dict[str, Any]] = []

    def built_one(result):
        tile = tiles_by_id[result["id"]]
        tile.update({"digest": result["digest"], "bytes": result["bytes"],
                     "cells": result["cells"], "land_cells": result["land_cells"],
                     "solved_cells": result["solved_cells"], "seconds": result["seconds"],
                     "peak_rss_bytes": result["peak_rss_bytes"]})
        built.append(result)
        publish()
        done = len(kept) + len(built)
        progress(0.1 + 0.4 * done / max(1, len(cf.tiles)),
                 f"Building the continent map: tile {done} of {len(cf.tiles)}")

    try:
        _run_all(_tasks(world_dir, number, cf, inputs, scales, "build", todo), count,
                 built_one, stop, log)
    except GenerationStopped:
        generation["timings"]["build_seconds"] = round(time.perf_counter() - build_started, 3)
        publish()
        raise
    generation["timings"]["build_seconds"] = round(time.perf_counter() - build_started, 3)

    # -- the water, once every tile's ground is stored -----------------------
    water_started = time.perf_counter()
    thirsty = [tile for tile in cf.tiles if tile["id"] not in watered]
    for tile_id in [t["id"] for t in thirsty]:
        tiles_by_id[tile_id].pop("water_digest", None)
    water_results: List[Dict[str, Any]] = []

    def watered_one(result):
        tile = tiles_by_id[result["id"]]
        tile.update({"water_digest": result["digest"], "water_bytes": result["bytes"],
                     "water_seconds": result["seconds"], "water_algorithm": WATER_ALGORITHM})
        water_results.append(result)
        publish()
        done = len(cf.tiles) - len(thirsty) + len(water_results)
        progress(0.5 + 0.25 * done / max(1, len(cf.tiles)),
                 f"Routing the continent's rivers and lakes: tile {done} of {len(cf.tiles)}")

    try:
        _run_all(_tasks(world_dir, number, cf, inputs, scales, "water", thirsty), count,
                 watered_one, stop, log)
    except GenerationStopped:
        generation["timings"]["water_seconds"] = round(time.perf_counter() - water_started, 3)
        publish()
        raise
    generation["timings"]["water_seconds"] = round(time.perf_counter() - water_started, 3)
    progress(0.76, "Tracing the continent's rivers")
    clock = time.perf_counter()
    if reaches_kept and not thirsty:
        generation["reaches"] = dict(stored["generation"]["reaches"])
    else:
        generation["reaches"] = write_reaches(world_dir, number, cf)
        for tile_id, digest in generation["reaches"].pop("rewritten").items():
            tiles_by_id[tile_id]["water_digest"] = digest
            tiles_by_id[tile_id]["water_bytes"] = os.path.getsize(water_path(world_dir, number,
                                                                             tile_id))
            # Its rivers changed: its surface is classified again.
            surfaced.discard(tile_id)
    generation["timings"]["reaches_seconds"] = round(time.perf_counter() - clock, 3)

    # -- the surface and life, once the water is routed ----------------------
    surface_started = time.perf_counter()
    bare = [tile for tile in cf.tiles if tile["id"] not in surfaced]
    for tile_id in [t["id"] for t in bare]:
        tiles_by_id[tile_id].pop("surface_digest", None)
    surface_results: List[Dict[str, Any]] = []

    def surfaced_one(result):
        tile = tiles_by_id[result["id"]]
        tile.update({"surface_digest": result["digest"], "surface_bytes": result["bytes"],
                     "surface_seconds": result["seconds"],
                     "surface_algorithm": SURFACE_ALGORITHM})
        surface_results.append(result)
        publish()
        done = len(cf.tiles) - len(bare) + len(surface_results)
        progress(0.77 + 0.22 * done / max(1, len(cf.tiles)),
                 f"Growing the continent's forests, soils and farmland: tile {done} of "
                 f"{len(cf.tiles)}")

    try:
        _run_all(_tasks(world_dir, number, cf, inputs, scales, "surface", bare), count,
                 surfaced_one, stop, log)
    except GenerationStopped:
        generation["timings"]["surface_seconds"] = round(
            time.perf_counter() - surface_started, 3)
        publish()
        raise
    generation["timings"]["surface_seconds"] = round(time.perf_counter() - surface_started, 3)
    generation["timings"]["total_seconds"] = round(time.perf_counter() - started, 3)
    peaks = [r["peak_rss_bytes"] for r in built if r.get("peak_rss_bytes")]
    peaks += [r["peak_rss_bytes"] for r in water_results if r.get("peak_rss_bytes")]
    peaks += [r["peak_rss_bytes"] for r in surface_results if r.get("peak_rss_bytes")]
    generation["measured"] = {
        "tiles_built": len(built),
        "tile_seconds": [min((r["seconds"] for r in built), default=0.0),
                         max((r["seconds"] for r in built), default=0.0)],
        "water_tile_seconds": [min((r["seconds"] for r in water_results), default=0.0),
                               max((r["seconds"] for r in water_results), default=0.0)],
        "surface_tile_seconds": [min((r["seconds"] for r in surface_results), default=0.0),
                                 max((r["seconds"] for r in surface_results), default=0.0)],
        "worker_peak_rss_bytes": max(peaks) if peaks else None,
        "disk_bytes": int(sum(int(t.get("bytes") or 0) + int(t.get("water_bytes") or 0)
                              + int(t.get("surface_bytes") or 0)
                              for t in tiles_by_id.values())),
    }
    record["status"] = "generated"
    record["generated_levels"] = [LEVEL]
    publish()
    progress(1.0, "The continent map is ready")
    return record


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
    from .jobs import GenerationCancelled
    try:
        record = generate(world_dir, number, progress=handle.progress, log=handle.log,
                          stop=handle.stop_requested)
    except (GenerationCancelled, GenerationStopped) as exc:
        handle.cancelled(exc, "Stopped; the finished tiles are kept",
                         "[continent] stopped; the finished tiles are kept")
        return
    except Exception as exc:
        handle.fail(exc, f"The continent map failed: {exc}")
        return
    level = record["levels"][LEVEL]
    handle.complete("The continent map is ready", outputs={
        "continent": int(number), "status": record["status"], "level": LEVEL,
        "tiles": len(level["tiles"]), "cells": level["cells"],
        "measured": (record.get("generation") or {}).get("measured")})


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
        os.replace(source, destination)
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
    continent = cn._find(analysis, number)
    cf = continent["frames"][LEVEL]
    frame = cf.frame
    names = list(names)
    grid = analysis["grid"]
    out: Dict[str, np.ndarray] = {}
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        # Only the world's fields on its own grid stand in where no tile
        # stores a cell (a half-resolution seasonal frame does not).
        world = {name: np.asarray(data[name]) for name in names if name in data.files
                 and np.shape(data[name]) == (grid.h, grid.w)}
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
            if not os.path.isfile(path):
                continue
            with np.load(path, allow_pickle=False) as data:
                wanted = [name for name in names if name in data.files]
                if not wanted:
                    continue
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
    return out


def tile_owner(world_dir: str, number: int) -> np.ndarray:
    """Which tile (by its place in the frame's list) stores each cell of the
    Standard frame, -1 none."""
    cf = cn.frame_continent(world_dir, number)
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
