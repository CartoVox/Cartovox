"""Native forcing units, orbital durations and strict missing-data boundaries."""
import numpy as np
import pytest

from world.depression_storage import StorageGeometry
from world.lake_forcing import prepare_storage_cycle
from world.lake_storage import advance_storage
from world.sphere import Grid


def inputs():
    grid = Grid(6, 3, 100.); grid.cell_area_km2[:] = 1e-6
    geometry = StorageGeometry(grid, np.zeros((3, 6)), np.ones((3, 6), bool))
    return geometry, dict(season_names=('short', 'long'), season_weights=[.25, .75],
        runoff_seasonal_mm=np.full((2, 3, 6), 200.),
        precipitation_rate_mm_year=np.array([np.full((3, 6), 400.), np.full((3, 6), 800.)]),
        temperature_c=np.array([np.full((3, 6), -10.), np.full((3, 6), 10.)]),
        lake_evaporation_scale=1., lake_seepage_mm_year=100.)


def test_seasonal_runoff_is_not_weighted_twice_and_rain_rate_is_weighted_once():
    geometry, kwargs = inputs()
    cycle = prepare_storage_cycle(geometry, **kwargs)
    short, long = cycle.steps
    np.testing.assert_allclose(short['runoff_m3'], .2)
    np.testing.assert_allclose(long['runoff_m3'], .2)
    np.testing.assert_allclose(short['rain_m'], .1)
    np.testing.assert_allclose(long['rain_m'], .6)
    # max(220,520+32*max(T,0)), not a cold-season negative evaporation.
    np.testing.assert_allclose(short['evaporation_m'], .13)
    np.testing.assert_allclose(long['evaporation_m'], .63)
    seepage = .1*(.55+.9*(1.-700./850.))
    np.testing.assert_allclose(short['seepage_m'], seepage*.25)
    np.testing.assert_allclose(long['seepage_m'], seepage*.75)
    assert cycle.season_names == ('short', 'long') and cycle.season_weights == (.25, .75)


def test_subdividing_a_season_preserves_every_integrated_input():
    geometry, kwargs = inputs()
    coarse = prepare_storage_cycle(geometry, **kwargs)
    fine = prepare_storage_cycle(geometry, **kwargs, steps_per_season=7)
    for season in range(2):
        for key in coarse.steps[season]:
            actual = sum(step[key] for step in fine.steps[season*7:(season+1)*7])
            np.testing.assert_allclose(actual, coarse.steps[season][key], rtol=1e-14)


def test_forcing_snapshot_and_step_water_budget_are_independent_of_caller_edits():
    geometry, kwargs = inputs()
    cycle = prepare_storage_cycle(geometry, **kwargs)
    kwargs['runoff_seasonal_mm'][:] = 999
    kwargs['precipitation_rate_mm_year'][:] = 999
    kwargs['temperature_c'][:] = 999
    result = advance_storage(geometry, 2., **cycle.steps[0])
    assert result.runoff_m3 == 0.
    assert result.direct_rain_m3 == pytest.approx(1.8)
    assert result.evaporation_m3 == pytest.approx(2.34)
    assert result.relative_closure < 1e-14
    with pytest.raises(TypeError):
        cycle.steps[0]['rain_m'] = np.zeros((3, 6))
    with pytest.raises(ValueError):
        cycle.steps[0]['rain_m'][0, 0] = 0.


@pytest.mark.parametrize('field,value', [
    ('season_names', ('winter', 'winter')), ('season_names', ('', 'summer')),
    ('season_weights', [1., 1.]), ('season_weights', [0., 1.]),
    ('season_weights', [float('nan'), .5]), ('season_weights', [.5]),
    ('steps_per_season', True), ('steps_per_season', 0), ('steps_per_season', 1.5),
    ('lake_evaporation_scale', -1.), ('lake_seepage_mm_year', float('inf')),
    ('runoff_seasonal_mm', np.zeros((2, 2, 3))),
    ('precipitation_rate_mm_year', np.full((2, 3, 6), float('nan'))),
    ('temperature_c', np.full((2, 3, 6), float('inf'))),
    ('runoff_seasonal_mm', np.full((2, 3, 6), -1.)),
])
def test_invalid_or_downsampled_forcing_cannot_be_silently_reinterpreted(field, value):
    geometry, kwargs = inputs(); kwargs[field] = value
    with pytest.raises(ValueError):
        prepare_storage_cycle(geometry, **kwargs)


def test_ocean_runoff_is_an_error_instead_of_an_unreported_external_source():
    geometry, kwargs = inputs()
    grid = Grid(6, 3, 100.); land = geometry.land.copy(); land[:, 0] = False
    coastal = StorageGeometry(grid, np.zeros((3, 6)), land)
    with pytest.raises(ValueError, match='zero on ocean'):
        prepare_storage_cycle(coastal, **kwargs)
