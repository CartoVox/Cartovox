"""Explicit time-step sources/losses, storage closure and convergence limits."""
import numpy as np
import pytest

from world.sphere import Grid
from world.depression_storage import StorageGeometry
from world.lake_storage import advance_storage, spin_up_storage


def closed_flat():
    grid = Grid(6, 3, 100.); grid.cell_area_km2[:] = 1e-6
    return StorageGeometry(grid, np.zeros((3, 6)), np.ones((3, 6), bool))


def test_direct_water_rain_replaces_land_runoff_instead_of_counting_it_twice():
    geometry = closed_flat()
    result = advance_storage(geometry, 2., runoff_m3=100., rain_m=1.,
                             evaporation_m=.25, seepage_m=.25)
    np.testing.assert_allclose(result.depth_m, 2.5)
    assert result.runoff_m3 == 0. and result.direct_rain_m3 == 18.
    assert result.evaporation_m3 == result.seepage_m3 == 4.5
    assert result.initial_storage_m3 == 36. and result.final_storage_m3 == 45.
    assert result.relative_closure == 0.


def test_losses_are_capped_by_water_and_dry_ground_starts_with_runoff():
    geometry = closed_flat()
    result = advance_storage(geometry, 0., runoff_m3=2., rain_m=100.,
                             evaporation_m=1.5, seepage_m=100.)
    assert result.runoff_m3 == 36. and result.direct_rain_m3 == 0.
    assert result.evaporation_m3 == pytest.approx(36.*1.5/101.5)
    assert result.seepage_m3 == pytest.approx(36.*100./101.5)
    assert result.final_storage_m3 == 0. and result.relative_closure < 1e-14
    np.testing.assert_array_equal(result.depth_before_losses_m, 2.)
    assert not result.depth_m.any()


def test_a_balanced_budget_does_not_imply_convergence_on_a_closed_planet():
    geometry = closed_flat()
    forcing = dict(runoff_m3=1., rain_m=1., evaporation_m=0., seepage_m=0.)
    result = spin_up_storage(geometry, [forcing], max_cycles=5, tolerance_m=1e-10)
    assert not result.converged and result.cycles == 5
    assert result.maximum_cycle_change_m == pytest.approx(1.)
    np.testing.assert_allclose(result.depth_m, 5.)
    assert result.steps[-1].relative_closure == 0.


def test_periodic_seasonal_water_can_converge_without_being_permanent():
    geometry = closed_flat()
    forcings = [dict(runoff_m3=2., rain_m=2., evaporation_m=0., seepage_m=0.),
                dict(runoff_m3=0., rain_m=0., evaporation_m=2., seepage_m=0.)]
    result = spin_up_storage(geometry, forcings, max_cycles=5, tolerance_m=1e-10)
    assert result.converged
    assert result.steps[0].final_storage_m3 == 36.
    assert result.steps[1].final_storage_m3 == 0.
    assert not result.depth_m.any()


@pytest.mark.parametrize('annual_growth_m', [.005, .000001])
def test_small_persistent_accumulation_is_not_a_periodic_lake(annual_growth_m):
    geometry = closed_flat()
    forcing = dict(runoff_m3=annual_growth_m, rain_m=annual_growth_m,
                   evaporation_m=0., seepage_m=0.)
    result = spin_up_storage(geometry, [forcing], max_cycles=10, tolerance_m=.01)
    assert not result.converged and result.cycles == 10
    np.testing.assert_allclose(result.depth_m, annual_growth_m*10)
    assert result.maximum_cycle_change_m == pytest.approx(annual_growth_m)
    assert result.periodic_tolerance_m < annual_growth_m


def test_requested_tolerance_cannot_loosen_numerical_periodicity():
    geometry = closed_flat()
    forcing = dict(runoff_m3=.5, rain_m=.5, evaporation_m=0., seepage_m=0.)
    result = spin_up_storage(geometry, [forcing], max_cycles=5, tolerance_m=100.)
    assert not result.converged
    assert result.periodic_tolerance_m <= 64*np.finfo(float).eps*2.5


def test_exact_repeat_can_be_required_and_boolean_cycle_bound_is_rejected():
    geometry = closed_flat()
    forcing = dict(runoff_m3=0., rain_m=0., evaporation_m=0., seepage_m=0.)
    result = spin_up_storage(geometry, [forcing], tolerance_m=0.)
    assert result.converged and result.periodic_tolerance_m == 0.
    with pytest.raises(ValueError):
        spin_up_storage(geometry, [forcing], max_cycles=True)


def test_heterogeneous_evaporation_cannot_create_a_false_nonempty_fixed_point():
    geometry = closed_flat()
    evaporation = np.zeros(geometry.land.shape); evaporation[:, :3] = 100.
    forcing = dict(runoff_m3=.4, rain_m=.4, evaporation_m=evaporation, seepage_m=0.)
    # Half the connected area can evaporate the entire pool during the step.
    # Per-cell capping followed by re-levelling previously manufactured a
    # 0.4 m fixed point, although there is enough demand to empty all its water.
    result = spin_up_storage(geometry, [forcing], max_cycles=80, tolerance_m=.01)
    assert result.converged and result.cycles == 1
    np.testing.assert_array_equal(result.depth_m, 0.)
    assert result.steps[0].evaporation_m3 == pytest.approx(.4*18.)
    assert result.maximum_cycle_change_m <= result.periodic_tolerance_m


@pytest.mark.parametrize('seed', range(10))
def test_multiple_forcing_cycles_keep_independently_measured_budget(seed):
    grid = Grid(13, 7, 100.); rng = np.random.default_rng(seed)
    z = rng.integers(0, 8, (7, 13)).astype(float); land = rng.random(z.shape) > .12; z[~land] = -1
    geometry = StorageGeometry(grid, z, land)
    area = grid.cell_area_km2*1e6
    forcings = [dict(runoff_m3=np.where(land, rng.random(z.shape)*area, 0.),
                    rain_m=rng.random(z.shape), evaporation_m=rng.random(z.shape),
                    seepage_m=.02) for _ in range(4)]
    result = spin_up_storage(geometry, forcings, max_cycles=5)
    for step in result.steps:
        measured = float((step.depth_m*area).sum())
        balance = step.initial_storage_m3+step.runoff_m3+step.direct_rain_m3-step.evaporation_m3-step.seepage_m3-step.ocean_m3
        assert measured == pytest.approx(balance, rel=1e-10, abs=.01)
        assert step.relative_closure < 1e-10
