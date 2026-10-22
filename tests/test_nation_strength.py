"""A nation's strength, naval reach and natural borders, and the islands off a coast.

A tester asked for "'strength' as a value of how much territory they would
control with the auto-generation, spreading from their capital, taking other
nations' 'strength' value and distance from capital into account", a
"'naval strength' to determine the nation's reach overseas", nations
"'stopping expansion' at natural borders", and noticed that generated nations
"tend to not spread to nearby islands". These pin the flood's weighting, that
the defaults grow every realm exactly as before, the islands across a strait,
and the roster that carries the parameters.
"""
import json
import struct
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import nation_brief as nb
from world.config import CONFIG
from world.settlement import (ISLAND_CROSSING_KM, Settlements, join_islands,
                              realm_flood)
from world.sphere import Grid


def share(owner, value, land=None):
    mine = owner == value
    if land is not None:
        mine &= land
        return mine.sum() / max(int(land.sum()), 1)
    return mine.sum() / owner.size


# --- the flood's weighting ---------------------------------------------------

def test_defaults_flood_exactly_as_no_parameters():
    rng = np.random.default_rng(3)
    cc = 1.0 + rng.random((30, 60)) * 5.0
    sea = np.zeros(cc.shape, bool)
    sea[:, 28:32] = True
    starts = [(15, 10), (15, 50), (5, 30)]
    weight = np.array([1.0, 1.0, 1.35])
    plain = realm_flood(cc, starts, weight)
    neutral = realm_flood(cc, starts, weight, powers=[None, None, None], sea=sea,
                          barrier=sea)
    for a, b in zip(plain, neutral):
        assert np.array_equal(a, b)


def test_strength_wins_ground_from_a_neighbour_and_more_strength_wins_more():
    cc = np.ones((20, 60))
    starts = [(10, 15), (10, 45)]
    shares = []
    for strength in (0.5, 1.0, 1.5, 2.0, 3.0):
        owner, _dist = realm_flood(cc, starts, np.array([1.0 / strength, 1.0]))
        shares.append(share(owner, 0))
    assert shares == sorted(shares) and shares[0] < 0.4 < 0.5 <= shares[2] < shares[-1]
    assert abs(shares[1] - 0.5) < 0.05


def test_naval_reach_zero_never_crosses_the_sea_and_more_reach_crosses_further():
    cc = np.ones((10, 40))
    sea = np.ones(cc.shape, bool)
    sea[:, 2:9] = sea[:, 22:38] = False        # two coasts; the map wraps
    cc[sea] = 260.0
    starts = [(5, 5), (5, 30)]
    weight = np.ones(2)
    blocked, _ = realm_flood(cc, starts, weight, powers=[(0.0, 1.0), None], sea=sea)
    assert set(np.flatnonzero((blocked == 0).any(axis=0))) == set(range(2, 9))
    reaches = []
    for naval in (0.5, 1.0, 4.0):
        owner, _ = realm_flood(cc, starts, weight, powers=[(naval, 1.0), None], sea=sea)
        reaches.append(int((owner == 0).sum()))
    assert reaches == sorted(reaches) and reaches[0] < reaches[-1]


def test_natural_borders_stop_a_nation_at_a_range():
    cc = np.ones((10, 40))
    barrier = np.zeros(cc.shape, bool)
    barrier[:, 12:14] = True
    cc[barrier] = 6.0
    starts = [(5, 5)]
    ceiling = np.array([20.0])
    easy, _ = realm_flood(cc, starts, np.ones(1), ceiling, powers=[(1.0, 0.25)], barrier=barrier)
    plain, _ = realm_flood(cc, starts, np.ones(1), ceiling)
    hard, _ = realm_flood(cc, starts, np.ones(1), ceiling, powers=[(1.0, 4.0)], barrier=barrier)
    beyond = np.s_[:, 14:26]                   # east of the range, short of the wrap
    assert (easy[beyond] == 0).sum() > (plain[beyond] == 0).sum() > (hard[beyond] == 0).sum() == 0


# --- islands across a strait -------------------------------------------------

def islands_world():
    grid = Grid(360, 180, 6371.0)              # a cell is about 111 km
    land = np.zeros((180, 360), bool)
    realm = np.full(land.shape, -1, np.int16)
    land[80:100, 100:140] = True               # the mainland, held by realm 0
    realm[80:100, 100:140] = 0
    land[89:91, 141:143] = True                # one empty cell of sea off its coast
    land[89:91, 150:152] = True                # ten cells (1,100 km) off
    land[60:70, 10:60] = True                  # a large empty landmass far away
    return grid, land, realm


