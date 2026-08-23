"""Fast regression tests for the World Foundry safety and intent layers."""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from world.brief import compile_brief, starter_brief, validate_brief
from world.codex import build_codex_vault
from world.lore_override import (apply_lore_overrides, reapply_to_world,
                                 save_generated_lore, save_lore_overrides)
from world.manifest import (ensure_manifest, load_manifest, record_revision,
                            read_json, restore_revision_files)
from world.metrics import evaluate_brief_contract
from world.naming import build_name_registry, phonetic_key
from world.override import _resolved_config_for_world, apply_elevation_nudges
from world.sphere import Grid
from world import manager
import studio


class ManifestTests(unittest.TestCase):
    def test_unique_revision_chain_captures_authoritative_files(self):
        with tempfile.TemporaryDirectory() as root:
            ensure_manifest(root, world_id="world_test", seed=42,
                            preset="balanced", name="First")
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"seed": 42, "target_land_fraction": 0.31}, handle)
            first = record_revision(root, kind="generation")
            second = record_revision(root, kind="canon_edit")
            self.assertEqual(first["id"], "r0001")
            self.assertEqual(second["parent"], "r0001")
            manifest = load_manifest(root)
            self.assertEqual(manifest["active_revision"], "r0002")
            self.assertTrue(os.path.exists(os.path.join(
                root, "revisions", "r0001", "world_config.json")))

    def test_restore_treats_missing_file_as_part_of_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            ensure_manifest(root, world_id="world_test", seed=42)
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"seed": 42}, handle)
            record_revision(root, kind="generation")
            with open(os.path.join(root, "overrides.json"), "w") as handle:
                json.dump({"elevation_nudges": [{"lat": 0}]}, handle)
            restore_revision_files(root, "r0001")
            self.assertFalse(os.path.exists(os.path.join(root, "overrides.json")))

    def test_legacy_migration_backs_up_before_adoption(self):
        with tempfile.TemporaryDirectory() as root:
            worlds = os.path.join(root, "worlds")
            legacy = os.path.join(worlds, "world_legacy")
            os.makedirs(legacy)
            with open(os.path.join(legacy, "world_config.json"), "w") as handle:
                json.dump({"seed": 17, "target_land_fraction": .3}, handle)
            with open(os.path.join(legacy, "world_summary.json"), "w") as handle:
                json.dump({"names": {"world": "Eld"}, "planet": {}}, handle)
            with patch.multiple(
                manager, WORLDS_DIR=worlds,
                INDEX_PATH=os.path.join(worlds, "index.json"),
                TRASH_DIR=os.path.join(worlds, ".trash"),
            ):
                migrated = manager.migrate_legacy_world("world_legacy")
            self.assertFalse(migrated["legacy"])
            self.assertEqual(migrated["active_revision"], "r0001")
            backups = os.listdir(os.path.join(legacy, ".migration-backup"))
            self.assertTrue(os.path.exists(os.path.join(
                legacy, ".migration-backup", backups[0], "world_config.json")))

    def test_new_world_job_cancels_at_reported_boundary(self):
        job_id = "world_cancel_test"
        studio.JOBS[job_id] = studio._new_job(
            job_id, 1, "balanced", "start", "start", cancellable=True)
        studio.JOBS[job_id]["cancel_requested"] = True
        log, progress = studio._job_reporters(job_id)
        try:
            with self.assertRaises(studio.GenerationCancelled):
                progress(.2, "tectonics")
            with self.assertRaises(studio.GenerationCancelled):
                log("next phase")
        finally:
            studio.JOBS.pop(job_id, None)

    def test_saved_config_wins_during_resimulation(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"target_land_fraction": 0.47, "n_cradles": 11,
                           "width": 360, "height": 180}, handle)
            cfg = _resolved_config_for_world(root, seed=99, preset="pangaea")
            self.assertEqual(cfg.seed, 99)
            self.assertEqual(cfg.out_dir, root)
            self.assertEqual(cfg.target_land_fraction, 0.47)
            self.assertEqual(cfg.n_cradles, 11)


