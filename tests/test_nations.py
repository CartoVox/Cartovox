"""The Nations panel's server half (world/nations.py): one realm colour for
every picture, every nation listed, and painted ground staged as a realm
edit that a rebuild of the peoples replays."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import nations
from world.feature_edits import apply_realm_feature_changes
from world.sphere import Grid
from world.styles import REALM_PALETTE, realm_colour, realm_colour_hex


H, W = 18, 36


def _lat(row):
    return 90.0 - (row + 0.5) * 180.0 / H


def _lon(col):
    return -180.0 + (col + 0.5) * 360.0 / W


def _world(tmp_path: Path) -> Path:
    """Three nations on one continent: two founding, one seated in a town."""
    world = tmp_path / "world"
    world.mkdir()
    land = np.zeros((H, W), dtype=bool)
    land[4:14, 4:30] = True
    realm = np.full((H, W), -1, dtype=np.int16)
    realm[4:14, 4:13] = 0
    realm[4:14, 13:22] = 1
    realm[4:14, 22:28] = 2
    np.savez_compressed(world / "world_data.npz", land=land, realm=realm,
                        elevation=np.where(land, 300.0, -3000.0))
    (world / "world.json").write_text(json.dumps({"active_revision": "r0003"}))
    (world / "world_config.json").write_text(json.dumps({
        "radius_km": 6371.0, "cradle_min_separation_km": 1400.0}))
    cradles = [{"row": 8, "col": 8, "lat": _lat(8), "lon": _lon(8)},
               {"row": 8, "col": 17, "lat": _lat(8), "lon": _lon(17),
                "nation_realm_id": "realm_ember", "nation_realm_name": "Ember"}]
    town = {"row": 9, "col": 25, "lat": _lat(9), "lon": _lon(25)}
    (world / "world_summary.json").write_text(json.dumps({
        "cradles": cradles, "secondary_centres": [], "towns": [town],
        "names": {"realms": {"C1": "Westreach", "C2": "Emberhold", "C3": "Duskmarch"},
                  "cities": {"C1": "Westhaven", "C2": "Cinderfall", "t1": "Duskford"}},
    }))
    (world / "name_sites.json").write_text(json.dumps({
        "sites": {"realm_seats": {"C3": [_lat(9), _lon(25)]}}}))
    (world / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": f"realm_{value + 1}", "name": name, "provenance": {"realm_owner_id": value}}
        for value, name in enumerate(("Westreach", "Emberhold", "Duskmarch"))]}))
    (world / "nation_brief.json").write_text(json.dumps({"realms": [
        {"id": "realm_ember", "name": "Ember", "capital": "Cinderfall",
         "colour": "#aa3311", "border": [[-40, 30], [10, 30], [10, -30], [-40, -30]]}]}))
    return world


# ---------------------------------------------------------------------------
# One colour per realm
# ---------------------------------------------------------------------------

def test_the_palette_is_unchanged_without_an_author_colour():
    for value in range(40):
        assert realm_colour(value) == REALM_PALETTE[value % len(REALM_PALETTE)]
        assert realm_colour(value, {}) == REALM_PALETTE[value % len(REALM_PALETTE)]
    assert realm_colour(3, {3: "#102030"}) == (16, 32, 48)
    assert realm_colour(4, {3: "#102030"}) == REALM_PALETTE[4]
    assert realm_colour_hex(3, {3: "not a colour"}) == "#%02x%02x%02x" % REALM_PALETTE[3]


def test_a_colour_is_hex_or_nothing():
    assert nations.clean_colour("#ABCDEF") == "#abcdef"
    assert nations.clean_colour(None) is None and nations.clean_colour("  ") is None
    for bad in ("red", "#abc", "#abcdeg", "abcdef", 12):
        with pytest.raises(ValueError):
            nations.clean_colour(bad)


def test_author_colours_come_from_the_nation_then_its_drawing(tmp_path):
    world = _world(tmp_path)
    # The roster colour follows the hearth that carries the roster realm's id.
    assert nations.author_colours(str(world)) == {1: "#aa3311"}
    (world / "lore_overrides.json").write_text(json.dumps({"realms": {
        "realm_2": {"colour": "#112233"},      # the nation's own colour wins
        "C1": {"colour": "#445566"},
        "Duskmarch": {"colour": "#778899", "motto": "Onward"},
    }}))
    assert nations.author_colours(str(world)) == {0: "#445566", 1: "#112233", 2: "#778899"}
    assert nations.author_colours("") == {}


def test_set_colour_is_a_lore_edit_and_clears_back_to_the_palette(tmp_path):
    world = _world(tmp_path)
    saved = nations.set_colour(str(world), 2, "#0A0B0C")
    assert saved["colour"] == "#0a0b0c" and saved["lore_id"] == "realm_3"
    overrides = json.loads((world / "lore_overrides.json").read_text())
    assert overrides["realms"]["realm_3"] == {"colour": "#0a0b0c"}
    cleared = nations.set_colour(str(world), 2, None)
    assert cleared["colour"] == realm_colour_hex(2) and cleared["previous"] == "#0a0b0c"
    assert "realm_3" not in json.loads((world / "lore_overrides.json").read_text())["realms"]
    with pytest.raises(ValueError):
        nations.set_colour(str(world), 2, "teal")
    with pytest.raises(KeyError):
        nations.set_colour(str(world), 9, "#000000")


def test_a_saved_lore_edit_refuses_a_colour_no_picture_can_draw(tmp_path):
    from world.lore_override import save_lore_overrides
    world = _world(tmp_path)
    with pytest.raises(ValueError):
        save_lore_overrides(str(world), {"realms": {"realm_1": {"colour": "blue"}}})
    save_lore_overrides(str(world), {"realms": {"realm_1": {"colour": "#FFAA00", "motto": "x"}}})
    saved = json.loads((world / "lore_overrides.json").read_text())
    assert saved["realms"]["realm_1"] == {"colour": "#ffaa00", "motto": "x"}


def test_the_realm_sheet_is_redrawn_only_when_a_colour_is_chosen(tmp_path):
    from world.styles import _style_source
    world = _world(tmp_path)
    (world / "nation_brief.json").unlink()
    plain = _style_source(str(world), "realms")
    assert "realm_colours" not in plain
    nations.set_colour(str(world), 0, "#123456")
    assert _style_source(str(world), "realms")["realm_colours"] == {"0": "#123456"}
    # Every other style keeps its signature, so nothing else is redrawn.
    assert "realm_colours" not in _style_source(str(world), "tolkien")


def test_the_realm_sheet_draws_the_authors_colour(tmp_path):
    from world.styles import draw_saved_derived_style
    world = _world(tmp_path)
    (world / "nation_brief.json").unlink()
    (world / "hydrology_graph.json").write_text("{}")
    (world / "world_data.npz").unlink()
    land = np.zeros((H, W), dtype=bool)
    land[4:14, 4:30] = True
    realm = np.full((H, W), -1, dtype=np.int16)
    realm[4:14, 4:13] = 0
    realm[4:14, 13:30] = 1
    np.savez_compressed(world / "world_data.npz", land=land, realm=realm,
                        elevation=np.where(land, 300.0, -3000.0),
                        is_river=np.zeros((H, W), bool), lake=np.zeros((H, W), bool))
    before = np.asarray(draw_saved_derived_style(str(world), "realms", 360))
    nations.set_colour(str(world), 1, "#00ff00")
    after = np.asarray(draw_saved_derived_style(str(world), "realms", 360))
    assert not np.array_equal(before, after)
    # Only the recoloured realm's ground moves toward green.
    assert after[90, 200, 1] > before[90, 200, 1]
    assert np.array_equal(after[90, 60], before[90, 60])


def test_the_filtered_realm_map_key_is_the_sheets_palette(tmp_path):
    from world.dynamic_map_controls import _view_categories
    world = _world(tmp_path)
    with np.load(world / "world_data.npz") as data:
        rows = _view_categories(str(world), "realms", data)
    colours = {row["key"]: row["color"] for row in rows}
    assert colours["realm_0"] == realm_colour_hex(0)
    assert colours["realm_1"] == "#aa3311"  # drawn on the roster in that colour


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------

def test_every_nation_is_listed_with_its_capital_colour_and_origin(tmp_path):
    world = _world(tmp_path)
    listing = nations.nation_rows(str(world))
    assert [row["name"] for row in listing["nations"]] == ["Westreach", "Emberhold", "Duskmarch"]
    west, ember, dusk = listing["nations"]
    assert west["capital"]["id"] == "cities:C1" and west["capital"]["name"] == "Westhaven"
    assert dusk["capital"]["id"] == "cities:t1" and dusk["capital"]["name"] == "Duskford"
    assert (west["origin"], ember["origin"], dusk["origin"]) == ("generated", "drawn", "generated")
    assert ember["colour"] == "#aa3311" and ember["colour_source"] == "drawing"
    assert west["colour"] == realm_colour_hex(0) and west["colour_source"] == "palette"
    assert ember["roster_id"] == "realm_ember" and west["founding"] and not dusk["founding"]
    assert west["feature_id"] == "settlement:realm:0:8-8"
    assert abs(sum(row["share"] for row in listing["nations"])
               + listing["wilderness"]["share"] - 1.0) < 0.01
    assert listing["waiting"] == [] and listing["capital_spacing_km"] == 1400.0


def test_a_world_saved_before_realm_seats_finds_its_capital_by_its_lore_name(tmp_path):
    """Worlds saved before name_sites.json kept realm seats name a provincial
    realm's capital only in their lore; the panel finds it by that name."""
    from world.feature_realm import realm_seat
    world = _world(tmp_path)
    (world / "name_sites.json").unlink()
    lore = json.loads((world / "world_lore.json").read_text())
    lore["realms"][2]["capital"] = "Duskford"
    (world / "world_lore.json").write_text(json.dumps(lore))
    summary = json.loads((world / "world_summary.json").read_text())
    assert realm_seat(str(world), summary, 2) == pytest.approx((_lat(9), _lon(25)))
    dusk = nations.nation_rows(str(world))["nations"][2]
    assert dusk["capital"]["id"] == "cities:t1" and dusk["capital"]["name"] == "Duskford"
    assert dusk["feature_id"] == "settlement:realm:2:9-25"
    # A lore capital that names no saved place leaves the seat unknown.
    lore["realms"][2]["capital"] = "Nowhere"
    (world / "world_lore.json").write_text(json.dumps(lore))
    assert realm_seat(str(world), summary, 2) is None
    assert nations.nation_rows(str(world))["nations"][2]["capital"]["name"] == "Nowhere"


