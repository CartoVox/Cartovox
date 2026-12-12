"""The sea floor finer than a cell (world/seafloor_detail.py): drawing only,
held within the saved floor round each point, never land, laid on the world
so tiles, windows and the antimeridian meet."""
import numpy as np

from world import relief_detail, seafloor_detail as sd


def _ocean(seed=4, shape=(30, 60)):
    """A floor with a shelf along a coast, a slope, a ridge and a basin."""
    rows, columns = shape
    rng = np.random.default_rng(seed)
    x = np.arange(columns)[None, :].repeat(rows, 0).astype(np.float32)
    floor = np.where(x < 8, 100.0, np.where(x < 12, -120.0, -4200.0))
    floor = floor + 1600.0 * np.exp(-((x - 40.0) / 3.0) ** 2)
    floor = (floor + rng.normal(0, 80, shape) * (x >= 12)).astype(np.float32)
    sea = floor < 0
    drainage = np.where(~sea & (x == 7), 5e4, 0.0).astype(np.float32)
    drainage[14, 7] = 2e6
    ridge = (np.abs(x - 40.0) < 0.5)
    return floor, sea, drainage, ridge


def _floor(**kwargs):
    floor, sea, drainage, ridge = _ocean()
    from world.map_tiles import _extend
    return sd.Floor(_extend(floor, sea), sea, drainage=drainage, ridge=ridge, **kwargs), floor, sea


def _pixels(x0, y0, width, height, cell_px):
    return np.meshgrid(x0 + np.arange(width) / cell_px, y0 + np.arange(height) / cell_px)


def test_nothing_is_drawn_at_the_whole_worlds_fit():
    made, floor, _sea = _floor()
    gx, gy = _pixels(10.0, 5.0, 40, 20, 2.0)
    z = made.at(made.low, gx, gy)
    drawn, lit = sd.draw(z, gx, gy, 2.0, made, np.ones(z.shape, dtype=bool))
    assert drawn is z and lit is z
    assert sd.lit(z, z + 5.0, 2.0) is not None
    np.testing.assert_allclose(sd.lit(z, z + 5.0, 2.0), z + 5.0)


def test_the_floor_stays_within_the_saved_cells_round_it_and_never_rises_to_land():
    made, floor, sea = _floor()
    from world.map_tiles import _extend
    saved = _extend(floor, sea)
    # The saved floor's least and most two cells round each cell.
    low, high = relief_detail.envelope(saved)
    low, high = relief_detail.envelope(low)[0], relief_detail.envelope(high)[1]
    for cell_px in (6.0, 24.0, 64.0):
        gx, gy = _pixels(9.0, 2.0, int(14 * cell_px), int(9 * cell_px), cell_px)
        base = made.at(saved, gx, gy)
        drawn = sd.lay(base, gx, gy, cell_px, made)
        assert float(np.abs(drawn - base).max()) > 10.0
        # Each pixel's four cells: no point leaves their bounds.
        x0 = np.floor(gx).astype(int) % saved.shape[1]
        y0 = np.clip(np.floor(gy).astype(int), 0, saved.shape[0] - 1)
        x1, y1 = (x0 + 1) % saved.shape[1], np.minimum(y0 + 1, saved.shape[0] - 1)
        least = np.minimum.reduce([low[y0, x0], low[y0, x1], low[y1, x0], low[y1, x1]])
        most = np.maximum.reduce([high[y0, x0], high[y0, x1], high[y1, x0], high[y1, x1]])
        assert np.all(drawn >= np.minimum(least, base) - 1e-2)
        assert np.all(drawn <= np.maximum(most, base) + 1e-2)
        assert float(drawn[base < 0].max()) <= float(floor[sea].max()) + 1e-3


