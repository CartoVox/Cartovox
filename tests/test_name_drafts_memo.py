"""A forge takes back the drafts the last one drew; every name it keeps is the one it always kept.

A draft reads only its language, its kind and the generator the forge seeds
from the world and the feature (world/names.py ``DraftMemo``); which draft a
place keeps is still decided against the names before it.
"""
from __future__ import annotations

from types import SimpleNamespace

from world import names
from world.config import CONFIG
from world.sphere import Grid

KINDS = ("continent", "city", "realm", "range", "river", "sea", "lake", "forest")


def _forge(memo=None):
    civ = SimpleNamespace(cradles=[{"row": 5, "col": col} for col in (0, 6, 12, 18)],
                          secondary=[], towns=[])
    forge = names.NameForge(Grid(24, 12, 6100), CONFIG, civ, 1741)
    forge.draft_memo = memo
    return forge


def _names(forge, keys):
    out = []
    for key in keys:
        # Each feature's tongue and kind are its own, wherever it comes.
        number = sum(ord(char) for char in key[1])
        lang = forge.hearth_lang[number % len(forge.hearth_lang)]
        out.append(forge._fresh(lang, key, KINDS[number % len(KINDS)]))
    return out


def test_taken_back_drafts_name_every_place_as_drafting_them_does(tmp_path):
    keys = [("feature", f"F{i}") for i in range(80)]
    fresh = _names(_forge(), keys)
    first = names.DraftMemo("identity-1")
    assert _names(_forge(first), keys) == fresh
    assert first.recalled == 0 and len(first.found) >= len(keys)
    path = tmp_path / names.DRAFT_MEMO
    first.save(str(path))

    again = names.DraftMemo.read(str(path), "identity-1")
    assert _names(_forge(again), keys) == fresh
    assert again.recalled == len(first.found)

    # A place added before the rest moves which drafts the later places
    # keep; the drafts they are chosen from are the same.
    moved = [("feature", "new")] + keys
    later = names.DraftMemo.read(str(path), "identity-1")
    assert _names(_forge(later), moved) == _names(_forge(), moved)
    assert later.recalled > 0


def test_another_identity_or_language_takes_nothing_back(tmp_path):
    keys = [("feature", f"F{i}") for i in range(10)]
    first = names.DraftMemo("identity-1")
    _names(_forge(first), keys)
    path = tmp_path / names.DRAFT_MEMO
    first.save(str(path))
    other = names.DraftMemo.read(str(path), "identity-2")
    _names(_forge(other), keys)
    assert other.recalled == 0
    assert (names.Language("khorash", 5).identity
            != names.Language("khorash", 5, loan_from="tessari").identity)
    path.write_text("[not a memo", encoding="utf-8")
    assert names.DraftMemo.read(str(path), "identity-1").held == {}
