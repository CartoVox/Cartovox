"""A flat world as a Library world (docs/design/flat-worlds.md, P2; experimental).

A flat world's folder (world/flat_world.py) carries the files any world
opens with, and the World map reads it through this module rather than
through the globe's readers, which measure a sphere:

* :func:`record` is the flat world's card on the World map (its sheet, edge,
  sun, cells and measures), in place of the Planet card;
* :func:`map_catalog` lists its maps for the World map (the plane is the
  map: no projection, a km scale);
* :func:`cell` is the cell inspector's reading at a point;
* :func:`places` is Find places: its landmasses, highest ground, lakes and
  largest rivers;
* :func:`geojson` is its features in km on the sheet.

Points arrive as the World map sends every point, in degrees of the map's
frame: on a flat world those are **frame degrees**, the sheet laid over the
globe's equirectangular frame (world/planar_grid.py), so the page's pointer
and pins need no second geometry.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import numpy as np

from .ui_text import Text

FLAT_FILE = "flat_world.json"
#: The World map's views of a flat world: id, file, group, title, description.
VIEWS = (
    ("flat_relief", "relief", "terrain", "Relief",
     "The ground and the sea floor, shaded, with rivers and lakes."),
    ("flat_biomes", "biomes", "life_society", "Biomes",
     "What grows where, from the flat world's temperature and rain."),
    ("flat_sunlight", "sunlight", "climate", "Sunlight",
     "The year's mean sunlight from the flat world's own sun."),
    ("flat_temperature", "temperature", "climate", "Temperature",
     "The year's mean temperature near the ground."),
    ("flat_rain", "rain", "climate", "Rain",
     "The year's rain, carried from the sea by the winds."),
    ("flat_winds", "winds", "water_air", "Winds",
     "The surface winds, down the pressure gradient and turned as the world turns them."),
    ("flat_currents", "currents", "water_air", "Ocean currents",
     "The sea's surface currents: the wind's gyre in each sea, crowding against the "
     "western shores on a spinning world."),
    ("flat_koppen", "koppen", "climate", "Köppen climates",
     "The Köppen-Geiger climate classes, from the flat world's twelve months."),
    ("flat_rivers", "rivers", "water_air", "River regimes",
     "The rivers by the year they keep: perennial rivers that never run dry, seasonal ones "
     "that shrink in the dry months, ephemeral ones that run only in the wettest; open "
     "lakes blue, closed salt lakes teal."),
    ("flat_plates", "plates", "terrain", "Tectonic plates",
     "The plates of the plane and their boundaries: closing red, opening blue, sliding white."),
)
HOME_VIEW = "flat_relief"
#: Find places: how many of each kind of place are listed.
PLACE_LIMITS = {"lands": 24, "extremes": 8, "lakes": 16, "rivers": 16}
#: The flat plane's coordinates in a GeoJSON export.
PLANE_CRS = {
    "name": "CartoVox flat sheet",
    "units": "km",
    "origin": "the middle of the sheet",
    "x": "km toward the right of the map (east)",
    "y": "km toward the top of the map (north)",
    "note": ("A flat world is a plane: these coordinates are kilometres on the "
             "sheet, not longitude and latitude."),
}


def is_flat_world(world_dir: str) -> bool:
    """Whether a saved world is a flat world."""
    return bool(world_dir) and os.path.isfile(os.path.join(world_dir, FLAT_FILE))


def summary(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    found = read_json(os.path.join(world_dir, FLAT_FILE), {}) or {}
    return found if isinstance(found, dict) else {}


def _config(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    found = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return found if isinstance(found, dict) else {}


def _fields(world_dir: str, names) -> Dict[str, np.ndarray]:
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This flat world has no saved fields")
    with np.load(path, allow_pickle=False) as data:
        return {name: np.asarray(data[name]) for name in names if name in data.files}


def saved_grid(world_dir: str, fields: Optional[Dict[str, np.ndarray]] = None):
    """The flat world's grid as it was built, its outline from the archive."""
    from .planar_grid import saved_planar_grid
    flat = summary(world_dir)
    shape = (flat.get("grid") or {})
    inside = (fields or {}).get("flat_inside")
    if inside is None:
        inside = _fields(world_dir, ("flat_inside",)).get("flat_inside")
    width = int(shape.get("width") or (inside.shape[1] if inside is not None else 0)) or None
    height = int(shape.get("height") or (inside.shape[0] if inside is not None else 0)) or None
    return saved_planar_grid(_config(world_dir), width, height, inside=inside)


