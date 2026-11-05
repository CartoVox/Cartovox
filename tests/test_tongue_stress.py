"""Where a tongue puts its stress, and the accent that can show it.

The feedback this answers (Delta V14): "Would it be possible to get a bit
more in-depth on the language creation menu? ... some more stress options
(third-to-last syllable, for instance)."

Stress says how a name is read aloud: the gazetteer's "said" line, the IPA,
the Compendium. A tongue may also write it, with an acute on the stressed
vowel of every name it gives. A tongue that chooses neither reads exactly as
it did.
"""
from __future__ import annotations

import json
import os
import subprocess
import unittest

import numpy as np

from world import names
from world import tongue_sounds as ts
from world import tongues as tg
from world.brief import normalize_brief, validate_brief

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACUTES = set("áéíóúýÁÉÍÓÚÝ")


def stressed(word, rule):
    """The stressed syllable, as the readable guide upper-cases it."""
    readable, _ipa = names.pronounce(word, rule)
    return [part for part in readable.split("-") if part.isupper()][0]


def _old_index(n, stress):
    """The rule as it stood before Delta V15, for the neutrality check."""
    if n <= 1 or stress == "initial":
        return 0
    if stress == "final":
        return n - 1
    return max(0, n - 2)


class SyllableTests(unittest.TestCase):
    def test_words_split_where_a_reader_splits_them(self):
        self.assertEqual(names._syllables("Velarion"), ["ve", "la", "rion"])
        self.assertEqual(names._syllables("Ikakohatu"), ["i", "ka", "ko", "ha", "tu"])
        self.assertEqual(names._syllables("Thingewald"), ["thing", "e", "wald"])
        self.assertEqual(names._syllables("Librith"), ["li", "brith"])

    def test_an_accent_does_not_move_a_syllable(self):
        self.assertEqual(names._syllables("Velárion"), names._syllables("Velarion"))
        self.assertEqual(names.collision_signature("Ikakóhatu"),
                         names.collision_signature("Ikakohatu"))
        self.assertEqual(names.exonym("Kházdum"), names.exonym("Khazdum"))


class StressRuleTests(unittest.TestCase):
    FIVE = ["i", "ka", "ko", "ha", "tu"]

    def test_each_rule_counts_from_its_end(self):
        expect = {"initial": 0, "second": 1, "penultimate": 3, "antepenultimate": 2, "final": 4}
        for rule, index in expect.items():
            self.assertEqual(names.stress_index(self.FIVE, rule), index, rule)
        self.assertEqual(stressed("Ikakohatu", "antepenultimate"), "KO")

    def test_a_word_too_short_for_its_rule_stresses_as_far_as_it_reaches(self):
        self.assertEqual(names.stress_index(["ka", "ta"], "antepenultimate"), 0)
        self.assertEqual(names.stress_index(["ka", "ta"], "weight"), 0)
        self.assertEqual(names.stress_index(["ka", "ta"], "second"), 1)
        for rule in names.STRESS_RULES:
            self.assertEqual(names.stress_index(["ma"], rule), 0, rule)
            self.assertEqual(names.stress_index([], rule), 0, rule)

    def test_weight_takes_a_heavy_second_to_last_and_skips_a_light_one(self):
        # Latin: a-MI-cus has a light penult, so the stress goes back...
        self.assertEqual(names.stress_index(["a", "mi", "cus"], "weight"), 0)
        # ...but a closed one (for-TUN-da) or a long vowel (ro-MAE-us) holds it.
        self.assertEqual(names.stress_index(["for", "tun", "da"], "weight"), 1)
        self.assertEqual(names.stress_index(["ro", "mae", "us"], "weight"), 1)

    def test_free_stress_is_the_words_own_and_always_the_same(self):
        words = ["Velarion", "Ikakohatu", "Morandeli", "Sutharaven", "Kelimorath",
                 "Abaruna", "Toledana", "Varisheka", "Olumbari", "Pentaruvo"]
        first = [stressed(word, "free") for word in words]
        self.assertEqual(first, [stressed(word, "free") for word in words])
        places = {names.stress_index(names._syllables(w), "free") - len(names._syllables(w))
                  for w in words}
        self.assertGreater(len(places), 1, "free stress falls in more than one place")

    def test_the_three_old_rules_say_every_word_as_before(self):
        words = ["Velarion", "Kata", "Ma", "Thingewald", "Ikakohatu", "Aurelian",
                 "Stravenholm", "Qadirun", "Al-Qanat", "Motu Nui"]
        for word in words:
            syls = names._syllables(word)
            for rule in ("initial", "penultimate", "final", "nonsense"):
                self.assertEqual(names.stress_index(syls, rule), _old_index(len(syls), rule))

    def test_every_rule_the_card_offers_is_one_the_engine_reads(self):
        self.assertEqual(set(ts.STRESS), set(names.STRESS_RULES))
        self.assertEqual(set(ts.STRESS_LABELS), set(ts.STRESS))


