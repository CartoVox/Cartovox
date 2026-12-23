"""Names hold still through a re-simulation."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from world import name_continuity as nc
from world.config import CONFIG
from world.names import NameForge
from world.sphere import Grid


def _world(first_capital_col, *, author_name=None):
    grid = Grid(48, 24, 6100.0)
    cradles = [{"row": 8, "col": first_capital_col}, {"row": 12, "col": 20}, {"row": 16, "col": 36}]
    if author_name:
        cradles[1]["author_name"] = author_name
    civ = SimpleNamespace(cradles=cradles,
                          secondary=[{"row": 6 + i, "col": 3 * i + 1} for i in range(8)],
                          towns=[{"row": 14 + (i % 5), "col": 2 * i + 3} for i in range(20)])
    stats = {"landmasses": [{"area_km2": 5e6, "row": 10, "col": 10}, {"area_km2": 3e6, "row": 14, "col": 34},
                            {"area_km2": 1e4, "row": 3, "col": 40}],
             "mountain_ranges": [{"row": 9, "col": 12}, {"row": 15, "col": 38}],
             "lakes": [{"row": 11, "col": 22, "area_km2": 900.0}],
             "rivers": [{"row": 12, "col": 14}, {"row": 13, "col": 30}],
             "deserts": [{"row": 7, "col": 40}],
             "ocean_sites": [{"row": 2, "col": 5}, {"row": 21, "col": 30}]}
    forge = NameForge(grid, CONFIG, civ, 4040)
    named = forge.name_world(stats, SimpleNamespace(rivers=[]))
    return forge, named, nc.current_sites(grid, stats, civ, named)


def test_moving_one_capital_renames_others_and_continuity_puts_them_back():
    _, before, before_sites = _world(4)
    forge, after, after_sites = _world(26)
    cascade = copy.deepcopy(after)
    reserve, redraw = nc.forge_hands(forge)
    report = nc.carry({"names": before, "sites": before_sites}, after, after_sites,
                      redraw=redraw, reserve=reserve)
    # The cascade this exists for: towns nowhere near the capital renamed.
    assert sum(before["cities"][key] != cascade["cities"][key] for key in before["cities"] if key != "C1") >= 3
    assert cascade["continents"] != before["continents"] or cascade["ranges"] != before["ranges"]
    # Everything that stayed where it was keeps its name.
    for bucket in ("continents", "ranges", "lakes", "rivers", "deserts", "oceans"):
        assert after[bucket] == before[bucket], bucket
    assert {key: after["cities"][key] for key in after["cities"] if key != "C1"} \
        == {key: before["cities"][key] for key in before["cities"] if key != "C1"}
    assert after["realms"]["C2"] == before["realms"]["C2"] and after["cultures"]["C3"] == before["cultures"]["C3"]
    assert after["world"] == before["world"]
    # The moved capital is not carried, and nothing is named twice.
    assert report["carried"]["cities"] == len(after["cities"]) - 1
    names = [name for bucket in ("cities", "realms", "continents", "ranges", "lakes", "rivers")
             for name in after[bucket].values()]
    assert len(names) == len(set(names))
    # The lists that repeat a name agree with it.
    assert [row["name"] for row in after["ocean_sites"]] == [after["oceans"]["O1"], after["oceans"]["O2"]]
    assert [row["name"] for row in after["lake_sites"]] == [after["lakes"]["K1"]]


def test_the_same_world_rebuilt_is_unchanged_by_it():
    _, before, sites = _world(4)
    forge, again, again_sites = _world(4)
    expected = copy.deepcopy(again)
    reserve, redraw = nc.forge_hands(forge)
    report = nc.carry({"names": before, "sites": sites}, again, again_sites, redraw=redraw, reserve=reserve)
    assert again == expected and report["redrawn"] == 0
    assert again_sites == sites
    assert sites["continents"].keys() == {"L1", "L2"}          # only what was named


def test_a_settlement_is_the_same_place_whatever_its_number_now():
    before = {"names": {"cities": {"t1": "Kurahara", "t2": "Oldmoor"}},
              "sites": {"cities": {"t1": [10.0, 20.0], "t2": [11.0, 21.0]}}}
    named = {"cities": {"t1": "Fresh", "t2": "Kazesato", "t3": "Newby"}}
    sites = {"cities": {"t1": [11.0, 21.0], "t2": [10.0, 20.0], "t3": [0.0, 0.0]}}
    report = nc.carry(before, named, sites)
    assert named["cities"] == {"t1": "Oldmoor", "t2": "Kurahara", "t3": "Newby"}
    assert report["carried"] == {"cities": 2}


def test_a_realm_follows_its_capital_and_a_minor_realm_its_seat():
    before = {"names": {"cities": {"C1": "Ash", "C2": "Birch"}, "realms": {"C1": "Ashland", "C2": "Birchmark",
                                                                          "C3": "Coldhold"},
                        "cultures": {"C1": "The Ashen", "C2": "The Birchers"}},
              "sites": {"cities": {"C1": [0.0, 0.0], "C2": [5.0, 5.0]}, "realm_seats": {"C3": [9.0, 9.0]}}}
    named = {"cities": {"C1": "Elm", "C2": "Fir"}, "realms": {"C1": "Elmreach", "C2": "Firholt", "C4": "Gale"},
             "cultures": {"C1": "The Elmish", "C2": "The Firs"}}
    # C1 now stands where C2 stood; the old C1 site is empty; C4 sits at C3's seat.
    sites = {"cities": {"C1": [5.0, 5.0], "C2": [40.0, 40.0]}, "realm_seats": {"C4": [9.0, 9.0]}}
    nc.carry(before, named, sites)
    assert named["cities"] == {"C1": "Birch", "C2": "Fir"}
    assert named["realms"] == {"C1": "Birchmark", "C2": "Firholt", "C4": "Coldhold"}
    assert named["cultures"] == {"C1": "The Birchers", "C2": "The Firs"}


def test_a_culture_survives_its_capital_becoming_a_minor_seat_and_returning():
    site = [4.0, -25.0]
    before = {"names": {"cities": {"C1": "Ash"}, "realms": {"C1": "Ashland"},
                        "cultures": {"C1": "The Ashen"}, "peoples": {"C1": "the Ashen"},
                        "demonyms": {"C1": "Ashen"}},
              "sites": {"cities": {"C1": site}}}
    for city, realm, moves in (("s1", "C2", {"C1": site}), ("s1", "C3", {}), ("C1", "C1", {})):
        sites = {"cities": {city: site}, "realm_seats": {} if city == realm else {realm: site}}
        named = {"cities": {city: "New"}, "realms": {realm: "Newland"},
                 "cultures": {}, "peoples": {}, "demonyms": {}}
        result = nc.carry(before, named, sites, seat_moves=moves)
        assert named["realms"][realm] == "Ashland"
        assert named["cultures"] == {realm: "The Ashen"}
        assert named["peoples"] == {realm: "the Ashen"}
        assert named["demonyms"] == {realm: "Ashen"}
        assert result["pairs"]["cultures"] == result["pairs"]["realms"]
        before = {"names": named, "sites": sites}


def test_a_minor_seats_inherited_culture_respects_the_spoken_languages():
    site = [4, -25]
    sites = {"cities": {"s1": site}, "realm_seats": {"C2": site}}
    before = {"sites": sites, "names": {"cultures": {"C2": "The Ashen"},
              "etymology": {"realms": {"C2": {"lang": "former"}}}}}
    named = {"cultures": {}}
    nc.carry(before, named, sites, spoken={"current"})
    assert named["cultures"] == {}


def test_a_feature_carries_within_its_reach_one_to_one_nearest_first():
    before = {"names": {"lakes": {"K1": "Stillwater", "K2": "Mirror"}},
              "sites": {"lakes": {"K1": [0.0, 0.0], "K2": [0.0, 1.0]}}}
    named = {"lakes": {"K1": "A", "K2": "B", "K3": "C"}}
    # K1 sits nearest the old K2, K2 a little further from the old K1, K3 far away.
    sites = {"lakes": {"K1": [0.0, 1.1], "K2": [0.0, -0.5], "K3": [30.0, 30.0]}}
    nc.carry(before, named, sites)
    assert named["lakes"] == {"K1": "Mirror", "K2": "Stillwater", "K3": "C"}


def test_a_fresh_name_that_repeats_a_carried_one_is_redrawn():
    before = {"names": {"cities": {"t1": "Kurahara"}}, "sites": {"cities": {"t1": [1.0, 1.0]}}}
    named = {"cities": {"t1": "Other", "t2": "Kurahara"}, "etymology": {"cities": {"t2": {"name": "Kurahara"}}}}
    sites = {"cities": {"t1": [1.0, 1.0], "t2": [3.0, 3.0]}}
    reserved = []
    report = nc.carry(before, named, sites, reserve=reserved.extend,
                      redraw=lambda bucket, key: ("Tsubame", {"name": "Tsubame"}))
    assert named["cities"] == {"t1": "Kurahara", "t2": "Tsubame"}
    assert named["etymology"]["cities"]["t2"] == {"name": "Tsubame"}
    assert reserved == ["Kurahara"] and report["redrawn"] == 1
    # Without a way to redraw, the repeat is counted, never hidden.
    named = {"cities": {"t1": "Other", "t2": "Kurahara"}}
    assert nc.carry(before, named, sites)["repeated"] == 1


def test_a_place_the_author_named_is_theirs():
    forge, named, sites = _world(4, author_name="Harbour of Tides")
    assert named["cities"]["C2"] == "Harbour of Tides"
    assert "C2" in sites["cities"] and sites["authored"]["cities"] == ["C2"]
    before = {"names": {"cities": {"C2": "Old generated"}}, "sites": {"cities": {"C2": sites["cities"]["C2"]}}}
    report = nc.carry(before, named, sites)
    assert named["cities"]["C2"] == "Harbour of Tides" and "cities" not in report["carried"]


def test_a_settlement_that_moved_one_cell_is_still_itself():
    before = {"names": {"cities": {"t1": "Kurahara", "t2": "Oldmoor"}},
              "sites": {"cities": {"t1": [10.25, 20.25], "t2": [40.25, 40.25]}}}
    named = {"cities": {"t1": "Fresh", "t2": "Other"}}
    # t1 moved one cell (~55 km); what stands at t2 now is 2,000 km away.
    sites = {"cities": {"t1": [10.75, 20.25], "t2": [60.25, 60.25]}}
    nc.carry(before, named, sites, settlement_reach=111.0)
    assert named["cities"] == {"t1": "Kurahara", "t2": "Other"}
    named = {"cities": {"t1": "Fresh", "t2": "Other"}}
    nc.carry(before, named, sites)                       # the same cell only
    assert named["cities"] == {"t1": "Fresh", "t2": "Other"}


def _civ(towns, secondary=()):
    row = lambda lat, lon: {"lat": lat, "lon": lon}
    return SimpleNamespace(cradles=[row(0.25, 0.25)], secondary=[row(*point) for point in secondary],
                           towns=[row(*point) for point in towns])


def test_towns_keep_their_numbers_when_the_placement_order_changes():
    grid = Grid(360, 180, 6371.0)
    before = {"sites": {"cities": {"C1": [0.25, 0.25], "t1": [10.25, 10.25], "t2": [20.25, 20.25],
                                   "t3": [30.25, 30.25], "t4": [40.25, 40.25]}}}
    # The same four towns placed in another order; t4 shifted one cell; one new.
    civ = _civ([(30.25, 30.25), (40.75, 40.25), (10.25, 10.25), (20.25, 20.25), (50.25, 50.25)])
    report = nc.keep_places(before, civ, grid, 6371.0)
    assert [(town["lat"], town["lon"]) for town in civ.towns] == [
        (10.25, 10.25), (20.25, 20.25), (30.25, 30.25), (40.75, 40.25), (50.25, 50.25)]
    assert report["pairs"] == {"C1": "C1", "t1": "t1", "t2": "t2", "t3": "t3", "t4": "t4"}
    assert (report["kept"], report["of"]) == (5, 6)


def test_a_removed_town_moves_one_number_not_every_number_after_it():
    grid = Grid(360, 180, 6371.0)
    points = [(float(i) + 0.25, float(i) + 0.25) for i in range(1, 7)]
    before = {"sites": {"cities": {f"t{i}": [lat, lon] for i, (lat, lon) in enumerate(points, 1)}}}
    civ = _civ(points[:2] + points[3:])                  # the author removed t3
    report = nc.keep_places(before, civ, grid, 6371.0)
    ids = {f"t{i}": (town["lat"], town["lon"]) for i, town in enumerate(civ.towns, 1)}
    assert ids == {"t1": points[0], "t2": points[1], "t3": points[5], "t4": points[3], "t5": points[4]}
    assert report["kept"] == 4 and report["pairs"]["t3"] == "t6"


def test_no_previous_world_keeps_the_placement_order():
    grid = Grid(360, 180, 6371.0)
    civ = _civ([(30.25, 30.25), (10.25, 10.25)])
    order = list(civ.towns)
    assert nc.keep_places(None, civ, grid)["kept"] == 0 and civ.towns == order


def test_a_changed_story_seed_asks_for_new_names(tmp_path):
    (tmp_path / "world_names.generated.json").write_text(json.dumps({"world": "Aeth", "cities": {}}))
    nc.write_sites(str(tmp_path), {"cities": {}}, 7)
    before = nc.previous(str(tmp_path))
    assert nc.applies(before, 7) and not nc.applies(before, 8)
    assert not nc.applies(None, 7)
    assert nc.previous(str(tmp_path / "missing")) is None


def test_an_older_world_falls_back_to_its_gazetteer(tmp_path, monkeypatch):
    (tmp_path / "world_names.generated.json").write_text(json.dumps({"world": "Aeth"}))
    (tmp_path / "name_registry.json").write_text(json.dumps({"seed": 12}))
    import world.gazetteer as gazetteer
    monkeypatch.setattr(gazetteer, "build_gazetteer_index", lambda world_dir: {"entries": [
        {"id": "cities:C1", "lat": 1.0, "lon": 2.0},
        {"id": "realms:C9", "lat": 3.0, "lon": 4.0},
        {"id": "rivers:R2", "lat": 5.0, "lon": 6.0},
        {"id": "regions:G1", "lat": 7.0, "lon": 8.0}]})
    before = nc.previous(str(tmp_path))
    assert before["story_seed"] == 12
    assert before["sites"] == {"cities": {"C1": [1.0, 2.0]}, "realm_seats": {"C9": [3.0, 4.0]},
                               "rivers": {"R2": [5.0, 6.0]}}


@pytest.mark.parametrize("operation", ["resimulate", "erosion", "resolution", "version"])
def test_saved_world_rebuilds_request_name_continuity(operation, tmp_path, monkeypatch):
    import dataclasses
    from world import manager, override, world_update_job_runners as runners
    from world.jobs import GenerationCancelled
    from world.manifest import ensure_manifest

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "library"))
    monkeypatch.setattr(manager, "rebuild_index", lambda: None)
    monkeypatch.setattr(manager, "invalidate_search_index", lambda: None)
    world = tmp_path / "library" / "worlds" / "world_original"
    world.mkdir(parents=True)
    cfg = dataclasses.replace(CONFIG, width=720, height=360, seed=7,
                              out_dir=str(world))
    config = dataclasses.asdict(cfg)
    (world / "world_config.json").write_text(json.dumps(config))
    ensure_manifest(str(world), world_id=world.name, seed=7, preset="balanced",
                    name="The Original", resolved_config=cfg)
    calls = []

    def stop_at_simulation(*args, **kwargs):
        calls.append(kwargs)
        raise GenerationCancelled("Stop before the expensive simulation")

    monkeypatch.setattr(override, "resimulate_with_overrides", stop_at_simulation)
    failures = []
    handle = SimpleNamespace(
        checkpoint=SimpleNamespace(world_dir=None),
        log=lambda *a, **k: None, progress=lambda *a, **k: None,
        cancel=lambda *a, **k: None, protect=lambda *a, **k: None,
        cancelled=lambda *a, **k: None,
        fail=lambda error, *a, **k: failures.append(error))
    if operation == "resimulate":
        spec = runners.ResimulateSpec(world.name, str(world), 7, "balanced", {}, "append")
        run = runners.run_resimulate
    elif operation == "erosion":
        spec = runners.ErosionAcceptSpec(
            world.name, str(world), 7, "balanced", "Erosion", {}, config)
        run = runners.run_erosion_accept
    elif operation == "resolution":
        spec = runners.ResolutionUpgradeSpec(
            world.name, str(world), "world_full", str(world.parent / "world_full"),
            7, "balanced", "full")
        run = runners.run_resolution_upgrade
    else:
        spec = runners.VersionUpdateSpec(
            world.name, str(world), 7, "balanced", "world_kept",
            str(world.parent / "world_kept"), "The Original (previous version)")
        run = runners.run_version_update
    run(handle, spec)
    assert failures == []
    assert len(calls) == 1
    assert calls[0]["name_continuity"] is True


def _sites(**buckets):
    return {"names": {bucket: {ident: f"{ident} name" for ident in ids} for bucket, ids in buckets.items()},
            "sites": {bucket: {ident: [0.0, 0.0] for ident in ids} for bucket, ids in buckets.items()}}


def test_notes_follow_their_place_and_notes_on_a_vanished_place_are_released(tmp_path):
    (tmp_path / "name_choices.json").write_text(json.dumps({"entities": {
        "cities:t1": {"selected": "Mine"}, "cities:t2": {"selected": "Also mine"},
        "cities:t9": {"selected": "Unknown"}, "realms:C1": {"selected": "R"}}}))
    (tmp_path / "lore_overrides.json").write_text(json.dumps({
        "settlements": {"cities:t3": {"history": "Founded by…"}, "t2": {"history": "Old"}},
        "realms": {"C1": {"motto": "Hold"}, "Vale": {"motto": "By name"}},
        "renames": {"cities": {"Oldmoor": "Newmoor", "t2": "Twoford", "t3": "Port Wren"}, "lakes": {"K3": "Mere"}}}))
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": [
        {"id": "c1", "name": "The Ride", "revealed_feature_ids": ["t1", "t2", "t3", "P1", "poi_2"]}]}))
    (tmp_path / "regional_projects.json").write_text(json.dumps({"projects": [
        {"id": "r1", "title": "The March", "inherited_feature_ids": ["t3", "t5"]}]}))
    before = _sites(cities=["C1", "t1", "t2", "t3"], lakes=["K3"])
    before["names"]["cities"]["t2"] = "Kurahara"
    # t1 kept its number, t2 is now t5 (the list shrank), t3 is gone, t9 was never a place.
    pairs = {"cities": {"C1": "C1", "t1": "t1", "t5": "t2"}, "realms": {"C1": "C1"}, "lakes": {}}
    report = nc.carry_author_data(str(tmp_path), pairs, before)
    choices = json.loads((tmp_path / "name_choices.json").read_text())["entities"]
    assert set(choices) == {"cities:t1", "cities:t5", "cities:t9", "realms:C1"}
    assert choices["cities:t5"] == {"selected": "Also mine"}
    overrides = json.loads((tmp_path / "lore_overrides.json").read_text())
    assert overrides["settlements"] == {"t5": {"history": "Old"}}
    assert overrides["realms"] == {"C1": {"motto": "Hold"}, "Vale": {"motto": "By name"}}
    assert overrides["renames"] == {"cities": {"Oldmoor": "Newmoor", "t5": "Twoford"}, "lakes": {}}
    campaigns = json.loads((tmp_path / "campaigns.json").read_text())
    assert campaigns["campaigns"][0]["revealed_feature_ids"] == ["t1", "t5", "P1", "poi_2"]
    projects = json.loads((tmp_path / "regional_projects.json").read_text())
    assert projects["projects"][0]["inherited_feature_ids"] == ["t5"]
    assert report["moved"] == ["cities:t2 → t5 (Kurahara)", "cities:t2 → t5 (Kurahara)",
                               "cities:t2 → t5 (Kurahara)", "cities:t2 → t5 (Kurahara)"]
    released = {(row["bucket"], row["feature_id"], row["name"]) for row in report["released_names"]}
    assert released == {("lakes", "K3", "Mere"), ("cities", "t3", "Port Wren")}
    # What was written on a place the author named waits under their name.
    assert {row["name"] for row in report["released_entries"]} == {"Port Wren"}
    entries = {(row["section"], row["feature_id"]) for row in report["released_entries"]}
    assert entries == {("settlements", "t3"), ("campaign", "t3"), ("region", "t3")}
    assert next(row for row in report["released_entries"] if row["section"] == "settlements")["entry"] \
        == {"history": "Founded by…"}
    # The review is written after the commit; a name carried again is not listed.
    nc.write_released(str(tmp_path), report, {"lakes": {"K1": "Other"}, "cities": {}})
    review = json.loads((tmp_path / "world_name_reconciliation.json").read_text())
    assert [row["name"] for row in review["released_names"]] == ["Port Wren", "Mere"]
    assert len(review["released_entries"]) == 3
    nc.write_released(str(tmp_path), report, {"lakes": {"K1": "mere"}, "cities": {"t1": "Port Wren"}})
    review = json.loads((tmp_path / "world_name_reconciliation.json").read_text())
    assert review["released_names"] == []


def test_campaign_board_links_and_quests_follow_their_place_across_a_rebuild(tmp_path):
    from world import campaign_board
    board = campaign_board.clean({"cards": [
        {"id": "card_1", "title": "The ferry", "lane": "lane_next", "links": [
            {"kind": "place", "id": "cities:t2", "label": "Kurahara"},
            {"kind": "place", "id": "rivers:R2", "label": "The Sull"},
            {"kind": "place", "id": "cities:t3", "label": "Ashby"},
            {"kind": "realm", "id": "C4", "label": "The March"},
            {"kind": "pin", "id": "P1", "label": "The Well"},
            {"kind": "place", "id": "biomes:3", "label": "Steppe"},
            {"kind": "journey", "id": "track_1", "label": "The ride"}]},
        {"id": "card_2", "title": "Floodwater", "links": [{"kind": "place", "id": "rivers:R3", "label": "The Wend"}]}]})
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": [
        {"id": "c1", "name": "The Ride", "revealed_feature_ids": [], "board": board,
         "quests": [{"id": "q1", "title": "Find the ferryman", "feature_ids": ["t2", "cities:t3", "rivers:R2", "poi_2"]}]}]}))
    before = _sites(cities=["C1", "t2", "t3"], rivers=["R2", "R3"], powers=["P1"], realm_seats=["C4"])
    # t2 is t5 now, R2 is R1, the minor realm C4 is C3; t3 and R3 are gone.
    pairs = {"cities": {"C1": "C1", "t5": "t2"}, "rivers": {"R1": "R2"}, "powers": {"P1": "P1"},
             "realms": {"C1": "C1", "C3": "C4"}}
    report = nc.carry_author_data(str(tmp_path), pairs, before)
    campaign = json.loads((tmp_path / "campaigns.json").read_text())["campaigns"][0]
    cards = {card["id"]: card for card in campaign["board"]["cards"]}
    links = cards["card_1"]["links"]
    assert [(link["id"], link.get("released", False)) for link in links] == [
        ("cities:t5", False), ("rivers:R1", False), ("cities:t3", True), ("C3", False),
        ("P1", False), ("biomes:3", False), ("track_1", False)]
    assert cards["card_2"]["links"] == [
        {"kind": "place", "id": "rivers:R3", "label": "The Wend", "released": True}]
    assert campaign["quests"][0]["feature_ids"] == ["t5", "rivers:R1", "poi_2"]
    entries = {(row["section"], row["bucket"], row["feature_id"], row.get("owner")) for row in report["released_entries"]}
    assert entries == {("board", "cities", "t3", "The ferry"), ("board", "rivers", "R3", "Floodwater"),
                       ("quest", "cities", "t3", "Find the ferryman")}
    assert "realms:C4 → C3" in report["moved"] and "rivers:R2 → R1 (R2 name)" in report["moved"]

    # The saved board keeps the mark through a read and a save, says so in the
    # game master's copy, and the place now numbered t3 can still be linked.
    kept = campaign_board.clean(campaign["board"])
    assert kept == campaign["board"]
    first = next(card for card in kept["cards"] if card["id"] == "card_1")
    first["links"].append({"kind": "place", "id": "cities:t3", "label": "Newby"})
    assert len(next(card for card in campaign_board.clean(kept)["cards"] if card["id"] == "card_1")["links"]) == 8
    assert "- Place: Ashby (not found when the world was rebuilt)" in campaign_board.markdown(campaign)

    # A later rebuild leaves a released link alone, even when its number is a place again.
    nc.carry_author_data(str(tmp_path), {"cities": {"t9": "t3", "t5": "t5"}},
                         _sites(cities=["t3", "t5"]))
    again = json.loads((tmp_path / "campaigns.json").read_text())["campaigns"][0]
    assert next(card for card in again["board"]["cards"] if card["id"] == "card_1")["links"][2] == {
        "kind": "place", "id": "cities:t3", "label": "Ashby", "released": True}


def test_nothing_changes_when_every_place_kept_its_number(tmp_path):
    (tmp_path / "name_choices.json").write_text(json.dumps({"entities": {"cities:t1": {"selected": "Mine"}}}))
    report = nc.carry_author_data(str(tmp_path), {"cities": {"t1": "t1"}}, _sites(cities=["t1"]))
    assert report["moved"] == [] and report["released_names"] == [] and report["released_entries"] == []
    assert json.loads((tmp_path / "name_choices.json").read_text()) == {"entities": {"cities:t1": {"selected": "Mine"}}}
    assert nc.write_released(str(tmp_path), report, {}) is None
    assert not (tmp_path / "world_name_reconciliation.json").exists()


def test_a_cancelled_rebuild_puts_the_carried_files_back(tmp_path):
    from world.precommit_hold import PreCommitHold
    (tmp_path / "name_choices.json").write_text(json.dumps({"entities": {"cities:t2": {"selected": "Mine"}}}))
    hold = PreCommitHold(str(tmp_path))
    nc.carry_author_data(str(tmp_path), {"cities": {"t5": "t2"}}, _sites(cities=["t2"]), hold=hold)
    assert "cities:t5" in json.loads((tmp_path / "name_choices.json").read_text())["entities"]
    assert hold.restore() == ["name_choices.json"]
    assert json.loads((tmp_path / "name_choices.json").read_text()) == {"entities": {"cities:t2": {"selected": "Mine"}}}


def test_features_keep_their_numbers_and_readers_follow_the_order():
    from world.analysis import numbered
    grid = Grid(360, 180, 6371.0)
    lake = lambda lat, lon, area: {"centroid_lat": lat, "centroid_lon": lon, "row": int((90 - lat) * 2),
                                   "col": int((lon + 180) * 2), "area_km2": area}
    before = {"sites": {"lakes": {"K1": [10.0, 10.0], "K2": [20.0, 20.0], "K3": [30.0, 30.0]}}}
    # K2 grew past K1, K3 drained, and a new lake appeared far away.
    stats = {"lakes": [lake(20.2, 20.1, 9000.0), lake(10.0, 10.0, 8000.0), lake(-40.0, 100.0, 7000.0)]}
    report = nc.keep_features(before, stats, grid)
    assert [row["area_km2"] for row in stats["lakes"]] == [8000.0, 9000.0, 7000.0]
    assert report["pairs"]["lakes"] == {"K1": "K1", "K2": "K2"} and report["kept"] == 2 and report["of"] == 3
    assert report["order"] == {"lakes": [1, 0, 2]}
    ranked = ["biggest", "second", "third"]
    assert list(numbered(ranked, report["order"]["lakes"])) == [(1, "second"), (2, "biggest"), (3, "third")]
    assert list(numbered(ranked, report["order"]["lakes"], 2)) == [(1, "second"), (2, "biggest")]
    assert list(numbered(ranked[:1], report["order"]["lakes"])) == [(2, "biggest")]
    assert list(numbered(ranked, None, 2)) == [(1, "biggest"), (2, "second")]
    # The same measurement again asks for nothing.
    again = {"lakes": [lake(10.0, 10.0, 8000.0), lake(20.0, 20.0, 7000.0), lake(30.0, 30.0, 6000.0)]}
    assert nc.keep_features(before, again, grid)["order"] == {}
    assert nc.keep_features(None, again, grid) == {"pairs": {"lakes": {}}, "order": {}, "kept": 0, "of": 0}


def test_a_desert_that_shrank_past_the_named_ones_keeps_its_number_and_name():
    """Only the twenty largest deserts are named. One whose link cell turned
    to grass splits, falls past the twentieth and is the same desert still:
    it lost its name, and the desert that took its number got a new one."""
    from types import SimpleNamespace
    import numpy as np
    from world.analysis import label_components, numbered
    from world.biomes import BIOME_INDEX
    from worldbook import DESERTS_NAMED, measure_only
    grid = Grid(192, 96, 6371.0)
    land = np.ones((96, 192), bool)
    land[:6] = False
    grass, sand = BIOME_INDEX["temperate_grass"], BIOME_INDEX["hot_desert"]
    biome = np.full(land.shape, grass)
    # Twenty-two deserts on two rows of cells of the same area: fourteen large
    # ones, number 15 (three cells, a link and two), then seven of five cells.
    for place in range(22):
        row, col = (40, 55)[place // 11], 4 + 17 * (place % 11)
        biome[row, col:col + (8 if place < 14 else 5 if place != 14 else 6)] = sand
    row, col = 55, 4 + 17 * 3
    hyd = SimpleNamespace(rivers=[], lake_nodes=[], lake=np.zeros(land.shape, bool),
                          lake_id=np.full(land.shape, -1))
    measure = lambda: measure_only(grid, SimpleNamespace(), None, None, hyd, None,
                                   np.where(land, 100.0, -3000.0), land, biome, None)
    first = measure()
    assert len(first["deserts"]) == DESERTS_NAMED and len(first["spare"]["deserts"]) == 2
    sites = nc._measured_points(grid, first)["deserts"]
    at = lambda rows: next(i for i, item in enumerate(rows, 1)
                           if any(int(r) == row and int(c) == col for r, c in item["cells"]))
    number = at(first["deserts"])
    assert number == 15
    biome[row, col + 3] = grass
    after = measure()
    whole = after["deserts"] + after["spare"]["deserts"]
    assert at(whole) > DESERTS_NAMED              # past the named ones now
    report = nc.keep_features({"sites": {"deserts": sites}}, after, grid)
    assert at(after["deserts"]) == number
    assert report["pairs"]["deserts"][f"D{number}"] == f"D{number}"
    assert set(report["pairs"]["deserts"].values()) == set(sites)  # every named one held
    # Every reader that labels the map again finds the same desert there.
    _, components = label_components(grid, biome == sand, min_area_km2=60000.0)
    labelled = dict(numbered(components, report["order"]["deserts"]))
    assert (row, col) in {tuple(map(int, cell)) for cell in labelled[number]["cells"]}
    # What was never named is not named for having been measured, and a world
    # built fresh names its twenty largest as ever.
    assert "spare" not in after and len(after["deserts"]) == DESERTS_NAMED + 1
    fresh = measure()
    assert nc.keep_features(None, fresh, grid)["order"] == {} and len(fresh["deserts"]) == DESERTS_NAMED


def test_a_river_now_the_upper_course_of_another_is_released_not_kept_nameless():
    """A traced river that ran into a lake was named on its own (R2). The
    river leaving the lake now carries it as its upper course (world/
    river_courses): R2 keeps its place in the ranking but has no name of its
    own. Kept paired, what the author keyed to R2 would sit on a number no
    river is named under and silently vanish; it is released for review."""
    grid = Grid(360, 180, 6371.0)
    cell = lambda lat, lon: {"row": int((90 - lat) * 2), "col": int((lon + 180) * 2)}
    site = lambda lat, lon: nc._cell(grid, **cell(lat, lon))
    before = {"sites": {"rivers": {"R1": site(10.0, 10.0), "R2": site(20.0, 20.0), "R3": site(-30.0, 40.0)}},
              "names": {"rivers": {"R1": "Silverrun", "R2": "Blackwater", "R3": "Fen"}}}
    stats = {"rivers": [
        {"basin_km2": 9.0e5, **cell(10.0, 10.0)},
        {"basin_km2": 6.0e5, **cell(20.0, 20.0), "upper_course": True},
        {"basin_km2": 5.0e5, **cell(21.5, 20.5)},   # never named, 170 km from R2's site
        {"basin_km2": 4.0e5, **cell(-30.0, 40.0)}]}
    report = nc.keep_features(before, stats, grid)
    assert report["pairs"]["rivers"] == {"R1": "R1", "R3": "R3"}
    assert [row["basin_km2"] for row in stats["rivers"]] == [9.0e5, 6.0e5, 4.0e5, 5.0e5]
    fates = nc.Fates(report["pairs"], before)
    assert fates.of("rivers", "R1") == ("keep", "R1")
    assert fates.of("rivers", "R3") == ("keep", "R3")
    assert fates.of("rivers", "R2") == ("release", None)
    # Its own site spends R2: the unnamed river 170 km away does not take it.
    assert "R4" not in report["pairs"]["rivers"]


def test_minor_realms_keep_their_numbers_and_the_map_follows():
    import numpy as np
    from world.settlement import Settlements
    grid = Grid(360, 180, 6371.0)
    cell = lambda lat, lon: {"row": int((90 - lat) * 2), "col": int((lon + 180) * 2)}
    capital, first, second, third = cell(0.25, 0.25), cell(10.25, 10.25), cell(20.25, 20.25), cell(30.25, 30.25)
    # Before: C2 at `first`, C3 at `second`, C4 at `third`. Now the seats came out reversed.
    previous = {"C2": nc._cell(grid, first["row"], first["col"]),
                "C3": nc._cell(grid, second["row"], second["col"]),
                "C4": nc._cell(grid, third["row"], third["col"])}
    assert nc.seat_order([capital, third, second, first], 1, previous, grid) == [0, 3, 2, 1]
    assert nc.seat_order([capital, first, second, third], 1, previous, grid) is None
    assert nc.seat_order([capital, first], 1, None, grid) is None

    settle = Settlements.__new__(Settlements)
    settle.g, settle.previous_seats = grid, previous
    seeds = [(capital, True), (third, False), (second, False), (first, False)]
    realm = np.array([[-1, 0, 1], [2, 3, -1]], dtype=np.int16)
    absorbed = [{"seat": 3, "into": 1, "row": 0, "col": 0, "cradle": False}]
    realm, seeds, absorbed = settle._keep_seat_numbers(realm, seeds, absorbed, 1)
    assert [seat for seat, _ in seeds] == [capital, first, second, third]
    assert realm.tolist() == [[-1, 0, 3], [2, 1, -1]]
    assert (absorbed[0]["seat"], absorbed[0]["into"]) == (1, 3)


def test_a_finer_grid_measures_reach_on_the_coarser_one():
    from world.name_continuity import grid_changed, settlement_reach_km
    fine = SimpleNamespace(h=720)
    same = settlement_reach_km(fine, 6100.0)
    assert settlement_reach_km(fine, 6100.0, {"grid_rows": 720}) == same
    assert settlement_reach_km(fine, 6100.0, {"grid_rows": 360}) == pytest.approx(2 * same)
    # A coarser rebuild of a finer world does not widen it.
    assert settlement_reach_km(SimpleNamespace(h=360), 6100.0, {"grid_rows": 720}) \
        == settlement_reach_km(SimpleNamespace(h=360), 6100.0)
    assert grid_changed({"grid_rows": 360}, fine) and not grid_changed({"grid_rows": 720}, fine)
    assert not grid_changed({}, fine) and not grid_changed(None, fine)


def test_on_a_new_grid_a_capital_pairs_only_with_a_capital():
    from world.name_continuity import pair_settlements
    before = {"C1": [10.0, 10.0], "t4": [30.0, 30.0]}
    after = {"t9": [10.0, 10.2], "C2": [30.0, 30.1]}
    mixed = pair_settlements(before, after, 100.0, 6371.0)
    assert mixed == {"t9": "C1", "C2": "t4"}
    apart = pair_settlements(before, after, 100.0, 6371.0, capitals_apart=True)
    assert apart == {}
    after["C3"] = [10.0, 10.3]
    assert pair_settlements(before, after, 100.0, 6371.0, capitals_apart=True) == {"C3": "C1"}


def test_saved_sites_say_which_grid_they_were_placed_on(tmp_path):
    from world.name_continuity import previous, write_sites
    (tmp_path / "world_names.generated.json").write_text("{}", encoding="utf-8")
    write_sites(str(tmp_path), {"cities": {"C1": [1.0, 2.0]}}, 7, grid_rows=360)
    before = previous(str(tmp_path))
    assert before["grid_rows"] == 360 and before["sites"]["cities"]["C1"] == [1.0, 2.0]


def test_on_an_upgrade_a_minor_realm_seat_is_matched_on_the_coarser_grid():
    # Two minor-realm seats, each 1 degree (about 111 km) from where the
    # other realm's seat stood: further than two cells of a 720-row grid
    # (56 km), within two cells of the 180-row grid they were placed on.
    from world.name_continuity import seat_order
    grid = Grid(1440, 720, 6371.0)
    seats = [{"row": 0, "col": 0},            # the capital, which keeps its order
             {"row": 359, "col": 720},        # 0.125 N, 0.125 E
             {"row": 359, "col": 760}]        # 0.125 N, 10.125 E
    previous = {"C2": [0.125, 9.125], "C3": [0.125, 1.125]}
    assert seat_order(seats, 1, previous, grid, 6371.0) is None
    assert seat_order(seats, 1, previous, grid, 6371.0, previous_rows=180) == [0, 2, 1]


def test_a_drowned_river_past_the_largest_is_named_last_and_renames_nothing():
    grid = Grid(48, 24, 6100.0)
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 4}, {"row": 12, "col": 20}],
                          secondary=[{"row": 6 + i, "col": 3 * i + 1} for i in range(4)], towns=[])

    def name(rivers):
        stats = {"landmasses": [{"area_km2": 5e6, "row": 10, "col": 10}],
                 "mountain_ranges": [{"row": 9, "col": 12}], "rivers": rivers,
                 "deserts": [{"row": 7, "col": 40}]}
        return NameForge(grid, CONFIG, civ, 4040).name_world(stats, SimpleNamespace(rivers=[])), stats

    plain, _ = name([{"row": 12, "col": 14}, {"row": 13, "col": 30}])
    more, stats = name([{"row": 12, "col": 14}, {"row": 13, "col": 30},
                        {"row": 14, "col": 31, "unnamed": True}, {"row": 20, "col": 40, "drowned": True}])
    # The nameless river holds its number; the drowned one is named.
    assert set(more["rivers"]) == {"R1", "R2", "R4"}
    for bucket in ("world", "continents", "ranges", "deserts", "cities", "realms"):
        assert more[bucket] == plain[bucket], bucket
    assert {key: more["rivers"][key] for key in ("R1", "R2")} == plain["rivers"]
    # A rebuild pairs a river the sea drowned with where it was, never a
    # nameless one beside it.
    sites = nc.current_sites(grid, stats, civ, more)
    assert set(sites["rivers"]) == {"R1", "R2", "R4"}
    nameless = nc._measured_points(grid, stats)["rivers"]["R3"]
    assert nc.keep_features({"sites": {"rivers": {"R3": nameless}}}, copy.deepcopy(stats),
                            grid)["pairs"]["rivers"] == {}
    kept = nc.keep_features({"sites": {"rivers": {"R3": sites["rivers"]["R4"]}}}, stats, grid)
    assert kept["pairs"]["rivers"] == {"R3": "R3"}
    assert stats["rivers"][2].get("drowned") and stats["rivers"][3].get("unnamed")


def test_a_summit_keeps_its_name_while_its_range_is_the_same_range():
    before = {"names": {"peaks": {"S2": "Gulloscaer Horn", "S3": "Mount Old"},
                        "etymology": {"peaks": {"S2": {"name": "Gulloscaer Horn", "lang": "vahlen"},
                                                "S3": {"name": "Mount Old", "lang": "motu"}}}}}
    named = {"peaks": {"S1": "Burgofell", "S2": "Burgofell", "S3": "Mount New"},
             "peak_sites": [{"id": "S2", "name": "Burgofell"}, {"id": "S1", "name": "Burgofell"}],
             "etymology": {"peaks": {"S2": {"name": "Burgofell", "lang": "vahlen"}}}}
    # Range M1 is new; M2 is the range it was, under its old number; M3
    # speaks a tongue the author no longer allows.
    kept = nc.carry_peaks(before, named, {"M2": "M2", "M3": "M3"}, spoken={"vahlen"})
    assert kept == 1
    assert named["peaks"] == {"S1": "Burgofell", "S2": "Gulloscaer Horn", "S3": "Mount New"}
    assert named["etymology"]["peaks"]["S2"]["name"] == "Gulloscaer Horn"
    assert [site["name"] for site in named["peak_sites"]] == ["Gulloscaer Horn", "Burgofell"]
    # A range the rebuild renumbered takes its summit's name to its new number.
    named = {"peaks": {"S5": "Fresh"}}
    assert nc.carry_peaks(before, named, {"M5": "M2"}) == 1
    assert named["peaks"]["S5"] == "Gulloscaer Horn"


def test_a_renamed_capital_waiting_in_the_review_is_counted(tmp_path):
    """A finer rebuild leaves a renamed capital in the name review. The
    finish screen has to know that, not only that some names need a place."""
    (tmp_path / nc.RELEASED_FILE).write_text(json.dumps({
        "released_names": [
            {"bucket": "cities", "feature_id": "C1", "name": "Highcairn",
             "rename": "Highcairn", "released_by": "rebuild"},
            {"bucket": "cities", "feature_id": "t4", "name": "Port Wren",
             "rename": "Port Wren", "released_by": "rebuild"},
        ],
        "released_entries": [],
    }), encoding="utf-8")
    waiting = nc.review_waiting(str(tmp_path))
    assert waiting == {"waiting": 2, "capitals": 1}
