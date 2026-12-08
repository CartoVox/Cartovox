"""The author's own deposits laid over the placed ones (world/deposit_edits.py).

A tester asked "Is it possible to manually add resources or change them?".
These tests build the synthetic three-province world of tests/test_deposits.py
and check that an edit, a move, a removal and an added deposit reach every
reader of the deposits, survive a rebuild that moves the deposit a little, are
reported when the deposit is gone, refuse a stale write, and leave the
deposits exactly as placed when there are none.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from test_deposits import _world
from world import deposit_edits, deposits


def _fresh(world: Path) -> dict:
    deposits._MEMORY.clear()
    return deposits.world_deposits(str(world))


def _target(record: dict) -> dict:
    return {key: record[key] for key in ("id", "mineral", "lat", "lon")}


def _change(world: Path, **body) -> dict:
    body.setdefault("revision", deposit_edits.read(str(world))["revision"])
    return deposit_edits.change(str(world), body)


def _land_point(world: Path, near: dict) -> tuple:
    """A land cell centre a few cells from ``near``."""
    with np.load(world / "world_data.npz") as data:
        land = data["land"]
    rows, cols = land.shape
    r, c = near["row"], (near["col"] + 3) % cols
    while not land[r, c]:
        c = (c - 1) % cols
    return 90.0 - (r + 0.5) * 180.0 / rows, -180.0 + (c + 0.5) * 360.0 / cols


def test_no_edits_leave_the_deposits_as_placed(tmp_path):
    world = _world(tmp_path)
    before = json.dumps(deposits.build(str(world)), sort_keys=True)
    # An edit made and undone leaves a file, and still the same deposits.
    record = _fresh(world)["deposits"][0]
    undo = _change(world, action="edit", target=_target(record), changes={"name": "Kept"})["undo"]
    _change(world, **undo)
    after = deposits.build(str(world))
    assert {key: value for key, value in after.items()
            if key not in ("edits_revision", "kinds", "removed", "unmatched", "mineral_changed")} == json.loads(before)
    assert not after["removed"] and not after["unmatched"]


def test_an_edit_renames_regrades_and_hides_a_placed_deposit(tmp_path):
    world = _world(tmp_path)
    record = next(row for row in _fresh(world)["deposits"] if not row["worked"])
    others = {row["id"]: row for row in _fresh(world)["deposits"] if row["id"] != record["id"]}
    _change(world, action="edit", target=_target(record), changes={
        "name": "The Hollow Seam", "grade": "legendary", "size": "vast", "status": "worked",
        "secret": True, "notes": "Only the abbot knows."})
    result = _fresh(world)
    edited = next(row for row in result["deposits"] if row["id"] == record["id"])
    assert edited["name"] == edited["label"] == "The Hollow Seam"
    assert (edited["grade"], edited["size"], edited["worked"], edited["status"]) == (
        "legendary", "vast", True, "worked")
    assert edited["secret"] and edited["notes"] == "Only the abbot knows." and edited["edited"]
    # Every other deposit is as it was, names and all.
    for row in result["deposits"]:
        if row["id"] != record["id"]:
            assert row == others[row["id"]]
    feature = next(f for f in deposits.geojson_features(str(world)) if f["properties"]["id"] == record["id"])
    assert feature["properties"]["secret"] is True


def test_known_and_another_kind(tmp_path):
    world = _world(tmp_path)
    record = next(row for row in _fresh(world)["deposits"] if row["worked"])
    _change(world, action="edit", target=_target(record), changes={"status": "known", "mineral": "gold"})
    edited = next(row for row in _fresh(world)["deposits"] if row["id"] == record["id"])
    assert edited["status"] == "known" and not edited["worked"] and edited["name"] is None
    assert edited["mineral"] == "gold" and edited["label"] == "Unworked gold"
    assert deposits.select(_fresh(world), status="known") == [edited]


def test_move_follows_the_land_and_sea_rule(tmp_path):
    world = _world(tmp_path)
    record = next(row for row in _fresh(world)["deposits"] if not row.get("offshore"))
    lat, lon = _land_point(world, record)
    _change(world, action="move", target=_target(record), changes={"lat": lat, "lon": lon})
    moved = next(row for row in _fresh(world)["deposits"] if row["id"] == record["id"])
    assert (moved["lat"], moved["lon"]) == (round(lat, 4), round(lon, 4))
    assert moved["col"] != record["col"]
    with pytest.raises(ValueError, match="lies on land"):
        _change(world, action="move", id=moved["edit_id"], changes={"lat": 80.0, "lon": 0.0})


def test_the_ground_at_a_point_is_read_by_the_rule_an_added_deposit_meets(tmp_path):
    """The editor refuses a spot in the open ocean as it is clicked: the
    ground it reads is the one an added deposit is held to."""
    world = _world(tmp_path)
    record = next(row for row in _fresh(world)["deposits"] if not row.get("offshore"))
    lat, lon = _land_point(world, record)
    assert deposit_edits.ground_at(str(world), lat, lon) == "land"
    sea = deposit_edits.ground_at(str(world), 80.0, 0.0)
    assert sea in ("shelf", "ocean")
    if sea == "ocean":
        with pytest.raises(ValueError, match="open ocean"):
            _change(world, action="add", deposit={"mineral": "petroleum", "lat": 80.0, "lon": 0.0})


def test_remove_lists_it_and_restore_brings_it_back(tmp_path):
    world = _world(tmp_path)
    record = _fresh(world)["deposits"][0]
    saved = _change(world, action="remove", target=_target(record))
    result = _fresh(world)
    assert record["id"] not in {row["id"] for row in result["deposits"]}
    assert [row["id"] for row in result["removed"]] == [record["id"]]
    _change(world, action="restore", id=saved["id"])
    assert record["id"] in {row["id"] for row in _fresh(world)["deposits"]}
    assert deposit_edits.read(str(world))["edits"] == []


def test_an_added_deposit_of_an_own_kind_sells_in_its_town(tmp_path):
    from world import goods, markets
    world = _world(tmp_path)
    kind = _change(world, action="kind", kind={"name": "Dragonglass", "group": "gems", "shape": "star",
                                               "good": "obsidian"})["kind"]
    assert kind["id"] == "custom_dragonglass"
    town = json.loads((world / "world_summary.json").read_text())["cradles"][0]
    added = _change(world, action="add", deposit={"mineral": kind["id"], "lat": town["lat"],
                                                  "lon": town["lon"] + 0.5, "status": "worked"})
    result = _fresh(world)
    row = next(row for row in result["deposits"] if row["id"] == added["id"])
    assert row["origin"] == "author" and row["worked"] and row["name"]
    assert row["mineral_name"] == "Dragonglass" and row["group"] == "gems" and row["shape"] == "star"
    assert any(spec["id"] == kind["id"] and spec["total"] == 1 for spec in result["minerals"])
    # The markets read it as obsidian at the capital.
    goods._MINERALS.clear()
    held = goods._minerals(str(world))["C1"]
    made, why = markets.goods_at({"biome": "Temperate grassland", "kind": "river valley"},
                                 {"minerals": held})
    assert "obsidian" in made and why["obsidian"]["deposit"]["mineral_name"] == "Dragonglass"
    # A kind still in use cannot be dropped.
    with pytest.raises(ValueError):
        _change(world, action="kind", id=kind["id"], kind=None)


def test_a_worked_silver_deposit_puts_silver_in_the_town_market(tmp_path):
    from world import goods, markets
    world = _world(tmp_path)
    town = json.loads((world / "world_summary.json").read_text())["secondary_centres"][0]
    place = {"biome": "Temperate grassland", "kind": "river valley"}
    goods._MINERALS.clear()
    before, _ = markets.goods_at(place, {"minerals": (goods._minerals(str(world)) or {}).get("s1", [])})
    assert "silver" not in before
    _change(world, action="add", deposit={"mineral": "silver", "lat": town["lat"], "lon": town["lon"],
                                          "status": "worked", "grade": "rich"})
    goods._MINERALS.clear()
    after, why = markets.goods_at(place, {"minerals": goods._minerals(str(world))["s1"]})
    assert "silver" in after and why["silver"]["deposit"]["grade"] == "rich"


def test_an_edit_follows_its_deposit_through_a_rebuild_and_is_reported_when_gone(tmp_path):
    world = _world(tmp_path)
    record = _fresh(world)["deposits"][0]
    _change(world, action="edit", target=_target(record), changes={"name": "Old Faithful"})
    # The rebuilt rock put the deposit half a cell away, under another id.
    doc = deposit_edits.read(str(world))
    doc["edits"][0]["target"].update(id="moved-99", lat=record["lat"] + 0.6)
    (world / deposit_edits.FILE).write_text(json.dumps(doc))
    kept = next(row for row in _fresh(world)["deposits"] if row.get("name") == "Old Faithful")
    assert kept["id"] == record["id"]
    # A rebuild that took it away entirely: the edit is reported and kept.
    doc["edits"][0]["target"].update(lat=-record["lat"] if abs(record["lat"]) > 10 else 60.0,
                                      lon=((record["lon"] + 120) % 360) - 180)
    (world / deposit_edits.FILE).write_text(json.dumps(doc))
    result = _fresh(world)
    assert not any(row.get("name") == "Old Faithful" for row in result["deposits"])
    assert [(row["edit_id"], row["reason"]) for row in result["unmatched"]] == [(doc["edits"][0]["id"], "gone")]
    assert deposit_edits.read(str(world))["edits"]
    # Kept as the author's own, it stands where it was.
    _change(world, action="adopt", id=doc["edits"][0]["id"])
    adopted = next(row for row in _fresh(world)["deposits"] if row.get("name") == "Old Faithful")
    assert adopted["origin"] == "author" and not _fresh(world)["unmatched"]


def test_an_edit_keeps_to_its_place_when_the_rock_there_changes_mineral(tmp_path):
    world = _world(tmp_path)
    placed = _fresh(world)["deposits"]
    record = placed[0]
    _change(world, action="edit", target=_target(record), changes={"name": "Old Faithful", "grade": "rich"})
    # The rebuilt rock holds the deposit's place as another mineral: the
    # saved target says one no deposit within reach is.
    reach = deposit_edits.match_radius_km(6100.0, _fresh(world)["shape"][0])
    near = {row["mineral"] for row in placed if deposits.great_circle_km(
        record["lat"], record["lon"], row["lat"], row["lon"], 6100.0) <= reach}
    other = next(mineral for mineral in deposits.MINERAL_IDS if mineral not in near)
    doc = deposit_edits.read(str(world))
    doc["edits"][0]["target"].update(id="was-99", mineral=other)
    (world / deposit_edits.FILE).write_text(json.dumps(doc))
    result = _fresh(world)
    kept = next(row for row in result["deposits"] if row.get("name") == "Old Faithful")
    assert kept["id"] == record["id"] and kept["mineral"] == record["mineral"] and kept["grade"] == "rich"
    assert kept["mineral_changed"] == {"from": other, "to": record["mineral"]}
    assert [(row["edit_id"], row["from"], row["to"]) for row in result["mineral_changed"]] == [
        (doc["edits"][0]["id"], other, record["mineral"])]
    assert not result["unmatched"]
    assert deposits.route_payload(str(world))["edits"]["mineral_changed"]
    # Kept as it is now: the edit names the deposit as the rock has it.
    row = result["mineral_changed"][0]
    _change(world, action="follow", id=row["edit_id"], target={
        "id": row["deposit_id"], "mineral": row["to"], "lat": row["lat"], "lon": row["lon"]})
    again = _fresh(world)
    assert not again["mineral_changed"]
    assert next(item for item in again["deposits"] if item["id"] == record["id"])["name"] == "Old Faithful"


def test_the_rebuild_report_lists_the_edits_that_lost_their_deposit(tmp_path):
    from types import SimpleNamespace
    from world.override import _report_deposit_edits
    world = _world(tmp_path)
    lines = []
    ctx = SimpleNamespace(out_dir=str(world), step=lines.append)
    _report_deposit_edits(ctx)
    assert lines == []
    record = _fresh(world)["deposits"][0]
    _change(world, action="edit", target=_target(record), changes={"name": "Old Faithful"})
    deposits._MEMORY.clear()
    _report_deposit_edits(ctx)
    assert lines == []
    # The rebuilt rock took it away: the report names it, as the panel lists it.
    doc = deposit_edits.read(str(world))
    doc["edits"][0]["target"].update(lat=-record["lat"] if abs(record["lat"]) > 10 else 60.0,
                                      lon=((record["lon"] + 120) % 360) - 180)
    (world / deposit_edits.FILE).write_text(json.dumps(doc))
    deposits._MEMORY.clear()
    _report_deposit_edits(ctx)
    assert len(lines) == 1 and "1 deposit edit(s) lost their deposit" in lines[0] and "Old Faithful" in lines[0]
    (world / deposit_edits.FILE).write_text("{")
    deposits._MEMORY.clear()
    _report_deposit_edits(ctx)
    assert deposit_edits.UNREADABLE_NOTE in lines[-1]


def test_a_stale_revision_is_refused_and_nothing_written(tmp_path):
    world = _world(tmp_path)
    record = _fresh(world)["deposits"][0]
    _change(world, action="edit", target=_target(record), changes={"name": "First"})
    held = (world / deposit_edits.FILE).read_bytes()
    with pytest.raises(deposit_edits.DepositEditConflict):
        deposit_edits.change(str(world), {"revision": 0, "action": "edit", "target": _target(record),
                                          "changes": {"name": "Second"}})
    assert (world / deposit_edits.FILE).read_bytes() == held


def test_undo_puts_back_the_record_as_it_was(tmp_path):
    world = _world(tmp_path)
    record = _fresh(world)["deposits"][0]
    first = _change(world, action="edit", target=_target(record), changes={"name": "One"})
    second = _change(world, action="edit", id=first["id"], changes={"grade": "poor"})
    _change(world, **second["undo"])
    assert deposit_edits.read(str(world))["edits"] == [first["record"]]
    _change(world, **first["undo"])
    assert deposit_edits.read(str(world))["edits"] == []


def test_the_fingerprint_changes_with_the_edits(tmp_path):
    world = _world(tmp_path)
    record = _fresh(world)["deposits"][0]
    key = deposits.fingerprint(str(world))
    _change(world, action="edit", target=_target(record), changes={"name": "Fresh"})
    assert deposits.fingerprint(str(world)) != key
    from world.goods import ground_key
    held = ground_key(str(world))
    _change(world, action="edit", target=_target(record), changes={"name": "Fresher"})
    assert ground_key(str(world)) != held


def test_an_unreadable_file_is_refused(tmp_path):
    from world.manifest import UnreadableProjectFile
    world = _world(tmp_path)
    (world / deposit_edits.FILE).write_text("{")
    with pytest.raises(UnreadableProjectFile):
        deposit_edits.change(str(world), {"revision": 0, "action": "put", "id": "x", "record": None})
    assert (world / deposit_edits.FILE).read_text() == "{"


def test_every_reader_passes_over_an_unreadable_file_and_says_so(tmp_path):
    from studio_routes.world_actions import post_deposits
    from world import goods, kml_export
    world = _world(tmp_path)
    placed = deposits.build(str(world))
    (world / deposit_edits.FILE).write_text("{")
    deposits._MEMORY.clear()
    result = deposits.world_deposits(str(world), write_cache=False)
    # The deposits stand as placed, and the reason is kept.
    assert result["deposits"] == placed["deposits"] and result["edits_unreadable"]
    payload = deposits.route_payload(str(world))
    assert payload["edits"]["unreadable"] and payload["edits"]["goods"] == []
    assert deposits.geojson_features(str(world))
    assert deposit_edits.own_goods(str(world)) == []
    # The markets read the placed deposits and name what they passed over.
    goods._MINERALS.clear()
    summary = json.loads((world / "world_summary.json").read_text())
    places = {f"C{k}": row for k, row in enumerate(summary["cradles"], 1)}
    reading = goods.read(str(world), places)
    assert deposit_edits.UNREADABLE_NOTE in reading["evidence"]["missing"]
    # The exports and the lore overlay's mines read them too.
    assert kml_export._deposit_model(str(world))["deposits"] == placed["deposits"]
    from world import route_sites
    assert len(route_sites._mines(str(world))) == sum(1 for row in placed["deposits"] if row["worked"])
    # A save is still refused, and the file kept for the author to mend.
    response = post_deposits("synthetic", str(world), {"revision": 0, "action": "put", "id": "x",
                                                        "record": None}, {})
    assert response.status >= 400 and (world / deposit_edits.FILE).read_text() == "{"


def test_a_hidden_mine_stays_out_of_a_player_view(tmp_path, monkeypatch):
    from world import player_handout
    feature = {"id": "site_mine_tin-01", "category": "mines", "secret": True, "lat": 0, "lon": 0}
    campaign = {"visible_lore_categories": ["mines"], "revealed_feature_ids": []}
    assert not player_handout.visible(feature, campaign)
    assert player_handout.visible({**feature, "secret": False}, campaign)
    assert player_handout.visible(feature, {**campaign, "revealed_feature_ids": [feature["id"]]})
    # Its market sells the silver without naming the mine.
    from world import markets
    record = {"mineral": "silver", "name": "The Abbot's Seam", "grade": "rich", "secret": True}
    made, why = markets.goods_at({"biome": "Temperate grassland"}, {"minerals": [record]})
    assert "silver" in made and "name" not in why["silver"]["deposit"]
    # The mine it is worked as is a secret of the lore overlay.
    from world import route_sites
    rows = [{"id": "silver-01", "lat": 1.0, "lon": 2.0, "name": "The Abbot's Seam", "mineral": "silver",
             "mineral_name": "Silver", "reason": "veins", "worked": True, "status": "worked", "group": "metals",
             "secret": True}]
    monkeypatch.setattr(deposits, "world_deposits", lambda *_args, **_kwargs: {"deposits": rows})
    assert route_sites._mines(str(tmp_path))[0]["secret"] is True


def test_the_route_saves_answers_409_and_reads_the_deposits_again(tmp_path):
    from studio_routes.world_actions import post_deposits
    world = _world(tmp_path)
    record = _fresh(world)["deposits"][0]
    body = {"revision": 0, "action": "edit", "target": _target(record), "changes": {"name": "Routed"}}
    response = post_deposits("synthetic", str(world), body, {})
    assert response.status == 200, response.body
    assert response.body["revision"] == 1 and response.body["undo"]["record"] is None
    assert any(row.get("name") == "Routed" for row in response.body["deposits"]["deposits"])
    assert response.body["deposits"]["edits"]["revision"] == 1
    stale = post_deposits("synthetic", str(world), body, {})
    assert stale.status == 409 and stale.body["revision"] == 1
    assert post_deposits("synthetic", str(world), {**body, "revision": 1, "changes": {"grade": "mythic"}},
                         {}).status == 400
    assert os.path.isfile(world / deposit_edits.FILE)


def test_kind_rename_keeps_ids_and_preserves_authored_site_names(tmp_path):
    world = _world(tmp_path)
    records = _fresh(world)["deposits"]
    kind = next(key for key in deposits.MINERAL_IDS if sum(row["mineral"] == key for row in records) > 1)
    tin = [row for row in records if row["mineral"] == kind]
    _change(world, action="edit", target=_target(tin[0]), changes={"name": "Old Diggings"})
    undo = _change(world, action="rename_kind", id=kind, name="Jsask")["undo"]
    result = _fresh(world)
    renamed = [row for row in result["deposits"] if row["mineral"] == kind]
    assert [row["id"] for row in renamed] == [row["id"] for row in tin]
    assert {row["mineral_name"] for row in renamed} == {"Jsask"}
    assert renamed[0]["name"] == "Old Diggings"
    assert next(row for row in result["minerals"] if row["id"] == kind)["name"] == "Jsask"
    _change(world, **undo)
    assert "kind_names" not in deposit_edits.read(str(world))


def test_bulk_edit_is_atomic_and_undo_restores_each_record(tmp_path):
    world = _world(tmp_path)
    first, second, *_ = _fresh(world)["deposits"]
    _change(world, action="edit", target=_target(first), changes={"name": "Already named", "grade": "rich"})
    before = deposit_edits.read(str(world))
    with pytest.raises(ValueError, match="Choose the deposits"):
        _change(world, action="bulk_edit", ids=[first["id"], "absent"], changes={"grade": "legendary"})
    assert deposit_edits.read(str(world)) == before
    result = _change(world, action="bulk_edit", ids=[first["id"], second["id"]],
                     changes={"grade": "legendary", "secret": True})
    assert result["document"]["revision"] == before["revision"] + 1
    assert all(row["grade"] == "legendary" and row["secret"] for row in result["document"]["edits"])
    assert result["document"]["edits"][0]["name"] == "Already named"
    _change(world, **result["undo"])
    assert deposit_edits.read(str(world))["edits"] == before["edits"]
