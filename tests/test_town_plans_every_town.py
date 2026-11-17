"""Every town's streets, zoomed in on the World map.

The World map drew the plans a world already had: its capitals' and seats'
city plans, Settlement Studio scenes and city-builder cities. Every other
town stayed a marker however far the map zoomed. world/town_plans.py now
sketches any settlement without a plan on its saved site, as a city plan is
planned (world/city_plans.py plan_city), at a size its people set, when the
map asks; nothing is saved. These tests cover the sketch, its size and the
route, and that a capital's or seat's plan is planned exactly as before.
"""

import json
import math

import pytest

from professionalization_world import _lat, _lon, build_professionalization_world
from studio_routes.world_read import dispatch_world_read_route
from world import city_plans, scene_projects, town_plans
from world.manifest import atomic_write_json


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_projects, "data_root", lambda: tmp_path)
    folder = build_professionalization_world(tmp_path / "worlds")
    manifest = json.loads((folder / "world.json").read_text(encoding="utf-8"))
    manifest["active_revision"] = "r0001"
    atomic_write_json(str(folder / "world.json"), manifest)
    summary_path = folder / "world_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    # A market town on the river, a big town beside it and a village, each
    # a cell of the fixture's land (rows 5-18, cols 4-33).
    summary["towns"] = [
        {"row": 9, "col": 14, "lat": _lat(9), "lon": _lon(14), "kind": "market town",
         "suitability": 0.6, "population": 900},
        {"row": 15, "col": 24, "lat": _lat(15), "lon": _lon(24), "kind": "market town",
         "suitability": 0.6, "population": 2600},
    ]
    summary["villages"] = [
        {"row": 16, "col": 10, "lat": _lat(16), "lon": _lon(10), "kind": "village",
         "suitability": 0.5, "population": 180},
    ]
    names = summary.setdefault("names", {}).setdefault("cities", {})
    names.update({"t1": "Millford", "t2": "Broadmarket", "v1": "Ashby"})
    atomic_write_json(str(summary_path), summary)
    city_plans.render_saved_city_plans(str(folder), width_px=360)
    return folder


def _files(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


def _span(drawing):
    ring = drawing["layers"]["outline"][0]
    xs, ys = ring[0::2], ring[1::2]
    return max(max(xs) - min(xs), max(ys) - min(ys))


def test_the_index_says_how_every_unplanned_place_is_sketched(world):
    index = town_plans.plans_index(str(world))
    unplanned = {row[0] for row in index["unplanned"]}
    assert {"t1", "t2", "v1"} <= unplanned
    sketches = index["sketches"]
    assert sketches["source"] == "town_sketch" and sketches["prefix"] == "town:"
    assert "r0001" in sketches["revision"]
    sizes = sketches["radius_m"]
    # A village reaches less far than a town, a town less than a seat.
    assert 0 < sizes["Village"] < sizes["Town"] < sizes["Regional centre"] < sizes["Capital"]


def test_a_town_is_sketched_on_its_site_with_streets_and_houses_and_nothing_is_written(world):
    before = _files(world)
    drawing = town_plans.plan_drawing(str(world), "town:t1")
    assert drawing["source"] == "town_sketch" and drawing["sketch"] is True
    assert drawing["name"] == "Millford"
    assert drawing["anchor"] == {"lat": _lat(9), "lon": _lon(14)}
    layers = drawing["layers"]
    assert layers["buildings"] and layers["ground"] and layers["streets"]
    ring = layers["outline"][0]
    xs, ys = ring[0::2], ring[1::2]
    assert min(xs) < 0 < max(xs) and min(ys) < 0 < max(ys)
    # The same world sketches the same town every time.
    assert town_plans.plan_drawing(str(world), "town:t1") == drawing
    assert _files(world) == before


def test_a_towns_size_follows_its_people_and_its_houses_keep_their_size(world):
    small = town_plans.plan_drawing(str(world), "town:t1")
    large = town_plans.plan_drawing(str(world), "town:t2")
    seat = town_plans.plan_drawing(str(world), "s1")
    assert _span(small) < _span(large) < 1.6 * _span(seat)
    # A town of 900 is a few hundred metres across, not a kilometre.
    assert 120 < _span(small) < 700

    def mean_house(drawing):
        areas = []
        for building in drawing["layers"]["buildings"]:
            ring = building["ring"]
            xs, ys = ring[0::2], ring[1::2]
            areas.append(abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(xs)))) / 2)
        return sum(areas) / len(areas)
    # Its houses are ordinary houses, not a seat's shrunk with the town.
    assert mean_house(small) > 0.4 * mean_house(seat)
    assert len(small["layers"]["buildings"]) < len(seat["layers"]["buildings"])


def test_a_village_is_open_with_no_keep(world):
    village = town_plans.plan_drawing(str(world), "town:v1")
    assert village["layers"]["walls"] == [] and village["layers"]["gates"] == []
    assert not any(mark["kind"] == "keep" for mark in village["layers"]["landmarks"])
    assert village["layers"]["buildings"]
    assert _span(village) < _span(town_plans.plan_drawing(str(world), "town:t1"))


def test_an_imported_point_with_no_cell_is_sketched_where_it_stands(world):
    features = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": {"type": "Point", "coordinates": [_lon(20), _lat(10)]},
        "properties": {"name": "Driftholm", "type": "town"}}]}
    (world / "world_features.geojson").write_text(json.dumps(features), encoding="utf-8")
    index = town_plans.plans_index(str(world))
    point = next(row for row in index["unplanned"] if row[1] == "Driftholm")
    drawing = town_plans.plan_drawing(str(world), "town:" + point[0])
    assert drawing["name"] == "Driftholm" and drawing["layers"]["buildings"]


def test_plan_rank_leaves_capitals_and_seats_as_they_were():
    assert city_plans.plan_rank({"role": "capital"}) == 1.0
    assert city_plans.plan_rank({"role": "seat", "population": 90}) == 0.72
    low, high = city_plans.SMALL_ROLE_RANKS["town"]
    ranks = [city_plans.plan_rank({"role": "town", "population": people})
             for people in (50, 800, 2000, 40_000)]
    assert ranks == sorted(ranks) and ranks[0] == low and ranks[-1] == high
    assert city_plans.plan_rank({"role": "village", "population": float("nan")}) <= 0.36


def test_the_route_serves_a_sketch_and_refuses_a_missing_place(world, tmp_path):
    root = str(tmp_path / "worlds")
    drawing = dispatch_world_read_route(
        "/api/worlds/world_professionalization/town-plans/drawing",
        query={"plan": ["town:t2"]}, worlds_root=root)
    assert drawing.status == 200 and drawing.body["source"] == "town_sketch"
    assert all(math.isfinite(value) for value in drawing.body["layers"]["outline"][0])
    missing = dispatch_world_read_route(
        "/api/worlds/world_professionalization/town-plans/drawing",
        query={"plan": ["town:t99"]}, worlds_root=root)
    assert missing.status == 404
