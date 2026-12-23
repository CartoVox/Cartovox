"""A local rebuild: the saved world with the area an edit reaches solved again.

:mod:`world.edit_influence` says which cells an edit can change. When that is
a small part of the land, :func:`rebuild_ground` starts from the saved ground
(the terrain checkpoint, world/stage_checkpoint.py) instead of tectonics:

1. **Terrain.** The saved ground plus the edit's height change, measured as
   the Sculptor's preview measures it (world/sculpt_preview.py) but on the
   ground a full rebuild applies its edits to (:func:`sculpted_ground`), so
   a Flatten or a stamp raised to its level sets the heights it sets there.
   The erosion passes wear the edit inside the water footprint, as a full
   rebuild would (:func:`wear`): they run again on the ground the last full
   rebuild eroded, with and without the edit, and the saved ground takes the
   difference, so ground the edit does not reach is not worn twice and
   outside the footprint it is the saved ground to the byte. A river line the
   edit adds cuts its valley there. The drainage repair then runs again on
   the edited ground, and the lakes whose water or spill path the edited
   ground reaches cut their outlets again, in one pass on the climate a full
   rebuild's first pass read (world/basin_outlets.py,
   :func:`reopened_outlets`, :func:`first_climate`); a saved cut that pass
   opens and does not cut again, away from the moved ground, is put back,
   and every other outlet stands as it was cut. The deltas and the sea's
   rise below read the ground before a full rebuild's second pass, on its
   final rain (``outlet_incision_late_m``), as that rebuild reads it; its
   held cuts are laid back after them, and the pass is made again on the
   window's rain for the lakes the edit reaches. The coast's own works are
   built again only within a valley's reach (world/coastal_forms.MAX_REACH_KM)
   of the ground the edit moves: the deltas whose rivers run through the
   edited basins there are built again, and new ones at the mouths there,
   as a full rebuild builds them (world/delta_building.py,
   :func:`build_again`); every other delta stands as it was built, its
   river's new load left to the next whole rebuild. The valleys and
   estuaries the sea drowned within reach of the edited ground are drowned
   again on it, as a full rebuild drowns them (world/coastal_forms.py,
   :func:`drown_again`); every other stands as the sea left it. Where the
   edited basins meet the sea within that reach, the barriers, lagoons,
   spits and reefs are laid out on the edited coast and on the saved one,
   and the saved world takes the difference (world/coastal_deposits.py,
   :func:`deposit_again`): a system the edit's sand or coast changes is
   built again whole, and every other stands as the sea built it. Ground
   the repair or the sea's rise moves just past the edit's basins joins the
   footprint.
2. **Climate.** A window around the climate's footprint is solved again with
   the saved world as its boundary (world/local_climate.py); outside it the
   saved climate is kept, cell for cell. When the coast works leave the
   coast as it was, the edited ground's window is solved beside the lake
   passes, on the saved ground with the worn edit laid on it: the air reads
   the edit, not the one-cell outlet channels cut into it.
3. **Water.** Routed again over the whole world on the worn ground, as the
   last step of every full rebuild routes it. Outside the basins the edit reaches
   the routing, rivers, lakes and basins come out as they were; the routing is
   cheap next to the climate, and rivers, lakes and their names are graphs that
   cannot be cut at a window's edge. A river the edit turns into another
   channel can run out of those basins: the footprint takes in the old and
   new course of every channel that turned, with the lakes and river reaches
   along them (:func:`world.edit_influence.captured_courses`), and the
   rebuild runs in full if that carries it past the local threshold. So does
   every cell beside the moved ground, whose slope (and with it the rock's
   permeability and its runoff) is read across it, with the course its
   water runs down.
4. **Ground.** Ridges, biomes, soils, resources, dunes, wild life, crops,
   natural regions and aquifers are read off again over the whole world by the
   same code as a full rebuild (``override._finish_ground``); they are cheap,
   and outside the footprint they read the same inputs. What is found by
   percentiles or ranks of the whole world is held (:func:`held_ground`):
   natural regions away from the edit keep their cells, and ridge systems,
   crop cradles and aquifers their numbers.

The peoples are placed against the saved world's (world/local_peoples.py):
towns, roads and realms outside the area stay where they stand. Names, lore,
maps and every check then run as after any rebuild, so every saved file is
written by the code that always writes it; a city plan or data map whose
inputs did not change is kept. What was
solved locally is recorded in the world (``local_rebuild`` in the summary and
the moisture provenance), and cleared by the next full rebuild.
"""

from __future__ import annotations

import copy
import os
import time
from types import SimpleNamespace
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

class LocalUnavailable(Exception):
    """The local rebuild cannot carry this edit; the rebuild runs in full."""


#: What one water routing of the saved world takes beside the edited one's,
#: a cell: the settled lakes, their budgets and the routed seasons.
ROUTING_BYTES_PER_CELL = 1600


def _beside(call, *args, room: int, **kwargs):
    """``call(*args, **kwargs)`` on a worker thread, under this run's policy,
    cancel probe and allocator; returns what has ``result()``. Run in place
    when the run is held to one worker or the machine has not ``room`` to
    spare beyond the build's reserve, as a drawing beside the build is
    (world/override._drawn_beside)."""
    from concurrent.futures import Future
    from .generation_performance import SidePool
    from .allocator import allocation_scope
    from .generation_performance import artwork_workers, current_limit, worker_limit
    from .progress import active_check, cancel_scope
    limit = current_limit()
    if limit <= 1 or artwork_workers(2, room) < 2:
        done = Future()
        try:
            done.set_result(call(*args, **kwargs))
        except BaseException as exc:  # handed on by result(), as a worker's is
            done.set_exception(exc)
        return done
    check = active_check()

    def scoped():
        with worker_limit(limit), allocation_scope(), cancel_scope(check):
            return call(*args, **kwargs)
    pool = SidePool(max_workers=1, thread_name_prefix="local-rebuild-beside")
    job = pool.submit(scoped)
    pool.shutdown(wait=False)
    return job


def saved_ground(ctx: SimpleNamespace, stored: Mapping[str, Any]) -> SimpleNamespace:
    """The ground the world was last rebuilt on, read back for its stored edits."""
    from . import stage_checkpoint
    from .region_briefs import terrain_operations
    from .terrain_protection import TerrainProtection
    protection = TerrainProtection.from_world(
        ctx.grid, ctx.out_dir, list(stored.get("elevation_nudges", []))
        + [op for op in terrain_operations(stored.get("region_briefs", []))
           if op.get("mode") == "protect"])
    # The local replay starts before old erosion/repair/outlet cuts. A new
    # Keep captures the finished ground, which cannot be reconstructed by
    # subtracting those old cuts under a newly protected mask. Rebuild that
    # protection transition in full; subsequent edits can use it locally.
    operations = [*stored.get("elevation_nudges", []),
                  *(getattr(ctx, "overrides_data", None) or {}).get("elevation_nudges", [])]
    if any(op.get("mode") == "protect" and op.get("protection_scope") == "terrain"
           for op in operations):
        current = getattr(ctx, "terrain_protection", protection)
        same = ((current is None and protection is None) or
                (current is not None and protection is not None
                 and np.array_equal(current.mask, protection.mask)
                 and np.array_equal(current.values, protection.values)))
        if not same:
            raise LocalUnavailable("the kept terrain changed; its saved heights need a whole rebuild")
    probe = copy.copy(ctx)
    probe.overrides_data = stored
    probe.terrain_protection = protection
    terrain, reason = stage_checkpoint.resume_terrain(probe)
    if terrain is None:
        raise LocalUnavailable(f"the saved ground cannot be read back: {reason}")
    # The edits it was built with: the erosion of the saved ground is run
    # again with the saved river lines (:func:`wear`).
    terrain.stored_overrides = stored
    return terrain


#: What lakes settled on a climate read of it, by season and for the year
#: (world/hydrology.py, world/lake_forcing.py, world/soil_water.py).
FIRST_CLIMATE_SEASON = ("precip_mm", "temperature", "wind_u", "wind_v")
FIRST_CLIMATE_YEAR = ("precip_annual", "temp_annual")


def first_climate(clim) -> Dict[str, Any]:
    """What the first outlet pass of a full rebuild read of its first climate.

    A full rebuild settles the lakes of its first outlet pass on the climate
    solved before the ground was finished, then solves the climate again on
    the finished ground (world/override.py); the world keeps the second. What
    that pass read of the first is kept beside it at the archive's precision
    (``Hydrology.first_climate``), so a local rebuild settles the edited
    basins' lakes on the climate a full rebuild cut their outlets on
    (:func:`on_first_climate`). On the final climate, some hundreds of
    millimetres of rain apart, a lake whose outlet the full rebuild cut could
    stay closed and keep its rim.
    """
    year = {name: np.asarray(getattr(clim, name), dtype=np.float32)
            for name in FIRST_CLIMATE_YEAR if getattr(clim, name, None) is not None}
    year["seasons"] = {name: {key: np.asarray(season[key], dtype=np.float32)
                              for key in FIRST_CLIMATE_SEASON if key in season}
                       for name, season in (getattr(clim, "seasons", None) or {}).items()}
    return year


def on_first_climate(clim, first: Optional[Mapping[str, Any]]):
    """``clim`` with what ``first`` kept of the first climate
    (:func:`first_climate`), or ``clim`` itself when the world kept none
    (its climate was not solved again on the finished ground)."""
    if not first:
        return clim
    out = copy.copy(clim)
    for name in FIRST_CLIMATE_YEAR:
        if name in first:
            setattr(out, name, np.asarray(first[name], dtype=np.float64))
    out.seasons = {}
    for name, season in (getattr(clim, "seasons", None) or {}).items():
        # A season read back from the saved ground refuses to be walked
        # (world/stage_checkpoint._PartMapping); its copy keeps what it kept.
        season = copy.copy(season)
        for key, value in first["seasons"].get(name, {}).items():
            season[key] = np.asarray(value, dtype=np.float64)
        out.seasons[name] = season
    return out


def carried_first_climate(first: Optional[Mapping[str, Any]], before, after):
    """``first`` (:func:`first_climate`) with the edit's change of air laid on it.

    A full rebuild solves its first climate on the edited ground, so the
    lakes of its first outlet pass read the rain behind a new ridge. Here the
    climate is solved again once, in the edit's window, on the final climate
    (``before``, the saved one; ``after``, with the edit): the rain the first
    climate had is taken by the same factor, and its temperature and winds by
    the same step, wherever the window changed them. Every other value is the
    saved one to the byte. None when the world kept none.
    """
    if not first or after is before:
        return first
    from .local_climate import RATIO_LIMITS

    def carry(name, kept, old, new):
        kept = np.asarray(kept)
        old, new = np.asarray(old, dtype=np.float64), np.asarray(new, dtype=np.float64)
        changed = old != new
        if not changed.any():
            return kept
        out = np.array(kept, dtype=np.float64)
        if name.startswith("precip"):
            # No factor gives rain to a season that had none.
            wet = changed & (old > 0.0)
            out[wet] *= np.clip(new[wet] / old[wet], *RATIO_LIMITS)
            out[changed & ~wet] += new[changed & ~wet]
        else:
            out[changed] += new[changed] - old[changed]
        return out.astype(kept.dtype)

    out = {name: carry(name, value, getattr(before, name), getattr(after, name))
           for name, value in first.items() if name != "seasons"}
    out["seasons"] = {
        name: {key: carry(key, value, before.seasons[name][key], after.seasons[name][key])
               for key, value in season.items()}
        for name, season in first["seasons"].items()}
    return out


def held_ground(world_dir: str, published: Mapping[str, Any],
                footprint: np.ndarray, moved: np.ndarray) -> Dict[str, Any]:
    """What the ground's readings hold from the saved world, outside the edit.

    Natural regions, ridge systems, the first farmers' centres and aquifer
    bodies are each found over the whole world, by percentiles of it or by
    rank across it, and numbered by size; read again from scratch, an edit
    redrew regions and renumbered ridges, crop cradles and aquifers on the
    far side of the planet. The ground stages
    (``override._finish_ground``) take these back: the saved natural regions
    with their cut points, the ridge scales and numbers, the centres with
    their relief reference, the aquifers' numbers and, outside the edit,
    their thickness and table. A reading the saved
    world does not have is measured afresh.
    """
    from .edit_influence import SETTLEMENT_MARGIN_CELLS, _dilate
    from .manifest import read_json
    footprint = np.asarray(footprint, dtype=bool)
    saved: Dict[str, np.ndarray] = {}
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            for key in ("physiographic_region", "ridge_skeleton_id", "aquifer_id",
                        "aquifer_thickness_m", "depth_to_water_m"):
                if key in data.files:
                    value = np.asarray(data[key])
                    if value.shape == footprint.shape:
                        saved[key] = value
    except (OSError, ValueError):
        pass
    held: Dict[str, Any] = {}
    thresholds = (published.get("physiography") or {}).get("landform_thresholds")
    if "physiographic_region" in saved and thresholds:
        held["held_regions"] = {"region_map": saved["physiographic_region"],
                                "thresholds": thresholds, "footprint": footprint,
                                "moved": moved}
    ridges = {"scales": (published.get("ridge_skeleton") or {}).get("scales"),
              "skeleton_id": saved.get("ridge_skeleton_id")}
    if any(value is not None for value in ridges.values()):
        held["held_ridges"] = ridges
    crops = read_json(os.path.join(world_dir, "domestication.json"), {}) or {}
    if isinstance(crops.get("centres"), list):
        held["held_crops"] = {
            "centres": [(row["row"], row["column"]) for row in crops["centres"]],
            "region": _dilate(footprint, SETTLEMENT_MARGIN_CELLS),
            "relief_reference_m": crops.get("mosaic_relief_reference_m")}
    if "aquifer_id" in saved:
        held["held_aquifer_ids"] = saved["aquifer_id"]
    if "aquifer_thickness_m" in saved and "depth_to_water_m" in saved:
        # The desert's table and fossil water are read against the ground
        # some hundreds of kilometres around (aquifers.desert_water): outside
        # the edit they stay as saved, so its oases stay where they were.
        held["held_aquifer_water"] = {"thickness_m": saved["aquifer_thickness_m"],
                                      "depth_m": saved["depth_to_water_m"],
                                      "footprint": footprint}
    return held


