"""Regional lenses over a committed global simulation."""

from __future__ import annotations

import io
import math
import os
from collections import Counter
from typing import Any, Dict, Mapping

import numpy as np
from PIL import Image

from .biomes import BIOME_NAMES
from .lore_map import build_lore_overlay
from .manifest import load_json, read_shared_json
from .planar_grid import Sheet, sheet_of
from .resources import RESOURCE_NAMES
from .ui_text import Figure, Text


from .regional_art import ART_VIEWS

REGION_SCHEMA_VERSION = 1
REGION_VIEWS = {
    "relief": ("Physical relief", "projection_sources/01_relief.png", "01_relief.png"),
    "biomes": ("Biomes", "projection_sources/02_biomes.png", "02_biomes.png"),
    "realms": ("Realm territories", "styles/style_realms.png",),
    "precipitation": ("Rainfall bands", "07_precipitation_bands_v1.png",
                      "07_precipitation_annual.png"),
    **{key: (item["label"],) for key, item in ART_VIEWS.items()},
}


FLAT_VIEW_FILES = {"relief": "relief", "biomes": "biomes", "realms": "realms", "precipitation": "rain"}


def regional_view_options(world_dir: str):
    if sheet_of(world_dir) is not None:
        return [{"id": key, "label": REGION_VIEWS[key][0]} for key, name in FLAT_VIEW_FILES.items()
                if os.path.isfile(os.path.join(world_dir, "maps", name + ".png"))]
    has_terrain = os.path.isfile(os.path.join(world_dir, "world_data.npz"))
    return [{"id": key, "label": spec[0]} for key, spec in REGION_VIEWS.items()
            if has_terrain or key not in ART_VIEWS]


def globe_radius_km(world_dir: str) -> float:
    from .region_worlds import globe_radius_km as saved
    return saved(world_dir)


def _json(path: str, default):
    try:
        return load_json(path)
    except (OSError, ValueError, TypeError):
        return default


def _clamp_center(lat: float, lon: float, sheet: Sheet | None = None) -> tuple[float, float]:
    if sheet is not None:
        if not math.isfinite(lat) or not math.isfinite(lon):
            raise ValueError("regional coordinates must be finite")
        if sheet.wraps:
            return (lat + 90) % 180 - 90, (lon + 180) % 360 - 180
        return max(-90.0, min(90.0, lat)), max(-180.0, min(180.0, lon))
    lat = max(-89.5, min(89.5, float(lat)))
    lon = ((float(lon) + 180.0) % 360.0) - 180.0
    if not math.isfinite(lat) or not math.isfinite(lon):
        raise ValueError("regional coordinates must be finite")
    return lat, lon


#: Lens radii every world offers, and the county-scale ones a world offers
#: only when its cells are small enough (see `lens_floor_km`).
RADIUS_OPTIONS_KM = (500, 900, 1400, 2200, 3500)
COUNTY_RADII_KM = (50, 100, 250)

#: A lens must span about this many of the world's cells. Narrower, the
#: world decides almost nothing inside it: a 50 km lens on a 27 km grid
#: holds three or four cells, and everything a refinement drew there would
#: be the refinement's own invention.
LENS_MIN_CELLS_ACROSS = 7

#: The smallest radius any lens ever had; a coarse world keeps it.
LEGACY_FLOOR_KM = 250.0


def world_grid(world_dir: str) -> tuple[int, int, float] | None:
    """The saved grid's height, width and the planet's radius (km).

    Read from the world's config, or from the saved grid's header without
    loading the grid itself. None when neither says.
    """
    config = _json(os.path.join(world_dir, "world_config.json"), {})
    radius = float(config.get("radius_km") or 6371.0)
    try:
        height, width = int(config["height"]), int(config["width"])
    except (KeyError, TypeError, ValueError):
        import zipfile
        try:
            with zipfile.ZipFile(os.path.join(world_dir, "world_data.npz")) as archive:
                with archive.open("land.npy") as stream:
                    version = np.lib.format.read_magic(stream)
                    reader = (np.lib.format.read_array_header_1_0 if version == (1, 0)
                              else np.lib.format.read_array_header_2_0)
                    height, width = (int(value) for value in reader(stream)[0][:2])
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            return None
    if height <= 0 or width <= 0:
        return None
    return height, width, radius