def test_a_roster_nation_not_yet_founded_is_waiting(tmp_path):
    world = _world(tmp_path)
    roster = json.loads((world / "nation_brief.json").read_text())
    roster["realms"].append({"id": "realm_new", "name": "Ashmark", "capital": "Kiln",
                             "homeland": {"lat": 10, "lon": 20, "pinned": True}})
    (world / "nation_brief.json").write_text(json.dumps(roster))
    waiting = nations.nation_rows(str(world))["waiting"]
    assert [(row["name"], row["capital"], row["lat"]) for row in waiting] == [("Ashmark", "Kiln", 10)]


def test_the_field_is_the_realm_grid_and_the_land(tmp_path):
    world = _world(tmp_path)
    body = nations.field_payload(str(world))
    assert body[:4] == nations.FIELD_MAGIC
    length = struct.unpack("<I", body[4:8])[0]
    header = json.loads(body[8:8 + length])
    assert (header["width"], header["height"], header["active_revision"]) == (W, H, "r0003")
    start = 8 + length
    realm = np.frombuffer(body[start:start + H * W * 2], dtype="<i2").reshape(H, W)
    land = np.frombuffer(body[start + H * W * 2:], dtype=np.uint8).reshape(H, W)
    with np.load(world / "world_data.npz") as data:
        assert np.array_equal(realm, data["realm"]) and np.array_equal(land.astype(bool), data["land"])


