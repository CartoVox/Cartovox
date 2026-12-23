"""A journey along a line the author draws (world/travel_drawn.py)."""

from __future__ import annotations

import json
import math
import types

import numpy as np
import pytest

from professionalization_world import _lat, _lon, build_professionalization_world
from test_region_travel import _pair, region_world  # noqa: F401
from test_region_peoples import small_levels  # noqa: F401
from world import region_peoples as rp, region_travel as rt, travel, travel_drawn as td
from world.region_travel_drawn import solve_drawn
from world.travel import solve_travel_route
from world.travel_geometry import SheetTravelGrid, TravelGrid
from world.travel_ground import SAILING_FACTOR_BOUNDS

RADIUS_KM = 6100.0
WEST, EAST = (_lon(8), _lat(12)), (_lon(28), _lat(12))


@pytest.fixture
def world(tmp_path):
    return str(build_professionalization_world(tmp_path))


def _drawn(world, points, mode="foot", **options):
    return solve_travel_route(world, "", "", mode, drawn=points, **options)


def _crossed(result):
    return {row["kind"]: row for row in result["drawn"]["crossings"]}


def _haversine(points, radius):
    total = 0.0
    for (lon0, lat0), (lon1, lat1) in zip(points, points[1:]):
        a, b = math.radians(lat0), math.radians(lat1)
        half = (math.sin((b - a) / 2) ** 2
                + math.cos(a) * math.cos(b) * math.sin(math.radians(lon1 - lon0) / 2) ** 2)
        total += 2 * radius * math.asin(math.sqrt(half))
    return total


def test_the_found_route_drawn_by_hand_takes_the_same_time(world):
    found = solve_travel_route(world, "C1", "s1", "foot")
    drawn = _drawn(world, [WEST, EAST])
    for key in ("distance_km", "travel_days", "effective_distance_km"):
        assert drawn[key] == pytest.approx(found[key], rel=0.002), key
    for key in ("road_share", "river_crossings", "border_crossings", "route_kinds", "border_legs"):
        assert drawn[key] == found[key], key
    assert (drawn["start"]["name"], drawn["end"]["name"]) == ("Westhaven", "Eastmere")
    assert drawn["drawn"]["crossings"] == [] and drawn["alternatives"] == []
    assert drawn["journal"] and drawn["supplies"] and drawn["elevation_profile"]
    json.dumps(drawn)


def test_nothing_is_searched_for_a_drawn_line(world, monkeypatch):
    def refuse(*_args, **_options):
        raise AssertionError("a drawn line runs no search")
    monkeypatch.setattr(travel, "_astar", refuse)
    monkeypatch.setattr(travel, "travel_router", refuse)
    for mode in ("foot", "ship", "riverboat", "dragon"):
        assert _drawn(world, [WEST, (0.0, 40.0), EAST], mode)["travel_days"] > 0


def test_the_line_is_handed_back_exactly_as_drawn(world):
    points = [WEST, (-90.123456, 11.5), (-70.5, 33.25), EAST]
    result = _drawn(world, points)
    route = result["route"]["coordinates"]
    assert result["drawn"]["points"] == [list(p) for p in points]
    at = [route.index([round(lon, 6), round(lat, 6)]) for lon, lat in points]
    assert at == sorted(at) and at[0] == 0 and at[-1] == len(route) - 1
    # Every point between two drawn ones lies on the straight line between them.
    for (lon0, lat0), (lon1, lat1), a, b in zip(points, points[1:], at, at[1:]):
        for lon, lat in route[a:b + 1]:
            share = (lon - lon0) / (lon1 - lon0)
            assert lat == pytest.approx(lat0 + (lat1 - lat0) * share, abs=1e-4)
    assert result["distance_km"] == pytest.approx(
        _haversine(route, RADIUS_KM), rel=0.002)
    assert len(route) <= td.ROUTE_POINTS


def test_open_sea_on_foot_goes_by_ship_and_the_result_says_so(world):
    # Off the west coast and back: the walk ashore, the sea between.
    result = _drawn(world, [WEST, (-170.0, _lat(12)), (-170.0, _lat(20)), (_lon(8), _lat(17))])
    sea = _crossed(result)["sea"]
    assert set(_crossed(result)) == {"sea"} and sea["by"] == "ship"
    assert sea["km_day"] == pytest.approx(175.0, rel=0.05)
    assert 0.0 < sea["km"] < result["distance_km"]
    assert sea["days"] < result["travel_days"]
    # The stretch is on the line, for the map to mark.
    assert all(len(stretch) >= 2 for stretch in sea["stretches"])
    assert any("by boat" in str(entry["text"]) for entry in result["journal"])
    # The sea floor is not a climb.
    assert result["elevation_profile"]["lowest_m"] >= 0


