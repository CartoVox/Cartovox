"""Region maps on screen: views, tiles, readings and overlays (R2 and the
viewer half of R5, docs/region-worlds.md).

A built region map (world/region_generation.py) keeps each nested step's
fields in tiles on one Lambert azimuthal equal-area plane. The continent
viewer (web/continent-maps.js) draws a region the way it draws a continent,
from the routes this module answers:

* **One frame, every step a level of detail.** The viewer's frame is the
  finest step's. A tile is drawn from the coarsest step whose cells are no
  larger than the tile's pixels, read only over the tile's window
  (``level_fields``), so a 16,384-cell Ultra region opens as fast as a
  Standard one and nothing reads the whole finest frame.
* **Views.** Every continent view (world/continent_views.py ``VIEWS``):
  relief (in the Satellite look too), temperature and rainfall (the year or
  a season), Köppen, bedrock, rock types and plates, and since phase R3 the
  surface and life (world/region_surface.py): natural colour, biomes,
  vegetation types, soils, fertility, aridity, glacial legacy, resources,
  karst, volcanic ground, farming and the seismic and tsunami hazards,
  coloured by the continent views' own rules. A procedural step's climate
  and surface are read from the finest simulated step with its own ground,
  as ``level_fields`` reads them. The hazards' belts are hundreds of km
  wide: they are measured once on the first step's whole frame and read
  from it at every zoom.
* **Readings.** One fine cell: its height, climate, rock, Köppen class,
  biome, soil and the rest of its surface, whether that detail is simulated
  or procedural, and the world cell it lies in.
* **Overlays.** The region's own rivers, traced on its fine ground, and the
  world's realm borders near it.
* **High and Ultra over the level open.** Where a finer level is built
  (whole, or only where the author looked: Finer detail here,
  world/region_generation.py ``plan_window``) and current, the tiles of
  the level open are drawn from it once zoomed in past the open level's
  cells, coloured on the open level's key; elsewhere the open level's own
  cells are drawn (:func:`finer`). Where a finer level simulates finer
  cells than the open one (a large region), the catalogue views are worked
  out on them there too (:func:`step_parts`).

Nothing here changes the region. A drawn tile is kept in memory and in a
size-capped cache beside the region.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np

from . import continent_views as cv
from . import region_maps as rm

#: Bumped when a region view's drawing changes. 3: lakes traced from their
#: water's level (continent_views.lake_sign). 4: a finer level is blended
#: into the level below over FINER_BLEND_CELLS where its built tiles end.
#: 5: the catalogue views computed tile by tile on a finer simulated step
#: once zoomed in past the first step (step_parts). 6: and on a finer
#: level's finer simulated step where it is built. 7: a procedural step's
#: classes read between the simulated cells' centres over its own ground,
#: its other measures smoothly (region_surface._read_between, level_fields).
#: 8: a procedural step's classes read by the climate between the simulated
#: cells as well as their weights (region_surface._climate_cost).
#: 9: finer-level edges blend continuously between cells.
#: 10: planar traced shores, independent of the height used for shading.
#: 11: States and Counties filled from the world's divisions (they read all
#: undivided before: world/field_source.py RegionFieldSource).
#: 12: the Shaded atlas's close-zoom relief without Voronoi facets.
VERSION = 12
TILE_SIZE = cv.TILE_SIZE
#: The deepest level shows a finest cell this many pixels across; below the
#: finest cell, the coast's vectors keep the edge crisp.
MAX_PIXELS_PER_CELL = 4.0
#: Levels past the deepest a Retina screen asks for at the deepest zoom
#: (continent_views.SCREEN_LEVELS).
SCREEN_LEVELS = cv.SCREEN_LEVELS
#: Step cells read round a tile's window, for the bilinear samples and the
#: hill shading at its edge. The shore's three-cell Gaussian reach plus
#: interpolation and subcell wandering must fit inside every read window.
HALO_CELLS = 5

_LOCK = threading.RLock()
_PLANS: "OrderedDict[tuple, tuple]" = OrderedDict()
_TILES: "OrderedDict[tuple, bytes]" = OrderedDict()
_TILE_BYTES = 96 * 1024 ** 2
_PLAN_COUNT = 8


# ---------------------------------------------------------------------------
# The built level
# ---------------------------------------------------------------------------

def _built(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    from .region_generation import shown_record
    # While an update is under way, the level as it was built with the
    # tiles the update has finished (region_generation.shown_record).
    record = shown_record(world_dir, rid, level)
    if record is None:
        raise FileNotFoundError("This region map has not been built at that level yet")
    return record


def _plan(world_dir: str, rid: str, level: str) -> tuple:
    """The level's plan (its steps on the plane) and build record, kept until
    the build changes."""
    from .region_generation import build_path, view_path
    world_dir = os.path.realpath(world_dir)
    if level not in rm.DETAIL_LEVELS:
        raise ValueError("A detail level is standard, high or ultra")
    try:
        stamp = os.stat(build_path(world_dir, rid, level)).st_mtime_ns
    except OSError:
        raise FileNotFoundError("This region map has not been built at that level yet") from None
    try:
        stamp = (stamp, os.stat(view_path(world_dir, rid, level)).st_mtime_ns)
    except OSError:
        pass
    key = (world_dir, rid, level)
    with _LOCK:
        held = _PLANS.get(key)
        if held and held[0] == stamp:
            _PLANS.move_to_end(key)
            return held[1], held[2]
    record = _built(world_dir, rid, level)
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    plan["spec"] = spec
    with _LOCK:
        _PLANS[key] = (stamp, plan, record)
        while len(_PLANS) > _PLAN_COUNT:
            _PLANS.popitem(last=False)
    return plan, record


def revision(world_dir: str, rid: str, level: str) -> str:
    """Changes whenever a tile, the world or the drawing rules change."""
    _plan_, record = _plan(world_dir, rid, level)
    tiles = [[t.get("id"), t.get("digest"), t.get("water_digest"), t.get("surface_digest")]
             for s in record.get("steps") or [] for t in s.get("tiles") or []]
    from .home_fate import stamp
    fate = stamp(world_dir)
    key = json.dumps([VERSION, cv.VERSION, (record.get("world") or {}).get("generation_digest"),
                      rid, level, tiles] + ([fate] if fate else []))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def pyramid(width: int, height: int, extra: int = 0) -> Dict[str, Any]:
    """The tile pyramid of a ``width`` by ``height`` frame, ``extra`` levels
    deeper for the finer levels drawn over it (:func:`extra_levels`)."""
    base = TILE_SIZE / float(max(width, height))
    deepest = max(0, int(math.ceil(math.log2(max(MAX_PIXELS_PER_CELL / base, 1.0)))))
    return {"tile_size": TILE_SIZE, "base_pixels_per_cell": base,
            "max_level": deepest + int(extra), "screen_levels": SCREEN_LEVELS}


def tile_window(width: int, height: int, level: int, x: int, y: int,
                extra: int = 0) -> Dict[str, float]:
    """A tile's place in finest cells (centres at whole numbers)."""
    levels = pyramid(width, height, extra)
    deepest = levels["max_level"] + SCREEN_LEVELS
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= deepest:
        raise ValueError(f"tile level must be an integer from 0 to {deepest}")
    scale = levels["base_pixels_per_cell"] * 2 ** level
    columns = int(math.ceil(width * scale / TILE_SIZE))
    rows = int(math.ceil(height * scale / TILE_SIZE))
    if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the region")
    return {"scale": scale, "x0": x * TILE_SIZE / scale - 0.5,
            "y0": y * TILE_SIZE / scale - 0.5, "columns": columns, "rows": rows}


def step_for(steps: Sequence[rm.StepFrame], scale: float) -> rm.StepFrame:
    """The coarsest step whose cells are no larger than a pixel at ``scale``
    pixels per finest cell (the finest step when none is)."""
    pixel = 1.0 / max(scale, 1e-9)
    for sf in steps:
        if sf.units <= max(pixel, 1.0):
            return sf
    return steps[-1]


def _on_step(finest: rm.StepFrame, sf: rm.StepFrame, rows: np.ndarray, cols: np.ndarray):
    """Finest-cell positions (centres at whole numbers) as positions on a
    coarser step's cells, through the plane's shared lattice."""
    col = (finest.x_units + cols + 0.5 - sf.x_units) / sf.units - 0.5
    row = (sf.y_units - finest.y_units + rows + 0.5) / sf.units - 0.5
    return row, col


def _box(sf: rm.StepFrame, rows: np.ndarray, cols: np.ndarray, halo: int = HALO_CELLS) -> tuple:
    """The rows and columns of step ``sf`` positions read: theirs and
    ``halo`` (:data:`HALO_CELLS`) more round them, inside the frame."""
    f = sf.frame
    r0 = max(int(math.floor(float(rows.min()))) - halo, 0)
    r1 = min(int(math.ceil(float(rows.max()))) + halo + 1, f.h)
    c0 = max(int(math.floor(float(cols.min()))) - halo, 0)
    c1 = min(int(math.ceil(float(cols.max()))) + halo + 1, f.w)
    return r0, max(r1, r0 + 1), c0, max(c1, c0 + 1)


def _read(world_dir: str, rid: str, level: str, plan, sf: rm.StepFrame, rows: np.ndarray,
          cols: np.ndarray, names: Sequence[str]):
    """Step ``sf``'s fields over the window the positions need, and the
    positions within it."""
    from .region_generation import level_fields
    halo = HALO_CELLS
    if "_atlas_aux" in names:
        # The Shaded atlas's carving reads further round each cell.
        from .shaded_atlas import CARVE_REACH
        halo = max(halo, CARVE_REACH)
    r0, r1, c0, c1 = _box(sf, rows, cols, halo)
    stored = [name for name in names if not name.startswith("_")]
    fields = level_fields(world_dir, rid, level, stored, step=sf.step,
                          window=(r0, r1, c0, c1), plan=plan)
    _fate_fields(world_dir, fields, r0, c0)
    return fields, rows - r0, cols - c0


