"""A name means what its roots mean now (world/naming.py follow_root_meanings).

A worldbuilder gives the Vahlen root ``Wic`` a new meaning in the Lexicon,
"harbour" instead of "trading place", and opens Wicofjordr's dossier: it
still meant "deep inlet of the trading place". And a world saved before the
generator learnt to read a relation head still told its readers that
Gundzad meant "throne of of the underground". Both are the stored gloss
left behind by its own roots.
"""
from __future__ import annotations

import copy
import json

from world import lexicon
from world.naming import apply_name_meanings, follow_root_meanings


def _names():
    return {
        "cities": {"C3": "Wicofjordr", "C4": "Kaldmere"},
        "realms": {"C1": "Old Kingdom of Gundzad"},
        "etymology": {
            "cities": {
                "C3": {"name": "Wicofjordr", "lang": "vahlen", "gloss": "deep inlet of the trading place",
                       "roots": [{"form": "Wic", "meaning": "trading place"},
                                 {"form": "Fjordr", "meaning": "deep inlet"}]},
                # A meaning written by hand, not composed from the roots.
                "C4": {"name": "Kaldmere", "lang": "vahlen", "gloss": "the lake where the cold ones sleep",
                       "roots": [{"form": "Kald", "meaning": "cold"}, {"form": "Mere", "meaning": "lake"}]},
            },
            "realms": {
                "C1": {"name": "Old Kingdom of Gundzad", "lang": "khorash", "gloss": "throne of of the underground",
                       "roots": [{"form": "Gund", "meaning": "underground"},
                                 {"form": "Zad", "meaning": "throne of"}]},
            },
        },
    }


def test_a_gloss_saved_by_an_older_generator_reads_as_the_roots_say_it_now():
    names = apply_name_meanings(_names(), {})
    assert names["etymology"]["realms"]["C1"]["gloss"] == "throne of the underground"
    # Nothing else is touched: the name, its roots, a hand-written meaning.
    assert names["realms"]["C1"] == "Old Kingdom of Gundzad"
    assert names["etymology"]["cities"]["C4"]["gloss"] == "the lake where the cold ones sleep"


def test_a_root_given_a_new_meaning_carries_it_into_every_name_built_on_it():
    names = apply_name_meanings(_names(), {}, {"vahlen": {"wic": "harbour", "kald": "frozen"}})
    record = names["etymology"]["cities"]["C3"]
    assert record["gloss"] == "deep inlet of the harbour"
    assert record["roots"][0] == {"form": "Wic", "meaning": "harbour", "generated_meaning": "trading place"}
    # A root in another tongue spelled the same way is another word.
    assert names["etymology"]["realms"]["C1"]["roots"][0]["meaning"] == "underground"
    # A gloss the author wrote stays theirs; its root still reads the new sense.
    kald = names["etymology"]["cities"]["C4"]
    assert kald["gloss"] == "the lake where the cold ones sleep"
    assert kald["roots"][0]["meaning"] == "frozen"


def test_following_again_is_stable_and_restoring_the_root_restores_the_name():
    names = apply_name_meanings(_names(), {}, {"vahlen": {"wic": "harbour"}})
    once = copy.deepcopy(names)
    apply_name_meanings(names, {}, {"vahlen": {"wic": "harbour"}})
    assert names == once
    apply_name_meanings(names, {}, {})
    record = names["etymology"]["cities"]["C3"]
    assert record["gloss"] == "deep inlet of the trading place"
    assert record["roots"][0] == {"form": "Wic", "meaning": "trading place"}


def test_a_renamed_place_keeps_the_meaning_the_author_gave_it():
    choices = {"entities": {"cities:C3": {"selected": "Haven", "meaning": "the safe water"}}}
    names = _names()
    names["cities"]["C3"] = "Haven"
    apply_name_meanings(names, choices, {"vahlen": {"wic": "harbour"}})
    record = names["etymology"]["cities"]["C3"]
    assert record["gloss"] == "the safe water"
    # What it was generated as follows the root, for "It meant ...".
    assert record["generated_gloss"] == "deep inlet of the harbour"


def test_follow_root_meanings_leaves_a_record_without_roots_alone():
    record = {"name": "Ixrixenrond", "gloss": "the world"}
    assert follow_root_meanings(record, "the world", {"ix": "x"}) == "the world"
    assert record == {"name": "Ixrixenrond", "gloss": "the world"}


def test_the_lexicon_lists_meanings_under_both_spellings(tmp_path):
    (tmp_path / lexicon.LEXICON_FILE).write_text(json.dumps({
        "schema_version": 1,
        "families": {"vahlen": {"roots": {"wic": {"meaning": "harbour", "form": "vik"},
                                          "hav": {"form": "haf"}, "orm": {"locked": True}}}}}))
    assert lexicon.root_meanings(str(tmp_path)) == {"vahlen": {"wic": "harbour", "vik": "harbour"}}


def test_a_reglossed_noun_root_stays_a_noun_in_the_names_built_on_it():
    # Vynatalan's Hir "lord of the march" re-glossed as "warden": Rhunehir read
    # "warden sunrise", because a word ending in -en was taken for a
    # describing word. The root was a noun and stays one; a real describing
    # word is still read as one, and clearing the meaning brings the old back.
    record = {"roots": [{"form": "Rhun", "meaning": "sunrise"},
                        {"form": "Hir", "meaning": "lord of the march"}],
              "gloss": "lord of the march of the sunrise"}
    gloss = follow_root_meanings(record, record["gloss"], {"hir": "warden"})
    assert gloss == "warden of the sunrise"
    gloss = follow_root_meanings(record, gloss, {"hir": "guardian"})
    assert gloss == "guardian of the sunrise"
    gloss = follow_root_meanings(record, gloss, {"hir": "high"})
    assert gloss == "high sunrise"
    assert follow_root_meanings(record, gloss, {}) == "lord of the march of the sunrise"
    # A world saved with the misread gloss is read again.
    stale = {"roots": [{"form": "Rhun", "meaning": "sunrise"},
                       {"form": "Hir", "meaning": "warden", "generated_meaning": "lord of the march"}]}
    assert follow_root_meanings(stale, "warden sunrise", {"hir": "warden"}) == "warden of the sunrise"
