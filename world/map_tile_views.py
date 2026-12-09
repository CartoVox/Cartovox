"""The World map's political, culture, ice, storm and planet-flow views
drawn as viewport tiles (world/map_tiles.py), so they stay sharp at every
zoom instead of a whole-world picture magnified past its drawing density.

A painted view is its dynamic map (world/dynamic_maps.py ``paint_view``)
painted on the tile's own pixels from the saved cells. A realm's, a
division's or a faith's territory is filled up to the same rounded border
line the map's border layers draw (world/divisions.py), so fill and line
meet at any zoom; other classes' edges are smoothed between cell centres;
measures and blended frontiers are read smoothly. Every cell's centre keeps
its saved class. A flow view is the planet's pressure or sea-surface
anomaly read the same way, with its winds or currents as short arrows
traced along the saved field, vectors drawn at the screen's pixels.

Nothing here is saved with the world: the tiles are a drawing of it.
"""
from __future__ import annotations

from collections import OrderedDict
import copy
import math
import os
import threading

import numpy as np
from . import planet_palette

#: The class maps of the ground drawn as tiles, their classes' edges and
#: their coast drawn smooth between cell centres from 2x: as a whole-world
#: picture magnified, Köppen, soils and the rest were the world's squares,
#: their coast a staircase. Only those whose map is its classes alone: a
#: map that also sets marks, names or lines on its picture (hazard marks,
#: sites, dune crests, unit names) stays a picture.
CLASS_MAPS = frozenset(("koppen", "soils", "vegetation_types", "bedrock",
                        "biogeographic_regions", "drainage_basins", "dryland_landforms",
                        "endorheic_basins", "seafloor", "marine_zones", "snow_depth",
                        "snow_season", "tsunami_exposure"))
#: The measures drawn as tiles: every one painted from its saved field alone
#: whose only choice besides its property is its colour gradient. Upscaled
#: from a whole-world picture, each was the world's squares at 4x; read
#: smoothly at the tile's pixels it is a continuous field at any zoom.
MEASURE_MAPS = frozenset((
    "temperature", "aridity", "seasonal_range", "drainage", "fisheries", "bathymetry",
    "rugosity", "annual_insolation", "doldrums", "isotherms", "mantle_activity",
    "ocean_biodiversity", "annual_evaporation", "bioluminescence", "settlement_distribution",
    "crust_history", "soil_properties", "water_security", "agricultural_calendar",
    "ridge_systems", "moisture_provenance", "floodplain_exposure", "border_trade", "karst",
    "biodiversity", "uv_exposure"))
#: The rainfall bands, cut from the annual rain read smoothly, and the
#: natural colour, its ground's colours read smoothly between cells and lit
#: by the map's one light with its season (``SEASON_VIEWS``).
FIELD_MAPS = frozenset(("precipitation", "natural_colour"))
#: The painted views with a season to choose: each season's tiles its own.
SEASON_VIEWS = frozenset(("natural_colour",))
#: Dynamic maps drawn as tiles: the realms and their states and counties,
#: the faiths and tongues, the sea ice and the storm climates, the ground's
#: class maps, its measures, the rainfall and the natural colour.
PAINTED_VIEWS = frozenset(("realms", "states", "counties", "faiths", "languages",
                           "sea_ice", "storm_climate", "tropical_cyclones", *CLASS_MAPS,
                           *MEASURE_MAPS, *FIELD_MAPS))
#: The planet's flow sheets drawn as tiles, with the season each reads.
FLOW_VIEWS = {"currents": None, "wind_midwinter": "midwinter", "wind_spring": "spring",
              "wind_midsummer": "midsummer", "wind_autumn": "autumn"}
VIEWS = PAINTED_VIEWS | frozenset(FLOW_VIEWS) | {"civilization"}
#: The territories whose fills meet traced border lines (``borders``):
#: the realms and their divisions, and the faiths, held realm by realm.
#: The others' class edges are smoothed (``smooth_classes``).
TRACED_VIEWS = frozenset(("realms", "states", "counties", "faiths", "languages"))
#: The views whose class edges a tile draws between cell centres.
CLASS_EDGE_VIEWS = TRACED_VIEWS | {"sea_ice"} | CLASS_MAPS
#: Screen pixels between one flow arrow and the next, at every zoom: the
#: arrows sit on a lattice anchored to the world's cells that halves as the
#: tiles double, so neighbouring tiles share them.
ARROW_SPACING_PX = 44.0
#: Steps a flow arrow is traced in, and the share of the spacing the
#: strongest flow's arrow runs.
ARROW_STEPS = 6
ARROW_REACH = 0.9
#: Its head: length in pixels and half-angle.
ARROW_HEAD_PX = 3.6
ARROW_HEAD_DEG = 28.0
ARROW_INK = "#111111"
#: How far a border's class indicators are smoothed, in cells (the coast's
#: SIGN_SMOOTHING_CELLS), and the cells round a class that smoothing and
#: the bilinear read reach.
BORDER_SMOOTHING_CELLS = 0.7
BORDER_REACH_CELLS = 4


#: Painted views' specs by their tile revision (``tile_spec``), newest last.
_SPECS: OrderedDict = OrderedDict()
_SPECS_LOCK = threading.Lock()
#: One tracing of a flow view's streamlines a projection: the World map asks
#: for a view's tiles side by side, and each traced the same lines at once.
_FLOW_LOCK = threading.Lock()
SPECS_KEPT = 16


def tile_spec(world_dir: str, view: str, stamp: str | None = None) -> dict | None:
    """The dynamic map's classes, overlays and properties for a painted view.

    ``stamp`` is the view's tile revision, which names every file the spec
    is read from (``native`` keeps its spec by it too): given one, the spec
    is made once for it. Every tile of the realms view asked for it again,
    some 40 ms of parsing a tile, drawn or already on disk.
    """
    from .dynamic_map_controls import dynamic_map_spec
    if stamp is None:
        return dynamic_map_spec(world_dir, view) or None
    key = (os.path.realpath(world_dir), view, stamp)
    with _SPECS_LOCK:
        if key in _SPECS:
            _SPECS.move_to_end(key)
            return copy.deepcopy(_SPECS[key])
    spec = dynamic_map_spec(world_dir, view) or None
    with _SPECS_LOCK:
        _SPECS[key] = copy.deepcopy(spec)
        while len(_SPECS) > SPECS_KEPT:
            _SPECS.popitem(last=False)
    return spec


