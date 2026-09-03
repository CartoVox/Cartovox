"""A hover reading is a lookup in saved fields, with the cause attached."""
from __future__ import annotations

import math

from studio_routes.world_read import dispatch_world_read_route
from tests.professionalization_world import build_professionalization_world
from world import hover_reading as hr
from world.koppen import KOPPEN_CLASSES


def test_wind_belts_and_compass_points_read_as_a_sailor_would():
    assert hr.wind_belt(3.0)[0] == "doldrums"
    assert hr.wind_belt(-20.0)[0] == "trade easterlies"
    assert hr.wind_belt(48.0)[0] == "westerlies"
    assert hr.wind_belt(75.0)[0] == "polar easterlies"
    # A wind blowing toward the west comes from the east.
    assert hr.compass_from(-5.0, 0.0) == "E"
    assert hr.compass_from(0.0, 5.0) == "S"
    assert hr.compass_from(3.0, 3.0) == "SW"
    assert hr.compass_from(0.0, 0.0) is None
    assert hr.compass_from(math.nan, 1.0) is None


def test_every_koppen_class_has_a_cause():
    for code, _name, _colour in KOPPEN_CLASSES:
        assert hr.koppen_why(code), code
    assert "convergence" in hr.koppen_why("Af")
    assert hr.koppen_why("BWh") == hr.koppen_why("BWk")
    assert hr.koppen_why("Dfc") != hr.koppen_why("Dfb")


def test_a_reading_is_a_cached_lookup_with_class_wind_and_biome(tmp_path):
    world = build_professionalization_world(tmp_path)
    hr._FIELDS.clear()
    reading = hr.read_point(str(world), 10.0, -20.0)
    assert reading["schema_version"] == 1
    assert set(reading) >= {"cell", "land", "elevation_m"}
    assert reading["cell"]["row"] >= 0 and reading["cell"]["col"] >= 0
    if reading["land"] and "koppen" in reading:
        assert reading["koppen"]["code"] and reading["koppen"]["why"]
    assert "wind" in reading and reading["wind"]["belt"] == "trade easterlies"
    assert reading["wind"]["season"] == "annual"
    assert len(hr._FIELDS) == 1
    again = hr.read_point(str(world), 10.0, -20.0, "midwinter")
    assert len(hr._FIELDS) == 1, "the world's fields stay loaded between readings"
    assert again["wind"]["season"] in ("midwinter", "annual")
    # Longitude wraps, latitude clamps, and a nonsense season reads as annual.
    wrapped = hr.read_point(str(world), 95.0, 200.0, "monsoon")
    assert wrapped["cell"]["row"] == 0 and wrapped["wind"]["season"] == "annual"


def test_the_reading_route_answers_quickly_and_validates_its_query(tmp_path):
    build_professionalization_world(tmp_path)
    world_id = "world_professionalization"
    ok = dispatch_world_read_route(
        f"/api/worlds/{world_id}/reading",
        query={"lat": ["10"], "lon": ["-20"], "season": ["spring"]},
        worlds_root=str(tmp_path))
    assert ok.status == 200 and "cell" in ok.body
    bad = dispatch_world_read_route(
        f"/api/worlds/{world_id}/reading", query={"lat": ["north"]},
        worlds_root=str(tmp_path))
    assert bad.status == 400 and "lat" in bad.body["error"]
