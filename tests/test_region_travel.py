"""Travel on a region world's region (docs/region-worlds.md, R5): journeys
between the region's places on its own ground and roads, in hours and days."""

import math

import numpy as np
import pytest

from tests.test_region_maps import EXTENT, _hashes, small_levels  # noqa: F401
from tests.test_region_peoples import _settled_world
from world import region_peoples as rp
from world import region_travel as rt
from world.region_worlds import record_choice


@pytest.fixture
def region_world(tmp_path, small_levels):  # noqa: F811
    world, rid = _settled_world(tmp_path)
    size = {"width": 140, "height": 120, "unit": "km", "width_km": 140.0, "height_km": 120.0}
    record_choice(str(world), rid, EXTENT["lat"], EXTENT["lon"], size, "standard")
    rp.build(str(world), rid, "standard")
    rt._GROUNDS.clear()
    return world, rid


def _pair(record, classes=("village",), far=8.0, near=60.0):
    """Two places of the classes given, between ``far`` and ``near`` km
    apart in a straight line, joined by a road network group."""
    km = record["work"]["cell_km"]
    rows = [p for p in record["places"] if p["class"] in classes]
    best = None
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            d = math.hypot(a["work_cell"][0] - b["work_cell"][0],
                           a["work_cell"][1] - b["work_cell"][1]) * km
            if far <= d <= near and (best is None or d > best[0]):
                best = (d, a, b)
    assert best, "two places to travel between"
    return best[1], best[2]


def test_the_catalog_lists_the_regions_own_places(region_world):
    world, rid = region_world
    catalog = rt.catalog(str(world))
    record = rp.read(str(world), rid, "standard")
    assert catalog["scope"] == "region" and catalog["region"] == rid
    assert {p["id"] for p in catalog["places"]} == {p["id"] for p in record["places"]}
    assert {"Village", "Hamlet", "Castle"} <= {p["tier"] for p in catalog["places"]}
    assert [m["id"] for m in catalog["modes"]] == ["foot", "horse", "cart", "boat", "ship"]
    for p in catalog["places"]:
        assert {"foot", "horse", "cart"} <= set(p["modes"])
        assert all(0.0 <= v <= 1.0 for v in p["at"])
    assert catalog["frame"]["width"] > 0
    # The planet's four route options, read on the region's roads.
    assert [p["id"] for p in catalog["profiles"]] == ["balanced", "fastest", "safer", "trade"]


def test_a_walk_between_villages_is_plausible_against_the_straight_line(region_world):
    world, rid = region_world
    record = rp.read(str(world), rid, "standard")
    a, b = _pair(record)
    before = _hashes(world)
    walk = rt.solve(str(world), a["id"], b["id"], mode="foot")
    straight = walk["straight_km"]
    # The way is longer than the crow flies, but not absurdly so.
    assert straight <= walk["distance_km"] <= 2.5 * straight + 2.0
    # On foot about 3 to 5 km an hour, a day of eight hours.
    pace = walk["distance_km"] / walk["travel_hours"]
    assert 1.5 <= pace <= 5.6, pace
    assert walk["hours_per_day"] == 8.0
    assert walk["travel_days"] == pytest.approx(walk["travel_hours"] / 8.0, abs=0.02)
    # It keeps to the roads and tracks for much of the way.
    assert walk["road_share"] is not None and walk["road_share"] > 0.3
    coords = walk["route"]["coordinates"]
    assert len(coords) >= 2 and len(walk["route"]["fractions"]) == len(coords)
    assert coords[0] == [a["lon"], a["lat"]] and coords[-1] == [b["lon"], b["lat"]]
    # A horse is quicker and a cart slower over the same ground.
    horse = rt.solve(str(world), a["id"], b["id"], mode="horse")
    cart = rt.solve(str(world), a["id"], b["id"], mode="cart")
    assert horse["travel_hours"] < walk["travel_hours"] < cart["travel_hours"]
    # Mud slows the way.
    spring = rt.solve(str(world), a["id"], b["id"], mode="foot", season="spring")
    assert spring["travel_hours"] > walk["travel_hours"]
    # Nothing is written.
    assert _hashes(world) == before