def drawable(world_dir: str, view: str) -> bool:
    """Whether the saved world holds what the view's tiles are drawn from."""
    if view == "civilization":
        try:
            with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
                return {"suitability", "land"} <= set(data.files)
        except (OSError, ValueError):
            return False
    if view in PAINTED_VIEWS:
        return tile_spec(world_dir, view) is not None
    if view not in FLOW_VIEWS:
        return False
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            return set(_flow_names(view)) <= set(data.files)
    except (OSError, ValueError):
        return False


def options(world_dir: str, view: str, *, include=None, rivers=None, lakes=None,
            graticule=None, variant=None, palette=None, season=None,
            stamp: str | None = None) -> dict:
    """A painted or flow view's tile choices, checked against its map's own:
    the classes shown (its defaults when None), its rivers, lakes and
    graticule (its overlays' defaults when None), its property, its colour
    gradient and, for a SEASON_VIEWS view, its season. ``stamp``: the view's
    tile revision (``tile_spec``)."""
    if view == "civilization":
        return {"include": None, "rivers": rivers is not False, "lakes": lakes is not False,
                "graticule": bool(graticule), "variant": "", "palette": "default", "season": ""}
    if view in FLOW_VIEWS:
        return {"include": None, "rivers": False, "lakes": False,
                "graticule": bool(graticule), "variant": "", "palette": "default",
                "season": ""}
    from .upsample import validate_view_variant
    spec = tile_spec(world_dir, view, stamp)
    if spec is None:
        raise FileNotFoundError(f"{view} is unavailable for this saved world")
    keys = [row["key"] for row in spec.get("categories") or []]
    if include is None:
        selected = sorted(row["key"] for row in spec.get("categories") or []
                          if row.get("default", True))
    else:
        unknown = set(include) - set(keys)
        if unknown:
            raise ValueError("unknown map classes: " + ", ".join(sorted(unknown)))
        selected = sorted(set(include))
    overlays = {row["key"]: bool(row.get("default", False)) for row in spec.get("overlays") or []}
    if view == "natural_colour":
        # Its sheet painted the river and lake cells into its colours; a
        # tile draws them as the relief does, its lakes filled and its
        # rivers as lines.
        overlays.update(rivers=True, lakes=True)
    chosen_season = ""
    if view in SEASON_VIEWS:
        seasons = next(([str(row.get("key")) for row in parameter.get("options") or []]
                        for parameter in spec.get("parameters") or []
                        if parameter.get("key") == "season"), ["annual"])
        chosen_season = str(season or "annual")
        if chosen_season not in seasons:
            raise ValueError("season must be one of " + ", ".join(seasons))
    chosen_palette = str(palette or "default")
    if chosen_palette != "default":
        from .map_palettes import is_known
        if not is_known(chosen_palette, world_dir):
            raise ValueError("Unknown colour gradient")
    return {"include": selected,
            "rivers": overlays.get("rivers", False) if rivers is None else bool(rivers),
            "lakes": overlays.get("lakes", False) if lakes is None else bool(lakes),
            "graticule": overlays.get("graticule", False) if graticule is None else bool(graticule),
            "variant": str(validate_view_variant(view, variant) or ""),
            "palette": chosen_palette, "season": chosen_season}


def _flow_names(view: str) -> tuple:
    season = FLOW_VIEWS[view]
    if season is None:
        return ("sst_anomaly", "current_u", "current_v")
    return (f"season_{season}_pressure", f"season_{season}_wind_u", f"season_{season}_wind_v")


def native(source, view: str, variant: str = "", stamp: str | None = None,
           season: str = "") -> dict:
    """The view's saved fields on the world's grid, read once a world and
    kept on its tile source: the fields its painter reads, the spec, and
    for a measure the range its key prints. ``stamp`` is the view's tile
    revision: a painted view's own files (its provinces, lore, realm
    colours) can change while the world's ground does not, and then its
    fields are read again. Without one, whatever is held is used.
    ``season``: a SEASON_VIEWS view's."""
    held = source.__dict__.setdefault("tile_views", {})
    key = (view, variant, season)
    if key in held and (stamp is None or held[key][0] == stamp):
        return held[key][1]
    path = os.path.join(source.world_dir, "world_data.npz")
    if view in FLOW_VIEWS:
        with np.load(path, allow_pickle=False) as data:
            fill, u, v = (np.asarray(data[name], dtype=np.float32) for name in _flow_names(view))
        speed = np.hypot(u, v)
        if view == "currents":
            # The streamlines' sheet: the sea only.
            fine = source.coast_sign.shape == speed.shape
            sea = ~(source.coast_sign > 0) if fine else np.ones(speed.shape, dtype=bool)
            speed = np.where(sea, speed, np.nan)
        finite = speed[np.isfinite(speed)]
        reference = max(float(np.percentile(finite, 85)), 1e-9) if finite.size else 1.0
        made = {"fill": fill, "u": u, "v": v, "reference": reference}
    elif view == "civilization":
        from .render import _fill_sea_from_land
        from .sharpen_views import settlement_ink
        with np.load(path, allow_pickle=False) as data:
            suitability = _fill_sea_from_land(data["suitability"], np.asarray(data["land"], dtype=bool))
        made = {"suitability": suitability, "ink": settlement_ink(source.world_dir), "projections": {}}
    elif view == "natural_colour":
        spec = tile_spec(source.world_dir, view, stamp)
        palette = spec.get("planet_palette", planet_palette.EARTH)
        made = {"rgb": _natural_ground(source, path, season or "annual", palette),
                "spec": spec}
    else:
        from .dynamic_map_fields import _resampled_fields
        spec = tile_spec(source.world_dir, view, stamp)
        with np.load(path, allow_pickle=False) as data:
            # Every painted view starts on the same saved ground. The tile
            # source is replaced when that ground's archive changes.
            ground = source.__dict__.get("tile_view_ground")
            if ground is None:
                from .upsample import upsample_scientific
                elevation = np.asarray(data["elevation"], dtype=float)
                land = np.asarray(data["land"], dtype=bool)
                ground = (elevation, land, upsample_scientific(elevation, 1))
                source.tile_view_ground = ground
            bundle = _resampled_fields(data, view, 1, source.world_dir, variant or None,
                                       native_ground=ground)
            fields = {name: np.asarray(bundle[name]) for name in bundle.files}
        if spec.get("mode") in {"scalar", "variants"} and not spec.get("value_scale"):
            spec = {**spec, "value_scale": _value_scale(view, variant, fields)}
        cell_land = source.coast_sign > 0
        measures = {name: _carried(value, cell_land) for name, value in fields.items()
                    if name not in ("elevation", "land")
                    and value.ndim == 2 and value.shape == cell_land.shape
                    and not (value.dtype == np.bool_ or np.issubdtype(value.dtype, np.integer))}
        made = {"fields": fields, "spec": spec, "measures": measures}
    held[key] = (stamp, made)
    return made


