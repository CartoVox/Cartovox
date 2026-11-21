"""Regression coverage for the dashboard's complete generated-map library."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from world.map_catalog import build_map_catalog
from tests.test_scaled_map_api import _handler


def _png(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", (8, 4), (30, 60, 90)).save(path)


class MapCatalogTests(unittest.TestCase):
    def test_catalog_and_relief_import_without_loading_pyplot(self):
        with tempfile.TemporaryDirectory() as config_dir:
            result = subprocess.run(
                [sys.executable, "-c", (
                    "import sys; "
                    "from world.map_catalog import build_map_catalog; "
                    "from world.render import render_relief; "
                    "assert 'matplotlib.pyplot' not in sys.modules; "
                    "assert 'matplotlib.font_manager' not in sys.modules"
                )],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "MPLCONFIGDIR": config_dir},
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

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
            self.assertEqual(views["relief"]["resolution"]["mode"],
                             "original_only")
            self.assertFalse(views["relief"]["resolution"]["selector"])
            self.assertEqual(
                views["seasonal_temperature"]["resolution"]["product_kind"],
                "composite")
            self.assertEqual(
                views["atlas_world_named"]["resolution"]["mode"],
                "unavailable")

    def test_catalog_derives_rainfall_and_enumerates_styles_atlas_and_projection(self):
        with tempfile.TemporaryDirectory() as world_dir:
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros((4, 8), dtype=np.float32),
                land=np.ones((4, 8), dtype=bool),
                precip_annual=np.full((4, 8), 725.0, dtype=np.float32),
                is_river=np.zeros((4, 8), dtype=bool),
                lake=np.zeros((4, 8), dtype=bool),
            )
            _png(os.path.join(world_dir, "styles", "style_modern.png"))
            _png(os.path.join(world_dir, "plates", "00-world.png"))
            _png(os.path.join(
                world_dir, "plates", "00-world-unlabelled.png"))
            _png(os.path.join(world_dir, "plates", "11-north-reach.png"))
            _png(os.path.join(
                world_dir, "plates", "11-north-reach-unlabelled.png"))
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
            self.assertEqual(views["atlas_world_named"]["source_file"],
                             "00-world")
            self.assertEqual(views["atlas_world_unlabelled"]["source_file"],
                             "00-world")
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
            self.assertIn("atlas_11_north_reach_unlabelled", views)
            self.assertEqual(
                views["atlas_11_north_reach_unlabelled"]["variant"],
                "unlabelled")
            self.assertEqual(
                views["atlas_11_north_reach_unlabelled"]["source_file"],
                "11-north-reach")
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
                    self.assertEqual(
                        views["relief"]["resolution"]["reason"],
                        "numerical_archive_unreadable")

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
                handler = _handler("/api/worlds/world_test/maps")
                captured = {}
                handler._send_json = lambda data, status=200: captured.update(
                    data=data, status=status)
                with patch.object(
                    studio.StudioHandler, "_trusted_host", return_value=True
                ):
                    handler.do_GET()

            self.assertEqual(captured["status"], 200)
            self.assertEqual(captured["data"]["schema_version"], 42)
            self.assertEqual(
                captured["data"]["resolution_contract"]["supported_scales"],
                [1, 2, 3, 4])
            self.assertGreater(captured["data"]["total_count"], 20)
            self.assertTrue(any(
                view["id"] == "seasonal_temperature"
                for view in captured["data"]["views"]))

    def test_opening_route_matches_the_full_relief_and_prefers_the_kept_catalogue(self):
        from studio_routes.world_reference_reads import get_maps

        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            np.savez_compressed(
                Path(world_dir, "world_data.npz"),
                elevation=np.zeros(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
            )
            _png(Path(world_dir, "01_relief.png"))
            Path(world_dir, "presentation.json").write_text(
                json.dumps({"projection": "equirectangular"}), encoding="utf-8")
            opening_query = {"part": ["opening"]}
            with patch("world.map_catalog.build_map_catalog",
                       side_effect=AssertionError("opening must not build the full record")):
                opening = get_maps("world_test", world_dir, opening_query, {}).body
            self.assertEqual(opening["record_part"], "opening")
            self.assertEqual([row["id"] for row in opening["views"]], ["relief"])
            self.assertEqual([row["id"] for row in opening["groups"]], ["terrain"])

            full = get_maps("world_test", world_dir, {}, {}).body
            self.assertNotIn("record_part", full)
            self.assertGreater(full["total_count"], 20)
            self.assertEqual(opening["presentation"], full["presentation"])
            relief, = opening["views"]
            full_relief = next(row for row in full["views"] if row["id"] == "relief")
            for field in ("id", "title", "available", "url", "original_url",
                          "projection", "resolution", "contract", "turnable"):
                self.assertEqual(relief[field], full_relief[field], field)
            self.assertIn("world_revision=", relief["url"])
            self.assertIn("&rev=", relief["url"])
            self.assertTrue(relief["resolution"]["tiles"]["revision"])

            from world.manifest import json_safe
            with patch("world.map_catalog.build_opening_map_catalog",
                       side_effect=AssertionError("the complete record is already kept")):
                self.assertEqual(get_maps("world_test", world_dir, opening_query, {}).body,
                                 json_safe(full))

    def test_opening_route_falls_back_when_relief_is_not_the_home_picture(self):
        from studio_routes.world_reference_reads import get_maps

        for case in ("authored_home", "missing_relief", "region_home"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as world_dir:
                if case != "missing_relief":
                    _png(Path(world_dir, "01_relief.png"))
                if case == "authored_home":
                    _png(Path(world_dir, "imported_map.png"))
                    Path(world_dir, "presentation.json").write_text(
                        json.dumps({"home_view": "imported_map"}), encoding="utf-8")
                if case == "region_home":
                    from world.manifest import update_manifest
                    update_manifest(world_dir, {"region_world": {"region": "home", "level": "hd"}})

                answer = get_maps("world_test", world_dir, {"part": ["opening"]}, {}).body
                self.assertNotIn("record_part", answer)
                self.assertGreater(answer["total_count"], 20)
                if case == "authored_home":
                    self.assertEqual(answer["presentation"]["home_view"], "imported_map")

    def test_studio_plate_route_groups_close_sheet_lettering_variants(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            _png(os.path.join(world_dir, "plates", "01-testland.png"))
            _png(os.path.join(
                world_dir, "plates", "01-testland-unlabelled.png"))
            with patch("world.paths.worlds_root", lambda: Path(root)):
                handler = _handler("/api/worlds/world_test/plates")
                captured = {}
                handler._send_json = lambda data, status=200, **options: captured.update(
                    data=data, status=status, options=options)
                with patch.object(
                    studio.StudioHandler, "_trusted_host", return_value=True
                ):
                    handler.do_GET()

            self.assertEqual(captured["status"], 200)
            self.assertEqual(captured["options"], {
                "body_etag": True,
                "cache_control": "private, no-cache, must-revalidate"})
            self.assertEqual(captured["data"]["atlas_freshness"]["status"], "unknown")
            rows = captured["data"]["plates"]
            self.assertEqual({row["variant"] for row in rows}, {
                "named", "unlabelled"})
            self.assertEqual({row["source_file"] for row in rows}, {
                "01-testland"})
            self.assertTrue(all(row["kind"] == "continent" for row in rows))

    def test_studio_maps_route_returns_json_service_error(self):
        import studio

        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            os.makedirs(world_dir)
            with patch("world.paths.worlds_root", lambda: Path(root)), patch(
                "world.map_catalog.build_map_catalog",
                side_effect=EOFError("archive incomplete")
            ):
                handler = _handler("/api/worlds/world_test/maps")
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
                "soil_fertility": np.full(shape, 0.6, dtype=np.float32),
                "soil_depth_m": np.full(shape, 1.4, dtype=np.float32),
                "soil_drainage": np.full(shape, 0.7, dtype=np.float32),
                "soil_rockiness": np.full(shape, 0.2, dtype=np.float32),
                "soil_organic_carbon": np.full(
                    shape, 0.35, dtype=np.float32),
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
            self.assertTrue(views["soil_properties"]["available"])
            self.assertTrue(views["bedrock"]["available"])
            self.assertTrue(views["resources"]["available"])
            self.assertEqual(views["soil_properties"]["dynamic"]["mode"],
                             "variants")
            self.assertEqual(
                {row["key"] for row in
                 views["soil_properties"]["dynamic"]["variants"]},
                {"fertility", "depth", "drainage", "rockiness",
                 "organic_carbon"})
            for view_id in ("soils", "bedrock", "resources"):
                capability = views[view_id]["resolution"]
                self.assertEqual(capability["mode"], "saved_field_rerender")
                self.assertTrue(capability["selector"])
                self.assertEqual(capability["supported_scales"], [1, 2, 3, 4])
            self.assertIn("rivers", {
                row["key"] for row in views["bedrock"]["dynamic"]["overlays"]
            })
            resource_colours = {
                row["key"]: row["color"]
                for row in views["resources"]["dynamic"]["categories"]
            }
            self.assertNotEqual(resource_colours["iron"],
                                resource_colours["geothermal"])

    def test_catalog_requires_both_crust_history_fields(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            fields = {
                "elevation": np.ones(shape, dtype=np.float32),
                "land": np.ones(shape, dtype=bool),
                "surface_crust_age_myr": np.full(
                    shape, 1800.0, dtype=np.float32),
                "igneous_province_intensity": np.zeros(
                    shape, dtype=np.float32),
            }
            fields["igneous_province_intensity"][:, 2:4] = 0.8
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)

            views = {
                view["id"]: view
                for view in build_map_catalog("world_test", world_dir)["views"]
            }
            crust = views["crust_history"]
            self.assertTrue(crust["available"])
            self.assertEqual(crust["resolution"]["mode"],
                             "saved_field_rerender")
            self.assertEqual(
                [row["key"] for row in crust["dynamic"]["variants"]],
                ["crust_age", "igneous_provinces"])

            del fields["igneous_province_intensity"]
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)
            unavailable = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "crust_history")
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["resolution"]["reason"],
                             "required_saved_fields_missing")

    def test_catalog_exposes_named_natural_regions_only_with_its_report(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.ones(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
                physiographic_region=np.zeros(shape, dtype=np.int16),
            )
            report_path = Path(world_dir, "physiography.json")
            report_path.write_text(json.dumps({
                "minimum_region_km2": 1.0,
                "regions": [{
                    "id": "phys_0000", "name": "Green March",
                    "label": "temperate plain", "landform": "plain",
                    "character": "temperate", "area_km2": 100.0,
                    "centroid": {"latitude_deg": 0.0,
                                 "longitude_deg": 0.0},
                    "row_span": [0, 3],
                }],
            }), encoding="utf-8")

            view = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "natural_regions")
            self.assertTrue(view["available"])
            self.assertEqual(view["dynamic"]["categories"][0]["key"],
                             "temperate_plain")
            self.assertEqual(view["resolution"]["mode"],
                             "saved_field_rerender")

            report_path.unlink()
            unavailable = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "natural_regions")
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["resolution"]["reason"],
                             "required_saved_reports_missing")

    def test_catalog_exposes_domestication_only_with_its_report(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.ones(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
                farming_potential=np.full(shape, 0.5, dtype=np.float32),
                farming_origin=np.zeros(shape, dtype=np.int16),
                wild_crop_count=np.full(shape, 4, dtype=np.int16),
            )
            report_path = Path(world_dir, "domestication.json")
            report_path.write_text(json.dumps({
                "crops": [],
                "centres": [{
                    "id": "cradle_00", "row": 2, "column": 4,
                    "latitude_deg": 0.0, "longitude_deg": 0.0,
                    "founder_crops": [], "roles": [],
                }],
            }), encoding="utf-8")

            view = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "domestication")
            self.assertTrue(view["available"])
            self.assertEqual(view["resolution"]["mode"],
                             "saved_field_rerender")
            self.assertIn("cradles", {
                row["key"] for row in view["dynamic"]["overlays"]
            })
            self.assertEqual(view["interaction_points"], [{
                "id": "cradle_00",
                "kind": "agricultural_cradle",
                "number": 1,
                "label": "Agricultural cradle #1",
                "detail": "Open the saved farming evidence for this cell.",
                "latitude": 0.0,
                "longitude": 0.0,
                "overlay_key": "cradles",
                "inspector_section": "cell-section-story",
            }])

            report_path.unlink()
            unavailable = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "domestication")
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["resolution"]["reason"],
                             "required_saved_reports_missing")

    def test_catalog_exposes_koppen_only_with_all_saved_climate_frames(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            fields = {
                "elevation": np.ones(shape, dtype=np.float32),
                "land": np.ones(shape, dtype=bool),
                "temp_annual": np.full(shape, 18.0, dtype=np.float32),
                "temp_warmest": np.full(shape, 28.0, dtype=np.float32),
                "temp_coldest": np.full(shape, 4.0, dtype=np.float32),
                "precip_annual": np.full(shape, 800.0, dtype=np.float32),
                "aridity": np.full(shape, 1.2, dtype=np.float32),
            }
            for season, temperature in zip(
                    ("midwinter", "spring", "midsummer", "autumn"),
                    (4.0, 16.0, 28.0, 16.0)):
                fields[f"season_{season}_temperature"] = np.full(
                    shape, temperature, dtype=np.float32)
                fields[f"season_{season}_precip_raw"] = np.ones(
                    shape, dtype=np.float32)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)

            view = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "koppen")
            self.assertTrue(view["available"])
            self.assertEqual(view["resolution"]["mode"],
                             "saved_field_rerender")
            self.assertEqual(
                {row["key"] for row in view["dynamic"]["categories"]},
                {"Cfa"})

            del fields["season_autumn_precip_raw"]
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)
            unavailable = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "koppen")
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["resolution"]["reason"],
                             "required_saved_fields_missing")

    def test_seasonal_rainfall_samples_are_not_declared_in_mm(self):
        # season_*_precip_raw is the solver's rainfall before calibration: a
        # town with 933 mm a year saves samples like 0.04 / 4.7 / 0.43 / 4.7.
        # Declaring them mm/year put that unit on every map contract and
        # export manifest that names them as a source.
        from world.map_catalog import MAP_FIELD_UNITS
        for season in ("midwinter", "spring", "midsummer", "autumn"):
            unit = MAP_FIELD_UNITS[f"season_{season}_precip_raw"]
            self.assertNotIn("mm", unit)
            self.assertIn("relative", unit)
        self.assertEqual(MAP_FIELD_UNITS["precip_annual"], "mm/year")

    def test_catalog_exposes_sea_ice_on_legacy_saved_climate_fields(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            land = np.zeros(shape, dtype=bool)
            land[:, 2:6] = True
            ice = np.zeros(shape, dtype=np.float32)
            ice[:, 0] = 0.20
            ice[:, 1] = 0.70
            fields = {
                "elevation": np.where(land, 100.0, -1000.0).astype(np.float32),
                "land": land,
                "ice_fraction": ice,
                "temp_coldest": np.where(land, 5.0, -2.0).astype(np.float32),
            }
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)

            view = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "sea_ice")
            self.assertTrue(view["available"])
            self.assertEqual(
                {row["key"] for row in view["dynamic"]["categories"]},
                {"winter_fringe", "annual_partial", "annual_heavy"})

            del fields["ice_fraction"]
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), **fields)
            unavailable = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "sea_ice")
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["resolution"]["reason"],
                             "required_saved_fields_missing")

    def test_catalog_exposes_groundwater_only_with_its_body_report(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            land = np.ones(shape, dtype=bool)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.full(shape, 100.0, dtype=np.float32),
                land=land,
                aquifer_id=np.zeros(shape, dtype=np.int16),
                depth_to_water_m=np.full(shape, 35.0, dtype=np.float32),
                aquifer_thickness_m=np.full(
                    shape, 420.0, dtype=np.float32),
            )
            report_path = Path(world_dir, "aquifers.json")
            report_path.write_text(json.dumps({
                "aquifers": [{
                    "id": "aq_0000", "area_km2": 1000.0,
                    "centroid": {"latitude_deg": 0.0,
                                 "longitude_deg": 0.0},
                    "renewable": True,
                    "supports_arid_settlement": True,
                }],
            }), encoding="utf-8")

            view = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "groundwater")
            self.assertTrue(view["available"])
            self.assertEqual(view["resolution"]["mode"],
                             "saved_field_rerender")
            self.assertEqual(
                {row["key"] for row in view["dynamic"]["categories"]},
                {"renewable"})
            self.assertTrue({"labels", "arid_support"}.issubset({
                row["key"] for row in view["dynamic"]["overlays"]
            }))

            report_path.unlink()
            unavailable = next(
                row for row in build_map_catalog("world_test", world_dir)["views"]
                if row["id"] == "groundwater")
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["resolution"]["reason"],
                             "required_saved_reports_missing")

    def test_catalog_advertises_exact_rerender_dimensions_and_ground_scale(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
                biome_id=np.full(shape, 12, dtype=np.int16),
            )
            Path(world_dir, "world_config.json").write_text(json.dumps({
                "width": 8, "height": 4, "radius_km": 6100.0,
            }), encoding="utf-8")
            os.makedirs(os.path.join(world_dir, "projection_sources"))
            Image.new("RGB", (24, 12), (30, 60, 90)).save(
                os.path.join(world_dir, "01_relief.png"))
            Image.new("RGB", (32, 16), (30, 60, 90)).save(
                os.path.join(world_dir, "02_biomes.png"))

            catalog = build_map_catalog("world_test", world_dir)
            views = {view["id"]: view for view in catalog["views"]}
            relief = views["relief"]["resolution"]
            biomes = views["biomes"]["resolution"]

            self.assertEqual(catalog["schema_version"], 42)
            self.assertEqual(relief["mode"], "saved_field_rerender")
            self.assertTrue(relief["selector"])
            self.assertEqual(relief["supported_scales"], [1, 2, 3, 4])
            self.assertEqual(relief["endpoint"],
                             "/api/worlds/world_test/scaled-map")
            self.assertEqual(relief["view"], "relief")
            self.assertEqual(relief["source_dimensions"],
                             {"width": 24, "height": 12})
            self.assertEqual(relief["simulation_dimensions"],
                             {"width": 8, "height": 4})
            self.assertEqual(relief["current_scale"], 3)
            self.assertTrue(relief["current_file_above_1x"])
            self.assertAlmostEqual(relief["km_per_cell"], 4790.93, places=2)
            self.assertTrue(relief["simulation_resolution_unchanged"])
            self.assertEqual(
                relief["honesty"]["simulation"]["columns"], 8)
            self.assertEqual(
                relief["honesty"]["simulation"]["rows"], 4)
            self.assertIn("coastlines", relief["honesty"]["notice"])
            self.assertIn("rivers", relief["honesty"]["notice"])
            self.assertIn("settlements", relief["honesty"]["notice"])

            # The current biome URL is the filterable saved-field response,
            # which is one pixel per simulation cell even if a durable static
            # biome PNG was generated above 1x.
            self.assertEqual(biomes["source_dimensions"],
                             {"width": 8, "height": 4})
            self.assertEqual(biomes["current_scale"], 1)
            self.assertFalse(biomes["current_file_above_1x"])
            biome_view = views["biomes"]
            self.assertTrue(biome_view["url"].startswith(
                "/api/worlds/world_test/dynamic-map"))
            # Shown in the world's presentation, Equal Earth unless chosen
            # otherwise, and naming the build it shows so a rebuilt world
            # is a new URL the browser cannot answer from its image cache.
            self.assertTrue(biome_view["original_url"].startswith(
                "/api/worlds/world_test/file/02_biomes.png?projection=equal-earth"
                "&world_revision="))
            self.assertEqual(
                biome_view["original_download_name"], "02_biomes.png")

    def test_numeric_world_can_recover_a_missing_relief_through_the_endpoint(self):
        with tempfile.TemporaryDirectory() as world_dir:
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros((4, 8), dtype=np.float32),
                land=np.ones((4, 8), dtype=bool),
            )
            Path(world_dir, "world_config.json").write_text(json.dumps({
                "width": 8, "height": 4, "radius_km": 6100.0,
            }), encoding="utf-8")

            relief = next(
                view for view in build_map_catalog("world_test", world_dir)["views"]
                if view["id"] == "relief")
            self.assertTrue(relief["available"])
            self.assertEqual(relief["resolution"]["mode"],
                             "saved_field_rerender")
            self.assertIn("view=relief&scale=1", relief["url"])
            self.assertIn("appearance=natural", relief["url"])

    def test_every_view_declares_selector_support_and_product_kind(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
                biome_id=np.zeros(shape, dtype=np.int16),
            )
            Path(world_dir, "world_config.json").write_text(json.dumps({
                "width": 8, "height": 4, "radius_km": 6100.0,
            }), encoding="utf-8")
            _png(os.path.join(world_dir, "03_globes.png"))
            _png(os.path.join(world_dir, "04_tectonics.png"))
            _png(os.path.join(world_dir, "plates", "00-world.png"))
            _png(os.path.join(
                world_dir, "projections", "mercator", "01_relief.png"))

            views = build_map_catalog("world_test", world_dir)["views"]
            self.assertTrue(all(
                isinstance(view.get("resolution"), dict)
                and isinstance(view["resolution"].get("selector"), bool)
                and view["resolution"].get("product_kind")
                and isinstance(view["resolution"].get("honesty"), dict)
                and view["resolution"]["honesty"].get("notice")
                for view in views))
            by_id = {view["id"]: view["resolution"] for view in views}
            self.assertEqual(by_id["globes"]["product_kind"], "composite")
            self.assertEqual(by_id["tectonics"]["product_kind"], "static")
            self.assertEqual(by_id["atlas_world_named"]["product_kind"],
                             "illustrated")
            projection = next(
                capability for view_id, capability in by_id.items()
                if view_id.startswith("projection_"))
            self.assertEqual(projection["product_kind"], "projection")
            self.assertEqual(by_id["vector_sheet"]["mode"], "vector")
            self.assertTrue(by_id["vector_sheet"]["unlimited_sharpness"])
            self.assertFalse(by_id["vector_sheet"]["selector"])
            self.assertIn(
                "Vector linework stays sharp",
                by_id["vector_sheet"]["honesty"]["notice"],
            )
            self.assertIn(
                "below one saved simulation cell",
                by_id["vector_sheet"]["honesty"]["notice"],
            )

    def test_imported_heightfield_provenance_is_not_hidden_by_rerendering(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros(shape, dtype=np.float32),
                land=np.ones(shape, dtype=bool),
            )
            Path(world_dir, "world_config.json").write_text(json.dumps({
                "width": 8, "height": 4, "radius_km": 6100.0,
            }), encoding="utf-8")
            Path(world_dir, "terrain_import.json").write_text(json.dumps({
                "kind": "author-supplied heightfield foundation",
            }), encoding="utf-8")

            relief = next(
                view for view in build_map_catalog("world_test", world_dir)["views"]
                if view["id"] == "relief")["resolution"]
            self.assertEqual(relief["mode"], "saved_field_rerender")
            self.assertEqual(relief["world_source"], "imported_heightfield")
            self.assertEqual(relief["product_kind"], "imported")


if __name__ == "__main__":
    unittest.main()


class ReliefScaleTests(unittest.TestCase):
    """The relief sheet is the one durable plate with no colourbar of its own.

    Every other static product is drawn by matplotlib and ships a colourbar;
    relief is composited by hand in numpy, so it shipped none -- and it is the
    view a world opens on. Its colours mean elevation and said so nowhere.
    """

    def test_the_ramps_still_drive_the_painting_after_being_named(self):
        # The stop tables were extracted so a legend could be built from the
        # same numbers. If that extraction changed the ramp, every relief
        # sheet ever drawn would shift.
        from world.render import (LAND_RAMP, LAND_RAMP_STOPS, SEA_RAMP,
                                  SEA_RAMP_STOPS)

        for stops, ramp in ((LAND_RAMP_STOPS, LAND_RAMP),
                            (SEA_RAMP_STOPS, SEA_RAMP)):
            for value, colour in stops:
                got = ramp(np.array([[float(value)]])).reshape(3)
                self.assertEqual(tuple(int(round(c)) for c in got),
                                 tuple(colour),
                                 f"the ramp no longer passes through {value}")

    def test_relief_carries_an_elevation_key(self):
        from world.map_catalog import _relief_scale

        with tempfile.TemporaryDirectory() as world_dir:
            elevation = np.linspace(-9000.0, 6000.0, 64).reshape(8, 8)
            np.savez_compressed(os.path.join(world_dir, "world_data.npz"),
                                elevation=elevation.astype(np.float32))
            scale = _relief_scale(world_dir)

        self.assertIsNotNone(scale)
        self.assertEqual(scale["unit"], "m")
        self.assertAlmostEqual(scale["minimum"], -9000.0, places=1)
        self.assertAlmostEqual(scale["maximum"], 6000.0, places=1)
        self.assertFalse(scale["log"])
        self.assertGreater(len(scale["gradient"]), 8)

    def test_the_key_is_positioned_at_the_ramps_own_breakpoints(self):
        """Even sampling walks straight past whole bands.

        The green lowland tint spans 0 to 150 m and covers a great deal of
        land; eleven equal steps across twenty kilometres of relief skip it
        entirely, so the key omitted a colour the map is full of.
        """
        from world.map_catalog import _relief_scale
        from world.render import LAND_RAMP_STOPS

        with tempfile.TemporaryDirectory() as world_dir:
            elevation = np.linspace(-11000.0, 9000.0, 64).reshape(8, 8)
            np.savez_compressed(os.path.join(world_dir, "world_data.npz"),
                                elevation=elevation.astype(np.float32))
            scale = _relief_scale(world_dir)

        # Every stop carries its position, or the ends would be right and
        # everything between them wrong.
        for stop in scale["gradient"]:
            self.assertRegex(stop, r"^#[0-9a-f]{6} \d+(\.\d+)?%$")

        # The lowland colour is present, at sea level rather than adrift.
        lowland = "#%02x%02x%02x" % LAND_RAMP_STOPS[0][1]
        matching = [s for s in scale["gradient"] if s.startswith(lowland)]
        self.assertTrue(matching, "the sea-level land tint is missing")
        position = float(matching[0].split()[1].rstrip("%"))
        expected = (0.0 - (-11000.0)) / (9000.0 - (-11000.0)) * 100.0
        self.assertAlmostEqual(position, expected, places=1)

    def test_a_world_without_elevation_gets_no_key_rather_than_a_wrong_one(self):
        from world.map_catalog import _relief_scale

        with tempfile.TemporaryDirectory() as world_dir:
            self.assertIsNone(_relief_scale(world_dir))
            np.savez_compressed(os.path.join(world_dir, "world_data.npz"),
                                land=np.ones((4, 4), bool))
            self.assertIsNone(_relief_scale(world_dir))


class TurnableViewTests(unittest.TestCase):
    """Which sheets may have their central meridian moved.

    Turning a sheet re-draws it about a different meridian. That means
    something only for a plain drawing of the simulated grid: an atlas plate,
    a cartography style and a finished projection product all carry a frame,
    a border or lettering laid out for the meridian they open at, and turning
    one tears that furniture off the map.
    """

    def test_only_the_four_simulated_groups_may_be_turned(self):
        from world.map_catalog import TURNABLE_MAP_GROUPS, turnable_view

        self.assertEqual(TURNABLE_MAP_GROUPS,
                         frozenset({"terrain", "climate", "water_air",
                                    "life_society"}))
        for group in TURNABLE_MAP_GROUPS:
            self.assertTrue(turnable_view({"group": group, "id": "sheet"}),
                            group)
        for group in ("cartography", "atlas", "projections"):
            self.assertFalse(turnable_view({"group": group, "id": "sheet"}),
                             group)

    def test_a_sheet_that_is_not_a_plain_whole_world_drawing_is_left_alone(self):
        from world.map_catalog import turnable_view

        base = {"group": "terrain", "id": "sheet"}
        # A composite of four globes, a seasonal panel and a legend sheet are
        # each several pictures on one plate, not one drawing of the world.
        for layout in ("composite", "seasonal-panel", "legend-sheet",
                       "atlas-plate", "projection"):
            self.assertFalse(turnable_view({**base, "layout": layout}), layout)
        # A framed plate carries the borders that break when it is turned.
        self.assertFalse(turnable_view({**base, "_framed": True}))
        self.assertFalse(turnable_view({**base, "geo_frame": [1, 2, 3, 4]}))
        # A window on part of the world has no meridian of its own to move.
        self.assertFalse(turnable_view({**base, "id": "vector_sheet"}))
        self.assertTrue(turnable_view({**base, "layout": "world-map"}))

    def test_every_built_catalogue_view_answers_the_question(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _png(os.path.join(world_dir, "01_relief.png"))
            catalog = build_map_catalog("world_turnable", world_dir)
        views = catalog["views"]
        self.assertTrue(views)
        for view in views:
            self.assertIn("turnable", view, view["id"])
            self.assertIsInstance(view["turnable"], bool)
        # No sheet outside the four groups is ever offered the tool.
        for view in views:
            if view.get("group") in ("cartography", "atlas", "projections"):
                self.assertFalse(view["turnable"], view["id"])
        # And the plainest sheet there is, is.
        relief = next(v for v in views if v["id"] == "relief")
        self.assertTrue(relief["turnable"])
