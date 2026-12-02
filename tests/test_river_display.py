"""Rivers meet the sea at a mouth, never run along the shore, and are drawn
as densely as the map's scale calls for (world/river_display.py,
world/settled_water._shore_mouths)."""
import math
from types import SimpleNamespace

import numpy as np

from world import river_course as rc
from world import river_display as rd
from world.settled_water import _shore_mouths


def _coast(width=40, height=20, shore=20):
    """Land west of column ``shore``, sea east of it."""
    land = np.zeros((height, width), dtype=bool)
    land[:, :shore] = True
    return land


def test_a_mouth_stops_at_the_coast_and_meets_it_square_on():
    land = _coast()
    is_sea = rd.mask_sea(land)
    # A course running south-east along the shore and over the sea: the old
    # drawing of a mouth whose sea cell lay diagonally down the coast.
    course = np.column_stack((np.linspace(14.5, 22.5, 49), np.linspace(4.5, 12.5, 49)))
    drawn = rd.meet_the_sea(course, is_sea, 1.0, mouth=True)
    # Nothing but its last point, on the coast, is over the sea.
    assert not is_sea(drawn[:-1]).any()
    assert abs(drawn[-1, 0] - 20.0) < 0.01
    # Its last cell arrives square on to the coast (east), not at a slant.
    lengths = np.linalg.norm(np.diff(drawn, axis=0), axis=1)
    back = np.cumsum(lengths[::-1])
    start = drawn[len(drawn) - 1 - (int(np.searchsorted(back, 1.0)) + 1)]
    arrival = drawn[-1] - start
    slant = math.degrees(math.acos(arrival[0] / np.linalg.norm(arrival)))
    assert slant <= rd.MOUTH_SLANT_DEG + 1.0


def test_a_mouth_short_of_a_coast_drawn_further_out_is_carried_on_to_it():
    land = _coast(shore=22)
    is_sea = rd.mask_sea(land)
    course = np.column_stack((np.linspace(10.5, 21.5, 12), np.full(12, 8.5)))
    drawn = rd.meet_the_sea(course, is_sea, 1.0, mouth=True)
    assert abs(drawn[-1, 0] - 22.0) < 0.01 and not is_sea(drawn[:-1]).any()
    # A reach that does not end in the sea is left where it ends.
    assert np.array_equal(rd.meet_the_sea(course, is_sea, 1.0, mouth=False), course)


def test_a_course_the_drawn_coast_crept_over_is_moved_back_onto_land():
    land = _coast()
    land[9, 19] = False                      # a nick in the drawn coast
    is_sea = rd.mask_sea(land)
    course = np.column_stack((np.full(13, 19.3), np.linspace(3.5, 15.5, 13)))
    drawn = rd.meet_the_sea(course, is_sea, 1.0, mouth=False)
    assert not is_sea(drawn).any()
    assert np.abs(drawn - course).max() <= 0.55


def test_a_mouth_across_the_seam_is_followed_round_the_world():
    land = np.ones((10, 30), dtype=bool)
    land[:, 2:6] = False                     # sea just east of the seam
    is_sea = rd.mask_sea(land)
    course = np.array([[26.5, 4.5], [27.5, 4.5], [28.5, 4.5], [29.5, 4.5], [0.5, 4.5],
                       [1.5, 4.5], [2.5, 4.5]])
    drawn = rd.meet_the_sea(course, is_sea, 1.0, mouth=True, width=30)
    assert np.all((drawn[:, 0] >= 0) & (drawn[:, 0] < 30))
    assert abs(drawn[-1, 0] - 2.0) < 0.01
    assert not is_sea(drawn[:-1]).any()


def test_a_channel_on_the_shore_enters_the_sea_rather_than_running_along_it():
    height, width = 6, 8
    land = _coast(width, height, shore=4).ravel()
    heads = np.where(land, 10.0, 0.0)
    grid = SimpleNamespace(h=height, w=width)
    index = np.arange(height * width).reshape(height, width)
    adjacent = np.stack([np.roll(np.roll(index, -dy, 0), -dx, 1).ravel()
                         for dy, dx in ((-1, 0), (-1, 1), (0, 1), (1, 1),
                                        (1, 0), (1, -1), (0, -1), (-1, -1))])
    distance = np.ones((8, height * width))
    down = -np.ones(height * width, dtype=np.int64)
    # Down the shore column (3), each cell to the one below; an inland cell
    # into the shore; a shore cell on the author's line keeps its course.
    for row in range(height - 1):
        down[index[row, 3]] = index[row + 1, 3]
    down[index[2, 1]] = index[2, 2]
    fixed = np.zeros(height * width, dtype=bool)
    fixed[index[4, 3]] = True
    routed = _shore_mouths(down, land, heads, adjacent, distance, fixed)
    for row in range(height - 1):
        cell = index[row, 3]
        if fixed[cell]:
            assert routed[cell] == index[row + 1, 3]
        else:
            assert not land[routed[cell]], f"shore cell {row} still runs along the coast"
    assert routed[index[2, 1]] == index[2, 2]
    # Every edge still descends.
    moved = np.flatnonzero(routed != down)
    assert np.all(heads[routed[moved]] < heads[moved])


