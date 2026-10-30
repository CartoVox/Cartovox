"""Channels swing on even ground and keep to their valleys (world/channel_wander.py)."""
import math

import numpy as np

from world.channel_wander import swing_channels, wander_field
from world.settled_water import _dry_channels
from world.sphere import Grid
from world.surface_flow import split_drainage
from world.surface_topology import neighbours

WIDTH, HEIGHT = 360, 180
# A 26 km cell, as a Full build's.
RADIUS_KM = 26.6 * HEIGHT / math.pi
ROWS, COLUMNS = slice(60, 120), slice(120, 240)


def _patch():
    land = np.zeros((HEIGHT, WIDTH), bool)
    land[ROWS, COLUMNS] = True
    return land


def _routed(grid, elevation, land, seed=23, fixed=None):
    flow = split_drainage(grid, elevation, land)
    runoff = np.where(land, 1.0, 0.0)
    before = _dry_channels(flow, runoff, land.ravel())
    heads = np.where(land, elevation, 0.0)
    after = swing_channels(grid, heads, land, neighbours(grid), seed, before, fixed)
    return before, after


def _paths(down, land, starts):
    paths = []
    for start in starts:
        path = [start]
        while down[path[-1]] >= 0 and land.ravel()[down[path[-1]]] and len(path) < 4000:
            path.append(int(down[path[-1]]))
        paths.append(np.asarray(path))
    return paths


