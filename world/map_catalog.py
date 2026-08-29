"""Describe every rendered world image that Atlas Studio can present.

The generator intentionally writes human-readable PNG products alongside its
numeric archive.  Keeping the catalogue on the server lets the dashboard show
the complete collection while still reporting missing products honestly for
older or partial worlds.
"""

from __future__ import annotations

import math
import os
import re
import zipfile
from urllib.parse import quote

import numpy as np
from PIL import Image

from .dynamic_maps import dynamic_map_spec
from .manifest import read_json
from .map_frame import plate_frame
from .plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME
from .upsample import (SCALED_SOURCE_FILES, SUPPORTED_SCALES,
                       dashboard_resolution_contract,
                       scaled_view_required_fields,
                       scaled_view_required_files)


# Schema 16 adds labeled/no-label continent and region variants. Schema 15
# adds crust age and igneous provinces. Schema 14 adds selectable
# continuous soil properties. Schema 13 adds
# groundwater bodies. Schema 12 adds annual sea ice and
# potential winter extent. Schema 11 adds
# Köppen climate codes. Schema 10 adds domestication and
# agricultural reach. Schema 9 adds named
# natural regions. Schema 8 advertises every
# field-registry-backed dynamic redraw. Schema 7
# added Render Studio-backed simulation honesty to every resolution
# capability. Schema 6 added the capability shape, schema 5 split the
# illustrated world into named/unlabelled durable products, and schema 4 added
# `geo_frame`.
MAP_CATALOG_SCHEMA_VERSION = 16
DASHBOARD_RESOLUTION_NOTICE = dashboard_resolution_contract()["notice"]
VECTOR_RESOLUTION_NOTICE = (
    "Vector linework stays sharp at any zoom, but the simulation did not "
    "create coastlines, rivers, settlements, or other features below one "
    "saved simulation cell."
)

PRECIPITATION_BANDS_FILE = "07_precipitation_bands_v1.png"

MAP_GROUPS = (
    {
        "id": "terrain",
        "title": "Terrain & geology",
        "description": "Landform, crust, soils, ice history, and geological potential.",
    },
    {
        "id": "climate",
        "title": "Climate & seasons",
        "description": "Annual climate, seasonal contrasts, and four-season panels.",
    },
    {
        "id": "water_air",
        "title": "Water & atmosphere",
        "description": "Drainage, currents, tides, pressure, and prevailing winds.",
    },
    {
        "id": "life_society",
        "title": "Life & settlement",
        "description": "Biomes, vegetation, settlement suitability, and cultural centres.",
    },
    {
        "id": "cartography",
        "title": "Cartography",
        "description": "Alternate drawing languages for the same simulated world.",
    },
    {
        "id": "atlas",
        "title": "Atlas plates",
        "description": "Illustrated world, continent, and regional sheets.",
    },
    {
        "id": "projections",
        "title": "Projections",
        "description": "Additional projection products already rendered for this world.",
    },
)


