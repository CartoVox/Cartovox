"""A registry takes back the alternatives the last one drew when every answer they rest on is the same.

A record's alternatives are drafted from its own seed and kept or turned down
against the names before it (world/naming.py ``_draw_alternatives``). After a
rebuild that renamed, added or lost a place, the saved drafts are tested only
against the names that came or went; every registry is the one drawing every
record afresh gives (world/naming.py ``AlternativesMemo``).
"""
from __future__ import annotations

import copy

from world import naming


def _named():
    return {"continents": {str(i): f"Kel{'a' * (i % 4)}thor{i}" for i in range(14)},
            "cities": {f"C{i}": f"Vor{'e' * (i % 3)}nhal{i}" for i in range(10)}
                      | {f"t{i}": f"Brin{'o' * (i % 3)}dra{i}" for i in range(30)},
            "cultures": {f"C{i}": f"The Vor{'e' * (i % 3)}nhalese" for i in range(4)},
            "languages": {f"C{i}": "khorash" for i in range(4)},
            "etymology": {}}


def _memo(saved=None):
    return naming.AlternativesMemo("identity-1", saved)


def _saved(memo):
    return {"identity": memo.identity, "order": memo.order, "entities": memo.entities}


def test_the_same_names_take_back_every_record_and_the_registry_is_the_same():
    named = _named()
    fresh = naming.build_name_registry(named, 4242)
    first = _memo()
    assert naming.build_name_registry(named, 4242, memo=first) == fresh
    assert first.recalled == 0
    again = _memo(copy.deepcopy(_saved(first)))
    assert naming.build_name_registry(named, 4242, memo=again) == fresh
    assert again.recalled == len(fresh["records"])


def test_a_renamed_added_or_lost_place_gives_the_registry_drawing_afresh_gives():
    named = _named()
    first = _memo()
    naming.build_name_registry(named, 4242, memo=first)
    saved = _saved(first)
    renamed = copy.deepcopy(named)
    renamed["continents"]["3"] = "Kelathor11"          # like a later name
    renamed["cities"]["t7"] = "Vorenhal2"              # an exact repeat
    renamed["cities"]["t40"] = "Ostmere"               # a new place
    del renamed["continents"]["9"]                     # a lost one
    for changed in (renamed, named):
        memo = _memo(copy.deepcopy(saved))
        assert (naming.build_name_registry(changed, 4242, memo=memo)
                == naming.build_name_registry(changed, 4242))
        records = len(naming.build_name_registry(changed, 4242)["records"])
        assert 0 < memo.recalled <= records


def test_another_identity_or_a_damaged_record_draws_again(tmp_path):
    named = _named()
    first = _memo()
    naming.build_name_registry(named, 4242, memo=first)
    other = naming.AlternativesMemo("identity-2", _saved(first))
    naming.build_name_registry(named, 4242, memo=other)
    assert other.recalled == 0
    damaged = _saved(first)
    for row in damaged["entities"].values():
        row["tried"] = "not a list"
    memo = _memo(damaged)
    assert naming.build_name_registry(named, 4242, memo=memo) == naming.build_name_registry(named, 4242)
    assert memo.recalled == 0
    path = tmp_path / naming.ALTERNATIVES_MEMO
    path.write_text("not json", encoding="utf-8")
    assert naming.AlternativesMemo.read(str(path), "identity-1").held == {}