def record(world_dir: str) -> Dict[str, Any]:
    """What the World map's flat-world card shows."""
    flat = summary(world_dir)
    keys = ("schema_version", "experimental", "seed", "grid", "sheet_km", "outline", "edge",
            "sun", "sun_path_km", "world_area_km2", "land_share", "land_area_km2", "plates",
            "elevation_m", "insolation_wm2", "temperature_c", "rain_mm", "wind_ms",
            "river_cells", "lake_cells", "largest_discharge_m3s", "sculpt_marks")
    card = {key: flat.get(key) for key in keys if key in flat}
    config = _config(world_dir)
    card["sun_height_km"] = config.get("flat_sun_height_km")
    card["wind_turn_deg"] = config.get("flat_wind_turn_deg")
    card["season_swing"] = config.get("flat_season_swing")
    card["spin_gradient"] = config.get("flat_spin_gradient")
    card["day_hours"] = config.get("day_length_hours")
    from .flat_world import SCULPT_MODES, sculpt_marks
    card["sculpt"] = {"modes": list(SCULPT_MODES), "marks": sculpt_marks(world_dir)}
    return card


def library_card(world_dir: str) -> Optional[Dict[str, Any]]:
    """A Library card's line for a flat world, or None for any other."""
    if not is_flat_world(world_dir):
        return None
    flat = summary(world_dir)
    return {"sheet_km": flat.get("sheet_km"), "edge": flat.get("edge"),
            "outline": flat.get("outline"), "experimental": True}


# ---------------------------------------------------------------------------
# The World map's views
# ---------------------------------------------------------------------------

def map_catalog(world_id: str, world_dir: str) -> Dict[str, Any]:
    """The flat world's maps, as the World map's catalogue lists views."""
    from .map_catalog import MAP_GROUPS
    flat = summary(world_dir)
    grid = flat.get("grid") or {}
    cell_km = float(grid.get("cell_km") or 0.0)
    views: List[Dict[str, Any]] = []
    for view_id, name, group, title, description in VIEWS:
        relative = os.path.join("maps", f"{name}.png")
        path = os.path.join(world_dir, relative)
        available = os.path.isfile(path)
        url = None
        size = None
        if available:
            stamp = f"{os.stat(path).st_mtime_ns:x}"
            url = (f"/api/worlds/{quote(world_id, safe='')}/file/maps/{quote(name)}.png"
                   f"?world_revision={stamp}")
            from PIL import Image
            with Image.open(path) as image:
                size = {"width": image.width, "height": image.height}
        views.append({
            "id": view_id, "group": group, "title": Text(title),
            "description": Text(description), "available": available,
            "render_state": "ready" if available else "unavailable",
            "inspectable": True, "layout": "world-map", "kind": "flat",
            "url": url, "download_name": f"{name}.png", "flat": True,
            "turnable": False,
            "projection": {"id": "flat_sheet", "frame": "sheet",
                           "label": Text("The flat sheet, drawn as it is")},
            "resolution": {"mode": "original", "km_per_cell": cell_km,
                           "source_dimensions": size,
                           "simulation": {"width": grid.get("width"),
                                          "height": grid.get("height"),
                                          "km_per_cell": cell_km}},
        })
    used = {view["group"] for view in views}
    from .ui_text import sidecars
    return sidecars({
        "schema_version": 1,
        "flat_world": True,
        "presentation": {"home_view": HOME_VIEW, "projection": "flat_sheet",
                         "map_style": "flat", "style_options": []},
        "groups": [dict(group) for group in MAP_GROUPS if group["id"] in used],
        "evidence_classes": [],
        "tasks": [],
        "views": views,
        "available_count": sum(bool(view["available"]) for view in views),
        "total_count": len(views),
    })


# ---------------------------------------------------------------------------
# The cell inspector
# ---------------------------------------------------------------------------