def test_a_small_island_off_the_coast_joins_the_realm_across_the_strait():
    grid, land, realm = islands_world()
    joined, count = join_islands(grid, realm, land)
    assert (joined[89:91, 141:143] == 0).all()
    assert (joined[89:91, 150:152] == -1).all()
    assert (joined[60:70, 10:60] == -1).all()
    assert count == 1 and ISLAND_CROSSING_KM < 1100


def test_naval_reach_scales_the_crossing_and_zero_takes_no_island():
    grid, land, realm = islands_world()
    none, count = join_islands(grid, realm, land, {0: 0.0})
    assert count == 0 and (none == realm).all()
    far, count = join_islands(grid, realm, land, {0: 8.0})
    assert count == 2 and (far[89:91, 150:152] == 0).all()
    # A realm whose border was traced takes nothing it did not draw.
    kept, count = join_islands(grid, realm, land, exclude=[0])
    assert count == 0


# --- the realms of a toy world -----------------------------------------------

def toy_settlements(powers=None):
    shape = (40, 80)
    grid = Grid(shape[1], shape[0], 3000.0)
    land = np.zeros(shape, bool)
    land[10:30, 5:75] = True
    cfg = replace(CONFIG, build_realms=True, road_coarsen=1, wilderness_share=0.0,
                  realm_reach_km=4000.0, n_minor_realms=0, build_roads=False)
    cradles = [{"row": 20, "col": 20, "suitability": 0.6, "nation_realm_id": "west"},
               {"row": 20, "col": 60, "suitability": 0.6}]
    civ = SimpleNamespace(cradles=cradles, secondary=[], towns=[])
    hydro = SimpleNamespace(max_slope=np.zeros(shape), is_river=np.zeros(shape, bool))
    settle = Settlements(grid, cfg, np.where(land, 200.0, -3000.0), land, hydro,
                         np.zeros(shape, np.int16), civ)
    settle.realm_powers = powers or {}
    return settle, land


def test_a_stronger_roster_nation_holds_more_of_the_land():
    shares = []
    for strength in (0.5, 1.0, 2.0):
        settle, land = toy_settlements({"west": {"strength": strength, "naval_reach": 1.0,
                                                  "natural_borders": 1.0}}
                                       if strength != 1.0 else None)
        realm = settle.build_realms()
        shares.append(share(realm, 0, land))
    assert shares[0] < shares[1] < shares[2]
    settle, _land = toy_settlements({"west": {"strength": 2.0, "naval_reach": 1.0,
                                              "natural_borders": 1.0}})
    settle.build_realms()
    assert settle.realm_reach["powers"] == {"west": {"strength": 2.0, "naval_reach": 1.0,
                                                     "natural_borders": 1.0}}


# --- the roster --------------------------------------------------------------

def test_the_roster_keeps_parameters_only_off_their_defaults_and_clamps_them():
    brief = nb.normalise({"realms": [
        {"name": "Plain"},
        {"name": "Even", "strength": 1, "naval_reach": 1.0, "natural_borders": "1"},
        {"name": "Strong", "strength": 9, "naval_reach": -2, "natural_borders": "x"},
    ]})
    plain, even, strong = brief["realms"]
    assert "strength" not in plain and "strength" not in even
    assert (strong["strength"], strong["naval_reach"], strong["natural_borders"]) == (4.0, 0.0, 1.0)
    assert nb.powers_by_id(brief) == {strong["id"]: {"strength": 4.0, "naval_reach": 0.0,
                                                     "natural_borders": 1.0}}


def test_the_parameters_survive_saving_and_loading(tmp_path):
    saved = nb.save_roster(str(tmp_path), {"realms": [
        {"name": "Hale", "strength": 1.5, "naval_reach": 2.25, "natural_borders": 0.5}]})
    loaded = nb.load_roster(str(tmp_path))
    assert loaded["realms"][0]["strength"] == 1.5
    assert nb.powers_by_id(loaded) == nb.powers_by_id(saved) == {
        saved["realms"][0]["id"]: {"strength": 1.5, "naval_reach": 2.25, "natural_borders": 0.5}}


# --- the Nations panel: rows and the preview ----------------------------------

def _preview_world(tmp_path):
    from tests.test_nations import _world
    world = _world(tmp_path)
    roster = json.loads((world / "nation_brief.json").read_text())
    roster["realms"][0].pop("border")          # a roster nation that grows from its capital
    (world / "nation_brief.json").write_text(json.dumps(roster))
    return world


