"""Read one map cell from a saved world without re-running the simulation.

The Studio uses this module as a deliberately small query boundary: browser
clicks are converted to a grid cell here, and only JSON-safe scalar values are
returned.  Keeping it separate from the HTTP server also makes the query API
useful to scripts and straightforward to test.
"""

from __future__ import annotations

import json
import math
import os
from contextlib import nullcontext
from typing import Any

import numpy as np

from .cell_data import open_cell_data
from .biomes import BIOME_NAMES
from .surface import BEDROCK_NAMES, SOIL_NAMES
from .resources import RESOURCE_NAMES
from .tectonics import BOUNDARY_NAMES
from .hydrology import (
    CHANNEL_MORPHOLOGY_IDS, CHANNEL_REGIME_NAMES, LAKE_REGIME_NAMES,
)


CELL_RESPONSE_SCHEMA_VERSION = 16

# One source of truth for the editor's generated-feature affordances.  The
# inspector uses this matrix directly and tests assert the complete public
# surface, so adding a rendered class cannot quietly create another selectable
# but uneditable dead end.
FEATURE_EDIT_ACTIONS = {
    "settlement": ("select", "rename", "remove", "reshape", "keep"),
    "route": ("select", "remove", "reshape", "keep"),
    "realm": ("select", "rename", "reshape"),
    "river": ("select", "remove", "reshape", "keep"),
    "lake": ("select", "remove", "reshape"),
    "natural_region": ("select", "reshape"),
    "relief_region": ("select", "reshape", "remove"),
    "land_biome": ("select", "remove", "reshape"),
    "classification": ("select",),
    "island": ("select", "remove", "reshape"),
    "surface": ("select",),
    "magical_region": ("select", "remove", "reshape"),
}


def _feature_actions(capability: str) -> list[str]:
    return list(FEATURE_EDIT_ACTIONS[capability])

CHANNEL_MORPHOLOGY_NAMES = {
    value: key for key, value in CHANNEL_MORPHOLOGY_IDS.items()
}


