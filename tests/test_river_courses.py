"""A river and the river leaving the lake it runs through are one named river.

Traced rivers end at a lake shore, so the river feeding a lake and the river
draining it were two rivers with two names, and the lower one measured its
length from the outlet (the cross-output audit of 2026-10-10, finding 2).
world/river_courses joins them into one course from the farthest source to
the end, and saves that once for every reader.
"""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache

import numpy as np
import pytest

from world.config import CONFIG
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph, saved_course_reaches
from world.river_courses import (course_number, course_numbers, course_stretches, courses_from_records, ends_in,
                                 numbered_courses, river_courses, upper_courses)
from world.sphere import Grid

W, H = 96, 24
#: An equatorial lowland's year, Borneo's: the first valley lies at 4 S and
#: the second fixture's rival river rises at 3 S. Both grids run from pole
#: to pole and every row drains to a valley, and the soil's demand reads
#: each latitude's sun (Priestley and Taylor's, world/soil_water.py), so the
#: rain must outrun the demand on every row for the slopes to shed water as
#: evenly as these courses are read: here 1,290 mm a year at the equator and
#: 3,000 at the poles. 1,600 mm at 15 C, the year these tests were written
#: on when the demand ignored the sun, runs off 28 mm at 3 S and 1,600 at the
#: poles, and the rival river does not rise.
RAIN_MM, TEMPERATURE_C = 3000.0, 26.0


def _valley(*, lake=True):
    """A valley falling west to the sea, with a hollow that fills and
    overflows on its way and a side valley entering the hollow from the north."""
    cfg = replace(CONFIG, width=W, height=H, radius_km=1200.0, erosion_passes=0,
                  river_threshold_km2=2000.0, lake_min_area_km2=500.0, lake_min_depth_m=20.0,
                  lake_evaporation_scale=0.0, lake_seepage_mm_yr=0.0)
    grid = Grid(W, H, cfg.radius_km)
    rows, cols = np.mgrid[:H, :W]
    # The grid's cells are half as wide as they are tall, so a slope given
    # per cell falls more steeply east-west on the ground. The valley sides
    # fall 90 m a row (60 until GR4, 10 Dec 2026) so the side valley stays
    # below the slopes around it and its river reaches the hollow, now that
    # water is routed by the neighbours' true bearings.
    elev = 20.0 + 25.0 * cols + 90.0 * np.abs(rows - 12)
    side = (rows < 10) & (np.abs(cols - 44) <= 3)
    elev = np.where(side, np.minimum(elev, 1300.0 + 40.0 * (10 - rows) + 80.0 * np.abs(cols - 44)), elev)
    if lake:
        hollow = (np.abs(rows - 12) <= 2) & (cols >= 40) & (cols <= 48)
        elev = np.where(hollow, elev - 600.0 + 30.0 * np.abs(cols - 44), elev)
    elev[:, :3] = -200.0
    land = elev > 0
    return Hydrology(grid, cfg, elev, land, np.full(land.shape, RAIN_MM),
                     np.full(land.shape, TEMPERATURE_C)).run()


@lru_cache(maxsize=None)
def valley(lake=True):
    return _valley(lake=lake)


def _cell(row, col):
    return row * W + col


