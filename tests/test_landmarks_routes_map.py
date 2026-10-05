"""Landmarks, route drawings, and route-aware vector exports."""

from json import loads
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world.export import export_geojson
from world.render import (_landmark_marker, render_landmarks_routes)
from world.sphere import Grid
from world.travel_ground import _road_mask


def _fixture():
    grid = Grid(8, 5, 1000.0)
    land = np.ones((5, 8), dtype=bool)
    elevation = np.linspace(0, 2200, 40).reshape(5, 8)
    hydro = SimpleNamespace(
        is_major_river=np.zeros_like(land), river_reaches=[], lake_nodes=[])
    civilization = SimpleNamespace(
        cradles=[{"row": 2, "col": 7, "lat": 0.0, "lon": 157.5,
                  "port": False, "kind": "river valley"}],
        secondary=[{"row": 2, "col": 1, "lat": 0.0, "lon": -112.5,
                    "port": True, "kind": "maritime"}],
    )
    settlement = SimpleNamespace(
        roads=[np.array([[2, 6], [2, 7], [2, 0], [2, 1]])],
        road_class=["trunk"], road_ends=[["C1", "s1"]],
        sea_lanes=[np.array([[3, 1], [3, 2], [3, 3]])],
        sea_lane_roles=[["C1", "s1"]],
        forts=[{"row": 2, "col": 4}],
    )
    fantasy = SimpleNamespace(regions=[{
        "name": "The Red Keep", "kind": "Ancient fortress",
        "lat": 30.0, "lon": 22.5, "area_km2": 5000,
        "custom_lore": "Author canon",
    }, {
        "name": "Glass Maw", "kind": "maelstrom",
        "lat": -30.0, "lon": -22.5, "area_km2": 3000,
    }])
    names = {"cities": {"C1": "Aster", "s1": "Blue Quay"},
             "powers": {"P1": "The Red Keep", "P2": "Glass Maw"}}
    return grid, land, elevation, hydro, civilization, settlement, fantasy, names


def test_landmark_kinds_have_deliberate_symbols_and_render_a_map(tmp_path):
    assert _landmark_marker("ancient fortress", author=True) == "s"
    assert _landmark_marker("holy shrine") == "^"
    assert _landmark_marker("deep dungeon") == "v"
    args = _fixture()
    output = tmp_path / "20_landmarks_routes.png"
    render_landmarks_routes(
        args[0], args[2], args[1], args[4], args[3], str(output),
        names=args[7], settlement=args[5], fantasy=args[6])
    with Image.open(output) as image:
        assert image.width > 1000
        assert image.height > 500


def test_geojson_exports_ranked_roads_and_sea_lanes_without_seam_strokes(tmp_path):
    grid, land, _elevation, hydro, civ, settlement, fantasy, names = _fixture()
    export_geojson(
        str(tmp_path), grid, land, hydro, civ, fantasy, settlement, names)
    collection = loads((tmp_path / "world_features.geojson").read_text())
    routes = {
        feature["properties"]["id"]: feature
        for feature in collection["features"]
        if feature["properties"].get("id") in {"road_1", "sea_lane_1"}
    }
    assert routes["road_1"]["geometry"]["type"] == "MultiLineString"
    assert routes["road_1"]["properties"]["route_class"] == "trunk"
    assert routes["road_1"]["properties"]["name"] == "Aster–Blue Quay road"
    assert routes["sea_lane_1"]["properties"]["type"] == "Sea Lane"
    assert routes["sea_lane_1"]["properties"]["name"] \
        == "Aster–Blue Quay passage"
    assert _road_mask(str(tmp_path), grid.h, grid.w).any()
