"""Ground readers must use the climate archive's orbit and phase-dependent sun."""
import hashlib
import json

import numpy as np
import pytest

from world.config import PlanetConfig
from world.orbit import (annual_mean_stellar_flux, climate_irradiance_wm2, fixed_orbital_state,
                         stellar_flux_wm2)
from world.ground_forcing import saved_ground_forcing
from world import desert_ground as dg
from world.biomes import BIOME_INDEX
from world.cell_inspector import inspect_world_cell
from world.cell_scope import cell_scope


def geometry(tilt=60, eccentricity=.2, precession=30, distance=1.5, mean=900):
    return {'orbital_obliquity_deg': np.array([tilt]),
            'orbital_eccentricity': np.array([eccentricity]),
            'orbital_precession_deg': np.array([precession]),
            'orbital_distance_au': np.array([distance]),
            'annual_mean_stellar_flux_wm2': np.array([mean])}


def test_reconstructing_phase_flux_matches_the_existing_climate_orbit():
    cfg = PlanetConfig(axial_tilt_deg=60, orbital_eccentricity=.2,
        longitude_of_periapsis_deg=120, orbital_distance_au=1.5, star_luminosity_solar=2,
        stellar_irradiance_wm2=1500)
    orbit = fixed_orbital_state(cfg)
    fields = geometry(mean=annual_mean_stellar_flux(orbit))
    forcing = saved_ground_forcing(PlanetConfig(), fields)
    phases = np.arange(48) / 48
    np.testing.assert_allclose(forcing.flux(phases), stellar_flux_wm2(orbit, phases), rtol=2e-15)
    assert set(forcing.evidence()['sources'].values()) == {
        'saved climate archive', 'saved climate annual mean, reconstructed by orbital phase'}


def test_time_weighted_flux_preserves_saved_annual_mean():
    forcing = saved_ground_forcing(PlanetConfig(), geometry())
    phases = np.arange(100000) / 100000
    radius = forcing.orbit.semi_major_axis_au * (1 - forcing.orbit.eccentricity**2) / (
        1 + forcing.orbit.eccentricity * np.cos(2 * np.pi * phases - np.deg2rad(30)))
    # Kepler residence time for equally spaced true anomalies is proportional to r².
    mean = np.average(forcing.flux(phases), weights=radius**2)
    assert mean == pytest.approx(900, abs=1e-10)


def test_archive_geometry_and_flux_win_over_stale_sidecar_and_config():
    stale = {'obliquity_deg': 10, 'eccentricity': 0, 'semi_major_axis_au': 2,
             'solar_constant_wm2': 500, 'star_luminosity_solar': 20}
    a = saved_ground_forcing(PlanetConfig(), geometry(), stale)
    b = saved_ground_forcing(PlanetConfig(stellar_irradiance_wm2=5000, axial_tilt_deg=5), geometry())
    np.testing.assert_array_equal(a.flux(np.arange(12) / 12), b.flux(np.arange(12) / 12))
    assert a.orbit.obliquity_deg == b.orbit.obliquity_deg == 60


def test_legacy_fallback_keeps_report_or_uses_normalized_star_settings():
    cfg = PlanetConfig(stellar_irradiance_wm2=1500, star_luminosity_solar=2, orbital_distance_au=2)
    # The config's irradiance is on Earth's scale; the forcing is in the
    # climate's own units (world/orbit.py climate_irradiance_wm2).
    assert saved_ground_forcing(cfg, {}).flux(.5) == pytest.approx(climate_irradiance_wm2(1500) * 2 / 4)
    legacy = saved_ground_forcing(cfg, {}, {'solar_constant_wm2': 1000, 'semi_major_axis_au': 1})
    assert legacy.flux(.5) == 2000
    assert 'legacy forcing report' in legacy.evidence()['sources']['stellar_flux']


@pytest.mark.parametrize('field,value', [
    ('orbital_obliquity_deg', [float('nan')]), ('orbital_eccentricity', [-.1]),
    ('orbital_eccentricity', [.99]), ('orbital_distance_au', [0]),
    ('annual_mean_stellar_flux_wm2', [-1]), ('orbital_precession_deg', [1, 2]),
])
def test_invalid_present_fields_are_rejected(field, value):
    fields = geometry()
    fields[field] = np.array(value)
    with pytest.raises(ValueError, match='Invalid saved ground forcing'):
        saved_ground_forcing(PlanetConfig(), fields)


