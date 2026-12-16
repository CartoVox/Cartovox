"""Every road is a road: canvas and imported roads are the world's own edits.

Roads drawn on the blank canvas, or read from an imported GeoJSON or Azgaar
map, used to be drawn over the finished map from the import recipe and touched
nothing else. Now the first build that sees them hands them to the world's
applied edits as the Sculptor's Road tool records (world/recipe_roads.py), so
they are laid by Settlements.build_author_roads, reach the towns at their ends,
and are selected, removed and redrawn like any road the author drew.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from world import recipe_roads
from world.config import CONFIG


# ---------------------------------------------------------------------------
# The records
# ---------------------------------------------------------------------------

def test_a_drawings_roads_become_the_road_tools_records():
    drawn = {"roads": [{"points": [[0, 0], [5, 2], [10, 4]]},
                       {"points": [[20, 0], [25, 5]], "name": "The Salt Road",
                        "road_class": "trunk"},
                       {"points": [[1, 1]]}]}
    rows = recipe_roads.road_operations(drawn)
    assert [row["id"] for row in rows] == ["edit_canvas_road_001", "edit_canvas_road_002"]
    first, second = rows
    assert (first["domain"], first["action"], first["feature_type"]) == ("settlement", "draw", "road")
    assert first["origin"] == "blank_canvas" and first["road_class"] == "spur"
    assert "name" not in first and first["feature_name"] == "Road 1 from your drawing"
    assert first["points"] == [[0.0, 0.0], [5.0, 2.0], [10.0, 4.0]]
    assert (first["lon"], first["lat"]) == (5.0, 2.0)
    assert (second["name"], second["road_class"]) == ("The Salt Road", "trunk")
    # The builder reads them as it reads a road drawn in the Sculptor.
    from world.feature_edits import author_road, is_author_road
    assert all(is_author_road(row) for row in rows)
    assert author_road(second)["name"] == "The Salt Road"
    assert author_road(second)["road_class"] == "trunk"
    # Where each came from, by origin.
    assert recipe_roads.road_operations({"source": "azgaar", "roads": drawn["roads"]})[0][
        "id"] == "edit_azgaar_road_001"
    assert recipe_roads.where_from("edit_geojson_road_004") == "your imported GeoJSON"
    assert recipe_roads.where_from("edit_k2j3h4g5") is None
    assert recipe_roads.is_recipe_road(first)
    assert not recipe_roads.is_recipe_road({**first, "origin": None})


def test_roads_are_handed_over_once(tmp_path):
    recipe = tmp_path / "terrain_import_recipe.json"
    recipe.write_text(json.dumps({"drawn_canvas": {
        "source": "geojson", "road_count": 1,
        "roads": [{"points": [[0, 0], [9, 9]], "name": "North Way"}]}}))
    sculpted = {"id": "edit_road_kingsway", "domain": "settlement", "action": "draw",
                "feature_type": "road", "points": [[1, 1], [2, 2]]}
    edits, added = recipe_roads.adopt(str(tmp_path), {"feature_removals": [sculpted]})
    assert [row["id"] for row in added] == ["edit_geojson_road_001"]
    assert [row["id"] for row in edits["feature_removals"]] == [
        "edit_road_kingsway", "edit_geojson_road_001"]
    # Adopting is pure: nothing is written until the build commits.
    assert "roads_adopted" not in json.loads(recipe.read_text())["drawn_canvas"]
    # Already among the edits (a build that stopped before marking): not twice.
    again, added = recipe_roads.adopt(str(tmp_path), edits)
    assert [row["id"] for row in again["feature_removals"]] == [
        "edit_road_kingsway", "edit_geojson_road_001"]
    recipe_roads.mark_adopted(str(tmp_path))
    marked = json.loads(recipe.read_text())["drawn_canvas"]
    assert marked["roads_adopted"] is True and marked["roads"]  # kept as the record
    # Removed by the author afterwards, it stays removed.
    edits, added = recipe_roads.adopt(str(tmp_path), {"feature_removals": [sculpted]})
    assert added == [] and len(edits["feature_removals"]) == 1
    # A world with no recipe, or no roads in it, gets nothing.
    assert recipe_roads.adopt(str(tmp_path / "missing"), {})[1] == []


def test_imported_roads_keep_their_names_and_ranks():
    from world import azgaar_geometry, geojson_geometry
    document = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"highway": "trunk", "name": "Great North Road"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 10]]}},
        {"type": "Feature", "properties": {"kind": "trail"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [5, 5]]}},
        {"type": "Feature", "properties": {"kind": "road", "rank": "Track"},
         "geometry": {"type": "MultiLineString", "coordinates": [[[1, 1], [2, 2]],
                                                                 [[3, 3], [4, 4]]]}},
        {"type": "Feature", "properties": {"type": "street"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 2]]}}]}
    roads = geojson_geometry.read(document)["roads"]
    assert [(row.get("name"), row["road_class"]) for row in roads] == [
        ("Great North Road", "trunk"), (None, "track"), (None, "track"), (None, "track"),
        (None, "spur")]
    fmg = {"info": {"width": 400, "height": 200},
           "pack": {"routes": [
               {"i": 1, "group": "roads", "points": [[10, 10, 0], [50, 20, 0]],
                "name": "Kings Highway"},
               {"i": 2, "group": "trails", "points": [[60, 60, 0], [80, 70, 0], [90, 75, 0]]},
               {"i": 3, "group": "searoutes", "points": [[1, 1, 0], [2, 2, 0]]}]}}
    geometry = azgaar_geometry.read(fmg)
    assert [(row.get("name"), row["road_class"]) for row in geometry["roads"]] == [
        ("Kings Highway", "trunk"), (None, "track")]


def test_whose_roads_a_world_built_from_an_import_gets():
    from world.import_outcomes import road_fields
    full, authored = (SimpleNamespace(civilisation=value) for value in ("full", "authored"))
    with_roads = {"drawn_canvas": {"road_count": 2, "roads": [{}, {}]}}
    # CartoVox invents the towns: they need roads, beside the author's own.
    assert road_fields(with_roads, full) == {}
    # Only the author's places: the author's roads are the network.
    assert road_fields(with_roads, authored) == {"build_roads": False}
    # Nothing brought, nothing decided.
    assert road_fields({"drawn_canvas": {"roads": []}}, authored) == {}
    assert road_fields({}, authored) == {}


def test_handing_roads_over_is_not_a_change_to_the_ground_or_the_simulation(tmp_path):
    from world import stage_checkpoint as checkpoint
    ctx = SimpleNamespace(cfg=CONFIG, seed=7, out_dir=str(tmp_path), overrides_data={},
                          terrain_protection=None, previous_summary={}, names_before=None,
                          name_continuity=False, story_seed=7)
    recipe = tmp_path / "terrain_import_recipe.json"
    drawing = {"drawn_canvas": {"rivers": [], "roads": [{"points": [[0, 0], [5, 5]]}]}}
    recipe.write_text(json.dumps(drawing))
    head, ground = checkpoint.head_inputs(ctx)["files"], checkpoint.terrain_inputs(ctx)["files"]
    drawing["drawn_canvas"]["roads_adopted"] = True
    drawing["drawn_canvas"]["roads"].append({"points": [[1, 1], [2, 2]]})
    recipe.write_text(json.dumps(drawing))
    assert checkpoint.head_inputs(ctx)["files"] == head
    assert checkpoint.terrain_inputs(ctx)["files"] == ground
    # A drawn river is still read by the ground, and the head.
    drawing["drawn_canvas"]["rivers"] = [{"points": [[0, 0], [5, 5]]}]
    recipe.write_text(json.dumps(drawing))
    assert checkpoint.head_inputs(ctx)["files"] != head
    assert checkpoint.terrain_inputs(ctx)["files"] != ground


def test_a_reseed_lays_the_recipes_roads_again(tmp_path, monkeypatch):
    """The roads a drawing brought are edits only because a build put them there."""
    from world import reseed
    world = tmp_path / "w"
    world.mkdir()
    adopted = recipe_roads.road_operations({"roads": [{"points": [[0, 0], [5, 5]]}]})
    (world / "overrides.json").write_text(json.dumps({"feature_removals": adopted}))
    monkeypatch.setattr(reseed, "build_recipe", lambda *_a, **_k: {
        "seed": 7, "resolved_config": {"seed": 7}, "overrides": {}})
    monkeypatch.setattr(reseed, "_terrain_from_world", lambda *_a: None)
    plan = reseed.plan_reseed(str(world), seed=11, scope="world")
    assert plan["seed"] == 11
    # A road drawn in the Sculptor is still an edit a reseed cannot replay.
    sculpted = {"id": "edit_road_kingsway", "domain": "settlement", "action": "draw",
                "feature_type": "road", "points": [[1, 1], [2, 2]]}
    (world / "overrides.json").write_text(json.dumps({"feature_removals": adopted + [sculpted]}))
    with pytest.raises(ValueError, match="sculpt or feature edits"):
        reseed.plan_reseed(str(world), seed=11, scope="world")


def test_the_dashboard_counts_roads_still_to_be_handed_over(tmp_path):
    from studio_routes.jobs import _author_route_counts

    def drawn():
        return _author_route_counts(str(tmp_path))["roads_drawn"]
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": {
        "roads": [{"points": [[0, 0], [5, 5]]}, {"points": [[1, 1], [6, 6]]}]}}))
    assert drawn() == 2
    edits, _added = recipe_roads.adopt(str(tmp_path), {})
    (tmp_path / "overrides.json").write_text(json.dumps(edits))
    assert drawn() == 2  # not twice
    recipe_roads.mark_adopted(str(tmp_path))
    edits["feature_removals"] = edits["feature_removals"][:1]
    (tmp_path / "overrides.json").write_text(json.dumps(edits))
    assert drawn() == 1


# ---------------------------------------------------------------------------
# Sea lanes, canvas names and ranks, where roads came from
# ---------------------------------------------------------------------------

def test_an_imported_maps_sea_routes_are_its_own_sea_lanes():
    drawn = {"source": "azgaar",
             "cities": [{"name": "Pearl", "kind": "town", "lon": 10.0, "lat": 5.0},
                        {"name": "Ash", "kind": "town", "lon": 30.0, "lat": 5.0}],
             "roads": [{"points": [[10.0, 5.0], [20.0, 9.0]], "road_class": "trunk"}],
             "sea_lanes": [{"points": [[10.05, 5.05], [20.0, 0.0], [30.0, 5.0]],
                            "name": "Pearl Run"},
                           {"points": [[50.0, 0.0], [55.0, 2.0]]}]}
    rows = recipe_roads.road_operations(drawn)
    assert [(row["id"], row["feature_type"]) for row in rows] == [
        ("edit_azgaar_road_001", "road"), ("edit_azgaar_lane_001", "sea_lane"),
        ("edit_azgaar_lane_002", "sea_lane")]
    road, lane, open_water = rows
    assert lane["origin"] == "azgaar" and lane["name"] == "Pearl Run"
    assert "road_class" not in lane and road["road_class"] == "trunk"
    # Ends drawn on the file's towns are joined to them, as the Road tool joins one.
    assert lane["ends"] == ["Pearl", "Ash"] and road["ends"] == ["Pearl", ""]
    assert open_water["ends"] == ["", ""] and open_water["feature_name"] == (
        "Sea lane 2 from your imported Azgaar map")
    from world.feature_edits import author_road, is_author_road, is_author_route
    assert is_author_route(lane) and not is_author_road(lane)
    assert author_road(lane)["joined"] == [True, True]
    assert recipe_roads.is_recipe_road(lane)
    assert recipe_roads.where_from("edit_azgaar_lane_002") == "your imported Azgaar map"
    assert recipe_roads.describe(rows) == (
        "  1 road and 2 sea lanes from your imported Azgaar map are now yours to "
        "select, remove or redraw in the Sculptor")
    assert recipe_roads.counts(rows) == {"roads_drawn": 0, "roads_imported": 1,
                                         "sea_lanes_drawn": 0, "sea_lanes_imported": 2,
                                         "railways_drawn": 0, "railways_imported": 0}
    # Lanes brought with only the author's places: only the author's lanes.
    from world.import_outcomes import road_fields
    report = {"drawn_canvas": {"roads": [], "sea_lanes": drawn["sea_lanes"]}}
    assert road_fields(report, SimpleNamespace(civilisation="authored")) == {
        "build_sea_lanes": False}
    assert road_fields(report, SimpleNamespace(civilisation="full")) == {}


def test_a_geojson_sea_route_is_a_sea_lane_not_a_road():
    from world import geojson_geometry
    document = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"type": "Sea Lane", "name": "The Grey Passage"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 0]]}},
        {"type": "Feature", "properties": {"kind": "sea route"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [5, 5]]}},
        {"type": "Feature", "properties": {"kind": "route"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [5, 5]]}}]}
    geometry = geojson_geometry.read(document)
    assert [row.get("name") for row in geometry["sea_lanes"]] == ["The Grey Passage", None]
    assert len(geometry["roads"]) == 1
    assert geojson_geometry.carried(geometry)["sea_lanes"] == 2


def _lane_world(**settings):
    from world.settlement import Settlements
    from world.sphere import Grid
    import numpy as np
    shape = (8, 24)
    grid = Grid(shape[1], shape[0], 1000.0)
    config = dataclasses.replace(CONFIG, road_coarsen=1, build_roads=False,
                                 build_sea_lanes=False, **settings)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 9999.0}],
        secondary=[{"row": 3, "col": 11, "coast_distance_km": 9999.0}],
        towns=[{"row": 6, "col": 20}])
    hydrology = SimpleNamespace(max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    land = np.zeros(shape, dtype=bool)
    land[:, :4] = True
    settlement = Settlements(grid, config, np.full(shape, -500.0), land, hydrology,
                             np.zeros(shape, dtype=np.int16), civilization)
    lane = {"id": "edit_azgaar_lane_001", "domain": "settlement", "action": "draw",
            "feature_type": "sea_lane", "origin": "azgaar", "name": "Pearl Run",
            "points": [[float(grid.lon_deg[col]), float(grid.lat_deg[row])]
                       for row, col in ((3, 2), (1, 7), (3, 11))]}
    return settlement, lane


def test_a_sea_lane_is_laid_as_drawn_and_its_switch_is_respected():
    from world.feature_edits import configure_author_roads, report_author_roads
    settlement, lane = _lane_world()
    configure_author_roads(settlement, [lane])
    settlement.build_routes()
    settlement.build_sea_lanes()
    # Generated lanes off ("Only my sea lanes"): the author's lane alone.
    assert len(settlement.sea_lanes) == 1 and settlement.roads == []
    assert settlement.sea_lane_drawn == ["edit_azgaar_lane_001"]
    assert settlement.sea_lane_names == ["Pearl Run"]
    assert settlement.sea_lane_roles == [["C1", "s1"]]
    first, second, span = settlement.sea_lane_ends[0]
    assert (first["row"], second["col"]) == (3, 11) and span > 0
    assert (1, 7) in {tuple(cell) for cell in settlement.sea_lanes[0]}
    (row,) = report_author_roads(settlement, [lane])
    assert row["status"] == "applied" and row["ends"] == ["C1", "s1"]

    settlement, lane = _lane_world(drawn_sea_lanes=False)
    configure_author_roads(settlement, [lane])
    settlement.build_routes()
    settlement.build_sea_lanes()
    assert settlement.sea_lanes == []
    assert report_author_roads(settlement, [lane])[0]["status"] == "lanes_off"


def test_a_drawn_sea_lane_is_its_own_route_named_and_exported_as_yours(tmp_path):
    import numpy as np
    from world.feature_routes import route_name, saved_routes
    shape = (6, 12)
    np.savez_compressed(tmp_path / "world_data.npz", elevation=np.zeros(shape))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "names": {"cities": {"C1": "Namar", "s1": "Orda"}}}))
    (tmp_path / "atlas_source.json").write_text(json.dumps({
        "civilization": {"cradles": [{"row": 1, "col": 1}], "secondary": [{"row": 4, "col": 8}]},
        "settlement": {"roads": [], "sea_lanes": [[[1, 1], [2, 4], [4, 8]], [[1, 1], [4, 8]]],
                       "sea_lane_roles": [["C1", "s1"], ["C1", "s1"]],
                       "sea_lane_drawn": ["edit_azgaar_lane_001", None],
                       "sea_lane_names": [None, None]}}))
    routes = saved_routes(str(tmp_path), shape)
    assert [route["id"] for route in routes] == [
        "settlement:sea_lane:drawn:edit_azgaar_lane_001", "settlement:sea_lane:C1~s1"]
    assert route_name(str(tmp_path), routes[0]) == "Namar–Orda sea lane"
    from world.cell_inspector import FEATURE_EDIT_ACTIONS
    assert FEATURE_EDIT_ACTIONS["drawn_road"] == ("select", "remove", "reshape")


def test_a_canvas_roads_name_and_rank_reach_the_worlds_road(tmp_path):
    """The canvas Road tool's Name and Rank, and its sea lanes, through the upload."""
    import base64
    import io
    import numpy as np
    from PIL import Image
    from studio_routes.jobs import _terrain_upload
    grey = np.full((64, 128), 77, dtype=np.uint8)
    grey[12:52, 20:100] = 148
    buffer = io.BytesIO()
    Image.fromarray(grey, mode="L").save(buffer, "PNG")
    upload = {"name": "drawn-world.png",
              "data_url": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(),
              "drawn": {"width": 128, "height": 64, "strokes": 1, "tools": ["land", "road"],
                        "roads": [{"points": [[-20.0, 10.0], [0.0, 12.0]],
                                   "name": "The Salt Road", "road_class": "trunk"}],
                        "sea_lanes": [{"points": [[-60.0, 0.0], [-40.0, 2.0]],
                                       "name": "Grey Passage"}]},
              "interpretation": {"confirmed": True, "kind": "heightfield",
                                 "operations": [], "sea_level": 0.5}}
    prepared = _terrain_upload(upload, str(tmp_path))
    drawn = prepared["preparation"]["report"]["drawn_canvas"]
    assert "source" not in drawn and drawn["sea_lane_count"] == 1
    road, lane = recipe_roads.road_operations(drawn)
    assert (road["id"], road["name"], road["road_class"], road["origin"]) == (
        "edit_canvas_road_001", "The Salt Road", "trunk", "blank_canvas")
    assert (lane["id"], lane["name"], lane["feature_type"]) == (
        "edit_canvas_lane_001", "Grey Passage", "sea_lane")

    # Replicated from an imported Azgaar world (the recipe's drawing says
    # where it came from, and the foundation is a picture): still Azgaar's.
    upload["drawn"]["source"] = "azgaar"
    replicated = _terrain_upload(upload, str(tmp_path))
    drawn = replicated["preparation"]["report"]["drawn_canvas"]
    assert drawn["source"] == "azgaar"
    assert [row["id"] for row in recipe_roads.road_operations(drawn)] == [
        "edit_azgaar_road_001", "edit_azgaar_lane_001"]
    assert recipe_roads.where_from("edit_azgaar_road_001") == "your imported Azgaar map"


