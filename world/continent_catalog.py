"""Every World map view on a continent or region map (docs/continent-maps.md, C7).

The continent viewer (world/continent_views.py) draws a few views with rules
of its own. Every other catalogue view and the eight styles are drawn here,
by one path, with the World map's own painters, colour ramps and class
tables (world/dynamic_maps.py ``paint_view``), so a continent's view looks
like its world view:

1. **The view's fields, once, on the map's frame** (``bundle``). A *fine*
   view reads the map's own fields through its field source
   (world/field_source.py): the tiles' fine cells, and for an input the
   tiles do not keep, the world's value resampled (``world_detail_fields``).
   A view *at world detail* is computed on the world, as the World map
   computes it, and resampled smoothly into the frame
   (``field_source.resample_global``); its map key says so. Which is which
   is the table in docs/continent-maps.md (``DETAIL`` below). A fine view
   whose inputs turn out to be missing falls back to world detail and is
   reported so.
2. **Each tile** samples those fields at its pixels (classes with smooth
   edges, measures between cell centres; world/continent_views.py), lays
   them over the map's own fine ground (its heights, coast, lakes and
   light) and paints them with the World map's painter on the tile's own
   frame, a small equal-area frame of the tile's pixels, so the painters'
   neighbour rules and marks work as on the world. A few pixels' halo is
   painted and cut off, so no edge rule draws a tile's border.

A region map runs the same path: its views are computed on its first step's
whole frame and sampled at every zoom, the way its hazards are.

Nothing here writes: bundles and tiles are kept in memory a while.
"""

from __future__ import annotations

import hashlib
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple

import numpy as np

from .sheet_style import (CURRENT_ANOMALY_STOPS, PRESSURE_LAND_WASH, PRESSURE_SEA_WASH,
                          PRESSURE_STOPS, ramp_colours, ramp_gradient)

#: Pixels painted round a tile and cut off, so painters' edge rules (a
#: border drawn where a class meets the picture's edge) never show.
HALO_PX = 3
#: Whole-frame bundles kept, by bytes.
_BUNDLE_BYTES = 768 * 1024 ** 2
_LOCK = threading.RLock()
_BUNDLES: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_BUILDING: Dict[tuple, threading.Lock] = {}

FINE = "fine"
WORLD = "world"

#: How each catalogue view is drawn, by the classification in
#: docs/continent-maps.md: from the map's own fields, or at world detail.
#: Views world/continent_views.py draws itself are not listed.
DETAIL: Dict[str, str] = {
    # Terrain & geology
    "crust_history": FINE, "geological_survey": FINE, "rock_families": FINE,
    "coastal_landforms": FINE, "natural_regions": FINE, "ridge_systems": FINE,
    "ocean_crust_age": WORLD, "rugosity": FINE, "mantle_activity": WORLD,
    "dryland_landforms": FINE, "dune_fields": FINE, "landmark_sites": FINE,
    # Placed on the world's own reading grid (world/underworld.py), whose
    # caverns and passages a continent does not place again.
    "underworld": WORLD,
    # Climate & seasons
    "seasonal_range": FINE, "sea_ice": WORLD, "snow_depth": FINE, "snow_season": FINE,
    "monsoon": WORLD, "uv_exposure": FINE, "annual_insolation": WORLD, "isotherms": FINE,
    "annual_evaporation": WORLD,
    # Water & atmosphere
    "marine_zones": WORLD, "fisheries": WORLD, "drainage": FINE, "sea_level_scenario": FINE,
    "drainage_basins": FINE, "groundwater": FINE, "water_security": FINE,
    "moisture_provenance": WORLD, "stream_order": FINE, "floodplain_exposure": FINE,
    "river_regimes": FINE, "lake_regimes": FINE, "maritime_accessibility": WORLD,
    "tropical_cyclones": WORLD, "storm_climate": WORLD, "bathymetry": FINE,
    "seafloor": WORLD, "doldrums": WORLD, "bioluminescence": WORLD,
    "endorheic_basins": FINE, "waterways": FINE,
    # Life & settlement
    "realms": FINE, "states": FINE, "counties": FINE, "border_trade": FINE,
    "agricultural_calendar": FINE, "species_ranges": FINE, "biodiversity": FINE,
    "languages": FINE, "faiths": FINE, "ocean_biodiversity": WORLD,
    "biogeographic_regions": FINE, "human_migration": WORLD, "stone_age": WORLD,
    "bronze_age": WORLD, "iron_age": WORLD, "spheres_of_influence": WORLD,
    "bird_migration": WORLD, "whale_migration": WORLD, "settlement_distribution": FINE,
}

#: The World map's figures that are not dynamic views, drawn as a measure at
#: world detail with the ramp of the World map's own figure
#: (world/render.py): its field, colour ramp and range, and where it shows.
#: The winds and currents are painted with their sheets' own stops
#: (world/sheet_style.py), which the World map's tiles share.
FIGURES: Dict[str, Dict[str, Any]] = {
    "winds": {"title": "Pressure & winds", "group": "water_air", "cmap": "RdBu_r",
              "stops": PRESSURE_STOPS, "low": -16.0, "high": 16.0, "where": "all",
              "wash": {"sea": PRESSURE_SEA_WASH, "land": PRESSURE_LAND_WASH},
              "seasonal": True, "unit": "Pressure above or below average (hPa)"},
    "currents": {"title": "Ocean currents", "group": "water_air", "field": "sst_anomaly",
                 "cmap": "RdBu_r", "stops": CURRENT_ANOMALY_STOPS, "low": -6.0, "high": 6.0,
                 "where": "sea", "unit": "Sea warmer or colder than its latitude (°C)"},
    "tides": {"title": "Coastal tides", "group": "water_air", "field": "tidal_range_m",
              "cmap": "viridis", "low": 0.0, "high": None, "where": "all",
              "unit": "metres, low to high tide"},
    # Settlement suitability is the region maps' settlement rule on the
    # map's own ground (``_settlement_figure``); the world's where it cannot be.
    "civilization": {"title": "Settlement", "group": "life_society", "field": "suitability",
                     "cmap": "YlOrRd", "low": 0.0, "high": 1.0, "where": "land",
                     "unit": "settlement suitability", "detail": FINE},
}

#: Catalogue views that become another view or a projection on these maps:
#: (continent view, season, projection).
REPLACED: Dict[str, Tuple[str, Optional[str], Optional[str]]] = {
    "globes": ("relief", None, "orthographic"),
    "biome_key": ("biomes", None, None),
    "landmarks_routes": ("relief", None, None),
    "wind_midwinter": ("winds", "midwinter", None),
    "wind_spring": ("winds", "spring", None),
    "wind_midsummer": ("winds", "midsummer", None),
    "wind_autumn": ("winds", "autumn", None),
    "sailing_chart": ("winds", "midsummer", None),
}

#: Catalogue views whose classes are things the world lists (the World
#: map's drainage basins are its 32 largest watersheds), of which a
#: continent or region holds its own: classed here by the map's own
#: (``_own_basins``), the world's key and colour kept for those it lists.
OWN_CLASSES = frozenset(("drainage_basins",))
#: The most basins a map's key lists, as the World map's.
BASIN_CLASSES = 32

#: The eight styles of the World map's cartography folder.
STYLES = ("tolkien", "nautical", "modern", "political", "realms", "ink", "grimdark", "imhof")


def style_view(key: str) -> str:
    return f"style_{key}"


# ---------------------------------------------------------------------------
# The World map's per-view choices
# ---------------------------------------------------------------------------

#: The World map's parameters that change a view's fields (so its bundle),
#: and those that change only its paint.
FIELD_PARAMETERS = ("origin", "season", "direction", "sea_level_delta", "species",
                    "compare_species")
PAINT_PARAMETERS = ("palette", "land_fill")
#: The World map's context switches a tile honours. Its rivers, lakes,
#: labels and graticule are the map's own layers here (the bar's switches).
TILE_OVERLAYS = ("marine_sediments", "land_deposits", "ice_cover", "spread", "wild_crops",
                 "arid_support", "tracks", "active_only")


class Choices(NamedTuple):
    """What the author chose on the World map's key for a view, as a tile
    request carries it: the classes shown (None for the view's defaults),
    its parameters and its context switches, each as sorted pairs."""
    include: Optional[Tuple[str, ...]] = None
    parameters: Tuple[Tuple[str, str], ...] = ()
    overlays: Tuple[Tuple[str, bool], ...] = ()

    def fields_key(self) -> Tuple[Tuple[str, str], ...]:
        return tuple((k, v) for k, v in self.parameters if k in FIELD_PARAMETERS)


DEFAULT_CHOICES = Choices()


def choices_from_query(get: Callable[[str], Optional[str]], names) -> Choices:
    """A tile request's choices: ``include`` (class keys joined by commas,
    ``_none`` for none), ``p_<parameter>`` and ``o_<switch>`` (0 or 1).
    ``names`` are the request's parameter names."""
    raw = get("include")
    include = None
    if raw is not None:
        include = tuple(sorted({key for key in str(raw).split(",") if key and key != "_none"}))
    parameters, overlays = [], []
    for name in sorted(names):
        if name.startswith("p_") and name[2:] in FIELD_PARAMETERS + PAINT_PARAMETERS:
            parameters.append((name[2:], str(get(name) or "")))
        elif name.startswith("o_") and name[2:] in TILE_OVERLAYS:
            overlays.append((name[2:], str(get(name) or "") in ("1", "true")))
    return Choices(include, tuple(parameters), tuple(overlays))