def test_vector_flux_matches_separate_point_runs():
    materials = [dg.REFERENCE, dg.REFERENCE]
    results = dg.ground_day_night(materials, 20, 30, declination_deg=24,
        stellar_flux_wm2=np.array([500., 1800.]))
    for i, flux in enumerate((500., 1800.)):
        separate = dg.ground_day_night([dg.REFERENCE], 20, 30, declination_deg=24,
            stellar_flux_wm2=flux)
        # A batch shares the strictest stable time step, so allow discretization drift.
        assert results['max_c'][i] == pytest.approx(separate['max_c'][0], abs=.1)
        assert results['min_c'][i] == pytest.approx(separate['min_c'][0], abs=.1)
    assert results['max_c'][1] > results['max_c'][0]


def build_world(tmp_path):
    shape = (8, 16)
    fields = {**geometry(), 'land': np.ones(shape, bool),
        'elevation': np.full(shape, 300.), 'biome_id': np.full(shape, BIOME_INDEX['hot_desert']),
        'ground_surface': np.full(shape, dg.MATERIAL_INDEX['basalt']),
        'temp_warmest': np.full(shape, 32.), 'temp_coldest': np.full(shape, 5.),
        'temp_annual': np.full(shape, 20.), 'aridity': np.full(shape, .1)}
    np.savez_compressed(tmp_path / 'world_data.npz', **fields)
    (tmp_path / 'world_config.json').write_text(json.dumps({'axial_tilt_deg': 5, 'stellar_irradiance_wm2': 4000}))
    (tmp_path / 'orbital_forcing.json').write_text(json.dumps({'orbital_state': {
        'obliquity_deg': 10, 'solar_constant_wm2': 500}}))
    return fields


def test_inspector_scoped_inspector_and_journey_use_same_snapshot(tmp_path):
    fields = build_world(tmp_path)
    original = hashlib.sha256((tmp_path / 'world_data.npz').read_bytes()).hexdigest()
    cell = inspect_world_cell(str(tmp_path), 11.25, 11.25)
    ground = cell['climate']['ground']
    assert ground is not None
    assert ground['forcing']['reading_version'] == 3
    assert ground['forcing']['obliquity_deg'] == 60
    forcing = saved_ground_forcing(PlanetConfig(), fields)
    assert ground['summer']['stellar_flux_wm2'] == forcing.flux(.5)
    with cell_scope(str(tmp_path)) as scope:
        scoped = inspect_world_cell(str(tmp_path), 11.25, 11.25, scope=scope)
    assert scoped['climate']['ground'] == ground
    timeline = [{'lat': 11.25, 'lon': 11.25, 'at_sea': False,
                 'day_of_year': 180, 'temperature_c': 32}]
    result = dg.annotate_journey(str(tmp_path), timeline, lambda day: .5)
    assert result['ground_forcing'] == ground['forcing']
    assert timeline[0]['ground_stellar_flux_wm2'] == ground['summer']['stellar_flux_wm2']
    assert timeline[0]['ground_midday_c'] == pytest.approx(ground['summer']['midday_c'], abs=1)
    assert hashlib.sha256((tmp_path / 'world_data.npz').read_bytes()).hexdigest() == original


def test_complete_archive_does_not_depend_on_damaged_legacy_star_properties():
    forcing = saved_ground_forcing(PlanetConfig(), geometry(), {
        'solar_constant_wm2': 'broken', 'star_luminosity_solar': 'broken'})
    assert float(forcing.flux(.5)) > 0


def test_dossier_ground_text_uses_the_inspector_reading(tmp_path):
    from types import SimpleNamespace
    from world.gazetteer import _climate_sections
    build_world(tmp_path)
    cell = inspect_world_cell(str(tmp_path), 11.25, 11.25)
    sections = _climate_sections(SimpleNamespace(still_sun=False), cell, 11.25, 11.25)
    facts = [fact for section in sections for fact in section.get('facts', [])]
    fact = next(fact for fact in facts if fact['label'] == 'Ground underfoot')
    expected = f"{cell['climate']['ground']['summer']['midday_c']:.0f} °C at midday"
    assert expected in fact['value']


def test_damaged_sidecar_root_does_not_replace_archived_journey_forcing(tmp_path):
    build_world(tmp_path)
    (tmp_path / 'orbital_forcing.json').write_text('[]')
    timeline = [{'lat':11.25,'lon':11.25,'at_sea':False,'day_of_year':180,'temperature_c':32}]
    assert dg.annotate_journey(str(tmp_path),timeline,lambda day:.5)['ground_forcing']['obliquity_deg'] == 60
