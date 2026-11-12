"""Checks find a name the book spells two ways: the rare spelling of a name
it writes far more often is reported where it stands."""

from __future__ import annotations

from world.manuscript.continuity_checks import (WorldNames, book_name_counts, lower_vocabulary,
                                                variant_issues)


def _found(texts, segment, world_names=()):
    vocabulary = lower_vocabulary(texts)
    counts, display = book_name_counts(texts, vocabulary)
    book = WorldNames([display[name] for name, uses in counts.items() if uses >= 3], vocabulary)
    world = WorldNames(world_names, vocabulary)
    return variant_issues([{"id": "open", "text": segment}], {"open": "Scene 1"}, world, book, counts)


BOOK = ["Kaelith rode north. " * 6, "Kaelith slept. Kaeleth woke at dawn and the road was grey."]


def test_the_rare_spelling_of_a_frequent_name_is_reported():
    found = _found(BOOK, BOOK[1])
    assert [(row["kind"], row["quote"], row["confidence"]) for row in found] == [("variant", "Kaeleth", "high")]
    assert "everywhere else this book writes Kaelith (7 times)" in found[0]["message"]


def test_world_names_and_even_splits_stay_quiet():
    # A world name the book uses is the world's spelling check's business.
    assert _found(BOOK, BOOK[1], world_names=["Kaeleth"]) == []
    # Two names written about as often are two characters, not a slip.
    even = ["Marten spoke. " * 3, "Martin answered. " * 3]
    assert _found(even, even[1]) == []
    # An ordinary word at a sentence's start is not a name.
    plain = ["Rivers ran. The rivers were high. " * 4, "Rives ran."]
    assert _found(plain, "Rivers were high.") == []


def test_a_possessive_comes_off_as_the_old_pattern_took_it():
    from world.manuscript.continuity_checks import _POSSESSIVE, _bare
    for word in ("Kaela's", "Kaela’s", "KAELA'S", "Kaelas", "s's", "Kaela", "Bess", "is", "'s"):
        assert _bare(word) == _POSSESSIVE.sub("", word), word


def test_claims_are_read_only_in_paragraphs_holding_their_word():
    import re
    from world.manuscript.prose_claims import _in_paragraphs
    text = "Highport, the village, slept.\nNothing here.\nThe city of Vale.\n\nVale, a town"
    form = re.compile(r"(?P<place>Highport|Vale)(?:,\s+(?:an?|the)\s+(?P<word>village|town))")
    found = [m.group(0) for m in _in_paragraphs(form, text, re.compile(r"village|town|city"))]
    assert found == [m.group(0) for m in form.finditer(text)] == ["Highport, the village", "Vale, a town"]
