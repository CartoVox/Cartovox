"""Fast regression tests for the World Foundry safety and intent layers."""

import json
import os
import tempfile
from pathlib import Path
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from world import jobs
from world.audit import analyze_previews, render_contact_sheet
from world.brief import compile_brief, starter_brief, validate_brief
from world.climate import Climate
from world.codex import build_codex_vault
from world.config import CONFIG, config_schema
from world.generation_quality import enforce_studio_quality
from world.geologic_history import (
    CONTINENTAL, OCEANIC, CycleConfig, GeologicCycle, load_foundation,
    ensure_saved_history_frame, load_initial_mask, most_distinct_era_myr,
    render_snapshot, save_history, select_saved_foundation)
from world.lore_override import (apply_lore_overrides, reapply_to_world,
                                 save_generated_lore, save_lore_overrides)
from world.lore import culture_archetype, government_implied_by_name
from world.manifest import (ensure_manifest, load_manifest, record_revision,
                            read_json, restore_revision_files, revision_file)
from world.metrics import evaluate_brief_contract
from world.naming import build_name_registry, phonetic_key
from world.override import _resolved_config_for_world, apply_elevation_nudges
from world.orbit import (annual_mean_stellar_flux, fixed_orbital_state,
                         milankovitch_state, stellar_flux_wm2,
                         write_orbital_provenance)
from world.preview import image_to_base64
from world.projection import (WEB_MERCATOR_MAX_LAT, mercator_y,
                              reproject_equirectangular_image,
                              render_saved_projection_source)
from world.search import controlled_variations, search_candidates
from world.sphere import Grid, recenter_fields
from world.styles import (render_grimdark_style, render_ink_style,
                          render_political_base_style,
                          render_realm_territory_style,
                          render_saved_derived_style,
                          render_saved_ink_style,
                          render_saved_political_style,
                          render_saved_realm_style,
                          saved_derived_style_needs_refresh)
from world.tectonic_provenance import build_tectonic_provenance
from world.tectonics import (Tectonics, count_four_way_junctions,
                             repair_four_way_junctions)
from world.tides import Tides
from world.taste import assess_candidate_taste, normalize_taste_profile
from world import manager
import studio


class StudioQualityGuardTests(unittest.TestCase):
    def test_full_generation_repairs_preview_sized_recipe(self):
        low = replace(
            CONFIG, width=180, height=90,
            moisture_iterations=40, current_iterations=120)

        fixed, adjustments = enforce_studio_quality(low, tier="full")

        self.assertEqual((fixed.width, fixed.height), (1440, 720))
        self.assertEqual(
            (fixed.moisture_iterations, fixed.current_iterations),
            (260, 900))
        self.assertEqual(adjustments["width"]["requested"], 180)
        self.assertEqual(adjustments["width"]["tier"], "full")

    def test_quick_generation_has_a_crisp_minimum_grid(self):
        low = replace(
            CONFIG, width=180, height=90,
            moisture_iterations=40, current_iterations=120)

        fixed, _ = enforce_studio_quality(low, tier="quick")

        self.assertEqual((fixed.width, fixed.height), (720, 360))
        self.assertEqual(
            (fixed.moisture_iterations, fixed.current_iterations),
            (140, 500))

    def test_a_sketch_costs_the_same_whatever_was_requested(self):
        """The tier's promise is a fixed cost, so nothing scales with input."""
        for width, height in ((180, 90), (1440, 720), (4800, 2400)):
            fixed, _ = enforce_studio_quality(
                replace(CONFIG, width=width, height=height), tier="sketch")
            self.assertEqual((fixed.width, fixed.height), (360, 180))
            self.assertEqual(
                (fixed.moisture_iterations, fixed.current_iterations),
                (80, 250))

    def test_a_quick_request_still_halves_an_unusually_large_grid(self):
        """Sketch pins; Quick scales. That difference is deliberate."""
        fixed, _ = enforce_studio_quality(
            replace(CONFIG, width=4800, height=2400), tier="quick")
        self.assertEqual((fixed.width, fixed.height), (2400, 1200))

    def test_an_unknown_tier_is_refused_rather_than_silently_downgraded(self):
        with self.assertRaises(ValueError):
            enforce_studio_quality(CONFIG, tier="preview")

    def test_the_ladder_only_ever_points_upward(self):
        from world.generation_quality import finer_tiers, tier_for_grid
        self.assertEqual(finer_tiers("sketch"), ("quick", "full"))
        self.assertEqual(finer_tiers("quick"), ("full",))
        self.assertEqual(finer_tiers("full"), ())
        # A saved world's grid names its own tier when nothing recorded it.
        self.assertEqual(tier_for_grid(360), "sketch")
        self.assertEqual(tier_for_grid(720), "quick")
        self.assertEqual(tier_for_grid(1440), "full")
        self.assertEqual(tier_for_grid(4800), "full")

    def test_studio_does_not_expose_preview_performance_internals(self):
        names = {
            field["name"]
            for group in config_schema(CONFIG)
            for field in group["fields"]
        }
        self.assertTrue({
            "seed", "width", "height", "moisture_iterations",
            "current_iterations",
        }.isdisjoint(names))
        self.assertIn("target_land_fraction", names)

    def test_switching_topology_preserves_written_brief_fields(self):
        root = os.path.dirname(os.path.dirname(__file__))
        with open(os.path.join(root, "web", "world-brief.js"),
                  encoding="utf-8") as handle:
            javascript = handle.read()
        start = javascript.index("function applyStarter")
        end = javascript.index("function collect", start)
        switcher = javascript[start:end]
        # What the author wrote is kept whole; every choice they made is
        # kept by the touched record, and the rest takes the new geography's
        # starter values; so are the suggestions the author dismissed
        # (d75820f2). tests/test_world_brief_module.py runs it.
        self.assertIn("next.thesis = previous.thesis", switcher)
        self.assertIn(
            "['must_have', 'prefer', 'avoid', 'climate_zones', 'region_briefs', 'dismissed']",
            switcher)
        self.assertIn("touched.forEach", switcher)
        # author_notes was never read by anything and is no longer a field.
        self.assertNotIn("author_notes", switcher)
        with open(os.path.join(root, "web", "create-presets.js"),
                  encoding="utf-8") as handle:
            presets = handle.read()
        self.assertGreaterEqual(
            presets.count("applyStarterBrief?.(state.activePreset, false)"), 2)
        self.assertIn("'brief-thesis', 'brief-must-have', 'brief-prefer', 'brief-avoid'",
                      javascript)

    def test_opening_world_does_not_load_its_recipe_as_pending_overrides(self):
        from app_composition_probe import run_world_open_probe
        result = run_world_open_probe("""
          world.resolved_config={width:120,height:60,moisture_iterations:2};
          world.overrides={n_plates:99};
          const brief={theme:'Keep the next world'};state.activeBrief=brief;
          await openWorld();
          return {sameBrief:state.activeBrief===brief,
            loads:calls.filter(call=>call[0]==='loadSettingsSchema'),
            savedConfig:state.activeWorldData.resolved_config};
        """)
        self.assertTrue(result['sameBrief'])
        self.assertEqual(result['loads'], [['loadSettingsSchema', {'reset': True}]])
        self.assertEqual(result['savedConfig'],
                         {'width': 120, 'height': 60, 'moisture_iterations': 2})



