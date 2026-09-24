"""Names hold still through a re-simulation."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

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
    assert "C2" not in sites["cities"]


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


def test_only_an_ordinary_resimulation_asks_for_it():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    runners = (root / "world" / "job_runners.py").read_text(encoding="utf-8")
    assert runners.count("name_continuity=True") == 2
    for name in ("run_resimulate", "run_erosion_accept"):
        body = runners[runners.index(f"def {name}("):]
        body = body[:body.index("\ndef ", 1)]
        assert "name_continuity=True" in body, name
    drafts = (root / "world" / "rebuild_drafts.py").read_text(encoding="utf-8")
    assert "name_continuity" not in drafts