def test_the_detail_is_laid_on_the_world_and_meets_at_the_antimeridian():
    made, _floor_cells, _sea = _floor()
    columns = made.columns
    gx, gy = _pixels(30.0, 6.0, 80, 40, 30.0)
    base = np.full(gx.shape, -3000.0, dtype=np.float32)
    here = sd.lay(base, gx, gy, 30.0, made)
    round_the_world = sd.lay(base, gx + columns, gy, 30.0, made)
    np.testing.assert_allclose(here, round_the_world, atol=1e-3)
    # A neighbouring tile, or a part of a plate, starting any number of
    # pixels down and across, draws the pixels they share alike.
    for cell_px, down, across in ((30.0, 8, 40), (30.0, 5, 13), (6.0, 3, 21)):
        gx, gy = _pixels(30.0, 6.0, 80, 40, cell_px)
        here = sd.lay(base, gx, gy, cell_px, made)
        other_x, other_y = _pixels(30.0 + across / cell_px, 6.0 + down / cell_px, 80, 40,
                                   cell_px)
        other = sd.lay(base, other_x, other_y, cell_px, made)
        np.testing.assert_allclose(other[:40 - down, :80 - across], here[down:, across:],
                                   atol=0.05)
    # Either side of the antimeridian the streaks and cones meet.
    y = np.full(2, 12.3)
    x = np.array([columns - 1e-4, 1e-4]) - 0.5
    grooves, lines = sd.streaks(x, y, columns, 40.0, np.ones(2), np.zeros(2))
    assert abs(float(grooves[0] - grooves[1])) < 1e-2
    assert abs(float(lines[0] - lines[1])) < 1e-2


def test_cones_stamped_on_a_tile_are_the_cones_read_point_by_point():
    made, _floor_cells, _sea = _floor()
    # Across the antimeridian, too.
    gx, gy = _pixels(45.0, 2.0, 600, 500, 20.0)
    stamped = sd.seamounts(gx, gy, made.columns, 20.0, made)
    each = sd.seamounts(gx.ravel(), gy.ravel(), made.columns, 20.0, made).reshape(gx.shape)
    assert float(stamped.max()) > 0.5
    np.testing.assert_allclose(stamped, each, atol=1e-5)


def test_a_large_river_has_a_canyon_down_the_slope():
    made, floor, sea = _floor()
    big = [c for c in made.canyons if abs(c["points"][0][1] - 14) < 1.0]
    assert big, "the largest river's mouth gets a canyon"
    points = big[0]["points"]
    # It runs out to sea, down the floor.
    assert points[-1][0] > points[0][0] + 2.0
    gx, gy = _pixels(points[0][0], points[0][1] - 1.0, 200, 100, 40.0)
    cut = sd.canyons(gx, gy, made.columns, 40.0, made)
    assert cut is not None and float(cut.max()) > 0.5
    # A river with little water has none.
    assert all(c["width"] < sd.CANYON_WIDTH[1] + 1e-6 for c in made.canyons)


def test_rectangular_shelf_shares_octave_coordinates_and_matches_scattered_samples(monkeypatch):
    gx, gy = np.meshgrid(np.linspace(-2, 4, 64), np.linspace(10, 16, 48))
    z = (-800 + 3 * gx + gy).astype(np.float32)
    low, high = z - 1500, z + 750
    low[:2] = z[:2]
    expected = sd.shelf(z.ravel(), low.ravel(), high.ravel(), gx.ravel(), gy.ravel(), 60, 1.)
    octave = sd.relief_detail._octave
    sizes = []

    def measured(x, y, *args):
        sizes.append((x.size, y.size))
        return octave(x, y, *args)

    monkeypatch.setattr(sd.relief_detail, '_octave', measured)
    actual = sd.shelf(z, low, high, gx, gy, 60, 1.)
    np.testing.assert_array_equal(actual.ravel(), expected)
    assert sizes == [(64, 48), (64, 48)]


def test_the_shelf_bends_at_its_edge_and_keeps_its_bounds():
    z = np.linspace(-80.0, -2400.0, 200).astype(np.float32)
    low = np.full_like(z, -2400.0)
    high = np.full_like(z, -80.0)
    gx, gy = np.linspace(10, 11, 200), np.full(200, 5.0)
    bent = sd.shelf(z, low, high, gx, gy, 60, 1.0)
    assert np.all(bent >= low - 1e-3) and np.all(bent <= high + 1e-3)
    assert np.all(np.diff(bent) <= 1e-3), "still falling seaward"
    # The shelf holds near its top part of the way out, and the slope
    # beyond it is steeper than the ramp was.
    assert bent[20] > z[20] + 200.0
    assert bent[20] > -330.0
    assert (bent[180] - bent[150]) < (z[180] - z[150])