def test_a_river_through_a_lake_is_one_course_measured_from_its_farthest_source():
    model = valley()
    (lake,) = model.lake_nodes
    assert lake.hydrologically_open
    upper = next(i for i, r in enumerate(model.rivers)
                 if r["terminal_kind"] == "lake" and int(r["path"][0]) == _cell(12, 92))
    lower = next(i for i, r in enumerate(model.rivers) if int(r["path"][0]) == lake.outlet_cell)
    side = next(i for i, r in enumerate(model.rivers) if int(r["path"][0]) == _cell(3, 43))
    trunk, tributary = model.river_courses

    assert trunk["members"] == [upper, lower]
    assert trunk["through_lakes"] == [lake.id]
    assert ends_in(trunk) == ("sea", -1) and trunk["flows_into"] == -1
    assert trunk["source_cell"] == _cell(12, 92)
    assert trunk["mouth"] == model.rivers[lower]["mouth"]
    assert trunk["drainage_km2"] == model.rivers[lower]["drainage_km2"]
    # From the source to the shore, straight across the lake from where the
    # river enters to its outlet, then down the river leaving it.
    above, below = model.rivers[upper], model.rivers[lower]
    shore = int(above["path"][-1])
    step = model.channel_step_km.reshape(-1)
    across = float(model.g.great_circle_km(model.g.xyz.reshape(-1, 3)[shore],
                                           model.g.xyz.reshape(-1, 3)[lake.outlet_cell]))
    assert trunk["length_km"] == pytest.approx(
        above["length_km"] - 0.5 * step[shore] + across + below["length_km"], rel=1e-9)
    assert trunk["length_km"] > above["length_km"] + below["length_km"]

    # The side valley feeds the lake off the main stem: a river of its own,
    # ending in the lake, a tributary of the course that drains it.
    assert tributary["members"] == [side] and not tributary["through_lakes"]
    assert ends_in(tributary) == ("lake", lake.id) and tributary["flows_into"] == 0
    assert tributary["length_km"] == model.rivers[side]["length_km"]

    assert [r["course"] for r in model.rivers] == [
        0 if i in (upper, lower) else 1 for i in range(len(model.rivers))]
    assert {reach["course"] for reach in model.river_reaches} <= {-1, 0, 1}
    upper_cells = set(map(int, above["path"]))
    assert all(reach["course"] == 0 for reach in model.river_reaches
               if int(reach["path"][0]) in upper_cells)
    diagnostics = model.river_diagnostics
    assert (diagnostics["river_courses"], diagnostics["river_systems"],
            diagnostics["courses_through_lakes"], diagnostics["upper_courses_joined"],
            diagnostics["traced_river_ends"]) == (2, 1, 1, 1, 3)


def test_the_graph_saves_each_course_for_readers_to_name_and_draw():
    model = valley()
    graph = build_hydrology_graph(model)
    assert list(graph)[-1] == "main_rivers"
    trunk, tributary = graph["river_courses"]
    lake = model.lake_nodes[0]
    # A course is ranked, and so numbered, as its lowest traced river: the
    # river below the lake is the largest (R1); the upper river's rank (2)
    # names nothing; the side river keeps its own (3).
    side = next(i for i, r in enumerate(model.rivers) if int(r["path"][0]) == _cell(3, 43))
    assert trunk["rank"] == 1 and trunk["ends_in"] == "sea" and trunk["flows_into"] is None
    assert trunk["through_lakes"] == [lake.id]
    assert trunk["length_km"] == pytest.approx(model.river_courses[0]["length_km"], abs=1e-4)
    assert trunk["source"]["cell"] == _cell(12, 92)
    assert tributary["rank"] == side + 1 == 3
    assert tributary["ends_in"] == "lake" and tributary["end_lake_id"] == lake.id
    assert tributary["flows_into"] == 1
    assert graph["river_course_model"]["model_version"] == 1
    # Each main_rivers index is a traced river, upper course first.
    heads = [graph["main_rivers"][index]["head"] for index in trunk["main_rivers"]]
    assert heads == [_cell(12, 92), lake.outlet_cell]
    by_id = {reach["id"]: reach for reach in graph["river_reaches"]}
    assert {reach["river_course"] for reach in graph["river_reaches"]} <= {0, 1, 3}
    # The saved reaches of each traced river, lowest first, source to end.
    chains = saved_course_reaches(graph)
    assert sorted(chains) == [0, 2] and len(chains[0]) == 2 and len(chains[2]) == 1
    lowest, upper = chains[0]
    assert by_id[lowest[0]]["cells"][0] == lake.outlet_cell
    assert by_id[lowest[-1]]["cells"][-1] == graph["main_rivers"][trunk["main_rivers"][-1]]["mouth"]
    assert by_id[upper[0]]["cells"][0] == _cell(12, 92)
    assert all(by_id[reach]["river_course"] == 1 for chain in chains[0] for reach in chain)


def test_a_world_whose_rivers_meet_no_lake_keeps_one_course_per_river():
    model = valley(lake=False)
    assert not model.lake_nodes
    courses = model.river_courses
    assert [course["members"] for course in courses] == [[i] for i in range(len(model.rivers))]
    for course, river in zip(courses, model.rivers):
        assert course["length_km"] == river["length_km"]
        assert course["path"] is river["path"] and course["mouth"] == river["mouth"]
        assert not course["through_lakes"] and course["flows_into"] == -1