def _natural_ground(source, path: str, season: str, palette=planet_palette.EARTH) -> tuple:
    """The natural colour of the world's cells in ``season``
    (world/natural_colour.py ``native_rgb``), unlit: ``(land, ice)``, the
    land's colours carried a few cells out to sea, and the share of each sea
    cell's colour that is its ice carried a few cells inland. Its
    rivers and lakes are left out: a tile draws them as lines and fills at
    its own pixels, where the sheet's were each river cell's square of
    water."""
    from .natural_colour import ICE_RGB, native_rgb, open_water, source_spec
    from .map_tiles import _extend, _smooth
    from .species_ranges import saved_radius_km
    with np.load(path, allow_pickle=False) as data:
        spec = source_spec(data)
        spec = {**spec, "optional_source_fields": [
            name for name in spec["optional_source_fields"] if name not in ("is_river", "lake")]}
        rgb = native_rgb(data, season, radius_km=saved_radius_km(source.world_dir), spec=spec,
                         palette=palette, world_dir=source.world_dir)
        water = planet_palette.tint(open_water(np.asarray(data["elevation"], dtype=np.float32)),
                                    palette, "ocean")
    from .home_fate import DEAD_SEA_RGB, dead_water
    if dead_water(source.world_dir):
        water[...] = DEAD_SEA_RGB
    cell_land = source.coast_sign > 0
    # Softened among the land cells (world/sharpen_views.py SOFTEN_CELLS
    # softens a window's): the cover steps from biome to biome, and read
    # smoothly as it was each cell was a soft square at 4x.
    from .sharpen_views import SOFTEN_CELLS
    weight = _smooth(cell_land.astype(np.float32), SOFTEN_CELLS)
    land = np.stack([_extend(np.where(cell_land, _smooth(np.where(cell_land, rgb[..., channel], 0.0)
                                                         .astype(np.float32), SOFTEN_CELLS)
                                      / np.maximum(weight, 1e-6), 0.0).astype(np.float32),
                             cell_land)
                     for channel in range(3)], axis=-1)
    # The sea's ice: how far each sea cell's colour has gone from its open
    # water towards the ice's, so a tile colours its open water by the floor
    # it draws and whitens it where the sheet did.
    reach = np.asarray(ICE_RGB) - water
    ice = np.sum((rgb - water) * reach, axis=-1) / np.maximum(np.sum(reach * reach, axis=-1), 1e-6)
    return land, _extend(np.clip(ice, 0.0, 1.0).astype(np.float32), ~cell_land)


def _value_scale(view: str, variant: str, fields: dict) -> dict | None:
    """A measure's colour range from the saved cells, as the whole map's
    painter reads it (world/dynamic_map_paint.py ``_paint_scalar``): a
    tile's own percentiles would band from tile to tile."""
    from .dynamic_map_controls import _variant_spec
    from .upsample import SCALED_VIEW_REGISTRY
    row = _variant_spec(view, variant or None)
    scalar = ((row or {}).get("scalar") if row else SCALED_VIEW_REGISTRY[view].get("scalar")) or {}
    name = str(row["field"]) if row else SCALED_VIEW_REGISTRY[view].get("primary_field")
    if name not in fields:
        return None
    values = np.asarray(fields[name], dtype=float)
    log = bool(scalar.get("log"))
    if log:
        values = np.log10(np.maximum(values, 1e-3))
    painted = np.isfinite(values)
    land = np.asarray(fields.get("land", np.ones(values.shape, dtype=bool)), dtype=bool)
    if scalar.get("mask_ocean"):
        painted &= land
    if scalar.get("mask_land"):
        painted &= ~land
    finite = values[painted]
    if not finite.size:
        return None
    low = scalar.get("vmin")
    high = scalar.get("vmax")
    if low is None:
        low = float(np.percentile(finite, 1.0))
        low = 10 ** low if log else low
    if high is None:
        high = float(np.percentile(finite, 99.0))
        high = 10 ** high if log else high
    return {"minimum": float(low), "maximum": float(high)}