def _fate_fields(world_dir, fields, row, col):
    if not {"biome_id", "canopy", "land", "elevation"}.issubset(fields):
        return
    from .home_fate import shown
    biome, cover, stage, dead = shown(
        world_dir, fields["biome_id"], fields["canopy"], fields["land"], fields["elevation"],
        temp=fields.get("temp_warmest"), precip=fields.get("precip_annual"), origin=(row, col))
    fields.update(biome_id=biome, canopy=cover)
    if dead:
        fields["_dead_water"] = True
        fields["_fate_stage"] = stage


def _derived(fields: Dict[str, np.ndarray], names: Sequence[str], cell_km: float,
             world_dir: str, radius_km: float) -> None:
    if "_signed" in names or "_shade" in names:
        fields["_relief_height"] = cv.signed_height(fields["elevation"], fields["land"])
        fields["_signed"] = cv.traced_coast_height(fields["elevation"], fields["land"])
    if "_shade" in names:
        fields["_shade"] = cv.hill_shade(fields["_relief_height"], cell_km)
    if "_atlas_aux" in names:
        from .shaded_atlas import window_pack
        fields["_atlas_coef"], fields["_atlas_aux"] = window_pack(
            fields["_relief_height"], fields["_signed"], cell_km)
    if "_lake_sign" in names:
        # The lakes traced from their water's level (continent_views.lake_sign).
        if "lake" in fields:
            fields["_lake_sign"] = cv.lake_sign(fields["elevation"], fields["lake"],
                                                fields.get("lake_depth_m"), fields.get("lake_id"))
        else:
            fields["_lake_sign"] = np.full(np.shape(fields["elevation"]), -1.0, dtype=np.float32)
    if "_koppen" in names:
        fields["_koppen"] = cv.koppen_classes(fields, cv._season_weights(world_dir))
    if "_natural" in names:
        rgb = cv.natural_rgb(fields, radius_km)
        if fields.get("_dead_water"):
            from .home_fate import paint_dead_water, paint_stage
            paint_stage(rgb, fields["_fate_stage"])
            paint_dead_water(rgb, fields["land"].astype(bool), fields.get("lake"), fields.get("is_river"))
        fields["_natural"] = rgb
    if "_satellite" in names:
        fields["_satellite"] = cv.satellite_albedo(fields)
    if "_canopy" in names or "_canopy_ground" in names:
        # The Tree canopy's cover and bare ground (world/tree_canopy.py).
        from . import tree_canopy
        if "_canopy" in names:
            fields["_canopy"] = tree_canopy.cover(fields, cell_km)
        if "_canopy_ground" in names:
            ground = tree_canopy.ground_rgb(fields, radius_km)
            if fields.get("_dead_water"):
                from .home_fate import paint_dead_water, paint_stage
                paint_stage(ground, fields["_fate_stage"])
                paint_dead_water(ground, fields["land"].astype(bool), fields.get("lake"),
                                 fields.get("is_river"))
            fields["_canopy_ground"] = ground
    if "_vegetation" in names:
        from .vegetation_types import classify_arrays
        fields["_vegetation"] = classify_arrays(
            land=np.asarray(fields["land"], dtype=bool), elevation=fields["elevation"],
            biome_id=fields["biome_id"], temp_coldest=fields["temp_coldest"],
            temp_warmest=fields["temp_warmest"], precip_annual=fields["precip_annual"],
            canopy=fields["canopy"],
            seasonal_precip=np.stack([np.asarray(fields[f"season_{s}_precip_mm"], dtype=float)
                                      for s in cv.SEASONS]))


#: What each drawn field is drawn from.
_INPUTS = {"_natural": cv.NATURAL_FIELDS, "_satellite": cv.NATURAL_FIELDS,
           "_vegetation": cv.VEGETATION_FIELDS, "_lake_sign": cv.LAKE_FIELDS,
           "_canopy": cv.CANOPY_FIELDS, "_canopy_ground": cv.CANOPY_FIELDS}
#: Measured on the first step's whole frame (``_hazards``).
_HAZARDS = ("_seismic", "_tsunami")


def _view_names(view: str, season: Optional[str], satellite: bool = False, world_dir=None) -> list:
    names = list(cv._field_names(view, season))
    if satellite:
        names += ["_satellite", "lake", "temp_annual", "_lake_sign"]
    elif view not in cv.OWN_WATER:
        names += cv.LAKE_INK
    for name in list(names):
        names += list(_INPUTS.get(name, ()))
    if world_dir and "biome_id" in names:
        from .home_fate import stamp
        if stamp(world_dir):
            names.extend(("temp_warmest", "precip_annual", "canopy"))
    if "elevation" not in names:
        names.append("elevation")
    if "land" not in names:
        names.append("land")
    if view == "koppen":
        names.append("_koppen")
    return list(dict.fromkeys(names + ["_signed", "_shade"]))


_HAZARD_CACHE: "OrderedDict[tuple, np.ndarray]" = OrderedDict()


def _hazards(world_dir: str, rid: str, level: str, rev: str, name: str) -> np.ndarray:
    """A hazard's classes on the first step's whole frame (world/hazard_maps.py
    on the region's field source): a seismic belt or a tsunami's reach is
    hundreds of km across, wider than a finer step's tile shows."""
    key = (os.path.realpath(world_dir), rid, level, rev, name)
    with _LOCK:
        if key in _HAZARD_CACHE:
            _HAZARD_CACHE.move_to_end(key)
            return _HAZARD_CACHE[key]
    from . import hazard_maps
    from .field_source import RegionFieldSource, WorldFieldSource
    source = RegionFieldSource(WorldFieldSource(world_dir), rid, level, step=0)
    product = (hazard_maps.seismic_from if name == "_seismic" else hazard_maps.tsunami_from)(source)
    classes = np.asarray(product["classes"], dtype=np.int16)
    with _LOCK:
        _HAZARD_CACHE[key] = classes
        while len(_HAZARD_CACHE) > 2 * _PLAN_COUNT:
            _HAZARD_CACHE.popitem(last=False)
    return classes


def _disc(world_dir: str, rid: str) -> Optional[Dict[str, Any]]:
    """The disc a disc world's region is drawn as (world/disc_worlds.py)."""
    from .disc_worlds import disc_for_region
    return disc_for_region(world_dir, rid)


def disc_edge(disc: Optional[Mapping[str, Any]], frame, rows: np.ndarray, cols: np.ndarray,
              pixels_per_cell: float, rgb: np.ndarray) -> np.ndarray:
    """``rgb`` with a disc's Edge drawn on it, for pixels at the finest
    frame's cell positions ``rows`` and ``cols`` (centres at whole numbers);
    unchanged for a region that is not a disc."""
    if disc is None:
        return rgb
    from .disc_worlds import edge_paint
    x = frame.x_min_km + (np.asarray(cols, dtype=float) + 0.5) * frame.cell_km
    y = frame.y_max_km - (np.asarray(rows, dtype=float) + 0.5) * frame.cell_km
    return edge_paint(rgb, x[None, :], y[:, None], disc, frame.cell_km / pixels_per_cell)


def _remember(key, body: bytes, *, persist: bool = True) -> bytes:
    from .performance import tile_ram_budget
    with _LOCK:
        cv._remember(_TILES, key, body, tile_ram_budget())
    if persist:
        from .tile_disk import store
        try:
            store(key, body)
        except (OSError, TypeError, ValueError):
            pass
    return body


def _cached(key):
    """The tile last drawn for ``key``, from memory or the disk cache."""
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    from .tile_disk import load
    try:
        body = load(key)
    except (OSError, TypeError, ValueError):
        return None
    if body is None:
        return None
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    return _remember(key, body, persist=False)


def catalogue_target(world_dir: str, rid: str, level: str, rev: Optional[str] = None):
    """The region as world/continent_catalog.py draws every other view: its
    views computed on its first step's whole frame and, zoomed in past it,
    tile by tile on a finer simulated step (:func:`step_parts`), its fine
    ground read from the step that suits each zoom."""
    from . import continent_catalog as cc
    from .field_source import RegionFieldSource, WorldFieldSource
    from .presentation import load_presentation
    plan, record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    steps = plan["steps"]
    finest, first = steps[-1], steps[0]
    # High or Ultra built over the level: the coast, relief and lakes under
    # every view are theirs where they are built, as on a continent.
    detail = finer(world_dir, rid, level)
    if detail:
        rev = f"{rev}|{detail['revision']}"
    names = ("land", *cv.LAKE_FIELDS, "_signed", "_shade", "_lake_sign")
    drawn = ("elevation", "_signed", "_shade", "_lake_sign")

    def ground(rows, cols, scale):
        sampled = _sampled(world_dir, rid, level, plan, rows, cols, scale, names, drawn)
        _draw_finer(world_dir, rid, detail, finest, rows, cols, scale, sampled,
                    lambda row, frows, fcols, fine_scale: _sampled(
                        world_dir, rid, row["level"], row["plan"], frows, fcols, fine_scale,
                        names, drawn))
        signed = sampled["_signed"]
        return {"elevation": sampled["elevation"], "signed": signed,
                "land": signed > 0, "shade": sampled["_shade"],
                "lake": sampled["_lake_sign"] > 0.0}

    def on_compute(rows, cols, scale):
        crows, ccols = _on_step(finest, first, rows, cols)
        return crows, ccols, scale * first.units

    style = load_presentation(world_dir).get("map_style") or "natural"

    def parts(rows, cols, scale):
        return step_parts(world_dir, rid, level, rev, plan, record, ground, style,
                          rows, cols, scale)

    return cc.Target(world_dir=world_dir, key=("region", os.path.realpath(world_dir), rid, level),
                     rev=rev, source=RegionFieldSource(WorldFieldSource(world_dir), rid, level,
                                                       step=0),
                     display=finest.frame, ground=ground, on_compute=on_compute,
                     style=style, finer=parts)