STATIC_MAP_VIEWS = (
    {
        "id": "relief", "group": "terrain", "title": "Physical relief",
        "filename": "01_relief.png", "inspectable": True,
        "description": "Hypsometric elevation, shaded relief, rivers, lakes, and coastlines.",
    },
    {
        "id": "globes", "group": "terrain", "title": "Four globe views",
        "filename": "03_globes.png", "layout": "composite",
        "description": "Four orthographic views for judging the planet as a sphere.",
    },
    {
        "id": "tectonics", "group": "terrain", "title": "Tectonic plates",
        "filename": "04_tectonics.png", "inspectable": True, "framed": True,
        "description": "Plate mosaic, motion vectors, and divergent, convergent, and transform boundaries.",
    },
    {
        "id": "crust_history", "group": "terrain",
        "title": "Crust age & igneous provinces",
        "filename": "__dynamic_crust_history.png", "inspectable": True,
        "description": "Compare the age of exposed crust with the footprints of plume-head flood-basalt events.",
    },
    {
        "id": "soils", "group": "terrain", "title": "Soils",
        "filename": "17_soils.png", "inspectable": True, "legend": "soils",
        "description": "Filter soil classes and optionally remove rivers, lakes, or the map grid.",
    },
    {
        "id": "soil_properties", "group": "terrain",
        "title": "Soil properties",
        "filename": "__dynamic_soil_properties.png", "inspectable": True,
        "description": "Switch between fertility, profile depth, free drainage, rockiness, and organic carbon without replacing the categorical soil map.",
    },
    {
        "id": "bedrock", "group": "terrain", "title": "Bedrock",
        "filename": "17_bedrock.png", "inspectable": True,
        "description": "Isolate shields, basins, orogens, volcanic belts, rifts, and carbonate platforms.",
    },
    {
        "id": "glacial", "group": "terrain", "title": "Glacial legacy",
        "filename": "18_glacial_legacy.png", "inspectable": True, "framed": True,
        "description": "Maximum reconstructed cold-phase ice influence and inherited terrain signal.",
    },
    {
        "id": "resources", "group": "terrain", "title": "Resource prospectivity",
        "filename": "19_resources.png", "inspectable": True, "legend": "resources",
        "description": "The strongest geological resource province, shaded by relative prospectivity.",
    },
    {
        "id": "natural_regions", "group": "terrain",
        "title": "Natural regions",
        "filename": "__dynamic_natural_regions.png", "inspectable": True,
        "description": "Named contiguous landscapes derived from landform and climate character, with regional boundaries and river corridors.",
    },
    {
        "id": "temperature", "group": "climate", "title": "Annual temperature",
        "filename": "06_temperature_annual.png", "inspectable": True, "framed": True,
        "description": "Mean annual surface temperature in degrees Celsius.",
    },
    {
        "id": "precipitation", "group": "climate", "title": "Annual rainfall",
        "filenames": ("07_precipitation_bands_v1.png", "07_precipitation_annual.png"),
        "inspectable": True, "legend": "precipitation", "framed": True,
        "description": "Fixed physical rainfall bands that make wet zones and rain shadows easy to compare.",
    },
    {
        "id": "seasonal_range", "group": "climate", "title": "Seasonal range",
        "filename": "08_seasonal_range.png", "inspectable": True, "framed": True,
        "description": "Temperature difference between the locally coldest and warmest seasons.",
    },
    {
        "id": "aridity", "group": "climate", "title": "Aridity",
        "filename": "09_aridity.png", "inspectable": True, "framed": True,
        "description": "Precipitation relative to the Köppen dryness threshold; values below one are dry.",
    },
    {
        "id": "koppen", "group": "climate",
        "title": "Köppen climate classification",
        "filename": "__dynamic_koppen.png", "inspectable": True,
        "description": "Conventional Köppen-Geiger codes using saved annual and extreme temperatures, the exact dry threshold, and Atlas's four solved rainfall seasons.",
    },
    {
        "id": "sea_ice", "group": "climate",
        "title": "Sea ice & winter extent",
        "filename": "__dynamic_sea_ice.png", "inspectable": True,
        "description": "The freezing boundary, plus the annual ice cap inside it. The fringe comes from the coldest-phase temperature, which carries the ocean-current signal, so it bends with warm and cold currents. The inner annual cover is the solver's albedo field, solved before ocean heat transport, so its edges follow latitude. This is not a seasonal ice-dynamics simulation.",
    },
    {
        "id": "seasonal_temperature", "group": "climate",
        "title": "Seasonal temperature", "filename": "13_seasonal_temperature.png",
        "layout": "seasonal-panel",
        "description": "Midwinter, spring, midsummer, and autumn temperature shown together.",
    },
    {
        "id": "seasonal_precipitation", "group": "climate",
        "title": "Seasonal precipitation", "filename": "14_seasonal_precipitation.png",
        "layout": "seasonal-panel",
        "description": "Midwinter, spring, midsummer, and autumn precipitation shown together.",
    },
    {
        "id": "drainage", "group": "water_air", "title": "Drainage area",
        "filename": "10_drainage.png", "inspectable": True, "framed": True,
        "description": "Log-scaled upstream catchment area revealing basins and river hierarchy.",
    },
    {
        "id": "drainage_basins", "group": "water_air",
        "title": "Watersheds", "filename": "__dynamic_watersheds.png",
        "inspectable": True,
        "description": "Filter the 32 largest outlet-defined drainage basins; open lakes remain part of their downstream watershed.",
    },
    {
        "id": "groundwater", "group": "water_air",
        "title": "Groundwater & aquifers",
        "filename": "__dynamic_groundwater.png", "inspectable": True,
        "description": "Delineated water-bearing bodies coloured by recharge status; fill strength follows saturated thickness, brightness follows water-table accessibility, and violet outlines mark bodies that can support settlement under arid ground.",
    },
    {
        "id": "stream_order", "group": "water_air",
        "title": "River hierarchy", "filename": "__dynamic_stream_order.png",
        "inspectable": True,
        "description": "Strahler stream order from the canonical directed channel graph.",
    },
    {
        "id": "river_regimes", "group": "water_air",
        "title": "River permanence", "filename": "__dynamic_river_regimes.png",
        "inspectable": True,
        "description": "Perennial, seasonal, and ephemeral channels derived from seasonal discharge and baseflow.",
    },
    {
        "id": "lake_regimes", "group": "water_air",
        "title": "Lake regimes", "filename": "__dynamic_lake_regimes.png",
        "inspectable": True,
        "description": "Open, closed fresh, saline, and seasonal water bodies from solved lake water balances.",
    },
    {
        "id": "currents", "group": "water_air", "title": "Ocean currents",
        "filename": "11_ocean_currents.png", "inspectable": True, "framed": True,
        "description": "Ocean gyres, current direction, and sea-surface temperature anomalies.",
    },
    {
        "id": "tides", "group": "water_air", "title": "Coastal tides",
        "filename": "16_tidal_range.png", "inspectable": True, "framed": True,
        "description": "Typical low-to-high tidal range after astronomical and coastal amplification.",
    },
    {
        "id": "wind_midwinter", "group": "water_air", "title": "Midwinter winds",
        "filename": "15_winds_1_midwinter.png", "framed": True,
        "description": "Midwinter pressure field and prevailing surface winds.",
    },
    {
        "id": "wind_spring", "group": "water_air", "title": "Spring winds",
        "filename": "15_winds_2_spring.png", "framed": True,
        "description": "Spring pressure field and prevailing surface winds.",
    },
    {
        "id": "wind_midsummer", "group": "water_air", "title": "Midsummer winds",
        "filename": "15_winds_3_midsummer.png", "framed": True,
        "description": "Midsummer pressure field and prevailing surface winds.",
    },
    {
        "id": "wind_autumn", "group": "water_air", "title": "Autumn winds",
        "filename": "15_winds_4_autumn.png", "framed": True,
        "description": "Autumn pressure field and prevailing surface winds.",
    },
    {
        "id": "biomes", "group": "life_society", "title": "Biomes",
        "filename": "02_biomes.png", "inspectable": True,
        "description": "Köppen-derived biomes, vegetation density, rivers, lakes, and ice.",
    },
    {
        "id": "realms", "group": "life_society", "title": "Realm territories",
        "filename": "styles/style_realms.png", "inspectable": True,
        "description": "Filter simulated territories by named realm or unclaimed wilderness.",
    },
    {
        "id": "biome_key", "group": "life_society", "title": "Biome key",
        "filename": "05_biome_key.png", "layout": "legend-sheet", "framed": True,
        "description": "The complete biome classification sheet and colour key.",
    },
    {
        "id": "civilization", "group": "life_society", "title": "Settlement",
        "filename": "12_civilisation.png", "inspectable": True, "framed": True,
        "description": "Settlement suitability, civilisation cradles, and secondary centres.",
    },
    {
        "id": "domestication", "group": "life_society",
        "title": "Domestication & farming",
        "filename": "__dynamic_domestication.png", "inspectable": True,
        "description": "Wild-crop package strength, actual agricultural cradles, and first-origin reach; settlement influence remains an explicit world choice.",
    },
)


