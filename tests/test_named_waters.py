"""A text that names a sea names the one the water runs into, not the
nearest name (world/named_waters.py)."""
import json

import numpy as np

from tests.test_gazetteer import H, W, build_world
from world import named_waters
from world.gazetteer import build_gazetteer_entry
from world.settlement_context import _lake_name


def _two_oceans(tmp_path):
    """A wall of land from pole to pole at both ends of an ocean: the delta on
    the west coast lies nearer the eastern ocean's name than its own."""
    world = build_world(tmp_path)
    with np.load(world / "world_data.npz") as saved:
        fields = {key: saved[key] for key in saved.files}
    land = np.zeros((H, W), dtype=bool)
    land[:, 30:34] = True
    land[:, 0:2] = True
    fields["land"] = land
    fields["elevation"] = np.where(land, 300.0, -3000.0).astype(np.float32)
    np.savez_compressed(world / "world_data.npz", **fields)
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    mouth = {"row": 18, "col": 29, "lat": 90 - 18.5 * 180 / H, "lon": -180 + 29.5 * 360 / W}
    summary["names"]["ocean_sites"] = [
        {"row": 18, "col": 5, "name": "The Western Ocean", "shore_distance_km": 1500.0},
        {"row": 18, "col": 36, "name": "The Eastern Ocean", "shore_distance_km": 1500.0}]
    summary["names"]["oceans"] = {"O1": "The Western Ocean", "O2": "The Eastern Ocean"}
    summary["names"]["water_sites"], summary["names"]["waters"], summary["water_bodies"] = [], {}, []
    summary["deltas"] = [{**mouth, "col": 30, "river_id": "R1", "bearing_deg": 270.0, "plain_area_km2": 900.0,
                          "plain_cells": [18 * W + 30], "built": True, "form": "river"}]
    summary["places_of_power"] = []
    for row, col in zip(("cradles", "secondary_centres"), (30, 33)):
        town = summary[row][0]
        town.update(row=18, col=col, lat=mouth["lat"], lon=-180 + (col + .5) * 360 / W, port=True)
    path.write_text(json.dumps(summary))
    named_waters._KEPT.clear()
    return world


def _facts(dossier, section):
    return {fact["label"]: str(fact["value"]) for part in dossier["sections"] if part["id"] == section
            for fact in part["facts"]}


def test_a_delta_names_the_sea_its_arms_reach_not_the_nearest_name(tmp_path):
    world = _two_oceans(tmp_path)
    river = build_gazetteer_entry(str(world), "rivers:R1")
    assert "The Western Ocean" in _facts(river, "river")["Delta"]
    assert "Eastern" not in _facts(river, "river")["Delta"]
    assert [row["id"] for row in river["related"] if row["kind"] == "oceans"] == ["oceans:O1"]


def test_a_delta_on_water_no_name_covers_says_only_the_sea(tmp_path):
    world = _two_oceans(tmp_path)
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    del summary["names"]["ocean_sites"][0]
    path.write_text(json.dumps(summary))
    delta = _facts(build_gazetteer_entry(str(world), "rivers:R1"), "river")["Delta"]
    assert "into the sea" in delta and "Ocean" not in delta


def test_a_seas_harbours_are_the_ones_on_its_own_water(tmp_path):
    world = _two_oceans(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    west, east = (summary["names"]["cities"][key] for key in ("C1", "s1"))
    assert _facts(build_gazetteer_entry(str(world), "oceans:O1"), "sea")["Harbours on it"] == west
    assert _facts(build_gazetteer_entry(str(world), "oceans:O2"), "sea")["Harbours on it"] == east


def test_a_sea_whose_name_was_moved_is_found_by_its_size():
    from world.sphere import Grid
    from worldbook import measure_water_bodies
    grid = Grid(120, 60, 6371.0)
    land = np.ones((60, 120), dtype=bool)
    land[5:55, 5:80] = False
    land[20:30, 90:105] = False
    body = min(measure_water_bodies(grid, land), key=lambda row: row["area_km2"])
    site = {"name": "Moved", "row": 1, "col": 1, "area_km2": body["area_km2"]}
    waters = named_waters.NamedWaters(grid, land, {"water_sites": [site]})
    assert waters.near(*(float(v) for v in (grid.lat_deg[25], grid.lon_deg[95]))) == ("waters:W1", "Moved")


def test_a_lake_town_names_its_own_lake_not_one_as_large():
    summary = {"names": {"lake_sites": [{"name": "Other", "area_km2": 500.0, "lake_id": 3},
                                        {"name": "Own", "area_km2": 505.0, "lake_id": 8}]}}
    features = [{"properties": {"id": "lake_8", "area_km2": 500.0}},
                {"properties": {"id": "lake_9", "area_km2": 500.0}}]
    assert _lake_name(summary, features, 8) == "Own"
    assert _lake_name(summary, features, 9) is None
