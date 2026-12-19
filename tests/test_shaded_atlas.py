"""The Shaded atlas look (world/shaded_atlas.py): the exact cubic B-spline,
the carving every tile reads alike, the benches, the light, and the look on
the World map and a continent's tiles."""

import numpy as np
import pytest

from world import map_appearance
from world import shaded_atlas as sa


def _terrain(h=260, w=320):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    z = (2600 * np.exp(-((x - 170) ** 2 + (y - 130) ** 2) / 5000.0)
         + 500 * np.sin(x / 7.0) * np.cos(y / 9.0) + 350).astype(np.float32)
    z[:, :30] = -2500.0
    z[60:110, 230:290] = 1400.0          # a high plateau
    return z


def test_the_b_spline_passes_through_every_cell_and_wraps():
    values = np.random.default_rng(3).normal(size=(37, 1100)) * 900
    rows, cols = np.mgrid[0:37, 0:1100]
    for wrap in (False, True):
        coefficients = sa.bspline_coefficients(values, wrap_columns=wrap)
        assert np.abs(sa.bspline_read(coefficients, rows, cols, wrap_columns=wrap)
                      - values).max() < 1e-9
    grid = sa.bspline_grid(sa.bspline_coefficients(values), np.arange(37.0), np.arange(1100.0))
    assert np.abs(grid - values).max() < 1e-9
    # Across the date line the wrapped surface runs on, smoothly.
    wrapped = sa.bspline_coefficients(values, wrap_columns=True)
    edge = sa.bspline_read(wrapped, np.full(3, 5.0), np.array([1099.25, 1099.5, 1099.75]),
                           wrap_columns=True)
    assert np.all(np.isfinite(edge))


def test_the_b_spline_s_curvature_has_no_cell_lattice_and_catmull_rom_s_has():
    """The light reads slope and curvature: through the cells along a sine
    the second derivative of the cubic B-spline is continuous, Catmull-Rom's
    jumps at every cell."""
    cells = np.sin(np.arange(64) / 3.1) * 500.0
    x = np.arange(8, 56, 1 / 32.0)
    spline = sa.bspline_read(sa.bspline_coefficients(cells[None, :]), np.zeros_like(x), x)

    def catmull(p):
        i = np.floor(p).astype(int)
        t = p - i
        p0, p1, p2, p3 = (cells[i - 1], cells[i], cells[i + 1], cells[i + 2])
        return 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2
                      + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3)

    def spikes(z):
        # A jump in the second derivative at a cell is a spike in its
        # change over the even change between cells.
        change = np.abs(np.diff(np.diff(z, 2)))
        return change.max() / np.median(change)

    assert spikes(spline) < 2.0
    assert spikes(catmull(x)) > 8.0


def test_a_window_with_the_margin_is_carved_as_the_whole_map():
    z = _terrain()
    whole = sa.carve(z, 8.0)
    m = sa.CARVE_REACH
    window = sa.carve(z[60 - 30:200 + m, 100 - m:250 + m], 8.0)
    for name in ("height", "amp", "pin", "elev"):
        assert np.array_equal(window[name][30:-m, m:-m], whole[name][60:200, 100:250]), name
    coefficients, packed = sa.window_pack(z, z, 8.0)
    part_c, part_a = sa.window_pack(z[:200 + m, 100 - m:250 + m], z[:200 + m, 100 - m:250 + m],
                                    8.0, crop=(0, m, m, m))
    assert np.array_equal(part_a, packed[:200, 100:250])


def test_carving_keeps_plateaus_sea_coast_and_summits():
    z = _terrain()
    carved = sa.carve(z, 8.0)["height"]
    delta = carved - z
    assert np.abs(delta[66:104, 236:284]).max() == 0.0      # the plateau as saved
    assert np.array_equal(carved[z <= 15], z[z <= 15])      # the sea and the shore
    assert np.array_equal(carved > 0, z > 0)
    assert delta.min() < -50.0                               # valleys are cut
    summit = np.unravel_index(np.argmax(z), z.shape)
    assert delta[summit] >= 0.0                              # never carved


