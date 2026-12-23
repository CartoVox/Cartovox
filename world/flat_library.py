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
    ("flat_realms", "realms", "life_society", "Realms and roads",
     "Each realm in its own colour with its borders, the roads by their rank, the sea lanes, "
     "and the places: capitals as squares, regional centres as rings, towns as dots."),
)
HOME_VIEW = "flat_relief"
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


#: Fields up to this size stay decoded between two cells of one world.
KEEP_FIELD_BYTES = 64 * 1024 * 1024
_KEPT: Dict[str, Any] = {}


def _cell_fields(world_dir: str) -> Dict[str, np.ndarray]:
    """The fields :func:`cell` reads. A book or a tabletop module asks for a
    thousand cells of one world, and each decoded all of them again: a small
    world's are kept, until its archive changes or another world is read."""
    path = os.path.join(world_dir, "world_data.npz")
    try:
        info = os.stat(path)
        stamp = (os.path.realpath(path), info.st_size, info.st_mtime_ns, info.st_ino)
    except OSError:
        return _fields(world_dir, CELL_FIELDS)
    kept = _KEPT.get("fields")
    if kept and kept[0] == stamp:
        return kept[1]
    fields = _fields(world_dir, CELL_FIELDS)
    if sum(field.nbytes for field in fields.values()) <= KEEP_FIELD_BYTES:
        for field in fields.values():
            field.setflags(write=False)
        _KEPT["fields"] = (stamp, fields)
    return fields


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


def record(world_dir: str, *, system_root: Optional[str] = None,
           ring_id: Optional[str] = None) -> Dict[str, Any]:
    """What the World map's flat-world card shows."""
    from .ring_system import is_ring_system, public_record, ring_dir as resolve_ring_dir
    if system_root is None and is_ring_system(world_dir):
        system_root = world_dir
        world_dir = resolve_ring_dir(system_root, ring_id)
    flat = summary(world_dir)
    keys = ("schema_version", "experimental", "seed", "grid", "sheet_km", "outline", "edge",
            "sun", "sun_path_km", "world_area_km2", "land_share", "land_area_km2", "plates",
            "elevation_m", "insolation_wm2", "temperature_c", "rain_mm", "wind_ms",
            "river_cells", "lake_cells", "largest_discharge_m3s", "sculpt_marks",
            "ring_system_lighting")
    card = {key: flat.get(key) for key in keys if key in flat}
    config = _config(world_dir)
    if "ringworld" in flat:
        # A ring saved before its light source was recorded reads it from
        # its settings, as it was built.
        spec = {"light_source": config.get("ring_light_source") or "central", **flat["ringworld"]}
        card["ringworld"] = dict(spec, **_ring_engineering(world_dir, spec, config))
        # Existing summaries use circumference_km for the length of the sheet.
        # The Library exposes both distances for an independent physical radius.
        card["ringworld"]["mapped_length_km"] = spec["circumference_km"]
        card["ringworld"]["physical_circumference_km"] = math.tau * spec["radius_km"]
    if "torus" in flat:
        card["torus"] = flat["torus"]
    if "ringworld" not in flat and "torus" not in flat:
        from .sky_observatory import authored_moon_count
        moon_count = authored_moon_count(world_dir)
        if moon_count:
            card["moon_count"] = moon_count
    if flat.get("outline") != "mask":
        from .flat_workshop import SHEET_FIELDS
        from .generation_quality import tier_for_grid
        fields = SHEET_FIELDS
        if flat.get("edge") == "ring":
            from .ringworld import WORKSHOP_FIELDS
            fields = WORKSHOP_FIELDS
        elif flat.get("edge") == "torus":
            fields = ("torus_major_km", "torus_minor_km", "torus_density_gcc", "torus_spin_hours",
                      "torus_tube_scale", "torus_landform", "torus_pattern_strength", "torus_physics_note", "axial_tilt_deg",
                      "stellar_irradiance_wm2", "year_length_days", "day_length_hours", "target_land_fraction",
                      "craton_warp", "max_orogeny_m", "civilisation", "realm_source", "generated_lore",
                      "generated_languages")
        card["workshop"] = {"seed": flat.get("seed"), "detail": tier_for_grid(config.get("width")),
                            "settings": {key: config[key] for key in fields if key in config}}
        settings = card["workshop"]["settings"]
        if settings.get("ring_globe_land_mode", "").endswith("_biomes"):
            settings["ring_globe_land_mode"] = settings["ring_globe_land_mode"].removesuffix("_biomes")
            settings["ring_globe_biomes"] = True
    card["sun_height_km"] = flat.get("ringworld", {}).get("radius_km", config.get("flat_sun_height_km"))
    card["wind_turn_deg"] = config.get("flat_wind_turn_deg")
    card["season_swing"] = config.get("flat_season_swing")
    card["spin_gradient"] = config.get("flat_spin_gradient")
    card["day_hours"] = flat.get("ringworld", {}).get("cycle_hours", config.get("day_length_hours"))
    if "torus" in flat:
        card["day_hours"] = flat["torus"].get("spin_hours", card["day_hours"])
        card["sun_height_km"] = None
    from .flat_world import SCULPT_MODES, sculpt_marks
    card["sculpt"] = {"modes": list(SCULPT_MODES), "marks": sculpt_marks(world_dir)}
    if system_root is not None:
        sys_rec = public_record(system_root, ring_id=ring_id)
        if sys_rec is not None:
            card["ring_system"] = sys_rec
    return card