def wear(grid, cfg, unworn: np.ndarray, delta: np.ndarray, worn: np.ndarray,
         land: np.ndarray, footprint: np.ndarray, *, sealed=None, protection=None,
         removals: Tuple[Any, Any] = ((), ()), saved_cut=None, crop=None
         ) -> Tuple[np.ndarray, Optional[Dict[str, Any]], Optional[np.ndarray]]:
    """The edited ground worn by the erosion passes, inside the footprint.

    ``unworn`` is the ground as it entered the last full rebuild's erosion
    passes (``erosion_before_m``) and ``worn`` the ground they left. The
    passes run again with the code a full rebuild erodes with
    (``Hydrology.run(water=False)``), on ``unworn`` with the saved river lines
    and on ``unworn + delta`` with the edited ones (``removals``), and the
    worn ground takes the difference: the edit, worn as a full rebuild would
    wear it. Where the edit changes nothing the two runs read the same
    numbers and the difference is exactly zero. It is kept inside
    ``footprint`` (the water footprint, which holds every basin within a
    cell of the edit and the channels below it); outside it the ground is the
    saved ground to the byte. Returns the ground, a record (None when the
    world has no erosion passes) and the river lines' valley cut when there
    are lines (``saved_cut`` outside the footprint). ``land`` is one mask
    for both runs, or (the saved world's, the edited world's) when the edit
    moves the coast. With ``crop`` (world/local_crop.py, holding the
    footprint) both runs wear only the crop's cells: the passes read a
    catchment's own cells and their neighbours, and every basin of the
    footprint drains inside it. If the crop's wrapped boundaries cannot
    support the ocean head, both runs use the actual world grid instead.
    """
    from .feature_edits import configure_hydrology_feature_removals, hydrology_feature_masks
    from .hydrology import Hydrology
    from .surface_water_boundary import OceanBoundaryError
    passes = int(getattr(cfg, "erosion_passes", 0) or 0)
    from .river_inclusion import shaped_lines, valley_profiles
    if passes <= 0 and not any(shaped_lines(ops) for ops in removals):
        return worn + delta, None, saved_cut

    # One protection for both runs, or the saved world's and the edited
    # world's (a crater that keeps its lake is held only in the edited one).
    saved_held, edited_held = (protection if isinstance(protection, tuple)
                               else (protection, protection))
    saved_land, edited_land = land if isinstance(land, tuple) else (land, land)

    def run(height, operations, held, land, crop):
        if crop is None:
            water = Hydrology(grid, cfg, height, land, None, None, sealed=sealed,
                              terrain_protection=held)
            configure_hydrology_feature_removals(grid, water, operations)
            profiles = valley_profiles(grid, operations, getattr(water, "channel_inclusion_mask", None), land)
            water.run(erosion_passes=passes, water=False, valley_profiles=profiles)
            return water.elev, getattr(water, "line_valley_cut_m", None)
        water = Hydrology(crop.grid, cfg, crop.cut(height), crop.cut(land), None, None,
                          sealed=None if sealed is None else crop.cut(sealed),
                          terrain_protection=crop.protection(held))
        # The author's lines and lakes are laid on the world's cells.
        masks = hydrology_feature_masks(grid, operations)
        profiles = valley_profiles(grid, operations, masks[1], land)
        configure_hydrology_feature_removals(
            crop.grid, water, operations,
            prepared=tuple(None if mask is None else crop.cut(mask)
                           for mask in masks))
        water.run(erosion_passes=passes, water=False, valley_profiles=[
            (crop.cut(channel), crop.cut(taper), depth) for channel, taper, depth in profiles])
        cut = getattr(water, "line_valley_cut_m", None)
        return (crop.paste(np.asarray(height, dtype=np.float64), water.elev),
                None if cut is None else crop.paste(np.zeros(np.shape(height)), cut))

    def paired(crop):
        # The two runs share only their inputs: the saved ground's beside
        # the edited ground's, both on the same grid.
        saved_run = _beside(run, unworn, removals[0], saved_held, saved_land, crop,
                            room=int(np.size(unworn)) * ROUTING_BYTES_PER_CELL)
        try:
            after, edited_cut = run(unworn + delta, removals[1], edited_held, edited_land, crop)
        except OceanBoundaryError:
            # Let the companion finish before the whole-grid pair starts.
            saved_run.exception()
            raise
        before, _cut = saved_run.result()
        return before, after, edited_cut

    try:
        before, after, edited_cut = paired(crop)
    except OceanBoundaryError as error:
        if crop is None or not crop.edge[crop.flat[list(error.cells)]].all():
            raise
        # The crop can join distant sea and enclosed land at its own seam.
        # Revalidate both halves on actual neighbours and keep only the
        # resulting wear inside the same local footprint below.
        before, after, edited_cut = paired(None)
    footprint = np.asarray(footprint, dtype=bool)
    change = after - before
    kept = np.where(footprint, change, 0.0)
    # What the passes did to the edit: its wear beside the sculpt itself.
    worn_by = kept - np.where(footprint, delta, 0.0)
    cut = saved_cut
    if edited_cut is not None:
        cut = np.where(footprint, edited_cut, 0.0 if saved_cut is None else saved_cut)
    record = {
        "passes": passes,
        "cells_worn": int(np.count_nonzero(np.abs(worn_by) > 0.05)),
        "lowered_m": round(float(max(-worn_by.min(), 0.0)), 1),
        "raised_m": round(float(max(worn_by.max(), 0.0)), 1),
        # The wear past the footprint, left out so the world outside it stays.
        "outside_footprint_m": round(float(np.abs(np.where(footprint, 0.0, change)).max()), 2),
    }
    return worn + kept, record, cut


#: The most the ice age may answer an edit past the footprint, m: past it the
#: rebuild runs in full.
GLACIAL_OUTSIDE_M = 1.0
#: The ice age's fields that are shares of a cell, between none and all of it.
GLACIAL_SHARES = ("intensity", "ice_flux", "lake_potential", "fjord_density")
#: The ice age's fields a local rebuild solves again inside the footprint.
GLACIAL_FIELDS = ("intensity", "maximum_ice_thickness_m", "ice_flux", "erosion_m",
                  "deposition_m", "rebound_m", "lake_potential",
                  "lake_density_per_10000_km2", "fjord_density")


def _ice_could_answer(grid, cfg, glacial, pre: np.ndarray, delta: np.ndarray,
                      lift: np.ndarray, climate, land: np.ndarray) -> bool:
    """Whether the ice age could reach the edit at all (world/glaciation.py
    ``Glaciation._extent``), before or after it.

    Ice stands where a sheet spreads from its seeds and the cold phase lets
    it, or where an alpine glacier's height and summer allow one. The edit
    moves neither seeds nor reach unless its own cells become a seed; when no
    ice stood, or could stand, within two cells of the ground it moves (the
    ice's flow reads its neighbours' surface), both runs of the ice age give
    the same ice, and the two whole-world runs are not paid for.
    """
    from .edit_influence import _dilate
    from .glaciation import ALPINE_FLOOR_M, ALPINE_WARMEST_C, SHEET_LATITUDE_DEG, SHEET_SEED_C
    from .sphere import jump_flood_distance
    near = _dilate(delta != 0, 2)
    if np.any(np.asarray(glacial.intensity)[near] > 0.0):
        return True
    strength = float(np.clip(cfg.glacial_history_strength, 0.0, 2.0))
    cooling = float(cfg.glacial_max_cooling_c) * strength
    polar_gain = 0.70 + 0.30 * np.abs(np.sin(grid.lat2d))
    temp = np.asarray(climate.temp_annual, dtype=float)
    warmest = np.asarray(climate.temp_warmest, dtype=float)
    land = np.asarray(land, dtype=bool)
    # The seeds of the saved run, and the cells the edit could make seeds.
    present_ice = np.asarray(getattr(climate, "ice_fraction", np.zeros(land.shape)), dtype=float)
    high = np.abs(grid.lat2d_deg) >= SHEET_LATITUDE_DEG
    seeds = land & (((pre > 1550.0) & (warmest - cooling < 4.0))
                    | (high & ((present_ice > 0.16) | (temp - cooling * polar_gain < SHEET_SEED_C))))
    after = pre + delta
    if np.any(near & land & (high | ((after > 1550.0) & (warmest - lift - cooling < 4.0)))):
        return True
    for ground, summer in ((pre, warmest), (after, warmest - lift)):
        if np.any(near & land & (ground > ALPINE_FLOOR_M) & (summer - cooling < ALPINE_WARMEST_C)):
            return True
    if not seeds.any():
        return False
    reach = float(cfg.glacial_sheet_reach_km) * float(np.clip(strength, 0.15, 1.6))
    distance = jump_flood_distance(grid, seeds)[0]
    # A sheet stands where it reaches and the cold phase is under 10 °C.
    cold_phase = np.minimum(temp, temp - lift) - cooling * polar_gain
    return bool(np.any(near & land & (distance < reach) & (cold_phase < 10.0)))


def glaciate_again(grid, cfg, glacial, unworn: np.ndarray, delta: np.ndarray,
                   land: np.ndarray, climate, footprint: np.ndarray, *, tectonics=None,
                   protection: Tuple[Any, Any] = (None, None), held=None
                   ) -> Tuple[np.ndarray, Any, Optional[Dict[str, Any]]]:
    """The edit as the last ice age's glaciers leave it, inside the footprint.

    A full rebuild runs the ice age (world/glaciation.py) on the edited
    ground and its first climate, before the erosion passes. Here it runs
    again twice, as :func:`wear` runs the passes: on the ground it read
    (``unworn``, the ground it left, with its own wear taken back out of
    ``glacial``) and on that ground with the edit, the edited cells' climate
    cooled or warmed by the lapse rate, as the full rebuild's first climate
    is on them, and the ice's flux scale (a percentile of the whole planet's
    ice) held at the saved run's, as the ice cover's calibration is held.
    The edit takes the difference inside ``footprint``; so do the ice's own
    fields. Returns (the edit as the passes then read it, the ice age's
    fields, a record), or ``LocalUnavailable`` when the glaciers would cut
    or fill a fjord the saved world does not have. ``land`` is one mask for
    both runs, or (the saved world's, the edited world's) when the edit
    moves the coast."""
    from .glaciation import Glaciation
    land_before, land_after = land if isinstance(land, tuple) else (land, land)
    footprint = np.asarray(footprint, dtype=bool)
    if (glacial is None or not np.any(delta)
            or not bool(getattr(cfg, "glaciation_enabled", True))
            or float(getattr(cfg, "glacial_history_strength", 1.0)) <= 0.0
            or getattr(glacial, "erosion_m", None) is None):
        return delta, glacial, None
    pre = (np.asarray(unworn, dtype=np.float64) + np.asarray(glacial.erosion_m, dtype=np.float64)
           - np.asarray(glacial.deposition_m, dtype=np.float64)
           + np.asarray(glacial.rebound_m, dtype=np.float64))
    lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.5))
    lift = (np.maximum(pre + delta, 0.0) - np.maximum(pre, 0.0)) / 1000.0 * lapse
    if not _ice_could_answer(grid, cfg, glacial, pre, delta, lift, climate, land_before):
        return delta, glacial, None
    edited = SimpleNamespace(
        temp_annual=np.asarray(climate.temp_annual, dtype=np.float64) - lift,
        temp_warmest=np.asarray(climate.temp_warmest, dtype=np.float64) - lift,
        precip_annual=climate.precip_annual,
        ice_fraction=getattr(climate, "ice_fraction", None),
        ice_thickness_m=getattr(climate, "ice_thickness_m", None))
    for name in ("ice_fraction", "ice_thickness_m"):
        if getattr(edited, name) is None:
            delattr(edited, name)
    before = Glaciation(grid, cfg, pre, land_before, climate, tectonics=tectonics,
                        terrain_protection=protection[0], held=held)
    before.paired_masks = {}
    before.run()
    after = Glaciation(grid, cfg, pre + delta, land_after, edited, tectonics=tectonics,
                       terrain_protection=protection[1], held=held)
    after.paired_masks = before.paired_masks
    after.held_flux_scale = getattr(before, "flux_scale", None)
    after.run()
    if not np.array_equal(np.asarray(before.fjord_sea, dtype=bool),
                          np.asarray(after.fjord_sea, dtype=bool)):
        raise LocalUnavailable("the ice age would cut or fill a fjord the saved world does not "
                               "have, and a new coast changes the ocean currents and the air")
    change = np.asarray(after.elevation, dtype=np.float64) - np.asarray(before.elevation,
                                                                        dtype=np.float64)
    outside = float(np.abs(np.where(footprint, 0.0, change - delta)).max())
    if outside > GLACIAL_OUTSIDE_M:
        raise LocalUnavailable(f"the ice age answers the edit {outside:,.0f} m past the area a "
                               "local rebuild solves again")
    out = np.where(footprint, change, delta)
    fields = copy.copy(glacial)
    for name in GLACIAL_FIELDS:
        saved, then, now = (getattr(run, name, None) for run in (glacial, before, after))
        if saved is None or then is None or now is None:
            continue
        moved = np.asarray(now, dtype=np.float64) - np.asarray(then, dtype=np.float64)
        value = np.asarray(saved, dtype=np.float64) + np.where(footprint, moved, 0.0)
        setattr(fields, name, np.clip(value, 0.0, 1.0 if name in GLACIAL_SHARES else None))
    worn = out - np.where(footprint, delta, 0.0)
    record = {
        "cells_worn": int(np.count_nonzero(np.abs(worn) > 0.05)),
        "lowered_m": round(float(max(-worn.min(), 0.0)), 1),
        "raised_m": round(float(max(worn.max(), 0.0)), 1),
        "outside_footprint_m": round(outside, 2),
        "flux_scale_held": getattr(before, "flux_scale", None),
    }
    return out, fields, record


def _saved_routing(world_dir: str, shape) -> Tuple[np.ndarray, np.ndarray]:
    """The saved world's channels (``channel_receiver``) and lakes."""
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            receiver, lakes = np.asarray(data["channel_receiver"]), np.asarray(data["lake_id"])
    except (OSError, KeyError, ValueError) as exc:
        raise LocalUnavailable(f"the saved channels cannot be read back ({exc})") from exc
    if receiver.shape != tuple(shape) or lakes.shape != tuple(shape):
        raise LocalUnavailable("the saved channels are on a different grid")
    return receiver, lakes


