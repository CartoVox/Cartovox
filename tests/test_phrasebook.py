"""A tongue's phrasebook: what a game master says at the gate, in the tongue."""
from __future__ import annotations

from world import names
from world import phrasebook as pb
from world import tongue_sounds as ts
from world import tongues as tg

STRAKISH = {"id": "strakish", "name": "Strakish", "flavours": {"norse": 2},
            "sounds": {"consonants": "k t str sh r l v n", "vowels": "a e i o ei",
                       "syllables": "CV CVC"}}


def test_every_idea_has_one_word_and_no_two_share_one():
    for key in ("vahlen", "shen", "motu", "khorash"):
        book = pb.phrasebook(names.FAMILIES[key], key, "Ostara")
        spelled = [row["word"] for row in book["words"]]
        assert len(spelled) == len(set(spelled)), key
        assert all(len(word) >= 2 for word in spelled), key
        assert book["meaning_scope"] == "invented"
        # The same tongue gives the same phrasebook every time.
        assert pb.phrasebook(names.FAMILIES[key], key, "Ostara") == book


def test_a_word_the_dictionary_holds_is_the_tongues_own_root():
    spec = {"stems": [{"form": "vatn", "meaning": "water", "tags": ["water"]}],
            "prefixes": [], "suffixes": []}
    words = pb.words(spec, "test")
    assert words["water"] == {"word": "vatn", "root": True}
    assert not words["hello"]["root"]


def test_a_sounds_tongue_spells_its_phrases_in_its_own_letters():
    spec = tg.build_family(tg.normalise_tongue(STRAKISH))
    sounds = spec["sounds"]
    letters = set("".join(sounds["consonants"] + sounds["vowels"]))
    for row in pb.phrasebook(spec, "tongue:strakish")["words"]:
        if not row["root"]:
            assert set(row["word"]) <= letters, row
            assert ts.word_ok(row["word"], sounds), row


def test_phrases_name_a_place_only_when_given_one():
    without = [row["english"] for row in pb.phrasebook(names.FAMILIES["vahlen"], "vahlen")["phrases"]]
    assert not any("{place}" in text or "Welcome" in text for text in without)
    with_place = pb.phrasebook(names.FAMILIES["vahlen"], "vahlen", "Ostara")["phrases"]
    welcome = next(row for row in with_place if row["english"].startswith("Welcome"))
    assert welcome["english"] == "Welcome to Ostara." and welcome["phrase"].endswith(" Ostara.")
    lines = pb.markdown(names.FAMILIES["vahlen"], "vahlen", "Vahlen", "Ostara")
    assert lines[0] == "### Phrases in Vahlen" and any("| Hello. |" in line for line in lines)
