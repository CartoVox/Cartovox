"""When the brief asks for fewer deserts, the world has fewer deserts.

One lever: the Rainfall control, which reaches the engine's own controls for
how dry a world's interiors come out. Two ways of saying it are suggestions
for that control, offered with an Apply and never applied on their own: a
thesis sentence with a negated desert ("few deserts", "no drylands"), and a
rule naming deserts or jungles ("Avoid: jungles"). And on the biome map a
desert is a region: a patch too small to be one folds into the steppe
around it.
"""
from __future__ import annotations

import hashlib
import json
import unittest

import numpy as np

from world.biomes import BIOME_INDEX, fold_small_deserts
from world.brief import (WETNESS_OVERRIDES, brief_overrides, compile_brief,
                         effective_wetness, normalize_brief, read_thesis,
                         rule_wetness)
from world.config import CONFIG, LIMITS
from world.sphere import Grid


class ThesisNegationTests(unittest.TestCase):
    def _wetness(self, thesis):
        cues = {c["field"]: c for c in read_thesis(thesis, None)["cues"]}
        cue = cues.get("climate.wetness")
        return (cue["value"], cue["evidence"]) if cue else None

    def test_a_negated_desert_reads_as_a_lush_world(self):
        self.assertEqual(self._wetness("A temperate world with few deserts."),
                         ("lush", "few deserts"))
        self.assertEqual(self._wetness("There are hardly any deserts here."),
                         ("lush", "hardly any deserts"))
        self.assertEqual(self._wetness("No ice and no deserts: a wet world."),
                         ("lush", "no deserts"))
        self.assertEqual(self._wetness("The realm lacks great deserts."),
                         ("lush", "lacks great deserts"))

    def test_a_plain_desert_still_reads_as_arid_and_jungles_flip_too(self):
        self.assertEqual(self._wetness("Vast deserts divide the kingdoms."),
                         ("arid", "deserts"))
        self.assertEqual(self._wetness("A world without jungles."),
                         ("arid", "without jungles"))
        cues = {c["field"]: c for c in read_thesis("Hardly any ice; the south is frozen.", None)["cues"]}
        self.assertEqual(cues["climate.temperature"]["value"], "cold",
                         "the negation only reaches the phrase right after it")


#: Rules that name deserts or jungles, and the Rainfall each leans toward.
#: The first two are the pair that read backwards to an author: an arid
#: world from avoiding jungles, a lush one from avoiding a northern waste.
LEANING_RULES = (
    ({"avoid": ["jungles"]}, "arid", ["Avoid: jungles"]),
    ({"avoid": ["wastelands of the north"]}, "lush",
     ["Avoid: wastelands of the north"]),
    ({"avoid": [{"rule": "deserts", "priority": "avoid"}]}, "lush", ["Avoid: deserts"]),
    ({"avoid": ["too much dryland"]}, "lush", ["Avoid: too much dryland"]),
    ({"must_have": ["a great desert"]}, "arid", ["Must have: a great desert"]),
    ({"prefer": ["jungles"]}, "lush", ["Prefer: jungles"]),
    # A negating word turns a rule round, as it does in the search.
    ({"must_have": ["no deserts"]}, "lush", ["Must have: no deserts"]),
)


def _compiled(raw):
    """Every field the engine receives, as one fingerprint."""
    cfg, _brief, _messages = compile_brief(raw, seed=3, width=48, height=24)
    fields = json.dumps(vars(cfg), sort_keys=True, default=str)
    return hashlib.sha256(fields.encode("utf-8")).hexdigest()


