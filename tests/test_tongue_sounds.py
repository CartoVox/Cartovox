"""A tongue spelled in the author's own letters and syllable shapes.

The feedback this answers: "I want to be able to specify language rules
such as the letters used and syllable construction. When specifying
letters, it would be good to be able to list clusters as a single letter --
'str' would be one consonant, and 'ei' would be one vowel."

The promise tested here is strict: every name a sounds tongue builds is a
string of the author's syllables, each one a shape they wrote filled with
letters they listed. No linking vowel, no elided letter, no stray English
cluster rule throwing their clusters away.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import unittest

import numpy as np

from world import names
from world import tongue_sounds as ts
from world import tongues as tg
from world.brief import normalize_brief, validate_brief

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAFFOLDING = {word.lower() for words in list(tg._GENERIC_DEFAULT.values())
               + list(names.Language.POSSESSIVE_HEADS.values()) for word in words} | {
    "the", "of", "s"}

SOUNDS = {"consonants": "k t str sh r l v n", "vowels": "a e i o ei",
          "syllables": "CV CVC (C)V(N)", "groups": "N = m n"}
STRAKISH = {"id": "strakish", "name": "Strakish", "flavours": {"norse": 2},
            "sounds": SOUNDS}


def expansions(pattern):
    parsed = ts._parse_pattern(pattern)
    optional = [i for i, (_n, opt) in enumerate(parsed) if opt]
    for keep in itertools.product((True, False), repeat=len(optional)):
        dropped = {i for i, k in zip(optional, keep) if not k}
        yield [name for i, (name, _o) in enumerate(parsed) if i not in dropped]


def spelled_in(word, sounds):
    """True when ``word`` is a run of the tongue's syllables and nothing else."""
    members = ts._members(sounds)
    shapes = [shape for p in ts.usable_patterns(sounds) for shape in expansions(p)]
    text = word.lower().replace("-", "")

    def fits(at, memo={}):
        if at == len(text):
            return True
        key = (text, at)
        if key in memo:
            return memo[key]
        memo[key] = False
        for shape in shapes:
            ends = {at}
            for group in shape:
                ends = {end + len(unit) for end in ends for unit in members[group]
                        if text.startswith(unit, end)}
                if not ends:
                    break
            if any(fits(end) for end in ends):
                memo[key] = True
                break
        return memo[key]
    return fits(0)


class NormaliseTests(unittest.TestCase):
    def test_a_cluster_is_one_letter_and_groups_are_named_by_a_capital(self):
        sounds, notes = ts.normalise_sounds(SOUNDS)
        self.assertEqual(notes, [])
        self.assertIn("str", sounds["consonants"])
        self.assertIn("ei", sounds["vowels"])
        self.assertEqual(sounds["groups"], {"N": ["m", "n"]})
        self.assertEqual(sounds["syllables"], ["CV", "CVC", "(C)V(N)"])
        self.assertTrue(ts.ready(sounds))
        self.assertEqual(ts.split_syllables("streimral", sounds), ["streim", "ral"])

    def test_lists_and_text_read_the_same(self):
        as_lists, _ = ts.normalise_sounds({
            "consonants": ["k", "t", "str", "sh", "r", "l", "v", "n"],
            "vowels": ["a", "e", "i", "o", "ei"], "syllables": ["CV", "CVC", "(C)V(N)"],
            "groups": {"N": ["m", "n"]}})
        self.assertEqual(as_lists, ts.normalise_sounds(SOUNDS)[0])

    def test_what_cannot_be_read_is_said_not_silently_kept(self):
        sounds, notes = ts.normalise_sounds({
            "consonants": "k 7 toolong", "vowels": "a", "syllables": "CV ZZ C(V) CX(",
            "groups": "C = p; lowercase = q; N m"})
        self.assertEqual(sounds["consonants"], ["k"])
        self.assertEqual(sounds["syllables"], ["CV"])
        joined = " ".join(notes)
        for fragment in ("7", "toolong", "ZZ", "C(V)", "CX(", "lowercase", "N m"):
            self.assertIn(fragment, joined)

    def test_a_half_typed_inventory_survives_a_save_but_spells_nothing(self):
        sounds, _ = ts.normalise_sounds({"vowels": "a e", "syllables": "CVN"})
        self.assertEqual(sounds["vowels"], ["a", "e"])
        self.assertEqual(sounds["syllables"], ["CVN"])
        self.assertFalse(ts.ready(sounds))
        self.assertIn("C, N", " ".join(ts.readiness_notes(sounds)))
        stored = tg.normalise_tongue({"name": "Half", "flavours": {"latin": 1},
                                      "sounds": {"vowels": "a e", "syllables": "CVN"}})
        self.assertEqual(stored["sounds"]["syllables"], ["CVN"])
        self.assertNotIn("sounds", tg.build_family(stored))

    def test_letters_without_shapes_use_cv_and_cvc(self):
        sounds, _ = ts.normalise_sounds({"consonants": "p t k", "vowels": "a i u"})
        self.assertEqual(ts.usable_patterns(sounds), ["CV", "CVC"])
        vowel_only, _ = ts.normalise_sounds({"vowels": "a i u", "syllables": "V"})
        self.assertTrue(ts.ready(vowel_only))


