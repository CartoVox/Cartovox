"""A Select click on a town's marker offers the town.

A tester: "when I select exactly where a landmark, town, or otherwise is it
does not bring it up as an option to edit, but it does for all other
physical aspects". The settlement was only offered when the click landed in
its exact saved cell, and a marker spans several cells on screen."""
from __future__ import annotations

import json

import numpy as np

from studio_routes.world_reference_reads import get_cell
from world.cell_inspector import inspect_world_cell

H, W = 90, 180          # two-degree cells: about 222 km on Earth


def _world(tmp_path):
    land = np.zeros((H, W), dtype=bool)
    land[30:60, 60:120] = True
    np.savez_compressed(tmp_path / "world_data.npz",
                        elevation=np.where(land, 300.0, -3000.0).astype(np.float32),
                        land=land, biome_id=np.where(land, 7, 0).astype(np.int16))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 45, "col": 90, "kind": "river capital"}],
        "towns": [{"row": 45, "col": 93, "kind": "market town"}],
        "names": {"cities": {"C1": "Namar", "t1": "Brook"}},
    }))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))


def _point(row, col):
    return 90.0 - (row + 0.5) * 180.0 / H, -180.0 + (col + 0.5) * 360.0 / W


def _settlements(cell):
    return [(f["name"], f["detail"]) for f in cell["editable_features"] if f["type"] == "settlement"]


def test_the_exact_cell_alone_without_a_reach(tmp_path):
    _world(tmp_path)
    beside = inspect_world_cell(str(tmp_path), *_point(46, 90))
    assert _settlements(beside) == [], "unchanged for every other caller"
    on = inspect_world_cell(str(tmp_path), *_point(45, 90))
    assert [name for name, _ in _settlements(on)] == ["Namar"]
    assert on["editable_features"][0]["type"] == "settlement"


def test_a_click_beside_a_marker_offers_the_nearest_settlement_first(tmp_path):
    _world(tmp_path)
    cell = inspect_world_cell(str(tmp_path), *_point(46, 91), pick_km=500)
    names = _settlements(cell)
    assert [name for name, _ in names] == ["Namar", "Brook"], "nearest first"
    assert cell["editable_features"][0]["name"] == "Namar"
    assert "km away" in names[0][1]
    namar = cell["editable_features"][0]
    assert (namar["anchor"]["row"], namar["anchor"]["column"]) == (45, 90), \
        "anchored at the settlement, not the click"
    # Only the settlement exactly there counts as "the settlement at this cell".
    assert cell.get("settlement") in (None, {}) or cell["settlement"].get("id") != "C1"
    near = inspect_world_cell(str(tmp_path), *_point(46, 91), pick_km=100)
    assert _settlements(near) == [], "a reach shorter than the gap offers nothing"


def test_the_route_reads_the_reach_and_refuses_nonsense(tmp_path):
    _world(tmp_path)
    lat, lon = _point(45, 92)
    response = get_cell("w", str(tmp_path), {"lat": [str(lat)], "lon": [str(lon)],
                                              "pick_km": ["500"]}, {})
    names = [f["name"] for f in response.body["editable_features"] if f["type"] == "settlement"]
    assert names[0] == "Brook" and "Namar" in names
    refused = get_cell("w", str(tmp_path), {"lat": [str(lat)], "lon": [str(lon)],
                                             "pick_km": ["-3"]}, {})
    assert refused.status == 400


def test_a_crowded_reach_offers_the_three_nearest(tmp_path):
    _world(tmp_path)
    summary = json.loads((tmp_path / "world_summary.json").read_text())
    summary["towns"] = [{"row": 45, "col": 90 + k, "kind": "town"} for k in range(1, 7)]
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    cell = inspect_world_cell(str(tmp_path), *_point(45, 90), pick_km=2000)
    rows = [f for f in cell["editable_features"] if f["type"] == "settlement"]
    assert len(rows) == 3
    assert rows[0]["name"] == "Namar" and "km away" not in rows[0]["detail"], "the exact one first"
    assert [row["anchor"]["column"] for row in rows] == [90, 91, 92]


def _landmarks(tmp_path):
    _world(tmp_path)
    fantasy = np.zeros((H, W), dtype=np.int16)
    fantasy[38:42, 100:106] = 4            # Silverwood's footprint
    with np.load(tmp_path / "world_data.npz") as saved:
        fields = {key: saved[key] for key in saved.files}
    fields["fantasy_id"] = fantasy
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    summary = json.loads((tmp_path / "world_summary.json").read_text())
    summary["places_of_power"] = [
        # The centre falls just outside the footprint, as a crescent's can.
        {"kind": "feywood", "fantasy_id": 4, "name": "Silverwood", **dict(zip(("lat", "lon"), _point(37, 103)))},
        {"kind": "maelstrom", "fantasy_id": 9, "name": "The Maelstrom", **dict(zip(("lat", "lon"), _point(50, 70)))},
        # A story pin as the summary carries it: no footprint of its own.
        {"kind": "Mystic Landmark", "name": "Old Oak", "custom_lore": "x", **dict(zip(("lat", "lon"), _point(45, 110)))},
    ]
    summary["names"]["powers"] = {"P1": "Vaur'Phlagedrun", "P2": "Ulnulhu"}
    summary["passes"] = [{"row": 32, "col": 80, "elev_m": 1850.0, "climb_m": 600.0}]
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "edit_pin_0001", "name": "Old Oak", "kind": "Mystic Landmark", **dict(zip(("lat", "lon"), _point(45, 110)))},
        {"id": "pin-2", "name": "Hidden", "enabled": False, **dict(zip(("lat", "lon"), _point(45, 111)))},
    ]}))