def grid_cell_km(world_dir: str) -> float | None:
    """North-south size of one of the world's cells, in km (None: unknown)."""
    sheet = sheet_of(world_dir)
    if sheet is not None:
        from .flat_library import summary
        saved = summary(world_dir).get("grid") or {}
        if saved.get("cell_km"):
            return float(saved["cell_km"])
    grid = world_grid(world_dir)
    if grid is None:
        return None
    return sheet.dy_km(grid[0]) if sheet is not None else math.pi * grid[2] / grid[0]


def lens_floor_km(world_dir: str) -> float:
    """The smallest lens this world can show honestly (km of radius).

    Seven of its cells across, but never more than the 250 km every world
    already allowed: a coarse world keeps what it had and gains nothing.
    """
    cell = grid_cell_km(world_dir)
    if cell is None:
        return LEGACY_FLOOR_KM
    return float(min(LEGACY_FLOOR_KM, max(COUNTY_RADII_KM[0],
                                          math.ceil(LENS_MIN_CELLS_ACROSS / 2.0 * cell))))


def radius_options(world_dir: str) -> list[int]:
    """The lens radii this world offers, smallest first."""
    cell = grid_cell_km(world_dir)
    small = [] if cell is None else [
        radius for radius in COUNTY_RADII_KM
        if radius >= LENS_MIN_CELLS_ACROSS / 2.0 * cell]
    return small + list(RADIUS_OPTIONS_KM)


def _radius(value: float, floor_km: float = LEGACY_FLOOR_KM) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("regional radius must be finite")
    return max(float(floor_km), min(5000.0, value))


def km_per_degree(planet_radius_km: float = 6371.0) -> float:
    """A degree of latitude on a globe of that radius, as every window here
    is framed: 111.2 km on an Earth."""
    return 111.2 * (float(planet_radius_km) / 6371.0)


def _bounds(lat: float, lon: float, radius_km: float, sheet: Sheet | None = None,
            planet_radius_km: float = 6371.0) -> list[float]:
    if sheet is not None:
        dy = min(90.0, radius_km * 180.0 / sheet.height_km)
        dx = min(180.0, radius_km * 360.0 / sheet.width_km)
        if sheet.wraps:
            return [lat - dy, lat + dy, lon - dx, lon + dx]
        return [max(-90.0, lat - dy), min(90.0, lat + dy),
                max(-180.0, lon - dx), min(180.0, lon + dx)]
    degree_km = km_per_degree(planet_radius_km)
    lat_delta = min(88.0, radius_km / degree_km)
    lon_delta = min(180.0, radius_km /
                    max(12.0 * (float(planet_radius_km) / 6371.0),
                        degree_km * math.cos(math.radians(lat))))
    return [max(-90.0, lat - lat_delta), min(90.0, lat + lat_delta),
            lon - lon_delta, lon + lon_delta]


def _angular_distance(lat: np.ndarray, lon: np.ndarray,
                      center_lat: float, center_lon: float) -> np.ndarray:
    lat1 = np.deg2rad(lat)
    lat2 = math.radians(center_lat)
    dlat = lat1 - lat2
    dlon = np.deg2rad(((lon - center_lon + 180.0) % 360.0) - 180.0)
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1) * math.cos(lat2) * np.sin(dlon / 2.0) ** 2
    return 2.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _distance_km(a_lat: float, a_lon: float, b_lat: float, b_lon: float,
                 radius_km: float = 6371.0) -> float:
    return float(radius_km * _angular_distance(
        np.asarray(a_lat), np.asarray(a_lon), b_lat, b_lon))


