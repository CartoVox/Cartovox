"""Names let go when a rebuilt copy was adopted can be found again."""

from __future__ import annotations

import json

from world.name_reconciliation import FILE, released_names


def _world(tmp_path, released, *, cities=None, locked=()):
    summary = {
        "planet": {"radius_km": 6371.0},
        "names": {"cities": cities or {"C1": "Ashford", "s1": "Brindle", "t1": "Coldwater",
                                       "t2": "Eldmere"}},
        "cradles": [{"lat": 0.0, "lon": 0.0}],
        "secondary_centres": [{"lat": 0.0, "lon": 1.0}],
        "towns": [{"lat": 0.0, "lon": 3.0}, {"lat": 0.0, "lon": 10.0}],
    }
    (tmp_path / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (tmp_path / "name_choices.json").write_text(json.dumps({"entities": {
        f"cities:{key}": {"selected": "x", "locked": True} for key in locked}}), encoding="utf-8")
    (tmp_path / FILE).write_text(json.dumps({"version": 1, "released_names": released}),
                                 encoding="utf-8")
    return tmp_path


def test_a_world_never_adopted_from_a_draft_has_none(tmp_path):
    assert released_names(str(tmp_path)) == []


def test_each_released_name_says_where_it_came_from_and_the_nearest_others(tmp_path):
    world = _world(tmp_path, [{"feature_id": "C1", "name": "Oldhaven"}], locked=("t1",))
    [row] = released_names(str(world))
    assert row["name"] == "Oldhaven"
    assert row["released_from"] == "C1" and row["released_from_name"] == "Ashford"
    assert row["held_by"] is None
    assert [place["id"] for place in row["nearby"]] == ["s1", "t1", "t2"]
    assert row["nearby"][0]["km"] == 111
    assert [place["authored"] for place in row["nearby"]] == [False, True, False]


def test_a_name_given_back_reads_as_carried_whatever_its_spacing_or_case(tmp_path):
    world = _world(tmp_path, [{"feature_id": "C1", "name": "eldmere"}])
    [row] = released_names(str(world))
    assert row["held_by"] == "t2" and row["held_by_name"] == "Eldmere"
    assert row["nearby"] == []


def test_a_damaged_or_foreign_record_is_skipped_not_trusted(tmp_path):
    world = _world(tmp_path, [{"feature_id": "../x", "name": "A"},
                              {"feature_id": "C1", "name": ""}, "junk"])
    assert released_names(str(world)) == []
    (tmp_path / FILE).write_text("{not json", encoding="utf-8")
    assert released_names(str(tmp_path)) == []