# ---------------------------------------------------------------------------
# Painted ground
# ---------------------------------------------------------------------------

def _grid():
    return Grid(W, H, 6371.0)


def test_a_brush_paints_land_only_and_capitals_keep_their_ground():
    grid = _grid()
    land = np.zeros((H, W), dtype=bool)
    land[4:14, 4:30] = True
    realm = np.where(land, 0, -1).astype(np.int16)
    realm[:, 17:] = np.where(land[:, 17:], 1, -1)
    seats = [{"row": 8, "col": 8}, {"row": 8, "col": 17}]
    operation = {"fill": "line", "radius_km": 900,
                 "path": [{"lat": _lat(8), "lon": _lon(14)}, {"lat": _lat(8), "lon": _lon(19)}],
                 "target": "C1", "target_seat_lat": _lat(8), "target_seat_lon": _lon(8)}
    before = realm.copy()
    result = nations.apply_assignment(grid, land, realm, seats, operation)
    assert result["status"] == "applied" and result["target"] == 0 and result["cells"] > 0
    changed = realm != before
    assert land[changed].all()            # the sea is never painted
    assert realm[8, 17] == 1              # the other capital keeps its cell
    assert (realm[changed] == 0).all()
    # The same stroke again changes nothing more.
    assert nations.apply_assignment(grid, land, realm, seats, operation)["status"] == "no_change"


