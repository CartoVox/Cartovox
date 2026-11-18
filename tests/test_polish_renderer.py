"""The 1.0 renderer leap, part 1: fractal coasts that never contradict the
cells, one shared light, one coastal band, crisp pack ice, the shelf as one
tone (docs/design/1.0-polish-plan.md items 4, 5, 47, 48)."""
from types import SimpleNamespace

import numpy as np

from world import coastline, relief_light, styles
from world.natural_colour import MARGINAL_ICE_TINT, pack_ice
from world.sphere import Grid


def _islands(seed=3, shape=(40, 80)):
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, 1, shape)
    from world.coastline import _smooth
    return _smooth(noise.astype(np.float32), 1.5) > 0.05


def test_the_fractal_edge_never_moves_a_cell_centre_and_stays_under_half_a_cell():
    rows, columns = 40, 80
    gy, gx = np.mgrid[0:rows * 8, 0:columns * 8] / 8.0 - 0.4375
    warp = coastline.fractal_warp(gx, gy, columns, 24.0)
    assert warp is not None
    moved = np.hypot(warp[0] - gx, warp[1] - gy)
    assert moved.max() <= coastline.FRACTAL_REACH_CELLS * np.sqrt(2) + 1e-9
    assert moved.max() > 0.2
    centres_y, centres_x = np.mgrid[0:rows, 0:columns].astype(float)
    cx, cy = coastline.fractal_warp(centres_x, centres_y, columns, 24.0)
    np.testing.assert_allclose(cx, centres_x, atol=1e-9)
    np.testing.assert_allclose(cy, centres_y, atol=1e-9)


def test_the_fractal_edge_meets_itself_across_the_antimeridian_and_fades_out_small():
    columns = 80
    gx = np.array([0.3, 10.7, 41.2])
    gy = np.array([5.4, 7.9, 30.1])
    a = coastline.fractal_warp(gx, gy, columns, 30.0)
    b = coastline.fractal_warp(gx + columns, gy, columns, 30.0)
    np.testing.assert_allclose(a[0] + columns, b[0], atol=1e-6)
    np.testing.assert_allclose(a[1], b[1], atol=1e-6)
    # Drawn a pixel or two a cell, no octave is long enough to show.
    assert coastline.fractal_warp(gx, gy, columns, 1.5) is None


def test_every_saved_cell_is_drawn_on_its_own_side_at_any_zoom():
    land = _islands()
    rows, columns = land.shape
    sign = coastline.sign_field(land)
    for cell_px in (4.0, 12.0, 48.0, 200.0):
        cy, cx = np.mgrid[0:rows, 0:columns].astype(float)
        warp = coastline.fractal_warp(cx, cy, columns, cell_px)
        read = coastline.sample_cubic(sign, *warp)
        assert np.array_equal(read > 0, land), cell_px


def test_the_cubic_reader_passes_through_its_samples():
    field = np.random.default_rng(1).normal(0, 1, (12, 20)).astype(np.float32)
    cy, cx = np.mgrid[0:12, 0:20].astype(float)
    np.testing.assert_allclose(coastline.sample_cubic(field, cx, cy), field, atol=1e-5)


