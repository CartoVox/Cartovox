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


OLD_VARIC = {"id": "old-varic", "name": "Old Varic", "flavours": {"latin": 2, "greek": 1}}
LOW_VARIC = {"id": "low-varic", "name": "Low Varic", "parent": "old-varic",
             "changes": "p > f; a > e / _#; s > z / V_V", "samples": ["Ostra"],
             "grammar": "Verbs come last.\nA plural adds -i."}


class DaughterTongueTests(unittest.TestCase):
    """A proto-language and its daughters: the same roots, changed the same
    way everywhere, so the names sound related rather than merely alike."""

    def test_the_rules_read_the_way_conlangers_write_them(self):
        from world import sound_changes as sc
        rules, notes = sc.parse("k > ch / _i\nh > / #_; s > z / V_V; a > o / _#; nonsense")
        self.assertEqual([sc.write(rule) for rule in rules],
                         ["k > ch / _i", "h > / #_", "s > z / V_V", "a > o / _#"])
        self.assertEqual(len(notes), 1)
        self.assertEqual([sc.apply(word, rules) for word in ("kiro", "hasa", "akika")],
                         ["chiro", "azo", "achiko"])
        said = [row["text"].format(**row["values"]) for row in sc.describe(rules)]
        self.assertEqual(said, ["k becomes ch before i.", "h is lost at the start of a root.",
                                "s becomes z between a vowel and a vowel.",
                                "a becomes o at the end of a root."])
        # Each side's pieces, so "a vowel" is said in the reader's language.
        rows = sc.describe(sc.parse("k > ch / _VC; s > z / V_V")[0])
        self.assertEqual(rows[0]["sides"], {"before": ["a vowel", "a consonant"]})
        self.assertEqual(rows[1]["sides"], {"after": ["a vowel"], "before": ["a vowel"]})
        self.assertNotIn("sides", sc.describe(sc.parse("h > / #_")[0])[0])

    def test_the_card_names_are_no_longer_than_the_brief_allows(self):
        """The preview cuts and redraws names to the brief's name length the
        way a built world does, so the card never shows a name the world
        could not give."""
        from world.names import _syllables
        tongue = {"id": "ostrevic", "name": "Ostrevic", "flavours": {"russian": 2, "norse": 1},
                  "sounds": {"consonants": "k t v r s z m n l d g", "vowels": "a o e i u",
                             "syllables": "CV CVC", "roots": [2, 3]}}
        longest = lambda rows: max(len(_syllables(row["name"].split()[-1])) for row in rows)  # noqa: E731
        self.assertGreater(longest(tg.preview(tongue, seed=1, max_syllables=8)["names"]), 3)
        short = tg.preview(tongue, seed=1, max_syllables=2)["names"]
        self.assertEqual(len(short), 12)
        self.assertLessEqual(longest(short), 2)

    def test_a_daughter_holds_its_parents_roots_changed_by_its_rules(self):
        specs = tg.family_specs_for([OLD_VARIC, LOW_VARIC])
        parent, daughter = specs["tongue:old-varic"], specs["tongue:low-varic"]
        self.assertEqual(daughter["parent"], "tongue:old-varic")
        from world import sound_changes as sc
        rules, _notes = sc.parse(LOW_VARIC["changes"])
        for old, new in zip(parent["stems"], daughter["stems"]):
            self.assertEqual((new["meaning"], new["form"]), (old["meaning"], sc.apply(old["form"], rules)))
        # The author's own word is theirs and is not changed.
        self.assertEqual(daughter["stems"][-1]["form"], "ostra")
        self.assertEqual(daughter["stress"], parent["stress"])
        # Built twice, it is the same tongue: names hold across rebuilds.
        self.assertEqual(tg.family_specs_for([OLD_VARIC, LOW_VARIC])["tongue:low-varic"]["stems"],
                         daughter["stems"])

    def test_the_preview_shows_cognates_and_a_missing_parent_is_said(self):
        shown = tg.preview(LOW_VARIC, kin=[OLD_VARIC])
        cognates = shown["family"]["cognates"]
        self.assertTrue(cognates and all(row["from"] != row["to"] for row in cognates))
        self.assertTrue(shown["family"]["changes"])
        alone = tg.preview(LOW_VARIC)
        self.assertTrue(any("descends from" in warning for warning in alone["warnings"]))

    def test_the_world_records_the_line_and_the_tongues_page_prints_it(self):
        from types import SimpleNamespace
        from tests.test_expanded_naming_styles import forge
        from world.codex import _write_tongues_file
        with names.installed_tongues(tg.family_specs_for([OLD_VARIC, LOW_VARIC])):
            named = forge(seed=3).name_world({}, SimpleNamespace(rivers=[]))
        meta = named["tongues"]["tongue:low-varic"]
        self.assertEqual(meta["parent"], "Old Varic")
        self.assertEqual(meta["changes"], ["p > f", "a > e / _#", "s > z / V_V"])
        self.assertNotIn("parent", named["tongues"]["tongue:old-varic"])
        with tempfile.TemporaryDirectory() as codex:
            _write_tongues_file(codex, "Test", {"names": named})
            with open(os.path.join(codex, "Tongues.md"), encoding="utf-8") as handle:
                page = handle.read()
        self.assertIn("**Descends from**: Old Varic", page)
        self.assertIn("`a > e / _#`", page)
        self.assertEqual(meta["grammar"], "Verbs come last.\nA plural adds -i.")
        self.assertIn("> Verbs come last.\n> A plural adds -i.", page)
        self.assertNotIn("grammar", named["tongues"]["tongue:old-varic"])

    def test_a_tongue_may_write_its_sounds_with_marked_letters(self):
        """Sound changes can be a spelling: sh > š, aa > ā. A marked letter
        is said and compared as the letters it stands for."""
        self.assertEqual(names.pronounce("Šorāvik"), ("sho-RAH-vik", "/ʃɔ.ˈrɑː.vɪk/"))
        self.assertEqual(names.collision_signature("Šora")[0], names.collision_signature("Shora")[0])
        sounds = {"consonants": "k t sh r l", "vowels": "a i aa", "syllables": "CV CVC"}
        spec = tg.build_family({"id": "ost", "name": "Ost", "flavours": {"norse": 1},
                                "sounds": sounds, "changes": "sh > š; aa > ā"})
        self.assertIn("š", spec["sounds"]["consonants"])
        self.assertIn("ā", spec["sounds"]["vowels"])
        forms = [m["form"] for bank in ("prefixes", "stems", "suffixes") for m in spec[bank]]
        self.assertFalse(any("sh" in form or "aa" in form for form in forms))
        script = ("const t=require(%s); process.stdout.write(t.withSpelling('k > ch / _i', 'marks'));"
                  % json.dumps(os.path.join(ROOT, "web", "tongues.js")))
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.stdout.splitlines(), ["k > ch / _i", "sh > š", "zh > ž", "ch > č",
                                                      "th > þ", "dh > ð"])

    def test_a_line_that_loops_builds_each_tongue_from_its_own_flavours(self):
        looped = tg.family_specs_for([{**OLD_VARIC, "parent": "low-varic"}, LOW_VARIC])
        self.assertFalse(any(spec.get("parent") for spec in looped.values()))

    def test_the_brief_keeps_the_line_and_the_changes(self):
        stored = tg.normalise_tongue({**LOW_VARIC, "changes": "p>f\n\nnot a rule"})
        self.assertEqual((stored["parent"], stored["changes"]), ("old-varic", "p > f"))
        self.assertNotIn("parent", tg.normalise_tongue({**OLD_VARIC, "parent": "old-varic"}))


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
        with open(os.path.join(ROOT, "web", "command-actions.js"), encoding="utf-8") as handle:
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


def test_settlement_examples_follow_the_chosen_family_and_name_rules():
    first = tg.settlement_examples('motu', 3, 'forbid')
    assert first == tg.settlement_examples('motu', 3, 'forbid')
    assert len(first) == 3 and first != tg.settlement_examples('vahlen', 3, 'forbid')
    language = names.Language('motu', 11)
    for row in first:
        assert len(language.syllables(row['name'])) <= 3
        assert "'" not in row['name']
    assert tg.settlement_examples('unknown') == []