STYLE_TITLES = {
    "tolkien": "Tolkien sepia",
    "nautical": "Antique nautical",
    "modern": "Modern atlas",
    "political": "Clean land & water base",
    "realms": "Simulated realm territories",
    "ink": "Black & white print",
    "grimdark": "Grimdark",
}

STYLE_DESCRIPTIONS = {
    "tolkien": "A warm hand-drawn fantasy sheet with restrained labels and relief marks.",
    "nautical": "A Renaissance-inspired chart with rhumb-line and maritime character.",
    "modern": "A clean contemporary reference atlas treatment.",
    "political": "White land, blue water, and the outer coastline only—no relief, rivers, or internal boundaries.",
    "realms": "Travel-cost territories grown from civilisation centres, with distinct realms, frontiers, and unclaimed wilderness.",
    "ink": "High-contrast monochrome artwork for printing or paint-over work.",
    "grimdark": "An obsidian-and-blood interpretation for a harsher setting.",
}


def _safe_id(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "map"


def _file_url(world_id: str, relative_path: str) -> str:
    return (
        f"/api/worlds/{quote(world_id, safe='')}/file/"
        f"{quote(relative_path.replace(os.sep, '/'), safe='/')}"
    )


def _first_existing(world_dir: str, filenames) -> str | None:
    for filename in filenames:
        if os.path.isfile(os.path.join(world_dir, filename)):
            return filename
    return None


def _positive_int(value) -> int | None:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _positive_float(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0.0 else None


def _saved_grid_context(world_dir: str) -> dict:
    """Describe the authoritative grid without hiding durable old products."""
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    columns = _positive_int(config.get("width"))
    rows = _positive_int(config.get("height"))
    radius_km = _positive_float(config.get("radius_km"))
    if radius_km is None:
        radius_km = _positive_float(
            (summary.get("planet") or {}).get("radius_km"))

    data_path = os.path.join(world_dir, "world_data.npz")
    archive_present = os.path.isfile(data_path)
    archive_valid = False
    fields: frozenset[str] = frozenset()
    if archive_present:
        try:
            # Supplying the handle ourselves also closes it when NumPy rejects
            # a truncated ZIP before returning an NpzFile context manager.
            with open(data_path, "rb") as archive_handle:
                with np.load(archive_handle, allow_pickle=False) as data:
                    fields = frozenset(data.files)
                    elevation = np.asarray(data["elevation"])
                    if elevation.ndim != 2 or min(elevation.shape) < 1:
                        raise ValueError(
                            "elevation is not a two-dimensional grid")
                    rows, columns = map(int, elevation.shape)
                    archive_valid = True
        except (EOFError, KeyError, OSError, TypeError, ValueError,
                zipfile.BadZipFile):
            archive_valid = False
            fields = frozenset()

    terrain_import = read_json(
        os.path.join(world_dir, "terrain_import.json"), {}) or {}
    world_source = (
        "imported_heightfield" if isinstance(terrain_import, dict)
        and terrain_import else "simulated_world"
    )

    simulation_dimensions = (
        {"width": columns, "height": rows}
        if columns is not None and rows is not None else None
    )
    km_per_cell = None
    honesty_report = None
    if simulation_dimensions and radius_km is not None:
        # Render Studio owns the product's simulation/render honesty formula;
        # the dashboard catalog consumes it rather than duplicating it.
        from .render_studio import honesty
        report = honesty(columns, rows, radius_km, columns)
        km_per_cell = report["simulation"]["km_per_cell"]
        honesty_report = report

    return {
        "world_dir": world_dir,
        "archive_present": archive_present,
        "archive_valid": archive_valid,
        "fields": fields,
        "simulation_dimensions": simulation_dimensions,
        "radius_km": radius_km,
        "km_per_cell": km_per_cell,
        "honesty": honesty_report,
        "world_source": world_source,
    }


def _image_dimensions(world_dir: str, relative_path: str | None) -> dict | None:
    if not relative_path:
        return None
    try:
        with Image.open(os.path.join(world_dir, relative_path)) as image:
            width, height = image.size
    except (OSError, TypeError, ValueError):
        return None
    return {"width": int(width), "height": int(height)}


def _drawing_scale(source: dict | None, simulation: dict | None):
    if not source or not simulation:
        return None
    width_ratio = source["width"] / simulation["width"]
    height_ratio = source["height"] / simulation["height"]
    if not math.isclose(width_ratio, height_ratio, rel_tol=0.01, abs_tol=0.01):
        return None
    rounded = round(width_ratio)
    return rounded if math.isclose(width_ratio, rounded, abs_tol=0.01) else round(
        width_ratio, 3)


def _product_kind(view: dict, context: dict) -> str:
    if view.get("id") == "vector_sheet":
        return "vector"
    if view.get("_source_is_dynamic"):
        return "dynamic"
    layout = view.get("layout")
    if layout in {"composite", "seasonal-panel", "legend-sheet"}:
        return "composite"
    if layout == "atlas-plate":
        return "illustrated"
    if layout == "projection":
        return "projection"
    if str(view.get("id", "")).startswith("style_"):
        return "cartographic_style"
    if context["world_source"] == "imported_heightfield":
        return "imported"
    return "static"


def _original_only_reason(view: dict, product_kind: str, context: dict) -> str:
    if (view.get("id") in SCALED_SOURCE_FILES
            and not context["archive_valid"]):
        return (
            "numerical_archive_unreadable" if context["archive_present"]
            else "no_saved_numerical_archive"
        )
    required_fields = scaled_view_required_fields(view.get("id"))
    if (context["archive_valid"] and required_fields
            and not required_fields.issubset(context["fields"])):
        return "required_saved_fields_missing"
    required_files = scaled_view_required_files(view.get("id"))
    if context["archive_valid"] and required_files and not all(
            os.path.isfile(os.path.join(context["world_dir"], filename))
            for filename in required_files):
        return "required_saved_reports_missing"
    if not view.get("available"):
        return "not_generated"
    return {
        "dynamic": "dynamic_view_not_yet_supported",
        "composite": "composite_sheet",
        "illustrated": "illustrated_product",
        "projection": "alternate_projection",
        "cartographic_style": "cartographic_style_not_yet_supported",
        "imported": "imported_product_not_rerenderable",
        "static": "static_product_not_rerenderable",
    }.get(product_kind, "not_rerenderable")


def _resolution_capability(world_id: str, world_dir: str, view: dict,
                           context: dict) -> dict:
    source_dimensions = (
        context["simulation_dimensions"]
        if view.get("_source_is_dynamic")
        else _image_dimensions(world_dir, view.get("_source_file"))
    )
    product_kind = _product_kind(view, context)
    common = {
        "product_kind": product_kind,
        "source_dimensions": source_dimensions,
        "simulation_dimensions": context["simulation_dimensions"],
        "km_per_cell": context["km_per_cell"],
        "world_source": context["world_source"],
        "honesty": {
            "simulation": (
                context["honesty"]["simulation"]
                if context["honesty"] else None
            ),
            "notice": DASHBOARD_RESOLUTION_NOTICE,
        },
    }

    if view.get("id") == "vector_sheet":
        return {
            **common,
            "honesty": {
                **common["honesty"],
                "notice": VECTOR_RESOLUTION_NOTICE,
            },
            "mode": "vector",
            "selector": False,
            "unlimited_sharpness": True,
            "note": (
                "Vector coastlines, lakes, rivers, and roads remain sharp at "
                "any zoom without a raster density selector."
            ),
        }

    view_id = view.get("id")
    required_fields = scaled_view_required_fields(view_id)
    required_files = scaled_view_required_files(view_id)
    can_rerender = bool(
        view_id in SCALED_SOURCE_FILES
        and context["archive_valid"]
        and required_fields.issubset(context["fields"])
        and all(os.path.isfile(os.path.join(world_dir, filename))
                for filename in required_files)
        and context["simulation_dimensions"]
    )
    if can_rerender:
        if source_dimensions is None:
            source_dimensions = dict(context["simulation_dimensions"])
            common["source_dimensions"] = source_dimensions
        current_scale = _drawing_scale(
            source_dimensions, context["simulation_dimensions"])
        return {
            **common,
            "mode": "saved_field_rerender",
            "selector": True,
            "supported_scales": list(SUPPORTED_SCALES),
            "endpoint": (
                f"/api/worlds/{quote(world_id, safe='')}/scaled-map"
            ),
            "view": view_id,
            "current_scale": current_scale,
            "current_file_above_1x": bool(
                current_scale is not None and current_scale > 1),
            "simulation_resolution_unchanged": True,
        }

    return {
        **common,
        "mode": "original_only" if view.get("available") else "unavailable",
        "selector": False,
        "reason": _original_only_reason(view, product_kind, context),
    }


def _relief_scale(world_dir: str) -> dict | None:
    """The hypsometric key for the relief sheet.

    Relief is composited by hand in numpy rather than drawn by matplotlib, so
    unlike every other durable plate it ships no colourbar -- and it is the
    view a world opens on. The colours mean elevation and said so nowhere.

    Sampled from the same two ramps `render.py` paints with, across this
    world's own range rather than the ramps' theoretical extent, so the ends
    are depths and heights this planet actually has.
    """
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return None
    try:
        with np.load(data_path, allow_pickle=False) as data:
            if "elevation" not in data.files:
                return None
            elevation = np.asarray(data["elevation"], dtype=float)
    except (EOFError, OSError, ValueError, zipfile.BadZipFile):
        return None
    finite = elevation[np.isfinite(elevation)]
    if not finite.size:
        return None
    low = float(finite.min())
    high = float(finite.max())
    if not high > low:
        return None

    from .render import (LAND_RAMP, LAND_RAMP_STOPS, SEA_RAMP,
                         SEA_RAMP_STOPS)

    # At the ramps' own breakpoints, and positioned. Even sampling walks past
    # whole bands -- the green lowland tint spans 0 to 150 m and covers a
    # great deal of land, and eleven equal steps across twenty kilometres of
    # relief skip it entirely, so the key would omit a colour the map is full
    # of.
    breakpoints = sorted({
        float(value)
        for value, _ in tuple(SEA_RAMP_STOPS) + tuple(LAND_RAMP_STOPS)
        if low < float(value) < high
    } | {low, high})
    stops = []
    for position in breakpoints:
        value = np.array([[float(position)]])
        colour = (LAND_RAMP(np.maximum(value, 0.0)) if position >= 0
                  else SEA_RAMP(np.minimum(value, 0.0)))
        red, green, blue = np.asarray(colour, dtype=float).reshape(3)[:3]
        percent = (position - low) / (high - low) * 100.0
        stops.append("#%02x%02x%02x %.1f%%" % (
            int(round(red)), int(round(green)), int(round(blue)), percent))
    return {
        "label": "Elevation, sea floor to summit",
        "unit": "m",
        "minimum": low,
        "maximum": high,
        "gradient": stops,
        "log": False,
    }


def _view_row(world_id: str, world_dir: str, definition: dict) -> dict:
    row = {key: value for key, value in definition.items()
           if key not in {"filename", "filenames", "framed"}}
    candidates = definition.get("filenames") or (definition["filename"],)
    filename = _first_existing(world_dir, candidates)
    available = filename is not None
    # The file the dashboard will actually display, which is what its
    # geographic frame has to be measured from.
    served_file = filename

    # The banded annual-rainfall product can be rebuilt from a saved numeric
    # world, so it is available even when an older world lacks the new PNG.
    if definition["id"] == "precipitation" and os.path.isfile(
            os.path.join(world_dir, "world_data.npz")):
        available = True
        row["url"] = f"/api/worlds/{quote(world_id, safe='')}/rainfall-bands"
        row["download_name"] = PRECIPITATION_BANDS_FILE
        if os.path.isfile(os.path.join(world_dir, PRECIPITATION_BANDS_FILE)):
            served_file = PRECIPITATION_BANDS_FILE
    elif filename:
        row["url"] = _file_url(world_id, filename)
        row["download_name"] = os.path.basename(filename)

    # Dynamic filtering can replace the dashboard source below, but Original
    # must continue to mean the durable product generated with the world.
    if filename:
        row["original_url"] = _file_url(world_id, filename)
        row["original_download_name"] = os.path.basename(filename)

    if definition["id"] == "relief" and available:
        relief_scale = _relief_scale(world_dir)
        if relief_scale:
            row["value_scale"] = relief_scale

    dynamic = dynamic_map_spec(world_dir, definition["id"])
    if dynamic:
        endpoint = (
            f"/api/worlds/{quote(world_id, safe='')}/dynamic-map"
            f"?view={quote(definition['id'], safe='')}"
        )
        dynamic["endpoint"] = endpoint
        row["dynamic"] = dynamic
        row["url"] = endpoint
        row["download_name"] = f"{definition['id']}_filtered.png"
        available = True
        # A filtered view is painted straight from the saved fields, so it is
        # a bare plate whatever the static sheet behind it looked like.
        served_file = None

    # An analytical sheet draws the world into an axes box inset in a page
    # that also carries a title, tick labels and a colour bar. Saying where
    # that box is stops the dashboard from spreading longitude across the
    # margins. Absent means "the whole raster", which is what a plate wants.
    if definition.get("framed") and served_file:
        frame = plate_frame(world_dir, served_file)
        if frame:
            row["geo_frame"] = frame

    row["_source_file"] = served_file
    row["_source_is_dynamic"] = bool(dynamic)
    row["available"] = available
    row.setdefault("inspectable", False)
    row.setdefault("layout", "world-map")
    return row


def _atlas_title(filename: str) -> tuple[str, str]:
    stem = os.path.splitext(filename)[0]
    prefix = stem[:2]
    kind = "world"
    if prefix.isdigit():
        kind = "region" if int(prefix) >= 10 else (
            "world" if prefix == "00" else "continent")
    title = stem[3:].replace("-", " ").replace("_", " ").title()
    return title or "Atlas plate", kind


def build_map_catalog(world_id: str, world_dir: str) -> dict:
    """Return the complete ordered dashboard catalogue for one saved world."""
    resolution_context = _saved_grid_context(world_dir)
    views = [_view_row(world_id, world_dir, item) for item in STATIC_MAP_VIEWS]
    has_numeric_world = os.path.isfile(os.path.join(world_dir, "world_data.npz"))

    for key, title in STYLE_TITLES.items():
        filename = os.path.join("styles", f"style_{key}.png")
        available = os.path.isfile(os.path.join(world_dir, filename))
        if key in {"political", "realms", "ink", "grimdark"} and has_numeric_world:
            available = True
        views.append({
            "id": f"style_{key}",
            "group": "cartography",
            "title": title,
            "description": STYLE_DESCRIPTIONS[key],
            "available": available,
            "inspectable": True,
            "layout": "world-map",
            "url": (f"/api/worlds/{quote(world_id, safe='')}/styles/{key}"
                    if available else None),
            "download_name": f"style_{key}.png",
            "_source_file": filename if os.path.isfile(
                os.path.join(world_dir, filename)) else None,
        })

    # The vector sheet is the one view that never blurs at any zoom, because
    # it carries traced coastlines rather than pixels. It belongs beside the
    # cartographic styles rather than buried in the export menu.
    if has_numeric_world or os.path.isfile(
            os.path.join(world_dir, "vectors", "world_map.svg")):
        views.append({
            "id": "vector_sheet",
            "group": "cartography",
            "title": "Vector sheet (zooms without blurring)",
            "description": "Traced coastlines, lakes, rivers and roads as scalable vectors. Sharp at any magnification, and the same file opens in Illustrator or Inkscape.",
            "available": True,
            "inspectable": False,
            "layout": "world-map",
            "url": f"/api/worlds/{quote(world_id, safe='')}/export/svg",
            "download_name": f"{world_id}_world_map.svg",
            "_source_file": os.path.join("vectors", "world_map.svg"),
        })

    plates_dir = os.path.join(world_dir, "plates")
    named_world_path = os.path.join(plates_dir, WORLD_PLATE_FILENAME)
    unlabelled_world_path = os.path.join(
        plates_dir, WORLD_UNLABELLED_FILENAME)
    found_world_plate = os.path.isfile(named_world_path)

    if found_world_plate:
        relative = os.path.join("plates", WORLD_PLATE_FILENAME)
        views.append({
            "id": "atlas_world_named",
            "group": "atlas",
            "title": "Illustrated world — named",
            "description": "The canonical illustrated world sheet with its cartographic names and title.",
            "available": True,
            "inspectable": False,
            "layout": "atlas-plate",
            "url": _file_url(world_id, relative),
            "download_name": WORLD_PLATE_FILENAME,
            "kind": "world",
            "source_file": "00-world",
            "variant": "named",
            "label_mode": "full",
            "_source_file": relative,
        })

    unlabelled_available = os.path.isfile(unlabelled_world_path)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    has_world_record = any(
        row.get("kind") == "world"
        and str(row.get("variant") or "named") != "unlabelled"
        for row in [*(summary.get("atlas_plates") or []),
                    *((summary.get("atlas_render") or {}).get("deferred") or [])]
    )
    can_create_unlabelled = (
        not unlabelled_available
        and found_world_plate
        and os.path.isfile(os.path.join(world_dir, "atlas_source.json"))
        and has_numeric_world
        and has_world_record
    )
    unlabelled_relative = os.path.join("plates", WORLD_UNLABELLED_FILENAME)
    unlabelled_view = {
        "id": "atlas_world_unlabelled",
        "group": "atlas",
        "title": "Illustrated world — no labels",
        "description": (
            "The same illustrated geography and apparatus without names, "
            "named legend rows, or cartouche text."
            if unlabelled_available else
            "Create the no-label companion from saved fields without "
            "re-running the simulation."
            if can_create_unlabelled else
            "This older world has no saved atlas source for a no-label "
            "companion; re-simulate it once with the current version."
        ),
        "available": unlabelled_available,
        "inspectable": False,
        "layout": "atlas-plate",
        "url": (_file_url(world_id, unlabelled_relative)
                if unlabelled_available else None),
        "download_name": WORLD_UNLABELLED_FILENAME,
        "kind": "world",
        "source_file": "00-world",
        "variant": "unlabelled",
        "label_mode": "none",
        "_source_file": (
            unlabelled_relative if unlabelled_available else None),
    }
    if can_create_unlabelled:
        unlabelled_view["create_action"] = {
            "label": "Create no-label version",
            "endpoint": (
                f"/api/worlds/{quote(world_id, safe='')}/atlas/render-unlabelled"
            ),
        }
    views.append(unlabelled_view)

    if os.path.isdir(plates_dir):
        for filename in sorted(os.listdir(plates_dir)):
            if not filename.lower().endswith(".png"):
                continue
            if filename in {WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME}:
                continue
            unlabelled = filename.lower().endswith("-unlabelled.png")
            source_filename = (
                filename[:-len("-unlabelled.png")] + ".png"
                if unlabelled else filename)
            title, kind = _atlas_title(source_filename)
            variant = "unlabelled" if unlabelled else "named"
            relative = os.path.join("plates", filename)
            views.append({
                "id": f"atlas_{_safe_id(os.path.splitext(filename)[0])}",
                "group": "atlas",
                "title": f"{title} — {'no labels' if unlabelled else 'labeled'}",
                "description": (
                    f"Illustrated {kind} atlas plate at its authored scale, "
                    f"{'without name-bearing text' if unlabelled else 'with cartographic labels'}."),
                "available": True,
                "inspectable": False,
                "layout": "atlas-plate",
                "url": _file_url(world_id, relative),
                "download_name": filename,
                "kind": kind,
                "source_file": os.path.splitext(source_filename)[0],
                "variant": variant,
                "label_mode": "none" if unlabelled else "full",
                "_source_file": relative,
            })

    legacy_atlas = "16_atlas_world.png"
    if not found_world_plate and os.path.isfile(os.path.join(world_dir, legacy_atlas)):
        views.append({
            "id": "atlas_world_named", "group": "atlas",
            "title": "Illustrated world — named", "kind": "world",
            "description": "Whole-world illustrated atlas from an earlier Atlas format.",
            "available": True, "inspectable": False, "layout": "atlas-plate",
            "url": _file_url(world_id, legacy_atlas),
            "download_name": legacy_atlas,
            "source_file": "00-world",
            "variant": "named", "label_mode": "full",
            "_source_file": legacy_atlas,
        })
        found_world_plate = True
    if not found_world_plate:
        views.append({
            "id": "atlas_world_named", "group": "atlas",
            "title": "Illustrated world — named", "kind": "world",
            "description": "Whole-world illustrated atlas; generate with the Full atlas option to create it.",
            "available": False, "inspectable": False, "layout": "atlas-plate",
            "url": None, "download_name": WORLD_PLATE_FILENAME,
            "source_file": "00-world",
            "variant": "named", "label_mode": "full",
            "_source_file": None,
        })

    projection_dir = os.path.join(world_dir, "projections")
    if os.path.isdir(projection_dir):
        for root, _dirs, files in os.walk(projection_dir):
            for filename in sorted(files):
                if not filename.lower().endswith(".png"):
                    continue
                relative = os.path.relpath(os.path.join(root, filename), world_dir)
                projection_name = os.path.basename(root).replace("_", " ").title()
                views.append({
                    "id": f"projection_{_safe_id(relative)}",
                    "group": "projections",
                    "title": f"{projection_name}: {os.path.splitext(filename)[0].replace('_', ' ').title()}",
                    "description": "A previously rendered alternate projection of this world.",
                    "available": True, "inspectable": False,
                    "layout": "projection",
                    "url": _file_url(world_id, relative),
                    "download_name": filename,
                    "_source_file": relative,
                })

    # A numeric world can rebuild the clean 1x relief even when an old or
    # partial project lost its durable PNG. Make that recovery path visible.
    for view in views:
        capability = _resolution_capability(
            world_id, world_dir, view, resolution_context)
        if (capability["mode"] == "saved_field_rerender"
                and not view.get("available")):
            view["available"] = True
            view["url"] = (
                f"{capability['endpoint']}?view={quote(view['id'], safe='')}"
                "&scale=1"
            )
            view["download_name"] = SCALED_SOURCE_FILES[view["id"]]
            # Availability changed after capability construction; its source
            # dimensions already describe the 1x result that route will draw.
        view["resolution"] = capability
        view.pop("_source_file", None)
        view.pop("_source_is_dynamic", None)

    available_count = sum(bool(view.get("available")) for view in views)
    return {
        "schema_version": MAP_CATALOG_SCHEMA_VERSION,
        "resolution_contract": dashboard_resolution_contract(),
        "groups": [dict(group) for group in MAP_GROUPS],
        "views": views,
        "available_count": available_count,
        "total_count": len(views),
    }