def smooth_classes(field, cells, nearest, land, sx, sy):
    """Class edges as smooth curves between cell centres, the way the coast
    is drawn (world/map_tiles.py ``_sign_field``) and realm outlines are
    traced: each class's cells a 0/1 indicator smoothed by
    BORDER_SMOOTHING_CELLS and read bilinear, the largest weight winning,
    land classes on the drawn land and sea classes on the drawn sea. A
    cell's own class keeps at least half its weight at its centre (more
    than all the others together), so every saved cell keeps its class
    there and no lone cell is smoothed away; between centres a border is a
    curve, not the cells' staircase, at any zoom.

    Done on the tile's own patch of cells, each class within its own few
    cells' box: a county sheet holds dozens of classes in a tile. ``sx``,
    ``sy`` are the pixels' places in cells, a centre at a whole number.
    Where no class on the pixel's side has weight the nearest cell's class
    stays.
    """
    from .map_tiles import _sample_points, _smooth
    height, width = field.shape
    # A projected tile may give its places as a column and a row.
    sx = np.broadcast_to(np.asarray(sx, dtype=float), np.shape(nearest))
    sy = np.broadcast_to(np.asarray(sy, dtype=float), np.shape(nearest))
    finite = np.isfinite(sx) & np.isfinite(sy)
    if not finite.any():
        return nearest
    reach = BORDER_REACH_CELLS
    c0 = int(math.floor(float(np.min(sx[finite])))) - reach
    c1 = int(math.ceil(float(np.max(sx[finite])))) + reach + 1
    if c1 - c0 >= width:
        c0, c1 = 0, width
    r0 = max(0, int(math.floor(float(np.min(sy[finite])))) - reach)
    r1 = min(height, int(math.ceil(float(np.max(sy[finite])))) + reach + 1)
    columns = np.arange(c0, c1) % width
    patch = field[r0:r1][:, columns]
    sides = cells[r0:r1][:, columns]
    # The pixels' places in the patch; a whole-width patch wraps.
    px = np.where(finite, sx, 0.0) - c0
    if c1 - c0 == width:
        px = np.mod(px, width)
    py = np.where(finite, sy, 0.0) - r0
    best = np.zeros(nearest.shape)
    result = nearest.copy()
    for side in (True, False):
        here = finite & (land == side)
        if not here.any():
            continue
        present = sides == side
        for value in np.unique(patch[present]):
            indicator = (patch == value) & present
            rows = np.flatnonzero(indicator.any(axis=1))
            spans = np.flatnonzero(indicator.any(axis=0))
            y0, y1 = max(0, rows[0] - reach), min(patch.shape[0], rows[-1] + reach + 1)
            x0, x1 = max(0, spans[0] - reach), min(patch.shape[1], spans[-1] + reach + 1)
            box = indicator[y0:y1, x0:x1]
            pixels = here & (px >= x0 - 0.5) & (px <= x1 - 0.5) & (py >= y0 - 0.5) & (py <= y1 - 0.5)
            if not pixels.any():
                continue
            weight = _smooth(box.astype(np.float32), BORDER_SMOOTHING_CELLS, wrap=False)
            weight = np.where(box, np.maximum(weight, 1.0 - weight), weight)
            # Bilinear within the box; its edge cells repeat beyond it.
            read = _sample_points(weight, np.clip(px[pixels] - x0, 0, box.shape[1] - 1),
                                  py[pixels] - y0)
            index = np.flatnonzero(pixels)
            wins = read > best.ravel()[index] + 1e-9
            chosen = index[wins]
            result.ravel()[chosen] = value
            best.ravel()[chosen] = read[wins]
    return result


def borders(field: np.ndarray, land: np.ndarray) -> list:
    """The lines between a class map's territories on the land, traced as
    the map's realm borders are (world/divisions.py ``_realm_lines``): the
    cells' edges where two territories meet, chained pair by pair, rounded
    (world/provinces.py ``_smooth``) and simplified. Each row is ``(a, b,
    staircase, line, box)``: the two classes, the chain of cell corners and
    its rounded line as (x, y) in cells, a corner at a whole number, and the
    pair's extent (x0, y0, x1, y1)."""
    from . import provinces
    grid = np.where(np.asarray(land, dtype=bool), np.asarray(field, dtype=np.int64), -2)
    pairs: dict = {}

    def collect(a, b, edge):
        differ = (a != b) & (a > -2) & (b > -2)
        for r, c in zip(*np.nonzero(differ)):
            first, second = int(a[r, c]), int(b[r, c])
            pairs.setdefault((min(first, second), max(first, second)), []).append(edge(int(r), int(c)))

    collect(grid, np.roll(grid, -1, axis=1), lambda r, c: ((r, c + 1), (r + 1, c + 1)))
    collect(grid[:-1], grid[1:], lambda r, c: ((r + 1, c), (r + 1, c + 1)))
    rows = []
    for (a, b), segments in sorted(pairs.items()):
        for chain in provinces._chains(segments):
            corners = [(float(y), float(x)) for y, x in chain]
            line = provinces._simplify(provinces._smooth(corners), 0.2)
            staircase = np.asarray(corners)[:, ::-1]
            rounded = np.asarray(line)[:, ::-1]
            both = np.concatenate([staircase, rounded])
            rows.append((a, b, staircase, rounded,
                         (*both.min(axis=0), *both.max(axis=0))))
    return rows


def _borders(made: dict, name: str) -> list:
    """A painted view's traced borders, traced once and kept with its fields."""
    held = made.setdefault("borders", {})
    if name not in held:
        fields = made["fields"]
        field = fields[name]
        land = fields.get("land")
        held[name] = borders(field, np.ones(field.shape, dtype=bool) if land is None else land)
    return held[name]


def _ashore(made: dict, name: str, cell_land: np.ndarray) -> np.ndarray:
    """A class map with its land cells' classes carried a few cells out to
    sea, for the drawn coast where it runs past the cells' (a smoothed
    coast bulges up to a third of a cell beyond them): read as it is, the
    sea cell's class there left a grey rim along the coast."""
    held = made.setdefault("ashore", {})
    if name not in held:
        held[name] = carry_coastal_classes(np.asarray(made["fields"][name]), cell_land)
    return held[name]


def carry_coastal_classes(field, cells):
    """Extend saved class identifiers across the shore for subcell drawing."""
    out = field.copy()
    known = cells.copy()
    rows = field.shape[0]
    for _ in range(3):
        reached = np.zeros(known.shape, dtype=bool)
        for dy in (-1, 0, 1):
            index = np.clip(np.arange(rows) + dy, 0, rows - 1)
            for dx in (-1, 0, 1):
                if dx == dy == 0:
                    continue
                near = np.roll(known[index], -dx, axis=1)
                take = ~known & ~reached & near
                out = np.where(take, np.roll(out[index], -dx, axis=1), out)
                reached |= take
        if not reached.any():
            break
        known |= reached
    return out