class _Flat:
    """A synthetic working ground: level land, a river too wide to ford
    running north to south, and one road across it by a crossing."""

    def __init__(self, h=40, w=60, km=0.2, river_col=30, width_m=60.0):
        self.h, self.w, self.cell_km = h, w, km
        self.elevation = np.full((h, w), 100.0)
        self.dry = np.ones((h, w), dtype=bool)
        self.inside = np.ones((h, w), dtype=bool)
        self.sea = np.zeros((h, w), dtype=bool)
        self.river = np.zeros((h, w), dtype=bool)
        self.river[:, river_col] = True
        self.river_width_m = np.where(self.river, width_m, 0.0)
        self.fields = {"temp_annual": np.full((h, w), 10.0),
                       "season_midwinter_temperature": np.full((h, w), -5.0)}

    def latlon(self, r, c):
        return round(-r * 0.002, 5), round(c * 0.002, 5)

    def fraction(self, r, c):
        return [round((c + 0.5) / self.w, 6), round((r + 0.5) / self.h, 6)]


def _held(kind="bridge", width_m=60.0):
    g = _Flat(width_m=width_m)
    record = {"roads": [{"id": "rd1", "rank": "road", "work_path": [[20, 5], [20, 55]]}],
              "crossings": [{"kind": kind, "road": "rd1", "work_cell": [20, 30]}]}
    roads = rt._rasterise_roads(record, (g.h, g.w))
    river = g.river
    return {"g": g, "record": record, "roads": roads, "river": river,
            "crossing": rt._crossing_kinds(record, river, roads),
            "terrain": np.ones((g.h, g.w))}


def test_a_broad_river_is_crossed_by_the_roads_bridge():
    held = _held("bridge")
    g = held["g"]
    path, hours = rt.search(held, "foot", (10, 5), (10, 55))
    cells = [divmod(cell, g.w) for cell in path]
    river_cells = [cell for cell in cells if cell[1] == 30]
    # The only way over is the bridge, on the road's row.
    assert river_cells == [(20, 30)]
    crossings = rt._crossings(held, path)
    assert [x["kind"] for x in crossings] == ["bridge"] and crossings[0]["on_road"]
    # Hours plausible: the way is longer than the straight 10 km, walked at
    # a road's pace and the open ground's.
    km = rt._path_km(g, path)
    assert 10.0 < km < 16.0
    assert km / 4.8 <= hours <= km / 3.4 + 0.01
    # A ferry there costs its wait and its slower crossing.
    ferry = _held("ferry")
    _path, by_ferry = rt.search(ferry, "foot", (10, 5), (10, 55))
    assert by_ferry > hours + rt.FERRY_WAIT_H * 0.9


def test_a_narrow_stream_is_forded_off_the_road():
    held = _held("bridge", width_m=6.0)
    g = held["g"]
    path, _hours = rt.search(held, "foot", (2, 5), (2, 55))
    crossings = rt._crossings(held, path)
    # Far from the road the walker wades the stream where it is.
    assert [x["kind"] for x in crossings] == ["ford"] and not crossings[0]["on_road"]
    assert all(divmod(cell, g.w)[0] < 15 for cell in path)


def test_without_a_crossing_a_broad_river_cannot_be_crossed():
    held = _held("bridge")
    held["roads"][:] = 0
    held["crossing"][:] = 0
    with pytest.raises(ValueError):
        rt.search(held, "foot", (10, 5), (10, 55))


def test_an_unreachable_suggestion_leaves_explicit_region_route_errors_intact(monkeypatch):
    from studio_routes.world_actions import post_travel_route

    held = _held()
    held["roads"][:] = 0
    held["crossing"][:] = 0
    held["places"] = {
        "start": {"lat": 0, "work_cell": [10, 5]},
        "end": {"lat": 0, "work_cell": [10, 55]},
    }
    monkeypatch.setattr(rt, "home_region", lambda _world: ("home", "standard"))
    monkeypatch.setattr(rt, "ground", lambda *_args: held)
    body = {"scope": "region", "start_id": "start", "end_id": "end", "mode": "foot"}
    suggested = post_travel_route("world", "unused", {**body, "suggested": True}, {})
    assert suggested.status == 200 and suggested.body == {"suggestion_unavailable": True}
    explicit = post_travel_route("world", "unused", body, {})
    assert explicit.status == 400
    assert "no road across" in explicit.body["error"]
    invalid = post_travel_route("world", "unused",
                                {**body, "suggested": True, "end_id": "missing"}, {})
    assert invalid.status == 400 and invalid.body["error"] == "Unknown route endpoint"


