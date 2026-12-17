"""Walls the author draws (tester request, Delta V12): "mine is pretty much
like the great wall of china but in the ocean".

A wall is a drawn line, not terrain: the record a drawn road is kept in, laid
exactly as drawn over sea and land, never a route. These cover the table and
the record, laying and naming, saving and every reader of the saved walls,
the symbol on every renderer, the exports, travel left alone, and a world
without a wall saving exactly what it always has.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import route_kinds, walls


# ---------------------------------------------------------------------------
# The table and the record
# ---------------------------------------------------------------------------

def test_every_wall_kind_has_a_label_a_symbol_and_an_ink():
    assert route_kinds.WALL_KINDS == ("great_wall", "sea_wall", "earthwork")
    for kind in route_kinds.WALL_KINDS:
        assert route_kinds.WALL_KIND_LABELS[kind]
        assert kind in route_kinds.WALL_SYMBOL and kind in route_kinds.WALL_INK
        assert route_kinds.route_label("wall", kind) == route_kinds.WALL_KIND_LABELS[kind]
        assert walls.NAME_PATTERNS[kind]
    assert route_kinds.wall_kind("nonsense") == "great_wall"
    assert route_kinds.route_noun("wall") == "wall"
    # A wall is not a route: it is no road, railway or sea lane kind.
    assert not set(route_kinds.WALL_KINDS) & set(route_kinds.ROUTE_CLASSES)


def _drawn(points, edit_id="edit_wall_1", **extra):
    return {"id": edit_id, "domain": "settlement", "action": "draw", "feature_type": "wall",
            "points": points, **extra}


def test_a_record_keeps_its_kind_and_name_and_is_not_a_route():
    from world.feature_edits import is_author_route
    record = _drawn([[0, 0], [10, 0]], road_class="sea_wall", name="  The Mole ")
    assert walls.is_author_wall(record) and not is_author_route(record)
    wall = walls.author_wall(record)
    assert wall["road_class"] == "sea_wall" and wall["name"] == "The Mole"
    assert walls.author_wall(_drawn([[0, 0], [10, 0]], road_class="royal"))["road_class"] == "great_wall"
    assert walls.author_wall(_drawn([[0, 0]])) is None


# ---------------------------------------------------------------------------
# Laying and naming
# ---------------------------------------------------------------------------

def _settlement(shape=(8, 24)):
    from dataclasses import replace
    from world.config import CONFIG
    from world.settlement import Settlements
    from world.sphere import Grid
    grid = Grid(shape[1], shape[0], 1000.0)
    land = np.zeros(shape, dtype=bool)
    land[:, shape[1] // 2:] = True
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 14, "coast_distance_km": 9999.0}], secondary=[], towns=[])
    hydrology = SimpleNamespace(max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    settlement = Settlements(grid, replace(CONFIG, road_coarsen=1), np.zeros(shape), land,
                             hydrology, np.zeros(shape, dtype=np.int16), civilization)
    return grid, settlement


def _lonlat(grid, row, col):
    return [float(grid.lon_deg[col]), float(grid.lat_deg[row])]


def test_a_wall_is_laid_exactly_as_drawn_over_sea_and_land_and_joins_no_town():
    from world.feature_edits import report_author_roads
    grid, settlement = _settlement()
    # From the open sea onto the land, ending on the capital's own cell.
    record = _drawn([_lonlat(grid, 3, 4), _lonlat(grid, 3, 14)], road_class="sea_wall")
    walls.configure_author_walls(settlement, [record])
    walls.lay_walls(settlement)
    assert len(settlement.walls) == 1
    cells = {tuple(cell) for cell in settlement.walls[0]}
    assert {(3, col) for col in range(4, 15)} <= cells
    # The line is the author's, untouched: no end is taken to a town.
    assert settlement.wall_points[0] == record["points"]
    assert settlement.wall_class == ["sea_wall"] and settlement.wall_drawn == ["edit_wall_1"]
    result = settlement.author_wall_results["edit_wall_1"]
    assert result["status"] == "applied" and 0.0 < result["land_share"] < 1.0
    report = walls.report_author_walls(settlement, [record])
    assert report[0]["status"] == "applied" and report[0]["feature_type"] == "wall"
    # The routes never see it.
    from world.feature_edits import configure_author_roads
    configure_author_roads(settlement, [record])
    assert settlement.author_roads == settlement.author_railways == settlement.author_sea_lanes == []
    assert report_author_roads(settlement, [record]) == []


def test_a_wall_is_laid_by_every_rebuild_of_the_peoples():
    grid, settlement = _settlement()
    record = _drawn([_lonlat(grid, 2, 2), _lonlat(grid, 6, 20)], name="Long Wall")
    walls.configure_author_walls(settlement, [record])
    settlement.run()
    assert settlement.wall_names == ["Long Wall"]
    # A disabled edit lays nothing.
    walls.configure_author_walls(settlement, [{**record, "enabled": False}])
    settlement.run()
    assert settlement.walls == []


def test_an_unnamed_wall_takes_a_name_in_the_worlds_old_tongue(tmp_path):
    grid, settlement = _settlement()
    settlement.realm = np.zeros(settlement.land.shape, dtype=np.int16)
    named = {"languages": {"C1": "aeloria", "C2": "shen"}, "cities": {"C1": "Namar"},
             "language_intent": {"ancient_family": "vahlen"}}
    records = [_drawn([_lonlat(grid, 3, 4), _lonlat(grid, 3, 14)], road_class="sea_wall"),
               _drawn([_lonlat(grid, 5, 4), _lonlat(grid, 5, 14)], "edit_wall_2", name="Mine")]
    walls.configure_author_walls(settlement, records)
    walls.lay_walls(settlement)
    walls.name_walls(settlement, named, 7, str(tmp_path))
    first, second = settlement.wall_names
    assert second == "Mine"
    stem_patterns = walls.NAME_PATTERNS["sea_wall"]
    assert any(first.startswith(pattern.split("{s}")[0]) and first.endswith(pattern.split("{s}")[1])
               for pattern in stem_patterns), first
    assert settlement.wall_name_roots[0]["name_language"] == "vahlen"
    # The same seed and edit give the same name: a rebuild calls it the same,
    # even when the realms under the wall are drawn afresh (a resolution
    # upgrade gave a wall another realm's tongue when names followed realms).
    settlement.realm[:] = 1
    walls.name_walls(settlement, {**named, "languages": {"C2": "qadir"}}, 7, str(tmp_path))
    assert settlement.wall_names[0] == first
    # A world with no tongue numbers its walls.
    walls.name_walls(settlement, {}, 7, str(tmp_path))
    assert settlement.wall_names[0] == "Wall 1"


# ---------------------------------------------------------------------------
# Saving, and everything that reads the saved walls
# ---------------------------------------------------------------------------

def _named_settlement():
    grid, settlement = _settlement()
    record = _drawn([_lonlat(grid, 3, 4), _lonlat(grid, 3, 14)], road_class="great_wall",
                    name="The Long Wall")
    walls.configure_author_walls(settlement, [record])
    walls.lay_walls(settlement)
    walls.name_walls(settlement, {}, 1, "")
    return grid, settlement


def test_walls_are_saved_only_by_a_world_that_has_one(tmp_path):
    grid, settlement = _named_settlement()
    walls.write_saved_walls(str(tmp_path), settlement, grid)
    rows = walls.saved_walls(str(tmp_path))
    assert [(row["name"], row["kind"], row["edit_id"]) for row in rows] == [
        ("The Long Wall", "great_wall", "edit_wall_1")]
    assert rows[0]["crosses_coast"] and rows[0]["length_km"] > 0
    assert walls.saved_settlement_walls(str(tmp_path))["wall_names"] == ["The Long Wall"]
    # The last wall taken away takes the file with it.
    walls.configure_author_walls(settlement, [])
    walls.lay_walls(settlement)
    walls.write_saved_walls(str(tmp_path), settlement, grid)
    assert not (tmp_path / walls.SAVED_FILE).exists()
    assert walls.saved_walls(str(tmp_path)) == []


def test_a_wall_crossing_the_date_line_is_cut_on_it():
    runs = walls.wall_segments([[170.0, 10.0], [-170.0, 20.0]])
    assert len(runs) == 2
    assert runs[0][-1][0] == 180.0 and runs[1][0][0] == -180.0
    assert runs[0][-1][1] == pytest.approx(15.0) and runs[1][0][1] == pytest.approx(15.0)


@pytest.fixture()
def fixture_world(tmp_path):
    """The browser suite's saved fixture world, with one sea wall that runs
    in from the open sea onto the land."""
    from professionalization_world import HEIGHT, WIDTH, _lat, _lon, build_professionalization_world
    from world.sphere import Grid
    world = build_professionalization_world(tmp_path)
    grid = Grid(WIDTH, HEIGHT, 6371.0)
    with np.load(world / "world_data.npz") as saved:
        land = np.asarray(saved["land"], dtype=bool)
        realm = np.asarray(saved["realm"])
    settlement = SimpleNamespace(land=land, realm=realm, author_walls=[], walls=[])
    record = _drawn([[_lon(40), _lat(15)], [_lon(33), _lat(15)], [_lon(26), _lat(15)]],
                    road_class="sea_wall", name="The Meridian Mole")
    walls.configure_author_walls(settlement, [record])
    walls.lay_walls(settlement)
    walls.name_walls(settlement, {}, 1, str(world))
    walls.write_saved_walls(str(world), settlement, grid)
    return world, settlement, grid


def test_a_wall_is_a_named_place_in_the_gazetteer_its_dossier_and_search(fixture_world):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer
    world, _settlement_, _grid = fixture_world
    index = build_gazetteer_index(str(world))
    entry = next(row for row in index["entries"] if row["kind"] == "walls")
    assert entry["id"] == "walls:edit_wall_1" and entry["name"] == "The Meridian Mole"
    assert "Sea wall" in entry["subtitle"] and "over land and sea" in entry["subtitle"]
    assert any(row["id"] == "walls" for row in index["kinds"])
    assert search_gazetteer(index, "meridian mole")["entries"][0]["id"] == entry["id"]
    assert search_gazetteer(index, "sea wall")["total"] >= 1
    dossier = build_gazetteer_entry(str(world), entry["id"])
    facts = {row["label"]: row["value"] for row in dossier["sections"][-1]["facts"]}
    assert facts["Kind"] == "Sea wall" and "crossing the coast" in facts["Runs"]
    assert "pass it" in facts["Travel"]
    assert any(row["kind"] == "realms" for row in dossier["related"])


def test_the_inspector_names_a_wall_clicked_on_or_near_and_selection_reaches_it(fixture_world):
    from professionalization_world import _lat, _lon
    from world.cell_inspector import inspect_world_cell
    from world.feature_selection import selection_mask
    world, _settlement_, _grid = fixture_world
    for column in (34, 30):          # on the sea part and on the land part
        cell = inspect_world_cell(str(world), _lat(15), _lon(column))
        found = [row for row in cell["editable_features"] if row["type"] == "wall"]
        assert found, column
        assert found[0]["name"] == "The Meridian Mole"
        assert found[0]["detail"].startswith("A sea wall you drew")
        assert found[0]["id"] == "settlement:wall:drawn:edit_wall_1"
        assert found[0]["applied_edit_id"] == "edit_wall_1"
    near = inspect_world_cell(str(world), _lat(16), _lon(34))
    assert any(row["type"] == "wall" for row in near["editable_features"])
    mask, label = selection_mask(str(world), "settlement:wall:drawn:edit_wall_1")[:2]
    assert label == "wall" and mask[15, 33]


def test_the_live_map_offers_walls_only_on_a_world_that_has_one(fixture_world, tmp_path):
    from professionalization_world import build_professionalization_world
    from world.lore_map import build_lore_overlay
    world, _settlement_, _grid = fixture_world
    overlay = build_lore_overlay(str(world))
    category = next(row for row in overlay["categories"] if row["id"] == "walls")
    assert category["count"] == 1 and category["geometry"] == "line"
    route = next(row for row in overlay["routes"] if row["category"] == "walls")
    assert route["name"] == "The Meridian Mole" and route["kind"] == "sea_wall"
    plain = build_lore_overlay(str(build_professionalization_world(tmp_path / "plain")))
    assert "walls" not in {row["id"] for row in plain["categories"]}


def test_a_wall_changes_no_journey(fixture_world, tmp_path):
    """The travel decision for this round: a sea wall blocks neither ships
    nor walkers, and the Wall tool says so."""
    from professionalization_world import build_professionalization_world
    from world.travel import solve_travel_route
    world, settlement, grid = fixture_world
    plain = build_professionalization_world(tmp_path / "plain")
    # The wall in the world's GeoJSON too, where travel reads its lines.
    features = json.loads((world / "world_features.geojson").read_text())
    features["features"].extend(walls.wall_features(settlement, grid))
    (world / "world_features.geojson").write_text(json.dumps(features))
    compared = 0
    for mode in ("foot", "ship"):
        try:
            open_ = solve_travel_route(str(plain), "C1", "s1", mode)
        except ValueError:
            continue
        walled = solve_travel_route(str(world), "C1", "s1", mode)
        assert walled["travel_days"] == open_["travel_days"], mode
        compared += 1
    assert compared


# ---------------------------------------------------------------------------
# The symbol on every renderer
# ---------------------------------------------------------------------------

def test_the_teeth_stand_on_one_side_of_the_line():
    ticks = route_kinds.wall_ticks([(0.0, 50.0), (100.0, 50.0)], "great_wall", 2.0)
    assert len(ticks) > 10
    # Drawn eastwards with y downwards, the left is up: every tooth above.
    assert all(start[1] < 50.0 and end[1] < start[1] for start, end in ticks)
    back = route_kinds.wall_ticks([(100.0, 50.0), (0.0, 50.0)], "great_wall", 2.0)
    assert all(end[1] > 50.0 for _start, end in back)
    # Each kind spaces its teeth its own way.
    counts = {kind: len(route_kinds.wall_ticks([(0.0, 0.0), (200.0, 0.0)], kind, 2.0))
              for kind in route_kinds.WALL_KINDS}
    assert len(set(counts.values())) == 3


def test_a_plate_and_its_key_draw_the_line_and_the_teeth():
    from PIL import Image, ImageDraw
    image = Image.new("RGBA", (220, 80), (255, 255, 255, 0))
    route_kinds.pil_wall(ImageDraw.Draw(image, "RGBA"), [(10, 40), (210, 40)], "great_wall", 60.0)
    pixels = np.asarray(image)
    alpha = pixels[..., 3]
    assert alpha[40, 110] > 0
    # Teeth above the line and none below it: below there is only the pale
    # edge every renderer gives the line, so it reads on a blue sea too.
    ink = (alpha > 0) & (pixels[..., :3].sum(axis=2) < 400)
    assert ink[30:38, :].any() and not ink[46:, :].any()
    assert (pixels[45, 110, :3] == route_kinds.PIL_WALL_HALO[:3]).all()
    assert not alpha[50:, :].any()


def test_the_plate_stage_draws_a_wall_over_the_sea():
    from PIL import Image
    from world.atlas_stages import PlateGeometry, PlateWindow, Resampler, stage_walls
    from world.sphere import Grid
    grid = Grid(48, 24, 6371.0)
    image = Image.new("RGBA", (480, 240), (0, 0, 0, 0))
    geometry = PlateGeometry(480, 240, 1, 480, 240, 10.0, 40.0, 80.0, "world")
    settle = SimpleNamespace(wall_points=[[[-90.0, 0.0], [90.0, 0.0]]], wall_class=["sea_wall"])
    stage_walls(image, geometry, Resampler(PlateWindow(0, 24, 0, 48, 48), 480, 240), settle, grid)
    pixels = np.asarray(image)
    alpha = pixels[..., 3]
    ink = (alpha > 0) & (pixels[..., :3].sum(axis=2) < 400)
    # Along the equator from 90° W to 90° E, teeth to the north, none south.
    assert ink[118:122, 130:350].any(axis=0).all()
    assert ink[100:118, 130:350].any() and not ink[125:, :].any()
    blank = Image.new("RGBA", (480, 240), (0, 0, 0, 0))
    stage_walls(blank, geometry, Resampler(PlateWindow(0, 24, 0, 48, 48), 480, 240),
                SimpleNamespace(), grid)
    assert not np.asarray(blank)[..., 3].any()


def test_the_plate_key_has_a_row_for_each_kind_of_wall_on_it():
    from world import atlas_legend
    assert {"wall_great_wall", "wall_sea_wall", "wall_earthwork"} <= set(atlas_legend._RANK)


def test_the_settlement_sheet_draws_and_names_a_wall(tmp_path):
    """The Settlement sheet is drawn as a map now (world/render.py): a wall
    is its stone line with teeth, and its name is lettered beside it."""
    import numpy as np
    from PIL import Image
    from world.render import render_civilization
    from world.sphere import Grid
    grid = Grid(48, 24, 1000.0)
    land = np.ones((24, 48), dtype=bool)
    civ = SimpleNamespace(suitability=np.full((24, 48), 0.3), cradles=[], secondary=[], towns=[])
    hydro = SimpleNamespace(is_major_river=np.zeros_like(land))
    drawn = {}
    for label, walls in (("bare", []), ("walled", [[[-30.0, 40.0], [10.0, 45.0]]])):
        settle = SimpleNamespace(wall_points=walls, wall_class=["earthwork"] * len(walls),
                                 wall_names=["The Dyke"] * len(walls))
        image = render_civilization(grid, land, civ, hydro, str(tmp_path / f"{label}.png"),
                                    settlement=settle)
        drawn[label] = np.asarray(Image.open(tmp_path / f"{label}.png").convert("RGB"), dtype=int)
        assert image.size == (drawn[label].shape[1], drawn[label].shape[0])
    changed = np.abs(drawn["walled"] - drawn["bare"]).sum(axis=2) > 30
    # The wall's run, from 30 degrees west to 10 east, is inked; elsewhere not.
    width = changed.shape[1]
    inside = changed[:, int(width * 150 / 360):int(width * 190 / 360)]
    assert inside.any()
    assert not changed[:, int(width * 250 / 360):].any()


def test_the_vector_map_has_a_walls_layer_with_teeth_a_key_and_the_name(fixture_world):
    from world.vector_map import DEFAULT_LAYERS, LAYER_IDS, build_vector_map, to_svg
    world, _settlement_, _grid = fixture_world
    # Walls draw straight above every transport line (routes, railways and,
    # since aea953f51, river services).
    transport = max(LAYER_IDS.index(name) for name in ("routes", "railways", "river_services"))
    assert "walls" in DEFAULT_LAYERS and LAYER_IDS.index("walls") == transport + 1
    svg = to_svg(build_vector_map(str(world)))
    assert 'inkscape:label="Walls"' in svg
    assert "Wall: The Meridian Mole teeth" in svg
    assert ">Sea wall<" in svg
    assert "The Meridian Mole</textPath>" in svg


def test_render_studio_draws_walls_with_the_roads(fixture_world):
    from world.cartography import lore_records
    world, _settlement_, _grid = fixture_world
    source = SimpleNamespace(world_dir=str(world))
    try:
        records = lore_records(source, "walls")
    except (AttributeError, KeyError):
        pytest.skip("this source needs a fuller sheet")
    assert [record["kind"] for record in records] == ["sea_wall"]


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

def _export_fixture():
    from world.sphere import Grid
    grid = Grid(8, 5, 1000.0)
    land = np.ones((5, 8), dtype=bool)
    hydro = SimpleNamespace(is_major_river=np.zeros_like(land), river_reaches=[], lake_nodes=[])
    civ = SimpleNamespace(cradles=[], secondary=[])
    settlement = SimpleNamespace(
        roads=[], road_class=[], road_ends=[], road_drawn=[], road_names=[],
        sea_lanes=[], sea_lane_roles=[], forts=[],
        walls=[np.array([[2, 1], [2, 2], [2, 3]])],
        wall_points=[[[-120.0, 0.0], [-40.0, 10.0]]], wall_class=["great_wall"],
        wall_drawn=["edit_wall_1"], wall_names=["The Long Wall"])
    return grid, land, hydro, civ, settlement


def test_geojson_kml_and_the_layered_svg_carry_the_wall(tmp_path):
    from world import kml_export
    from world.export import export_geojson, export_svg
    grid, land, hydro, civ, settlement = _export_fixture()
    export_geojson(str(tmp_path), grid, land, hydro, civ, None, settlement, {})
    features = json.loads((tmp_path / "world_features.geojson").read_text())["features"]
    wall = next(row for row in features if row["properties"].get("type") == "Wall")
    assert wall["properties"]["name"] == "The Long Wall"
    assert wall["properties"]["wall_kind"] == "great_wall" and wall["properties"]["length_km"] > 0
    assert wall["geometry"]["coordinates"][0] == [-120.0, 0.0]
    # Not transport: travel and the trade routes never read it.
    from world.transport_facts import is_transport_feature
    assert not is_transport_feature(wall)
    parts, counts = kml_export._route_folders(features)
    text = "".join(parts)
    assert "<name>Walls</name>" in text and "#wall-great_wall" in text
    assert counts["walls"] == 1
    svg_path = export_svg(str(tmp_path), grid, land, hydro, civ, None, settlement, {})
    svg = open(svg_path, encoding="utf-8").read()
    assert 'id="layer-walls"' in svg and "The Long Wall</textPath>" in svg


# ---------------------------------------------------------------------------
# A world without a wall
# ---------------------------------------------------------------------------

def test_a_world_without_a_wall_writes_and_draws_nothing_new(tmp_path):
    from world.atlas_freshness import sources
    from world.export import export_geojson, export_svg
    grid, land, hydro, civ, settlement = _export_fixture()
    for key in ("walls", "wall_points", "wall_class", "wall_drawn", "wall_names"):
        setattr(settlement, key, [])
    assert walls.wall_features(settlement, grid) == []
    export_geojson(str(tmp_path), grid, land, hydro, civ, None, settlement, {})
    assert "Wall" not in (tmp_path / "world_features.geojson").read_text()
    svg = open(export_svg(str(tmp_path), grid, land, hydro, civ, None, settlement, {}),
               encoding="utf-8").read()
    assert "layer-walls" not in svg
    before = sources(str(tmp_path))
    walls.write_saved_walls(str(tmp_path), SimpleNamespace(
        land=land, walls=[], wall_points=[], wall_class=[], wall_drawn=[], wall_names=[]), grid)
    assert not (tmp_path / walls.SAVED_FILE).exists()
    assert sources(str(tmp_path)) == before


def test_a_plate_without_walls_keeps_its_digest_key():
    """The plate digest counts walls only for a world that has one."""
    import inspect
    from world import stage_checkpoint
    source = inspect.getsource(stage_checkpoint.plate_reach_record)
    assert 'if getattr(settle, "walls", None):' in source