class CanonSafetyTests(unittest.TestCase):
    def _base_lore(self):
        return {
            "world_name": "Base",
            "realms": [], "cultures": [], "religions": [],
            "places_of_power": [], "timeline": [
                {"era": "First Era", "summary": "", "events": []}],
            "story_hooks": [], "trade": {},
        }

    def test_codex_rebuild_preserves_author_pages(self):
        with tempfile.TemporaryDirectory() as root:
            codex = os.path.join(root, "codex")
            os.makedirs(os.path.join(codex, "notes"))
            author_page = os.path.join(codex, "notes", "my-novel.md")
            with open(author_page, "w") as handle:
                handle.write("irreplaceable")
            build_codex_vault(root, self._base_lore(), {})
            build_codex_vault(root, self._base_lore(), {})
            with open(author_page) as handle:
                self.assertEqual(handle.read(), "irreplaceable")
            self.assertTrue(os.path.exists(os.path.join(
                codex, "_generated", "Overview.md")))

    def test_lore_reapply_is_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            base = self._base_lore()
            save_generated_lore(root, base)
            with open(os.path.join(root, "world_summary.json"), "w") as handle:
                json.dump({"names": {"world": "Base"}, "lore": base}, handle)
            save_lore_overrides(root, {
                "timeline": {"append": [
                    {"era": "First Era", "year": "12", "event": "The crossing"}]},
                "story_hooks": {"append": [
                    {"title": "The sealed gate", "category": "mystery"}]},
            })
            once = reapply_to_world(root)
            twice = reapply_to_world(root)
            self.assertEqual(once, twice)
            self.assertEqual(len(twice["timeline"][0]["events"]), 1)
            self.assertEqual(len(twice["story_hooks"]), 1)
            event = twice["timeline"][0]["events"][0]
            self.assertEqual(event["canon_status"], "author_canon")
            for field in ("participants", "location", "cause", "result",
                          "persistent_consequence"):
                self.assertIn(field, event)


class SculptTests(unittest.TestCase):
    def test_distinct_terrain_operations_are_finite_and_local(self):
        grid = Grid(48, 24, 6371.0)
        base = np.zeros((grid.h, grid.w), dtype=float)
        base[10:14, 22:26] = 1800.0
        operations = [
            {"lat": 0, "lon": 0, "radius_km": 500, "mode": "smooth"},
            {"lat": 0, "lon": 0, "radius_km": 500, "mode": "flatten",
             "target_m": 300},
            {"lat": 0, "lon": 0, "radius_km": 300, "mode": "coast"},
            {"lat": 0, "lon": 0, "radius_km": 200, "mode": "delta",
             "delta_m": 900, "aspect": 4, "bearing_deg": 30},
        ]
        out = apply_elevation_nudges(grid, base, operations)
        self.assertTrue(np.isfinite(out).all())
        self.assertFalse(np.array_equal(out, base))
        # A local brush should not alter the opposite side of the planet.
        self.assertEqual(float(out[0, 0]), float(base[0, 0]))


class BriefTests(unittest.TestCase):
    def test_brief_compiles_to_human_scale_controls(self):
        brief = starter_brief("archipelago")
        brief["geology"].update({"age": "young", "coasts": "broken"})
        brief["magic"]["prevalence"] = "absent"
        cfg, resolved, messages = compile_brief(brief, seed=123,
                                                width=240, height=120)
        self.assertEqual(resolved["topology"]["archetype"], "archipelago")
        self.assertEqual(cfg.seed, 123)
        self.assertFalse(cfg.fantasy_enabled)
        self.assertGreater(cfg.relief_scale, 1.0)
        self.assertEqual(messages, [])

    def test_conflicting_land_range_is_reported(self):
        brief = starter_brief("balanced")
        brief["topology"]["land_fraction"] = [0.5, 0.2]
        self.assertTrue(any(item["level"] == "error"
                            for item in validate_brief(brief)))

    def test_author_constraints_are_scored_and_unknowns_are_visible(self):
        brief = starter_brief("balanced")
        brief["must_have"] = [{"rule": "many islands", "priority": "must"}]
        brief["prefer"] = [{"rule": "a sentient mountain", "priority": "prefer"}]
        metrics = {
            "major_continent_count": 4, "largest_land_share": .50,
            "island_count": 4, "inland_sea_area_mkm2": .1,
            "twin_mass_ratio": .2, "polar_land_share": .1,
            "tropical_land_share": .2, "coast_complexity": 20,
            "land_fraction": .3,
        }
        contract = evaluate_brief_contract(brief, metrics)
        self.assertFalse(contract["passed"])
        self.assertTrue(any(item.get("scored") is False
                            for item in contract["checks"]))


class NamingTests(unittest.TestCase):
    def test_registry_flags_reader_confusion(self):
        named = {
            "continents": {"C0": "Thalen"},
            "realms": {"C0": "Thalenn"},
            "etymology": {},
        }
        registry = build_name_registry(named, 7)
        self.assertGreater(registry["audit"]["high_conflicts"], 0)
        self.assertEqual(phonetic_key("Phaelyn"), phonetic_key("Faelin"))


if __name__ == "__main__":
    unittest.main()