def test_wilderness_lasso_and_a_nation_no_longer_founded():
    grid = _grid()
    land = np.ones((H, W), dtype=bool)
    realm = np.zeros((H, W), dtype=np.int16)
    seats = [{"row": 8, "col": 8}]
    lasso = {"fill": "polygon", "target": "wilderness",
             "path": [{"lat": 40, "lon": -40}, {"lat": 40, "lon": 40},
                      {"lat": -40, "lon": 40}, {"lat": -40, "lon": -40}]}
    result = nations.apply_assignment(grid, land, realm, seats, lasso)
    assert result["status"] == "applied" and result["target"] == -1
    inside = nations.territory_mask(grid, lasso)
    inside[8, 8] = False                   # a capital is never left unruled
    assert (realm[inside] == -1).all() and realm[8, 8] == 0
    gone = {"fill": "line", "radius_km": 300, "path": [{"lat": 0, "lon": 0}],
            "target": "C9", "target_seat_lat": -60, "target_seat_lon": 150}
    assert nations.apply_assignment(grid, land, realm, seats, gone)["status"] == "unmatched"


def test_a_merge_footprint_paints_exactly_the_ground_it_holds():
    from world.terrain_footprint import encode_mask
    grid = _grid()
    land = np.ones((H, W), dtype=bool)
    realm = np.zeros((H, W), dtype=np.int16)
    realm[2:6, 3:9] = 2
    seats = [{"row": 10, "col": 20}, {}, {"row": 3, "col": 4}]
    merge = {"fill": "footprint", "footprint": encode_mask(realm == 2), "target": "C1",
             "target_seat_lat": _lat(10), "target_seat_lon": _lon(20)}
    result = nations.apply_assignment(grid, land, realm, seats, merge)
    # Everything but the merged nation's own capital, which a removal steps
    # down in the rebuild before this is replayed.
    assert result["cells"] == 4 * 6 - 1 and (realm[2:6, 3:9] == 0).sum() == 23


