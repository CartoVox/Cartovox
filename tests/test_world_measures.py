"""Degrees become km on the world's own globe, or on a flat world's sheet.

An Earth's 111.2 km a degree was fixed in the regional lens, child maps,
divisions, described regions and the river beside a town.
"""
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import divisions, regional_projects, regions, settlement_context, thesis_places
from world.planar_grid import Sheet, measuring
from world.region_briefs import built_island_corners, normalise_region, region_mask, terrain_operations

EARTH = 6371.0
ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(folder, radius=None, sheet=None, height=90, width=180):
    config = {"height": height, "width": width}
    if radius:
        config["radius_km"] = radius
    if sheet:
        config.update(world_shape="flat", flat_width_km=sheet[0], flat_height_km=sheet[1])
    folder.mkdir(exist_ok=True)
    (folder / "world_config.json").write_text(json.dumps(config))
    return str(folder)


def _span_km(bounds, radius):
    return math.radians(bounds[1] - bounds[0]) * radius


@pytest.mark.parametrize("radius", [1600.0, 3400.0, 12000.0])
def test_a_lens_and_a_child_map_cover_their_own_ground(tmp_path, radius):
    bounds = regions._bounds(10.0, 20.0, 900.0, planet_radius_km=radius)
    assert _span_km(bounds, radius) == pytest.approx(1800.0, rel=1e-3)
    assert bounds[3] - bounds[2] == pytest.approx((bounds[1] - bounds[0]) / math.cos(math.radians(10)), rel=1e-6)
    world = _world(tmp_path / "w", radius)
    row, = regional_projects._write_projects(world, {"projects": [
        {"id": "east", "title": "East", "center": {"lat": 10, "lon": 20}, "radius_km": 900}]})[0]["projects"]
    assert row["bounds"] == pytest.approx(bounds, abs=1e-6)


def test_an_earths_lens_is_as_it_was():
    delta = 900.0 / 111.2
    assert regions._bounds(10.0, 20.0, 900.0) == [10.0 - delta, 10.0 + delta,
        20.0 - 900.0 / (111.2 * math.cos(math.radians(10.0))), 20.0 + 900.0 / (111.2 * math.cos(math.radians(10.0)))]
    assert regions._bounds(10.0, 20.0, 900.0, planet_radius_km=EARTH) == regions._bounds(10.0, 20.0, 900.0)


def test_a_child_map_saved_before_keeps_its_frame_until_it_is_resized(tmp_path):
    world = _world(tmp_path / "w", 3400.0)
    earth = [round(v, 6) for v in regions._bounds(10.0, 20.0, 900.0)]
    saved = {"id": "east", "title": "East", "center": {"lat": 10, "lon": 20}, "radius_km": 900, "bounds": earth}
    (tmp_path / "w" / regional_projects.PROJECT_FILE).write_text(json.dumps({"projects": [saved]}))
    row, = regional_projects.load_regional_projects(world, decorate=False)["projects"]
    assert row["bounds"] == earth
    renamed, _ = regional_projects._update(world, {"project_id": "east", "updates": {"title": "West"}}, "update")
    assert renamed["projects"][0]["bounds"] == earth
    resized, _ = regional_projects._update(world, {"project_id": "east", "updates": {"radius_km": 600}}, "update")
    assert _span_km(resized["projects"][0]["bounds"], 3400.0) == pytest.approx(1200.0, rel=1e-3)


def test_a_flat_worlds_child_map_is_framed_on_its_sheet(tmp_path):
    world = _world(tmp_path / "w", sheet=(8000.0, 4000.0))
    row, = regional_projects._write_projects(world, {"projects": [
        {"id": "east", "title": "East", "center": {"lat": 40, "lon": 20}, "radius_km": 500}]})[0]["projects"]
    south, north, west, east = row["bounds"]
    assert (north - south) / 180 * 4000.0 == pytest.approx(1000.0)
    assert (east - west) / 360 * 8000.0 == pytest.approx(1000.0)


@pytest.mark.parametrize("radius, sheet, km_per_row", [
    (EARTH, None, 2 * 111.2), (3185.5, None, 111.2), (None, (12000.0, 6000.0), 6000.0 / 90)])
def test_a_realms_child_map_takes_in_the_realm(tmp_path, monkeypatch, radius, sheet, km_per_row):
    world = _world(tmp_path / "w", radius, sheet)
    mask = np.zeros((90, 180), bool)
    mask[30:60, 85:95] = True
    monkeypatch.setattr(divisions, "region_mask",
                        lambda *_: (mask, {"kind": "realm", "id": "1", "name": "Vael", "level": 0}))
    assert divisions.region_frame(world, "realm:1")["radius_km"] == round(15 * km_per_row * 1.12)