#: A finer step's cells read round each of its tiles for that tile's views,
#: so the neighbourhoods at its edge see the ground beyond it.
STEP_HALO_CELLS = 32


def finer_step(plan, record: Mapping[str, Any], scale: float) -> Optional[rm.StepFrame]:
    """The simulated step after the first whose cells suit pixels ``scale``
    to a finest cell: the coarsest no larger than a pixel, else the finest
    simulated; None where the first step's cells are no larger than a pixel
    or no later step is simulated and wholly built."""
    steps = plan["steps"]
    if not scale * steps[0].units > 1.0:
        return None
    recorded = record.get("steps") or []
    chosen = None
    for sf in steps[1:]:
        if sf.kind != "simulated" or sf.step >= len(recorded):
            continue
        built = {t["id"] for t in recorded[sf.step].get("tiles") or [] if t.get("digest")}
        if not built or any(tile["id"] not in built for tile in sf.listed):
            continue
        chosen = sf
        if scale * sf.units <= 1.0:
            break
    return chosen


def step_parts(world_dir: str, rid: str, level: str, rev: str, plan, record: Mapping[str, Any],
               ground, style: str, rows: np.ndarray, cols: np.ndarray, scale: float) -> list:
    """The parts of a block of pixels (the level's finest cells ``rows`` by
    ``cols``, ``scale`` pixels a cell) a finer simulated step draws its
    views on (:func:`finer_step`): for each of its tiles under them, the
    rows and columns of the block it holds and the target that tile's views
    are computed on (its cells and a halo round them), as a continent's
    built finer tiles are (``continent_catalog.finer_parts``). Empty where
    the first step's cells are no larger than the pixels.

    Where High or Ultra is built over the level (whole, or under windows)
    and simulates finer cells than the level's own steps (a large region:
    its finer levels' physics reaches below the level's), their built tiles'
    parts follow, so they are drawn over the level's own."""
    first, finest = plan["steps"][0], plan["steps"][-1]
    if not scale * first.units > 1.0:
        return []
    rows = np.asarray(rows, dtype=float)
    cols = np.asarray(cols, dtype=float)
    parts = []
    cell_km = first.frame.cell_km
    sf = finer_step(plan, record, scale)
    if sf is not None:
        built = {t["id"] for t in (record.get("steps") or [])[sf.step].get("tiles") or []
                 if t.get("digest")}
        srows, scols = _on_step(finest, sf, rows, cols)
        parts += _step_tile_parts(world_dir, rid, level, rev, plan, sf, built, srows, scols,
                                  float(sf.units), finest, ground, style)
        cell_km = sf.frame.cell_km
    pixel_km = finest.frame.cell_km / max(float(scale), 1e-9)
    detail = finer(world_dir, rid, level)
    for row in (detail or {}).get("levels") or []:
        if cell_km <= pixel_km:
            break
        chosen = _finer_level_step(row, cell_km, pixel_km)
        if chosen is None:
            continue
        fine_sf, fine_built = chosen
        trows, tcols = _on_level(finest, row["plan"]["steps"][-1], fine_sf, rows, cols)
        parts += _step_tile_parts(world_dir, rid, row["level"], rev, row["plan"], fine_sf,
                                  fine_built, trows, tcols,
                                  fine_sf.frame.cell_km / finest.frame.cell_km, finest, ground,
                                  style, through=True)
        cell_km = fine_sf.frame.cell_km
    return parts


def _on_level(finest: rm.StepFrame, fine: rm.StepFrame, sf: rm.StepFrame, rows: np.ndarray,
              cols: np.ndarray):
    """The open level's finest-cell positions as positions on step ``sf`` of
    a finer level whose finest step is ``fine``, through the plane."""
    x = finest.frame.x_min_km + (np.asarray(cols, dtype=float) + 0.5) * finest.frame.cell_km
    y = finest.frame.y_max_km - (np.asarray(rows, dtype=float) + 0.5) * finest.frame.cell_km
    return _on_step(fine, sf, (fine.frame.y_max_km - y) / fine.frame.cell_km - 0.5,
                    (x - fine.frame.x_min_km) / fine.frame.cell_km - 0.5)


def _finer_level_step(row: Mapping[str, Any], cell_km: float, pixel_km: float):
    """A finer level's simulated step for the pixels (``pixel_km`` across)
    whose cells are finer than ``cell_km``: the coarsest no larger than a
    pixel, else the finest; with the ids of its built tiles. None where it
    simulates no finer cells or builds none of them."""
    chosen = None
    for sf in row["plan"]["steps"]:
        if sf.kind != "simulated" or sf.frame.cell_km >= cell_km * (1.0 - 1e-6):
            continue
        recorded = row["record"].get("steps") or []
        if sf.step >= len(recorded):
            continue
        built = {t["id"] for t in recorded[sf.step].get("tiles") or [] if t.get("digest")}
        if not built:
            continue
        chosen = (sf, built)
        if sf.frame.cell_km <= pixel_km:
            break
    return chosen


def _all_built(sf: rm.StepFrame, built: set, box: Sequence[int]) -> bool:
    """Whether every listed tile of ``sf`` whose core meets ``box`` (``[r0,
    r1, c0, c1]``) is built."""
    r0, r1, c0, c1 = box
    if r0 >= r1 or c0 >= c1:
        return True
    for tile in sf.listed:
        t0, t1, s0, s1 = tile["core"]
        if t0 < r1 and t1 > r0 and s0 < c1 and s1 > c0 and tile["id"] not in built:
            return False
    return True


def _step_tile_parts(world_dir: str, rid: str, level: str, rev: str, plan, sf: rm.StepFrame,
                     built: set, srows: np.ndarray, scols: np.ndarray, units: float,
                     finest: rm.StepFrame, ground, style: str, through: bool = False) -> list:
    """The parts of the pixels at step ``sf`` positions ``srows`` by
    ``scols`` that its built tiles hold, each with the target its views are
    computed on: the tile's cells and :data:`STEP_HALO_CELLS` round them,
    on each side where the cells there are built (cells no tile stores
    read as zero ground). ``units`` is a step cell in the display's
    (the open level's ``finest``) cells; ``through`` when ``sf`` is a finer
    level's, whose positions are found through the plane."""
    from . import continent_catalog as cc
    from .field_source import RegionWindowFieldSource, WorldFieldSource
    f = sf.frame
    h = STEP_HALO_CELLS
    parts = []
    for tile in sf.listed:
        if tile["id"] not in built:
            continue
        r0, r1, c0, c1 = tile["core"]
        inr = np.flatnonzero((srows >= r0 - 0.5) & (srows < r1 - 0.5))
        inc = np.flatnonzero((scols >= c0 - 0.5) & (scols < c1 - 0.5))
        if inr.size < 2 or inc.size < 2:
            continue
        top = max(r0 - h, 0) if _all_built(sf, built, (max(r0 - h, 0), r0, c0, c1)) else r0
        bottom = min(r1 + h, f.h) if _all_built(sf, built, (r1, min(r1 + h, f.h), c0, c1)) else r1
        left = max(c0 - h, 0) if _all_built(sf, built, (r0, r1, max(c0 - h, 0), c0)) else c0
        right = min(c1 + h, f.w) if _all_built(sf, built, (r0, r1, c1, min(c1 + h, f.w))) else c1
        bounds = (top, bottom, left, right)
        source = RegionWindowFieldSource(WorldFieldSource(world_dir), rid, level, sf.step,
                                         bounds, plan=plan)

        def on_compute(prows, pcols, pscale, bounds=bounds, sf=sf):
            prows = np.asarray(prows, dtype=float)
            pcols = np.asarray(pcols, dtype=float)
            if through:
                trows, tcols = _on_level(finest, plan["steps"][-1], sf, prows, pcols)
            else:
                trows, tcols = _on_step(finest, sf, prows, pcols)
            return trows - bounds[0], tcols - bounds[2], pscale * units

        target = cc.Target(world_dir=world_dir,
                           key=("region-step", os.path.realpath(world_dir), rid, level,
                                sf.step, tile["id"]),
                           rev=rev, source=source, display=finest.frame, ground=ground,
                           on_compute=on_compute, style=style)
        parts.append((slice(int(inr[0]), int(inr[-1]) + 1),
                      slice(int(inc[0]), int(inc[-1]) + 1), target))
    return parts