def test_painted_ground_is_replayed_with_the_frontier_edits_in_order():
    grid = _grid()
    land = np.zeros((H, W), dtype=bool)
    land[4:14, 4:30] = True
    realm = np.where(land, 0, -1).astype(np.int16)
    realm[:, 17:] = np.where(land[:, 17:], 1, -1)
    settle = SimpleNamespace(
        realm=realm.copy(), realm_growth_km=np.where(realm >= 0, 100.0, -1.0).astype(np.float32),
        realm_seats=[{"row": 8, "col": 8}, {"row": 8, "col": 22}],
        civ=SimpleNamespace(cradles=[], secondary=[]), find_passes=lambda: None)
    operations = [{
        "id": "edit_nations_paint1", "domain": "settlement", "feature_type": "realm",
        "action": "assign", "fill": "line", "radius_km": 700, "target": "C2",
        "target_seat_lat": _lat(8), "target_seat_lon": _lon(22),
        "path": [{"lat": _lat(8), "lon": _lon(10)}, {"lat": _lat(6), "lon": _lon(12)}]},
        {"id": "edit_nations_paint2", "domain": "settlement", "feature_type": "realm",
         "action": "assign", "fill": "line", "radius_km": 700, "target": "C9",
         "target_seat_lat": -70, "target_seat_lon": 170, "path": [{"lat": 0, "lon": 0}],
         "enabled": True}]
    reports = apply_realm_feature_changes(grid, land, settle, operations)
    assert [row["status"] for row in reports] == ["applied", "unmatched"]
    assert reports[0]["realm_id"] == 1 and reports[0]["affected_cells"] > 0
    assert (settle.realm != realm).sum() == reports[0]["affected_cells"]
    assert settle.realm[8, 8] == 0
    assert (settle.realm_growth_km[settle.realm >= 0] >= 0).all()


def test_staging_checks_the_edit_against_the_saved_world(tmp_path):
    world = _world(tmp_path)
    painted = nations.stage_operation(str(world), {
        "action": "assign", "target": 2, "fill": "line", "radius_km": 1200,
        "path": [{"lat": _lat(9), "lon": _lon(20)}], "active_revision": "r0003"})
    [operation] = painted["operations"]
    assert operation["action"] == "assign" and operation["domain"] == "settlement"
    assert operation["target"] == "C3" and operation["target_realm_id"] == 2
    assert operation["feature_changed_cells"] == painted["summary"]["changed_cells"] > 0
    merged = nations.stage_operation(str(world), {"action": "merge", "nation": 2, "into": 0})
    assert [row["action"] for row in merged["operations"]] == ["remove", "assign"]
    assert merged["operations"][1]["fill"] == "footprint"
    assert merged["summary"]["changed_cells"] == 60
    removed = nations.stage_operation(str(world), {"action": "remove", "nation": 0})
    assert removed["operations"][0]["seat_lat"] == pytest.approx(_lat(8))
    sea = nations.stage_operation(str(world), {
        "action": "assign", "target": "wilderness", "fill": "line", "radius_km": 50,
        "path": [{"lat": -80, "lon": 170}]})
    assert sea["operations"] == [] and sea["summary"]["changed_cells"] == 0
    with pytest.raises(RuntimeError):
        nations.stage_operation(str(world), {"action": "remove", "nation": 0,
                                             "active_revision": "r0002"})
    with pytest.raises(ValueError):
        nations.stage_operation(str(world), {"action": "merge", "nation": 1, "into": 1})
    with pytest.raises(KeyError):
        nations.stage_operation(str(world), {"action": "remove", "nation": 7})


def test_the_rebuild_review_measures_painted_ground_exactly(tmp_path):
    from world.local_regeneration import _mask_for_operation
    grid = _grid()
    operation = {"domain": "settlement", "feature_type": "realm", "action": "assign",
                 "feature_id": "settlement:realm-ground:1", "fill": "line", "radius_km": 600,
                 "path": [{"lat": 0, "lon": 0}, {"lat": 5, "lon": 10}]}
    mask, evidence, exact = _mask_for_operation(str(tmp_path), grid, operation)
    assert exact and evidence == "painted realm ground"
    assert np.array_equal(mask, nations.territory_mask(grid, operation))


def test_a_painted_edit_stays_out_of_the_grounds_key():
    from world.stage_checkpoint import terrain_edits
    edits = {"feature_removals": [{"domain": "settlement", "feature_type": "realm",
                                   "action": "assign", "path": [{"lat": 0, "lon": 0}]}]}
    assert terrain_edits(edits)["feature_removals"] == []


# ---------------------------------------------------------------------------
# Renames follow onto the roster
# ---------------------------------------------------------------------------

