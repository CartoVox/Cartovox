"""Regression coverage for the inspectable simulation health report."""

import json
import os
import tempfile
import unittest
import zipfile
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world.config import CONFIG
from world.health import (SCHEMA_VERSION, build_saved_simulation_health,
                          build_simulation_health,
                          compare_health_reports,
                          load_or_build_simulation_health,
                          normalize_simulation_health,
                          write_simulation_health)
from world.sphere import Grid
from world.scientific_export import export_scientific_bundle
from world.tectonics import RIDGE


class SimulationHealthTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(40, 20, CONFIG.radius_km)
        self.cfg = replace(
            CONFIG, width=40, height=20, global_mean_precip_mm=1000.0,
            target_ice_fraction=-1.0)
        yy, xx = np.mgrid[:20, :40]
        self.land = xx >= 8
        self.elevation = np.where(self.land, 300.0, -3500.0)
        self.fields = {
            "temp_annual": np.full((20, 40), 14.0),
            "temp_warmest": np.full((20, 40), 24.0),
            "temp_coldest": np.full((20, 40), 4.0),
            "precip_annual": np.full((20, 40), 1000.0),
            "drainage_km2": np.where(self.land, 1000.0, 0.0),
            "is_river": (self.land & (xx == 20)),
            "lake": np.zeros((20, 40), bool),
            "salt_pan": np.zeros((20, 40), bool),
            "ice_fraction": np.zeros((20, 40)),
            "biome_id": np.where(self.land, 4, 0).astype(np.int16),
            "suitability": np.where(self.land, 0.6, 0.0),
            "boundary_type": np.where(xx == 25, RIDGE, 0).astype(np.int8),
            "boundary_intensity": np.where(xx == 25, 0.8, 0.0),
        }

    def _report(self, **overrides):
        fields = dict(self.fields)
        fields.update(overrides.pop("arrays", {}))
        return build_simulation_health(
            self.grid, self.cfg, elevation=overrides.pop(
                "elevation", self.elevation), land=overrides.pop(
                    "land", self.land), arrays=fields, **overrides)

    def test_report_has_score_evidence_scope_and_located_tectonic_warning(self):
        provenance = {
            "checks": {
                "finite_motion_fields": True,
                "spreading_ridges_present": True,
                "ridge_swell_signal_positive": False,
                "triple_junction_topology_only": True,
            },
            "model_scope": {"kind": "single kinematic snapshot"},
        }
        report = self._report(tectonic_provenance=provenance)
        finding = next(check for check in report["checks"]
                       if check["id"] == "tectonics.ridge_swell_signal_positive")
        self.assertEqual(report["schema_version"], SCHEMA_VERSION)
        self.assertEqual(finding["status"], "warning")
        self.assertEqual(finding["location"]["layer"], "tectonics")
        self.assertLess(report["score"], 100)
        self.assertTrue(report["model_scope"])

    def test_every_health_check_carries_the_versioned_finding_contract(self):
        report = self._report()
        required = {
            "finding_schema_version", "category", "severity", "confidence",
            "score_effect", "affected_count", "affected_share", "units",
            "evidence", "caveat", "recommended_action",
        }
        for check in report["checks"]:
            self.assertTrue(required.issubset(check), check["id"])
        for check in report["checks"]:
            expected = -18 if check["status"] == "error" else (
                -5 if check["status"] == "warning" else 0)
            self.assertEqual(check["score_effect"], expected)

    def test_invalid_season_ordering_is_a_scored_health_error(self):
        clean = self._report()
        warmest = self.fields["temp_warmest"].copy()
        warmest[8, 18] = self.fields["temp_annual"][8, 18] - 1.0
        broken = self._report(arrays={"temp_warmest": warmest})
        finding = next(check for check in broken["checks"]
                       if check["id"] == "climate.season_ordering")
        self.assertEqual(finding["category"], "health_failure")
        self.assertEqual(finding["status"], "error")
        self.assertEqual(finding["score_effect"], -18)
        self.assertEqual(broken["score"], max(0, clean["score"] - 18))
        self.assertEqual(finding["affected_count"], 1)

    def test_nonfinite_cell_is_an_error_with_a_map_location(self):
        elevation = self.elevation.copy()
        elevation[7, 19] = np.nan
        report = self._report(elevation=elevation)
        finding = next(check for check in report["checks"]
                       if check["id"] == "data.finite_fields")
        self.assertEqual(report["status"], "attention")
        self.assertEqual(finding["status"], "error")
        self.assertEqual(finding["location"]["row"], 7)
        self.assertEqual(finding["location"]["column"], 19)

    def test_undersampled_committed_grid_is_flagged_as_coarse(self):
        report = self._report()
        finding = next(check for check in report["checks"]
                       if check["id"] == "data.production_resolution")
        self.assertEqual(finding["status"], "warning")
        self.assertEqual(finding["evidence"]["width"], 40)
        self.assertIn("look coarse", finding["message"])

    def test_looping_river_is_reported_as_blocking(self):
        path = np.array([10 * 40 + value for value in (12, 13, 14, 13, 12)])
        hydro = SimpleNamespace(
            river_branches=[{"path": path}],
            drainage_km2=self.fields["drainage_km2"],
            is_river=self.fields["is_river"], lake=self.fields["lake"],
            salt_pan=self.fields["salt_pan"],
        )
        report = self._report(hydrology=hydro)
        finding = next(check for check in report["checks"]
                       if check["id"] == "hydrology.river_loops")
        self.assertEqual(finding["status"], "error")
        self.assertIsNotNone(finding["location"])

    def test_river_cells_inside_lakes_are_blocking(self):
        river = self.fields["is_river"].copy()
        lake = self.fields["lake"].copy()
        river[8, 18:23] = True
        lake[8, 19:22] = True
        report = self._report(arrays={"is_river": river, "lake": lake})
        finding = next(
            check for check in report["checks"]
            if check["id"] == "hydrology.river_standing_water_overlap")
        self.assertEqual(finding["status"], "error")
        self.assertEqual(finding["evidence"]["overlap_cells"], 3)

    def test_large_round_inland_sea_is_a_reviewable_warning(self):
        yy, xx = np.mgrid[:20, :40]
        land = xx >= 8
        land[(yy - 10) ** 2 + (xx - 24) ** 2 <= 16] = False
        report = self._report(
            land=land, elevation=np.where(land, 300.0, -2500.0))
        finding = next(check for check in report["checks"]
                       if check["id"] == "terrain.compact_inland_seas")
        self.assertEqual(finding["status"], "warning")
        self.assertEqual(finding["location"]["layer"], "relief")
        self.assertEqual(finding["repair"]["kind"], "prepared_sculpt")
        self.assertGreaterEqual(finding["repair"]["radius_km"], 200)
        # 2,500 m of water under the shore is out of a roughen stroke's
        # reach: the stroke drawn for the author raises shallows instead.
        self.assertEqual(finding["repair"]["tool"], "land")
        edit = finding["repair"]["edit"]
        self.assertEqual((edit["mode"], edit["tool"], edit["target_m"]), ("stroke", "land", 80.0))
        self.assertTrue(2 <= len(edit["path"]) <= 8)
        self.assertEqual(finding["place"]["kind"], "region")
        self.assertIn("too deep for roughening", finding["repair"]["guidance"])

    def test_a_shallow_round_inland_sea_is_roughened(self):
        yy, xx = np.mgrid[:20, :40]
        land = xx >= 8
        land[(yy - 10) ** 2 + (xx - 24) ** 2 <= 16] = False
        report = self._report(
            land=land, elevation=np.where(land, 300.0, -150.0))
        finding = next(check for check in report["checks"]
                       if check["id"] == "terrain.compact_inland_seas")
        self.assertEqual(finding["status"], "warning")
        self.assertEqual(finding["repair"]["tool"], "roughen")
        # The stroke is drawn for the author: a Roughen line on the shore.
        edit = finding["repair"]["edit"]
        self.assertEqual((edit["mode"], edit["tool"]), ("stroke", "noise"))
        self.assertTrue(2 <= len(edit["path"]) <= 8)

    def test_repairs_are_only_attached_to_located_review_findings(self):
        report = self._report()
        for finding in report["checks"]:
            if "repair" in finding:
                self.assertIn(finding["status"], {"warning", "info"})
                self.assertIn("location", finding)
                self.assertIn("place", finding)
                self.assertIn(finding["repair"]["kind"],
                              {"guided_sculpt", "prepared_sculpt", "generation_setting"})

    def test_revision_comparison_tracks_resolved_persistent_and_new_findings(self):
        previous = {
            "score": 72,
            "checks": [
                {"id": "a", "system": "Terrain", "title": "Round sea",
                 "status": "warning"},
                {"id": "b", "system": "Rivers", "title": "River loop",
                 "status": "error"},
                {"id": "c", "system": "Climate", "title": "Finite climate",
                 "status": "pass"},
            ],
        }
        current = {
            "score": 90,
            "checks": [
                {"id": "a", "system": "Terrain", "title": "Round sea",
                 "status": "pass"},
                {"id": "b", "system": "Rivers", "title": "River loop",
                 "status": "warning"},
                {"id": "d", "system": "Ecology", "title": "Biome speckle",
                 "status": "warning"},
            ],
        }
        comparison = compare_health_reports(current, previous)
        self.assertEqual(comparison["score_delta"], 18)
        self.assertEqual([item["id"] for item in comparison["resolved"]], ["a"])
        self.assertEqual([item["id"] for item in comparison["persistent"]], ["b"])
        self.assertEqual([item["id"] for item in comparison["introduced"]], ["d"])
        self.assertEqual([item["id"] for item in comparison["improved"]], ["b"])

        comparison = compare_health_reports(
            current, previous,
            repair_attempts=[{"check_id": "a", "title": "Basin repair",
                              "tool": "roughen"},
                             {"check_id": "b", "title": "River repair",
                              "tool": "smooth"}])
        outcomes = {item["check_id"]: item["outcome"]
                    for item in comparison["attempted_repairs"]}
        self.assertEqual(outcomes, {"a": "resolved", "b": "improved"})

    def test_written_report_compares_itself_with_previous_revision(self):
        with tempfile.TemporaryDirectory() as root:
            previous = self._report()
            previous["score"] = max(0, previous["score"] - 5)
            report = write_simulation_health(
                root, self.grid, self.cfg, elevation=self.elevation,
                land=self.land, arrays=self.fields,
                previous_report=previous)
            self.assertIn("comparison", report)
            self.assertEqual(report["comparison"]["score_delta"], 5)

    def test_saved_legacy_world_is_inspected_without_writing_a_report(self):
        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"),
                elevation=self.elevation.astype(np.float32), land=self.land,
                **{key: value for key, value in self.fields.items()
                   if key not in {"elevation", "land"}})
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"global_mean_precip_mm": 1000.0}, handle)
            report = build_saved_simulation_health(root)
            self.assertEqual(report["generated_from"], "saved numerical fields")
            self.assertFalse(os.path.exists(os.path.join(
                root, "simulation_health.json")))

    def test_written_report_is_reused_for_current_world(self):
        with tempfile.TemporaryDirectory() as root:
            expected = write_simulation_health(
                root, self.grid, self.cfg, elevation=self.elevation,
                land=self.land, arrays=self.fields)
            loaded = load_or_build_simulation_health(root)
            self.assertEqual(loaded["score"], expected["score"])
            self.assertTrue(os.path.isfile(os.path.join(
                root, "simulation_health.json")))

    def test_version_two_report_is_upgraded_without_losing_or_rewriting_findings(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "simulation_health.json")
            saved = {
                "schema_version": 2, "status": "review", "score": 95,
                "counts": {"errors": 0, "warnings": 1, "passed": 0},
                "checks": [{
                    "id": "legacy.located", "status": "warning",
                    "title": "Recorded warning", "message": "Keep me.",
                    "location": {"latitude": 2.0, "longitude": 3.0,
                                 "layer": "relief"},
                }],
            }
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(saved, handle)
            loaded = load_or_build_simulation_health(root)
            self.assertEqual(loaded["schema_version"], SCHEMA_VERSION)
            self.assertEqual(loaded["checks"][0]["id"], "legacy.located")
            self.assertEqual(loaded["checks"][0]["score_effect"], -5)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["schema_version"], 2)

    def test_future_or_unversioned_report_is_not_silently_downgraded(self):
        self.assertIsNone(normalize_simulation_health(
            {"schema_version": SCHEMA_VERSION + 1, "checks": []}))
        self.assertIsNone(normalize_simulation_health({"checks": []}))

    def test_scientific_bundle_exports_numeric_georeferenced_allowlisted_data(self):
        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"),
                elevation=self.elevation.astype(np.float32), land=self.land,
                biome_id=self.fields["biome_id"],
                precip_annual=self.fields["precip_annual"].astype(np.float32),
                wind_u=np.full(self.land.shape, 7.5, np.float32),
                wind_v=np.full(self.land.shape, -2.0, np.float32),
                current_u=np.full(self.land.shape, 0.4, np.float32),
                current_v=np.full(self.land.shape, -0.1, np.float32),
                sst_anomaly=np.full(self.land.shape, 1.25, np.float32),
                physiographic_region=np.where(
                    self.land, 2, -1).astype(np.int16),
                aquifer_id=np.where(self.land, 3, -1).astype(np.int16),
                depth_to_water_m=np.full(self.land.shape, 18.0, np.float32),
                aquifer_thickness_m=np.full(
                    self.land.shape, 240.0, np.float32))
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"radius_km": 6100.0,
                           "terrain_heightmap_path": "/private/author/map.png",
                           "out_dir": "/private/author/world"}, handle)
            with open(os.path.join(root, "orbital_forcing.json"), "w") as handle:
                json.dump({"orbital_state": {"obliquity_deg": 23.44}}, handle)
            with open(os.path.join(root, "physiography.json"), "w") as handle:
                json.dump({"regions": [{"id": "region_2"}]}, handle)
            with open(os.path.join(root, "aquifers.json"), "w") as handle:
                json.dump({"aquifers": [{"id": 3}]}, handle)
            with open(os.path.join(root, "domestication.json"), "w") as handle:
                json.dump({"centres": [], "crops": []}, handle)
            with open(os.path.join(root, "climate_coupling.json"), "w") as handle:
                json.dump({"schema_version": 1, "climate_passes": 2}, handle)
            with open(os.path.join(root, "private_notes.md"), "w") as handle:
                handle.write("never publish this")

            bundle_path = export_scientific_bundle(root)
            with zipfile.ZipFile(bundle_path) as bundle:
                names = set(bundle.namelist())
                self.assertIn("rasters/elevation.tif", names)
                self.assertIn("rasters/elevation.tfw", names)
                self.assertIn("rasters/elevation.prj", names)
                self.assertIn("native/world_data.npz", names)
                self.assertNotIn("private_notes.md", names)
                self.assertNotIn("metadata/world_config.json", names)
                self.assertIn("metadata/orbital_forcing.json", names)
                self.assertIn("metadata/physiography.json", names)
                self.assertIn("metadata/aquifers.json", names)
                self.assertIn("metadata/domestication.json", names)
                self.assertEqual(json.loads(bundle.read("metadata/climate_coupling.json")),
                                 {"schema_version": 1, "climate_passes": 2})
                parameters = bundle.read(
                    "metadata/simulation_parameters.json").decode("utf-8")
                self.assertNotIn("/private/author", parameters)
                self.assertIn("metadata/export_manifest.json", names)
                dictionary = json.loads(bundle.read("data_dictionary.json"))
                self.assertEqual(dictionary["grid"]["width"], 40)
                self.assertEqual(
                    dictionary["fields"]["precip_annual"]["units"],
                    "millimetres per year")
                promoted = {
                    "wind_u", "wind_v", "current_u", "current_v",
                    "sst_anomaly", "aquifer_id", "depth_to_water_m",
                    "aquifer_thickness_m", "physiographic_region",
                }
                for field in promoted:
                    self.assertIn(f"rasters/{field}.tif", names)
                    self.assertIn(field, dictionary["fields"])
                self.assertEqual(
                    dictionary["fields"]["aquifer_id"]["storage_dtype"],
                    "int32")
                self.assertEqual(
                    dictionary["fields"]["current_u"]["storage_dtype"],
                    "float32")
                self.assertEqual(
                    dictionary["fields"]["physiographic_region"]["categories"],
                    "metadata/physiography.json::regions")
                self.assertIn("6100000.000", bundle.read(
                    "rasters/elevation.prj").decode("ascii"))
                extracted = bundle.extract("rasters/elevation.tif", root)
                extracted_aquifer = bundle.extract(
                    "rasters/aquifer_id.tif", root)
                extracted_regions = bundle.extract(
                    "rasters/physiographic_region.tif", root)
            restored = np.asarray(Image.open(extracted), dtype=np.float32)
            np.testing.assert_array_equal(restored, self.elevation.astype(np.float32))
            restored_aquifer = np.asarray(
                Image.open(extracted_aquifer), dtype=np.int32)
            np.testing.assert_array_equal(
                restored_aquifer,
                np.where(self.land, 3, -1).astype(np.int32))
            restored_regions = np.asarray(
                Image.open(extracted_regions), dtype=np.int32)
            np.testing.assert_array_equal(
                restored_regions,
                np.where(self.land, 2, -1).astype(np.int32))