def test_a_world_recipe_keeps_where_its_roads_came_from(tmp_path):
    from world.world_recipe import _terrain_from_world
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "using_kind": "heightfield", "source_filename": "realm.json",
        "drawn_canvas": {"source": "azgaar", "roads_adopted": True,
                         "roads": [{"points": [[0, 0], [5, 5]], "name": "Kings Highway"}],
                         "sea_lanes": [{"points": [[10, 0], [15, 5]]}]}}))
    (tmp_path / "source_heightfield.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    notes = []
    terrain = _terrain_from_world(str(tmp_path), {}, notes, embed=False)
    assert terrain["drawn"]["source"] == "azgaar"
    assert terrain["drawn"]["roads"][0]["name"] == "Kings Highway"
    assert len(terrain["drawn"]["sea_lanes"]) == 1


# ---------------------------------------------------------------------------
# A real world: drawn on the canvas, then made before this, then edited
# ---------------------------------------------------------------------------

def _settlement(world: Path) -> dict:
    return json.loads((world / "atlas_source.json").read_text())["settlement"]


def _edits(world: Path) -> list:
    return json.loads((world / "overrides.json").read_text())["feature_removals"]


@pytest.fixture(scope="module")
def canvas(tmp_path_factory):
    """A world generated from a recipe whose drawing has one road."""
    root = tmp_path_factory.mktemp("recipe-roads")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        built.mkdir()
        (built / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": {
            "cities": [{"name": "Westhold", "kind": "town", "lon": -40.0, "lat": 12.0}],
            "road_count": 1, "roads": [{"points": [[-40.0, 12.0], [-10.0, 15.0], [20.0, 8.0]]}]}}))
        log = []
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=96, height=48, out_dir=str(built), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False, log_callback=log.append)
        library = SimpleNamespace(root=root, built=built, log="\n".join(log), live=root / "live")

        def rebuild(source: Path, name: str, *, edits=None, merge=True, recipe=None,
                    forget=False):
            from world.override import resimulate_with_overrides
            shutil.rmtree(library.live, ignore_errors=True)
            shutil.copytree(source, library.live)
            if forget:
                # A world made before canvas roads were real roads.
                (library.live / "overrides.json").unlink(missing_ok=True)
            if recipe is not None:
                (library.live / "terrain_import_recipe.json").write_text(json.dumps(recipe))
            config = json.loads((library.live / "world_config.json").read_text())
            lines = []
            resimulate_with_overrides("probe", int(config["seed"]), "balanced", edits or {},
                                      output_dir=str(library.live), register=False,
                                      merge_existing=merge, name_continuity=True,
                                      log_callback=lines.append)
            target = root / name
            shutil.rmtree(target, ignore_errors=True)
            os.rename(library.live, target)
            return target, "\n".join(lines)

        library.rebuild = rebuild
        # The Studio's grid floor moves a 96-cell world on its first rebuild;
        # build from there, as the peoples tests do.
        library.first, library.first_log = rebuild(built, "first")
        yield library
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