def reopened_outlets(grid, changed: np.ndarray, cut: np.ndarray, ground: np.ndarray,
                     cut_ground: np.ndarray, settle) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The saved lake outlets a local rebuild cuts again, and where it may cut.

    ``changed`` is where the edit moved the repaired ground, ``cut`` the
    saved outlet channels (world/basin_outlets.py), ``ground`` the repaired
    ground without them and ``cut_ground`` with them; ``settle(ground)``
    settles the lakes as the first outlet pass does. A channel is taken out
    to be cut again when the changed ground meets it, or meets the water or
    spill path of a lake settled with the taken channels out of the ground.
    Taking one out lets its lake rise and spread, perhaps over another's, so
    this runs until no more are taken. Returns the channels that stay as
    saved, the cells whose lakes the outlet passes take (``within``), and
    the water of those lakes.
    """
    from .basin_outlets import lakes_meeting
    changed = np.asarray(changed, dtype=bool)
    cut = np.asarray(cut, dtype=bool)
    reach = changed | grid.neighbors8(changed).any(axis=0)

    def along(seeds):
        # The whole of every channel the seeds touch, cell by native step.
        reached = seeds & cut
        while True:
            grown = reached | (grid.neighbors8(reached).any(axis=0) & cut)
            if np.array_equal(grown, reached):
                return reached
            reached = grown

    reopened = along(reach)
    while True:
        water, paths = lakes_meeting(
            grid, settle(np.where(cut & ~reopened, cut_ground, ground)), reach | reopened)
        grown = reopened | along(water | paths)
        if np.array_equal(grown, reopened):
            return cut & ~reopened, reach | reopened, water
        reopened = grown


def fan_cells(shape, fans) -> np.ndarray:
    """The ground the ``fans`` (``built_deltas`` records) built out into the sea."""
    cells = np.zeros(int(np.prod(shape)), dtype=bool)
    for built in fans:
        cells[np.asarray(built["cells"], dtype=np.int64)] = True
    return cells.reshape(shape)


#: Two rivers reaching the sea are the same river when their drainage areas
#: differ by no more than this share: the area is the ground's, not the
#: climate's, and an edit changes it only by turning a river elsewhere.
SAME_RIVER = 0.01


def build_again(grid, routed, ground: np.ndarray, ground_land: np.ndarray, held,
                region: np.ndarray, *, reference=None, taken=(),
                blocked=None) -> Dict[str, Any]:
    """The deltas a local rebuild builds again in the edited basins, as a full
    rebuild builds them (world/delta_building.py).

    ``routed`` is the water routed on ``ground`` and ``ground_land``, the
    edited world before any fan (after the outlets), as a full rebuild
    routes the mouths its deltas are read from; ``held`` the saved fans
    that stand and ``region`` the edited basins. The deltas owed at the
    mouths whose river's last land lies in ``region`` are built, largest
    river first, with each mouth's waves and tide read on the coast before
    any fan, as a full rebuild reads them. A held fan and the ground beside
    it are not built on, as a later fan in a full rebuild keeps apart from
    an earlier one.

    A full rebuild reads its mouths on its first climate, which the saved
    world does not keep; here they are read on the saved, final one, whose
    loads run some tenths apart. ``reference`` is the water routed the same
    way on the saved ground, and ``taken`` the saved fans taken out. A river
    is the same one when it drains the same area (:data:`SAME_RIVER`). A
    mouth where the same river already owes a delta on the saved ground and
    this climate, where the full rebuild built none, is the climate's and
    not the edit's, and builds none. A taken fan's river, at its old mouth
    or a new one, carries its saved load scaled by the edit's change to it
    (edited over reference).

    Returns the new fans, the ground and land with them, and how the
    authors' requests came out (those the routing answers, and those among
    the mouths built again).
    """
    from .delta_building import build_deltas
    held_ground = np.zeros(ground_land.size, dtype=bool)
    for built in held:
        held_ground[np.asarray([built["apex"], *built["cells"]], dtype=np.int64)] = True
    held_ground = held_ground.reshape(ground_land.shape)
    beside = held_ground | grid.neighbors8(held_ground).any(axis=0)
    inside = np.asarray(region, dtype=bool).reshape(-1) & ~beside.reshape(-1)
    before = {int(record["apex"]): record
              for record in getattr(reference, "deltas", None) or []}

    def same(a, b):
        return (abs(float(a["drainage_km2"]) - float(b["drainage_km2"]))
                <= SAME_RIVER * float(b["drainage_km2"]))

    records = []
    for record in getattr(routed, "deltas", None) or []:
        apex = int(record["apex"])
        if not inside[apex]:
            continue
        old = before.get(apex)
        if old is not None and not same(record, old):
            old = None
        rivers = [built for built in taken if same(record, built)]
        fan = next((built for built in rivers if int(built["apex"]) == apex),
                   rivers[0] if rivers else None)
        if fan is None and old is not None and not record.get("requested"):
            continue
        old = None if fan is None else before.get(int(fan["apex"]))
        if old is not None and same(old, fan) and float(old["sediment_mt_yr"]) > 0.0:
            scale = float(fan["sediment_mt_yr"]) / float(old["sediment_mt_yr"])
            record = dict(record, sediment_mt_yr=float(record["sediment_mt_yr"]) * scale,
                          volume_m3=float(record["volume_m3"]) * scale)
        records.append(record)
    stop = beside if blocked is None else beside | np.asarray(blocked, dtype=bool)
    outcomes = dict(getattr(routed, "delta_request_outcomes", None) or {})
    if not records:
        return {"fans": [], "elevation": ground, "land": ground_land, "requests": outcomes,
                "report": None, "estuaries": []}
    built = build_deltas(grid, SimpleNamespace(deltas=records, cfg=routed.cfg,
                                               delta_request_outcomes=outcomes),
                         ground, ground_land, blocked=stop)
    return {"fans": built["fans"], "elevation": built["elevation"], "land": built["land"],
            "requests": built["requests"], "report": built["report"],
            "estuaries": built["estuaries"]}


def _with_estuaries(report: Optional[Mapping[str, Any]], estuaries) -> Optional[Mapping[str, Any]]:
    """The deltas report with the world's estuaries as they now stand (held and
    rebuilt), listed only where there are any, as a full rebuild lists them."""
    if report is None or (not estuaries and "estuaries" not in report):
        return report
    out = {key: value for key, value in report.items() if key != "estuaries"}
    return {**out, "estuaries": list(estuaries)} if estuaries else out


def deltas_report(saved: Optional[Mapping[str, Any]], fans, taken, requests: Mapping[str, Any],
                  land_km2: float) -> Optional[Dict[str, Any]]:
    """The saved deltas report with the deltas built again in it.

    ``fans`` are every fan the world has now, ``taken`` the saved ones taken
    out and ``requests`` how the authors' requests among the rebuilt mouths
    came out; ``land_km2`` is the land before any fan. A request whose fan
    was taken out and not built again is reported unbuilt.
    """
    from .delta_building import DELTA_FORMS
    if not fans and not saved:
        return None
    out = dict(saved or {})
    outcomes = dict(out.get("requests") or {})
    for fan in taken:
        if fan.get("requested") and fan["requested"] not in requests:
            outcomes[fan["requested"]] = {
                "built": False, "river_drainage_km2": fan["drainage_km2"],
                "reason": "no river reaches the sea inside this region"}
    outcomes.update(requests)
    added = float(sum(fan["area_km2"] for fan in fans))
    out.update({
        "fans": len(fans), "area_km2": round(added, 1),
        "forms": {form: sum(fan["form"] == form for fan in fans) for form in DELTA_FORMS},
        "land_share_added": round(added / max(land_km2, 1e-9), 6),
        "requests": outcomes,
        "deltas": [{key: value for key, value in fan.items() if key != "cells"}
                   for fan in fans],
    })
    return out


def drowned_reach(grid, formed: np.ndarray, moved: np.ndarray, basins: np.ndarray,
                  reach: int) -> Tuple[np.ndarray, np.ndarray]:
    """Where a local rebuild drowns the sea's valleys again, and the saved
    arms of the sea it takes out to do it.

    ``formed`` is where the saved world's valleys and funnels were drowned
    (``coastal_form_m``), ``moved`` the ground the edit moved, ``basins``
    the edit's water footprint and ``reach`` a valley's reach inland, in
    cells (world/coastal_forms.MAX_REACH_KM). The edited reach is the
    footprint within ``reach`` of the moved ground or its neighbours. Every
    saved arm that meets it is taken out whole, cell by native step, since one
    river's valley is one arm. Returns the edited reach with those arms, and
    the arms.
    """
    from .edit_influence import _dilate
    formed = np.asarray(formed, dtype=bool)
    # A changed bed can turn the receiver of an adjacent cell, even
    # diagonally across a divide. Count the valley reach from every
    # potentially changed receiver, including one just outside the basin.
    moved = np.asarray(moved, dtype=bool)
    routing = moved | grid.neighbors8(moved).any(axis=0)
    near = _dilate(routing, reach) & np.asarray(basins, dtype=bool)
    taken = near & formed
    while True:
        grown = taken | (grid.neighbors8(taken).any(axis=0) & formed)
        if np.array_equal(grown, taken):
            return near | taken, taken
        taken = grown


def drown_again(cfg, grid, routed, ground: np.ndarray, ground_land: np.ndarray,
                saved_elev: np.ndarray, saved_form: np.ndarray, region: np.ndarray,
                taken: np.ndarray, *, blocked=None, built_deltas=(),
                glacial_intensity=None) -> Dict[str, Any]:
    """The sea's valleys and funnels drowned again inside a local rebuild's
    edited reach, as a full rebuild drowns them (world/coastal_forms.py).

    ``ground`` and ``ground_land`` are the edited world before the sea's
    rise (after the outlets and the held fans), ``routed`` the water routed
    on it, ``saved_elev`` and ``saved_form`` the saved world's ground and
    ``coastal_form_m``, ``region`` and ``taken`` from :func:`drowned_reach`.
    Every saved arm of the sea outside ``taken`` is held as it was: sea
    already, to the byte. The rivers whose valley or funnel meets ``region``
    are drowned again on the edited ground, with the tide each mouth has on
    the coast before the rise, as a full rebuild reads it. Returns the
    ground, the land, the change (``coastal_form_m``: held and new), the
    report of the valleys drowned again (``None`` when there are none) and
    the mouths of their rivers whose load stays in the valley (``ria_mouths``).
    """
    from .coastal_forms import shape_coast
    from .delta_building import mouth_forcing
    held = (np.asarray(saved_form, dtype=np.float64) != 0) & ~np.asarray(taken, dtype=bool)
    elevation = np.where(held, saved_elev, ground)
    land = np.asarray(ground_land, dtype=bool) & ~held

    def tidal_range_at(records):
        return [f["tidal_range_m"] for f in mouth_forcing(grid, cfg, ground, ground_land, records)]

    try:
        shaped = shape_coast(cfg, grid, routed, elevation, land, blocked=blocked,
                             built_deltas=built_deltas, glacial_intensity=glacial_intensity,
                             tidal_range_at=tidal_range_at, within=region)
    except ValueError as exc:
        raise LocalUnavailable(f"the valleys the sea drowned could not be drowned again ({exc})"
                               ) from exc
    change = np.where(held, saved_form, 0.0)
    if shaped is None:
        return {"elevation": elevation, "land": land, "change_m": change, "report": None,
                "ria_mouths": []}
    return {"elevation": shaped["elevation"], "land": shaped["land"],
            "change_m": np.where(shaped["drowned"], shaped["change_m"], change),
            "report": shaped["report"], "ria_mouths": shaped["ria_mouths"]}


def forms_report(saved: Optional[Mapping[str, Any]], again: Optional[Mapping[str, Any]],
                 region: np.ndarray, change: np.ndarray, elevation: np.ndarray,
                 land: np.ndarray, area_km2, landmasses: int) -> Optional[Dict[str, Any]]:
    """The saved coastal-forms report with the valleys drowned again in it.

    A mouth the saved report lists keeps its row unless its river's last
    land or mouth lies in ``region``; the rows drowned again join the rest,
    largest river first, as many as the report keeps. The counts of valleys
    and funnels move by the rows taken and added; the drowned cells, their
    area and depth are measured on ``change`` (``coastal_form_m``) and
    ``elevation``, the share of land on ``land`` (the land after the rise).
    """
    drowned = np.asarray(change) != 0
    if not drowned.any():
        return None
    out = dict(saved or again or {})
    region = np.asarray(region, dtype=bool).reshape(-1)

    def taken(row):
        return any(isinstance(row.get(key), int) and 0 <= row[key] < region.size
                   and bool(region[row[key]]) for key in ("last_land", "mouth"))

    for key, count, cells in (("ria_mouths", "rias", "ria_cells"),
                              ("estuary_mouths", "estuaries", "estuary_cells")):
        rows = [row for row in (saved or {}).get(key) or [] if isinstance(row, Mapping)]
        dropped = [row for row in rows if taken(row)]
        added = list((again or {}).get(key) or [])
        listed = [row for row in rows if not taken(row)] + added
        out[key] = sorted(listed, key=lambda row: -float(row.get("drainage_km2") or 0.0))[:24]
        out[count] = (int((saved or {}).get(count) or 0) - len(dropped)
                      + int((again or {}).get(count) or 0))
        out[cells] = (int((saved or {}).get(cells) or 0)
                      - sum(int(row.get("cells") or 0) for row in dropped)
                      + int((again or {}).get(cells) or 0))
    area = np.broadcast_to(np.asarray(area_km2, dtype=float), drowned.shape)
    km2 = float(area[drowned].sum())
    before_km2 = float(area[np.asarray(land, dtype=bool)].sum()) + km2
    out["drowned_cells"] = int(drowned.sum())
    out["drowned_km2"] = round(km2, 1)
    out["land_share_lost"] = round(km2 / max(before_km2, 1e-9), 6)
    out["deepest_m"] = round(float(-np.asarray(elevation)[drowned].min()), 1)
    out["landmasses_after"] = int(landmasses)
    return out


#: A barrier or spit density, or a reef's, that the edit moves by no more than
#: this is held as saved. The drift spreads a river's sand along the coast as
#: a diffusion about :data:`world.coastal_deposits.DRIFT_KM` wide, so what an
#: edit changes falls off within a few of those lengths of the coast it
#: touches; the rest of the coast it reaches only in the last decimals.
DENSITY_TOLERANCE = 1e-3


def deposit_again(cfg, grid, saved: SimpleNamespace, edited: SimpleNamespace,
                  reference, *, hotspots=None, wear_m=None,
                  systems_from: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The barriers, lagoons, spits and reefs a local rebuild lays out again
    where the edit's sand and coast reach them (world/coastal_deposits.py).

    ``edited`` and ``reference`` are the inputs of
    :func:`world.coastal_deposits.deposit_coast` on the edited world and on
    the saved one (``hydro``, ``elev``, ``land``, ``blocked``,
    ``built_deltas``, ``drowned``, ``sinks``, ``walls``, ``climate``), both
    before any deposit; ``reference`` may also be an earlier call's
    ``reference_run``. A full rebuild reads its first climate, which the
    saved world does not keep: the reference reads the saved climate, and
    the edited world the saved one or, once its window is solved again, its
    own. ``saved`` holds the saved ``change`` (``coastal_deposit_m``),
    ``fields``, ``elev`` and ``land``.

    The drift is run on both, so what differs between them is the edit's
    alone, and the saved world takes that difference:

    * **Built systems.** Every system the two runs build differently, with
      every system of either run or of the saved world it touches, is taken
      out whole and built as on the edited world; every other stands as
      saved, to the byte. With ``systems_from`` (an earlier result) the
      systems are that result's and only the densities and reefs are laid
      out again.
    * **Densities and reefs.** A density the edit moves by more than
      :data:`DENSITY_TOLERANCE` takes the edit's change on the saved value
      (the edited run's own value where either run has none there), and a
      reef whose kind the edit changes takes the edited run's kind; every
      other cell is held as saved.

    Returns ``None`` when the world builds no deposits, else the ground and
    land after them, the change (``None`` when nothing is built), the
    fields, the cells built again (``systems``), the cells that differ from
    the saved world (``changed``), the two runs' reports and the reference
    run (``reference_run``). Raises :class:`LocalUnavailable` when the edit
    moves the sea floor under a system held as saved, or when the systems
    together would close off the sea.
    """
    from .coastal_deposits import FIELD_DTYPES, deposit_coast
    from .delta_building import mouth_forcing
    from .sea_basins import land_mask, sea_basins

    def run(inputs):
        if isinstance(inputs, Mapping):
            return inputs

        def forcing_at(records):
            # The waves and the tide at the shore read the ground and not the
            # air: the edited coast's serve its second run, on the window's.
            held = getattr(inputs, "shore_forcing", None)
            if held is None or held[0] != records:
                held = records, mouth_forcing(grid, cfg, inputs.elev, inputs.land, records)
                inputs.shore_forcing = held
            return held[1]
        return deposit_coast(cfg, grid, inputs.hydro, inputs.elev, inputs.land,
                             blocked=inputs.blocked, built_deltas=inputs.built_deltas,
                             drowned=inputs.drowned, climate=inputs.climate,
                             hotspots=hotspots, wear_m=wear_m, sinks=inputs.sinks,
                             forcing_at=forcing_at, walls=inputs.walls)

    if isinstance(reference, Mapping):
        new, old = run(edited), reference
    else:
        # The two runs share only their inputs: the saved world's beside
        # the edited one's.
        old = _beside(run, reference, room=int(np.size(saved.elev)) * ROUTING_BYTES_PER_CELL)
        new = run(edited)
        old = old.result()
    if new is None or old is None:
        return None
    shape = np.shape(saved.elev)
    saved_change = np.asarray(saved.change, dtype=np.float64)
    saved_kind = np.asarray(saved.fields["coastal_deposit_kind"])
    if systems_from is not None:
        land, elevation = systems_from["land"], systems_from["elevation"]
        change = (np.zeros(shape) if systems_from["change_m"] is None
                  else systems_from["change_m"])
        systems = built = systems_from["systems"]
        kind = systems_from["fields"]["coastal_deposit_kind"]
    else:
        def change_of(result):
            return (np.zeros(shape) if result["change_m"] is None
                    else np.asarray(result["change_m"]))

        new_change, old_change = change_of(new), change_of(old)
        new_kind = new["fields"]["coastal_deposit_kind"]
        old_kind = old["fields"]["coastal_deposit_kind"]
        # 1. The built systems the edit changes, taken whole: a barrier with
        # its lagoon and inlets, a spit, an atoll island, cell by native step.
        systems = (new_kind != old_kind) | (new_change != old_change)
        built = (saved_kind != 0) | (new_kind != 0) | (old_kind != 0) | (saved_change != 0)
        while True:
            grown = systems | (grid.neighbors8(systems).any(axis=0) & built)
            if np.array_equal(grown, systems):
                break
            systems = grown
        held = (saved_change != 0) & ~systems
        edited_elev = np.asarray(edited.elev, dtype=np.float64)
        if np.any(held & (edited_elev.astype(np.float32)
                          != np.asarray(reference.elev).astype(np.float32))):
            raise LocalUnavailable("the edit moves the sea floor under a barrier, lagoon or "
                                   "spit that the sea's sand does not build again")
        edited_land = np.asarray(edited.land, dtype=bool)
        raised = np.where(systems, np.asarray(new["land"]) & ~edited_land,
                          held & np.asarray(saved.land, dtype=bool))
        land = edited_land | raised
        elevation = np.where(systems, new["elevation"], np.where(held, saved.elev, edited_elev))
        change = np.where(systems, new_change, saved_change)
        if np.any(systems & built):
            # Built again beside the systems held as saved, they must still
            # leave every sea the sea it was, as the drift's own check keeps
            # them.
            before, _ = sea_basins(grid, ~edited_land)
            after, _ = sea_basins(grid, ~land)
            if (np.any(~land & ((after < 0) | ((before == 0) & (after != 0))))
                    or not np.array_equal(land_mask(grid, elevation), land)):
                raise LocalUnavailable("the barriers and spits laid out again beside the ones "
                                       "standing would close off part of the sea")
        kind = np.where(systems, new_kind, saved_kind).astype(np.int8)
    # 2. The densities and reef fields.
    fields = {"coastal_deposit_kind": kind}
    reef_changed = new["fields"]["reef_kind"] != old["fields"]["reef_kind"]
    reef = np.where(reef_changed, new["fields"]["reef_kind"],
                    saved.fields["reef_kind"]).astype(np.int8)
    fields["reef_kind"] = reef
    for name in ("barrier_density", "spit_density", "reef_density", "cay_density"):
        a = np.asarray(new["fields"][name], dtype=np.float64)
        b = np.asarray(old["fields"][name], dtype=np.float64)
        kept = np.asarray(saved.fields[name])
        value = np.where((a == 0) | (b == 0), a, np.clip(kept + (a - b), 0.0, 1.0))
        moved = np.abs(a - b) > DENSITY_TOLERANCE
        if name in ("reef_density", "cay_density"):
            value = np.where(reef_changed, a, value)
            moved |= reef_changed
        out = np.where(moved, value, kept)
        if name in ("reef_density", "cay_density"):
            out = np.where(reef > 0, out, 0.0)
        fields[name] = out.astype(FIELD_DTYPES[name])
    changed = change != saved_change
    for name, values in fields.items():
        changed |= values != np.asarray(saved.fields[name])
    return {"elevation": elevation, "land": land,
            "change_m": change if np.any(change != 0) else None, "fields": fields,
            "systems": systems & built, "changed": changed,
            "reports": ((new["report"], old["report"]) if systems_from is None
                        else systems_from["reports"]), "reference_run": old}