def test_snow_slows_the_open_ground_in_midwinter():
    held = _held("bridge")
    _path, summer = rt.search(held, "foot", (10, 5), (10, 25))
    _path, winter = rt.search(held, "foot", (10, 5), (10, 25), season="midwinter")
    assert winter > summer * 1.2


def test_slope_slows_the_way_on_the_ground():
    held = _held("bridge")
    _path, level = rt.search(held, "foot", (5, 5), (5, 25))
    held["g"].elevation = np.tile(np.arange(60, dtype=float) * 40.0, (40, 1))
    _path, uphill = rt.search(held, "foot", (5, 5), (5, 25))
    _path, downhill = rt.search(held, "foot", (5, 25), (5, 5))
    # A 20% climb is slower than the level, and so is a 20% descent.
    assert uphill > level and downhill > level


def test_slope_slows_the_way():
    assert rt.tobler(0.0, 3.5) == pytest.approx(1.0)
    assert rt.tobler(-0.05, 3.5) > 1.0
    assert rt.tobler(0.2, 3.5) < rt.tobler(0.1, 3.5) < 1.0
    assert rt.tobler(0.2, 6.0) < rt.tobler(0.2, 3.5)


def test_short_winter_days_shorten_the_travelling_day():
    assert rt.hours_per_day("foot", 60.0, "annual") == 8.0
    assert rt.hours_per_day("foot", 60.0, "midwinter") < 8.0
    assert rt.hours_per_day("foot", 60.0, "midsummer") == 8.0
    assert rt.daylight_hours(0.0, "midwinter") == pytest.approx(12.0, abs=0.01)


def test_the_travelling_day_follows_the_worlds_own_tilt_and_day(tmp_path):
    import json
    # No tilt, no seasons of light: a 60-degree midwinter day is half the day.
    assert rt.daylight_hours(60.0, "midwinter", 0.0, 24.0) == pytest.approx(12.0, abs=0.01)
    # A steeper tilt makes the winter day shorter than Earth's.
    assert rt.daylight_hours(50.0, "midwinter", 35.0) < rt.daylight_hours(50.0, "midwinter")
    # A 30-hour day gives 15 daylight hours at the equinox.
    assert rt.daylight_hours(0.0, "spring", 23.44, 30.0) == pytest.approx(15.0, abs=0.01)
    assert rt.hours_per_day("foot", 60.0, "midwinter", (0.0, 24.0)) == 8.0
    (tmp_path / "world_config.json").write_text(json.dumps({"axial_tilt_deg": 97.0,
                                                            "day_length_hours": 26.0}))
    tilt, day = rt.world_sky(str(tmp_path))
    assert tilt == pytest.approx(83.0) and day == 26.0


def _options_ground():
    """Level ground without a river: a track straight across, and a main
    road bowed to the south past a town; a wood on the open ground north."""
    g = _Flat()
    g.river[:] = False
    g.river_width_m[:] = 0.0
    record = {"roads": [{"id": "t1", "rank": "track", "work_path": [[10, 5], [10, 55]]},
                        {"id": "m1", "rank": "main_road",
                         "work_path": [[10, 5], [18, 5], [18, 55], [10, 55]]}],
              "crossings": [],
              "places": [{"id": "rt1", "class": "town", "work_cell": [18, 30]}]}
    terrain = np.ones((g.h, g.w))
    terrain[0:8, :] = 0.4
    return {"g": g, "record": record, "roads": rt._rasterise_roads(record, (g.h, g.w)),
            "river": g.river, "crossing": np.zeros((g.h, g.w), dtype=np.uint8), "terrain": terrain}


def _main_road_share(held, path):
    roads = held["roads"].ravel()
    return sum(1 for cell in path if roads[cell] == 3) / len(path)


