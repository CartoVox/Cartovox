"""A biome vocabulary that can be replaced, without replacing anything else.

CartoVox classifies biomes into twenty-three Koeppen classes, and everything
downstream read them *by name*: `travel.py` asked whether a cell was
`BIOME_INDEX["wetland"]`, `settlement.py` asked again, `fantasy.py` listed the
three biomes it considered forest. Fine for Earth's biomes and impossible
without them — an alien vocabulary with no "wetland" raised a KeyError in six
files.

None of those callers wanted wetlands. Travel wanted **waterlogged** ground,
settlement wanted somewhere **fevered** not to build, fantasy wanted somewhere
**forested** to hide a thing. Those are traits, and a vocabulary that declares
its traits can be swapped for one that declares others.

The test that decides whether this is a refactor or a change is that the
Terran vocabulary must reproduce the old behaviour exactly.
"""

import unittest

import numpy as np

from world import biome_traits as bt
from world.biomes import BIOME_INDEX, BIOMES
from world.config import CONFIG


class TerranTests(unittest.TestCase):
    def setUp(self):
        self.vocabulary = bt.get_vocabulary("terran")

    def test_every_biome_in_the_vocabulary_declares_its_traits(self):
        # A biome with no entry silently took every trait as zero, which is
        # how a marsh could have read as firm ground.
        for key, _label, _rgb in BIOMES:
            self.assertIn(key, bt.TERRAN_TRAITS, key)
        self.assertEqual(len(self.vocabulary.keys), len(BIOMES))

    def test_every_declared_trait_is_one_the_module_knows(self):
        for key, traits in bt.TERRAN_TRAITS.items():
            for trait in traits:
                self.assertIn(trait, bt.TRAITS, f"{key}.{trait}")

    def test_the_terran_vocabulary_validates(self):
        self.assertEqual(bt.validate(self.vocabulary), [])

    def test_the_traits_reproduce_the_sets_they_replaced(self):
        # Each of these was a hardcoded membership test in a caller.
        cases = {
            "waterlogged": {"marsh", "mangrove", "swamp", "bog", "salt_marsh", "flooded_grassland"},
            "fevered": {"marsh", "swamp"},
            "impassable_cold": {"alpine", "ice_cap"},
            "frozen": {"ice_cap"},
            "forested": {"temperate_forest", "temperate_rain", "taiga", "swamp"},
            "parched": {"polar_desert", "cold_desert", "hot_desert",
                        "semi_arid", "salt_pan", "sand_dunes"},
            "aquatic": {"ocean", "shelf", "reef", "lake"},
        }
        for trait, expected in cases.items():
            ids = np.arange(len(BIOMES))
            marked = {self.vocabulary.keys[index]
                      for index in ids[self.vocabulary.mask(ids, trait)]}
            self.assertEqual(marked, expected, trait)

    def test_a_mangrove_is_soft_going_but_not_a_fever_marsh(self):
        # Tidal salt water is flushed twice a day; the distinction is the
        # reason settlement and travel needed different traits.
        traits = self.vocabulary.traits["mangrove"]
        self.assertEqual(traits["waterlogged"], 1.0)
        self.assertEqual(traits["fevered"], 0.0)
        self.assertEqual(self.vocabulary.traits["swamp"]["fevered"], 1.0)
        self.assertEqual(self.vocabulary.traits["salt_marsh"]["fevered"], 0.0)

    def test_wetlands_rank_as_ground_a_traveller_or_a_farmer_would(self):
        # Bog and swamp are the worst going; a marsh is softer than dry land
        # but firmer; an acid, rain-fed bog breeds no fever, a warm swamp does.
        traits = self.vocabulary.traits
        self.assertEqual(traits["bog"]["waterlogged"], traits["swamp"]["waterlogged"])
        self.assertLess(traits["marsh"]["waterlogged"], traits["bog"]["waterlogged"])
        self.assertEqual(traits["bog"]["fevered"], 0.0)
        self.assertLess(traits["marsh"]["fevered"], traits["swamp"]["fevered"])

    def test_trade_goods_are_keyed_by_name_because_they_are_prose(self):
        self.assertEqual(
            self.vocabulary.goods_for(BIOME_INDEX["taiga"]),
            "furs, resin and softwood timber")
        self.assertIsNone(self.vocabulary.goods_for(BIOME_INDEX["ice_cap"]))
        self.assertIsNone(self.vocabulary.goods_for(9999))

    def test_the_default_config_names_the_terran_vocabulary(self):
        self.assertEqual(CONFIG.biome_vocabulary, "terran")