CELL_FIELDS = ("elevation", "land", "lake", "is_river", "temp_annual", "temp_warmest",
               "temp_coldest", "precip_annual", "discharge_mean_m3s", "biome_id",
               "plate_id", "boundary_type", "continental_crust", "landmass_id",
               "wind_u", "wind_v", "flat_inside", "flat_insolation_wm2", "flat_daylight",
               "flat_koppen", "flat_growing_months", "flat_snow_share", "flat_sea_ice_months",
               "current_u", "current_v", "discharge_min_m3s", "discharge_peak_m3s",
               "permanence_index", "channel_regime_id", "drainage_km2", "lake_regime_id",
               "lake_depth_m", "snowmelt_fraction",
               "discharge_midwinter_m3s", "discharge_spring_m3s", "discharge_midsummer_m3s",
               "discharge_autumn_m3s")


def _koppen(index):
    """A Köppen class as the cell inspector reads one, or None off land."""
    from .koppen import class_row
    row = class_row(int(index)) if index is not None and int(index) >= 0 else None
    return {"code": row[0], "name": Text(row[1])} if row else None


def frame_cell(latitude: float, longitude: float, width: int, height: int) -> tuple:
    """The cell under a point given in frame degrees, as the World map's
    pointer reads it (web/map-geometry.js latLonToGridCell)."""
    lon = ((float(longitude) + 180.0) % 360.0 + 360.0) % 360.0
    row = min(height - 1, max(0, int(math.floor((90.0 - float(latitude)) / 180.0 * height))))
    col = min(width - 1, max(0, int(math.floor(lon / 360.0 * width))))
    return row, col


def _value(fields, name, row, col, digits=None):
    values = fields.get(name)
    if values is None:
        return None
    value = values[row, col].item()
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, digits) if digits is not None else value
    return value


def cell(world_dir: str, latitude: float, longitude: float) -> Dict[str, Any]:
    """The flat world's saved fields at a point, in the cell inspector's shape."""
    from .biomes import BIOME_NAMES
    from .tectonics import BOUNDARY_NAMES
    from .ui_text import sidecars
    if not (math.isfinite(latitude) and math.isfinite(longitude)) or not -90.0 <= latitude <= 90.0:
        raise ValueError("Latitude must be between -90 and 90")
    fields = _fields(world_dir, CELL_FIELDS)
    if "elevation" not in fields:
        raise ValueError("This flat world has no saved ground")
    height, width = fields["elevation"].shape
    grid = saved_grid(world_dir, fields)
    row, col = frame_cell(latitude, longitude, width, height)
    inside = bool(_value(fields, "flat_inside", row, col)) if "flat_inside" in fields else True
    land = bool(_value(fields, "land", row, col))
    lake = bool(_value(fields, "lake", row, col))
    water_body = None if inside and land and not lake else ("lake" if lake else "ocean")
    biome_id = _value(fields, "biome_id", row, col)
    biome_id = int(biome_id) if biome_id is not None and biome_id >= 0 else None
    boundary = _value(fields, "boundary_type", row, col) or 0
    lat_c, lon_c = grid.lat_deg[row], grid.lon_deg[col]
    x_km, y_km = float(grid.x_km[col]), float(grid.y_km[row])
    edge_km = min(x_km + grid.width_km / 2.0, grid.width_km / 2.0 - x_km,
                  y_km + grid.height_km / 2.0, grid.height_km / 2.0 - y_km)
    wind_u = _value(fields, "wind_u", row, col) or 0.0
    wind_v = _value(fields, "wind_v", row, col) or 0.0
    landmass = _value(fields, "landmass_id", row, col) or 0
    answer = {
        "schema_version": 1,
        "flat_world": True,
        "coordinates": {
            "latitude": round(float(latitude), 4), "longitude": round(float(longitude), 4),
            "row": row, "column": col,
            "cell_center_latitude": round(float(lat_c), 4),
            "cell_center_longitude": round(float(lon_c), 4),
            "grid_width": width, "grid_height": height,
            "x_km": round(x_km, 1), "y_km": round(y_km, 1),
            "cell_km": round(grid.cell_km, 3),
        },
        "surface": {
            "kind": "void" if not inside else ("water" if water_body else "land"),
            "water_body": water_body if inside else None,
            "elevation_m": _value(fields, "elevation", row, col, 1),
            "continental_crust": bool(_value(fields, "continental_crust", row, col)),
            "plate_id": _value(fields, "plate_id", row, col),
            "boundary": {"code": int(boundary),
                         "name": Text(BOUNDARY_NAMES.get(int(boundary), "plate interior"))},
        },
        "climate": {
            "temperature_annual_c": _value(fields, "temp_annual", row, col, 1),
            "temperature_warmest_c": _value(fields, "temp_warmest", row, col, 1),
            "temperature_coldest_c": _value(fields, "temp_coldest", row, col, 1),
            "precipitation_annual_mm": _value(fields, "precip_annual", row, col, 0),
            "insolation_wm2": _value(fields, "flat_insolation_wm2", row, col, 1),
            "daylight_share": _value(fields, "flat_daylight", row, col, 3),
            "wind_ms": round(math.hypot(wind_u, wind_v), 2),
            "koppen": _koppen(_value(fields, "flat_koppen", row, col)),
            "growing_months": _value(fields, "flat_growing_months", row, col),
            "snow_share": _value(fields, "flat_snow_share", row, col, 3),
            "sea_ice_months": _value(fields, "flat_sea_ice_months", row, col),
            "current_ms": round(math.hypot(_value(fields, "current_u", row, col) or 0.0,
                                           _value(fields, "current_v", row, col) or 0.0), 3),
        },
        "hydrology": _hydrology(fields, row, col, lake),
        "ecology": {
            "biome_id": biome_id,
            "biome": Text(BIOME_NAMES[biome_id]) if biome_id is not None
            and biome_id < len(BIOME_NAMES) else None,
        },
        "flat": {
            "x_km": round(x_km, 1), "y_km": round(y_km, 1),
            "from_edge_km": round(max(edge_km, 0.0), 1),
            "edge": grid.edge, "inside": inside,
            "landmass": int(landmass) or None,
        },
    }
    return sidecars(answer)


