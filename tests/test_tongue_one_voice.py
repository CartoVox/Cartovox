"""One voice: a blended tongue sounds like one language (world/tongues.py).

A worldbuilder blended Old Norse with a little Japanese and got Fjordamachi
beside Kitahara and Holmevang: a word from each language, side by side. With
one voice the lesser flavours lend their roots and meanings, and the leading
flavour says them its own way, as a language takes in loanwords.
"""
from __future__ import annotations

from world import lexicon
from world.borrowing import adapt, profile, tokens
from world.tongues import _flavour_spec, build_family, normalise_tongue, preview


def _tongue(**extra):
    return {"name": "Kaldic", "flavours": {"japanese": 3, "norse": 1}, **extra}


def test_one_voice_is_kept_only_when_asked_for():
    assert normalise_tongue(_tongue(one_voice=True))["one_voice"] is True
    assert "one_voice" not in normalise_tongue(_tongue())
    assert "one_voice" not in normalise_tongue(_tongue(one_voice="yes"))


def test_a_saved_tongue_without_it_keeps_every_word():
    assert build_family(_tongue()) == build_family(_tongue(one_voice=False))


def test_every_lent_root_is_said_the_leading_flavours_way():
    spec = build_family(_tongue(one_voice=True))
    voice = profile(_flavour_spec("japanese"))
    native = {m["form"] for bank in ("prefixes", "stems", "suffixes") for m in _flavour_spec("japanese")[bank]}
    lent = [m for bank in ("prefixes", "stems", "suffixes") for m in spec[bank] if m["form"] not in native]
    assert lent, "a quarter of the roots come from Norse"
    borrowed = [m for m in lent if m.get("borrowed")]
    assert len(borrowed) >= len(lent) // 2
    for root in borrowed:
        assert root["borrowed"]["from"] == "Old Norse"
        assert root["form"] == adapt(root["borrowed"]["form"], voice).lower()
        # Japanese letters only, and every consonant but a final n has a vowel after it.
        parts = tokens(root["form"], voice["units"])
        assert set(parts) <= voice["consonants"] | voice["vowels"], root
        assert parts[-1] in voice["vowels"] or parts[-1] in voice["finals"], root
    # Its customs are the leading flavour's.
    assert spec["open_syllable"] is True and spec["max_cluster"] == 1
    assert "Said in one voice" in spec["blurb"]


def test_the_meanings_travel_with_the_lent_roots():
    plain = build_family(_tongue())
    voiced = build_family(_tongue(one_voice=True))
    for bank in ("prefixes", "stems", "suffixes"):
        before = {m["form"]: m["meaning"] for m in plain[bank]}
        for root in voiced[bank]:
            if root.get("borrowed"):
                assert before[root["borrowed"]["form"]] == root["meaning"]


def test_the_authors_own_words_stay_as_typed():
    spec = build_family(_tongue(one_voice=True, samples=["Fjordheim"]))
    assert "fjordheim" in {m["form"] for m in spec["stems"]}


def test_the_preview_names_come_out_in_one_voice():
    names = [row["name"] for row in preview(_tongue(one_voice=True), seed=3, count=24)["names"]]
    assert not any(cluster in name.lower() for name in names for cluster in ("fj", "rd", "lm", "kj", "stad"))


def test_the_lexicon_says_where_a_lent_root_came_from():
    spec = build_family(_tongue(one_voice=True))
    rows = lexicon._dictionary(spec, {})
    lent = [row for row in rows.values() if row.get("borrowed")]
    assert lent and lent[0]["borrowed"]["from"] == "Old Norse"