def _ring_engineering(world_dir: str, spec: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
    """A built ring's engineering, read now from its saved ground: the air
    its walls hold at its own mean temperature, the gravity on its highest
    peak (the walls left out) and the rest of world/ringworld.py
    ``engineering``. A ring built before these readings gets them too."""
    from .ringworld import DEFAULT_TRANSIT_KMH, NOMINAL_SURFACE_K, engineering, wall_profile
    temperature_k, peak_m, exposed_c = NOMINAL_SURFACE_K, None, None
    try:
        fields = _fields(world_dir, ("elevation", "temp_annual", "flat_inside"))
        grid = saved_grid(world_dir, fields)
        floor = grid.inside
        if spec.get("rim_height_m", 0) > 0:
            floor = floor & (wall_profile(grid, spec.get("air_holder")) == 0)
        if spec.get("field_inset_km", 0) > 0:
            # The air is the field's: the strips beyond it hold none.
            beyond = grid.inside & (grid.height_km / 2.0 - np.abs(grid.y2d_km) < spec["field_inset_km"])
            floor = floor & ~beyond
            if "temp_annual" in fields and beyond.any():
                exposed_c = float(fields["temp_annual"][beyond].mean())
        if "elevation" in fields and floor.any():
            peak_m = float(fields["elevation"][floor].max())
        if "temp_annual" in fields and floor.any():
            temperature_k = float(fields["temp_annual"][floor].mean()) + 273.15
    except (OSError, ValueError, KeyError):
        pass
    transit = config.get("ring_transit_kmh")
    transit = DEFAULT_TRANSIT_KMH if not isinstance(transit, (int, float)) else float(transit)
    out = engineering(spec, float(spec.get("rim_height_m") or 0.0), temperature_k, peak_m, transit)
    if exposed_c is not None:
        out["exposed_temperature_c"] = round(exposed_c, 1)
    return out


def _field_inset_km(world_dir: str) -> float:
    """How far a ring's air field stands in from the belt's edges, km (0
    where it stands at the edge, or walls hold the air)."""
    config = _config(world_dir) or {}
    inset = config.get("ring_field_inset_km", 0.0)
    if config.get("ring_air_holder") != "field" or not isinstance(inset, (int, float)):
        return 0.0
    return max(float(inset), 0.0)


def library_card(world_dir: str) -> Optional[Dict[str, Any]]:
    """A Library card's line for a flat world, or None for any other."""
    if not is_flat_world(world_dir):
        return None
    flat = summary(world_dir)
    from .flat_relief_tiles import grid_level_offsets
    card = {"tile_offsets": grid_level_offsets(flat.get("grid") or {}),
            "sheet_km": flat.get("sheet_km"), "edge": flat.get("edge"),
            "outline": flat.get("outline"), "experimental": True}
    ring = flat.get("ringworld")
    if ring and not math.isclose(math.tau * ring["radius_km"], ring["circumference_km"]):
        card["mapped_stretch"] = True
    from .ring_system import library_summary
    ring_sys = library_summary(world_dir)
    if ring_sys is not None:
        card["ring_system"] = ring_sys
    return card


# ---------------------------------------------------------------------------
# The World map's views
# ---------------------------------------------------------------------------

def map_catalog(world_id: str, world_dir: str, *, ring_id: Optional[str] = None) -> Dict[str, Any]:
    """The flat world's maps, as the World map's catalogue lists views."""
    from .map_catalog import MAP_GROUPS, STATIC_MAP_VIEWS
    from .dynamic_map_controls import dynamic_map_spec
    from .sharpen_views import VIEWS as LAND_VIEWS
    from .presentation import load_presentation, look_token
    from . import flat_appearance
    from .colour_ramps import realm_palettes
    from .map_appearance import style_options
    from .planet_palette import options as planet_palette_options
    from .home_fate import stamp as fate_stamp
    fate = fate_stamp(world_dir)
    flat = summary(world_dir)
    grid = flat.get("grid") or {}
    cell_km = float(grid.get("cell_km") or 0.0)
    config = _config(world_dir) if flat.get("edge") == "ring" else {}
    field = config.get("ring_air_holder") == "field"
    inset = _field_inset_km(world_dir) if field else 0.0
    spill = not field and bool(config.get("ring_spill_mountains") and config.get("ring_rim_height_m"))
    ring_suffix = f"&ring={quote(ring_id, safe='')}" if ring_id else ""
    saved = load_presentation(world_dir)
    token = look_token(saved["map_style"], saved["shallows"], saved["rivers"], saved.get("planet_palette"))
    realm_stamp = flat_appearance.realm_revision(world_dir, saved)
    fields = set()
    archive_path = os.path.join(world_dir, "world_data.npz")
    if os.path.isfile(archive_path):
        with np.load(archive_path, allow_pickle=False) as archive:
            fields = set(archive.files)
    can_paint = {"elevation", "land", "lake", "flat_inside", "is_river"} <= fields
    can_colour_realms = can_paint and "realm" in fields and os.path.isfile(os.path.join(world_dir, "atlas_source.json"))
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
                   f"?world_revision={stamp}{ring_suffix}")
            available_fields = can_paint and (view_id != "flat_biomes" or "biome_id" in fields)
            if view_id == "flat_realms":
                available_fields = can_colour_realms
            if available_fields and flat_appearance.changed(view_id, saved, realm_stamp):
                revision = realm_stamp if view_id == "flat_realms" else token
                url = (f"/api/worlds/{quote(world_id, safe='')}/dynamic-map?view={view_id}"
                       f"&world_revision={stamp}&appearance_revision={revision}{ring_suffix}")
            from PIL import Image
            with Image.open(path) as image:
                size = {"width": image.width, "height": image.height}
        views.append({
            "id": view_id, "group": group, "title": Text(title),
            "description": Text(description), "available": available,
            "render_state": "ready" if available else "unavailable",
            "url": url, "download_name": f"{name}.png",
            "source_size": size,
            **({"spill_mountains": True} if spill and view_id == HOME_VIEW else {}),
            **({"transparent_air_field": True} if field and view_id == HOME_VIEW else {}),
            **({"field_inset_km": inset} if inset > 0 else {}),
        })
    for definition in STATIC_MAP_VIEWS:
        key = definition["id"]
        if key not in LAND_VIEWS or key == "koppen":
            continue
        spec = dynamic_map_spec(world_dir, key)
        if not spec:
            continue
        url = f"/api/worlds/{quote(world_id, safe='')}/dynamic-map?view={key}{ring_suffix}"
        if key == "natural_colour" and fate:
            url += f"&rev={fate[1]:x}"
        views.append({"id": key, "group": definition["group"], "title": definition["title"],
                      "description": definition["description"], "available": True,
                      "render_state": "ready", "url": url, "download_name": f"{key}.png",
                      "dynamic": {**spec, "endpoint": url}, "source_size": None})
    if os.path.isfile(os.path.join(world_dir, "atlas_source.json")):
        if {"land", "suitability", "flat_inside"} <= fields:
            definition = next(row for row in STATIC_MAP_VIEWS if row["id"] == "civilization")
            size = next((row["source_size"] for row in views if row["id"] == HOME_VIEW), None)
            views.append({"id": "civilization", "group": definition["group"],
                          "title": definition["title"], "description": definition["description"],
                          "available": True, "render_state": "ready", "source_size": size,
                          "download_name": "settlement.png",
                          "url": f"/api/worlds/{quote(world_id, safe='')}/dynamic-map?view=civilization{ring_suffix}"})
    dimensions = {"width": grid.get("width"), "height": grid.get("height")}
    for view in views:
        view.update({
            "inspectable": True, "layout": "world-map", "kind": "flat", "flat": True,
            "turnable": flat.get("edge") in ("ring", "torus"),
            "projection": {"id": "flat_sheet", "frame": "sheet",
                           "label": Text("The flat sheet, drawn as it is")},
            "resolution": {"mode": "original", "km_per_cell": cell_km,
                           "source_dimensions": view.pop("source_size") or dimensions,
                           "simulation": {**dimensions, "km_per_cell": cell_km},
                           "simulation_dimensions": dimensions},
        })
        if view["id"] == HOME_VIEW and view["available"]:
            from .map_tiles import capability
            tiles = capability(world_id, world_dir, HOME_VIEW)
            if tiles:
                view["resolution"]["tiles"] = tiles
    used = {view["group"] for view in views}
    # Keep the sheet's geometry and home view. The saved colours and lettering
    # belong to the whole world, including its continents and regions.
    # Only offer continuous ramps. Stepped bands and Satellite have their own
    # globe painters and water rules, which the sheet does not use.
    styles = [row for row in style_options() if not row["tints"] and not row["own_water"]]
    presentation = {
        **saved, "home_view": "natural_colour" if fate else HOME_VIEW, "projection": "flat_sheet",
        "style_options": styles if can_paint else [],
        "planet_palette_options": planet_palette_options() if can_paint else [],
        "realm_palette_options": realm_palettes(world_dir) if can_colour_realms else [],
        "can_colour_realms": can_colour_realms,
        "appearance_revision": token, "realm_palette_revision": realm_stamp,
    }
    from .ui_text import sidecars
    return sidecars({
        "schema_version": 1,
        "flat_world": True,
        "presentation": presentation,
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
               "discharge_autumn_m3s", "realm", "suitability")
#: The places' tiers as the summary lists them: (id prefix, summary key, tier).
PLACE_TIERS = (("C", "cradles", "Capital"), ("s", "secondary_centres", "Regional centre"),
               ("t", "towns", "Town"))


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
    fields = _cell_fields(world_dir)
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
        "civilization": _civilization(world_dir, fields, grid, row, col),
        "flat": {
            "x_km": round(x_km, 1), "y_km": round(y_km, 1),
            "from_edge_km": round(max(edge_km, 0.0), 1),
            "edge": grid.edge, "inside": inside,
            "landmass": int(landmass) or None,
        },
    }
    inset = _field_inset_km(world_dir) if grid.edge == "ring" else 0.0
    # Across the belt: a ring's ends wrap, its long sides are its edges.
    belt_km = grid.height_km / 2.0 - abs(y_km)
    if inside and inset > 0 and belt_km < inset:
        # Beyond a ring's field (world/ringworld.py ``airless``): no air, no
        # weather, no water but ice, nothing living.
        beyond = inset - max(belt_km, 0.0)
        answer["flat"]["exposed_to_space"] = True
        answer["flat"]["field_km"] = round(beyond, 1)
        answer["ecology"]["biome"] = Text("Exposed to space")
        answer["surface"]["note"] = Text(
            "Exposed to space beyond the field, {distance} km out: airless, frozen and bare.",
            distance=f"{beyond:,.0f}")
        return sidecars(answer)
    from .home_fate import cell_reading
    fate = cell_reading(world_dir, row, col, fields) if inside else None
    if fate:
        answer["ecology"].update(biome=fate["name"] or answer["ecology"]["biome"],
                                 biome_id=fate["biome_id"], canopy_fraction=fate["canopy"])
    if grid.torus is not None:
        # Where on the doughnut, the gravity felt and the ring's shadow
        # (world/torus_world.py); a doughnut has no edge to be far from.
        from .config import load_saved_config
        from .torus_world import place
        cfg, _report = load_saved_config(_config(world_dir))
        here = place(cfg, float(grid.v[row]))
        answer["torus"] = {**here, "cell_east_km": round(float(grid.dlon_km[row, col]), 3),
                           "cell_north_km": round(float(grid.dy_km), 3),
                           "cell_area_km2": round(float(grid.cell_area_km2[row, col]), 1)}
        answer["surface"]["ring_gravity_ms2"] = here["gravity_ms2"]
        answer["flat"]["from_edge_km"] = None
    return sidecars(answer)