def _mode(values: np.ndarray, names: list[str] | None = None) -> str | None:
    values = np.asarray(values).reshape(-1)
    if not values.size:
        return None
    integers = values.astype(np.int64)
    integers = integers[integers >= 0]
    if not integers.size:
        return None
    value = int(np.bincount(integers).argmax())
    if names and value < len(names):
        return names[value]
    return str(value)


def region_catalog(world_dir: str) -> Dict[str, Any]:
    summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {})
    if not summary:
        raise FileNotFoundError("This world has no saved summary")
    sheet = sheet_of(world_dir)
    degree_km = km_per_degree(globe_radius_km(world_dir))
    rows = []
    for index, plate in enumerate(summary.get("atlas_plates") or []):
        if plate.get("kind") != "region" or len(plate.get("region") or []) != 4:
            continue
        south, north, west, east = map(float, plate["region"])
        # CartoVox region bounds are intentionally local and normally do not
        # cross the antimeridian. The wrapped midpoint still handles imports.
        span = (east - west) % 360.0
        if 0.0 < east - west <= 360.0:
            span = east - west
        lon = ((west + span / 2.0 + 180.0) % 360.0) - 180.0
        lat = (south + north) / 2.0
        north_km = sheet.height_km / 180 if sheet is not None else degree_km
        east_km = (sheet.width_km / 360 if sheet is not None
                   else degree_km * max(.15, math.cos(math.radians(lat))))
        radius = max(350.0, min(4200.0, max(abs(north - south) * north_km, span * east_km) / 2))
        title = plate.get("title") or Text("Region {number}", number=index + 1)
        rows.append({
            "id": str(plate.get("file") or f"atlas_region_{index + 1}"),
            "title": str(title),
            "i18n": {"title": title.message()} if isinstance(title, Text) else {},
            "kind": "atlas_region", "lat": round(lat, 5), "lon": round(lon, 5),
            "radius_km": round(radius), "why": plate.get("why"),
            "plate_path": plate.get("path"),
        })

    # A non-atlas generation still gets useful named lenses around its major
    # hearths. Avoid duplicates where illustrated region plates already exist.
    if not rows:
        names = (summary.get("names") or {}).get("cities") or {}
        for index, place in enumerate((summary.get("cradles") or [])[:12], 1):
            try:
                lat, lon = float(place["lat"]), float(place["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            title = names.get(f"C{index}") or Text("Hearth {number}", number=index)
            rows.append({
                "id": f"hearth_{index}", "title": str(title),
                "i18n": {"title": title.message()} if isinstance(title, Text) else {},
                "kind": "hearth", "lat": round(lat, 5), "lon": round(lon, 5),
                "radius_km": 900, "why": "the major hearth and its physical hinterland",
            })
    return {
        "schema_version": REGION_SCHEMA_VERSION,
        "regions": rows,
        "views": regional_view_options(world_dir),
        "radius_options_km": radius_options(world_dir),
    }


def lens_summary(world_dir: str, lat: float, lon: float,
                 radius_km: float = 1200.0) -> Dict[str, Any]:
    """What the Regional lens shows for one circle of saved ground.

    The lens summary: measured stats, nearby named features, a short
    narrative and the real resolution, read from the saved grid. A
    regional project (child map) starts from one.
    """
    sheet = sheet_of(world_dir)
    from .disc_worlds import disc_of
    disc = None if sheet is not None else disc_of(world_dir)
    lat, lon = _clamp_center(lat, lon, sheet)
    radius_km = _radius(radius_km, lens_floor_km(world_dir))
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical fields")
    config = _json(os.path.join(world_dir, "world_config.json"), {})
    planet_radius = float(config.get("radius_km", 6371.0))
    summary = _json(os.path.join(world_dir, "world_summary.json"), {})
    names = summary.get("names") or {}

    with np.load(data_path, allow_pickle=False) as saved:
        if "elevation" not in saved.files or "land" not in saved.files:
            raise ValueError("saved world is missing regional terrain fields")
        elevation = np.asarray(saved["elevation"], dtype=float)
        land = np.asarray(saved["land"], dtype=bool)
        h, w = land.shape
        latitudes = 90.0 - (np.arange(h) + .5) * 180.0 / h
        longitudes = -180.0 + (np.arange(w) + .5) * 360.0 / w
        if sheet is None:
            angular = _angular_distance(latitudes[:, None], longitudes[None, :], lat, lon)
            mask = angular <= radius_km / planet_radius
        else:
            mask = sheet.km(lat, lon, latitudes[:, None], longitudes[None, :]) <= radius_km
            if "flat_inside" in saved:
                mask &= saved["flat_inside"]
        land_mask = mask & land
        if not mask.any():
            raise ValueError("The close-up does not intersect the saved grid")

        def values(key: str, *, on_land: bool = True):
            if key not in saved.files:
                return np.asarray([], dtype=float)
            array = np.asarray(saved[key])
            if array.shape != land.shape:
                return np.asarray([], dtype=float)
            return array[land_mask if on_land else mask]

        land_values = elevation[land_mask]
        all_values = elevation[mask]
        biome_name = _mode(values("biome_id"), BIOME_NAMES)
        resource_name = _mode(values("resource_primary_id"), RESOURCE_NAMES)
        realm_id = _mode(values("realm"))
        realm_name = None
        if realm_id is not None:
            try:
                realm_name = (names.get("realms") or {}).get(f"C{int(realm_id) + 1}")
            except (TypeError, ValueError):
                pass
        river_values = values("is_river")
        lake_values = values("lake", on_land=False)
        temp_values = values("temp_annual")
        rain_values = values("precip_annual")
        fantasy_values = values("fantasy_intensity")
        stats = {
            "sampled_cells": int(mask.sum()),
            "land_share": round(float(land_mask.sum() / mask.sum()), 4),
            "mean_land_elevation_m": (round(float(np.mean(land_values)))
                                      if land_values.size else None),
            "highest_elevation_m": round(float(np.max(all_values))) if all_values.size else None,
            "lowest_elevation_m": round(float(np.min(all_values))) if all_values.size else None,
            "mean_temperature_c": (round(float(np.mean(temp_values)), 1)
                                   if temp_values.size else None),
            "mean_rainfall_mm": (round(float(np.mean(rain_values)))
                                 if rain_values.size else None),
            "dominant_biome": biome_name,
            "dominant_realm": realm_name,
            "dominant_resource_province": (resource_name
                                             if resource_name != RESOURCE_NAMES[0] else None),
            "river_cell_share": (round(float(np.mean(river_values)), 4)
                                  if river_values.size else None),
            "lake_cell_share": (round(float(np.mean(lake_values)), 4)
                                 if lake_values.size else None),
            "mean_fantasy_intensity": (round(float(np.mean(fantasy_values)), 4)
                                       if fantasy_values.size else None),
        }

    overlay = build_lore_overlay(world_dir)
    from .region_worlds import surface_km
    measure = surface_km(world_dir)
    nearby = []
    for feature in overlay["features"]:
        distance = measure(feature["lat"], feature["lon"], lat, lon)
        if distance <= radius_km * 1.08:
            nearby.append({**feature, "distance_km": round(distance)})
    nearby.sort(key=lambda row: (row["distance_km"], row["name"]))
    title = realm_name or (Text(biome_name) if biome_name else Text("Close-up"))
    if sheet:
        model_note = Text("Regional values summarize saved grid cells within the chosen distance on the sheet.")
    elif disc is not None:
        model_note = Text("Regional values summarize saved grid cells within the chosen distance on the disc.")
    else:
        model_note = Text("Regional values summarize saved grid cells inside a great-circle lens. "
                          "No second simulation is run.")
    resolution = _lens_resolution(world_dir, sheet.radius_km if sheet else planet_radius, radius_km)
    narrative = _regional_narrative(stats, nearby)
    return {
        "schema_version": REGION_SCHEMA_VERSION,
        "title": title,
        "center": {"lat": round(lat, 5), "lon": round(lon, 5)},
        "radius_km": round(radius_km),
        "bounds": [round(value, 5) for value in _bounds(lat, lon, radius_km, sheet, planet_radius)],
        "stats": stats,
        "nearby_features": nearby[:40],
        "narrative": narrative,
        "resolution": resolution,
        "model_note": model_note,
        "i18n": {
            "title": title.message() if isinstance(title, Text) else None,
            "narrative": [line.message() for line in narrative],
            "model_note": model_note.message(),
            "resolution_note": resolution["note"].message() if resolution["available"] else None,
        },
    }


def _lens_resolution(world_dir: str, planet_radius_km: float,
                     radius_km: float) -> Dict[str, Any]:
    """What the lens can actually resolve, stated plainly.

    The image is enlarged to a usable display size, which is a presentation
    choice and not a claim about detail. Reporting the real cell size and how
    many cells the window contains is what keeps the two apart: a 500 km lens
    on a 1440-wide grid holds about nineteen cells however many pixels it is
    drawn with.
    """
    data_path = os.path.join(world_dir, "world_data.npz")
    try:
        with np.load(data_path, allow_pickle=False) as data:
            height, width = np.asarray(data["elevation"]).shape
    except (OSError, ValueError, KeyError):
        return {"available": False}
    km_per_cell = math.pi * float(planet_radius_km) / max(int(height), 1)
    cells_across = max(1, round(2.0 * float(radius_km) / max(km_per_cell, 1e-6)))
    return {
        "available": True,
        "grid": [int(width), int(height)],
        "km_per_cell": round(km_per_cell, 1),
        "cells_across_lens": int(cells_across),
        "note": Text(
            "About {count} simulated cells span this lens, each roughly {size} km across. "
            "The image is enlarged for display. No detail below that size is simulated.",
            count=cells_across, size=Figure(km_per_cell, ".0f"),
        ),
    }


def _regional_narrative(stats: Mapping[str, Any], nearby: list[dict]) -> list[Text]:
    notes = []
    if stats.get("land_share") is not None:
        share = float(stats["land_share"])
        notes.append(Text("A maritime region") if share < .35 else (
            Text("A coast-dominated region") if share < .72 else Text("A predominantly overland region")))
    if stats.get("dominant_biome"):
        notes.append(Text("{biome} is the most common mapped ecology", biome=Text(stats["dominant_biome"])))
    if stats.get("mean_rainfall_mm") is not None:
        notes.append(Text("Mean land rainfall is about {rain} mm per year",
                          rain=Figure(int(stats["mean_rainfall_mm"]), ",")))
    if stats.get("dominant_realm"):
        notes.append(Text("{realm} occupies the largest mapped share", realm=stats["dominant_realm"]))
    if nearby:
        notes.append(Text("{count} named or authored features lie inside the lens", count=len(nearby)))
    return notes


def _source_path(world_dir: str, view: str) -> str:
    if view not in REGION_VIEWS:
        raise ValueError("unsupported regional map view")
    from .data_sheets import ensure
    ensure(world_dir, REGION_VIEWS[view][-1])
    for relative in REGION_VIEWS[view][1:]:
        # Catalogue entries use forward slashes so they are stable in saved
        # data. Join each component separately to return a native path on
        # Windows instead of a mixed ``styles/style_realms.png`` suffix.
        path = os.path.join(world_dir, *relative.split("/"))
        if os.path.isfile(path):
            return path
    if view in {"relief", "biomes"}:
        from .projection import render_saved_projection_source
        return render_saved_projection_source(world_dir, view)
    if view == "realms":
        from .styles import render_saved_derived_style
        return render_saved_derived_style(world_dir, "realms")
    if view == "precipitation":
        from .projection import render_saved_precipitation
        return render_saved_precipitation(world_dir)
    raise FileNotFoundError("regional source map is not available")


REGIONAL_TARGET_WIDTH = 1800


def _scaled_source_path(world_dir: str, view: str, span_deg: float) -> str:
    """The smallest re-rendered source that covers this window without enlarging.

    The lens used to crop the 1x sheet and LANCZOS-enlarge the result, which is
    an upscaler by any name: at 1440 px for 360 degrees, a 24-degree window is
    96 pixels wide before it is stretched to 1800. Re-rendering the same saved
    fields at 2x-4x gives the crop real pixels instead, with nothing invented —
    see `world.upsample` for why elevation may be interpolated and biome may
    not.

    Only relief and biomes have a numeric re-render path. Everything else falls
    back to the 1x sheet, which is honest but still soft.
    """
    from .upsample import MAX_SCALE, render_scaled_source

    if view not in {"relief", "biomes"}:
        return _source_path(world_dir, view)

    try:
        base_path = _source_path(world_dir, view)
        with Image.open(base_path) as base:
            base_width = int(base.size[0])
    except (FileNotFoundError, OSError, ValueError, KeyError):
        return _source_path(world_dir, view)

    # Read the sheet's real width rather than assuming the default grid. A
    # world generated at another resolution would otherwise be given the wrong
    # scale — too little for a fine grid, wasted work for a coarse one.
    span = max(0.5, min(360.0, float(span_deg)))
    scale = MAX_SCALE
    for candidate in range(1, MAX_SCALE + 1):
        if base_width * candidate * span / 360.0 >= REGIONAL_TARGET_WIDTH:
            scale = candidate
            break
    if scale <= 1:
        return base_path
    try:
        return render_scaled_source(world_dir, view, scale)
    except (FileNotFoundError, OSError, ValueError, KeyError):
        # A legacy world with no numeric archive still gets its old view.
        return base_path


def render_regional_image(world_dir: str, lat: float, lon: float,
                          radius_km: float = 1200.0,
                          view: str = "relief") -> bytes:
    """Crop a wrap-aware equirectangular map around a regional lens."""
    sheet = sheet_of(world_dir)
    lat, lon = _clamp_center(lat, lon, sheet)
    radius_km = _radius(radius_km, lens_floor_km(world_dir))
    south, north, west, east = _bounds(lat, lon, radius_km, sheet, globe_radius_km(world_dir))
    if sheet is not None:
        if view not in FLAT_VIEW_FILES:
            raise ValueError("unsupported regional map view")
        path = os.path.join(world_dir, "maps", FLAT_VIEW_FILES[view] + ".png")
    elif view in ART_VIEWS:
        from .regional_art import render_parent
        return render_parent(world_dir, (south, north, west, east), view, REGIONAL_TARGET_WIDTH)
    else:
        path = _scaled_source_path(world_dir, view, east - west)
    with Image.open(path) as source:
        image = source.convert("RGB")
        width, height = image.size
        top = math.floor((90.0 - north) / 180.0 * height)
        bottom = math.ceil((90.0 - south) / 180.0 * height)
        if sheet is None or not sheet.wraps:
            top, bottom = max(0, top), min(height, bottom)
        if bottom <= top:
            bottom = min(height, top + 1)
        span = min(360.0, max(.5, east - west))
        out_width = max(2, int(math.ceil(width * span / 360.0)))
        start = int(math.floor((west + 180.0) / 360.0 * width))
        columns = (np.arange(out_width, dtype=np.int64) + start) % width
        rows = np.arange(top, bottom, dtype=np.int64) % height
        if sheet is not None and not sheet.wraps:
            columns = np.arange(start, min(width, start + out_width))
        array = np.asarray(image)[np.ix_(rows, columns)]
        crop = Image.fromarray(array, "RGB")
        # The window is still enlarged to a usable display size, because the
        # browser would otherwise do exactly the same thing with CSS. What
        # changed is where it starts from: a 1,400 km lens used to be a 117 px
        # crop stretched 15x, and is now a 466 px crop stretched 4x. The
        # region payload reports the true ground resolution so the enlargement
        # is never mistaken for detail.
        target_width = min(REGIONAL_TARGET_WIDTH, max(900, crop.width))
        if crop.width != target_width:
            target_height = max(1, round(crop.height * target_width / crop.width))
            crop = crop.resize((target_width, target_height), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        crop.save(output, format="PNG", optimize=True)
        return output.getvalue()