class ManifestTests(unittest.TestCase):
    def test_world_detail_reports_the_exact_saved_planet_radius(self):
        with tempfile.TemporaryDirectory() as root:
            worlds = os.path.join(root, "worlds")
            world_dir = os.path.join(worlds, "world_measure")
            os.makedirs(world_dir)
            ensure_manifest(world_dir, world_id="world_measure", seed=42,
                            preset="balanced", name="Measured world")
            with open(os.path.join(world_dir, "world_config.json"), "w") as handle:
                json.dump({"seed": 42, "radius_km": 4321.5}, handle)
            with patch("world.paths.worlds_root", lambda: Path(worlds)):
                world = manager.get_world("world_measure")
            self.assertEqual(world["planet_radius_km"], 4321.5)

    def test_world_detail_reports_a_reduced_saved_grid_and_drawing_source(self):
        with tempfile.TemporaryDirectory() as root:
            worlds = os.path.join(root, "worlds")
            world_dir = os.path.join(worlds, "world_quick")
            os.makedirs(world_dir)
            ensure_manifest(world_dir, world_id="world_quick", seed=42,
                            preset="balanced", name="Quick world")
            with open(os.path.join(world_dir, "world_config.json"), "w") as handle:
                json.dump({"seed": 42, "width": 720, "height": 360}, handle)
            with open(os.path.join(world_dir, "world_data.npz"), "wb") as handle:
                handle.write(b"saved fields")
            with patch("world.paths.worlds_root", lambda: Path(worlds)):
                world = manager.get_world("world_quick")

            self.assertEqual(world["resolution"], {
                "width": 720, "height": 360,
                "full_width": 1440, "full_height": 720,
                "reduced": True,
            })
            self.assertIs(world["has_numerical_archive"], True)

    def test_initial_revision_preserves_generation_preset(self):
        with tempfile.TemporaryDirectory() as root:
            ensure_manifest(root, world_id="world_inland", seed=42,
                            preset="inland_sea", name="Inland test")
            record_revision(root, kind="generation")
            self.assertEqual(load_manifest(root)["preset"], "inland_sea")

    def test_unique_revision_chain_captures_authoritative_files(self):
        with tempfile.TemporaryDirectory() as root:
            ensure_manifest(root, world_id="world_test", seed=42,
                            preset="balanced", name="First")
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"seed": 42, "target_land_fraction": 0.31}, handle)
            with open(os.path.join(root, "simulation_health.json"), "w") as handle:
                json.dump({"score": 94, "status": "review",
                           "counts": {"warnings": 1}}, handle)
            first = record_revision(root, kind="generation")
            second = record_revision(root, kind="canon_edit")
            self.assertEqual(first["id"], "r0001")
            self.assertEqual(second["parent"], "r0001")
            manifest = load_manifest(root)
            self.assertEqual(manifest["active_revision"], "r0002")
            self.assertTrue(revision_file(root, "r0001", "world_config.json"))
            self.assertEqual(
                first["metadata"]["simulation_health"]["score"], 94)
            self.assertIsNone(
                first["metadata"]["simulation_health"]["score_delta"])

    def test_sculpt_revision_owns_health_delta_and_repair_outcomes(self):
        with tempfile.TemporaryDirectory() as root:
            ensure_manifest(root, world_id="world_test", seed=42)
            with open(os.path.join(root, "simulation_health.json"), "w") as handle:
                json.dump({
                    "score": 100, "status": "healthy", "counts": {},
                    "comparison": {
                        "score_delta": 5,
                        "resolved": [{"id": "terrain.round_sea"}],
                        "introduced": [],
                        "attempted_repairs": [{
                            "check_id": "terrain.round_sea",
                            "outcome": "resolved"}],
                    },
                }, handle)
            revision = record_revision(root, kind="sculpt")
            health = revision["metadata"]["simulation_health"]
            self.assertEqual(health["score_delta"], 5)
            self.assertEqual(health["resolved"], 1)
            self.assertEqual(
                health["attempted_repairs"][0]["outcome"], "resolved")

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
            with patch("world.paths.worlds_root", lambda: Path(worlds)):
                migrated = manager.migrate_legacy_world("world_legacy")
            self.assertFalse(migrated["legacy"])
            self.assertEqual(migrated["active_revision"], "r0001")
            backups = os.listdir(os.path.join(legacy, ".migration-backup"))
            self.assertTrue(os.path.exists(os.path.join(
                legacy, ".migration-backup", backups[0], "world_config.json")))

    def test_new_world_job_cancels_at_reported_boundary(self):
        job_id = "world_cancel_test"
        studio.JOBS[job_id] = jobs.new_job(
            job_id, 1, "balanced", "start", "start", cancellable=True)
        studio.JOBS[job_id]["cancel_requested"] = True
        log, progress, cancel = jobs.REGISTRY.reporters(job_id)
        try:
            with self.assertRaises(studio.GenerationCancelled):
                progress(.2, "tectonics")
            with self.assertRaises(studio.GenerationCancelled):
                log("next phase")
            with self.assertRaises(studio.GenerationCancelled):
                cancel()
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
            {"lat": 0, "lon": 0, "radius_km": 350, "mode": "basin",
             "delta_m": -700, "aspect": 2.4, "bearing_deg": 75},
            {"lat": 0, "lon": 0, "radius_km": 320, "mode": "plateau",
             "delta_m": 600, "aspect": 1.8, "bearing_deg": 15},
            {"lat": 0, "lon": 0, "radius_km": 280, "mode": "roughen",
             "delta_m": 240, "detail_seed": 1234},
        ]
        out = apply_elevation_nudges(grid, base, operations)
        repeated = apply_elevation_nudges(grid, base, operations)
        self.assertTrue(np.isfinite(out).all())
        self.assertTrue(np.array_equal(out, repeated))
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

    def test_unmeasured_author_rule_never_claims_full_brief_match(self):
        brief = starter_brief("ice_age")
        brief["must_have"] = [{"rule": "long mountain barrier",
                               "priority": "must"}]
        metrics = {
            "major_continent_count": 4, "largest_land_share": .50,
            "island_count": 14, "inland_sea_area_mkm2": .4,
            "twin_mass_ratio": .6, "primary_separation_deg": 70,
            "polar_land_share": .2, "high_latitude_land_share": .3,
            "tropical_land_share": .2, "coast_complexity": 32,
            "land_fraction": .3,
        }
        contract = evaluate_brief_contract(brief, metrics)
        self.assertTrue(contract["passed"])
        self.assertEqual(contract["score"], 100.0)
        self.assertFalse(contract["fully_evaluated"])
        self.assertEqual(contract["review_required_count"], 1)
        self.assertEqual(contract["status"], "review")

    def test_ice_age_affordances_are_glacial_not_generic(self):
        metrics = {
            "inland_sea_area_mkm2": .5, "twin_mass_ratio": .6,
            "major_continent_count": 4, "largest_land_share": .5,
            "island_count": 12, "coast_complexity": 31,
            "polar_land_share": .2, "high_latitude_land_share": .25,
            "tropical_land_share": .1,
        }
        from world.metrics import story_affordances
        stories = story_affordances(metrics, planet_profile="glaciated")
        joined = " ".join(stories).lower()
        self.assertTrue(any(term in joined for term in
                            ("ice", "glacial", "refugia", "meltwater")))
        self.assertNotIn("rival continental powers", joined)