def _hydrology(fields, row, col, lake) -> Dict[str, Any]:
    """The cell's river and lake as the globe's cell inspector words them
    (world/cell_inspector.py): the river's regime, its months' flow and how
    much of it is snowmelt, the lake's kind and depth."""
    from .hydrology import CHANNEL_REGIME_NAMES, LAKE_REGIME_NAMES
    regime = int(_value(fields, "channel_regime_id", row, col) or 0)
    lake_regime = int(_value(fields, "lake_regime_id", row, col) or 0)
    return {
        "river": bool(_value(fields, "is_river", row, col)),
        "river_regime_id": regime or None,
        "river_regime": CHANNEL_REGIME_NAMES.get(regime, "none"),
        "lake": lake,
        "lake_regime": LAKE_REGIME_NAMES.get(lake_regime, "none") if lake else None,
        "lake_depth_m": _value(fields, "lake_depth_m", row, col, 1) if lake else None,
        "mean_discharge_m3s": _value(fields, "discharge_mean_m3s", row, col, 1),
        "minimum_discharge_m3s": _value(fields, "discharge_min_m3s", row, col, 1),
        "peak_discharge_m3s": _value(fields, "discharge_peak_m3s", row, col, 1),
        "seasonal_discharge_m3s": {
            season: _value(fields, f"discharge_{season}_m3s", row, col, 1)
            for season in ("midwinter", "spring", "midsummer", "autumn")},
        "permanence_index": _value(fields, "permanence_index", row, col, 3),
        "drainage_km2": _value(fields, "drainage_km2", row, col, 0),
        "snowmelt_share": _value(fields, "snowmelt_fraction", row, col, 3),
    }


# ---------------------------------------------------------------------------
# Find places
# ---------------------------------------------------------------------------