def test_renaming_a_roster_realm_renames_its_roster_entry(tmp_path):
    world = _world(tmp_path)
    assert nations.follow_rename(str(world), "realms:C2", "Ashmark") == {"id": "realm_ember", "name": "Ashmark"}
    assert nations.follow_rename(str(world), "cities:C2", "Kiln") == {"id": "realm_ember", "capital": "Kiln"}
    roster = json.loads((world / "nation_brief.json").read_text())
    assert (roster["realms"][0]["name"], roster["realms"][0]["capital"]) == ("Ashmark", "Kiln")
    # The border and colour drawn with it stay.
    assert roster["realms"][0]["colour"] == "#aa3311" and len(roster["realms"][0]["border"]) == 4
    # A generated nation, or a town, has no roster entry to follow.
    assert nations.follow_rename(str(world), "realms:C1", "Anything") is None
    assert nations.follow_rename(str(world), "cities:t1", "Anything") is None


def test_a_roster_keeps_a_colour_only_when_one_is_given():
    from world.nation_brief import normalise
    roster = normalise({"realms": [{"name": "A", "colour": "#ABCDEF"},
                                   {"name": "B", "colour": "blue"}, {"name": "C"}]})
    assert [row.get("colour") for row in roster["realms"]] == ["#abcdef", None, None]
    assert "colour" not in roster["realms"][2]


def test_a_merge_seats_no_town_on_the_ground_it_gives_away():
    """Removing a realm alone lets the self-sizing flood seat the next town
    on its ground; a merge's removal carries the ground, so none rises."""
    from world.feature_edits import apply_realm_removals
    from world.terrain_footprint import encode_mask
    grid = _grid()
    held = np.zeros((H, W), dtype=bool)
    held[2:7, 3:10] = True
    civ = SimpleNamespace(
        cradles=[{"row": 12, "col": 20}],
        secondary=[{"row": 3, "col": 4}, {"row": 14, "col": 30}],
        towns=[{"row": 5, "col": 8}, {"row": 6, "col": 9}, {"row": 15, "col": 2}],
        _mark_ports=lambda: None)
    removal = {"domain": "settlement", "feature_type": "realm", "action": "remove",
               "seat_lat": _lat(3), "seat_lon": _lon(4), "footprint": encode_mask(held)}
    [report] = apply_realm_removals(grid, civ, [removal])
    assert report["status"] == "applied" and report["merged_places"] == 2
    assert civ.secondary[0]["no_seat"] and civ.secondary[0]["realm_removed"]
    assert [bool(town.get("no_seat")) for town in civ.towns] == [True, True, False]
    assert not civ.secondary[1].get("no_seat")


def _capital_world(tmp_path):
    world = _world(tmp_path)
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    summary["secondary_centres"] = [{"row": 10, "col": 12, "lat": _lat(10), "lon": _lon(12)}]
    summary["names"]["cities"]["s1"] = "Westbank"
    path.write_text(json.dumps(summary))
    return world, summary


def _capital_simulation(world, summary):
    with np.load(world / "world_data.npz") as saved:
        realm, land = saved["realm"], saved["land"]
    civ = SimpleNamespace(cradles=summary["cradles"], secondary=summary["secondary_centres"],
                          towns=summary["towns"])
    settle = SimpleNamespace(realm=realm, realm_seats=civ.cradles + civ.towns,
                             civ=civ, find_passes=lambda: None)
    return settle, land