def _inside(ring: np.ndarray, width: int, height: int) -> np.ndarray:
    """The pixels of a ``width`` x ``height`` patch whose centres lie inside
    ``ring`` (pixel coordinates, a pixel's centre at half a pixel), by the
    even-odd rule. A rasteriser that also inks the outline's pixels swapped
    a pixel-wide fringe along every border."""
    a = np.asarray(ring, dtype=float)
    b = np.roll(a, -1, axis=0)
    low, high = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
    # Rows whose centre line each edge crosses: low <= row + 0.5 < high.
    first = np.ceil(low - 0.5).astype(np.int64)
    count = np.maximum(np.ceil(high - 0.5).astype(np.int64) - first, 0)
    edge = np.repeat(np.arange(len(a)), count)
    if not edge.size:
        return np.zeros((height, width), dtype=bool)
    row = first[edge] + (np.arange(edge.size) - np.repeat(np.cumsum(count) - count, count))
    t = (row + 0.5 - a[edge, 1]) / (b[edge, 1] - a[edge, 1])
    cross = a[edge, 0] + t * (b[edge, 0] - a[edge, 0])
    keep = (row >= 0) & (row < height)
    # Each crossing turns every pixel whose centre lies east of it.
    column = np.clip(np.ceil(cross[keep] - 0.5), 0, width).astype(np.int64)
    toggles = np.zeros((height, width + 1), dtype=np.int32)
    np.add.at(toggles, (row[keep], column), 1)
    return (np.cumsum(toggles, axis=1)[:, :width] % 2).astype(bool)


def traced_classes(classes: np.ndarray, lines: list, ground: dict) -> np.ndarray:
    """A tile's nearest-cell classes with every border moved onto its
    rounded line: between a border's staircase of cell edges and its line
    lie slivers of the one territory on the other's side of the line, and
    there the two classes swap. The fill then meets the map's realm and
    division border lines exactly, at any zoom, and every cell's centre
    keeps its saved class (a rounded line never strays past a centre)."""
    from .map_tiles import _project_run
    bounds, halo, projection = ground["bounds"], ground["halo"], ground["projection"]
    height, width = classes.shape
    scale = ground["scale"]
    columns = ground["columns"]
    # Cells the tile spans, with its halo and a cell to spare.
    x0 = (bounds["x"] - halo) / scale - 1
    x1 = (bounds["x"] + width - halo) / scale + 1
    y0 = (bounds["y"] - halo) / scale - 1
    y1 = (bounds["y"] + height - halo) / scale + 1
    flat = projection == "equirectangular"
    out = classes.copy()
    for a, b, staircase, line, box in lines:
        if box[3] < y0 or box[1] > y1:
            continue
        for turn in ((-1, 0, 1) if flat else (0,)):
            shift = turn * columns
            if flat and (box[2] + shift < x0 or box[0] + shift > x1):
                continue
            if flat:
                ring = (np.concatenate([staircase, line[::-1]]) + (shift, 0)) * scale \
                    - (bounds["x"] - halo, bounds["y"] - halo)
            else:
                ends = _project_run(staircase, projection, bounds, ground["source"])
                rounded = _project_run(line, projection, bounds, ground["source"])
                if len(ends) != 1 or len(rounded) != 1:
                    continue
                ring = np.concatenate([ends[0], rounded[0][::-1]]) + halo
            # Drawn on the patch of the tile the ring covers.
            left, top = np.floor(ring.min(axis=0)).astype(int)
            right, bottom = np.ceil(ring.max(axis=0)).astype(int) + 1
            left, top = max(left, 0), max(top, 0)
            right, bottom = min(right, width), min(bottom, height)
            if right <= left or bottom <= top or len(ring) < 3:
                continue
            sliver = _inside(ring - (left, top), right - left, bottom - top)
            if not sliver.any():
                continue
            patch = classes[top:bottom, left:right]
            held = out[top:bottom, left:right]
            out[top:bottom, left:right] = np.where(sliver & (patch == a), b,
                                                   np.where(sliver & (patch == b), a, held))
    return out


def paint(source, view: str, options: dict, ground: dict) -> np.ndarray:
    """The view's colours on a tile's pixels (float RGB, 0..255).

    ``ground`` is the tile's: its heights ``z``, drawn ``land``, its
    ``grid``, its pixels' cell positions ``sx``/``sy`` (a centre at a whole
    number), its samplers ``continuous`` and ``categorical``, its ``scale``
    in pixels a cell, its ``lake`` and the map's look (``style``,
    ``shallows``), and ``sea_tone``, the depth its sea is coloured as
    (map_tiles ``_sea_tone``). Class edges are smoothed from
    SMOOTH_CLASSES_FROM.
    """
    from .dynamic_map_paint import _paint_lakes, neutral_colours
    from .render import hillshade
    land = ground["land"]
    shade = hillshade(ground["grid"], ground["z"], vert_exag=2.8)
    if view in FLOW_VIEWS:
        return _paint_flow(source, view, ground, shade)
    elevation = ground["z"]
    if ground.get("sea_tone") is not None:
        elevation = np.where(land, elevation, ground["sea_tone"])
    rgb = neutral_colours(elevation, land, shade, ground["style"], ground["shallows"])
    if view == "civilization":
        from .render import suitability_colours
        from .sheet_style import SHEET_LAKE
        field = native(source, view)["suitability"]
        ground_rgb = suitability_colours(ground["continuous"](field))
        rgb = np.where(land[..., None], ground_rgb, rgb)
        return np.where(ground["lake"][..., None], SHEET_LAKE, rgb) if options["lakes"] else rgb
    if view == "natural_colour":
        return _paint_natural(source, options, ground, rgb)
    from .dynamic_map_types import _FieldBundle, _VIEW_ARRAY
    from .dynamic_maps import paint_view
    from .map_tiles import SMOOTH_CLASSES_FROM
    made = native(source, view, options["variant"], season=options.get("season", ""))
    spec = dict(made["spec"])
    palette = spec.get("planet_palette", planet_palette.EARTH)
    if palette != planet_palette.EARTH:
        rgb[~land] = planet_palette.tint(rgb[~land], palette, "ocean")
    spec["map_style"], spec["shallows"] = ground["style"], ground["shallows"]
    primary = _VIEW_ARRAY.get(view)
    cell_land = source.coast_sign > 0
    sampled = {}
    for name, value in made["fields"].items():
        if value.ndim != 2 or value.shape != cell_land.shape or name in ("elevation", "land"):
            continue
        if value.dtype == np.bool_ or np.issubdtype(value.dtype, np.integer):
            classes = ground["categorical"](value)
            if name == primary and ground["scale"] >= SMOOTH_CLASSES_FROM:
                if view in TRACED_VIEWS:
                    # The drawn land past the land cells takes the land's class.
                    off = land & ~ground["categorical"](cell_land)
                    if off.any():
                        classes = np.where(off, ground["categorical"](
                            _ashore(made, name, cell_land)), classes)
                    classes = traced_classes(classes, _borders(made, name), ground)
                else:
                    classes = smooth_classes(value, cell_land, classes, land,
                                             ground["sx"], ground["sy"])
            sampled[name] = classes
        else:
            sampled[name] = _measure(made["measures"][name], land, ground["continuous"])
    sampled["elevation"] = ground["z"]
    sampled["land"] = land
    sampled["lake"] = ground["lake"]
    sea = rgb.copy()
    rgb = paint_view(view, rgb, shade, _FieldBundle(sampled), spec, set(options["include"]),
                     land, frame=None, world_dir=source.world_dir,
                     variant_key=options["variant"], palette_key=options["palette"], scale=1)
    if view == "precipitation":
        # The rainfall is a land map: its sea is the map's own, not the flat
        # pale sheet its picture had.
        rgb = np.where(land[..., None], rgb, sea)
    return _paint_lakes(rgb, _FieldBundle({"lake": ground["lake"]}), options["lakes"], palette=palette)


