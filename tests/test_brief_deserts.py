"""When the brief asks for fewer deserts, the world has fewer deserts.

Three ways an author says it, one lever: the Rainfall control, a thesis
sentence with a negated desert ("few deserts", "no drylands"), or an Avoid
rule naming them. All three now reach the engine's own controls for how dry
a world's interiors come out. And on the biome map a desert is a region: a
patch too small to be one folds into the steppe around it.
"""
from __future__ import annotations

import unittest

import numpy as np

from world.biomes import BIOME_INDEX, fold_small_deserts
from world.brief import (WETNESS_OVERRIDES, brief_overrides, effective_wetness,
                         normalize_brief, read_thesis)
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


class DesertRuleTests(unittest.TestCase):
    def test_an_avoid_rule_naming_deserts_asks_for_a_lush_world(self):
        brief = normalize_brief({"avoid": [{"rule": "deserts", "priority": "avoid"}]})
        self.assertEqual(effective_wetness(brief), "lush")
        self.assertEqual(effective_wetness(normalize_brief({"avoid": ["too much dryland"]})), "lush")
        self.assertEqual(effective_wetness(normalize_brief({"must_have": ["a great desert"]})), "arid")
        self.assertEqual(effective_wetness(normalize_brief({"prefer": ["jungles"]})), "lush")
        self.assertEqual(effective_wetness(normalize_brief({})), "varied")

    def test_the_rainfall_control_outranks_the_rules_and_conflicts_cancel(self):
        self.assertEqual(effective_wetness(normalize_brief(
            {"climate": {"wetness": "arid"}, "avoid": ["deserts"]})), "arid")
        self.assertEqual(effective_wetness(normalize_brief(
            {"avoid": ["deserts"], "must_have": ["a desert"]})), "varied")

    def test_the_rules_reach_the_engine(self):
        _archetype, overrides = brief_overrides({"avoid": ["deserts"]})
        for key, value in WETNESS_OVERRIDES["lush"].items():
            self.assertEqual(overrides[key], value, key)
        _archetype, overrides = brief_overrides({"climate": {"wetness": "arid"}})
        for key, value in WETNESS_OVERRIDES["arid"].items():
            self.assertEqual(overrides[key], value, key)
        _archetype, overrides = brief_overrides({})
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