OSTREVIC = {"id": "ostrevic", "name": "Ostrevic", "flavours": {"russian": 2, "norse": 1},
            "sounds": {"consonants": "k t v r s z m n l d g str", "vowels": "a o e i u",
                       "syllables": "CV CVC CCVC"}}


class ClusterTests(unittest.TestCase):
    """A tester's CCVC tongue came back as Dtastetok and Nimrestrzid: any two
    consonants could open a syllable. Clusters now rise towards the vowel and
    fall after it, unless the author allows any cluster."""

    def test_onsets_rise_and_codas_fall_with_s_free(self):
        for good in (["t", "r"], ["k", "l"], ["s", "t"], ["s", "m"], ["str"], ["f", "r"], ["k", "w"]):
            self.assertTrue(ts.onset_ok(good), good)
        for bad in (["d", "t"], ["r", "k"], ["t", "t"], ["str", "z"], ["m", "d"], ["v", "m"]):
            self.assertFalse(ts.onset_ok(bad), bad)
        self.assertTrue(ts.coda_ok(["n", "t"]) and ts.coda_ok(["k", "s"]))
        self.assertFalse(ts.coda_ok(["t", "n"]))
        # A letter the table does not know is the author's own, and stands.
        self.assertTrue(ts.onset_ok(["ʘ", "q"]))

    def test_a_ccvc_tongue_spells_only_clusters_it_can_say(self):
        spec = tg.build_family(tg.normalise_tongue(OSTREVIC))
        sounds = spec["sounds"]
        for bank in ("prefixes", "stems", "suffixes"):
            for morpheme in spec[bank]:
                self.assertTrue(ts.word_ok(morpheme["form"], sounds), morpheme["form"])
        shown = [row["name"] for seed in range(4) for row in tg.preview(OSTREVIC, seed=seed)["names"]]
        for name in shown:
            for word in re.findall(r"[A-Za-z]+", name):
                if word.lower() not in SCAFFOLDING:
                    self.assertTrue(ts.word_ok(word, sounds), name)

    def test_the_author_may_allow_any_cluster(self):
        tongue = {**OSTREVIC, "sounds": {**OSTREVIC["sounds"], "clusters": "any"}}
        stored = tg.normalise_tongue(tongue)["sounds"]
        self.assertEqual(stored["clusters"], "any")
        self.assertTrue(ts.word_ok("dtastrz", stored))
        self.assertNotIn("clusters", tg.normalise_tongue(OSTREVIC)["sounds"])

    def test_a_cv_tongue_spells_exactly_as_before(self):
        """No shape with two consonants side by side draws again."""
        # Drawn by the code before the cluster rule.
        for shapes, before in (("CV", ["ra", "ka", "ka", "ta", "ri", "ka"]),
                               ("CV CVC", ["rak", "ka", "ki", "kar", "rat", "kak"])):
            sounds = ts.normalise_sounds({"consonants": "k t r", "vowels": "a i",
                                          "syllables": shapes})[0]
            rng = np.random.default_rng(5)
            self.assertEqual([ts.syllable(rng, sounds) for _ in range(6)], before)

    def test_the_rules_are_said_in_plain_words(self):
        sounds = tg.normalise_tongue(OSTREVIC)["sounds"]
        lines = ts.rule_lines(sounds)
        self.assertIn("A syllable begins with up to 2 consonants.", lines)
        self.assertIn("A syllable may end with one consonant.", lines)
        self.assertTrue(any("rise towards the vowel" in line for line in lines))
        self.assertIn("Used most: k, a.", lines)
        self.assertEqual(ts.rule_lines({**sounds, "syllables": ["V"]})[:2],
                         ["Every syllable begins with a vowel.", "Every syllable ends in its vowel."])
        family = tg.preview(OSTREVIC)["family"]
        self.assertEqual([row["text"] for row in family["rules"]],
                         [row["text"] for row in ts.rules(sounds)])

    def test_the_guide_says_each_letter_without_audio(self):
        sounds = ts.normalise_sounds({"consonants": "k sh str", "vowels": "a ei"})[0]
        rows = {row["letter"]: row for row in ts.guide(sounds)}
        self.assertEqual(list(rows), ["a", "ei", "k", "sh", "str"])
        self.assertEqual((rows["sh"]["ipa"], rows["sh"]["as_in"]), ("ʃ", "shoe"))
        self.assertEqual((rows["ei"]["ipa"], rows["ei"]["as_in"]), ("eɪ", "day"))
        self.assertNotIn("as_in", rows["str"])


