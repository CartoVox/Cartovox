"""Order preservation and genuine annual repetition of the coupled lake model."""
import numpy as np
import pytest

from world.sphere import Grid
from world.depression_storage import StorageGeometry
from world.coupled_lake_storage import advance_coupled_storage
from world.lake_storage import spin_up_storage
from tests.test_lake_losses import flat, bowls


@pytest.mark.parametrize('seed', range(180))
def test_more_initial_water_cannot_produce_less_water_under_identical_forcing(seed):
    rng = np.random.default_rng(seed + 9200)
    grid = Grid(13, 7, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = (rng.uniform(0, 9, (7, 13)) if seed % 2
         else rng.integers(0, 9, (7, 13)).astype(float))
    land = rng.random(z.shape) > .12
    z[~land] = -1.
    g = StorageGeometry(grid, z, land)
    lower = g.fill(np.where(land, rng.random(z.shape) * 4., 0.)).depth_m
    upper = g.fill(
        np.where(land, rng.random(z.shape) * 8., 0.), initial_depth_m=lower
    ).depth_m
    assert np.all(upper >= lower - 1e-10)
    forcing = dict(
        runoff_m3=np.where(land, rng.random(z.shape) * 10., 0.),
        rain_m=rng.random(z.shape) * 3.,
        evaporation_m=rng.random(z.shape) * 8.,
        seepage_m=rng.random(z.shape),
    )
    a = advance_coupled_storage(g, lower, **forcing)
    b = advance_coupled_storage(g, upper, **forcing)
    assert np.all(b.depth_m >= a.depth_m - 1e-9), float((b.depth_m - a.depth_m).min())
    assert a.relative_closure < 1e-10 and b.relative_closure < 1e-10


def test_empty_start_can_fill_for_many_years_before_reaching_a_true_periodic_outlet():
    g = bowls()
    source = np.zeros(g.land.shape)
    source[2, 5] = .4
    forcing = dict(runoff_m3=source, rain_m=0., evaporation_m=0., seepage_m=0.)
    bounded = spin_up_storage(
        g, [forcing], max_cycles=40, advance_step=advance_coupled_storage
    )
    assert not bounded.converged and bounded.cycles == 40
    assert bounded.steps[-1].final_storage_m3 == pytest.approx(16.)
    settled = spin_up_storage(
        g, [forcing], max_cycles=220, advance_step=advance_coupled_storage
    )
    assert settled.converged
    assert settled.steps[-1].final_storage_m3 == pytest.approx(76.)
    assert settled.steps[-1].ocean_m3 == pytest.approx(.4)
    continued = spin_up_storage(
        g, [forcing], initial_depth_m=settled.depth_m, max_cycles=10,
        tolerance_m=0., advance_step=advance_coupled_storage,
    )
    assert continued.converged and continued.maximum_cycle_change_m == 0.


def test_periodic_seasonal_drying_does_not_require_permanent_water():
    g = flat()
    forcings = [
        dict(runoff_m3=2., rain_m=2., evaporation_m=0., seepage_m=0.),
        dict(runoff_m3=0., rain_m=0., evaporation_m=2., seepage_m=0.),
    ]
    r = spin_up_storage(
        g, forcings, max_cycles=4, advance_step=advance_coupled_storage
    )
    assert r.converged and r.cycles == 1
    assert r.steps[0].final_storage_m3 == pytest.approx(36.)
    assert r.steps[1].final_storage_m3 == 0. and not r.depth_m.any()
    assert max(s.relative_closure for s in r.steps) < 1e-15
