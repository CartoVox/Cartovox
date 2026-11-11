"""Regression coverage for filterable dashboard scientific maps."""

from world import dynamic_map_controls, dynamic_map_paint

from io import BytesIO
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock
from unittest.mock import patch

import numpy as np
from PIL import Image

from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.resources import RESOURCE_KEYS


def _saved_world(world_dir):
    height, width = 12, 24
    shape = (height, width)
    land = np.zeros(shape, dtype=bool)
    land[:, 4:20] = True
    river = np.zeros(shape, dtype=bool)
    river[:, 11] = True
    lake = np.zeros(shape, dtype=bool)
    lake[5:7, 14:16] = True
    natural_regions = np.where(
        land, np.where(np.indices(shape)[1] < 12, 0, 1), -1).astype(np.int16)
    farming_potential = np.where(
        land, np.where(np.indices(shape)[1] < 12, 0.30, 0.70), 0.0
    ).astype(np.float32)
    farming_origin = np.where(
        land, np.where(np.indices(shape)[1] < 12, 0, 1), -1
    ).astype(np.int16)
    wild_crop_count = np.where(
        land, np.where(np.indices(shape)[1] < 12, 3, 5), 0
    ).astype(np.int16)
    aquifer_id = np.where(
        land, np.where(np.indices(shape)[1] < 12, 0, 1), -1
    ).astype(np.int16)
    depth_to_water = np.where(
        land, np.where(np.indices(shape)[1] < 12, 35.0, 180.0), 0.0
    ).astype(np.float32)
    aquifer_thickness = np.where(
        land, np.where(np.indices(shape)[1] < 12, 520.0, 240.0), 0.0
    ).astype(np.float32)
    columns = np.indices(shape)[1] / (width - 1)
    crust_age = np.where(
        land, 180.0 + columns * 2820.0, 0.0).astype(np.float32)
    igneous_intensity = np.zeros(shape, dtype=np.float32)
    igneous_intensity[2:6, 1:6] = 0.75
    igneous_intensity[7:11, 15:20] = 1.20
    temp_coldest = np.where(land, 4.0, 2.0).astype(np.float32)
    temp_coldest[:, 0] = -2.0
    ice_fraction = np.zeros(shape, dtype=np.float32)
    ice_fraction[:, 1] = 0.20
    ice_fraction[:, 2] = 0.70
    fields = {
        "elevation": np.where(land, 320.0, -1400.0).astype(np.float32),
        "land": land,
        "soil_id": np.where(np.indices(shape)[1] < 12, 1, 2).astype(np.int16),
        "soil_fertility": np.where(land, columns, 0.0).astype(np.float32),
        "soil_depth_m": np.where(land, 0.25 + columns * 3.5, 0.0).astype(np.float32),
        "soil_drainage": np.where(land, 1.0 - columns, 0.0).astype(np.float32),
        "soil_rockiness": np.where(land, columns ** 2, 0.0).astype(np.float32),
        "soil_organic_carbon": np.where(
            land, 0.08 + (1.0 - columns) * 0.62, 0.0).astype(np.float32),
        "surface_crust_age_myr": crust_age,
        "igneous_province_intensity": igneous_intensity,
        "bedrock_id": np.where(np.indices(shape)[1] < 12, 1, 4).astype(np.int16),
        "biome_id": np.where(land, 12, 0).astype(np.int16),
        "realm": np.where(
            land, np.where(np.indices(shape)[1] < 12, 0, 1), -1
        ).astype(np.int16),
        "precip_annual": np.where(land, 800.0, 0.0).astype(np.float32),
        "temp_annual": np.where(land, 18.0, 8.0).astype(np.float32),
        "temp_coldest": temp_coldest,
        "temp_warmest": np.where(land, 28.0, 14.0).astype(np.float32),
        "aridity": np.where(land, 1.2, 0.0).astype(np.float32),
        "runoff_annual_mm": np.where(
            land, 180.0 + columns * 720.0, 0.0).astype(np.float32),
        "groundwater_storage_mm": np.where(
            land, 150.0 + (1.0 - columns) * 1100.0, 0.0).astype(np.float32),
        "suitability": np.where(land, columns, 0.0).astype(np.float32),
        "wind_u": np.where(land, 0.0, 8.0).astype(np.float32),
        "wind_v": np.zeros(shape, dtype=np.float32),
        "current_u": np.where(land, 0.0, 0.30).astype(np.float32),
        "current_v": np.zeros(shape, dtype=np.float32),
        "resource_prospectivity": np.where(
            land, 0.25 + columns * 0.70, 0.0).astype(np.float32),
        "resource_primary_id": np.where(
            land, np.where(np.indices(shape)[1] < 12, 1, 2), 0
        ).astype(np.int16),
        "ice_fraction": ice_fraction,
        "is_river": river,
        "drainage_km2": np.where(river, 8000.0, 1.0).astype(np.float32),
        "lake": lake,
        "channel_regime_id": np.where(river, 1, 0).astype(np.int8),
        "stream_order": np.where(river, np.maximum(
            1, np.indices(shape)[0] // 4), 0).astype(np.int16),
        "floodplain_width_km": np.where(
            river, 4.0 + np.indices(shape)[0] * 1.5, 0.0).astype(np.float32),
        "discharge_peak_m3s": np.where(
            river, 700.0 + np.indices(shape)[0] * 320.0, 0.0).astype(np.float32),
        "lake_regime_id": np.where(lake, 1, 0).astype(np.int8),
        "drainage_basin_id": np.where(
            land, np.where(np.indices(shape)[1] < 12, 1, 2), 0).astype(np.int32),
        "physiographic_region": natural_regions,
        "farming_potential": farming_potential,
        "farming_origin": farming_origin,
        "wild_crop_count": wild_crop_count,
        "aquifer_id": aquifer_id,
        "depth_to_water_m": depth_to_water,
        "aquifer_thickness_m": aquifer_thickness,
    }
    seasonal_shape = (height // 2, width // 2)
    for season, temperature in (
            ("midwinter", 5.0), ("spring", 15.0),
            ("midsummer", 25.0), ("autumn", 15.0)):
        fields[f"season_{season}_temperature"] = np.full(
            seasonal_shape, temperature, dtype=np.float16)
        fields[f"season_{season}_precip_raw"] = np.ones(
            seasonal_shape, dtype=np.float16)
        fields[f"season_{season}_wind_u"] = np.full(
            seasonal_shape, 8.0 if season != "midwinter" else -6.0,
            dtype=np.float16)
        fields[f"season_{season}_wind_v"] = np.zeros(
            seasonal_shape, dtype=np.float16)
    for season, runoff in (
            ("midwinter", 35.0), ("spring", 180.0),
            ("midsummer", 90.0), ("autumn", 65.0)):
        fields[f"runoff_{season}_mm"] = np.where(
            land, runoff * (0.5 + columns), 0.0).astype(np.float32)
    for key in RESOURCE_KEYS:
        fields[f"resource_{key}"] = np.zeros(shape, dtype=np.float32)
    fields["resource_iron"][:, 4:12] = 0.84
    fields["resource_geothermal"][:, 12:20] = 0.88
    np.savez_compressed(os.path.join(world_dir, "world_data.npz"), **fields)
    with open(os.path.join(world_dir, "world_summary.json"), "w",
              encoding="utf-8") as handle:
        json.dump({
            "names": {
                "realms": {"C1": "The Ember Crown", "C2": "The Azure League"},
                "cities": {"C1": "Westhaven", "s1": "Eastbay"},
            },
            "cradles": [{
                "row": 6, "col": 4, "lat": -7.5, "lon": -112.5,
                "port": True, "coast_distance_km": 0,
            }],
            "secondary_centres": [{
                "row": 6, "col": 19, "lat": -7.5, "lon": 112.5,
                "port": True, "coast_distance_km": 0,
            }],
            "towns": [],
        }, handle)
    with open(os.path.join(world_dir, "world_features.geojson"), "w",
              encoding="utf-8") as handle:
        json.dump({"features": [{
            "geometry": {"type": "LineString",
                         "coordinates": [[-75, -7.5], [75, -7.5]]},
            "properties": {"id": "road_1", "type": "Road"},
        }]}, handle)
    with open(os.path.join(world_dir, "overrides.json"), "w",
              encoding="utf-8") as handle:
        json.dump({
            "custom_pois": [{
                "name": "River Gate", "lat": -7.5, "lon": 67.5,
            }],
            "feature_removals": [{
                "id": "edit_realm_expand_01", "enabled": True,
                "domain": "settlement", "feature_type": "realm",
                "action": "expand", "lat": -7.5, "lon": 7.5,
            }],
        }, handle)
    with open(os.path.join(world_dir, "physiography.json"), "w",
              encoding="utf-8") as handle:
        json.dump({
            "schema_version": 1,
            "minimum_region_km2": 1.0,
            "regions": [
                {
                    "id": "phys_0000", "name": "Green March",
                    "label": "temperate plain", "landform": "plain",
                    "character": "temperate", "area_km2": 1000.0,
                    "relief_m": 90.0,
                    "centroid": {"latitude_deg": -7.5,
                                 "longitude_deg": -52.5},
                    "row_span": [0, 11],
                },
                {
                    "id": "phys_0001", "name": "Ash Barrens",
                    "label": "arid mountains", "landform": "mountains",
                    "character": "arid", "area_km2": 900.0,
                    "relief_m": 1200.0,
                    "centroid": {"latitude_deg": -7.5,
                                 "longitude_deg": 67.5},
                    "row_span": [0, 11],
                },
            ],
        }, handle)
    with open(os.path.join(world_dir, "domestication.json"), "w",
              encoding="utf-8") as handle:
        json.dump({
            "schema_version": 1,
            "crops": [
                {"id": "winter_cereal", "name": "Winter cereal",
                 "role": "staple"},
                {"id": "pulse", "name": "Pulse", "role": "protein"},
            ],
            "centres": [
                {
                    "id": "cradle_00", "row": 6, "column": 8,
                    "latitude_deg": -7.5, "longitude_deg": -52.5,
                    "founder_crops": ["winter_cereal", "pulse"],
                    "roles": ["protein", "staple"],
                    "package_strength": 0.3, "habitat_mosaic": 0.8,
                },
                {
                    "id": "cradle_01", "row": 6, "column": 16,
                    "latitude_deg": -7.5, "longitude_deg": 67.5,
                    "founder_crops": ["winter_cereal", "pulse"],
                    "roles": ["protein", "staple"],
                    "package_strength": 0.7, "habitat_mosaic": 0.9,
                },
            ],
        }, handle)
    with open(os.path.join(world_dir, "aquifers.json"), "w",
              encoding="utf-8") as handle:
        json.dump({
            "schema_version": 1,
            "minimum_aquifer_km2": 1.0,
            "aquifers": [
                {
                    "id": "aq_0000", "area_km2": 1200.0,
                    "centroid": {"latitude_deg": -7.5,
                                 "longitude_deg": -120.0},
                    "renewable": True,
                    "supports_arid_settlement": True,
                    "stored_water_km3": 45.0,
                    "estimated_well_yield_m3_day": 380.0,
                },
                {
                    "id": "aq_0001", "area_km2": 900.0,
                    "centroid": {"latitude_deg": -7.5,
                                 "longitude_deg": 60.0},
                    "renewable": False,
                    "supports_arid_settlement": False,
                    "stored_water_km3": 30.0,
                    "estimated_well_yield_m3_day": 210.0,
                },
            ],
        }, handle)


def _image(body):
    return np.asarray(Image.open(BytesIO(body)).convert("RGB"))


class DynamicMapTests(unittest.TestCase):
    def test_specs_expose_named_categories_and_overlay_controls(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            bedrock = dynamic_map_spec(world_dir, "bedrock")
            realms = dynamic_map_spec(world_dir, "realms")
            resources = dynamic_map_spec(world_dir, "resources")
            regimes = dynamic_map_spec(world_dir, "river_regimes")
            orders = dynamic_map_spec(world_dir, "stream_order")
            lakes = dynamic_map_spec(world_dir, "lake_regimes")
            basins = dynamic_map_spec(world_dir, "drainage_basins")
            natural = dynamic_map_spec(world_dir, "natural_regions")
            domestication = dynamic_map_spec(world_dir, "domestication")
            koppen = dynamic_map_spec(world_dir, "koppen")
            sea_ice = dynamic_map_spec(world_dir, "sea_ice")
            groundwater = dynamic_map_spec(world_dir, "groundwater")
            soil_properties = dynamic_map_spec(world_dir, "soil_properties")
            crust_history = dynamic_map_spec(world_dir, "crust_history")
            water_security = dynamic_map_spec(world_dir, "water_security")
            agriculture = dynamic_map_spec(
                world_dir, "agricultural_calendar")
            floodplain = dynamic_map_spec(
                world_dir, "floodplain_exposure")
            maritime = dynamic_map_spec(
                world_dir, "maritime_accessibility")
            border_trade = dynamic_map_spec(world_dir, "border_trade")

            self.assertIn("rivers", {
                row["key"] for row in bedrock["overlays"]
            })
            self.assertIn("The Ember Crown", {
                row["label"] for row in realms["categories"]
            })
            colours = {row["key"]: row["color"]
                       for row in resources["categories"]}
            self.assertNotEqual(colours["iron"], colours["geothermal"])
            self.assertEqual(
                {row["key"] for row in regimes["categories"]},
                {"perennial", "seasonal", "ephemeral"})
            self.assertTrue(orders["categories"])
            self.assertTrue(lakes["categories"])
            self.assertEqual(len(basins["categories"]), 2)
            self.assertEqual(
                {row["key"] for row in natural["categories"]},
                {"temperate_plain", "arid_mountains"})
            self.assertIn("labels", {
                row["key"] for row in natural["overlays"]
            })
            self.assertEqual(
                {row["key"] for row in domestication["categories"]},
                {"very_low", "low", "moderate", "high", "very_high"})
            self.assertTrue({"spread", "wild_crops", "cradles"}.issubset({
                row["key"] for row in domestication["overlays"]
            }))
            self.assertEqual(
                {row["key"] for row in koppen["categories"]}, {"Cfa"})
            self.assertEqual(
                {row["key"] for row in sea_ice["categories"]},
                {"winter_fringe", "annual_partial", "annual_heavy"})
            self.assertEqual(
                {row["key"] for row in groundwater["categories"]},
                {"renewable", "fossil"})
            self.assertTrue({"arid_support", "labels"}.issubset({
                row["key"] for row in groundwater["overlays"]
            }))
            self.assertFalse({
                row["key"]: row for row in groundwater["overlays"]
            }["rivers"]["default"])
            self.assertEqual(soil_properties["mode"], "variants")
            self.assertEqual(
                [row["key"] for row in soil_properties["variants"]],
                ["fertility", "depth", "drainage", "rockiness",
                 "organic_carbon"])
            self.assertTrue(soil_properties["variants"][0]["default"])
            self.assertEqual(soil_properties["categories"], [])
            self.assertEqual(soil_properties["overlays"], [])
            self.assertEqual(crust_history["mode"], "variants")
            self.assertEqual(
                [row["key"] for row in crust_history["variants"]],
                ["crust_age", "igneous_provinces"])
            self.assertEqual(crust_history["variants"][0]["maximum"], 4000.0)
            self.assertEqual(crust_history["variants"][1]["maximum"], 2.0)
            self.assertEqual(water_security["mode"], "variants")
            self.assertEqual(
                [row["key"] for row in water_security["variants"]],
                ["security", "drought_exposure", "dry_runoff",
                 "surface_access", "groundwater", "seasonality", "aridity",
                 "settlement_pressure"])
            self.assertEqual(
                water_security["derived_recipe"]["classification"],
                "deterministic authoring proxy")
            self.assertIn(
                "not literal water reserves",
                water_security["derived_recipe"]["limitations"][0])
            self.assertEqual(agriculture["mode"], "variants")
            self.assertEqual(
                [row["key"] for row in agriculture["variants"]],
                ["windows", "midwinter", "spring", "midsummer", "autumn",
                 "cold_limit", "heat_limit", "moisture_limit",
                 "soil_terrain_limit", "domestication", "irrigation"])
            self.assertEqual(
                agriculture["derived_recipe"]["provenance"][
                    "temporal_resolution"],
                "four named seasonal samples per local year")
            self.assertEqual(
                [row["key"] for row in floodplain["variants"]],
                ["exposure", "hazard", "floodplain_width", "peak_discharge",
                 "local_relief", "runoff_seasonality", "water_distance",
                 "asset_distance"])
            self.assertEqual(
                [row["key"] for row in maritime["variants"]],
                ["catchment", "travel_days", "wind", "current", "sea_ice",
                 "shelf", "port_connection", "opportunity"])
            self.assertEqual(
                [row["key"] for row in maritime["parameters"]],
                ["origin", "season", "direction", "palette"])
            self.assertEqual(
                {row["key"] for row in maritime["parameters"][0]["options"]},
                {"C1", "s1"})
            self.assertIn(
                "separately", maritime["derived_recipe"]["limitations"][1])
            self.assertEqual(
                [row["key"] for row in border_trade["variants"]],
                ["border_friction", "trade_dependence", "trade_opportunity",
                 "travel_days", "border_crossings", "connectivity",
                 "resource_complementarity", "terrain_barrier",
                 "climate_barrier", "authored_state"])
            self.assertIn(
                "not a prediction of conflict",
                border_trade["derived_recipe"]["limitations"][0])
            self.assertIn(
                "not an engineering flood-frequency model",
                floodplain["derived_recipe"]["limitations"][0])
            river_overlay = {
                row["key"]: row for row in regimes["overlays"]
            }["rivers"]
            self.assertFalse(river_overlay["default"])

    def test_koppen_filter_renders_computed_codes_at_requested_density(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            visible = _image(render_dynamic_map(
                world_dir, "koppen", ["Cfa"], rivers=False, lakes=False,
                scale=2))
            hidden = _image(render_dynamic_map(
                world_dir, "koppen", [], rivers=False, lakes=False,
                scale=2))
            self.assertEqual(visible.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(visible, hidden))

    def test_sea_ice_filter_renders_native_classes_at_requested_density(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            visible = _image(render_dynamic_map(
                world_dir, "sea_ice", ["annual_heavy"],
                rivers=False, lakes=False, scale=2))
            hidden = _image(render_dynamic_map(
                world_dir, "sea_ice", [], rivers=False, lakes=False,
                scale=2))
            self.assertEqual(visible.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(visible, hidden))

    def test_groundwater_renders_status_depth_thickness_and_story_outline(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            renewable = _image(render_dynamic_map(
                world_dir, "groundwater", ["renewable"], rivers=False,
                lakes=False, labels=False, arid_support=False, scale=2))
            fossil = _image(render_dynamic_map(
                world_dir, "groundwater", ["fossil"], rivers=False,
                lakes=False, labels=False, arid_support=False, scale=2))
            outlined = _image(render_dynamic_map(
                world_dir, "groundwater", ["renewable"], rivers=False,
                lakes=False, labels=False, arid_support=True, scale=2))
            labelled = _image(render_dynamic_map(
                world_dir, "groundwater", ["renewable", "fossil"],
                rivers=False, lakes=False, labels=True,
                arid_support=False, scale=2))
            plain = _image(render_dynamic_map(
                world_dir, "groundwater", ["renewable", "fossil"],
                rivers=False, lakes=False, labels=False,
                arid_support=False, scale=2))
            self.assertEqual(renewable.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(renewable, fossil))
            self.assertFalse(np.array_equal(renewable, outlined))
            self.assertFalse(np.array_equal(labelled, plain))

    def test_soil_properties_render_distinct_fixed_range_fields(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            fertility = _image(render_dynamic_map(
                world_dir, "soil_properties", variant="fertility", scale=2))
            depth = _image(render_dynamic_map(
                world_dir, "soil_properties", variant="depth", scale=2))
            carbon = _image(render_dynamic_map(
                world_dir, "soil_properties", variant="organic_carbon",
                scale=2))

            self.assertEqual(fertility.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(fertility, depth))
            self.assertFalse(np.array_equal(fertility, carbon))
            with self.assertRaisesRegex(ValueError, "map property"):
                render_dynamic_map(
                    world_dir, "soil_properties", variant="salinity")

    def test_crust_history_separates_land_age_from_translucent_provinces(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            age = _image(render_dynamic_map(
                world_dir, "crust_history", variant="crust_age", scale=2))
            provinces = _image(render_dynamic_map(
                world_dir, "crust_history", variant="igneous_provinces",
                scale=2))

            self.assertEqual(age.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(age, provinces))
            # The synthetic province crosses the coastline, so its marine
            # plume-head footprint remains visible rather than being land-masked.
            self.assertFalse(np.array_equal(
                provinces[6, 4], provinces[6, 44]))

    def test_water_security_exposes_composite_and_measured_components(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            security = _image(render_dynamic_map(
                world_dir, "water_security", variant="security", scale=2))
            drought = _image(render_dynamic_map(
                world_dir, "water_security", variant="drought_exposure",
                scale=2))
            groundwater = _image(render_dynamic_map(
                world_dir, "water_security", variant="groundwater", scale=2))
            seasonality = _image(render_dynamic_map(
                world_dir, "water_security", variant="seasonality", scale=2))
            self.assertEqual(security.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(security, drought))
            self.assertFalse(np.array_equal(groundwater, seasonality))
            with self.assertRaisesRegex(ValueError, "map property"):
                render_dynamic_map(
                    world_dir, "water_security", variant="literal_reserves")

    def test_agricultural_calendar_separates_windows_seasons_and_limits(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            windows = _image(render_dynamic_map(
                world_dir, "agricultural_calendar", variant="windows",
                scale=2))
            midwinter = _image(render_dynamic_map(
                world_dir, "agricultural_calendar", variant="midwinter",
                scale=2))
            midsummer = _image(render_dynamic_map(
                world_dir, "agricultural_calendar", variant="midsummer",
                scale=2))
            moisture = _image(render_dynamic_map(
                world_dir, "agricultural_calendar", variant="moisture_limit",
                scale=2))
            soil = _image(render_dynamic_map(
                world_dir, "agricultural_calendar",
                variant="soil_terrain_limit", scale=2))
            self.assertEqual(windows.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(midwinter, midsummer))
            self.assertFalse(np.array_equal(moisture, soil))
            with self.assertRaisesRegex(ValueError, "map property"):
                render_dynamic_map(
                    world_dir, "agricultural_calendar", variant="monthly")

    def test_floodplain_exposure_separates_hazard_assets_and_physical_fields(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            exposure = _image(render_dynamic_map(
                world_dir, "floodplain_exposure", variant="exposure",
                scale=2))
            hazard = _image(render_dynamic_map(
                world_dir, "floodplain_exposure", variant="hazard", scale=2))
            width = _image(render_dynamic_map(
                world_dir, "floodplain_exposure",
                variant="floodplain_width", scale=2))
            assets = _image(render_dynamic_map(
                world_dir, "floodplain_exposure",
                variant="asset_distance", scale=2))
            self.assertEqual(exposure.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(exposure, hazard))
            self.assertFalse(np.array_equal(width, assets))
            with self.assertRaisesRegex(ValueError, "map property"):
                render_dynamic_map(
                    world_dir, "floodplain_exposure",
                    variant="hundred_year_flood")

    def test_maritime_accessibility_exposes_direction_season_and_components(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            outbound = _image(render_dynamic_map(
                world_dir, "maritime_accessibility", variant="travel_days",
                origin="C1", season="spring", direction="outbound", scale=2))
            inbound = _image(render_dynamic_map(
                world_dir, "maritime_accessibility", variant="travel_days",
                origin="C1", season="spring", direction="inbound", scale=2))
            ice = _image(render_dynamic_map(
                world_dir, "maritime_accessibility", variant="sea_ice",
                origin="C1", season="midwinter", direction="outbound",
                scale=2))
            opportunity = _image(render_dynamic_map(
                world_dir, "maritime_accessibility", variant="opportunity",
                origin="s1", season="annual", direction="inbound", scale=2))
            self.assertEqual(outbound.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(outbound, inbound))
            self.assertFalse(np.array_equal(ice, opportunity))
            with self.assertRaisesRegex(ValueError, "origin must be one of"):
                render_dynamic_map(
                    world_dir, "maritime_accessibility", origin="missing")
            with self.assertRaisesRegex(ValueError, "season must be one of"):
                render_dynamic_map(
                    world_dir, "maritime_accessibility", season="monsoon")

    def test_border_trade_separates_friction_access_resources_and_authored_state(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            friction = _image(render_dynamic_map(
                world_dir, "border_trade", variant="border_friction", scale=2))
            access = _image(render_dynamic_map(
                world_dir, "border_trade", variant="travel_days", scale=2))
            resources = _image(render_dynamic_map(
                world_dir, "border_trade",
                variant="resource_complementarity", scale=2))
            authored = _image(render_dynamic_map(
                world_dir, "border_trade", variant="authored_state", scale=2))
            self.assertEqual(friction.shape[:2], (24, 48))
            self.assertFalse(np.array_equal(friction, access))
            self.assertFalse(np.array_equal(resources, authored))
            with self.assertRaisesRegex(ValueError, "map property"):
                render_dynamic_map(
                    world_dir, "border_trade", variant="conflict_prediction")

    def test_domestication_separates_potential_reach_crops_and_cradles(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            moderate = _image(render_dynamic_map(
                world_dir, "domestication", ["moderate"], rivers=False,
                lakes=False, spread=False, wild_crops=False, cradles=False,
                scale=2))
            very_high = _image(render_dynamic_map(
                world_dir, "domestication", ["very_high"], rivers=False,
                lakes=False, spread=False, wild_crops=False, cradles=False,
                scale=2))
            self.assertFalse(np.array_equal(
                moderate[:, 14], very_high[:, 14]))
            self.assertFalse(np.array_equal(
                moderate[:, 32], very_high[:, 32]))

            plain = render_dynamic_map(
                world_dir, "domestication", rivers=False, lakes=False,
                spread=False, wild_crops=False, cradles=False, scale=2)
            with_spread = render_dynamic_map(
                world_dir, "domestication", rivers=False, lakes=False,
                spread=True, wild_crops=False, cradles=False, scale=2)
            with_crops = render_dynamic_map(
                world_dir, "domestication", rivers=False, lakes=False,
                spread=False, wild_crops=True, cradles=False, scale=2)
            with_cradles = render_dynamic_map(
                world_dir, "domestication", rivers=False, lakes=False,
                spread=False, wild_crops=False, cradles=True, scale=2)
            self.assertNotEqual(plain, with_spread)
            self.assertNotEqual(plain, with_crops)
            self.assertNotEqual(plain, with_cradles)

    def test_natural_regions_filter_named_places_and_labels(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            plains = _image(render_dynamic_map(
                world_dir, "natural_regions", ["temperate_plain"],
                rivers=False, lakes=False, labels=False, scale=2))
            mountains = _image(render_dynamic_map(
                world_dir, "natural_regions", ["arid_mountains"],
                rivers=False, lakes=False, labels=False, scale=2))
            self.assertFalse(np.array_equal(plains[:, 14], mountains[:, 14]))
            self.assertFalse(np.array_equal(plains[:, 32], mountains[:, 32]))

            without_names = render_dynamic_map(
                world_dir, "natural_regions", rivers=False, lakes=False,
                labels=False, scale=3)
            with_names = render_dynamic_map(
                world_dir, "natural_regions", rivers=False, lakes=False,
                labels=True, scale=3)
            self.assertNotEqual(without_names, with_names)

    def test_natural_region_name_edit_invalidates_dynamic_cache(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            first = render_dynamic_map(
                world_dir, "natural_regions", rivers=False, lakes=False,
                labels=True, scale=3)
            report_path = os.path.join(world_dir, "physiography.json")
            stat = os.stat(report_path)
            with open(report_path, encoding="utf-8") as handle:
                report = json.load(handle)
            report["regions"][0]["name"] = "Verdant Reach"
            with open(report_path, "w", encoding="utf-8") as handle:
                json.dump(report, handle)
            os.utime(report_path, ns=(stat.st_atime_ns,
                                      stat.st_mtime_ns + 1_000_000))
            second = render_dynamic_map(
                world_dir, "natural_regions", rivers=False, lakes=False,
                labels=True, scale=3)
            self.assertNotEqual(first, second)

    def test_resource_filter_uses_overlapping_potential_fields(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            iron = _image(render_dynamic_map(
                world_dir, "resources", ["iron"], rivers=False, lakes=False))
            geothermal = _image(render_dynamic_map(
                world_dir, "resources", ["geothermal"],
                rivers=False, lakes=False))

            # Each single-resource render lights its own province and leaves
            # the other half in the same neutral context colour.
            self.assertFalse(np.array_equal(iron[6, 7], iron[6, 16]))
            self.assertFalse(np.array_equal(geothermal[6, 16], geothermal[6, 7]))
            self.assertFalse(np.array_equal(iron[6, 7], geothermal[6, 16]))

    def test_river_overlay_can_be_removed_without_changing_categories(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            with_rivers = _image(render_dynamic_map(
                world_dir, "soils", rivers=True, lakes=False))
            without_rivers = _image(render_dynamic_map(
                world_dir, "soils", rivers=False, lakes=False))

            self.assertFalse(np.array_equal(with_rivers[:, 11],
                                            without_rivers[:, 11]))
            self.assertTrue(np.array_equal(with_rivers[:, 8],
                                           without_rivers[:, 8]))

    def test_none_selection_and_invalid_classes_are_handled_explicitly(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            none = _image(render_dynamic_map(
                world_dir, "bedrock", [], rivers=False, lakes=False))
            shield = _image(render_dynamic_map(
                world_dir, "bedrock", ["ancient_shield"],
                rivers=False, lakes=False))
            self.assertFalse(np.array_equal(none, shield))
            with self.assertRaisesRegex(ValueError, "unknown map classes"):
                render_dynamic_map(world_dir, "bedrock", ["not_a_rock"])

    def test_studio_endpoint_returns_filtered_png(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            _saved_world(world_dir)
            handler = studio.StudioHandler.__new__(studio.StudioHandler)
            handler.command = "GET"
            handler.server = SimpleNamespace(atlas_window_key="")
            handler.path = (
                "/api/worlds/world_test/dynamic-map?view=resources"
                "&include=iron&rivers=0&lakes=0"
            )
            captured = {}
            handler._send_bytes = (
                lambda body, content_type, status=200, **headers: (
                    captured.update(body=body, content_type=content_type,
                                    status=status, **headers)
                )
            )
            handler._send_json = lambda data, status=200: (
                captured.update(data=data, status=status)
            )
            with patch("world.paths.worlds_root", lambda: Path(root)), patch.object(
                    studio.StudioHandler, "_trusted_host", return_value=True):
                handler.do_GET()

            self.assertEqual(captured["status"], 200)
            # A validator, so the dashboard's preload-then-swap costs one
            # render and one transfer rather than two of each.
            self.assertTrue(captured.get("etag"),
                            "a rendered map must carry an ETag")
            # Named by what the picture is drawn from (world/render_cache.py),
            # so it is known without hashing the picture.
            self.assertTrue(captured["etag"].startswith('"cv-'))
            self.assertEqual(captured["content_type"], "image/png")
            self.assertEqual(Image.open(BytesIO(captured["body"])).size,
                             (24, 12))

    def test_scaled_endpoint_preserves_biome_filters_and_context_overlays(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            _saved_world(world_dir)

            def request(query):
                handler = studio.StudioHandler.__new__(studio.StudioHandler)
                handler.command = "GET"
                handler.server = SimpleNamespace(atlas_window_key="")
                handler.path = (
                    "/api/worlds/world_test/scaled-map?view=biomes&scale=4&"
                    + query
                )
                captured = {}
                handler._send_bytes = (
                    lambda body, content_type, status=200, **headers: (
                        captured.update(body=body, content_type=content_type,
                                        status=status, **headers)
                    )
                )
                handler._send_json = lambda data, status=200: (
                    captured.update(data=data, status=status)
                )
                with patch("world.paths.worlds_root", lambda: Path(root)), patch.object(
                        studio.StudioHandler, "_trusted_host", return_value=True):
                    handler.do_GET()
                return captured

            with_rivers = request("rivers=1&lakes=1&graticule=0")
            without_rivers = request("rivers=0&lakes=1&graticule=0")
            without_lakes = request("rivers=0&lakes=0&graticule=0")

            self.assertEqual(with_rivers["status"], 200)
            self.assertEqual(without_rivers["status"], 200)
            self.assertEqual(without_lakes["status"], 200)
            self.assertEqual(
                Image.open(BytesIO(with_rivers["body"])).size, (96, 48))
            self.assertNotEqual(with_rivers["body"], without_rivers["body"])
            self.assertNotEqual(without_rivers["body"], without_lakes["body"])
            self.assertEqual(
                without_rivers["body"],
                render_dynamic_map(
                    world_dir, "biomes", rivers=False, lakes=True,
                    graticule=False, scale=4),
            )
            self.assertEqual(
                without_lakes["body"],
                render_dynamic_map(
                    world_dir, "biomes", rivers=False, lakes=False,
                    graticule=False, scale=4),
            )
            # Each choice of overlays is its own picture to a validator.
            self.assertEqual(len({with_rivers["etag"], without_rivers["etag"],
                                  without_lakes["etag"]}), 3)
            self.assertEqual(without_rivers["etag"],
                             request("rivers=0&lakes=1&graticule=0")["etag"])

    def test_scalar_and_categorical_views_rerender_at_requested_density(self):
        from world.upsample import render_scaled_source

        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            scalar = dynamic_map_spec(world_dir, "temperature")
            self.assertEqual(scalar["mode"], "scalar")
            self.assertEqual(scalar["categories"], [])

            temperature = render_scaled_source(world_dir, "temperature", 2)
            soils = render_scaled_source(world_dir, "soils", 3)
            fertility = render_scaled_source(
                world_dir, "soil_properties", 2, variant="fertility")
            depth = render_scaled_source(
                world_dir, "soil_properties", 2, variant="depth")
            with Image.open(temperature) as image:
                self.assertEqual(image.size, (48, 24))
            with Image.open(soils) as image:
                self.assertEqual(image.size, (72, 36))
            self.assertIn("--fertility@2x", fertility)
            self.assertIn("--depth@2x", depth)
            self.assertNotEqual(fertility, depth)

            # Scalar specs expose no context controls, so endpoint defaults
            # cannot silently add rivers or lakes to the clean field plate.
            with_defaults = render_dynamic_map(
                world_dir, "temperature", rivers=True, lakes=True)
            without_overlays = render_dynamic_map(
                world_dir, "temperature", rivers=False, lakes=False)
            self.assertEqual(with_defaults, without_overlays)

    def test_dynamic_categorical_resampling_never_invents_a_class(self):
        from world.dynamic_map_fields import _resampled_fields

        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            with np.load(os.path.join(world_dir, "world_data.npz"),
                         allow_pickle=False) as data:
                original = set(np.unique(data["soil_id"]).tolist())
                scaled = _resampled_fields(data, "soils", 4)
                result = set(np.unique(scaled["soil_id"]).tolist())
            self.assertEqual(result, original)
            self.assertEqual(scaled["soil_id"].shape, (48, 96))


if __name__ == "__main__":
    unittest.main()


def test_natural_regions_full_grid_passes_stay_constant_with_region_count():
    shape = (12, 24)
    regions = [{"landform": "plain", "character": "temperate"}] * 830
    passes = []
    for count in (3, 830):
        with mock.patch.object(dynamic_map_paint, "_read_physiography",
                               return_value={"regions": regions[:count]}), \
             mock.patch.object(dynamic_map_paint, "_physiography_key", return_value="plain"), \
             mock.patch.object(np, "where", wraps=np.where) as full_grid:
            image = dynamic_map_paint._paint_natural_regions(
                np.zeros(shape + (3,)), np.ones(shape), np.zeros(shape, np.int32),
                [{"key": "plain", "color": "#ff0000"}], {"plain"},
                np.ones(shape, bool), "/unused")
            passes.append(full_grid.call_count)
        assert np.all(image[..., 0] > 0)
        assert np.all(image[..., 1:] == 0)
    assert passes == [2, 2]


def test_natural_regions_colouring_is_unchanged_by_the_lookup_table():
    """The speed-up has to be invisible: same pixels, or it is not a fix."""
    rng = np.random.default_rng(7)
    shape = (24, 48)
    land = rng.random(shape) > 0.4
    region_ids = rng.integers(-1, 6, shape).astype(np.int32)
    shade = rng.random(shape)
    rgb = rng.random(shape + (3,)) * 255.0
    categories = [{"key": f"k{i}", "color": c} for i, c in enumerate(
        ("#ff0000", "#00ff00", "#0000ff", "#ffff00", "#00ffff", "#ff00ff"))]
    regions = [{"landform": "plain", "character": f"c{i % 6}"} for i in range(6)]

    def reference(selected):
        """The pre-change implementation, kept here as the oracle."""
        out = rgb.copy()
        colours = {row["key"]: np.asarray(
            dynamic_map_paint.ImageColor_getrgb(row["color"]), dtype=float)
            for row in categories if row["key"] in selected}
        for index in range(len(regions)):
            colour = colours.get(f"k{index}")
            if colour is None:
                continue
            mask = land & (region_ids == index)
            out = np.where(mask[..., None],
                           colour * (0.74 + 0.34 * shade[..., None]), out)
        return out

    with mock.patch.object(dynamic_map_paint, "_read_physiography",
                           return_value={"regions": regions}), \
         mock.patch.object(dynamic_map_paint, "_physiography_key",
                           side_effect=lambda region: "k" + region["character"][1:]):
        for selected in ({"k0", "k1", "k2", "k3", "k4", "k5"}, {"k2"}, set(),
                         {"k0", "k5"}):
            got = dynamic_map_paint._paint_natural_regions(
                rgb.copy(), shade, region_ids, categories, selected, land, "/x")
            want = reference(selected)
            # Boundaries are drawn after the fill and are untouched by this
            # change, so compare the fill directly.
            edge = np.zeros(shape, bool)
            valid = land & (region_ids >= 0)
            east = np.roll(region_ids, -1, axis=1)
            changed = (valid & np.roll(valid, -1, axis=1)) & (region_ids != east)
            edge |= changed | np.roll(changed, 1, axis=1)
            changed = valid[:-1] & valid[1:] & (region_ids[:-1] != region_ids[1:])
            edge[:-1] |= changed
            edge[1:] |= changed
            want[edge] *= 0.58
            assert np.array_equal(got, want), f"pixels changed for {selected}"


def test_out_of_range_region_ids_stay_unpainted():
    """A negative or stale id must land in the no-region bucket, not wrap."""
    shape = (4, 4)
    land = np.ones(shape, bool)
    region_ids = np.full(shape, -1, np.int32)
    region_ids[0, 0] = 0
    region_ids[1, 1] = 99          # beyond the region list
    rgb = np.zeros(shape + (3,))
    categories = [{"key": "k0", "color": "#ff0000"}]
    with mock.patch.object(dynamic_map_paint, "_read_physiography",
                           return_value={"regions": [{"c": "k0"}]}), \
         mock.patch.object(dynamic_map_paint, "_physiography_key",
                           return_value="k0"):
        out = dynamic_map_paint._paint_natural_regions(
            rgb.copy(), np.ones(shape), region_ids, categories, {"k0"},
            land, "/x")
    assert out[0, 0].max() > 0, "the real region should be painted"
    assert out[1, 1].max() == 0, "id 99 has no region and must stay unpainted"
    assert out[2, 2].max() == 0, "id -1 has no region and must stay unpainted"


class ReadingKeyTests(unittest.TestCase):
    """Every plate has to say what its colours mean.

    Continuous views carried no key at all: annual temperature and seasonal
    range rendered a ramp with no numbers, no unit, and no indication which
    end was which. Every static matplotlib sheet in the app already ships a
    colourbar, so the redrawn plates were the only maps you could not read.
    """

    SCALAR_VIEWS = ("temperature", "seasonal_range", "aridity", "drainage")

    def test_every_continuous_view_names_its_quantity_and_unit(self):
        from world.upsample import SCALED_VIEW_REGISTRY

        for view_id in self.SCALAR_VIEWS:
            spec = SCALED_VIEW_REGISTRY[view_id]
            self.assertTrue(spec.get("label"), f"{view_id} has no label")
            self.assertTrue(spec.get("unit"), f"{view_id} has no unit")

    def test_the_gradient_is_sampled_from_the_painters_own_colormap(self):
        """Hand-written stops would be a second source of truth for one ramp.

        And the one nobody re-checks after a palette change, so the key would
        drift away from the picture without anything failing.
        """
        from matplotlib import colormaps
        from world.upsample import SCALED_VIEW_REGISTRY

        for view_id in self.SCALAR_VIEWS:
            cmap = SCALED_VIEW_REGISTRY[view_id]["scalar"].get("cmap")
            stops = dynamic_map_controls._colormap_stops(cmap)
            self.assertGreaterEqual(len(stops), 5)
            first = colormaps[cmap](0.0)[:3]
            expected = "#%02x%02x%02x" % tuple(
                int(round(channel * 255)) for channel in first)
            self.assertEqual(stops[0], expected,
                             f"{view_id}'s key does not start where its map does")

    def test_the_printed_bounds_are_the_bounds_the_painter_uses(self):
        """Including the percentile fallback, and in display units."""
        scalar = {"cmap": "plasma", "log": True}
        values = np.geomspace(1.0, 100000.0, 4096)
        low, high = dynamic_map_controls._scalar_bounds(values, scalar)
        # `_paint_scalar` works in log space, so the key has to come back out
        # of it or a river basin reads as 4 square kilometres.
        work = np.log10(np.maximum(values, 1e-3))
        self.assertAlmostEqual(low, 10.0 ** np.percentile(work, 1.0), places=3)
        self.assertAlmostEqual(high, 10.0 ** np.percentile(work, 99.0), places=3)

        fixed = {"cmap": "magma", "vmin": 0.0, "vmax": 55.0}
        self.assertEqual(dynamic_map_controls._scalar_bounds(np.zeros(1), fixed),
                         (0.0, 55.0))

    def test_a_declared_range_does_not_read_the_grid(self):
        from world.upsample import SCALED_VIEW_REGISTRY

        class UnreadableGrid:
            def __getitem__(self, name):
                raise AssertionError("A fixed legend range read the saved grid: " + name)

        checked = []
        for view in self.SCALAR_VIEWS:
            scalar = SCALED_VIEW_REGISTRY[view]["scalar"]
            if scalar.get("vmin") is None or scalar.get("vmax") is None:
                continue
            key = dynamic_map_controls._scalar_scale(view, UnreadableGrid())
            self.assertEqual((key["minimum"], key["maximum"]),
                             (float(scalar["vmin"]), float(scalar["vmax"])))
            checked.append(view)
        self.assertEqual(len(checked), 3)



class LegendCoverageTests(unittest.TestCase):
    """No dynamic view may render an unreadable, uncontrollable plate."""

    def test_every_dynamic_view_offers_classes_a_property_or_a_scale(self):
        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            _saved_world(world_dir)
            from world.dynamic_map_types import DYNAMIC_VIEW_IDS

            missing = []
            for view_id in sorted(DYNAMIC_VIEW_IDS):
                spec = dynamic_map_spec(world_dir, view_id)
                if not spec:
                    continue           # honestly unavailable, not unreadable
                readable = (spec.get("categories") or spec.get("variants")
                            or spec.get("value_scale")
                            or (spec.get("mode") == "natural" and spec.get("colour_key")))
                if not readable:
                    missing.append(f"{view_id} ({spec.get('mode')})")
            self.assertEqual(missing, [],
                             "these views draw colours they never explain")

    def test_class_views_keep_their_toggles(self):
        """The controls that already worked must not be traded for a key."""
        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            _saved_world(world_dir)
            for view_id in ("biomes", "soils", "bedrock", "resources"):
                spec = dynamic_map_spec(world_dir, view_id)
                self.assertEqual(spec["mode"], "categories", view_id)
                self.assertTrue(spec["categories"], f"{view_id} lost its classes")
                self.assertTrue(spec["overlays"], f"{view_id} lost its overlays")
                for row in spec["categories"]:
                    self.assertTrue(row.get("color"), f"{view_id} class has no swatch")


class ChannelClassCourseTests(unittest.TestCase):
    """At 2x and beyond a channel class map draws its classes along the
    rivers' courses, and every dynamic map traces its lakes."""

    def test_a_reach_takes_its_order_or_the_regime_most_of_its_cells_keep(self):
        with tempfile.TemporaryDirectory() as world_dir:
            regime = np.zeros((2, 4), dtype=np.int8)
            regime[0, :3] = 2
            regime[0, 3] = 1
            np.savez(os.path.join(world_dir, "world_data.npz"), channel_regime_id=regime)
            categories = [{"key": "perennial", "value": 1, "color": "#1f63ab"},
                          {"key": "seasonal", "value": 2, "color": "#22a3b4"}]
            colour_of = dynamic_map_paint.channel_class_colours(
                world_dir, "river_regimes", categories, {"perennial", "seasonal"})
            self.assertEqual(colour_of({"path": [0, 1, 2, 3]}), (34, 163, 180))
            self.assertEqual(colour_of({"path": [3]}), (31, 99, 171))
            # A class not shown leaves its reaches out.
            colour_of = dynamic_map_paint.channel_class_colours(
                world_dir, "river_regimes", categories, {"perennial"})
            self.assertIsNone(colour_of({"path": [0, 1, 2, 3]}))
            orders = [{"key": "order_2", "value": 2, "color": "#3a8cc9"}]
            colour_of = dynamic_map_paint.channel_class_colours(
                world_dir, "stream_order", orders, {"order_2"})
            self.assertEqual(colour_of({"stream_order": 2}), (58, 140, 201))
            self.assertIsNone(colour_of({"stream_order": 1}))

    def test_a_channel_map_without_a_reach_graph_still_paints_its_cells(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            shown = _image(render_dynamic_map(world_dir, "stream_order", None,
                                              rivers=False, lakes=False, scale=2))
            hidden = _image(render_dynamic_map(world_dir, "stream_order", [],
                                               rivers=False, lakes=False, scale=2))
            self.assertFalse(np.array_equal(shown, hidden))

    def test_lakes_are_traced_not_squares_at_2x(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            with_lakes = _image(render_dynamic_map(world_dir, "stream_order", [],
                                                   rivers=False, lakes=True, scale=4))
            without = _image(render_dynamic_map(world_dir, "stream_order", [],
                                                rivers=False, lakes=False, scale=4))
            water = np.any(with_lakes != without, axis=-1)
            # The saved lake is a 2 x 2 block of cells; drawn, its corners
            # are rounded off.
            self.assertTrue(water[24, 60])
            self.assertFalse(water[20, 56] and water[20, 63] and water[27, 56]
                             and water[27, 63])


def test_hydrography_class_maps_trace_their_coast_not_the_cells(tmp_path):
    # At 2x and beyond the stream order, river regime and upstream catchment
    # maps drew each coast cell's square; they now draw the coast the relief
    # sheets trace from the heights, and a pixel it moved takes the class of
    # the nearest cell on its own side.
    from world.dynamic_map_fields import _resampled_fields
    from world.upsample import upsample_categorical
    rows, cols = np.mgrid[0:24, 0:32]
    land = cols > rows + 4
    elevation = np.where(land, 40.0 + 10.0 * (cols - rows), -60.0 - 10.0 * (rows - cols))
    order = np.where(land, 1 + (cols // 8), 0).astype(np.int16)
    np.savez(tmp_path / "world_data.npz", elevation=elevation.astype(np.float32), land=land,
             stream_order=order, channel_regime_id=order,
             drainage_km2=np.where(land, 100.0 * cols, 0.0).astype(np.float32),
             is_river=np.zeros(land.shape, bool), lake=np.zeros(land.shape, bool))
    scale = 4
    with np.load(tmp_path / "world_data.npz", allow_pickle=False) as data:
        for view, name in (("stream_order", "stream_order"),
                           ("river_regimes", "channel_regime_id"), ("drainage", "drainage_km2")):
            fields = _resampled_fields(data, view, scale, str(tmp_path))
            drawn = np.asarray(fields["land"], dtype=bool)
            square = upsample_categorical(land, scale)
            assert not np.array_equal(drawn, square)
            # Coast pixel edges on the cells' edges: every one, cell by cell.
            across = drawn[:, 1:] != drawn[:, :-1]
            on_edge = across[:, (np.arange(across.shape[1]) + 1) % scale == 0].sum()
            assert on_edge < 0.5 * across.sum()
            values = np.asarray(fields[name])
            moved_on = drawn & ~square
            assert moved_on.any() and (values[moved_on] > 0).all()
            if name != "drainage_km2":
                # No class the cells do not hold.
                assert set(np.unique(values[drawn]).tolist()) <= set(np.unique(
                    np.asarray(data[name])[land]).tolist())
