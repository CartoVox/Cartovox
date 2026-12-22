"""Higher-resolution rendering that adds pixels without adding claims.

The data maps were written at exactly one pixel per simulation cell, and the
Regional Lens cropped that and LANCZOS-enlarged the result — an upscaler in all
but name. These tests pin the rule that replaced it: resample the saved fields
by kind, and never let a resample invent a class the simulation never produced.
"""

import io
import json
import os
import re
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from world.upsample import (FIELD_RESAMPLING, RESAMPLING_METHODS,
                            SCALED_VIEW_REGISTRY, SUPPORTED_SCALES,
                            dashboard_resolution_contract,
                            field_resampling_kind,
                            upsample_categorical, upsample_continuous,
                            upsample_mask, validate_scale)


class ResamplingRuleTests(unittest.TestCase):
    def test_continuous_fields_are_smoothed_between_cell_centres(self):
        field = np.zeros((8, 16))
        field[4, 8] = 100.0
        grown = upsample_continuous(field, 4)
        self.assertEqual(grown.shape, (32, 64))
        # The peak spreads into its neighbourhood instead of becoming a block.
        block = grown[14:20, 30:36]
        self.assertGreater(block.max(), 0.0)
        self.assertLess(len(np.unique(np.round(block, 3))), block.size)

    def test_continuous_resampling_wraps_at_the_map_seam(self):
        # A feature straddling the antimeridian must not develop an edge.
        field = np.zeros((8, 16))
        field[4, 0] = field[4, 15] = 100.0
        grown = upsample_continuous(field, 4)
        left, right = grown[16:20, 0], grown[16:20, -1]
        self.assertGreater(float(left.max()), 1.0)
        self.assertGreater(float(right.max()), 1.0)

    def test_class_indices_are_never_blended(self):
        # Biome 9 beside biome 10 must not produce 9.5.
        field = np.array([[9, 10], [9, 10]], dtype=np.int64)
        grown = upsample_categorical(field, 4)
        self.assertEqual(grown.shape, (8, 8))
        self.assertEqual(set(np.unique(grown).tolist()), {9, 10})

    def test_a_binary_mask_keeps_both_classes_while_smoothing_its_edge(self):
        mask = np.zeros((16, 16), dtype=bool)
        mask[6:10, 6:10] = True
        grown = upsample_mask(mask, 4)
        self.assertEqual(grown.dtype, np.dtype(bool))
        self.assertEqual(set(np.unique(grown).tolist()), {False, True})
        # Area is broadly preserved — the boundary moves, the body does not.
        self.assertAlmostEqual(grown.mean(), mask.mean(), delta=0.05)

    def test_a_smoothed_mask_is_rounder_than_a_repeated_one(self):
        mask = np.zeros((32, 32), dtype=bool)
        yy, xx = np.mgrid[0:32, 0:32]
        mask[(yy - 16) ** 2 + (xx - 16) ** 2 < 25] = True

        def compactness(grid):
            # Perimeter squared over area: minimal for a circle, larger for a
            # staircase enclosing the same region.
            inner = grid[1:-1, 1:-1]
            edge = inner & ~(grid[:-2, 1:-1] & grid[2:, 1:-1]
                             & grid[1:-1, :-2] & grid[1:-1, 2:])
            area = float(grid.sum())
            return (float(edge.sum()) ** 2) / max(area, 1.0)

        smoothed = compactness(upsample_mask(mask, 4))
        repeated = compactness(upsample_categorical(mask, 4))
        self.assertLess(smoothed, repeated)

    def test_only_the_four_absolute_dashboard_scales_are_valid(self):
        for scale in SUPPORTED_SCALES:
            self.assertEqual(validate_scale(scale), scale)
            self.assertEqual(validate_scale(str(scale)), scale)
        for invalid in (0, -3, 5, 2.0, 2.5, True, None, "03", "auto", ""):
            with self.subTest(scale=invalid), self.assertRaises(ValueError):
                validate_scale(invalid)

    def test_all_resamplers_reject_an_invalid_scale(self):
        field = np.zeros((4, 8))
        for resampler in (upsample_continuous, upsample_categorical,
                          upsample_mask):
            with self.subTest(resampler=resampler.__name__):
                with self.assertRaises(ValueError):
                    resampler(field, 5)

    def test_scale_is_an_absolute_multiple_of_the_saved_grid(self):
        field = np.zeros((6, 8))
        for scale in SUPPORTED_SCALES:
            for resampler in (upsample_continuous, upsample_categorical,
                              upsample_mask):
                with self.subTest(scale=scale, resampler=resampler.__name__):
                    grown = resampler(field, scale)
                    self.assertEqual(grown.shape, (6 * scale, 8 * scale))

    def test_scale_one_is_an_identity(self):
        field = np.arange(48, dtype=float).reshape(6, 8)
        self.assertTrue(np.array_equal(upsample_continuous(field, 1), field))
        self.assertTrue(np.array_equal(upsample_categorical(field, 1), field))