def clean_choices(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Choices as an export request keeps them (JSON): ``include`` (a list,
    or None for the defaults), ``parameters`` and ``overlays``."""
    include = raw.get("include")
    parameters = raw.get("parameters") if isinstance(raw.get("parameters"), Mapping) else {}
    overlays = raw.get("overlays") if isinstance(raw.get("overlays"), Mapping) else {}
    return {
        "include": (sorted({str(key)[:80] for key in include})[:400]
                    if isinstance(include, (list, tuple)) else None),
        "parameters": {str(key): str(value)[:80] for key, value in parameters.items()
                       if str(key) in FIELD_PARAMETERS + PAINT_PARAMETERS},
        "overlays": {str(key): bool(value) for key, value in overlays.items()
                     if str(key) in TILE_OVERLAYS},
    }


def choices_from_record(record: Optional[Mapping[str, Any]]) -> Choices:
    if not record:
        return DEFAULT_CHOICES
    include = record.get("include")
    return Choices(None if include is None else tuple(sorted(include)),
                   tuple(sorted((record.get("parameters") or {}).items())),
                   tuple(sorted((record.get("overlays") or {}).items())))


def resolve(spec: Mapping[str, Any], choices: Optional[Choices]) -> Dict[str, Any]:
    """The classes, parameters and switches a view is painted with: the
    choices checked against the World map's spec, the defaults otherwise."""
    choices = choices or DEFAULT_CHOICES
    categories = spec.get("categories") or []
    # A map classed by its own basins still takes the World map's keys for
    # the ones it does not hold: the key's state is the World map's.
    valid = {row["key"] for row in categories} | set(spec.get("world_keys") or ())
    if choices.include is None:
        selected = {row["key"] for row in categories if row.get("default", True)}
    else:
        selected = set(choices.include)
        unknown = selected - valid
        if unknown:
            raise ValueError("unknown map classes: " + ", ".join(sorted(unknown)))
    parameters: Dict[str, str] = {}
    offered = {str(row.get("key")): row for row in spec.get("parameters") or []}
    for key, value in choices.parameters:
        row = offered.get(key)
        if row is None or value == "":
            continue
        options = {str(option.get("key")) for option in row.get("options") or []}
        if options and value not in options:
            raise ValueError(f"{key} must be one of " + ", ".join(sorted(options)))
        parameters[key] = value
    overlays = {row["key"]: bool(row.get("default", True)) for row in spec.get("overlays") or []
                if row["key"] in TILE_OVERLAYS}
    overlays.update({key: on for key, on in choices.overlays if key in overlays})
    return {"selected": selected, "parameters": parameters, "overlays": overlays}


def catalogue_titles() -> Dict[str, Tuple[str, str]]:
    """Every catalogue view's title and group, by its id."""
    from .map_catalog import STATIC_MAP_VIEWS, STYLE_TITLES
    out = {row["id"]: (row["title"], row["group"]) for row in STATIC_MAP_VIEWS}
    out.update({style_view(key): (title, "cartography") for key, title in STYLE_TITLES.items()})
    return out


def _offered(world_dir: str) -> Dict[str, bool]:
    """Which catalogue views the world's World map draws from its fields, as
    its kept catalogue (world/kept_answers.py) says, by view; nothing when
    none is kept. Listing a map's views used to work out every one of their
    full specs (species ranges, variant bounds, resampled fields) only to
    ask whether each exists: 3.7 s of a continent's 5 s description."""
    from .kept_answers import read_kept
    world_id = os.path.basename(os.path.realpath(world_dir))
    try:
        answer = read_kept(world_dir, "maps", parts=world_id)
    except (OSError, ValueError):
        answer = None
    rows = answer.get("views") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        return {}
    return {str(row["id"]): bool(row.get("dynamic")) for row in rows
            if isinstance(row, dict) and "id" in row}


def views(world_dir: str, *, region: bool = False) -> List[Dict[str, Any]]:
    """The views this path draws on a map of this world: the catalogue's
    dynamic views the world itself can draw, the figures and the styles,
    each with its title, group and detail."""
    from .dynamic_map_controls import dynamic_map_spec
    titles = catalogue_titles()
    offered = _offered(world_dir)
    out = []
    for view, detail in DETAIL.items():
        if view in offered:
            spec = offered[view]
        else:
            try:
                spec = dynamic_map_spec(world_dir, view)
            except (OSError, ValueError, KeyError):
                spec = None
        if not spec:
            continue
        title, group = titles.get(view, (view, "terrain"))
        out.append({"id": view, "title": title, "group": group, "detail": detail,
                    "seasonal": False})
    from .flat_closer import missing_figures
    absent = missing_figures(world_dir)
    for view, row in FIGURES.items():
        if view in absent:
            continue
        out.append({"id": view, "title": row["title"], "group": row["group"],
                    "detail": row.get("detail", WORLD), "seasonal": bool(row.get("seasonal"))})
    for key in STYLES:
        title, group = titles[style_view(key)]
        out.append({"id": style_view(key), "title": title, "group": group, "detail": FINE,
                    "seasonal": False})
    return out


# ---------------------------------------------------------------------------
# What a view is drawn on
# ---------------------------------------------------------------------------

class Target:
    """A continent or region map, as this path reads it.

    * ``key`` names it in the caches, with ``rev``, which changes whenever
      its tiles, its world or the drawing rules do.
    * ``source`` is the field source the views are computed from, on the
      frame ``compute`` (a continent's frame, a region's first step).
    * ``display`` is the frame its tiles are cut from (a region's finest).
    * ``ground(rows, cols, scale)`` gives the map's own fine heights, land,
      lakes and light at display positions; ``on_compute`` turns display
      positions into compute positions and pixels per compute cell.
    """

    def __init__(self, *, world_dir: str, key: tuple, rev: str, source, display,
                 ground: Callable, on_compute: Callable, style: str,
                 finer: Optional[Callable] = None):
        self.world_dir = os.path.realpath(world_dir)
        self.key = key
        self.rev = rev
        self.source = source
        self.display = display
        self.ground = ground
        self.on_compute = on_compute
        self.style = style
        #: ``finer(rows, cols, scale)``: the parts of a block of pixels a
        #: continent's built finer level draws (:func:`finer_parts`), or None.
        self.finer = finer

    @property
    def compute(self):
        return self.source.frame


def continent_target(world_dir: str, number: int, rev: Optional[str] = None) -> Target:
    from . import continent_views as cv
    from .field_source import ContinentFieldSource, WorldFieldSource
    from .presentation import load_presentation
    world_dir = os.path.realpath(world_dir)
    rev = rev or cv.revision(world_dir, number)
    frame = cv._frame(world_dir, number)

    def ground(rows, cols, scale):
        # Finer detail where it is built under the pixels: the coast, the
        # relief and the lakes under every view are its own.
        finer = cv._finer_at(cv._detail(world_dir, number), scale, rows, cols)
        if finer is not None:
            return cv.finer_ground(world_dir, number, rev, finer, rows, cols, scale)
        names = ("_signed", "_shade", "_lake_sign", "elevation")
        fields = cv.arrays(world_dir, number, (*names, "_relief_height"), rev)
        sampled = {name: cv.sample(fields[name], rows, cols) for name in names}
        cv.refine_ground(sampled, fields, rows, cols, scale, frame.cell_km)
        signed = sampled["_signed"]
        return {"elevation": sampled["elevation"], "signed": signed, "land": signed > 0,
                "shade": sampled["_shade"], "lake": sampled["_lake_sign"] > 0.0}

    style = load_presentation(world_dir).get("map_style") or "natural"

    def finer(rows, cols, scale):
        return finer_parts(world_dir, number, rev, frame, ground, style, rows, cols, scale)

    return Target(world_dir=world_dir, key=("continent", world_dir, int(number)), rev=rev,
                  source=ContinentFieldSource(WorldFieldSource(world_dir), number),
                  display=frame, ground=ground,
                  on_compute=lambda rows, cols, scale: (rows, cols, scale),
                  style=style, finer=finer)


#: Finer cells read round a finer tile for its views' fields, so the
#: neighbourhoods at its edge see the ground beyond it.
FINER_HALO_CELLS = 32


def finer_parts(world_dir: str, number: int, rev: str, display, ground: Callable, style: str,
                rows: np.ndarray, cols: np.ndarray, scale: float) -> List[tuple]:
    """The parts of a block of pixels (Standard positions ``rows`` by
    ``cols``, ``scale`` pixels a Standard cell) that a built finer level
    draws (world/continent_detail.py): for each of its tiles under them, the
    rows and columns of the block it holds and the target that tile's views
    are computed on (its cells and a halo round them). Empty where
    Standard's cells are no larger than the pixels, or no finer tile lies
    under them."""
    from . import continent_views as cv
    from .field_source import ContinentDetailFieldSource, WorldFieldSource
    detail = cv._detail(world_dir, number)
    row = cv._finer_at(detail, scale, rows, cols)
    if row is None:
        return []
    per = int(row["per"])
    f = row["step"].frame
    lrows = (np.asarray(rows, dtype=float) + 0.5) * per - 0.5
    lcols = (np.asarray(cols, dtype=float) + 0.5) * per - 0.5
    parts = []
    for tile in row["tiles"]:
        r0, r1, c0, c1 = tile["core"]
        inr = np.flatnonzero((lrows >= r0 - 0.5) & (lrows < r1 - 0.5))
        inc = np.flatnonzero((lcols >= c0 - 0.5) & (lcols < c1 - 0.5))
        if inr.size < 2 or inc.size < 2:
            continue
        h = FINER_HALO_CELLS
        bounds = (max(r0 - h, 0), min(r1 + h, f.h), max(c0 - h, 0), min(c1 + h, f.w))
        source = ContinentDetailFieldSource(WorldFieldSource(world_dir), number, row, bounds)

        def on_compute(prows, pcols, pscale, bounds=bounds, per=per):
            return ((np.asarray(prows, dtype=float) + 0.5) * per - 0.5 - bounds[0],
                    (np.asarray(pcols, dtype=float) + 0.5) * per - 0.5 - bounds[2],
                    pscale / per)

        target = Target(world_dir=world_dir,
                        key=("continent-detail", os.path.realpath(world_dir), int(number),
                             row["level"], tile["id"]),
                        rev=f"{rev}|{detail['revision']}", source=source, display=display,
                        ground=ground, on_compute=on_compute, style=style)
        parts.append((slice(int(inr[0]), int(inr[-1]) + 1),
                      slice(int(inc[0]), int(inc[-1]) + 1), target))
    return parts


def _finer_view(view: str) -> bool:
    """Whether a finer tile computes the view on its own ground: the views
    the map works out on its fields, but not those that read the whole
    continent (its own basins' classes, the sites placed on its ground, the
    settlements and border crossings it lays) or a figure of it."""
    if view.startswith("style_"):
        return True
    return (DETAIL.get(view) == FINE and view not in OWN_CLASSES and view not in SITE_VIEWS
            and view not in FIGURES and view not in ("border_trade", "settlement_distribution"))


# ---------------------------------------------------------------------------
# The view's fields on the whole frame
# ---------------------------------------------------------------------------

def _size(bundle: Mapping[str, Any]) -> int:
    return sum(int(v.nbytes) for v in bundle["fields"].values() if isinstance(v, np.ndarray))


def _defaults(spec: Mapping[str, Any]) -> Dict[str, str]:
    """The view's field parameters: the author's choices on the World map's
    key (``spec["chosen"]``, set by ``bundle``), else the view's defaults."""
    out = {"origin": "", "season": "annual", "direction": "outbound", "sea_level_delta": "0",
           "species": "", "compare_species": "none"}
    for parameter in spec.get("parameters") or []:
        key = str(parameter.get("key") or "")
        if key in out and parameter.get("default") not in (None, ""):
            out[key] = str(parameter["default"])
    out.update(spec.get("chosen") or {})
    return out


def _resampled(data, view: str, world_dir: str, variant: Optional[str],
               spec: Mapping[str, Any]) -> Dict[str, np.ndarray]:
    """The World map's own per-view field loading (dynamic_map_fields), at
    one pixel a cell, on whatever ``data`` is."""
    from .dynamic_map_fields import _resampled_fields
    p = _defaults(spec)
    bundle = _resampled_fields(data, view, 1, world_dir, variant or None, p["origin"] or None,
                               p["season"], p["direction"], p["sea_level_delta"],
                               p["species"], p["compare_species"])
    # Arrays, and the strokes some views draw (a scenario's routes) as they are.
    return {name: (np.asarray(bundle[name]) if isinstance(bundle[name], np.ndarray)
                   else bundle[name]) for name in bundle.files}


def _world_bundle(target: Target, view: str, variant: Optional[str],
                  spec: Mapping[str, Any]) -> Dict[str, np.ndarray]:
    """The view computed on the world and resampled into the frame."""
    from .field_source import resample_global
    path = os.path.join(target.world_dir, "world_data.npz")
    with np.load(path, allow_pickle=False) as data:
        native = _resampled(data, view, target.world_dir, variant, spec)
    grids = {name: value for name, value in native.items()
             if isinstance(value, np.ndarray) and value.ndim == 2}
    out = resample_global(grids, target.compute)
    # The strokes some views draw over their fields (a scenario's routes)
    # are the world's lines; the map's own roads and rivers stand for them.
    return out


def _rugosity(source) -> Dict[str, np.ndarray]:
    """Local relief (the 3 x 3 range) and slope on the frame's square cells."""
    data = source.fields(("elevation", "land"))
    z = np.asarray(data["elevation"], dtype=float)
    padded = np.pad(z, 1, mode="edge")
    near = [padded[1 + dy:1 + dy + z.shape[0], 1 + dx:1 + dx + z.shape[1]]
            for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    relief = np.maximum.reduce(near) - np.minimum.reduce(near)
    cell_m = float(source.frame.cell_km) * 1000.0
    dy, dx = np.gradient(z, cell_m)
    return {"local_relief_m": relief.astype(np.float32),
            "surface_slope": np.hypot(dx, dy).astype(np.float32)}


def _fine_bundle(target: Target, view: str, variant: Optional[str],
                 spec: Mapping[str, Any]) -> Dict[str, np.ndarray]:
    """The view from the map's own fields, by the world's own rules."""
    from .upsample import SCALED_VIEW_REGISTRY
    source = target.source
    data = source.fields()
    computed = SCALED_VIEW_REGISTRY[view].get("computed")
    land = np.asarray(data["land"], dtype=bool)
    base = {"elevation": np.asarray(data["elevation"], dtype=np.float32), "land": land}
    for name in ("lake", "is_river", "drainage_km2"):
        if name in data.files:
            base[name] = np.asarray(data[name])
    if computed in (None, "seasonal_range", "sea_level_scenario"):
        return {**base, **_resampled(data, view, target.world_dir, variant, spec)}
    if view == "rock_families":
        # The rock map's painter reads the cover and ice its patterns show.
        return {**base, **{name: np.asarray(data[name]) for name in
                           ("rock_family_id", "lithology_id", "surface_cover_id",
                            "present_ice_cover") if name in data.files}}
    if view in ("snow_depth", "snow_season"):
        from . import hazard_maps
        snow = hazard_maps.snow_from(source)
        name = "depth_class" if view == "snow_depth" else "season_class"
        return {**base, SCALED_VIEW_REGISTRY[view]["primary_field"]: np.asarray(snow[name])}
    if view in ("states", "counties"):
        from .political_maps import regions_from
        if not spec.get("categories"):
            raise ValueError("Create these divisions in Political hierarchy before opening this map")
        political = regions_from(source, view, land)
        # None where the world's divisions leave this land undivided.
        grid = (np.asarray(political["grid"]) if political
                else np.full(land.shape, -1, dtype=np.int32))
        return {**base, "political_division": grid}
    if view == "languages":
        from .culture_maps import language_regions_from
        regions = language_regions_from(source)
        if not regions:
            raise ValueError("this world has no languages to map")
        out = {**base, "language_family": np.asarray(regions["family_grid"])}
        for row, weight in zip(regions["categories"], regions["weights"]):
            out[f"language_weight_{row['value']}"] = np.clip(
                np.asarray(weight, dtype=np.float32), 0.0, 1.0)
        return out
    if view == "faiths":
        from .culture_maps import faith_regions_from
        regions = faith_regions_from(source)
        if not regions:
            raise ValueError("this world has no faiths to map")
        return {**base, "faith_region": np.asarray(regions["grid"])}
    if view == "ridge_systems":
        from .ridge_skeleton import ridge_systems_fields
        return {**base, **ridge_systems_fields(
            {"ridge_evidence": data["ridge_evidence"], "ridge_skeleton_id": data["ridge_skeleton_id"],
             "land": land})}
    if view == "rugosity":
        return {**base, **_rugosity(source)}
    if view == "coastal_landforms":
        return {**base, "coastal_class": _coast_classes(data)}
    if view == "landmark_sites":
        return {**base, "landmark_ground": np.zeros(land.shape, dtype=np.int16)}
    if view == "border_trade":
        return {**base, **_border_bundle(target, variant, data)}
    if view in PLANE_VIEWS:
        return {**base, **_plane_bundle(target, view, variant, spec, data)}
    if computed == "environment":
        # The elementwise readings only (DETAIL marks the rest at world
        # detail): the world's own recipe on the map's fields.
        from .environment_maps import calculate
        from .dynamic_map_types import _REQUIRED_FIELDS
        native = {name: np.asarray(data[name]) for name in _REQUIRED_FIELDS[view]}
        native.update({name: np.asarray(data[name]) for name in
                       SCALED_VIEW_REGISTRY[view].get("optional_fields", ()) if name in data.files})
        calculated = calculate(view, native, target.world_dir, source.radius_km)
        component = (str(_variant(view, variant)["field"]) if _variant(view, variant)
                     else SCALED_VIEW_REGISTRY[view]["primary_field"])
        values = np.asarray(calculated[component])
        if view == "endorheic_basins":
            # A closed hollow the map's own water fills is a basin the
            # world does not list: its terminus is the hollow's lake.
            from .continent_hydrology import FINE_ID_BASE
            own = land & (np.asarray(data["drainage_basin_id"], dtype=np.int64) >= FINE_ID_BASE)
            values = np.where(own, 2, values).astype(values.dtype)
        return {**base, component: values}
    raise ValueError(f"{view} has no fine recipe")


#: Views whose rules the world states on its own grid, run on the frame's
#: plane (world/measurements.py ``plane_of``): distances measured on it,
#: neighbourhoods between ground a world cell apart, the world's places put
#: where they are, and what is the world's alone (where a species is native,
#: the sea, a landmass's size) read from the world.
PLANE_VIEWS = frozenset(("floodplain_exposure", "water_security", "biodiversity",
                         "species_ranges", "uv_exposure", "dryland_landforms",
                         "settlement_distribution", "agricultural_calendar"))


def _plane_bundle(target: Target, view: str, variant: Optional[str],
                  spec: Mapping[str, Any], data) -> Dict[str, np.ndarray]:
    """A PLANE_VIEWS view's component on the target's compute frame."""
    from .measurements import plane_of
    from .upsample import SCALED_VIEW_REGISTRY
    source = target.source
    world = source.world
    plane = plane_of(source.frame, world.shapes()["elevation"][:2])
    if plane is None:
        raise ValueError(f"{view} is measured on a frame of square cells only")
    row = _variant(view, variant)
    component = str(row["field"]) if row else SCALED_VIEW_REGISTRY[view]["primary_field"]
    registry = SCALED_VIEW_REGISTRY[view]
    names = list(registry["required_fields"]) + [
        name for name in registry.get("optional_fields", ()) if name in data.files]
    if view == "settlement_distribution" and getattr(source, "rid", None):
        return {component: _region_settlements(source, np.asarray(data["land"], dtype=bool))}
    if view == "uv_exposure":
        from .uv_exposure import uv_source
        return {component: np.asarray(uv_source(source)[component])}
    if view == "biodiversity":
        from .biodiversity import biodiversity_plane
        return {component: np.asarray(biodiversity_plane(source, plane)[component])}
    if view == "species_ranges":
        from .biogeography import read_table
        from .species_ranges import Habitat, comparison_fields, saved_fields, suitability_fields
        p = _defaults(spec)
        realms = read_table(source.world_dir)
        home = Habitat(saved_fields(world.fields()), radius_km=world.radius_km, realms=realms)
        inputs = {"radius_km": source.radius_km, "plane": plane, "world": home,
                  "world_dir": source.world_dir}
        fields = saved_fields(data)
        if component == "species_suitability":
            out = suitability_fields(fields, p["species"] or None, **inputs)
        else:
            if p["compare_species"] == "none":
                raise ValueError("Choose a second species to compare habitat envelopes")
            out = comparison_fields(fields, p["species"] or None, p["compare_species"], **inputs)
        return {component: np.asarray(out[component])}
    native = {name: np.asarray(data[name]) for name in names}
    if view in ("water_security", "floodplain_exposure", "agricultural_calendar"):
        from .decision_maps import calculate_derived_map_fields
        out = calculate_derived_map_fields(view, native, world_dir=target.world_dir,
                                           radius_km=source.radius_km, plane=plane)
    else:
        from .environment_maps import calculate
        out = calculate(view, native, target.world_dir, source.radius_km, plane=plane)
    return {component: np.asarray(out[component])}


# ---------------------------------------------------------------------------
# Land-bound views at the map's own detail (C7, November 2026)
# ---------------------------------------------------------------------------

#: The finer maps' coast forms (``coast_kind``, world/regional_coasts.KINDS)
#: as the Coastal landforms view's classes (world/geosite_specs.COAST_KINDS).
COAST_FORM_KINDS = {1: "fjord", 2: "ria", 3: "estuary", 4: "barrier", 5: "lagoon",
                    6: "barrier", 7: "spit", 8: "cay", 9: "atoll", 10: "fringing_reef",
                    11: "barrier_reef", 12: "lagoon", 13: "fringing_reef", 14: "atoll"}
#: Views whose symbols are the world's sites, placed on the map's own ground.
SITE_VIEWS = frozenset(("coastal_landforms", "landmark_sites"))


def _coast_classes(data) -> np.ndarray:
    """The Coastal landforms view's ground on the map: each cell of a coast
    form the map's own coast built (its fjords, drowned valleys, estuaries,
    barriers, lagoons, spits, cays, atolls and reefs) as that form's class;
    the world draws none, its coast being too coarse for them."""
    from .geosite_specs import COAST_KINDS
    kind = (np.asarray(data["coast_kind"], dtype=np.int64) if "coast_kind" in data.files
            else np.zeros(np.shape(data["land"]), dtype=np.int64))
    table = np.zeros(max(COAST_FORM_KINDS) + 1, dtype=np.int16)
    for code, name in COAST_FORM_KINDS.items():
        table[code] = COAST_KINDS.index(name) + 1
    inside = (kind >= 0) & (kind < table.size)
    return np.where(inside, table[np.clip(kind, 0, table.size - 1)], 0).astype(np.int16)


_PLACED: "OrderedDict[tuple, list]" = OrderedDict()


def placed_sites(target: Target, view: str) -> List[Dict[str, Any]]:
    """The world's sites of a view's family on the map's own ground, kept
    with the map: each moved, within the world cell it stands for, to the
    fine cell that makes it (:func:`place_sites`)."""
    key = (target.key, target.rev, view)
    with _LOCK:
        if key in _PLACED:
            _PLACED.move_to_end(key)
            return _PLACED[key]
    from . import geosites
    from .geosite_maps import VIEW_FAMILIES
    from .geosite_specs import KIND_FAMILY
    families = set(VIEW_FAMILIES[view])
    rows = [row for row in geosites.world_geosites(target.world_dir).get("sites") or []
            if KIND_FAMILY.get(row.get("kind")) in families]
    data = target.source.fields(("elevation", "land", "lake", "is_river", "coast_kind",
                                 "wetland_water"))
    out = place_sites(rows, target.compute, data,
                      target.source.world.shapes()["elevation"][:2])
    with _LOCK:
        _PLACED[key] = out
        while len(_PLACED) > 16:
            _PLACED.popitem(last=False)
    return out


def place_sites(rows, frame, data, world_shape) -> List[Dict[str, Any]]:
    """Each site (``lat``, ``lon``, ``kind``) at the fine cell of ``frame``
    that makes it, searched within half a world cell of where the world
    puts it: a coastal landform on the map's own shore (on its own coast
    form when the map built one of that kind), a peak on the highest
    ground, a waterfall where a river drops most, an oasis on the nearest
    water, a depression on the lowest ground; a tepui, inselberg, mesa,
    cirque or tower karst on the highest ground, a canyon on its river's
    lowest reach, a salt flat on the lowest dry ground. A site the map's
    ground does not hold there keeps the world's place."""
    from .geosite_specs import KIND_FAMILY
    from .measurements import world_cell_span
    land = np.asarray(data["land"], dtype=bool)
    h, w = land.shape
    z = np.asarray(data["elevation"], dtype=np.float64)
    lake = (np.asarray(data["lake"], dtype=bool) if "lake" in data.files
            else np.zeros(land.shape, dtype=bool))
    river = (np.asarray(data["is_river"], dtype=bool) if "is_river" in data.files
             else np.zeros(land.shape, dtype=bool)) & land
    kind_of = (np.asarray(data["coast_kind"], dtype=np.int64) if "coast_kind" in data.files
               else np.zeros(land.shape, dtype=np.int64))
    wet = (np.asarray(data["wetland_water"]) > 0 if "wetland_water" in data.files
           else np.zeros(land.shape, dtype=bool)) & land
    padded = np.pad(land, 1, mode="edge")
    shore = np.zeros(land.shape, dtype=bool)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        shore |= padded[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] != land
    # How far each river cell drops to its lowest neighbour.
    zp = np.pad(z, 1, mode="edge")
    lowest = np.minimum.reduce([zp[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
                                for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    drop = np.where(river, z - lowest, -np.inf)
    reach = max(1, world_cell_span(frame, int(world_shape[0])) // 2)
    lat = np.array([float(row["lat"]) for row in rows], dtype=float)
    lon = np.array([float(row["lon"]) for row in rows], dtype=float)
    fx, fy = frame.fractions(lat, lon) if rows else (np.zeros(0), np.zeros(0))
    fx, fy = np.atleast_1d(fx), np.atleast_1d(fy)
    out = []
    for k, row in enumerate(rows):
        placed = dict(row)
        out.append(placed)
        if not (np.isfinite(fx[k]) and np.isfinite(fy[k])):
            continue
        r = int(math.floor(float(fy[k]) * h))
        c = int(math.floor(float(fx[k]) * w))
        if not (0 <= r < h and 0 <= c < w):
            continue
        r0, r1 = max(r - reach, 0), min(r + reach + 1, h)
        c0, c1 = max(c - reach, 0), min(c + reach + 1, w)
        window = (slice(r0, r1), slice(c0, c1))
        kind = str(row.get("kind"))
        family = KIND_FAMILY.get(kind)
        score = None
        if family == "coast":
            codes = [code for code, name in COAST_FORM_KINDS.items() if name == kind]
            own = np.isin(kind_of[window], codes)
            mask = own if own.any() else shore[window]
            score = np.where(mask, 0.0, -np.inf)
        elif kind in ("peak", "tepui", "inselberg", "mesa_country", "cirque", "karst_towers"):
            # A summit, a table, a dome or a crest: the highest ground.
            score = np.where(land[window], z[window], -np.inf)
        elif kind == "waterfall":
            score = drop[window]
        elif kind == "canyon":
            # The river at the bottom of the gorge: its lowest reach here.
            score = np.where(river[window], -z[window], -np.inf)
        elif kind in ("salt_flat", "cenote", "maar"):
            # A pan, a pit or a crater floor: the lowest dry ground.
            score = np.where(land[window] & ~lake[window], -z[window], -np.inf)
        elif kind == "crater_lake":
            score = np.where(lake[window], 0.0, -np.inf)
        elif kind == "oasis":
            score = np.where((lake | river | wet)[window] & land[window], 0.0, -np.inf)
        elif kind == "depression":
            score = np.where(land[window] & ~lake[window], -z[window], -np.inf)
        if score is None or not np.isfinite(score).any():
            continue
        if family == "coast" or kind in ("oasis", "crater_lake"):
            # The nearest such cell to where the world puts the site.
            rr, cc = np.indices(score.shape)
            near = np.hypot(rr + r0 + 0.5 - float(fy[k]) * h, cc + c0 + 0.5 - float(fx[k]) * w)
            score = np.where(np.isfinite(score), -near, -np.inf)
        best = np.unravel_index(int(np.argmax(score)), score.shape)
        rr, cc = int(best[0]) + r0, int(best[1]) + c0
        at_lat, at_lon = frame.lonlat_at((cc + 0.5) / w, (rr + 0.5) / h)
        placed["lat"] = float(at_lat)
        placed["lon"] = float(at_lon)
    return out


#: Border-trade components measured on the map's own frontiers and ground;
#: the rest follow goods across the world's whole network.
BORDER_FINE = ("border_friction_index", "border_crossing_proximity", "terrain_barrier_index",
               "climate_barrier_index")


def _border_bundle(target: Target, variant: Optional[str], data) -> Dict[str, np.ndarray]:
    """Border friction on the map's own frontiers: the world's border-trade
    rules (world/decision_maps.py ``border_trade_fields``) where the map's
    own settled realms meet, the distance to them measured on its plane
    (the world's own past its edge), and the terrain and climate barriers
    read on its own ground between cells a world cell apart. The road and
    port network the friction weighs is the world's, at world detail."""
    from .decision_maps import physical_barrier_fields
    from .environment_maps import plane_relief_and_slope
    from .measurements import joined_distance_km, plane_distance_km, plane_of
    row = _variant("border_trade", variant)
    component = str(row["field"]) if row else "border_friction_index"
    if component not in BORDER_FINE:
        raise ValueError(f"{component} follows goods across the world's whole network")
    source = target.source
    plane = plane_of(source.frame, source.world.shapes()["elevation"][:2])
    if plane is None or "realm" not in data.files:
        raise ValueError("border friction is measured on a frame of settled realms")
    land = np.asarray(data["land"], dtype=bool)
    lake = (np.asarray(data["lake"], dtype=bool) if "lake" in data.files
            else np.zeros(land.shape, dtype=bool))
    ground = land & ~lake
    shape = land.shape
    native = {name: np.asarray(data[name]) for name in
              ("elevation", "soil_rockiness", "aridity", "temp_coldest", "temp_warmest")}
    climate = physical_barrier_fields(native, shape, source.radius_km)["climate_barrier"]
    # The terrain barrier's slope, between ground a world cell apart.
    slope = plane_relief_and_slope(native["elevation"], plane)[1]
    rockiness = np.clip(np.asarray(native["soil_rockiness"], dtype=float), 0.0, 1.0)
    terrain = np.clip(0.68 * np.clip(slope / 0.12, 0.0, 1.0) + 0.32 * rockiness, 0.0, 1.0)
    physical = np.clip(0.62 * terrain + 0.38 * climate, 0.0, 1.0)
    realm = np.asarray(data["realm"], dtype=np.int64)
    h, w = shape
    padded_realm = np.pad(realm, 1, constant_values=-999)
    padded_ground = np.pad(ground, 1, constant_values=False)
    border = np.zeros(shape, dtype=bool)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        other = padded_realm[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
        border |= (ground & padded_ground[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
                   & (realm >= 0) & (other >= 0) & (realm != other))
    distance = plane_distance_km(border, plane.cell_km).astype(np.float64)
    proximity_world = _world_component(target, "border_crossings")
    if proximity_world is not None:
        # The world's frontiers past the frame's edge, its proximity read back
        # to a distance.
        beyond = -120.0 * np.log(np.clip(np.nan_to_num(proximity_world, nan=1e-9), 1e-9, 1.0))
        distance = joined_distance_km(distance, plane, beyond)
    proximity = np.where(np.isfinite(distance), np.exp(-distance / 120.0), 0.0)
    connectivity = _world_component(target, "connectivity")
    connectivity = (np.zeros(shape) if connectivity is None
                    else np.clip(np.nan_to_num(connectivity, nan=0.0), 0.0, 1.0))
    friction = np.clip(proximity * (0.45 + 0.55 * physical) * (1.0 - 0.55 * connectivity),
                       0.0, 1.0)
    values = {"border_friction_index": friction, "border_crossing_proximity": proximity,
              "terrain_barrier_index": terrain, "climate_barrier_index": climate}
    return {component: np.where(ground, values[component], np.nan).astype(np.float32)}


def _world_component(target: Target, variant: str) -> Optional[np.ndarray]:
    """One border-trade component computed on the world and resampled into
    the frame, or None where the world cannot draw it."""
    from .dynamic_map_controls import dynamic_map_spec
    try:
        spec = dynamic_map_spec(target.world_dir, "border_trade") or {}
        made = _world_bundle(target, "border_trade", variant, spec)
    except (OSError, ValueError, KeyError):
        return None
    value = made.get(str(_variant("border_trade", variant)["field"]))
    return None if value is None else _fit(np.asarray(value, dtype=float), target.compute.shape)


def _settlement_figure(target: Target) -> Dict[str, np.ndarray]:
    """Settlement suitability on the map's own ground: the region maps'
    settlement rule (world/region_peoples.py ``suitability``, the world's
    terms of farming, water, harbours, workable and defensible ground) on
    the map's fine fields, scaled over the whole map."""
    from types import SimpleNamespace
    from .config import load_saved_config
    from .continent_views import SEASONS
    from .manifest import read_json
    from .region_peoples import suitability
    source = target.source
    climate = ("temp_annual", "temp_coldest", "temp_warmest", "aridity",
               *(f"season_{s}_temperature" for s in SEASONS))
    held = ("soil_fertility", "soil_rockiness", "soil_drainage", "soil_depth_m",
            "resource_development_potential", "canopy", "biome_id")
    data = source.fields(("elevation", "land", "lake", "is_river", "discharge_mean_m3s",
                          "wetland_water", *climate, *held))
    for name in ("elevation", "land", "is_river", "discharge_mean_m3s", *climate):
        if name not in data.files:
            raise KeyError(name)
    land = np.asarray(data["land"], dtype=bool)
    lake = (np.asarray(data["lake"], dtype=bool) if "lake" in data.files
            else np.zeros(land.shape, dtype=bool)) & land
    river = np.asarray(data["is_river"], dtype=bool) & land & ~lake
    elevation = np.asarray(data["elevation"], dtype=np.float64)
    cell_km = float(source.frame.cell_km)
    gy, gx = np.gradient(elevation, cell_km * 1000.0)
    fields = {name: np.asarray(data[name]) for name in climate}
    fields["wetland_water"] = (np.asarray(data["wetland_water"]) if "wetland_water" in data.files
                               else np.zeros(land.shape, dtype=np.int8))
    discharge = np.maximum(np.asarray(data["discharge_mean_m3s"], dtype=np.float64), 0.0)
    ground = SimpleNamespace(
        fields=fields, cell_km=cell_km, elevation=elevation, land=land, lake=lake,
        sea=~land, dry=land & ~lake, river=river, discharge=np.where(river, discharge, 0.0),
        slope=np.hypot(gy, gx), inside=np.ones(land.shape, dtype=bool),
        world={name: np.asarray(data[name]) for name in held if name in data.files})
    config = read_json(os.path.join(target.world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(config)
    scored = suitability(ground, cfg, None)
    return {"elevation": elevation.astype(np.float32), "land": land,
            "_figure": np.where(land & ~lake, scored["suitability"], np.nan).astype(np.float32)}


def _region_settlements(source, land: np.ndarray) -> np.ndarray:
    """A region map's settlement concentration, from its own places
    (world/region_peoples.py, settled first when they are not yet): the
    World map's reading (log-scaled counts per cell with its small
    smoothing stencil) of its towns, villages and hamlets on the map's own
    frame, scaled to the region's own highest on its land. The world's few
    settlements spread a world cell wide drew a region as dark ground with
    a square or two of light."""
    from .region_peoples import read
    record = read(source.world_dir, source.rid, source.level)
    frame = source.frame
    places = [row for row in record.get("places") or [] if row.get("class") != "castle"]
    density = np.zeros(frame.shape, dtype=float)
    if places:
        x, y = frame.forward_km(np.array([row["lat"] for row in places], dtype=float),
                                np.array([row["lon"] for row in places], dtype=float))
        rows = np.floor((frame.y_max_km - np.asarray(y)) / frame.cell_km)
        cols = np.floor((np.asarray(x) - frame.x_min_km) / frame.cell_km)
        inside = (np.isfinite(rows) & np.isfinite(cols) & (rows >= 0) & (rows < frame.h)
                  & (cols >= 0) & (cols < frame.w))
        np.add.at(density, (rows[inside].astype(np.int64), cols[inside].astype(np.int64)), 1.0)
    for _ in range(2):
        # The World map's stencil (year_diagnostics.blur), the frame's edges
        # held rather than wrapped.
        wide = np.pad(density, 1, mode="edge")
        density = (wide[1:-1, :-2] + 2.0 * density + wide[1:-1, 2:]) / 4.0
        wide = np.pad(density, 1, mode="edge")
        density = (wide[:-2, 1:-1] + 2.0 * density + wide[2:, 1:-1]) / 4.0
    value = np.log1p(density)
    top = float(value[land].max()) if land.any() else 0.0
    # Read over the sea too: the view's painter keeps it to the map's fine
    # land, whose coast is not this frame's.
    return (value / max(top, 1e-9)).astype(np.float32)


def _variant(view: str, variant: Optional[str]):
    from .dynamic_map_controls import _variant_spec
    return _variant_spec(view, variant)


def _value_scale(spec: Mapping[str, Any], view: str, variant: Optional[str],
                 fields: Mapping[str, np.ndarray]) -> Optional[Dict[str, float]]:
    """A measure's colour range for the whole map: the World map's own when
    it has one, so the continent's key is the world's; otherwise the ramp's
    fixed ends, and the frame's own 1st and 99th percentiles for an end the
    ramp leaves open. Never a tile's own percentiles, which would band."""
    from .upsample import SCALED_VIEW_REGISTRY
    if spec.get("mode") not in ("scalar", "variants"):
        return None
    if spec.get("value_scale"):
        return dict(spec["value_scale"])
    row = _variant(view, variant)
    scalar = ((row or {}).get("scalar") if row else SCALED_VIEW_REGISTRY[view].get("scalar")) or {}
    name = str(row["field"]) if row else SCALED_VIEW_REGISTRY[view].get("primary_field")
    values = np.asarray(fields.get(name, np.zeros(1)), dtype=float)
    finite = values[np.isfinite(values)]
    if scalar.get("log"):
        finite = finite[finite > 0]
    low = scalar.get("vmin")
    high = scalar.get("vmax")
    if low is None:
        low = float(np.percentile(finite, 1.0)) if finite.size else 0.0
    if high is None:
        high = float(np.percentile(finite, 99.0)) if finite.size else 1.0
    return {"minimum": float(low), "maximum": float(high)}


def _figure_bundle(target: Target, view: str, season: Optional[str]) -> Dict[str, np.ndarray]:
    from .field_source import world_detail
    row = FIGURES[view]
    data = target.source.fields(("elevation", "land", "lake"))
    base = {"elevation": np.asarray(data["elevation"], dtype=np.float32),
            "land": np.asarray(data["land"], dtype=bool)}
    if view == "winds":
        from .continent_views import SEASONS
        seasons = [season] if season else list(SEASONS)
        names = [f"season_{s}_pressure" for s in seasons]
        read = world_detail(target.source.world, target.compute, names)
        if len(read) != len(names):
            raise ValueError("this world saved no seasonal pressure")
        value = np.mean([np.asarray(read[n], dtype=np.float32) for n in names], axis=0)
    else:
        read = world_detail(target.source.world, target.compute, (row["field"],))
        if row["field"] not in read:
            raise ValueError(f"this world saved no {row['field']}")
        value = np.asarray(read[row["field"]], dtype=np.float32)
    return {**base, "_figure": value}


def _style_bundle(target: Target, key: str) -> Dict[str, np.ndarray]:
    names = ["elevation", "land", "canopy", "realm"]
    data = target.source.fields([n for n in names if n in target.source.available()])
    out = {"elevation": np.asarray(data["elevation"], dtype=np.float32),
           "land": np.asarray(data["land"], dtype=bool)}
    if "canopy" in data.files:
        out["canopy"] = np.asarray(data["canopy"], dtype=np.float32)
    if key == "realms" and "realm" in data.files:
        out["realm"] = np.asarray(data["realm"])
    return out


def paint_stamp(world_dir: str) -> tuple:
    from .colour_ramps import SAVED_FILE
    from .freshness import stat_stamp
    from .presentation import appearance_revision
    return appearance_revision(world_dir), stat_stamp(os.path.join(world_dir, SAVED_FILE))


def view_source_stamp(world_dir: str, view: str) -> tuple:
    """Saved inputs to the catalogue painter and its choice of colours."""
    stamp = paint_stamp(world_dir)
    if view == "realms":
        from .presentation import load_presentation
        return stamp + (load_presentation(world_dir).get("realm_palette"),)
    if view == "species_ranges":
        from .freshness import stat_stamp
        return stamp + stat_stamp(os.path.join(world_dir, "world_config.json"))
    return stamp


def bundle(target: Target, view: str, *, variant: Optional[str] = None,
           season: Optional[str] = None, parameters: Tuple[Tuple[str, str], ...] = ()
           ) -> Dict[str, Any]:
    """The view's fields on the target's compute frame, computed once and
    kept: ``fields``, the World map's ``spec`` (categories, ramp), its
    ``value_scale`` and its ``detail`` (``fine`` or ``world``).
    ``parameters`` are the World map's field parameters chosen for it
    (``Choices.fields_key``)."""
    key = (target.key, target.rev, view, variant, season, tuple(parameters),
           view_source_stamp(target.world_dir, view))
    with _LOCK:
        if key in _BUNDLES:
            _BUNDLES.move_to_end(key)
            return _BUNDLES[key]
        lock = _BUILDING.setdefault(key, threading.Lock())
    with lock:
        with _LOCK:
            if key in _BUNDLES:
                return _BUNDLES[key]
        made = _make_bundle(target, view, variant, season, parameters)
        with _LOCK:
            _BUNDLES[key] = made
            _BUILDING.pop(key, None)
            total = sum(_size(b) for b in _BUNDLES.values())
            while total > _BUNDLE_BYTES and len(_BUNDLES) > 1:
                _old, dropped = _BUNDLES.popitem(last=False)
                total -= _size(dropped)
    return made


def _make_bundle(target: Target, view: str, variant: Optional[str],
                 season: Optional[str], parameters: Tuple[Tuple[str, str], ...] = ()
                 ) -> Dict[str, Any]:
    if view.startswith("style_"):
        key = view[len("style_"):]
        if key not in STYLES:
            raise ValueError(f"{view!r} is not a map style")
        return {"fields": _style_bundle(target, key), "spec": {}, "detail": FINE,
                "value_scale": None}
    if view in FIGURES:
        row = FIGURES[view]
        detail, fallback = WORLD, None
        fields = None
        if row.get("detail") == FINE:
            try:
                fields = _settlement_figure(target)
                detail = FINE
            except (KeyError, ValueError) as exc:
                fallback = f"{type(exc).__name__}: {exc}"
        if fields is None:
            fields = _figure_bundle(target, view, season)
        high = row["high"]
        if high is None:
            finite = fields["_figure"][np.isfinite(fields["_figure"])]
            high = float(np.percentile(finite, 99.0)) if finite.size else 1.0
        return {"fields": fields, "spec": {}, "detail": detail, "fallback": fallback,
                "value_scale": {"minimum": row["low"], "maximum": max(high, row["low"] + 1e-6)}}
    if view not in DETAIL:
        raise ValueError(f"{view!r} is not on continent maps")
    from .dynamic_map_controls import dynamic_map_spec
    from .upsample import validate_view_variant
    spec = dynamic_map_spec(target.world_dir, view)
    if not spec:
        raise ValueError(f"{view} is unavailable for this saved world")
    variant = validate_view_variant(view, variant)
    if parameters:
        # The recipes read them through _defaults.
        spec = {**spec, "chosen": resolve(spec, Choices(parameters=tuple(parameters)))["parameters"]}
    detail = DETAIL[view]
    fields = None
    fallback = None
    if detail == FINE:
        try:
            fields = _fine_bundle(target, view, variant, spec)
        except (KeyError, ValueError) as exc:
            # An input the map cannot give: the world's reading instead,
            # and the key says so.
            detail = WORLD
            fallback = f"{type(exc).__name__}: {exc}"
    if fields is None:
        fields = _world_bundle(target, view, variant, spec)
        # The map's own heights and land: its coast stays fine.
        own = target.source.fields(("elevation", "land", "lake"))
        fields["elevation"] = np.asarray(own["elevation"], dtype=np.float32)
        fields["land"] = np.asarray(own["land"], dtype=bool)
        if "lake" in own.files:
            fields["lake"] = np.asarray(own["lake"])
    fields = {name: _fit(value, target.compute.shape) for name, value in fields.items()}
    if view in OWN_CLASSES and "drainage_basin_id" in fields:
        spec = {**spec, "categories": _own_basins(target, fields, spec),
                "world_keys": [row["key"] for row in spec.get("categories") or []]}
    return {"fields": fields, "spec": spec, "detail": detail, "fallback": fallback,
            "value_scale": _value_scale(spec, view, variant, fields)}


def _own_basins(target: Target, fields: Mapping[str, np.ndarray],
                spec: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The map's own drainage basins as the view's classes, largest first:
    where its own routed water ends (``drainage_basin_id``, the world's
    basin a river reaches the sea or a lake in, or a fine closed hollow's
    own). Every one the world lists keeps its key and colour; the rest, up
    to :data:`BASIN_CLASSES` in all, get keys of their own. Each is called
    by its largest river's name where that river has one, by its size
    otherwise."""
    from .dynamic_map_controls import _category, _hex, _realm_color
    from .map_appearance import grade_hex
    basin = np.asarray(fields["drainage_basin_id"], dtype=np.int64)
    land = np.asarray(fields["land"], dtype=bool)
    values, counts = np.unique(basin[land & (basin > 0)], return_counts=True)
    ranked = [(int(values[k]), int(counts[k])) for k in np.argsort(-counts, kind="stable")]
    listed = {int(row["value"]): row for row in spec.get("categories") or []}
    room = max(0, BASIN_CLASSES - sum(1 for value, _n in ranked if value in listed))
    extra = {value for value, _n in [row for row in ranked if row[0] not in listed][:room]}
    names = _basin_names(target, fields)
    cell_km2 = float(target.compute.cell_km) ** 2
    style = str(spec.get("map_style") or "natural")
    used = {listed[value]["color"] for value, _n in ranked if value in listed}
    turn = 0
    out = []
    for value, count in ranked:
        if value not in listed and value not in extra:
            continue
        area = float(f"{count * cell_km2:.3g}")
        label = (f"{names[value]} basin" if value in names
                 else f"Watershed of {area:,.0f} km²")
        if value in listed:
            out.append({**listed[value], "label": label})
            continue
        # A colour of its own, the World map's sequence taken in the order
        # of size (a basin's number would put two near hues side by side),
        # past any the world's basins on the map hold.
        colour = grade_hex(_hex(_realm_color(37 + turn)), style)
        while colour in used:
            turn += 1
            colour = grade_hex(_hex(_realm_color(37 + turn)), style)
        turn += 1
        used.add(colour)
        out.append(_category(f"basin_{value}", label, colour, value))
    return out


def _basin_names(target: Target, fields: Mapping[str, np.ndarray]) -> Dict[int, str]:
    """Each basin's name, its largest named river's: on a continent the
    map's own rivers (world/continent_gazetteer.py), by the cell each
    reaches the sea or a lake at; on a region the world's, by the largest
    water the map routes near the world's mouth."""
    import math
    basin = np.asarray(fields["drainage_basin_id"], dtype=np.int64)
    land = np.asarray(fields["land"], dtype=bool)
    best: Dict[int, Tuple[float, str]] = {}

    def keep(value: int, size: float, name: str) -> None:
        if value > 0 and name and (value not in best or size > best[value][0]):
            best[value] = (size, name)

    if target.key[0] == "continent":
        from .continent_features import ContinentNotGenerated
        from .continent_gazetteer import catalogue
        try:
            cat = catalogue(target.world_dir, int(target.key[2]))
        except (ContinentNotGenerated, OSError, ValueError, KeyError):
            return {}
        if tuple(cat["shape"]) != basin.shape:
            return {}
        for feature in cat["features"]:
            name = (feature.get("name") or {}).get("name")
            if feature.get("kind") != "river" or not name or not feature.get("mouth"):
                continue
            row, col = feature["mouth"]
            keep(int(basin[row, col]), float(feature["measure"]), str(name))
        return {value: name for value, (_size, name) in best.items()}
    from .continent_features import frame_cell, parse_coordinate
    from .manifest import read_json
    summary = read_json(os.path.join(target.world_dir, "world_summary.json"), {}) or {}
    names = (summary.get("names") or {}).get("rivers") or {}
    frame = target.compute
    if "drainage_km2" not in fields:
        return {}
    drainage = np.asarray(fields["drainage_km2"], dtype=float)
    world_w = target.source.world.shapes()["elevation"][1]
    reach = int(math.ceil(2.0 * math.pi * frame.radius_km / world_w / frame.cell_km)) + 1
    for index, row in enumerate(summary.get("rivers") or [], 1):
        name = names.get(f"R{row.get('rank', index)}")
        point = parse_coordinate(row.get("mouth"))
        cell = frame_cell(frame, *point) if point and name else None
        if cell is None:
            continue
        # The world's mouth is a world cell's centre: the river reaches the
        # sea where the map's water near it is largest.
        window = (slice(max(0, cell[0] - reach), cell[0] + reach + 1),
                  slice(max(0, cell[1] - reach), cell[1] + reach + 1))
        near = np.where(land[window] & (basin[window] > 0), drainage[window], -1.0)
        if near.max() < 0:
            continue
        at = np.unravel_index(int(np.argmax(near)), near.shape)
        keep(int(basin[window][at]), float(row.get("basin_km2") or 0.0), str(name))
    return {value: name for value, (_size, name) in best.items()}


def _fit(value, shape: Tuple[int, int]):
    """A 2-D field on a coarser or finer grid over the same frame (a hazard
    measured on blocks of cells) brought to ``shape``; others as they are."""
    from . import continent_views as cv
    if not isinstance(value, np.ndarray) or value.ndim != 2 or value.shape == tuple(shape):
        return value
    rows = (np.arange(shape[0]) + 0.5) * value.shape[0] / shape[0] - 0.5
    cols = (np.arange(shape[1]) + 0.5) * value.shape[1] / shape[1] - 0.5
    if _is_class(value):
        return cv.sample(value, rows, cols, nearest=True)
    return cv.sample(value, rows, cols).astype(value.dtype)


# ---------------------------------------------------------------------------
# Painting a block of pixels
# ---------------------------------------------------------------------------

def _is_class(value: np.ndarray) -> bool:
    return value.dtype == np.bool_ or np.issubdtype(value.dtype, np.integer)


def pixel_frame(frame, rows: np.ndarray, cols: np.ndarray):
    """The equal-area frame of a block of pixels: one cell a pixel, at the
    pixels' places on ``frame`` (positions of their centres in its cells,
    centres at whole numbers, evenly spaced)."""
    from .frames import LAEAFrame
    step = float(cols[1] - cols[0]) if len(cols) > 1 else float(rows[1] - rows[0])
    cell = frame.cell_km * step
    x_min = frame.x_min_km + (float(cols[0]) + 0.5) * frame.cell_km - cell / 2.0
    y_max = frame.y_max_km - (float(rows[0]) + 0.5) * frame.cell_km + cell / 2.0
    return LAEAFrame(frame.lat0, frame.lon0, cell, len(cols), len(rows), frame.radius_km,
                     x_min_km=x_min, y_max_km=y_max)


def _halo(values: np.ndarray, n: int) -> np.ndarray:
    step = values[1] - values[0] if len(values) > 1 else 1.0
    return np.concatenate([values[0] - step * np.arange(n, 0, -1), values,
                           values[-1] + step * np.arange(1, n + 1)])


def paint_block(target: Target, view: str, rows: np.ndarray, cols: np.ndarray, scale: float, *,
                variant: Optional[str] = None, season: Optional[str] = None,
                choices: Optional[Choices] = None) -> np.ndarray:
    """RGB (float, 0..255) of a block of pixels at display positions
    ``rows`` by ``cols`` (``scale`` pixels a display cell), with the
    World map's ``choices`` for the view (its defaults when None)."""
    choices = choices or DEFAULT_CHOICES
    made = bundle(target, view, variant=variant, season=season, parameters=choices.fields_key())
    rgb = _paint_block(target, view, made, rows, cols, scale, variant, choices)
    if target.finer is None or made.get("detail") != FINE or not _finer_view(view):
        return rgb
    rows, cols = np.asarray(rows, dtype=float), np.asarray(cols, dtype=float)
    for prow, pcol, part in target.finer(rows, cols, scale):
        # A finer tile's own fields, drawn on the whole map's key (its
        # classes and its range), so the parts and Standard meet.
        try:
            own = bundle(part, view, variant=variant, season=season,
                         parameters=choices.fields_key())
        except (KeyError, ValueError):
            continue
        if own.get("detail") != FINE:
            continue
        merged = {**made, "fields": own["fields"]}
        rgb[prow, pcol] = _paint_block(part, view, merged, rows[prow], cols[pcol], scale,
                                       variant, choices)
    return rgb


def _paint_block(target: Target, view: str, made: Mapping[str, Any], rows: np.ndarray,
                 cols: np.ndarray, scale: float, variant: Optional[str],
                 choices: Choices) -> np.ndarray:
    from . import continent_views as cv
    n = HALO_PX
    hrows, hcols = _halo(np.asarray(rows, dtype=float), n), _halo(np.asarray(cols, dtype=float), n)
    ground = target.ground(hrows, hcols, scale)
    crows, ccols, cscale = target.on_compute(hrows, hcols, scale)
    wander_at = (hrows * (scale / cscale), hcols * (scale / cscale))

    def sampled(value):
        value = np.asarray(value)
        if value.ndim == 3:
            return np.stack([cv.sample(value[..., k], crows, ccols)
                             for k in range(value.shape[2])], axis=-1)
        if _is_class(value):
            # The wander read at the pixels' place on the whole map, in the
            # cells it is computed on, whatever window they are read from.
            return cv.sample_classes(value, crows, ccols, cscale, at=wander_at)
        return cv.sample(value, crows, ccols)

    fields = {name: sampled(value) for name, value in made["fields"].items()
              if isinstance(value, np.ndarray) and value.ndim >= 2
              and value.shape[:2] == target.compute.shape}
    land = ground["land"]
    shade = ground["shade"]
    if view.startswith("style_"):
        rgb = paint_style(view[len("style_"):], fields, ground)
    elif view in FIGURES:
        rgb = _paint_figure(view, fields, ground, made, target.style)
    else:
        rgb = _paint_view(target, view, fields, ground, made, variant,
                          pixel_frame(target.display, hrows, hcols), choices)
    if not view.startswith("style_"):
        lake = ground["lake"] & land
        if lake.any():
            rgb = np.where(lake[..., None], np.array([65.0, 120.0, 176.0])
                           * (0.9 + 0.12 * shade[..., None]), rgb)
    return rgb[n:-n, n:-n]


def _paint_view(target: Target, view: str, fields: Dict[str, np.ndarray],
                ground: Mapping[str, np.ndarray], made: Mapping[str, Any],
                variant: Optional[str], frame, choices: Choices = DEFAULT_CHOICES) -> np.ndarray:
    from PIL import Image
    from .dynamic_map_paint import neutral_colours
    from .dynamic_map_types import _FieldBundle
    from .dynamic_maps import paint_view
    spec = dict(made["spec"])
    spec["map_style"] = target.style
    if made.get("value_scale"):
        spec["value_scale"] = made["value_scale"]
    land = ground["land"]
    shade = ground["shade"]
    fields = dict(fields)
    fields["elevation"] = ground["elevation"]
    fields["land"] = land
    fields["lake"] = ground["lake"]
    rgb = neutral_colours(ground["signed"], land, shade, target.style, spec.get("shallows", "glow"))
    chosen = resolve(spec, choices)
    selected = chosen["selected"]
    switches = chosen["overlays"]
    rgb = paint_view(view, rgb, shade, _FieldBundle(fields), spec, selected, land, frame=frame,
                     world_dir=target.world_dir, variant_key=variant or "",
                     palette_key=chosen["parameters"].get("palette", "default"),
                     land_fill_key=chosen["parameters"].get("land_fill", "50"),
                     marine_sediments=switches.get("marine_sediments", False),
                     land_deposits=switches.get("land_deposits", False),
                     ice_cover=switches.get("ice_cover", False),
                     spread_enabled=switches.get("spread", False),
                     wild_crops_enabled=switches.get("wild_crops", False),
                     arid_support_enabled=switches.get("arid_support", False), scale=1)
    marks = _marks(view)
    if marks is None:
        return rgb
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    try:
        if view in SITE_VIEWS and made.get("detail") == FINE:
            # The world's sites where the map's own ground puts them.
            marks(image, target.world_dir, view, selected, frame, switches,
                  placed=placed_sites(target, view))
        else:
            marks(image, target.world_dir, view, selected, frame, switches)
    except (OSError, ValueError, KeyError):
        return rgb
    return np.asarray(image, dtype=np.float64)


def _marks(view: str):
    """The World map's point marks a view carries (sites, wind arrows),
    placed through the tile's frame; labels are the map's own (C6)."""
    if view in ("coastal_landforms", "landmark_sites"):
        def sites(image, world_dir, view_id, selected, frame, switches, placed=None):
            from .geosite_maps import draw_sites
            draw_sites(image, world_dir, view_id, selected, 1, labels=False, frame=frame,
                       tracks=switches.get("tracks", False),
                       active_only=switches.get("active_only", False), sites=placed)
        return sites
    if view == "monsoon":
        def arrows(image, world_dir, view_id, selected, frame, _switches):
            from .hazard_maps import draw_marks
            draw_marks(image, world_dir, view_id, selected, 1, frame=frame)
        return arrows
    return None


def _paint_figure(view: str, fields: Mapping[str, np.ndarray], ground: Mapping[str, np.ndarray],
                  made: Mapping[str, Any], style: str) -> np.ndarray:
    from matplotlib import colormaps
    from .dynamic_map_paint import neutral_colours
    row = FIGURES[view]
    land = ground["land"]
    rgb = neutral_colours(ground["signed"], land, ground["shade"], style)
    scale = made["value_scale"]
    values = np.asarray(fields["_figure"], dtype=float)
    t = np.clip((values - scale["minimum"]) / (scale["maximum"] - scale["minimum"]), 0.0, 1.0)
    if row.get("stops"):
        stops = row["stops"]
        painted = ramp_colours(stops, stops[0][0] + np.nan_to_num(t) * (stops[-1][0] - stops[0][0]))
    else:
        painted = colormaps[row["cmap"]](np.nan_to_num(t))[..., :3] * 255.0
    lit = painted * (0.82 + 0.22 * ground["shade"][..., None])
    if row.get("wash"):
        # A faint tint over the map's own ground, the land fainter still,
        # so the land reads as land under it.
        share = np.where(land, row["wash"]["land"], row["wash"]["sea"])[..., None]
        lit = rgb * (1.0 - share) + lit * share
    shown = np.isfinite(values)
    if row["where"] == "sea":
        shown &= ~land
    elif row["where"] == "land":
        shown &= land
    return np.where(shown[..., None], lit, rgb)


# ---------------------------------------------------------------------------
# The eight styles
# ---------------------------------------------------------------------------

def _ramp(stops, values: np.ndarray) -> np.ndarray:
    heights = np.array([h for h, _c in stops], dtype=float)
    colours = np.array([c for _h, c in stops], dtype=float)
    return np.stack([np.interp(values, heights, colours[:, k]) for k in range(3)], axis=-1)


def _blend(rgb: np.ndarray, colour, alpha) -> np.ndarray:
    alpha = np.asarray(alpha, dtype=float)[..., None]
    return rgb * (1.0 - alpha) + np.asarray(colour, dtype=float) * alpha


def paint_style(key: str, fields: Mapping[str, np.ndarray],
                ground: Mapping[str, np.ndarray]) -> np.ndarray:
    """A World map style on a continent: the style's own paper, inks, ramps
    and light (world/styles.py) on the map's fine heights, land, forests
    and realms. The coast, rivers, names and symbols are the map's own
    layers over it."""
    from . import styles as st
    z = np.asarray(ground["signed"], dtype=float)
    land = np.asarray(ground["land"], dtype=bool)
    shade = np.asarray(ground["shade"], dtype=float)
    canopy = np.asarray(fields.get("canopy", np.zeros(z.shape)), dtype=float)
    shape = z.shape + (3,)
    coastal = np.clip(1.0 + z / 1500.0, 0.0, 1.0) * ~land
    if key == "tolkien":
        rgb = np.where(land[..., None], np.full(shape, (243.0, 233.0, 209.0)),
                       np.full(shape, (238.0, 227.0, 201.0)))
        rgb = _blend(rgb, (206, 194, 170), 0.45 * ~land * (1.0 - coastal))
        rgb = _blend(rgb, (150, 138, 104), np.clip((canopy - 0.58) * 1.6, 0, 0.35) * land)
        rgb = _blend(rgb, (122, 98, 66), np.clip((z - 1300.0) / 3000.0, 0, 0.4) * land)
        return rgb
    if key == "nautical":
        rgb = np.where(land[..., None], np.full(shape, (240.0, 231.0, 206.0)),
                       np.full(shape, (196.0, 214.0, 214.0)))
        return _blend(rgb, (150, 176, 182), 0.5 * ~land * (1.0 - coastal))
    if key == "modern":
        rgb = np.where(land[..., None], _ramp(st.LAND_COLOR_RAMP, z), _ramp(st.SEA_COLOR_RAMP, z))
        return rgb * np.where(land, shade * 0.62 + 0.72, 1.0)[..., None]
    if key == "political":
        return np.where(land[..., None], np.full(shape, 255.0), np.full(shape, (70.0, 137.0, 184.0)))
    if key == "realms":
        rgb = np.where(land[..., None], np.full(shape, (241.0, 238.0, 226.0)),
                       np.full(shape, (74.0, 132.0, 171.0)))
        realm = np.asarray(fields.get("realm", np.full(z.shape, -1)), dtype=np.int64)
        for value in np.unique(realm[land & (realm >= 0)]):
            colour = st.realm_colour(int(value))
            rgb = _blend(rgb, colour, (122 / 255.0) * (land & (realm == value)))
        return rgb
    if key == "ink":
        grey = np.where(land, 246.0 - 30.0 * np.clip(0.62 - shade, 0, 0.62), 255.0)
        grey = grey - 70.0 * np.clip((canopy - 0.6) * 2.0, 0, 0.3) * land
        return np.repeat(grey[..., None], 3, axis=-1)
    if key == "grimdark":
        rgb = np.full(shape, (12.0, 14.0, 19.0))
        rgb = _blend(rgb, (26, 32, 42), (210 / 255.0) * np.clip((z + 3000.0) / 3000.0, 0, 1) * ~land)
        rgb = np.where(land[..., None], np.full(shape, (44.0, 46.0, 52.0)), rgb)
        rgb = _blend(rgb, (206, 210, 220), (235 / 255.0) * np.clip((shade - 0.55) / 0.45, 0, 1) ** 1.4 * land)
        rgb = _blend(rgb, (10, 11, 15), (210 / 255.0) * np.clip((0.34 - shade) / 0.34, 0, 1) ** 1.2 * land)
        return _blend(rgb, (176, 172, 168), (190 / 255.0) * np.clip((z - 2600.0) / 2200.0, 0, 1) * land)
    if key == "imhof":
        rgb = np.where(land[..., None], _ramp(st.IMHOF_LAND_RAMP, np.maximum(z, 0.0)),
                       _ramp(st.IMHOF_SEA_RAMP, np.minimum(z, 0.0)))
        height = np.clip(z / 3200.0, 0.0, 1.0)
        # The light about 0.5 on flat ground, as the style's own blend is.
        light = 0.5 + (shade - np.sin(np.radians(42.0)))
        return np.asarray(st.imhof_shade(rgb, land, height, np.clip(light, 0, 1)), dtype=float)
    raise ValueError(f"{key!r} is not a map style")


# ---------------------------------------------------------------------------
# Readings for the viewer
# ---------------------------------------------------------------------------

def key(target: Target, view: str, *, season: Optional[str] = None,
        variant: Optional[str] = None, choices: Optional[Choices] = None) -> Dict[str, Any]:
    """The key of a view this path draws, as its tiles draw it: the range
    its measure is painted over (the World map's own, or the ramp's fixed
    ends, ``_value_scale``) with the World map's ramp and words, or its
    classes, in the World map key's forms (web/map-legend.js:
    ``value_scale``, ``entries``). The viewer shows the World map's own
    key for a view it has one for, with this range."""
    from . import continent_views as cv
    choices = choices or DEFAULT_CHOICES
    made = bundle(target, view, variant=variant, season=season, parameters=choices.fields_key())
    titles = catalogue_titles()
    title = FIGURES[view]["title"] if view in FIGURES else titles.get(view, (view, ""))[0]
    out: Dict[str, Any] = {"id": view, "title": title, "detail": made["detail"]}
    scale = made.get("value_scale")
    if view.startswith("style_"):
        out["entries"] = style_entries(view[len("style_"):])
        return out
    if view in FIGURES:
        row = FIGURES[view]
        gradient = ramp_gradient(row["stops"]) if row.get("stops") else cv._stops(row["cmap"])
        out["value_scale"] = {"label": row["unit"], "unit": "", "minimum": scale["minimum"],
                              "maximum": scale["maximum"], "gradient": gradient, "log": False}
        return out
    spec = made["spec"]
    if scale is not None:
        if spec.get("mode") == "variants":
            rows = spec.get("variants") or []
            row = next((r for r in rows if r.get("key") == variant), rows[0] if rows else {})
        else:
            row = dict(spec.get("value_scale") or {})
        out["value_scale"] = {"label": str(row.get("label") or title),
                              "unit": str(row.get("unit") or ""),
                              "minimum": float(scale["minimum"]),
                              "maximum": float(scale["maximum"]),
                              "gradient": list(row.get("gradient") or ()),
                              "log": bool(row.get("log"))}
        return out
    if spec.get("colour_key"):
        out["entries"] = [[row["colour"], row["label"]] for row in spec["colour_key"]]
        return out
    selected = resolve(spec, choices)["selected"]
    out["entries"] = [[row.get("color") or row.get("colour"), row["label"]]
                      for row in spec.get("categories") or [] if row["key"] in selected]
    if view in OWN_CLASSES:
        # The map's own classes, for the World map's key to list in place
        # of the world's (web/continent-maps.js ``worldKeyView``).
        out["categories"] = list(spec.get("categories") or [])
    return out


#: What a style's key names: a sample of ground, sea and forest at their
#: heights, as :func:`paint_style` paints it in flat light.
STYLE_SAMPLES = (("Deep sea", -3000.0, 0.0), ("Shallow sea", -60.0, 0.0),
                 ("Lowland", 120.0, 0.2), ("Forest", 120.0, 0.95),
                 ("High ground", 2600.0, 0.2))


def style_entries(key: str) -> List[List[str]]:
    """A style's key: :data:`STYLE_SAMPLES` painted by :func:`paint_style`."""
    from . import continent_views as cv
    signed = np.array([[height for _label, height, _canopy in STYLE_SAMPLES]], dtype=float)
    canopy = np.array([[cover for _label, _height, cover in STYLE_SAMPLES]], dtype=float)
    land = signed > 0
    ground = {"signed": signed, "land": land, "shade": np.full(signed.shape, 0.72),
              "elevation": signed}
    rgb = paint_style(key, {"canopy": canopy}, ground)
    return [[cv._hex_of(np.clip(rgb[0, k], 0, 255)), label]
            for k, (label, _height, _cover) in enumerate(STYLE_SAMPLES)]


def key_note(detail: str) -> Optional[str]:
    """What a view's map key says of its detail."""
    return "Drawn at world detail" if detail == WORLD else None


def entries(world_dir: str, *, region: bool = False) -> Dict[str, Dict[str, Any]]:
    """Each catalogue view this path draws or replaces, as the viewer's
    ``catalog_views`` holds it: {view, season, projection}."""
    out: Dict[str, Dict[str, Any]] = {}
    for row in views(world_dir, region=region):
        if row["id"] in FIGURES:
            continue
        out[row["id"]] = {"view": row["id"], "season": None}
    for view, (target, season, projection) in REPLACED.items():
        out[view] = {"view": target, "season": season}
        if projection:
            out[view]["projection"] = projection
    out["civilization"] = {"view": "civilization", "season": None}
    out["currents"] = {"view": "currents", "season": None}
    out["tides"] = {"view": "tides", "season": None}
    return out


def clear() -> None:
    with _LOCK:
        _BUNDLES.clear()


#: The projections a continent or region map can be shown in: the map's own
#: equal-area frame, and whole sheets reprojected from it.
PROJECTIONS = (
    ("laea", "Lambert azimuthal equal-area"),
    ("albers", "Albers equal-area conic"),
    ("equirectangular", "Equirectangular"),
    ("orthographic", "Globe centred on this map"),
)


def filters(view: str, *, native: bool = False) -> Dict[str, Any]:
    """What of the World map's key for ``catalogue`` (the World map view a
    map's view stands for) its tiles honour: the class filter, and for a
    view drawn by the World map's painters its properties, parameters and
    the context switches a tile can draw. ``own_classes``: the map lists
    classes of its own for the view, in its key (``key``)."""
    return {"catalogue": view, "classes": True, "own_classes": view in OWN_CLASSES,
            "variants": not native,
            "parameters": [] if native else list(FIELD_PARAMETERS + PAINT_PARAMETERS),
            "overlays": [] if native else list(TILE_OVERLAYS)}


def viewer(world_dir: str, native: Mapping[str, Mapping[str, Any]],
           native_catalog: Mapping[str, Tuple[str, Optional[str]]], *,
           region: bool = False) -> Dict[str, Any]:
    """What the viewer lists: every view (``native`` the viewer's own rules
    draw, then this path's), each with its World map group and detail; the
    groups in the World map's order; each catalogue view's continent view
    (``catalog_views``) and the projections."""
    from .flat_closer import sheet_for
    from .map_catalog import MAP_GROUPS
    titles = catalogue_titles()
    group_of: Dict[str, str] = {}
    for catalogue_id, (view, _season) in native_catalog.items():
        group_of.setdefault(view, titles.get(catalogue_id, ("", "terrain"))[1])
    from .continent_views import CLASS_FILTERS
    # ``own``: drawn by the viewer's own rules from the step or level that
    # suits each zoom (the rest are worked out on the map's whole frame).
    rows = [{"id": key, "title": spec["title"], "seasonal": bool(spec.get("seasonal")),
             "group": spec.get("group") or group_of.get(key, "terrain"), "detail": FINE,
             "own": True}
            for key, spec in native.items()]
    for row in rows:
        if row["id"] in CLASS_FILTERS:
            row["filters"] = filters(row["id"], native=True)
    for row in views(world_dir, region=region):
        if row["id"] in DETAIL:
            row["filters"] = filters(row["id"])
        rows.append(row)
    order = [group["id"] for group in MAP_GROUPS]
    rows.sort(key=lambda row: order.index(row["group"]) if row["group"] in order else len(order))
    used = {row["group"] for row in rows}
    catalog = {key: {"view": view, "season": season}
               for key, (view, season) in native_catalog.items() if view in native}
    drawn = {row["id"] for row in rows}
    for key, row in entries(world_dir, region=region).items():
        if key not in catalog and row["view"] in drawn:
            catalog[key] = row
    return {
        "views": rows,
        "groups": [{"id": group["id"], "title": group["title"]} for group in MAP_GROUPS
                   if group["id"] in used],
        "catalog_views": catalog,
        "paint_revision": hashlib.sha256(repr(paint_stamp(world_dir)).encode()).hexdigest()[:16],
        # A flat world's map is the sheet itself: no projection to choose.
        "projections": [] if sheet_for(world_dir) is not None else
        [{"id": key, "title": title} for key, title in PROJECTIONS],
        "detail_note": key_note(WORLD),
    }