class AccentMarkTests(unittest.TestCase):
    def test_the_mark_sits_on_the_stressed_vowel(self):
        self.assertEqual(names.mark_stress("Velarion", "antepenultimate"), "Vélarion")
        self.assertEqual(names.mark_stress("Velarion", "penultimate"), "Velárion")
        self.assertEqual(names.mark_stress("Ikakohatu", "initial"), "Íkakohatu")
        self.assertEqual(names.mark_stress("Ikakohatu", "final"), "Ikakohatú")

    def test_a_glide_hands_the_mark_to_its_vowel(self):
        self.assertEqual(names.mark_stress("Viana", "penultimate"), "Viána")
        self.assertEqual(names.mark_stress("Velarion", "final"), "Velarión")
        self.assertEqual(names.mark_stress("Aurelian", "initial"), "Áurelian")

    def test_one_syllable_takes_no_mark_and_marking_twice_moves_nothing(self):
        self.assertEqual(names.mark_stress("Ma", "final"), "Ma")
        once = names.mark_stress("Ikakohatu", "antepenultimate")
        self.assertEqual(names.mark_stress(once, "antepenultimate"), once)
        self.assertEqual(names.mark_stress("Motu Nui", "penultimate"), "Motú Nui")


LATIN = {"id": "valoric", "name": "Valoric", "flavours": {"latin": 2}}


class PersistenceTests(unittest.TestCase):
    def test_a_stress_alone_is_kept_with_the_tongue(self):
        tongue = tg.normalise_tongue({**LATIN, "sounds": {"stress": "antepenultimate"}})
        self.assertEqual(tongue["sounds"]["stress"], "antepenultimate")
        self.assertNotIn("accent", tongue["sounds"])
        marked = tg.normalise_tongue({**LATIN, "sounds": {"accent": True}})
        self.assertIs(marked["sounds"]["accent"], True)
        self.assertNotIn("sounds", tg.normalise_tongue({**LATIN, "sounds": {"stress": "middle"}}))

    def test_the_brief_round_trips_the_choice(self):
        raw = {**LATIN, "sounds": {"stress": "weight", "accent": True}}
        brief = normalize_brief({"naming": {"tongues": [raw]}})
        self.assertEqual(brief["naming"]["tongues"][0]["sounds"]["stress"], "weight")
        self.assertEqual(validate_brief(brief), [])
        self.assertEqual(normalize_brief(json.loads(json.dumps(brief))), brief)

    def test_a_stress_alone_does_not_ask_for_letters(self):
        result = tg.preview({**LATIN, "sounds": {"stress": "antepenultimate"}}, seed=1)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["family"]["stress"], "antepenultimate")

    def test_a_tongue_without_a_choice_is_exactly_what_it_was(self):
        self.assertEqual(tg.build_family(LATIN),
                         tg.build_family({**LATIN, "sounds": {"stress": "", "accent": False}}))
        self.assertNotIn("accent", tg.build_family(LATIN))