def test_route_options_choose_their_ways_on_the_regions_roads():
    held = _options_ground()
    g = held["g"]
    start, goal = (10, 5), (10, 55)
    walk, walk_hours = rt.search(held, "foot", start, goal)
    # Balanced takes the quickest way: the straight track.
    assert _main_road_share(held, walk) < 0.2
    for option in ("safer", "trade"):
        path, hours = rt.search(held, "foot", start, goal, profile=option)
        # Safer and Trade road keep to the main road past the town ...
        assert _main_road_share(held, path) > 0.8, option
        # ... and say the hours it really takes: longer than the track,
        # at about a walker's main-road pace.
        km = rt._path_km(g, path)
        assert hours > walk_hours
        assert km / 5.0 * 0.98 <= hours <= km / 4.3, (option, km, hours)
    # Fastest presses a horse on: the main road's trot and canter beat the
    # track, where Balanced rides the track.
    ride, ride_hours = rt.search(held, "horse", start, goal)
    pressed, pressed_hours = rt.search(held, "horse", start, goal, profile="fastest")
    assert _main_road_share(held, ride) < 0.2 and _main_road_share(held, pressed) > 0.8
    assert pressed_hours < ride_hours
    # Balanced is the quickest way, whatever the option weighs.
    _same, same_hours = rt.search(held, "foot", start, goal, profile="balanced")
    assert same_hours == walk_hours


def test_safer_weighs_wild_ground_fords_and_towns():
    held = _options_ground()
    weights = rt.route_weights(held, "safer")
    assert rt.route_weights(held, "balanced") is None and rt.route_weights(held, "fastest") is None
    # Open woodland counts more than open grass, grass more than a track,
    # a track more than a main road; the town's streets count less.
    assert weights[2, 30] > weights[25, 30] > weights[10, 30] > weights[18, 10] > weights[18, 30]
    trade = rt.route_weights(held, "trade")
    assert trade[25, 30] > weights[25, 30] / 2.0 and trade[10, 30] > weights[10, 30]
    # A river waded off the road counts more than the grass beside it.
    held["river"] = np.zeros((held["g"].h, held["g"].w), dtype=bool)
    held["river"][25, 40] = True
    assert rt.route_weights(held, "safer")[25, 40] > rt.route_weights(held, "safer")[25, 39]


def test_safer_goes_round_a_steep_hill():
    g = _Flat()
    g.river[:] = False
    g.river_width_m[:] = 0.0
    rows, cols = np.mgrid[0:g.h, 0:g.w]
    # A broad hill on the straight way, a little over 10% on its flanks.
    g.elevation = 100.0 + 300.0 * np.exp(-((rows - 20) ** 2 + (cols - 30) ** 2) / (2 * 8.0 ** 2))
    record = {"roads": [], "crossings": [], "places": []}
    held = {"g": g, "record": record, "roads": np.zeros((g.h, g.w), dtype=np.uint8),
            "river": g.river, "crossing": np.zeros((g.h, g.w), dtype=np.uint8),
            "terrain": np.ones((g.h, g.w))}

    def steepest(path):
        z = g.elevation.ravel()
        out = 0.0
        for a, b in zip(path[:-1], path[1:]):
            (ar, ac), (br, bc) = divmod(a, g.w), divmod(b, g.w)
            run = g.cell_km * 1000.0 * (math.sqrt(2.0) if ar != br and ac != bc else 1.0)
            out = max(out, abs(z[b] - z[a]) / run)
        return out

    walk, walk_hours = rt.search(held, "foot", (20, 5), (20, 55))
    safer, safer_hours = rt.search(held, "foot", (20, 5), (20, 55), profile="safer")
    # Safer keeps to gentler ground, at the cost of a longer way round.
    assert steepest(walk) > 0.1 > steepest(safer)
    assert safer_hours > walk_hours


def test_a_route_option_is_answered_and_unknown_ones_refused(region_world):
    world, rid = region_world
    record = rp.read(str(world), rid, "standard")
    a, b = _pair(record)
    safer = rt.solve(str(world), a["id"], b["id"], mode="cart", profile="trade")
    assert safer["profile"] == "trade" and safer["profile_label"] == "Trade road"
    assert safer["travel_hours"] > 0
    with pytest.raises(ValueError):
        rt.solve(str(world), a["id"], b["id"], profile="scenic")
    from studio_routes.world_actions import post_travel_route
    answer = post_travel_route("world_r1", str(world), {"scope": "region", "start_id": a["id"],
                                                        "end_id": b["id"], "profile": "fastest",
                                                        "mode": "horse"}, {})
    assert answer.status == 200 and answer.body["profile_label"] == "Fastest"