class DrawnCoastTests(unittest.TestCase):
    """The denser drawings' coast follows the heights, not the cells' edges."""

    @staticmethod
    def _diagonal_shore():
        # Ground rising to the north-east across a diagonal shore.
        rows, columns = np.mgrid[0:24, 0:48]
        elevation = (columns - 2.0 * rows) * 40.0 + 20.0
        return elevation, elevation > 0.0

    @staticmethod
    def _largest_step(mask):
        # The shore's column on each row of the drawing; a staircase of cells
        # holds still for a cell's rows and then jumps a whole step.
        shore = np.argmax(mask[:, 4:-4], axis=1)
        return int(np.abs(np.diff(shore[4:-4])).max())

    def test_a_shore_is_drawn_as_a_curve_not_as_the_cells(self):
        from world.upsample import upsample_coast
        elevation, land = self._diagonal_shore()
        for scale in (2, 4):
            with self.subTest(scale=scale):
                drawn = upsample_coast(elevation, land, scale)
                blocks = upsample_categorical(land, scale)
                self.assertEqual(drawn.shape, blocks.shape)
                # The bicubic mask was the cells themselves at 2x.
                self.assertTrue(np.array_equal(upsample_mask(land, 2), upsample_categorical(land, 2)))
                self.assertEqual(self._largest_step(blocks), 2 * scale)
                self.assertLessEqual(self._largest_step(drawn), 3)
                # Every pixel that changes side lies within a cell of the shore.
                near = land != np.roll(land, 1, axis=1)
                near |= np.roll(near, 1, axis=0) | np.roll(near, -1, axis=0)
                near |= np.roll(near, 1, axis=1) | np.roll(near, -1, axis=1)
                moved = drawn != blocks
                self.assertTrue(upsample_categorical(near, scale)[moved].all())

    def test_no_saved_island_or_strait_disappears(self):
        from world.upsample import upsample_coast
        elevation = np.full((12, 24), -2000.0)
        elevation[:, 12:] = 800.0
        land = elevation > 0.0
        elevation[5, 4] = 1.0  # a low island far out at sea
        land[5, 4] = True
        elevation[2:10, 16] = -1.0  # a one-cell strait through high ground
        land[2:10, 16] = False
        for scale in (2, 3, 4):
            with self.subTest(scale=scale):
                drawn = upsample_coast(elevation, land, scale)
                self.assertTrue(drawn[5 * scale:6 * scale, 4 * scale:5 * scale].any())
                for row in range(2, 10):
                    self.assertFalse(drawn[row * scale:(row + 1) * scale,
                                           16 * scale:17 * scale].all())

    def test_a_hollow_below_the_datum_beside_high_ground_stays_land(self):
        from world.upsample import upsample_coast
        elevation = np.full((10, 20), 600.0)
        elevation[:, :2] = -500.0
        elevation[4:6, 9:11] = -40.0  # a dry hollow below the datum
        land = elevation > 0.0
        land[4:6, 9:11] = True
        drawn = upsample_coast(elevation, land, 4)
        self.assertTrue(drawn[4 * 4:6 * 4, 9 * 4:11 * 4].all())

    def test_a_pixel_the_coast_moved_takes_a_class_from_its_drawn_side(self):
        from world.upsample import classes_on_drawn_side, upsample_coast
        elevation, land = self._diagonal_shore()
        classes = np.where(land, 7, 1)  # 7: a land class, 1: a sea class
        for scale in (2, 4):
            with self.subTest(scale=scale):
                drawn = upsample_coast(elevation, land, scale)
                drawn_classes = classes_on_drawn_side(classes, land, drawn, scale)
                self.assertTrue((drawn_classes[drawn] == 7).all())
                self.assertTrue((drawn_classes[~drawn] == 1).all())


class DrawnLakeTests(unittest.TestCase):
    """Lakes and inland seas are traced from their water's level as the
    coast is, not drawn as blocks of cells."""

    @staticmethod
    def _plain(rows=20, columns=40, height=200.0):
        elevation = np.full((rows, columns), height)
        lake = np.zeros((rows, columns), dtype=bool)
        return elevation, lake

    def test_a_one_cell_lake_is_a_rounded_pool_about_as_large_as_its_cell(self):
        from world.upsample import upsample_water
        elevation, lake = self._plain()
        lake[10, 20] = True
        elevation[10, 20] = 160.0
        ids = np.where(lake, 0, -1)
        land = np.ones((80, 160), dtype=bool)
        # Deep, and so shallow that its level alone would draw a speck.
        for metres in (40.0, 3.0):
            with self.subTest(depth=metres):
                depth = np.where(lake, metres, 0.0)
                drawn, pan, water = upsample_water(elevation, lake, np.zeros_like(lake),
                                                   depth, land, 4, lake_id=ids)
                self.assertFalse(pan.any())
                self.assertTrue(np.array_equal(drawn, water))
                block = drawn[40:44, 80:84]
                # Not the square of its cell: its corners are ground.
                self.assertFalse(block[0, 0] or block[0, 3] or block[3, 0] or block[3, 3])
                self.assertTrue(12 <= int(drawn.sum()) <= 20)

    def test_a_lakes_diagonal_shore_is_no_staircase(self):
        from world.upsample import upsample_water
        rows, columns = np.mgrid[0:24, 0:48]
        elevation = (columns - 2.0 * rows) * 40.0 + 20.0
        lake = elevation < 0.0
        depth = np.where(lake, 60.0, 0.0)
        ids = np.where(lake, 0, -1)
        land = np.ones((96, 192), dtype=bool)
        drawn, _pan, _water = upsample_water(elevation, lake, np.zeros_like(lake), depth,
                                             land, 4, lake_id=ids)
        blocks = upsample_categorical(lake, 4)
        shore = np.argmin(drawn[:, 16:-16], axis=1)[16:-16]
        cells = np.argmin(blocks[:, 16:-16], axis=1)[16:-16]
        self.assertEqual(int(np.abs(np.diff(cells)).max()), 8)
        self.assertLessEqual(int(np.abs(np.diff(shore)).max()), 3)

    def test_the_water_reaches_further_across_a_low_bank(self):
        from world.upsample import upsample_water
        elevation, lake = self._plain()
        lake[5:15, 10:20] = True
        elevation[lake] = 100.0
        elevation[5:15, 20] = 150.5     # the lake stands at 150 m: a bank half a metre up
        depth = np.where(lake, 50.0, 0.0)
        land = np.ones((80, 160), dtype=bool)
        drawn, _pan, _water = upsample_water(elevation, lake, np.zeros_like(lake), depth,
                                             land, 4)
        rows = slice(28, 52)
        east = drawn[rows, 80:84].mean()        # into the low bank's cell
        west = drawn[rows, 36:40].mean()        # into the high ground's cell
        self.assertGreater(east, west)

    def test_a_salt_pan_and_its_lake_keep_their_kinds_and_their_cells(self):
        from world.upsample import upsample_water
        elevation, lake = self._plain()
        lake[8:12, 10:14] = True
        pan = np.zeros_like(lake)
        pan[8:12, 24:26] = True
        elevation[lake] = 180.0
        depth = np.where(lake, 30.0, 0.0)
        land = np.ones((80, 160), dtype=bool)
        drawn, drawn_pan, water = upsample_water(elevation, lake, pan, depth, land, 4)
        self.assertFalse((drawn & drawn_pan).any())
        self.assertTrue(np.array_equal(drawn | drawn_pan, water))
        for cells, mask in ((lake, drawn), (pan, drawn_pan)):
            for row, column in zip(*np.nonzero(cells)):
                self.assertTrue(mask[row * 4:row * 4 + 4, column * 4:column * 4 + 4].any())
        # The water never leaves the drawn land.
        land[:, 50:] = False
        drawn, drawn_pan, water = upsample_water(elevation, lake, pan, depth, land, 4)
        self.assertFalse(water[:, 50:].any())

    def test_an_inland_seas_shore_beside_held_low_ground_is_traced_off_its_cells(self):
        from world.upsample import upsample_coast
        rows, columns = np.mgrid[0:24, 0:48]
        elevation = (columns - 2.0 * rows) * 40.0 + 20.0
        land = elevation > 0.0
        # The ground by the shore is held a metre above the datum.
        elevation = np.where(land, np.minimum(elevation, 1.0), elevation)
        plain = upsample_coast(elevation, land, 4)
        traced = upsample_coast(elevation, land, 4, inland_sea=~land)
        # The heights' zero runs along the low cells' centres; the sea's
        # level puts it on the line through their edges' midpoints.
        self.assertGreater(int((~plain).sum()), int((~traced).sum()))
        sea = np.argmax(traced[:, 16:-16], axis=1)[16:-16]
        self.assertLessEqual(int(np.abs(np.diff(sea)).max()), 3)
        self.assertTrue(np.array_equal(upsample_coast(elevation, land, 4, inland_sea=None),
                                       plain))


