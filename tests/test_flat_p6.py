"""Flat worlds P6 (docs/design/flat-worlds.md section 12): the author's own
peoples, natural regions, and the readers that measured a sphere."""

import dataclasses
import json
import math
import os
import shutil

import numpy as np
import pytest

from world.config import PlanetConfig


def _cfg(folder, **kw):
    values = dict(width=180, height=90, world_shape="flat", seed=5, out_dir=str(folder))
    values.update(kw)
    return PlanetConfig(**values)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from world.flat_world import build
    root = tmp_path_factory.mktemp("flat-p6")
    cfg = _cfg(root / "flat-one")
    lines = []
    build(cfg, log_callback=lines.append)
    return cfg, str(root), cfg.out_dir, lines


def _read(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------------------
# The sheet's measure
# ---------------------------------------------------------------------------

def test_a_sheet_measures_straight_and_a_globe_has_none():
    from world.planar_grid import PlanarGrid, Sheet, current_sheet, measuring, sheet_of
    sheet = sheet_of(PlanarGrid(150, 100, 40.0))
    assert sheet == Sheet(6000.0, 4000.0, False)
    # A tenth of the frame across is a tenth of the sheet's 6,000 km; north
    # is the sheet's 4,000 km over 180 frame degrees.
    assert sheet.km(0.0, 0.0, 0.0, 36.0) == pytest.approx(600.0)
    assert sheet.km(0.0, 0.0, 45.0, 0.0) == pytest.approx(1000.0)
    assert sheet.cell_km2(100, 150) == pytest.approx(1600.0)
    torus = Sheet(6000.0, 4000.0, True)
    assert torus.km(0.0, -170.0, 0.0, 170.0) == pytest.approx(6000.0 * 20.0 / 360.0)
    assert sheet_of({"world_shape": "flat", "flat_width_km": 3000, "flat_height_km": 2000}) \
        == Sheet(3000.0, 2000.0, False)
    assert sheet_of({"world_shape": "globe"}) is None and sheet_of(None) is None
    assert current_sheet() is None
    with measuring(sheet):
        assert current_sheet() is sheet
    with measuring(None):
        assert current_sheet() is None


def test_provinces_divisions_and_markets_measure_on_the_sheet(built):
    from world import markets, provinces
    from world.planar_grid import Sheet, measuring
    _cfg_, _root, folder, _lines = built
    geometry = _read(folder, "provinces.json")
    assert geometry["provinces"]
    saved = _read(folder, "world_summary.json")
    sheet_w, sheet_h = saved["planet"]["sheet_km"]
    with np.load(os.path.join(folder, "world_data.npz")) as data:
        h, w = data["land"].shape
    cell = sheet_w / w * sheet_h / h
    raster = np.load(os.path.join(folder, "provinces.npz"))
    key = next(name for name in raster.files)
    labels = raster[key]
    first = geometry["provinces"][0]
    # Every cell the same size: a province's area is its cells' count.
    assert first["area_km2"] == pytest.approx(int((labels == 0).sum()) * cell, rel=0.01)
    lore = _read(folder, "world_lore.json")
    assert all(row.get("sheet") == [sheet_w, sheet_h, False] for row in lore["markets"])
    a, b = {"lat": 0.0, "lon": 0.0}, {"lat": 0.0, "lon": 36.0}
    assert provinces._gc_km(a, b, 6371.0) == pytest.approx(6371.0 * math.radians(36.0))
    assert provinces._gc_km(a, b, 6371.0, Sheet(6000.0, 4000.0)) == pytest.approx(600.0)
    assert markets._km(a, b, 6371.0) == pytest.approx(6371.0 * math.radians(36.0))
    with measuring(Sheet(6000.0, 4000.0)):
        assert markets._km(a, b, 6371.0) == pytest.approx(600.0)


def test_cool_country_is_read_from_the_hearths_warmth_on_a_sheet():
    from world.lore import culture_archetype
    kind = "rain-fed agrarian heartland"
    cold_south = {"lat": -10.0, "precip_mm": 900.0, "elevation_m": 100.0, "temp_annual_c": 4.0,
                  "coast_distance_km": 900.0, "biome": "Temperate Grassland"}
    warm_north = dict(cold_south, lat=70.0, temp_annual_c=18.0)
    assert culture_archetype(kind, cold_south, by_temperature=True).startswith("cool-country")
    assert not culture_archetype(kind, warm_north, by_temperature=True).startswith("cool-country")
    # A globe keeps reading its latitude.
    assert culture_archetype(kind, warm_north).startswith("cool-country")
    assert not culture_archetype(kind, cold_south).startswith("cool-country")


# ---------------------------------------------------------------------------
# Natural regions
# ---------------------------------------------------------------------------

def test_the_natural_regions_are_measured_named_and_saved(built):
    _cfg_, _root, folder, lines = built
    report = _read(folder, "physiography.json")
    regions = report["regions"]
    assert regions and all(row.get("name") for row in regions)
    with np.load(os.path.join(folder, "world_data.npz")) as data:
        region_map = data["physiographic_region"]
        land = data["land"].astype(bool)
    assert (region_map[land] >= 0).all() and not (region_map[~land] >= 0).any()
    # The regions' land adds up to the land, every cell one size.
    assert sum(row["area_km2"] for row in regions) == pytest.approx(report["land_area_km2"], rel=1e-3)
    summary = _read(folder, "world_summary.json")
    links = summary["natural_region_links"]
    assert any(row["realms"] for row in links.values())
    assert any("natural regions named" in line for line in lines)
    names = _read(folder, "world_names.generated.json")
    assert (names.get("etymology") or {}).get("physiography")


def test_the_regions_join_the_sheets_edges_only_on_a_torus():
    from world.physiography import _label, _neighbour_pairs, local_relief, region_anchors
    from world.planar_grid import PlanarGrid
    mask = np.zeros((6, 10), dtype=bool)
    mask[:, 0] = mask[:, 9] = True
    sheet, torus = PlanarGrid(10, 6, 50.0), PlanarGrid(10, 6, 50.0, edge="wrap")
    assert len(_label(sheet, mask)[1]) == 2
    assert len(_label(torus, mask)[1]) == 1
    labels = np.where(mask, np.where(np.arange(10) < 5, 0, 1)[None, :], -1)
    assert (0, 1) in _neighbour_pairs(labels)
    assert (0, 1) not in _neighbour_pairs(labels, wraps=False)
    # A peak on the west edge raises no relief on the east edge of a sheet.
    elevation = np.zeros((6, 10))
    elevation[:, 0] = 3000.0
    assert local_relief(sheet, elevation)[:, 9].max() == 0.0
    assert local_relief(torus, elevation)[:, 9].max() > 0.0
    anchors = region_anchors([{"id": "a"}], np.zeros((6, 10), dtype=int), wraps=False)
    assert anchors["a"][1] not in (0, 9)


def test_own_regions_on_a_sheet_measure_the_sheets_cells():
    from world.own_regions import Ground, SheetGround
    from world.planar_grid import Sheet
    land = np.ones((40, 60), dtype=bool)
    natural = np.full((40, 60), -1)
    sheet = SheetGround(land, natural, Sheet(6000.0, 4000.0))
    assert np.allclose(sheet.areas(), 100.0 * 100.0)
    # A 300 km brush high on the sheet reaches as far east as north (a
    # globe's frame stretches it east-west there).
    painted = sheet.brush([[0.0, 60.0]], 300.0)
    rows, cols = np.nonzero(painted)
    assert cols.max() - cols.min() == rows.max() - rows.min()
    globe = Ground(land, natural, 1000.0)
    rows, cols = np.nonzero(globe.brush([[0.0, 60.0]], 300.0))
    assert cols.max() - cols.min() > rows.max() - rows.min()


# ---------------------------------------------------------------------------
# The author's own peoples
# ---------------------------------------------------------------------------

def test_the_roster_drawn_roads_and_walls_reach_a_flat_rebuild(built, tmp_path):
    from world.flat_world import build
    from world.manifest import atomic_write_json
    from world.nation_brief import save_roster
    cfg, _root, folder, _lines = built
    copy = tmp_path / "authored"
    shutil.copytree(folder, copy)
    before = _read(copy, "world_summary.json")
    town, other = before["towns"][10], before["towns"][40]
    save_roster(str(copy), {"realms": [{
        "name": "Ostmark", "capital": "Highgate",
        "homeland": {"lat": town["lat"], "lon": town["lon"], "radius_km": 400, "pinned": True}}]})
    line = [[town["lon"], town["lat"]], [other["lon"], other["lat"]]]
    atomic_write_json(os.path.join(copy, "overrides.json"), {"feature_removals": [
        {"domain": "settlement", "action": "draw", "feature_type": "road", "id": "road-a",
         "points": line},
        {"domain": "settlement", "action": "draw", "feature_type": "wall", "id": "wall-a",
         "points": line, "name": "The Long Dyke"}]})
    lines = []
    build(dataclasses.replace(cfg, out_dir=str(copy)), log_callback=lines.append)
    after = _read(copy, "world_summary.json")
    founded = next(index for index, rec in enumerate(after["cradles"], 1)
                   if rec.get("nation_realm_id"))
    assert after["names"]["realms"][f"C{founded}"] == "Ostmark"
    assert after["names"]["cities"][f"C{founded}"] == "Highgate"
    seat = after["cradles"][founded - 1]
    assert (seat["row"], seat["col"]) == (town["row"], town["col"])
    report = _read(copy, "nation_brief_report.json")
    assert report["counts"]["satisfied"] == 1
    edits = after["feature_edits"]["settlement"]
    assert {row["feature_type"]: row["status"] for row in edits} == {"road": "applied",
                                                                     "wall": "applied"}
    walls = _read(copy, "walls.json")
    wall = walls["walls"][0] if isinstance(walls, dict) else walls[0]
    sheet_w, sheet_h = after["planet"]["sheet_km"]
    straight = math.hypot((other["lon"] - town["lon"]) / 360.0 * sheet_w,
                          (other["lat"] - town["lat"]) / 180.0 * sheet_h)
    assert wall["length_km"] == pytest.approx(straight, rel=0.01)
    assert any("realm roster" in text for text in lines)


def test_a_homeland_disc_and_a_moved_city_are_straight_on_the_sheet():
    from world.drawn_rivers import _grid_km
    from world.nation_brief import point_distance_km
    from world.planar_grid import PlanarGrid
    grid = PlanarGrid(60, 40, 100.0)
    distance = point_distance_km(grid, 0.0, 0.0)
    east, north = grid.offsets_km(*grid.frame_point(0.0, 0.0))
    assert np.allclose(distance, np.hypot(east, north))
    assert _grid_km(grid, 0.0, 0.0, 0.0, 36.0) == pytest.approx(600.0)


def test_the_route_guard_opens_the_regions_and_nations_and_rebuilds_their_edits(built):
    from studio_routes.flat_worlds import FLAT_JOBS, Measured, intercept
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES
    _cfg_, root, folder, _lines = built
    world_id = os.path.basename(folder)

    def opened(answer):
        # Passed through, or run the globe's way measured on the sheet (the
        # own regions read a closer map's frame, world/flat_closer.py).
        return answer is None or isinstance(answer, Measured)

    for tail in ("physiography", "physiography/phys_0000", "own-regions", "nations",
                 "nation-brief", "divisions"):
        assert opened(intercept("world_read", WORLD_READ_ROUTES,
                                f"/api/worlds/{world_id}/{tail}", None, root)), tail
    for tail in ("nation-operation", "own-regions", "feature-route-operation"):
        assert opened(intercept("world_actions", WORLD_ACTION_ROUTES,
                                f"/api/worlds/{world_id}/{tail}", None, root)), tail
    assert all(("jobs", action) in FLAT_JOBS for action in ("resimulate", "civilisation", "generated-lore"))


def test_a_flat_resimulate_refuses_ground_edits_and_keeps_the_peoples_edits(built, tmp_path,
                                                                           monkeypatch):
    from studio_routes.flat_world_edits import post_flat_resimulate, run_flat_edits
    from world.override import get_world_overrides
    monkeypatch.setattr("world.manager.rebuild_index", lambda *args, **kw: None)
    cfg, _root, folder, _lines = built
    refused = post_flat_resimulate("x", folder, {"overrides": {"elevation_nudges": [{"lat": 0}]}},
                                   {"launch": lambda job: ({}, 202)})
    assert refused.status == 409 and refused.body["flat_world"] is True
    copy = tmp_path / "edited"
    shutil.copytree(folder, copy)

    class Handle:
        def __init__(self):
            self.done = self.failed = None

        def log(self, _text):
            pass

        def progress(self, *_args):
            pass

        def complete(self, _text, outputs=None):
            self.done = outputs

        def fail(self, exc, _text):
            self.failed = exc

    summary = _read(copy, "world_summary.json")
    town = summary["towns"][3]
    handle = Handle()
    run_flat_edits(handle, str(copy), {"feature_removals": [
        {"domain": "civilization", "feature_type": "settlement", "action": "remove",
         "feature_id": "civilization:settlement:t4", "feature_role": "t4",
         "lat": town["lat"], "lon": town["lon"]}]}, "append")
    assert handle.failed is None, handle.failed
    assert get_world_overrides(str(copy))["feature_removals"]
    assert handle.done["feature_edits"]["civilization"]


# ---------------------------------------------------------------------------
# Travel, trade and towns
# ---------------------------------------------------------------------------

def test_a_journeys_grid_on_a_sheet_is_straight_and_routes_on_the_plane():
    from world.transport_routing import NativeRouter, PlanarRouter
    from world.travel_geometry import SheetTravelGrid, TravelGrid, travel_grid_for, travel_router
    grid = SheetTravelGrid(60, 40, 50.0)
    assert grid.plane and grid.dlat_km == 50.0
    assert float(grid.great_circle_km(grid.xyz[0, 0], grid.xyz[3, 4])) == pytest.approx(250.0)
    assert grid.bearing((10, 10), (10, 11)) == pytest.approx((1.0, 0.0))
    assert grid.bearing((10, 10), (9, 10)) == pytest.approx((0.0, 1.0))
    torus = SheetTravelGrid(60, 40, 50.0, wraps=True)
    assert float(torus.great_circle_km(torus.xyz[5, 0], torus.xyz[5, 59])) == pytest.approx(50.0)
    mask = np.ones((40, 60), dtype=bool)
    assert isinstance(travel_router(grid, mask), PlanarRouter)
    globe = travel_grid_for({"world_shape": "globe"}, 60, 30, 6371.0)
    assert type(globe) is TravelGrid
    assert type(travel_router(globe, np.ones((30, 60), bool), 6371.0)) is NativeRouter
    assert isinstance(travel_grid_for({"world_shape": "flat", "flat_width_km": 3000,
                                       "flat_height_km": 2000}, 60, 40, 6371.0), SheetTravelGrid)


def test_a_sailing_search_on_a_sheet_never_crosses_its_edge():
    from world.decision_routing import sailing_cost_surface
    from world.travel_geometry import SheetTravelGrid
    passable = np.zeros((6, 12), dtype=bool)
    passable[:, :2] = passable[:, -2:] = True
    zeros = np.zeros(passable.shape)
    ones = np.ones(passable.shape)
    sheet = SheetTravelGrid(12, 6, 10.0)
    distance = sailing_cost_surface(passable, ones, zeros, zeros, zeros, zeros, [(2, 0)],
                                    "outbound", 1.0, grid=sheet)[0]
    assert np.isfinite(distance[2, 1]) and not np.isfinite(distance[2, 11])
    torus = SheetTravelGrid(12, 6, 10.0, wraps=True)
    distance, _w, _c, km = sailing_cost_surface(passable, ones, zeros, zeros, zeros, zeros,
                                                [(2, 0)], "outbound", 1.0, grid=torus,
                                                with_km=True)
    assert km[2, 11] == pytest.approx(10.0)


def test_journeys_reach_and_pointcrawls_on_a_flat_world_are_straight_km(built):
    from world import pointcrawl
    from world.travel import solve_travel_route
    from world.travel_inputs import travel_places
    from world.travel_reach import reach
    _cfg_, _root, folder, _lines = built
    places = travel_places(folder)["places"]
    sheet_w, sheet_h = _read(folder, "world_summary.json")["planet"]["sheet_km"]
    start = places[0]
    end = next(place for place in places[1:]
               if solve_travel_route_ok(folder, start["id"], place["id"]))
    route = solve_travel_route(folder, start["id"], end["id"], mode="foot", alternatives=False)
    straight = math.hypot((end["lon"] - start["lon"]) / 360.0 * sheet_w,
                          (end["lat"] - start["lat"]) / 180.0 * sheet_h)
    assert straight * 0.95 <= route["distance_km"] <= straight * 3.0
    assert reach(folder, start["id"], "foot", "annual", 30)["places"] is not None
    crawl = pointcrawl.pointcrawl(folder, realm="")
    assert crawl["nodes"] and crawl["edges"]


@pytest.mark.parametrize("way", ["drawn", "found"])
def test_the_weather_along_a_journey_is_read_on_the_sheet(built, way):
    from studio_routes.world_actions import post_weather_route
    from world.travel import solve_travel_route
    from world.travel_inputs import travel_places
    _cfg_, _root, folder, _lines = built
    if way == "drawn":
        # Out to the sheet's east edge, which is not its west one.
        route = solve_travel_route(folder, "", "", mode="ship", drawn=[[20, 60], [100, 10], [180, -40]])
    else:
        places = [row["id"] for row in travel_places(folder)["places"]]
        end = next(pid for pid in places[1:] if solve_travel_route_ok(folder, places[0], pid))
        route = solve_travel_route(folder, places[0], end, mode="foot", alternatives=False)
    answer = post_weather_route("flat-one", folder, {
        "route": route["route"], "travel_days": route["travel_days"], "mode": route["mode"], "departure_day": 20}, {})
    weather = answer.body
    assert answer.status == 200 and weather["available"]
    assert weather["route_km"] == pytest.approx(route["distance_km"], rel=0.01)
    timeline = weather["chosen"]["timeline"]
    first, last = route["route"]["coordinates"][0], route["route"]["coordinates"][-1]
    assert (timeline[0]["lon"], timeline[0]["lat"]) == pytest.approx(first, abs=0.01)
    assert (timeline[-1]["lon"], timeline[-1]["lat"]) == pytest.approx(last, abs=0.01)
    assert len(weather["sweep"]) == 24 and all(row["wind_ms"] >= 0 for row in timeline)
    # No season names and no midday ground: both are a globe's sun.
    assert not any("northern" in row["date"] or "ground" in row for row in timeline)


def test_a_storm_crosses_a_sheet_in_km_and_ends_at_an_edge_that_joins_no_other():
    from world.planar_grid import Sheet
    sea = Sheet(6000.0, 4000.0)
    lat, lon = sea.step(10.0, 20.0, 300.0, -200.0)
    assert (lat, lon) == pytest.approx((1.0, 38.0))
    assert sea.km(10.0, 20.0, lat, lon) == pytest.approx(math.hypot(300, 200))
    assert sea.step(0.0, 175.0, 200.0, 0.0) is None and sea.step(88.0, 0.0, 0.0, 100.0) is None
    ring = Sheet(6000.0, 4000.0, wraps=True, wraps_y=False)
    assert ring.step(0.0, 175.0, 200.0, 0.0) == pytest.approx((0.0, -173.0))
    assert ring.step(88.0, 0.0, 0.0, 100.0) is None
    assert Sheet(6000.0, 4000.0, wraps=True).step(88.0, 0.0, 0.0, 100.0) == pytest.approx((-87.5, 0.0))


def test_the_years_storms_move_as_far_a_day_as_their_wind_carries_them(tmp_path):
    from world.flat_world import build
    from world.planar_grid import sheet_of
    from world.weather_events import weather_events
    folder = str(tmp_path / "windy")
    build(_cfg(folder, flat_wind_turn_deg=30), log_callback=lambda *_: None)
    sheet = sheet_of(folder)
    tracks = [event["track"] for event in weather_events(folder, storms_only=True)["events"]]
    steps = [sheet.offsets(a["lat"], a["lon"], b["lat"], b["lon"])
             for track in tracks for a, b in zip(track, track[1:])]
    assert steps
    east = max(abs(float(step[0])) for step in steps)
    # Hundreds of km a day, not the few a frame degree's cap once allowed.
    assert 200.0 < east <= 1010.0


def solve_travel_route_ok(folder, start, end):
    from world.travel import solve_travel_route
    try:
        solve_travel_route(folder, start, end, mode="foot", alternatives=False, brief=True)
    except ValueError:
        return False
    return True


def test_a_flat_town_is_read_and_framed_on_its_sheet(built):
    from world.city_site import city_site
    from world.settlement_context import settlement_context
    from world.trade_flows import commodity_sheet, draw_png
    _cfg_, _root, folder, _lines = built
    context = settlement_context(folder, "flat-one", "C1", "annual")
    assert context["context"]["source"]["settlement_id"] == "C1"
    site = city_site(folder, "flat-one", "C1")
    assert site["format"] == "cartovox-city-site"
    goods = commodity_sheet(folder)["goods"]
    if goods:
        from io import BytesIO
        from PIL import Image
        picture = Image.open(BytesIO(draw_png(folder, goods[0]["id"], 600)))
        sheet_w, sheet_h = _read(folder, "world_summary.json")["planet"]["sheet_km"]
        assert picture.size[1] == pytest.approx(600 * sheet_h / sheet_w, abs=2)


def test_the_route_guard_opens_travel_trade_and_towns(built):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES
    _cfg_, root, folder, _lines = built
    world_id = os.path.basename(folder)
    for tail in ("travel/distances", "travel/reach", "travel/pointcrawl", "trade-flows",
                 "price-list", "settlement-context", "town-plans", "places/C1/city-site"):
        assert intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/{world_id}/{tail}",
                         None, root) is None, tail
    for tail in ("travel/route", "travel/itinerary", "city-ground", "weather-year/route"):
        assert intercept("world_actions", WORLD_ACTION_ROUTES, f"/api/worlds/{world_id}/{tail}",
                         None, root) is None, tail