def settlements(world_dir: str) -> List[Dict[str, Any]]:
    """The flat world's places as saved (world/flat_publish.py), each with its
    id (``C1``, ``s3``, ``t42``), name as it reads now, tier and cell."""
    from .manifest import read_shared_json
    world_summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = (world_summary.get("names") or {}).get("cities") or {}
    out = []
    from .nations import settlement_roles
    roles = settlement_roles(world_summary.get("names") or {})
    for prefix, key, tier in PLACE_TIERS:
        for index, rec in enumerate(world_summary.get(key) or [], 1):
            if not isinstance(rec, dict) or "row" not in rec or "col" not in rec:
                continue
            place_id = f"{prefix}{index}"
            out.append({"id": place_id, "name": str(names.get(place_id) or place_id),
                        "tier": roles.get(place_id, tier),
                        "row": int(rec["row"]), "col": int(rec["col"]), "record": rec})
    return out


def realm_names(world_dir: str) -> Dict[int, str]:
    """Each realm's name by its value in the ``realm`` field (realm ``C<n>``
    is value n - 1, as on a globe)."""
    from .manifest import read_shared_json
    world_summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    out = {}
    for key, name in ((world_summary.get("names") or {}).get("realms") or {}).items():
        if isinstance(key, str) and key[:1] == "C" and key[1:].isdigit():
            out[int(key[1:]) - 1] = str(name)
    return out


