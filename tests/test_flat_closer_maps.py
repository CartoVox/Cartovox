"""Closer maps of a flat world: continent and region maps on the sheet
(world/flat_closer.py; docs/design/flat-worlds.md section 14)."""

import os

import numpy as np
import pytest

from world.config import PlanetConfig
from world.frames import LAEAFrame
from world.planar_grid import Sheet, current_sheet, measuring


@pytest.fixture(scope="module")
def flat_world(tmp_path_factory):
    from world.flat_world import build
    out = tmp_path_factory.mktemp("worlds") / "flat-closer"
    cfg = PlanetConfig(width=180, height=90, world_shape="flat", seed=11, out_dir=str(out),
                       flat_width_km=6000.0, flat_height_km=3000.0)
    build(cfg)
    return str(out)


def test_a_frame_on_a_sheet_is_a_straight_window_of_it():
    sheet = Sheet(6000.0, 4000.0)
    with measuring(sheet):
        frame = LAEAFrame(10.0, 20.0, 2.0, 50, 40, sheet.radius_km)
    assert frame.sheet == sheet
    x, y = frame.forward_km(np.array([10.0, 19.0]), np.array([20.0, 26.0]))
    # A degree of frame latitude is 4000/180 km, of longitude 6000/360 km.
    assert np.allclose(x, [0.0, 6.0 * 6000.0 / 360.0])
    assert np.allclose(y, [0.0, 9.0 * 4000.0 / 180.0])
    lat, lon = frame.inverse_km(x, y)
    assert np.allclose(lat, [10.0, 19.0]) and np.allclose(lon, [20.0, 26.0])
    # Every cell is the sheet's own size, and the frame scales on the sheet.
    assert np.allclose(frame.cell_width_km, 2.0) and np.allclose(frame.cell_height_km, 2.0)
    assert np.allclose(frame.cell_area_km2, 4.0)
    assert frame.scaled(2).sheet == sheet
    # Past the edge of a sheet that is not a torus a point reads the edge.
    lat, lon = frame.inverse_km(np.array([1.0e5]), np.array([1.0e5]))
    assert 89.99 < lat[0] < 90.0 and 179.99 < lon[0] < 180.0


def test_a_frame_on_a_torus_comes_round_the_other_side():
    sheet = Sheet(6000.0, 4000.0, wraps=True)
    frame = LAEAFrame(0.0, 179.0, 1.0, 10, 10, sheet.radius_km, sheet=sheet)
    lat, lon = frame.inverse_km(np.array([100.0]), np.array([0.0]))
    # 179 degrees and six more is 185: round the seam to -175.
    assert lon[0] == pytest.approx(-175.0)
    # The nearest way round: a point just across the seam is just east.
    x, _y = frame.forward_km(np.array([0.0]), np.array([-179.0]))
    assert x[0] == pytest.approx(2.0 / 360.0 * 6000.0)


def test_a_globe_frame_is_untouched():
    assert current_sheet() is None
    frame = LAEAFrame(45.0, 10.0, 5.0, 20, 20, 6371.0)
    assert frame.sheet is None
    x, y = frame.forward_km(np.array([46.0]), np.array([10.0]))
    assert x[0] == pytest.approx(0.0, abs=1e-9) and 110.0 < y[0] < 113.0


def test_a_region_is_framed_on_the_sheet_and_held_to_it(flat_world):
    from world import region_maps as rm
    from world.flat_closer import sheet_for
    sheet = sheet_for(flat_world)
    assert sheet == Sheet(6000.0, 3000.0)
    with measuring(sheet):
        spec = rm.build_spec(flat_world, {"kind": "centre", "lat": 0, "lon": 0, "width": 300,
                                          "height": 200, "unit": "km"})
        assert spec["frame"]["projection"] == "flat_sheet"
        assert spec["frame"]["sheet"] == {"width_km": 6000.0, "height_km": 3000.0, "wraps": False}
        assert spec["frame"]["bounds_km"] == [-150.0, 150.0, -100.0, 100.0]
        # A rectangle in frame degrees is centred on its box, straight km.
        rect = rm.shape_of(flat_world, rm.clean_extent(
            {"kind": "rectangle", "west": -10, "east": 10, "south": 20, "north": 30}))
        assert (rect.lat0, rect.lon0) == (25.0, 0.0)
        assert rect.bounds_km == pytest.approx((-6000 / 36, 6000 / 36, -3000 / 36, 3000 / 36))
        # Past the sheet's edge the outline is held to the sheet.
        edge = rm.shape_of(flat_world, rm.clean_extent(
            {"kind": "centre", "lat": 89, "lon": 0, "width": 400, "height": 400, "unit": "km"}))
        assert edge.bounds_km[3] == pytest.approx(1500.0 - 89 / 180 * 3000.0)
        # Its levels are the globe's nested steps.
        plan = rm.plan_level(flat_world, spec, "standard")
        assert plan["steps"][0].frame.sheet == sheet
        assert plan["steps"][0].frame.cell_km < rm.world_cell_km(plan["grid"])


def test_the_world_grid_of_a_flat_world_is_its_sheet(flat_world):
    from world.field_source import WorldFieldSource
    grid = WorldFieldSource(flat_world).frame.grid
    assert getattr(grid, "plane", False)
    assert grid.width_km == pytest.approx(6000.0)


