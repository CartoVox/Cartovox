"""World recipes: what a world was built from, exported and read back in."""

import base64
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from world import world_recipe as wr
from world.brief import EXAMPLE_THESES, list_starter_briefs, read_thesis
from world.manifest import ensure_manifest, record_revision, save_world_brief


def _drawn_png(width=64, height=32):
    grey = np.full((height, width), 77, dtype=np.uint8)
    grey[8:24, 10:50] = 148
    buffer = io.BytesIO()
    Image.fromarray(grey, mode="L").save(buffer, "PNG")
    return buffer.getvalue()


def _saved_world(world_dir, *, with_terrain=True, history=False):
    """A world folder as generation leaves it, without running a simulation."""
    brief = {"schema_version": 2, "thesis": "A warm inner sea binds rival shores.",
             "topology": {"archetype": "inland_sea", "land_fraction": [0.28, 0.38]},
             "climate": {"temperature": "warm"}}
    with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 4471, "width": 240, "height": 120,
                   "relief_scale": 1.3, "terrain_heightmap_path": "source_heightfield.png"},
                  handle)
    with open(os.path.join(world_dir, "nation_brief.json"), "w", encoding="utf-8") as handle:
        json.dump({"realms": [{"id": "realm_1", "name": "Ashford", "capital": "Ash",
                               "homeland": {"lat": 12.5, "lon": -30.0, "radius_km": 600}}]},
                  handle)
    with open(os.path.join(world_dir, "tectonic_intent.json"), "w", encoding="utf-8") as handle:
        json.dump({"plates": [{"id": "plate_a", "name": "Ash", "lat": 10, "lon": 20},
                              {"id": "plate_b", "name": "Bay", "lat": -10, "lon": 60}],
                   "cratons": [], "hotspots": [],
                   "margins": [{"id": "m1", "between": ["plate_a", "plate_b"],
                                "kind": "converge"}]}, handle)
    terrain_report = None
    if with_terrain:
        with open(os.path.join(world_dir, "source_map_original.png"), "wb") as handle:
            handle.write(_drawn_png())
        with open(os.path.join(world_dir, "source_heightfield.png"), "wb") as handle:
            handle.write(_drawn_png())
        terrain_report = {
            "source_filename": "drawn-world.png", "using_kind": "heightfield",
            "sea_level": 0.5, "operations": [],
            "world_completion": {"enabled": False},
            "drawn_canvas": {"canvas_width": 1024, "canvas_height": 512, "strokes": 3,
                             "tools_used": ["land", "river"], "starter_seed": 7,
                             "land_share": 0.31,
                             "rivers": [{"points": [[-20.0, 30.0], [0.0, 20.0]]}],
                             "labels": [{"text": "Ashford", "kind": "place",
                                         "lon": -30.0, "lat": 12.5}]},
        }
        with open(os.path.join(world_dir, "terrain_import_recipe.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(terrain_report, handle)
    ensure_manifest(world_dir, world_id="world_test", seed=4471, preset="inland_sea",
                    name="Tapurangi")
    save_world_brief(world_dir, brief)
    record_revision(world_dir, kind="generation", label="Initial generation",
                    extra={
                        "atlas": False, "tier": "quick",
                        "atlas_options": {"quality": "draft", "label_output": "named",
                                          "label_profile": "quiet", "lake_profile": "major",
                                          "include_world": True, "include_continents": False,
                                          "include_regions": True},
                        "overrides": {"relief_scale": 1.3, "n_cradles": 6},
                        "geologic_history_id": "hist_1" if history else None,
                        "terrain_import": terrain_report,
                    })


class BuildRecipeTests(unittest.TestCase):
    def test_a_recipe_carries_every_input_and_nothing_derived(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            recipe = wr.build_recipe(world_dir)
            path = wr.write_world_recipe(world_dir)
            self.assertTrue(os.path.isfile(path))
            on_disk = json.load(open(path, encoding="utf-8"))
        self.assertEqual(recipe["kind"], wr.RECIPE_KIND)
        self.assertEqual(recipe["seed"], 4471)
        self.assertEqual(recipe["preset"], "inland_sea")
        self.assertEqual(recipe["world_name"], "Tapurangi")
        self.assertEqual(recipe["tier"], "quick")
        self.assertFalse(recipe["atlas"])
        self.assertEqual(recipe["atlas_options"]["quality"], "draft")
        self.assertEqual(recipe["overrides"], {"relief_scale": 1.3, "n_cradles": 6})
        self.assertEqual(recipe["brief"]["thesis"], "A warm inner sea binds rival shores.")
        self.assertEqual(recipe["nation_brief"]["realms"][0]["name"], "Ashford")
        self.assertEqual(recipe["tectonic_intent"]["margins"][0]["between"],
                         ["plate_a", "plate_b"])
        terrain = recipe["terrain_import"]
        self.assertTrue(terrain["available"])
        self.assertTrue(terrain["data_url"].startswith("data:image/png;base64,"))
        self.assertEqual(terrain["interpretation"]["kind"], "heightfield")
        self.assertFalse(terrain["interpretation"]["confirmed"])
        self.assertEqual(terrain["drawn"]["rivers"][0]["points"][0], [-20.0, 30.0])
        self.assertEqual(terrain["drawn"]["labels"][0]["text"], "Ashford")
        self.assertIsNone(recipe["geologic_history_id"])
        self.assertEqual(recipe["notes"], [])
        # The on-disk copy references the file instead of embedding it.
        self.assertEqual(on_disk["terrain_import"]["data_url"], "")
        self.assertEqual(on_disk["terrain_import"]["file"], "source_map_original.png")
        for derived in ("world_summary", "lore", "maps"):
            self.assertNotIn(derived, recipe)

    def test_what_cannot_travel_is_named_not_dropped(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir, with_terrain=False, history=True)
            recipe = wr.build_recipe(world_dir)
        self.assertIsNone(recipe["terrain_import"])
        self.assertEqual(recipe["geologic_history_id"], "hist_1")
        self.assertTrue(any("deep-time history" in note for note in recipe["notes"]))

    def test_a_world_without_a_manifest_says_so(self):
        with tempfile.TemporaryDirectory() as world_dir:
            with self.assertRaises(FileNotFoundError):
                wr.build_recipe(world_dir)


class NormaliseRecipeTests(unittest.TestCase):
    def test_regional_scale_surroundings_and_source_annotations_round_trip(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            path = Path(world_dir) / "terrain_import_recipe.json"
            report = json.loads(path.read_text())
            report["using_kind"] = "land-water"
            report["source_frame"] = {"bounds": [32, 24, 544, 280], "applied": False}
            report["world_completion"] = {"enabled": True, "fill": "ocean",
                                          "requested_longitude_fraction": 0.08,
                                          "centre_latitude": 35,
                                          "ocean_trim": {"applied": True,
                                                         "ocean_margin": 0.25}}
            report["drawn_canvas"]["source_geometry"] = {
                "labels": [{"text": "Source port", "lon": 20, "lat": -10}]}
            path.write_text(json.dumps(report))
            exported = wr.build_recipe(world_dir)
        result = wr.normalise_recipe(json.dumps(exported))
        self.assertEqual(result["problems"], [])
        terrain = result["recipe"]["terrain_import"]
        self.assertEqual(terrain["interpretation"]["kind"], "land-water")
        self.assertFalse(terrain["interpretation"]["crop_frame"])
        self.assertEqual(terrain["interpretation"]["completion_fill"], "ocean")
        self.assertEqual(terrain["interpretation"]["coverage_fraction"], 0.08)
        self.assertEqual(terrain["interpretation"]["centre_latitude"], 35)
        # How much of the author's own ocean was kept travels too: without it
        # the rebuilt world places a continent a quarter of the intended size.
        self.assertEqual(terrain["interpretation"]["ocean_margin"], 0.25)
        self.assertEqual(terrain["drawn"]["labels"][0]["lat"], -10)

    def test_an_exported_recipe_round_trips_through_the_studio_normalisers(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _saved_world(world_dir)
            exported = wr.build_recipe(world_dir)
        result = wr.normalise_recipe(json.dumps(exported))
        self.assertEqual(result["problems"], [])
        recipe = result["recipe"]
        self.assertEqual(recipe["seed"], 4471)
        self.assertEqual(recipe["preset"], "inland_sea")
        self.assertEqual(recipe["overrides"], {"relief_scale": 1.3, "n_cradles": 6})
        self.assertEqual(recipe["brief"]["topology"]["archetype"], "inland_sea")
        self.assertEqual(recipe["brief"]["climate"]["temperature"], "warm")
        self.assertEqual(recipe["nation_brief"]["realms"][0]["homeland"]["lat"], 12.5)
        self.assertEqual(recipe["tectonic_intent"]["plates"][0]["id"], "plate_a")
        self.assertIn("bearings", recipe["tectonic_intent"]["margin_report"])
        terrain = recipe["terrain_import"]
        self.assertEqual(terrain["interpretation"]["kind"], "heightfield")
        self.assertEqual(terrain["interpretation"]["sea_level"], 0.5)
        self.assertFalse(terrain["interpretation"]["confirmed"],
                         "the coastline is confirmed again where it is built")
        self.assertEqual(terrain["drawn"]["labels"][0]["text"], "Ashford")
        self.assertEqual(recipe["atlas_options"]["quality"], "draft")
        self.assertEqual(recipe["atlas_options"]["label_output"], "named")
        summary = result["summary"]
        self.assertEqual(summary["realm_count"], 1)
        self.assertTrue(summary["has_thesis"] and summary["terrain_drawn"])
        self.assertIn("seed 4471", summary["line"])
        self.assertIn("hand-drawn foundation", summary["line"])

    def test_hostile_or_foreign_fields_lose_themselves_not_the_recipe(self):
        result = wr.normalise_recipe({
            "kind": wr.RECIPE_KIND, "schema_version": 9, "seed": "not a seed",
            "preset": "moonbase",
            "overrides": {"relief_scale": 1.1, "out_dir": "/etc", "not_a_field": 1,
                          "terrain_heightmap_path": "x", "n_cradles": [1, 2]},
            "brief": {"thesis": "x" * 10, "topology": {"archetype": "moonbase"}},
            "nation_brief": {"realms": [{"name": ""}, {"name": "Real"}]},
            "tectonic_intent": {"plates": [], "cratons": []},
            "terrain_import": {"name": "map.png", "data_url": "data:image/png;base64,***",
                               "interpretation": {"kind": "heightfield"}},
            "atlas_options": {"quality": "imax", "label_output": "named"},
            "notes": ["carried note", 7],
        })
        self.assertEqual(result["problems"],
                         ["The embedded foundation map could not be decoded."])
        self.assertIsNone(result["recipe"])
        # Without the broken map the rest is usable and every loss is said.
        result = wr.normalise_recipe({
            "kind": wr.RECIPE_KIND, "schema_version": 9, "seed": "not a seed",
            "preset": "moonbase",
            "overrides": {"relief_scale": 1.1, "out_dir": "/etc", "not_a_field": 1,
                          "terrain_heightmap_path": "x", "n_cradles": [1, 2]},
            "brief": {"thesis": "x" * 10, "topology": {"archetype": "moonbase"}},
            "nation_brief": {"realms": [{"name": ""}, {"name": "Real"}]},
            "tectonic_intent": {"plates": [], "cratons": []},
            "atlas_options": {"quality": "imax", "label_output": "named"},
            "notes": ["carried note", 7],
        })
        recipe = result["recipe"]
        self.assertEqual(recipe["preset"], "balanced")
        self.assertIsNone(recipe["seed"])
        self.assertEqual(recipe["overrides"], {"relief_scale": 1.1, "n_cradles": [1, 2]})
        self.assertEqual(recipe["brief"]["topology"]["archetype"], "balanced")
        self.assertEqual([realm["name"] for realm in recipe["nation_brief"]["realms"]],
                         ["Real"])
        self.assertIsNone(recipe["tectonic_intent"])
        self.assertIsNone(recipe["terrain_import"])
        self.assertEqual(recipe["atlas_options"]["quality"], "publication")
        self.assertEqual(recipe["atlas_options"]["label_output"], "named")
        joined = " ".join(result["notes"])
        self.assertIn("newer CartoVox", joined)
        self.assertIn("'moonbase'", joined)
        self.assertIn("no seed", joined)
        self.assertIn("out_dir", joined)
        self.assertIn("carried note", joined)

    def test_the_wrong_kind_of_file_is_refused_by_name(self):
        self.assertEqual(wr.normalise_recipe("not json")["problems"],
                         ["That file is not valid JSON."])
        self.assertEqual(wr.normalise_recipe([1, 2])["problems"],
                         ["A world recipe must be a JSON object."])
        settings_recipe = wr.normalise_recipe({"name": "x", "preset": "balanced",
                                               "overrides": {"relief_scale": 2}})
        self.assertIn("settings recipe", settings_recipe["problems"][0])
        self.assertIn("not a CartoVox world recipe",
                      wr.normalise_recipe({"hello": "world"})["problems"][0])

    def test_an_oversized_embedded_map_is_refused_before_decoding_it_all(self):
        payload = base64.b64encode(b"x" * 2048).decode("ascii")
        result = wr.normalise_recipe({
            "kind": wr.RECIPE_KIND, "seed": 1, "preset": "balanced",
            "terrain_import": {"data_url": "data:image/png;base64," + payload},
        }, max_terrain_bytes=1024)
        self.assertIn("larger than", result["problems"][0])


class ThesisReadingTests(unittest.TestCase):
    def test_every_silhouette_has_an_example_thesis_the_reading_calls_strong(self):
        for starter in list_starter_briefs():
            self.assertTrue(starter["example_thesis"], starter["id"])
            reading = read_thesis(starter["example_thesis"], starter["brief"])
            self.assertIn(reading["strength"], ("workable", "strong"), starter["id"])
        self.assertEqual(set(EXAMPLE_THESES), {row["id"] for row in list_starter_briefs()})

    def test_the_reading_names_cues_and_where_the_controls_disagree(self):
        reading = read_thesis(
            "A warm inner sea binds rival shores; the north is glaciated and "
            "difficult. Seafaring cities ring it. The map must show the strait.",
            {"topology": {"archetype": "balanced"},
             "climate": {"temperature": "auto"},
             "civilisation": {"maritime": "dominant"}})
        by_field = {cue["field"]: cue for cue in reading["cues"]}
        self.assertEqual(by_field["topology.archetype"]["value"], "inland_sea")
        self.assertEqual(by_field["topology.archetype"]["control"], "header-preset-select")
        self.assertFalse(by_field["topology.archetype"]["agrees"])
        # Two phrases name the same control here — "warm" and "glaciated".
        # The one the author wrote first wins, rather than whichever sits
        # higher in the cue table, which is how a thesis opening "ancient,
        # worn down" and mentioning a volcano three sentences later used to
        # be read as a young world.
        self.assertEqual(by_field["climate.temperature"]["value"], "warm")
        self.assertEqual(by_field["climate.temperature"]["evidence"], "warm")
        self.assertTrue(by_field["civilisation.maritime"]["agrees"])
        # "rival shores" is a story frame the pipeline now acts on.
        self.assertEqual(by_field["story_frame"]["value"], "maritime_rivalry")
        self.assertEqual(reading["conflict_count"], 3)
        self.assertEqual(reading["strength"], "strong")
        self.assertEqual(reading["advice"], [])

    def test_a_thin_thesis_gets_specific_advice_and_an_empty_one_none(self):
        empty = read_thesis("", None)
        self.assertEqual(empty["strength"], "empty")
        self.assertEqual(empty["cues"], [])
        thin = read_thesis("Dragons.", None)
        self.assertEqual(thin["strength"], "thin")
        joined = " ".join(thin["advice"])
        self.assertIn("Two or three sentences", joined)
        self.assertIn("landform", joined)
        self.assertIn("how people live", joined)
        self.assertIn("map must show", joined)
        # Word boundaries: "supports" is not "ports", "hotel" is not "hot".
        boundary = read_thesis("The hotel supports nothing.", None)
        self.assertEqual(boundary["cues"], [])


class VariationChoiceTests(unittest.TestCase):
    CHOICES = {'axes': ['mountains', 'rift_relief'], 'strength': 2.0, 'ranking': 'fit',
               'keep_disabled': True, 'count': 6, 'trial_budget': 48, 'sequence_seed': 0,
               'dimensions': {'mountains': {'strength': 0.5, 'direction': 'increase'}},
               'amount_mode': 'relative', 'relative_percent': 10.0}

    def _recipe(self, choices):
        return {"kind": wr.RECIPE_KIND, "schema_version": 1, "seed": 7, "preset": "balanced",
                "overrides": {}, "variation_choices": choices}

    def test_a_sheet_recipe_carries_its_variation_choices_both_ways(self):
        result = wr.normalise_recipe(self._recipe(self.CHOICES))
        self.assertEqual(result["recipe"]["variation_choices"], self.CHOICES)
        self.assertTrue(result["summary"]["has_variation_choices"])
        self.assertIn("variation choices", result["summary"]["line"])
        again = wr.normalise_recipe(json.loads(json.dumps(result["recipe"])))
        self.assertEqual(again["recipe"]["variation_choices"], self.CHOICES)

    def test_choices_off_the_served_list_are_named_and_left_out(self):
        result = wr.normalise_recipe(self._recipe({**self.CHOICES, 'strength': 1.5}))
        self.assertIsNotNone(result["recipe"])
        self.assertIsNone(result["recipe"]["variation_choices"])
        self.assertTrue(any("variation choices" in note for note in result["notes"]))

    def test_a_sharing_code_carries_them_too(self):
        from world.recipe_code import decode, encode
        code = encode(self._recipe(self.CHOICES))["code"]
        self.assertEqual(decode(code)["recipe"]["variation_choices"], self.CHOICES)


if __name__ == "__main__":
    unittest.main()
