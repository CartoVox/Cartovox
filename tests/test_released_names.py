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


def test_a_rebuild_releases_names_of_every_kind_with_targets_of_that_kind(tmp_path, monkeypatch):
    world = _world(tmp_path, [
        {"feature_id": "t2", "name": "Oldhaven", "bucket": "cities", "released_by": "rebuild", "site": [0.0, 2.0]},
        {"feature_id": "K3", "name": "Mere", "bucket": "lakes", "released_by": "rebuild"},
        {"feature_id": "M9", "name": "The Teeth", "bucket": "ranges", "released_by": "rebuild"}])
    from world import name_reconciliation
    monkeypatch.setattr("world.gazetteer.build_gazetteer_index", lambda directory: {"entries": [
        {"id": "lakes:K1", "name": "Stillwater", "lat": 0.0, "lon": 0.0},
        {"id": "lakes:K2", "name": "Farmere", "lat": 0.0, "lon": 5.0},
        {"id": "cities:t1", "name": "Coldwater", "lat": 0.0, "lon": 3.0}]})
    rows = name_reconciliation.released_names(str(world))
    assert [(row["bucket"], row["name"]) for row in rows] == [("cities", "Oldhaven"), ("lakes", "Mere"),
                                                              ("ranges", "The Teeth")]
    # A name released by a rebuild came from a place that is gone: no "give back", only the
    # nearest of its kind, ranked from where the place stood.
    assert rows[0]["released_from_name"] == "" and rows[0]["released_by"] == "rebuild"
    assert [p["id"] for p in rows[0]["nearby"]] == ["s1", "t1", "C1"]
    assert rows[1]["released_from_name"] == "" and rows[1]["nearby"] == []
    world = _world(tmp_path, [{"feature_id": "K1", "name": "Mere", "bucket": "lakes"}])
    [row] = name_reconciliation.released_names(str(world))
    assert [p["id"] for p in row["nearby"]] == ["K2"] and row["nearby"][0]["km"] == 556
    assert row["released_from_name"] == "Stillwater"


def test_released_notes_are_listed_and_read_as_given_once_filed_again(tmp_path):
    from world import name_reconciliation
    entry = {"history": "Founded by the river folk, long before the realm."}
    (tmp_path / FILE).write_text(json.dumps({"version": 1, "released_entries": [
        {"section": "settlements", "bucket": "cities", "feature_id": "t7", "name": "Kurahara", "entry": entry},
        {"section": "campaign", "bucket": "cities", "feature_id": "t7", "name": "Kurahara", "owner": "The Ride"},
        {"section": "nonsense"}]}), encoding="utf-8")
    rows = name_reconciliation.released_entries(str(tmp_path))
    assert [(row["section"], row["index"], row["held_by"]) for row in rows] == [("settlements", 0, None), ("campaign", 1, None)]
    assert rows[0]["fields"] == ["history"] and rows[0]["words"] == 9 and rows[0]["entry"] == entry
    assert rows[1]["owner"] == "The Ride" and rows[1]["entry"] is None
    (tmp_path / "lore_overrides.json").write_text(json.dumps({"settlements": {"cities:t2": entry}}), encoding="utf-8")
    assert name_reconciliation.released_entries(str(tmp_path))[0]["held_by"] == "t2"


def test_a_released_only_review_is_not_a_lore_overlay(tmp_path):
    from world import name_reconciliation
    (tmp_path / FILE).write_text(json.dumps({"version": 1, "released_names": [{"feature_id": "t2", "name": "X"}]}),
                                 encoding="utf-8")
    baseline = {"status": "missing", "lore_names": {"cities": {"t1": "A"}}}
    lore = {"realms": [{"name": "A"}]}
    assert name_reconciliation.apply(str(tmp_path), lore, baseline) == (lore, {"cities": {"t1": "A"}})
    assert name_reconciliation.has_transfers(str(tmp_path)) is False
    (tmp_path / FILE).write_text(json.dumps({"version": 1, "restored_cities": {"t1": "A"}, "released_names": []}),
                                 encoding="utf-8")
    assert name_reconciliation.has_transfers(str(tmp_path)) is True
    import pytest
    with pytest.raises(RuntimeError):
        name_reconciliation.apply(str(tmp_path), lore, baseline)