def _civilization(world_dir, fields, grid, row, col) -> Optional[Dict[str, Any]]:
    """The cell's people as the globe's cell inspector words them: how well
    it suits settling, the realm that holds it, the place standing on it and
    the nearest place, measured straight across the sheet."""
    if "realm" not in fields:
        return None
    value = _value(fields, "realm", row, col)
    realm_id = int(value) if value is not None else -1
    realm_key = f"C{realm_id + 1}" if realm_id >= 0 else None
    here, nearest = None, None
    x_km, y_km = float(grid.x_km[col]), float(grid.y_km[row])
    for place in settlements(world_dir):
        if (place["row"], place["col"]) == (row, col):
            here = {"id": place["id"], "name": place["name"], "tier": Text(place["tier"]),
                    "name_entity_id": f"cities:{place['id']}"}
        away = float(grid.distance_km(x_km, y_km, grid.x_km[place["col"]], grid.y_km[place["row"]]))
        if nearest is None or away < nearest["distance_km"]:
            nearest = {"id": place["id"], "name": place["name"], "tier": Text(place["tier"]),
                       "distance_km": away}
    if nearest is not None:
        nearest["distance_km"] = round(nearest["distance_km"])
    return {
        "settlement_suitability": _value(fields, "suitability", row, col, 3),
        "realm_id": realm_id if realm_id >= 0 else None,
        "realm": realm_names(world_dir).get(realm_id) if realm_key else None,
        "realm_entity_id": f"realms:{realm_key}" if realm_key else None,
        "settlement": here,
        "nearest_settlement": nearest,
    }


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