def test_a_scene_journey_between_region_places_is_measured_on_the_region(region_world):
    from world.manuscript.journeys import RouteReader
    world, rid = region_world
    record = rp.read(str(world), rid, "standard")
    a, b = _pair(record)
    reader = RouteReader(str(world), world=object())
    entry = lambda p: {"id": f"regionplaces:{p['id']}", "kind": "regionplaces", "name": p["name"]}
    measured = reader.read(entry(a), entry(b), "wagon")
    assert measured["status"] == "available"
    assert measured["result"]["mode"] == "cart" and measured["result"]["travel_days"] > 0
    assert reader.read(entry(a), entry(b), "rail")["status"] == "unavailable"


def test_unknown_places_and_modes_are_refused(region_world):
    world, rid = region_world
    record = rp.read(str(world), rid, "standard")
    a, b = _pair(record)
    with pytest.raises(ValueError):
        rt.solve(str(world), a["id"], a["id"])
    with pytest.raises(ValueError):
        rt.solve(str(world), a["id"], "nowhere")
    with pytest.raises(ValueError):
        rt.solve(str(world), a["id"], b["id"], mode="rail")


def test_by_ship_door_to_door_through_harbours(region_world):
    world, rid = region_world
    record = rp.read(str(world), rid, "standard")
    ports = [p for p in record["places"] if p.get("port")]
    if len(ports) < 2:
        pytest.skip("the test region has fewer than two harbours")
    a, b = ports[0], ports[-1]
    try:
        voyage = rt.solve(str(world), a["id"], b["id"], mode="ship")
    except ValueError as exc:
        pytest.skip(str(exc))
    assert any(leg["kind"] == "sea" for leg in voyage["legs"])
    assert voyage["hours_per_day"] == 12.0
    assert voyage["travel_hours"] == pytest.approx(sum(leg["travel_hours"] for leg in voyage["legs"]),
                                                   abs=0.05)


def test_the_route_endpoints_answer_for_a_region_world(region_world):
    from studio_routes.world_actions import post_travel_route
    from studio_routes.world_reference_reads import get_travel_places
    world, rid = region_world
    listed = get_travel_places("world_r1", str(world), {"scope": ["region"]}, {})
    assert listed.status == 200 and listed.body["scope"] == "region"
    record = rp.read(str(world), rid, "standard")
    a, b = _pair(record)
    answer = post_travel_route("world_r1", str(world),
                               {"scope": "region", "start_id": a["id"], "end_id": b["id"],
                                "mode": "foot"}, {})
    assert answer.status == 200 and answer.body["travel_hours"] > 0
    refused = post_travel_route("world_r1", str(world),
                                {"scope": "region", "start_id": a["id"], "end_id": "x"}, {})
    assert refused.status == 400 and refused.body["error"]
    assert np.isfinite(answer.body["distance_km"])


# ---------------------------------------------------------------------------
# The region as a campaign table
# ---------------------------------------------------------------------------