def _read_json(path: str) -> dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _json_scalar(value: Any) -> Any:
    """Convert numpy values to JSON scalars and reject NaN/Infinity."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        value = float(value)
        return value if math.isfinite(value) else None
    return value


def _cell(data: np.lib.npyio.NpzFile, name: str, row: int, col: int,
          shape: tuple[int, int], default: Any = None) -> Any:
    if name not in data.files:
        return default
    array = data[name]
    if array.shape != shape:
        return default
    return _json_scalar(array[row, col])


def _round(value: Any, digits: int = 2) -> Any:
    return round(float(value), digits) if value is not None else None


def _coastal_land(land: np.ndarray, row: int, col: int) -> bool:
    """Match the tides model's eight-neighbour shoreline at one cell.

    Longitude wraps; polar neighbours reflect with a half-world shift, as
    in Grid.neighbors8. Avoid constructing a whole spherical grid per click.
    """
    height, width = land.shape
    for dy in (-1, 0, 1):
        y = row + dy
        polar = y < 0 or y >= height
        y = min(height - 1, max(0, y))
        for dx in (-1, 0, 1):
            if not (dy or dx):
                continue
            x = (col + dx - (width // 2 if polar else 0)) % width
            if not land[y, x]:
                return True
    return False


def _cradle_summary(centre: Any, index: int,
                    crop_names: dict[str, str]) -> dict[str, Any] | None:
    if not isinstance(centre, dict):
        return None
    founders = [
        crop_names.get(str(crop_id), str(crop_id).replace("_", " ").title())
        for crop_id in (centre.get("founder_crops") or [])
    ]
    return {
        "id": centre.get("id"),
        "number": index + 1,
        "founder_crops": founders,
        "roles": list(centre.get("roles") or []),
        "package_strength": _round(centre.get("package_strength"), 4),
        "habitat_mosaic": _round(centre.get("habitat_mosaic"), 4),
        "latitude": _round(centre.get("latitude_deg"), 3),
        "longitude": _round(centre.get("longitude_deg"), 3),
    }


def inspect_world_cell(world_dir: str, latitude: float,
                       longitude: float, *, scope: Any = None) -> dict[str, Any]:
    """Return the saved classification and measurements at ``lat/lon``.

    Latitude must be in [-90, 90]. Longitude accepts any finite value and is
    wrapped into [-180, 180), matching the equirectangular map seam. Pass a
    :class:`world.cell_scope.CellScope` to inspect many cells of one world
    from one reading of it.
    """
    latitude = float(latitude)
    longitude = float(longitude)
    if not math.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
        raise ValueError("latitude must be between -90 and 90 degrees")
    if not math.isfinite(longitude):
        raise ValueError("longitude must be finite")
    longitude = (longitude + 180.0) % 360.0 - 180.0

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved cell data")

    read = scope.json if scope is not None else _read_json
    with (nullcontext(scope.data) if scope is not None
          else open_cell_data(data_path)) as data:
        summary = read(os.path.join(world_dir, "world_summary.json"))
        names = summary.get("names") or {}
        realm_names = names.get("realms") or {}
        city_names = names.get("cities") or {}
        physiography = read(os.path.join(world_dir, "physiography.json"))
        natural_regions = physiography.get("regions") or []
        domestication_report = read(
            os.path.join(world_dir, "domestication.json"))
        farming_centres = domestication_report.get("centres") or []
        crop_names = {
            str(crop.get("id")): str(crop.get("name") or crop.get("id"))
            for crop in (domestication_report.get("crops") or [])
            if isinstance(crop, dict) and crop.get("id")
        }
        aquifer_report = read(os.path.join(world_dir, "aquifers.json"))
        aquifer_bodies = aquifer_report.get("aquifers") or []

        if "elevation" not in data.files or data["elevation"].ndim != 2:
            raise ValueError("world_data.npz has no two-dimensional elevation grid")
        height, width = data["elevation"].shape
        shape = (height, width)
        row = min(height - 1, max(0, int((90.0 - latitude) / 180.0 * height)))
        col = min(width - 1, max(0, int((longitude + 180.0) / 360.0 * width)))
        center_lat = 90.0 - (row + 0.5) * 180.0 / height
        center_lon = -180.0 + (col + 0.5) * 360.0 / width

        land_field = data["land"] if "land" in data.files else None
        if land_field is not None and land_field.shape != shape:
            land_field = None
        land = bool(land_field[row, col]) if land_field is not None else False
        lake = land and bool(_cell(data, "lake", row, col, shape, False))
        water_body = "lake" if lake else (None if land else "ocean")
        tidal_scope = (
            "unavailable" if land_field is None else
            "lake_unresolved" if lake else
            "ocean" if not land else
            "coastal" if _coastal_land(land_field, row, col) else "inland")
        boundary_code = int(_cell(data, "boundary_type", row, col, shape, 0))
        biome_id = int(_cell(data, "biome_id", row, col, shape, -1))
        fantasy_id = int(_cell(data, "fantasy_id", row, col, shape, 0))
        realm_id = int(_cell(data, "realm", row, col, shape, -1))
        plate_id = int(_cell(data, "plate_id", row, col, shape, -1))
        wind_u = _cell(data, "wind_u", row, col, shape)
        wind_v = _cell(data, "wind_v", row, col, shape)
        current_u = _cell(data, "current_u", row, col, shape)
        current_v = _cell(data, "current_v", row, col, shape)

        realm_key = f"C{realm_id + 1}" if realm_id >= 0 else None
        biome_name = (BIOME_NAMES[biome_id]
                      if 0 <= biome_id < len(BIOME_NAMES) else "Unclassified")
        boundary_name = (BOUNDARY_NAMES.get(boundary_code, "plate interior")
                         if boundary_code else "plate interior")
        bedrock_id = int(_cell(data, "bedrock_id", row, col, shape, -1))
        soil_id = int(_cell(data, "soil_id", row, col, shape, -1))
        resource_id = int(_cell(
            data, "resource_primary_id", row, col, shape, -1))
        basin_id = int(_cell(data, "drainage_basin_id", row, col, shape, 0))
        depression_id = int(_cell(data, "depression_id", row, col, shape, -1))
        lake_id = int(_cell(data, "lake_id", row, col, shape, -1))
        lake_regime_id = int(_cell(
            data, "lake_regime_id", row, col, shape, 0))
        channel_regime_id = int(_cell(
            data, "channel_regime_id", row, col, shape, 0))
        morphology_id = int(_cell(
            data, "channel_morphology_id", row, col, shape, 0))
        aquifer_id = int(_cell(data, "aquifer_id", row, col, shape, -1))
        aquifer = None
        if 0 <= aquifer_id < len(aquifer_bodies):
            source_aquifer = aquifer_bodies[aquifer_id]
            if isinstance(source_aquifer, dict):
                aquifer = {
                    "id": source_aquifer.get("id"),
                    "renewable": source_aquifer.get("renewable"),
                    "supports_arid_settlement": bool(
                        source_aquifer.get("supports_arid_settlement")),
                    "area_km2": _round(
                        source_aquifer.get("area_km2"), 1),
                    "stored_water_km3": _round(
                        source_aquifer.get("stored_water_km3"), 2),
                    "annual_recharge_km3": _round(
                        source_aquifer.get("annual_recharge_km3"), 3),
                    "productivity": _round(
                        source_aquifer.get("productivity"), 4),
                    "estimated_well_yield_m3_day": _round(
                        source_aquifer.get(
                            "estimated_well_yield_m3_day"), 1),
                }
        natural_region_id = int(_cell(
            data, "physiographic_region", row, col, shape, -1))
        natural_region = None
        if 0 <= natural_region_id < len(natural_regions):
            source_region = natural_regions[natural_region_id]
            if isinstance(source_region, dict):
                natural_region = {
                    "id": source_region.get("id"),
                    "name": source_region.get("name"),
                    "label": source_region.get("label"),
                    "landform": source_region.get("landform"),
                    "character": source_region.get("character"),
                    "area_km2": _round(source_region.get("area_km2"), 1),
                    "landmass_km2": _round(
                        source_region.get("landmass_km2"), 1),
                    "relief_m": _round(source_region.get("relief_m"), 1),
                }
        farming_potential = _cell(
            data, "farming_potential", row, col, shape)
        farming_origin_id = int(_cell(
            data, "farming_origin", row, col, shape, -1))
        wild_crop_count = _cell(
            data, "wild_crop_count", row, col, shape)
        domestication = None
        if farming_potential is not None or wild_crop_count is not None:
            first_origin = (
                _cradle_summary(
                    farming_centres[farming_origin_id], farming_origin_id,
                    crop_names)
                if 0 <= farming_origin_id < len(farming_centres) else None
            )
            local_cradle = None
            for centre_index, centre in enumerate(farming_centres):
                if (isinstance(centre, dict)
                        and centre.get("row") == row
                        and centre.get("column") == col):
                    local_cradle = _cradle_summary(
                        centre, centre_index, crop_names)
                    break
            domestication = {
                "farming_potential": _round(farming_potential, 4),
                "wild_crop_count": wild_crop_count,
                "first_origin": first_origin,
                "local_cradle": local_cradle,
                "influenced_settlement": bool(
                    domestication_report.get("influenced_hearths", False)),
            }
        koppen = None
        try:
            from .koppen import class_row, classify_saved_world
            koppen_value = int(classify_saved_world(world_dir)[row, col])
            koppen_row = class_row(koppen_value)
            if koppen_row:
                koppen = {"code": koppen_row[0], "name": koppen_row[1]}
        except (FileNotFoundError, OSError, KeyError, TypeError, ValueError):
            # Seasonal frames are optional in older worlds. Their absence
            # removes only this derived reading, never the rest of inspection.
            koppen = None
        sea_ice = None
        if not land:
            try:
                from .sea_ice import class_row, classify_saved_world
                sea_ice_value = int(
                    classify_saved_world(world_dir)[row, col])
                sea_ice_row = class_row(sea_ice_value)
                if sea_ice_row:
                    sea_ice = {
                        "key": sea_ice_row[0], "name": sea_ice_row[1],
                    }
                else:
                    sea_ice = {
                        "key": "open", "name": "No mapped sea ice",
                    }
            except (FileNotFoundError, OSError, KeyError, TypeError,
                    ValueError):
                sea_ice = None
        marine_zone = None
        if not land:
            try:
                from .marine import class_row as marine_row
                from .marine import classify_saved_world as classify_marine
                row_spec = marine_row(int(classify_marine(world_dir)[row, col]))
                marine_zone = ({"key": row_spec[0], "name": row_spec[1]}
                               if row_spec else None)
            except (FileNotFoundError, OSError, KeyError, TypeError,
                    ValueError):
                marine_zone = None

        # The feature-aware world editor needs typed targets, not just prose
        # about the clicked cell.  These references deliberately
        # keep a geographic anchor alongside a generated feature id: rivers,
        # biome patches and physiographic regions may be re-derived after an
        # edit, while the author's chosen place must remain unambiguous.
        anchor = {
            "latitude": _round(center_lat, 4),
            "longitude": _round(center_lon, 4),
            "row": row,
            "column": col,
        }
        editable_features = []
        settlement_at_cell = None
        for prefix, group, tier in (
                ("C", "cradles", "Capital"),
                ("s", "secondary_centres", "Regional centre"),
                ("t", "towns", "Town")):
            for index, settlement in enumerate(summary.get(group) or [], 1):
                if not isinstance(settlement, dict):
                    continue
                try:
                    settlement_cell = (
                        int(settlement.get("row", -1)),
                        int(settlement.get("col", -1)))
                except (TypeError, ValueError):
                    continue
                if settlement_cell != (row, col):
                    continue
                place_id = f"{prefix}{index}"
                editable_features.append({
                    "id": f"civilization:settlement:{place_id}",
                    "domain": "civilization",
                    "type": "settlement",
                    "name": str(city_names.get(place_id)
                                or settlement.get("name") or place_id),
                    "detail": (f"{tier} · "
                               f"{settlement.get('kind') or 'settlement'}"),
                    "anchor": anchor,
                    "actions": _feature_actions("settlement"),
                    "role": place_id,
                    "name_entity_id": f"cities:{place_id}",
                })
                settlement_at_cell = {
                    "id": place_id,
                    "name": str(city_names.get(place_id)
                                or settlement.get("name") or place_id),
                    "tier": tier,
                    "name_entity_id": f"cities:{place_id}",
                }
        try:
            from .feature_routes import route_ends, route_name, routes_at_cell
            routes = (scope.routes_at(row, col, shape) if scope is not None
                      else routes_at_cell(world_dir, row, col, shape))
            for route in routes:
                editable_features.append({
                    "id": route["id"],
                    "domain": "settlement",
                    "type": route["kind"],
                    "name": route_name(world_dir, route, summary=summary),
                    "detail": ("Generated least-cost land route"
                               if route["kind"] == "road"
                               else "Generated least-cost shipping lane"),
                    "anchor": anchor,
                    "actions": _feature_actions("route"),
                    "roles": route["roles"],
                    "ends": route_ends(route, shape),
                })
        except (FileNotFoundError, OSError, KeyError, TypeError, ValueError):
            # Route sources are optional in worlds saved before deferred atlas.
            pass
        if realm_id >= 0 and land:
            realm_name = str(realm_names.get(realm_key)
                             or f"Realm {realm_id + 1}")
            editable_features.append({
                "id": f"settlement:realm:{realm_id}:{row}-{col}",
                "domain": "settlement",
                "type": "realm",
                "name": realm_name,
                "detail": "Connected generated realm territory",
                "anchor": anchor,
                "actions": _feature_actions("realm"),
                "name_entity_id": f"realms:{realm_key}",
            })
        if fantasy_id > 0:
            try:
                from .feature_fantasy import fantasy_reference
                fantasy = fantasy_reference(world_dir, fantasy_id)
            except (FileNotFoundError, OSError, KeyError, TypeError, ValueError):
                fantasy = {}
            fantasy_name = str(
                fantasy.get("name") or f"Magical region {fantasy_id}")
            class_name = str(
                fantasy.get("class_name") or "Generated magical region")
            editable_features.append({
                "id": (
                    f"fantasy:magical_region:{fantasy_id}:{row}-{col}"),
                "domain": "fantasy",
                "type": "magical_region",
                "name": fantasy_name,
                "detail": class_name,
                "anchor": anchor,
                "actions": _feature_actions("magical_region"),
            })
        if bool(_cell(data, "is_river", row, col, shape, False)):
            river_key = str(basin_id) if basin_id > 0 else f"{row}-{col}"
            editable_features.append({
                "id": f"hydrology:river:{river_key}",
                "domain": "hydrology",
                "type": "river",
                "name": "River network",
                "detail": (f"Drainage basin #{basin_id}"
                           if basin_id > 0 else "Saved river channel"),
                "anchor": anchor,
                "actions": _feature_actions("river"),
            })
        if lake_id >= 0:
            editable_features.append({
                "id": f"hydrology:lake:{lake_id}",
                "domain": "hydrology",
                "type": "lake",
                "name": "Lake" if not bool(_cell(
                    data, "salt_pan", row, col, shape, False)) else "Salt pan",
                "detail": LAKE_REGIME_NAMES.get(lake_regime_id, "standing water"),
                "anchor": anchor,
                "actions": _feature_actions("lake"),
            })
        if natural_region:
            natural_landform = str(
                natural_region.get("landform") or "region")
            natural_actions = _feature_actions(
                "relief_region" if natural_landform in {"mountains", "hills"}
                else "natural_region")
            editable_features.append({
                "id": f"terrain:region:{natural_region.get('id')}",
                "domain": "terrain",
                "type": natural_landform,
                "name": (natural_region.get("name")
                         or natural_region.get("label") or "Natural region"),
                "detail": natural_region.get("label") or "Natural region",
                "anchor": anchor,
                "actions": natural_actions,
            })
        if biome_id >= 0:
            editable_features.append({
                "id": f"ecology:biome:{biome_id}:{row}-{col}",
                "domain": "ecology",
                "type": "biome",
                "name": biome_name,
                "detail": "Connected biome patch at this location",
                "anchor": anchor,
                "actions": _feature_actions(
                    "land_biome" if land and lake_id < 0
                    else "classification"),
            })
        landmass_km2 = (natural_region.get("landmass_km2")
                        if natural_region else None)
        try:
            landmass_km2 = float(landmass_km2)
        except (TypeError, ValueError):
            landmass_km2 = None
        is_island = bool(
            land and landmass_km2 is not None
            and landmass_km2 < 2.0e6)
        editable_features.append({
            "id": f"terrain:surface:{row}-{col}",
            "domain": "terrain",
            "type": "island" if is_island else ("land" if land else "water"),
            "name": "Island" if is_island else (
                "Land surface" if land else "Sea floor"),
            "detail": ((f"{landmass_km2:,.0f} km² connected landmass"
                        if is_island else
                        f"{_round(_cell(data, 'elevation', row, col, shape), 0):,.0f} m elevation")),
            "anchor": anchor,
            "actions": _feature_actions("island" if is_island else "surface"),
        })

        result = {
            "schema_version": CELL_RESPONSE_SCHEMA_VERSION,
            "coordinates": {
                "latitude": _round(latitude, 4),
                "longitude": _round(longitude, 4),
                "row": row,
                "column": col,
                "cell_center_latitude": _round(center_lat, 4),
                "cell_center_longitude": _round(center_lon, 4),
                "grid_width": width,
                "grid_height": height,
            },
            "surface": {
                "kind": "water" if water_body else "land",
                "water_body": water_body,
                "elevation_m": _round(_cell(data, "elevation", row, col, shape), 1),
                "continental_crust": bool(_cell(
                    data, "continental_crust", row, col, shape, False)),
                "plate_id": plate_id if plate_id >= 0 else None,
                "boundary": {
                    "code": boundary_code,
                    "name": boundary_name,
                    "intensity": _round(_cell(
                        data, "boundary_intensity", row, col, shape), 3),
                },
                "crust_age_myr": _round(_cell(
                    data, "geologic_crust_age_myr", row, col, shape), 1),
                "crust_thickness_km": _round(_cell(
                    data, "geologic_crust_thickness_km", row, col, shape), 1),
            },
            "natural_region": natural_region,
            "domestication": domestication,
            "climate": {
                "koppen": koppen,
                "sea_ice": sea_ice,
                "marine_zone": marine_zone,
                "temperature_annual_c": _round(_cell(
                    data, "temp_annual", row, col, shape), 1),
                "temperature_warmest_c": _round(_cell(
                    data, "temp_warmest", row, col, shape), 1),
                "temperature_coldest_c": _round(_cell(
                    data, "temp_coldest", row, col, shape), 1),
                "precipitation_annual_mm": _round(_cell(
                    data, "precip_annual", row, col, shape), 0),
                "precipitation_ocean_source_mm": _round(_cell(
                    data, "precip_ocean_source_mm", row, col, shape), 0),
                "precipitation_recycled_source_mm": _round(_cell(
                    data, "precip_recycled_source_mm", row, col, shape), 0),
                "precipitation_unresolved_source_mm": _round(_cell(
                    data, "precip_unresolved_source_mm", row, col, shape), 0),
                "moisture_unresolved_fraction": _round(_cell(
                    data, "moisture_unresolved_fraction", row, col, shape), 3),
                "ice_fraction": _round(_cell(
                    data, "ice_fraction", row, col, shape), 3),
                "wind_east": _round(wind_u, 2),
                "wind_north": _round(wind_v, 2),
                "wind_speed": _round(math.hypot(wind_u, wind_v), 2)
                    if wind_u is not None and wind_v is not None else None,
                "current_east": _round(current_u, 2),
                "current_north": _round(current_v, 2),
                "current_speed": _round(math.hypot(current_u, current_v), 2)
                    if current_u is not None and current_v is not None else None,
                "sst_anomaly_c": _round(_cell(
                    data, "sst_anomaly", row, col, shape), 2),
            },
            "hydrology": {
                "aquifer": aquifer,
                "aquifer_id": aquifer_id if aquifer_id >= 0 else None,
                "depth_to_water_m": _round(_cell(
                    data, "depth_to_water_m", row, col, shape), 1),
                "aquifer_thickness_m": _round(_cell(
                    data, "aquifer_thickness_m", row, col, shape), 1),
                "drainage_km2": _round(_cell(
                    data, "drainage_km2", row, col, shape), 1),
                "drainage_basin_id": basin_id if basin_id > 0 else None,
                "depression_id": depression_id if depression_id >= 0 else None,
                "river": bool(_cell(data, "is_river", row, col, shape, False)),
                "river_regime_id": (
                    channel_regime_id if channel_regime_id > 0 else None),
                "river_regime": CHANNEL_REGIME_NAMES.get(
                    channel_regime_id, "none"),
                "stream_order": _cell(
                    data, "stream_order", row, col, shape),
                "channel_morphology_id": (
                    morphology_id if morphology_id > 0 else None),
                "channel_morphology": CHANNEL_MORPHOLOGY_NAMES.get(
                    morphology_id, "none"),
                "mean_discharge_m3s": _round(_cell(
                    data, "discharge_mean_m3s", row, col, shape), 3),
                "minimum_discharge_m3s": _round(_cell(
                    data, "discharge_min_m3s", row, col, shape), 3),
                "peak_discharge_m3s": _round(_cell(
                    data, "discharge_peak_m3s", row, col, shape), 3),
                "seasonal_discharge_m3s": {
                    season: _round(_cell(
                        data, f"discharge_{season}_m3s", row, col, shape), 3)
                    for season in ("midwinter", "spring", "midsummer", "autumn")
                },
                "permanence_index": _round(_cell(
                    data, "permanence_index", row, col, shape), 3),
                "bankfull_width_m": _round(_cell(
                    data, "channel_width_m", row, col, shape), 2),
                "bankfull_depth_m": _round(_cell(
                    data, "channel_depth_m", row, col, shape), 2),
                "floodplain_width_km": _round(_cell(
                    data, "floodplain_width_km", row, col, shape), 2),
                "lake": lake,
                "salt_pan": bool(_cell(data, "salt_pan", row, col, shape, False)),
                "lake_id": lake_id if lake_id >= 0 else None,
                "lake_regime_id": (
                    lake_regime_id if lake_regime_id > 0 else None),
                "lake_regime": LAKE_REGIME_NAMES.get(lake_regime_id, "none"),
                "lake_depth_m": _round(_cell(
                    data, "lake_depth_m", row, col, shape), 2),
                "lake_outlet": bool(_cell(
                    data, "lake_outlet", row, col, shape, False)),
                "runoff_annual_mm": _round(_cell(
                    data, "runoff_annual_mm", row, col, shape), 1),
                "seasonal_runoff_mm": {
                    season: _round(_cell(
                        data, f"runoff_{season}_mm", row, col, shape), 1)
                    for season in ("midwinter", "spring", "midsummer", "autumn")
                },
                "snowpack_mm": _round(_cell(
                    data, "snowpack_mm", row, col, shape), 1),
                "snowmelt_fraction": _round(_cell(
                    data, "snowmelt_fraction", row, col, shape), 3),
                "groundwater_storage_mm": _round(_cell(
                    data, "groundwater_storage_mm", row, col, shape), 1),
                "substrate_permeability": _round(_cell(
                    data, "substrate_permeability", row, col, shape), 3),
                "permafrost_fraction": _round(_cell(
                    data, "permafrost_fraction", row, col, shape), 3),
                "tidal_scope": tidal_scope,
                "tidal_range_m": _round(_cell(
                    data, "tidal_range_m", row, col, shape), 2),
                "coastal_tidal_range_m": _round(_cell(
                    data, "coastal_tidal_range_m", row, col, shape), 2),
                "intertidal_fraction": _round(_cell(
                    data, "intertidal_fraction", row, col, shape), 3),
            },
            "surface_geology": {
                "bedrock_id": bedrock_id if bedrock_id >= 0 else None,
                "bedrock": (BEDROCK_NAMES[bedrock_id]
                            if 0 <= bedrock_id < len(BEDROCK_NAMES) else None),
                "soil_id": soil_id if soil_id >= 0 else None,
                "soil": (SOIL_NAMES[soil_id]
                         if 0 <= soil_id < len(SOIL_NAMES) else None),
                "soil_depth_m": _round(_cell(
                    data, "soil_depth_m", row, col, shape), 2),
                "fertility": _round(_cell(
                    data, "soil_fertility", row, col, shape), 3),
                "rockiness": _round(_cell(
                    data, "soil_rockiness", row, col, shape), 3),
                "drainage": _round(_cell(
                    data, "soil_drainage", row, col, shape), 3),
                "organic_carbon": _round(_cell(
                    data, "soil_organic_carbon", row, col, shape), 3),
                "surface_crust_age_myr": _round(_cell(
                    data, "surface_crust_age_myr", row, col, shape), 1),
                "flood_basalt_intensity": _round(_cell(
                    data, "igneous_province_intensity", row, col, shape), 3),
            },
            "glacial_history": {
                "legacy_intensity": _round(_cell(
                    data, "glacial_intensity", row, col, shape), 3),
                "maximum_ice_thickness_m": _round(_cell(
                    data, "glacial_maximum_ice_thickness_m", row, col, shape), 1),
                "ice_flux": _round(_cell(
                    data, "glacial_ice_flux", row, col, shape), 3),
                "erosion_m": _round(_cell(
                    data, "glacial_erosion_m", row, col, shape), 1),
                "deposition_m": _round(_cell(
                    data, "glacial_deposition_m", row, col, shape), 1),
                "lake_potential": _round(_cell(
                    data, "glacial_lake_potential", row, col, shape), 3),
                "subgrid_lakes_per_10000_km2": _round(_cell(
                    data, "glacial_lake_density_per_10000_km2", row, col, shape), 1),
            },
            "geological_resources": {
                "primary_id": resource_id if resource_id >= 0 else None,
                "primary": (RESOURCE_NAMES[resource_id]
                            if 0 <= resource_id < len(RESOURCE_NAMES) else None),
                "prospectivity": _round(_cell(
                    data, "resource_prospectivity", row, col, shape), 3),
                "deposit_family_count": _cell(
                    data, "resource_diversity", row, col, shape),
                "development_potential": _round(_cell(
                    data, "resource_development_potential", row, col, shape), 3),
                "potentials": {
                    "hydrocarbons": _round(_cell(
                        data, "resource_hydrocarbons", row, col, shape), 3),
                    "coal": _round(_cell(
                        data, "resource_coal", row, col, shape), 3),
                    "iron": _round(_cell(
                        data, "resource_iron", row, col, shape), 3),
                    "banded_iron": _round(_cell(
                        data, "resource_banded_iron", row, col, shape), 3),
                    "copper": _round(_cell(
                        data, "resource_copper", row, col, shape), 3),
                    "precious_metals": _round(_cell(
                        data, "resource_precious", row, col, shape), 3),
                    "evaporites": _round(_cell(
                        data, "resource_evaporites", row, col, shape), 3),
                    "strategic_minerals": _round(_cell(
                        data, "resource_strategic", row, col, shape), 3),
                    "geothermal": _round(_cell(
                        data, "resource_geothermal", row, col, shape), 3),
                },
                "interpretation": "prospectivity, not proven reserves",
            },
            "ecology": {
                "biome_id": biome_id if biome_id >= 0 else None,
                "biome": biome_name,
                "canopy_fraction": _round(_cell(data, "canopy", row, col, shape), 3),
                "aridity_index": _round(_cell(data, "aridity", row, col, shape), 3),
            },
            "civilization": {
                "settlement_suitability": _round(_cell(
                    data, "suitability", row, col, shape), 3),
                "realm_id": realm_id if realm_id >= 0 else None,
                "realm": realm_names.get(realm_key) if realm_key else None,
                "realm_entity_id": (
                    f"realms:{realm_key}" if realm_key else None),
                "settlement": settlement_at_cell,
            },
            "fantasy": {
                "classification_id": fantasy_id if fantasy_id > 0 else None,
                "intensity": _round(_cell(
                    data, "fantasy_intensity", row, col, shape), 3),
            },
            "editable_features": editable_features,
        }
        # These arrays also describe the terrain under standing water. They
        # are not observations of soil or vegetation at the water surface.
        # Mask the query response only; preserve all canonical saved fields.
        if water_body:
            result["climate"]["koppen"] = None
            result["ecology"]["canopy_fraction"] = None
            for field in ("soil_id", "soil", "soil_depth_m", "fertility",
                          "rockiness", "drainage", "organic_carbon"):
                result["surface_geology"][field] = None
        if land:
            for field in ("sea_ice", "marine_zone", "current_east",
                          "current_north", "current_speed", "sst_anomaly_c"):
                result["climate"][field] = None
        if tidal_scope not in ("ocean", "coastal"):
            for field in ("tidal_range_m", "coastal_tidal_range_m",
                          "intertidal_fraction"):
                result["hydrology"][field] = None
        from .why_here import build_why_here
        result["why_here"] = build_why_here(result)
        return result
