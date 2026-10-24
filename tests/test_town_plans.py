"""Town plans the World map draws at their true size when zoomed in.

world/town_plans.py lists the plans a world already has -- the city plans it
drew for its capitals and seats, and Settlement Studio plans saved from its
places -- and serves each as local metres about its settlement. The map
(web/map-town-plans.js) lays those metres on the ground through the map's own
projection; the scale itself is tested in tests/test_map_town_plans_module.py.
"""

import json
import math
from uuid import uuid4

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from studio_routes.world_read import dispatch_world_read_route
from world import city_plans, scene_projects, town_plans
from world.manifest import atomic_write_json


@pytest.fixture
def world(tmp_path, monkeypatch):
    # Scenes live beside the worlds, as in a library (world/scene_links.py).
    monkeypatch.setattr(scene_projects, "data_root", lambda: tmp_path)
    folder = build_professionalization_world(tmp_path / "worlds")
    manifest = json.loads((folder / "world.json").read_text(encoding="utf-8"))
    manifest["active_revision"] = "r0001"
    atomic_write_json(str(folder / "world.json"), manifest)
    city_plans.render_saved_city_plans(str(folder), width_px=360)
    return folder


def _saved(folder):
    return json.loads((folder / "city_plans" / "city_plans.json").read_text(encoding="utf-8"))["plans"]


def test_the_index_lists_the_worlds_city_plans_and_the_towns_without_one(world):
    index = town_plans.plans_index(str(world))
    records = _saved(world)
    assert [row["id"] for row in index["plans"]] == sorted(row["key"] for row in records)
    for row in index["plans"]:
        record = next(item for item in records if item["key"] == row["id"])
        assert (row["lat"], row["lon"]) == (record["lat"], record["lon"])
        assert row["source"] == "city_plan" and row["radius_m"] == pytest.approx(record["radius_km"] * 1000)
    planned = {row["id"] for row in index["plans"]}
    assert all(row[0] not in planned for row in index["unplanned"])
    assert "not simulated" in index["note"]


def test_a_city_plan_is_the_sheets_town_in_metres_about_its_site(world):
    record = _saved(world)[0]
    drawing = town_plans.plan_drawing(str(world), record["key"])
    assert drawing["anchor"] == {"lat": record["lat"], "lon": record["lon"]}
    # The same town the sheet drew: every building of it, and no other.
    assert len(drawing["layers"]["buildings"]) == record["buildings"]
    # The walls are the town's: a closed ring about the site whose span is
    # the plan's own radius in kilometres, at the sheet's scale.
    ring = drawing["layers"]["outline"][0]
    xs, ys = ring[0::2], ring[1::2]
    assert min(xs) < 0 < max(xs) and min(ys) < 0 < max(ys)
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    assert 1.2 * record["radius_km"] * 1000 < span < 3.4 * record["radius_km"] * 1000
    assert drawing["footprint_m"] >= span - 1
    # Only the town, not the sheet's square of countryside around it.
    assert drawing["extent"]["width"] < 1.5 * drawing["footprint_m"]


def test_a_city_plans_river_meets_the_maps_river_line_at_the_edge_of_the_town(tmp_path, monkeypatch):
    """The map draws its rivers from the saved graph (world/map_tiles.py);
    the plan drawn over it carries the same river, ending on that line at
    the ring past its walls, where the map's line takes over."""
    from professionalization_world import add_river_through_capital
    from world.sphere import Grid
    from world.upsample import saved_river_reaches
    monkeypatch.setattr(scene_projects, "data_root", lambda: tmp_path)
    folder = build_professionalization_world(tmp_path / "worlds")
    add_river_through_capital(folder)
    city_plans.render_saved_city_plans(str(folder), width_px=360)
    record = next(row for row in _saved(folder) if row["key"] == "C1")
    assert record["river"] is True
    drawing = town_plans.plan_drawing(str(folder), "C1")
    assert len(drawing["layers"]["buildings"]) == record["buildings"], "the sheet's own town"
    line = drawing["layers"]["river"][0]["line"]
    ends = [(line[0], line[1]), (line[-2], line[-1])]
    walls = drawing["layers"]["outline"][0]
    widest = max(math.hypot(x, y) for x, y in zip(walls[0::2], walls[1::2]))
    assert all(math.hypot(x, y) > widest for x, y in ends), "the river runs past the walls"
    # The map's own line, as its tiles rebuild it from the whole graph.
    grid = Grid(48, 24, 6100.0)
    courses = [np.asarray(reach["geometry_xy"], float) for reach in saved_river_reaches(str(folder), grid)]
    lat, lon = drawing["anchor"]["lat"], drawing["anchor"]["lon"]
    x0, y0 = (lon + 180) / 360 * grid.w, (90 - lat) / 180 * grid.h
    ew = 2 * math.pi * 6100.0 / grid.w * math.cos(math.radians(lat))
    ns = math.pi * 6100.0 / grid.h

    def offset_m(east, south):
        best = math.inf
        for course in courses:
            local = np.column_stack(((course[:, 0] - x0) * ew * 1000, (course[:, 1] - y0) * ns * 1000))
            a, b = local[:-1], local[1:]
            ab = b - a
            t = np.clip(((east - a[:, 0]) * ab[:, 0] + (south - a[:, 1]) * ab[:, 1])
                        / np.maximum((ab ** 2).sum(axis=1), 1e-12), 0, 1)
            best = min(best, float(np.min(np.hypot(a[:, 0] + ab[:, 0] * t - east,
                                                   a[:, 1] + ab[:, 1] * t - south))))
        return best

    assert max(offset_m(*end) for end in ends) < 0.5