def _reach(drainage, x0=0.5, samples=rc.SAMPLES_PER_CELL):
    cells = len(drainage)
    geometry = np.column_stack((np.linspace(x0, x0 + cells - 1, 1 + samples * (cells - 1)),
                                np.full(1 + samples * (cells - 1), 0.5)))
    return {"id": 0, "path": np.arange(cells), "geometry_xy": geometry,
            "path_drainage_km2": np.asarray(drainage, dtype=float), "upstream_reaches": [1]}


def test_the_rivers_drawn_follow_the_scale_and_start_where_they_have_the_water():
    # 1x of a Full world (27 km a pixel) draws channels from about 70,000
    # km2, each zoom step a quarter of the area.
    threshold = rd.drawn_threshold_km2(26.6)
    assert 60_000 < threshold < 80_000
    assert math.isclose(rd.drawn_threshold_km2(13.3), threshold / 4, rel_tol=1e-9)
    small = _reach([2_000, 4_000, 8_000, 9_000])
    growing = _reach([10_000, 40_000, 120_000, 200_000, 300_000])
    shown = rd.drawn_reaches([small, growing], threshold)
    assert len(shown) == 1
    cut = shown[0]
    # Drawn from the first cell past the threshold, starting narrow.
    assert np.allclose(cut["geometry_xy"][0], [2.5, 0.5])
    assert cut["upstream_reaches"] == []
    # Zoomed in far enough every channel is drawn, whole.
    deep = rd.drawn_reaches([small, growing], rd.drawn_threshold_km2(0.5))
    assert len(deep) == 2 and deep[1] is growing
    # A drainage that dips through a lake does not cut the river twice.
    dipped = rd.drawn_reaches([_reach([150_000, 90_000, 200_000])], threshold)
    assert np.allclose(dipped[0]["geometry_xy"][0], [0.5, 0.5])


def test_only_systems_with_a_great_basin_are_drawn_on_a_world_map(monkeypatch):
    # Two systems: the six-system minimum is its own test.
    monkeypatch.setattr(rd, "LEAST_SYSTEMS", 1)
    # 1x of a Full world: the whole basin must reach about 1.1 million km2,
    # Natural Earth's 1:110m set of great rivers; 2x a quarter of that.
    basin = rd.basin_threshold_km2(26.6)
    assert 1.0e6 < basin < 1.25e6
    assert math.isclose(rd.basin_threshold_km2(13.3), basin / 4, rel_tol=1e-9)
    threshold = rd.drawn_threshold_km2(26.6)
    # A coastal river of 150,000 km2: drained enough to be drawn at 1x by
    # the channel threshold alone, a stub to the sea that 1x leaves out.
    coastal = dict(_reach([20_000, 80_000, 150_000]), basin_km2=150_000)
    # A great river's headwater tributary: little water of its own, but
    # its system is great, so it is drawn from where it gathers enough.
    headwater = dict(_reach([30_000, 75_000, 90_000]), basin_km2=3.0e6)
    shown = rd.drawn_reaches([coastal, headwater], threshold, basin_km2=basin)
    assert len(shown) == 1 and np.allclose(shown[0]["geometry_xy"][0], [1.5, 0.5])
    zoomed = rd.drawn_reaches([coastal, headwater], rd.drawn_threshold_km2(6.65),
                              basin_km2=rd.basin_threshold_km2(6.65))
    assert len(zoomed) == 2
    # A reach whose basin is unknown is not held back.
    unknown = rd.drawn_reaches([_reach([150_000, 200_000])], threshold, basin_km2=basin)
    assert len(unknown) == 1