ROAD = "edit_canvas_road_001"
ROUTE = f"settlement:road:drawn:{ROAD}"


def test_a_canvas_road_is_a_road_from_the_first_build(canvas):
    world = canvas.built
    assert "1 road from your drawing is now yours to select" in canvas.log
    (edit,) = _edits(world)
    assert (edit["id"], edit["origin"], edit["action"]) == (ROAD, "blank_canvas", "draw")
    recipe = json.loads((world / "terrain_import_recipe.json").read_text())["drawn_canvas"]
    assert recipe["roads_adopted"] is True and len(recipe["roads"]) == 1
    summary = json.loads((world / "world_summary.json").read_text())
    assert [row["status"] for row in summary["feature_edits"]["settlement"]
            if row.get("action") == "draw"] == ["applied"]
    # A town drawn with no realm round it keeps its own name (it used to be
    # named by the world, so a road drawn to it was called after a stranger).
    assert "Westhold" in summary["names"]["cities"].values()
    features = json.loads((world / "world_features.geojson").read_text())["features"]
    assert [row["properties"]["source"] for row in features
            if row["properties"].get("edit_id") == ROAD] == ["author"]

    # Its first rebuild finds it among the world's edits and hands nothing over.
    world = canvas.first
    assert "is now yours to select" not in canvas.first_log
    assert [edit["id"] for edit in _edits(world)] == [ROAD]
    settlement = _settlement(world)
    assert settlement["road_drawn"].count(ROAD) == 1

    # Every reader of the world's roads sees it: routes, selection, GeoJSON,
    # the lore map's road layer, KML.
    from world.feature_routes import build_route_feature_operation, saved_routes
    from world.feature_selection import selection_mask
    assert ROUTE in [route["id"] for route in saved_routes(str(world))]
    mask, label = selection_mask(str(world), ROUTE)
    assert mask.any() and label == "road"
    with pytest.raises(ValueError, match="redraw it"):
        build_route_feature_operation(str(world), ROUTE, "reroute", latitude=0.0, longitude=0.0)
    features = json.loads((world / "world_features.geojson").read_text())["features"]
    (road,) = [row["properties"] for row in features if row["properties"].get("edit_id") == ROAD]
    assert (road["type"], road["source"]) == ("Road", "author")
    from world.lore_map import build_lore_overlay
    overlay = build_lore_overlay(str(world))
    assert [row["source"] for row in overlay["routes"]
            if row["id"] == road["id"]] == ["author"]
    assert not [row for row in overlay["routes"] if row["category"] == "drawn_roads"]
    from world.kml_export import places_kml
    kml = places_kml(str(world))
    assert kml["routes"]["your_roads"] == 1
    ET.fromstring(kml["kml"].encode("utf-8"))