class MaskTests(unittest.TestCase):
    def setUp(self):
        self.vocabulary = bt.get_vocabulary("terran")

    def test_a_mask_and_a_weight_agree_for_a_binary_trait(self):
        ids = np.arange(len(BIOMES))
        mask = self.vocabulary.mask(ids, "forested")
        weight = self.vocabulary.weight(ids, "forested")
        self.assertTrue(np.array_equal(mask, weight >= 0.5))

    def test_a_weight_can_be_partial(self):
        partial = bt.Vocabulary("partial", ["a", "b"],
                                traits={"a": {"forested": 0.3},
                                        "b": {"forested": 0.9}})
        weights = partial.weight(np.array([0, 1]), "forested")
        self.assertAlmostEqual(float(weights[0]), 0.3)
        self.assertTrue(np.array_equal(partial.mask(np.array([0, 1]),
                                                    "forested"),
                                       np.array([False, True])))

    def test_an_out_of_range_biome_id_is_clamped_rather_than_crashing(self):
        ids = np.array([-5, 0, 9999])
        self.assertEqual(self.vocabulary.weight(ids, "aquatic").shape, (3,))

    def test_an_unknown_trait_is_refused(self):
        with self.assertRaises(KeyError):
            self.vocabulary.trait_array("deliciousness")


class AlienVocabularyTests(unittest.TestCase):
    """The whole point: a vocabulary with no Terran biome in it."""

    def setUp(self):
        self.alien = bt.Vocabulary(
            "test_ammonia",
            keys=["ammonia_sea", "cryo_fen", "spore_thicket",
                  "sulphur_waste"],
            labels=["Ammonia sea", "Cryogenic fen", "Spore thicket",
                    "Sulphur waste"],
            traits={"ammonia_sea": {"aquatic": 1.0},
                    "cryo_fen": {"waterlogged": 1.0, "fevered": 0.3},
                    "spore_thicket": {"forested": 1.0},
                    "sulphur_waste": {"parched": 1.0}},
            trade_goods={"spore_thicket": "spore-silk"})
        bt.register(self.alien)
        self.addCleanup(bt._REGISTRY.pop, "test_ammonia", None)

    def test_an_alien_vocabulary_answers_every_trait_question(self):
        ids = np.arange(len(self.alien.keys))
        for trait in bt.TRAITS:
            self.assertEqual(self.alien.mask(ids, trait).shape, ids.shape)
        self.assertTrue(self.alien.mask(ids, "forested")[2])
        self.assertTrue(self.alien.mask(ids, "aquatic")[0])

    def test_it_validates_and_is_selectable_by_name(self):
        self.assertEqual(bt.validate(self.alien), [])
        self.assertIn("test_ammonia", bt.available())
        self.assertIs(bt.get_vocabulary("test_ammonia"), self.alien)

    def test_traits_not_declared_default_to_absent(self):
        self.assertEqual(self.alien.traits["ammonia_sea"]["forested"], 0.0)
        for key in self.alien.keys:
            self.assertEqual(set(self.alien.traits[key]), set(bt.TRAITS))

    def test_it_describes_itself_for_a_reader(self):
        described = self.alien.describe()
        self.assertEqual(described["biome_count"], 4)
        self.assertEqual(described["biomes"][2]["key"], "spore_thicket")
        self.assertIn("forested", described["biomes"][2]["traits"])


class ValidationTests(unittest.TestCase):
    def test_a_vocabulary_with_no_water_is_refused(self):
        dry = bt.Vocabulary("dry", ["rock", "dust"], traits={})
        self.assertTrue(any("aquatic" in problem
                            for problem in bt.validate(dry)))

    def test_duplicate_keys_are_refused(self):
        twice = bt.Vocabulary("twice", ["rock", "rock"],
                              traits={"rock": {"aquatic": 1.0}})
        self.assertTrue(any("unique" in problem
                            for problem in bt.validate(twice)))

    def test_an_empty_vocabulary_is_refused(self):
        self.assertTrue(bt.validate(bt.Vocabulary("empty", [])))

    def test_a_trait_outside_zero_to_one_is_refused(self):
        odd = bt.Vocabulary("odd", ["sea", "rock"],
                            traits={"sea": {"aquatic": 1.0},
                                    "rock": {"parched": 4.0}})
        self.assertTrue(any("outside 0 to 1" in problem
                            for problem in bt.validate(odd)))

    def test_an_uninstalled_vocabulary_falls_back_rather_than_failing(self):
        # A world whose vocabulary has since been removed should still open.
        self.assertEqual(bt.get_vocabulary("never_registered").name, "terran")
        self.assertEqual(bt.get_vocabulary("").name, "terran")
        self.assertEqual(bt.get_vocabulary(None).name, "terran")


class ConsumerTests(unittest.TestCase):
    """No physical consumer may name a Terran biome any more."""

    NAMED = ("marsh", "swamp", "bog", "salt_marsh", "mangrove", "alpine", "ice_cap", "temperate_forest",
             "temperate_rain", "taiga", "hot_desert", "semi_arid",
             "cold_desert", "polar_desert")

    def test_physics_consumers_ask_for_traits_not_names(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent / "world"
        for name in ("civilization.py", "settlement.py", "fantasy.py"):
            source = (root / name).read_text(encoding="utf-8")
            for biome in self.NAMED:
                self.assertNotIn(f'BIOME_INDEX["{biome}"]', source,
                                 f"world/{name} still names {biome}")

    def test_travel_names_biomes_only_for_prose_and_tolerates_their_absence(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parent.parent / "world"
                  / "travel.py").read_text(encoding="utf-8")
        # The one remaining use is a hazard label, and it is guarded.
        self.assertIn("if key not in BIOME_INDEX:", source)
        self.assertIn("get_vocabulary", source)


if __name__ == "__main__":
    unittest.main()