def test_a_city_plans_metres_are_its_plans_units_at_the_sheet_scale():
    plan = {"centre": (0.5, 0.5), "radius": 0.2, "radius_km": 2.8, "walled": True,
            "walls": [(0.3, 0.5), (0.5, 0.3), (0.7, 0.5), (0.5, 0.7)], "gates": [(0.3, 0.5)],
            "blocks": [], "buildings": [{"polygon": [(0.5, 0.5), (0.51, 0.5), (0.51, 0.51)], "roof": "tile"}],
            "avenues": [], "landmarks": [], "plaza_radius": 0.02, "name": "Test"}
    drawing = town_plans.city_plan_drawing(plan, {"key": "C1", "lat": 10.0, "lon": 20.0, "name": "Test"})
    # One plan unit is radius_km / radius kilometres: 14 km here, so the
    # walls' 0.4-unit span is 5.6 km, the town's diameter.
    ring = drawing["layers"]["outline"][0]
    assert max(ring[0::2]) - min(ring[0::2]) == pytest.approx(5600.0)
    assert drawing["footprint_m"] == pytest.approx(5600.0)
    assert drawing["layers"]["buildings"][0]["ring"][:4] == [0.0, 0.0, 140.0, 0.0]
    # y is south: a point below the centre on the sheet is south of the site.
    assert ring[7] == pytest.approx(2800.0)


def test_a_settlement_studio_plan_of_a_place_stands_in_for_its_sheet(world):
    from test_settlement_source import payload, picture
    manifest = json.loads((world / "world.json").read_text(encoding="utf-8"))
    value = payload()
    value["geojson"]["features"].append({"type": "Feature", "properties": {"kind": "road", "width": 6},
                                         "geometry": {"type": "LineString", "coordinates": [[-50, 0], [50, 0]]}})
    value["geojson"]["metadata"]["town"] = {"built_radius_m": 210.0}
    value["geojson"]["metadata"]["cartovox_generator"] = {"recipe": {"worldContext": {"source": {
        "world_id": manifest["id"], "world_created_at": manifest["created_at"],
        "settlement_id": "C1", "settlement_name": "Westhaven", "lat": 12.5, "lon": -60.0}}}}
    scene = scene_projects.create("Westhaven, planned", settlement_source=value, image=picture(),
                                  request_id=uuid4().hex)
    assert scene["link"]["feature_id"] == "C1"
    index = town_plans.plans_index(str(world))
    row = next(item for item in index["plans"] if item["id"] == "C1")
    assert row["source"] == "settlement_scene" and row["plan"] == scene["id"]
    assert (row["lat"], row["lon"], row["radius_m"]) == (12.5, -60.0, 210.0)
    drawing = town_plans.plan_drawing(str(world), scene["id"])
    assert drawing["anchor"] == {"lat": 12.5, "lon": -60.0}
    assert drawing["layers"]["buildings"][0]["ring"] == [0.0, 0.0, 4.0, 0.0, 4.0, 3.0, 0.0, 0.0]
    assert drawing["layers"]["streets"] == [{"width_m": 6.0, "kind": "road", "line": [-50.0, 0.0, 50.0, 0.0]}]
    # A plan of another world is not this world's, whatever its place id.
    other = payload()
    other["geojson"]["metadata"]["cartovox_generator"] = {"recipe": {"worldContext": {"source": {
        "world_id": "someone_else", "world_created_at": 5, "settlement_id": "s1", "lat": 0, "lon": 0}}}}
    foreign = scene_projects.create("Foreign", settlement_source=other, image=picture(), request_id=uuid4().hex)
    with pytest.raises(FileNotFoundError):
        town_plans.plan_drawing(str(world), foreign["id"])


def test_the_routes_serve_the_index_and_one_drawing_read_only(world, tmp_path):
    before = {path.name: path.read_bytes() for path in world.rglob("*") if path.is_file()}
    response = dispatch_world_read_route(
        "/api/worlds/world_professionalization/town-plans", query={},
        worlds_root=str(tmp_path / "worlds"))
    assert response.status == 200 and response.body["plans"]
    key = response.body["plans"][0]["plan"]
    drawing = dispatch_world_read_route(
        "/api/worlds/world_professionalization/town-plans/drawing", query={"plan": [key]},
        worlds_root=str(tmp_path / "worlds"))
    assert drawing.status == 200 and drawing.body["format"] == "cartovox-town-plan-drawing"
    assert all(math.isfinite(value) for value in drawing.body["layers"]["outline"][0])
    missing = dispatch_world_read_route(
        "/api/worlds/world_professionalization/town-plans/drawing", query={"plan": ["s99"]},
        worlds_root=str(tmp_path / "worlds"))
    assert missing.status == 404
    refused = dispatch_world_read_route(
        "/api/worlds/world_professionalization/town-plans/drawing", query={"plan": ["../x"]},
        worlds_root=str(tmp_path / "worlds"))
    assert refused.status == 400
    after = {path.name: path.read_bytes() for path in world.rglob("*") if path.is_file()}
    assert after == before
