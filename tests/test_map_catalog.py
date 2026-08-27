"""Regression coverage for the dashboard's complete generated-map library."""

import json
import os
import tempfile
from pathlib import Path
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
            self.assertFalse(views["atlas_world_named"]["available"])
            self.assertFalse(views["atlas_world_unlabelled"]["available"])
            self.assertNotIn("create_action", views["atlas_world_unlabelled"])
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
            _png(os.path.join(
                world_dir, "plates", "00-world-unlabelled.png"))
            _png(os.path.join(world_dir, "plates", "11-north-reach.png"))
            _png(os.path.join(
                world_dir, "projections", "mercator", "01_relief.png"))

            catalog = build_map_catalog("world_test", world_dir)
            views = {view["id"]: view for view in catalog["views"]}

            self.assertTrue(views["precipitation"]["available"])
            self.assertIn("/dynamic-map?view=precipitation",
                          views["precipitation"]["url"])
            self.assertEqual(views["precipitation"]["dynamic"]["mode"],
                             "categories")
            self.assertTrue(views["style_modern"]["available"])
            self.assertTrue(views["style_ink"]["available"])
            self.assertTrue(views["style_political"]["available"])
            self.assertTrue(views["style_realms"]["available"])
            self.assertEqual(views["style_political"]["title"],
                             "Clean land & water base")
            self.assertIn("atlas_world_named", views)
            self.assertIn("atlas_world_unlabelled", views)
            self.assertEqual(views["atlas_world_named"]["title"],
                             "Illustrated world — named")
            self.assertEqual(views["atlas_world_named"]["download_name"],
                             "00-world.png")
            self.assertEqual(views["atlas_world_unlabelled"]["title"],
                             "Illustrated world — no labels")
            self.assertEqual(
                views["atlas_world_unlabelled"]["download_name"],
                "00-world-unlabelled.png")
            self.assertIn("atlas_11_north_reach", views)
            self.assertTrue(any(
                view["group"] == "projections" and view["available"]
                for view in catalog["views"]))

    def test_corrupt_numeric_archive_does_not_hide_durable_png_maps(self):
        for payload in (b"", b"PK\x03\x04incomplete"):
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as world_dir:
                    _png(os.path.join(world_dir, "01_relief.png"))
                    with open(os.path.join(world_dir, "world_data.npz"), "wb") as handle:
                        handle.write(payload)

                    catalog = build_map_catalog("world_test", world_dir)
                    views = {view["id"]: view for view in catalog["views"]}

                    self.assertTrue(views["relief"]["available"])
                    self.assertFalse(views["soils"]["available"])
                    self.assertNotIn("dynamic", views["relief"])

    def test_saved_atlas_source_offers_no_label_companion_without_resimulation(self):
        with tempfile.TemporaryDirectory() as world_dir:
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros((4, 8), dtype=np.float32),
                land=np.ones((4, 8), dtype=bool),
            )
            # A non-empty source document is required by the renderer.
            Path(world_dir, "atlas_source.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8")
            Path(world_dir, "world_summary.json").write_text(json.dumps({
                "atlas_plates": [{
                    "kind": "world", "file": "00-world",
                    "mode": "world", "region": [-80, 80, -180, 180],
                    "width_px": 1200,
                }],
            }), encoding="utf-8")
            _png(os.path.join(world_dir, "plates", "00-world.png"))

            views = {
                view["id"]: view
                for view in build_map_catalog("world_test", world_dir)["views"]
            }
            companion = views["atlas_world_unlabelled"]
            self.assertFalse(companion["available"])
            self.assertEqual(companion["create_action"]["label"],
                             "Create no-label version")
            self.assertTrue(companion["create_action"]["endpoint"].endswith(
                "/atlas/render-unlabelled"))

    def test_old_world_without_atlas_source_explains_resimulation_boundary(self):
        with tempfile.TemporaryDirectory() as world_dir:
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros((4, 8), dtype=np.float32),
                land=np.ones((4, 8), dtype=bool),
            )
            Path(world_dir, "world_summary.json").write_text(json.dumps({
                "atlas_plates": [{"kind": "world", "file": "00-world"}],
            }), encoding="utf-8")
            _png(os.path.join(world_dir, "plates", "00-world.png"))

            companion = next(
                view for view in build_map_catalog("world_test", world_dir)["views"]
                if view["id"] == "atlas_world_unlabelled")
            self.assertFalse(companion["available"])
            self.assertNotIn("create_action", companion)
            self.assertIn("re-simulate", companion["description"])

    def test_studio_maps_route_returns_catalog_contract(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            _png(os.path.join(world_dir, "01_relief.png"))
            with patch("world.paths.worlds_root", lambda: Path(root)):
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
            self.assertEqual(captured["data"]["schema_version"], 5)
            self.assertGreater(captured["data"]["total_count"], 20)
            self.assertTrue(any(
                view["id"] == "seasonal_temperature"
                for view in captured["data"]["views"]))

    def test_studio_maps_route_returns_json_service_error(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            with patch("world.paths.worlds_root", lambda: Path(root)), patch.object(
                studio, "build_map_catalog", side_effect=EOFError("archive incomplete")
            ):
                handler = studio.StudioHandler.__new__(studio.StudioHandler)
                handler.path = "/api/worlds/world_test/maps"
                captured = {}
                handler._send_json = lambda data, status=200: captured.update(
                    data=data, status=status)
                with patch.object(
                    studio.StudioHandler, "_trusted_host", return_value=True
                ):
                    handler.do_GET()

            self.assertEqual(captured["status"], 503)
            self.assertEqual(captured["data"]["world_id"], "world_test")
            self.assertIn("temporarily unavailable", captured["data"]["error"])

    def test_catalog_exposes_filterable_soil_bedrock_and_resource_views(self):
        from world.resources import RESOURCE_KEYS

        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            fields = {
                "elevation": np.zeros(shape, dtype=np.float32),
                "land": np.ones(shape, dtype=bool),
                "soil_id": np.ones(shape, dtype=np.int16),
                "bedrock_id": np.ones(shape, dtype=np.int16),
                "is_river": np.zeros(shape, dtype=bool),
                "drainage_km2": np.ones(shape, dtype=np.float32),
                "lake": np.zeros(shape, dtype=bool),
            }
            fields.update({
                f"resource_{key}": np.full(shape, 0.4, dtype=np.float32)
                for key in RESOURCE_KEYS
            })
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)

            views = {
                view["id"]: view
                for view in build_map_catalog("world_test", world_dir)["views"]
            }
            self.assertTrue(views["soils"]["available"])
            self.assertTrue(views["bedrock"]["available"])
            self.assertTrue(views["resources"]["available"])
            self.assertIn("rivers", {
                row["key"] for row in views["bedrock"]["dynamic"]["overlays"]
            })
            resource_colours = {
                row["key"]: row["color"]
                for row in views["resources"]["dynamic"]["categories"]
            }
            self.assertNotEqual(resource_colours["iron"],
                                resource_colours["geothermal"])


if __name__ == "__main__":
    unittest.main()