def _staircase(cells=24):
    """Land below a staircase of three-cell steps: straight runs of cells,
    which a blurred mask drew as rounded right angles (32 rows of one
    column at 16 pixels a cell before this change)."""
    rows, columns = cells, cells * 2
    y, x = np.mgrid[0:rows, 0:columns]
    return ((x - columns // 4) // 3) < (y // 3)


def test_a_style_coast_has_no_right_angle_cell_steps_at_four_times():
    land = _staircase()
    rows, columns = land.shape
    elevation = np.where(land, 300.0, -2000.0)
    grid = Grid(columns, rows, 6371.0)
    hydro = SimpleNamespace(is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
    ppc = 16
    sheet = styles._Sheet(grid, elevation, land, hydro, columns * ppc)
    # The coast's column on each row: a staircase holds one column for a
    # whole cell's rows, then jumps a cell; a drawn line moves every row.
    band = sheet.mask[ppc * 4:ppc * (rows - 4)]
    # Past the first two cells: the sea round the antimeridian reaches them.
    edge = 2 * ppc + np.argmax(~band[:, 2 * ppc:], axis=1)
    runs, run = [], 1
    for a, b in zip(edge[:-1], edge[1:]):
        if a == b:
            run += 1
        else:
            runs.append(run)
            run = 1
    runs.append(run)
    assert max(runs) < ppc * 0.75


def test_the_coastal_band_fades_out_to_sea_without_rings():
    land = _staircase()
    rows, columns = land.shape
    elevation = np.where(land, 300.0, -2000.0)
    grid = Grid(columns, rows, 6371.0)
    hydro = SimpleNamespace(is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
    sheet = styles._Sheet(grid, elevation, land, hydro, columns * 12)
    from PIL import Image
    blank = Image.new("RGBA", (sheet.W, sheet.H), (255, 255, 255, 255))
    drawn = np.asarray(sheet.coast(blank, (0, 0, 0, 0), weight=1.5, hachures=4, spacing=4.2,
                                   hachure_colour=(0, 0, 0, 200)))[..., 0].astype(float)
    # Out to sea along the sheet's distance, the band only ever lightens.
    sea = ~sheet.mask
    distance = np.round(-sheet.sd[sea]).astype(int)
    tone = [drawn[sea][distance == d].mean() for d in range(2, 26)]
    assert all(b >= a - 1.0 for a, b in zip(tone[:-1], tone[1:]))
    assert tone[0] < 200 and tone[-1] > 250


def test_one_light_is_flat_on_a_plain_and_lights_slopes_facing_the_sun():
    flat = relief_light.hillshade(np.zeros((3, 3)), np.zeros((3, 3)))
    np.testing.assert_allclose(relief_light.relief(flat), 0.0, atol=1e-6)
    # Ground rising to the south-east faces the north-west sun.
    lit = relief_light.relief(relief_light.hillshade(np.full((1,), 0.05), np.full((1,), 0.05)))
    shade = relief_light.relief(relief_light.hillshade(np.full((1,), -0.05),
                                                       np.full((1,), -0.05)))
    assert shade[0] < 0 < lit[0]


def test_the_ambient_and_valley_terms_darken_valleys_and_wrap_round_the_world():
    rows, columns = 30, 60
    x = np.arange(columns)
    ridge = 2500.0 * np.abs(np.sin(np.pi * x / 15.0))
    elevation = np.broadcast_to(ridge, (rows, columns)).astype(np.float32)
    land = np.ones((rows, columns), dtype=bool)
    terms = relief_light.cell_terms(elevation, land, 40.0, 40.0)
    floors = ridge < 400
    crests = ridge > 2300
    assert terms["ambient"][:, floors].mean() < terms["ambient"][:, crests].mean()
    assert terms["valley"][:, floors].mean() > terms["valley"][:, crests].mean()
    shifted = relief_light.cell_terms(np.roll(elevation, 7, axis=1), land, 40.0, 40.0)
    np.testing.assert_allclose(np.roll(terms["ambient"], 7, axis=1), shifted["ambient"], atol=1e-5)
    flat = relief_light.cell_terms(np.zeros((rows, columns)), land, 40.0, 40.0)
    np.testing.assert_allclose(flat["ambient"], 1.0)
    np.testing.assert_allclose(flat["valley"], 0.0)


def test_pack_ice_has_an_edge_not_a_haze():
    rows, columns = 40, 80
    share = np.broadcast_to(np.linspace(1.0, 0.0, rows)[:, None], (rows, columns))
    drawn = pack_ice(share)
    assert set(np.unique(drawn[drawn > MARGINAL_ICE_TINT])) == {1.0}
    assert (drawn == 1.0).any() and (drawn < MARGINAL_ICE_TINT + 1e-9).any()
    # Where the share is clear either way, the pack is too.
    assert np.all(drawn[share > 0.95] == 1.0) and np.all(drawn[share < 0.15] < 0.2)