RECT = {"id": "edit_create_rect", "shape": "rect", "lat": 0.0, "lon": 0.0,
        "lat_span_deg": 10.0, "lon_span_deg": 30.0, "text": "a wide strait"}


@pytest.mark.parametrize("text", ["a wide strait", "volcanic badlands", "a crater", "mountains", "keep this ground as it is"])
def test_a_described_rectangle_is_measured_on_its_own_planet(text):
    plain, = [normalise_region({**RECT, "text": text})]
    earth = terrain_operations([plain])
    assert earth
    # An Earth's reads exactly as one saved before regions said their planet.
    assert [{**op} for op in terrain_operations([{**plain, "planet_radius_km": EARTH}])] == earth
    small = terrain_operations([{**plain, "planet_radius_km": EARTH / 2}])
    size = lambda op: op["strokes"][0]["width_km"] if "strokes" in op else op["radius_km"]  # noqa: E731
    if text != "keep this ground as it is":  # its discs are capped at 800 km
        assert size(small[0]) == pytest.approx(size(earth[0]) / 2, rel=1e-3)
    if "path" in earth[0]:
        for a, b in zip(small[0]["path"], earth[0]["path"]):
            assert (a["lat"], a["lon"]) == pytest.approx((b["lat"], b["lon"]), abs=1e-5)


def test_a_described_circles_corners_lie_on_the_circle():
    from world.sphere import Grid
    grid = Grid(360, 180, 1600.0)
    circle = normalise_region({"id": "edit_create_circle", "shape": "circle", "lat": 5, "lon": 5,
                               "radius_km": 600, "text": "a built island", "planet_radius_km": 1600.0})
    corners = built_island_corners(circle)
    reach = max(p["lat"] for p in corners) - 5
    assert math.radians(reach) * 1600.0 == pytest.approx(600.0, rel=1e-2)
    assert region_mask(grid, circle).any()


@pytest.mark.parametrize("value", [None, "", "x", -4, 0, float("nan"), True])
def test_a_planet_that_is_no_size_is_not_kept(value):
    assert "planet_radius_km" not in normalise_region({**RECT, "planet_radius_km": value})


def test_a_new_world_measures_its_regions_and_a_saved_one_keeps_them(tmp_path):
    thesis_places.materialise_places(str(tmp_path), {"region_briefs": [RECT]}, 3000.0)
    saved = json.loads((tmp_path / "overrides.json").read_text())["region_briefs"]
    assert saved[0]["planet_radius_km"] == 3000.0
    before = json.loads(json.dumps([{key: value for key, value in saved[0].items() if key != "planet_radius_km"}]))
    (tmp_path / "overrides.json").write_text(json.dumps({"region_briefs": before}))
    from world.override import get_world_overrides
    assert "planet_radius_km" not in get_world_overrides(str(tmp_path))["region_briefs"][0]


def test_a_towns_river_is_looked_for_on_its_own_planet():
    reach = {"properties": {"type": "River Reach", "id": "reach_1", "river_id": "R1", "mean_discharge_m3s": 9},
             "geometry": {"type": "LineString", "coordinates": [[0.0, 1.0], [0.0, 2.0]]}}
    summary = {"names": {"rivers": {"R1": "Ost"}}}
    near = lambda **kw: settlement_context._river_name(summary, [reach], 0.0, 0.0, 60.0, **kw)  # noqa: E731
    assert near() is None and near(radius_km=EARTH) is None
    assert near(radius_km=3000.0) == {"name": "Ost", "id": "R1"}
    with measuring(Sheet(9000.0, 4500.0)):
        assert near(radius_km=3000.0) == {"name": "Ost", "id": "R1"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_page_measures_as_the_server_does():
    script = f"""
      const geometry = require({json.dumps(str(ROOT / "web/map-geometry.js"))});
      const sheet = {{width_km: 9000, height_km: 3000}};
      process.stdout.write(JSON.stringify({{
        earth: geometry.degreeKm(60, 6371), small: geometry.degreeKm(0, 3185.5), flat: geometry.degreeKm(60, 6371, sheet),
        reach: [geometry.borderReachKm(16, 24, 6371), geometry.borderReachKm(16, 24, 3000), geometry.borderReachKm(20, 24, 6371, sheet),
          geometry.borderReachKm(80, 24, 6371, sheet)]}}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=60).stdout)
    assert out["earth"] == pytest.approx({"north": 111.2, "east": 55.6})
    assert out["small"]["north"] == pytest.approx(regions.km_per_degree(3185.5)) == pytest.approx(55.6)
    assert out["flat"] == pytest.approx({"north": 3000 / 180, "east": 25.0})
    assert out["reach"] == [round(12 * 111.1949), round(12 * math.radians(3000)), 300, 667]
    for name in ("regional-projects.js", "editor.js", "nations.js"):
        assert "111.2" not in (ROOT / "web" / name).read_text()