def places(world_dir: str) -> Dict[str, Any]:
    """Find places on a flat world: every named place the gazetteer files --
    its capitals, regional centres and towns, realms, continents, ranges,
    rivers, lakes, seas and the highest ground -- with the readings at its
    pin (world/place_finder.py ``catalog``, which reads the gazetteer on the
    sheet), and where each stands on the sheet in km."""
    from .place_finder import catalog
    from .ring_system import cross_ring_records, is_ring_system, load_system
    if is_ring_system(world_dir):
        system = load_system(world_dir) or {}
        merged: List[Dict[str, Any]] = []
        base_meta: Optional[Dict[str, Any]] = None
        for entry, sheet_dir in cross_ring_records(world_dir):
            rid = str(entry["id"])
            rname = str(entry.get("name") or rid)
            sub = catalog(sheet_dir)
            if base_meta is None:
                base_meta = {k: v for k, v in sub.items() if k != "entries"}
            grid = None if entry.get("role") == "planet" else saved_grid(sheet_dir)
            for row in sub.get("entries") or ():
                item = dict(row)
                if grid is not None:
                    x_km, y_km = grid.frame_point(item["lat"], item["lon"])
                    item["x_km"], item["y_km"] = round(float(x_km), 1), round(float(y_km), 1)
                item["id"] = f"ring:{rid}:{item['id']}"
                item["ring_id"] = rid
                item["ring_name"] = rname
                merged.append(item)
        out = dict(base_meta or {})
        out["entries"] = merged
        out["flat_world"] = True
        out["ring_system"] = {"name": str(system.get("name") or ""), "ring_count": len(system.get("rings") or ())}
        return out
    found = catalog(world_dir)
    grid = saved_grid(world_dir)
    for entry in found["entries"]:
        x_km, y_km = grid.frame_point(entry["lat"], entry["lon"])
        entry["x_km"], entry["y_km"] = round(float(x_km), 1), round(float(y_km), 1)
    found["flat_world"] = True
    return found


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
    # Keep both pieces of a seam-crossing ring continent in the same feature,
    # each in its displayed position on the single exported lap.
    if grid.edge == "ring" or not grid.wraps or np.all(mask):
        return _patch_polygons(mask, grid, 0, 0)
    from .planar_grid import torus_components
    polygons = []
    for _, drawing in torus_components(mask, grid.wraps_y):
        row0, col0 = drawing.min(axis=0)
        rows, cols = (drawing - (row0, col0)).T
        patch = np.zeros((rows.max() + 1, cols.max() + 1), bool)
        patch[rows, cols] = True
        polygons.extend(_patch_polygons(patch, grid, row0, col0))
    return polygons