def test_drawn_tributary_keeps_its_outlet_to_the_mouth_at_map_scale():
    feeder = dict(_reach([5, 120, 160]), id=6, lake_outlet_reach=3)
    outlet = dict(_reach([5, 12, 15]), id=3, downstream_reach=8)
    mouth = dict(_reach([15, 130, 180]), id=8)
    brook = dict(_reach([15, 20]), id=4)
    shown = rd.drawn_reaches([mouth, brook, feeder, outlet], 100)
    assert [reach["id"] for reach in shown] == [8, 6, 3]
    assert shown[0] is mouth and shown[2] is outlet
    assert len(shown[1]["geometry_xy"]) < len(feeder["geometry_xy"])

    arrays = {"reach_drainage_km2": [180, 20, 160, 15], "reach_downstream": [-1, -1, 3, 0]}
    assert rd.drawn_lines(arrays, 1.0).tolist() == [True, False, True, True]


def test_a_reach_reads_its_whole_basin_off_the_saved_basins():
    basin_id = np.array([[1, 1, 2, 0], [1, 1, 2, 0]])
    drainage = np.array([[10.0, 30.0, 5.0, 0.0], [20.0, 900.0, 40.0, 0.0]])
    field = rd.basin_field(basin_id, drainage)
    assert field[0, 0] == 900.0 and field[1, 2] == 40.0 and np.isnan(field[0, 3])
    # Along its routed cells; the sea cell it ends in reads as unknown.
    assert rd.reach_basin({"path": np.array([0, 1, 3])}, field) == 900.0
    assert rd.reach_basin({"path": np.array([3, 7])}, field) is None
    assert rd.reach_basin({"basin_km2": 12.0, "path": np.array([0])}, field) == 12.0


def test_a_whole_world_picture_draws_at_least_the_six_largest_systems():
    # A Quick world's 1x sheet (53 km a pixel) asks for a 4.5 million km2
    # basin, which no system of an Earth-sized world has.
    basin = rd.basin_threshold_km2(53.0)
    sizes = [3.4e6, 2.3e6, 2.2e6, 1.8e6, 1.6e6, 1.5e6, 9.0e5, 4.0e5]
    systems = [dict(_reach([size / 4, size / 2, size]), basin_km2=size) for size in sizes]
    shown = rd.drawn_reaches(systems, rd.drawn_threshold_km2(53.0), basin_km2=basin)
    assert sorted(reach["basin_km2"] for reach in shown) == sorted(sizes[:6])
    # A floor, not a ceiling: a larger picture keeps its own threshold.
    assert rd.basin_floor(sizes, 1.0e6) == 1.0e6
    assert rd.basin_floor(sizes, 9.9e6) == 1.5e6
    assert rd.basin_floor(sizes[:2], 9.9e6) == 2.3e6


def test_a_frames_own_reaches_are_drawn_by_both_thresholds():
    # Three reaches into a mouth draining 2 million km2, and a coastal river
    # of 40,000 km2 apart (world/continent_hydrology.reach_graph's arrays).
    arrays = {"reach_drainage_km2": np.array([3_000.0, 600_000.0, 2.0e6, 40_000.0]),
              "reach_downstream": np.array([2, 2, -1, -1])}
    # 0.5 km a pixel: a basin of 400 km2 and channels of 25 km2: every reach.
    assert rd.drawn_lines(arrays, 0.5).tolist() == [True, True, True, True]
    # 10 km a pixel (160,000 km2 basins, 10,000 km2 channels), with the
    # minimum lowered so the coastal river does not ride in on it.
    import unittest.mock
    with unittest.mock.patch.object(rd, "LEAST_SYSTEMS", 1):
        assert rd.drawn_lines(arrays, 10.0).tolist() == [False, True, True, False]
    # Unknown scale: every reach.
    assert rd.drawn_lines(arrays, 0.0).all()


def test_regional_reach_width_keeps_trunks_at_fit_and_adds_ordered_tributaries(tmp_path):
    from world.continent_views import own_rivers

    path = tmp_path / "reaches.npz"
    np.savez(path, points_km=[[0, 400], [200, 200], [200, 200], [400, 0]],
             reach_start=[0, 2], reach_count=[2, 2], reach_order=[1, 3],
             reach_discharge_m3s=[3, 180], reach_drainage_km2=[50, 1300],
             reach_downstream=[1, -1])
    frame = SimpleNamespace(w=800, h=800, cell_km=0.5, x_min_km=0, y_max_km=400)
    river, trunk = own_rivers(str(path), frame, region=True)
    assert river["zoom"] > 0.5 > trunk["zoom"]
    assert trunk["weight"] > river["weight"]
    assert river["points"][-1] == trunk["points"][0]
    assert all(row["zoom"] == 1 for row in own_rivers(str(path), frame))