def test_a_place_of_power_is_its_region_under_its_own_name(tmp_path):
    _landmarks(tmp_path)
    cell = inspect_world_cell(str(tmp_path), *_point(39, 103), pick_km=500)
    powers = [f for f in cell["editable_features"] if f["type"] == "magical_region"]
    assert len(powers) == 1, "the generic region row is not listed twice"
    power = powers[0]
    assert power["name"] == "Vaur'Phlagedrun" and power["name_entity_id"] == "powers:P1"
    assert "rename" in power["actions"] and "remove" in power["actions"]
    assert power["id"] == "fantasy:magical_region:4:38-103", "anchored inside its footprint"
    gone = inspect_world_cell(str(tmp_path), *_point(50, 70), pick_km=50)
    lost = next(f for f in gone["editable_features"] if f.get("name") == "Ulnulhu")
    assert lost["id"] == "fantasy:place_of_power:P2" and lost["actions"] == ["select", "rename"]


def test_story_pins_and_passes_are_offered_where_they_stand(tmp_path):
    from world.feature_selection import selection_mask
    _landmarks(tmp_path)
    at_pin = inspect_world_cell(str(tmp_path), *_point(45, 110), pick_km=100)
    pins = [f for f in at_pin["editable_features"] if f["type"] == "story_pin"]
    assert [pin["name"] for pin in pins] == ["Old Oak"], "a disabled pin is not offered"
    assert pins[0]["applied_edit_id"] == "edit_pin_0001" and pins[0]["actions"] == ["select", "remove"]
    assert not any(f.get("name") == "Old Oak" and f["type"] == "magical_region"
                   for f in at_pin["editable_features"]), "the pin is not also a place of power"
    at_pass = inspect_world_cell(str(tmp_path), *_point(32, 80))
    passes = [f for f in at_pass["editable_features"] if f["type"] == "pass"]
    assert passes and passes[0]["actions"] == ["select"] and "1,850 m" in passes[0]["detail"]
    assert "crossing" not in passes[0]["detail"], "a pass saved before crossings were measured"
    summary = json.loads((tmp_path / "world_summary.json").read_text())
    summary["passes"][0].update(crossing="only practical crossing", bypass_extra_cost=None)
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    measured = next(f for f in inspect_world_cell(str(tmp_path), *_point(32, 80))["editable_features"]
                    if f["type"] == "pass")
    assert measured["detail"].startswith("Held pass · 1,850 m · only practical crossing")
    for feature_id, cell in (("story:story_pin:edit_pin_0001", (45, 110)), ("settlement:pass:1", (32, 80)),
                             ("fantasy:place_of_power:P2", (50, 70))):
        mask, _label = selection_mask(str(tmp_path), feature_id)
        assert mask[cell] and mask.sum() == 1


def test_what_is_under_the_pointer_comes_first_whatever_its_kind(tmp_path):
    _landmarks(tmp_path)
    summary = json.loads((tmp_path / "world_summary.json").read_text())
    summary["towns"] = [{"row": 32, "col": 81, "kind": "town"}, {"row": 33, "col": 80, "kind": "town"}]
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    cell = inspect_world_cell(str(tmp_path), *_point(32, 80), pick_km=600)
    kinds = [f["type"] for f in cell["editable_features"][:3]]
    assert kinds[0] == "pass", "the pass under the pointer, before towns a cell away"
    assert kinds[1:] == ["settlement", "settlement"]


def test_an_old_pin_is_named_as_the_edit_list_names_it(tmp_path):
    """A pin saved without a valid id is known to the Applied edits list by a
    derived one; Remove must name that same record."""
    from world.edit_schema import normalise_overrides
    _landmarks(tmp_path)
    raw = {"custom_pois": [{"id": "not a valid id", "name": "Old Oak", "kind": "Mystic Landmark",
                            **dict(zip(("lat", "lon"), _point(45, 110)))}]}
    (tmp_path / "overrides.json").write_text(json.dumps(raw))
    cell = inspect_world_cell(str(tmp_path), *_point(45, 110))
    pin = next(f for f in cell["editable_features"] if f["type"] == "story_pin")
    assert pin["applied_edit_id"] == normalise_overrides(raw)["custom_pois"][0]["id"]
