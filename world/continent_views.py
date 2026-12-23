"""Continent maps on screen: views, tiles, readings and overlays (C7-lite, C10).

A generated continent (world/continent_generation.py) keeps its fields in
tiles on its own Lambert azimuthal equal-area frame. This module draws them
for the World map's continent scope (web/continent-maps.js):

* **Views.** Relief (in the Satellite look too), temperature and rainfall
  (the year or a season), Köppen, bedrock, rock types and plates, and since
  phase C5 natural colour, biomes, vegetation types, soils and their
  fertility, aridity, glacial legacy, resources, karst, volcanic ground,
  farming and the seismic and tsunami hazards, each drawn from the
  continent's own fine fields through its ``ContinentFieldSource``. Views
  whose inputs the tiles do not keep yet are not on offer; the layer browser
  greys them out.
* **Tiles.** A pyramid of 512-pixel tiles over the frame: level 0 holds the
  whole frame in one tile, each level doubles it, down to
  :data:`MAX_PIXELS_PER_CELL` pixels a fine cell. Every pixel is sampled from
  the fine fields between cell centres (bilinear for measures, nearest for
  classes), so deep zoom stays smooth; the coast is a vector traced from the
  same samples (:func:`render_geography`).
* **Readings.** One fine cell's height, climate, rock and Köppen class, with
  the world cell it lies in (:func:`read_cell`).
* **Overlays.** The world's rivers and realm borders in latitude and
  longitude, for the browser to project through the frame
  (:func:`overlays`); the places come from the lore map.

Nothing here changes the world. A drawn tile is kept in memory and in a
size-capped cache beside the continent.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

#: Bumped when a view's drawing changes, so browsers fetch tiles afresh.
#: 3: every catalogue view and style (world/continent_catalog.py); inputs
#: the tiles do not keep are read at world detail. 4: temperature over the
#: map's own range (STRETCHED), a region's settlements from its own places.
#: 5: lakes traced from their water's level (:func:`lake_sign`).
#: 6: relief's sea in the World map's Shallows choice, and its ripple lines.
#: 7: plates in the World map's colours (world/render.py PLATE_COLOURS).
#: 8: zoomed in past the cells, shading at the pixels and class edges off
#: the cells' sides (:func:`refined_shade`, :func:`sample_classes`).
#: 9: zoomed in past the cells, coasts and lake shores wander below the
#: cell, tiles and coast vectors alike (:func:`shore_wander`).
#: 10: planar traced shores on Standard and finer maps, with the same
#: ground under the coloured pixels and the vector coast.
#: 12: the Shaded atlas's close-zoom relief without Voronoi facets
#: (world/shaded_atlas.py facets: triangular-lattice crests).
#: 13: a finer level that does not cover a view falls back to the finest
#: one that does; Slope Detail Curve tiers on flat sheets.
#: 14: relief draws the ground's lakes (:func:`draw_lakes`).
#: 15: every view draws them, as the World map and the exports do.
VERSION = 15
TILE_SIZE = 512
#: The deepest level shows a fine cell this many pixels across.
MAX_PIXELS_PER_CELL = 16.0
#: Levels past the deepest a viewer may ask for, so a screen with two
#: device pixels to a CSS pixel is drawn at its own pixels at the deepest
#: zoom (the zoom stops at ``max_level``; these tiles are its pixels).
SCREEN_LEVELS = 1
SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: The continent's views, each with the tile fields it needs.
VIEWS: Dict[str, Dict[str, Any]] = {
    "relief": {"title": "Physical relief", "fields": ("elevation", "land")},
    "temperature": {"title": "Temperature", "fields": ("temp_annual", "elevation", "land"),
                    "seasonal": True},
    "precipitation": {"title": "Rainfall", "fields": ("precip_annual", "elevation", "land"),
                      "seasonal": True},
    "koppen": {"title": "Köppen climates", "fields": (
        "temp_annual", "temp_warmest", "temp_coldest", "precip_annual", "aridity",
        *(f"season_{s}_temperature" for s in SEASONS),
        *(f"season_{s}_precip_mm" for s in SEASONS), "elevation", "land")},
    "bedrock": {"title": "Bedrock", "fields": ("bedrock_id", "elevation", "land")},
    "rock_types": {"title": "Rock types", "fields": ("lithology_id", "elevation", "land")},
    "plates": {"title": "Tectonic plates", "fields": (
        "plate_id", "plate_boundary_distance_km", "elevation", "land")},
    # The surface and life the tiles keep since phase C5.
    "natural_colour": {"title": "Natural colour", "fields": ("_natural", "elevation", "land")},
    "biomes": {"title": "Biomes", "fields": ("biome_id", "elevation", "land")},
    "vegetation_types": {"title": "Vegetation types", "fields": ("_vegetation", "elevation",
                                                                 "land")},
    "soils": {"title": "Soils", "fields": ("soil_id", "elevation", "land")},
    "soil_fertility": {"title": "Soil fertility", "fields": ("soil_fertility", "elevation",
                                                             "land")},
    "aridity": {"title": "Aridity", "fields": ("aridity", "elevation", "land")},
    "glacial": {"title": "Glacial legacy", "fields": ("glacial_intensity", "elevation", "land")},
    "resources": {"title": "Resource prospectivity", "fields": ("resource_primary_id",
                                                                "elevation", "land")},
    "karst": {"title": "Karst & caves", "fields": ("cave_potential", "elevation", "land")},
    "volcanoes": {"title": "Volcanic ground", "fields": ("volcanic_ground", "elevation", "land")},
    "farming": {"title": "Farming potential", "fields": ("farming_potential", "elevation",
                                                         "land")},
    "seismic_hazard": {"title": "Seismic hazard", "fields": ("_seismic", "elevation", "land")},
    "tsunami_exposure": {"title": "Tsunami exposure", "fields": ("_tsunami", "elevation",
                                                                 "land")},
    # Tree crowns over the bare ground close up (world/tree_canopy.py, FK-7).
    "tree_canopy": {"title": "Tree canopy", "fields": ("_canopy", "_canopy_ground", "biome_id",
                                                       "elevation", "land"),
                    "group": "life_society"},
}

#: The views drawn from the surface a continent classifies once its water is
#: routed (world/continent_surface.py, phase C5). A region map's steps keep
#: no surface yet (R3), so its viewer leaves them out.
SURFACE_VIEWS = frozenset((
    "natural_colour", "biomes", "vegetation_types", "soils", "soil_fertility", "glacial",
    "resources", "karst", "volcanoes", "farming", "seismic_hazard", "tsunami_exposure",
    "tree_canopy"))

#: Which of the World map's catalogue views each continent view stands for.
#: A catalogue view not named here is not on continent maps yet.
CATALOG_VIEWS: Dict[str, Tuple[str, Optional[str]]] = {
    "relief": ("relief", None),
    "temperature": ("temperature", None),
    "seasonal_temperature": ("temperature", "midwinter"),
    "precipitation": ("precipitation", None),
    "seasonal_precipitation": ("precipitation", "midwinter"),
    "koppen": ("koppen", None),
    "bedrock": ("bedrock", None),
    "rock_types": ("rock_types", None),
    "tectonics": ("plates", None),
    "natural_colour": ("natural_colour", None),
    "biomes": ("biomes", None),
    "vegetation_types": ("vegetation_types", None),
    "soils": ("soils", None),
    "soil_properties": ("soil_fertility", None),
    "aridity": ("aridity", None),
    "glacial": ("glacial", None),
    "resources": ("resources", None),
    "karst": ("karst", None),
    "volcanoes": ("volcanoes", None),
    "domestication": ("farming", None),
    "seismic_hazard": ("seismic_hazard", None),
    "tsunami_exposure": ("tsunami_exposure", None),
}

#: The views here whose classes are the World map's own (the same values
#: and colours, world/dynamic_map_controls.py): its key's class filter hides
#: a class here as it does there. A value the key does not list (no soil,
#: no climate) is never hidden.
CLASS_FILTERS = frozenset(("biomes", "soils", "resources", "bedrock", "rock_types", "koppen",
                           "vegetation_types", "seismic_hazard", "tsunami_exposure"))


def class_field(view: str) -> str:
    return "_koppen" if view == "koppen" else _field_names(view, None)[0]


def hide_classes(world_dir: str, view: str, rgb: np.ndarray, classes: np.ndarray,
                 land: np.ndarray, shade: np.ndarray, include) -> np.ndarray:
    """``rgb`` with the World map's classes not in ``include`` (its keys)
    drawn as plain ground, as the World map leaves them."""
    from .dynamic_map_controls import dynamic_map_spec
    if include is None or view not in CLASS_FILTERS:
        return rgb
    spec = dynamic_map_spec(world_dir, view) or {}
    shown = set(include)
    hidden = [int(row["value"]) for row in spec.get("categories") or []
              if row["key"] not in shown and row.get("value") is not None]
    if not hidden:
        return rgb
    off = np.isin(np.asarray(classes, dtype=np.int64), hidden)
    plain = np.where(land[..., None], LAND_RGB * (0.78 + 0.3 * shade[..., None]),
                     SEA_RGB * (0.9 + 0.12 * shade[..., None]))
    return np.where(off[..., None], plain, rgb)


#: Whole-frame arrays kept between tiles, by bytes.
_ARRAY_BYTES = 640 * 1024 ** 2
#: Drawn tiles kept, by bytes of PNG and JSON.
_TILE_BYTES = 96 * 1024 ** 2
_LOCK = threading.RLock()
_ARRAYS: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_TILES: "OrderedDict[tuple, bytes]" = OrderedDict()


# ---------------------------------------------------------------------------
# The continent's fields, whole frame
# ---------------------------------------------------------------------------

def _record(world_dir: str, number: int) -> Dict[str, Any]:
    from .continents import continent_record
    record = continent_record(world_dir, number)
    if record.get("status") not in ("generated", "partial", "out_of_date"):
        raise FileNotFoundError("This continent's map has not been generated yet")
    return record


def revision(world_dir: str, number: int, record: Optional[Mapping[str, Any]] = None) -> str:
    """Changes whenever a tile, the world or the drawing rules change."""
    from .continent_generation import LEVEL
    record = record if record is not None else _record(world_dir, number)
    tiles = [(t.get("id"), t.get("digest"), t.get("water_digest"), t.get("surface_digest"))
             for t in ((record.get("levels") or {}).get(LEVEL) or {}).get("tiles") or []]
    # The settled realms, states and counties (C6) are the continent's too.
    places = ((record.get("generation") or {}).get("places") or {}).get("digest")
    key = json.dumps([VERSION, (record.get("world") or {}).get("generation_digest"), tiles,
                      places])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def _size(value) -> int:
    return int(value.nbytes) if isinstance(value, np.ndarray) else len(value)


def _remember(cache: OrderedDict, key, value, budget: int) -> None:
    """Keep ``value``, dropping the longest unused entries past ``budget``.

    Drawn tiles take the map pace's memory budget. The disk copy is written
    by :func:`_keep`, after this lock is released.
    """
    if cache is _TILES:
        from .performance import tile_ram_budget
        budget = tile_ram_budget()
    cache[key] = value
    cache.move_to_end(key)
    total = sum(_size(v) for v in cache.values())
    while total > budget and len(cache) > 1:
        _old, dropped = cache.popitem(last=False)
        total -= _size(dropped)


def _keep(key, body: bytes) -> bytes:
    """Remember a freshly drawn tile, then write it without holding the view lock."""
    with _LOCK:
        _remember(_TILES, key, body, _TILE_BYTES)
    from .tile_disk import store
    try:
        store(key, body)
    except (OSError, TypeError, ValueError):
        return body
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
        _remember(_TILES, key, body, _TILE_BYTES)
        return _TILES[key]


def arrays(world_dir: str, number: int, names: Iterable[str],
           rev: Optional[str] = None) -> Dict[str, np.ndarray]:
    """Whole-frame fields of a generated continent, read through its
    ``ContinentFieldSource`` and kept for the next tile."""
    from .field_source import ContinentFieldSource, WorldFieldSource
    world_dir = os.path.realpath(world_dir)
    rev = rev or revision(world_dir, number)
    names = list(dict.fromkeys(names))
    out: Dict[str, np.ndarray] = {}
    missing = []
    with _LOCK:
        for name in names:
            key = (world_dir, int(number), rev, name)
            if key in _ARRAYS:
                _ARRAYS.move_to_end(key)
                out[name] = _ARRAYS[key]
            else:
                missing.append(name)
    derived = [name for name in missing if name.startswith("_")]
    stored = [name for name in missing if not name.startswith("_")]
    if stored:
        source = ContinentFieldSource(WorldFieldSource(world_dir), number)
        loaded = source.fields(stored)
        for name in stored:
            if name in loaded.files:
                out[name] = np.asarray(loaded[name])
    for name in derived:
        out[name] = _derive(world_dir, number, rev, name)
    with _LOCK:
        for name in missing:
            if name in out:
                _remember(_ARRAYS, (world_dir, int(number), rev, name), out[name],
                          _ARRAY_BYTES)
    return out


def _frame(world_dir: str, number: int):
    from .continents import map_frame
    return map_frame(world_dir, number).frame


def _derive(world_dir: str, number: int, rev: str, name: str) -> np.ndarray:
    """Fields drawn from the stored ones: the coast's signed height, the
    hill shading, the lakes' shores (:func:`lake_sign`) and the Köppen
    classes."""
    if name in ("_signed", "_relief_height"):
        base = arrays(world_dir, number, ("elevation", "land"), rev)
        height = traced_coast_height if name == "_signed" else signed_height
        return height(base["elevation"], base["land"])
    if name == "_shade":
        signed = arrays(world_dir, number, ("_relief_height",), rev)["_relief_height"]
        return hill_shade(signed, _frame(world_dir, number).cell_km)
    if name in ("_atlas_coef", "_atlas_aux"):
        # The Shaded atlas's carved surface and its other fields, worked out
        # once on the whole frame so every tile reads the same carving.
        from .shaded_atlas import window_pack
        base = arrays(world_dir, number, ("_relief_height", "_signed"), rev)
        packed = dict(zip(("_atlas_coef", "_atlas_aux"),
                          window_pack(base["_relief_height"], base["_signed"],
                                      _frame(world_dir, number).cell_km)))
        other = "_atlas_aux" if name == "_atlas_coef" else "_atlas_coef"
        with _LOCK:
            _remember(_ARRAYS, (os.path.realpath(world_dir), int(number), rev, other),
                      packed[other], _ARRAY_BYTES)
        return packed[name]
    if name == "_lake_sign":
        fields = arrays(world_dir, number, LAKE_FIELDS, rev)
        return lake_sign(fields["elevation"], fields["lake"], fields.get("lake_depth_m"),
                         fields.get("lake_id"))
    if name == "_koppen":
        return koppen_classes(arrays(world_dir, number, VIEWS["koppen"]["fields"], rev),
                              _season_weights(world_dir))
    if name == "_natural":
        return natural_rgb(arrays(world_dir, number, NATURAL_FIELDS, rev),
                           _frame(world_dir, number).radius_km)
    if name == "_satellite":
        return satellite_albedo(arrays(world_dir, number, NATURAL_FIELDS, rev))
    if name in ("_canopy", "_canopy_ground"):
        from . import tree_canopy
        fields = arrays(world_dir, number, CANOPY_FIELDS, rev)
        frame = _frame(world_dir, number)
        if name == "_canopy":
            return tree_canopy.cover(fields, frame.cell_km)
        return tree_canopy.ground_rgb(fields, frame.radius_km)
    if name == "_vegetation":
        from .vegetation_types import classify_arrays
        fields = arrays(world_dir, number, VEGETATION_FIELDS, rev)
        return classify_arrays(
            land=fields["land"], elevation=fields["elevation"], biome_id=fields["biome_id"],
            temp_coldest=fields["temp_coldest"], temp_warmest=fields["temp_warmest"],
            precip_annual=fields["precip_annual"], canopy=fields["canopy"],
            seasonal_precip=np.stack([np.asarray(fields[f"season_{s}_precip_mm"], dtype=float)
                                      for s in SEASONS]))
    if name == "_airless":
        # A ring's strip beyond its field (world/ringworld.py).
        from .ringworld import frame_airless
        frame = _frame(world_dir, number)
        space = frame_airless(world_dir, frame)
        return np.zeros((frame.h, frame.w), dtype=bool) if space is None else space
    if name in ("_seismic", "_tsunami"):
        # The world's hazard rules on the continent's own fields
        # (world/hazard_maps.py through its field source).
        from . import hazard_maps
        from .field_source import ContinentFieldSource, WorldFieldSource
        source = ContinentFieldSource(WorldFieldSource(world_dir), number)
        product = (hazard_maps.seismic_from if name == "_seismic"
                   else hazard_maps.tsunami_from)(source)
        return np.asarray(product["classes"], dtype=np.int16)
    raise KeyError(name)


#: What the natural colour and the Satellite look read of the tiles.
NATURAL_FIELDS = ("biome_id", "canopy", "elevation", "land", "lake", "is_river", "snowpack_mm",
                  "temp_annual")
VEGETATION_FIELDS = ("land", "elevation", "biome_id", "temp_coldest", "temp_warmest",
                     "precip_annual", "canopy", *(f"season_{s}_precip_mm" for s in SEASONS))
#: What the Tree canopy's cover and bare ground read (world/tree_canopy.py).
CANOPY_FIELDS = NATURAL_FIELDS


def natural_rgb(fields: Mapping[str, np.ndarray], radius_km: float) -> np.ndarray:
    """The Natural colour view's ground and water colours on the frame, by
    the world's own reading (world/natural_colour.py ``native_rgb``) of the
    continent's biomes, canopy, snow, lakes and rivers; unshaded."""
    from .natural_colour import native_rgb
    data = {name: np.asarray(fields[name]) for name in NATURAL_FIELDS}
    data["land"] = data["land"].astype(bool)
    data["lake"] = data["lake"].astype(bool)
    data["is_river"] = data["is_river"].astype(bool)
    data["canopy"] = np.clip(np.asarray(data["canopy"], dtype=float), 0.0, 1.0)
    data["snowpack_mm"] = np.maximum(np.asarray(data["snowpack_mm"], dtype=float), 0.0)
    return native_rgb(data, radius_km=radius_km).astype(np.float32)