def test_a_window_reads_the_saved_floor_under_it():
    floor, sea, _drainage, _ridge = _ocean()
    scale = 4
    fine = np.repeat(np.repeat(floor[4:12, 20:36], scale, 0), scale, 1)
    result = {"elevation": fine, "land": fine > 0, "scale": scale,
              # World cells 4..12 and 20..36 of a 60 x 30 world.
              "extent": [90.0 - 4 * 6.0, 90.0 - 12 * 6.0, -180.0 + 20 * 6.0, -180.0 + 36 * 6.0]}
    made, x0, y0 = sd.window_floor(result)
    assert (x0, y0) == (20.0, 4.0)
    assert made.columns == 60 and made.origin == (20.0, 4.0)
    # Its bounds are the saved cells', softened, never past two cells round.
    sample = made.at(made.low, np.array([25.0]), np.array([8.0]))
    assert float(floor[6:11, 23:28].min()) - 1.0 <= float(sample[0]) <= float(floor[8, 25])


def test_a_sharpened_plate_draws_its_sea_floor_finer_and_leaves_its_land(monkeypatch):
    from world import downscale as ds
    floor, _sea, drainage, _ridge = _ocean()
    scale = 2
    fine = np.repeat(np.repeat(floor[4:16, 2:26], scale, 0), scale, 1).astype(float)
    result = {"elevation": fine, "land": fine > 0, "scale": scale,
              "flow_accumulation_km2": np.repeat(np.repeat(drainage[4:16, 2:26], scale, 0),
                                                 scale, 1),
              "extent": [90.0 - 4 * 6.0, 90.0 - 16 * 6.0, -180.0 + 2 * 6.0, -180.0 + 26 * 6.0]}
    detailed = ds._drawn(result, 12)
    monkeypatch.setattr(sd, "window_floor", lambda _result: None)
    plain = ds._drawn(result, 12)
    land = detailed["land"]
    np.testing.assert_array_equal(land, plain["land"])
    np.testing.assert_array_equal(detailed["elevation"][land], plain["elevation"][land])
    moved = np.abs(detailed["elevation"] - plain["elevation"])[~land]
    assert float(moved.max()) > 10.0
    assert float(detailed["elevation"][~land].max()) < 0.0
    assert float(detailed["elevation"][~land].min()) >= float(floor[4:16, 2:26].min()) - 1e-3
    # The light reads the finer floor too.
    assert float(np.abs(detailed["gradients"][1] - plain["gradients"][1])[~land].max()) > 0.0


def test_soft_shallows_resolve_physical_depth_and_light_without_affecting_land():
    from types import SimpleNamespace

    from PIL import Image

    from world.map_appearance import sea_colour_depth
    from world.map_tiles import _lit

    depth = np.array([-4200.0, -2000.0, -900.0, -450.0, -120.0])
    distant = sea_colour_depth(depth, "soft", sea_detail_px=2.0)
    near = sea_colour_depth(depth, "soft", sea_detail_px=24.0)
    np.testing.assert_array_equal(distant, [-4200.0, -2000.0, -2000.0, -2000.0, -2000.0])
    np.testing.assert_array_equal(near[:2], distant[:2])
    assert np.all(np.diff(near[1:]) > 0)
    assert near[-1] < -1300.0
    for choice in ("flat", "glow", "ripples"):
        np.testing.assert_array_equal(sea_colour_depth(depth, choice, sea_detail_px=24.0),
                                      sea_colour_depth(depth, choice))

    pixels = Image.new("RGB", (4, 1), (34, 84, 106))
    land = np.array([[True, False, False, False]])
    lake = np.array([[False, False, False, True]])
    light = (np.ones(land.shape), np.zeros(land.shape))
    slopes = (np.array([[0.025, 0.025, -0.025, -0.025]]), np.zeros(land.shape))
    grid = SimpleNamespace(terrain_slopes=slopes, sea_detail_px=2.0)
    distant = np.asarray(_lit(pixels, None, grid, None, land, lake, "soft",
                              directional=True, light=light)).astype(int)
    grid.sea_detail_px = 24.0
    near = np.asarray(_lit(pixels, None, grid, None, land, lake, "soft",
                           directional=True, light=light)).astype(int)
    np.testing.assert_array_equal(distant[:, [0, 3]], near[:, [0, 3]])
    assert np.abs(near[0, 1] - near[0, 2]).sum() > np.abs(distant[0, 1] - distant[0, 2]).sum()
    flat = _lit(pixels, None, grid, None, land, lake, "flat", directional=True, light=light)
    np.testing.assert_array_equal(np.asarray(flat)[0, 1:], np.asarray(pixels)[0, 1:])
