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

Nothing here writes: tiles are drawn in memory and kept a while.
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

#: Bumped when a region view's drawing changes.
VERSION = 2
TILE_SIZE = cv.TILE_SIZE
#: The deepest level shows a finest cell this many pixels across; below the
#: finest cell, the coast's vectors keep the edge crisp.
MAX_PIXELS_PER_CELL = 4.0
#: Step cells read round a tile's window, for the bilinear samples and the
#: hill shading at its edge.
HALO_CELLS = 3

_LOCK = threading.RLock()
_PLANS: "OrderedDict[tuple, tuple]" = OrderedDict()
_TILES: "OrderedDict[tuple, bytes]" = OrderedDict()
_TILE_BYTES = 96 * 1024 ** 2
_PLAN_COUNT = 8


# ---------------------------------------------------------------------------
# The built level
# ---------------------------------------------------------------------------

def _built(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    from .manifest import read_json
    from .region_generation import build_path
    record = read_json(build_path(world_dir, rid, level), None)
    if not isinstance(record, Mapping) or record.get("status") != "generated":
        raise FileNotFoundError("This region map has not been built at that level yet")
    return dict(record)


def _plan(world_dir: str, rid: str, level: str) -> tuple:
    """The level's plan (its steps on the plane) and build record, kept until
    the build changes."""
    from .region_generation import build_path
    world_dir = os.path.realpath(world_dir)
    if level not in rm.DETAIL_LEVELS:
        raise ValueError("A detail level is standard, high or ultra")
    try:
        stamp = os.stat(build_path(world_dir, rid, level)).st_mtime_ns
    except OSError:
        raise FileNotFoundError("This region map has not been built at that level yet") from None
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
    key = json.dumps([VERSION, cv.VERSION, (record.get("world") or {}).get("generation_digest"),
                      rid, level, tiles])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def pyramid(width: int, height: int) -> Dict[str, Any]:
    base = TILE_SIZE / float(max(width, height))
    deepest = max(0, int(math.ceil(math.log2(max(MAX_PIXELS_PER_CELL / base, 1.0)))))
    return {"tile_size": TILE_SIZE, "base_pixels_per_cell": base, "max_level": deepest}


def tile_window(width: int, height: int, level: int, x: int, y: int) -> Dict[str, float]:
    """A tile's place in finest cells (centres at whole numbers)."""
    levels = pyramid(width, height)
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= levels["max_level"]:
        raise ValueError(f"tile level must be an integer from 0 to {levels['max_level']}")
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


def _read(world_dir: str, rid: str, level: str, plan, sf: rm.StepFrame, rows: np.ndarray,
          cols: np.ndarray, names: Sequence[str]):
    """Step ``sf``'s fields over the window the positions need, and the
    positions within it."""
    from .region_generation import level_fields
    f = sf.frame
    r0 = max(int(math.floor(float(rows.min()))) - HALO_CELLS, 0)
    r1 = min(int(math.ceil(float(rows.max()))) + HALO_CELLS + 1, f.h)
    c0 = max(int(math.floor(float(cols.min()))) - HALO_CELLS, 0)
    c1 = min(int(math.ceil(float(cols.max()))) + HALO_CELLS + 1, f.w)
    r1, c1 = max(r1, r0 + 1), max(c1, c0 + 1)
    stored = [name for name in names if not name.startswith("_")]
    fields = level_fields(world_dir, rid, level, stored, step=sf.step,
                          window=(r0, r1, c0, c1), plan=plan)
    return fields, rows - r0, cols - c0


def _derived(fields: Dict[str, np.ndarray], names: Sequence[str], cell_km: float,
             world_dir: str, radius_km: float) -> None:
    if "_signed" in names or "_shade" in names:
        fields["_signed"] = cv.signed_height(fields["elevation"], fields["land"])
    if "_shade" in names:
        fields["_shade"] = cv.hill_shade(fields["_signed"], cell_km)
    if "_koppen" in names:
        fields["_koppen"] = cv.koppen_classes(fields, cv._season_weights(world_dir))
    if "_natural" in names:
        fields["_natural"] = cv.natural_rgb(fields, radius_km)
    if "_satellite" in names:
        fields["_satellite"] = cv.satellite_albedo(fields)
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
           "_vegetation": cv.VEGETATION_FIELDS}