def test_a_tile_reveals_more_rivers_at_each_zoom_level(monkeypatch):
    from world import map_tiles
    # Four systems: the six-system minimum would admit them all.
    monkeypatch.setattr(rd, "LEAST_SYSTEMS", 1)
    courses = []
    for k, top in enumerate((5e3, 3e4, 2e5, 1e6)):
        reach = _reach(np.linspace(top / 10, top, 6), x0=0.5 + 8 * k)
        drainage = rd.point_drainage(reach, len(reach["geometry_xy"]))
        courses.append((reach["geometry_xy"], drainage, 1.0, 4 * top))
    from threading import Lock

    source = SimpleNamespace(courses=courses, level_runs={}, level_run_lock=Lock(),
                             level_run_extents={}, extra_runs=[], runs=[],
                             radius_km=6371.0, columns=40,
                             course_blocked=np.zeros((4, 40), dtype=bool))
    counts = [len(map_tiles._runs_at(source, 1024 * 2 ** level))
              for level in range(map_tiles.MAX_LEVEL + 1)]
    assert counts == sorted(counts) and counts[0] < counts[-1] == 4
    # The whole world on a laptop (level 1, about 1,400 screen pixels
    # across) draws only the great system, from well up its course.
    world_view = map_tiles._runs_at(source, 2048)
    assert len(world_view) == 1 and world_view[0][0][0, 0] < 24.5 + 3.0


def test_a_diagonal_step_bends_without_crossing_higher_ground():
    # A staircase of diagonal steps down a slope, its off-diagonal cells
    # higher: drawn before as ruled straight legs between cell centres.
    size = 12
    z = np.full((size, size), 500.0)
    for i in range(size):
        z[i, i] = 400.0 - 20.0 * i
    path = [i * size + i for i in range(size)]
    attributes = {"sinuosity_target": 1.4, "confinement": 0.1, "morphology": "meandering"}
    course = rc.reach_course(path, size, size, attributes=attributes, elevation=z)
    assert not rc.course_climbs_terrain(course, z)
    samples = rc.SAMPLES_PER_CELL
    ruled = 0
    for leg in range(size - 1):
        part = course[leg * samples:(leg + 1) * samples + 1]
        a, b = part[0], part[-1]
        d = (b - a) / np.linalg.norm(b - a)
        offset = np.abs((part[:, 0] - a[0]) * d[1] - (part[:, 1] - a[1]) * d[0])
        ruled += offset.max() < 1e-6
    assert ruled < (size - 1) // 2


def test_a_window_of_real_detail_swings_its_channels_and_ends_them_at_the_sea():
    from world import downscale as ds
    # A 3 km grid on an even slope down to the east, the sea beyond.
    rows, columns = 96, 96
    lat = 20.0 - (np.arange(rows) + 0.5) * 0.03
    lon = -60.0 + (np.arange(columns) + 0.5) * 0.03
    grid = ds._WindowGrid(lat, lon, 6371.0, 3.33, 3.33 * np.cos(np.deg2rad(lat)))
    xx = np.arange(columns)[None, :].repeat(rows, axis=0)
    land = xx < 80
    filled = np.where(land, 400.0 - 5.0 * xx, -50.0)
    flow = ds.accumulate_flow(filled, land, np.where(land, 1.0, 0.0))
    turned = ds.accumulate_flow(filled, land, np.where(land, 1.0, 0.0),
                                turn=ds._wandering(grid, land, seed=11))
    before = flow["receiver"].reshape(-1)
    after = turned["receiver"].reshape(-1)
    flat = filled.reshape(-1)
    moved = np.flatnonzero(after != before)
    # On an even slope the routing no longer runs every channel down the
    # grid's rows; every edge still descends.
    assert moved.size > 0.2 * land.sum()
    assert np.all(flat[after[moved]] < flat[moved])
    # The shore column drains into the sea, not along the coast.
    shore = np.flatnonzero((land & (xx == 79)).reshape(-1))
    assert not land.reshape(-1)[after[shore]].any()


def _straight(x0, x1, y=5.5, samples=rc.SAMPLES_PER_CELL):
    count = 1 + samples * int(round(abs(x1 - x0)))
    return np.column_stack((np.linspace(x0, x1, count), np.full(count, y)))


