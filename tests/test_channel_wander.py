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


def test_near_the_poles_channels_follow_the_ground_downhill():
    # A slope at 66-78 N where a cell is a third as wide as it is tall.
    # Measured from the date line along each row, its "east" distance
    # shrinks toward the pole, so the ground actually falls about
    # south-south-east (159 degrees): the reference is the field's own
    # downhill bearing, not the 70 degrees it was built from. GR4 (10 Dec
    # 2026): the swing read the heading with the slope multiplied by the
    # cell widths, which turned polar courses toward north and south; they
    # ran 21 degrees off the ground's fall here, and now within 10.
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
    de, dn = grid.gradient(z)
    xyz = np.asarray(grid.xyz).reshape(-1, 3)
    la, lo = np.asarray(grid.lat2d).ravel(), np.asarray(grid.lon2d).ravel()
    east = np.column_stack((-np.sin(lo), np.cos(lo), np.zeros_like(lo)))
    north = np.column_stack((-np.sin(la) * np.cos(lo), -np.sin(la) * np.sin(lo), np.cos(la)))
    inner = land.copy()
    inner[[12, 23], :] = False
    inner[:, [120, 239]] = False
    for down in (before, after):
        cells = np.flatnonzero(inner.ravel() & (down >= 0))
        step = xyz[down[cells]] - xyz[cells]
        course = math.degrees(math.atan2(np.sum(step * east[cells]), np.sum(step * north[cells])))
        fall = math.degrees(math.atan2(-de.ravel()[cells].mean(), -dn.ravel()[cells].mean()))
        assert abs((course - fall + 180.0) % 360.0 - 180.0) < 10.0, (course, fall)


# -- courses across filled flats on a fine grid (flat_courses) --------------

_COMPASS = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))


def _plane_tables(height, width, cell_km=3.0):
    """A bounded grid's compass neighbour table and step lengths."""
    index = np.arange(height * width).reshape(height, width)
    rows, cols = np.indices((height, width))
    adjacent = np.empty((8, height * width), dtype=np.int64)
    distance = np.empty((8, height * width))
    for k, (dy, dx) in enumerate(_COMPASS):
        r, c = rows + dy, cols + dx
        inside = (r >= 0) & (r < height) & (c >= 0) & (c < width)
        adjacent[k] = np.where(inside, index[np.clip(r, 0, height - 1), np.clip(c, 0, width - 1)],
                               index).ravel()
        distance[k] = math.hypot(dy, dx) * cell_km
    return adjacent, distance


def _flooded(height, width, exits):
    """A filled hollow's routing as a flood leaves it: every cell sent to the
    neighbour one step nearer the nearest exit, first found (ruled rays)."""
    from collections import deque
    down = np.full(height * width, -1, dtype=np.int64)
    seen = np.zeros(height * width, dtype=bool)
    queue = deque()
    for cell in exits:
        seen[cell] = True
        queue.append(cell)
    while queue:
        cell = queue.popleft()
        r, c = divmod(cell, width)
        for dy, dx in _COMPASS:
            rr, cc = r + dy, c + dx
            if 0 <= rr < height and 0 <= cc < width and not seen[rr * width + cc]:
                seen[rr * width + cc] = True
                down[rr * width + cc] = cell
                queue.append(rr * width + cc)
    return down


def _exit_of(down, cell, hollow):
    seen = 0
    while hollow[cell] and down[cell] >= 0:
        cell = int(down[cell])
        seen += 1
        assert seen <= down.size, "a cycle"
    return cell


def _longest_run(down, width, cells):
    longest = 0
    for start in cells:
        cell, run, last = int(start), 0, None
        while down[cell] >= 0:
            step = int(down[cell]) - cell
            run = run + 1 if step == last else 1
            longest = max(longest, run)
            last, cell = step, int(down[cell])
    return longest


