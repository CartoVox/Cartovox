"""Describe every rendered world image that Atlas Studio can present.

The generator intentionally writes human-readable PNG products alongside its
numeric archive.  Keeping the catalogue on the server lets the dashboard show
the complete collection while still reporting missing products honestly for
older or partial worlds.
"""

from __future__ import annotations

import os
import re
from urllib.parse import quote

from .dynamic_maps import dynamic_map_spec
from .manifest import read_json
from .map_frame import plate_frame
from .plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME


# 4 adds `geo_frame`: where the world sits inside a rendered sheet that is not
# a bare edge-to-edge plate.
MAP_CATALOG_SCHEMA_VERSION = 5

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
        "id": "soils", "group": "terrain", "title": "Soils",
        "filename": "17_soils.png", "inspectable": True, "legend": "soils",
        "description": "Filter soil classes and optionally remove rivers, lakes, or the map grid.",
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
            "variant": "named",
            "label_mode": "full",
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
        "variant": "unlabelled",
        "label_mode": "none",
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
            title, kind = _atlas_title(filename)
            relative = os.path.join("plates", filename)
            views.append({
                "id": f"atlas_{_safe_id(os.path.splitext(filename)[0])}",
                "group": "atlas",
                "title": title,
                "description": f"Illustrated {kind} atlas plate at its authored scale.",
                "available": True,
                "inspectable": False,
                "layout": "atlas-plate",
                "url": _file_url(world_id, relative),
                "download_name": filename,
                "kind": kind,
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
            "variant": "named", "label_mode": "full",
        })
        found_world_plate = True
    if not found_world_plate:
        views.append({
            "id": "atlas_world_named", "group": "atlas",
            "title": "Illustrated world — named", "kind": "world",
            "description": "Whole-world illustrated atlas; generate with the Full atlas option to create it.",
            "available": False, "inspectable": False, "layout": "atlas-plate",
            "url": None, "download_name": WORLD_PLATE_FILENAME,
            "variant": "named", "label_mode": "full",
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
                })

    available_count = sum(bool(view.get("available")) for view in views)
    return {
        "schema_version": MAP_CATALOG_SCHEMA_VERSION,
        "groups": [dict(group) for group in MAP_GROUPS],
        "views": views,
        "available_count": available_count,
        "total_count": len(views),
    }
