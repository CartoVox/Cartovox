"""Smoothing and moisture mixing reach as far east-west as north-south in km (GR3).

On the lat/lon grid a cell is cos(latitude) as wide as it is tall, so a
stencil that treats neighbours alike by index used to reach cos(latitude) as
far east-west on the ground: polar fields streaked along the rows
(docs/design/geodesic-grid.md).
"""
import numpy as np
import pytest

from world.moisture_transport import exchange_mix, weighted_exchange
from world.sphere import Grid, zonal_spread

GRID = Grid(720, 360, 6371.0)


def _aspect(out, row, col):
    """East-west over north-south spread of a point, in km."""
    g = GRID
    x = (np.arange(g.w) - col + g.w // 2) % g.w - g.w // 2
    east = np.sqrt((out[row] * x * x).sum() / out[row].sum()) * g.dlon_km[row, 0]
    y = np.arange(g.h) - row
    north = np.sqrt((out[:, col] * y * y).sum() / out[:, col].sum()) * g.dlat_km
    return east / north


OPERATORS = {
    "smooth": lambda f: GRID.smooth(f, 32, 0.5),
    "smooth_km": lambda f: GRID.smooth_km(f, 300.0),
    "exchange_mix": lambda f: exchange_mix(GRID, f, 1 - (1 - .4) ** 3, (1, 1, 1)),
    "eddy mixing": lambda f: weighted_exchange(GRID, .45, (8, 4, 2, 1), np.ones(GRID.lat2d.shape))(f),
}


@pytest.mark.parametrize("name", OPERATORS)
@pytest.mark.parametrize("lat", [0, 45, 70, 85])
def test_a_point_spreads_as_far_east_west_as_north_south(name, lat):
    row = int(round((90 - lat) * 2 - 0.5))
    field = np.zeros(GRID.lat2d.shape)
    field[row, 360] = 1.0
    # Before GR3 these were cos(latitude): 0.71, 0.34 and 0.09 at 45, 70, 85.
    assert _aspect(OPERATORS[name](field), row, 360) == pytest.approx(1.0, abs=0.06)


def test_the_row_spread_is_positive_keeps_each_rows_mean_and_wraps():
    rng = np.random.default_rng(4)
    field = rng.random((6, 40))
    field[2] = 0.0
    field[2, 0] = 5.0
    variance = np.array([0.0, 0.5, 3.0, 9.0, 1e9, 2.0])
    out = zonal_spread(field, variance)
    assert out.min() >= 0.0
    np.testing.assert_allclose(out.mean(axis=1), field.mean(axis=1), rtol=1e-13)
    np.testing.assert_array_equal(out[0], field[0])
    # The cap: a spread past the row's own length leaves the row at its mean.
    np.testing.assert_allclose(out[4], field[4].mean(), rtol=1e-12)
    # Across the seam as anywhere else.
    assert out[2, -1] == pytest.approx(out[2, 1], rel=1e-12) and out[2, 1] < out[2, 0]
    # A row holding a non-finite value is left alone.
    field[5, 7] = np.nan
    kept = zonal_spread(field, variance)
    np.testing.assert_array_equal(kept[5], field[5])


def test_the_processor_and_accelerated_smooths_share_the_row_spread(monkeypatch):
    from world import gpu_acceleration as gpu
    monkeypatch.setenv(gpu.ENV, "metal")
    monkeypatch.setattr(gpu, "MIN_CELLS", 1)
    monkeypatch.setattr(gpu, "_load", lambda: object())
    gpu._decisions.clear()
    grid = Grid(64, 32, 6100.0)
    field = np.random.default_rng(9).normal(size=(32, 64))
    # A device that returns the stencil exactly qualifies (where it is faster)
    # and gives the processor's whole smooth.
    monkeypatch.setattr(gpu, "raw_smooth", lambda f, p, w: grid._stencil_cpu(f, p, w))
    np.testing.assert_allclose(grid.smooth(field, 3, 0.5), grid._smooth_cpu(field, 3, 0.5),
                               rtol=1e-12, atol=1e-12)
    gpu._decisions.clear()