def _place(identifier, name, kind, kind_label, subtitle, grid, row, col, facts, fields):
    lat, lon = float(grid.lat_deg[row]), float(grid.lon_deg[col])
    search = " ".join(str(part) for part in (name, kind_label, subtitle) if part).casefold()
    entry = {
        "id": identifier, "name": name, "kind": kind, "kind_label": kind_label,
        "subtitle": subtitle, "lat": round(lat, 4), "lon": round(lon, 4), "search": search,
        "cell": {"row": int(row), "col": int(col), "height": grid.h, "width": grid.w},
        "x_km": round(float(grid.x_km[col]), 1), "y_km": round(float(grid.y_km[row]), 1),
        "facts": {key: None for key in ("elevation", "temperature", "rainfall", "population",
                                        "coast", "realm", "biome", "port")},
        "sources": {}, "readings": {},
    }
    for key, field in (("elevation", "elevation"), ("temperature", "temp_annual"),
                       ("rainfall", "precip_annual")):
        value = _value(fields, field, row, col, 1)
        if value is not None:
            entry["facts"][key] = value
            entry["sources"][key] = "Saved world cell at the map pin"
    entry["facts"].update(facts)
    return entry


def _components(mask):
    """Four-connected pieces of a mask (no wrap), largest first, as arrays
    of flat indices."""
    h, w = mask.shape
    seen = np.zeros(mask.size, dtype=bool)
    flat = mask.ravel()
    pieces = []
    for start in np.flatnonzero(flat).tolist():
        if seen[start]:
            continue
        seen[start] = True
        stack, cells = [start], []
        while stack:
            index = stack.pop()
            cells.append(index)
            r, c = divmod(index, w)
            for nr, nc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= nr < h and 0 <= nc < w:
                    other = nr * w + nc
                    if flat[other] and not seen[other]:
                        seen[other] = True
                        stack.append(other)
        pieces.append(np.array(cells))
    pieces.sort(key=len, reverse=True)
    return pieces