def render_tile(world_dir: str, rid: str, level: str, view: str, z: int, x: int, y: int, *,
                season: Optional[str] = None, rev: Optional[str] = None,
                variant: Optional[str] = None, choices=None,
                biome_tint: Optional[tuple] = None,
                canopy_opacity: Optional[int] = None, fields_only: bool = False) -> Optional[bytes]:
    """One tile of a view as PNG bytes: the continent views' own rules, or
    for every other catalogue view and style the World map's painters
    (world/continent_catalog.py), with the World map key's ``choices``.
    ``canopy_opacity`` (percent) is the Tree canopy's alone."""
    if fields_only and view != "relief":
        return None
    from PIL import Image
    from .presentation import look
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    if view not in cv.VIEWS:
        return _catalogue_tile(world_dir, rid, level, plan, view, z, x, y, season=season,
                               rev=rev, variant=variant, choices=choices)
    style, shallows, _rivers = look(world_dir)
    satellite = view == "relief" and style == "satellite"
    include = choices.include if choices is not None and view in cv.CLASS_FILTERS else None
    disc = _disc(world_dir, rid)
    detail = finer(world_dir, rid, level)
    key = ("png", os.path.realpath(world_dir), rid, level, rev, view, season, style, shallows,
           include, disc and disc.get("edge"), detail and detail["revision"], z, x, y)
    if biome_tint:
        key = key + (("biome_tint", biome_tint),)
    canopy = view == "tree_canopy"
    if canopy:
        from . import tree_canopy
        canopy_opacity = tree_canopy.parse_opacity(canopy_opacity)
        key = key + (("tree_canopy", tree_canopy.VERSION, canopy_opacity),)
    if fields_only:
        from . import map_fields
        key += ("fields", map_fields.VERSION)
    hit = _cached(key)
    if hit is not None:
        return hit
    names = _view_names(view, season, satellite, world_dir)
    if view == "relief" and style == "shaded_atlas":
        names = [*names, "_atlas_aux"]
    steps = plan["steps"]
    finest = steps[-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y, extra_levels(detail))
    rows, cols = cv._pixel_cells(window)
    drawn = ["_koppen", "_signed", "_shade", *cv.LAKE_INK] if view == "koppen" else names
    sampled = _sampled(world_dir, rid, level, plan, rows, cols, window["scale"], names, drawn)
    _draw_finer(world_dir, rid, detail, finest, rows, cols, window["scale"], sampled,
                lambda row, frows, fcols, scale: _sampled(world_dir, rid, row["level"],
                                                          row["plan"], frows, fcols, scale,
                                                          names, drawn))
    for name in _HAZARDS:
        if name in drawn:
            first = steps[0]
            hrows, hcols = _on_step(finest, first, rows, cols)
            sampled[name] = cv.sample_classes(_hazards(world_dir, rid, level, rev, name),
                                              hrows, hcols, window["scale"] * first.units)
    land = sampled["_signed"] > 0
    sampled["elevation"] = sampled.get("elevation", sampled["_signed"])
    if view in cv.STRIP_VIEWS:
        # A ring's strip beyond its field, drawn as the continent's is.
        from .ringworld import frame_airless
        space = frame_airless(world_dir, finest.frame, rows, cols)
        if space is not None:
            sampled["_airless"] = space
    if canopy:
        # The crowns are placed by position on the frame (world/tree_canopy.py).
        sampled["_canopy_at"] = (rows, cols, window["scale"],
                                 tree_canopy.seed(world_dir, ("region", rid)))
    h, w = finest.frame.h, finest.frame.w
    outside = ((rows < -0.5) | (rows > h - 0.5))[:, None] | ((cols < -0.5) | (cols > w - 0.5))[None, :]
    if fields_only:
        rim = map_fields.disc_rim(disc, finest.frame, rows, cols, window["scale"]) if disc else None
        body = map_fields.sampled_block(sampled, land, outside, style, shallows, window["scale"], x, y,
                                        rim=rim)
        return _remember(key, body)
    if satellite:
        rgb = cv.satellite_colour(sampled, land)
    else:
        scale = (region_range(world_dir, rid, level, view, season, rev)
                 if view in cv.STRETCHED else None)
        rgb = cv.colour(view, sampled, land, sampled["_shade"], season, style=style, scale=scale,
                        shallows=shallows, biome_tint=biome_tint, canopy_opacity=canopy_opacity)
        if include is not None:
            rgb = cv.hide_classes(world_dir, view, rgb, sampled[cv.class_field(view)], land,
                                  sampled["_shade"], include)
        if view not in cv.OWN_WATER:
            rgb = cv.draw_lakes(rgb, (sampled["_lake_sign"] > 0.0) & land, sampled["_shade"])
    rgb = disc_edge(disc, finest.frame, rows, cols, window["scale"], rgb)
    alpha = np.where(outside, 0, 255).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    return _remember(key, buffer.getvalue())


def _sampled(world_dir: str, rid: str, level: str, plan, rows: np.ndarray, cols: np.ndarray,
             pixel_scale: float, names: Sequence[str], drawn: Sequence[str]
             ) -> Dict[str, np.ndarray]:
    """The fields ``drawn`` at the pixels whose finest cells are ``rows`` by
    ``cols``, ``pixel_scale`` pixels to a finest cell, read from the step
    that suits it (``names``: what they are worked out from)."""
    steps = plan["steps"]
    finest = steps[-1]
    sf = step_for(steps, pixel_scale)
    srows, scols = _on_step(finest, sf, rows, cols)
    fields, wr, wc = _read(world_dir, rid, level, plan, sf, srows, scols, names)
    _derived(fields, names, sf.frame.cell_km, world_dir, sf.frame.radius_km)
    scale = pixel_scale * sf.units

    def sampled_field(name):
        value = fields[name]
        if value.ndim == 3:
            return np.stack([cv.sample(value[..., k], wr, wc) for k in range(value.shape[2])],
                            axis=-1)
        if name in cv._CLASS_FIELDS:
            return cv.sample_classes(value, wr, wc, scale, at=(srows, scols))
        return cv.sample(value, wr, wc)

    out = {name: sampled_field(name) for name in drawn if name in fields}
    cv.refine_ground(out, fields, wr, wc, scale, sf.frame.cell_km, at=(srows, scols))
    cv.atlas_ground(out, fields, wr, wc, scale, sf.frame.cell_km, at=(srows, scols))
    return out


# ---------------------------------------------------------------------------
# High and Ultra drawn over the level open
# ---------------------------------------------------------------------------

_FINER: "OrderedDict[tuple, tuple]" = OrderedDict()
#: Cells of a finer level kept off the edge of what is built, where it
#: meets the level below: their samples and shading read unbuilt cells.
SHADE_EDGE_CELLS = 2
#: Cells of a finer level's step over which it is blended into the level
#: below where its built tiles end: the two levels' grounds are made apart
#: and differ in their detail, and drawn edge to edge the hill shading
#: stepped in brightness along the built tiles' edges.
FINER_BLEND_CELLS = 8


def finer(world_dir: str, rid: str, level: str) -> Optional[Dict[str, Any]]:
    """The finer levels drawn over ``level``'s map: each level after it that
    is built (whole or under windows) and current, with its plan, its cells
    across one of ``level``'s finest (``per``) and its finest step's built
    tiles' cores in ``level``'s finest cells (``cores``), coarsest first,
    and a revision that changes whenever a tile of them does; None when
    none is. Kept until a build record changes."""
    from .region_generation import build_path, record_current
    world_dir = os.path.realpath(world_dir)
    later = rm.LEVEL_ORDER[rm.LEVEL_ORDER.index(level) + 1:]
    if not later:
        return None
    stamps = []
    for name in (level, *later):
        try:
            stamps.append(os.stat(build_path(world_dir, rid, name)).st_mtime_ns)
        except OSError:
            stamps.append(None)
    key = (world_dir, rid, level)
    with _LOCK:
        held = _FINER.get(key)
        if held and held[0] == stamps:
            return held[1]
    base = _plan(world_dir, rid, level)[0]["steps"][-1]
    rows = []
    digests = []
    for name in later:
        try:
            plan, record = _plan(world_dir, rid, name)
        except FileNotFoundError:
            continue
        if not record_current(world_dir, record):
            continue
        finest = plan["steps"][-1]
        tiles = (record.get("steps") or [{}])[-1].get("tiles") or []
        built = {t["id"]: t.get("digest") for t in tiles if t.get("digest")}
        if not built:
            continue
        cores = []
        for tile in finest.listed:
            if tile["id"] in built:
                x0, x1, y0, y1 = rm.cells_to_km(finest, tile["core"])
                cores.append([(base.frame.y_max_km - y1) / base.frame.cell_km,
                              (base.frame.y_max_km - y0) / base.frame.cell_km,
                              (x0 - base.frame.x_min_km) / base.frame.cell_km,
                              (x1 - base.frame.x_min_km) / base.frame.cell_km])
        rows.append({"level": name, "plan": plan, "record": record,
                     "per": base.frame.cell_km / finest.frame.cell_km, "cores": cores,
                     "tiles": len(built), "tile_count": len(finest.listed)})
        digests.append([name, sorted(built.items())])
    found = None
    if rows:
        revision_ = hashlib.sha256(json.dumps([VERSION, rid, level, digests]).encode("utf-8"))
        found = {"levels": rows, "revision": revision_.hexdigest()[:16]}
    with _LOCK:
        _FINER[key] = (stamps, found)
        while len(_FINER) > 2 * _PLAN_COUNT:
            _FINER.popitem(last=False)
    return found


def extra_levels(detail: Optional[Mapping[str, Any]]) -> int:
    """Tile-pyramid levels the finest level drawn over the open one adds."""
    if not detail:
        return 0
    return int(math.ceil(math.log2(max(row["per"] for row in detail["levels"])) - 1e-9))


def _built_cells(row: Mapping[str, Any], sf: rm.StepFrame, box: Sequence[int]) -> np.ndarray:
    """Which cells of a finer level's step ``sf`` over ``box`` (``[r0, r1,
    c0, c1]``) its built tiles store, less two cells round their edge where
    no built tile lies beside (the samples and the hill shading there read
    the cells past it)."""
    r0, r1, c0, c1 = box
    pad = SHADE_EDGE_CELLS
    entry = (row["record"].get("steps") or [])[sf.step]
    built = {t["id"] for t in entry.get("tiles") or [] if t.get("digest")}
    known = np.zeros((r1 - r0 + 2 * pad, c1 - c0 + 2 * pad), dtype=bool)
    for tile in sf.listed:
        if tile["id"] not in built:
            continue
        t0, t1, s0, s1 = tile["core"]
        a0, a1 = max(t0, r0 - pad), min(t1, r1 + pad)
        b0, b1 = max(s0, c0 - pad), min(s1, c1 + pad)
        if a0 < a1 and b0 < b1:
            known[a0 - r0 + pad:a1 - r0 + pad, b0 - c0 + pad:b1 - c0 + pad] = True
    for _ in range(pad):
        inner = known.copy()
        inner[1:-1, 1:-1] &= (known[:-2, 1:-1] & known[2:, 1:-1] & known[1:-1, :-2]
                              & known[1:-1, 2:])
        known = inner
    return known[pad:-pad, pad:-pad]