def test_a_ship_drawn_over_land_is_walked_there(world):
    land = _crossed(_drawn(world, [(-170.0, _lat(10)), (_lon(16), _lat(10))], "ship"))["land"]
    assert land["by"] == "foot" and land["km_day"] <= 27.0


def test_a_lake_and_a_high_peak_have_their_own_assumptions(world):
    path = f"{world}/world_data.npz"
    with np.load(path, allow_pickle=False) as archive:
        fields = {key: np.asarray(archive[key]) for key in archive.files}
    fields["lake"] = fields["lake"].copy()
    fields["lake"][9, 10:13] = True
    fields["elevation"] = fields["elevation"].copy()
    fields["elevation"][9, 22:24] = 6000.0
    np.savez_compressed(path, **fields)
    points = [(_lon(8), _lat(9)), (_lon(28), _lat(9))]
    lake = _crossed(_drawn(world, points))["lake"]
    assert lake["by"] == "riverboat" and lake["km_day"] == pytest.approx(45.0, rel=0.01)
    peaks = _crossed(_drawn(world, points, "griffon"))["peaks"]
    assert peaks["by"] == "griffon" and peaks["km"] > 0
    assert "peaks" not in _crossed(_drawn(world, points, "dragon"))


@pytest.mark.parametrize("points", [[(170.0, 5.0), (-170.0, 5.0)], [(-170.0, 5.0), (170.0, 5.0)]])
def test_a_line_over_the_date_line_goes_the_short_way(world, points):
    result = _drawn(world, points, "ship")
    assert result["distance_km"] == pytest.approx(20.0 / 360.0 * 2 * math.pi * RADIUS_KM, rel=0.01)
    route = result["route"]["coordinates"]
    # The map's two edges are both on the line, so it is drawn to each.
    seam = [i for i, (lon, _lat_) in enumerate(route) if abs(lon) == 180.0]
    assert len(seam) == 2 and seam[1] == seam[0] + 1
    assert route[seam[0]][0] == -route[seam[1]][0] and route[seam[0]][0] * points[0][0] > 0


def test_a_short_line_within_one_cell_still_has_its_own_length(world):
    result = _drawn(world, [WEST, (WEST[0] + 0.5, WEST[1])])
    assert result["distance_km"] == pytest.approx(0.5 / 360 * 2 * math.pi * RADIUS_KM, rel=0.02)
    assert result["travel_days"] > 0 and result["journal"]


def test_an_end_away_from_any_settlement_is_named_plainly(world):
    result = _drawn(world, [WEST, (0.0, -80.0)], "ship")
    assert result["end"]["id"] == "drawn:end" and str(result["end"]["name"]) == "End of the line"
    assert result["end"]["i18n"]["name"]["key"] == "End of the line"
    # The mark stands where the line ends, not at a town.
    assert (result["end"]["lon"], result["end"]["lat"]) == (0.0, -80.0)
    near = td.line_end("start", 1.0, 2.0, [{"id": "a", "name": "Arn"}], lambda rows: [120.0])
    assert str(near["name"]) == "Near Arn" and near["id"] == "drawn:start"


@pytest.mark.parametrize("points", [None, [], [WEST], [WEST, WEST], "line", [[1, 2], [3]],
                                    [[1, 2], [float("nan"), 3]], [[0, 0], [0, 95]],
                                    [[i / 10, 0] for i in range(td.MAX_POINTS + 1)]])
def test_a_line_that_is_no_line_is_refused_plainly(points):
    with pytest.raises(ValueError) as refused:
        td.drawn_points(points)
    assert hasattr(refused.value.args[0], "message")


def test_a_flight_and_a_boat_feel_the_way_the_line_runs(world):
    # The fixture's wind and current both run east.
    low, high = SAILING_FACTOR_BOUNDS
    for mode in ("griffon", "ship"):
        east = _drawn(world, [(-10.0, 60.0), (30.0, 60.0)], mode)
        west = _drawn(world, [(30.0, 60.0), (-10.0, 60.0)], mode)
        assert east["travel_days"] < west["travel_days"]
        assert west["travel_days"] / east["travel_days"] <= high / low
    # A slanting line meets a slanting share of the wind, not a staircase's.
    grid = TravelGrid(48, 24, 6371.0)
    slant = td.draw_line(grid, [(0.0, 0.0), (40.0, 40.0)]).path
    assert np.allclose(np.hypot(*slant.bearings.T), 1.0)
    assert (slant.bearings[:, 0] > 0.5).all() and (slant.bearings[:, 1] > 0.5).all()