def satellite_albedo(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """The Satellite look's ground colour on the frame (world/satellite.py
    ``land_albedo``, carried a few cells out to sea), from the continent's
    biomes, canopy and snow."""
    from .satellite import extend_into_sea, land_albedo
    from .snow_reflection import reflection_fraction
    land = np.asarray(fields["land"], dtype=bool)
    albedo = land_albedo(fields["biome_id"], fields["canopy"], fields["elevation"], land,
                         snow=reflection_fraction(np.maximum(
                             np.asarray(fields["snowpack_mm"], dtype=float), 0.0)))
    return extend_into_sea(albedo, land).astype(np.float32)


def signed_height(elevation: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Height signed by the saved land: land at least half a metre above
    zero and sea half a metre below, so the coast traced at zero between
    cell centres agrees with the land every cell keeps."""
    elevation = np.asarray(elevation, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    return np.where(land, np.maximum(elevation, 0.5), np.minimum(elevation, -0.5)).astype(np.float32)


def traced_coast_height(elevation: np.ndarray, land: np.ndarray) -> np.ndarray:
    """A planar drawing's shore, bounded in the cells beside the coast.

    Raw heights put a shore beside metre-high land and deep water almost
    on cell centres, outlining the cells even at four pixels per cell.
    Use the height-relative, smoothed shore sign shared with traced water,
    with replicated frame edges, and retain a half-unit anchor of each kind.
    Only the drawing's coast changes; shade the original signed heights.
    All zero-crossing cell pairs have bounded values on both sides. Away
    from them the original magnitudes remain available to map styles.
    """
    from .upsample import SHORE_LEVEL_FLOOR, SHORE_LEVEL_SPAN_M, shore_sign
    land = np.asarray(land, dtype=bool)
    signed = signed_height(elevation, land)
    if land.all() or not land.any():
        return signed
    padded = np.pad(land, 1, mode="edge")
    h, w = land.shape
    coast = np.zeros(land.shape, dtype=bool)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            coast |= padded[dy:dy + h, dx:dx + w] != land
    shape = -shore_sign(signed, ~land, wrap=False)
    shape = np.where(land, np.maximum(shape, SHORE_LEVEL_FLOOR),
                     np.minimum(shape, -SHORE_LEVEL_FLOOR))
    return np.where(coast, shape * SHORE_LEVEL_SPAN_M, signed).astype(np.float32)


def hill_shade(height: np.ndarray, cell_km: float, *, exaggeration: float = 4.0) -> np.ndarray:
    """The map's one light (world/relief_light.py): four suns round the
    north-west, as the World map is lit, on square ``cell_km`` cells, 0..1;
    the sea floor is shaded more softly than the land. Twice the
    exaggeration one sun took, as four share its contrast. (One sun read
    north-up as south-up here, so continents were lit from the south-west.)"""
    from .relief_light import hillshade
    z = np.where(height > 0, height, height * 0.35).astype(np.float64)
    dy, dx = np.gradient(z, cell_km * 1000.0)
    return hillshade(dx, dy, exaggeration=exaggeration * 2.0).astype(np.float32)


def _season_weights(world_dir: str) -> np.ndarray:
    from .field_source import WorldFieldSource
    from .koppen import season_weights_from
    return season_weights_from(WorldFieldSource(world_dir))


def koppen_classes(fields: Mapping[str, np.ndarray], weights) -> np.ndarray:
    """Köppen codes of the fine cells, by the world's own rules
    (``koppen.classify_arrays``) on the continent's fine climate. The tiles
    keep each season's rain as a rate already; land with no seasonal pattern
    reads the year's rain in every season."""
    from .koppen import classify_arrays
    land = np.asarray(fields["land"], dtype=bool)
    annual = np.maximum(np.asarray(fields["precip_annual"], dtype=float), 0.0)
    seasonal_t = np.stack([np.asarray(fields[f"season_{s}_temperature"], dtype=float)
                           for s in SEASONS])
    seasonal_p = np.stack([np.maximum(np.asarray(fields[f"season_{s}_precip_mm"], dtype=float), 0.0)
                           for s in SEASONS])
    flat = seasonal_p.max(axis=0) <= 0
    seasonal_p = np.where(flat[None], np.maximum(annual, 1e-6)[None], seasonal_p)
    return classify_arrays(
        land=land, temp_annual=fields["temp_annual"], temp_warmest=fields["temp_warmest"],
        temp_coldest=fields["temp_coldest"], precip_annual=annual,
        aridity=fields["aridity"], seasonal_temperature=seasonal_t,
        seasonal_precip_raw=seasonal_p, season_weights=weights)


# ---------------------------------------------------------------------------
# The tile pyramid
# ---------------------------------------------------------------------------

def pyramid(width: int, height: int, extra: int = 0) -> Dict[str, Any]:
    """Tile levels over a ``width`` x ``height`` cell frame: pixels per cell
    at level 0 (the whole frame in one tile) and the deepest level, with
    ``extra`` levels more where finer detail is built
    (world/continent_detail.py ``extra_levels``)."""
    base = TILE_SIZE / float(max(width, height))
    deepest = max(0, int(math.ceil(math.log2(max(MAX_PIXELS_PER_CELL / base, 1.0)))))
    return {"tile_size": TILE_SIZE, "base_pixels_per_cell": base,
            "max_level": deepest + int(extra), "screen_levels": SCREEN_LEVELS}


def tile_window(width: int, height: int, level: int, x: int, y: int,
                extra: int = 0) -> Dict[str, float]:
    """A tile's place in cells: pixels per cell, and the cell-index position
    (centres at whole numbers) of its north-west pixel corner."""
    levels = pyramid(width, height, extra)
    deepest = levels["max_level"] + SCREEN_LEVELS
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= deepest:
        raise ValueError(f"tile level must be an integer from 0 to {deepest}")
    scale = levels["base_pixels_per_cell"] * 2 ** level
    columns = int(math.ceil(width * scale / TILE_SIZE))
    rows = int(math.ceil(height * scale / TILE_SIZE))
    if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the continent")
    return {"scale": scale, "x0": x * TILE_SIZE / scale - 0.5,
            "y0": y * TILE_SIZE / scale - 0.5, "columns": columns, "rows": rows}


def _pixel_cells(window: Mapping[str, float], halo: int = 0):
    step = 1.0 / window["scale"]
    offsets = (np.arange(-halo, TILE_SIZE + halo) + 0.5) * step
    return window["y0"] + offsets, window["x0"] + offsets


def sample(field: np.ndarray, rows: np.ndarray, cols: np.ndarray, *,
           nearest: bool = False) -> np.ndarray:
    """``field`` at fractional cell positions (centres at whole numbers,
    the grid of ``rows`` by ``cols``), edges clamped: the frame never wraps."""
    h, w = field.shape
    if nearest:
        r = np.clip(np.floor(rows + 0.5).astype(np.int64), 0, h - 1)
        c = np.clip(np.floor(cols + 0.5).astype(np.int64), 0, w - 1)
        return field[r[:, None], c[None, :]]
    r = np.clip(rows, 0, h - 1)
    c = np.clip(cols, 0, w - 1)
    r0 = np.minimum(np.floor(r).astype(np.int64), h - 2 if h > 1 else 0)
    c0 = np.minimum(np.floor(c).astype(np.int64), w - 2 if w > 1 else 0)
    r1 = np.minimum(r0 + 1, h - 1)
    c1 = np.minimum(c0 + 1, w - 1)
    fr = (r - r0)[:, None].astype(np.float32)
    fc = (c - c0)[None, :].astype(np.float32)
    f = np.asarray(field, dtype=np.float32)
    top = f[r0[:, None], c0[None, :]] * (1 - fc) + f[r0[:, None], c1[None, :]] * fc
    bottom = f[r1[:, None], c0[None, :]] * (1 - fc) + f[r1[:, None], c1[None, :]] * fc
    return top * (1 - fr) + bottom * fr


# ---------------------------------------------------------------------------
# Past the cells: zoomed in until a cell is a few pixels wide, a sampled
# field is a blur (heights) or a staircase (classes). The hill shading is
# then worked out at the tile's own pixels, from a smooth reading of the
# heights with the ground's roughness carried on below the cell, and class
# edges wander off the cells' sides. Every value is a function of the
# position on the frame, so neighbouring tiles and the levels above and
# below agree where they meet. The coast and the lakes' shores are drawn
# from the same ground, so they wander with it while every cell's centre
# keeps its own side. Drawing only: the saved fields and every reading are
# unchanged.
# ---------------------------------------------------------------------------

#: Tile pixels per cell from which the shading is worked out at the pixels.
REFINE_FROM = 2.0
#: The finest wave of carried roughness, in tile pixels.
REFINE_FINEST_PX = 2.5
#: The carried roughness's waves: the longest is a cell, each next one
#: this much shorter (not a power of two, so no wave lines up with the cells).
REFINE_STEP = 1.93
#: Each wave's height falls as its length to this power (a Hurst exponent,
#: as measured on real terrain), from this share of the cells' own
#: roughness at a cell's length.
REFINE_HURST = 0.75
REFINE_SHARE = 0.3
#: The least roughness carried on land, in metres a cell: a plain is not
#: drawn as glass.
REFINE_LEAST_M = 6.0
REFINE_SEED = 0x5EED
#: The coast and the lakes' shores past the cells (:func:`shore_wander`):
#: the cells' own line read at positions moved by smooth noise, this many
#: cells at a cell's wavelength, each shorter wave's move falling as its
#: length to this power: at 1 a finer wave bends the line as much for its
#: length as a longer one, and none folds it (at 0.32 and 0.9 a spit a
#: third of a cell wide broke in two in five of six places).
SHORE_WANDER = 0.25
SHORE_HURST = 1.0


def _hash_unit(ys: np.ndarray, xs: np.ndarray, seed: int) -> np.ndarray:
    """A hashed value in [0, 1) for each lattice point ``ys`` x ``xs``."""
    h = (ys.astype(np.int64).astype(np.uint64)[:, None] * np.uint64(0x9E3779B97F4A7C15)) \
        ^ (xs.astype(np.int64).astype(np.uint64)[None, :] * np.uint64(0xC2B2AE3D27D4EB4F)) \
        ^ np.uint64(seed & 0xFFFFFFFF)
    h ^= h >> np.uint64(29)
    h *= np.uint64(0xBF58476D1CE4E5B9)
    h ^= h >> np.uint64(32)
    return (h >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def gradient_noise(rows: np.ndarray, cols: np.ndarray, spacing: float, seed: int) -> np.ndarray:
    """Gradient noise, about -1 to 1, over the grid of absolute cell
    positions ``rows`` x ``cols`` (1-D each) on a lattice ``spacing`` cells
    apart: the same at a position whatever tile or level reads it."""
    gy = np.asarray(rows, dtype=np.float64) / spacing
    gx = np.asarray(cols, dtype=np.float64) / spacing
    y0 = np.floor(gy).astype(np.int64)
    x0 = np.floor(gx).astype(np.int64)
    ly = np.arange(int(y0.min()), int(y0.max()) + 2)
    lx = np.arange(int(x0.min()), int(x0.max()) + 2)
    angle = _hash_unit(ly, lx, seed) * (2.0 * math.pi)
    gcos, gsin = np.cos(angle), np.sin(angle)
    iy = y0 - ly[0]
    ix = x0 - lx[0]
    fy = (gy - y0)[:, None]
    fx = (gx - x0)[None, :]

    def corner(dy, dx):
        r = (iy + dy)[:, None]
        c = (ix + dx)[None, :]
        return gcos[r, c] * (fx - dx) + gsin[r, c] * (fy - dy)

    def fade(t):
        return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)

    uy, ux = fade(fy), fade(fx)
    top = corner(0, 0) * (1.0 - ux) + corner(0, 1) * ux
    bottom = corner(1, 0) * (1.0 - ux) + corner(1, 1) * ux
    return (top * (1.0 - uy) + bottom * uy) * 1.41


def _cubic_taps(positions: np.ndarray, start: int, count: int) -> list:
    """Cubic B-spline taps reading a window of ``count`` cells from cell
    ``start`` at ``positions`` (centres at whole numbers), edges clamped:
    for each of the four cells round a position, its index in the window
    and its weight. The surface they make has smooth slopes everywhere, so a
    one-cell channel is not shaded as a staircase of its cells."""
    p = np.clip(np.asarray(positions, dtype=np.float64), start, start + count - 1) - start
    i = np.floor(p).astype(np.int64)
    t = p - i
    return [(np.clip(i - 1, 0, count - 1), (1.0 - t) ** 3 / 6.0),
            (np.clip(i, 0, count - 1), (3.0 * t ** 3 - 6.0 * t ** 2 + 4.0) / 6.0),
            (np.clip(i + 1, 0, count - 1), (-3.0 * t ** 3 + 3.0 * t ** 2 + 3.0 * t + 1.0) / 6.0),
            (np.clip(i + 2, 0, count - 1), t ** 3 / 6.0)]


def _cubic_read(window: np.ndarray, row_taps: list, col_taps: list) -> np.ndarray:
    """``window`` read through the taps, summed in the same order for every
    pixel: a pixel's value does not depend on the window it is read in, so
    tiles and an export's bands drawn apart agree to the bit."""
    out = 0.0
    for rows, row_weight in row_taps:
        line = 0.0
        for cols, col_weight in col_taps:
            line = line + window[rows[:, None], cols[None, :]] * col_weight[None, :]
        out = out + line * row_weight[:, None]
    return out


def refined_shade(signed: np.ndarray, rows: np.ndarray, cols: np.ndarray, scale: float,
                  cell_km: float, seed: int = REFINE_SEED,
                  at: Optional[tuple] = None) -> Optional[np.ndarray]:
    """The hill shading at pixels of :func:`refined_relief`, or None."""
    relief = refined_relief(signed, rows, cols, scale, cell_km, seed, at=at)
    return None if relief is None else relief[0]


def shore_wander(rows: np.ndarray, cols: np.ndarray, scale: float,
                 at: Optional[tuple] = None, seed: int = REFINE_SEED) -> tuple:
    """Where the coast and the lakes' shores read the cells' own line for
    pixels at cell positions ``rows`` x ``cols`` (each 1-D; the result
    2-D), ``scale`` pixels a cell: moved by smooth noise of their position
    on the whole map (``at``, the same positions when the field is the
    whole map) in waves from a cell down to :data:`REFINE_FINEST_PX`
    pixels, scaled to nothing at each cell's centre. Moving where a line is
    read, rather than raising the ground under it, bends a channel or a
    spit a tenth of a cell wide as one piece: adding the ground's
    roughness to the heights broke such a run of cells into a string of
    ponds or of specks."""
    rows = np.asarray(rows, dtype=np.float64)
    cols = np.asarray(cols, dtype=np.float64)
    nr, nc = (rows, cols) if at is None else (np.asarray(at[0], dtype=np.float64),
                                              np.asarray(at[1], dtype=np.float64))
    dy = np.zeros((rows.size, cols.size))
    dx = np.zeros((rows.size, cols.size))
    wave = 1.0
    octave = 0
    while wave * scale >= REFINE_FINEST_PX and octave < 12:
        size = SHORE_WANDER * wave ** SHORE_HURST
        dy += size * gradient_noise(nr, nc, wave, seed + 4099 + 211 * octave)
        dx += size * gradient_noise(nr, nc, wave, seed + 4099 + 211 * octave + 97)
        wave /= REFINE_STEP
        octave += 1
    across = np.cos(np.pi * (nr - np.floor(nr + 0.5)))
    down = np.cos(np.pi * (nc - np.floor(nc + 0.5)))
    side = 1.0 - (across[:, None] * down[None, :]) ** 2
    return rows[:, None] + dy * side, cols[None, :] + dx * side


def refined_lake(lake: np.ndarray, positions: tuple) -> np.ndarray:
    """A lake's sign (:func:`lake_sign`, the field) read where the coast is
    read past the cells (:func:`refined_relief`'s positions), so its shore
    wanders as the coast does while every cell's centre keeps its side."""
    return _sample_at(np.asarray(lake, dtype=np.float32), *positions).astype(np.float32)


def carried_height(height: np.ndarray, carried: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Heights read between cell centres with the carried roughness on
    them, each pixel kept on its side of the coast."""
    raised = np.asarray(height, dtype=np.float32) + carried.astype(np.float32)
    return np.where(land, np.maximum(raised, 0.5), np.minimum(raised, -0.5)).astype(np.float32)


def refined_relief(signed: np.ndarray, rows: np.ndarray, cols: np.ndarray, scale: float,
                   cell_km: float, seed: int = REFINE_SEED,
                   at: Optional[tuple] = None) -> Optional[tuple]:
    """The hill shading at pixels (cell positions ``rows`` x ``cols``,
    ``scale`` pixels a cell) of the signed heights ``signed``, worked out at
    the pixels once a cell is :data:`REFINE_FROM` pixels or more across:
    the heights read smoothly between cell centres, with the cells' own
    roughness carried on in waves down to :data:`REFINE_FINEST_PX` pixels.
    Also the carried roughness itself, in metres a pixel, for the heights a
    view colours by (:func:`carried_height`), the coast's signed height at
    the pixels and the positions it was read at (:func:`shore_wander`, for
    :func:`refined_lake`): the cells' own line wandering below the cell
    in the same waves as the shading's roughness, every cell's centre on
    its own side. ``at`` gives the pixels' positions on
    the whole map's cells where ``signed`` is a window of it, so the waves
    are the same in every window. None nearer out, where the cells' own
    shading and coast are drawn."""
    if scale < REFINE_FROM:
        return None
    rows = np.asarray(rows, dtype=np.float64)
    cols = np.asarray(cols, dtype=np.float64)
    step = 1.0 / scale
    # A pixel more on every side, for the slopes at the tile's edge.
    hr = np.concatenate(([rows[0] - step], rows, [rows[-1] + step]))
    hc = np.concatenate(([cols[0] - step], cols, [cols[-1] + step]))
    ar, ac = (rows, cols) if at is None else (np.asarray(at[0], dtype=np.float64),
                                              np.asarray(at[1], dtype=np.float64))
    ar = np.concatenate(([ar[0] - step], ar, [ar[-1] + step]))
    ac = np.concatenate(([ac[0] - step], ac, [ac[-1] + step]))
    h, w = signed.shape
    r0 = max(int(math.floor(hr.min())) - 3, 0)
    r1 = min(int(math.ceil(hr.max())) + 4, h)
    c0 = max(int(math.floor(hc.min())) - 3, 0)
    c1 = min(int(math.ceil(hc.max())) + 4, w)
    window = np.asarray(signed[r0:r1, c0:c1], dtype=np.float64)
    wr = _cubic_taps(hr, r0, r1 - r0)
    wc = _cubic_taps(hc, c0, c1 - c0)
    z = _cubic_read(window, wr, wc)
    # The cells' roughness, metres a cell, eased over their neighbours; the
    # sea floor's is carried more softly, as it is shaded.
    gy, gx = np.gradient(window) if min(window.shape) > 1 else (np.zeros_like(window),) * 2
    rough = 0.5 * (np.abs(gy) + np.abs(gx))
    padded = np.pad(rough, 1, mode="edge")
    rough = sum(padded[1 + dy:padded.shape[0] - 1 + dy, 1 + dx:padded.shape[1] - 1 + dx]
                for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
    rough = np.where(window > 0, np.maximum(rough, REFINE_LEAST_M), 0.35 * rough)
    at = _cubic_read(rough, wr, wc)
    detail = np.zeros_like(z)
    wave = 1.0
    octave = 0
    while wave * scale >= REFINE_FINEST_PX and octave < 12:
        # Each wave's lattice is shifted off the cells' own, by its seed.
        shift = _hash_unit(np.array([octave]), np.array([seed]), seed)[0, 0] * 97.0
        detail += (REFINE_SHARE * wave ** REFINE_HURST) * gradient_noise(
            ar + shift, ac - shift, wave, seed + 7919 * octave)
        wave /= REFINE_STEP
        octave += 1
    carried = detail * at
    shade = hill_shade((z + carried).astype(np.float32), cell_km / scale)
    # The coast: the cells' own signed heights read where shore_wander
    # moves each pixel (exact at every centre).
    pr, pc = shore_wander(hr, hc, scale, at=(ar, ac), seed=seed)
    coast = _sample_at(window, pr - r0, pc - c0)
    return (shade[1:-1, 1:-1], carried[1:-1, 1:-1], coast[1:-1, 1:-1].astype(np.float32),
            (pr[1:-1, 1:-1], pc[1:-1, 1:-1]))


#: Close-up relief worked out once for a tile's picture and its coast
#: (GPU1, 6 Dec 2026: the coast request repeated the picture's
#: refined_relief, 73% of a tile). Kept on the coast's wider grid; the
#: picture reads the middle of it. A pixel's value does not depend on the
#: grid it is read in (_cubic_read, gradient_noise, shore_wander), so the
#: picture is the same to the bit (tests/test_continent_views.py).
_REFINED: "OrderedDict[tuple, tuple]" = OrderedDict()
_REFINED_KEEP = 12
_REFINING: Dict[tuple, threading.Lock] = {}


def _shared_relief(shared, relief, scale, cell_km):
    key, rows, cols, crop = shared
    with _LOCK:
        if key in _REFINED:
            _REFINED.move_to_end(key)
            fine = _REFINED[key]
            working = None
        else:
            working = _REFINING.setdefault(key, threading.Lock())
    if working is not None:
        try:
            with working:
                with _LOCK:
                    fine = _REFINED.get(key)
                if fine is None:
                    fine = refined_relief(relief, rows, cols, scale, cell_km)
                    with _LOCK:
                        _REFINED[key] = fine
                        while len(_REFINED) > _REFINED_KEEP:
                            _REFINED.popitem(last=False)
        finally:
            with _LOCK:
                if _REFINING.get(key) is working and not working.locked():
                    del _REFINING[key]
    if fine is None or not crop:
        return fine
    inner = (slice(crop, -crop), slice(crop, -crop))
    shade, carried, coast, (pr, pc) = fine
    return shade[inner], carried[inner], coast[inner], (pr[inner], pc[inner])


def refine_ground(sampled: Dict[str, np.ndarray], fields: Mapping[str, np.ndarray],
                  rows: np.ndarray, cols: np.ndarray, scale: float, cell_km: float,
                  *, at=None, shared=None) -> None:
    """Read shade, height and both shores at the same close-up positions.
    ``shared`` is ``(key, rows, cols, crop)``: the relief worked out on that
    wider grid (once for every caller of ``key``), less ``crop`` pixels a side."""
    if "_signed" not in sampled and "_shade" not in sampled:
        return
    if shared is not None and at is None:
        fine = _shared_relief(shared, fields["_relief_height"], scale, cell_km)
    else:
        fine = refined_relief(fields["_relief_height"], rows, cols, scale, cell_km, at=at)
    if fine is None:
        return
    shade, carried, _, positions = fine
    if "_signed" in sampled:
        sampled["_signed"] = _sample_at(fields["_signed"], *positions)
        if "elevation" in sampled:
            sampled["elevation"] = carried_height(sampled["elevation"], carried,
                                                  sampled["_signed"] > 0)
    if "_shade" in sampled:
        sampled["_shade"] = shade.astype(np.float32)
    if "_lake_sign" in sampled:
        sampled["_lake_sign"] = refined_lake(fields["_lake_sign"], positions)


def atlas_ground(sampled: Dict[str, Any], fields: Mapping[str, np.ndarray], rows: np.ndarray,
                 cols: np.ndarray, scale: float, cell_km: float, *, at=None) -> None:
    """The Shaded atlas's light at the pixels (world/shaded_atlas.py): worked
    out at the pixels from the carved surface once a cell is
    :data:`REFINE_FROM` pixels or more, else read from the cells'."""
    if "_atlas_aux" not in sampled:
        return
    from .shaded_atlas import AUX, pixel_light
    if scale >= REFINE_FROM:
        sampled["_atlas_light"] = pixel_light(fields["_atlas_coef"], fields["_atlas_aux"],
                                              rows, cols, scale, cell_km, at=at)
    else:
        sampled["_atlas_light"] = sampled["_atlas_aux"][..., AUX.index("light")]
    sampled["_atlas_scale"] = float(scale)


#: Tile pixels per fine cell from which class edges are drawn smooth.
SMOOTH_CLASSES_FROM = 3.0

#: Points a side of a cell :func:`lake_sign` measures a lake's drawn area
#: by, as the relief sheet's 4x drawing measures it (world/upsample.py
#: ``upsample_water``).
LAKE_AREA_SAMPLES = 4
#: Fields a lake is traced from (:func:`lake_sign`).
LAKE_FIELDS = ("elevation", "lake", "lake_depth_m", "lake_id")


def lake_sign(elevation: np.ndarray, lake: np.ndarray, depth: Optional[np.ndarray] = None,
              lake_id: Optional[np.ndarray] = None) -> np.ndarray:
    """A sign on the cells whose zero, sampled between cell centres, is
    each lake's shore traced from the level its water stands at, as the
    World map's relief sheets trace it (world/upsample.py
    ``upsample_water``): positive on the water, negative on the ground.

    Sampled as a class, a lake was its cells: a one-cell lake a diamond, a
    large one a staircase along its cells' edges. The sign is each cell's
    depth, or its height above the water beside it (``level_sign``),
    smoothed as the sheets' shores are; each body of water (``lake_id``; a
    cell without one on its own) is then moved all round to the line that
    draws it within ``SHORE_AREA_RANGE`` of its cells' area, measured at
    :data:`LAKE_AREA_SAMPLES` points a side, so a one-cell lake is a
    rounded pool about as large as its cell. Every cell keeps its own side
    at its centre. A body touching the frame's edge is not resized: the
    frame holds only part of it."""
    import cv2
    from .upsample import (SHORE_AREA_RANGE, SHORE_AREA_SHIFT, SHORE_LEVEL_SPAN_M,
                           SHORE_SIGN_MARGIN, SHORE_SMOOTHING_CELLS, level_sign)
    wet = np.asarray(lake, dtype=bool)
    if not wet.any():
        return np.full(wet.shape, -1.0, dtype=np.float32)
    z = np.asarray(elevation, dtype=float)
    stands = (np.zeros(z.shape) if depth is None
              else np.maximum(np.asarray(depth, dtype=float), 0.0))
    level = np.where(wet, z + stands, np.nan)
    # The level of the water beside each dry cell: the highest of its
    # neighbours', so a bank between two lakes reads the nearer surface.
    padded = np.pad(level, 1, constant_values=np.nan)
    beside = np.full(z.shape, np.nan)
    rows, cols = z.shape
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            beside = np.fmax(beside, padded[dy:dy + rows, dx:dx + cols])
    height = np.where(wet, z - level, z - beside)
    height = np.where(np.isnan(height), SHORE_LEVEL_SPAN_M, height)
    sign = cv2.GaussianBlur(level_sign(height, wet).astype(np.float32), (0, 0),
                            SHORE_SMOOTHING_CELLS, borderType=cv2.BORDER_REPLICATE)
    sign = sign.astype(float)
    # Each body's cells and the dry cells beside it, keyed by the body of
    # the water cell nearest each.
    if lake_id is None:
        lake_id = np.full(z.shape, -1)
    ids = np.asarray(lake_id, dtype=np.int64)
    alone = int(max(ids.max(), 0)) + 1 + np.arange(z.size).reshape(z.shape)
    keys = np.where(wet, np.where(ids >= 0, ids, alone), -1)
    _distance, nearest = cv2.distanceTransformWithLabels(
        (~wet).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    wet_cells = np.flatnonzero(wet)
    # Labels number the water cells in row order (one label a zero pixel).
    label_key = np.concatenate(([-1], keys.ravel()[wet_cells]))
    zone = cv2.dilate(wet.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    zone_key = np.where(zone, label_key[nearest], -1)
    edge = np.zeros(z.shape, dtype=bool)
    edge[[0, -1], :] = True
    edge[:, [0, -1]] = True
    partial = np.unique(zone_key[edge & (zone_key >= 0)])
    # The sign at LAKE_AREA_SAMPLES points a side of every cell in the zone.
    zr, zc = np.nonzero(zone & ~np.isin(zone_key, partial))
    if zr.size:
        n = LAKE_AREA_SAMPLES
        offsets = (np.arange(n) + 0.5) / n - 0.5
        oy, ox = np.meshgrid(offsets, offsets, indexing="ij")
        py = np.clip(zr[:, None] + oy.ravel()[None, :], 0, rows - 1)
        px = np.clip(zc[:, None] + ox.ravel()[None, :], 0, cols - 1)
        r0 = np.minimum(np.floor(py).astype(np.int64), max(rows - 2, 0))
        c0 = np.minimum(np.floor(px).astype(np.int64), max(cols - 2, 0))
        r1, c1 = np.minimum(r0 + 1, rows - 1), np.minimum(c0 + 1, cols - 1)
        fy, fx = py - r0, px - c0
        values = ((sign[r0, c0] * (1 - fx) + sign[r0, c1] * fx) * (1 - fy)
                  + (sign[r1, c0] * (1 - fx) + sign[r1, c1] * fx) * fy).ravel()
        sample_keys = np.repeat(zone_key[zr, zc], n * n)
        order = np.lexsort((-values, sample_keys))
        ranked, sorted_keys = values[order], sample_keys[order]
        bodies, first, available = np.unique(sorted_keys, return_index=True,
                                             return_counts=True)
        counted, cells = np.unique(keys[wet & ~np.isin(keys, partial)], return_counts=True)
        wanted = np.zeros(bodies.size, dtype=np.int64)
        wanted[np.searchsorted(bodies, counted)] = cells * n * n

        def drawing(count):
            # The threshold drawing ``count`` of a body's points: half way
            # between the last kept and the first left out.
            rank = np.clip(count - 1, 0, available - 1)
            last = ranked[first + rank]
            after = ranked[np.minimum(first + rank + 1, first + available - 1)]
            after = np.where(rank + 1 < available, after, last - 1.0)
            return np.where(count > 0, 0.5 * (last + after), ranked[first] + 1.0)

        low, high = SHORE_AREA_RANGE
        at_least = drawing(np.ceil(low * wanted).astype(np.int64))
        at_most = drawing(np.floor(high * wanted).astype(np.int64))
        threshold = np.clip(np.minimum(np.maximum(0.0, at_most), at_least),
                            -SHORE_AREA_SHIFT, SHORE_AREA_SHIFT)
        sign[zr, zc] -= threshold[np.searchsorted(bodies, zone_key[zr, zc])]
    sign = np.where(wet, np.maximum(sign, SHORE_SIGN_MARGIN), np.minimum(sign, -SHORE_SIGN_MARGIN))
    return sign.astype(np.float32)


def sample_classes(field: np.ndarray, rows: np.ndarray, cols: np.ndarray,
                   scale: float, at: Optional[tuple] = None) -> np.ndarray:
    """Classes at fractional cell positions. Zoomed in past
    :data:`SMOOTH_CLASSES_FROM` pixels a cell, each pixel takes the class
    whose share, interpolated between cell centres, is largest there, so a
    class edge is a curve rather than a staircase of cells; a cell's centre
    keeps its own class. ``at`` gives the pixels' positions on the whole
    map's cells (rows, cols) where ``field`` is a window of it, so the
    edges' wander is the same in every window (:func:`class_wander`)."""
    nearest = sample(field, rows, cols, nearest=True)
    if scale < SMOOTH_CLASSES_FROM:
        return nearest
    h, w = field.shape
    r0 = max(int(np.floor(rows.min())) - 2, 0)
    r1 = min(int(np.ceil(rows.max())) + 3, h)
    c0 = max(int(np.floor(cols.min())) - 2, 0)
    c1 = min(int(np.ceil(cols.max())) + 3, w)
    part = field[r0:r1, c0:c1]
    values = np.unique(part)
    if values.size == 1:
        return nearest
    # Where the shares are read: off the pixel by a wander that is nothing
    # at a cell's centre and most at its sides, so an edge leaves the
    # cells' sides and corners while every centre keeps its class.
    rr, cc = class_wander(np.asarray(rows, dtype=np.float64), np.asarray(cols, dtype=np.float64),
                          at=at)
    best = np.full(nearest.shape, -1.0, dtype=np.float32)
    out = nearest.copy()
    for value in values:
        weight = _sample_at((part == value).astype(np.float32), rr - r0, cc - c0)
        wins = weight > best
        out[wins] = value
        best = np.where(wins, weight, best)
    return out


#: How far a class edge wanders off the cells' sides, in cells, at waves of
#: about two cells, one and a half.
CLASS_WANDER = ((0.28, 2.1), (0.16, 0.93), (0.08, 0.47))


def class_wander(rows: np.ndarray, cols: np.ndarray, seed: int = REFINE_SEED,
                 at: Optional[tuple] = None) -> tuple:
    """The positions class shares are read at for pixels at cell positions
    ``rows`` x ``cols`` (each 1-D; the result 2-D): moved by smooth noise of
    their position on the whole map (``at``, the same positions when the
    field is the whole map), scaled to nothing at each cell's centre."""
    def towards_sides(p):
        return np.sin(np.pi * (p - np.floor(p + 0.5))) ** 2

    nr, nc = (rows, cols) if at is None else (np.asarray(at[0], dtype=np.float64),
                                              np.asarray(at[1], dtype=np.float64))
    dy = sum(a * gradient_noise(nr, nc, wave, seed + 31 * k)
             for k, (a, wave) in enumerate(CLASS_WANDER))
    dx = sum(a * gradient_noise(nr, nc, wave, seed + 31 * k + 17)
             for k, (a, wave) in enumerate(CLASS_WANDER))
    side = towards_sides(rows)[:, None] + towards_sides(cols)[None, :]
    side = np.minimum(side, 1.0)
    return rows[:, None] + dy * side, cols[None, :] + dx * side


def _sample_at(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """``field`` read between cell centres at 2-D positions, edges clamped."""
    h, w = field.shape
    r = np.clip(rows, 0, h - 1)
    c = np.clip(cols, 0, w - 1)
    r0 = np.minimum(np.floor(r).astype(np.int64), max(h - 2, 0))
    c0 = np.minimum(np.floor(c).astype(np.int64), max(w - 2, 0))
    r1 = np.minimum(r0 + 1, h - 1)
    c1 = np.minimum(c0 + 1, w - 1)
    fr = (r - r0).astype(np.float32)
    fc = (c - c0).astype(np.float32)
    top = field[r0, c0] * (1 - fc) + field[r0, c1] * fc
    bottom = field[r1, c0] * (1 - fc) + field[r1, c1] * fc
    return top * (1 - fr) + bottom * fr


# ---------------------------------------------------------------------------
# Finer detail where it is built (world/continent_detail.py)
# ---------------------------------------------------------------------------

def _detail(world_dir: str, number: int) -> Optional[Dict[str, Any]]:
    from .continent_detail import state
    return state(world_dir, number)


def _extra(detail: Optional[Mapping[str, Any]]) -> int:
    from .continent_detail import extra_levels
    return extra_levels(detail)


def _finer_at(detail: Optional[Mapping[str, Any]], scale: float, rows: np.ndarray,
              cols: np.ndarray) -> Optional[Mapping[str, Any]]:
    """The built finer level a block of pixels (Standard cell positions
    ``rows`` by ``cols``, ``scale`` pixels a Standard cell) is drawn from,
    or None: Standard's cells are no larger than its pixels, or no finer
    tile lies under it."""
    from .continent_detail import covers, level_for
    row = level_for(detail, scale)
    if row is None or not detail:
        return None
    r0, r1 = float(rows.min()) - 0.5, float(rows.max()) + 0.5
    c0, c1 = float(cols.min()) - 0.5, float(cols.max()) + 0.5
    if covers(row, r0, r1, c0, c1):
        return row
    # Fall back to the finest sparser tier that actually covers this view window.
    max_per = int(row["per"])
    for candidate in reversed(detail["levels"]):
        if int(candidate["per"]) >= max_per:
            continue
        if covers(candidate, r0, r1, c0, c1):
            return candidate
    return None


#: The shore filter, subcell sampling and shading reach beyond each block.
FINER_HALO = 5


def _finer_window(world_dir: str, number: int, rev: str, row: Mapping[str, Any],
                  rows: np.ndarray, cols: np.ndarray, names) -> tuple:
    """A built finer level's fields ``names`` over the cells under pixels at
    Standard positions ``rows`` by ``cols``, each cell no finer tile stores
    read from Standard (between its cells for measures, the nearest for
    classes), and the pixels' positions on the window."""
    from .continent_detail import feathered
    per = int(row["per"])
    f = row["step"].frame
    lrows = (np.asarray(rows, dtype=float) + 0.5) * per - 0.5
    lcols = (np.asarray(cols, dtype=float) + 0.5) * per - 0.5
    # The Shaded atlas's carving reads further round each cell.
    halo = FINER_HALO
    if "_atlas_aux" in names:
        from .shaded_atlas import CARVE_REACH
        halo = max(halo, CARVE_REACH)
    r0 = max(int(math.floor(float(lrows.min()))) - halo, 0)
    r1 = min(int(math.ceil(float(lrows.max()))) + halo + 1, f.h)
    c0 = max(int(math.floor(float(lcols.min()))) - halo, 0)
    c1 = min(int(math.ceil(float(lcols.max()))) + halo + 1, f.w)
    r1, c1 = max(r1, r0 + 1), max(c1, c0 + 1)
    stored = [name for name in dict.fromkeys(names) if not name.startswith("_")]
    # Faded into the level below at the built tiles' edge, as the exports
    # and the rivers read it (continent_detail.feathered).
    detail = _detail(world_dir, number) or {"levels": [row]}
    fields = feathered(world_dir, number, detail, row, (r0, r1, c0, c1), stored, rev)
    out: Dict[str, np.ndarray] = {}
    for name, value in fields.items():
        classed = name in _CLASS_FIELDS or not np.issubdtype(value.dtype, np.floating)
        out[name] = value if classed else np.asarray(value, dtype=np.float32)
    return out, lrows - r0, lcols - c0, per


def finer_sampled(world_dir: str, number: int, rev: str, row: Mapping[str, Any], view: str,
                  season: Optional[str], satellite: bool, drawn, rows: np.ndarray,
                  cols: np.ndarray, scale: float) -> Dict[str, np.ndarray]:
    """One of this module's views' fields ``drawn`` sampled at pixels, from a
    built finer level (the fields its derived readings are made from read
    with them, as a region's finer steps are drawn); the hazards' belts
    from Standard's whole frame."""
    from . import region_views as rv
    # The view's fields, and any other stored field drawn over it (the lakes).
    names = list(dict.fromkeys(rv._view_names(view, season, satellite) + list(drawn)
                               + (list(LAKE_FIELDS) if "_lake_sign" in drawn else [])))
    fields, wr, wc, per = _finer_window(world_dir, number, rev, row, rows, cols, names)
    rv._derived(fields, names, row["step"].frame.cell_km, world_dir,
                row["step"].frame.radius_km)
    fine_scale = scale / per
    out: Dict[str, np.ndarray] = {}
    # The pixels on the finer level's whole frame, for the drawing's waves.
    on_level = ((np.asarray(rows, dtype=float) + 0.5) * per - 0.5,
                (np.asarray(cols, dtype=float) + 0.5) * per - 0.5)
    for name in drawn:
        if name in ("_seismic", "_tsunami"):
            whole = arrays(world_dir, number, (name,), rev)[name]
            out[name] = sample_classes(whole, rows, cols, scale)
            continue
        if name not in fields:
            continue
        value = fields[name]
        if value.ndim == 3:
            out[name] = np.stack([sample(value[..., k], wr, wc) for k in range(value.shape[2])],
                                 axis=-1)
        elif name in _CLASS_FIELDS:
            out[name] = sample_classes(value, wr, wc, fine_scale, at=on_level)
        else:
            out[name] = sample(value, wr, wc)
    refine_ground(out, fields, wr, wc, fine_scale, row["step"].frame.cell_km, at=on_level)
    atlas_ground(out, fields, wr, wc, fine_scale, row["step"].frame.cell_km, at=on_level)
    return out


#: What a Köppen class is worked out from (``koppen_classes``).
KOPPEN_INPUTS = ("land", "precip_annual", "temp_annual", "temp_warmest", "temp_coldest",
                 "aridity", *(f"season_{s}_temperature" for s in SEASONS),
                 *(f"season_{s}_precip_mm" for s in SEASONS))


def finer_point(world_dir: str, number: int, fx: float, fy: float,
                names: Iterable[str]) -> Optional[Dict[str, Any]]:
    """The cell of the finest built level at fractions (fx, fy) of the
    frame: its level, row and column, frame, and the values of ``names``
    there (``_koppen`` worked out on its own climate); None where no finer
    tile stores it."""
    from .continent_detail import covers, feathered, read
    detail = _detail(world_dir, number)
    if not detail:
        return None
    names = list(dict.fromkeys(names))
    stored = [name for name in names if not name.startswith("_")]
    if "_koppen" in names:
        stored = list(dict.fromkeys(stored + list(KOPPEN_INPUTS)))
    for row in reversed(detail["levels"]):
        f = row["step"].frame
        r = min(f.h - 1, int(fy * f.h))
        c = min(f.w - 1, int(fx * f.w))
        if not covers(row, r / row["per"], (r + 1) / row["per"], c / row["per"],
                      (c + 1) / row["per"]):
            continue
        _fields, known = read(row, (r, r + 1, c, c + 1), ("land",))
        if not bool(known[0, 0]):
            continue
        # The cell as the map draws it, faded into the level below near
        # the built tiles' edge.
        fields = feathered(world_dir, number, detail, row, (r, r + 1, c, c + 1), stored)
        if "_koppen" in names:
            fields["_koppen"] = koppen_classes(fields, _season_weights(world_dir))
        return {"level": row["level"], "row": r, "col": c, "frame": f,
                "values": {name: fields[name][0, 0] for name in names if name in fields}}
    return None


def finer_ground(world_dir: str, number: int, rev: str, row: Mapping[str, Any],
                 rows: np.ndarray, cols: np.ndarray, scale: float) -> Dict[str, np.ndarray]:
    """The map's own ground at pixels from a built finer level: heights,
    the signed coast, light and lakes (traced, :func:`lake_sign`), as the
    catalogue views lay theirs."""
    sampled = finer_sampled(world_dir, number, rev, row, "relief", None, False,
                            ("elevation", "_signed", "_shade", "_lake_sign"), rows, cols, scale)
    signed = sampled["_signed"]
    return {"elevation": sampled["elevation"], "signed": signed, "land": signed > 0,
            "shade": sampled["_shade"], "lake": sampled["_lake_sign"] > 0.0}


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------

#: The sea under a non-relief view: quiet, shaded by its floor.
SEA_RGB = np.array((214, 224, 230), dtype=np.float32)
#: A ring's strip beyond its field on a stretched view (off its scale).
STRIP_RGB = np.array((122, 122, 128), dtype=np.float32)
STRIP_LABEL = "Exposed to space beyond the field"


def _hex(colour: str) -> Tuple[int, int, int]:
    colour = colour.lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def _cmap(name: str, values: np.ndarray, low: float, high: float) -> np.ndarray:
    from matplotlib import colormaps
    t = np.clip((values - low) / (high - low), 0.0, 1.0)
    return colormaps[name](t)[..., :3].astype(np.float32) * 255.0


def _rain_rgb(values: np.ndarray) -> np.ndarray:
    from .render import (PRECIPITATION_BOUNDS_MM, PRECIPITATION_COLORS,
                         PRECIPITATION_OVER_COLOR)
    table = np.array([_hex(c) for c in PRECIPITATION_COLORS] + [_hex(PRECIPITATION_OVER_COLOR)],
                     dtype=np.float32)
    band = np.clip(np.searchsorted(PRECIPITATION_BOUNDS_MM, values, side="right") - 1,
                   0, len(table) - 1)
    return table[band]


def _class_rgb(values: np.ndarray, table: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.int64)
    known = (values >= 0) & (values < len(table))
    out = np.empty(values.shape + (3,), dtype=np.float32)
    out[...] = (171, 180, 188)
    out[known] = table[values[known]]
    return out


def _plate_rgb(ids: np.ndarray) -> np.ndarray:
    from matplotlib.colors import to_rgb
    from .render import PLATE_COLOURS
    palette = np.array([to_rgb(colour) for colour in PLATE_COLOURS],
                       dtype=np.float32) * 255.0
    return palette[np.mod(np.asarray(ids, dtype=np.int64), len(PLATE_COLOURS))]


def koppen_table() -> np.ndarray:
    from .koppen import KOPPEN_CLASSES
    return np.array([row[2] for row in KOPPEN_CLASSES], dtype=np.float32)


def lithology_table() -> np.ndarray:
    from .lithology import ROCKS
    return np.array([_hex(row[4]) for row in ROCKS], dtype=np.float32)


def bedrock_table() -> np.ndarray:
    from .surface import BEDROCK_COLORS
    return np.asarray(BEDROCK_COLORS, dtype=np.float32)


#: Still water over relief, on the viewers' tiles and the exports alike.
LAKE_RGB = np.array((122, 168, 196), dtype=np.float32)
#: What a view's lakes are drawn from, beside its own fields.
LAKE_INK = ("lake", "_lake_sign")
#: The views that paint their own water: natural colour, in the colours of the ground.
OWN_WATER = frozenset({"natural_colour"})


def draw_lakes(rgb: np.ndarray, lake: np.ndarray, shade: np.ndarray) -> np.ndarray:
    """A view's colours with its lakes over them, in the light they lie in."""
    return np.where(np.asarray(lake, dtype=bool)[..., None],
                    LAKE_RGB * (0.88 + 0.16 * shade[..., None]), rgb)


def _field_names(view: str, season: Optional[str]) -> Tuple[str, ...]:
    if view not in VIEWS:
        raise ValueError(f"{view!r} is not on continent maps yet")
    if season is not None and (not VIEWS[view].get("seasonal") or season not in SEASONS):
        raise ValueError("a season is one of " + ", ".join(SEASONS))
    names = list(VIEWS[view]["fields"])
    if season is not None:
        names[0] = (f"season_{season}_temperature" if view == "temperature"
                    else f"season_{season}_precip_mm")
    return tuple(names)


def colour(view: str, values: Mapping[str, np.ndarray], land: np.ndarray, shade: np.ndarray,
           season: Optional[str] = None, *, style: str = "natural",
           scale: Optional[Tuple[float, float]] = None,
           shallows: str = "glow", biome_tint: Optional[tuple] = None,
           canopy_opacity: Optional[int] = None) -> np.ndarray:
    """RGB (0..255, float) of sampled fields for one view; ``scale`` is a
    :data:`STRETCHED` view's range on this map (:func:`stretched_range`).
    Relief colours its sea by the World map's Shallows choice, from
    ``_sea_floor`` (a softened sea floor) where the caller samples one.
    The Tree canopy draws its crowns where ``values["_canopy_at"]`` holds
    the pixels' places (world/tree_canopy.py ``paint``), at
    ``canopy_opacity`` percent."""
    if view == "tree_canopy":
        from .tree_canopy import paint
        return paint(values, land, shade, opacity=canopy_opacity)
    lit = (0.62 + 0.5 * shade)[..., None]
    if view == "relief" and style == "shaded_atlas" and "_atlas_aux" in values:
        from .shaded_atlas import colour_relief
        return colour_relief(values, land, shallows=shallows,
                             scale_px=values.get("_atlas_scale", 1.0))
    if view == "relief":
        from .map_appearance import (land_ramp, ramp, ramp_stops, sea_colour_depth,
                                     sea_relief_shading)
        land_stops, sea_stops = ramp_stops(style)
        z = values["elevation"]
        floor = values.get("_sea_floor", z)
        sea = ramp(sea_colour_depth(np.minimum(floor, 0.0), shallows), sea_stops)
        rgb = np.where(land[..., None], land_ramp(z, land_stops), sea)
        relief = sea_relief_shading(shallows)
        sea_lit = 0.85 + 0.25 * (relief * shade + (1.0 - relief) * 0.75)
        rgb = rgb * np.where(land[..., None], lit, sea_lit[..., None])
        space = values.get("_airless")
        if space is not None and np.any(space):
            # A ring's strip beyond its field as the World map draws it
            # (world/flat_world.py ``draw_maps``): bare rock, the sea frozen.
            from .biomes import BIOME_COLORS, BIOME_INDEX
            space = np.asarray(space, dtype=bool)
            bare = np.asarray(BIOME_COLORS[BIOME_INDEX["polar_desert"]], dtype=np.float32)
            ice = np.asarray(BIOME_COLORS[BIOME_INDEX["ice_cap"]], dtype=np.float32)
            strip = np.where(land[..., None], bare, ice) * lit
            rgb = np.where(space[..., None], strip, rgb)
        return rgb
    sea = SEA_RGB * (0.9 + 0.12 * shade[..., None])
    name = _field_names(view, season)[0]
    if view == "temperature":
        low, high = scale or STRETCHED["temperature"]["range"]
        rgb = _cmap(STRETCHED["temperature"]["ramp"], values[name], low, high)
        space = values.get("_airless")
        if space is not None and np.any(space):
            # The strip beyond a ring's field is off the scale (its range is
            # the air's): drawn as its own grey, land and frozen sea alike.
            ground = (0.78 + 0.3 * shade)[..., None]
            drawn = np.where(land[..., None], rgb * ground, sea)
            return np.where(np.asarray(space, dtype=bool)[..., None], STRIP_RGB * ground, drawn)
    elif view == "precipitation":
        rgb = _rain_rgb(values[name])
    elif view == "koppen":
        rgb = _class_rgb(values["_koppen"], koppen_table())
    elif view == "bedrock":
        rgb = _class_rgb(values["bedrock_id"], bedrock_table())
    elif view == "rock_types":
        rgb = _class_rgb(values["lithology_id"], lithology_table())
    elif view == "plates":
        rgb = _plate_rgb(values["plate_id"])
        edge = values["plate_boundary_distance_km"] < 25.0
        rgb = np.where(edge[..., None], rgb * 0.45, rgb)
        sea = rgb * 0.55 + SEA_RGB * 0.45
        return np.where(land[..., None], rgb * lit, sea)
    elif view == "natural_colour":
        # The natural colour's own light (world/natural_colour.py ``paint``).
        return values["_natural"] * np.where(land, 0.78 + 0.30 * shade, 1.0)[..., None]
    elif view in ("seismic_hazard", "tsunami_exposure"):
        # A hazard's classes reach over the sea too (a seam, a coast's band).
        table = hazard_table(view)
        classes = np.asarray(values[name], dtype=np.int64)
        tinted = classes > 0
        base = np.where(land[..., None], LAND_RGB * (0.78 + 0.3 * shade[..., None]), sea)
        return np.where(tinted[..., None], _class_rgb(classes, table)
                        * (0.82 + 0.22 * shade[..., None]), base)
    elif view == "resources":
        # Offshore oil and gas is the one family under the sea: its class
        # tints the shelf as the World map's does (world/dynamic_map_paint.py).
        from .resources import OFFSHORE_KEYS, RESOURCE_INDEX
        classes = np.asarray(values[name], dtype=np.int64)
        rgb = _class_rgb(classes, resource_table())
        offshore = (~land) & np.isin(classes, [RESOURCE_INDEX[key] for key in OFFSHORE_KEYS])
        sea = np.where(offshore[..., None], sea * 0.45 + rgb * 0.55, sea)
    elif view in CLASS_TABLES:
        table = CLASS_TABLES[view]()
        # A Biomes-view strength below 100 blends that family toward land.
        # Absent, the table is the one the view already uses.
        if view == "biomes" and biome_tint:
            from .biome_tints import apply as apply_biome_tint
            table = apply_biome_tint(table, biome_tint)
        rgb = _class_rgb(values[name], table)
    elif view in SCALAR_RAMPS:
        ramp, low, high = SCALAR_RAMPS[view]
        rgb = _cmap(ramp, values[name], low, high)
    else:
        raise ValueError(f"{view!r} is not on continent maps yet")
    return np.where(land[..., None], rgb * (0.78 + 0.3 * shade[..., None]), sea)


def satellite_colour(values: Mapping[str, np.ndarray], land: np.ndarray) -> np.ndarray:
    """The Satellite look on the continent (world/satellite.py): the ground's
    photographic tones, the sea coloured by its depth and warmth, lakes as
    water with no outline, soft light from the north-west and the haze."""
    from .satellite import HAZE, HAZE_COLOUR, LAKE, LAND_RELIEF, SEA_RELIEF, sea_colour
    shade = np.asarray(values["_shade"], dtype=np.float32)
    warmth = np.clip((np.asarray(values["temp_annual"], dtype=np.float32) - 12.0) / 14.0, 0.0, 1.0)
    sea = sea_colour(np.minimum(values["elevation"], 0.0), warmth)
    rgb = np.where(land[..., None], values["_satellite"], sea)
    contrast = np.clip(shade - math.sin(math.radians(42.0)), -0.7, 0.4)
    rgb = rgb * (1.0 + np.where(land, LAND_RELIEF, SEA_RELIEF) * contrast)[..., None]
    lake = ((np.asarray(values["_lake_sign"]) > 0.0) if "_lake_sign" in values
            else (np.asarray(values["lake"]) > 0)) & land
    rgb = np.where(lake[..., None], np.asarray(LAKE, dtype=np.float32)
                   * (0.92 + 0.12 * shade)[..., None], rgb)
    return rgb * (1.0 - HAZE) + np.asarray(HAZE_COLOUR, dtype=np.float32) * HAZE


#: Land under a view that tints only some of it.
LAND_RGB = np.array((226, 220, 204), dtype=np.float32)


def biome_table() -> np.ndarray:
    from .biomes import BIOME_COLORS
    return np.asarray(BIOME_COLORS, dtype=np.float32)


def soil_table() -> np.ndarray:
    from .surface import SOIL_COLORS
    return np.asarray(SOIL_COLORS, dtype=np.float32)


def resource_table() -> np.ndarray:
    from .resources import RESOURCE_COLORS
    return np.asarray(RESOURCE_COLORS, dtype=np.float32)


def vegetation_table() -> np.ndarray:
    from .vegetation_types import VEGETATION_CLASSES
    table = np.tile(LAND_RGB, (max(row[3] for row in VEGETATION_CLASSES) + 1, 1))
    for row in VEGETATION_CLASSES:
        table[row[3]] = row[2]
    return table


def volcanic_table() -> np.ndarray:
    """The Volcanoes view's ground tints, by class value (1-based kinds)."""
    from .geosite_specs import KIND_COLOURS, VOLCANO_VIEW_KINDS
    table = np.tile(LAND_RGB, (len(VOLCANO_VIEW_KINDS) + 1, 1))
    for value, kind in enumerate(VOLCANO_VIEW_KINDS, 1):
        tint = np.array(_hex(KIND_COLOURS[kind]), dtype=np.float32)
        table[value] = LAND_RGB * 0.62 + tint * 0.38
    return table


def hazard_table(view: str) -> np.ndarray:
    from .hazard_maps import SEISMIC_CLASSES, TSUNAMI_CLASSES
    rows = SEISMIC_CLASSES if view == "seismic_hazard" else TSUNAMI_CLASSES
    table = np.tile(LAND_RGB, (max(row[3] for row in rows) + 1, 1))
    for row in rows:
        table[row[3]] = _hex(row[2])
    return table


#: Class views and their colour tables (the World map's own).
CLASS_TABLES = {"biomes": biome_table, "soils": soil_table, "resources": resource_table,
                "vegetation_types": vegetation_table, "volcanoes": volcanic_table}
#: Measure views: a colour ramp and its range.
SCALAR_RAMPS = {"soil_fertility": ("YlGn", 0.0, 1.0), "aridity": ("BrBG", 0.0, 2.0),
                "glacial": ("Blues", 0.0, 1.0), "karst": ("Purples", 0.0, 1.0),
                "farming": ("YlGn", 0.0, 1.0)}


_CLASS_FIELDS = frozenset(("land", "bedrock_id", "lithology_id", "plate_id", "_koppen",
                           "biome_id", "soil_id", "resource_primary_id", "volcanic_ground",
                           "_vegetation", "_seismic", "_tsunami", "lake"))


def _png(rgb: np.ndarray, outside: np.ndarray) -> bytes:
    from PIL import Image
    alpha = np.where(outside, 0, 255).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    return buffer.getvalue()


#: Off only to prove the shared relief draws the same picture.
SHARE_RELIEF = True


def _refined_key(world_dir, number, rev, detail, level, x, y, halo):
    # Finer detail adds levels, so it moves which cells a level's tile shows.
    return (os.path.realpath(world_dir), int(number), rev, detail and detail["revision"],
            level, x, y, halo)


def render_tile(world_dir: str, number: int, view: str, level: int, x: int, y: int, *,
                season: Optional[str] = None, rev: Optional[str] = None,
                variant: Optional[str] = None, choices=None,
                biome_tint: Optional[tuple] = None,
                canopy_opacity: Optional[int] = None, fields_only: bool = False) -> Optional[bytes]:
    """One tile of a view as PNG bytes: the views here by their own rules,
    every other catalogue view and style by the World map's painters
    (world/continent_catalog.py). ``choices`` are the World map key's
    (continent_catalog.Choices); the views here honour its class filter.
    ``canopy_opacity`` (percent) is the Tree canopy's alone."""
    if fields_only and view != "relief":
        return None
    from PIL import Image
    record = _record(world_dir, number)
    rev = rev or revision(world_dir, number, record)
    if view not in VIEWS:
        return _catalogue_tile(world_dir, number, view, level, x, y, season=season, rev=rev,
                               variant=variant, choices=choices)
    include = choices.include if choices is not None and view in CLASS_FILTERS else None
    detail = _detail(world_dir, number)
    from .presentation import look
    style, shallows, _rivers = look(world_dir)
    # The look is in the key: a tile kept in memory is the look it was drawn in.
    key = ("png", os.path.realpath(world_dir), int(number), rev, view, season, include,
           style, shallows, detail and detail["revision"], level, x, y)
    # Only a real tint changes the key, so an untinted tile stays the one
    # already kept for this look.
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
    frame = _frame(world_dir, number)
    window = tile_window(frame.w, frame.h, level, x, y, _extra(detail))
    satellite = view == "relief" and style == "satellite"
    names = list(_field_names(view, season)) + ["_signed", "_shade"]
    if view == "koppen":
        names = ["_koppen", "_signed", "_shade"]
    if satellite:
        names += ["_satellite", "lake", "temp_annual", "_lake_sign"]
    elif view not in OWN_WATER:
        names += LAKE_INK
    atlas = view == "relief" and style == "shaded_atlas"
    if atlas:
        names += ["_atlas_aux"]
    rows, cols = _pixel_cells(window)
    finer = _finer_at(detail, window["scale"], rows, cols)
    if finer is not None:
        # Finer detail is built here: the view drawn from it, Standard
        # standing in where no finer tile is.
        sampled = finer_sampled(world_dir, number, rev, finer, view, season, satellite, names,
                                rows, cols, window["scale"])
    else:
        fields = arrays(world_dir, number,
                        (*names, "_relief_height", *(("_atlas_coef",) if atlas else ())), rev)

        def sampled_field(name):
            value = fields[name]
            if value.ndim == 3:
                return np.stack([sample(value[..., k], rows, cols)
                                 for k in range(value.shape[2])], axis=-1)
            if name in _CLASS_FIELDS:
                return sample_classes(value, rows, cols, window["scale"])
            return sample(value, rows, cols)

        sampled = {name: sampled_field(name) for name in names if name in fields}
        halo = shore_halo(shallows, style)
        wide_rows, wide_cols = _pixel_cells(window, halo)
        refine_ground(sampled, fields, rows, cols, window["scale"], frame.cell_km,
                      shared=(_refined_key(world_dir, number, rev, detail, level, x, y, halo),
                              wide_rows, wide_cols, halo) if SHARE_RELIEF else None)
        atlas_ground(sampled, fields, rows, cols, window["scale"], frame.cell_km)
    land = sampled["_signed"] > 0
    if "elevation" not in sampled:
        sampled["elevation"] = sampled["_signed"]
    if view in STRIP_VIEWS:
        space = arrays(world_dir, number, ("_airless",), rev)["_airless"]
        if space.any():
            sampled["_airless"] = strip_at(space, rows, cols)
    if canopy:
        # The crowns are placed by position on the frame (world/tree_canopy.py).
        sampled["_canopy_at"] = (rows, cols, window["scale"],
                                 tree_canopy.seed(world_dir, ("continent", int(number))))
    outside = ((rows < -0.5) | (rows > frame.h - 0.5))[:, None] | \
              ((cols < -0.5) | (cols > frame.w - 0.5))[None, :]
    if fields_only:
        body = map_fields.sampled_block(sampled, land, outside, style, shallows, window["scale"], x, y)
        return _keep(key, body)
    if satellite:
        rgb = satellite_colour(sampled, land)
    else:
        scale = (continent_range(world_dir, number, view, season, rev)
                 if view in STRETCHED else None)
        rgb = colour(view, sampled, land, sampled["_shade"], season, style=style, scale=scale,
                     shallows=shallows, biome_tint=biome_tint, canopy_opacity=canopy_opacity)
        if include is not None:
            rgb = hide_classes(world_dir, view, rgb, sampled[class_field(view)], land,
                               sampled["_shade"], include)
        if view not in OWN_WATER:
            rgb = draw_lakes(rgb, (sampled["_lake_sign"] > 0.0) & land, sampled["_shade"])
    # Pixels past the frame's edge are left clear.
    alpha = np.where(outside, 0, 255).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    body = buffer.getvalue()
    return _keep(key, body)


#: The views that draw a ring's strip beyond its field as its own.
STRIP_VIEWS = ("relief", "temperature")


def strip_at(space: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """A frame's strip mask (``_airless``) at the pixels' fractional cell
    rows and columns: every pixel a strip cell reaches, so no pixel blending
    the vacuum's cold into the air's is drawn on the air's scale."""
    return sample(np.asarray(space, dtype=np.float32), rows, cols) > 0.0


def _catalogue_tile(world_dir: str, number: int, view: str, level: int, x: int, y: int, *,
                    season: Optional[str], rev: str, variant: Optional[str],
                    choices=None) -> bytes:
    from . import continent_catalog as cc
    if season is not None and season not in SEASONS:
        raise ValueError("a season is one of " + ", ".join(SEASONS))
    choices = choices or cc.DEFAULT_CHOICES
    detail = _detail(world_dir, number)
    key = ("png", os.path.realpath(world_dir), int(number), rev, view, season, variant, choices,
           cc.view_source_stamp(world_dir, view), detail and detail["revision"], level, x, y)
    hit = _cached(key)
    if hit is not None:
        return hit
    frame = _frame(world_dir, number)
    window = tile_window(frame.w, frame.h, level, x, y, _extra(detail))
    rows, cols = _pixel_cells(window)
    target = cc.continent_target(world_dir, number, rev)
    rgb = cc.paint_block(target, view, rows, cols, window["scale"], variant=variant,
                         season=season, choices=choices)
    outside = ((rows < -0.5) | (rows > frame.h - 0.5))[:, None] | \
              ((cols < -0.5) | (cols > frame.w - 0.5))[None, :]
    body = _png(rgb, outside)
    return _keep(key, body)


#: Pixels a coast tile is traced past its edge, under its neighbour's.
COAST_HALO = 4


def shore_halo(shallows: str, style: str) -> int:
    """Pixels round a tile its coast is sampled over: the coast's own halo,
    and as far out as the ripple lines reach where the look draws them."""
    from .map_appearance import coast_ripples
    from .map_tiles import ripple_reach
    lines = 0 if style == "satellite" else coast_ripples(shallows)
    return COAST_HALO + (ripple_reach(lines) if lines else 0)


def shore_paths(signed: np.ndarray, halo: int, shallows: str, style: str) -> List[Dict[str, Any]]:
    """A tile's coast (``signed`` sampled ``halo`` pixels round it, land
    above zero) as paths in tile pixels: the coastline, traced COAST_HALO
    pixels past the tile's edge, and the World map's ripple lines out to sea
    (world/map_tiles.ripple_lines) where the Shallows choice draws them."""
    import contourpy
    from .map_appearance import coast_ripples
    from .map_tiles import ripple_ink, ripple_lines
    cut = halo - COAST_HALO
    coast = signed[cut:signed.shape[0] - cut, cut:signed.shape[1] - cut] if cut else signed
    paths = []
    if coast.min() < 0 < coast.max():
        for points in contourpy.contour_generator(z=coast).lines(0.0):
            if len(points) < 2:
                continue
            points = points + 0.5 - COAST_HALO
            paths.append({"d": " ".join(f"{'M' if i == 0 else 'L'}{px:.2f},{py:.2f}"
                                        for i, (px, py) in enumerate(points)),
                          "kind": "coastline"})
    lines = 0 if style == "satellite" else coast_ripples(shallows)
    if lines:
        paths.extend(ripple_lines(signed, np.ones(signed.shape, dtype=bool), halo, lines,
                                  ripple_ink(style), TILE_SIZE))
    return paths


def render_geography(world_dir: str, number: int, level: int, x: int, y: int, *,
                     rev: Optional[str] = None) -> bytes:
    """One tile's coast as SVG path data in tile pixels (JSON bytes),
    traced from the same samples the tiles are painted from, and under the
    Ripple lines shallows the World map's water lines along it."""
    from .presentation import look
    record = _record(world_dir, number)
    rev = rev or revision(world_dir, number, record)
    detail = _detail(world_dir, number)
    style, shallows, _rivers = look(world_dir)
    key = ("json", os.path.realpath(world_dir), int(number), rev, detail and detail["revision"],
           style, shallows, level, x, y)
    hit = _cached(key)
    if hit is not None:
        return hit
    frame = _frame(world_dir, number)
    window = tile_window(frame.w, frame.h, level, x, y, _extra(detail))
    halo = shore_halo(shallows, style)
    rows, cols = _pixel_cells(window, halo)
    whole = arrays(world_dir, number, ("_signed",), rev)["_signed"]
    # Pick the same source level as the colour tile. Its extra tracing
    # samples must not pick a neighbour's finer level instead.
    tile_rows, tile_cols = _pixel_cells(window)
    finer = _finer_at(detail, window["scale"], tile_rows, tile_cols)
    if finer is not None:
        # The coast traced on the finer ground where it is built.
        signed = finer_ground(world_dir, number, rev, finer, rows, cols,
                              window["scale"])["signed"]
    else:
        # Zoomed in past the cells, the coast the tiles' ground is coloured
        # by (refined_relief); nearer out, the cells' own.
        fields = arrays(world_dir, number, ("_signed", "_relief_height"), rev)
        sampled = {"_signed": sample(whole, rows, cols)}
        refine_ground(sampled, fields, rows, cols, window["scale"], frame.cell_km,
                      shared=(_refined_key(world_dir, number, rev, detail, level, x, y, halo),
                              rows, cols, 0) if SHARE_RELIEF else None)
        signed = sampled["_signed"]
    # A crisp island's edge exact at every pixel (world/crisp_coasts.py).
    from .crisp_coasts import drawn_coast, world_edges
    shapes, radius_km = world_edges(world_dir)
    if shapes:
        # Longitudes unwrapped about the frame's centre, so none jumps a
        # turn of the world between two cells.
        flat = np.nan_to_num(frame.lat_deg)
        flon = (np.nan_to_num(frame.lon_deg) - frame.lon0 + 180.0) % 360.0 - 180.0 + frame.lon0
        near_r = np.clip(np.floor(rows + 0.5).astype(np.int64), 0, whole.shape[0] - 1)[:, None]
        near_c = np.clip(np.floor(cols + 0.5).astype(np.int64), 0, whole.shape[1] - 1)[None, :]
        signed = drawn_coast(signed, sample(flat, rows, cols), sample(flon, rows, cols),
                             flat[near_r, near_c], flon[near_r, near_c], whole[near_r, near_c] > 0,
                             shapes, radius_km, frame.cell_km)
    paths = shore_paths(signed, halo, shallows, style)
    body = json.dumps({"tile_size": TILE_SIZE, "paths": paths}, separators=(",", ":")).encode()
    return _keep(key, body)


# ---------------------------------------------------------------------------
# Map keys
# ---------------------------------------------------------------------------

#: Measure views drawn over the map's own range, not the world's: a region
#: a few degrees across drawn on the world's -45 to 35 °C was one flat
#: colour. Each with its ramp, the range it falls back on, the narrowest
#: span it is stretched to (so a nearly even map is not drawn as if it
#: varied) and its key's words.
STRETCHED: Dict[str, Dict[str, Any]] = {
    "temperature": {"ramp": "RdYlBu_r", "range": (-45.0, 35.0), "span": 6.0,
                    "label": "Mean temperature", "unit": "°C"},
}
#: The words of the measure views drawn over a fixed range (SCALAR_RAMPS),
#: each an index without a unit.
SCALAR_KEYS = {"soil_fertility": "Soil fertility",
               "aridity": "Aridity, rainfall over evaporation",
               "glacial": "Glacial legacy", "karst": "Cave potential",
               "farming": "Farming potential"}

_RANGES: "OrderedDict[tuple, Tuple[float, float]]" = OrderedDict()


def stretched_range(view: str, values: np.ndarray, land: np.ndarray,
                    airless: Optional[np.ndarray] = None) -> Tuple[float, float]:
    """A :data:`STRETCHED` view's range on a map: its land's 1st to 99th
    percentiles, out to whole units, at least the view's narrowest span.
    A ring's strip beyond its field (``airless``) is left out: its vacuum's
    cold would stretch the scale and flatten the air's own range."""
    row = STRETCHED[view]
    values = np.asarray(values, dtype=float)
    measured = np.asarray(land, dtype=bool) & np.isfinite(values)
    if airless is not None and (measured & ~airless).any():
        measured &= ~np.asarray(airless, dtype=bool)
    finite = values[measured]
    if not finite.size:
        return tuple(row["range"])
    low = math.floor(float(np.percentile(finite, 1.0)))
    high = math.ceil(float(np.percentile(finite, 99.0)))
    if high - low < row["span"]:
        low = math.floor(0.5 * (low + high) - row["span"] / 2.0)
        high = low + row["span"]
    return float(low), float(high)


def remember_range(key: tuple, measure) -> Tuple[float, float]:
    """A map's range for a view, measured once (``measure()``) and kept."""
    with _LOCK:
        if key in _RANGES:
            _RANGES.move_to_end(key)
            return _RANGES[key]
    value = measure()
    with _LOCK:
        _RANGES[key] = value
        while len(_RANGES) > 64:
            _RANGES.popitem(last=False)
    return value


def continent_range(world_dir: str, number: int, view: str, season: Optional[str],
                    rev: str) -> Tuple[float, float]:
    """A :data:`STRETCHED` view's range over the whole continent."""
    name = _field_names(view, season)[0]

    def measure():
        fields = arrays(world_dir, number, (name, "land", "_airless"), rev)
        return stretched_range(view, fields[name], fields["land"], fields["_airless"])
    return remember_range(("continent", os.path.realpath(world_dir), int(number), rev, view,
                           season), measure)


def _stops(cmap: str) -> List[str]:
    from .dynamic_map_controls import _colormap_stops
    return list(_colormap_stops(cmap))


def _hex_of(rgb) -> str:
    return "#%02x%02x%02x" % tuple(int(round(float(v))) for v in np.asarray(rgb).ravel()[:3])


def _present(values: np.ndarray, land: np.ndarray) -> List[int]:
    values = np.asarray(values)
    return [int(v) for v in np.unique(values[np.asarray(land, dtype=bool)]) if int(v) >= 0]


def _class_rows(view: str) -> Dict[int, Tuple[str, str]]:
    """A class view's colour and name by class value, as its tiles draw it."""
    if view == "koppen":
        from .koppen import KOPPEN_CLASSES
        return {k: (_hex_of(row[2]), f"{row[0]} {row[1]}") for k, row in enumerate(KOPPEN_CLASSES)}
    if view == "bedrock":
        from .surface import BEDROCK_NAMES
        table = bedrock_table()
        return {k: (_hex_of(table[k]), name) for k, name in enumerate(BEDROCK_NAMES)
                if k < len(table)}
    if view == "rock_types":
        from .lithology import ROCKS
        return {k: (row[4], row[1]) for k, row in enumerate(ROCKS)}
    if view == "vegetation_types":
        from .vegetation_types import VEGETATION_CLASSES
        return {row[3]: (_hex_of(row[2]), row[1]) for row in VEGETATION_CLASSES}
    if view == "volcanoes":
        from .geosite_specs import KIND_LABELS, LANDFORM_KINDS, VOLCANO_VIEW_KINDS
        table = volcanic_table()
        # Crater lakes, maars and mud volcanoes are sites, never ground.
        return {value: (_hex_of(table[value]), KIND_LABELS.get(kind, kind))
                for value, kind in enumerate(VOLCANO_VIEW_KINDS, 1) if kind not in LANDFORM_KINDS}
    if view in ("seismic_hazard", "tsunami_exposure"):
        from .hazard_maps import SEISMIC_CLASSES, TSUNAMI_CLASSES
        rows = SEISMIC_CLASSES if view == "seismic_hazard" else TSUNAMI_CLASSES
        return {row[3]: (row[2], row[1]) for row in rows}
    from .biomes import BIOME_NAMES
    from .resources import RESOURCE_NAMES
    from .surface import SOIL_NAMES
    names = {"biomes": BIOME_NAMES, "soils": SOIL_NAMES, "resources": RESOURCE_NAMES}[view]
    table = CLASS_TABLES[view]()
    return {k: (_hex_of(table[k]), name) for k, name in enumerate(names) if k < len(table)}


#: The Satellite look's sea, by depth: its ground is the ground's own
#: colour from orbit, which no ramp names, so the key lists its kinds.
SATELLITE_SEA = ((-120.0, "Shallow sea"), (-3500.0, "Deep sea"))
#: A class view's key lists a table this short whole.
SHORT_TABLE = 12


def native_key(view: str, season: Optional[str], values: Mapping[str, np.ndarray], *,
               style: str = "natural", satellite: bool = False,
               scale: Optional[Tuple[float, float]] = None,
               shallows: str = "glow") -> Dict[str, Any]:
    """The key of one of this module's views as the map draws it, in the
    World map key's own forms (web/map-legend.js): ``value_scale`` (a ramp
    and its range), ``entries`` (swatches) or ``legend`` (one of the World
    map's keys by name). ``values`` are the map's whole fields the key reads
    (:func:`key_fields`); ``scale`` a :data:`STRETCHED` view's range."""
    land = np.asarray(values["land"], dtype=bool)
    out: Dict[str, Any] = {"id": view, "title": VIEWS[view]["title"]}
    if view == "relief" and satellite:
        from .map_catalog import satellite_ground_swatches
        from .satellite import sea_colour
        depths = np.array([[depth for depth, _label in SATELLITE_SEA]])
        sea = np.asarray(sea_colour(depths, np.full(depths.shape, 0.5)))
        out["entries"] = [[_hex_of(sea[0, k]), label]
                          for k, (_depth, label) in enumerate(SATELLITE_SEA)]
        # The ground's kinds and the lakes, as the World map's key lists them.
        out["entries"] += [[colour, label] for label, colour in satellite_ground_swatches()]
    elif view == "relief":
        from .map_catalog import relief_scale_for
        out["value_scale"] = relief_scale_for(values["elevation"], land, style, shallows)
        if out["value_scale"] and np.any(values.get("_airless", False)):
            # The strip beyond a ring's field, as its tiles draw it.
            from .biomes import BIOME_COLORS, BIOME_INDEX
            out["value_scale"]["swatches"] = list(out["value_scale"].get("swatches") or []) + [
                {"label": label, "colour": _hex_of(BIOME_COLORS[BIOME_INDEX[biome]])}
                for label, biome in (("Bare rock", "polar_desert"), ("Sea ice", "ice_cap"))]
    elif view in STRETCHED:
        row = STRETCHED[view]
        low, high = scale or row["range"]
        out["value_scale"] = {"label": row["label"], "unit": row["unit"], "minimum": low,
                              "maximum": high, "gradient": _stops(row["ramp"]), "log": False}
        if np.any(values.get("_airless", False)):
            # The strip beyond a ring's field, drawn off the scale.
            out["value_scale"]["swatches"] = [{"label": STRIP_LABEL,
                                               "colour": _hex_of(STRIP_RGB)}]
    elif view == "precipitation":
        out["legend"] = "precipitation"
    elif view in SCALAR_RAMPS:
        ramp, low, high = SCALAR_RAMPS[view]
        out["value_scale"] = {"label": SCALAR_KEYS[view], "unit": "", "minimum": low,
                              "maximum": high,
                              "gradient": _stops(ramp), "log": False}
    elif view == "natural_colour":
        from .natural_colour import COLOUR_KEY
        out["entries"] = [[row["colour"], row["label"]] for row in COLOUR_KEY]
    elif view == "tree_canopy":
        from .tree_canopy import key_entries
        out["entries"] = key_entries()
    elif view == "plates":
        plates = _present(values["plate_id"], np.ones(land.shape, dtype=bool))
        # A label with a value to fill in carries it, so the key reads in the
        # reader's language.
        out["entries"] = [[_hex_of(_plate_rgb(np.array([value]))[0]), "Plate {number}",
                           {"number": value}] for value in plates[:24]]
        out["entries"].append(["#4a4a4a", "Plate boundary"])
    else:
        # A short table whole (a hazard's grades say what is absent too), a
        # long one as far as the map holds it.
        rows = _class_rows(view)
        # Offshore oil and gas is the resources' one class at sea.
        where = np.ones(land.shape, dtype=bool) if view == "resources" else land
        shown = (sorted(rows) if len(rows) <= SHORT_TABLE
                 else _present(values[class_field(view)], where))
        out["entries"] = [list(rows[value]) for value in shown if value in rows]
    return out


def key_fields(view: str, season: Optional[str]) -> Tuple[str, ...]:
    """The whole-map fields a view's key reads."""
    if view == "relief":
        return ("elevation", "land")
    if view == "plates":
        return ("plate_id", "land")
    if view in STRETCHED:
        return (_field_names(view, season)[0], "land")
    if view in CLASS_FILTERS or view in CLASS_TABLES:
        return (class_field(view), "land")
    return ("land",)


def continent_key(world_dir: str, number: int, view: str, *, season: Optional[str] = None,
                  variant: Optional[str] = None, choices=None) -> Dict[str, Any]:
    """The key of a continent view as its tiles draw it: this module's own
    views' (:func:`native_key`), every other's from the World map's
    painters (world/continent_catalog.py ``key``)."""
    from .presentation import load_presentation
    record = _record(world_dir, number)
    rev = revision(world_dir, number, record)
    if view not in VIEWS:
        from . import continent_catalog as cc
        if season is not None and season not in SEASONS:
            raise ValueError("a season is one of " + ", ".join(SEASONS))
        return cc.key(cc.continent_target(world_dir, number, rev), view, season=season,
                      variant=variant, choices=choices)
    _field_names(view, season)
    style = load_presentation(world_dir).get("map_style") or "natural"
    values = arrays(world_dir, number, key_fields(view, season)
                    + (("_airless",) if view in STRIP_VIEWS else ()), rev)
    scale = continent_range(world_dir, number, view, season, rev) if view in STRETCHED else None
    from .presentation import look
    return native_key(view, season, values, style=style,
                      satellite=view == "relief" and style == "satellite", scale=scale,
                      shallows=look(world_dir)[1])


def continent_heightmap(world_dir: str, number: int, bits: int = 16) -> tuple:
    """The continent's ground as a greyscale PNG (16-bit or 8-bit, as the
    World map's heightmap, world/heightmap.py) on its own equal-area plane,
    one pixel a Standard cell, with the scale that reads the greys back as
    metres in its text (as a region map's, world/region_views.py
    ``region_heightmap``); and that scale."""
    from .continents import _find, analyse
    from .heightmap import heightmap_levels, heightmap_png, heightmap_pnginfo
    record = _record(world_dir, number)
    continent = _find(analyse(world_dir), number)
    frame = _frame(world_dir, number)
    elevation = arrays(world_dir, number, ["elevation"], revision(world_dir, number, record))
    levels, scale = heightmap_levels(np.asarray(elevation["elevation"], dtype=float), int(bits))
    scale.update({"projection": "laea", "cell_m": round(frame.cell_km * 1000.0, 3),
                  "lat0": round(float(frame.lat0), 6), "lon0": round(float(frame.lon0), 6),
                  "detail": "standard"})
    from .flat_closer import sheet_facts
    if sheet_facts(frame) is not None:
        # A flat world's closer map: a window of its sheet, no projection.
        scale.update(sheet_facts(frame))
    buffer = io.BytesIO()
    heightmap_png(levels, scale).save(
        buffer, format="PNG", pnginfo=heightmap_pnginfo(scale, str(continent.get("name") or "")))
    return buffer.getvalue(), scale


# ---------------------------------------------------------------------------
# What the viewer is told
# ---------------------------------------------------------------------------

def describe(world_dir: str, number: int) -> Dict[str, Any]:
    """The frame, the tile pyramid, the views on offer and the catalogue
    views each stands for: what the browser needs to open a continent.

    Kept on disk among the world's answers (world/kept_answers.py) by its
    saved files and the running code: worked out afresh after the server
    let its readers go (world/read_caches.py), it took about 5 s on a Full
    world, the wait before the World map hands its zoom to a continent."""
    from .kept_answers import kept
    return kept(world_dir, "continent-map", lambda: _describe(world_dir, number),
                parts=int(number))


def _describe(world_dir: str, number: int) -> Dict[str, Any]:
    from .continents import analyse, _find, map_frame
    from .flat_closer import with_sheet
    from .continent_detail import summary
    record = _record(world_dir, number)
    continent = _find(analyse(world_dir), number)
    cf = map_frame(world_dir, number, record=record)
    frame = cf.frame
    detail = _detail(world_dir, number)
    finer = summary(world_dir, number, record)
    # Where each finer level is built, in Standard cells, so the viewer
    # knows where zooming in shows it.
    finer["coverage"] = {row["level"]: row["cores"] for row in (detail or {}).get("levels", [])}
    return {
        "number": int(number), "name": continent.get("name"),
        "status": record.get("status"), "revision": revision(world_dir, number, record),
        "frame": with_sheet(frame, {
            "lat0": frame.lat0, "lon0": frame.lon0, "radius_km": frame.radius_km,
            "cell_km": frame.cell_km, "width": frame.w, "height": frame.h,
            "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km,
            "reach_km": cf.reach_km}),
        **pyramid(frame.w, frame.h, _extra(detail)),
        "standard_max_level": pyramid(frame.w, frame.h)["max_level"],
        "detail": finer,
        "seasons": list(SEASONS),
        # Every view: this module's, then the World map's painters'
        # (world/continent_catalog.py), grouped as on the World map.
        **world_viewer(world_dir),
    }


_VIEWERS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()


def world_viewer(world_dir: str) -> Dict[str, Any]:
    """The views on offer and the catalogue views each stands for
    (continent_catalog.viewer), kept while none of the world's own files
    has changed: worked out afresh, it read some 180 of the world's files
    and was most of the two seconds a continent's description took, the
    wait before the World map hands its zoom to a continent."""
    from .continent_catalog import viewer
    root = os.path.realpath(world_dir)
    stamps = []
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.is_file():
                info = entry.stat()
                stamps.append((entry.name, info.st_mtime_ns, info.st_size))
    key = (root, tuple(sorted(stamps)))
    with _LOCK:
        if key in _VIEWERS:
            _VIEWERS.move_to_end(key)
            return _VIEWERS[key]
    made = viewer(world_dir, VIEWS, CATALOG_VIEWS)
    with _LOCK:
        _VIEWERS[key] = made
        while len(_VIEWERS) > 8:
            _VIEWERS.popitem(last=False)
    return made


def _names(rows, value) -> Optional[str]:
    return rows[value] if 0 <= int(value) < len(rows) else None


def read_cell(world_dir: str, number: int, fx: float, fy: float) -> Dict[str, Any]:
    """The fine cell at fractions (fx, fy) of the frame (of the finest level
    built there: ``level``, its row and column), and the world cell it lies
    in."""
    from .koppen import KOPPEN_CLASSES
    from .lithology import ROCKS
    from .surface import BEDROCK_NAMES
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        raise ValueError("the point is outside the continent's frame")
    rev = revision(world_dir, number)
    frame = _frame(world_dir, number)
    row = min(frame.h - 1, int(fy * frame.h))
    col = min(frame.w - 1, int(fx * frame.w))
    names = ("elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
             "precip_annual", "bedrock_id", "lithology_id", "plate_id", "_koppen",
             "snowpack_mm", "aridity")
    from .continent_generation import stored_fields
    surface = tuple(name for name in SURFACE_READINGS if name in stored_fields())
    names = names + surface
    # The finest level built there, else Standard.
    fine = finer_point(world_dir, number, fx, fy, names)
    level = "standard"
    if fine is not None:
        value, level, at = fine["values"], fine["level"], fine["frame"]
        row, col = fine["row"], fine["col"]
        lat, lon = (float(v) for v in at.inverse_km(at.x_min_km + (col + 0.5) * at.cell_km,
                                                    at.y_max_km - (row + 0.5) * at.cell_km))
        cell_km = at.cell_km
    else:
        fields = arrays(world_dir, number, names, rev)
        value = {name: fields[name][row, col] for name in names if name in fields}
        lat = float(frame.lat_deg[row, col])
        lon = float(frame.lon_deg[row, col])
        cell_km = frame.cell_km
    land = bool(value.get("land"))
    koppen = int(value["_koppen"]) if "_koppen" in value else -1
    out: Dict[str, Any] = {
        "number": int(number), "row": row, "col": col, "level": level,
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "cell_km": round(cell_km, 3), "land": land,
        "elevation_m": round(float(value["elevation"]), 1),
        "temperature_c": round(float(value["temp_annual"]), 2),
        "warmest_c": round(float(value["temp_warmest"]), 2),
        "coldest_c": round(float(value["temp_coldest"]), 2),
        "precipitation_mm": round(float(value["precip_annual"]), 1),
    }
    if land:
        rock = _names([r[1] for r in ROCKS], value["lithology_id"])
        out.update({"rock": rock, "bedrock": _names(BEDROCK_NAMES, value["bedrock_id"]),
                    "plate": int(value["plate_id"])})
        if koppen >= 0:
            out["koppen"] = {"code": KOPPEN_CLASSES[koppen][0], "name": KOPPEN_CLASSES[koppen][1]}
        out.update(_surface_reading(value))
    out["world_cell"] = world_cell_reading(world_dir, frame.radius_km, lat, lon)
    return out


def world_cell_reading(world_dir: str, radius_km: float, lat: float, lon: float
                       ) -> Dict[str, Any]:
    """The world cell holding a point, and what the world says there."""
    from .continent_tiles import WorldCrop
    path = os.path.join(world_dir, "world_data.npz")
    with np.load(path, allow_pickle=False) as data:
        height, width = data["elevation"].shape
        crop = WorldCrop(height, width, radius_km, 0, height, 0, width, {})
        wrow, wcol = (int(v) for v in crop.cell_of(lat, lon))
        world = {"row": wrow, "col": wcol,
                 "elevation_m": round(float(data["elevation"][wrow, wcol]), 1),
                 "temperature_c": round(float(data["temp_annual"][wrow, wcol]), 2),
                 "precipitation_mm": round(float(data["precip_annual"][wrow, wcol]), 1)}
        if "biome_id" in data.files:
            from .biomes import BIOME_NAMES
            biome = int(data["biome_id"][wrow, wcol])
            world["biome"] = _names(BIOME_NAMES, biome)
    return world


#: What a fine land cell's reading says of its surface and life (phase C5).
SURFACE_READINGS = ("biome_id", "canopy", "soil_id", "soil_fertility", "resource_primary_id",
                    "bio_realm", "farming_potential", "glacial_intensity")


def _surface_reading(value: Mapping[str, Any]) -> Dict[str, Any]:
    """A fine land cell's biome, canopy, soil, leading resource, realm of
    wild life and farming potential, named as the World map names them."""
    from .biomes import BIOME_NAMES
    from .resources import RESOURCE_NAMES
    from .surface import SOIL_NAMES
    out: Dict[str, Any] = {}
    if "biome_id" in value:
        out["biome"] = _names(BIOME_NAMES, value["biome_id"])
    if "canopy" in value:
        out["canopy"] = round(float(value["canopy"]), 3)
    if "soil_id" in value:
        out["soil"] = _names(SOIL_NAMES, value["soil_id"])
    if "soil_fertility" in value:
        out["soil_fertility"] = round(float(value["soil_fertility"]), 3)
    if "resource_primary_id" in value:
        out["resource"] = _names(RESOURCE_NAMES, value["resource_primary_id"])
    if "bio_realm" in value and int(value["bio_realm"]) >= 0:
        out["wildlife_realm"] = int(value["bio_realm"])
    if "farming_potential" in value:
        out["farming_potential"] = round(float(value["farming_potential"]), 3)
    if "glacial_intensity" in value:
        out["glacial_intensity"] = round(float(value["glacial_intensity"]), 3)
    return out


def overlays(world_dir: str, number: int) -> Dict[str, Any]:
    """The world's rivers near the continent, in latitude and longitude, for
    the browser to project through the frame, and the continent's own
    borders and routes (``settled``, phase C6: realm, state and county
    borders on the fine crests and rivers, and the roads, railways and sea
    lanes laid on the fine ground, in fractions of the frame, with their
    river crossings), laid on first read for a continent generated before
    them. The world's realm borders stand in only while they cannot be.

    Kept on disk among the world's answers, as :func:`describe`: 2.35 MB
    worked out again on every open (0.7 s on a Full world)."""
    from .kept_answers import kept
    return kept(world_dir, "continent-overlays", lambda: _overlays(world_dir, number),
                parts=int(number))


def _overlays(world_dir: str, number: int) -> Dict[str, Any]:
    from .continent_generation import reaches_path
    from .continent_peoples import read as read_places
    frame = _frame(world_dir, number)
    out = {"number": int(number), **overlays_near(world_dir, frame)}
    # The continent's own rivers, routed on its fine ground, as a region's
    # are: the world's run on cells ten times as wide, beside the valleys
    # the continent cut and over its finer ridges.
    rivers = own_rivers(reaches_path(world_dir, number), frame)
    if rivers is not None:
        out["rivers"] = []
        out["settled"] = {"rivers": rivers}
    places = read_places(world_dir, number)
    if places is not None:
        out["borders"] = []
        out["settled"] = {
            **out.get("settled", {}),
            "borders": places["borders"],
            "routes": [{"id": row["id"], "name": row["name"], "category": row["category"],
                        "kind": row["kind"], "rank": row["rank"], "path": row["path"]}
                       for row in places["routes"]],
            "crossings": [{"kind": row["kind"], "at": row["at"], "route": row["route"]}
                          for row in places["crossings"]],
        }
    return out


#: The screen pixels a continent or region map is seen whole across, on a
#: laptop: its world rivers are the ones that scale draws.
OVERLAY_VIEW_PX = 1400
#: The zooms (over the map seen whole) at which a map's own rivers are
#: chosen again for the scale (world/river_display.py drawn_lines). A river
#: first drawn at none of them is left out.
OWN_RIVER_ZOOMS = (1, 2, 4, 8, 16, 32)


#: Passes of the 1-2-1 easing a continent's or region's own reaches are
#: drawn with (:func:`_eased`): a fine cell's corner smoothed over about
#: two cells either side.
EASE_PASSES = 3


def _eased(points: np.ndarray, starts, counts, downstream=None) -> np.ndarray:
    """Each reach's points (``points[start:start + count]``) eased along
    itself by ``EASE_PASSES`` passes of 1-2-1 weights, its first and last
    point (a source, a confluence shared with the reach it joins, a mouth)
    held. The reach graph runs through its fine cells' centres, eight ways
    only: drawn as it is, a small stream crossing the cells at a slant was
    a stair of steps square and diagonal to the grid.

    Given each reach's ``downstream`` reach, one that joins it part-way
    along (a lake's outflow, world/continent_hydrology ``reach_graph``)
    ends on the point it meets there as eased, not the cell's centre."""
    out = points.copy()
    for start, count in zip(np.asarray(starts).tolist(), np.asarray(counts).tolist()):
        if count < 3:
            continue
        line = out[start:start + count]
        for _ in range(EASE_PASSES):
            line[1:-1] = 0.25 * line[:-2] + 0.5 * line[1:-1] + 0.25 * line[2:]
    if downstream is not None:
        starts = np.asarray(starts, dtype=np.int64)
        counts = np.asarray(counts, dtype=np.int64)
        for k, below in enumerate(np.asarray(downstream).tolist()):
            if below < 0 or below >= starts.size or counts[k] < 2:
                continue
            last = points[starts[k] + counts[k] - 1]
            span = points[starts[below]:starts[below] + counts[below]]
            if not len(span) or np.array_equal(span[0], last):
                continue
            hits = np.flatnonzero((span == last).all(axis=1))
            if hits.size:
                out[starts[k] + counts[k] - 1] = out[starts[below] + int(hits[0])]
    return out


def own_rivers(path: str, frame, *, region: bool = False) -> Optional[List[Dict[str, Any]]]:
    """A continent's or region's own reach graph (world/continent_hydrology
    ``reach_graph``) as lines in fractions of ``frame``, or None without
    one. Each carries its stroke weight and ``zoom``, the least zoom over
    the map seen whole (``OVERLAY_VIEW_PX`` across) whose scale draws it:
    seen whole the map shows its great rivers, and their tributaries come
    in as it is zoomed, as the World map's do. Each reach is eased along
    its cells (:func:`_eased`), its ends where they were, so a stream is
    drawn as a curve and not a stair of fine cells."""
    from .river_display import WINDOW_SPACING_PX, drawn_lines
    if not path or not os.path.isfile(path):
        return None
    names = ("points_km", "reach_start", "reach_count", "reach_order",
             "reach_discharge_m3s", "reach_drainage_km2", "reach_downstream")
    with np.load(path, allow_pickle=False) as data:
        if not all(name in data.files for name in names):
            return None
        arrays = {name: np.asarray(data[name]) for name in names}
    points = _eased(arrays["points_km"].astype(float), arrays["reach_start"],
                    arrays["reach_count"], arrays["reach_downstream"])
    whole_km_per_px = max(frame.w, frame.h) * float(frame.cell_km) / OVERLAY_VIEW_PX
    zoom = np.zeros(arrays["reach_start"].size)
    levels = (0.25, 0.5, 0.75, *OWN_RIVER_ZOOMS) if region else OWN_RIVER_ZOOMS
    spacing = WINDOW_SPACING_PX if region else None
    for level in reversed(levels):
        zoom[drawn_lines(arrays, whole_km_per_px / level, spacing_px=spacing)] = level
    fx = (points[:, 0] - frame.x_min_km) / (frame.cell_km * frame.w)
    fy = (frame.y_max_km - points[:, 1]) / (frame.cell_km * frame.h)
    rivers = []
    for start, count, order, flow, level in zip(
            arrays["reach_start"].tolist(), arrays["reach_count"].tolist(),
            arrays["reach_order"].tolist(), arrays["reach_discharge_m3s"].tolist(),
            zoom.tolist()):
        if count < 2 or level <= 0:
            continue
        span = slice(start, start + count)
        q = max(float(flow), 0.01)
        rivers.append({
            "points": [[round(a, 5), round(b, 5)] for a, b in zip(fx[span].tolist(), fy[span].tolist())],
            "weight": round(float(np.clip(0.48 + 0.18 * max(int(order), 1) + 0.16 * np.log10(q + 1),
                                          0.62, 2.8)), 2),
            "zoom": level if region else int(level),
        })
    return rivers


def overlays_near(world_dir: str, frame) -> Dict[str, Any]:
    """The world's rivers and realm borders near a frame (a continent's or a
    region map's), in latitude and longitude. The rivers are those the frame
    seen whole (``OVERLAY_VIEW_PX`` across) calls for (world/river_display.py)."""
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        height, width = data["elevation"].shape
        land = np.asarray(data["land"], dtype=bool)
        realm = np.asarray(data["realm"]) if "realm" in data.files else None

    def near(lat, lon):
        fx, fy = frame.fractions(np.asarray(lat), np.asarray(lon))
        return np.isfinite(fx) & (fx > -0.02) & (fx < 1.02) & (fy > -0.02) & (fy < 1.02)

    from .river_display import reaches_at
    from .sphere import Grid
    from .upsample import saved_river_reaches
    rivers: List[Dict[str, Any]] = []
    # The courses the World map draws (map_tiles), in sheet cell units.
    reaches = saved_river_reaches(world_dir, Grid(width, height, frame.radius_km))
    # A global frame has no cell size and is not a continent: every river.
    cell_km = getattr(frame, "cell_km", None)
    km_per_px = max(frame.w, frame.h) * float(cell_km) / OVERLAY_VIEW_PX if cell_km else 0.0
    for reach in reaches_at(reaches, km_per_px):
        geometry = reach.get("geometry_xy")
        points = np.asarray([] if geometry is None else geometry, dtype=float)
        if points.ndim != 2 or len(points) < 2:
            continue
        lon = points[:, 0] / width * 360.0 - 180.0
        lat = 90.0 - points[:, 1] / height * 180.0
        if not near(lat, lon).any():
            continue
        q = max(float(reach.get("mean_discharge_m3s") or 0.0), 0.01)
        order = max(int(reach.get("stream_order") or 1), 1)
        rivers.append({"points": [[round(a, 4), round(b, 4)] for a, b in zip(lat, lon)],
                       "weight": round(float(np.clip(0.48 + 0.18 * order + 0.16 * np.log10(q + 1),
                                                     0.62, 2.8)), 2)})
    borders: List[List[List[float]]] = []
    if realm is not None:
        borders = _realm_borders(realm, land, height, width, near)
    return {"rivers": rivers, "borders": borders}


def _realm_borders(realm: np.ndarray, land: np.ndarray, height: int, width: int,
                   near) -> List[List[List[float]]]:
    """Each realm's edge on land as lines between cell centres (contours of
    its share), cut where the land meets the sea so no border runs along a
    coast."""
    import contourpy
    lat_c = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon_c = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    lat2, lon2 = np.meshgrid(lat_c, lon_c, indexing="ij")
    close = near(lat2, lon2)
    rows = np.flatnonzero(close.any(axis=1))
    if rows.size == 0:
        return []
    r0, r1 = max(int(rows[0]) - 1, 0), min(int(rows[-1]) + 2, height)
    # Every column, padded by one each side so a border across the date
    # line is traced whole.
    cols = np.arange(-1, width + 1) % width
    held = realm[r0:r1][:, cols]
    ground = land[r0:r1][:, cols] & (held >= 0)
    out: List[List[List[float]]] = []
    for value in np.unique(held[ground]):
        share = np.ma.array((held == value).astype(float), mask=~ground)
        for line in contourpy.contour_generator(z=share).lines(0.5):
            if len(line) < 2:
                continue
            col = line[:, 0] - 1.0
            row = line[:, 1] + r0
            lat = 90.0 - (row + 0.5) * 180.0 / height
            lon = -180.0 + (col + 0.5) * 360.0 / width
            if not near(lat, lon).any():
                continue
            out.append([[round(float(a), 4), round(float(b), 4)] for a, b in zip(lat, lon)])
    return out