class DesertRuleTests(unittest.TestCase):
    """Rule words suggest a Rainfall; only the Rainfall control sets one."""

    def test_rules_alone_leave_the_compiled_rainfall_at_the_controls_value(self):
        for rules, _lean, _said in LEANING_RULES:
            for wetness in ("arid", "varied", "lush"):
                with self.subTest(rules=rules, wetness=wetness):
                    plain = {"climate": {"wetness": wetness}}
                    ruled = {**plain, **rules}
                    self.assertEqual(effective_wetness(normalize_brief(ruled)), wetness)
                    # Not one field of the compiled world moves: the rules
                    # are checks, and their Rainfall is only a suggestion.
                    self.assertEqual(_compiled(ruled), _compiled(plain))
                    _archetype, overrides = brief_overrides(ruled)
                    expected = WETNESS_OVERRIDES.get(wetness, {})
                    for key in WETNESS_OVERRIDES["lush"]:
                        self.assertEqual(overrides.get(key), expected.get(key), key)

    def test_the_rules_lean_the_way_the_search_reads_them(self):
        for rules, lean, said in LEANING_RULES:
            with self.subTest(rules=rules):
                self.assertEqual(rule_wetness(normalize_brief(rules)),
                                 {"value": lean, "rules": said, "conflict": []})
        self.assertEqual(rule_wetness(normalize_brief({}))["value"], None)
        both = rule_wetness(normalize_brief({"avoid": ["deserts"],
                                             "must_have": ["a desert"]}))
        self.assertEqual(both["value"], None)
        self.assertEqual(both["conflict"], ["Must have: a desert", "Avoid: deserts"])

    def test_the_reading_offers_the_rules_rainfall_with_an_apply(self):
        for rules, lean, said in LEANING_RULES:
            with self.subTest(rules=rules):
                reading = read_thesis("", rules)
                cues = [cue for cue in reading["cues"]
                        if cue["field"] == "climate.wetness"]
                self.assertEqual(len(cues), 1)
                cue = cues[0]
                self.assertEqual((cue["kind"], cue["source"], cue["control"]),
                                 ("brief", "rules", "brief-wetness"))
                self.assertEqual(cue["value"], lean)
                self.assertEqual(cue["rules"], said)
                self.assertEqual(cue["label"],
                                 "Rainfall: " + {"arid": "Arid", "lush": "Lush"}[lean])
                self.assertFalse(cue["agrees"])
                self.assertEqual(reading["conflict_count"], 1)
                # An empty description is still empty: the rules did not
                # write it.
                self.assertEqual(reading["strength"], "empty")
        # Already set: the suggestion says so rather than offering itself.
        reading = read_thesis("", {"avoid": ["jungles"],
                                   "climate": {"wetness": "arid"}})
        self.assertTrue(reading["cues"][0]["agrees"])
        self.assertEqual(reading["conflict_count"], 0)

    def test_a_rainfall_the_author_set_is_not_silently_outvoted(self):
        """The rule used to lose without a word once Rainfall was set. Now the
        disagreement is on the page, and the author's Rainfall is what is
        built until they apply the suggestion."""
        raw = {"avoid": ["jungles"], "climate": {"wetness": "lush"}}
        cue = next(cue for cue in read_thesis("", raw)["cues"]
                   if cue.get("source") == "rules")
        self.assertEqual((cue["value"], cue["current"], cue["agrees"]),
                         ("arid", "lush", False))
        self.assertEqual(effective_wetness(normalize_brief(raw)), "lush")

    def test_the_description_keeps_the_rainfall_suggestion_and_the_rules_echo(self):
        reading = read_thesis("Vast deserts divide the kingdoms.",
                              {"avoid": ["jungles"]})
        wet = [cue for cue in reading["cues"] if cue["field"] == "climate.wetness"]
        self.assertEqual([(cue["value"], cue.get("source")) for cue in wet],
                         [("arid", None)])
        echo = next(echo for echo in reading["echoes"]
                    if echo["field"] == "climate.wetness")
        self.assertTrue(echo["same"])
        self.assertIn("“Avoid: jungles”", echo["note"])
        reading = read_thesis("A lush world.", {"avoid": ["jungles"]})
        echo = next(echo for echo in reading["echoes"]
                    if echo["field"] == "climate.wetness")
        self.assertFalse(echo["same"])
        self.assertIn("Rainfall: Arid", echo["note"])
        self.assertEqual([cue["value"] for cue in reading["cues"]
                          if cue["field"] == "climate.wetness"], ["lush"])

    def test_rules_that_lean_both_ways_suggest_nothing_and_say_so(self):
        reading = read_thesis("", {"avoid": ["deserts"], "must_have": ["a desert"]})
        self.assertFalse([cue for cue in reading["cues"]
                          if cue["field"] == "climate.wetness"])
        self.assertTrue(any("both drier and wetter" in echo["note"]
                            for echo in reading["echoes"]))

    def test_the_rainfall_control_reaches_the_engine(self):
        _archetype, overrides = brief_overrides({"climate": {"wetness": "arid"}})
        for key, value in WETNESS_OVERRIDES["arid"].items():
            self.assertEqual(overrides[key], value, key)
        _archetype, overrides = brief_overrides({"climate": {"wetness": "lush"}})
        for key, value in WETNESS_OVERRIDES["lush"].items():
            self.assertEqual(overrides[key], value, key)
        for raw in ({}, {"avoid": ["deserts"]}):
            _archetype, overrides = brief_overrides(raw)
            self.assertNotIn("global_mean_precip_mm", overrides)

    def test_lush_moves_every_control_that_makes_interiors_dry(self):
        lush, arid = WETNESS_OVERRIDES["lush"], WETNESS_OVERRIDES["arid"]
        self.assertGreater(lush["global_mean_precip_mm"], CONFIG.global_mean_precip_mm)
        self.assertLess(arid["global_mean_precip_mm"], CONFIG.global_mean_precip_mm)
        self.assertLess(lush["subsidence_suppression"], CONFIG.subsidence_suppression)
        self.assertGreater(lush["land_recycle"], CONFIG.land_recycle)
        self.assertGreater(lush["eddy_mixing"], CONFIG.eddy_mixing)
        for setting in (lush, arid):
            for key, value in setting.items():
                self.assertTrue(hasattr(CONFIG, key), key)
                if key in LIMITS:
                    low, high = LIMITS[key]
                    self.assertTrue(low <= value <= high, key)


class SmallDesertTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(80, 40, 6371.0)
        self.biomes = np.full((40, 80), BIOME_INDEX["temperate_grass"], dtype=np.int16)
        self.land = np.ones((40, 80), dtype=bool)
        self.land[:, 60:] = False
        self.biomes[~self.land] = BIOME_INDEX["ocean"]
        self.steppe = np.full((40, 80), BIOME_INDEX["semi_arid"], dtype=np.int16)

    def test_a_county_sized_desert_becomes_the_country_around_it(self):
        self.biomes[10:12, 10:12] = BIOME_INDEX["hot_desert"]       # 4 cells
        self.biomes[20:30, 20:40] = BIOME_INDEX["hot_desert"]       # 200 cells
        big_area = float(self.grid.cell_area_km2[20:30, 20:40].sum())
        small_area = float(self.grid.cell_area_km2[10:12, 10:12].sum())
        out = fold_small_deserts(self.grid, self.biomes, self.land, self.steppe,
                                 (small_area + big_area) / 2.0)
        self.assertTrue((out[10:12, 10:12] == BIOME_INDEX["temperate_grass"]).all())
        self.assertTrue((out[20:30, 20:40] == BIOME_INDEX["hot_desert"]).all())
        self.assertEqual(int((out != self.biomes).sum()), 4)

    def test_a_desert_islet_with_no_dry_land_beside_it_takes_its_zones_steppe(self):
        self.land[:] = False
        self.land[5:7, 5:7] = True
        self.biomes[:] = BIOME_INDEX["ocean"]
        self.biomes[5:7, 5:7] = BIOME_INDEX["cold_desert"]
        out = fold_small_deserts(self.grid, self.biomes, self.land, self.steppe, 1e9)
        self.assertTrue((out[5:7, 5:7] == BIOME_INDEX["semi_arid"]).all())

    def test_a_small_desert_does_not_fold_across_the_polar_line(self):
        """A cold desert with a 10 °C summer, ringed by polar desert and ice,
        became the polar class around it (the compact test world drew 24
        cells of ice cap at 10.6-20 °C beside high peaks that way)."""
        self.biomes[:, :60] = BIOME_INDEX["polar_desert"]
        self.biomes[10:12, 10:12] = BIOME_INDEX["cold_desert"]
        self.biomes[9, 9:13] = BIOME_INDEX["ice_cap"]
        self.steppe[:] = BIOME_INDEX["cold_steppe"]
        polar = np.ones(self.biomes.shape, dtype=bool)
        polar[10:12, 10:12] = False
        out = fold_small_deserts(self.grid, self.biomes, self.land, self.steppe, 1e9,
                                 polar=polar)
        self.assertTrue((out[10:12, 10:12] == BIOME_INDEX["cold_steppe"]).all())
        # Without the line it folds into the plurality around it.
        out = fold_small_deserts(self.grid, self.biomes, self.land, self.steppe, 1e9)
        self.assertTrue((out[10:12, 10:12] == BIOME_INDEX["polar_desert"]).all())
        # Beside alpine rock (drawn on either side) it takes the rock.
        self.biomes[12, 9:13] = BIOME_INDEX["alpine"]
        out = fold_small_deserts(self.grid, self.biomes, self.land, self.steppe, 1e9,
                                 polar=polar)
        self.assertTrue((out[10:12, 10:12] == BIOME_INDEX["alpine"]).all())

    def test_zero_keeps_every_patch_and_the_input_is_not_touched(self):
        self.biomes[10:12, 10:12] = BIOME_INDEX["hot_desert"]
        before = self.biomes.copy()
        out = fold_small_deserts(self.grid, self.biomes, self.land, self.steppe, 0.0)
        self.assertTrue((out == before).all())
        fold_small_deserts(self.grid, self.biomes, self.land, self.steppe, 1e9)
        self.assertTrue((self.biomes == before).all())

    def test_the_setting_is_a_real_bounded_control(self):
        self.assertGreater(CONFIG.desert_min_area_km2, 0.0)
        self.assertIn("desert_min_area_km2", LIMITS)


if __name__ == "__main__":
    unittest.main()