def test_a_ringworlds_sheet_wraps_along_its_length_and_not_over_its_rims():
    ring = SheetTravelGrid(200, 20, 50.0, wraps=True, wraps_y=False)
    over = td.draw_line(ring, [(176.4, 0.0), (-176.4, 0.0)])
    assert over.km == pytest.approx(200.0, rel=0.001)
    assert {198, 199, 0, 1} <= {col for _row, col in over.path} <= {197, 198, 199, 0, 1, 2}
    across = td.draw_line(ring, [(0.0, 89.0), (0.0, -89.0)])
    assert across.km == pytest.approx(178.0 / 180.0 * 20 * 50.0, rel=0.001)
    doughnut = SheetTravelGrid(200, 20, 50.0, wraps=True, wraps_y=True)
    short = td.draw_line(doughnut, [(0.0, 81.0), (0.0, -81.0)])
    assert short.km == pytest.approx(18.0 / 180.0 * 20 * 50.0, rel=0.001)
    assert [0.0, 90.0] in short.coordinates() and [0.0, -90.0] in short.coordinates()


def test_the_line_and_its_parts_add_up():
    line = td.draw_line(TravelGrid(360, 180, 6371.0), [(3.2, 11.0), (17.0, 20.3), (17.0, 2.0), (3.0, 2.5)])
    path = line.path
    assert path.edge_km.sum() == pytest.approx(line.km)
    assert path.cell_km().sum() == pytest.approx(line.km)
    head, tail = path.part(0, 6), path.part(5)
    assert len(head) + len(tail) == len(path) + 1
    assert head.edge_km.sum() + tail.edge_km.sum() == pytest.approx(line.km)
    # Each cell beside the next: no cell the line runs through is missed.
    for (r0, c0), (r1, c1) in zip(path, path[1:]):
        assert abs(r1 - r0) <= 1 and abs(c1 - c0) <= 1


# ---------------------------------------------------------------------------
# On a region's own ground
# ---------------------------------------------------------------------------

def test_a_regions_route_drawn_by_hand_takes_about_the_same_time(region_world):  # noqa: F811
    world, rid = region_world
    a, b = _pair(rp.read(str(world), rid, "standard"))
    found = rt.solve(str(world), a["id"], b["id"], "foot")
    drawn = solve_drawn(str(world), found["route"]["coordinates"], "foot")
    assert drawn["distance_km"] == pytest.approx(found["distance_km"], rel=0.12)
    assert drawn["travel_hours"] == pytest.approx(found["travel_hours"], rel=0.25)
    assert (drawn["start"]["id"], drawn["end"]["id"]) == (a["id"], b["id"])
    assert len(drawn["route"]["fractions"]) == len(drawn["route"]["coordinates"])
    json.dumps(drawn)
    assert drawn["start"]["nearest"]["id"] == a["id"] and drawn["end"]["nearest"]["at"]

    # A scene between the two places is measured along the same line.
    from world.manuscript.journeys import RouteReader
    ends = [{"kind": "regionplaces", "id": f"regionplaces:{row['id']}", "name": row["name"]} for row in (a, b)]
    points = drawn["drawn"]["points"]
    read = RouteReader(str(world), None).read(*ends, "foot", drawn=points, season="annual")
    assert read["result"]["distance_km"] == drawn["distance_km"] and read["params"]["drawn"] == points
    assert read["params"]["scope"] == "region"


