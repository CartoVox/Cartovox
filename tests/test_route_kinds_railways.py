"""Road kinds and railways: records, laying, saving, exports and travel."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import route_kinds
from world.feature_edits import author_road, configure_author_roads, report_author_roads


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------

def test_the_ranks_are_kinds_and_every_kind_has_a_rank_a_label_and_a_pace():
    assert route_kinds.ROAD_KINDS[:3] == route_kinds.ROAD_RANKS
    for kind in route_kinds.ROAD_KINDS:
        assert route_kinds.rank_of(kind) in route_kinds.ROAD_RANKS
        assert route_kinds.ROAD_KIND_LABELS[kind]
        assert kind in route_kinds.ROAD_KIND_TRAVEL
        assert kind in route_kinds.ROAD_KIND_PRIORITY
    # Old records keep their meaning: a rank is its own kind.
    assert [route_kinds.road_kind(rank) for rank in ("trunk", "spur", "track")] == [
        "trunk", "spur", "track"]
    assert route_kinds.road_kind("nonsense") == "spur"
    assert route_kinds.rail_kind("branch") == "branch"
    assert route_kinds.rail_kind("trunk") == "mainline"
    assert route_kinds.kinds_of(["trunk", "spur"], None) == ["trunk", "spur"]
    assert route_kinds.kinds_of(["trunk", "spur"], ["royal", None]) == ["royal", "spur"]
    assert route_kinds.route_noun("railway") == "railway"
    assert route_kinds.route_label("railway", "branch") == "Branch line"
    # Every kind beyond the ranks has its own symbol on every surface.
    beyond = set(route_kinds.ROAD_KINDS) - set(route_kinds.ROAD_RANKS)
    assert beyond == set(route_kinds.MPL_STYLE) == set(route_kinds.VECTOR_STYLE) \
        == set(route_kinds.PIL_ROAD)


def test_each_kind_gives_its_own_share_of_a_made_roads_saving():
    factor = route_kinds.road_factor
    # The ranks give a road's whole saving, as every road always has.
    for rank in route_kinds.ROAD_RANKS:
        assert factor("wagon", 0.55, rank) == pytest.approx(0.55)
    assert factor("courier", 0.5, "royal") < factor("courier", 0.5, "trunk")
    assert factor("foot", 0.82, "footpath") < 1.0
    # A footpath is no use to a cart, and a ruined road little.
    assert factor("wagon", 0.55, "footpath") == pytest.approx(1.0)
    assert factor("wagon", 0.55, "trunk") < factor("wagon", 0.55, "old") < 1.0


# ---------------------------------------------------------------------------
# Records and laying
# ---------------------------------------------------------------------------

def _world(**settings):
    from dataclasses import replace
    from world.config import CONFIG
    from world.settlement import Settlements
    from world.sphere import Grid
    shape = (8, 24)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = replace(CONFIG, road_coarsen=1, road_max_link_km=10000.0, **settings)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 9999.0}],
        secondary=[{"row": 3, "col": 11, "coast_distance_km": 9999.0}],
        towns=[{"row": 6, "col": 20}])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(
        grid, config, np.zeros(shape), np.ones(shape, dtype=bool),
        hydrology, np.zeros(shape, dtype=np.int16), civilization)
    return grid, settlement


def _drawn(grid, cells, feature_type="road", edit_id="edit_route_1", **extra):
    return {"id": edit_id, "domain": "settlement", "action": "draw",
            "feature_type": feature_type,
            "points": [[float(grid.lon_deg[col]), float(grid.lat_deg[row])] for row, col in cells],
            **extra}


def test_a_record_keeps_its_kind_and_a_railway_its_line():
    grid, _settlement = _world()
    road = author_road(_drawn(grid, [(3, 2), (3, 11)], road_class="causeway"))
    assert road["road_class"] == "causeway"
    assert author_road(_drawn(grid, [(3, 2), (3, 11)], road_class="bogus"))["road_class"] == "spur"
    rail = author_road(_drawn(grid, [(3, 2), (3, 11)], "railway", road_class="branch"))
    assert rail["road_class"] == "branch"
    assert author_road(_drawn(grid, [(3, 2), (3, 11)], "railway"))["road_class"] == "mainline"


def test_a_railway_is_laid_as_drawn_joins_its_towns_and_ignores_the_roads_switch():
    grid, settlement = _world(build_roads=False, drawn_roads=False)
    rail = _drawn(grid, [(4, 2), (1, 14), (6, 20)], "railway", "edit_rail_1",
                  name="Iron Way", road_class="mainline", ends=["Namar", "Ashford"])
    road = _drawn(grid, [(3, 2), (3, 11)], road_class="royal", edit_id="edit_road_1")
    configure_author_roads(settlement, [rail, road])
    settlement.build_routes()
    settlement.build_author_railways()
    # "No roads" leaves the road out but lays the railway.
    assert settlement.roads == []
    assert len(settlement.railways) == 1
    path = settlement.railways[0]
    assert tuple(path[0]) == (3, 2) and tuple(path[-1]) == (6, 20)
    assert (1, 14) in {tuple(cell) for cell in path}
    assert settlement.railway_ends == [["C1", "t1"]]
    assert settlement.railway_class == ["mainline"]
    assert settlement.railway_drawn == ["edit_rail_1"]
    assert settlement.railway_names == ["Iron Way"]
    reports = {row["id"]: row for row in report_author_roads(settlement, [rail, road])}
    assert reports["edit_rail_1"]["status"] == "applied"
    assert reports["edit_road_1"]["status"] == "roads_off"


def test_a_drawn_roads_kind_is_saved_beside_the_rank_the_maps_draw_it_at():
    grid, settlement = _world(build_roads=True)
    road = _drawn(grid, [(0, 5), (0, 8)], road_class="footpath")
    configure_author_roads(settlement, [road])
    settlement.build_routes()
    assert settlement.road_kind[-1] == "footpath" and settlement.road_class[-1] == "track"
    # A generated road's kind is its rank.
    assert settlement.road_kind[:-1] == settlement.road_class[:-1]
    assert len(settlement.road_kind) == len(settlement.roads)


def test_a_world_without_kinds_or_railways_saves_exactly_what_it_always_has(tmp_path):
    from world.deferred_atlas import _route_extras
    plain = SimpleNamespace(road_class=["trunk", "spur"], road_kind=["trunk", "spur"],
                            railways=[])
    assert _route_extras(plain) == {}
    kinds = SimpleNamespace(road_class=["trunk", "spur"], road_kind=["royal", "spur"],
                            railways=[np.array([[1, 2], [1, 3]])], railway_class=["branch"],
                            railway_ends=[["C1", ""]], railway_drawn=["edit_rail_1"],
                            railway_names=[None])
    extras = _route_extras(kinds)
    assert extras["road_kind"] == ["royal", "spur"]
    assert extras["railways"] == [[[1, 2], [1, 3]]]
    assert extras["railway_class"] == ["branch"]


def _saved_world(tmp_path):
    shape = (6, 12)
    np.savez_compressed(tmp_path / "world_data.npz", elevation=np.zeros(shape),
                        land=np.ones(shape, dtype=bool), realm=np.zeros(shape, dtype=np.int16))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 1000.0, "road_coarsen": 2}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 1, "col": 1}], "secondary_centres": [{"row": 4, "col": 8}],
        "names": {"cities": {"C1": "Namar", "s1": "Orda"}}}))
    (tmp_path / "atlas_source.json").write_text(json.dumps({
        "schema_version": 2,
        "civilization": {"cradles": [{"row": 1, "col": 1}], "secondary": [{"row": 4, "col": 8}]},
        "settlement": {
            "roads": [[[1, 1], [2, 2], [3, 4], [4, 8]], [[0, 0], [0, 4]]],
            "road_class": ["spur", "spur"], "road_kind": ["spur", "causeway"],
            "road_ends": [["C1", "s1"], ["", ""]], "road_drawn": [None, "edit_road_1"],
            "road_names": [None, None],
            "railways": [[[1, 1], [1, 5], [4, 8]]], "railway_class": ["branch"],
            "railway_ends": [["C1", "s1"]], "railway_drawn": ["edit_rail_1"],
            "railway_names": ["Iron Way"],
            "sea_lanes": []}}))
    return shape


def test_a_railway_is_its_own_saved_route_selected_and_named_like_a_drawn_road(tmp_path):
    from world.feature_routes import route_name, route_selection_mask, saved_routes
    shape = _saved_world(tmp_path)
    routes = {route["id"]: route for route in saved_routes(str(tmp_path), shape)}
    rail = routes["settlement:railway:drawn:edit_rail_1"]
    assert rail["kind"] == "railway" and rail["class"] == "branch"
    assert route_name(str(tmp_path), rail) == "Iron Way"
    assert routes["settlement:road:drawn:edit_road_1"]["class"] == "causeway"
    assert routes["settlement:road:C1~s1"]["class"] == "spur"
    assert route_selection_mask(str(tmp_path), rail["id"], shape).any()


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

def _export_fixture():
    from world.sphere import Grid
    grid = Grid(8, 5, 1000.0)
    land = np.ones((5, 8), dtype=bool)
    hydro = SimpleNamespace(is_major_river=np.zeros_like(land), river_reaches=[], lake_nodes=[])
    civ = SimpleNamespace(
        cradles=[{"row": 2, "col": 6, "lat": 0.0, "lon": 112.5, "port": False}],
        secondary=[{"row": 2, "col": 1, "lat": 0.0, "lon": -112.5, "port": False}])
    settlement = SimpleNamespace(
        roads=[np.array([[1, 1], [1, 3], [1, 6]]), np.array([[3, 1], [3, 4]])],
        road_class=["trunk", "spur"], road_kind=["royal", "spur"],
        road_ends=[["s1", "C1"], ["", ""]], road_drawn=["edit_road_1", None],
        road_names=["King's Way", None],
        railways=[np.array([[2, 1], [2, 3], [2, 6]])], railway_class=["mainline"],
        railway_ends=[["s1", "C1"]], railway_drawn=["edit_rail_1"], railway_names=[None],
        sea_lanes=[], sea_lane_roles=[], forts=[])
    names = {"cities": {"C1": "Aster", "s1": "Blue Quay"}}
    return grid, land, hydro, civ, settlement, names


def test_geojson_writes_railways_and_road_kinds(tmp_path):
    from world.export import export_geojson
    grid, land, hydro, civ, settlement, names = _export_fixture()
    export_geojson(str(tmp_path), grid, land, hydro, civ, None, settlement, names)
    features = {feature["properties"]["id"]: feature["properties"] for feature in json.loads(
        (tmp_path / "world_features.geojson").read_text())["features"]
        if feature["properties"].get("id")}
    assert features["road_1"]["route_class"] == "trunk"
    assert features["road_1"]["road_kind"] == "royal"
    assert "road_kind" not in features["road_2"]
    rail = features["railway_1"]
    assert rail["type"] == "Railway" and rail["route_class"] == "mainline"
    assert rail["name"] == "Blue Quay–Aster railway"
    assert rail["endpoints"] == ["s1", "C1"] and rail["source"] == "author"

    # KML: a Railways folder, and only the styles a document uses.
    from world import kml_export
    parts, counts = kml_export._route_folders(json.loads(
        (tmp_path / "world_features.geojson").read_text())["features"])
    text = "".join(parts)
    assert "<name>Railways</name>" in text and "#railway-mainline" in text
    assert "#road-royal" in text and counts["railways"] == 1

    # The live map's overlay offers railways, and a road says its kind.
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": names, "cradles": []}))
    from world.lore_map import build_lore_overlay
    try:
        overlay = build_lore_overlay(str(tmp_path))
    except (FileNotFoundError, KeyError, StopIteration):
        pytest.skip("lore overlay needs a fuller saved world")
    categories = {row["id"]: row for row in overlay["categories"]}
    assert categories["railways"]["count"] == 1
    kinds = {route["id"]: route for route in overlay["routes"]}
    assert kinds["railway_1"]["category"] == "railways"
    assert kinds["road_1"]["kind"] == "royal"


def test_plates_draw_and_key_each_kind_and_railway():
    from PIL import Image, ImageDraw
    from world.atlas import _dashed
    image = Image.new("RGBA", (200, 60), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image, "RGBA")
    for kind in route_kinds.PIL_ROAD:
        assert route_kinds.pil_road(draw, [(10, 30), (190, 30)], kind, 40.0, _dashed)
    assert not route_kinds.pil_road(draw, [(10, 30), (190, 30)], "trunk", 40.0, _dashed)
    rail = Image.new("RGBA", (200, 60), (255, 255, 255, 0))
    route_kinds.pil_rail(ImageDraw.Draw(rail, "RGBA"), [(10, 30), (190, 30)], "mainline", 40.0)
    alpha = np.asarray(rail)[..., 3]
    # A line through the middle, and ties reaching above and below it.
    assert alpha[30, 100] > 0 and alpha[27:34, :].any()
    assert (alpha[26, :] > 0).sum() < (alpha[30, :] > 0).sum()


def test_the_vector_map_draws_railways_as_their_own_layer_with_ties():
    from world.vector_map import LAYER_IDS, DEFAULT_LAYERS
    assert "railways" in LAYER_IDS and "railways" in DEFAULT_LAYERS
    assert LAYER_IDS.index("railways") == LAYER_IDS.index("routes") + 1


# ---------------------------------------------------------------------------
# Importing
# ---------------------------------------------------------------------------

def test_a_drawings_railway_becomes_a_railway_edit_and_counts_as_one():
    from world import recipe_roads
    drawn = {"roads": [
        {"points": [[0, 0], [5, 0]], "road_class": "causeway"},
        {"points": [[0, 2], [5, 2]], "road_class": "mainline", "name": "Iron Way"},
        {"points": [[0, 4], [5, 4]], "road_class": "branch"}]}
    rows = recipe_roads.road_operations(drawn)
    assert [(row["id"], row["feature_type"], row["road_class"]) for row in rows] == [
        ("edit_canvas_road_001", "road", "causeway"),
        ("edit_canvas_rail_001", "railway", "mainline"),
        ("edit_canvas_rail_002", "railway", "branch")]
    assert rows[1]["name"] == "Iron Way"
    assert recipe_roads.origin_of_edit({"id": "edit_canvas_rail_002"}) == "blank_canvas"
    counts = recipe_roads.counts(rows)
    assert counts["railways_drawn"] == 2 and counts["roads_drawn"] == 1


def test_a_geojson_railway_and_a_causeway_keep_what_they_are():
    from world.geojson_geometry import read
    line = [[0, 0], [3, 1], [6, 0]]
    geometry = read({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"railway": "rail", "name": "North Line"},
         "geometry": {"type": "LineString", "coordinates": line}},
        {"type": "Feature", "properties": {"type": "branch railway"},
         "geometry": {"type": "LineString", "coordinates": line}},
        {"type": "Feature", "properties": {"type": "causeway"},
         "geometry": {"type": "LineString", "coordinates": line}},
        {"type": "Feature", "properties": {"highway": "footway"},
         "geometry": {"type": "LineString", "coordinates": line}},
        {"type": "Feature", "properties": {"type": "trail"},
         "geometry": {"type": "LineString", "coordinates": line}}]})
    classes = [road.get("road_class") for road in geometry["roads"]]
    assert classes == ["mainline", "branch", "causeway", "footpath", "track"]
    assert geometry["roads"][0]["name"] == "North Line"


# ---------------------------------------------------------------------------
# Travel
# ---------------------------------------------------------------------------

def _travel_world(tmp_path, *, rail=False, road_kind=None):
    from professionalization_world import _lat, _lon, build_professionalization_world
    world = build_professionalization_world(tmp_path)
    features = json.loads((world / "world_features.geojson").read_text())
    if road_kind:
        features["features"][0]["properties"].update(type="Road", route_class="spur",
                                                     road_kind=road_kind)
    if rail:
        features["features"].append({
            "type": "Feature",
            "properties": {"type": "Railway", "route_class": "mainline", "id": "railway_1",
                           "name": "Meridian Line", "endpoints": ["C1", "s1"]},
            "geometry": {"type": "LineString",
                         "coordinates": [[_lon(column), _lat(13)] for column in range(8, 29)]}})
    (world / "world_features.geojson").write_text(json.dumps(features))
    return world


def test_rail_is_offered_only_on_a_world_with_a_railway(tmp_path):
    from world.travel_inputs import travel_places
    plain = travel_places(str(_travel_world(tmp_path / "a")))
    assert "rail" not in [mode["id"] for mode in plain["modes"]]
    assert all("rail" not in place["modes"] for place in plain["places"])
    railed = travel_places(str(_travel_world(tmp_path / "b", rail=True)))
    assert "rail" in [mode["id"] for mode in railed["modes"]]
    assert all("rail" in place["modes"] for place in railed["places"])


@pytest.mark.parametrize('kind', ['railway', 'RAILWAY'])
def test_case_insensitive_railways_offer_the_same_travel_mode(tmp_path, kind):
    from world.travel_inputs import travel_places
    world = _travel_world(tmp_path, rail=True)
    path = world / 'world_features.geojson'
    features = json.loads(path.read_text())
    features['features'][-1]['properties']['type'] = kind
    path.write_text(json.dumps(features))
    assert 'rail' in {mode['id'] for mode in travel_places(str(world))['modes']}


def test_rail_water_reserve_uses_walking_speed_off_the_line():
    from world.travel_reading import _supply_plan
    from world.sphere import Grid
    from world.biomes import BIOME_INDEX
    grid = Grid(24, 12, 1000)
    path = [(6, col) for col in range(5)]
    biome = np.full((12, 24), BIOME_INDEX['temperate_forest'], dtype=np.int16)
    runoff = np.zeros((12, 24))
    rails = np.zeros((12, 24), bool)
    walking = _supply_plan(path, grid, 'foot', 1, 10, biome, runoff)
    mixed = _supply_plan(path, grid, 'rail', 1, 10, biome, runoff, railways=rails)
    assert mixed['water_required_for_dry_stretch_l'] == walking['water_required_for_dry_stretch_l']
    rails[:, 2:] = True
    mixed = _supply_plan(path, grid, 'rail', 1, 10, biome, runoff, railways=rails)
    all_rail = _supply_plan(path, grid, 'rail', 1, 10, biome, runoff, railways=np.ones_like(rails))
    assert walking['water_required_for_dry_stretch_l'] > mixed['water_required_for_dry_stretch_l'] > all_rail['water_required_for_dry_stretch_l']


def test_a_train_is_far_faster_than_walking_and_rides_the_line(tmp_path):
    from world.travel import solve_travel_route
    world = str(_travel_world(tmp_path, rail=True))
    walked = solve_travel_route(world, "C1", "s1", "foot")
    ridden = solve_travel_route(world, "C1", "s1", "rail")
    assert ridden["mode_label"] == "By rail"
    assert ridden["rail_share"] > 0.6
    assert ridden["travel_days"] < walked["travel_days"] / 5
    assert ridden["route_kinds"][0]["type"] == "railway"
    assert any("by rail" in entry["text"] for entry in ridden["journal"])
    with pytest.raises(ValueError, match="no railway"):
        solve_travel_route(str(_travel_world(tmp_path / "plain")), "C1", "s1", "rail")


def test_a_royal_road_is_quicker_and_a_footpath_no_help_to_a_wagon(tmp_path):
    from world.travel import solve_travel_route
    days = {}
    for kind in ("spur", "royal", "footpath"):
        world = str(_travel_world(tmp_path / kind, road_kind=kind))
        days[kind] = {mode: solve_travel_route(world, "C1", "s1", mode, profile="fastest")
                      for mode in ("courier", "wagon")}
    assert days["royal"]["courier"]["travel_days"] < days["spur"]["courier"]["travel_days"]
    assert days["footpath"]["wagon"]["travel_days"] > days["spur"]["wagon"]["travel_days"]
    assert days["royal"]["courier"]["route_kinds"][0]["label"] == "Royal road"


def test_a_causeway_lifts_the_traveller_off_the_wet_ground():
    from world.travel_ground import _road_going
    cost = np.full((1, 3), 3.0)
    wet = np.full((1, 3), 1.5)
    climb = np.full((1, 3), 1.0)
    code = np.array([[route_kinds.ROAD_KIND_PRIORITY.index("causeway"),
                      route_kinds.ROAD_KIND_PRIORITY.index("spur"),
                      route_kinds.ROAD_KIND_PRIORITY.index("pass")]])
    going = _road_going(cost, code, "foot", climb=climb, wet=wet)
    assert going[0, 0] == pytest.approx((3.0 - 1.5) * 0.82)
    assert going[0, 1] == pytest.approx(3.0 * 0.82)
    assert going[0, 2] == pytest.approx((3.0 - 0.5) * 0.82)


def test_a_settlements_dossier_offers_the_train_on_a_railway():
    from world.gazetteer import _travel_estimates
    rail = {"kind": "railway", "length_km": 960.0, "route_class": "mainline"}
    rows = _travel_estimates(300.0, [rail])
    assert rows[0]["mode"] == "rail" and rows[0]["days"] == 2.0
    # A pair with a road as well keeps its train; walkers take the road.
    road = {"kind": "road", "length_km": 400.0}
    rows = _travel_estimates(300.0, [road, rail])
    assert rows[0]["mode"] == "rail" and rows[0]["days"] == 2.0
    assert all(row["distance_km"] == 400 for row in rows[1:])