def places(world_dir: str) -> Dict[str, Any]:
    """Find places on a flat world: its landmasses, highest ground, lakes and
    largest rivers. They have no names yet (naming comes in a later phase),
    so each is called by what it is and its rank."""
    from .ui_text import sidecars
    fields = _fields(world_dir, CELL_FIELDS)
    grid = saved_grid(world_dir, fields)
    from .manifest import read_json
    world_summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    rows: List[Dict[str, Any]] = []
    area = grid.cell_km ** 2
    for land in (world_summary.get("landmasses") or [])[:PLACE_LIMITS["lands"]]:
        try:
            row, col = grid.cell_at(float(land["x_km"]), float(land["y_km"]))
        except (KeyError, TypeError, ValueError):
            continue
        kind = "continents" if float(land.get("area_km2") or 0) >= 2.0e6 else "lands"
        rows.append(_place(
            f"flat:land:{land['id']}", Text("Landmass {number}", number=land["id"]), kind,
            Text("Continent") if kind == "continents" else Text("Landmass"),
            Text("{area} km²", area=f"{float(land.get('area_km2') or 0):,.0f}"),
            grid, row, col, {}, fields))
    elevation = fields["elevation"]
    land_mask = fields.get("land", elevation > 0).astype(bool)
    if land_mask.any():
        # The highest cell of each of the largest landmasses, then any others.
        ids = fields.get("landmass_id")
        order = np.argsort(np.where(land_mask, elevation, -np.inf), axis=None)[::-1]
        taken: set = set()
        for index in order.tolist():
            if len([r for r in rows if r["kind"] == "extremes"]) >= PLACE_LIMITS["extremes"]:
                break
            row, col = divmod(index, grid.w)
            if not land_mask[row, col]:
                break
            owner = int(ids[row, col]) if ids is not None else index
            if owner in taken:
                continue
            taken.add(owner)
            number = len(taken)
            rows.append(_place(
                f"flat:peak:{number}",
                Text("Highest ground") if number == 1 else Text("High point {number}", number=number),
                "extremes", Text("Highest point"),
                Text("{height} m", height=f"{float(elevation[row, col]):,.0f}"),
                grid, row, col, {}, fields))
    lake = fields.get("lake")
    if lake is not None and lake.any():
        for number, cells in enumerate(_components(lake.astype(bool))[:PLACE_LIMITS["lakes"]], 1):
            middle = cells[len(cells) // 2]
            row, col = divmod(int(middle), grid.w)
            rows.append(_place(
                f"flat:lake:{number}", Text("Lake {number}", number=number), "lakes",
                Text("Lake"), Text("{area} km²", area=f"{len(cells) * area:,.0f}"),
                grid, row, col, {}, fields))
    discharge = fields.get("discharge_mean_m3s")
    river = fields.get("is_river")
    if discharge is not None and river is not None and river.any():
        # A river is named by its mouth: the largest flows that reach the
        # sea or a lake, one per river.
        flow = np.where(river.astype(bool), discharge, 0.0)
        pieces = _components(river.astype(bool))
        mouths = []
        for cells in pieces:
            best = int(cells[np.argmax(flow.ravel()[cells])])
            mouths.append((float(flow.ravel()[best]), best))
        mouths.sort(reverse=True)
        for number, (value, index) in enumerate(mouths[:PLACE_LIMITS["rivers"]], 1):
            row, col = divmod(index, grid.w)
            rows.append(_place(
                f"flat:river:{number}", Text("River {number}", number=number), "rivers",
                Text("River"), Text("{flow} m³/s", flow=f"{value:,.0f}"),
                grid, row, col, {}, fields))
    order = {"continents": 0, "lands": 1, "extremes": 2, "rivers": 3, "lakes": 4}
    rows.sort(key=lambda row: (order.get(row["kind"], 5), row["id"]))
    return sidecars({
        "version": 1, "flat_world": True,
        "world_name": world_summary.get("world_name") or "",
        "entries": rows,
        "warnings": [Text("A flat world's places have no names yet; each is called by what it is.")],
        "coverage": {key: sum(row["facts"][key] is not None for row in rows)
                     for key in ("elevation", "temperature", "rainfall", "population", "coast",
                                 "realm", "biome", "port")},
    })


# ---------------------------------------------------------------------------
# GeoJSON in km
# ---------------------------------------------------------------------------

def outline_rings(mask) -> List[List[tuple]]:
    """The boundary of a mask's cells as closed rings of cell corners
    ``(col, row)``, the mask on each ring's left as it is walked with rows
    running down (so exteriors and holes turn opposite ways)."""
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    padded = np.zeros((h + 2, w + 2), dtype=bool)
    padded[1:-1, 1:-1] = mask
    edges: Dict[tuple, List[tuple]] = {}

    def add(a, b):
        edges.setdefault(a, []).append(b)

    rows, cols = np.nonzero(padded[1:-1, 1:-1])
    for r, c in zip(rows.tolist(), cols.tolist()):
        pr, pc = r + 1, c + 1
        # Each side with no neighbour of the mask is a boundary edge, walked
        # clockwise round the cell (on screen, rows down).
        if not padded[pr - 1, pc]:
            add((c, r), (c + 1, r))
        if not padded[pr, pc + 1]:
            add((c + 1, r), (c + 1, r + 1))
        if not padded[pr + 1, pc]:
            add((c + 1, r + 1), (c, r + 1))
        if not padded[pr, pc - 1]:
            add((c, r + 1), (c, r))
    rings = []
    while edges:
        start = next(iter(edges))
        ring = [start]
        here = start
        while True:
            targets = edges.get(here)
            if not targets:
                break
            nxt = targets.pop()
            if not targets:
                del edges[here]
            if nxt == start:
                break
            ring.append(nxt)
            here = nxt
        if len(ring) >= 3:
            # Drop corners on straight runs.
            kept = [p for i, p in enumerate(ring)
                    if not ((ring[i - 1][0] == p[0] == ring[(i + 1) % len(ring)][0])
                            or (ring[i - 1][1] == p[1] == ring[(i + 1) % len(ring)][1]))]
            rings.append(kept or ring)
    return rings


def _ring_area(ring) -> float:
    return 0.5 * sum(ring[i][0] * ring[(i + 1) % len(ring)][1]
                     - ring[(i + 1) % len(ring)][0] * ring[i][1] for i in range(len(ring)))


def _inside_ring(point, ring) -> bool:
    x, y = point
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % len(ring)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _polygons(mask, grid) -> List[List[List[List[float]]]]:
    """A mask's cells as GeoJSON polygons in sheet km, holes in their owners."""
    left, top = -grid.width_km / 2.0, grid.height_km / 2.0

    def km(point):
        return [round(left + point[0] * grid.cell_km, 3), round(top - point[1] * grid.cell_km, 3)]

    rings = outline_rings(mask)
    # Walked with rows down, an exterior turns clockwise on screen: a positive
    # area in (col, row); a hole turns the other way.
    exteriors = [ring for ring in rings if _ring_area(ring) > 0]
    holes = [ring for ring in rings if _ring_area(ring) <= 0]
    polygons = [[ring] for ring in exteriors]
    for hole in holes:
        # Just off one of the hole's corners: inside whichever exterior
        # holds the hole.
        probe = (hole[0][0] + 0.25, hole[0][1] + 0.25)
        for polygon in polygons:
            if _inside_ring(probe, polygon[0]):
                polygon.append(hole)
                break
    out = []
    for polygon in polygons:
        # Turned into km north, an exterior walked this way turns clockwise;
        # GeoJSON asks for counter-clockwise exteriors and clockwise holes.
        out.append([[km(p) for p in (ring + ring[:1])[::-1]] for ring in polygon])
    return out


def geojson(world_dir: str) -> Dict[str, Any]:
    """The flat world's features on its own plane (:data:`PLANE_CRS`): its
    outline, landmasses, lakes, rivers and highest points."""
    fields = _fields(world_dir, CELL_FIELDS + ("landmass_id",))
    grid = saved_grid(world_dir, fields)
    features: List[Dict[str, Any]] = []
    for polygon in _polygons(grid.inside, grid):
        features.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": polygon},
                         "properties": {"kind": "world_outline", "edge": grid.edge}})
    land_ids = fields.get("landmass_id")
    from .manifest import read_json
    world_summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    for land in world_summary.get("landmasses") or []:
        if land_ids is None:
            break
        mask = land_ids == int(land["id"])
        if not mask.any():
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "MultiPolygon", "coordinates": _polygons(mask, grid)},
            "properties": {"kind": "landmass", "id": int(land["id"]),
                           "name": f"Landmass {land['id']}",
                           "area_km2": land.get("area_km2")},
        })
    lake = fields.get("lake")
    if lake is not None and lake.any():
        features.append({
            "type": "Feature",
            "geometry": {"type": "MultiPolygon", "coordinates": _polygons(lake.astype(bool), grid)},
            "properties": {"kind": "lakes"},
        })
    river = fields.get("is_river")
    discharge = fields.get("discharge_mean_m3s")
    if river is not None and river.any():
        flat_downstream = _downstream(world_dir)
        segments = []
        for index in np.flatnonzero(river.ravel()).tolist():
            target = int(flat_downstream[index]) if flat_downstream is not None else -1
            if target < 0:
                continue
            r0, c0 = divmod(index, grid.w)
            r1, c1 = divmod(target, grid.w)
            if abs(c1 - c0) > 1 or abs(r1 - r0) > 1:
                continue  # across a torus's seam
            segments.append([[round(float(grid.x_km[c0]), 3), round(float(grid.y_km[r0]), 3)],
                             [round(float(grid.x_km[c1]), 3), round(float(grid.y_km[r1]), 3)]])
        if segments:
            features.append({
                "type": "Feature",
                "geometry": {"type": "MultiLineString", "coordinates": segments},
                "properties": {"kind": "rivers",
                               "largest_discharge_m3s": round(float(np.max(discharge)), 1)
                               if discharge is not None else None},
            })
    for entry in places(world_dir)["entries"]:
        if entry["kind"] != "extremes":
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [entry["x_km"], entry["y_km"]]},
            "properties": {"kind": "high_point", "name": str(entry["name"]),
                           "elevation_m": entry["facts"].get("elevation")},
        })
    flat = summary(world_dir)
    return {"type": "FeatureCollection",
            "coordinate_system": dict(PLANE_CRS, sheet_km=flat.get("sheet_km"),
                                      cell_km=round(grid.cell_km, 3), edge=grid.edge),
            "features": features}


def _downstream(world_dir: str) -> Optional[np.ndarray]:
    path = os.path.join(world_dir, "flat_world.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path, allow_pickle=False) as data:
        return np.asarray(data["downstream"]).ravel() if "downstream" in data.files else None
