"""Language-family intent stays bounded, deterministic, and reviewable."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np

from world.brief import (BRIEF_SCHEMA_VERSION, brief_overrides,
                         normalize_brief, validate_brief)
from world.config import CONFIG
from world.names import (FAMILY_ORDER, Language, NameForge,
                         _generic_doubles_translation)
from world.naming import build_name_registry
from world.sphere import Grid


ROOT = Path(__file__).resolve().parent.parent


def forge_for(cfg, realms=None, *, seed=1741, columns=(0, 4, 8, 12, 16, 20)):
    grid = Grid(24, 12, 6100.0)
    cradles = [
        {"row": 5, "col": column, "nation_realm_id": f"r{index + 1}"}
        for index, column in enumerate(columns)
    ]
    civ = SimpleNamespace(cradles=cradles)
    brief = {"realms": realms or []}
    return NameForge(grid, cfg, civ, seed, nation_brief=brief)


class WorldBriefLanguageTests(unittest.TestCase):
    def test_default_is_a_coherent_range_not_every_installed_family(self):
        brief = normalize_brief({})
        self.assertEqual(brief["schema_version"], BRIEF_SCHEMA_VERSION)
        # The land picks the count inside this range (names.NameForge):
        # one family per language region, the six classic families at most.
        self.assertEqual(brief["naming"]["family_count"], [2, 6])
        self.assertEqual(brief["naming"]["family_relation"], "related_cluster")
        self.assertLess(brief["naming"]["family_count"][1], len(FAMILY_ORDER))

    def test_the_schema_one_related_hint_is_not_part_of_a_brief(self):
        # No backward compatibility before 1.0: the old boolean is not read
        # into family_relation any more. It is left out, and said to be.
        raw = {"schema_version": 1, "naming": {"related_languages": False}}
        brief = normalize_brief(raw)
        self.assertEqual(brief["naming"]["family_relation"], "related_cluster")
        self.assertNotIn("related_languages", brief["naming"])
        self.assertEqual(brief["schema_version"], BRIEF_SCHEMA_VERSION)
        self.assertTrue(any("naming.related_languages" in row["message"]
                            for row in validate_brief(raw)))

    def test_brief_compiles_all_family_controls_and_apostrophe_policy(self):
        _archetype, overrides = brief_overrides({"naming": {
            "family_count": [1, 2], "family_relation": "varied_world",
            "allowed_families": ["motu", "shen"],
            "forbidden_families": ["shen"], "apostrophes": "forbid",
        }})
        self.assertEqual(overrides["name_family_min"], 1)
        self.assertEqual(overrides["name_family_max"], 2)
        self.assertEqual(overrides["name_family_relation"], "varied_world")
        self.assertEqual(overrides["name_allowed_families"], ("motu", "shen"))
        self.assertEqual(overrides["name_forbidden_families"], ("shen",))
        self.assertEqual(overrides["name_apostrophe_policy"], "forbid")

    def test_an_empty_effective_allow_list_is_reported(self):
        messages = validate_brief({"naming": {
            "allowed_families": ["motu"], "forbidden_families": ["motu"]}})
        self.assertTrue(any(row["level"] == "error" and
                            row["field"] == "naming.allowed_families"
                            for row in messages))


class AssignmentTests(unittest.TestCase):
    def test_authored_settlement_names_remain_canonical_and_auditable(self):
        forge = forge_for(CONFIG, columns=(4,))
        forge.civ.cradles[0]["author_name"] = "Merewatch"
        forge.civ.secondary = [{
            "row": 6, "col": 10, "author_name": "Low Lantern",
        }]
        forge.civ.towns = [{
            "row": 7, "col": 14, "author_name": "Foxbridge",
        }]
        named = forge.name_world({}, SimpleNamespace(rivers=[]))
        self.assertEqual(named["cities"], {
            "C1": "Merewatch", "s1": "Low Lantern", "t1": "Foxbridge",
        })
        self.assertEqual(
            forge.etymology["cities"]["s1"]["name"], "Low Lantern")
        self.assertEqual(
            forge.etymology["cities"]["t1"]["name"], "Foxbridge")

    def test_default_assignment_is_deterministic_and_bounded(self):
        first = forge_for(CONFIG)
        second = forge_for(CONFIG)
        families = [language.key for language in first.hearth_lang]
        self.assertEqual(families, [language.key for language in second.hearth_lang])
        self.assertGreaterEqual(len(set(families)), CONFIG.name_family_min)
        self.assertLessEqual(len(set(families)), CONFIG.name_family_max)
        self.assertLess(len(set(families)), len(FAMILY_ORDER))

    def test_allowed_and_forbidden_pools_are_both_enforced(self):
        cfg = replace(CONFIG, name_family_min=2, name_family_max=2,
                      name_allowed_families=("vahlen", "aeloria", "qadir"),
                      name_forbidden_families=("qadir",))
        forge = forge_for(cfg)
        self.assertEqual(set(language.key for language in forge.hearth_lang),
                         {"vahlen", "aeloria"})
        self.assertIn(forge.ancient.key, {"vahlen", "aeloria"})
        self.assertNotEqual(forge.ancient.key, "qadir")

    def test_one_family_relation_really_uses_one_family(self):
        cfg = replace(CONFIG, name_family_relation="one_family",
                      name_family_min=1, name_family_max=6)
        forge = forge_for(cfg)
        self.assertEqual(len({language.key for language in forge.hearth_lang}), 1)

    def test_realm_lock_is_exact_and_can_override_a_world_exclusion(self):
        cfg = replace(CONFIG, name_family_relation="one_family",
                      name_allowed_families=("vahlen",),
                      name_forbidden_families=("shen",))
        realms = [{"id": "r1", "name": "The Hale",
                   "language_family": "shen",
                   "language_family_mode": "lock"}]
        forge = forge_for(cfg, realms)
        self.assertEqual(forge.hearth_lang[0].key, "shen")
        self.assertTrue(any(row["code"] == "realm_lock_overrides_world_brief"
                            for row in forge.language_intent["warnings"]))

    def test_realm_preference_applies_without_disabling_geographic_rules(self):
        cfg = replace(CONFIG, name_family_min=2, name_family_max=3,
                      name_allowed_families=("motu", "vahlen", "aeloria"))
        realms = [{"id": "r1", "name": "Motu Realm",
                   "language_family": "motu",
                   "language_family_mode": "prefer"}]
        forge = forge_for(cfg, realms, columns=(0, 1, 2, 3, 4, 5))
        first = forge.language_intent["assignments"][0]
        self.assertEqual(first["family"], "motu")
        self.assertEqual(first["request_mode"], "prefer")
        self.assertTrue(any(row["inherited_geographically"] or row["loan_from"]
                            for row in forge.language_intent["assignments"][1:]))


class NamingQualityTests(unittest.TestCase):
    def test_famous_match_is_kept_and_marked_for_author_review(self):
        language = Language("aeloria", 7)
        parts = [{"form": "moria", "meaning": "the land", "tags": ("land",)}]
        language._assemble = lambda _rng, _kind: parts
        stem, _parts = language.stem(np.random.default_rng(1), "world", tries=2)
        self.assertEqual(stem, "Moria")
        record = language.compose(np.random.default_rng(1), "world")
        self.assertEqual(record["name"], "Moria")
        self.assertEqual(record["review_warnings"][0]["code"],
                         "famous_root_match")

    def test_generic_doubling_uses_translated_concepts_not_equal_words(self):
        # "drowned valley" and "Maw" share no literal word, but both say gulf
        # after the root translation and family generic are normalised.
        self.assertTrue(_generic_doubles_translation(
            "drowned valley of the moon", "Maw", "gulf"))
        self.assertFalse(_generic_doubles_translation(
            "moon of the iron", "Black Water", "river"))

    def test_registry_counts_famous_matches_as_review_not_blacklist(self):
        named = {
            "world": "Moria", "continents": {"L1": "Moria"},
            "etymology": {"continents": {"L1": {
                "lang": "aeloria", "stem": "Moria", "kind": "continent",
                "roots": [{"meaning": "land"}],
                "review_warnings": [{"code": "famous_root_match",
                                     "message": "Review it"}],
            }}},
        }
        registry = build_name_registry(named, 7)
        self.assertEqual(registry["audit"]["review_required"], 1)
        self.assertEqual(registry["records"][0]["canonical"], "Moria")


class UserInterfaceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.source = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.world_source = (ROOT / "web" / "world-brief.js").read_text(
            encoding="utf-8")
        cls.nation_source = (ROOT / "web" / "nation-brief.js").read_text(
            encoding="utf-8")

    def test_world_brief_exposes_range_relation_lists_and_apostrophes_together(self):
        for identity in ("brief-family-relation", "brief-family-min",
                         "brief-family-max", "brief-family-allowed",
                         "brief-family-forbidden", "brief-apostrophes"):
            self.assertIn(f'id="{identity}"', self.markup)
            self.assertIn(f"'{identity}'", self.world_source)
        self.assertIn("Classic families (automatic)", self.markup)
        self.assertIn("No forbidden families", self.markup)

    def test_nation_brief_sends_prefer_or_lock_fields(self):
        self.assertIn('data-realm-field="language_family"', self.nation_source)
        self.assertIn('data-realm-field="language_family_mode"', self.nation_source)
        self.assertIn('language_family: realm.language_family', self.nation_source)


if __name__ == "__main__":
    unittest.main()