def _patch_polygons(mask, grid, row0, col0) -> List[List[List[List[float]]]]:
    """A mask's cells as GeoJSON polygons in sheet km, holes in their owners."""
    left = -grid.width_km / 2.0 + col0 * grid.cell_km
    top = grid.height_km / 2.0 - row0 * grid.cell_km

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
    outline, landmasses, lakes, rivers, highest points, realms, roads, sea
    lanes and places, by their names as they read now."""
    fields = _fields(world_dir, CELL_FIELDS + ("landmass_id",))
    grid = saved_grid(world_dir, fields)
    features: List[Dict[str, Any]] = []
    for polygon in _polygons(grid.inside, grid):
        features.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": polygon},
                         "properties": {"kind": "world_outline", "edge": grid.edge}})
    land_ids = fields.get("landmass_id")
    from .manifest import read_json
    world_summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = world_summary.get("names") or {}
    continents = names.get("continents") or {}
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
                           "name": str(continents.get(f"L{land['id']}") or f"Landmass {land['id']}"),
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
        from .line_geometry import split_sheet_line
        flat_downstream = _downstream(world_dir)
        segments = []
        for index in np.flatnonzero(river.ravel()).tolist():
            target = int(flat_downstream[index]) if flat_downstream is not None else -1
            if target < 0:
                continue
            r0, c0 = divmod(index, grid.w)
            r1, c1 = divmod(target, grid.w)
            if abs(c1 - c0) > 1 or abs(r1 - r0) > 1:
                if grid.wraps:
                    dr, dc = abs(r1 - r0), abs(c1 - c0)
                    if (min(dr, grid.h - dr) if grid.wraps_y else dr) <= 1 and min(dc, grid.w - dc) <= 1:
                        endpoints = [(grid.x_km[c0], grid.y_km[r0]), (grid.x_km[c1], grid.y_km[r1])]
                        segments.extend(split_sheet_line(endpoints, (grid.width_km, grid.height_km), wrap_rows=grid.wraps_y))
                continue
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
    features.extend(_people_features(world_dir, grid, fields, names))
    flat = summary(world_dir)
    return {"type": "FeatureCollection",
            "name": names.get("world") or world_summary.get("world_name") or None,
            "coordinate_system": dict(PLANE_CRS, sheet_km=flat.get("sheet_km"),
                                      cell_km=round(grid.cell_km, 3), edge=grid.edge,
                                      **({"wrap_period_km": [grid.width_km, grid.height_km if grid.wraps_y else None]}
                                         if grid.wraps else {}),
                                      **({"torus": _torus_crs(grid)} if grid.torus is not None else {})),
            "features": features}


def svg(world_dir: str) -> str:
    """The flat world as an SVG sheet in km (``GET …/export/svg``): its relief
    picture under its coasts, lakes, rivers and high points as vectors from
    :func:`geojson`, a feature crossing a seam drawn on both sides of it (each
    copy clipped to the sheet), and on a doughnut planet the key: its outer
    equator, the tube's poles and its inner equator, the sheet's top and
    bottom edge."""
    import base64
    from html import escape
    document = geojson(world_dir)
    crs = document["coordinate_system"]
    width, height = (float(value) for value in crs["sheet_km"])
    x0, y0 = -width / 2.0, -height / 2.0

    def point(xy):
        return f"{xy[0]:.3f},{-xy[1]:.3f}"

    def ring_path(rings):
        return " ".join("M" + " L".join(point(xy) for xy in ring) + " Z" for ring in rings)

    ink: List[str] = []
    for feature in document["features"]:
        kind = feature["properties"].get("kind")
        geometry = feature["geometry"]
        if kind in ("landmass", "lakes"):
            polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
            css = "coast" if kind == "landmass" else "lake"
            for polygon in polygons:
                ink.append(f'<path class="{css}" d="{ring_path(polygon)}"/>')
        elif kind == "rivers":
            for line in geometry["coordinates"]:
                ink.append(f'<polyline class="river" points="{" ".join(point(xy) for xy in line)}"/>')
        elif kind == "high_point":
            x, y = geometry["coordinates"]
            name = escape(str(feature["properties"].get("name") or ""))
            ink.append(f'<g class="peak"><path d="M{x:.3f},{-y - height * 0.004:.3f} l{height * 0.004:.3f},{height * 0.007:.3f} '
                       f'h{-height * 0.008:.3f} Z"/><text x="{x:.3f}" y="{-y - height * 0.008:.3f}">{name}</text></g>')
    period = crs.get("wrap_period_km") or [None, None]
    shifts_x = (-width, 0.0, width) if period[0] else (0.0,)
    shifts_y = (-height, 0.0, height) if period[1] else (0.0,)
    copies = [(dx, dy) for dx in shifts_x for dy in shifts_y]
    relief = os.path.join(world_dir, "maps", "relief.png")
    picture = ""
    if os.path.isfile(relief):
        with open(relief, "rb") as handle:
            data = base64.b64encode(handle.read()).decode("ascii")
        picture = (f'<image x="{x0:.3f}" y="{y0:.3f}" width="{width:.3f}" height="{height:.3f}" '
                   f'preserveAspectRatio="none" href="data:image/png;base64,{data}"/>')
    key: List[str] = []
    if crs.get("torus"):
        size = max(height * 0.018, width * 0.004)
        # The tube's poles: where its ground faces straight up (the quarter
        # rows of a round tube's sheet).
        pole = crs["torus"]["tube_poles_y_km"][0] / height
        for lat_share, words, css in ((0.0, "Outer equator", "equator"), (pole, "North pole of the tube", "pole"),
                                      (-pole, "South pole of the tube", "pole"), (0.5, "Inner equator", "inner"),
                                      (-0.5, "Inner equator", "inner")):
            y = -lat_share * height
            label = escape(words)
            baseline = y + size * 1.2 if lat_share == 0.5 else y - size * 0.4
            key.append(f'<line class="key-{css}" x1="{x0:.3f}" y1="{y:.3f}" x2="{-x0:.3f}" y2="{y:.3f}"/>'
                       f'<text class="key" x="{x0 + size:.3f}" y="{baseline:.3f}" font-size="{size:.3f}">{label}</text>')
    stroke = max(width, height) / 1500.0
    title = escape(str(document.get("name") or ""))
    uses = "".join(f'<use href="#ink" transform="translate({dx:.3f},{dy:.3f})"/>' for dx, dy in copies)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.3f} {y0:.3f} {width:.3f} {height:.3f}" '
        f'width="{min(4000, round(width / max(width, height) * 4000))}" height="{min(4000, round(height / max(width, height) * 4000))}">'
        f'<title>{title}</title>'
        '<style>'
        f'.coast{{fill:none;stroke:#2b2418;stroke-width:{stroke:.3f}}}'
        f'.lake{{fill:#6e9fbf;stroke:#2b4c66;stroke-width:{stroke / 2:.3f}}}'
        f'.river{{fill:none;stroke:#2f6e9c;stroke-width:{stroke * 0.8:.3f};stroke-linecap:round}}'
        f'.peak path{{fill:#2b2418}}.peak text{{font:{height * 0.012:.3f}px serif;fill:#2b2418;text-anchor:middle}}'
        f'line{{stroke:#f4ead2;stroke-width:{stroke:.3f};stroke-dasharray:{stroke * 6:.3f} {stroke * 4:.3f}}}'
        '.key-equator{stroke:#d9a441;stroke-dasharray:none}.key-inner{stroke:#7fb2d9}'
        'text.key{font-family:sans-serif;fill:#f4ead2;paint-order:stroke;stroke:#1d1a14;stroke-width:0.25em}'
        '</style>'
        f'<defs><clipPath id="sheet"><rect x="{x0:.3f}" y="{y0:.3f}" width="{width:.3f}" height="{height:.3f}"/></clipPath>'
        f'<g id="ink">{"".join(ink)}</g></defs>'
        f'<g clip-path="url(#sheet)">{picture}{uses}{"".join(key)}</g>'
        '</svg>\n')


def _torus_crs(grid) -> Dict[str, Any]:
    """How a doughnut's GeoJSON km sit on the doughnut: x is km along the
    circle of radius R round the hole (both periods are recorded), y km
    round the tube in the chart's units, by arc length, the outer equator
    at y = 0 and the inner at the sheet's top and bottom edges. The tube's
    section is recorded too (world/torus_shape.py): its polar radius about
    the tube's centre, ``r * sum polar[n] cos(n theta)``, and the series
    from the angle round the tube ``v = 2 pi y / period_v_km`` to the polar
    angle, ``theta = v + sum theta_of_v[n-1] sin(n v)``."""
    major, minor = grid.torus
    tube = grid.tube
    series = tube.series()
    pole = grid.height_km * tube.pole_v / (2.0 * math.pi)
    return {"major_radius_km": round(major, 3), "minor_radius_km": round(minor, 3),
            "period_u_km": round(grid.width_km, 3), "period_v_km": round(grid.height_km, 3),
            "u_deg_per_km": round(360.0 / grid.width_km, 9), "v_deg_per_km": round(360.0 / grid.height_km, 9),
            "outer_equator_y_km": 0.0, "inner_equator_y_km": round(grid.height_km / 2.0, 3),
            "tube_poles_y_km": [round(pole, 3), round(-pole, 3)],
            "tube_section": {"round": tube.circle, "perimeter_km": round(tube.perimeter * minor, 3),
                             "polar": series["polar"], "theta_of_v": series["theta_of_v"],
                             "outer_km": round(tube.measures["outer"] * minor, 3),
                             "inner_km": round(tube.measures["inner"] * minor, 3),
                             "top_km": round(tube.measures["top"] * minor, 3)},
            "metric": ("east-west km on the ground = x km * (R + r x(v)) / R, x(v) the section's "
                       "outward reach from the tube's centre (cos v on a round tube); north-south km "
                       "on the ground = y km * perimeter_km / period_v_km")}


def _people_features(world_dir, grid, fields, names) -> List[Dict[str, Any]]:
    """The realms (their ground as polygons), the roads and sea lanes (lines
    through their cells' middles, broken where a torus's route crosses the
    seam) and the places (points), in sheet km."""
    from types import SimpleNamespace
    from .line_geometry import split_sheet_line
    from .transport_facts import read_transport_source, transport_records
    from .transport_facts import saved_grid as transport_grid
    out: List[Dict[str, Any]] = []
    realm = fields.get("realm")
    realm_name = realm_names(world_dir)
    if realm is not None:
        for value in sorted(int(v) for v in np.unique(realm) if v >= 0):
            out.append({
                "type": "Feature",
                "geometry": {"type": "MultiPolygon",
                             "coordinates": _polygons((realm == value) & grid.inside, grid)},
                "properties": {"kind": "realm", "id": f"C{value + 1}",
                               "name": realm_name.get(value) or f"Realm {value + 1}"}})
    source = read_transport_source(world_dir)
    if source is not None:
        settlement = SimpleNamespace(**source["settlement"])
        paths = {"road": getattr(settlement, "roads", []) or [],
                 "sea_lane": getattr(settlement, "sea_lanes", []) or [],
                 "railway": getattr(settlement, "railways", []) or [],
                 "river_service": getattr(settlement, "river_services", []) or []}
        classes = list(getattr(settlement, "road_class", []) or [])
        for row in transport_records(settlement, names, grid=transport_grid(source)):
            cells = np.asarray(paths[row["kind"]][row["index"]], dtype=int)
            points = np.column_stack((grid.x_km[cells[:, 1]], grid.y_km[cells[:, 0]]))
            coordinates = (split_sheet_line(points, (grid.width_km, grid.height_km), wrap_rows=grid.wraps_y)
                           if grid.wraps else [np.round(points, 3).tolist()])
            if not coordinates:
                continue
            properties = {"kind": row["kind"], "id": row["id"], "name": row["name"],
                          "length_km": row["length_km"], "endpoints": row["endpoints"]}
            if row["kind"] == "road" and row["index"] < len(classes):
                properties["road_class"] = classes[row["index"]]
            if row["kind"] == "river_service":
                properties["direction"] = row.get("direction", "both")
                properties["reaches"] = list(row.get("reaches") or [])
            out.append({"type": "Feature",
                        "geometry": {"type": "MultiLineString", "coordinates": coordinates},
                        "properties": properties})
    for place in settlements(world_dir):
        rec = place["record"]
        owner = int(realm[place["row"], place["col"]]) if realm is not None else -1
        out.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(float(grid.x_km[place["col"]]), 3),
                                                          round(float(grid.y_km[place["row"]]), 3)]},
            "properties": {"kind": "place", "id": place["id"], "name": place["name"],
                           "tier": place["tier"], "population": rec.get("population"),
                           "port": bool(rec.get("port")), "character": rec.get("kind"),
                           "realm": realm_name.get(owner) if owner >= 0 else None,
                           "elevation_m": rec.get("elevation_m")}})
    return out


def _downstream(world_dir: str) -> Optional[np.ndarray]:
    path = os.path.join(world_dir, "flat_world.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path, allow_pickle=False) as data:
        return np.asarray(data["downstream"]).ravel() if "downstream" in data.files else None