def test_a_line_is_drawn_and_a_way_found_on_the_back_of_a_two_sided_disc(region_world, monkeypatch):  # noqa: F811
    from test_region_maps import EXTENT, _room
    from world import region_generation as rg, region_maps as rm, region_sheet
    world, front = region_world
    # Another region of the globe stands for the back, a separate map of its own.
    back = rm.create_region(str(world), {**EXTENT, "lon": 178.5}, "The far side", room=_room())["id"]
    rg.generate(str(world), back, "standard", workers=1, room=_room())
    rp.build(str(world), back, "standard")
    monkeypatch.setattr(rt, "_back_face", lambda _world: {"region": back, "front": front})

    catalog = rt.catalog(str(world))
    assert catalog["faces"]["front"] == catalog["frame"] != catalog["faces"]["back"]
    a, b = _pair(rp.read(str(world), back, "standard"))
    found = rt.solve(str(world), "back:" + a["id"], "back:" + b["id"], "foot")
    drawn = solve_drawn(str(world), found["route"]["coordinates"], "foot", face="back")
    for result in (found, drawn):
        assert (result["face"], result["region"]) == ("back", back)
        assert (result["start"]["id"], result["end"]["id"]) == ("back:" + a["id"], "back:" + b["id"])
    assert drawn["distance_km"] == pytest.approx(found["distance_km"], rel=0.12)
    # The front's own journeys do not name a side, and the pictures differ.
    assert "face" not in solve_drawn(str(world), [(row["lon"], row["lat"]) for row in _pair(
        rp.read(str(world), front, "standard"))], "foot")
    sheets = [region_sheet.render(str(world), size=1024, face=face) for face in ("front", "back")]
    assert sheets[0] != sheets[1]

    # The back's places are the manuscript's too: a scene starts there, and
    # its journey is measured on the back's ground.
    from world import gazetteer as gz
    from world.manuscript.handoff import review_scene_start
    from world.manuscript.journeys import RouteReader
    from world.place_finder import catalog as finder
    monkeypatch.setattr(gz, "_back_home", lambda _world: (back, "standard"))
    gz._INDEX_CACHE.clear()
    rows = {row["id"]: row for row in gz.build_gazetteer_index(str(world))["entries"]}
    ends = [rows[f"regionplaces:back:{row['id']}"] for row in (a, b)]
    assert [row["name"] for row in ends] == [a["name"], b["name"]]
    assert all("back of the disc" in row["subtitle"] for row in ends)
    assert not any("back of the disc" in row["subtitle"] for key, row in rows.items()
                   if row["kind"] == "regionplaces" and ":back:" not in key)
    review = review_scene_start(str(world), ends[1]["id"])
    assert review["place"]["id"] == ends[1]["id"] and review["place"]["name"] == b["name"]
    reader = RouteReader(str(world))
    for line, distance in ((None, found["distance_km"]), (found["route"]["coordinates"], drawn["distance_km"])):
        kept = reader.read(*ends, "foot", season="annual", drawn=line)
        assert kept["status"] == "available", kept
        assert kept["result"]["face"] == "back" and kept["result"]["distance_km"] == distance
    # Its dossier is the back's own, and every place it names is on the back.
    dossier = gz.build_gazetteer_entry(str(world), ends[1]["id"])
    assert dossier["name"] == b["name"] and dossier["region_map"] == f"{back}:standard"
    assert dossier["neighbours"] and all(n["id"].startswith("regionplaces:back:") for n in dossier["neighbours"])
    for row in [*dossier["neighbours"], *dossier["related"]]:
        if row["id"].startswith("region"):
            assert rows[row["id"]]["name"] == row["name"]
    listed = {row["id"]: row for row in finder(str(world))["entries"]}
    assert listed[ends[1]["id"]]["region_map"] == f"{back}:standard"
    assert listed[f"regionplaces:{_pair(rp.read(str(world), front, 'standard'))[0]['id']}"]["region_map"] \
        == f"{front}:standard"


def test_a_world_with_no_back_refuses_a_line_on_it(region_world):  # noqa: F811
    with pytest.raises(rt.RegionTravelError, match="no back"):
        solve_drawn(str(region_world[0]), [(179.0, 2.0), (179.1, 2.0)], "foot", face="back")