def _paint_natural(source, options: dict, ground: dict, sea: np.ndarray) -> np.ndarray:
    """The natural colour at a tile's pixels: the land's colours
    (``_natural_ground``) read smoothly between its cell centres on the drawn
    land, the open water over the floor the tile draws and whitened by the
    sea's ice read the same way, and the lakes filled to their drawn edge.
    Unlit: the tile lights it with the map's one light, its sun too, as the
    relief is lit. ``sea`` stands where a colour cannot be read."""
    from .natural_colour import ICE_RGB, WATER_RGB, open_water
    made = native(source, "natural_colour", "", season=options.get("season", ""))
    palette = made["spec"].get("planet_palette", planet_palette.EARTH)
    land_rgb, ice = made["rgb"]
    land = ground["land"]
    read = ground["continuous"]
    frozen = np.clip(read(ice), 0.0, 1.0)[..., None]
    # Tinted by the floor without its finer relief (``floor``), which shows
    # in the light instead: through the tint every canyon was a dark spike.
    from .home_fate import DEAD_SEA_RGB, DEAD_WATER_RGB, dead_water
    if dead_water(source.world_dir):
        open_rgb, lake_rgb = np.asarray(DEAD_SEA_RGB), DEAD_WATER_RGB
    else:
        open_rgb = planet_palette.tint(open_water(ground.get("floor", ground["z"])), palette, "ocean")
        lake_rgb = planet_palette.tint(np.asarray(WATER_RGB), palette, "ocean")
    water = open_rgb * (1.0 - frozen) + np.asarray(ICE_RGB) * frozen
    rgb = np.where(land[..., None], np.stack([read(land_rgb[..., k]) for k in range(3)], axis=-1),
                   water)
    if options["lakes"]:
        rgb = np.where(np.asarray(ground["lake"], dtype=bool)[..., None], lake_rgb, rgb)
    return np.where(np.isfinite(rgb), rgb, sea)


def _carried(value: np.ndarray, cell_land: np.ndarray):
    """A measure ready to read at tiles' pixels: ``(field, where)``. One
    saved on the land only (or the sea only) is carried a few cells past
    its edge, and is shown on the drawn land (``where`` "land") or sea
    ("sea"); one with other gaps keeps them (its known cells' mask). Read
    as it was, the empty cells' gaps reached two cells inland, a grey
    staircase along every coast."""
    from .map_tiles import _extend
    known = np.isfinite(value)
    if known.all():
        return value.astype(np.float32), None
    filled = _extend(np.where(known, value, 0.0), known)
    if np.mean(known == cell_land) > 0.97:
        return filled, "land"
    if np.mean(known == ~cell_land) > 0.97:
        return filled, "sea"
    return filled, known.astype(np.float32)


def _measure(carried, land: np.ndarray, continuous):
    """A measure (``_carried``) read at a tile's pixels."""
    field, where = carried
    read = continuous(field)
    if where is None:
        return read
    shown = (land if isinstance(where, str) and where == "land"
             else ~land if isinstance(where, str) else continuous(where) >= 0.5)
    return np.where(shown, read, np.nan)


def _paint_flow(source, view: str, ground: dict, shade: np.ndarray) -> np.ndarray:
    """The pressure or sea-surface anomaly under a flow view's arrows, in
    the ramp and range of the World map's own sheet (world/render.py), over
    the plain lit ground (as the continent maps draw it). The winds carry
    their sheet's isobars, a screen pixel or so wide at every zoom."""
    from .continent_catalog import FIGURES, _paint_figure
    made = native(source, view)
    row = FIGURES["currents" if view == "currents" else "winds"]
    values = _on_grid(made["fill"], ground, source)
    signed = np.where(ground["land"], np.maximum(ground["z"], 1.0), np.minimum(ground["z"], -1.0))
    rgb = _paint_figure("currents" if view == "currents" else "winds", {"_figure": values},
                        {"signed": signed, "land": ground["land"], "shade": shade},
                        {"value_scale": {"minimum": row["low"], "maximum": row["high"]}},
                        ground["style"])
    if view != "currents" and np.ndim(values) == 2 and min(np.shape(values)) > 1:
        from .map_tiles import TILE_PX_PER_SCREEN_PX
        from .render import _ink_lines
        from .sheet_style import (ISOBAR_FINE_FROM_PX, ISOBAR_FINE_STEP_HPA, ISOBAR_INK,
                                  ISOBAR_STEP_HPA)
        # Fewer isobars while the whole world is in view: at fit, every
        # 4 hPa was a ruled page of parallel lines between the winds.
        across_px = ground["scale"] * source.columns / TILE_PX_PER_SCREEN_PX
        step = ISOBAR_FINE_STEP_HPA if across_px >= ISOBAR_FINE_FROM_PX else ISOBAR_STEP_HPA
        pressure = np.asarray(values, dtype=np.float32)
        down, across = np.gradient(pressure)
        level = np.abs(pressure / step - np.round(pressure / step)) * step
        level = level / np.maximum(np.hypot(down, across), 1e-6)
        rgb = np.asarray(rgb, dtype=np.float32)
        _ink_lines(rgb, np.where(np.isfinite(level), level, 1e6),
                   0.3 * TILE_PX_PER_SCREEN_PX, ISOBAR_INK, 0.45)
    return rgb