class ResolutionContractTests(unittest.TestCase):
    def test_contract_names_every_saved_field_once(self):
        expected = {
            "elevation": "continuous",
            "drainage_km2": "continuous",
            "canopy": "continuous",
            "lake_depth_m": "continuous",
            "precip_annual": "continuous",
            "temp_annual": "continuous",
            "temp_warmest": "continuous",
            "temp_coldest": "continuous",
            "aridity": "continuous",
            "suitability": "continuous",
            "ice_fraction": "continuous",
            "depth_to_water_m": "continuous",
            "aquifer_thickness_m": "continuous",
            "runoff_annual_mm": "continuous",
            "groundwater_storage_mm": "continuous",
            "water_security_index": "continuous",
            "ridge_evidence": "continuous",
            "ridge_skeleton_id": "categorical",
            "ridge_centerline": "continuous",
            "moisture_ocean_share": "continuous",
            "moisture_recycled_share": "continuous",
            "moisture_unresolved_share": "continuous",
            "precip_ocean_source_mm": "continuous",
            "precip_recycled_source_mm": "continuous",
            "precip_unresolved_source_mm": "continuous",
            "drought_exposure_index": "continuous",
            "dry_season_runoff_proxy_mm": "continuous",
            "surface_water_distance_km": "continuous",
            "seasonal_reliability": "continuous",
            "aridity_ratio": "continuous",
            "settlement_attraction": "continuous",
            "growing_window_count": "continuous",
            "species_suitability": "continuous",
            "species_difference": "continuous",
            "species_overlap": "continuous",
            "growing_midwinter": "continuous",
            "growing_spring": "continuous",
            "growing_midsummer": "continuous",
            "growing_autumn": "continuous",
            "cold_constraint": "continuous",
            "heat_constraint": "continuous",
            "moisture_constraint": "continuous",
            "soil_terrain_constraint": "continuous",
            "domestication_context": "continuous",
            "irrigation_availability": "continuous",
            "discharge_peak_m3s": "continuous",
            "floodplain_width_km": "continuous",
            "runoff_midwinter_mm": "continuous",
            "runoff_spring_mm": "continuous",
            "runoff_midsummer_mm": "continuous",
            "runoff_autumn_mm": "continuous",
            "floodplain_exposure_index": "continuous",
            "flood_hazard_proxy": "continuous",
            "floodplain_width_km_component": "continuous",
            "peak_discharge_m3s_component": "continuous",
            "local_relief_m": "continuous",
            "runoff_seasonality": "continuous",
            "surface_water_distance_km_flood": "continuous",
            "story_asset_distance_km": "continuous",
            "wind_u": "continuous",
            "wind_v": "continuous",
            "current_u": "continuous",
            "current_v": "continuous",
            "resource_prospectivity": "continuous",
            "maritime_catchment_index": "continuous",
            "sailing_travel_days": "continuous",
            "wind_route_assistance": "continuous",
            "current_route_assistance": "continuous",
            "sea_ice_navigation_constraint": "continuous",
            "shelf_accessibility": "continuous",
            "coastal_port_connection": "continuous",
            "reachable_settlement_resource_opportunity": "continuous",
            "border_friction_index": "continuous",
            "trade_dependence_index": "continuous",
            "cross_border_trade_opportunity": "continuous",
            "trade_network_access_days": "continuous",
            "border_crossing_proximity": "continuous",
            "road_port_connectivity": "continuous",
            "resource_complementarity": "continuous",
            "terrain_barrier_index": "continuous",
            "climate_barrier_index": "continuous",
            "authored_frontier_state": "continuous",
            "surface_crust_age_myr": "continuous",
            "igneous_province_intensity": "continuous",
            "soil_fertility": "continuous",
            "soil_depth_m": "continuous",
            "soil_drainage": "continuous",
            "soil_rockiness": "continuous",
            "soil_organic_carbon": "continuous",
            "farming_potential": "continuous",
            "season_midwinter_temperature": "continuous",
            "season_spring_temperature": "continuous",
            "season_midsummer_temperature": "continuous",
            "season_autumn_temperature": "continuous",
            "season_midwinter_precip_raw": "continuous",
            "season_spring_precip_raw": "continuous",
            "season_midsummer_precip_raw": "continuous",
            "season_autumn_precip_raw": "continuous",
            "season_midwinter_wind_u": "continuous",
            "season_midwinter_wind_v": "continuous",
            "season_spring_wind_u": "continuous",
            "season_spring_wind_v": "continuous",
            "season_midsummer_wind_u": "continuous",
            "season_midsummer_wind_v": "continuous",
            "season_autumn_wind_u": "continuous",
            "season_autumn_wind_v": "continuous",
            "soil_id": "categorical",
            "bedrock_id": "categorical",
            "lithology_id": "categorical",
            "rock_family_id": "categorical",
            "surface_cover_id": "categorical",
            "present_ice_cover": "categorical",
            "lithology_authored": "categorical",
            "boundary_type": "categorical",
            "plate_id": "categorical",
            "plate_velocity_east": "continuous",
            "plate_velocity_north": "continuous",
            "biome_id": "categorical",
            "realm": "categorical",
            "channel_regime_id": "categorical",
            "stream_order": "categorical",
            "drainage_basin_id": "categorical",
            "physiographic_region": "categorical",
            "farming_origin": "categorical",
            "wild_crop_count": "categorical",
            "aquifer_id": "categorical",
            "resource_primary_id": "categorical",
            "lake_id": "categorical",
            "lake_regime_id": "categorical",
            "lake": "binary_boundary",
            "salt_pan": "binary_boundary",
            "is_river": "binary_boundary",
            "lake_outlet": "binary_boundary",
            "land": "categorical",
            "geologic_crust_age_myr": "continuous",
            "continental_crust": "categorical",
            "ocean_evaporation_mm": "continuous",
            "land_evapotranspiration_mm": "continuous",
            "evaporation_annual_mm": "continuous",
            "bio_realm": "categorical",
            "ice_thickness_m": "continuous",
        }
        self.assertEqual(dict(FIELD_RESAMPLING), expected)
        self.assertEqual(dict(RESAMPLING_METHODS), {
            "continuous": "normalized_bilinear_known_samples",
            "categorical": "nearest_neighbor",
            "binary_boundary": "nearest_neighbor",
            "derived": "compute_on_native_grid",
        })

        advertised = {}
        for rule in dashboard_resolution_contract()["field_rules"]:
            self.assertEqual(rule["method"], RESAMPLING_METHODS[rule["kind"]])
            for field in rule["fields"]:
                self.assertNotIn(field, advertised)
                advertised[field] = rule["kind"]
        self.assertEqual(advertised, expected)
        self.assertEqual(field_resampling_kind("resource_iron"), "continuous")
        self.assertIsNone(field_resampling_kind("unknown_saved_field"))
        self.assertEqual(
            dashboard_resolution_contract()["dynamic_field_pattern_rules"],
            [{
                "pattern": "resource_*", "kind": "continuous",
                "method": "normalized_bilinear_known_samples",
            }],
        )

    def test_one_registry_owns_static_scalar_and_dynamic_redraws(self):
        self.assertEqual(SCALED_VIEW_REGISTRY["relief"]["renderer"], "relief")
        self.assertEqual(SCALED_VIEW_REGISTRY["biomes"]["renderer"], "biomes")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["temperature"]["dynamic_mode"], "scalar")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["soils"]["primary_field"], "soil_id")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["natural_regions"]["required_files"],
            ("physiography.json",))
        self.assertEqual(
            SCALED_VIEW_REGISTRY["domestication"]["required_files"],
            ("domestication.json",))
        self.assertEqual(SCALED_VIEW_REGISTRY["koppen"]["computed"],
                         "koppen")
        self.assertEqual(SCALED_VIEW_REGISTRY["sea_ice"]["computed"],
                         "sea_ice")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["groundwater"]["required_files"],
            ("aquifers.json",))
        self.assertEqual(
            SCALED_VIEW_REGISTRY["soil_properties"]["dynamic_mode"],
            "variants")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["water_security"]["computed"],
            "water_security")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["agricultural_calendar"]["computed"],
            "agricultural_calendar")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["floodplain_exposure"]["computed"],
            "floodplain_exposure")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["maritime_accessibility"]["computed"],
            "maritime_accessibility")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["border_trade"]["computed"],
            "border_trade")
        self.assertEqual(
            SCALED_VIEW_REGISTRY["sea_level_scenario"]["computed"],
            "sea_level_scenario")
        self.assertEqual(
            {row["key"] for row in SCALED_VIEW_REGISTRY[
                "soil_properties"]["variants"]},
            {"fertility", "depth", "drainage", "rockiness",
             "organic_carbon"})
        self.assertEqual(
            [row["key"] for row in SCALED_VIEW_REGISTRY[
                "crust_history"]["variants"]],
            ["crust_age", "igneous_provinces"])
        self.assertTrue(SCALED_VIEW_REGISTRY["tectonics"]["dynamic_filter"])
        self.assertNotIn("seasonal_temperature", SCALED_VIEW_REGISTRY)

    def test_contract_is_explicit_about_drawing_not_simulation_detail(self):
        contract = dashboard_resolution_contract()
        self.assertEqual(contract["supported_scales"], [1, 2, 3, 4])
        self.assertEqual(
            contract["scale_basis"],
            "absolute_multiple_of_saved_simulation_grid")
        self.assertTrue(contract["simulation_resolution_unchanged"])
        self.assertFalse(contract["ml_super_resolution"]["available"])
        self.assertEqual(
            contract["ml_super_resolution"]["status"], "out_of_scope")
        self.assertIn("drawings", contract["notice"])
        self.assertIn("simulation resolution", contract["notice"])
        self.assertIn("coastlines", contract["notice"])
        self.assertIn("rivers", contract["notice"])
        self.assertIn("settlements", contract["notice"])