def deposits_report(grid, saved: Optional[Mapping[str, Any]], again: Mapping[str, Any],
                    before_land: np.ndarray) -> Optional[Dict[str, Any]]:
    """The saved coastal-deposits report with the systems laid out again in it.

    The counts of systems, rivers and sand move by the edit's change (the
    edited run's less the reference's); the cells, areas and reef cover are
    measured on the fields (:func:`deposit_again`), ``before_land`` being the
    land before any deposit.
    """
    from .coastal_deposits import REEF_KINDS
    new, old = again["reports"]
    out = dict(saved or new)
    for key in ("barrier_systems", "lagoons", "spits", "atolls", "rivers_supplying",
                "shore_cells"):
        out[key] = max(int(out.get(key) or 0) + int(new.get(key) or 0) - int(old.get(key) or 0), 0)
    for key in ("river_sand_km3", "wear_sand_km3", "sand_left_unplaced_km3", "coast_km",
                "barrier_coast_km", "spit_coast_km"):
        out[key] = round(max(float(out.get(key) or 0.0) + float(new.get(key) or 0.0)
                             - float(old.get(key) or 0.0), 0.0), 2)
    fields = again["fields"]
    kind, reef = fields["coastal_deposit_kind"], fields["reef_kind"]
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), kind.shape)

    def km2(mask):
        return round(float(area[mask].sum()), 1)

    raised = np.asarray(again["land"], dtype=bool) & ~np.asarray(before_land, dtype=bool)
    out.update({
        "barrier_cells": int((kind == 1).sum()), "lagoon_cells": int((kind == 2).sum()),
        "lagoon_km2": km2(kind == 2), "inlets": int((kind == 3).sum()),
        "fringing_reef_coast_km": round(float(
            (np.sqrt(area) * fields["reef_density"])[reef == 1].sum()), 1),
        "reef_field_km2": {REEF_KINDS[k]: km2(reef == k) for k in (2, 3, 4)},
        "reef_cover_km2": {REEF_KINDS[k]: round(float(
            (area * fields["reef_density"])[reef == k].sum()), 1) for k in (2, 3, 4)},
        "reef_cells": int((reef > 0).sum()),
        "cay_cells": int((fields["cay_density"] > 0).sum()),
        "atoll_islands": int((kind == 5).sum()),
        "land_share_added": round(float(area[raised].sum())
                                  / max(float(area[np.asarray(before_land, dtype=bool)].sum()),
                                        1e-9), 6),
    })
    return out


def sculpted_ground(cfg, saved: SimpleNamespace, layer: np.ndarray) -> np.ndarray:
    """The ground the last full rebuild applied its edits to, read back.

    A full rebuild applies the edits to the ground the tectonics left
    (world/override.py), then takes the strokes painted on finer maps out
    again (``layer``, world/continent_sculpt.py world_layer) and lets the
    ice age and the erosion passes wear it. The ground entering the passes
    is saved (``erosion_before_m``); the ice age's own wear is taken back
    out of it as :func:`glaciate_again` takes it, and the finer maps'
    strokes are put back."""
    hyd_saved = saved.hyd
    unworn = getattr(hyd_saved, "erosion_before_m", None)
    if unworn is None:
        if int(getattr(cfg, "erosion_passes", 0) or 0) > 0:
            raise LocalUnavailable("the saved ground does not hold the ground before erosion")
        unworn = hyd_saved.terrain_repair_before_m
    ground = np.asarray(unworn, dtype=np.float64) + layer
    glacial = getattr(saved, "glacial", None)
    if getattr(glacial, "erosion_m", None) is not None:
        ground = (ground + np.asarray(glacial.erosion_m, dtype=np.float64)
                  - np.asarray(glacial.deposition_m, dtype=np.float64))
    return ground


def sculpted_delta(cfg, grid, saved: SimpleNamespace, influence, layer: np.ndarray,
                   delta: np.ndarray) -> np.ndarray:
    """The edit's height change measured on :func:`sculpted_ground`.

    The analysis (world/edit_influence.py) measures the edit on the saved
    ground, as the Sculptor shows it. An edit that only adds -- a raise, a
    ridge, a stamp added to the ground -- changes the same metres on either
    ground; one that reads the ground under it does not. A Flatten pulls
    the ground towards its level by a share, a stamp raised, lowered or
    replaced to its surface stands on the ground's own level, and a smooth
    reads its neighbours: on ground that the ice and rivers wore some tens
    of metres, they set different heights. Measured here, the local rebuild
    lays the edit as the full rebuild lays it. A change that reaches cells
    the analysis did not count changed (a raise to a stamp's surface, which
    lifts only ground below it, can take in a cell more) is taken in when
    the water and climate footprints already hold it; past them the rebuild
    runs in full."""
    from .edit_influence import CHANGE_EPSILON_M
    from .override import apply_elevation_nudges
    from .sculpt_preview import _saved_holds
    operations = list(getattr(influence, "operations", None) or [])
    if not operations:
        return delta
    ground = sculpted_ground(cfg, saved, layer)
    stored = getattr(saved, "stored_overrides", None) or {}
    sculpted = apply_elevation_nudges(grid, ground, _saved_holds(stored) + operations,
                                      gravity_ms2=getattr(cfg, "gravity", None))
    measured = np.asarray(sculpted - ground, dtype=np.float64)
    masks = influence.masks
    moved = np.abs(measured) > CHANGE_EPSILON_M
    beyond = moved & ~masks["height"]
    if np.any(beyond & ~(masks["water"] & masks["climate"])):
        raise LocalUnavailable("on the ground a full rebuild sculpts, the edit reaches past "
                               "the area the analysis of the saved ground found")
    masks["height"] = masks["height"] | moved
    return measured