class TasteGuidanceTests(unittest.TestCase):
    @staticmethod
    def _metrics(signature_value):
        return {
            "shape_signature": [signature_value] * 288,
            "major_continent_count": 4,
            "largest_land_share": 0.5,
            "island_count": 8,
        }

    def test_profile_is_allowlisted_bounded_and_keeps_author_text_private(self):
        raw = {
            "influence": "strong",
            "liked": [{"seed": index, "metrics": self._metrics(10),
                       "note": "private novel idea"}
                      for index in range(30)],
            "rejected": [{"seed": 0, "metrics": self._metrics(0),
                           "reason": "private rejection"},
                         {"seed": 99, "metrics": self._metrics(0)}],
        }
        profile = normalize_taste_profile(raw)
        self.assertEqual(len(profile["liked"]), 24)
        self.assertEqual([row["seed"] for row in profile["rejected"]], [99])
        self.assertNotIn("note", profile["liked"][0])
        self.assertNotIn("reason", profile["rejected"][0])
        self.assertTrue(profile["summary"]["text_is_private"])

    def test_favourite_like_shape_outranks_rejected_like_shape(self):
        profile = normalize_taste_profile({
            "influence": "balanced",
            "liked": [{"seed": 10, "metrics": self._metrics(12)}],
            "rejected": [{"seed": 20, "metrics": self._metrics(2)}],
        })
        liked = assess_candidate_taste(
            {"metrics": self._metrics(11)}, profile)
        rejected = assess_candidate_taste(
            {"metrics": self._metrics(3)}, profile)
        self.assertGreater(liked["affinity"], 0)
        self.assertLess(rejected["affinity"], 0)
        self.assertGreater(liked["bonus"], rejected["bonus"])

    def test_off_profile_has_no_ranking_effect(self):
        profile = normalize_taste_profile({
            "influence": "off",
            "liked": [{"seed": 10, "metrics": self._metrics(12)}],
        })
        result = assess_candidate_taste(
            {"metrics": self._metrics(12)}, profile)
        self.assertFalse(result["applied"])
        self.assertEqual(result["bonus"], 0.0)

    def test_strong_taste_cannot_bypass_hard_brief_constraints(self):
        brief = starter_brief("balanced")
        brief["must_have"] = [
            {"rule": "many islands", "priority": "must"}]

        def fake_preview(seed, archetype, width, height, overrides,
                         include_image, tectonic_intent=None):
            passes = int(seed) % 2 == 1
            metrics = {
                "shape_signature": ([12] if not passes else [2]) * 288,
                "major_continent_count": 4,
                "land_component_count": 22 if passes else 4,
                "island_count": 18 if passes else 0,
                "land_fraction": .3,
                "land_area_mkm2": 140,
                "largest_land_share": .5,
                "second_land_share": .2,
                "twin_mass_ratio": .4,
                "primary_separation_deg": 60,
                "inland_sea_area_mkm2": .2,
                "inland_sea_share": .01,
                "coastline_thousand_km": 180,
                "coast_complexity": 25,
                "polar_land_share": .1,
                "high_latitude_land_share": .2,
                "tropical_land_share": .3,
            }
            return {
                "seed": int(seed), "preset": archetype,
                "metrics": metrics, "stats": {},
                "story_affordances": [],
                "thumbnail": "data:image/jpeg;base64,test"
                if include_image else None,
            }

        taste = {
            "influence": "strong",
            # The favourite resembles the candidates that fail many-islands.
            "liked": [{"seed": 10, "metrics": self._metrics(12)}],
        }
        with patch("world.search._cached_preview", side_effect=fake_preview):
            result = search_candidates(
                brief, count=2, budget=12, search_seed=99,
                width=48, height=24, taste_profile=taste)
        self.assertGreaterEqual(result["pass_count"], 2)
        self.assertTrue(all(
            candidate["contract"]["passed"]
            for candidate in result["results"]))
        self.assertTrue(result["taste_summary"]["enabled"])


class CandidateVisibilityTests(unittest.TestCase):
    def test_controlled_variations_return_all_24_evaluated_structures(self):
        def fake_preview(seed, archetype, width, height, overrides,
                         include_image, tectonic_intent=None):
            return {
                "seed": int(seed),
                "preset": archetype,
                "metrics": {
                    "shape_signature": [int(seed) % 15] * 16,
                    "coast_complexity": 18,
                    "largest_land_share": .5,
                    "major_continent_count": 4,
                    "island_count": 8,
                },
                "stats": {},
                "thumbnail": "data:image/jpeg;base64,test"
                if include_image else None,
            }

        with patch("world.search._cached_preview", side_effect=fake_preview), \
                patch("world.search.evaluate_brief_contract", return_value={
                    "passed": True, "score": 100.0, "checks": []}), \
                patch("world.search.story_affordances", return_value=[]), \
                patch("world.search.assess_candidate_taste", return_value={
                    "applied": False, "bonus": 0.0}):
            result = controlled_variations(
                60613, starter_brief("balanced"), count=24,
                width=48, height=24)

        self.assertEqual(result["budget"], 48)
        self.assertEqual(result["pass_count"], 48)
        self.assertEqual(result["result_count"], 24)
        self.assertEqual(len(result["results"]), 24)
        self.assertTrue(all(
            candidate["parent_seed"] == 60613
            for candidate in result["results"]))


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


