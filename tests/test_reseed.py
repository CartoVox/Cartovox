"""Reseed: the same inputs under another seed, a new world beside the old.

What these tests defend:

* the prepared foundation of an imported or drawn world travels from the
  world folder byte for byte, with its class raster and workshop report,
  so the coastline is not confirmed a second time;
* each scope moves exactly the seed it names: ``world`` the world seed,
  ``story`` only the story seed, ``terrain`` the world seed while the story
  seed holds;
* worlds that cannot be reseeded honestly (a deep-time promotion, a lost
  foundation, no recorded seed) are refused with a reason;
* the route previews without launching, launches with lineage, and the
  source world is never written to.
"""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from studio_routes.jobs import dispatch_job_route
from world import reseed
from world.manifest import ensure_manifest, record_revision, save_world_brief
from world.map_intent import sidecar_path, write_sidecar


def _mask_png(width=64, height=32):
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    rgb[...] = (24, 72, 156)
    rgb[8:24, 10:50] = 255
    buffer = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buffer, "PNG")
    return buffer.getvalue()


def _saved_world(world_dir, *, seed=4471, story_seed=-1, with_terrain=True,
                 history=False, classes=True, world_id="world_test"):
    config = {"seed": seed, "story_seed": story_seed, "width": 240, "height": 120,
              "relief_scale": 1.3}
    if with_terrain:
        config.update({"terrain_heightmap_path": "source_heightfield.png",
                       "terrain_image_mode": "land-water",
                       "terrain_sea_level_fraction": 0.5,
                       "terrain_complete_world": False})
    with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    brief = {"schema_version": 2, "thesis": "Rival shores.",
             "topology": {"archetype": "inland_sea"}}
    terrain_report = None
    if with_terrain:
        prepared = os.path.join(world_dir, "source_heightfield.png")
        with open(prepared, "wb") as handle:
            handle.write(_mask_png())
        with open(os.path.join(world_dir, "source_map_original.jpg"), "wb") as handle:
            handle.write(b"original-bytes")
        if classes:
            raster = np.full((32, 64), 255, dtype=np.uint8)
            raster[8:24, 10:50] = 3
            write_sidecar(sidecar_path(prepared), raster)
        terrain_report = {
            "schema_version": 1, "source_filename": "coast.png",
            "using_kind": "land-water", "sea_level": 0.5, "operations": [],
            "reading": {"readable": classes, "classes": {"forest": 0.3} if classes else {}},
            "interview": {"answers": {"relief_placement": "coastal"},
                          "lines": ["Where should the mountains rise? Along the coasts."]},
            "world_completion": {"enabled": False},
            "drawn_canvas": {"river_count": 2, "label_count": 1, "rivers": [], "labels": []},
        }
        with open(os.path.join(world_dir, "terrain_import_recipe.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(terrain_report, handle)
    ensure_manifest(world_dir, world_id=world_id, seed=seed, preset="inland_sea",
                    name="Tapurangi")
    save_world_brief(world_dir, brief)
    record_revision(world_dir, kind="generation", label="Initial generation",
                    extra={
                        "atlas": False, "tier": "quick",
                        "atlas_options": {"quality": "draft", "label_output": "named",
                                          "label_profile": "quiet", "lake_profile": "major",
                                          "include_world": True, "include_continents": False,
                                          "include_regions": True, "projection": "equal-earth",
                                          # never chosen, saved as null by the runner
                                          "village_label_density": None},
                        "overrides": {"relief_scale": 1.3,
                                      **({"story_seed": story_seed} if story_seed >= 0 else {})},
                        "geologic_history_id": "hist_1" if history else None,
                        "terrain_import": terrain_report,
                    })
    return world_dir


class PlanTests(unittest.TestCase):
    def test_the_prepared_foundation_travels_byte_for_byte_without_reconfirmation(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            before = sorted(os.listdir(world_dir))
            plan = reseed.plan_reseed(world_dir, seed=9001, scope="world")
            self.assertEqual(sorted(os.listdir(world_dir)), before)
            terrain = plan["terrain"]
            # The original is handed on by path: a gigabyte picture never
            # enters the server to be copied into the new world.
            self.assertEqual(terrain["source_bytes"],
                             os.path.join(world_dir, "source_map_original.jpg"))
            with open(terrain["source_bytes"], "rb") as handle:
                self.assertEqual(handle.read(), b"original-bytes")
        self.assertEqual(terrain["bytes"], _mask_png())
        self.assertEqual(terrain["filename"], "source_heightfield.png")
        self.assertEqual(terrain["source_filename"], "source_map_original.jpg")
        preparation = terrain["preparation"]
        self.assertEqual(preparation["terrain_image_mode"], "land-water")
        self.assertEqual(preparation["terrain_sea_level_fraction"], 0.5)
        self.assertEqual(int(preparation["class_index"][10, 20]), 3)
        self.assertEqual(preparation["report"]["reseeded_from"]["source_seed"], 4471)
        self.assertFalse(preparation["report"]["world_completion"]["enabled"])
        self.assertTrue(terrain["readable"] and terrain["drawn"] and terrain["categorical"])
        self.assertEqual(plan["seed"], 9001)
        self.assertEqual(plan["story_seed"], -1)
        self.assertNotIn("story_seed", plan["overrides"])
        self.assertEqual(plan["overrides"]["relief_scale"], 1.3)
        self.assertEqual(plan["preset"], "inland_sea")
        self.assertEqual(plan["tier"], "quick")
        self.assertEqual(plan["brief"]["thesis"], "Rival shores.")
        self.assertIn("the coastline you confirmed and the cover you painted",
                      plan["keeps"])
        self.assertIn("your drawn rivers, labels", plan["keeps"])
        self.assertIn("the relief inside your coastline", plan["changes"])
        self.assertIn("every name", plan["changes"])
        self.assertTrue(plan["lineage"]["source_world_id"])
        self.assertEqual(plan["lineage"]["source_world_id"], plan["source"]["id"])
        self.assertEqual(plan["lineage"]["source_world_name"], "Tapurangi")
        self.assertIn("seed 9001", plan["summary"])

    def test_the_story_scope_moves_only_the_story_seed(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            plan = reseed.plan_reseed(world_dir, seed=77, scope="story")
        self.assertEqual(plan["seed"], 4471)
        self.assertEqual(plan["story_seed"], 77)
        self.assertEqual(plan["overrides"]["story_seed"], 77)
        self.assertIn("the saved physical seed and simulation settings", plan["keeps"])
        self.assertEqual(plan["changes"][0], "places of power")
        self.assertNotIn("the relief inside your coastline", plan["changes"])
        self.assertIn("story seed 77 using the saved physical settings", plan["summary"])

    def test_the_terrain_scope_keeps_the_story_seed_the_world_already_had(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir, story_seed=505)
            plan = reseed.plan_reseed(world_dir, seed=9002, scope="terrain")
            self.assertEqual(plan["source"]["story_seed"], 505)
            # And a world whose story followed its seed keeps that seed.
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            plan = reseed.plan_reseed(world_dir, seed=9002, scope="terrain")
        self.assertEqual(plan["seed"], 9002)
        self.assertEqual(plan["story_seed"], 4471)
        self.assertEqual(plan["overrides"]["story_seed"], 4471)
        self.assertIn("names and lore only as far as the new land forces them",
                      plan["changes"])

    def test_a_random_seed_never_repeats_the_one_it_replaces(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            for _ in range(5):
                plan = reseed.plan_reseed(world_dir, scope="world")
                self.assertNotEqual(plan["seed"], 4471)
                self.assertTrue(0 < plan["seed"] <= reseed.MAX_SEED)
        for _ in range(50):
            self.assertNotEqual(reseed.random_seed(avoid=1), 1)

    def test_a_generated_world_without_an_import_reseeds_its_continents(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir, with_terrain=False)
            plan = reseed.plan_reseed(world_dir, seed=12, scope="world")
        self.assertIsNone(plan["terrain"])
        self.assertEqual(plan["changes"][0], "the continents and their relief")
        public = reseed.public_plan(plan)
        self.assertIsNone(public["terrain"])

    def test_refusals_say_why(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir, history=True)
            with self.assertRaisesRegex(ValueError, "deep-time"):
                reseed.plan_reseed(world_dir, scope="world")
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            os.remove(os.path.join(world_dir, "source_heightfield.png"))
            with self.assertRaisesRegex(ValueError, "no longer in its folder"):
                reseed.plan_reseed(world_dir, scope="world")
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            with self.assertRaisesRegex(ValueError, "scope"):
                reseed.plan_reseed(world_dir, scope="everything")
            with self.assertRaisesRegex(ValueError, "seed must be"):
                reseed.plan_reseed(world_dir, seed=-5, scope="world")

    def test_the_public_plan_carries_no_bytes(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir, classes=False)
            plan = reseed.plan_reseed(world_dir, seed=1, scope="world")
        public = reseed.public_plan(plan)
        json.dumps(public)
        self.assertEqual(public["terrain"]["filename"], "source_heightfield.png")
        self.assertFalse(public["terrain"]["has_classes"])
        self.assertFalse(public["terrain"]["readable"])
        self.assertIn("the coastline you confirmed", public["keeps"])


def plan_options(world_dir):
    return reseed.plan_reseed(str(world_dir), seed=1, scope="world")["atlas_options"]


class Launcher:
    def __init__(self):
        self.launches = []

    def __call__(self, spec):
        self.launches.append(spec)
        response = {"status": "started", "world_id": spec.world_id}
        response.update(spec.started_response)
        return response, 200


def _dispatch(root, body, launcher=None):
    launcher = launcher or Launcher()
    response = dispatch_job_route(
        "/api/worlds/world_test/reseed", body=body, worlds_root=str(root),
        context={"worlds_root": lambda: str(root), "launch": launcher})
    return response, launcher


class RouteTests(unittest.TestCase):
    def test_preview_describes_the_plan_and_launches_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            _saved_world(str(Path(root, "world_test").mkdir() or Path(root, "world_test")))
            response, launcher = _dispatch(root, {"scope": "story", "seed": 5, "preview": True})
            self.assertEqual(response.status, 200, response.body)
            plan = response.body["plan"]
            self.assertEqual(plan["story_seed"], 5)
            self.assertEqual(plan["seed"], 4471)
            self.assertNotIn("bytes", json.dumps(plan))
            self.assertEqual(launcher.launches, [])

    def test_launch_builds_a_generation_with_lineage_and_the_foundation(self):
        with tempfile.TemporaryDirectory() as root:
            world_dir = Path(root, "world_test")
            world_dir.mkdir()
            _saved_world(str(world_dir))
            before = sorted(os.listdir(world_dir))
            response, launcher = _dispatch(root, {"scope": "world", "seed": 31})
            self.assertEqual(response.status, 200, response.body)
            self.assertEqual(response.body["seed"], 31)
            self.assertEqual(response.body["scope"], "world")
            self.assertEqual(response.body["source_world_id"], "world_test")
            self.assertNotEqual(response.body["world_id"], "world_test")
            self.assertEqual(sorted(os.listdir(world_dir)), before)
            launch = launcher.launches[0]
            self.assertEqual(launch.kind, "generation")
            self.assertTrue(launch.exclusive and launch.cancellable)
            self.assertIn("reseeding Tapurangi (world scope): seed 31", launch.first_line)
            self.assertIn("from the confirmed foundation map", launch.first_line)
            # Declared like a new build's, so the log can weigh it (B-10).
            self.assertGreater(launch.memory_estimate_bytes or 0, 0)
            # The runner is a BuildTask (8b114d9c4): the spec is one of its
            # arguments, not a closure cell.
            spec = next(arg for arg in launch.runner.args
                        if type(arg).__name__ == "GenerationSpec")
            self.assertEqual(spec.seed, 31)
            self.assertEqual(spec.lineage["scope"], "world")
            self.assertEqual(spec.terrain_bytes, _mask_png())
            self.assertEqual(spec.terrain_filename, "source_heightfield.png")
            self.assertEqual(spec.terrain_preparation["terrain_image_mode"], "land-water")
            self.assertEqual(spec.atlas_options["lake_profile"], "major")
            self.assertEqual(spec.atlas_options["quality"], "draft")
            self.assertIsNone(spec.atlas_options["village_label_density"])
            self.assertNotIn("village_label_density", plan_options(world_dir))
            self.assertEqual(spec.world_name, "")
            self.assertEqual(spec.nation_brief, None)

    def test_bad_requests_are_refused_with_reasons(self):
        with tempfile.TemporaryDirectory() as root:
            world_dir = Path(root, "world_test")
            world_dir.mkdir()
            _saved_world(str(world_dir), history=True)
            response, launcher = _dispatch(root, {"scope": "world"})
            self.assertEqual(response.status, 400)
            self.assertIn("deep-time", response.body["error"])
            response, _ = _dispatch(root, {"scope": "sideways"})
            self.assertEqual(response.status, 400)
            self.assertIn("scope", response.body["error"])
            response, _ = _dispatch(root, {"scope": "world", "seed": "many"})
            self.assertEqual(response.status, 400)
            self.assertEqual(launcher.launches, [])
        with tempfile.TemporaryDirectory() as root:
            response, _ = _dispatch(root, {"scope": "world"})
            self.assertEqual(response.status, 404)


if __name__ == "__main__":
    unittest.main()


def test_missing_original_never_collides_with_prepared_foundation(tmp_path):
    _saved_world(str(tmp_path))
    (tmp_path / "source_map_original.jpg").unlink()
    terrain = reseed.plan_reseed(str(tmp_path), seed=12)["terrain"]
    assert terrain["filename"] != terrain["source_filename"]
    assert terrain["source_bytes"] == terrain["bytes"] == _mask_png()


def test_reseed_preserves_latest_effective_settings(tmp_path):
    _saved_world(str(tmp_path), with_terrain=False)
    path = tmp_path / "world_config.json"
    saved = json.loads(path.read_text())
    saved.update(width=960, height=480, relief_scale=2.0, moisture_iterations=175)
    path.write_text(json.dumps(saved))
    plan = reseed.plan_reseed(str(tmp_path), seed=78, scope="story")
    assert plan["resolved_config"] == dict(saved, story_seed=78)
    assert "resolved_config" not in reseed.public_plan(plan)


def test_reseed_refuses_to_silently_drop_sculpt_or_feature_edits(tmp_path):
    import pytest
    _saved_world(str(tmp_path), with_terrain=False)
    path = tmp_path / "overrides.json"
    for key in ("elevation_nudges", "feature_removals", "custom_pois"):
        path.write_text(json.dumps({key: [{"id": "author-edit"}]}))
        before = path.read_bytes()
        with pytest.raises(ValueError, match="cannot replay"):
            reseed.plan_reseed(str(tmp_path), seed=7)
        assert path.read_bytes() == before


def test_generation_runner_uses_effective_config_without_applying_quick_twice(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from world.job_runners import GenerationSpec, run_generation
    from studio_routes.jobs import _atlas_options
    import generate
    from world import manager
    captured = {}
    class StopAtBuild(Exception):
        pass
    def build(cfg, **kwargs):
        captured['config'] = cfg
        from world.lore_override import get_lore_overrides, apply_lore_overrides
        author = get_lore_overrides(cfg.out_dir)
        names = {'world': 'Generated suggestion'}
        lore = apply_lore_overrides({'world_name': names['world']}, author, names=names)
        captured['names'] = names
        captured['lore'] = lore
        raise StopAtBuild()
    monkeypatch.setattr(generate, 'build_world', build)
    monkeypatch.setattr(manager, 'rebuild_index', lambda: None)
    options, error = _atlas_options({})
    assert error is None
    spec = GenerationSpec(
        world_id='new', out_dir=str(tmp_path / 'new'), seed=99, preset='balanced',
        atlas=False, atlas_options=options, tier="quick", world_name='The Glass Sea',
        user_overrides={'relief_scale': 1.3}, world_brief={'topology': {'archetype': 'inland_sea'}},
        foundation_history_id='', foundation_path='', terrain_bytes=None,
        terrain_filename='', terrain_source_bytes=None, terrain_source_filename='',
        terrain_preparation=None, nation_brief=None, tectonic_intent=None,
        resolved_config={'seed': 99, 'story_seed': 7, 'width': 960, 'height': 480,
                         'relief_scale': 2.0, 'moisture_iterations': 175})
    failed = []
    handle = SimpleNamespace(log=lambda *a: None, checkpoint=SimpleNamespace(),
                             progress=lambda *a: None, cancel=lambda: None,
                             skip_atlas_requested=lambda: False, fail=lambda *a: failed.append(a))
    run_generation(handle, spec)
    cfg = captured['config']
    assert (cfg.width, cfg.height, cfg.moisture_iterations) == (960, 480, 175)
    assert (cfg.seed, cfg.story_seed, cfg.relief_scale) == (99, 7, 2.0)
    assert captured['names']['world'] == 'The Glass Sea'
    assert captured['lore']['world_name'] == 'The Glass Sea'
    assert isinstance(failed[0][0], StopAtBuild)