def test_the_realms_of_wild_life_are_drawn_on_the_sheet(built):
    from world.biogeography import _neighbour_pairs, build_realms
    from world.planar_grid import Sheet
    _cfg_, _root, folder, _lines = built
    table = _read(folder, "biogeographic_realms.json")
    assert table["realms"]
    # Named by the part of the sheet they lie in, never a latitude band.
    words = ("Northern", "Southern", "Middle", "North-", "South-")
    assert all(any(word in row["name"] for word in words) for row in table["realms"])
    assert not any("Tropical" in row["name"] or "Boreal" in row["name"] for row in table["realms"])
    with np.load(os.path.join(folder, "world_data.npz")) as data:
        bio = data["bio_realm"]
        land = data["land"].astype(bool)
    assert (bio[land] >= 0).any() and not (bio[~land] >= 0).any()
    assert _read(folder, "world_summary.json")["biogeographic_realms"]["count"] == len(table["realms"])
    # Two strips of land at the sheet's west and east edges are two realms
    # on a sheet and one across a torus's seam.
    land = np.zeros((40, 80), dtype=bool)
    land[5:35, :12] = land[5:35, -12:] = True
    elevation = np.where(land, 200.0, -3000.0)
    apart = build_realms(land, elevation, radius_km=1000.0, sheet=Sheet(8000.0, 4000.0))
    joined = build_realms(land, elevation, radius_km=1000.0, sheet=Sheet(8000.0, 4000.0, True))
    assert len(apart["realms"]) > len(joined["realms"])
    labels = np.array([[0, -1, 1]])
    assert _neighbour_pairs(labels) and not _neighbour_pairs(labels, wraps=False)