def _draw_finer(world_dir: str, rid: str, detail: Optional[Mapping[str, Any]],
                finest: rm.StepFrame, rows: np.ndarray, cols: np.ndarray, pixel_scale: float,
                sampled: Dict[str, np.ndarray], sample) -> None:
    """``sampled`` (pixels whose open level's finest cells are ``rows`` by
    ``cols``) drawn from the finer level that suits ``pixel_scale`` where it
    is built, and from the coarser finer levels where only they are:
    ``sample(row, rows, cols, scale)`` reads a level's pixels as ``sampled``
    was read."""
    from .continent_detail import level_for
    chosen = level_for(detail, pixel_scale)
    if chosen is None:
        return
    for row in detail["levels"]:
        if row["per"] > chosen["per"]:
            break
        _draw_level(row, finest, rows, cols, pixel_scale, sampled, sample)


def _draw_level(row: Mapping[str, Any], finest: rm.StepFrame, rows: np.ndarray,
                cols: np.ndarray, pixel_scale: float, sampled: Dict[str, np.ndarray],
                sample) -> None:
    """``sampled`` drawn from one finer level where its tiles are built."""
    from .continent_detail import covers
    if not covers(row, float(rows.min()), float(rows.max()) + 1.0,
                  float(cols.min()), float(cols.max()) + 1.0):
        return
    plan = row["plan"]
    fine = plan["steps"][-1]
    # The pixels on the finer level's finest cells, through the plane.
    x = finest.frame.x_min_km + (np.asarray(cols, dtype=float) + 0.5) * finest.frame.cell_km
    y = finest.frame.y_max_km - (np.asarray(rows, dtype=float) + 0.5) * finest.frame.cell_km
    fcols = (x - fine.frame.x_min_km) / fine.frame.cell_km - 0.5
    frows = (fine.frame.y_max_km - y) / fine.frame.cell_km - 0.5
    scale = pixel_scale / row["per"]
    sf = step_for(plan["steps"], scale)
    srows, scols = _on_step(fine, sf, frows, fcols)
    box = _box(sf, srows, scols)
    known = _built_cells(row, sf, box)
    ir = np.clip(np.rint(srows - box[0]).astype(np.int64), 0, known.shape[0] - 1)
    ic = np.clip(np.rint(scols - box[2]).astype(np.int64), 0, known.shape[1] - 1)
    inside = ((srows >= -0.5) & (srows <= sf.frame.h - 0.5))[:, None] \
        & ((scols >= -0.5) & (scols <= sf.frame.w - 0.5))[None, :]
    mask = known[np.ix_(ir, ic)] & inside
    if not mask.any():
        return
    # How far into the built tiles each pixel lies, in the step's cells: the
    # finer level is blended in over FINER_BLEND_CELLS from their edge.
    # Read FINER_BLEND_CELLS past the box, so a tile's neighbour finds the
    # same edges.
    import cv2
    b = FINER_BLEND_CELLS
    wider = _built_cells(row, sf, (box[0] - b, box[1] + b, box[2] - b, box[3] + b))
    inward = cv2.distanceTransform(wider.astype(np.uint8), cv2.DIST_L2, 5)
    # Read the distance at each pixel, not at its nearest cell. Whole-cell
    # weights stepped the blended coast and relief at every fine-cell edge.
    # The first built centre is half a cell inside the built footprint.
    distance = cv.sample(inward, srows - box[0] + b, scols - box[2] + b)
    weight = np.where(mask, np.clip((distance - 0.5) / FINER_BLEND_CELLS, 0.0, 1.0), 0.0)
    over = sample(row, frows, fcols, scale)
    for name, value in over.items():
        if name not in sampled:
            continue
        below = sampled[name]
        if name in cv._CLASS_FIELDS or not np.issubdtype(np.asarray(value).dtype, np.floating):
            here = weight >= 0.5
            sampled[name] = np.where(here if value.ndim == 2 else here[..., None], value, below)
            continue
        w = weight if value.ndim == 2 else weight[..., None]
        sampled[name] = (w * value + (1.0 - w) * below).astype(np.asarray(value).dtype)


def finer_sampled(world_dir: str, rid: str, level: str, view: str, season: Optional[str],
                  satellite: bool, drawn: Sequence[str], rows: np.ndarray, cols: np.ndarray,
                  scale: float, rev: Optional[str] = None) -> Optional[Dict[str, np.ndarray]]:
    """The fields ``drawn`` of a view at pixels whose open level's finest
    cells are ``rows`` by ``cols`` (``scale`` pixels a cell), read as the
    viewer draws them: from the High or Ultra built over ``level`` where
    its cells are finer than the pixels and its tiles lie under them, the
    open level elsewhere (``continent_views.finer_sampled`` for a
    continent); None where no finer level would change them. An export
    reads this, so it shows what the screen does."""
    from .continent_detail import covers, level_for
    detail = finer(world_dir, rid, level)
    chosen = level_for(detail, scale)
    rows = np.asarray(rows, dtype=float)
    cols = np.asarray(cols, dtype=float)
    if chosen is None or not any(
            covers(row, float(rows.min()), float(rows.max()) + 1.0,
                   float(cols.min()), float(cols.max()) + 1.0)
            for row in detail["levels"] if row["per"] <= chosen["per"]):
        return None
    plan = _plan(world_dir, rid, level)[0]
    names = list(dict.fromkeys(_view_names(view, season, satellite, world_dir)
                               + [name for name in drawn if name not in _HAZARDS]))
    for name in list(names):
        names += [extra for extra in _INPUTS.get(name, ()) if extra not in names]
    wanted = [name for name in dict.fromkeys(list(drawn) + ["_signed", "_shade"])
              if name not in _HAZARDS]
    sampled = _sampled(world_dir, rid, level, plan, rows, cols, scale, names, wanted)
    _draw_finer(world_dir, rid, detail, plan["steps"][-1], rows, cols, scale, sampled,
                lambda row, frows, fcols, fine_scale: _sampled(
                    world_dir, rid, row["level"], row["plan"], frows, fcols, fine_scale,
                    names, wanted))
    hazards = [name for name in _HAZARDS if name in drawn]
    if hazards:
        rev = rev or revision(world_dir, rid, level)
        finest, first = plan["steps"][-1], plan["steps"][0]
        hrows, hcols = _on_step(finest, first, rows, cols)
        for name in hazards:
            sampled[name] = cv.sample_classes(_hazards(world_dir, rid, level, rev, name),
                                              hrows, hcols, scale * first.units)
    return sampled


def finer_cell(world_dir: str, rid: str, level: str, fx: float, fy: float
               ) -> Optional[Dict[str, Any]]:
    """The cell of the finest level built over ``level`` at fractions
    (fx, fy) of its frame: that level's name, plan and finest step, and the
    cell's row and column on it; None where no High or Ultra tile stores
    it (``continent_views.finer_point`` for a continent)."""
    detail = finer(world_dir, rid, level)
    if not detail:
        return None
    base = _plan(world_dir, rid, level)[0]["steps"][-1].frame
    x = base.x_min_km + float(fx) * base.w * base.cell_km
    y = base.y_max_km - float(fy) * base.h * base.cell_km
    for row in reversed(detail["levels"]):
        fine = row["plan"]["steps"][-1]
        f = fine.frame
        r = int(math.floor((f.y_max_km - y) / f.cell_km))
        c = int(math.floor((x - f.x_min_km) / f.cell_km))
        if not (0 <= r < f.h and 0 <= c < f.w):
            continue
        recorded = row["record"].get("steps") or []
        entry = recorded[fine.step] if fine.step < len(recorded) else {}
        built = {t["id"] for t in entry.get("tiles") or [] if t.get("digest")}
        if any(tile["id"] in built and tile["core"][0] <= r < tile["core"][1]
               and tile["core"][2] <= c < tile["core"][3] for tile in fine.listed):
            return {"level": row["level"], "plan": row["plan"], "step": fine, "row": r, "col": c}
    return None


def _whole_first_step(world_dir: str, rid: str, level: str, names: Sequence[str]
                      ) -> Dict[str, np.ndarray]:
    """The first step's fields over its whole frame: the region whole, at
    the detail its hazards and catalogue views are measured on."""
    from .region_generation import level_fields
    plan, _record = _plan(world_dir, rid, level)
    stored = [name for name in names if not name.startswith("_")]
    fields = level_fields(world_dir, rid, level, stored, step=0, plan=plan)
    _fate_fields(world_dir, fields, 0, 0)
    _derived(fields, names, plan["steps"][0].frame.cell_km, world_dir,
             plan["steps"][0].frame.radius_km)
    rev = revision(world_dir, rid, level)
    for name in _HAZARDS:
        if name in names:
            fields[name] = _hazards(world_dir, rid, level, rev, name)
    return fields


def region_range(world_dir: str, rid: str, level: str, view: str, season: Optional[str],
                 rev: str):
    """A stretched view's range over the whole region (continent_views
    ``STRETCHED``), read on its first step: every zoom draws over it."""
    name = cv._field_names(view, season)[0]

    def measure():
        from .ringworld import frame_airless
        fields = _whole_first_step(world_dir, rid, level, (name, "land"))
        plan, _record = _plan(world_dir, rid, level)
        return cv.stretched_range(view, fields[name], fields["land"],
                                  frame_airless(world_dir, plan["steps"][0].frame))
    return cv.remember_range(("region", os.path.realpath(world_dir), rid, level, rev, view,
                              season), measure)