class SavedWorldRenderTests(unittest.TestCase):
    """Round-trip through a minimal saved world."""

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.world = self._temporary.name
        height, width = 40, 80
        yy, xx = np.mgrid[0:height, 0:width]
        elevation = 900.0 * np.exp(
            -(((yy - 20) / 7.0) ** 2 + ((xx - 40) / 12.0) ** 2)) - 300.0
        land = elevation > 0.0
        lake = np.zeros((height, width), dtype=bool)
        lake[19:22, 38:42] = True
        np.savez_compressed(
            os.path.join(self.world, "world_data.npz"),
            elevation=elevation.astype(np.float32),
            land=land,
            drainage_km2=np.full((height, width), 500.0, dtype=np.float32),
            is_river=np.zeros((height, width), dtype=bool),
            lake=lake,
            salt_pan=np.zeros((height, width), dtype=bool),
            biome_id=np.full((height, width), 12, dtype=np.int16),
            canopy=np.zeros((height, width), dtype=np.float32),
        )
        with open(os.path.join(self.world, "world_config.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"radius_km": 6100.0, "width": width, "height": height},
                      handle)
        with open(os.path.join(self.world, "world_summary.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"names": {}, "planet": {}, "landmasses": []}, handle)

    def tearDown(self):
        self._temporary.cleanup()

    def test_artwork_uses_saved_coastline_even_when_height_and_land_disagree(self):
        from world.upsample import load_scaled_world
        path = Path(self.world, "world_data.npz")
        with np.load(path) as data:
            fields = {key: data[key] for key in data.files}
        # An imported/kept patch need not match a fresh zero-datum threshold.
        fields["land"][10:14, 10:14] = True
        assert (fields["elevation"][10:14, 10:14] < 0).all()
        np.savez_compressed(path, **fields)
        _, _, _, native_land, _, _, _ = load_scaled_world(self.world, 1)
        np.testing.assert_array_equal(native_land, fields["land"])
        _, _, _, drawn_land, _, _, _ = load_scaled_world(self.world, 4)
        assert drawn_land[11*4:13*4, 11*4:13*4].all()
        assert dashboard_resolution_contract()["artwork_overrides"]["land"] == "signed_height_contour"

    def test_scaled_world_restores_and_scales_saved_river_reaches(self):
        from world.upsample import load_scaled_world

        Path(self.world, "hydrology_graph.json").write_text(json.dumps({
            "river_reaches": [{
                "id": 7,
                "stream_order": 3,
                "mean_discharge_m3s": 48.5,
                "start": {"row": 10, "column": 20},
                "end": {"row": 12, "column": 24},
            }],
        }), encoding="utf-8")

        _grid, _cfg, _elevation, _land, hydro, _b, _c = load_scaled_world(
            self.world, 3)

        self.assertEqual(len(hydro.river_reaches), 1)
        self.assertEqual(hydro.river_reaches[0]["stream_order"], 3)
        self.assertEqual(hydro.river_reaches[0]["mean_discharge_m3s"], 48.5)
        # A sheet keeps each course as the array it was drawn as.
        course = hydro.river_reaches[0]["geometry_xy"]
        self.assertGreaterEqual(len(course), 2)
        self.assertFalse(course.flags.writeable)
        self.assertEqual(course[0].tolist(), [61.5, 31.5])
        self.assertEqual(course[-1].tolist(), [73.5, 37.5])

    def test_saved_cell_paths_keep_the_same_geography_at_every_drawing_scale(self):
        from world.upsample import load_scaled_world

        # Production graphs store row-major cell ids, not just endpoints.
        # Decoding them against the drawing width creates long false channels.
        Path(self.world, "hydrology_graph.json").write_text(json.dumps({
            "river_reaches": [{
                "id": 7, "stream_order": 3, "mean_discharge_m3s": 48.5,
                "start": {"row": 15, "column": 38},
                "end": {"row": 18, "column": 36},
                "cells": [15 * 80 + 38, 16 * 80 + 37, 17 * 80 + 37, 18 * 80 + 36],
            }],
        }), encoding="utf-8")
        baseline = load_scaled_world(self.world, 1)[4].river_reaches[0]["geometry_xy"]
        np.testing.assert_allclose(baseline[0], [38.5, 15.5])
        np.testing.assert_allclose(baseline[-1], [36.5, 18.5])
        for scale in (2, 3, 4):
            with self.subTest(scale=scale):
                hydro = load_scaled_world(self.world, scale)[4]
                np.testing.assert_allclose(hydro.river_reaches[0]["geometry_xy"],
                                           np.asarray(baseline) * scale)

    def test_readers_that_ask_together_draw_the_rivers_once(self):
        """An opening map's ground and its picture ask for them side by side."""
        from world import upsample

        Path(self.world, "hydrology_graph.json").write_text(json.dumps({
            "river_reaches": [{"id": 7, "stream_order": 3, "mean_discharge_m3s": 48.5,
                               "start": {"row": 9, "column": 21},
                               "end": {"row": 12, "column": 25}}]}), encoding="utf-8")
        drawn, waiting = [], threading.Barrier(2)

        def slowly(*args, real=upsample._draw_saved_courses):
            drawn.append(1)
            threading.Event().wait(0.3)
            return real(*args)

        def read(scale):
            waiting.wait(5)
            return upsample.load_scaled_world(self.world, scale)[4].river_reaches[0]["geometry_xy"]

        with patch.object(upsample, "_draw_saved_courses", slowly), ThreadPoolExecutor(2) as pool:
            one, three = pool.map(read, (1, 3))
        self.assertEqual(len(drawn), 1)
        np.testing.assert_allclose(np.asarray(one) * 3, three)
        self.assertEqual(upsample._COURSES_DRAWING, {})

    def test_a_scaled_render_has_scaled_pixels_and_is_cached(self):
        from world.upsample import render_scaled_source, scaled_source_etag

        first = render_scaled_source(self.world, "relief", 1)
        with Image.open(first) as image:
            base = image.size

        third = render_scaled_source(self.world, "relief", 3)
        with Image.open(third) as image:
            scaled = image.size
        self.assertEqual(scaled, (base[0] * 3, base[1] * 3))
        self.assertNotEqual(first, third)

        # Second call must reuse the cached file rather than re-render.
        stamp = os.path.getmtime(third)
        self.assertEqual(render_scaled_source(self.world, "relief", 3), third)
        self.assertEqual(os.path.getmtime(third), stamp)
        self.assertEqual(scaled_source_etag(self.world, "relief", 3),
                         scaled_source_etag(self.world, "relief", 3))

    def test_scaled_relief_visibly_draws_the_persisted_river_network(self):
        from world.upsample import render_scaled_source

        graph = Path(self.world, "hydrology_graph.json")
        graph.write_text(json.dumps({
            "river_reaches": [{
                "id": 1,
                "stream_order": 3,
                "mean_discharge_m3s": 70.0,
                "start": {"row": 18, "column": 34},
                "end": {"row": 18, "column": 46},
            }],
        }), encoding="utf-8")
        # Every river is drawn, whatever this small sheet's scale would
        # leave out (world/river_display.py).
        with patch("world.river_display.SPACING_PX", 0.0), \
                patch("world.river_display.BASIN_PX", 0.0):
            with Image.open(render_scaled_source(self.world, "relief", 2)) as image:
                with_river = np.asarray(image).copy()

            graph.write_text(json.dumps({"river_reaches": []}), encoding="utf-8")
            with Image.open(render_scaled_source(self.world, "relief", 2)) as image:
                without_river = np.asarray(image).copy()

        self.assertGreater(
            int(np.count_nonzero(with_river != without_river)), 20)

    def test_saved_maps_skip_course_drawing_when_rivers_are_hidden(self):
        from world.presentation import save_presentation
        from world.upsample import render_scaled_source, saved_river_reaches

        save_presentation(self.world, {"rivers": False})
        for view in ("relief", "biomes"):
            with self.subTest(view=view), patch("world.upsample.saved_river_reaches",
                                               wraps=saved_river_reaches) as courses:
                self.assertTrue(Path(render_scaled_source(self.world, view)).is_file())
                courses.assert_not_called()

        save_presentation(self.world, {"rivers": True})
        with patch("world.upsample.saved_river_reaches", wraps=saved_river_reaches) as courses:
            self.assertTrue(Path(render_scaled_source(self.world, "relief")).is_file())
            courses.assert_called_once()

    def test_every_supported_density_has_the_exact_grid_multiple(self):
        from world.upsample import render_scaled_source

        for scale in (2, 3, 4):
            with self.subTest(scale=scale):
                target = render_scaled_source(self.world, "biomes", scale)
                with Image.open(target) as image:
                    self.assertEqual(image.size, (80 * scale, 40 * scale))

    def test_scaled_png_embeds_the_same_drawing_simulation_honesty(self):
        from world.upsample import render_scaled_source

        target = render_scaled_source(self.world, "relief", 2)
        with Image.open(target) as image:
            statement = image.text["Description"]
            metadata = json.loads(image.text["Comment"])
        self.assertIn("Rendered at 160 x 80 pixels", statement)
        self.assertIn("80 x 40 cell simulation", statement)
        self.assertIn("Nothing below one cell was simulated", statement)
        self.assertEqual(metadata["simulation"]["columns"], 80)
        self.assertEqual(metadata["render"]["width"], 160)
        self.assertEqual(metadata["view"], "relief")
        self.assertEqual(metadata["scale"], 2)
        self.assertTrue(metadata["simulation_resolution_unchanged"])

    def test_relevant_config_change_invalidates_the_cache_and_etag(self):
        from world.upsample import render_scaled_source, scaled_source_etag

        rendered = []

        def fake_relief(*args, **_kwargs):
            rendered.append(args[5])
            Image.new("RGB", (24, 12), (30, 60, 90)).save(args[5])

        with patch("world.render.render_relief", side_effect=fake_relief):
            target = render_scaled_source(self.world, "relief", 2)
            first_etag = scaled_source_etag(self.world, "relief", 2)
            self.assertEqual(render_scaled_source(self.world, "relief", 2),
                             target)

            config_path = os.path.join(self.world, "world_config.json")
            current = os.stat(config_path)
            with open(config_path, "w", encoding="utf-8") as handle:
                json.dump({"radius_km": 6200.0, "width": 80, "height": 40},
                          handle)
            os.utime(config_path, ns=(current.st_atime_ns,
                                      current.st_mtime_ns + 1_000_000))

            self.assertEqual(render_scaled_source(self.world, "relief", 2),
                             target)
            second_etag = scaled_source_etag(self.world, "relief", 2)

        self.assertEqual(len(rendered), 2)
        self.assertNotEqual(first_etag, second_etag)

    def test_saved_hydrology_change_invalidates_relief_cache(self):
        from world.upsample import render_scaled_source, scaled_source_etag

        def fake_relief(*args, **_kwargs):
            Image.new("RGB", (24, 12), (30, 60, 90)).save(args[5])

        with patch("world.render.render_relief", side_effect=fake_relief):
            render_scaled_source(self.world, "relief", 2)
            first_etag = scaled_source_etag(self.world, "relief", 2)
            Path(self.world, "hydrology_graph.json").write_text(json.dumps({
                "river_reaches": [{
                    "id": 1,
                    "start": {"row": 10, "column": 20},
                    "end": {"row": 12, "column": 24},
                }],
            }), encoding="utf-8")
            render_scaled_source(self.world, "relief", 2)
            second_etag = scaled_source_etag(self.world, "relief", 2)

        self.assertNotEqual(first_etag, second_etag)

    def test_render_is_promoted_atomically_without_temporary_remnants(self):
        from world.upsample import render_scaled_source

        seen_paths = []

        def fake_relief(*args, **_kwargs):
            seen_paths.append(args[5])
            self.assertTrue(os.path.basename(args[5]).startswith(".tmp-"))
            Image.new("RGB", (24, 12), (30, 60, 90)).save(args[5])

        with patch("world.render.render_relief", side_effect=fake_relief):
            target = render_scaled_source(self.world, "relief", 2)

        self.assertEqual(len(seen_paths), 1)
        self.assertNotEqual(seen_paths[0], target)
        self.assertTrue(os.path.isfile(target))
        self.assertFalse(os.path.exists(seen_paths[0]))

    def test_concurrent_requests_for_one_scale_share_one_build(self):
        from world.upsample import render_scaled_source

        first_started = threading.Event()
        second_started = threading.Event()
        release_first = threading.Event()
        counter_lock = threading.Lock()
        render_count = 0

        def slow_relief(*args, **_kwargs):
            nonlocal render_count
            with counter_lock:
                render_count += 1
                current = render_count
            if current == 1:
                first_started.set()
                self.assertTrue(release_first.wait(2.0))
            else:
                second_started.set()
            Image.new("RGB", (24, 12), (30, 60, 90)).save(args[5])

        with patch("world.render.render_relief", side_effect=slow_relief):
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(
                    render_scaled_source, self.world, "relief", 2)
                self.assertTrue(first_started.wait(2.0))
                second = executor.submit(
                    render_scaled_source, self.world, "relief", 2)
                self.assertFalse(second_started.wait(0.25))
                release_first.set()
                self.assertEqual(first.result(timeout=3.0),
                                 second.result(timeout=3.0))

        self.assertEqual(render_count, 1)

    def test_an_out_of_range_scale_is_rejected(self):
        from world.upsample import render_scaled_source

        with self.assertRaisesRegex(ValueError, "scale must be one of"):
            render_scaled_source(self.world, "relief", 99)

    def test_generation_time_detail_scale_is_not_applied_twice(self):
        from world.upsample import render_scaled_source

        config_path = os.path.join(self.world, "world_config.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({
                "radius_km": 6100.0,
                "width": 80,
                "height": 40,
                "data_map_detail_scale": 3,
                "data_map_coast_detail": 0.8,
            }, handle)

        target = render_scaled_source(self.world, "relief", 2)
        with Image.open(target) as image:
            self.assertEqual(image.size, (160, 80))

    def test_biome_render_requires_a_saved_biome_classification(self):
        from world.upsample import render_scaled_source

        with np.load(os.path.join(self.world, "world_data.npz")) as data:
            fields = {name: np.asarray(data[name]) for name in data.files
                      if name != "biome_id"}
        np.savez_compressed(
            os.path.join(self.world, "world_data.npz"), **fields)

        with self.assertRaisesRegex(KeyError, "no biome_id field"):
            render_scaled_source(self.world, "biomes", 2)

    def test_a_world_without_a_numeric_archive_says_so(self):
        from world.upsample import load_scaled_world

        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(FileNotFoundError):
                load_scaled_world(empty, 2)


class ScaledCacheLifecycleTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.world = Path(self._temporary.name) / "world_cache"
        self.sources = self.world / "projection_sources"
        self.sources.mkdir(parents=True)

    def tearDown(self):
        self._temporary.cleanup()

    def _entry(self, name: str, size: int, stamp: int):
        output = self.sources / name
        output.write_bytes(b"x" * size)
        metadata = Path(str(output) + ".cache.json")
        metadata.write_text("{}", encoding="utf-8")
        os.utime(output, ns=(stamp, stamp))
        os.utime(metadata, ns=(stamp, stamp))
        return output, metadata

    def test_lru_cleanup_enforces_the_per_world_cap(self):
        from world.upsample import cleanup_scaled_cache

        oldest = self._entry("01_relief@2x.png", 10, 1_000_000_000)
        middle = self._entry("01_relief@3x.png", 10, 2_000_000_000)
        newest = self._entry("01_relief@4x.png", 10, 3_000_000_000)
        result = cleanup_scaled_cache(
            str(self.world), max_bytes=24, min_age_seconds=0)

        self.assertFalse(oldest[0].exists())
        self.assertTrue(middle[0].exists())
        self.assertTrue(newest[0].exists())
        self.assertLessEqual(result["total_bytes"], 24)
        self.assertFalse(result["over_limit"])
        self.assertEqual(
            [(row["view"], row["scale"]) for row in result["removed"]],
            [("relief", 2)],
        )

    def test_invalidation_removes_only_rebuildable_display_files(self):
        from world.upsample import invalidate_scaled_cache

        durable = self.sources / "01_relief.png"
        durable.write_bytes(b"durable")
        exported = self.sources / "author_export@2x.png"
        exported.write_bytes(b"author")
        scaled = self._entry("01_relief@2x.png", 10, 1_000_000_000)
        dynamic = self._entry("__scaled_soils.png", 10, 1_000_000_000)
        variant = self._entry(
            "__scaled_soil_properties--depth@3x.png", 10, 1_000_000_000)
        result = invalidate_scaled_cache(str(self.world))

        self.assertGreaterEqual(result["removed_files"], 6)
        self.assertFalse(scaled[0].exists())
        self.assertFalse(dynamic[0].exists())
        self.assertFalse(variant[0].exists())
        self.assertTrue(durable.exists())
        self.assertTrue(exported.exists())

    def test_project_backup_keeps_products_but_excludes_display_caches(self):
        from world.project_backup import _world_files

        (self.world / "world_summary.json").write_text("{}", encoding="utf-8")
        durable = self.sources / "01_relief.png"
        durable.write_bytes(b"durable")
        self._entry("01_relief@4x.png", 10, 1_000_000_000)
        self._entry("__scaled_temperature.png", 10, 1_000_000_000)

        packed = {
            relative for _source, relative in _world_files(str(self.world))
        }
        self.assertIn("world_summary.json", packed)
        self.assertIn("projection_sources/01_relief.png", packed)
        self.assertFalse(any("@4x" in path for path in packed))
        self.assertFalse(any("__scaled_" in path for path in packed))
        self.assertFalse(any(path.endswith(".cache.json") for path in packed))

    def test_library_diagnostics_report_only_aggregate_cache_cost(self):
        from world.upsample import scaled_cache_library_diagnostics

        self._entry("01_relief@2x.png", 10, 1_000_000_000)
        report = scaled_cache_library_diagnostics(
            str(Path(self._temporary.name)))
        serialized = json.dumps(report, sort_keys=True)
        self.assertEqual(report["worlds_with_cache"], 1)
        self.assertEqual(report["entry_count"], 1)
        self.assertGreater(report["total_bytes"], 0)
        self.assertFalse(report["contains_world_content"])
        self.assertNotIn("world_cache", serialized)
        self.assertNotIn(str(self.world), serialized)

    def test_full_resimulation_invalidates_display_cache_before_rebuild(self):
        source = (Path(__file__).resolve().parents[1]
                  / "world" / "override.py").read_text(encoding="utf-8")
        body = source[source.index("def resimulate_with_overrides"):]
        self.assertLess(
            body.index("invalidate_scaled_cache(out_dir)"),
            body.index("previous_summary ="),
        )


class RegionalLensTests(SavedWorldRenderTests):
    """The lens must spend resolution, not manufacture it."""

    def test_the_lens_no_longer_starts_from_the_one_to_one_sheet(self):
        from world.regions import _scaled_source_path

        def chosen_scale(span):
            name = os.path.basename(
                _scaled_source_path(self.world, "relief", span_deg=span))
            return int(name.split("@")[1].split("x")[0]) if "@" in name else 1

        # A narrow window needs the most enlargement, so it must never pick a
        # smaller source than a wide one does.
        self.assertGreaterEqual(chosen_scale(8.0), chosen_scale(340.0))
        self.assertGreater(chosen_scale(8.0), 1)

    def test_views_without_a_numeric_rebuild_fall_back_quietly(self):
        from world.regions import _scaled_source_path, _source_path

        # realms and precipitation have no scaled path; the lens must still
        # work rather than raising at the author.
        for view in ("realms", "precipitation"):
            try:
                expected = _source_path(self.world, view)
            except (FileNotFoundError, ValueError, OSError, KeyError):
                continue
            self.assertEqual(_scaled_source_path(self.world, view, 20.0),
                             expected)

    def test_the_lens_reports_its_true_ground_resolution(self):
        from world.regions import lens_summary

        summary = lens_summary(self.world, 0.0, 0.0, 900.0)
        resolution = summary["resolution"]
        self.assertTrue(resolution["available"])
        self.assertGreater(resolution["km_per_cell"], 0.0)
        self.assertGreater(resolution["cells_across_lens"], 0)
        # The wording has to keep the enlargement and the data apart.
        self.assertIn("enlarged for display", resolution["note"])

    def test_a_wider_lens_covers_more_cells_at_the_same_cell_size(self):
        from world.regions import lens_summary

        narrow = lens_summary(self.world, 0.0, 0.0, 500.0)["resolution"]
        wide = lens_summary(self.world, 0.0, 0.0, 3500.0)["resolution"]
        self.assertEqual(narrow["km_per_cell"], wide["km_per_cell"])
        self.assertGreater(wide["cells_across_lens"],
                           narrow["cells_across_lens"])


if __name__ == "__main__":
    unittest.main()


class VectorSheetTests(SavedWorldRenderTests):
    """The SVG has to actually be vector, or it is worse than the raster."""

    def test_the_coastline_is_traced_not_restated_as_rectangles(self):
        from types import SimpleNamespace

        from world.export import export_svg
        from world.upsample import load_scaled_world

        grid, _cfg, elevation, land, hydro, _b, _c = load_scaled_world(
            self.world, 1)
        path = export_svg(self.world, grid, land, hydro,
                          SimpleNamespace(cradles=[]), None,
                          SimpleNamespace(roads=[]), {}, elevation=elevation)
        markup = Path(path).read_text(encoding="utf-8")
        # Exactly one rect: the ocean background. The old exporter emitted one
        # per run of land cells, which zooms to squares.
        self.assertEqual(markup.count("<rect"), 1)
        self.assertIn('class="ocean"', markup)
        # The fixture is a single island, so one land path — but it must be a
        # path, never a rect.
        self.assertGreaterEqual(markup.count('<path d='), 1)
        self.assertIn('class="land"', markup)
        self.assertNotIn('<rect', markup.split('id="layer-landmasses"')[1])

    def test_a_stale_rectangle_sheet_is_detected_and_a_traced_one_is_not(self):
        from world.upsample import render_saved_svg, svg_needs_rebuild

        vectors = Path(self.world) / "vectors"
        vectors.mkdir(exist_ok=True)
        stale = vectors / "world_map.svg"
        stale.write_text(
            '<svg>' + '<rect class="land"/>' * 400 + '</svg>', encoding="utf-8")
        self.assertTrue(svg_needs_rebuild(self.world))

        render_saved_svg(self.world)
        self.assertFalse(svg_needs_rebuild(self.world))

    def test_a_missing_sheet_counts_as_needing_a_rebuild(self):
        from world.upsample import svg_needs_rebuild

        self.assertTrue(svg_needs_rebuild(self.world))

    def test_contours_close_their_loops(self):
        from world.export import _contour_paths

        field = np.zeros((24, 24))
        field[8:16, 8:16] = 1.0
        paths = _contour_paths(field, 0.5, 1.0, 1.0)
        self.assertTrue(paths)
        self.assertTrue(any(item.strip().endswith("Z") for item in paths))

    def test_the_vector_sheet_is_offered_as_a_map_view(self):
        from world.map_catalog import build_map_catalog

        catalog = build_map_catalog("world_test", self.world)
        view = next(row for row in catalog["views"]
                    if row["id"] == "vector_sheet")
        self.assertTrue(view["available"])
        self.assertEqual(view["group"], "cartography")
        self.assertFalse(view["inspectable"])
        self.assertIn("export/svg", view["url"])


class RebuiltSheetCompletenessTests(unittest.TestCase):
    """A rebuilt sheet must not be a worse map than the one it replaced."""

    def test_reaches_are_reconstructed_from_the_persisted_graph(self):
        import json
        import tempfile

        from world.sphere import Grid
        from world.upsample import saved_river_reaches

        with tempfile.TemporaryDirectory() as world:
            Path(world, "hydrology_graph.json").write_text(json.dumps({
                "river_reaches": [
                    {"id": 1, "stream_order": 3,
                     "start": {"row": 10, "column": 20},
                     "end": {"row": 11, "column": 22}},
                    # A degenerate reach has nothing to draw.
                    {"id": 2, "stream_order": 1,
                     "start": {"row": 5, "column": 5},
                     "end": {"row": 5, "column": 5}},
                    # A malformed one must be skipped, not crash the rebuild.
                    {"id": 3, "start": 7, "end": 9},
                ],
            }), encoding="utf-8")
            reaches = saved_river_reaches(world, Grid(64, 32, 6100.0))

        self.assertEqual(len(reaches), 1)
        self.assertEqual(reaches[0]["stream_order"], 3)
        course = reaches[0]["geometry_xy"]
        # The course runs from the start cell's centre to the end cell's.
        self.assertEqual(course[0], [20.5, 10.5])
        self.assertEqual(course[-1], [22.5, 11.5])
        self.assertGreaterEqual(len(course), 2)

    def test_reconstructed_reaches_follow_scaled_map_coordinates(self):
        import json
        import tempfile

        from world.sphere import Grid
        from world.upsample import saved_river_reaches

        with tempfile.TemporaryDirectory() as world:
            Path(world, "hydrology_graph.json").write_text(json.dumps({
                "river_reaches": [{
                    "id": 1,
                    "start": {"row": 4, "column": 6},
                    "end": {"row": 7, "column": 11},
                }],
            }), encoding="utf-8")
            reaches = saved_river_reaches(
                world, Grid(256, 128, 6100.0), scale=4)

        course = reaches[0]["geometry_xy"]
        self.assertEqual(course[0], [26.0, 18.0])
        self.assertEqual(course[-1], [46.0, 30.0])

    def test_a_world_without_a_hydrology_graph_rebuilds_without_rivers(self):
        import tempfile

        from world.sphere import Grid
        from world.upsample import saved_river_reaches

        with tempfile.TemporaryDirectory() as world:
            self.assertEqual(saved_river_reaches(world, Grid(64, 32, 6100.0)), [])


class ContourTrimTests(unittest.TestCase):
    """Sub-pixel shapes cost bytes and carry nothing."""

    def test_a_shape_smaller_than_one_output_pixel_is_dropped(self):
        from world.export import _contour_paths

        field = np.zeros((64, 64))
        field[30:34, 30:34] = 1.0      # visible at scale 1
        field[10, 10] = 1.0            # a single cell, invisible when shrunk
        big = _contour_paths(field, 0.5, 1.0, 1.0)
        tiny = _contour_paths(field, 0.5, 0.05, 0.05)
        self.assertGreater(len(big), len(tiny))

    def test_coordinates_are_written_to_one_decimal(self):
        from world.export import _contour_paths

        field = np.zeros((32, 32))
        field[8:24, 8:24] = 1.0
        path = _contour_paths(field, 0.5, 3.0, 3.0)[0]
        for number in re.findall(r"-?\d+\.(\d+)", path):
            self.assertLessEqual(len(number), 1)


def test_svg_contours_reuse_only_unchanged_crossing_samples(tmp_path, monkeypatch):
    from world import export
    from world.publication_cache import ResultMemo

    field = np.full((6, 8), -5.0)
    field[1:5, 2:6] = 10.0
    memo = ResultMemo(tmp_path, 'test-contours', identity='test')
    expected = export._verified_contours(memo, field, 0., 10., 10.)
    called = []
    trace = export._contour_paths

    def traced(*args):
        called.append(True)
        return trace(*args)

    monkeypatch.setattr(export, '_contour_paths', traced)
    field[2, 3] = 20.
    assert export._verified_contours(memo, field, 0., 10., 10.) == expected
    assert not called
    field[1, 3] = 2.
    assert export._verified_contours(memo, field, 0., 10., 10.) != expected
    assert called == [True]