class LoanwordTests(unittest.TestCase):
    def test_a_borrowed_word_is_said_in_the_borrowers_sounds(self):
        """A built Sketch world gave a CCVC tongue Wakaze and Uiralu: the
        loanwords a frontier dialect takes from a neighbour kept the
        neighbour's letters. They are respelled in the tongue's own sounds,
        keeping their meanings, apart from its native words."""
        specs = tg.family_specs_for([STRAKISH])
        sounds = specs["tongue:strakish"]["sounds"]
        with names.installed_tongues(specs):
            plain = names.Language("tongue:strakish", 5)
            borrowing = names.Language("tongue:strakish", 5, loan_from="motu")
        native = {m["form"] for bank in (plain.prefixes, plain.stems, plain.suffixes) for m in bank}
        loans = [m for m in borrowing.stems if m["form"] not in native]
        self.assertTrue(loans)
        motu = {m["meaning"] for m in names.FAMILIES["motu"]["stems"]}
        for morpheme in loans:
            self.assertIn(morpheme["meaning"], motu)
            self.assertTrue(set(ts._tokens(morpheme["form"], sounds)) <= {
                (unit, unit in sounds["vowels"]) for unit in sounds["consonants"] + sounds["vowels"]},
                morpheme["form"])


class SpellingTests(unittest.TestCase):
    def setUp(self):
        self.spec = tg.build_family(tg.normalise_tongue(STRAKISH))
        self.sounds = self.spec["sounds"]

    def test_every_root_is_a_run_of_the_authors_syllables(self):
        for bank in ("prefixes", "stems", "suffixes"):
            for morpheme in self.spec[bank]:
                self.assertTrue(spelled_in(morpheme["form"], self.sounds), morpheme)

    def test_one_meaning_keeps_one_word_and_two_never_share_one(self):
        owner = {}
        for bank in ("prefixes", "stems", "suffixes"):
            for morpheme in self.spec[bank]:
                self.assertEqual(owner.setdefault(morpheme["form"], morpheme["meaning"]),
                                 morpheme["meaning"])
        again = tg.build_family(tg.normalise_tongue(STRAKISH))
        self.assertEqual(again["stems"], self.spec["stems"], "deterministic")

    def test_names_on_the_map_are_spelled_whole(self):
        seen_cluster = False
        with names.installed_tongues({tg.key_for("strakish"): self.spec}):
            language = names.Language(tg.key_for("strakish"), 17)
            rng = np.random.default_rng(3)
            for index in range(120):
                made = language.compose(rng, ("city", "river", "range", "realm", "lake")[index % 5])
                stem = made["stem"]
                self.assertTrue(spelled_in(stem, self.sounds), stem)
                # The printed name adds English scaffolding ("River", "The
                # Heights of", "X's Ford") as separate words, never letters
                # glued into the invented one.
                invented = [word for word in re.findall(r"[A-Za-z]+", made["name"])
                            if word.lower() not in SCAFFOLDING]
                self.assertTrue(invented, made["name"])
                for word in invented:
                    self.assertTrue(spelled_in(word, self.sounds), made["name"])
                self.assertEqual(len(made["say"].split("-")),
                                 len(ts.split_syllables(stem, self.sounds)), made)
                seen_cluster |= "str" in stem.lower()
                self.assertNotIn("Hav", made["name"])
        self.assertTrue(seen_cluster, "the listed cluster is used")

    def test_letters_listed_first_are_used_most(self):
        rng = np.random.default_rng(0)
        counts = {}
        for _ in range(3000):
            for unit, vowel in ts._tokens(ts.syllable(rng, self.sounds), self.sounds):
                if not vowel:
                    counts[unit] = counts.get(unit, 0) + 1
        self.assertGreater(counts["k"], counts["n"])

    def test_a_sample_word_keeps_its_own_letters(self):
        spec = tg.build_family(tg.normalise_tongue({**STRAKISH, "samples": ["Vareska"]}))
        self.assertIn("vareska", [m["form"] for m in spec["stems"]])

    def test_the_authors_stress_wins_over_the_flavours(self):
        spec = tg.build_family(tg.normalise_tongue(
            {**STRAKISH, "sounds": {**SOUNDS, "stress": "final"}}))
        self.assertEqual(spec["stress"], "final")
        self.assertEqual(self.spec["stress"], "initial", "Norse leads without it")

    def test_a_tongue_without_sounds_is_exactly_what_it_was(self):
        plain = {"id": "strakish", "name": "Strakish", "flavours": {"norse": 2}}
        self.assertNotIn("sounds", tg.normalise_tongue(plain))
        self.assertEqual(tg.build_family(plain),
                         tg.build_family({**plain, "sounds": {"consonants": " ", "vowels": ""}}))