class GeologicHistoryTests(unittest.TestCase):
    def test_history_frames_are_high_resolution_and_saved_frames_upgrade(self):
        cfg = CycleConfig(
            seed=17, width=48, height=24, n_plates=7,
            duration_myr=20.0, step_myr=5.0,
            snapshot_interval_myr=20.0)
        history = GeologicCycle(cfg).run()
        with tempfile.TemporaryDirectory() as root:
            history.snapshots[0].state.ice_thickness_m = np.full((24, 48), 300, dtype=np.float32)
            history.snapshots[0].state.sea_level_m = -120
            history.snapshots[0].metrics['sea_level_m'] = -120
            manifest = save_history(history, root, render_frames=True)
            frame_name = os.path.basename(manifest["snapshots"][0]["frame"])
            frame_path = os.path.join(root, "frames", frame_name)
            with Image.open(frame_path) as rendered:
                self.assertEqual(rendered.size, (240, 184))
                expected = np.asarray(rendered).copy()

            render_snapshot(history.snapshots[0], frame_path, scale=3)
            with Image.open(frame_path) as legacy:
                self.assertEqual(legacy.width, 144)
            ensure_saved_history_frame(root, frame_name)
            with Image.open(frame_path) as upgraded:
                self.assertEqual(upgraded.size, (240, 184))
                np.testing.assert_array_equal(np.asarray(upgraded), expected)
                # A same-size old PNG also needs the improved plate strokes.
                legacy_pixels = upgraded.copy()
            legacy_pixels.info.clear()
            legacy_pixels.save(frame_path)
            ensure_saved_history_frame(root, frame_name)
            with Image.open(frame_path) as upgraded:
                self.assertEqual(upgraded.info['cartovox-history-render'], '3')
                np.testing.assert_array_equal(np.asarray(upgraded), expected)

    def test_cycle_is_deterministic_and_records_real_boundary_events(self):
        cfg = CycleConfig(
            seed=60613, width=96, height=48, n_plates=10,
            duration_myr=80.0, step_myr=5.0,
            snapshot_interval_myr=20.0)
        first = GeologicCycle(cfg).run()
        second = GeologicCycle(cfg).run()
        self.assertEqual(
            [snapshot.age_myr for snapshot in first.snapshots],
            [0.0, 20.0, 40.0, 60.0, 80.0])
        self.assertTrue(np.array_equal(
            first.snapshots[-1].state.crust_kind,
            second.snapshots[-1].state.crust_kind))
        self.assertTrue(np.array_equal(
            first.snapshots[-1].state.terrane_id,
            second.snapshots[-1].state.terrane_id))
        totals = {
            name: sum(int(row[name]) for row in first.event_ledger)
            for name in first.event_ledger[0] if name != "age_myr"}
        self.assertGreater(totals["seafloor_spreading"], 0)
        self.assertGreater(totals["continental_rifting"], 0)
        self.assertGreater(totals["opened_rift"], 0)
        self.assertGreater(totals["subduction"], 0)
        self.assertGreater(totals["continental_collision"], 0)
        self.assertGreater(
            first.snapshots[-1].metrics["continental_components"], 1)
        initial_fraction = first.snapshots[0].metrics["continental_crust_fraction"]
        final_fraction = first.snapshots[-1].metrics["continental_crust_fraction"]
        self.assertLess(abs(final_fraction - initial_fraction), 0.03)

    def test_author_mask_and_selected_era_become_a_durable_foundation(self):
        cfg = CycleConfig(
            seed=91, width=64, height=32, n_plates=8,
            duration_myr=40.0, step_myr=5.0,
            snapshot_interval_myr=20.0)
        source = Image.new("RGBA", (128, 64), (0, 0, 0, 255))
        pixels = np.asarray(source).copy()
        pixels[17:47, 28:100, :3] = 255
        source = Image.fromarray(pixels, mode="RGBA")
        with tempfile.TemporaryDirectory() as root:
            mask_path = os.path.join(root, "author-supercontinent.png")
            source.save(mask_path)
            mask = load_initial_mask(mask_path, cfg.width, cfg.height)
            cycle = GeologicCycle(cfg, mask)
            self.assertTrue(np.array_equal(
                cycle.state.crust_kind == CONTINENTAL, mask))
            history = cycle.run()
            manifest = save_history(
                history, root, selected_age_myr=20.0,
                render_frames=False)
            self.assertEqual(
                manifest["selected_foundation"]["selected_age_myr"], 20.0)
            self.assertTrue(os.path.isfile(os.path.join(root, "history.json")))
            self.assertTrue(os.path.isfile(os.path.join(
                root, "selected_foundation.json")))
            with np.load(os.path.join(root, "selected_foundation.npz")) as data:
                self.assertIn("plate_group_id", data.files)
                self.assertIn("rift_progress", data.files)
                self.assertEqual(data["crust_kind"].shape, (cfg.height, cfg.width))

            foundation_path = os.path.join(root, "selected_foundation.json")
            foundation = load_foundation(foundation_path)
            promoted = foundation.resample(64, 128)
            self.assertEqual(promoted["plate_id"].shape, (64, 128))
            world_cfg = replace(
                CONFIG, seed=91, width=128, height=64, out_dir=root,
                geologic_foundation_path="selected_foundation.json",
                n_interior_basins=0, n_hotspots=0)
            world_grid = Grid(128, 64, world_cfg.radius_km)
            tectonics = Tectonics(
                world_grid, world_cfg, np.random.default_rng(world_cfg.seed))
            elevation = tectonics.run()
            provenance = build_tectonic_provenance(
                world_grid, tectonics, elevation, tectonics.land)
            self.assertEqual(len(tectonics.plates), foundation.plate_count)
            self.assertAlmostEqual(tectonics.foundation_selected_age_myr, 20.0)
            self.assertTrue(np.isfinite(elevation).all())
            self.assertTrue(
                provenance["model_scope"]["simulates_supercontinent_cycle"])
            self.assertTrue(provenance["checks"]["finite_foundation_fields"])
            changed = select_saved_foundation(root, 39.0)
            self.assertEqual(changed["selected_age_myr"], 40.0)
            self.assertEqual(
                load_foundation(foundation_path).selected_age_myr, 40.0)
            self.assertEqual(
                read_json(os.path.join(root, "history.json"), {})[
                    "selected_foundation"]["selected_age_myr"], 40.0)

    def test_deep_time_invariants_hold_across_multiple_seeds(self):
        for seed in (7, 101, 60613):
            cfg = CycleConfig(
                seed=seed, width=80, height=40, n_plates=9,
                duration_myr=120.0, step_myr=5.0,
                snapshot_interval_myr=20.0,
                breakup_end_myr=45.0, convergence_start_myr=60.0)
            history = GeologicCycle(cfg).run()
            initial = history.snapshots[0]
            final = history.snapshots[-1]
            self.assertEqual(initial.metrics["continental_components"], 1.0)
            self.assertEqual(final.age_myr, cfg.duration_myr)
            # The continental inventory is allowed to move now, because two
            # processes are entitled to move it: hyper-extension at a rift
            # turns continental crust into ocean floor, and an arc that
            # thickens to continental thickness turns ocean floor into
            # continental crust. What must stay true is that a change in the
            # inventory is always one of those and never the transport quietly
            # eating or manufacturing crust, so the sign has to be explained by
            # the ledger. Across ten seeds at this size the drift reaches 5.2%
            # over a full breakup, all of it rifting; the bound is set just
            # above that.
            drift = (final.metrics["continental_crust_fraction"]
                     - initial.metrics["continental_crust_fraction"])
            self.assertLess(abs(drift), 0.07)
            ledger = {
                name: sum(int(row[name]) for row in history.event_ledger)
                for name in history.event_ledger[0] if name != "age_myr"
            }
            if drift < -1e-6:
                self.assertGreater(ledger["opened_rift"], 0)
            elif drift > 1e-6:
                self.assertGreater(ledger["juvenile_crust"], 0)
            self.assertGreaterEqual(int(final.state.plate_id.min()), 0)
            self.assertLess(int(final.state.plate_id.max()), cfg.n_plates)
            self.assertIn("obliquity_deg", final.metrics["orbital_state"])
            self.assertIn("eccentricity", final.metrics["orbital_state"])
            self.assertIn("precession_deg", final.metrics["orbital_state"])
            for snapshot in history.snapshots:
                self.assertTrue(np.isfinite(snapshot.state.elevation_m).all())
                self.assertTrue(np.isfinite(snapshot.state.temperature_c).all())
                self.assertTrue(np.isfinite(snapshot.state.precipitation_mm).all())
            totals = {
                name: sum(int(row[name]) for row in history.event_ledger)
                for name in history.event_ledger[0] if name != "age_myr"
            }
            for process in (
                    "seafloor_spreading", "continental_rifting", "subduction",
                    "continental_collision"):
                self.assertGreater(totals[process], 0)

    def test_a_history_makes_a_world_of_several_landmasses_not_one(self):
        """The tester's report: Deep Time only ever produced huge continents.

        It did, and for two reasons that both had to go. The plate mosaic was
        spread evenly over the sphere, so a supercontinent covering a third of
        it sat on about four plates and could only break into about four
        pieces; and nothing in the model could build land anywhere except
        where land already was, so an ocean was necessarily empty. On the
        twelve seeds this was measured over, the old model put a median 94.5%
        of all land in one mass at the era Studio kept by default, and five of
        them ended with a single landmass holding essentially all of it.

        The thresholds below are deliberately far looser than what is measured
        now (a median of 57% at Studio's own resolution). A Pangaea is a
        legitimate world and the point is not to forbid one; it is to catch
        the model going back to making nothing else.
        """
        shares = []
        for seed in (7, 101, 60613, 314159):
            cfg = CycleConfig(
                seed=seed, width=120, height=60, n_plates=10,
                duration_myr=240.0, step_myr=5.0, snapshot_interval_myr=20.0,
                breakup_end_myr=86.0, convergence_start_myr=110.0)
            history = GeologicCycle(cfg).run()

            # The era a first foundation keeps is chosen for its continents,
            # so it is not the reassembled one a cycle necessarily ends on.
            era = history.nearest_snapshot(most_distinct_era_myr(history))
            self.assertLess(era.age_myr, cfg.duration_myr)
            self.assertGreater(era.age_myr, 0.0)

            metrics = era.metrics
            self.assertGreaterEqual(metrics["land_components"], 3.0)
            shares.append(float(metrics["largest_land_component_share"]))

            # The ocean builds land of its own: arcs stand over ocean-ocean
            # trenches and volcanoes over fixed plumes, and some of that crust
            # thickens until it is continental crust in its own right.
            ledger = {
                name: sum(int(row[name]) for row in history.event_ledger)
                for name in history.event_ledger[0] if name != "age_myr"
            }
            self.assertGreater(ledger["island_arc"], 0)
            self.assertGreater(ledger["hotspot_volcanism"], 0)
            self.assertGreater(ledger["juvenile_crust"], 0)
            oceanic_islands = ((era.state.crust_kind == OCEANIC)
                               & (era.state.relative_elevation_m > 0.0))
            self.assertGreater(int(oceanic_islands.sum()), 0)

        self.assertLess(max(shares), 0.85)
        self.assertLess(sum(shares) / len(shares), 0.65)