def test_a_table_grid_is_the_regions_true_scale():
    from world import region_table as table
    county = {"width_km": 50 * 1.609344, "height_km": 50 * 1.609344}
    hexes = table.plan(county, {"grid": "hex", "cell_miles": 1, "unit": "mi"})
    assert hexes["columns"] == 50 and hexes["cell_size"] == 1 and hexes["canvas"] == "1:1"
    # The region covers the sheet's width exactly in whole cells.
    assert hexes["sheet_units"][0] * hexes["region_share"][0] == pytest.approx(50.0, abs=1e-3)
    # A grid that does not divide the region: whole cells near the size asked
    # fill its width, with no paper strip past its east edge (a tester saw a
    # tan strip there: 5 cells of 12 miles on a 50-mile region).
    coarse = table.plan(county, {"grid": "square", "cell_miles": 12, "unit": "mi"})
    assert coarse["columns"] == 4 and coarse["cell_size"] == 12.5
    assert coarse["region_share"] == [1.0, 1.0]
    threes = table.plan(county, {"grid": "hex", "cell_miles": 3, "unit": "mi"})
    assert threes["columns"] == 17 and threes["cell_size"] == pytest.approx(2.94)
    assert threes["canvas"] == "1:1" and threes["region_share"][1] == 1.0
    assert threes["region_share"][0] == pytest.approx(1.0, abs=1e-3)
    km = table.plan(county, {"grid": "hex", "cell_miles": 6, "unit": "km"})
    assert km["unit"] == "km" and km["columns"] == 8
    assert km["cell_size"] == pytest.approx(80.467 / 8, abs=1e-2)
    assert km["region_units"][0] == pytest.approx(80.467, abs=1e-2)
    kingdom = {"width_km": 300 * 1.609344, "height_km": 300 * 1.609344}
    with pytest.raises(ValueError):
        table.plan(kingdom, {"cell_miles": 1})
    offered = {row["cell_miles"]: row["available"] for row in table.offered(kingdom)}
    assert offered == {1: False, 3: True, 6: True, 12: True}
    # A long region keeps the sheet at least as tall as the region.
    long = table.plan({"width_km": 160.0, "height_km": 90.0}, {"cell_miles": 3})
    a, b = long["parts"]
    sheet_w, sheet_h = long["sheet_units"]
    region_w, region_h = long["region_units"]
    assert sheet_h / sheet_w >= region_h / region_w - 1e-3 and 0.5 <= a / b <= 2.0
    with pytest.raises(ValueError):
        table.clean_settings({"grid": "triangle"})


def test_a_region_tables_refusals_are_said_in_the_readers_language():
    from world import region_table as table
    from world.ui_text import error_body
    kingdom = {"width_km": 300 * 1.609344, "height_km": 300 * 1.609344}
    with pytest.raises(ValueError) as fine:
        table.plan(kingdom, {"cell_miles": 1})
    body = error_body(fine.value)
    assert body["error"].startswith("A 1-mile grid is too fine for a region this wide")
    assert body["i18n"]["error"]["values"]["miles"] == 1
    with pytest.raises(ValueError) as grid:
        table.clean_settings({"grid": "triangle"})
    assert error_body(grid.value)["i18n"]["error"]["key"] == "Choose a hex or square grid"
    assert error_body(rt._unreachable("ship"))["i18n"]["error"]["key"] == "No sea lane joins these harbours"