def test_living_history_runs_on_the_sheet(built, tmp_path):
    from studio_routes.flat_worlds import intercept
    from studio_routes.jobs import WORLD_JOB_ROUTES
    from world import history_ground
    from world.living_history import history_eras, run_history
    from world.planar_grid import Sheet, measuring
    _cfg_, root, folder, _lines = built
    assert history_ground.gc_km(0.0, 0.0, 0.0, 36.0, 6371.0) == pytest.approx(
        6371.0 * math.radians(36.0))
    labels = np.array([[0, 1, 2]])
    assert history_ground._east(labels).tolist() == [[1, 2, 0]]
    with measuring(Sheet(6000.0, 4000.0)):
        assert history_ground.gc_km(0.0, 0.0, 0.0, 36.0, 6371.0) == pytest.approx(600.0)
        assert history_ground._east(labels).tolist() == [[1, 2, 2]]
        assert np.allclose(history_ground._cell_area_km2(4, 6, 6371.0), 1000.0 * 1000.0)
    copy = tmp_path / "history"
    shutil.copytree(folder, copy)
    result = run_history(str(copy), {"span": 100})
    assert result["events"] > 0 and result["realms_total"] > 0
    eras = history_eras(str(copy))
    assert eras["end_year"] > eras["start_year"]
    world_id = os.path.basename(folder)
    assert intercept("jobs", WORLD_JOB_ROUTES, f"/api/worlds/{world_id}/history/run", None,
                     root, body={}) is None