#: Measured on the first step's whole frame (``_hazards``).
_HAZARDS = ("_seismic", "_tsunami")


def _view_names(view: str, season: Optional[str], satellite: bool = False) -> list:
    names = list(cv._field_names(view, season))
    if satellite:
        names += ["_satellite", "lake", "temp_annual"]
    for name in list(names):
        names += list(_INPUTS.get(name, ()))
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


def _remember(key, body: bytes) -> bytes:
    with _LOCK:
        cv._remember(_TILES, key, body, _TILE_BYTES)
    return body


def catalogue_target(world_dir: str, rid: str, level: str, rev: Optional[str] = None):
    """The region as world/continent_catalog.py draws every other view: its
    views computed on its first step's whole frame, its fine ground read
    from the step that suits each zoom."""
    from . import continent_catalog as cc
    from .field_source import RegionFieldSource, WorldFieldSource
    from .presentation import load_presentation
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    steps = plan["steps"]
    finest, first = steps[-1], steps[0]

    def ground(rows, cols, scale):
        sf = step_for(steps, scale)
        srows, scols = _on_step(finest, sf, rows, cols)
        fields, wr, wc = _read(world_dir, rid, level, plan, sf, srows, scols,
                               ("elevation", "land", "lake"))
        _derived(fields, ("_signed", "_shade"), sf.frame.cell_km, world_dir, sf.frame.radius_km)
        signed = cv.sample(fields["_signed"], wr, wc)
        lake = fields.get("lake")
        return {"elevation": cv.sample(fields["elevation"], wr, wc), "signed": signed,
                "land": signed > 0, "shade": cv.sample(fields["_shade"], wr, wc),
                "lake": (cv.sample_classes(np.asarray(lake), wr, wc, scale * sf.units).astype(bool)
                         if lake is not None else np.zeros(signed.shape, dtype=bool))}

    def on_compute(rows, cols, scale):
        crows, ccols = _on_step(finest, first, rows, cols)
        return crows, ccols, scale * first.units

    return cc.Target(world_dir=world_dir, key=("region", os.path.realpath(world_dir), rid, level),
                     rev=rev, source=RegionFieldSource(WorldFieldSource(world_dir), rid, level,
                                                       step=0),
                     display=finest.frame, ground=ground, on_compute=on_compute,
                     style=load_presentation(world_dir).get("map_style") or "natural")