def test_courses_keep_their_lowest_rivers_numbers_and_the_upper_number_names_nothing():
    model = valley()
    trunk, tributary = model.river_courses
    assert [(number, course is trunk) for number, course in numbered_courses(model)] == [
        (1, True), (3, False)]
    # A kept feature order moves the numbers with it.
    assert [number for number, _course in numbered_courses(model, [2, 1, 0])] == [1, 3]
    assert [number for number, _course in numbered_courses(model, count=1)] == [1]
    assert course_numbers(model) == {0: 1, 1: 3}
    assert upper_courses(model) == {trunk["members"][0]}


@lru_cache(maxsize=None)
def coastal_lake():
    """A valley along row 7 whose hollow near the coast fills and spills
    straight to the sea, too close for a river to be traced below it, and a
    second valley along row 22 whose own basin is larger than the stretch
    above that lake and smaller than the whole river through it."""
    width, height = 96, 32
    cfg = replace(CONFIG, width=width, height=height, radius_km=1200.0, erosion_passes=0,
                  river_threshold_km2=2000.0, lake_min_area_km2=500.0, lake_min_depth_m=20.0,
                  lake_evaporation_scale=0.0, lake_seepage_mm_yr=0.0)
    grid = Grid(width, height, cfg.radius_km)
    rows, cols = np.mgrid[:height, :width]
    elev = 600.0 + 25.0 * cols + 60.0 * np.abs(rows - 7)
    side = (rows < 5) & (np.abs(cols - 9) <= 3)
    elev = np.where(side, np.minimum(elev, 1300.0 + 40.0 * (5 - rows) + 80.0 * np.abs(cols - 9)), elev)
    hollow = (np.abs(rows - 7) <= 2) & (cols >= 5) & (cols <= 13)
    elev = np.where(hollow, elev - 500.0 + 30.0 * np.abs(cols - 9), elev)
    west = 600.0 + 25.0 * cols + 60.0 * np.abs(rows - 22)
    east = 600.0 + 25.0 * (width - 1 - cols) + 60.0 * np.abs(rows - 22) + 25.0 * 68
    elev = np.where(rows >= 14, np.where(cols <= 68, west, east), elev)
    elev[:, :3] = -200.0
    land = elev > 0
    # Its 118 km cells are as coarse as a Sketch's, which swing their
    # channels (world/channel_wander.py); this test reads the courses the
    # two valleys lay, so the swing is switched off here.
    from unittest import mock
    from world import channel_wander
    with mock.patch.object(channel_wander, "MIN_CELLS_PER_WAVE", float("inf")):
        return Hydrology(grid, cfg, elev, land, np.full(land.shape, RAIN_MM),
                         np.full(land.shape, TEMPERATURE_C)).run()


