import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
import studio

from world import jobs
from world.biomes import BIOME_INDEX
from world.campaign import update_campaigns
from world.historical_maps import update_historical_map
from world.lore_map import build_lore_overlay
from world.manager import _entry_from_dir
from world.manifest import ensure_manifest, update_manifest
from world.metrics import story_affordances
from world.project_backup import export_project_backup, import_project_backup
from world.travel import solve_travel_route


class V020ReleaseBlockerTests(unittest.TestCase):
    def test_city_rename_uses_backend_cities_bucket(self):
        script = open("web/lore-editor.js", encoding="utf-8").read()
        self.assertIn("city: 'cities'", script)
        self.assertNotIn("renames[kind + 's']", script)

    def test_new_campaign_is_spoiler_safe(self):
        with tempfile.TemporaryDirectory() as world_dir:
            result = update_campaigns(world_dir, {"action": "create", "name": "Table"})
            campaign = result["campaigns"][0]
            self.assertEqual(campaign["visible_map_views"], ["relief"])
            self.assertEqual(campaign["visible_lore_categories"], [])

    def test_generation_manifest_is_not_ready_until_committed(self):
        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_test")
            manifest = ensure_manifest(
                world_dir, world_id="world_test", seed=4,
                project_status="generating")
            self.assertEqual(manifest["project_status"], "generating")
            update_manifest(world_dir, {"project_status": "completed",
                                        "active_revision": "r0001"})
            self.assertEqual(json.load(open(os.path.join(world_dir, "world.json")))["project_status"],
                             "completed")

    def test_completed_manifest_without_revision_is_still_incomplete(self):
        with tempfile.TemporaryDirectory() as root:
            world_dir = os.path.join(root, "world_interrupted")
            ensure_manifest(
                world_dir, world_id="world_interrupted", seed=5,
                project_status="completed")
            with patch("world.paths.worlds_root", lambda: Path(root)):
                entry = _entry_from_dir("world_interrupted")
            self.assertEqual(entry["project_status"], "incomplete")
            self.assertFalse(entry["ready"])

    def test_active_generation_cannot_be_deleted_until_worker_terminates(self):
        world_id = "world_delete_race"
        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        handler.path = f"/api/worlds/{world_id}"
        handler.command = "DELETE"
        studio.JOBS[world_id] = jobs.new_job(
            world_id, 11, "balanced", "starting", "starting",
            cancellable=True)
        try:
            with patch.object(handler, "_authorize_mutation", return_value=True), \
                    patch.object(handler, "_send_json") as send_json, \
                    patch.object(studio, "delete_world", return_value=True) as move_world:
                handler.do_DELETE()
                move_world.assert_not_called()
                payload, status = send_json.call_args.args
                self.assertEqual(status, 409)
                self.assertEqual(payload["status"], "generation_in_progress")

                studio.JOBS[world_id]["status"] = "cancelled"
                send_json.reset_mock()
                handler.do_DELETE()
                move_world.assert_called_once_with(world_id)
                self.assertEqual(send_json.call_args.args[0],
                                 {"success": True})
        finally:
            studio.JOBS.pop(world_id, None)

    def test_restart_reconciles_only_orphaned_generations(self):
        with tempfile.TemporaryDirectory() as root, \
                patch("world.paths.worlds_root", lambda: Path(root)):
            interrupted_dir = os.path.join(root, "world_interrupted")
            committed_dir = os.path.join(root, "world_committed")
            live_dir = os.path.join(root, "world_live")
            ensure_manifest(
                interrupted_dir, world_id="world_interrupted", seed=12,
                project_status="generating")
            ensure_manifest(
                committed_dir, world_id="world_committed", seed=13,
                project_status="generating")
            update_manifest(committed_dir, {"active_revision": "r0001"})
            ensure_manifest(
                live_dir, world_id="world_live", seed=14,
                project_status="generating")
            studio.JOBS["world_live"] = jobs.new_job(
                "world_live", 14, "balanced", "starting", "starting")
            try:
                changed = studio._reconcile_interrupted_generations()
            finally:
                studio.JOBS.pop("world_live", None)

            self.assertEqual(changed, [
                {"world_id": "world_committed", "status": "interrupted"},
                {"world_id": "world_interrupted", "status": "interrupted"},
            ])
            self.assertEqual(
                json.load(open(os.path.join(interrupted_dir, "world.json")))["project_status"],
                "interrupted")
            self.assertEqual(
                json.load(open(os.path.join(committed_dir, "world.json")))["project_status"],
                "interrupted")
            self.assertEqual(
                json.load(open(os.path.join(live_dir, "world.json")))["project_status"],
                "generating")

    def test_library_disables_delete_for_active_generation(self):
        script = open("web/library.js", encoding="utf-8").read()
        self.assertRegex(
            script,
            r"w\.project_status === 'generating'[\s\S]{0,500}aria-label=\"\$\{escapeHtml\(t\('Delete unavailable[\s\S]{0,200}disabled",
        )

    def test_interrupted_generation_is_explained_and_removable(self):
        script = open("web/library.js", encoding="utf-8").read()
        self.assertIn("'interrupted'", script)
        self.assertIn("Generation interrupted", script)
        self.assertIn("saved outputs could not be verified", script)

    def test_chronicle_strips_obsidian_markup(self):
        with tempfile.TemporaryDirectory() as world_dir:
            result = update_historical_map(world_dir, {
                "action": "add_era",
                "era": {"title": "[[First Age]]", "summary": "Rise of [[Aster|the city]]"},
            })
            era = result["eras"][0]
            self.assertEqual(era["title"], "First Age")
            self.assertEqual(era["summary"], "Rise of the city")

    def test_internal_lake_nodes_are_not_lore_features(self):
        with tempfile.TemporaryDirectory() as world_dir:
            with open(os.path.join(world_dir, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump({"cradles": [], "secondary_centres": [], "towns": [],
                           "passes": [], "places_of_power": []}, handle)
            with open(os.path.join(world_dir, "world_features.geojson"), "w", encoding="utf-8") as handle:
                json.dump({"features": [{"geometry": {"type": "Point", "coordinates": [1, 2]},
                                          "properties": {"id": "lake_105", "type": "Lake Node"}}]}, handle)
            result = build_lore_overlay(world_dir)
            self.assertFalse(any(row["id"] == "lake_105" for row in result["features"]))

    def test_maritime_avoid_rule_suppresses_maritime_hooks(self):
        metrics = {
            "high_latitude_land_share": 0.0, "coast_complexity": 50,
            "island_count": 30, "inland_sea_area_mkm2": 2.0,
            "twin_mass_ratio": 0.1, "major_continent_count": 1,
            "largest_land_share": 0.9, "polar_land_share": 0.0,
            "tropical_land_share": 0.0,
        }
        stories = story_affordances(
            metrics, "balanced", [{"rule": "Avoid maritime focus and sea trade"}])
        forbidden = ("sea", "island", "navigation", "harbour", "harbor")
        self.assertFalse(any(word in story.lower() for story in stories for word in forbidden))

    def test_project_backup_round_trips_author_and_simulation_files(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as worlds:
            ensure_manifest(source, world_id="world_original", seed=7,
                            name="Old Home", project_status="completed")
            update_manifest(source, {"active_revision": "r0001"})
            with open(os.path.join(source, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump({"names": {"world": "Old Home"}}, handle)
            np.savez_compressed(os.path.join(source, "world_data.npz"),
                                elevation=np.zeros((2, 4)), land=np.ones((2, 4), dtype=bool))
            with open(os.path.join(source, "campaigns.json"), "w", encoding="utf-8") as handle:
                json.dump({"campaigns": [{"name": "Private table state"}]}, handle)
            cache_dir = os.path.join(source, "projection_sources")
            os.makedirs(cache_dir)
            with open(os.path.join(cache_dir, "01_relief.png"), "wb") as handle:
                handle.write(b"durable projection source")
            with open(os.path.join(cache_dir, "01_relief@4x.png"), "wb") as handle:
                handle.write(b"rebuildable density cache")
            with open(os.path.join(
                    cache_dir, "01_relief@4x.png.cache.json"),
                    "w", encoding="utf-8") as handle:
                json.dump({"cache_key": "derived"}, handle)
            backup = export_project_backup(source)
            with zipfile.ZipFile(backup) as archive:
                names = set(archive.namelist())
            self.assertIn(
                "project/projection_sources/01_relief.png", names)
            self.assertNotIn(
                "project/projection_sources/01_relief@4x.png", names)
            self.assertFalse(any(name.endswith(".cache.json") for name in names))
            imported = import_project_backup(backup, worlds)
            imported_dir = os.path.join(worlds, imported["world_id"])
            self.assertNotEqual(imported["world_id"], "world_original")
            self.assertTrue(os.path.isfile(os.path.join(imported_dir, "world_data.npz")))
            self.assertFalse(os.path.exists(os.path.join(
                imported_dir, "projection_sources", "01_relief@4x.png")))
            self.assertEqual(json.load(open(os.path.join(imported_dir, "campaigns.json")))["campaigns"][0]["name"],
                             "Private table state")
            imported_manifest = json.load(open(os.path.join(imported_dir, "world.json")))
            self.assertEqual(imported_manifest["id"], imported["world_id"])

    def test_ship_route_reports_nautical_not_land_metrics(self):
        with tempfile.TemporaryDirectory() as world_dir:
            height, width = 12, 24
            land = np.zeros((height, width), dtype=bool)
            land[5:7, 2:4] = True
            land[5:7, 18:20] = True
            elevation = np.where(land, 100.0, -2500.0)
            summary = {
                "cradles": [{"row": 6, "col": 3, "lat": -7.5, "lon": -127.5,
                              "kind": "port", "port": True, "coast_distance_km": 0}],
                "secondary_centres": [{"row": 6, "col": 19, "lat": -7.5, "lon": 112.5,
                                       "kind": "port", "port": True, "coast_distance_km": 0}],
                "towns": [], "names": {"cities": {"C1": "Westport", "s1": "Eastport"}},
            }
            for filename, data in (("world_summary.json", summary),
                                   ("world_config.json", {"radius_km": 6371.0}),
                                   ("world_features.geojson", {"features": []})):
                with open(os.path.join(world_dir, filename), "w", encoding="utf-8") as handle:
                    json.dump(data, handle)
            shape = land.shape
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), land=land, elevation=elevation,
                biome_id=np.full(shape, BIOME_INDEX["ocean"], dtype=np.int16),
                realm=np.full(shape, -1, dtype=np.int16), is_river=np.zeros(shape, dtype=bool),
                resource_primary_id=np.zeros(shape, dtype=np.int16),
                fantasy_intensity=np.zeros(shape, dtype=np.float32),
                soil_rockiness=np.zeros(shape, dtype=np.float32),
                current_u=np.full(shape, .2, dtype=np.float32), current_v=np.zeros(shape),
                wind_u=np.full(shape, 8.0, dtype=np.float32), wind_v=np.zeros(shape),
                temp_annual=np.full(shape, 15.0), temp_coldest=np.full(shape, 5.0),
                temp_warmest=np.full(shape, 24.0), precip_annual=np.full(shape, 700.0))
            route = solve_travel_route(world_dir, "C1", "s1", "ship", "annual",
                                       profile="safer", party_size=8)
            self.assertIsNone(route["elevation_profile"])
            self.assertIsNone(route["road_share"])
            self.assertIsNone(route["supplies"])
            self.assertIn("estimated_cargo_capacity_tonnes", route["nautical"])
            self.assertIn("longest_port_interval_km", route["nautical"])
            self.assertIsNotNone(route["wind_advantage"])

    def test_alternative_selection_recalculates_active_route(self):
        script = open("web/travel.js", encoding="utf-8").read()
        self.assertRegex(script, r"el\.profile\.value = choice\.profile;[\s\S]{0,200}await solveTravelRoute\(\)")


if __name__ == "__main__":
    unittest.main()