def render_tile(world_dir: str, rid: str, level: str, view: str, z: int, x: int, y: int, *,
                season: Optional[str] = None, rev: Optional[str] = None,
                variant: Optional[str] = None, choices=None) -> bytes:
    """One tile of a view as PNG bytes: the continent views' own rules, or
    for every other catalogue view and style the World map's painters
    (world/continent_catalog.py), with the World map key's ``choices``."""
    from PIL import Image
    from .presentation import load_presentation
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    if view not in cv.VIEWS:
        return _catalogue_tile(world_dir, rid, level, plan, view, z, x, y, season=season,
                               rev=rev, variant=variant, choices=choices)
    style = load_presentation(world_dir).get("map_style") or "natural"
    satellite = view == "relief" and style == "satellite"
    include = choices.include if choices is not None and view in cv.CLASS_FILTERS else None
    disc = _disc(world_dir, rid)
    key = ("png", os.path.realpath(world_dir), rid, level, rev, view, season, satellite, include,
           disc and disc.get("edge"), z, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    names = _view_names(view, season, satellite)
    steps = plan["steps"]
    finest = steps[-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y)
    rows, cols = cv._pixel_cells(window)
    sf = step_for(steps, window["scale"])
    srows, scols = _on_step(finest, sf, rows, cols)
    fields, wr, wc = _read(world_dir, rid, level, plan, sf, srows, scols, names)
    _derived(fields, names, sf.frame.cell_km, world_dir, sf.frame.radius_km)
    scale = window["scale"] * sf.units
    drawn = ["_koppen", "_signed", "_shade"] if view == "koppen" else names

    def sampled_field(name):
        value = fields[name]
        if value.ndim == 3:
            return np.stack([cv.sample(value[..., k], wr, wc) for k in range(value.shape[2])],
                            axis=-1)
        if name in cv._CLASS_FIELDS:
            return cv.sample_classes(value, wr, wc, scale)
        return cv.sample(value, wr, wc)

    sampled = {name: sampled_field(name) for name in drawn if name in fields}
    for name in _HAZARDS:
        if name in drawn:
            first = steps[0]
            hrows, hcols = _on_step(finest, first, rows, cols)
            sampled[name] = cv.sample_classes(_hazards(world_dir, rid, level, rev, name),
                                              hrows, hcols, window["scale"] * first.units)
    land = sampled["_signed"] > 0
    sampled["elevation"] = sampled.get("elevation", sampled["_signed"])
    if satellite:
        rgb = cv.satellite_colour(sampled, land)
    else:
        scale = (region_range(world_dir, rid, level, view, season, rev)
                 if view in cv.STRETCHED else None)
        rgb = cv.colour(view, sampled, land, sampled["_shade"], season, style=style, scale=scale)
        if include is not None:
            rgb = cv.hide_classes(world_dir, view, rgb, sampled[cv.class_field(view)], land,
                                  sampled["_shade"], include)
    rgb = disc_edge(disc, finest.frame, rows, cols, window["scale"], rgb)
    h, w = finest.frame.h, finest.frame.w
    outside = ((rows < -0.5) | (rows > h - 0.5))[:, None] | ((cols < -0.5) | (cols > w - 0.5))[None, :]
    alpha = np.where(outside, 0, 255).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    return _remember(key, buffer.getvalue())


def _whole_first_step(world_dir: str, rid: str, level: str, names: Sequence[str]
                      ) -> Dict[str, np.ndarray]:
    """The first step's fields over its whole frame: the region whole, at
    the detail its hazards and catalogue views are measured on."""
    from .region_generation import level_fields
    plan, _record = _plan(world_dir, rid, level)
    stored = [name for name in names if not name.startswith("_")]
    fields = level_fields(world_dir, rid, level, stored, step=0, plan=plan)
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
        fields = _whole_first_step(world_dir, rid, level, (name, "land"))
        return cv.stretched_range(view, fields[name], fields["land"])
    return cv.remember_range(("region", os.path.realpath(world_dir), rid, level, rev, view,
                              season), measure)


def region_key(world_dir: str, rid: str, level: str, view: str, *,
               season: Optional[str] = None, variant: Optional[str] = None,
               choices=None) -> Dict[str, Any]:
    """The key of a region view as its tiles draw it (continent_views
    ``native_key``, continent_catalog ``key``), its classes and heights
    read on the first step's whole frame."""
    from . import continent_catalog as cc
    from .presentation import load_presentation
    rev = revision(world_dir, rid, level)
    if view not in cv.VIEWS:
        if season is not None and season not in cv.SEASONS:
            raise ValueError("a season is one of " + ", ".join(cv.SEASONS))
        return cc.key(catalogue_target(world_dir, rid, level, rev), view, season=season,
                      variant=variant, choices=choices)
    names = cv.key_fields(view, season)
    fields = _whole_first_step(world_dir, rid, level, list(_view_names(view, season))
                               if any(name.startswith("_") for name in names) else names)
    style = load_presentation(world_dir).get("map_style") or "natural"
    scale = region_range(world_dir, rid, level, view, season, rev) if view in cv.STRETCHED else None
    return cv.native_key(view, season, fields, style=style,
                         satellite=view == "relief" and style == "satellite", scale=scale)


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


def picture_step(steps: Sequence[rm.StepFrame], width_px: int, height_px: int) -> rm.StepFrame:
    """The step a ``width_px`` by ``height_px`` picture of the whole region
    is drawn from (:data:`PICTURE_CELLS_PER_PIXEL`)."""
    finest = steps[-1]
    needed = PICTURE_CELLS_PER_PIXEL * max(width_px / finest.frame.w, height_px / finest.frame.h)
    for sf in steps:
        if 1.0 / sf.units >= needed:
            return sf
    return finest


def render_picture(world_dir: str, rid: str, level: str, width_px: int, height_px: int,
                   view: str = "natural_colour") -> bytes:
    """The whole region (the finest step's frame) in ``view`` as PNG bytes,
    ``width_px`` by ``height_px``: every cell of its step
    (:func:`picture_step`) coloured as the map draws it, and each pixel the
    mean of the cells it covers, so its rivers, coasts and shading come out
    smooth. Drawn a strip of rows at a time (:data:`PICTURE_STRIP_CELLS`)."""
    from PIL import Image
    from .presentation import load_presentation
    from .region_generation import level_fields
    plan, _record = _plan(world_dir, rid, level)
    steps = plan["steps"]
    finest = steps[-1]
    width_px, height_px = max(1, int(width_px)), max(1, int(height_px))
    sf = picture_step(steps, width_px, height_px)
    style = load_presentation(world_dir).get("map_style") or "natural"
    names = _view_names(view, None)
    drawn = [name for name in names if name != "_satellite"]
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
        fields = level_fields(world_dir, rid, level,
                              [name for name in names if not name.startswith("_")],
                              step=sf.step, window=(r0, r1, c0, c1), plan=plan)
        _derived(fields, drawn, sf.frame.cell_km, world_dir, sf.frame.radius_km)
        cells = {name: fields[name] for name in drawn if name in fields}
        land = cells["_signed"] > 0
        cells["elevation"] = cells.get("elevation", cells["_signed"])
        rgb = cv.colour(view, cells, land, cells["_shade"], None, style=style)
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
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG", optimize=False, compress_level=6)
    return buffer.getvalue()


def _catalogue_tile(world_dir: str, rid: str, level: str, plan, view: str, z: int, x: int,
                    y: int, *, season: Optional[str], rev: str, variant: Optional[str],
                    choices=None) -> bytes:
    from . import continent_catalog as cc
    if season is not None and season not in cv.SEASONS:
        raise ValueError("a season is one of " + ", ".join(cv.SEASONS))
    choices = choices or cc.DEFAULT_CHOICES
    disc = _disc(world_dir, rid)
    key = ("png", os.path.realpath(world_dir), rid, level, rev, view, season, variant, choices,
           disc and disc.get("edge"), z, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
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
    from the same samples the tiles are painted from."""
    import contourpy
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    key = ("json", os.path.realpath(world_dir), rid, level, rev, z, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    steps = plan["steps"]
    finest = steps[-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y)
    halo = 4
    rows, cols = cv._pixel_cells(window, halo)
    sf = step_for(steps, window["scale"])
    srows, scols = _on_step(finest, sf, rows, cols)
    fields, wr, wc = _read(world_dir, rid, level, plan, sf, srows, scols, ("elevation", "land"))
    signed = cv.sample(cv.signed_height(fields["elevation"], fields["land"]), wr, wc)
    paths = []
    if signed.min() < 0 < signed.max():
        for points in contourpy.contour_generator(z=signed).lines(0.0):
            if len(points) < 2:
                continue
            points = points + 0.5 - halo
            paths.append({"d": " ".join(f"{'M' if i == 0 else 'L'}{px:.2f},{py:.2f}"
                                        for i, (px, py) in enumerate(points)),
                          "kind": "coastline"})
    body = json.dumps({"tile_size": TILE_SIZE, "paths": paths}, separators=(",", ":")).encode()
    return _remember(key, body)


# ---------------------------------------------------------------------------
# What the viewer is told
# ---------------------------------------------------------------------------

def _frame_fields(frame) -> Dict[str, Any]:
    return {"lat0": frame.lat0, "lon0": frame.lon0, "radius_km": frame.radius_km,
            "cell_km": frame.cell_km, "width": frame.w, "height": frame.h,
            "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km}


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
    return {
        "region": rid, "level": level, "name": spec.get("name"), "status": status,
        "revision": revision(world_dir, rid, level),
        "frame": _frame_fields(finest.frame),
        "size_km": [round(x1 - x0, 3), round(y1 - y0, 3)],
        **pyramid(finest.frame.w, finest.frame.h),
        "steps": [{"step": sf.step, "kind": sf.kind, "cell_km": round(sf.frame.cell_km, 6)}
                  for sf in steps],
        "seasons": list(cv.SEASONS),
        # Every view, grouped as on the World map (world/continent_catalog.py).
        **viewer(world_dir, cv.VIEWS, cv.CATALOG_VIEWS, region=True),
        # A disc world's region: drawn as the disc, read from its hub.
        "disc": _disc_info(world_dir, rid),
    }


def _disc_info(world_dir: str, rid: str) -> Optional[Dict[str, Any]]:
    disc = _disc(world_dir, rid)
    if disc is None:
        return None
    # The globe's radius lays its degrees on the disc's plane
    # (web/continent-maps.js discPlane); the warm ring and band are what the
    # Climate panel offers to change.
    return {key: disc[key] for key in ("diameter_km", "rim_km", "sun", "span", "edge",
                                       "rim_deg", "globe_radius_km", "warm", "band")
            if key in disc}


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
    names = list(cv.VIEWS["koppen"]["fields"]) + ["bedrock_id", "lithology_id", "plate_id",
                                                  *cv.SURFACE_READINGS]
    fields = level_fields(world_dir, rid, level, names, step=finest.step,
                          window=(row, row + 1, col, col + 1), plan=plan)
    koppen = int(cv.koppen_classes(fields, cv._season_weights(world_dir))[0, 0])
    value = {name: fields[name][0, 0] for name in names if name in fields}
    lat, lon = frame.lonlat_at(np.array([(col + 0.5) / frame.w]), np.array([(row + 0.5) / frame.h]))
    lat, lon = float(np.asarray(lat).ravel()[0]), float(np.asarray(lon).ravel()[0])
    land = bool(value.get("land"))
    simulated = [sf for sf in plan["steps"] if sf.kind == "simulated"][-1]
    out: Dict[str, Any] = {
        "region": rid, "level": level, "row": row, "col": col,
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
    out["world_cell"] = cv.world_cell_reading(world_dir, frame.radius_km, lat, lon)
    disc = _disc(world_dir, rid)
    if disc is not None:
        # Where a place is on a disc: its distance from the hub and its
        # bearing, not the hidden globe's degrees, and past the rim the Edge.
        from .disc_worlds import hub_reading
        x = frame.x_min_km + (col + 0.5) * frame.cell_km
        y = frame.y_max_km - (row + 0.5) * frame.cell_km
        out["hub"] = hub_reading(x, y)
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
    as the world's rivers are; ``None`` when no step traced any."""
    from .region_generation import reaches_path
    for step in range(steps - 1, -1, -1):
        path = reaches_path(world_dir, rid, level, step)
        if os.path.isfile(path):
            break
    else:
        return None
    with np.load(path, allow_pickle=False) as data:
        points = np.asarray(data["points_km"], dtype=float)
        starts = np.asarray(data["reach_start"])
        counts = np.asarray(data["reach_count"])
        orders = np.asarray(data["reach_order"])
        flows = np.asarray(data["reach_discharge_m3s"])
    width_km = finest.cell_km * finest.w
    height_km = finest.cell_km * finest.h
    fx = (points[:, 0] - finest.x_min_km) / width_km
    fy = (finest.y_max_km - points[:, 1]) / height_km
    rivers = []
    for start, count, order, flow in zip(starts.tolist(), counts.tolist(), orders.tolist(), flows.tolist()):
        if count < 2:
            continue
        span = slice(start, start + count)
        q = max(float(flow), 0.01)
        rivers.append({
            "points": [[round(a, 6), round(b, 6)] for a, b in zip(fx[span].tolist(), fy[span].tolist())],
            "weight": round(float(np.clip(0.48 + 0.18 * max(int(order), 1) + 0.16 * np.log10(q + 1),
                                          0.62, 2.8)), 2),
        })
    return rivers