class OrbitalAndTideTests(unittest.TestCase):
    def test_stellar_flux_obeys_distance_and_eccentricity(self):
        near_cfg = replace(
            CONFIG, star_luminosity_solar=1.0, orbital_distance_au=1.0,
            orbital_eccentricity=0.0)
        far_cfg = replace(near_cfg, orbital_distance_au=2.0)
        near = fixed_orbital_state(near_cfg)
        far = fixed_orbital_state(far_cfg)
        self.assertAlmostEqual(
            annual_mean_stellar_flux(far)
            / annual_mean_stellar_flux(near), 0.25, places=7)

        eccentric = fixed_orbital_state(replace(
            near_cfg, orbital_eccentricity=0.2, periapsis_phase_deg=0.0))
        periapsis = float(stellar_flux_wm2(eccentric, 0.0))
        apoapsis = float(stellar_flux_wm2(eccentric, 0.5))
        self.assertAlmostEqual(periapsis / apoapsis, 2.25, places=6)

    def test_stellar_luminosity_changes_the_climate_heat_budget(self):
        grid = Grid(80, 40, CONFIG.radius_km)
        land = grid.xyz[..., 0] > 0.18
        elevation = np.where(land, 180.0, -2800.0)
        base = replace(
            CONFIG, width=80, height=40, current_iterations=18,
            sst_advect_iterations=3, moisture_iterations=10,
            heat_transport_passes=3)
        dim = Climate(
            grid, replace(base, star_luminosity_solar=0.72),
            elevation, land).run()
        bright = Climate(
            grid, replace(base, star_luminosity_solar=1.32),
            elevation, land).run()
        high_flux = Climate(
            grid, replace(base, solar_constant=1600.0),
            elevation, land).run()
        self.assertGreater(
            float(np.mean(bright.temp_annual - dim.temp_annual)), 20.0)
        self.assertLess(dim.radiative_temperature_offset_c, 0.0)
        self.assertGreater(bright.radiative_temperature_offset_c, 0.0)
        self.assertGreater(high_flux.radiative_temperature_offset_c, 0.0)

    def test_milankovitch_state_is_deterministic_bounded_and_time_varying(self):
        cfg = CycleConfig(seed=1977)
        first = milankovitch_state(cfg, 12.345)
        repeat = milankovitch_state(cfg, 12.345)
        later = milankovitch_state(cfg, 12.362)
        self.assertEqual(first, repeat)
        self.assertNotEqual(first, later)
        self.assertGreaterEqual(first.obliquity_deg, 0.0)
        self.assertLessEqual(first.obliquity_deg, 90.0)
        self.assertGreaterEqual(first.eccentricity, 0.0)
        self.assertLessEqual(first.eccentricity, 0.35)

    def test_deep_time_star_and_distance_change_climate_proxy(self):
        common = dict(
            seed=44, width=48, height=24, duration_myr=100.0,
            milankovitch_enabled=False)
        dim_cycle = GeologicCycle(CycleConfig(
            **common, star_luminosity_solar=0.70,
            orbital_distance_au=1.15))
        bright_cycle = GeologicCycle(CycleConfig(
            **common, star_luminosity_solar=1.30,
            orbital_distance_au=0.92))
        elevation = np.zeros((24, 48), dtype=np.float32)
        dim_temp, _ = dim_cycle._climate(50.0, elevation)
        bright_temp, _ = bright_cycle._climate(50.0, elevation)
        self.assertGreater(float(np.mean(bright_temp - dim_temp)), 25.0)

    def test_lunar_and_stellar_tides_create_bounded_intertidal_coasts(self):
        grid = Grid(96, 48, CONFIG.radius_km)
        land = grid.xyz[..., 0] > 0.12
        elevation = np.where(land, 5.0, -80.0)
        earthlike = Tides(grid, replace(
            CONFIG, width=96, height=48, max_tidal_range_m=18.0),
            elevation, land).run()
        double_moon = Tides(grid, replace(
            CONFIG, width=96, height=48, moon_mass_lunar=2.0,
            max_tidal_range_m=18.0), elevation, land).run()
        self.assertGreater(earthlike.stats["stellar_equilibrium_range_m"], 0.0)
        self.assertGreater(earthlike.stats["lunar_equilibrium_range_m"], 0.0)
        self.assertGreater(
            double_moon.stats["equilibrium_range_m"],
            earthlike.stats["equilibrium_range_m"])
        self.assertLessEqual(float(earthlike.tidal_range_m.max()), 18.0)
        self.assertGreater(earthlike.stats["intertidal_area_km2"], 0.0)
        self.assertTrue(np.isfinite(earthlike.intertidal_fraction).all())

    def test_the_tide_period_is_the_moons_or_half_a_solar_day(self):
        from world.tides import semidiurnal_period_hours
        # Earth's lunar tide turns about every 12.4 hours. The same day with
        # no moon turns every 12, which is Earth's own solar tide: the day
        # length is the solar day the calendar counts.
        self.assertAlmostEqual(semidiurnal_period_hours(24.0, 27.3217, 1.0), 12.42, delta=0.05)
        self.assertEqual(semidiurnal_period_hours(24.0, 27.3217, 0.0), 12.0)
        self.assertEqual(semidiurnal_period_hours(26.0, 0.1, 0.0), 13.0)
        # A moon that keeps pace with the ground raises a tide that stands still.
        self.assertEqual(semidiurnal_period_hours(24.0, 1.0, 1.0), float("inf"))

    def test_a_moonless_world_has_the_stars_tide_alone(self):
        grid = Grid(96, 48, CONFIG.radius_km)
        land = grid.xyz[..., 0] > 0.12
        elevation = np.where(land, 5.0, -80.0)
        base = replace(CONFIG, width=96, height=48, max_tidal_range_m=18.0)
        earthlike = Tides(grid, base, elevation, land).run()
        moonless = Tides(grid, replace(base, moon_mass_lunar=0.0),
                         elevation, land).run()
        self.assertEqual(moonless.stats["lunar_equilibrium_range_m"], 0.0)
        self.assertEqual(moonless.stats["stellar_equilibrium_range_m"],
                         earthlike.stats["stellar_equilibrium_range_m"])
        # Two highs a local day, and no springs or neaps to compare.
        self.assertEqual(moonless.stats["semidiurnal_period_hours"],
                         CONFIG.day_length_hours / 2.0)
        self.assertIsNone(moonless.stats["spring_to_neap_range_ratio"])
        self.assertLess(float(moonless.tidal_range_m.max()),
                        float(earthlike.tidal_range_m.max()))
        # A moon keeps its own rhythm and its springs; tides switched off
        # still report no ratio at all, moon or not.
        self.assertGreater(earthlike.stats["semidiurnal_period_hours"],
                           CONFIG.day_length_hours / 2.0)
        self.assertGreater(earthlike.stats["spring_to_neap_range_ratio"], 1.0)
        off = Tides(grid, replace(base, moon_mass_lunar=0.0, tides_enabled=False),
                    elevation, land).run()
        self.assertEqual(off.stats["spring_to_neap_range_ratio"], 0.0)

    def test_orbital_provenance_records_forcing_and_model_scope(self):
        grid = Grid(64, 32, CONFIG.radius_km)
        land = grid.xyz[..., 0] > 0.15
        elevation = np.where(land, 80.0, -900.0)
        cfg = replace(
            CONFIG, width=64, height=32, current_iterations=12,
            sst_advect_iterations=2, moisture_iterations=8,
            heat_transport_passes=2, orbital_eccentricity=0.08)
        climate = Climate(grid, cfg, elevation, land).run()
        tides = Tides(grid, cfg, elevation, land,
                      orbital_state=climate.orbital_state).run()
        with tempfile.TemporaryDirectory() as root:
            summary = write_orbital_provenance(root, climate, tides)
            manifest = read_json(os.path.join(root, summary["manifest"]), {})
        self.assertEqual(manifest["schema_version"], 1)
        self.assertAlmostEqual(
            manifest["orbital_state"]["eccentricity"], 0.08)
        self.assertEqual(len(manifest["seasonal_samples"]), 4)
        self.assertFalse(manifest["model_scope"]["n_body_orbital_integration"])
        self.assertFalse(manifest["model_scope"]["tides_are_hourly_hydrodynamics"])