def test_render_studio_draws_a_flat_world_on_its_sheet(built, tmp_path):
    from world import map_furniture, render_studio
    _cfg_, _root, folder, _lines = built
    sheet_w, sheet_h = _read(folder, "world_summary.json")["planet"]["sheet_km"]
    layers = ["land", "ocean", "relief", "coastline", "graticule", "scale_bar"]
    plan = render_studio.plan(folder, resolution=600, layers=layers)
    assert plan["resolution"] == {"width": 600, "height": int(round(600 * sheet_h / sheet_w))}
    assert plan["sheet"] == [sheet_w, sheet_h, False]
    assert f"One pixel is {sheet_w / 600:.1f} km" in plan["honesty"]["statement"]
    assert map_furniture.km_per_pixel(plan, 1.0) == pytest.approx(sheet_w / 600)
    window = render_studio.plan(folder, resolution=600, layers=layers,
                                window={"north": 45.0, "south": -45.0, "west": -90.0, "east": 90.0})
    assert window["resolution"]["height"] == int(round(600 * sheet_h / sheet_w))
    out = render_studio.preview(folder, str(tmp_path / "sheet.png"), width=600, layers=layers)
    assert (out["width"], out["height"]) == (600, plan["resolution"]["height"])


def test_flat_authorship_jobs_keep_the_sheet_and_its_written_story(built, tmp_path, monkeypatch):
    from unittest.mock import Mock
    from studio_routes.flat_world_edits import post_flat_civilisation, post_flat_generated_lore
    from world.lore_override import get_lore_overrides, save_lore_overrides
    from world import manager

    _, _, source, _ = built
    world = tmp_path / "written-sheet"
    shutil.copytree(source, world)
    monkeypatch.setattr(manager, "rebuild_index", lambda: None)
    overrides = get_lore_overrides(str(world))
    overrides["story_hooks"]["append"] = [{"title": "A tale on the sheet", "synopsis": "Mine."}]
    save_lore_overrides(str(world), overrides)
    with np.load(world / "world_data.npz") as data:
        ground = data["elevation"].copy()
    for route, body in ((post_flat_generated_lore, {"mode": "none"}),
                        (post_flat_civilisation, {"authored_world": True})):
        jobs = []

        def launch(job):
            jobs.append(job)
            return dict(job.started_response), 200

        assert route(world.name, str(world), body, {"launch": launch}).status == 200
        handle = Mock()
        jobs[0].runner(handle)
        assert not handle.fail.called, handle.fail.call_args
        handle.complete.assert_called_once()
        summary = _read(world, "world_summary.json")
        assert [hook["title"] for hook in summary["lore"]["story_hooks"]] == ["A tale on the sheet"]
    assert not any(summary["names"][key] for key in ("cities", "realms", "tongues", "languages"))
    with np.load(world / "world_data.npz") as data:
        assert np.array_equal(data["elevation"], ground)