def _flat_region(monkeypatch):
    """A 40 x 40 region of 0.5 km cells: sea in the west, a lake, a broad
    river and a cliff between open ground."""
    n, cell = 40, 0.5
    land = np.ones((n, n), bool)
    land[:, :8] = False
    lake = np.zeros((n, n), bool)
    lake[:, 14:18] = True
    river = np.zeros((n, n), bool)
    river[:, 24:26] = True
    z = np.full((n, n), 100.0)
    z[:, 32:] = 1100.0

    class Frame:
        def forward_km(self, lat, lon):
            return np.asarray(lon, float), np.asarray(lat, float)

        def inverse_km(self, x, y):
            return np.asarray(y, float), np.asarray(x, float)
    g = types.SimpleNamespace(
        h=n, w=n, cell_km=cell, x_min_km=0.0, y_max_km=n * cell, elevation=z, land=land, sea=~land,
        lake=lake, dry=land & ~lake, inside=np.ones((n, n), bool), river=river,
        river_width_m=np.where(river, 400.0, 0.0), fields={"temp_annual": np.full((n, n), 12.0)},
        finest=types.SimpleNamespace(frame=Frame()),
        fraction=lambda r, c: [round((c + 0.5) / n, 6), round((r + 0.5) / n, 6)],
        latlon=lambda r, c: ((n - r - 0.5) * cell, (c + 0.5) * cell))
    held = {"g": g, "record": {"places": [{"id": "v1", "name": "Oakham", "class": "village",
                                           "work_cell": [20, 10], "lat": 9.75, "lon": 5.25}]},
            "roads": np.zeros((n, n), np.uint8), "river": river,
            "crossing": np.zeros((n, n), np.uint8), "navigable": lake | river,
            "terrain": np.ones((n, n)), "places": {}, "sky": (23.44, 24.0), "always_day": False}
    from world import region_travel_drawn as rd
    monkeypatch.setattr(rd, "face_region", lambda _world, _face: ("r1", "standard"))
    monkeypatch.setattr(rd, "ground", lambda *_args: held)


def test_a_region_line_says_what_was_assumed_where_the_party_cannot_go(monkeypatch):
    _flat_region(monkeypatch)
    result = solve_drawn("", [(1.0, 10.0), (19.0, 10.0)], "foot")
    crossed = _crossed(result)
    assert set(crossed) == {"sea", "lake", "river", "steep"}
    assert crossed["sea"]["by"] == "ship" and crossed["sea"]["km_hour"] == pytest.approx(7.5, abs=0.1)
    assert crossed["lake"]["by"] == "boat" and crossed["lake"]["km_hour"] == pytest.approx(4.5, abs=0.1)
    assert crossed["river"]["by"] == "ferry" and result["crossing_counts"]["ferry"] == 1
    assert crossed["steep"]["km_hour"] == pytest.approx(1.0, abs=0.1)
    assert [leg["mode"] for leg in result["legs"]] == ["ship", "foot", "boat", "foot"]
    assert result["distance_km"] == pytest.approx(18.0, abs=0.01)
    assert sum(leg["travel_hours"] for leg in result["legs"]) == pytest.approx(result["travel_hours"], abs=0.05)
    assert result["route"]["coordinates"][0] == [1.0, 10.0]


def test_a_region_ship_line_walks_the_land_and_a_line_off_the_map_is_refused(monkeypatch):
    _flat_region(monkeypatch)
    result = solve_drawn("", [(1.0, 10.0), (6.4, 10.0)], "ship")
    assert [leg["mode"] for leg in result["legs"]] == ["ship", "foot"]
    assert _crossed(result)["land"]["by"] == "foot"
    assert str(result["end"]["name"]) == "Near Oakham"
    with pytest.raises(rt.RegionTravelError):
        solve_drawn("", [(1.0, 10.0), (30.0, 10.0)], "foot")


def test_a_campaign_keeps_what_a_journey_was_planned_from_so_travel_can_open_it():
    from world.campaign import _normalise_track
    base = {"id": "track_1", "title": "Over the ice", "coordinates": [[0, 0], [10, 5]]}
    drawn = _normalise_track({**base, "journey": {
        "drawn": [[0, 0], [10, 5]], "mode": "horse", "season": "djf", "party_size": 7, "scope": "planet",
        "stops": [], "year": "", "history_branch": "canon", "camera": {"scale": 3}}})["journey"]
    assert drawn["drawn"] == [[0.0, 0.0], [10.0, 5.0]] and "from" not in drawn and "camera" not in drawn
    assert (drawn["mode"], drawn["season"], drawn["party_size"], drawn["scope"]) == ("horse", "djf", 7, "planet")
    found = _normalise_track({**base, "journey": {
        "from": "C1", "to": "s1", "mode": "foot", "stops": [{"id": "s2", "mode": "ship", "rest_days": 3}]}})["journey"]
    assert (found["from"], found["to"], found["stops"]) == ("C1", "s1", [{"id": "s2", "mode": "ship", "rest_days": 3}])
    # Saved again, it reads the same; a track from elsewhere has none.
    assert _normalise_track({**base, "journey": drawn})["journey"] == drawn
    for broken in (None, {}, {"from": "C1"}, {"drawn": [[0, 0]]}, {"drawn": "x"}, [1]):
        assert _normalise_track({**base, "journey": broken})["journey"] is None