class NamesFollowTests(unittest.TestCase):
    KINDS = ("city", "river", "range", "realm", "forest", "lake", "sea", "person", "continent")

    def _records(self, tongue, count=40):
        key = tg.key_for(tongue["id"])
        with names.installed_tongues({key: tg.build_family(tongue)}):
            language = names.Language(key, 11)
            rng = np.random.default_rng(7)
            return [language.compose(rng, self.KINDS[i % len(self.KINDS)]) for i in range(count)], language

    def test_the_spoken_guide_follows_the_tongues_stress(self):
        records, language = self._records({**LATIN, "sounds": {"stress": "antepenultimate"}})
        checked = 0
        for record in records:
            syls = language.syllables(record["stem"])
            if len(syls) >= 3:
                parts = record["say"].split("-")
                self.assertTrue(parts[len(parts) - 3].isupper(), record)
                checked += 1
        self.assertGreater(checked, 3)

    def test_every_name_writes_the_mark_when_the_tongue_does(self):
        plain, _ = self._records({**LATIN, "sounds": {"stress": "antepenultimate"}})
        marked, language = self._records({**LATIN, "sounds": {"stress": "antepenultimate", "accent": True}})
        for before, after in zip(plain, marked):
            self.assertEqual(names._unaccent(after["name"]), before["name"])
            self.assertEqual(after["say"], before["say"])
            self.assertEqual(after["exonym"], before["exonym"])
            if len(language.syllables(before["stem"])) >= 2:
                self.assertTrue(ACUTES & set(after["stem"]), after)
                self.assertIn(after["stem"], after["name"])
        self.assertFalse(any(ACUTES & set(r["name"]) for r in plain))
        # A name drafted without a full record -- a person, a manor, a
        # realm founded in history -- is written the same way.
        rng = np.random.default_rng(3)
        people = [language.person(rng) for _ in range(12)]
        self.assertTrue(any(ACUTES & set(person) for person in people), people)

    def test_a_tongue_in_its_own_letters_marks_its_own_vowels(self):
        sounds = {"consonants": "k t str sh r l v n", "vowels": "a e i o ei",
                  "syllables": "CV CVC", "stress": "final", "accent": True}
        records, language = self._records({"id": "strak", "name": "Strak",
                                           "flavours": {"norse": 2}, "sounds": sounds})
        for record in records:
            syls = language.syllables(record["stem"])
            self.assertEqual("".join(syls), names._unaccent(record["stem"]).lower())
            if len(syls) >= 2:
                self.assertTrue(ACUTES & set(syls[-1]) or ACUTES & set(record["stem"]), record)

    def test_letters_that_already_carry_an_acute_are_never_marked_over(self):
        sounds = {"consonants": "k t r", "vowels": "a é o", "syllables": "CV", "accent": True}
        self.assertNotIn("accent", tg.build_family({**LATIN, "sounds": sounds}))

    def test_a_shortened_name_is_marked_on_its_new_length(self):
        tongue = {**LATIN, "sounds": {"stress": "final", "accent": True}}
        key = tg.key_for(tongue["id"])
        with names.installed_tongues({key: tg.build_family(tongue)}):
            language = names.Language(key, 11)
            self.assertEqual(language.mark("Velarionum"), "Velarionúm")
            self.assertEqual(language.mark(names._title("velario")), "Velarió")

    def test_built_in_families_never_mark(self):
        for key in names.family_order():
            self.assertFalse(names.Language(key, 3).accent, key)

    def test_greek_reads_on_its_third_to_last_syllable_now(self):
        spec = tg.build_family({"id": "attic", "name": "Attic", "flavours": {"greek": 2}})
        self.assertEqual(spec["stress"], "antepenultimate")


class CardTests(unittest.TestCase):
    def test_the_card_offers_every_rule_with_a_line_and_its_example(self):
        script = (
            "const t=require(%s);"
            "const fam={stress:'antepenultimate',stress_example:{word:'Márinum',say:'MA-ri-num'}};"
            "const out={values:t.STRESS_CHOICES.map(r=>r[0]),"
            "lines:Object.keys(t.STRESS_LINES),"
            "chosen:t.stressLine({sounds:{stress:'antepenultimate'}},fam),"
            "stale:t.stressLine({sounds:{stress:'final'}},fam),"
            "flavours:t.stressLine({},fam)};"
            "process.stdout.write(JSON.stringify(out));"
        ) % json.dumps(os.path.join(ROOT, "web", "tongues.js"))
        out = json.loads(subprocess.run(["node", "-e", script], check=True,
                                        capture_output=True, text=True).stdout)
        self.assertEqual(out["values"], [""] + list(ts.STRESS))
        self.assertEqual(set(out["lines"]), set(ts.STRESS))
        self.assertIn("third-to-last", out["chosen"])
        self.assertIn("MA-ri-num", out["chosen"])
        self.assertNotIn("MA-ri-num", out["stale"], "an example from another rule is not shown")
        self.assertIn("MA-ri-num", out["flavours"])


if __name__ == "__main__":
    unittest.main()