def test_the_region_table_opens_as_a_scene_with_its_tokens(region_world, monkeypatch, tmp_path):
    from world import region_table as table
    from world import scene_links, scene_projects as scenes, tabletop
    from world.campaign import load_campaigns, update_campaigns
    from world.map_scene import scale_label
    world, rid = region_world
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(scenes, "data_root", lambda: str(library))
    monkeypatch.setattr(scene_links, "choose", lambda _command: None)
    record = rp.read(str(world), rid, "standard")
    village = next(p for p in record["places"] if p["class"] == "village")
    update_campaigns(str(world), {"action": "create", "name": "Fells"})
    campaign = load_campaigns(str(world))["campaigns"][-1]
    update_campaigns(str(world), {"action": "save_token", "campaign_id": campaign["id"],
                                  "token": {"id": "army1", "name": "The Kerrow Levy", "kind": "army",
                                            "lat": village["lat"], "lon": village["lon"]}})
    before = _hashes(world)
    opened = table.open_table(str(world), "world_r1", campaign["id"],
                              {"view": "relief", "grid": "hex", "cell_miles": 3, "unit": "mi"})
    assert opened["created"]
    view = tabletop.read(opened["scene"])
    grid = view["grid"]
    # The ruler's whole sheet is the region's width in whole cells of about
    # three miles, each saying its true size.
    width_mi = opened["table"]["region_units"][0]
    assert grid["grid"] == "hex" and grid["unit"] == "mi"
    assert grid["columns"] == round(width_mi / 3)
    assert grid["cell_size"] == pytest.approx(width_mi / grid["columns"], abs=0.01)
    assert scale_label(grid) == f"{grid['cell_size']:g} mi per cell"
    # The sheet is the region, with no paper past its east edge.
    from PIL import Image
    import base64
    import io
    picture = table.sheet_picture(str(world), opened["table"], "Sheet")["data"]
    with Image.open(io.BytesIO(base64.b64decode(picture.split(",", 1)[1]))) as sheet:
        edge = sheet.convert("RGB")
        column = [edge.getpixel((edge.width - 1, y)) for y in range(0, edge.height, 7)]
    paper = [px for px in column if max(abs(a - b) for a, b in zip(px, table.PAPER)) <= 8]
    assert len(paper) < 0.5 * len(column)
    # The regiment stands on the village, at its place on the sheet.
    token = next(t for t in view["state"]["tokens"] if t["source"] == "campaign:army1")
    share = opened["table"]["region_share"]
    assert token["x"] == pytest.approx(village["at"][0] * share[0] * 100, abs=0.6)
    # Opened again with the same settings, it is the same scene.
    again = table.open_table(str(world), "world_r1", campaign["id"],
                             {"view": "relief", "grid": "hex", "cell_miles": 3, "unit": "mi"})
    assert again["scene"] == opened["scene"] and not again["created"]
    # A move made only on the table is the table's own: opening the table
    # from the campaign again leaves it where it was put.
    view = tabletop.read(opened["scene"])
    moved = {**next(t for t in view["state"]["tokens"] if t["id"] == token["id"]), "x": 12.5, "y": 20.0}
    tabletop.save(opened["scene"], {"revision": view["revision"], "map_revision": view["map_revision"],
                                    "document": view["document"], "floor": view["floor"],
                                    "action": "token", "token": moved})
    table.open_table(str(world), "world_r1", campaign["id"],
                     {"view": "relief", "grid": "hex", "cell_miles": 3, "unit": "mi"})
    kept = next(t for t in tabletop.read(opened["scene"])["state"]["tokens"] if t["id"] == token["id"])
    assert (kept["x"], kept["y"]) == (12.5, 20.0)
    # A move the campaign makes (stationed elsewhere) moves it on the table.
    other = next(p for p in record["places"] if p["class"] == "village" and p["id"] != village["id"])
    update_campaigns(str(world), {"action": "move_token", "campaign_id": campaign["id"],
                                  "token_id": "army1", "lat": other["lat"], "lon": other["lon"]})
    table.open_table(str(world), "world_r1", campaign["id"],
                     {"view": "relief", "grid": "hex", "cell_miles": 3, "unit": "mi"})
    seated = next(t for t in tabletop.read(opened["scene"])["state"]["tokens"] if t["id"] == token["id"])
    assert seated["x"] == pytest.approx(other["at"][0] * share[0] * 100, abs=0.6)
    assert seated["y"] != 20.0
    # The campaign remembers where it seated each token.
    saved = next(c for c in load_campaigns(str(world))["campaigns"] if c["id"] == campaign["id"])
    assert saved["region_table"]["seated"][token["id"]] == [round(other["lat"], 6), round(other["lon"], 6)]
    saved = next(c for c in load_campaigns(str(world))["campaigns"] if c["id"] == campaign["id"])
    assert saved["region_table"]["scene"] == opened["scene"]
    # Only the campaign file changed in the world.
    after = _hashes(world)
    assert {k for k in after if after[k] != before.get(k)} <= {"campaigns.json"}


def test_the_region_sheet_is_drawn_with_its_places(region_world):
    import io
    from PIL import Image
    from world import region_sheet
    world, _rid = region_world
    plain = region_sheet.render(str(world), "relief", 1024, marks=False)
    marked = region_sheet.render(str(world), "relief", 1024)
    with Image.open(io.BytesIO(marked)) as image:
        assert max(image.size) == 1024
    assert plain != marked
    with pytest.raises(ValueError):
        region_sheet.render(str(world), "seismic_hazard", 1024)


def test_journey_weather_reads_the_regions_own_temperatures(region_world):
    world, rid = region_world
    record = rp.read(str(world), rid, "standard")
    a, b = _pair(record)
    walk = rt.solve(str(world), a["id"], b["id"], mode="foot")
    weather = rt.route_weather(str(world), coordinates=walk["route"]["coordinates"],
                               travel_days=walk["travel_days"], mode="foot", sweep=4)
    if not weather.get("available"):
        pytest.skip(weather.get("note") or "the test world has no weather year")
    rows = weather["chosen"]["timeline"]
    assert rows and all("region_offset_c" in row for row in rows)
    assert weather["region"] == rid and "region's own ground" in weather["note"]