def region_key(world_dir: str, rid: str, level: str, view: str, *,
               season: Optional[str] = None, variant: Optional[str] = None,
               choices=None) -> Dict[str, Any]:
    """The key of a region view as its tiles draw it (continent_views
    ``native_key``, continent_catalog ``key``), its classes and heights
    read on the first step's whole frame."""
    from . import continent_catalog as cc
    from .presentation import load_presentation, look
    rev = revision(world_dir, rid, level)
    if view not in cv.VIEWS:
        if season is not None and season not in cv.SEASONS:
            raise ValueError("a season is one of " + ", ".join(cv.SEASONS))
        return cc.key(catalogue_target(world_dir, rid, level, rev), view, season=season,
                      variant=variant, choices=choices)
    names = cv.key_fields(view, season)
    fields = _whole_first_step(world_dir, rid, level, list(_view_names(view, season, world_dir=world_dir))
                               if any(name.startswith("_") for name in names) else names)
    style = load_presentation(world_dir).get("map_style") or "natural"
    scale = region_range(world_dir, rid, level, view, season, rev) if view in cv.STRETCHED else None
    if view in cv.STRIP_VIEWS:
        from .ringworld import frame_airless
        space = frame_airless(world_dir, _plan(world_dir, rid, level)[0]["steps"][0].frame)
        if space is not None:
            fields = {**fields, "_airless": space}
    return cv.native_key(view, season, fields, style=style,
                         satellite=view == "relief" and style == "satellite", scale=scale,
                         shallows=look(world_dir)[1])


#: Cells coloured at once while drawing a picture, a strip of rows at a
#: time: a few hundred MB whatever the region's size.
PICTURE_STRIP_CELLS = 1_000_000
#: A picture is drawn from the coarsest step with at least this many cells
#: to a pixel across, so every pixel is the mean of a few cells: the finest
#: step of a Standard or High region, the step above an Ultra region's
#: (16,384 cells on 600 pixels would colour 27 x 27 cells a pixel).
PICTURE_CELLS_PER_PIXEL = 1.5


def picture_size(width: int, height: int, short_px: int, long_px: int) -> tuple:
    """Pixels of a picture of a ``width`` by ``height`` frame: its shorter
    side ``short_px`` and its longer at most ``long_px``, keeping its shape."""
    scale = min(short_px / max(1, min(width, height)), long_px / max(1, max(width, height)))
    return max(1, round(width * scale)), max(1, round(height * scale))


#: The most cells across a region's heightmap: it is drawn from the finest
#: step no wider than this (an Ultra region's 16,000 cells from the step
#: above them).
HEIGHTMAP_MAX_CELLS = 8192


def region_heightmap(world_dir: str, rid: str, level: str, bits: int = 16) -> tuple:
    """The region's ground as a greyscale PNG (16-bit or 8-bit, as the World
    map's heightmap, world/heightmap.py) on its own plane, one pixel a cell
    of its finest step no more than :data:`HEIGHTMAP_MAX_CELLS` across, with
    the scale that reads the greys back as metres in its text; and that
    scale."""
    from .heightmap import heightmap_levels, heightmap_png, heightmap_pnginfo
    from .region_generation import level_fields
    plan, _record = _plan(world_dir, rid, level)
    steps = plan["steps"]
    sf = next((s for s in reversed(steps) if max(s.frame.w, s.frame.h) <= HEIGHTMAP_MAX_CELLS),
              steps[0])
    elevation = level_fields(world_dir, rid, level, ["elevation"], step=sf.step,
                             plan=plan)["elevation"]
    frame = sf.frame
    disc = _disc(world_dir, rid)
    if disc is not None:
        # Past a disc's rim there is no ground, only its hidden globe's.
        from .disc_worlds import lowered_past_rim, past_rim, plane_facts
        elevation = lowered_past_rim(elevation, past_rim(frame, disc))
    levels, scale = heightmap_levels(elevation, int(bits))
    scale.update({"projection": "laea", "cell_m": round(frame.cell_km * 1000.0, 3),
                  "lat0": round(float(frame.lat0), 6), "lon0": round(float(frame.lon0), 6),
                  "detail": level})
    from .flat_closer import sheet_facts
    if sheet_facts(frame) is not None:
        # A flat world's closer map: a window of its sheet, no projection.
        scale.update(sheet_facts(frame))
    if disc is not None:
        scale = {**{key: value for key, value in scale.items() if key not in ("lat0", "lon0")},
                 **plane_facts(disc, frame),
                 **({"face": disc["face"]} if disc.get("face") else {})}
    buffer = io.BytesIO()
    heightmap_png(levels, scale).save(
        buffer, format="PNG", pnginfo=heightmap_pnginfo(scale, str(plan["spec"].get("name") or "")))
    return buffer.getvalue(), scale


def picture_step(steps: Sequence[rm.StepFrame], width_px: int, height_px: int) -> rm.StepFrame:
    """The step a ``width_px`` by ``height_px`` picture of the whole region
    is drawn from (:data:`PICTURE_CELLS_PER_PIXEL`)."""
    finest = steps[-1]
    needed = PICTURE_CELLS_PER_PIXEL * max(width_px / finest.frame.w, height_px / finest.frame.h)
    for sf in steps:
        if 1.0 / sf.units >= needed:
            return sf
    return finest


def disc_alpha(disc: Mapping[str, Any], frame, width_px: int, height_px: int) -> tuple:
    """How opaque each pixel of a whole-frame picture of a disc is, 0 to 1:
    whole up to its rim, and past it fading to clear over two of the Edge's
    bands, so the Edge drawn there stands and the frame's corners are
    clear. Also which pixels lie past the rim."""
    from .disc_worlds import EDGE_BAND_MIN_PX, EDGE_BAND_SHARE
    x = frame.x_min_km + (np.arange(width_px) + 0.5) * frame.w / width_px * frame.cell_km
    y = frame.y_max_km - (np.arange(height_px) + 0.5) * frame.h / height_px * frame.cell_km
    r = np.hypot(x[None, :], y[:, None])
    rim = float(disc["rim_km"])
    band = max(rim * EDGE_BAND_SHARE, EDGE_BAND_MIN_PX * frame.w * frame.cell_km / width_px)
    past = r > rim
    return np.where(past, np.clip((rim + 2.0 * band - r) / band, 0.0, 1.0), 1.0), past


def render_picture(world_dir: str, rid: str, level: str, width_px: int, height_px: int,
                   view: str = "natural_colour") -> bytes:
    """The whole region (the finest step's frame) in ``view`` as PNG bytes,
    ``width_px`` by ``height_px``: every cell of its step
    (:func:`picture_step`) coloured as the map draws it, and each pixel the
    mean of the cells it covers, so its rivers, coasts and shading come out
    smooth. Drawn a strip of rows at a time (:data:`PICTURE_STRIP_CELLS`).
    A disc is round, as the build window's last picture of it is
    (:func:`live_picture`): clear past its Edge, so the Library shows it on
    its own panel rather than on a dark square."""
    from PIL import Image
    plan, _record = _plan(world_dir, rid, level)
    width_px, height_px = max(1, int(width_px)), max(1, int(height_px))
    sf = picture_step(plan["steps"], width_px, height_px)
    picture = _picture(world_dir, rid, level, plan, sf, width_px, height_px, view)
    disc = _disc(world_dir, rid)
    if disc is not None:
        alpha, _past = disc_alpha(disc, plan["steps"][-1].frame, width_px, height_px)
        picture = Image.fromarray(np.dstack([np.asarray(picture),
                                             np.round(alpha * 255.0).astype(np.uint8)]), "RGBA")
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG", optimize=False, compress_level=6)
    return buffer.getvalue()


