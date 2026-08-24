"""Regression coverage for the dashboard's complete generated-map library."""

import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from world.map_catalog import build_map_catalog


def _png(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", (8, 4), (30, 60, 90)).save(path)


class MapCatalogTests(unittest.TestCase):
    def test_catalog_lists_seasons_winds_and_missing_legacy_products(self):
        with tempfile.TemporaryDirectory() as world_dir:
            for filename in (
                "01_relief.png",
                "13_seasonal_temperature.png",
                "14_seasonal_precipitation.png",
                "15_winds_1_midwinter.png",
            ):
                _png(os.path.join(world_dir, filename))

            catalog = build_map_catalog("world_test", world_dir)
            views = {view["id"]: view for view in catalog["views"]}

            self.assertTrue(views["relief"]["available"])
            self.assertTrue(views["seasonal_temperature"]["available"])
            self.assertTrue(views["seasonal_precipitation"]["available"])
            self.assertTrue(views["wind_midwinter"]["available"])
            self.assertFalse(views["wind_spring"]["available"])
            self.assertFalse(views["atlas_world"]["available"])
            self.assertFalse(views["seasonal_temperature"]["inspectable"])
            self.assertEqual(views["seasonal_temperature"]["layout"],
                             "seasonal-panel")

    def test_catalog_derives_rainfall_and_enumerates_styles_atlas_and_projection(self):
        with tempfile.TemporaryDirectory() as world_dir:
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros((4, 8), dtype=np.float32),
                land=np.ones((4, 8), dtype=bool),
                precip_annual=np.full((4, 8), 725.0, dtype=np.float32),
            )
            _png(os.path.join(world_dir, "styles", "style_modern.png"))
            _png(os.path.join(world_dir, "plates", "00-world.png"))
            _png(os.path.join(world_dir, "plates", "11-north-reach.png"))
            _png(os.path.join(
                world_dir, "projections", "mercator", "01_relief.png"))

            catalog = build_map_catalog("world_test", world_dir)
            views = {view["id"]: view for view in catalog["views"]}

            self.assertTrue(views["precipitation"]["available"])
            self.assertTrue(views["precipitation"]["url"].endswith(
                "/rainfall-bands"))
            self.assertTrue(views["style_modern"]["available"])
            self.assertTrue(views["style_ink"]["available"])
            self.assertTrue(views["style_political"]["available"])
            self.assertIn("atlas_00_world", views)
            self.assertIn("atlas_11_north_reach", views)
            self.assertTrue(any(
                view["group"] == "projections" and view["available"]
                for view in catalog["views"]))

    def test_studio_maps_route_returns_catalog_contract(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            _png(os.path.join(world_dir, "01_relief.png"))
            with patch.object(studio, "WORLDS_DIR", root):
                handler = studio.StudioHandler.__new__(studio.StudioHandler)
                handler.path = "/api/worlds/world_test/maps"
                captured = {}
                handler._send_json = lambda data, status=200: captured.update(
                    data=data, status=status)
                with patch.object(
                    studio.StudioHandler, "_trusted_host", return_value=True
                ):
                    handler.do_GET()

            self.assertEqual(captured["status"], 200)
            self.assertEqual(captured["data"]["schema_version"], 1)
            self.assertGreater(captured["data"]["total_count"], 20)
            self.assertTrue(any(
                view["id"] == "seasonal_temperature"
                for view in captured["data"]["views"]))


if __name__ == "__main__":
    unittest.main()