def rebuild_ground(ctx: SimpleNamespace, saved: SimpleNamespace, influence) -> SimpleNamespace:
    """The ground of the edited world, solved again where the edit reaches."""
    from .basin_outlets import incise as incise_outlets
    from .drainage_terrain import repair, MODEL_VERSION as DRAINAGE_REPAIR_VERSION
    from .drainage_validation import reach_elevation_report
    from .feature_edits import (apply_hydrology_feature_removals,
                                configure_hydrology_feature_removals,
                                hydrology_feature_masks)
    from .hydrology import Hydrology
    from .local_climate import solve
    from .override import _finish_ground, course_memo
    from .region_briefs import delta_requests, terrain_operations
    from .climate_coupling import report as coupling_report
    from .edit_influence import LOCAL_LAND_SHARE, captured_courses, courses_from
    from .edit_plan import local_share_text
    from .stage_checkpoint import round_ground
    from .ui_text import Text
    from .local_crop import Crop
    from .surface_water_boundary import OceanBoundaryError

    cfg, grid, step = ctx.cfg, ctx.grid, ctx.step
    started = time.perf_counter()
    # Where the bar stands in the "sculpt" phase (override.py enters it), in
    # the shares of it each step took on a Full world (29 s): the ground read
    # back 7%, the wear 13%, the lakes and their outlets a third, the rivers
    # routed for the deltas a quarter and the drowned valleys the rest.
    prog = getattr(ctx, "prog", None)

    def stage(fraction: float, detail: str) -> None:
        if prog is not None:
            prog.sub(fraction, 1.0, detail)
    overrides = ctx.overrides_data
    region_briefs = overrides.get("region_briefs", [])
    nudges = list(overrides.get("elevation_nudges", [])) + terrain_operations(region_briefs)
    feature_removals = overrides.get("feature_removals", [])
    masks = influence.masks
    land = np.asarray(saved.land, dtype=bool)
    old_elev = np.asarray(saved.elev, dtype=np.float64)
    delta = np.asarray(influence.delta, dtype=np.float64)
    if delta.shape != old_elev.shape:
        raise LocalUnavailable("the edit was measured on a different grid")
    # The climate window's solve on the saved ground reads only the saved
    # world and the climate footprint, which nothing below widens: it runs
    # beside the wear, the lakes and the rivers (world/local_climate.py
    # SavedSolve), and the edited ground's solve joins it at step 2.
    from .local_climate import solve_saved_ahead
    saved_air = solve_saved_ahead(grid, cfg, saved.clim, old_elev, land, masks["climate"],
                                  readers=getattr(ctx, "readers", None))
    # The strokes painted on continent and region maps are not worn by the
    # world: its erosion passes run on the ground without them, and they are
    # put back on the eroded ground, as a full rebuild puts them back
    # (world/continent_sculpt.py world_layer). ``worn_delta`` is the part of
    # the edit the erosion passes read.
    from .continent_sculpt import world_layer
    stored_edits = getattr(saved, "stored_overrides", None) or {}
    kept = None if ctx.terrain_protection is None else ctx.terrain_protection.mask
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    layer_old = world_layer(grid, list(stored_edits.get("elevation_nudges", []))
                            + terrain_operations(stored_edits.get("region_briefs", [])),
                            old_elev, sea_level, protected=kept)
    layer_old = np.zeros(old_elev.shape) if layer_old is None else layer_old
    # Measured on the ground a full rebuild sculpts, not on the saved ground
    # its ice and rivers then wore: a Flatten, a stamp raised to its level
    # or any tool that reads the ground under it sets the same heights in both.
    delta = sculpted_delta(cfg, grid, saved, influence, layer_old, delta)
    layer_new = world_layer(grid, nudges, old_elev + delta, sea_level, protected=kept)
    layer_new = np.zeros(old_elev.shape) if layer_new is None else layer_new
    moved_layer = layer_new != layer_old
    worn_delta = delta
    if moved_layer.any():
        # The saved ground's own rounding left in the measured edit is none.
        rest = delta - (layer_new - layer_old)
        worn_delta = np.where(moved_layer & (np.abs(rest) <= 1e-6), 0.0, rest)

    # 1. The edited ground, repaired as the last full rebuild repaired it.
    hyd_saved = saved.hyd
    from .edit_influence import _dilate
    # Deltas (world/delta_building.py) are built from the load of whole
    # basins. Those whose river runs through the edited basins (the water
    # footprint takes in every fan it touches) are taken out and built again
    # after the outlets are cut, as a full rebuild builds them, with new ones
    # at the mouths in those basins (:func:`build_again`); every other
    # stands as the last full rebuild built it.
    saved_fans = list(getattr(hyd_saved, "built_deltas", None) or [])
    fan = fan_cells(land.shape, saved_fans)
    from .coastal_forms import MAX_REACH_KM, lowstand_m
    reach = int(np.ceil(MAX_REACH_KM / (np.pi * float(grid.radius_km) / grid.h)))
    # The coast's own works (deltas, barriers, spits, reefs) are built again
    # only within a valley's reach of the ground the edit moves. An edit far
    # inland changes the sand its rivers bring them by some per cent, and a
    # whole rebuild lays them out again; a local one leaves them as the sea
    # built them, and with them the coast and every map's coastline
    # (docs/scientific-evidence/v1-38-local-rebuild-2026-11-19).
    coast_reach = _dilate(delta != 0, reach)
    edited = (_dilate(masks["water"], 1) & coast_reach).reshape(-1)
    fans_taken = [built for built in saved_fans
                  if edited[np.asarray([built["apex"], *built["cells"]], dtype=np.int64)].any()]
    fans_held = [built for built in saved_fans
                 if not any(built is taken for taken in fans_taken)]
    fan_held = fan_cells(land.shape, fans_held)
    edited = fan & ~fan_held & ~masks["water"]
    if edited.any():
        # A fan whose river's last land is in the edited basins is theirs.
        influence.widen(ctx.out_dir, grid, land, edited,
                        reason="the deltas built again at the edited basins' mouths")
        masks["water"] = masks["water"] | edited
    edited = None
    # Valleys the sea drowned (world/coastal_forms.py) are read off the
    # ground within their reach inland and the rivers that run into them.
    # Those within that reach of the ground the edit moves, in the edited
    # basins, are drowned again after the outlets are cut, as a full rebuild
    # drowns them (:func:`drowned_reach`, :func:`drown_again`); every other
    # stands as the last full rebuild left it. The load that refills a valley
    # from a catchment the edit changes beyond that reach is the next full
    # rebuild's to measure again.
    form = getattr(hyd_saved, "coastal_form_m", None)
    saved_form = (np.zeros(land.shape) if form is None
                  else np.asarray(form, dtype=np.float64))
    formed = saved_form != 0
    # Barriers, lagoons, spits, reefs and atoll islands the sea built
    # (world/coastal_deposits.py) are read off the coast and the sand the
    # rivers bring it, spread along it by the drift. When the edit's basins
    # reach the sea they are laid out again after the valleys are drowned
    # again, on the edited world and on the saved one, and the saved world
    # takes the difference (:func:`deposit_again`): the systems the edit
    # changes are built again whole, the densities it moves take its change,
    # and every other stands as the last full rebuild left it.
    deposit = getattr(hyd_saved, "coastal_deposit_m", None)
    deposited = (np.zeros(land.shape, dtype=bool) if deposit is None
                 else np.asarray(deposit, dtype=np.float64) != 0)

    # The outlets humid basins cut (world/basin_outlets.py) are read off the
    # water of whole basins. The lakes whose water or spill path the edited
    # ground reaches have theirs cut again after the repair, as a full
    # rebuild cuts them (:func:`reopened_outlets`); every other outlet stands
    # as the last full rebuild cut it. A lake the edit changes only by its
    # rain keeps its outlet until the next full rebuild.
    incision = getattr(hyd_saved, "outlet_incision_m", None)
    incision = (np.zeros(land.shape) if incision is None
                else np.asarray(incision, dtype=np.float64))
    incised = incision != 0
    saved_incision = incision
    # Of those, the cuts a full rebuild's second pass made on its final rain
    # (world/override.py), after it drowned its valleys and read its mouths:
    # those are read here on the ground before them too, and the second
    # pass's cuts are laid back afterwards. A world saved before they were
    # kept apart holds them all as the first pass's.
    late_incision = getattr(hyd_saved, "outlet_incision_late_m", None)
    late_incision = (np.zeros(land.shape) if late_incision is None
                     else np.asarray(late_incision, dtype=np.float64))
    first_incision = np.where(late_incision != 0, incision - late_incision, incision)
    late_incised = late_incision != 0

    def refuse_held_ground(moved_ground):
        if np.any(moved_ground[fan_held]):
            raise LocalUnavailable("the edit reshapes a delta the world built out into the sea "
                                   "outside the edited basins")

    # The sculpt itself first, before the erosion passes are paid for.
    refuse_held_ground(delta != 0)
    # Raised out of the sea after the repair, as the fans were.
    built_up = deposited & land
    from .built_islands import sealed_ground
    sealed = sealed_ground(grid, region_briefs, nudges)
    # The edit worn by the erosion passes inside its footprint, as a full
    # rebuild wears it, on the land the erosion of a full rebuild reads (the
    # built fans came after it).
    saved_before = np.asarray(hyd_saved.terrain_repair_before_m, dtype=np.float64)
    unworn = getattr(hyd_saved, "erosion_before_m", None)
    if unworn is None and int(cfg.erosion_passes or 0) > 0:
        raise LocalUnavailable("the saved ground does not hold the ground before erosion")
    unworn = saved_before if unworn is None else np.asarray(unworn, dtype=np.float64)
    stored = getattr(saved, "stored_overrides", None) or {}
    # A crater that keeps its lake is held as placed, as a full rebuild
    # holds it (world/craters.py): on the edited ground for the edited run,
    # and on the saved ground for the saved one, whose craters were held so.
    from .craters import hold_kept
    from .crisp_coasts import hold as hold_crisp_edges
    from .coast_lasso import hold as hold_coast_lassos
    from .edit_influence import coast_moved
    wear_protection = hold_crisp_edges(
        grid, nudges, unworn + worn_delta,
        hold_kept(grid, nudges, unworn + worn_delta, ctx.terrain_protection))
    stored_nudges = (list(stored.get("elevation_nudges", []))
                     + terrain_operations(stored.get("region_briefs", [])))
    saved_protection = hold_crisp_edges(
        grid, stored_nudges, unworn,
        hold_kept(grid, stored_nudges, unworn, ctx.terrain_protection))
    wear_protection = hold_coast_lassos(grid, nudges, unworn + worn_delta, wear_protection)
    saved_protection = hold_coast_lassos(grid, stored_nudges, unworn, saved_protection)
    # The land the full rebuild's erosion and repair read: before the fans
    # were built and before the sea drowned its valleys.
    read_land = (land & ~fan & ~built_up) | formed
    # A coast the edit moves (world/edit_influence.py lets it through when
    # no landmass, strait or sea is made or closed): the land the edited
    # world's ice, erosion and repair read is the saved land with the cells
    # the edit raises out of the sea or sinks under it, read on the ground
    # those passes read, as a full rebuild reads the land straight after
    # the sculpt (override.py). The saved world's own runs keep the saved
    # land. Sea floor under a delta or a barrier is left to the refusal below.
    saved_read_land = read_land
    hidden = fan | built_up

    def coast_after(ground_edit):
        near = _dilate(ground_edit != 0, 1) & ~hidden
        gained, lost = coast_moved(grid, unworn, ground_edit)
        if (gained & (unworn + ground_edit <= 0.0)).any() or (lost & (unworn <= 0.0)).any():
            # Water the edit cuts off from the sea becomes a hollow (a raise
            # closing a bay's mouth: sea_basins.land_mask), and a hollow it
            # opens floods: the whole body changes side, most of it far from
            # the stroke, and the lake it makes or drains is settled by a
            # whole rebuild. Cut at the edit's edge, the hollow lay open to
            # the sea (OceanBoundaryError in the erosion passes).
            raise LocalUnavailable("the edit closes water off from the sea or opens a hollow "
                                   "to it, and the lake that makes or drains is settled by a "
                                   "whole rebuild")
        return gained & near, lost & near

    gained, lost = coast_after(worn_delta)
    read_land = (saved_read_land | gained) & ~lost
    edited_land = (land | gained) & ~lost
    if np.any((unworn + worn_delta > 0.0) & (worn_delta != 0) & ~read_land):
        # A delta or a barrier stands on the sea floor it was built on.
        # Raised out of the sea, that floor is new coast under it, and the
        # coast is what the ocean's currents and the air are solved against:
        # only a full rebuild draws them again, as the analysis's own coast
        # refusal says (world/edit_influence.py).
        raise LocalUnavailable("the edit lifts the sea floor under a delta or a barrier above "
                               "the sea, and a new coast changes the ocean currents and the "
                               "air, which only a whole rebuild solves")
    # The last ice age wears the edit first, as a full rebuild's glaciers do.
    stage(0.07, Text("the last ice age and erosion wear the edit"))
    glacial = saved.glacial
    worn_delta, glacial, record_ice = glaciate_again(
        grid, cfg, saved.glacial, unworn, worn_delta, (land, edited_land),
        on_first_climate(saved.clim, getattr(hyd_saved, "first_climate", None)), masks["water"],
        tectonics=saved.tec, protection=(saved_protection, wear_protection),
        held=None if sealed is None else np.asarray(sealed, dtype=bool))
    if record_ice is not None and record_ice["cells_worn"]:
        step(f"  ice age: the edited ground worn again on {record_ice['cells_worn']} cells "
             f"(down by up to {record_ice['lowered_m']:,.0f} m)")
    if gained.any() or lost.any():
        # The coast as the ice left the edit.
        gained, lost = coast_after(worn_delta)
        read_land = (saved_read_land | gained) & ~lost
        edited_land = (land | gained) & ~lost
    before, record_wear, line_cut = wear(
        grid, cfg, unworn, worn_delta, saved_before, (saved_read_land, read_land),
        masks["water"],
        sealed=sealed, protection=(saved_protection, wear_protection),
        removals=(stored.get("feature_removals", []), feature_removals),
        saved_cut=getattr(hyd_saved, "line_valley_cut_m", None),
        crop=Crop.around(grid, masks["water"]))
    if moved_layer.any():
        # The strokes painted on finer maps, on the worn ground.
        before = before + (layer_new - layer_old)
    if record_wear is not None and record_wear["cells_worn"]:
        step(f"  erosion: the edited ground worn on {record_wear['cells_worn']} cells "
             f"(down by up to {record_wear['lowered_m']:,.0f} m)")
    # Then everything the passes moved with it: a river line's valley is cut
    # by them and is in no sculpt, and held ground keeps its saved heights
    # only if the edit's ground comes nowhere near it.
    # A delta held because it lies past a valley's reach of the edit keeps
    # its saved ground whatever the passes' arithmetic leaves on it.
    far_fans = fan_held & ~coast_reach
    if far_fans.any():
        before = np.where(far_fans, saved_before, before)
    refuse_held_ground(before != saved_before)
    # The air reads the worn edit, not the one-cell outlet channels the lake
    # passes below cut into it: the edited ground's window is solved beside
    # those passes, on the saved ground with the worn edit laid on it, and
    # taken at step 2 when the coast it was solved against is the coast they
    # leave (a delta or a barrier built again moves it).
    early_air = early_land = None
    if masks["climate"].any():
        early_land = np.array(edited_land, dtype=bool, copy=True)
        early_elev = (old_elev + (before - saved_before)).astype(np.float32).astype(np.float64)
        early_air = _beside(
            solve, grid, cfg, saved.clim, old_elev, early_elev, early_land, masks["climate"],
            old_land=None if np.array_equal(early_land, land) else land, ahead=saved_air,
            room=int(np.size(land)) * ROUTING_BYTES_PER_CELL)
        early_elev = None
    first_airs, ahead_sources = [], []

    def saved_sources_ahead():
        # The build waits here for the edit's air. The saved world's runoff
        # sources and the wander its channels take, which read nothing of the
        # edit, are drawn meanwhile for the last solve (world/local_sources.py).
        from .channel_wander import keep_fields
        from .local_sources import SavedSources
        air = saved.clim
        water = Hydrology(
            grid, cfg, old_elev, saved.land, air.precip_annual, air.temp_annual, climate=air,
            glaciation=saved.glacial, tectonics=saved.tec, sealed=sealed)
        if SavedSources.refuses(water):
            return
        if prior is not None:
            water.local_descent = (old_elev, prior[0])
        ahead_sources.append(SavedSources(water))
        keep_fields(grid, int(getattr(cfg, "seed", 0)))

    def first_air():
        # The saved climate and the first one the outlets and the mouths are
        # read on, both with the edit's own rain (:func:`carried_first_climate`).
        # On the saved rain a lake in the lee of a new ridge kept the outflow
        # it had without the ridge, several times what the full rebuild gives
        # it, and cut its outlet down until it was dry.
        if not first_airs:
            first = getattr(hyd_saved, "first_climate", None)
            air = saved.clim
            if early_air is not None:
                if not early_air.done():
                    saved_sources_ahead()
                    if mouths_beside_the_edit()[1]:
                        route_reference_ahead()
                try:
                    air = early_air.result()[0]
                except ValueError as exc:
                    raise LocalUnavailable(str(exc)) from exc
            first = carried_first_climate(first, saved.clim, air)
            first_airs[:] = [on_first_climate(air, first), first]
        return first_airs

    protected = np.zeros(land.shape, dtype=bool)
    if wear_protection is not None:
        protected |= wear_protection.mask
    if sealed is not None:
        # Built ground on the land the repair reads, as a full rebuild keeps it.
        protected |= np.asarray(sealed, dtype=bool) & read_land
    repaired, repair_delta, terrain_repair = repair(
        grid, cfg, before, read_land, protected=protected)

    # These shapes depend on the grid and author operations, not on the
    # successive ground/climate states settled below. Rasterise once; hand
    # each water solve independent arrays so it cannot alter the next one.
    removal_masks = hydrology_feature_masks(grid, feature_removals)
    requested_deltas = delta_requests(grid, region_briefs)
    from .read_cache import ReadCache
    # Only this rebuild owns these readings. Changed inputs miss by their
    # exact values; no lake ids, prior budgets or old spill decisions stand
    # in for the current solve. Bound retention on larger worlds.
    soil_readings = ReadCache(32 * 1024 * 1024, max_entries=4096)
    lake_readings = ReadCache(16 * 1024 * 1024, max_entries=4096)
    from .local_routing import ForestReadings
    annual_routing = ForestReadings(16 * 1024 * 1024)
    seasonal_routing = ForestReadings(32 * 1024 * 1024)
    drainage_routing = ForestReadings(16 * 1024 * 1024)

    def fresh_readings():
        return (ReadCache(32 * 1024 * 1024, max_entries=4096),
                ReadCache(16 * 1024 * 1024, max_entries=4096),
                ForestReadings(16 * 1024 * 1024), ForestReadings(32 * 1024 * 1024),
                ForestReadings(16 * 1024 * 1024))

    # Compare against the signed point, including changes from wear, ice
    # and cuts outside the painted stroke. Cropped solves own their halo.
    from .terrain_updates import SavedDrainage
    prior = getattr(saved, "water_readings", None)
    saved_drainage = SavedDrainage(grid, saved, drainage_routing) if prior is not None else None

    def hydrology(height, ground_land, climate, built, readings=None):
        # The water a full rebuild settles and routes (override.make_hydrology).
        # The rock's permeability is scaled by the shields of the continental
        # crust (Hydrology._substrate_permeability), which no edit moves, so a
        # coast a delta or a drowned valley moves does not change the water
        # on the far side of the planet.
        water = Hydrology(
            grid, cfg, height, ground_land, climate.precip_annual, climate.temp_annual,
            climate=climate, glaciation=glacial, tectonics=saved.tec, sealed=sealed,
            terrain_protection=wear_protection)
        water.delta_requests = [{**row, "mask": row["mask"].copy()}
                                for row in requested_deltas]
        if prior is not None:
            water.local_descent = (old_elev, prior[0])
        water.built_deltas = built
        water.estuary_mouths = estuaries
        water.course_memo = course_memo(ctx)
        (water.local_soil_readings, water.local_lake_readings, water.local_annual_routing,
         water.local_seasonal_routing, water.local_drainage_routing) = (
            readings or (soil_readings, lake_readings, annual_routing, seasonal_routing,
                         drainage_routing))
        configure_hydrology_feature_removals(grid, water, feature_removals,
                                            prepared=removal_masks)
        return water

    # Tide-dominated mouths left estuaries with no delta (world/delta_building.py):
    # the saved ones outside the edited water stand, the rebuilt mouths' join them.
    estuaries = [mouth for mouth in
                 ((saved.published or {}).get("delta_building") or {}).get("estuaries") or []
                 if not masks["water"].reshape(-1)[[int(mouth["apex"]), int(mouth["mouth"])]].any()]

    # The held cuts, laid on the ground this repair made and kept at the
    # archive's precision as world/basin_outlets.incise keeps it: the saved
    # ground minus the saved cut must give back the repaired ground exactly
    # (drainage_validation). Where the repaired ground is the saved one,
    # that is the saved cut to the byte.
    base = repaired.astype(np.float32).astype(np.float64)
    cut_ground = (base + incision).astype(np.float32).astype(np.float64)
    # The same with only the first pass's cuts: the ground the first pass,
    # the deltas and the sea's rise read, before the second pass cut.
    first_cut_ground = (base + first_incision).astype(np.float32).astype(np.float64)
    saved_repaired = saved_before + np.asarray(hyd_saved.terrain_repair_delta_m, dtype=np.float64)
    # The saved ground as its full rebuild read its mouths: with the first
    # pass's cuts and not the second's.
    saved_cut_ground = (saved_repaired + first_incision).astype(np.float32)
    first_clim_saved = on_first_climate(saved.clim, getattr(hyd_saved, "first_climate", None))
    references, reference_job, reference_sources = [], [], []

    def mouths_beside_the_edit():
        # Where the edited basins' rivers may end within reach of the edit,
        # and whether any of it is coast.
        mouths = (masks["water"] & coast_reach).reshape(-1)
        for built in fans_taken:
            mouths[int(built["apex"])] = True
        mouths = mouths.reshape(land.shape)
        return mouths, bool(fans_taken or (mouths & _dilate(~read_land, 1)).any())

    def mouths_routing(height, ground_land=None, climate=None, readings=None):
        # Read for its mouths and channels only (override.py routes the
        # same way): its rivers are not drawn. On the first climate, as a
        # full rebuild reads the mouths its deltas and drowned valleys are
        # made at before it solves the final one: on the final rain a river
        # carried another load, a fan taken out was not built again, and the
        # sea drowned the valley the full rebuild's fan holds.
        water = hydrology(height, read_land if ground_land is None else ground_land,
                          first_air()[0] if climate is None else climate, [],
                          readings=readings)
        water.draw_courses = False
        water.saved_sources = reference_sources[0] if reference_sources else None
        return water.run(erosion_passes=0)

    def route_reference_ahead():
        # The saved world's mouths (:func:`reference_routing`) read nothing
        # of the edit's air: they are routed while the build waits for it.
        # Their sources and readings then serve the edited ground's routing,
        # which draws again only what differs.
        from .local_sources import SavedSources
        ground = saved_cut_ground.astype(np.float64)
        water = hydrology(ground, saved_read_land, first_clim_saved, [])
        if not SavedSources.refuses(water):
            reference_sources.append(SavedSources(water))
        references.append(mouths_routing(ground, saved_read_land, first_clim_saved))

    changed = base != saved_repaired
    # The saved arms of the sea within reach of the ground moved so far are
    # drowned again below, so the outlet passes do not keep them; every other
    # stands as the sea left it.
    # Always count explicit edits and every changed routing height. Also
    # guard ground hidden by the repair (e.g. under a drowned valley), at
    # the same millimetre tolerance as take_moved_ground below. Comparing
    # the two raw erosion results bitwise reopened distant mouths over
    # micrometres of arithmetic noise even when routing read identical beds.
    moved = (delta != 0) | (np.abs(before - saved_before) > 1e-3) | changed
    still_formed = formed & ~drowned_reach(grid, formed, moved, masks["water"], reach)[1]
    held, within, crop = incised, None, None
    restored = np.zeros(land.shape, dtype=bool)
    outlets_record = None
    stage(0.2, Text("settling the lakes and their outlets"))
    if changed.any():
        # The first pass, on the first climate a full rebuild has
        # (:func:`first_climate`), read on the land the repair read.
        first_clim = first_air()[0]
        settled_last = []
        # The lakes these passes read are the edited basins' own: they are
        # settled on a crop of the world round them (world/local_crop.py),
        # not over the whole world, unless one of them reaches its edge and
        # that of a wider crop.
        crop = Crop.around(grid, masks["water"] | changed)
        crop_widened = crop_spent = False
        crop_reached = _dilate(masks["water"] | changed, 2)
        crop_readings = None if crop is None else fresh_readings()

        def crop_hydrology(ground, trial_land, trial_climate, fans):
            from .hydrology import shield_scale
            water = Hydrology(
                crop.grid, cfg, crop.cut(ground), crop.cut(trial_land),
                crop.cut(trial_climate.precip_annual), crop.cut(trial_climate.temp_annual),
                climate=crop.view(trial_climate), glaciation=crop.view(glacial),
                tectonics=crop.view(saved.tec),
                sealed=None if sealed is None else crop.cut(sealed),
                terrain_protection=crop.view(wear_protection))
            if getattr(saved.tec, "craton_field", None) is not None:
                water.shield_scale = shield_scale(saved.tec, trial_land)
            water.delta_requests = [{**row, "mask": crop.cut(row["mask"])}
                                    for row in requested_deltas]
            water.built_deltas = fans
            water.estuary_mouths = []
            (water.local_soil_readings, water.local_lake_readings, water.local_annual_routing,
             water.local_seasonal_routing, water.local_drainage_routing) = crop_readings
            configure_hydrology_feature_removals(
                crop.grid, water, feature_removals,
                prepared=tuple(None if mask is None else crop.cut(mask)
                               for mask in removal_masks))
            return water

        def settle_cropped(ground, trial_land, trial_climate, fans):
            # None: the lakes the edit reaches are settled over the world.
            nonlocal crop, crop_readings, crop_widened, crop_spent
            while crop is not None and not crop_spent:
                local = crop.deltas(fans)
                if local is None:
                    return None
                water = crop_hydrology(ground, trial_land, trial_climate, local)
                try:
                    settled = crop.settled(water.settle_lakes(), crop_reached)
                except OceanBoundaryError:
                    # The seam opens enclosed low ground to the sea.
                    settled = None
                if settled is not None:
                    return settled
                # What reached this edge once does so on every ground below.
                wider = None if crop_widened else crop.wider()
                if wider is None:
                    crop_spent = True
                else:
                    crop, crop_readings, crop_widened = wider, fresh_readings(), True
            return None

        def settle_first(ground):
            # The outlets' last search and the first outlet pass settle the
            # same ground (half a second at Quick): the water settled on the
            # last ground is handed back. Its readers only read it.
            if settled_last and np.array_equal(settled_last[0], ground):
                return settled_last[1]
            settled = settle_cropped(ground, read_land, first_clim, [])
            if settled is None:
                water = hydrology(ground, read_land, first_clim, [])
                water.saved_sources = reference_sources[0] if reference_sources else None
                settled = water.settle_lakes()
            settled_last[:] = [np.array(ground, copy=True), settled]
            return settled

        # A channel the sea drowned after it was cut stands as the sea left it.
        drowned_cut = incised & (fan_held | still_formed | deposited)
        held, within, _water = reopened_outlets(
            grid, changed, incised & ~drowned_cut,
            np.where(drowned_cut, cut_ground, repaired), first_cut_ground, settle_first)
        held = held | drowned_cut
        # The ground the outlet passes keep, as a full rebuild keeps it: the
        # repair's, the river lines the author drew and, here, the outlets
        # held as saved and the ground held as the sea left it.
        lines = removal_masks[1]
        outlet_protected = protected | held
        if lines is not None:
            outlet_protected |= np.asarray(lines, dtype=bool) & read_land
        graben = getattr(saved.tec, "rift_graben", None)
    # The held cuts as the first pass left them; the second pass's are laid
    # back after the sea's rise, below.
    repaired = np.where(held, first_cut_ground, repaired)
    incision = np.where(held, first_cut_ground - base, 0.0)
    if within is not None:
        first = incise_outlets(grid, cfg, repaired, read_land, settle_first,
                               protected=outlet_protected | still_formed, glacial=glacial,
                               graben=graben, within=within)
        repaired = first.elevation
        incision = incision + first.change_m
        # The first of a full rebuild's two passes; the second, on the
        # window's rain, follows the climate below. A saved
        # cut this pass opened and did not cut again, where the moved ground
        # does not meet it, is put back as it was cut, so its lake stays the
        # one the saved world drained (0.6 s of a whole-world settle at Quick).
        restored = incised & ~held & ~(first.change_m < 0.0) & ~_dilate(changed, 1)
        if restored.any():
            repaired = np.where(restored, first_cut_ground, repaired)
            incision = np.where(restored, first_cut_ground - base, incision)
        outlets_record = {"lakes_reached": first.report["lakes_considered"],
                          "reopened_cells": int((incised & ~held & ~restored).sum()),
                          "restored_cells": int(restored.sum()),
                          "held_cells": int(held.sum()), "first": first.report}
    # The deltas whose rivers run through the edited basins are built again
    # on the ground the outlets left, before any fan, with new ones at the
    # mouths there, as a full rebuild builds them (world/delta_building.py);
    # the water is routed on that ground once, as the full rebuild routes
    # the mouths its deltas and drowned valleys are read from.
    saved_land, land = land, edited_land
    built_deltas, fans_now, fans_record = saved_fans, fan, None
    delta_published = (saved.published or {}).get("delta_building")
    ground = np.where(fan_held, old_elev, repaired)
    ground_land = read_land | fan_held
    mouths, at_the_coast = mouths_beside_the_edit()
    routed = None

    def route_reference_beside():
        # The reference reads nothing the edited routing writes, so it is
        # routed beside it, with readings of its own: a reading is taken
        # back only for the exact inputs it was made from, and gives the
        # sums the full solve gives, so neither routing depends on the other.
        if not references and not reference_job:
            reference_job.append(_beside(
                mouths_routing, saved_cut_ground.astype(np.float64), saved_read_land,
                first_clim_saved, readings=fresh_readings(),
                room=int(np.size(saved_read_land)) * ROUTING_BYTES_PER_CELL))

    def reference_routing():
        # The same mouths on the saved ground before its fans, on the same
        # climate: what the edit changed of them. Routed once, for the deltas
        # and the coastal deposits.
        if not references:
            if reference_job:
                references.append(reference_job.pop().result())
            else:
                references.append(mouths_routing(saved_cut_ground.astype(np.float64),
                                                 saved_read_land, first_clim_saved))
        return references[0]

    stage(0.55, Text("routing the rivers to the deltas at their mouths"))
    if at_the_coast:
        route_reference_beside()
        routed = mouths_routing(repaired)
        rebuilt = build_again(grid, routed, repaired, read_land, fans_held, mouths,
                              reference=reference_routing(), taken=fans_taken,
                              blocked=protected)
        new_fans = rebuilt["fans"]
        estuaries.extend(rebuilt["estuaries"])
        if fans_taken or new_fans:
            built_deltas = sorted(fans_held + new_fans, key=lambda f: -float(f["drainage_km2"]))
            fans_now = fan_cells(land.shape, built_deltas)
            ground = np.where(fan_held, old_elev, rebuilt["elevation"])
            ground_land = rebuilt["land"] | fan_held
            grown = _dilate(fans_now & ~fan, 1) & ~masks["water"]
            if grown.any():
                # Its arms reach the sea as basins of their own, as the
                # analysis takes in a saved fan's (world/edit_influence.py).
                influence.widen(ctx.out_dir, grid, land, grown,
                                reason="the deltas built again at the edited basins' mouths")
                # Already in the ground footprint, they are taken into the
                # water's too: the fan is the edit's ground.
                masks["water"] = masks["water"] | grown
                if influence.report["share_of_land"] >= LOCAL_LAND_SHARE:
                    raise LocalUnavailable(
                        "the deltas built again take its reach to "
                        f"{influence.report['share_of_land']:.0%} of the land")
            area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), land.shape)
            delta_published = deltas_report(
                delta_published or rebuilt["report"], built_deltas, fans_taken,
                rebuilt["requests"], float(area[read_land].sum()))
            fans_record = {"taken_out": len(fans_taken), "built": len(new_fans),
                           "held": len(fans_held),
                           "cells_changed": int((fans_now != fan).sum())}
            step(f"  deltas: {len(fans_taken)} in the edited basins taken out and "
                 f"{len(new_fans)} built at their mouths; every other stands as it was built")
            # The coast a fan changed is moved ground for the drowned valleys.
            moved = moved | (fans_now != fan)
    stage(0.8, Text("drowning again the valleys the sea reaches"))
    # The sea's rise drowns again the valleys within reach of the ground the
    # edit moved, the outlets cut again and the fans built again included,
    # on the ground before it, as a full rebuild drowns them before its
    # final climate (world/coastal_forms.py).
    moved |= repaired.astype(np.float32) != saved_cut_ground
    region, taken = drowned_reach(grid, formed, moved, masks["water"], reach)
    taken |= formed & ~still_formed
    region |= taken
    if (moved & formed & ~taken).any():
        # Held as the sea left it, a valley must stand on the ground it
        # drowned: one outside the edited basins cannot be drowned again.
        raise LocalUnavailable("the edit moves ground under a valley the sea drowned "
                               "outside the edited basins")
    from .coastal_deposits import FIELDS as DEPOSIT_FIELDS
    deposit_fields = {name: getattr(hyd_saved, name) for name in DEPOSIT_FIELDS
                      if getattr(hyd_saved, name, None) is not None}

    def lays_deposits(ground_land):
        """Whether the edit's sand or coast reaches the sea's own works."""
        return (len(deposit_fields) == len(DEPOSIT_FIELDS)
                and bool((_dilate(masks["water"] & coast_reach, 1) & ~ground_land).any()))

    # The saved coast as its full rebuild laid it out: before the second
    # outlet pass, whose cuts no sea-made ground holds.
    saved_change = (np.zeros(land.shape) if deposit is None
                    else np.asarray(deposit, dtype=np.float64))
    saved_protected = np.asarray(hyd_saved.terrain_repair_protected, dtype=bool)
    saved_coast = old_elev - saved_change - late_incision
    saved_rise = []

    def drown_saved():
        return drown_again(
            cfg, grid, reference_routing(), saved_coast - saved_form, saved_read_land | fan,
            old_elev, saved_form, region, taken, blocked=saved_protected,
            built_deltas=saved_fans, glacial_intensity=getattr(glacial, "intensity", None))

    forms_record = forms_published = None
    coast = _dilate(~ground_land, reach + 1)
    if lowstand_m(cfg) > 0.0 and (taken.any() or (region & coast).any()):
        arms = routed
        if arms is None and crop is not None and not lays_deposits(land):
            # Only the rivers that meet the edited reach are read here: those
            # of its own basins, routed on the crop. The coastal deposits
            # read the sand of every river along the coast.
            water = crop_hydrology(repaired, read_land, first_air()[0], [])
            water.draw_courses = False
            try:
                arms = crop.routed(water.settle_water(), region)
            except OceanBoundaryError:
                # The crop's seam opens enclosed low ground to the sea.
                arms = None
            water = None
        if arms is None:
            arms = routed = mouths_routing(repaired)
        if lays_deposits(land):
            # The deposits below read the saved coast drowned the same way.
            saved_rise.append(_beside(drown_saved, room=int(np.size(land))
                                      * ROUTING_BYTES_PER_CELL))
        again = drown_again(cfg, grid, arms, ground, ground_land, old_elev, saved_form,
                            region, taken, blocked=protected, built_deltas=built_deltas,
                            glacial_intensity=getattr(glacial, "intensity", None))
        new_form = again["change_m"]
        ground, land = again["elevation"], again["land"] | built_up
        if np.array_equal(land, saved_land):
            land = saved_land
        from .analysis import label_components
        report = again["report"] or {}
        forms_published = forms_report(
            (saved.published or {}).get("coastal_forms"), again["report"], region, new_form,
            ground, again["land"], grid.cell_area_km2,
            len(label_components(grid, again["land"])[1]))
        forms_record = {"cells_taken_out": int(taken.sum()),
                        "valleys_drowned_again": int(report.get("rias", 0)),
                        "funnels_opened_again": int(report.get("estuaries", 0)),
                        "cells_drowned": int((new_form != 0)[region].sum()),
                        "cells_held": int((formed & ~taken).sum())}
        step(f"  drowned coasts: {forms_record['valleys_drowned_again']} river valleys and "
             f"{forms_record['funnels_opened_again']} tidal estuaries within reach of the edit "
             "drowned again; every other stands as the sea left it")
        formed = new_form != 0
        form = new_form if formed.any() else None
    else:
        ground = np.where(formed, old_elev, ground)
        forms_published = (saved.published or {}).get("coastal_forms")
        if fans_now is not fan:
            land = (edited_land & ~fan) | fans_now
            if np.array_equal(land, saved_land):
                land = saved_land
    # The barriers, lagoons, spits and reefs are laid out again on the coast
    # the sea's rise left, where the edit's sand and coast reach them, as a
    # full rebuild lays them out before its final climate (:func:`deposit_again`).
    deposits_record = None
    deposits_published = (saved.published or {}).get("coastal_deposits")
    held_deposits = deposited
    laid = None

    def take_deposits(result):
        # The fields laid out again, and the sea's ground along the coast the
        # edit's sand reaches taken into the footprint.
        nonlocal deposit_fields, deposits_published, deposits_record
        deposit_fields = result["fields"]
        changed = result["changed"]
        grown = changed & ~masks["water"]
        if grown.any():
            influence.widen(ctx.out_dir, grid, land, grown,
                            reason="the barriers, lagoons, spits and reefs the edit's sand "
                                   "and coast reach, laid out again")
            masks["water"] = masks["water"] | grown
            if influence.report["share_of_land"] >= LOCAL_LAND_SHARE:
                raise LocalUnavailable(
                    "the barriers, spits and reefs laid out again take its reach to "
                    f"{influence.report['share_of_land']:.0%} of the land")
        deposits_published = deposits_report(grid, (saved.published or {}).get(
            "coastal_deposits"), result, deposit_edited.land)
        deposits_record = {"cells_built_again": int(result["systems"].sum()),
                           "cells_changed": int(changed.sum()),
                           "cells_held": int((deposited & ~result["systems"]).sum())}
    if lays_deposits(land):
        from .built_islands import built_mask
        if routed is None:
            routed = mouths_routing(repaired)
        # The mouths whose load stays in the valley the sea drowned. The saved
        # report lists only the largest; the valleys in the edited reach are
        # drowned on the saved ground too, the same way as on the edited one
        # (:func:`drown_again`), so both runs hold the same rivers' sand back
        # there and differ only by the edit.
        sinks = [row for row in ((saved.published or {}).get("coastal_forms") or {})
                 .get("ria_mouths") or [] if isinstance(row, Mapping)]
        reference_coast = SimpleNamespace(elev=saved_coast,
                                          land=saved_land & ~built_up, drowned=saved_form != 0)
        saved_sinks = [int(row["mouth"]) for row in sinks if isinstance(row.get("mouth"), int)]
        edited_sinks = saved_sinks
        if forms_record is not None:
            flat = region.reshape(-1)
            outside_sinks = [int(row["mouth"]) for row in sinks
                             if isinstance(row.get("mouth"), int)
                             and not any(isinstance(row.get(key), int)
                                         and 0 <= row[key] < flat.size and bool(flat[row[key]])
                                         for key in ("last_land", "mouth"))]
            drowned_saved = saved_rise.pop().result() if saved_rise else drown_saved()
            reference_coast = SimpleNamespace(
                elev=np.where(deposited, saved_coast, drowned_saved["elevation"]),
                land=drowned_saved["land"], drowned=drowned_saved["change_m"] != 0)
            saved_sinks = outside_sinks + list(drowned_saved["ria_mouths"])
            edited_sinks = outside_sinks + list(again["ria_mouths"])
            drowned_saved = None
        stored_nudges = (list(stored.get("elevation_nudges", []))
                         + terrain_operations(stored.get("region_briefs", [])))
        before_land = land & ~built_up
        deposit_saved = SimpleNamespace(change=saved_change, fields=deposit_fields,
                                        elev=old_elev, land=saved_land)
        deposit_edited = SimpleNamespace(
            hydro=routed, land=before_land, blocked=protected,
            elev=np.where(fan_held, old_elev, ground).astype(np.float32).astype(np.float64),
            built_deltas=built_deltas, drowned=formed, sinks=edited_sinks,
            walls=built_mask(grid, nudges), climate=saved.clim)
        deposit_extras = {"hotspots": getattr(saved.tec, "hotspots", None),
                          "wear_m": getattr(saved.tec, "coastal_wear_m", None)}
        laid = deposit_again(
            cfg, grid, deposit_saved, deposit_edited,
            SimpleNamespace(hydro=reference_routing(), elev=reference_coast.elev,
                            land=reference_coast.land, blocked=saved_protected,
                            built_deltas=saved_fans, drowned=reference_coast.drowned,
                            sinks=saved_sinks, walls=built_mask(grid, stored_nudges),
                            climate=saved.clim),
            **deposit_extras)
        if laid is not None:
            ground, land = laid["elevation"], laid["land"]
            if np.array_equal(land, saved_land):
                land = saved_land
            deposit = laid["change_m"]
            deposited = (np.zeros(land.shape, dtype=bool) if deposit is None
                         else np.asarray(deposit) != 0)
            # The ground under them is the edited ground, and the systems held
            # stand at their saved heights in it already.
            held_deposits = np.zeros_like(deposited)
            take_deposits(laid)
    routed = None
    references.clear()
    reference_sources.clear()
    # At the archive's precision, as a full rebuild routes its final ground.
    elev = np.where(fan_held | held_deposits, old_elev, ground).astype(np.float32).astype(
        np.float64)
    # The second pass's held cuts laid back on the ground the sea left, as a
    # full rebuild cuts them after its valleys are drowned; not where the sea
    # now holds the ground, which its second pass leaves uncut.
    late_held = ((held | restored) & late_incised & land
                 & ~formed & ~fan_cells(land.shape, built_deltas) & ~deposited)
    late_cut = np.zeros(land.shape)
    if late_held.any():
        elev = np.where(late_held, cut_ground, elev)
        late_cut = np.where(late_held, (cut_ground - base) - incision, 0.0)
        incision = np.where(late_held, cut_ground - base, incision)

    def take_moved_ground(what):
        # Ground the edit moved past its basins: the repair breaching a
        # neighbouring basin's rim, a valley drowned again opening at a mouth
        # beside them. It is the edit's ground, so the footprint takes it in.
        moved = ~masks["water"] & (np.abs(elev - (old_elev + delta)) > 1e-3)
        if not moved.any():
            return
        influence.widen(ctx.out_dir, grid, land, moved, reason=f"{what} beside the edit's basins")
        masks["water"] = masks["water"] | moved
        share = influence.report["share_of_land"]
        step(f"  {what} moved {int(moved.sum())} cells beside the edit's basins; the area "
             f"solved again takes them in")
        if share >= LOCAL_LAND_SHARE:
            raise LocalUnavailable(f"{what} take its reach to {share:.0%} of the land")

    take_moved_ground("the drainage repair, the lake outlets cut again, the deltas built "
                      "again or the valleys drowned again")

    # Local edits bypass the initial terrain preview. Show the worn and
    # repaired ground now, before the later biome frame replaces it. The
    # emitter takes its own snapshot and never publishes an editable world.
    if getattr(ctx, "emit_preview", None):
        ctx.emit_preview("relief", grid=grid, elevation=elev, land=land)

    # 2. The climate, solved again in a window around the edit.
    clim = saved.clim
    record: Dict[str, Any] = {"climate": None}
    first_record = first_air()[1]
    if masks["climate"].any():
        step("climate: the air around the edit, solved again inside the saved world",
             phase="climate")
        try:
            if early_air is not None and np.array_equal(early_land, land):
                from .local_climate import report as report_climate
                clim, record["climate"] = early_air.result()
                report_climate(step, record["climate"])
            else:
                clim, record["climate"] = solve(
                    grid, cfg, clim, old_elev, elev, land, masks["climate"], step=step,
                    old_land=None if land is saved_land else saved_land, ahead=saved_air)
        except ValueError as exc:
            raise LocalUnavailable(str(exc)) from exc
        early_air = None
        saved_air = None
    else:
        clim = copy.copy(clim)
    # The climate and the ice at the archive's precision, as a full rebuild
    # rounds them before its final water (override.py): the ice the edit
    # wore again is float64 here and float32 when the next local rebuild
    # reads it back, and the rock's permeability read off it moved in the
    # seventh figure, with the runoff and rivers of this edit's area, so
    # the next edit elsewhere drew this one's plates again.
    round_ground(grid, clim, glacial)
    if laid is not None:
        if record["climate"] is not None:
            # The waves and the reefs' warmth read on the window's own air,
            # as a full rebuild reads them on its own first climate; the
            # systems built before it stand.
            deposit_edited.climate = clim
            laid = deposit_again(cfg, grid, deposit_saved, deposit_edited,
                                 laid["reference_run"], systems_from=laid, **deposit_extras)
            take_deposits(laid)
        step(f"  coastal deposits: laid out again on {deposits_record['cells_changed']} cells "
             f"the edit's sand, coast and air reach ({deposits_record['cells_built_again']} "
             "built again); every other stands as the sea built it")
        laid = deposit_edited = deposit_saved = None

    # On a whole-grid trial the late cuts change slopes, but leave the
    # source climate, ice and land alone, as in override._simulate_water.
    from .hydrology import SourceMemo
    final_sources = SourceMemo()

    def final_water(height):
        water = hydrology(height, land, clim, built_deltas)
        water.source_memo = final_sources
        water.saved_sources = ahead_sources[0] if ahead_sources else None
        if saved_drainage is not None:
            water.local_drainage_routing = saved_drainage
        return water

    # The late outlet test needs the same lakes as the final routing.
    # Take the depression inventory first so the retained lake records have
    # their basin ids. A cut invalidates this solve, even a one-cell cut.
    settled = None

    def settle_final(height):
        nonlocal settled
        # A reopened late channel usually cuts again. In that case none
        # of a world solve here would survive to the river pass. Try the
        # edited basins on the final rain first, including their deltas.
        # Otherwise keep the usual single solve for both outlets and rivers.
        if (crop is not None and (within & late_incised & ~late_held).any()
                and not (within & ~crop_reached).any()):
            trial = settle_cropped(height, land, clim, built_deltas)
            if trial is not None:
                return trial
        settled = final_water(height)
        settled.fill_depressions()
        return settled.settle_lakes()

    if within is not None:
        # The second outlet pass a full rebuild makes, on its final rain
        # (world/override.py), made here on the window's: a lake the edit's
        # basins fill past their rim only on that rain spills and cuts as it
        # does there. Lakes an earlier pass cut, and the ground the sea, the
        # deltas and the repair hold, are not cut. The climate is not solved
        # again for these channels, as a full rebuild does not solve it.
        late_protected = outlet_protected | still_formed | fan_cells(land.shape, built_deltas)
        for change in (form, deposit):
            if change is not None:
                late_protected |= np.asarray(change) != 0
        late = incise_outlets(
            grid, cfg, elev, land,
            settle_final,
            protected=late_protected, glacial=glacial, graben=graben,
            already_cut=incision < 0.0, within=within)
        outlets_record["after_climate"] = late.report
        outlets_record["lakes_reached"] += late.report["lakes_considered"]
        if late.report["cut_cells"]:
            settled = None
            elev = np.where(late.change_m < 0.0, late.elevation, elev).astype(
                np.float32).astype(np.float64)
            incision = incision + late.change_m
            late_cut = late_cut + late.change_m
            take_moved_ground("the lake outlets cut on the window's rain")
        late = None
        outlets_record["cut_again"] = sum(
            outlets_record[name]["outcomes"].get("applied", 0) for name in ("first", "after_climate"))
        step(f"  lake outlets: {outlets_record['lakes_reached']} lakes the edit reaches "
             f"settled again, {outlets_record['cut_again']} cutting their outlets; every other "
             "outlet stands as it was cut")

    # 3. Water, routed again on the edited ground without erosion.
    step("hydrology: routing the edited ground and its rain, without erosion",
         phase="hydrology")
    if settled is None:
        hyd = final_water(elev).run(erosion_passes=0)
    else:
        hyd = settled
        hyd.trace_rivers()
    if prior is not None:
        del hyd.local_descent
    # Reuse belongs to the outlet passes, not the published hydrology or
    # its checkpoint. Release it before the remaining ground stages peak.
    del hyd.source_memo, final_sources, hyd.saved_sources
    ahead_sources.clear()
    del hyd.local_soil_readings, hyd.local_lake_readings
    del hyd.local_annual_routing, hyd.local_seasonal_routing, hyd.local_drainage_routing
    soil_readings.clear()
    lake_readings.clear()
    annual_routing.clear()
    seasonal_routing.clear()
    drainage_routing.clear()
    if getattr(hyd_saved, "erosion_flow_model_version", None) is not None:
        hyd.erosion_flow_model_version = hyd_saved.erosion_flow_model_version
    hyd.terrain_repair_model_version = DRAINAGE_REPAIR_VERSION
    hyd.terrain_repair_delta_m = repair_delta
    hyd.terrain_repair_before_m = before.astype(np.float32)
    hyd.terrain_repair_protected = protected
    hyd.tides = hyd_saved.tides
    if form is not None:
        hyd.coastal_form_m = form
    hyd.outlet_incision_m = incision
    hyd.outlet_incision_late_m = late_cut
    if deposit is not None:
        hyd.coastal_deposit_m = deposit
    for name, values in deposit_fields.items():
        setattr(hyd, name, values)
    if land is not saved_land:
        # The barriers, spits and reefs the drift lays out are the sea's: sea
        # a drowned valley no longer covers carries none.
        dried = land & ~saved_land
        for name in ("barrier_density", "spit_density", "reef_kind", "reef_density",
                     "cay_density"):
            values = getattr(hyd, name, None)
            if values is not None and np.asarray(values)[dried].any():
                values = np.asarray(values)
                setattr(hyd, name, np.where(dried, 0, values).astype(values.dtype))
    if getattr(hyd_saved, "first_climate", None) is not None:
        # The climate the next local rebuild's first outlet pass settles on.
        hyd.first_climate = first_record
    if record_wear is not None:
        # The ground the next local rebuild wears its edit from.
        hyd.erosion_before_m = (unworn + worn_delta).astype(np.float32)
    if line_cut is not None:
        # The river lines' valleys, with the one a line the edit adds cut.
        hyd.line_valley_cut_m = line_cut
    feature_edit_report = {
        "hydrology": apply_hydrology_feature_removals(grid, hyd, feature_removals),
        "ecology": [],
    }
    terrain_repair.update(reach_elevation_report(elev, hyd.river_reaches))
    # A river the edit turned into another channel runs where the footprint
    # did not reach: its old and new courses join it, so the ground's held
    # readings and the peoples beside them are read again.
    # The resumed terrain already holds these arrays. Reading the archive
    # again inflated both whole-world fields for a second copy of them.
    # The held channels are kept flat (one entry per cell); read them on the
    # grid, and fall back to the archive when the held copy does not fit.
    saved_receiver = np.asarray(hyd_saved.channel_downstream)
    saved_lakes = np.asarray(hyd_saved.lake_id)
    if saved_receiver.size == land.size and saved_lakes.size == land.size:
        saved_receiver = saved_receiver.reshape(land.shape)
        saved_lakes = saved_lakes.reshape(land.shape)
    else:
        saved_receiver, saved_lakes = _saved_routing(ctx.out_dir, land.shape)
    reaches = (getattr(hyd_saved, "river_reaches", None), hyd.river_reaches)
    widened = influence.widen(ctx.out_dir, grid, land, captured_courses(
        saved_receiver, hyd.channel_downstream, (saved_lakes, hyd.lake_id), reaches))
    # A cell's slope is read across its neighbours, and with it the rock's
    # permeability and the runoff off the cell: beside ground the edit moved,
    # a cell outside the basins reads a new slope, and its runoff runs on
    # down its channel. Those courses join the footprint too.
    moved = elev != old_elev
    beside = _dilate(moved, 1) & ~influence.masks["ground"]
    sloped = np.zeros(land.shape, dtype=bool)
    if beside.any():
        sloped = influence.widen(
            ctx.out_dir, grid, land,
            courses_from(beside, saved_receiver, hyd.channel_downstream,
                         (saved_lakes, hyd.lake_id), reaches),
            reason="the cells beside the moved ground, whose slope reads it, and their courses")
    if widened.any() or sloped.any():
        share = influence.report["share_of_land"]
        # Worded as the review and the finish word the area.
        reach = local_share_text(influence.report.get("share_of_world", share))
        if widened.any():
            step(f"  a river the edit turns runs through {int(widened.sum())} more cells; the "
                 f"area solved again is now {reach} of the world")
        if sloped.any():
            step(f"  {int(sloped.sum())} more cells read their slope off the moved ground or "
                 f"carry their runoff; the area solved again is now {reach} of the world")
        if share >= LOCAL_LAND_SHARE:
            raise LocalUnavailable(
                f"a river the edit turns takes its reach to {share:.0%} of the land"
                if widened.any() else
                f"the ground beside the edit takes its reach to {share:.0%} of the land")
    published = saved.published or {}
    coupling = coupling_report(
        grid, (published.get("climate_coupling") or {}).get("terrain_change") or {},
        elev, land, clim, recomputed=True)
    coupling["terrain_repair"] = terrain_repair
    # The last full rebuild's outlet passes, and what this rebuild cut again.
    saved_repair = (published.get("climate_coupling") or {}).get("terrain_repair") or {}
    for key in ("outlet_incision", "outlet_incision_after_climate"):
        if saved_repair.get(key) is not None:
            terrain_repair[key] = saved_repair[key]
    if outlets_record is not None:
        terrain_repair["outlet_incision_local"] = outlets_record

    record.update({
        "decision": influence.report.get("decision"),
        "share_of_land": influence.report.get("share_of_land"),
        "share_of_world": influence.report.get("share_of_world"),
        "components": {key: {name: value for name, value in row.items() if name != "places"}
                       for key, row in (influence.report.get("components") or {}).items()},
        "erosion": record_wear,
        "water_routed": ("whole world; the erosion passes worn inside the water footprint"
                         if record_wear is not None else "whole world, no erosion"),
        "ground_read": "whole world; natural regions, ridges, crop cradles and aquifers held",
        "coastal_forms": forms_record,
        "coastal_deposits": deposits_record,
        "deltas": fans_record,
        "lake_outlets": (None if outlets_record is None else {
            key: outlets_record[key]
            for key in ("lakes_reached", "cut_again", "reopened_cells", "held_cells")}),
    })
    terrain = _finish_ground(ctx, SimpleNamespace(
        saved_winds=(getattr(saved, "dunes", None) or {}).get("_wander"),
        tec=saved.tec, clim=clim, glacial=glacial, hyd=hyd, elev=elev, land=land,
        region_briefs=region_briefs, nudges=nudges, terrain_import=None,
        feature_removals=feature_removals, feature_edit_report=feature_edit_report,
        climate_zone_report=published.get("climate_zones"),
        sand_air_report=(published.get("desert_ground") or {}).get("air"),
        climate_coupling=coupling,
        coastal_erosion_report=published.get("coastal_erosion"),
        delta_report=_with_estuaries(delta_published, estuaries),
        coastal_forms_report=forms_published,
        coastal_deposits_report=deposits_published,
        aquifer_storage_scale_mm=(published.get("aquifers") or {}).get("storage_scale_mm"),
        frame_record=saved.frame_record, seam_shift=saved.seam_shift,
        **held_ground(ctx.out_dir, published, masks["ground"], moved)))
    record["seconds"] = round(time.perf_counter() - started, 2)
    history = list((published.get("local_rebuild") or {}).get("solves") or [])
    history.append(record)
    terrain.published["local_rebuild"] = {
        "schema_version": 1,
        "statement": ("Parts of this world were rebuilt locally after an edit: the climate "
                      "inside each window was solved again with the saved world held at its "
                      "edge; everything outside it is the last full rebuild's. The next full "
                      "rebuild solves the whole planet again."),
        "solves": history[-32:],
    }
    if record["climate"] is not None:
        provenance = dict(getattr(clim, "moisture_provenance", None) or {})
        provenance["local_solves"] = [row["climate"] for row in history[-32:]
                                      if row.get("climate")]
        clim.moisture_provenance = provenance
        from .moisture import write_moisture_provenance
        terrain.published["moisture_provenance"] = write_moisture_provenance(ctx.out_dir, clim)
    return terrain