def test_benches_hold_round_each_height_and_keep_order():
    heights = np.linspace(-500, 9500, 20001, dtype=np.float32)
    eased = sa.soft_benches(heights)
    assert np.all(np.diff(eased) >= 0)
    for h in (150.0, 400.0, 900.0, 1600.0, 5200.0):
        assert sa.soft_benches(np.array([h]))[0] == pytest.approx(h, abs=1e-3)
        # Close round a ramp height the colour hardly moves.
        near = sa.soft_benches(np.array([h - 10.0, h + 10.0], dtype=np.float32))
        assert near[1] - near[0] < 10.0
    assert np.array_equal(eased[heights <= 0], heights[heights <= 0])


def test_the_sun_is_in_the_north_west():
    flat = sa.light(np.zeros(1), np.zeros(1))[0]
    assert abs(flat) < 1e-6
    # Ground rising to the east and to the south faces the north-west.
    facing = sa.light(np.array([0.05]), np.array([0.05]))[0]
    away = sa.light(np.array([-0.05]), np.array([-0.05]))[0]
    assert facing > 0.1 and away < -0.1


def test_the_look_is_offered_and_graded():
    assert "shaded_atlas" in map_appearance.MAP_STYLES
    ids = [row["id"] for row in map_appearance.style_options()]
    assert "shaded_atlas" in ids
    land, sea = map_appearance.ramp_stops("shaded_atlas")
    assert len(land) == 10 and len(sea) == 8


def test_tiles_meet_without_a_seam():
    """Two neighbouring tiles' light, worked apart, is the light of both
    worked together, to the bit."""
    z = _terrain()
    coefficients, packed = sa.window_pack(z, z, 8.0)
    scale = 8.0
    cols = 40.0 + (np.arange(128) + 0.5) / scale
    rows = 80.0 + (np.arange(64) + 0.5) / scale
    both = sa.pixel_light(coefficients, packed, rows, cols, scale, 8.0)
    left = sa.pixel_light(coefficients, packed, rows, cols[:64], scale, 8.0)
    right = sa.pixel_light(coefficients, packed, rows, cols[64:], scale, 8.0)
    assert np.array_equal(np.hstack([left, right]), both)


def test_voronoi_ridge_cells_removed_and_crests_stay_sharp():
    """Voronoi ridge_cells is gone; alpine peaks keep crisp detail while the
    flat high plateau stays untouched."""
    assert not hasattr(sa, "ridge_cells")
    z = _terrain()
    coefficients, packed = sa.window_pack(z, z, 2.2)
    bare_packed = packed.copy()
    bare_packed[..., 0] = 0.0
    scale = 6.0
    peak_rows = 115.0 + (np.arange(180) + 0.5) / scale
    peak_cols = 155.0 + (np.arange(180) + 0.5) / scale
    sharp = sa.pixel_light(coefficients, packed, peak_rows, peak_cols, scale, 2.2)
    bare = sa.pixel_light(coefficients, bare_packed, peak_rows, peak_cols, scale, 2.2)
    gy_s, gx_s = np.gradient(sharp)
    gy_b, gx_b = np.gradient(bare)
    assert np.hypot(gx_s, gy_s).mean() > 1.8 * np.hypot(gx_b, gy_b).mean()
    plat_rows = 72.0 + (np.arange(156) + 0.5) / scale
    plat_cols = 242.0 + (np.arange(216) + 0.5) / scale
    plat_sharp = sa.pixel_light(coefficients, packed, plat_rows, plat_cols, scale, 2.2)
    plat_bare = sa.pixel_light(coefficients, bare_packed, plat_rows, plat_cols, scale, 2.2)
    assert np.abs(plat_sharp - plat_bare).max() == 0.0