class PreviewAndBriefTests(unittest.TestCase):
    def test_the_preview_says_what_is_missing(self):
        result = tg.preview({"name": "Half", "flavours": {"latin": 1},
                             "sounds": {"vowels": "a", "syllables": "CVQ"}}, seed=1)
        self.assertTrue(result["names"], "the flavours spell names meanwhile")
        self.assertIn("C, Q", " ".join(result["warnings"]))
        ready = tg.preview(STRAKISH, seed=1)
        self.assertEqual(ready["warnings"], [])
        self.assertIn("str", ready["family"]["sounds"])

    def test_the_brief_keeps_the_sounds(self):
        brief = normalize_brief({"naming": {"tongues": [STRAKISH]}})
        self.assertEqual(brief["naming"]["tongues"][0]["sounds"]["groups"], {"N": ["m", "n"]})
        self.assertEqual(validate_brief(brief), [])
        self.assertEqual(normalize_brief(brief), brief, "normalising twice changes nothing")

    def test_the_codex_names_the_sounds(self):
        with open(os.path.join(ROOT, "world", "codex.py"), encoding="utf-8") as handle:
            self.assertIn("**Sounds**", handle.read())
        with names.installed_tongues(tg.family_specs_for([STRAKISH])):
            spec = names.family_specs()[tg.key_for("strakish")]
        self.assertIn("str", ts.describe(spec["sounds"]))

    def test_the_card_edits_what_the_server_stores(self):
        script = (
            "const t=require(%s);"
            "const s={consonants:['k','str'],vowels:['a','ei'],groups:{N:['m','n']},syllables:['CV']};"
            "process.stdout.write(JSON.stringify([t.soundText(s,'consonants'),t.soundText(s,'groups'),"
            "t.soundText({consonants:'k  t'},'consonants'),t.hasSounds({sounds:s}),"
            "t.hasSounds({sounds:{consonants:'  '}}),t.hasSounds({})]));"
        ) % json.dumps(os.path.join(ROOT, "web", "tongues.js"))
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        text, groups, typed, has, blank, none = json.loads(result.stdout)
        self.assertEqual((text, groups, typed), ("k str", "N = m n", "k  t"))
        self.assertEqual((has, blank, none), (True, False, False))
        server, _ = ts.normalise_sounds({"groups": groups, "consonants": text, "vowels": "a ei"})
        self.assertEqual(server["groups"], {"N": ["m", "n"]})

    def test_the_chart_toggles_letters_and_the_card_reads_the_rules(self):
        sounds = tg.normalise_tongue(OSTREVIC)["sounds"]
        family = {"rules": ts.rules(sounds), "guide": ts.guide(sounds)}
        script = (
            "const t=require(%s); const f=%s;"
            "process.stdout.write(JSON.stringify([t.toggleLetter('k str t','str'),t.toggleLetter('k','sh'),"
            "t.hasLetter('k sh','s'),t.soundNotes(f),"
            "t.SOUND_CHART.every(([label, field]) => ['consonants','vowels'].includes(field))]));"
        ) % (json.dumps(os.path.join(ROOT, "web", "tongues.js")), json.dumps(family))
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        removed, added, partial, notes, fields = json.loads(result.stdout)
        self.assertEqual((removed, added, partial, fields), ("k t", "k sh", False, True))
        for line in ts.rule_lines(sounds):
            self.assertIn(line, notes)
        self.assertIn("as in kite", notes)


if __name__ == "__main__":
    unittest.main()