def test_a_river_through_a_lake_to_the_sea_is_ranked_by_its_whole_basin():
    """Ranked by the stretch above its lake, a river whose lake spills
    straight to the sea came after a smaller river; it is ranked, numbered
    and saved by the basin of the whole river, read where it reaches the sea."""
    from world.export import _river_polylines
    from world.river_courses import rank_area, ranked
    model = coastal_lake()
    (lake,) = model.lake_nodes
    above = next(i for i, r in enumerate(model.rivers) if r["terminal_kind"] == "lake")
    other = next(i for i, r in enumerate(model.rivers) if int(r["path"][0]) // 96 == 16)
    whole = next(course for course in model.river_courses if course["members"] == [above])
    assert whole["through_lakes"] == [lake.id] and ends_in(whole) == ("sea", -1)
    stretch, rival = model.rivers[above]["drainage_km2"], model.rivers[other]["drainage_km2"]
    assert stretch < rival < whole["drainage_km2"]
    assert rank_area(model.rivers[above]) == whole["drainage_km2"]
    assert ranked(model.rivers)[:2] == [above, other]
    assert [course["members"] for _number, course in numbered_courses(model)][:2] == [[above], [other]]
    assert _river_polylines(model, 1.0, 1.0)[0][1] is model.rivers[above]
    graph = build_hydrology_graph(model)
    rows = {tuple(row["main_rivers"]): row for row in graph["river_courses"]}
    assert rows[(above,)]["rank"] == 1 and rows[(other,)]["rank"] == 2
    assert graph["river_courses"][0] is rows[(above,)]
    upper_cells = set(map(int, model.rivers[above]["path"]))
    assert {reach["river_course"] for reach in graph["river_reaches"]
            if reach["cells"][0] in upper_cells} == {1}
    assert sorted(saved_course_reaches(graph))[:2] == [0, 1]


def test_a_river_is_named_on_each_bank_by_the_realms_along_its_whole_course():
    """The far-bank name of a river through a lake is judged on its whole
    course: its lowest stretch runs in one realm, its stretch above the lake
    in another, so it carries a name in each realm's tongue."""
    from types import SimpleNamespace
    from world.names import NameForge
    grid = Grid(48, 24, 6100.0)
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 6}, {"row": 8, "col": 40}], secondary=[], towns=[])
    realm = np.where(np.arange(48)[None, :] < 24, 0, 1).repeat(24, axis=0).astype(np.int16)
    lower = np.array([8 * 48 + col for col in range(20, 1, -1)], dtype=np.int64)
    upper = np.array([8 * 48 + col for col in range(46, 27, -1)], dtype=np.int64)
    rivers = [{"path": lower, "drainage_km2": 9.0e5}, {"path": upper, "drainage_km2": 6.0e5}]
    stats = {"rivers": [{"row": 8, "col": int(lower[len(lower) // 2]) % 48},
                        {"row": 8, "col": int(upper[len(upper) // 2]) % 48, "upper_course": True}]}

    def named(courses):
        forge = NameForge(grid, CONFIG, civ, 4040)
        assert forge.hearth_lang[0] is not forge.hearth_lang[1]
        hydro = SimpleNamespace(rivers=rivers, **({"river_courses": courses} if courses else {}))
        return forge.name_world(stats, hydro, settle=SimpleNamespace(realm=realm))

    joined = named([{"members": [1, 0]}])
    alone = named(None)
    assert "R1" not in alone["rivers_far"], "its lowest stretch alone runs in one realm"
    assert joined["rivers_far"]["R1"] and joined["rivers_far"]["R1"] != joined["rivers"]["R1"]
    assert "R2" not in joined["rivers"] and "R2" not in joined["rivers_far"]
    assert joined["rivers"]["R1"] == alone["rivers"]["R1"]


def test_the_svg_names_a_river_through_a_lake_above_and_below_it():
    """The SVG export names the river on its lowest stretch and again on the
    stretch above its lake; the upper stretch has no name of its own."""
    import re
    from world.export import _feature_name_paths
    model = valley()
    lines = _feature_name_paths(model.g, model.land, None, model, {"rivers": {"R1": "Long Water"}},
                                10.0, 10.0, W * 10)
    paths = {match.group(1): match.group(2) for match in
             (re.search(r'<path id="([^"]+)" class="name-path" d="([^"]+)"', line) for line in lines)
             if match}
    assert sorted(paths) == ["name-river-1", "name-river-1-2"]
    assert sum("Long Water" in line for line in lines) == 2

    def xs(d):
        return [float(value) for value in re.findall(r"[ML] ([\d.]+) ", d)]

    lake_west = 10.0 * min(int(cell) % W for cell in np.flatnonzero(model.lake_id.reshape(-1) >= 0))
    assert max(xs(paths["name-river-1"])) <= lake_west + 10.0 < min(xs(paths["name-river-1-2"]))


def test_a_stand_in_hydrology_reads_each_traced_river_as_its_own_course():
    path = np.arange(10, dtype=np.int64)
    other = np.arange(20, 28, dtype=np.int64)
    from types import SimpleNamespace
    stand_in = SimpleNamespace(rivers=[{"path": other, "drainage_km2": 5.0, "mouth": 27},
                                       {"path": path, "drainage_km2": 9.0, "mouth": 9}])
    courses = river_courses(stand_in)
    assert [course["members"] for course in courses] == [[1], [0]]
    assert courses == courses_from_records(stand_in.rivers)


@pytest.mark.parametrize("index, order, limit, number", [
    (0, None, None, 1), (4, None, 3, None), (2, [2, 0, 1], None, 1), (5, [2, 0, 1], None, None),
    (-1, None, None, None), (None, None, None, None)])
def test_a_course_is_named_under_the_number_its_rank_is_kept_at(index, order, limit, number):
    assert course_number(index, order, limit) == number


def _saved_graph(model, folder):
    from world.hydrology_export import write_hydrology_graph
    from world.manifest import read_json
    return read_json(write_hydrology_graph(str(folder), model), {})


@pytest.mark.parametrize("order", [None, [2, 1, 0]])
@pytest.mark.parametrize("fixture", [valley, coastal_lake])
def test_the_saved_graph_numbers_and_follows_each_river_as_generation_did(tmp_path, fixture, order):
    """A sheet drawn later from the saved world reads the traced rivers and
    the rivers joined through their lakes as generation saved them: the same
    numbers, each over the same stretches, cell for cell, lowest first."""
    from types import SimpleNamespace
    from world.hydrology_export import saved_river_records
    from world.river_courses import course_stretches, ranked
    model = fixture()
    rivers, courses = saved_river_records(_saved_graph(model, tmp_path))
    saved = SimpleNamespace(rivers=rivers, river_courses=courses)

    def lettered(hydro):
        return [(number, [list(map(int, path)) for path in course_stretches(hydro, course)])
                for number, course in numbered_courses(hydro, order)]

    assert len(rivers) == len(model.rivers) and len(courses) == len(model.river_courses)
    assert ranked(rivers) == list(range(len(rivers)))
    assert lettered(saved) == lettered(model)
    assert any(len(course["members"]) > 1 or course["through_lakes"] for course in courses)
    assert saved_river_records({}) is None


def _saved_world(model, folder, names):
    """The files a plate drawn after the build reads (world/deferred_atlas)."""
    import json
    from types import SimpleNamespace
    from world.deferred_atlas import write_atlas_source
    from world.hydrology_export import write_hydrology_graph
    land = np.asarray(model.land, dtype=bool)
    flat = np.zeros(land.shape, dtype=np.float32)
    np.savez_compressed(
        folder / "world_data.npz", land=land, elevation=np.asarray(model.elev, dtype=np.float32),
        biome_id=np.where(land, 4, 0).astype(np.int16), canopy=flat,
        is_river=np.asarray(model.is_river, dtype=bool),
        drainage_km2=np.asarray(model.drainage_km2, dtype=np.float32),
        lake=np.asarray(model.lake, dtype=bool), salt_pan=np.asarray(model.salt_pan, dtype=bool),
        lake_id=np.asarray(model.lake_id, dtype=np.int32), realm=np.full(land.shape, -1, np.int16),
        fantasy_id=np.zeros(land.shape, np.int16), fantasy_intensity=flat,
        boundary_type=np.zeros(land.shape, np.int8))
    (folder / "world_config.json").write_text(json.dumps(
        {"width": W, "height": H, "radius_km": 1200.0}), encoding="utf-8")
    (folder / "world_summary.json").write_text(json.dumps({"names": names}), encoding="utf-8")
    empty = SimpleNamespace()
    write_atlas_source(str(folder), model, empty, empty, empty)
    write_hydrology_graph(str(folder), model)


def test_a_plate_drawn_after_the_build_letters_the_rivers_a_plate_drawn_in_it_does(tmp_path):
    """Plates drawn after the build had no river records to number and name
    rivers by, so they drew every river and named none. They read the ones
    generation saved, and set each name, above and below the lake, as a
    plate drawn in the build does."""
    from unittest import mock
    from world import atlas, labels
    from world.deferred_atlas import _saved_atlas_inputs
    model = valley()
    names = {"world": "Valley", "continents": {}, "realms": {}, "cities": {}, "ocean_sites": [],
             "water_sites": [], "lake_sites": [], "ranges": {}, "powers": {},
             "rivers": {"R1": "Long Water", "R3": "Side Water"}}
    _saved_world(model, tmp_path, names)
    inputs = _saved_atlas_inputs(str(tmp_path))
    cfg = replace(inputs["cfg"], atlas_supersample=1, atlas_memory_guard=False, atlas_margin=False)
    curve = labels.LabelPlacer.curve

    def lettered(hydro, name):
        placed = []

        def recording(placer, pts, text, *args, **kwargs):
            box = curve(placer, pts, text, *args, **kwargs)
            if box:
                placed.append(kwargs.get("key"))
            return box

        with mock.patch.object(labels.LabelPlacer, "curve", recording):
            atlas.render_atlas(inputs["grid"], cfg, inputs["elevation"], inputs["land"], hydro,
                               inputs["biome_id"], inputs["canopy"], str(tmp_path / name),
                               names=names, width_px=1600, title="Valley", mode="continent", seed=7)
        return placed

    in_the_build = lettered(model, "build.png")
    assert in_the_build == ["river Long Water", "river Long Water (2)"]
    assert lettered(inputs["hydrology"], "later.png") == in_the_build


@pytest.mark.parametrize("order", [None, [1, 0, 2]])
@pytest.mark.parametrize("fixture", [valley, coastal_lake])
def test_the_world_map_letters_each_river_name_on_its_own_river(tmp_path, fixture, order):
    """The World map numbered the saved main stems by their own basins, each
    stretch above a lake holding a number of its own, so most names sat on
    another river: "Mississippi" across the Amazon (CZ5). Each label now
    stands on the course generation named under its number, and readers
    that name a basin or a region's rivers read the same numbering."""
    import json
    from world import world_labels
    from world.hydrology_export import write_hydrology_graph
    from world.river_lines import _basin_names
    model = fixture()
    land = np.asarray(model.land, dtype=bool)
    height, width = land.shape
    expected = {number: course for number, course in numbered_courses(model, order)}
    assert len(expected) >= 2
    names = {"rivers": {f"R{number}": f"River {number}" for number in expected}}
    if order:
        names["feature_order"] = {"rivers": order}
    np.savez_compressed(tmp_path / "world_data.npz", land=land,
                        elevation=np.asarray(model.elev, dtype=np.float32))
    (tmp_path / "world_config.json").write_text(json.dumps(
        {"width": width, "height": height, "radius_km": 1200.0}), encoding="utf-8")
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": names}), encoding="utf-8")
    (tmp_path / "world_names.generated.json").write_text(json.dumps(names), encoding="utf-8")
    write_hydrology_graph(str(tmp_path), model)

    features, _land = world_labels.world_features(str(tmp_path))
    rivers = [feature for feature in features if feature["kind"] == "river"]
    assert rivers
    for feature in rivers:
        number = int(feature["id"][1:])
        assert feature["name"]["name"] == f"River {number}"
        cells = np.concatenate([np.asarray(path, dtype=np.int64).reshape(-1)
                                for path in course_stretches(model, expected[number])])
        rows, cols = np.divmod(cells, width)
        row, col = feature["anchor"]
        assert float(np.min(np.hypot(rows - row, cols - col))) <= 2.0, feature["id"]

    # A river's basin is named after the river that drains it.
    basin_id = np.zeros(height * width, dtype=np.int32)
    for number, course in expected.items():
        basin_id[int(course_stretches(model, course)[0][-1])] = number
    (tmp_path / "name_registry.json").write_text(json.dumps({"records": [
        {"id": f"rivers:R{number}", "type": "rivers", "canonical": f"River {number}"}
        for number in expected]}), encoding="utf-8")
    assert _basin_names(str(tmp_path), basin_id.reshape(height, width)) == {
        number: f"River {number}" for number in expected}


@pytest.mark.parametrize("fixture", [valley, coastal_lake])
def test_a_rivers_summary_mouth_is_where_its_drawn_line_ends(fixture):
    """The summary's mouth was where a course's water ends: the sea cell
    beyond the coast (2 to 5 cells offshore on a lake world), or the far
    outlet of a lake that overflows to the sea with no river drawn below it,
    so the gazetteer pinned a river up to 16 cells from its line (QA116S
    turn 5). It is the drawn line's last point now, a river entering such a
    lake ends in it, and the lake's outlet is kept beside it."""
    from worldbook import fmt_coord, river_end
    model = fixture()
    grid = model.g
    land = np.asarray(model.land, dtype=bool).reshape(-1)
    lake_id = np.asarray(model.lake_id).reshape(-1)
    down = np.asarray(model.channel_downstream).reshape(-1)
    seen_outlet = False
    for course in model.river_courses:
        rec = {}
        ends, end_lake = river_end(grid, model, course, rec)
        line = np.asarray(course_stretches(model, course)[0]).reshape(-1)
        last = int(line[np.flatnonzero(land[line])[-1]])
        j, k = divmod(last, grid.w)
        assert rec["mouth"] == fmt_coord(float(grid.lat2d_deg[j, k]), float(grid.lon2d_deg[j, k]))
        # Within a cell of the drawn line's last point: on it, or the coast
        # cell before the one step it takes into the sea.
        end_row, end_col = divmod(int(line[-1]), grid.w)
        assert abs(end_row - j) <= 1 and min(abs(end_col - k), grid.w - abs(end_col - k)) <= 1
        after = int(down[last])
        if ends == "sea":
            assert after >= 0 and not land[after]
        if "lake_outlet" in rec:
            seen_outlet = True
            assert ends == "lake" and end_lake == int(lake_id[after]) >= 0
            assert rec["lake_outlet"]["to"] == "sea"
            oj, ok = divmod(int(course["mouth"]), grid.w)
            assert rec["lake_outlet"]["at"] == fmt_coord(float(grid.lat2d_deg[oj, ok]), float(grid.lon2d_deg[oj, ok]))
    assert seen_outlet == (fixture is coastal_lake)
