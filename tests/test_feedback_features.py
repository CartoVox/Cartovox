"""Regression coverage for community-requested inspection and import tools."""

import json
import os
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world.cell_inspector import inspect_world_cell
from world.climate import Climate
from world.config import CONFIG
from world.hydrology import Hydrology
from world.render import (
    PRECIPITATION_BOUNDS_MM,
    PRECIPITATION_COLORS,
    _river_overlay,
    precipitation_color_scale,
    render_precipitation,
)
from world.sphere import Grid
from world.terrain_import import import_heightfield


class FeedbackFeatureTests(unittest.TestCase):
    def test_cell_inspector_maps_coordinates_and_reads_legacy_safe_fields(self):
        with tempfile.TemporaryDirectory() as root:
            shape = (4, 8)
            elevation = np.arange(32, dtype=np.float32).reshape(shape)
            np.savez_compressed(
                os.path.join(root, "world_data.npz"), elevation=elevation,
                land=np.ones(shape, bool), biome_id=np.zeros(shape, np.int16),
                realm=np.zeros(shape, np.int16), plate_id=np.zeros(shape, np.int16),
                boundary_type=np.zeros(shape, np.int8))
            with open(os.path.join(root, "world_summary.json"), "w") as handle:
                json.dump({"names": {"realms": {"C1": "Aster"}}}, handle)
            cell = inspect_world_cell(root, 67.5, -157.5)
            self.assertEqual(cell["coordinates"]["row"], 0)
            self.assertEqual(cell["coordinates"]["column"], 0)
            self.assertEqual(cell["civilization"]["realm"], "Aster")
            self.assertEqual(cell["ecology"]["biome"], "Open ocean")
            self.assertIsNone(cell["climate"]["temperature_annual_c"])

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

    def test_hydrology_slope_uses_metres_per_metre(self):
        grid = Grid(80, 40, CONFIG.radius_km)
        shape = (grid.h, grid.w)
        elevation = np.zeros(shape, dtype=float)
        row, col = grid.h // 2, grid.w // 2
        elevation[row, col] = 100.0
        hydro = Hydrology(
            grid, replace(CONFIG, width=grid.w, height=grid.h), elevation,
            np.ones(shape, bool), np.ones(shape), np.ones(shape))
        hydro.filled = elevation
        hydro.flow_directions()

        expected = 100.0 / (float(grid.dlon_km[row, col]) * 1000.0)
        self.assertAlmostEqual(float(hydro.max_slope[row, col]), expected, places=8)
        self.assertLess(float(hydro.max_slope[row, col]), 0.01)

        hydro.drainage_km2 = np.asarray(grid.cell_area_km2, dtype=float).copy()
        hydro.discharge_m3yr = np.ones(shape)
        hydro.trace_rivers()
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


if __name__ == "__main__":
    unittest.main()
