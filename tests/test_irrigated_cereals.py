"""Cereal habitat availability shares the calendar's existing reliable-water policy."""
import json

import numpy as np
import pytest

from world import species_ranges as sr
from world.decision_maps import IRRIGATION_AVAILABILITY_MM_YEAR, irrigated_cells
from tests.test_habitat_geometry import fields


@pytest.mark.parametrize('crop', ['wheat', 'barley'])
@pytest.mark.parametrize('rain', [0., 100., 600., 900., 2500.])
def test_irrigation_supports_dry_cereals_without_erasing_excess_rain(crop, rain):
    f = fields()
    f['precip_annual'][:] = rain
    f['is_river'][8, 0] = True
    f['discharge_min_m3s'][8, 0] = 10.
    h = sr.Habitat(f)
    row = sr.species_by_id(crop)
    rain_only = {k: v for k, v in row.items() if k not in ('water', 'id')}
    actual = h.suitability(row)
    expected_fields = {**f, 'precip_annual': np.where(h.water == 1,
        np.maximum(f['precip_annual'], IRRIGATION_AVAILABILITY_MM_YEAR), f['precip_annual'])}
    expected = sr.Habitat(expected_fields).suitability(rain_only)
    np.testing.assert_array_equal(actual, expected)
    before = h.suitability(rain_only)
    np.testing.assert_array_equal(actual[h.water != 1], before[h.water != 1])
    if rain >= 600:
        np.testing.assert_array_equal(actual, before)
    else:
        assert actual[8, 0] > before[8, 0]
    if rain == 2500:
        assert actual[8, 0] == 0


@pytest.mark.parametrize('source,eligible', [
    ('perennial', True), ('seasonal', False), ('under10', False),
    ('freshlake', True), ('saltlake', False), ('legacyriver', False),
    ('legacyfreshlake', True), ('groundwater', False), ('none', False),
])
def test_cereal_irrigation_does_not_expand_source_policy(source, eligible):
    from world.decision_maps import PERENNIAL_CHANNEL, SALINE_LAKE_REGIMES
    f = fields()
    f['precip_annual'][:] = 0
    f['channel_regime_id'] = np.full(f['land'].shape, PERENNIAL_CHANNEL, np.int8)
    f['lake_regime_id'] = np.zeros(f['land'].shape, np.int8)
    cell = (8, 0)
    if source in ('perennial', 'seasonal', 'under10', 'legacyriver'):
        f['is_river'][cell] = True
        f['discharge_min_m3s'][cell] = 9.99 if source == 'under10' else 10.
        if source == 'seasonal':
            f['channel_regime_id'][cell] = PERENNIAL_CHANNEL + 1
    if source in ('freshlake', 'saltlake', 'legacyfreshlake'):
        f['lake'][cell] = True
        if source == 'saltlake':
            f['lake_regime_id'][cell] = next(iter(SALINE_LAKE_REGIMES))
    if source.startswith('legacy'):
        for name in ('discharge_min_m3s', 'channel_regime_id', 'lake_regime_id'):
            f.pop(name)
    if source == 'groundwater':
        f['groundwater_storage_mm'] = np.full(f['land'].shape, 1e6)
        f['water_table_depth_m'] = np.zeros(f['land'].shape)
    h = sr.Habitat(f)
    np.testing.assert_array_equal(h.water == 1, irrigated_cells(f, radius_km=h.radius_km))
    for crop in ('wheat', 'barley'):
        assert bool(h.suitability(sr.species_by_id(crop))[cell] > 0) == eligible


@pytest.mark.parametrize('radius', [1000., 4000.])
def test_full_reach_and_longitude_seam_use_configured_sphere(radius):
    f = fields((180, 360))
    f['precip_annual'][:] = 0
    f['is_river'][89, 0] = True
    f['discharge_min_m3s'][89, 0] = 10.
    h = sr.Habitat(f, radius_km=radius)
    fit = h.suitability(sr.species_by_id('wheat'))
    assert h.water[89, 359] == (1. if radius == 1000 else .4)
    assert bool(fit[89, 359] > 0) == (radius == 1000)
    np.testing.assert_array_equal(fit > 0, irrigated_cells(f, radius_km=radius))
    rolled = {k: np.roll(v, 73, axis=1) for k, v in f.items()}
    np.testing.assert_array_equal(sr.Habitat(rolled, radius_km=radius).suitability(
        sr.species_by_id('wheat')), np.roll(fit, 73, axis=1))


def test_saved_map_picker_hover_and_market_samples_share_cereal_envelope(tmp_path):
    from world import goods
    from world.dynamic_map_fields import _resampled_fields
    f = fields()
    f['precip_annual'][:] = 0
    f['is_river'][8, 0] = True
    f['discharge_min_m3s'][8, 0] = 10.
    np.savez(tmp_path / 'world_data.npz', **f)
    (tmp_path / 'world_config.json').write_text(json.dumps({'radius_km': 6100.}))
    for crop in ('wheat', 'barley'):
        h = sr.Habitat(f)
        expected = h.suitability(sr.species_by_id(crop))
        with np.load(tmp_path / 'world_data.npz') as data:
            rendered = _resampled_fields(data, 'species_ranges', 1, str(tmp_path),
                'suitability', species_key=crop)
        np.testing.assert_array_equal(rendered['species_suitability'], expected)
        shares = h.shares(expected)
        # The picker also names the realms a species is native to (9188f256);
        # this folder has no realm table, so none are named.
        assert sr.world_summary(str(tmp_path))[crop] == {
            **{k: round(v, 4) for k, v in shares.items()}, 'native_realms': None}
        reading = sr.envelope_reading(str(tmp_path), 5., -175., crop)
        assert f'{expected[8, 0]:.2f} habitat suitability' in reading['species']['line']
        sampled = goods._sample(str(tmp_path / 'world_data.npz'), (1,), ((8, 0),), frozenset(), 6100.)
        assert sampled[(8, 0)]['species'][crop] == float(expected[8, 0])
        option = next(r for r in sr.species_parameter(str(tmp_path))['options'] if r['key'] == crop)
        assert any('35 km' in text for text in option['habits'])
