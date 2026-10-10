"""Exported places carry the ground height the world saved for them."""
import json
from types import SimpleNamespace

import numpy as np

from world.export import export_geojson
from world.sphere import Grid


def test_capitals_and_centres_export_their_saved_elevation_or_none(tmp_path):
    grid = Grid(8, 4, 3200)
    cradles = [{"row": 1, "col": 0, "lat": 22.5, "lon": -157.5, "elevation_m": 1393.4},
               {"row": 1, "col": 7, "lat": 22.5, "lon": 157.5}]
    civ = SimpleNamespace(cradles=cradles, secondary=[], towns=[])
    settle = SimpleNamespace(g=grid, roads=[], road_ends=[], sea_lanes=[], sea_lane_roles=[],
                             railways=[], railway_ends=[], realm=np.zeros((4, 8), np.int16))
    names = {"world": "Heights", "cities": {"C1": "High", "C2": "Unknown"}}
    export_geojson(str(tmp_path), grid, np.ones((4, 8), bool), SimpleNamespace(), civ,
                   None, settle, names)
    features = json.loads((tmp_path / "world_features.geojson").read_text())["features"]
    capitals = {row["properties"]["id"]: row["properties"] for row in features
                if row["properties"].get("type") == "Capital City"}
    assert capitals["C1"]["elevation_m"] == 1393
    assert capitals["C2"]["elevation_m"] is None


def test_every_realm_seat_exports_as_a_capital_not_only_the_founding_hearths(tmp_path):
    """Most realms are seated in a regional centre or a town. The export
    listed the founding hearths alone: seven capitals for thirty-eight realms."""
    grid = Grid(8, 4, 3200)
    cradles = [{"row": 1, "col": 0, "lat": 22.5, "lon": -157.5}]
    secondary = [{"row": 1, "col": 3, "kind": "market"}]
    towns = [{"row": 2, "col": 5, "kind": "ford"}, {"row": 2, "col": 6, "kind": "mill"}]
    civ = SimpleNamespace(cradles=cradles, secondary=secondary, towns=towns)
    seats = [cradles[0], dict(secondary[0]), dict(towns[1])]
    settle = SimpleNamespace(g=grid, roads=[], road_ends=[], sea_lanes=[], sea_lane_roles=[],
                             railways=[], railway_ends=[], realm=np.zeros((4, 8), np.int16), realm_seats=seats)
    names = {"world": "Seats", "cities": {"C1": "High", "s1": "Ford", "t1": "Weir", "t2": "Mill"},
             "realms": {"C1": "Westmark", "C2": "Fordrik", "C3": "Millmark"}}
    export_geojson(str(tmp_path), grid, np.ones((4, 8), bool), SimpleNamespace(), civ, None, settle, names)
    features = json.loads((tmp_path / "world_features.geojson").read_text())["features"]
    capitals = {row["properties"]["id"]: row["properties"] for row in features
                if row["properties"].get("type") == "Capital City"}
    assert {key: (row["name"], row["realm"]) for key, row in capitals.items()} == {
        "C1": ("High", "Westmark"), "s1": ("Ford", "Fordrik"), "t2": ("Mill", "Millmark")}
