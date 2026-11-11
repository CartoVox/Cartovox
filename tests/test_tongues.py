"""Tongues: language families an author defines by blending real-language sounds.

The feedback this answers: "Is there a way I can dictate the naming
convention of places? One empire inspired by French/Russian/Latin, another
by Old English, Spanish and Cherokee." A tongue is that request compiled
into the family spec the naming engine already reads, installed per world,
carried by the World Brief, and offered to the realm roster.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest

from world import names
from world import tongues as tg
from world.brief import normalize_brief, validate_brief
from world.creation_checklist import STEPS as CHECKLIST_STEPS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAGS = {"land", "water", "sky", "sun", "night", "dark", "ice", "white", "fire", "stone",
        "sand", "dry", "depths", "plant", "air", "sacred", "void", "death", "blood",
        "war", "craft", "trade", "power", "time"}
KINDS = {"range", "river", "sea", "gulf", "bay", "strait", "forest", "desert", "lake", "realm"}

FRENCH_RUSSIAN_LATIN = {"id": "valoric", "name": "Valoric",
                        "flavours": {"french": 2, "russian": 1, "latin": 1},
                        "samples": ["Vareska", "Montclair"]}
OLD_ENGLISH_SPANISH_CHEROKEE = {"id": "wesan", "name": "Wesan",
                                "flavours": {"old_english": 2, "spanish": 1, "cherokee": 1}}


class FlavourLibraryTests(unittest.TestCase):
    def test_every_flavour_speaks_the_engines_tag_vocabulary(self):
        for key, spec in tg.FLAVOURS.items():
            for bank in ("prefixes", "stems", "suffixes"):
                rows = names._parse_lex(spec[bank])
                self.assertGreaterEqual(len(rows), 8, f"{key} {bank}")
                for row in rows:
                    self.assertTrue(row["form"].islower() and row["form"].isalpha(), (key, row))
                    self.assertTrue(row["meaning"], (key, row))
                    self.assertTrue(set(row["tags"]) <= TAGS, (key, row))
            self.assertEqual(set(spec["generic"]), KINDS, key)
            self.assertIn(spec["stress"], ("initial", "penultimate", "antepenultimate", "final"))

    def test_every_gloss_reads_as_a_noun_so_derivations_make_sense(self):
        # The engine composes "head of the modifier"; a gloss that is a bare
        # preposition or article gives "at of the bird".
        import re
        for key, spec in tg.FLAVOURS.items():
            for bank in ("prefixes", "stems", "suffixes"):
                for row in names._parse_lex(spec[bank]):
                    first = row["meaning"].split(",")[0].strip().lower()
                    self.assertFalse(
                        re.match(r"^(at|of|beside|toward|own|to|in|on|from|by)\b", first)
                        or first in ("the", "the many", "the one", "the thing")
                        or first.endswith(" of"),
                        f"{key} {bank} {row['form']}: {row['meaning']!r}")

    def test_the_asked_for_languages_are_all_here_and_understood_in_prose(self):
        for flavour in ("french", "russian", "latin", "old_english", "spanish", "cherokee"):
            self.assertIn(flavour, tg.FLAVOURS)
        self.assertEqual(tg.flavours_from_text("French/Russian/Latin"),
                         {"french": 2.0, "russian": 1.0, "latin": 1.0})
        self.assertEqual(tg.flavours_from_text("Old English, Spanish and Cherokee languages"),
                         {"old_english": 2.0, "spanish": 1.0, "cherokee": 1.0})
        self.assertEqual(tg.flavours_from_text("nothing named"), {})


class BlendTests(unittest.TestCase):
    def test_a_blend_is_a_complete_family_spec_and_deterministic(self):
        spec = tg.build_family(FRENCH_RUSSIAN_LATIN)
        for key in ("blurb", "stress", "apostrophe", "joiners", "max_cluster", "hard_cluster",
                    "fill_vowels", "min_len", "max_len", "patterns", "generic",
                    "prefixes", "stems", "suffixes"):
            self.assertIn(key, spec)
        self.assertEqual(spec["label"], "Valoric")
        self.assertIn("French, Russian and Latin", spec["blurb"])
        forms = {row["form"] for row in spec["stems"]}
        self.assertIn("vareska", forms, "the author's own words are in the language")
        # Every flavour with any weight shows in the dictionary.
        prefixes = {row["form"] for row in spec["prefixes"]}
        self.assertTrue(prefixes & {r["form"] for r in names._parse_lex(tg.FLAVOURS["latin"]["prefixes"])})
        again = tg.build_family(FRENCH_RUSSIAN_LATIN)
        self.assertEqual([r["form"] for r in again["stems"]], [r["form"] for r in spec["stems"]])

    def test_open_syllable_survives_only_when_every_flavour_has_it(self):
        both = tg.build_family({"id": "x", "name": "X", "flavours": {"cherokee": 1, "japanese": 1}})
        self.assertTrue(both.get("open_syllable"))
        mixed = tg.build_family(OLD_ENGLISH_SPANISH_CHEROKEE)
        self.assertFalse(mixed.get("open_syllable", False))

    def test_a_preview_builds_sayable_names_in_the_tongue(self):
        result = tg.preview(FRENCH_RUSSIAN_LATIN, seed=3, count=12)
        self.assertEqual(result["family"]["key"], "tongue:valoric")
        self.assertGreaterEqual(len(result["names"]), 8)
        spec = tg.build_family(FRENCH_RUSSIAN_LATIN)
        for row in result["names"]:
            self.assertTrue(row["name"])
            self.assertTrue(row["say"])
            self.assertFalse(names._is_ugly(row["name"].split(" of ")[-1].replace("The ", ""), spec)
                             and len(row["name"].split()) == 1, row)
        # A second seed rolls different names; the same seed the same ones.
        other = tg.preview(FRENCH_RUSSIAN_LATIN, seed=4, count=12)
        self.assertNotEqual([r["name"] for r in other["names"]], [r["name"] for r in result["names"]])
        self.assertEqual([r["name"] for r in tg.preview(FRENCH_RUSSIAN_LATIN, seed=3, count=12)["names"]],
                         [r["name"] for r in result["names"]])

    def test_an_empty_tongue_is_refused_and_a_flavourless_one_warned(self):
        self.assertEqual(tg.preview({}, seed=1)["names"], [])
        self.assertTrue(tg.preview({"name": "Blank"}, seed=1)["warnings"])


class InstallationTests(unittest.TestCase):
    def test_tongues_are_installed_for_one_piece_of_work_and_gone_after(self):
        specs = tg.family_specs_for([FRENCH_RUSSIAN_LATIN, OLD_ENGLISH_SPANISH_CHEROKEE])
        self.assertEqual(set(specs), {"tongue:valoric", "tongue:wesan"})
        self.assertNotIn("tongue:valoric", names.family_order())
        with names.installed_tongues(specs):
            self.assertEqual(names.family_order()[-2:], ["tongue:valoric", "tongue:wesan"])
            catalogue = {row["id"]: row for row in names.family_catalog()}
            self.assertTrue(catalogue["tongue:valoric"]["custom"])
            self.assertEqual(catalogue["tongue:valoric"]["label"], "Valoric")
            self.assertFalse(catalogue["vahlen"]["custom"])
            language = names.Language("tongue:wesan", 5)
            self.assertEqual(language.key, "tongue:wesan")
        self.assertNotIn("tongue:valoric", names.family_order())
        self.assertEqual(names.family_order(), list(names.FAMILIES))

    def test_a_world_speaks_the_tongues_its_author_defined(self):
        """A tester's tongue left out of a Sketch world because the shuffle
        drew four of seven families without it: an authored tongue leads the
        draw, every seed, and a world without tongues draws as it did."""
        from tests.test_language_intent import forge_for
        from world.config import CONFIG
        specs = tg.family_specs_for([FRENCH_RUSSIAN_LATIN])
        for seed in range(12):
            plain = forge_for(CONFIG, seed=seed).language_intent["selected_families"]
            self.assertFalse(any(key.startswith("tongue:") for key in plain))
            with names.installed_tongues(specs):
                chosen = forge_for(CONFIG, seed=seed).language_intent["selected_families"]
            self.assertEqual(chosen[0], "tongue:valoric", seed)
            self.assertEqual(len(chosen), len(plain), seed)

    def test_the_world_directory_is_the_source_after_creation(self):
        with tempfile.TemporaryDirectory() as world:
            self.assertEqual(tg.specs_from_world_dir(world), {})
            with open(os.path.join(world, "world_brief.json"), "w", encoding="utf-8") as handle:
                json.dump({"naming": {"tongues": [FRENCH_RUSSIAN_LATIN]}}, handle)
            self.assertEqual(list(tg.specs_from_world_dir(world)), ["tongue:valoric"])


class BriefTests(unittest.TestCase):
    def test_the_brief_keeps_tongues_and_lets_them_be_allowed_or_forbidden(self):
        brief = normalize_brief({"naming": {
            "tongues": [FRENCH_RUSSIAN_LATIN, {"name": ""}, {"name": "Dup", "id": "valoric"}],
            "allowed_families": ["tongue:valoric", "vahlen", "tongue:nope"],
            "family_count": [1, 2],
        }})
        self.assertEqual([t["id"] for t in brief["naming"]["tongues"]], ["valoric"])
        self.assertEqual(brief["naming"]["allowed_families"], ["tongue:valoric", "vahlen"])
        self.assertEqual(validate_brief(brief), [])
        wide = normalize_brief({"naming": {"tongues": [FRENCH_RUSSIAN_LATIN], "family_count": [1, 8]}})
        self.assertEqual(wide["naming"]["family_count"], [1, 7], "six installed plus one tongue")
        self.assertEqual(normalize_brief({})["naming"]["tongues"], [])

    def test_a_tongue_described_in_prose_gets_its_flavours(self):
        tongue = tg.normalise_tongue({"name": "Court speech", "notes": "French and Latin"})
        self.assertEqual(tongue["id"], "court-speech")
        self.assertEqual(tongue["flavours"], {"french": 2.0, "latin": 1.0})

    def test_a_realm_may_lock_a_tongue(self):
        from world.nation_brief import normalise
        specs = tg.family_specs_for([FRENCH_RUSSIAN_LATIN])
        with names.installed_tongues(specs):
            brief = normalise({"realms": [{"name": "Valor", "language_family": "tongue:valoric",
                                           "language_family_mode": "lock"}]})
        self.assertEqual(brief["realms"][0]["language_family"], "tongue:valoric")
        self.assertEqual(brief["realms"][0]["language_family_mode"], "lock")
        outside = normalise({"realms": [{"name": "Valor", "language_family": "tongue:valoric"}]})
        self.assertIsNone(outside["realms"][0]["language_family"])


class DiscoverabilityTests(unittest.TestCase):
    def test_the_setup_guide_sends_authors_to_the_peoples_and_tongues(self):
        step = next(step for step in CHECKLIST_STEPS if step["id"] == "peoples")
        self.assertEqual(step["element"], "nation-brief-panel")
        self.assertIn("tongue", step["why"].lower())

    def test_the_sheet_says_where_the_peoples_go(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as handle:
            index = handle.read()
        self.assertIn(">Realm roster</strong>", index)
        self.assertIn('id="brief-tongues"', index)
        self.assertIn('id="btn-add-tongue"', index)
        with open(os.path.join(ROOT, "web", "atlas-command.js"), encoding="utf-8") as handle:
            palette = handle.read()
        for action in ("act:nations", "act:tongue", "act:thesis"):
            self.assertIn(action, palette)

    def test_the_browser_module_reads_a_description_the_same_way(self):
        script = (
            "const t=require(%s); const a=%s;"
            "process.stdout.write(JSON.stringify([t.flavoursFromText('French/Russian/Latin', a),"
            " t.nextWeight(0), t.nextWeight(3), t.slug('High Ashkani!'), t.samplesFromText('Vareska, Mont-clair; x')]));"
        ) % (json.dumps(os.path.join(ROOT, "web", "tongues.js")), json.dumps(tg.FLAVOUR_ALIASES))
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        flavours, one, wrap, slug, samples = json.loads(result.stdout)
        self.assertEqual(flavours, {"french": 2, "russian": 1, "latin": 1})
        self.assertEqual((one, wrap, slug), (1, 0, "high-ashkani"))
        self.assertEqual(samples, ["Vareska", "Mont-clair"])


if __name__ == "__main__":
    unittest.main()