def test_make_capital_replays_and_can_be_undone_without_reseeding_the_nation(tmp_path):
    from world.edit_schema import normalise_overrides
    from world.travel_inputs import _place_rows

    world, summary = _capital_world(tmp_path)
    folder = str(world)
    before = nations.nation_rows(folder)["nations"][0]
    request = {"action": "make_capital", "nation": 0, "settlement": "cities:s1",
               "active_revision": "r0003"}
    with pytest.raises(ValueError, match="Choose a settlement in this nation"):
        nations.stage_operation(folder, {**request, "settlement": "cities:t1"})
    with pytest.raises(ValueError, match="already the capital"):
        nations.stage_operation(folder, {**request, "settlement": "cities:C1"})
    [edit] = nations.stage_operation(folder, request)["operations"]
    overrides = world / "overrides.json"
    overrides.write_text(json.dumps(normalise_overrides({"feature_removals": [edit]})))
    saved = json.loads(overrides.read_text())["feature_removals"]
    for operations in (saved, [{**saved[0], "enabled": False}], []):
        settle, land = _capital_simulation(world, summary)
        realm_before = settle.realm.copy()
        seats_before = settle.realm_seats.copy()
        reports = apply_realm_feature_changes(_grid(), land, settle, operations)
        np.testing.assert_array_equal(realm_before, settle.realm)
        assert settle.realm_seats == seats_before
        registry = {**summary["names"]}
        if operations and operations[0]["enabled"]:
            assert reports[0]["status"] == "applied"
            registry["capital_moves"] = settle.capital_moves
        else:
            assert reports == [] and not hasattr(settle, "capital_moves")
        output = {**summary, "names": registry}
        (world / "world_summary.json").write_text(json.dumps(output))
        after = nations.nation_rows(folder)["nations"][0]
        for key in ("key", "value", "entity_id", "name", "colour", "cells", "share"):
            assert after[key] == before[key]
        tiers = {key: tier for key, tier, _ in _place_rows(output)}
        if "capital_moves" in registry:
            assert after["capital"]["id"] == "cities:s1"
            assert tiers["s1"] == "Capital" and tiers["C1"] == "City"
            [paint] = nations.stage_operation(folder, {
                "action": "assign", "target": 0, "radius_km": 100,
                "path": [{"lat": _lat(8), "lon": _lon(14)}]})["operations"]
            assert (paint["target_seat_lat"], paint["target_seat_lon"]) == (_lat(8), _lon(8))
            # The seat and earlier territory edits survive replay in the same batch.
            reports = apply_realm_feature_changes(_grid(), land, settle, [paint, *saved])
            assert [row["status"] for row in reports] == ["applied", "applied"]
            assert settle.realm[8, 14] == 0
            assert settle.capital_moves == {"C1": {"former": ["C1"], "seat": "s1"}}
        else:
            assert after["capital"] == before["capital"]
            assert tiers["C1"] == "Capital"


def test_consecutive_moves_keep_former_seats_as_cities_even_when_returning_home(tmp_path):
    world, summary = _capital_world(tmp_path)
    summary["secondary_centres"].append(
        {"row": 10, "col": 11, "lat": _lat(10), "lon": _lon(11)})
    summary["names"]["cities"]["s2"] = "Eastbank"
    path = world / "world_summary.json"
    edits = []
    for destination, former in (("s1", ["C1"]), ("s2", ["C1", "s1"]), ("C1", ["s1", "s2"])):
        path.write_text(json.dumps(summary))
        [edit] = nations.stage_operation(str(world), {
            "action": "make_capital", "nation": 0, "settlement": f"cities:{destination}",
        })["operations"]
        edits.append(edit)
        settle, land = _capital_simulation(world, summary)
        reports = apply_realm_feature_changes(_grid(), land, settle, edits)
        assert all(report["status"] == "applied" for report in reports)
        summary["names"]["capital_moves"] = settle.capital_moves
        roles = nations.settlement_roles(summary["names"])
        assert roles == {**dict.fromkeys(former, "City"), destination: "Capital"}


def _unchanged_nation_outputs(world, summary):
    """Byte digests of the unedited fixture's territory and vector exports."""
    import hashlib
    from world.export import export_geojson

    settle, land = _capital_simulation(world, summary)
    assert apply_realm_feature_changes(_grid(), land, settle, []) == []
    vector = export_geojson(str(world), _grid(), land, SimpleNamespace(),
                            settle.civ, None, settle, summary["names"])
    return tuple(hashlib.sha256(data).hexdigest()
                 for data in (settle.realm.tobytes(), Path(vector).read_bytes()))