class CommunityFeedbackTests(unittest.TestCase):
    def test_repeated_crust_adjustment_diagnostic_is_deduplicated(self):
        import world.tectonics as tectonics
        key = (0.4, 0.36, 0.54)
        tectonics._CRUST_ADJUSTMENT_NOTICES.discard(key)
        with patch("builtins.print") as printer:
            self.assertTrue(tectonics._note_crust_adjustment(*key))
            self.assertFalse(tectonics._note_crust_adjustment(*key))
        self.assertEqual(printer.call_count, 1)

    def test_named_realm_institution_controls_government_label(self):
        self.assertEqual(
            government_implied_by_name("Sultanate of Lazurasuq")[0],
            "Sultanate")
        self.assertEqual(
            government_implied_by_name("Province of Hildorik")[0],
            "Provincial Administration")
        self.assertEqual(
            government_implied_by_name("Hold of Sigwold")[0],
            "Confederated Hold")
        self.assertIsNone(government_implied_by_name("Uirariki"))

    def test_rain_fed_cultures_expose_their_local_niche(self):
        coastal = culture_archetype("rain-fed agrarian heartland", {
            "coast_distance_km": 40, "shore_distance_km": 0.0, "biome": "temperate forest",
            "precip_mm": 900, "lat": 20, "elevation_m": 100,
        })
        upland = culture_archetype("rain-fed agrarian heartland", {
            "coast_distance_km": 500, "shore_distance_km": 486.0, "biome": "temperate forest",
            "precip_mm": 900, "lat": 20, "elevation_m": 1200,
        })
        self.assertEqual(coastal, "coastal rain-fed farmers")
        self.assertEqual(upland, "upland rain-fed farmers")
        # Coastal is one line from the sea's edge (civilization.COASTAL_KM),
        # or a port: 106 km between cell centres is 80 km from the shore.
        far = {"coast_distance_km": 106, "shore_distance_km": 79.8, "biome": "temperate forest",
               "precip_mm": 900, "lat": 20, "elevation_m": 100}
        self.assertEqual(culture_archetype("rain-fed agrarian heartland", far),
                         "temperate forest rain-fed farmers")
        self.assertEqual(culture_archetype("rain-fed agrarian heartland", dict(far, port=True)),
                         "coastal rain-fed farmers")

    def test_four_way_plate_cross_is_repaired_to_a_triple_junction(self):
        plate_id = np.array([[0, 1], [2, 3]], dtype=np.int32)
        scores = np.zeros((4, 2, 2), dtype=float)
        for y in range(2):
            for x in range(2):
                scores[plate_id[y, x], y, x] = 1.0
        scores[1, 0, 0] = 0.99
        self.assertGreater(count_four_way_junctions(plate_id), 0)
        repaired, changed = repair_four_way_junctions(plate_id, scores)
        self.assertEqual(changed, 1)
        self.assertEqual(count_four_way_junctions(repaired), 0)

    def test_interior_basins_are_elongated_multi_lobed_systems(self):
        cfg = replace(
            CONFIG, seed=991, width=96, height=48,
            n_interior_basins=1, interior_basin_aspect_min=2.0,
            interior_basin_aspect_max=2.0, interior_basin_lobes=3)
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
        tectonics.craton_field = np.full((grid.h, grid.w), 600.0)
        depression = tectonics._interior_basins(
            np.ones((grid.h, grid.w), dtype=float))
        basin = tectonics.interior_basins[0]
        self.assertTrue(np.isfinite(depression).all())
        self.assertGreater(float(depression.max()), 0.0)
        self.assertEqual(basin["lobe_count"], 3)
        self.assertAlmostEqual(basin["aspect_ratio"], 2.0)
        self.assertGreater(basin["major_axis_km"], basin["minor_axis_km"])

    def test_web_mercator_is_square_and_preserves_the_equator(self):
        rows = np.repeat(np.arange(180, dtype=np.uint8)[:, None], 360, axis=1)
        source = Image.fromarray(rows, mode="L")
        first = reproject_equirectangular_image(source)
        second = reproject_equirectangular_image(source)
        self.assertEqual(first.size, (360, 360))
        self.assertEqual(first.tobytes(), second.tobytes())
        self.assertAlmostEqual(float(mercator_y(WEB_MERCATOR_MAX_LAT)),
                               np.pi, places=6)
        # Centre rows in both projections represent the equator.
        self.assertLess(abs(first.getpixel((180, 180)) - 90), 2)
        # Web Mercator clips near 85 degrees rather than smearing the pole.
        self.assertGreater(first.getpixel((180, 0)), 2)

    def test_legacy_world_rebuilds_clean_projection_sources(self):
        height, width = 32, 64
        yy, xx = np.mgrid[0:height, 0:width]
        land = ((xx - 32) ** 2 / 18 ** 2 +
                (yy - 16) ** 2 / 9 ** 2) < 1
        elevation = np.where(land, 700.0, -3400.0)
        zeros = np.zeros_like(elevation)
        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"),
                elevation=elevation, land=land,
                drainage_km2=zeros, is_river=zeros.astype(bool),
                lake=zeros.astype(bool), salt_pan=zeros.astype(bool),
                biome_id=zeros.astype(np.int16), canopy=zeros,
            )
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"draw_titles": True}, handle)
            relief_path = render_saved_projection_source(root, "relief")
            biome_path = render_saved_projection_source(root, "biomes")
            with Image.open(relief_path) as relief, Image.open(biome_path) as biomes:
                self.assertEqual(relief.size, (width, height))
                self.assertEqual(biomes.size, (width, height))
                # A caption bar would make the entire upper-left corner dark.
                self.assertGreater(sum(relief.convert("RGB").getpixel((2, 2))), 80)

    def test_black_and_white_style_is_printable_high_contrast(self):
        grid = Grid(64, 32, 6371.0)
        yy, xx = np.mgrid[0:grid.h, 0:grid.w]
        land = ((xx - 32) ** 2 / 18 ** 2 + (yy - 16) ** 2 / 9 ** 2) < 1
        elev = np.where(land, 300 + 2400 * np.exp(
            -((xx - 32) ** 2 + (yy - 16) ** 2) / 80), -3600).astype(float)
        hydro = SimpleNamespace(
            is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
        image = render_ink_style(
            grid, elev, land, hydro, width_px=320,
            canopy=np.where(land, 0.7, 0.0))
        self.assertEqual(image.mode, "L")
        self.assertEqual(image.size, (320, 160))
        low, high = image.getextrema()
        self.assertLess(low, 30)
        self.assertGreater(high, 245)
        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"), elevation=elev, land=land,
                is_river=hydro.is_river, lake=hydro.lake,
                canopy=np.where(land, 0.7, 0.0))
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"radius_km": 6371.0}, handle)
            with open(os.path.join(root, "world_summary.json"), "w") as handle:
                json.dump({"names": {}}, handle)
            output = render_saved_ink_style(root, width_px=320)
            self.assertTrue(os.path.isfile(output))

    def test_clean_base_has_only_land_water_and_outer_coastline(self):
        grid = Grid(64, 32, 6371.0)
        yy, xx = np.mgrid[0:grid.h, 0:grid.w]
        land = ((xx - 32) ** 2 / 18 ** 2 +
                (yy - 16) ** 2 / 9 ** 2) < 1
        elevation = np.where(land, 500.0, -3500.0)
        realm = np.full(land.shape, -1, dtype=np.int16)
        realm[land & (xx < 32)] = 0
        realm[land & (xx >= 32)] = 1
        hydro = SimpleNamespace(
            is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
        image = render_political_base_style(
            grid, elevation, land, hydro, width_px=320,
            settle=SimpleNamespace(realm=realm))
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.size, (320, 160))
        self.assertEqual(image.getpixel((10, 10)), (70, 137, 184))
        self.assertEqual(image.getpixel((130, 80)), (255, 255, 255))
        self.assertEqual(image.getpixel((160, 80)), (255, 255, 255))

        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"), elevation=elevation,
                land=land, is_river=hydro.is_river, lake=hydro.lake,
                realm=realm)
            output = render_saved_political_style(root, width_px=320)
            self.assertTrue(os.path.isfile(output))
            self.assertFalse(saved_derived_style_needs_refresh(root, "political"))

    def test_realm_territory_style_is_separate_from_clean_base(self):
        grid = Grid(64, 32, 6371.0)
        yy, xx = np.mgrid[0:grid.h, 0:grid.w]
        land = ((xx - 32) ** 2 / 18 ** 2 +
                (yy - 16) ** 2 / 9 ** 2) < 1
        elevation = np.where(land, 500.0, -3500.0)
        realm = np.full(land.shape, -1, dtype=np.int16)
        realm[land & (xx < 32)] = 0
        realm[land & (xx >= 32)] = 1
        hydro = SimpleNamespace(
            is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
        image = render_realm_territory_style(
            grid, elevation, land, hydro, width_px=320,
            settle=SimpleNamespace(realm=realm))
        self.assertNotEqual(image.getpixel((130, 80)),
                            image.getpixel((190, 80)))
        self.assertLess(sum(image.getpixel((160, 80))), 350)

        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"), elevation=elevation,
                land=land, is_river=hydro.is_river, lake=hydro.lake,
                realm=realm)
            output = render_saved_realm_style(root, width_px=320)
            self.assertTrue(os.path.isfile(output))

    def test_grimdark_style_does_not_draw_realm_frontiers(self):
        grid = Grid(64, 32, 6371.0)
        yy, xx = np.mgrid[0:grid.h, 0:grid.w]
        land = ((xx - 32) ** 2 / 18 ** 2 +
                (yy - 16) ** 2 / 9 ** 2) < 1
        elevation = np.where(land, 900.0, -3500.0)
        realm = np.where(land, (xx >= 32).astype(np.int16), -1)
        hydro = SimpleNamespace(
            is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
        without_realms = render_grimdark_style(
            grid, elevation, land, hydro, width_px=320)
        with_realms = render_grimdark_style(
            grid, elevation, land, hydro, width_px=320,
            settle=SimpleNamespace(realm=realm))
        self.assertTrue(np.array_equal(
            np.asarray(without_realms), np.asarray(with_realms)))

        with tempfile.TemporaryDirectory() as root:
            np.savez_compressed(
                os.path.join(root, "world_data.npz"), elevation=elevation,
                land=land, is_river=hydro.is_river, lake=hydro.lake,
                realm=realm)
            with open(os.path.join(root, "world_summary.json"), "w") as handle:
                json.dump({"names": {}}, handle)
            output = render_saved_derived_style(root, "grimdark", width_px=320)
            self.assertTrue(os.path.isfile(output))
            self.assertFalse(saved_derived_style_needs_refresh(root, "grimdark"))

    def test_tectonic_provenance_states_scope_and_motion_basis(self):
        cfg = replace(CONFIG, seed=717, width=96, height=48)
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
        elevation = tectonics.run()
        report = build_tectonic_provenance(
            grid, tectonics, elevation, tectonics.land)
        self.assertEqual(report["plate_count"], cfg.n_plates)
        self.assertFalse(report["model_scope"]["simulates_geological_time"])
        self.assertFalse(report["model_scope"]["simulates_supercontinent_cycle"])
        self.assertIsNone(tectonics.foundation)
        self.assertEqual(len(report["boundaries"]), 6)
        self.assertTrue(report["checks"]["finite_motion_fields"])
        self.assertTrue(report["checks"]["triple_junction_topology_only"])
        self.assertTrue(
            report["checks"]["plate_motion_correlated_with_primary_ridges"])
        self.assertTrue(
            report["checks"]["primary_ridges_realized_as_divergent_boundaries"])
        self.assertTrue(report["checks"]["leading_edge_uplift_signal_positive"])
        self.assertTrue(report["checks"]["coastal_elevation_transition_present"])
        self.assertEqual(report["plate_topology"]["four_way_junction_blocks"], 0)
        self.assertTrue(all("euler_pole" in plate for plate in report["plates"]))
        self.assertEqual(
            report["plate_motion"]["primary_ridge_count"],
            cfg.primary_ridge_count)
        self.assertGreater(
            report["plate_motion"]["mean_plate_alignment_away_from_ridges"],
            0.55)
        coast = report["coastal_transition"]
        self.assertTrue(coast["applied"])
        self.assertLessEqual(
            coast["shoreline_jump_p90_after_m"],
            coast["shoreline_jump_p90_before_m"])

    def test_coastal_grading_preserves_outline_and_inserts_intermediate_relief(self):
        cfg = replace(CONFIG, seed=818, width=72, height=36)
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
        tectonics.btype = np.zeros((cfg.height, cfg.width), dtype=np.int8)
        land = np.zeros((cfg.height, cfg.width), dtype=bool)
        land[:, 18:54] = True
        elevation = np.where(land, 4600.0, -4200.0)

        graded = tectonics.grade_coastal_margins(elevation, 0.0)

        np.testing.assert_array_equal(graded > 0.0, land)
        transition = tectonics.coastal_transition
        self.assertTrue(transition["applied"])
        self.assertGreater(transition["intermediate_elevation_share"], 0.0)
        self.assertLess(
            transition["shoreline_jump_p90_after_m"],
            transition["shoreline_jump_p90_before_m"])

    def test_recenter_rotates_ridge_and_euler_metadata_with_rasters(self):
        cfg = replace(CONFIG, seed=919, width=96, height=48,
                      n_interior_basins=0, n_hotspots=0)
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
        tectonics.run()
        anchor_before = tectonics.primary_ridge_anchors[0]["xyz"].copy()
        euler_before = tectonics.plates[0].euler.copy()
        shift = 17
        angle = 2.0 * np.pi * shift / cfg.width
        rotation = np.array([
            [np.cos(angle), -np.sin(angle), 0.0],
            [np.sin(angle), np.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ])

        recenter_fields(tectonics, shift, cfg.height, cfg.width)

        np.testing.assert_allclose(
            tectonics.primary_ridge_anchors[0]["xyz"],
            rotation @ anchor_before)
        np.testing.assert_allclose(
            tectonics.plates[0].euler, rotation @ euler_before)

    def test_multi_seed_audit_finds_near_duplicates_and_writes_gallery(self):
        signatures = [
            [0] * 288,
            [0] * 288,
            [15 if i % 3 == 0 else 0 for i in range(288)],
        ]
        thumbnail = image_to_base64(Image.new("RGB", (48, 24), "navy"))
        previews = []
        for index, signature in enumerate(signatures):
            previews.append({
                "seed": 100 + index,
                "preset": "balanced",
                "thumbnail": thumbnail,
                "contract": {"passed": index != 1},
                "metrics": {
                    "shape_signature": signature,
                    "major_continent_count": 4,
                    "island_count": 10,
                    "land_fraction": 0.31,
                    "largest_land_share": 0.55,
                    "polar_land_share": 0.1,
                    "coast_complexity": 25,
                    "inland_sea_area_mkm2": 0.4,
                },
            })
        analysis = analyze_previews(previews)
        self.assertEqual(analysis["seed_count"], 3)
        self.assertAlmostEqual(analysis["contract_pass_rate"], 2 / 3, places=4)
        self.assertEqual(
            analysis["shape_diversity"]["near_duplicate_pair_count"], 1)
        with tempfile.TemporaryDirectory() as root:
            path = render_contact_sheet(
                previews, os.path.join(root, "gallery.png"), columns=2)
            with Image.open(path) as gallery:
                self.assertGreater(gallery.width, 48)
                self.assertGreater(gallery.height, 24)


if __name__ == "__main__":
    unittest.main()