def test_a_river_is_carried_across_a_lake_the_map_hides():
    # A river enters a small lake (columns 10-12) and leaves it at its outlet.
    inflow = {"id": 0, "geometry_xy": _straight(2.5, 9.5), "lake_outlet_reach": 1,
              "through_lakes": [0], "downstream_reach": -1}
    outflow = {"id": 1, "geometry_xy": _straight(13.5, 20.5), "downstream_reach": -1}
    hidden = np.zeros((12, 40), dtype=bool)
    shown = hidden.copy()
    shown[4:7, 10:13] = True
    sea = rd.mask_sea(np.ones((12, 40), dtype=bool))
    # The lake is drawn: the river ends at its shore, the outflow starts at its outlet.
    kept = rd.through_hidden_lakes([inflow, outflow], cell=1.0,
                                   shown_water=rd.mask_sea(~shown), is_sea=sea)
    assert kept[0] is inflow
    # The lake is hidden: the river runs on across it to the outflow's first point.
    joined = rd.through_hidden_lakes([inflow, outflow], cell=1.0,
                                     shown_water=rd.mask_sea(~hidden), is_sea=sea)
    line = np.asarray(joined[0]["geometry_xy"])
    assert joined[0]["through_hidden_lake"]
    assert np.allclose(line[:len(inflow["geometry_xy"])], inflow["geometry_xy"])
    assert np.allclose(line[-1], outflow["geometry_xy"][0])
    assert np.all(np.linalg.norm(np.diff(line, axis=0), axis=1) < 1.0)
    # Never over the sea, and never further than a small lake can span.
    coast = np.ones((12, 40), dtype=bool)
    coast[5, 11] = False
    assert "through_hidden_lake" not in rd.through_hidden_lakes(
        [inflow, outflow], cell=1.0, shown_water=rd.mask_sea(~hidden),
        is_sea=rd.mask_sea(coast))[0]
    far = dict(outflow, geometry_xy=_straight(9.5 + rd.BRIDGE_MAX_CELLS + 1, 39.5))
    assert "through_hidden_lake" not in rd.through_hidden_lakes(
        [inflow, far], cell=1.0, shown_water=rd.mask_sea(~hidden), is_sea=sea)[0]


def test_a_river_through_a_hidden_lake_runs_on_to_the_lake_drawn_below_it():
    # The bent lake is hidden, and a second lake, drawn, lies on the way to
    # the outflow (column 20, rows 10-14): the river is drawn across the
    # hidden lake to the drawn one's shore, not stopped short of both.
    land, lake, elevation, inflow, outflow = _bent_lake()
    height, width = lake.shape
    rc.courses_for_reaches([inflow, outflow], width, height, land=land, water=lake,
                           lake=lake, elevation=elevation)
    drawn = np.zeros(lake.shape, dtype=bool)
    drawn[10:15, 20] = True
    joined = rd.through_hidden_lakes([inflow, outflow], cell=1.0,
                                     shown_water=rd.mask_sea(~drawn), is_sea=rd.mask_sea(land),
                                     width=width)
    assert joined[0]["through_hidden_lake"]
    bridge = np.asarray(joined[0]["geometry_xy"])[len(inflow["geometry_xy"]):]
    rows = np.clip(np.floor(bridge[:, 1]).astype(int), 0, height - 1)
    cols = np.floor(bridge[:, 0]).astype(int) % width
    # It ends at the drawn lake, its last point the first on it.
    assert drawn[rows[-1], cols[-1]] and not drawn[rows[:-1], cols[:-1]].any()
    assert np.hypot(*(bridge[-1] - inflow["geometry_xy"][-1])) > 5.0


def test_a_join_across_a_hidden_lake_follows_the_seam():
    inflow = {"id": 0, "geometry_xy": _straight(34.5, 38.5), "lake_outlet_reach": 1}
    outflow = {"id": 1, "geometry_xy": _straight(1.5, 6.5)}
    dry = rd.mask_sea(np.ones((12, 40), dtype=bool))
    joined = rd.through_hidden_lakes([inflow, outflow], cell=1.0, shown_water=dry,
                                     is_sea=dry, width=40)
    bridge = np.asarray(joined[0]["geometry_xy"])[len(inflow["geometry_xy"]):]
    assert len(bridge) and np.all((bridge[:, 0] >= 0.0) & (bridge[:, 0] < 40.0))
    # Short steps across the seam, not a line back across the map.
    steps = np.abs(np.diff(bridge[:, 0]))
    assert np.all(np.minimum(steps, 40.0 - steps) < 1.0)