def _hollow_case(height=60, width=60, exits=None):
    from world.channel_wander import cell_dither
    exits = exits or [0 * width + width // 2]
    hollow = np.ones(height * width, dtype=bool)
    hollow[exits] = False
    yy, xx = np.mgrid[:height, :width]
    # A bowl's floor, deepest along a curving trough, under a level fill.
    depth = (20.0 + 15.0 * np.exp(-((xx - width / 2 - 8 * np.sin(yy / 9.0)) / 6.0) ** 2)).ravel()
    grain = np.sin(xx / 3.1 + yy / 4.3).ravel() * 0.8
    dither = cell_dither(yy, xx, 23).ravel()
    adjacent, distance = _plane_tables(height, width)
    return exits, hollow, depth, grain, dither, adjacent, distance


def test_courses_across_a_filled_hollow_leave_where_they_did_and_stop_running_ruled():
    from world.channel_wander import flat_courses
    height = width = 60
    exits, hollow, depth, grain, dither, adjacent, distance = _hollow_case(height, width)
    flooded = _flooded(height, width, exits)
    swing = np.full(height * width, 0.3)
    down = flat_courses(flooded, hollow, depth, grain, dither, adjacent, distance, swing=swing)
    cells = np.flatnonzero(hollow)
    # Every cell's water still reaches the hollow's way out, without a cycle,
    # and the way out keeps its own receiver.
    assert all(_exit_of(down, int(cell), hollow) == exits[0] for cell in cells)
    assert down[exits[0]] == flooded[exits[0]]
    # Every step is to a neighbour.
    moved = cells[down[cells] >= 0]
    dr = np.abs(down[moved] // width - moved // width)
    dc = np.abs(down[moved] % width - moved % width)
    assert dr.max() <= 1 and dc.max() <= 1
    # The flood's rays ran straight for dozens of cells; the courses down
    # the floor turn within a few.
    far = cells[(cells // width) > height - 4]
    assert _longest_run(flooded, width, far) >= 30
    assert _longest_run(down, width, far) <= 12


def _filled_cone(height, width, exit_cell):
    """A hollow filled by a fixed rise a step toward its way out, as the
    HD window's fill leaves it, routed to each cell's lowest neighbour: the
    diagonals run side by side until they meet the exit's row or column."""
    yy, xx = np.mgrid[:height, :width]
    er, ec = divmod(exit_cell, width)
    filled = (np.abs(yy - er) + np.abs(xx - ec)).astype(float).ravel()
    adjacent, _distance = _plane_tables(height, width)
    lowest = np.argmin(filled[adjacent], axis=0)
    down = adjacent[lowest, np.arange(filled.size)]
    return np.where(filled[down] < filled, down, -1)


def test_courses_across_a_hollow_gather_into_its_trough():
    from world.channel_wander import flat_courses, upstream_first
    height = width = 60
    exits, hollow, depth, grain, dither, adjacent, distance = _hollow_case(height, width)
    cone = _filled_cone(height, width, exits[0])
    down = flat_courses(cone, hollow, depth, grain, dither, adjacent, distance)

    def crossing(receiver):
        flow = np.ones(receiver.size)
        for cell in upstream_first(receiver):
            if receiver[cell] >= 0:
                flow[receiver[cell]] += flow[cell]
        flow = flow.reshape(height, width)
        return [int((flow[row] >= 10).sum()) for row in (20, 30, 40, 50)]

    # The same water crosses the hollow in fewer, larger channels than the
    # diagonals side by side (42 to a row).
    for gathered, ruled in zip(crossing(down), crossing(cone)):
        assert gathered < 0.6 * ruled


def test_two_ways_out_of_one_hollow_keep_their_own_catchments():
    from world.channel_wander import flat_courses
    height = width = 40
    exits = [0 * width + 5, (height - 1) * width + 34]
    _exits, hollow, depth, grain, dither, adjacent, distance = _hollow_case(height, width, exits)
    flooded = _flooded(height, width, exits)
    down = flat_courses(flooded, hollow, depth, grain, dither, adjacent, distance)
    for cell in np.flatnonzero(hollow):
        assert _exit_of(down, int(cell), hollow) == _exit_of(flooded, int(cell), hollow)


def test_ground_off_the_hollows_keeps_its_receivers():
    from world.channel_wander import flat_courses
    height = width = 30
    exits, hollow, depth, grain, dither, adjacent, distance = _hollow_case(height, width)
    hollow = hollow.reshape(height, width)
    hollow[:, :10] = False
    hollow = hollow.ravel()
    flooded = _flooded(height, width, exits)
    down = flat_courses(flooded, hollow, depth, grain, dither, adjacent, distance)
    assert np.array_equal(down[~hollow], flooded[~hollow])


def test_upstream_first_puts_every_cell_before_its_receiver():
    from world.channel_wander import upstream_first
    rng = np.random.default_rng(4)
    down = np.full(500, -1, dtype=np.int64)
    for cell in range(1, 500):
        down[cell] = int(rng.integers(0, cell))
    position = np.empty(500, dtype=np.int64)
    position[upstream_first(down)] = np.arange(500)
    has = down >= 0
    assert np.all(position[has] < position[down[has]])


def test_a_receiver_loop_is_opened_and_never_spins():
    """Turned receivers can close a loop: ordering them returned, and
    opening loops leaves a forest, each loop's least cell keeping its
    water; a forest is returned as it came."""
    from world.channel_wander import open_loops, upstream_first
    rng = np.random.default_rng(4)
    forest = np.full(500, -1, dtype=np.int64)
    for cell in range(1, 500):
        forest[cell] = int(rng.integers(0, cell))
    assert np.array_equal(open_loops(forest), forest)
    looped = forest.copy()
    # A loop of three and one of two, with cells draining into each.
    looped[[10, 20, 30]] = [20, 30, 10]
    looped[[40, 41]] = [41, 40]
    looped[[50, 51]] = [30, 41]
    assert sorted(upstream_first(looped).tolist()) == list(range(500))
    opened = open_loops(looped)
    assert opened[10] == -1 and opened[40] == -1
    assert opened[20] == 30 and opened[30] == 10 and opened[41] == 40
    position = np.empty(500, dtype=np.int64)
    position[upstream_first(opened)] = np.arange(500)
    has = opened >= 0
    assert np.all(position[has] < position[opened[has]])


def test_the_dither_is_even_and_the_same_for_the_same_cells():
    from world.channel_wander import cell_dither
    rows, cols = np.mgrid[:200, :200]
    first = cell_dither(rows, cols, 23)
    assert np.array_equal(first, cell_dither(rows, cols, 23))
    assert not np.array_equal(first, cell_dither(rows, cols, 24))
    assert np.array_equal(first[50:, 50:], cell_dither(rows[50:, 50:], cols[50:, 50:], 23))
    assert 0.0 <= first.min() and first.max() < 1.0
    counts = np.histogram(first, bins=10, range=(0.0, 1.0))[0]
    assert counts.min() > 0.9 * counts.mean()


def test_a_flat_along_a_shore_gathers_to_a_few_outlets_on_it():
    from world.channel_wander import flat_courses
    height, width = 20, 60
    _exits, _hollow, depth, grain, dither, adjacent, distance = _hollow_case(height, width, [0])
    # The sea along the top row, a shore of dry land below it draining
    # straight into it, and a filled flat behind, each cell sent by the
    # flood straight for the shore cell ahead of it.
    rows = np.arange(height * width) // width
    sea = rows == 0
    hollow = rows >= 2
    flooded = np.where(rows >= 1, np.arange(height * width) - width, -1)
    waters = np.where(sea, 0, -1)

    def outlets(down):
        return {_exit_of(down, int(cell), hollow) for cell in np.flatnonzero(hollow)}

    alone = flat_courses(flooded, hollow, depth, grain, dither, adjacent, distance)
    gathered = flat_courses(flooded, hollow, depth, grain, dither, adjacent, distance,
                            waters=waters)
    # Each shore cell was a way out of its own; the flat now leaves by a
    # few of them, every one still on the shore of the same sea.
    assert len(outlets(alone)) == width
    assert len(outlets(gathered)) <= width // 6
    assert all(rows[cell] == 1 for cell in outlets(gathered))
    # Ground off the flat keeps its way into the sea.
    assert np.array_equal(gathered[~hollow], flooded[~hollow])