def test_a_roster_nation_lists_its_parameters_and_a_change_waits_for_the_rebuild(tmp_path):
    from world import nations
    world = _preview_world(tmp_path)
    west, ember, _dusk = nations.nation_rows(str(world))["nations"]
    assert not west["powers_pending"] and west["roster_id"] is None
    assert ember["powers"] == {"strength": 1.0, "naval_reach": 1.0, "natural_borders": 1.0}
    assert not ember["powers_pending"]
    roster = json.loads((world / "nation_brief.json").read_text())
    roster["realms"][0]["strength"] = 2.5
    (world / "nation_brief.json").write_text(json.dumps(roster))
    listing = nations.nation_rows(str(world))
    ember = listing["nations"][1]
    assert ember["powers"]["strength"] == 2.5 and ember["powers_pending"]
    assert ember["powers_built"]["strength"] == 1.0
    assert listing["power_ranges"]["naval_reach"] == [1.0, 0.0, 4.0]
    # Once a build grew it that way, nothing waits.
    summary = json.loads((world / "world_summary.json").read_text())
    summary["realm_reach"] = {"powers": {"realm_ember": dict(ember["powers"])}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    assert not nations.nation_rows(str(world))["nations"][1]["powers_pending"]


def test_the_preview_grows_a_stronger_nation_and_a_new_one_without_saving(tmp_path):
    from world import nation_preview
    world = _preview_world(tmp_path)
    before = {path.name: path.read_bytes() for path in world.iterdir()}
    shares = []
    for strength in (0.5, 1.0, 2.0):
        result = nation_preview.preview(str(world), {"powers": {"realm_ember": {"strength": strength}}})
        shares.append(result["summary"]["shares"].get("1", 0.0))
        assert result["realm"].shape == (18, 36) and result["summary"]["approximate"]
    assert shares[0] < shares[1] < shares[2]
    added = nation_preview.preview(str(world), {"adding": {"lat": 10.0, "lon": 40.0, "strength": 1.5}})
    assert added["summary"]["new_value"] == 3 and added["summary"]["shares"].get("3", 0) > 0
    with pytest.raises(ValueError):
        nation_preview.preview(str(world), {"adding": {"lat": "north"}})
    body = nation_preview.payload(str(world), {})
    length = struct.unpack("<I", body[4:8])[0]
    header = json.loads(body[8:8 + length])
    assert header["preview"]["new_value"] is None and (header["width"], header["height"]) == (36, 18)
    assert {path.name: path.read_bytes() for path in world.iterdir()} == before


# --- a generated nation: its powers saved on the realm -------------------------

def _generated_settlements(powers, previous_capitals=None):
    settle, land = toy_settlements()
    for cradle in settle.civ.cradles:           # both founding nations generated
        cradle.pop("nation_realm_id", None)
    settle.realm_id_powers = powers
    settle.previous_capitals = previous_capitals
    return settle, land


def test_a_generated_nation_grows_with_the_powers_saved_on_its_realm():
    shares = []
    for strength in (0.5, 1.0, 2.0):
        settle, land = _generated_settlements(
            {"C2": {"strength": strength, "naval_reach": 1.0, "natural_borders": 1.0}}
            if strength != 1.0 else {})
        realm = settle.build_realms()
        shares.append(share(realm, 1, land))
        recorded = settle.realm_reach.get("realm_powers")
        assert recorded == ({"C2": {"strength": strength, "naval_reach": 1.0,
                                    "natural_borders": 1.0}} if strength != 1.0 else None)
        assert "powers" not in settle.realm_reach
    assert shares[0] < shares[1] < shares[2]


def test_a_rebuild_finds_the_realm_by_the_capital_the_names_pair_it_with():
    strong = {"strength": 2.0, "naval_reach": 1.0, "natural_borders": 1.0}
    # The hearth now first was C2 before the rebuild: it takes C2's powers,
    # and the build records them under the number it has now.
    settle, land = _generated_settlements({"C2": strong}, previous_capitals={0: "C2", 1: "C1"})
    realm = settle.build_realms()
    assert share(realm, 0, land) > share(realm, 1, land)
    assert settle.realm_reach["realm_powers"] == {"C1": strong}
    # A hearth the names could not pair is a new realm: nothing carries.
    settle, _land = _generated_settlements({"C2": strong}, previous_capitals={0: "C1"})
    settle.build_realms()
    assert "realm_powers" not in settle.realm_reach


def test_a_roster_nation_never_takes_a_realm_record():
    settle, land = toy_settlements()
    settle.realm_id_powers = {"C1": {"strength": 4.0, "naval_reach": 1.0, "natural_borders": 1.0}}
    realm = settle.build_realms()
    plain, _land = toy_settlements()
    assert np.array_equal(realm, plain.build_realms())
    assert "realm_powers" not in settle.realm_reach


def test_the_realm_record_follows_the_realm_and_is_released_with_it(tmp_path):
    from world import name_continuity as nc
    from world.nation_brief import powers_by_realm
    from world.name_reconciliation import released_entries
    strong = {"strength": 2.0, "naval_reach": 1.0, "natural_borders": 1.0}
    weak = {"strength": 0.5, "naval_reach": 0.0, "natural_borders": 3.0}
    (tmp_path / "lore_overrides.json").write_text(json.dumps({
        "realm_powers": {"C3": strong, "C5": weak}}))
    before = {"names": {"realms": {"C3": "Ashmark", "C5": "Vell"}},
              "sites": {"cities": {"C3": [1.0, 2.0]}, "realm_seats": {"C5": [3.0, 4.0]}}}
    report = nc.carry_author_data(str(tmp_path), {"realms": {"C4": "C3"}}, before)
    saved = json.loads((tmp_path / "lore_overrides.json").read_text())
    assert powers_by_realm(saved) == {"C4": strong}
    assert "realms:C3 → C4 (Ashmark)" in report["moved"]
    [released] = report["released_entries"]
    assert (released["section"], released["feature_id"], released["entry"]) == ("realm_powers", "C5", weak)
    nc.write_released(str(tmp_path), report, {})
    [row] = released_entries(str(tmp_path))
    assert row["section"] == "realm_powers" and row["entry"] == weak and row["held_by"] is None


def test_a_generated_nation_lists_its_powers_and_saves_them_on_the_realm(tmp_path):
    from world import nations
    from world.lore_override import get_lore_overrides
    world = _preview_world(tmp_path)
    west = nations.nation_rows(str(world))["nations"][0]
    assert west["powers"] == {"strength": 1.0, "naval_reach": 1.0, "natural_borders": 1.0}
    assert not west["powers_pending"] and west["roster_id"] is None
    saved = nations.set_powers(str(world), 0, {"strength": 2.5, "natural_borders": 9})
    assert saved["powers"] == {"strength": 2.5, "naval_reach": 1.0, "natural_borders": 4.0}
    assert get_lore_overrides(str(world))["realm_powers"] == {"C1": saved["powers"]}
    # Not on the roster: the generated nation takes no founding slot.
    assert len(json.loads((world / "nation_brief.json").read_text())["realms"]) == 1
    west = nations.nation_rows(str(world))["nations"][0]
    assert west["powers"]["strength"] == 2.5 and west["powers_pending"]
    assert west["powers_built"]["strength"] == 1.0
    summary = json.loads((world / "world_summary.json").read_text())
    summary["realm_reach"] = {"realm_powers": {"C1": dict(saved["powers"])}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    assert not nations.nation_rows(str(world))["nations"][0]["powers_pending"]
    # Back at the defaults the record goes; a roster nation is set on the roster.
    nations.set_powers(str(world), 0, {"strength": 1, "naval_reach": 1, "natural_borders": 1})
    assert get_lore_overrides(str(world))["realm_powers"] == {}
    with pytest.raises(ValueError):
        nations.set_powers(str(world), 1, {"strength": 2})
    with pytest.raises(KeyError):
        nations.set_powers(str(world), 9, {"strength": 2})


def test_the_nation_powers_route_is_a_lore_edit_that_names_its_revision(tmp_path):
    from studio_routes.world_mutations import dispatch_world_mutation_route
    from world.lore_override import lore_overrides_revision, save_lore_overrides
    world = _preview_world(tmp_path)
    save_lore_overrides(str(world), {})

    def patch(body):
        return dispatch_world_mutation_route(
            "PATCH", "/api/worlds/world/nation-powers", body=body, worlds_root=str(tmp_path))

    assert patch({"value": 0, "powers": {"strength": 2}}).status == 400
    revision = lore_overrides_revision(str(world))
    saved = patch({"value": 0, "powers": {"strength": 2}, "revision": revision})
    assert saved.status == 200 and saved.body["powers"]["strength"] == 2.0
    assert saved.body["revision"] == lore_overrides_revision(str(world)) != revision
    stale = patch({"value": 0, "powers": {"strength": 3}, "revision": revision})
    assert stale.status == 409 and stale.body["conflict"]["powers"]["strength"] == 2.0


def test_the_preview_grows_a_generated_nation_with_its_sliders_and_its_saved_record(tmp_path):
    from world import nation_preview, nations
    world = _preview_world(tmp_path)
    shares = []
    for strength in (0.5, 1.0, 2.0):
        result = nation_preview.preview(str(world), {"powers": {"C1": {"strength": strength}}})
        shares.append(result["summary"]["shares"].get("0", 0.0))
    assert shares[0] < shares[1] < shares[2]
    nations.set_powers(str(world), 0, {"strength": 2.0})
    saved = nation_preview.preview(str(world), {})
    assert saved["summary"]["shares"].get("0") == shares[2]
    # The sliders' values stand over the saved record, back to the default too.
    back = nation_preview.preview(str(world), {"powers": {"C1": {"strength": 1.0}}})
    assert back["summary"]["shares"].get("0") == shares[1]