def test_no_capital_edit_keeps_the_saved_nation_outputs_byte_identical(tmp_path):
    world, summary = _capital_world(tmp_path)
    # Captured with the same fixture without edits. The second digest is from
    # after e85701b7f, which starts an outline at another of its corners.
    assert _unchanged_nation_outputs(world, summary) == (
        "c891dd28f730f540b1672d21e7857242ae2d27c02e296641bfda75645df68309",
        "a8abd18d877ea4e1ab6da347de998cdd93314b741e6d3c034e7f96fac7884300",
    )


def test_minor_realm_moves_by_site_when_settlement_numbers_change(tmp_path):
    from world.render import _sheet_places

    world, summary = _capital_world(tmp_path)
    # The original minor seat is t1. Reversing the simulator's town
    # order gives that number to its successor before replay.
    town = {"row": 11, "col": 26, "lat": _lat(11), "lon": _lon(26)}
    summary["towns"].append(town)
    summary["names"]["cities"]["t2"] = "Newford"
    (world / "world_summary.json").write_text(json.dumps(summary))
    [move] = nations.stage_operation(str(world), {
        "action": "make_capital", "nation": 2, "settlement": "cities:t2"})["operations"]
    settle, land = _capital_simulation(world, summary)
    settle.realm_seats = summary["cradles"] + [summary["towns"][0]]
    settle.civ.towns = list(reversed(summary["towns"]))
    [report] = apply_realm_feature_changes(_grid(), land, settle, [move])
    assert report["realm_id"] == 2 and report["status"] == "applied"
    names = {"cities": {"t1": "Newford", "t2": "Duskford"}, "capital_moves": settle.capital_moves}
    assert nations.settlement_roles(names) == {"t1": "Capital", "t2": "City"}

    marks = []
    ink = SimpleNamespace(mark=lambda lon, lat, kind, *_args, **_kwargs: marks.append((lon, lat, kind)))
    fonts = {key: key for key in ("capital", "centre", "town")}
    labels = _sheet_places(ink, settle.civ, names, fonts, towns=False)
    assert (_lon(26), _lat(11), "capital") in marks
    assert (_lon(25), _lat(9), "o") in marks
    assert [(name, font) for _site, name, font, _colour, _size in labels if name.endswith("ford")] == [
        ("Newford", "capital"), ("Duskford", "centre")]

    # Paint after the move: the former seat is ordinary ground, and the
    # subsequent assignment still finds its target by the original anchor.
    from world.terrain_footprint import encode_mask
    mask = np.zeros_like(land)
    mask[9, 25] = mask[11, 26] = True
    paint = {"action": "assign", "domain": "settlement", "feature_type": "realm", "target": "C1",
             "target_seat_lat": _lat(8), "target_seat_lon": _lon(8),
             "fill": "footprint", "footprint": encode_mask(mask)}
    reports = apply_realm_feature_changes(_grid(), land, settle, [move, paint])
    assert [row["status"] for row in reports] == ["applied", "applied"]
    assert settle.realm[9, 25] == 0 and settle.realm[11, 26] == 2


def test_renaming_either_city_after_a_move_preserves_the_other_city(tmp_path):
    from world.lore_override import apply_lore_overrides
    from world.city_plans import city_sites

    world, summary = _capital_world(tmp_path)
    names = summary["names"]
    names["capital_moves"] = {"C1": {"former": ["C1"], "seat": "s1"}}
    lore = json.loads((world / "world_lore.json").read_text())
    lore["realms"][0]["capital"] = "Westbank"
    edits = {"realms": {"realm_1": {"capital": "Former seat", "motto": "Still here"}},
             "renames": {"cities": {"C1": "Oldhaven", "s1": "Newhaven"}}}
    after = apply_lore_overrides(lore, edits, names=names)
    assert after["realms"][0]["capital"] == names["cities"]["s1"] == "Newhaven"
    assert names["cities"]["C1"] == "Oldhaven"
    assert after["realms"][0]["motto"] == "Still here"
    with np.load(world / "world_data.npz") as data:
        sites = city_sites(names, summary["cradles"], summary["secondary_centres"],
                           after["realms"], data["realm"], towns=summary["towns"])
    roles = {site["key"]: site["role"] for site in sites}
    assert roles["s1"] == "capital" and roles["C1"] == "seat"