def _on_grid(field: np.ndarray, ground: dict, source) -> np.ndarray:
    """``field`` read bilinear at the tile's pixels, on its own grid (the
    seasonal winds are saved on a grid half the world's)."""
    from .map_tiles import _sample_points
    rows, columns = field.shape
    fx = (ground["sx"] + 0.5) * columns / source.columns - 0.5
    fy = (ground["sy"] + 0.5) * rows / source.rows - 0.5
    return _sample_points(np.asarray(field, dtype=np.float32), fx, fy)


def flow_paths(source, view: str, bounds: dict, tile_size: int, reach_px: int = 8) -> list:
    """A flow view's arrows over one tile, in its pixels: short lines traced
    along the saved winds or currents from a lattice of seeds anchored to
    the world's cells, each as long as its flow is strong (the sheet's
    compressed scale), with a head. A tile draws every arrow that reaches
    it; the browser clips each tile's ink to its own square, so an arrow
    crossing a seam is drawn whole by the two tiles it lies in."""
    from .map_tiles import TILE_PX_PER_SCREEN_PX, _sample_points
    made = native(source, view)
    u, v = made["u"], made["v"]
    rows, columns = u.shape
    # Tile pixels per cell of the flow's own grid.
    scale = bounds["width"] / columns
    # The spacing and head are screen pixels; a tile is shown at about
    # TILE_PX_PER_SCREEN_PX of its pixels a screen pixel.
    on_screen = TILE_PX_PER_SCREEN_PX
    spacing = 2.0 ** round(math.log2(max(ARROW_SPACING_PX * on_screen / scale, 1e-6)))
    head_px = ARROW_HEAD_PX * on_screen
    step_px = spacing * scale
    longest = ARROW_REACH * step_px
    margin = longest + head_px + reach_px
    x0 = (bounds["x"] - margin) / scale - 0.5
    x1 = (bounds["x"] + tile_size + margin) / scale - 0.5
    y0 = (bounds["y"] - margin) / scale - 0.5
    y1 = (bounds["y"] + tile_size + margin) / scale - 0.5
    # Seeds in the flow grid's cells, a centre at a whole number.
    first_x = math.ceil((x0 + 0.5) / spacing - 0.5)
    first_y = math.ceil((y0 + 0.5) / spacing - 0.5)
    sx = (np.arange(first_x, math.floor((x1 + 0.5) / spacing - 0.5) + 1) + 0.5) * spacing - 0.5
    sy = (np.arange(first_y, math.floor((y1 + 0.5) / spacing - 0.5) + 1) + 0.5) * spacing - 0.5
    sy = sy[(sy > -0.5) & (sy < rows - 0.5)]
    if not (sx.size and sy.size):
        return []
    px, py = np.meshgrid(sx, sy)
    px, py = px.ravel(), py.ravel()
    currents = view == "currents"
    sea = None
    if currents:
        sign = source.coast_sign

        def sea(x, y):
            # The coast's sign on the world's grid, read where the arrow is.
            gx = (x + 0.5) * source.columns / columns - 0.5
            gy = (y + 0.5) * source.rows / rows - 0.5
            return _sample_points(sign, gx, gy) <= 0
        keep = sea(px, py)
        px, py = px[keep], py[keep]
    uu = _sample_points(u, px, py)
    vv = _sample_points(v, px, py)
    magnitude = np.hypot(uu, vv)
    reference = made["reference"]
    shown = magnitude > 0.02 * reference
    px, py, magnitude = px[shown], py[shown], magnitude[shown]
    if not px.size:
        return []
    # The sheet's compressed length scale (world/render.py render_winds).
    length = longest * np.sqrt(np.clip(magnitude / reference, 0.0, 3.0) / 3.0)
    length = np.maximum(length, 0.25 * longest)
    if currents:
        width = np.clip(magnitude / reference * 0.9, 0.45, 1.5)
    else:
        width = np.full(px.shape, 0.8)
    # Traced in pixels: each step reads the flow where the arrow has got to.
    lines = [np.column_stack(((px + 0.5) * scale - bounds["x"], (py + 0.5) * scale - bounds["y"]))]
    alive = np.ones(px.shape, dtype=bool)
    hx, hy = px.copy(), py.copy()
    for _ in range(ARROW_STEPS):
        du = _sample_points(u, hx, hy)
        dv = _sample_points(v, hx, hy)
        if currents:
            # A metre east spans more longitude towards the poles.
            latitude = 90.0 - (hy + 0.5) * 180.0 / rows
            du = du / np.maximum(np.cos(np.deg2rad(latitude)), 0.05)
        norm = np.hypot(du, dv)
        moving = alive & (norm > 1e-9)
        stride = length / ARROW_STEPS / scale
        nx = hx + np.where(moving, du / np.maximum(norm, 1e-9) * stride, 0.0)
        ny = hy - np.where(moving, dv / np.maximum(norm, 1e-9) * stride, 0.0)
        if currents:
            moving &= sea(nx, ny)
        hx = np.where(moving, nx, hx)
        hy = np.where(moving, ny, hy)
        alive = moving
        lines.append(np.column_stack(((hx + 0.5) * scale - bounds["x"],
                                      (hy + 0.5) * scale - bounds["y"])))
    track = np.stack(lines, axis=1)
    paths = []
    head = math.radians(ARROW_HEAD_DEG)
    for index in range(track.shape[0]):
        points = track[index]
        # Repeated points where a line stopped early are dropped.
        moved = np.concatenate([[True], np.any(np.abs(np.diff(points, axis=0)) > 1e-6, axis=1)])
        points = points[moved]
        if len(points) < 2:
            continue
        low, high = points.min(axis=0), points.max(axis=0)
        if (high[0] < -margin or low[0] > tile_size + margin
                or high[1] < -margin or low[1] > tile_size + margin):
            continue
        dx, dy = points[-1] - points[-2]
        angle = math.atan2(dy, dx)
        tip = points[-1]
        left = tip - head_px * np.array((math.cos(angle - head), math.sin(angle - head)))
        right = tip - head_px * np.array((math.cos(angle + head), math.sin(angle + head)))
        line = " ".join(f'{"M" if i == 0 else "L"}{x:.2f},{y:.2f}' for i, (x, y) in enumerate(points))
        line += f" M{left[0]:.2f},{left[1]:.2f} L{tip[0]:.2f},{tip[1]:.2f} L{right[0]:.2f},{right[1]:.2f}"
        paths.append({"d": line, "colour": ARROW_INK, "width": round(float(width[index]), 2),
                      "opacity": 0.85, "kind": "currents" if currents else "winds"})
    return paths


