"""Regression coverage for community-requested inspection and import tools."""

import json
import os
import re
import tempfile
from pathlib import Path
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from world.cell_inspector import CELL_RESPONSE_SCHEMA_VERSION, inspect_world_cell
from world.climate import Climate
from world.config import CONFIG
from world.hydrology import Hydrology
from world.render import (
    PRECIPITATION_BANDS_FILENAME,
    PRECIPITATION_LEGACY_FILENAME,
    PRECIPITATION_BOUNDS_MM,
    PRECIPITATION_COLORS,
    _river_overlay,
    precipitation_color_scale,
    render_precipitation,
    render_precipitation_products,
)
from world.projection import render_saved_precipitation
from world.sphere import Grid
from world.terrain_import import import_heightfield


class FeedbackFeatureTests(unittest.TestCase):
    def test_cell_inspector_client_accepts_the_server_schema(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "web" / "app.js").read_text(encoding="utf-8")
        inspector = (root / "web" / "cell-inspector.js").read_text(
            encoding="utf-8")
        match = re.search(
            r"const CELL_RESPONSE_SCHEMA_VERSION = (\d+);", source)
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1)), CELL_RESPONSE_SCHEMA_VERSION)
        composition = (root / "web" / "app-world-inspection.js").read_text(encoding="utf-8")
        self.assertIn(
            "cellResponseSchemaVersion: CELL_RESPONSE_SCHEMA_VERSION", composition)
        self.assertIn(
            "Number(data.schema_version || 0) > schemaVersion",
            inspector,
        )

    def test_studio_routes_return_cell_contract_and_banded_rainfall(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            shape = (4, 8)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
                precip_annual=np.full(shape, 725.0, dtype=np.float32),
            )
            with patch("world.paths.worlds_root", lambda: Path(root)):
                handler = studio.StudioHandler.__new__(studio.StudioHandler)
                # A request has a method and a server since 1f8a6206 checks
                # the desktop window key, as the other handler tests set.
                handler.command = "GET"
                handler.server = SimpleNamespace(atlas_window_key="")
                handler.path = "/api/worlds/world_test/cell?lat=0&lon=0"
                captured = {}
                handler._send_json = lambda data, status=200: captured.update(
                    data=data, status=status)
                with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
                    handler.do_GET()
                self.assertEqual(captured["status"], 200)
                self.assertEqual(
                    captured["data"]["schema_version"],
                    CELL_RESPONSE_SCHEMA_VERSION,
                )
                self.assertIn("coordinates", captured["data"])
                self.assertIn("surface", captured["data"])

                with open(os.path.join(world_dir, "overrides.json"), "w") as handle:
                    json.dump({"elevation_nudges": [{
                        "lat": 0, "lon": 0, "radius_km": 100,
                        "mode": "delta", "delta_m": 500,
                    }], "custom_pois": []}, handle)
                captured.clear()
                handler.path = "/api/worlds/world_test/edits"
                with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
                    handler.do_GET()
                self.assertEqual(captured["status"], 200)
                self.assertEqual(captured["data"]["schema_version"], 2)
                self.assertEqual(len(captured["data"]["operations"]), 1)
                self.assertTrue(
                    captured["data"]["operations"][0]["id"].startswith(
                        "edit_legacy_"))

                handler.path = "/api/worlds/world_test/rainfall-bands"
                sent_files = []
                handler._send_file = lambda path, **_kwargs: sent_files.append(path)
                with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
                    handler.do_GET()
                self.assertEqual(len(sent_files), 1)
                self.assertEqual(
                    os.path.basename(sent_files[0]), PRECIPITATION_BANDS_FILENAME)
                self.assertTrue(os.path.isfile(sent_files[0]))

    def test_cell_inspector_maps_coordinates_and_reads_legacy_safe_fields(self):
        with tempfile.TemporaryDirectory() as root:
            shape = (4, 8)
            elevation = np.arange(32, dtype=np.float32).reshape(shape)
            np.savez_compressed(
                os.path.join(root, "world_data.npz"), elevation=elevation,
                land=np.ones(shape, bool), biome_id=np.zeros(shape, np.int16),
                realm=np.zeros(shape, np.int16), plate_id=np.zeros(shape, np.int16),
                boundary_type=np.zeros(shape, np.int8),
                physiographic_region=np.zeros(shape, np.int16),
                farming_potential=np.full(shape, 0.65, np.float32),
                farming_origin=np.zeros(shape, np.int16),
                wild_crop_count=np.full(shape, 5, np.int16),
                temp_annual=np.full(shape, 15.0, np.float32),
                temp_warmest=np.full(shape, 25.0, np.float32),
                temp_coldest=np.full(shape, 5.0, np.float32),
                precip_annual=np.full(shape, 800.0, np.float32),
                aridity=np.full(shape, 1.5, np.float32),
                season_midwinter_temperature=np.full(shape, 5.0, np.float32),
                season_spring_temperature=np.full(shape, 15.0, np.float32),
                season_midsummer_temperature=np.full(shape, 25.0, np.float32),
                season_autumn_temperature=np.full(shape, 15.0, np.float32),
                season_midwinter_precip_raw=np.ones(shape, np.float32),
                season_spring_precip_raw=np.ones(shape, np.float32),
                season_midsummer_precip_raw=np.ones(shape, np.float32),
                season_autumn_precip_raw=np.ones(shape, np.float32),
                aquifer_id=np.zeros(shape, np.int16),
                depth_to_water_m=np.full(shape, 18.0, np.float32),
                aquifer_thickness_m=np.full(shape, 420.0, np.float32))
            with open(os.path.join(root, "world_summary.json"), "w") as handle:
                json.dump({"names": {"realms": {"C1": "Aster"}}}, handle)
            with open(os.path.join(root, "physiography.json"), "w") as handle:
                json.dump({"regions": [{
                    "id": "phys_0000", "name": "Green March",
                    "label": "temperate plain", "landform": "plain",
                    "character": "temperate", "area_km2": 1200.0,
                    "relief_m": 75.0,
                }]}, handle)
            with open(os.path.join(root, "domestication.json"), "w") as handle:
                json.dump({
                    "influenced_hearths": True,
                    "crops": [{
                        "id": "winter_cereal", "name": "Winter cereal",
                    }],
                    "centres": [{
                        "id": "cradle_00", "row": 0, "column": 0,
                        "latitude_deg": 67.5, "longitude_deg": -157.5,
                        "founder_crops": ["winter_cereal"],
                        "roles": ["staple"], "package_strength": 0.65,
                        "habitat_mosaic": 0.8,
                    }],
                }, handle)
            with open(os.path.join(root, "aquifers.json"), "w") as handle:
                json.dump({"aquifers": [{
                    "id": "aq_0000", "renewable": False,
                    "supports_arid_settlement": True,
                    "area_km2": 125000.0, "stored_water_km3": 850.0,
                    "annual_recharge_km3": 0.2, "productivity": 0.72,
                    "estimated_well_yield_m3_day": 440.0,
                }]}, handle)
            cell = inspect_world_cell(root, 67.5, -157.5)
            self.assertEqual(cell["schema_version"], CELL_RESPONSE_SCHEMA_VERSION)
            self.assertEqual(cell["coordinates"]["row"], 0)
            self.assertEqual(cell["coordinates"]["column"], 0)
            self.assertEqual(cell["civilization"]["realm"], "Aster")
            self.assertEqual(cell["ecology"]["biome"], "Open ocean")
            self.assertEqual(cell["natural_region"]["name"], "Green March")
            self.assertEqual(cell["natural_region"]["area_km2"], 1200.0)
            feature_types = {
                feature["type"] for feature in cell["editable_features"]
            }
            self.assertIn("plain", feature_types)
            self.assertIn("biome", feature_types)
            self.assertIn("land", feature_types)
            self.assertEqual(cell["domestication"]["wild_crop_count"], 5)
            self.assertEqual(
                cell["domestication"]["first_origin"]["number"], 1)
            self.assertEqual(
                cell["domestication"]["local_cradle"]["founder_crops"],
                ["Winter cereal"])
            self.assertTrue(
                cell["domestication"]["influenced_settlement"])
            self.assertEqual(cell["climate"]["koppen"]["code"], "Cfa")
            self.assertEqual(cell["climate"]["temperature_annual_c"], 15.0)
            self.assertEqual(cell["hydrology"]["aquifer"]["id"], "aq_0000")
            self.assertFalse(cell["hydrology"]["aquifer"]["renewable"])
            self.assertEqual(cell["hydrology"]["depth_to_water_m"], 18.0)
            self.assertEqual(cell["hydrology"]["aquifer_thickness_m"], 420.0)

    def test_land_water_import_preserves_dark_border_ink_as_land(self):
        with tempfile.TemporaryDirectory() as root:
            rgb = np.zeros((40, 80, 3), np.uint8)
            rgb[:] = (20, 80, 180)
            rgb[8:32, 16:64] = 255
            rgb[19:21, 16:64] = 20
            source = os.path.join(root, "source.png")
            Image.fromarray(rgb).save(source)
            cfg = replace(
                CONFIG, width=80, height=40, out_dir=root,
                terrain_heightmap_path=source, terrain_image_mode="auto")
            reference = np.linspace(-5000.0, 5000.0, 80)[None, :]
            reference = np.repeat(reference, 40, axis=0)
            imported = import_heightfield(
                cfg, Grid(cfg.width, cfg.height, cfg.radius_km),
                reference_elevation=reference)
            self.assertEqual(
                imported.report["mapping"]["applied_image_mode"], "land-water")
            self.assertTrue(imported.land[20, 30])
            self.assertFalse(imported.land[3, 3])
            self.assertGreater(
                float(np.ptp(imported.elevation[imported.land])), 1000.0)
            self.assertTrue(os.path.isfile(os.path.join(
                root, "terrain_import.json")))

    def test_target_ice_cover_is_explicit_and_reproducible(self):
        grid = Grid(80, 40, CONFIG.radius_km)
        land = grid.xyz[..., 0] > 0.35
        elevation = np.where(land, 250.0, -3500.0)
        cfg = replace(
            CONFIG, width=80, height=40, heat_transport_passes=3,
            target_ice_fraction=0.25)
        climate = Climate(grid, cfg, elevation, land)
        climate._precompute_annual()
        self.assertAlmostEqual(climate.realized_ice_fraction, 0.25, places=5)
        self.assertNotEqual(climate.ice_target_temperature_offset_c, 0.0)

    def test_river_overlay_is_antialiased_and_seam_safe(self):
        grid = Grid(80, 40, CONFIG.radius_km)
        # One normal path and one crossing the wrapped 79/0 seam.
        path = np.array([20 * 80 + x for x in range(5, 76)], dtype=np.int64)
        seam = np.array([18 * 80 + x for x in (77, 78, 79, 0, 1, 2)],
                        dtype=np.int64)
        hydro = SimpleNamespace(
            river_branches=[{"path": path}, {"path": seam}],
            rivers=[{"path": path, "drainage_km2": 250000.0}])
        overlay = _river_overlay(grid, hydro, CONFIG)
        alpha = np.asarray(overlay)[:, :, 3]
        self.assertEqual(overlay.size, (80, 40))
        self.assertGreater(int((alpha > 0).sum()), len(path))
        self.assertTrue((alpha[:, :4] > 0).any())
        self.assertTrue((alpha[:, -4:] > 0).any())

    def test_river_overlay_never_paints_across_lakes(self):
        grid = Grid(80, 40, CONFIG.radius_km)
        row = 20
        path = np.array([row * grid.w + x for x in range(8, 72)], dtype=np.int64)
        lake = np.zeros((grid.h, grid.w), dtype=bool)
        lake[row - 2:row + 3, 32:48] = True
        hydro = SimpleNamespace(
            river_branches=[{"path": path}],
            rivers=[{"path": path, "drainage_km2": 250000.0}],
            lake=lake,
            salt_pan=np.zeros_like(lake),
        )
        alpha = np.asarray(_river_overlay(grid, hydro, CONFIG))[:, :, 3]
        self.assertFalse((alpha[row, 34:46] > 0).any())
        self.assertTrue((alpha[row, 10:28] > 0).any())
        self.assertTrue((alpha[row, 52:70] > 0).any())

    def test_hydrology_slope_uses_metres_per_metre(self):
        grid = Grid(80, 40, CONFIG.radius_km)
        shape = (grid.h, grid.w)
        elevation = np.zeros(shape, dtype=float)
        row, col = grid.h // 2, grid.w // 2
        elevation[row, col] = 100.0
        hydro = Hydrology(
            grid, replace(CONFIG, width=grid.w, height=grid.h), elevation,
            np.ones(shape, bool), np.ones(shape), np.ones(shape))
        hydro.run(erosion_passes=0)

        expected = 100.0 / (float(grid.dlon_km[row, col]) * 1000.0)
        self.assertAlmostEqual(float(hydro.max_slope[row, col]), expected, places=8)
        self.assertLess(float(hydro.max_slope[row, col]), 0.01)
        # A flat world with one low hill has no channel worth drawing.
        self.assertFalse(hydro.is_river.any())

    def test_precipitation_scale_uses_fixed_physical_bands(self):
        cmap, norm = precipitation_color_scale()
        below = PRECIPITATION_BOUNDS_MM[:-1] + 0.1
        indices = np.asarray(norm(below), dtype=int)
        self.assertEqual(indices.tolist(), list(range(len(PRECIPITATION_COLORS))))
        self.assertEqual(int(norm(np.array([25.0]))[0]), 1)
        self.assertEqual(int(norm(np.array([10006.0]))[0]), len(PRECIPITATION_COLORS))
        self.assertEqual(cmap.N, len(PRECIPITATION_COLORS))

    def test_precipitation_renderer_writes_a_labelled_categorical_map(self):
        with tempfile.TemporaryDirectory() as root:
            grid = Grid(80, 40, CONFIG.radius_km)
            land = grid.xyz[..., 0] > -0.2
            rainfall = np.linspace(0.0, 5200.0, grid.w)[None, :]
            rainfall = np.repeat(rainfall, grid.h, axis=0)
            target = os.path.join(root, "rainfall.png")

            render_precipitation(grid, land, rainfall, target)

            image = Image.open(target)
            self.assertGreater(image.width, 1000)
            self.assertGreater(image.height, 700)
            self.assertGreater(len(image.convert("RGB").getcolors(maxcolors=1_000_000)),
                               len(PRECIPITATION_COLORS))

    def test_saved_world_rebuilds_versioned_rainfall_and_legacy_alias(self):
        with tempfile.TemporaryDirectory() as root:
            shape = (20, 40)
            land = np.ones(shape, dtype=bool)
            rainfall = np.repeat(
                np.linspace(0.0, 5200.0, shape[1])[None, :], shape[0], axis=0)
            np.savez_compressed(
                os.path.join(root, "world_data.npz"),
                elevation=np.zeros(shape, dtype=np.float32),
                land=land,
                precip_annual=rainfall.astype(np.float32),
            )
            with open(
                os.path.join(root, "world_config.json"), "w", encoding="utf-8"
            ) as handle:
                json.dump({"radius_km": 6100.0}, handle)

            versioned = render_saved_precipitation(root)
            legacy = os.path.join(root, PRECIPITATION_LEGACY_FILENAME)

            self.assertEqual(os.path.basename(versioned), PRECIPITATION_BANDS_FILENAME)
            self.assertTrue(os.path.isfile(legacy))
            with open(versioned, "rb") as current, open(legacy, "rb") as compatible:
                self.assertEqual(current.read(), compatible.read())

    def test_precipitation_product_writer_uses_versioned_filename(self):
        with tempfile.TemporaryDirectory() as root:
            grid = Grid(40, 20, CONFIG.radius_km)
            land = np.ones((grid.h, grid.w), dtype=bool)
            rainfall = np.full((grid.h, grid.w), 725.0)

            versioned = render_precipitation_products(grid, land, rainfall, root)

            self.assertEqual(os.path.basename(versioned), PRECIPITATION_BANDS_FILENAME)
            legacy = os.path.join(root, PRECIPITATION_LEGACY_FILENAME)
            first = [os.stat(path) for path in (versioned, legacy)]
            render_precipitation_products(grid, land, rainfall, root)
            for path, stamp in zip((versioned, legacy), first):
                self.assertEqual(os.stat(path).st_mtime_ns, stamp.st_mtime_ns)
                self.assertTrue(os.path.samestat(stamp, os.stat(path)))


if __name__ == "__main__":
    unittest.main()