def _ruled_share(paths, window=8):
    """Windows of ``window`` steps whose cells stay within 0.75 cell of the chord."""
    ruled = total = 0
    for path in paths:
        rows, columns = np.divmod(path, WIDTH)
        points = np.column_stack((columns, rows)).astype(float)
        for i in range(0, len(points) - window, window // 2):
            part = points[i:i + window + 1]
            chord = part[-1] - part[0]
            length = np.linalg.norm(chord)
            normal = np.array([-chord[1], chord[0]]) / length
            total += 1
            ruled += np.abs((part - part[0]) @ normal).max() < 0.75
    return ruled / max(total, 1)


def _plane(grid, angle_deg, land):
    """An even slope falling 8 m a cell toward ``angle_deg`` south of east."""
    rows, columns = np.mgrid[0:HEIGHT, 0:WIDTH]
    t = math.radians(angle_deg)
    z = 2000.0 - 8.0 * ((columns - COLUMNS.start) * math.cos(t)
                        + (rows - ROWS.start) * math.sin(t))
    z = z + np.random.default_rng(3).normal(0.0, 0.5, z.shape)
    return np.where(land, np.maximum(z, 1.0), -100.0)


def test_the_field_is_seeded_smooth_and_evenly_spread():
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    field = wander_field(grid, 23)
    assert np.array_equal(field, wander_field(grid, 23))
    assert not np.array_equal(field, wander_field(grid, 24))
    assert not np.array_equal(field, wander_field(grid, 23, 1))
    assert (np.abs(field) < 1.0).all()
    counts, _edges = np.histogram(field, bins=4, range=(-1.0, 1.0))
    assert (np.abs(counts / field.size - 0.25) < 0.05).all()
    # Smooth: neighbouring cells lean the same way far more often than not.
    assert np.mean(np.sign(field[:, 1:]) == np.sign(field[:, :-1])) > 0.85


def test_channels_on_an_even_slope_swing_instead_of_running_ruled():
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    land = _patch()
    starts = [r * WIDTH + COLUMNS.start + 2 for r in range(ROWS.start + 4, ROWS.stop - 4, 5)]
    for angle in (0.0, 22.5, 45.0):
        elevation = _plane(grid, angle, land)
        before, after = _routed(grid, elevation, land)
        ruled_before = _ruled_share(_paths(before, land, starts))
        ruled_after = _ruled_share(_paths(after, land, starts))
        assert ruled_before > 0.6, angle
        assert ruled_after < 0.5 * ruled_before, angle


def test_every_swung_receiver_is_lower_ground_and_the_forest_has_no_cycle():
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    land = _patch()
    elevation = _plane(grid, 30.0, land)
    before, after = _routed(grid, elevation, land)
    z = elevation.ravel()
    moved = np.flatnonzero(after != before)
    assert moved.size > 0
    assert (z[after[moved]] < z[moved]).all()
    assert np.array_equal(after < 0, before < 0)
    adjacent = neighbours(grid)
    assert np.all(np.any(adjacent[:, moved] == after[moved][None, :], axis=0))
    # Strict descent leaves no cycle: every walk ends.
    for start in np.flatnonzero(land.ravel())[::97]:
        steps, cell = 0, int(start)
        while after[cell] >= 0 and steps < land.size:
            cell, steps = int(after[cell]), steps + 1
        assert after[cell] < 0


def test_a_river_keeps_to_its_valley_floor():
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    land = _patch()
    rows, columns = np.mgrid[0:HEIGHT, 0:WIDTH]
    floor_row = (ROWS.start + ROWS.stop) // 2
    # A valley running east, its sides rising 30 m a cell, its floor falling 8.
    z = 2000.0 - 8.0 * (columns - COLUMNS.start) + 30.0 * np.abs(rows - floor_row)
    elevation = np.where(land, z, -100.0)
    before, after = _routed(grid, elevation, land)
    floor = np.flatnonzero((rows == floor_row).ravel() & land.ravel()
                           & (columns.ravel() > COLUMNS.start + 1) & (columns.ravel() < COLUMNS.stop - 1))
    assert np.array_equal(before[floor], floor + 1)
    assert np.array_equal(after[floor], before[floor])


def test_a_line_the_author_drew_keeps_its_course():
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    land = _patch()
    elevation = _plane(grid, 0.0, land)
    _before, free = _routed(grid, elevation, land)
    fixed = np.zeros(land.size, bool)
    fixed[np.flatnonzero(land.ravel())] = True
    before, held = _routed(grid, elevation, land, fixed=fixed)
    assert not np.array_equal(free, before)
    assert np.array_equal(held, before)


def test_courses_across_a_flat_still_step_toward_its_way_out_and_swing():
    from world.depression_hierarchy import native_drainage
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    land = _patch()
    # A filled flat at 300 m inside a 400 m rim, its one way out a gap in
    # the rim's east side.
    elevation = np.where(land, 400.0, -100.0)
    elevation[ROWS.start + 1:ROWS.stop - 1, COLUMNS.start + 1:COLUMNS.stop - 1] = 300.0
    exit_row = (ROWS.start + ROWS.stop) // 2
    elevation[exit_row, COLUMNS.stop - 1] = 200.0
    native = native_drainage(grid, elevation, land)
    before = native.receiver.ravel()
    steps = native.flat_distance.ravel()
    after = swing_channels(grid, elevation, land, neighbours(grid), 23, before,
                           flat_distance=native.flat_distance)
    flat = land.ravel() & (steps > 0)
    assert (after[flat] != before[flat]).any()
    assert (steps[after[flat]] == steps[flat] - 1).all()
    assert (elevation.ravel()[after[flat]] == 300.0).all()
    starts = [r * WIDTH + COLUMNS.start + 2 for r in range(ROWS.start + 2, ROWS.stop - 2, 4)]
    exit_cell = exit_row * WIDTH + COLUMNS.stop - 1
    for path in _paths(after, land, starts):
        assert exit_cell in path
    assert _ruled_share(_paths(after, land, starts)) < _ruled_share(_paths(before, land, starts))


def test_a_grid_too_coarse_for_the_field_routes_as_before():
    coarse = Grid(72, 36, 6371.0)  # 556 km cells: no wave is four cells long
    assert wander_field(coarse, 23) is None
    land = np.zeros((36, 72), bool)
    land[10:26, 20:52] = True
    rows, columns = np.mgrid[0:36, 0:72]
    elevation = np.where(land, 2000.0 - 8.0 * columns, -100.0)
    flow = split_drainage(coarse, elevation, land)
    before = _dry_channels(flow, np.where(land, 1.0, 0.0), land.ravel())
    after = swing_channels(coarse, np.where(land, elevation, 0.0), land,
                           neighbours(coarse), 23, before)
    assert np.array_equal(after, before)
    # A Full world's 27 km cells carry every wave.
    assert wander_field(Grid(WIDTH, HEIGHT, RADIUS_KM), 23) is not None


def test_a_grid_keeps_its_fields_read_only_and_as_drawn(monkeypatch):
    """One build asks for the same fields many times: they are drawn once per
    grid, cannot be edited, and a change to what they are drawn from draws
    them again."""
    from world import channel_wander
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    field = wander_field(grid, 23)
    assert wander_field(grid, 23) is field
    assert not field.flags.writeable
    points = np.asarray(grid.xyz, dtype=float).reshape(-1, 3) * RADIUS_KM
    drawn = channel_wander.wander_at(points, math.pi * RADIUS_KM / HEIGHT, 23)
    assert np.array_equal(field, drawn.reshape(HEIGHT, WIDTH))
    assert np.array_equal(wander_field(Grid(WIDTH, HEIGHT, RADIUS_KM), 23), field)
    monkeypatch.setattr(channel_wander, "MIN_CELLS_PER_WAVE", float("inf"))
    assert wander_field(grid, 23) is None


def test_a_sketch_grid_draws_the_waves_longer_and_its_channels_swing():
    from world import channel_wander
    sketch = Grid(360, 180, 6371.0)  # 111 km cells: no wave of 110-400 km is four cells
    field = wander_field(sketch, 23)
    assert field is not None
    assert np.mean(np.sign(field[:, 1:]) == np.sign(field[:, :-1])) > 0.85
    land = np.zeros((180, 360), bool)
    land[60:120, 120:240] = True
    rows, columns = np.mgrid[0:180, 0:360]
    elevation = np.where(land, 2000.0 - 8.0 * columns, -100.0)
    flow = split_drainage(sketch, elevation, land)
    before = _dry_channels(flow, np.where(land, 1.0, 0.0), land.ravel())
    after = swing_channels(sketch, np.where(land, elevation, 0.0), land,
                           neighbours(sketch), 23, before)
    assert (after != before).any()
    # A grid that carries some of the waves draws them as they were.
    points = np.asarray(Grid(WIDTH, HEIGHT, RADIUS_KM).xyz).reshape(-1, 3) * RADIUS_KM
    assert np.array_equal(channel_wander.wander_at(points, math.pi * RADIUS_KM / HEIGHT, 23),
                          wander_field(Grid(WIDTH, HEIGHT, RADIUS_KM), 23).ravel())


def test_near_the_poles_channels_do_not_run_along_the_rows():
    # An even slope at 66-78 N falling east-north-east on the ground. A cell
    # there is a third as wide as it is tall: measured on the ground the
    # heading was bracketed as if the cells were square, and the east
    # neighbour won cell after cell.
    grid = Grid(WIDTH, HEIGHT, RADIUS_KM)
    land = np.zeros((HEIGHT, WIDTH), bool)
    land[12:24, 120:240] = True
    lat = np.asarray(grid.lat2d)
    east_km = np.cumsum(np.asarray(grid.dlon_km), axis=1)
    north_km = (lat - lat.min()) * RADIUS_KM
    bearing = math.radians(70.0)
    z = 3000.0 - 0.3 * (east_km * math.sin(bearing) + north_km * math.cos(bearing))
    elevation = np.where(land, z + np.random.default_rng(5).normal(0.0, 0.5, z.shape), -100.0)
    before, after = _routed(grid, elevation, land)
    cells = np.flatnonzero(land.ravel() & (after >= 0))
    along_rows = np.mean(after[cells] // WIDTH == cells // WIDTH)
    # The split flow sends 1% of these cells along a row; the swing turned
    # 11% that way when it read the heading on the ground, 3% now.
    assert along_rows < 0.06