def _bent_lake():
    """A long lake bent round a ridge: in along row 4 from the west, east
    to column 20, south down it to row 14, out to the east. The ridge fills
    the bend; the ground falls gently eastward."""
    height, width = 20, 40
    land = np.ones((height, width), dtype=bool)
    lake = np.zeros((height, width), dtype=bool)
    lake[4, 10:21] = True
    lake[4:15, 20] = True
    elevation = np.tile(1000.0 - 10.0 * np.arange(width), (height, 1))
    elevation[5:14, 10:20] = 3000.0
    elevation[lake] = 200.0
    inflow = {"id": 0, "path": np.asarray([4 * width + c for c in range(2, 10)]),
              "lake_outlet_reach": 1, "downstream_reach": -1, "upstream_reaches": []}
    outflow = {"id": 1, "path": np.asarray([14 * width + c for c in range(21, 31)]),
               "downstream_reach": -1, "upstream_reaches": []}
    return land, lake, elevation, inflow, outflow


def test_a_river_crosses_a_hidden_lake_along_it_not_over_the_ridge_beside_it():
    land, lake, elevation, inflow, outflow = _bent_lake()
    height, width = lake.shape
    rc.courses_for_reaches([inflow, outflow], width, height, land=land, water=lake,
                           lake=lake, elevation=elevation)
    crossing = np.asarray(inflow["lake_crossing_xy"])
    # From the river's last drawn point to the outflow's first, along the lake.
    assert np.allclose(crossing[0], inflow["geometry_xy"][-1])
    assert np.allclose(crossing[-1], outflow["geometry_xy"][0])
    rows = np.clip(np.floor(crossing[:, 1]).astype(int), 0, height - 1)
    cols = np.floor(crossing[:, 0]).astype(int) % width
    assert elevation[rows, cols].max() < 3000.0
    assert "lake_crossing_xy" not in outflow
    # A map that hides the lake draws the river along it, though the join is
    # longer than a straight bridge may be; one that paints it does not.
    hidden = rd.mask_sea(np.ones(lake.shape, dtype=bool))
    sea = rd.mask_sea(land)
    joined = rd.through_hidden_lakes([inflow, outflow], cell=1.0, shown_water=hidden,
                                     is_sea=sea, width=width)
    assert joined[0]["through_hidden_lake"]
    line = np.asarray(joined[0]["geometry_xy"])
    bridge = line[len(inflow["geometry_xy"]):]
    assert np.hypot(*(bridge[-1] - inflow["geometry_xy"][-1])) > rd.BRIDGE_MAX_CELLS
    rows = np.clip(np.floor(bridge[:, 1]).astype(int), 0, height - 1)
    assert elevation[rows, np.floor(bridge[:, 0]).astype(int) % width].max() < 3000.0
    assert np.all(np.linalg.norm(np.diff(line, axis=0), axis=1) < 1.0)
    painted = rd.through_hidden_lakes([inflow, outflow], cell=1.0,
                                      shown_water=rd.mask_sea(~lake), is_sea=sea, width=width)
    assert "through_hidden_lake" not in painted[0]


def test_no_lake_crossing_runs_through_the_sea():
    land, lake, elevation, inflow, outflow = _bent_lake()
    height, width = lake.shape
    start, goal = int(inflow["path"][-1]), int(outflow["path"][0])
    assert rc.lake_crossing(start, goal, width, height, ground=land, lake=lake,
                            elevation=elevation) is not None
    # A strait of sea across the whole map between the two: no crossing.
    walled = land.copy()
    walled[:, 15] = False
    assert rc.lake_crossing(start, goal, width, height, ground=walled, lake=lake & walled,
                            elevation=elevation) is None


def test_one_point_is_read_as_the_array_path_reads_it():
    """The single-point path a coast crossing's bisection takes gives the
    same answer as the array path, on cell centres and edges too."""
    import numpy as np
    from world.river_display import heights_sea
    rng = np.random.default_rng(7)
    field = rng.normal(size=(30, 60))
    field[np.abs(field) < 0.05] = 0.0
    is_sea = heights_sea(field)
    points = np.concatenate([rng.uniform(-70, 130, size=(4000, 2)),
                             rng.integers(-3, 70, size=(800, 2)) + 0.5,
                             rng.integers(-3, 70, size=(800, 2)).astype(float)])
    together = is_sea(points)
    one_by_one = np.array([is_sea(point)[0] for point in points])
    assert (together == one_by_one).all()
    assert is_sea(points[0]).shape == (1,)
