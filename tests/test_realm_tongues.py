"""The languages a built world's nations speak (world/realm_tongues.py).

A tester: "Is there currently a means of editing which languages a country
speaks? I haven't been able to find it." These pin that a nation given a
language names its own name, capital, people and every place inside its
borders in it; that a second language holds one connected stretch of its
ground; that a world without any choice names exactly as before; that the
rebuild renames only the changed nation's places; and the Nations panel's
saved edit and its waiting state.
"""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import names as names_module
from world import realm_tongues as rt
from world.config import CONFIG
from world.name_continuity import speech_changed
from world.sphere import Grid

from tests.test_nations import _world

H, W = 36, 72


def _setting():
    grid = Grid(W, H, 6371.0)
    realm = np.full((H, W), -1, dtype=np.int16)
    realm[8:28, 6:24] = 0
    realm[8:28, 24:46] = 1
    realm[8:28, 46:66] = 2
    towns = [{"row": r, "col": c} for r in range(10, 27, 4) for c in range(8, 64, 5)]
    civ = SimpleNamespace(
        cradles=[{"row": 18, "col": 14}, {"row": 18, "col": 34}, {"row": 18, "col": 56}],
        secondary=[], towns=towns)
    settle = SimpleNamespace(realm=realm, realm_seats=[{"row": 18, "col": 14},
                                                         {"row": 18, "col": 34},
                                                         {"row": 18, "col": 56}])
    return grid, civ, settle


def _named(realm_tongues=None, seed=88):
    grid, civ, settle = _setting()
    forge = names_module.NameForge(grid, CONFIG, civ, seed, realm_tongues=realm_tongues)
    out = forge.name_world({}, SimpleNamespace(rivers=[]), settle=settle)
    return forge, out, settle


def _town_langs(out, settle, owner):
    rows = {}
    for key, record in out["etymology"]["cities"].items():
        if key.startswith("t"):
            index = int(key[1:]) - 1
            town = _setting()[1].towns[index]
            if settle.realm[town["row"], town["col"]] == owner:
                rows[key] = record["lang"]
    return rows


def _other_family(out, avoid):
    spoken = set(out["languages"].values())
    return next(key for key in names_module.family_order()
                if key not in spoken and key not in avoid)


# --- the choice itself ---------------------------------------------------

def test_a_choice_is_a_known_family_and_a_share_only_with_a_second_language():
    known = {"vahlen", "khorash"}
    assert rt.clean({"family": "vahlen"}, known) == {"family": "vahlen"}
    assert rt.clean({"family": "vahlen", "also": "khorash"}, known) == {
        "family": "vahlen", "also": "khorash", "share": "region"}
    assert rt.clean({"family": "vahlen", "also": "vahlen", "share": "half"}, known) == {"family": "vahlen"}
    assert rt.clean(None) is None and rt.clean({"family": ""}) is None
    with pytest.raises(ValueError):
        rt.clean({"family": "nonesuch"}, known)
    with pytest.raises(ValueError):
        rt.clean({"family": "vahlen", "also": "khorash", "share": "most"}, known)
    assert rt.clean_all({"C2": "vahlen", "realm_3": "vahlen", "C1": {"family": "zzz"}}, known) == {
        "C2": {"family": "vahlen"}}


# --- names ---------------------------------------------------------------

def test_no_choice_names_the_world_exactly_as_before():
    _forge, plain, _settle = _named()
    _forge, empty, _settle = _named({})
    assert json.dumps(plain, sort_keys=True, default=str) == json.dumps(empty, sort_keys=True, default=str)
    assert "realm_tongues" not in plain["language_intent"]


def test_a_nation_given_a_language_is_named_in_it_and_its_neighbours_are_not():
    _forge, before, settle = _named()
    family = _other_family(before, ())
    _forge, after, settle = _named({"C2": {"family": family}})
    assert after["languages"]["C2"] == family
    assert after["etymology"]["cities"]["C2"]["lang"] == family
    assert after["etymology"]["realms"]["C2"]["lang"] == family
    inside = _town_langs(after, settle, 1)
    assert inside and set(inside.values()) == {family}
    assert all(after["etymology"]["cities"][key].get("realm_tongue") == "C2" for key in inside)
    for owner in (0, 2):
        assert _town_langs(after, settle, owner) == _town_langs(before, settle, owner)
        assert after["languages"][f"C{owner + 1}"] == before["languages"][f"C{owner + 1}"]
    assert family in after["tongues"] and after["tongues"][family]["realm_ids"] == ["C2"]
    assert after["language_intent"]["realm_tongues"]["C2"]["family"] == family


def test_a_second_language_holds_one_stretch_of_the_nation():
    _forge, before, _settle = _named()
    first = _other_family(before, ())
    second = _other_family(before, (first,))
    _forge, after, settle = _named({"C2": {"family": first, "also": second, "share": "half"}})
    spec = after["language_intent"]["realm_tongues"]["C2"]
    assert spec["also"] == second and spec["zone"]["km"] > 0
    inside = _town_langs(after, settle, 1)
    seconds = [key for key, lang in inside.items() if lang == second]
    assert seconds and len(seconds) < len(inside)
    grid = Grid(W, H, 6371.0)
    towns = _setting()[1].towns
    for key, lang in inside.items():
        town = towns[int(key[1:]) - 1]
        assert rt.zone_family(spec, grid.lat_deg[town["row"]], grid.lon_deg[town["col"]],
                              6371.0) == lang
    # The nation itself keeps its own language.
    assert after["languages"]["C2"] == first