def test_a_rebuild_keeps_it_and_does_not_hand_it_over_twice(canvas):
    again, log = canvas.rebuild(canvas.first, "again")
    assert "is now yours to select" not in log
    # Nothing the simulation reads changed: generation and its first rebuild agree.
    assert "starts at the names" in log, log
    assert [edit["id"] for edit in _edits(again)] == [ROAD]
    assert _settlement(again)["road_drawn"].count(ROAD) == 1


def test_removing_it_in_the_sculptor_removes_it_for_good(canvas):
    # Remove withdraws the applied edit: the Sculptor sends the whole list without it.
    removed, log = canvas.rebuild(canvas.first, "removed",
                                  edits={"feature_removals": []}, merge=False)
    assert "is now yours to select" not in log
    assert _edits(removed) == []
    assert ROAD not in _settlement(removed)["road_drawn"]
    later, _log = canvas.rebuild(removed, "removed-later")
    assert ROAD not in _settlement(later)["road_drawn"]


def test_a_world_made_before_gets_its_roads_on_its_next_rebuild(canvas):
    """A world built when drawn roads were only drawn over the map: its next
    rebuild hands them over, and starts at the peoples to lay them."""
    summary = json.loads((canvas.first / "world_summary.json").read_text())
    first, second = summary["cradles"][:2]
    middle = [(first["lon"] + second["lon"]) / 2, (first["lat"] + second["lat"]) / 2 + 1.0]
    recipe = json.loads((canvas.first / "terrain_import_recipe.json").read_text())
    drawn = recipe["drawn_canvas"]
    drawn.pop("roads_adopted")
    # Drawn from one town to the other, as a file's named trunk road.
    drawn["roads"] = [{"points": [[first["lon"], first["lat"]], middle,
                                  [second["lon"], second["lat"]]],
                       "name": "The Salt Road", "road_class": "trunk"}]
    # And a sea lane from the second town to the third, as an Azgaar map's
    # sea route comes through.
    third = summary["cradles"][2]
    drawn["sea_lanes"] = [{"points": [[second["lon"], second["lat"]],
                                       [third["lon"], third["lat"]]], "name": "Pearl Run"}]
    rebuilt, log = canvas.rebuild(canvas.first, "made-before", recipe=recipe, forget=True)
    assert "1 road and 1 sea lane from your drawing are now yours to select" in log
    # Neither the ground nor anything but the peoples reads the recipe's roads.
    # Since 3a6db7fd8 a peoples rebuild whose civilisation and fantasy inputs
    # are unchanged resumes after them from their authenticated checkpoints;
    # either way no ground stage runs again.
    assert ("starts at the peoples" in log
            or "rebuild resumes after civilisation" in log
            or "rebuild resumes after fantasy" in log), log
    edit, lane = _edits(rebuilt)
    assert (edit["id"], edit["name"], edit["road_class"]) == (ROAD, "The Salt Road", "trunk")
    assert (lane["id"], lane["feature_type"], lane["ends"]) == (
        "edit_canvas_lane_001", "sea_lane", ["", ""])
    lanes = _settlement(rebuilt)
    at = lanes["sea_lane_drawn"].index("edit_canvas_lane_001")
    assert lanes["sea_lane_names"][at] == "Pearl Run"
    assert lanes["sea_lane_roles"][at] == ["C2", "C3"]  # joined to the towns
    exported = [row["properties"] for row in json.loads(
        (rebuilt / "world_features.geojson").read_text())["features"]
        if row["properties"].get("type") == "Sea Lane"
        and row["properties"].get("source") == "author"]
    assert [(row["name"], row["origin"]) for row in exported] == [("Pearl Run", "blank_canvas")]
    from world.kml_export import places_kml
    assert places_kml(str(rebuilt))["routes"]["your_sea_lanes"] == 1
    assert json.loads((rebuilt / "terrain_import_recipe.json").read_text())[
        "drawn_canvas"]["roads_adopted"] is True
    settlement = _settlement(rebuilt)
    index = settlement["road_drawn"].index(ROAD)
    assert settlement["road_names"][index] == "The Salt Road"
    assert settlement["road_class"][index] == "trunk"
    assert settlement["road_ends"][index] == ["C1", "C2"]  # joined to the towns
    features = json.loads((rebuilt / "world_features.geojson").read_text())["features"]
    assert "The Salt Road" in [row["properties"].get("name") for row in features
                               if row["properties"].get("source") == "author"]
    # The vector map names it as the file did.
    from world import vector_map
    document = vector_map.build_vector_map(str(rebuilt), layers=["routes"])
    labels = []

    def collect(layer):
        labels.extend(item.label for item in layer.items)
        for sub in layer.sublayers:
            collect(sub)
    for layer in document.layers:
        collect(layer)
    assert "Road: The Salt Road" in labels