def _projected_lines(source, view: str, made: dict, projection: str) -> list:
    """The flow sheet's own streamlines (world/render.py ``_stream_lines``,
    traced as the published sheet traces them) as sheet fractions in
    ``projection``, cut where the projection cuts the world: ``(points,
    ink, width, lowest, highest)`` for each part."""
    from . import render
    from .presentation import forward_fraction, seam_breaks
    from .render import WIND_WIDTH_PT
    from .sheet_style import (CURRENT_COLD_INK, CURRENT_PLAIN_INK, CURRENT_WARM_INK,
                              WIND_INK)
    u, v = made["u"], made["v"]
    rows, columns = u.shape
    currents = view == "currents"
    across, down = source.columns / columns, source.rows / rows
    dx, dy, speed = render._map_flow(u, v)
    blocked = None
    if currents:
        sign = source.coast_sign

        def blocked(x, y):
            # The drawn coast, read on the world's grid.
            return render._bilinear(sign, (x + 0.5) * across - 0.5, (y + 0.5) * down - 0.5) > 0
        speed = np.where(blocked(*np.meshgrid(np.arange(columns, dtype=np.float64),
                                              np.arange(rows, dtype=np.float64))), 0.0, speed)
    speed = speed.astype(np.float32)
    flowing = speed[speed > 0]
    reference = max(float(np.percentile(flowing, 85)), 1e-9) if flowing.size else 1.0
    separation = columns / (render.CURRENT_LINES_ACROSS if currents else render.WIND_LINES_ACROSS)
    lines = render._stream_lines(dx, dy, speed, separation=separation,
                                 floor=(0.03 if currents else 0.04) * reference, blocked=blocked)
    plain, warm, cold = (np.asarray(c, dtype=np.float64) for c in
                         (CURRENT_PLAIN_INK, CURRENT_WARM_INK, CURRENT_COLD_INK))
    parts = []
    for line in lines:
        strength = float(np.mean(render._bilinear(speed, line[:, 0], line[:, 1]))) / reference
        if currents:
            width = 0.35 + 1.15 * math.sqrt(min(max(strength, 0.0), 3.0))
            t = float(np.clip(np.mean(render._bilinear(made["fill"], line[:, 0], line[:, 1])) / 2.5,
                              -1.0, 1.0))
            ink = plain + (warm - plain) * max(t, 0.0) + (cold - plain) * max(-t, 0.0)
        else:
            width = WIND_WIDTH_PT[0] + WIND_WIDTH_PT[1] * math.sqrt(min(max(strength, 0.0), 3.0))
            ink = np.asarray(WIND_INK, dtype=np.float64)
        lon = (line[:, 0] + 0.5) * 360.0 / columns - 180.0
        lat = 90.0 - (line[:, 1] + 0.5) * 180.0 / rows
        fx, fy = forward_fraction(projection, lon, lat)
        cuts = np.flatnonzero((np.abs(np.diff(fx)) > .1) | (np.abs(np.diff(fy)) > .1)
                              | seam_breaks(projection, lon, lat)) + 1
        colour = "#%02x%02x%02x" % tuple(int(round(c)) for c in ink)
        for part in np.split(np.column_stack((fx, fy)), cuts):
            if len(part) > 1:
                parts.append((part, colour, round(width, 2), part.min(axis=0), part.max(axis=0)))
    return parts


def projected_flow_paths(source, view: str, projection: str, bounds: dict,
                         tile_size: int, reach_px: int = 8) -> list:
    """A flow view's streamlines over one tile of a projected World map,
    in its pixels, each with a head where it ends: the published sheet's
    own lines, traced once a world and projected once a projection. Before
    them a projected map showed the flow's field with no flow drawn on it."""
    from .map_tiles import TILE_PX_PER_SCREEN_PX
    made = native(source, view)
    held = made.setdefault("projected", {})
    if projection not in held:
        with _FLOW_LOCK:
            if projection not in held:
                held[projection] = _projected_lines(source, view, made, projection)
    head_px = ARROW_HEAD_PX * TILE_PX_PER_SCREEN_PX
    head = math.radians(ARROW_HEAD_DEG)
    reach = reach_px + head_px
    width_px = bounds.get("clip_width", tile_size)
    height_px = bounds.get("clip_height", tile_size)
    paths = []
    size = np.array((bounds["width"], bounds["height"]), dtype=np.float64)
    origin = np.array((bounds["x"], bounds["y"]), dtype=np.float64)
    for flow_id, (fractions, colour, width, low, high) in enumerate(held[projection]):
        # Each part's extent is kept with it: a tile skips most parts
        # without reading their points.
        low, high = low * size - origin, high * size - origin
        if (high[0] < -reach or low[0] > width_px + reach
                or high[1] < -reach or low[1] > height_px + reach):
            continue
        points = fractions * size - origin
        line = " ".join(f'{"M" if i == 0 else "L"}{x:.2f},{y:.2f}' for i, (x, y) in enumerate(points))
        dx, dy = points[-1] - points[-2]
        if math.hypot(dx, dy) > 1e-6:
            angle = math.atan2(dy, dx)
            tip = points[-1]
            left = tip - head_px * np.array((math.cos(angle - head), math.sin(angle - head)))
            right = tip - head_px * np.array((math.cos(angle + head), math.sin(angle + head)))
            line += (f" M{left[0]:.2f},{left[1]:.2f} L{tip[0]:.2f},{tip[1]:.2f}"
                     f" L{right[0]:.2f},{right[1]:.2f}")
        paths.append({"d": line, "colour": colour, "width": width, "flow_id": flow_id,
                      "opacity": 0.85 if view == "currents" else 0.92,
                      "kind": "currents" if view == "currents" else "winds"})
    return paths