if __name__ == "__main__":
    unittest.main()


def _speckle_check(width, height):
    from world.health import _Report, _ecology_checks
    grid = Grid(width, height, 6371.0)
    rows, cols = np.indices((height, width))
    biome = ((rows % 3) * 3 + cols % 3).astype(np.int16)  # no cell matches a neighbour
    report = _Report("test")
    _ecology_checks(report, grid, {"biome_id": biome, "land": np.ones((height, width), bool)})
    return next(check for check in report.checks if check["id"] == "ecology.biome_speckle")


def test_a_speckle_warning_on_a_coarse_grid_says_part_of_it_is_the_grid():
    coarse = _speckle_check(720, 360)
    assert coarse["status"] == "warning" and coarse["evidence"]["grid"] == [720, 360]
    assert "part of this share is the grid" in coarse["expectation"]
    full = _speckle_check(1440, 720)
    assert full["status"] == "warning" and "the grid" not in full["expectation"]


def _extremes_check(temp, rain):
    from world.health import _Report, _earth_extreme_checks
    grid = Grid(8, 4, 6371.0)
    arrays = {"land": np.ones((4, 8), bool), "temp_annual": np.full((4, 8), 10.0),
              "precip_annual": np.full((4, 8), 800.0)}
    arrays["temp_annual"][1, 2] = temp
    arrays["precip_annual"][2, 5] = rain
    report = _Report("test")
    _earth_extreme_checks(report, grid, arrays)
    return report.checks[0]


def test_climate_past_earths_records_is_information_not_a_fault():
    inside = _extremes_check(-40.0, 9000.0)
    assert inside["status"] == "pass" and inside["evidence"]["beyond"] == []
    cold = _extremes_check(-68.8, 12867.0)
    assert cold["status"] == "info" and cold["score_effect"] == 0
    assert cold["evidence"]["beyond"] == ["temp_annual_min_c"]
    assert "coldest annual mean of -68.8 °C" in cold["message"]
    assert cold["location"]["layer"] == "temperature"
    wet = _extremes_check(20.0, 15000.0)
    assert wet["evidence"]["beyond"] == ["precip_annual_max_mm"] and wet["location"]["layer"] == "precipitation"
    assert "Mawsynram" in wet["expectation"]