def test_a_second_language_spoken_next_door_takes_the_ground_nearest_it():
    _forge, before, _settle = _named()
    neighbour = before["languages"]["C3"]
    first = _other_family(before, (neighbour,))
    _forge, after, settle = _named({"C2": {"family": first, "also": neighbour, "share": "corner"}})
    zone = after["language_intent"]["realm_tongues"]["C2"]["zone"]
    # The second language starts on the border it shares with its speakers.
    assert zone["lon"] > Grid(W, H, 6371.0).lon_deg[40]


def test_a_rebuild_renames_only_places_of_a_changed_nation():
    before = {"lang": "vahlen", "realm_tongue": None}
    after = {"lang": "khorash", "realm_tongue": "C2"}
    assert speech_changed(frozenset({"C2"}), before, after)
    assert not speech_changed(frozenset({"C3"}), before, after)
    assert not speech_changed(frozenset(), before, after)
    assert not speech_changed(frozenset({"C2"}), before, {"lang": "vahlen", "realm_tongue": "C2"})
    # Taking a choice back renames what it named.
    assert speech_changed(frozenset({"C2"}), {"lang": "khorash", "realm_tongue": "C2"}, {"lang": "vahlen"})
    assert speech_changed(True, {"lang": "a"}, {"lang": "b"})
    named = {"language_intent": {"realm_tongues": {"C2": {"family": "khorash", "zone": {}}}}}
    assert rt.changed(named, {"C2": {"family": "khorash"}}) == set()
    assert rt.changed(named, {"C2": {"family": "khorash", "also": "vahlen", "share": "half"}}) == {"C2"}
    assert rt.changed(named, {}) == {"C2"}


# --- the saved edit and the Nations panel ----------------------------------

def test_set_tongue_is_a_lore_edit_that_waits_for_the_names(tmp_path):
    from world.nations import nation_rows, set_tongue, tongues_pending
    world = _world(tmp_path)
    result = set_tongue(str(world), 2, {"family": "khorash", "also": "vahlen", "share": "half"})
    assert result["key"] == "C3" and result["tongue"]["also"] == "vahlen"
    saved = json.loads((world / "lore_overrides.json").read_text())
    assert saved["realm_tongues"] == {"C3": {"family": "khorash", "also": "vahlen", "share": "half"}}
    assert tongues_pending(str(world)) == ["C3"]
    rows = {row["key"]: row for row in nation_rows(str(world))["nations"]}
    assert rows["C3"]["tongue_pending"] and rows["C3"]["tongue"]["family"] == "khorash"
    assert not rows["C1"]["tongue_pending"] and rows["C1"]["tongue"] is None
    listing = nation_rows(str(world))
    assert {"vahlen", "khorash"} <= {row["id"] for row in listing["tongues"]}
    assert [row["id"] for row in listing["tongue_shares"]] == ["corner", "region", "half"]
    # Built as chosen: nothing waits.
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["language_intent"] = {"realm_tongues": {"C3": {
        "family": "khorash", "also": "vahlen", "share": "half", "zone": {"lat": 0, "lon": 0, "km": 1}}}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    assert tongues_pending(str(world)) == []
    # Taken back, it waits again; then nothing is kept.
    set_tongue(str(world), 2, None)
    assert tongues_pending(str(world)) == ["C3"]
    assert json.loads((world / "lore_overrides.json").read_text())["realm_tongues"] == {}


def test_set_tongue_refuses_an_unknown_nation_or_language(tmp_path):
    from world.nations import set_tongue
    world = _world(tmp_path)
    with pytest.raises(KeyError):
        set_tongue(str(world), 9, {"family": "khorash"})
    with pytest.raises(ValueError):
        set_tongue(str(world), 0, {"family": "nonesuch"})


def test_the_languages_map_shows_the_second_language_where_the_names_put_it(tmp_path):
    from world.culture_maps import language_regions
    world = _world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    lat, lon = 90.0 - 8.5 * 10.0, -180.0 + 24.5 * 10.0
    summary["names"]["languages"] = {"C1": "vahlen", "C2": "qadir", "C3": "khorash"}
    summary["names"]["language_intent"] = {"realm_tongues": {"C3": {
        "family": "khorash", "also": "motu", "share": "half",
        "zone": {"lat": lat, "lon": lon, "km": 1200.0}}}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    regions = language_regions(str(world))
    index = {row["family"]: row["value"] for row in regions["categories"]}
    grid = regions["family_grid"]
    assert "motu" in index
    held = grid[4:14, 22:28]
    assert (held == index["motu"]).any() and (held == index["khorash"]).any()
    assert grid[8, 24] == index["motu"] and not (grid[4:14, 4:22] == index["motu"]).any()


def test_finer_maps_name_in_the_second_language_inside_its_stretch(tmp_path):
    from world.continent_names import ContinentNamer
    world = _world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["languages"] = {"C1": "vahlen", "C2": "qadir", "C3": "khorash"}
    summary["names"]["language_intent"] = {"realm_tongues": {"C3": {
        "family": "khorash", "also": "motu", "share": "corner",
        "zone": {"lat": 5.0, "lon": 65.0, "km": 300.0}}}}
    namer = ContinentNamer(str(world), 1, seed=5, summary=summary)
    assert namer.family_for(2) == "khorash"
    assert namer.family_for(2, (5.0, 65.0)) == "motu"
    assert namer.family_for(2, (-25.0, 65.0)) == "khorash"
    assert namer.family_for(1, (5.0, 65.0)) == "qadir"