def _picture(world_dir: str, rid: str, level: str, plan, sf: rm.StepFrame, width_px: int,
             height_px: int, view: str):
    """The whole region drawn from step ``sf`` in ``view``, as an RGB
    picture (:func:`render_picture`), the Edge drawn on a disc. Cells no
    tile stores yet read as sea at sea level."""
    from PIL import Image
    from .presentation import look
    from .region_generation import level_fields
    steps = plan["steps"]
    finest = steps[-1]
    style, shallows, _rivers = look(world_dir)
    names = _view_names(view, None, world_dir=world_dir)
    drawn = [name for name in names if name != "_satellite"]
    atlas = view == "relief" and style == "shaded_atlas"
    if atlas:
        from .shaded_atlas import AUX, CARVE_REACH
        drawn.append("_atlas_aux")
    # The finest frame's edges on the step's cells (the plane's lattice:
    # a lattice unit is a finest cell).
    x0 = (finest.x_units - sf.x_units) / sf.units
    x1 = x0 + finest.frame.w / sf.units
    y0 = (sf.y_units - finest.y_units) / sf.units
    per_row = (finest.frame.h / sf.units) / height_px
    filter_ = Image.BOX if per_row >= 1.0 else Image.BILINEAR
    rows_at_once = max(1, int(PICTURE_STRIP_CELLS // max(1.0, (x1 - x0) + 2) / max(per_row, 1e-9)))
    picture = Image.new("RGB", (width_px, height_px))
    for top in range(0, height_px, rows_at_once):
        bottom = min(height_px, top + rows_at_once)
        top_y, bottom_y = y0 + top * per_row, y0 + bottom * per_row
        # A row and a column more round the strip, for the shading.
        r0 = max(0, int(math.floor(top_y)) - 1)
        r1 = min(sf.frame.h, int(math.ceil(bottom_y)) + 1)
        c0 = max(0, int(math.floor(x0)) - 1)
        c1 = min(sf.frame.w, int(math.ceil(x1)) + 1)
        # The Shaded atlas carves a wider window, so strips meet as tiles do.
        margin = CARVE_REACH if atlas else 0
        wr0, wr1 = max(0, r0 - margin), min(sf.frame.h, r1 + margin)
        wc0, wc1 = max(0, c0 - margin), min(sf.frame.w, c1 + margin)
        fields = level_fields(world_dir, rid, level,
                              [name for name in names if not name.startswith("_")],
                              step=sf.step, window=(wr0, wr1, wc0, wc1), plan=plan)
        _fate_fields(world_dir, fields, wr0, wc0)
        _derived(fields, drawn, sf.frame.cell_km, world_dir, sf.frame.radius_km)
        inner = (slice(r0 - wr0, r1 - wr0), slice(c0 - wc0, c1 - wc0))
        cells = {name: fields[name][inner] for name in drawn if name in fields}
        if atlas:
            cells["_atlas_light"] = cells["_atlas_aux"][..., AUX.index("light")]
        land = cells["_signed"] > 0
        cells["elevation"] = cells.get("elevation", cells["_signed"])
        rgb = cv.colour(view, cells, land, cells["_shade"], None, style=style, shallows=shallows)
        if view not in cv.OWN_WATER:
            rgb = cv.draw_lakes(rgb, (cells["_lake_sign"] > 0.0) & land, cells["_shade"])
        strip = Image.fromarray(np.clip(np.round(rgb), 0, 255).astype(np.uint8), "RGB")
        # Each pixel the mean of the cells it covers.
        strip = strip.resize((width_px, bottom - top), filter_,
                             box=(x0 - c0, top_y - r0, x1 - c0, bottom_y - r0))
        picture.paste(strip, (0, top))
    disc = _disc(world_dir, rid)
    if disc is not None:
        # The Edge, at the picture's own pixels.
        rows = (np.arange(height_px) + 0.5) * finest.frame.h / height_px - 0.5
        cols = (np.arange(width_px) + 0.5) * finest.frame.w / width_px - 0.5
        rgb = disc_edge(disc, finest.frame, rows, cols, width_px / finest.frame.w,
                        np.asarray(picture, dtype=float))
        picture = Image.fromarray(np.clip(np.round(rgb), 0, 255).astype(np.uint8), "RGB")
    return picture


#: A live picture's sides (``picture_size``): the build window's own stage,
#: as a globe's frames are drawn (world/live_preview.py FRAME_WIDTH).
LIVE_SHORT_PX = 1440
LIVE_LONG_PX = 2048


def live_step(steps: Sequence[rm.StepFrame], width_px: int, height_px: int,
              reached: int) -> rm.StepFrame:
    """The step a picture of the region drawn while it builds is read
    from: the coarsest with a cell for every pixel, and never one the build
    has not reached (``reached``, a step's index), so a picture costs a
    read of one coarse step however fine the level."""
    finest = steps[-1]
    needed = max(width_px / finest.frame.w, height_px / finest.frame.h)
    for sf in steps[:int(reached) + 1]:
        if 1.0 / sf.units >= needed:
            return sf
    return steps[min(int(reached), len(steps) - 1)]


def live_picture(world_dir: str, rid: str, level: str, plan, reached: int,
                 view: str = "relief"):
    """The region as far as it is built, for the build window
    (world/region_generation.py ``generate``): drawn from :func:`live_step`
    in ``view`` as the map draws it, an RGBA picture clear where no tile of
    that step is built yet, so the region fills in tile by tile over the
    window's dark stage. A disc is round: clear past its Edge too."""
    from .region_generation import tile_path
    steps = plan["steps"]
    finest = steps[-1]
    width_px, height_px = picture_size(finest.frame.w, finest.frame.h, LIVE_SHORT_PX,
                                       LIVE_LONG_PX)
    sf = live_step(steps, width_px, height_px, reached)
    rgb = np.asarray(_picture(world_dir, rid, level, plan, sf, width_px, height_px, view))
    # Which of the step's cells some built tile holds, read at the pixels.
    built = np.zeros((sf.frame.h, sf.frame.w), dtype=bool)
    for tile in sf.listed:
        if os.path.isfile(tile_path(world_dir, rid, level, sf.step, tile["id"])):
            r0, r1, c0, c1 = (int(v) for v in tile["core"])
            built[max(r0, 0):r1, max(c0, 0):c1] = True
    x0 = (finest.x_units - sf.x_units) / sf.units
    y0 = (sf.y_units - finest.y_units) / sf.units
    rows = np.clip(np.floor(y0 + (np.arange(height_px) + 0.5) * finest.frame.h / sf.units
                            / height_px).astype(int), 0, sf.frame.h - 1)
    cols = np.clip(np.floor(x0 + (np.arange(width_px) + 0.5) * finest.frame.w / sf.units
                            / width_px).astype(int), 0, sf.frame.w - 1)
    alpha = built[rows[:, None], cols[None, :]].astype(np.float32)
    disc = _disc(world_dir, rid)
    if disc is not None:
        # Round on the stage: the Edge stands whether or not the ground
        # inside it is built, and past it the dark fades to nothing.
        fade, past = disc_alpha(disc, finest.frame, width_px, height_px)
        alpha = np.where(past, fade, alpha)
    from PIL import Image
    return Image.fromarray(np.dstack([rgb, np.round(alpha * 255.0).astype(np.uint8)]), "RGBA")


def _catalogue_tile(world_dir: str, rid: str, level: str, plan, view: str, z: int, x: int,
                    y: int, *, season: Optional[str], rev: str, variant: Optional[str],
                    choices=None) -> bytes:
    from . import continent_catalog as cc
    if season is not None and season not in cv.SEASONS:
        raise ValueError("a season is one of " + ", ".join(cv.SEASONS))
    choices = choices or cc.DEFAULT_CHOICES
    disc = _disc(world_dir, rid)
    key = ("png", os.path.realpath(world_dir), rid, level, rev, view, season, variant, choices,
           cc.view_source_stamp(world_dir, view), disc and disc.get("edge"), z, x, y)
    hit = _cached(key)
    if hit is not None:
        return hit
    finest = plan["steps"][-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y)
    rows, cols = cv._pixel_cells(window)
    target = catalogue_target(world_dir, rid, level, rev)
    rgb = cc.paint_block(target, view, rows, cols, window["scale"], variant=variant,
                         season=season, choices=choices)
    rgb = disc_edge(disc, finest.frame, rows, cols, window["scale"], rgb)
    h, w = finest.frame.h, finest.frame.w
    outside = ((rows < -0.5) | (rows > h - 0.5))[:, None] | ((cols < -0.5) | (cols > w - 0.5))[None, :]
    return _remember(key, cv._png(rgb, outside))


def render_geography(world_dir: str, rid: str, level: str, z: int, x: int, y: int, *,
                     rev: Optional[str] = None) -> bytes:
    """One tile's coast as SVG path data in tile pixels (JSON bytes), traced
    from the same samples the tiles are painted from, and the World map's
    ripple lines along it where its Shallows choice draws them."""
    from .presentation import look
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    detail = finer(world_dir, rid, level)
    style, shallows, _rivers = look(world_dir)
    key = ("json", os.path.realpath(world_dir), rid, level, rev,
           detail and detail["revision"], style, shallows, z, x, y)
    hit = _cached(key)
    if hit is not None:
        return hit
    steps = plan["steps"]
    finest = steps[-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y, extra_levels(detail))
    halo = cv.shore_halo(shallows, style)
    rows, cols = cv._pixel_cells(window, halo)
    names = ("elevation", "land", "_signed")
    sampled = _sampled(world_dir, rid, level, plan, rows, cols, window["scale"], names,
                       ("_signed",))
    _draw_finer(world_dir, rid, detail, finest, rows, cols, window["scale"], sampled,
                lambda row, frows, fcols, scale: _sampled(world_dir, rid, row["level"],
                                                          row["plan"], frows, fcols, scale,
                                                          names, ("_signed",)))
    paths = cv.shore_paths(sampled["_signed"], halo, shallows, style)
    body = json.dumps({"tile_size": TILE_SIZE, "paths": paths}, separators=(",", ":")).encode()
    return _remember(key, body)


# ---------------------------------------------------------------------------
# What the viewer is told
# ---------------------------------------------------------------------------

def _frame_fields(frame) -> Dict[str, Any]:
    from .flat_closer import with_sheet
    return with_sheet(frame, {"lat0": frame.lat0, "lon0": frame.lon0,
                              "radius_km": frame.radius_km, "cell_km": frame.cell_km,
                              "width": frame.w, "height": frame.h,
                              "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km})


def frame_fields(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """A built region map's finest frame alone, as :func:`describe` gives it.
    The rest of that record lists every view of the world, which took six
    seconds of each shared page and sheet that only asked where the map lies."""
    return _frame_fields(_plan(world_dir, rid, level)[0]["steps"][-1].frame)


def describe(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """The frame, the tile pyramid, the views and the steps: what the
    browser needs to open a built region map."""
    from .continent_catalog import viewer
    from .region_generation import level_status
    plan, record = _plan(world_dir, rid, level)
    spec = plan["spec"]
    steps = plan["steps"]
    finest = steps[-1]
    shape = plan["shape"]
    x0, x1, y0, y1 = shape.bounds_km
    # out_of_date once the world or a stroke painted on a map changed since
    # its tiles were built: the viewer brings it up to date on open.
    status = level_status(world_dir, spec, level, plan)["status"]
    detail = finer(world_dir, rid, level)
    levels = pyramid(finest.frame.w, finest.frame.h, extra_levels(detail))
    return {
        "region": rid, "level": level, "name": spec.get("name"), "status": status,
        # What an unnamed region is called: "Region 2", as the region list
        # numbers it.
        "number": rm.region_number(world_dir, rid),
        "revision": revision(world_dir, rid, level),
        "frame": _frame_fields(finest.frame),
        "size_km": [round(x1 - x0, 3), round(y1 - y0, 3)],
        # The world's cell, for what is drawn at the world's detail from it.
        "world_cell_km": round(rm.world_cell_km(plan["grid"]), 3),
        **levels,
        "standard_max_level": pyramid(finest.frame.w, finest.frame.h)["max_level"],
        "detail": detail_summary(world_dir, rid, level, spec, detail),
        "steps": [{"step": sf.step, "kind": sf.kind, "cell_km": round(sf.frame.cell_km, 6)}
                  for sf in steps],
        "seasons": list(cv.SEASONS),
        # Every view, grouped as on the World map (world/continent_catalog.py).
        **viewer(world_dir, cv.VIEWS, cv.CATALOG_VIEWS, region=True),
        # A disc world's region: drawn as the disc, read from its hub.
        "disc": _disc_info(world_dir, rid),
        # The continent it lies on, for the map's breadcrumb.
        "continent": _continent_of(world_dir, finest.frame, x1 - x0, y1 - y0),
    }


def _continent_of(world_dir: str, frame, width_km: float, height_km: float
                  ) -> Optional[Dict[str, Any]]:
    """The continent most of the region's land lies on (continents.continent_at),
    or None."""
    from .continents import continent_at
    try:
        return continent_at(world_dir, frame.lat0, frame.lon0,
                            reach_km=0.5 * math.hypot(width_km, height_km))
    except (OSError, ValueError, KeyError):
        return None


def detail_summary(world_dir: str, rid: str, level: str, spec: Mapping[str, Any],
                   detail: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """What the viewer is told of the finer levels it can build and draw over
    ``level`` (as a continent's ``detail``): each one's cells across one of
    ``level``'s (``per_standard``), tiles built of those listed, where they
    lie in ``level``'s finest cells (``coverage``), the disk they take and
    the region's budget. None for Ultra, which has nothing finer."""
    from .continent_detail import BUDGET_CHOICES_MB
    from .region_generation import budget_bytes, finer_disk_bytes
    later = rm.LEVEL_ORDER[rm.LEVEL_ORDER.index(level) + 1:]
    if not later:
        return None
    grid = rm.world_grid(world_dir)
    base = _plan(world_dir, rid, level)[0]["steps"][-1]
    built = {row["level"]: row for row in (detail or {}).get("levels") or []}
    levels = {}
    for name in later:
        steps = rm.plan_level(world_dir, spec, name, grid)["steps"]
        finest = steps[-1]
        row = built.get(name)
        levels[name] = {"per_standard": round(base.frame.cell_km / finest.frame.cell_km, 6),
                        "cell_km": round(finest.frame.cell_km, 6),
                        # Its simulated steps' cells, coarsest first: the
                        # views are worked out on them where they are finer
                        # than the level's own (step_parts).
                        "simulated_km": [round(sf.frame.cell_km, 6) for sf in steps
                                         if sf.kind == "simulated"],
                        "tiles": row["tiles"] if row else 0, "tile_count": len(finest.listed)}
    return {"status": "current" if detail else "none",
            "revision": detail["revision"] if detail else "", "levels": levels,
            "coverage": {name: [[round(v, 3) for v in core] for core in row["cores"]]
                         for name, row in built.items()},
            "disk_bytes": finer_disk_bytes(world_dir, rid),
            "budget_bytes": budget_bytes(world_dir, rid),
            "budget_choices_mb": list(BUDGET_CHOICES_MB)}


def _disc_info(world_dir: str, rid: str) -> Optional[Dict[str, Any]]:
    disc = _disc(world_dir, rid)
    if disc is None:
        return None
    # The globe's radius lays its degrees on the disc's plane
    # (web/continent-maps.js discPlane); the warm ring and band are what the
    # Climate panel offers to change.
    out = {key: disc[key] for key in ("diameter_km", "rim_km", "sun", "span", "edge",
                                      "rim_deg", "globe_radius_km", "warm", "band")
           if key in disc}
    if disc.get("faces") == "two":
        # A two-sided disc's face switch and the face's own plane
        # (world/disc_faces.py): which face this is, and both faces' maps.
        out.update({key: disc[key] for key in ("faces", "face", "light", "unaware",
                                               "region", "back_region") if key in disc})
    return out


def read_cell(world_dir: str, rid: str, level: str, fx: float, fy: float) -> Dict[str, Any]:
    """The finest cell at fractions (fx, fy) of the frame, what of it is
    simulated, and the world cell it lies in."""
    from .koppen import KOPPEN_CLASSES
    from .lithology import ROCKS
    from .region_generation import level_fields
    from .surface import BEDROCK_NAMES
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        raise ValueError("the point is outside the region's frame")
    plan, _record = _plan(world_dir, rid, level)
    finest = plan["steps"][-1]
    frame = finest.frame
    row = min(frame.h - 1, int(fy * frame.h))
    col = min(frame.w - 1, int(fx * frame.w))
    # The finest level built there (High or Ultra over the level open), as
    # a continent reads its finer detail; else the level open.
    read_level = level
    fine = finer_cell(world_dir, rid, level, fx, fy)
    if fine is not None:
        read_level, plan, finest = fine["level"], fine["plan"], fine["step"]
        frame, row, col = finest.frame, fine["row"], fine["col"]
    names = list(cv.VIEWS["koppen"]["fields"]) + ["bedrock_id", "lithology_id", "plate_id",
                                                  *cv.SURFACE_READINGS]
    fields = level_fields(world_dir, rid, read_level, names, step=finest.step,
                          window=(row, row + 1, col, col + 1), plan=plan)
    _fate_fields(world_dir, fields, row, col)
    koppen = int(cv.koppen_classes(fields, cv._season_weights(world_dir))[0, 0])
    value = {name: fields[name][0, 0] for name in names if name in fields}
    lat, lon = frame.lonlat_at(np.array([(col + 0.5) / frame.w]), np.array([(row + 0.5) / frame.h]))
    lat, lon = float(np.asarray(lat).ravel()[0]), float(np.asarray(lon).ravel()[0])
    land = bool(value.get("land"))
    simulated = [sf for sf in plan["steps"] if sf.kind == "simulated"][-1]
    out: Dict[str, Any] = {
        "region": rid, "level": level, "read_level": read_level, "row": row, "col": col,
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "cell_km": round(frame.cell_km, 5), "land": land, "detail": finest.kind,
        "climate_cell_km": round(simulated.frame.cell_km, 4),
        "elevation_m": round(float(value["elevation"]), 1),
        "temperature_c": round(float(value["temp_annual"]), 2),
        "warmest_c": round(float(value["temp_warmest"]), 2),
        "coldest_c": round(float(value["temp_coldest"]), 2),
        "precipitation_mm": round(float(value["precip_annual"]), 1),
    }
    if land:
        out.update({"rock": cv._names([r[1] for r in ROCKS], value["lithology_id"]),
                    "bedrock": cv._names(BEDROCK_NAMES, value["bedrock_id"]),
                    "plate": int(value["plate_id"])})
        if koppen >= 0:
            out["koppen"] = {"code": KOPPEN_CLASSES[koppen][0], "name": KOPPEN_CLASSES[koppen][1]}
        out.update(cv._surface_reading(value))
    if fields.get("_dead_water"):
        from .ui_text import Text
        stage = fields["_fate_stage"]
        if not land:
            out["biome"] = Text("Dead sea")
        elif stage is not None and stage.item():
            out["biome"] = Text("Irradiated ground") if stage.item() == 2 else Text("Scorched ground")
    out["world_cell"] = cv.world_cell_reading(world_dir, frame.radius_km, lat, lon)
    disc = _disc(world_dir, rid)
    if disc is not None:
        # Where a place is on a disc: its distance from the hub and its
        # bearing, not the hidden globe's degrees, and past the rim the Edge.
        from .disc_worlds import hub_reading
        x = frame.x_min_km + (col + 0.5) * frame.cell_km
        y = frame.y_max_km - (row + 0.5) * frame.cell_km
        # A two-sided disc's cell says which face it is on.
        out["hub"] = hub_reading(x, y, disc.get("face"))
        out["edge"] = out["hub"]["distance_km"] > float(disc["rim_km"])
        if out["edge"]:
            out["land"] = False
    return out


def overlays(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """The region's rivers and the world's realm borders near it.

    The rivers are the region's own (``rivers``, empty) when its build traced
    a reach graph: the courses routed on its fine ground, in fractions of the
    finest frame (``settled.rivers``). The world's rivers are drawn on cells
    a hundred kilometres wide, so a county-sized region has none of them;
    they stand in only for a build without its own."""
    plan, _record = _plan(world_dir, rid, level)
    finest = plan["steps"][-1].frame
    out = {"region": rid, "level": level, **cv.overlays_near(world_dir, finest)}
    rivers = _own_rivers(world_dir, rid, level, len(plan["steps"]), finest)
    if rivers is not None:
        out["rivers"] = []
        out["settled"] = {"rivers": rivers}
    return out


def _own_rivers(world_dir: str, rid: str, level: str, steps: int, finest) -> Optional[list]:
    """The finest traced step's reaches (world/region_steps.py
    ``trace_reaches``) as lines in fractions of the finest frame, weighted
    as the world's rivers are and chosen by zoom as a continent's are
    (world/continent_views.py ``own_rivers``); ``None`` when no step traced
    any."""
    from .region_generation import reaches_path
    for step in range(steps - 1, -1, -1):
        path = reaches_path(world_dir, rid, level, step)
        if os.path.isfile(path):
            return cv.own_rivers(path, finest, region=True)
    return None