def test_continents_are_framed_on_the_sheet(flat_world):
    from world import continents as cn
    listing = cn.list_continents(flat_world)
    assert listing["continents"], "the sheet's large landmasses are continents"
    row = listing["continents"][0]
    assert row["frame"]["projection"] == "flat_sheet"
    assert row["frame"]["sheet"]["width_km"] == pytest.approx(6000.0)
    cf = cn.frame_continent(flat_world, row["number"])
    assert cf.frame.sheet is not None and cf.tiles


def test_a_continent_is_built_finer_and_keeps_the_worlds_ground(flat_world):
    from world import continent_generation as cg
    from world import continents as cn
    from world.flat_closer import sheet_for
    number = cn.list_continents(flat_world)["continents"][0]["number"]
    with measuring(sheet_for(flat_world)):
        record = cg.generate(flat_world, number, workers=1)
        assert record["status"] == "generated"
        frame = cn.frame_continent(flat_world, number).frame
        got = cg.generated_fields(flat_world, number, ["elevation", "temp_annual"])
    with np.load(os.path.join(flat_world, "world_data.npz")) as data:
        height, width = data["elevation"].shape
        rows = np.clip(((90 - frame.lat_deg) / 180 * height).astype(int), 0, height - 1)
        cols = np.clip(((frame.lon_deg + 180) / 360 * width).astype(int), 0, width - 1)
        for name in ("elevation", "temp_annual"):
            ours = np.asarray(got[name], dtype=float).ravel()
            world = np.asarray(data[name], dtype=float)[rows, cols].ravel()
            assert np.corrcoef(ours, world)[0, 1] > 0.9, name


def test_the_flat_figures_leave_out_what_the_sheet_does_not_save(flat_world, tmp_path):
    from world.flat_closer import missing_figures
    assert {"currents", "tides"} <= set(missing_figures(flat_world))
    assert missing_figures(str(tmp_path)) == frozenset()


def test_the_route_guard_measures_closer_maps_on_the_sheet(flat_world, tmp_path):
    from studio_routes.flat_worlds import Measured, intercept
    from studio_routes.world_read import WORLD_READ_ROUTES
    root = os.path.dirname(flat_world)
    name = os.path.basename(flat_world)
    answer = intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/{name}/region-maps",
                       None, root)
    assert isinstance(answer, Measured) and answer.sheet == Sheet(6000.0, 3000.0)
    seen = []
    assert answer.run(lambda *a, **k: seen.append(current_sheet()) or "ran", (), {}) == "ran"
    assert seen == [answer.sheet] and current_sheet() is None
    # A job's runner is measured on its own thread too.
    launched = []
    context = {"launch": lambda spec: launched.append(spec) or ({}, 202)}

    def route(*_args, context=None, **_kwargs):
        from world.jobs import JobLaunch
        return context["launch"](JobLaunch(world_id=name, seed=1, preset="balanced",
                                           first_line="", first_step="",
                                           runner=lambda handle: current_sheet()))
    answer.run(route, (), {"context": context})
    assert launched[0].runner(None) == answer.sheet
    # A globe passes as it always did.
    os.makedirs(tmp_path / "globe-one", exist_ok=True)
    assert intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/globe-one/region-maps",
                     None, str(tmp_path)) is None


def test_the_closer_maps_routes_answer_a_flat_world(flat_world):
    from studio_routes.registry import dispatch_world_read_route
    root = os.path.dirname(flat_world)
    name = os.path.basename(flat_world)
    listing = dispatch_world_read_route(f"/api/worlds/{name}/continents", query={},
                                        worlds_root=root)
    assert listing.status == 200 and listing.body["continents"]
    regions = dispatch_world_read_route(f"/api/worlds/{name}/region-maps", query={},
                                        worlds_root=root)
    assert regions.status == 200


def test_a_region_world_is_searched_for_on_a_flat_host(flat_world):
    from world import region_worlds as rw
    size = rw.clean_size({"width": 300, "height": 300, "unit": "km"})
    found = rw.search(flat_world, size, "a coast", "polar", count=4)
    assert found["sheet"]["width_km"] == pytest.approx(6000.0)
    assert found["candidates"]
    for row in found["candidates"]:
        # Every window lies on the sheet, a half window inside its edge.
        assert abs(row["lon"]) <= 180.0 - 150.0 / 6000.0 * 360.0 + 1e-6
        assert abs(row["lat"]) <= 90.0 - 150.0 / 3000.0 * 180.0 + 1e-6
        assert row["preview"].startswith("data:image/")
        # A sheet has no latitude band to meet.
        assert "latitude" not in row["meets"]


def test_a_flat_hosts_sheet_holds_its_region():
    from studio_routes.flat_worlds import region_host_settings
    from world import region_worlds as rw
    size = rw.clean_size({"width": 3000, "height": 3000, "unit": "km"})
    settings = region_host_settings({"settings": {"flat_edge": "wrap"}}, size)
    assert settings["world_shape"] == "flat" and settings["flat_edge"] == "wrap"
    assert settings["flat_width_km"] == pytest.approx(9000.0)
    assert settings["flat_height_km"] == pytest.approx(9000.0)
    small = rw.clean_size({"width": 50, "height": 50, "unit": "mi"})
    assert region_host_settings({}, small)["flat_width_km"] == pytest.approx(6000.0)
