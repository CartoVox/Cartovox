"""Annual shallow source agreement, delivered aquifer facts and corrupt evidence."""
from dataclasses import replace
import io
import json
import pickle
from types import SimpleNamespace

import numpy as np
import pytest

from world.aquifers import build_aquifers
from world.config import CONFIG
from world.groundwater_validation import BASEFLOW, GROUP, RECHARGE, VERSION, saved_check
from world.hydrology import Hydrology
from world.sphere import Grid


def production(permeability=.4):
    grid = Grid(12, 6, 100.)
    land = np.ones((6, 12), bool)
    land[:, 0] = False
    cfg = replace(CONFIG, groundwater_recession_per_year=.01,
                  vegetation_interception_max=0., runoff_infiltration_scale=1.,
                  groundwater_baseflow_fraction=.5)
    # A wet, cool year: rain far over its demand, on thawed ground.
    hyd = Hydrology(grid, cfg, np.where(land, 100., -100.), land,
                    np.full(land.shape, 3000.), np.full(land.shape, 5.))
    hyd._substrate_permeability = lambda: np.where(land, permeability, 0.)
    hyd._seasonal_runoff()
    return grid, land, hyd


def saved_fixture(root):
    grid, land, hyd = production()
    q = np.where(land, 20.123456789, 0.)
    survey = build_aquifers(grid, hyd.elev, land,
                           permeability=np.where(land, .6, 0.),
                           storage_mm=np.where(land, 400., 0.),
                           recharge_mm=q, recharge_field=RECHARGE, minimum_km2=1.)
    fields = {'land': land, VERSION: np.array(1, np.int16),
              'groundwater_model_version': np.array(2, np.int16),
              RECHARGE: q.astype(np.float32), BASEFLOW: q.astype(np.float32),
              'runoff_annual_mm': (q * 3).astype(np.float32),
              'aquifer_id': survey.pop('aquifer_map').astype(np.int16),
              'aquifer_thickness_m': survey.pop('saturated_thickness_m').astype(np.float32)}
    survey.pop('depth_to_water_m'); survey.pop('productivity_field')
    assert survey['aquifer_count'] > 0
    (root / 'aquifers.json').write_text(json.dumps(survey))
    (root / 'world_config.json').write_text(json.dumps({'width': grid.w, 'height': grid.h, 'radius_km': grid.radius_km}))
    (root / 'hydrology_graph.json').write_text(json.dumps({'groundwater': {
        'model_version': 2, 'flux': {'schema_version': 1, 'recharge_field': RECHARGE, 'baseflow_field': BASEFLOW}}}))
    return fields, survey


def test_actual_annual_recharge_is_infiltration_not_quarter_runoff():
    _, land, hyd = production()
    # The soil's drainage (its surplus less what ran off unsoaked) times the
    # recharge share: .5 baseflow fraction on ground at least .3 infiltrable.
    soil = hyd.soil_water
    drained = soil.annual_surplus_mm - soil.on_grid(soil.quick_mm.sum(axis=0))
    assert drained[land].min() > 1000.
    for name in (RECHARGE, BASEFLOW):
        np.testing.assert_allclose(getattr(hyd, name)[land], .5 * drained[land], rtol=1e-6)
        assert not getattr(hyd, name)[~land].any()
    # The rivers carry the whole surplus: the groundwater returns what it took.
    np.testing.assert_allclose(hyd.runoff_annual_mm[land], soil.annual_surplus_mm[land], rtol=1e-6)
    assert not np.allclose(hyd.runoff_annual_mm[land] * .25, hyd.groundwater_recharge_mm_yr[land])
    assert hyd.groundwater_flux_schema == 1


def test_impermeable_land_has_no_recharge_despite_surface_runoff():
    grid, land, hyd = production(0.)
    assert not hyd.groundwater_recharge_mm_yr.any()
    assert np.all(hyd.runoff_annual_mm[land] > 0)
    survey = build_aquifers(grid, hyd.elev, land, storage_mm=np.where(land, 400., 0.),
                           recharge_mm=hyd.groundwater_recharge_mm_yr,
                           recharge_field=RECHARGE, minimum_km2=1.)
    assert survey['aquifers']
    assert all(b['annual_recharge_km3'] == 0 and b['renewable'] is False for b in survey['aquifers'])


def test_unequal_season_durations_weight_annualized_rain_exactly_once():
    _, land, hyd = production()
    hyd.climate = SimpleNamespace(season_weights=np.array([.1, .3, .6]), seasons={
        name: {'precip_mm': np.full(land.shape, rain), 'temperature': np.full(land.shape, 5.)}
        for name, rain in zip(('first', 'second', 'third'), (6000., 2000., 1000.))})
    hyd._seasonal_runoff()
    soil = hyd.soil_water
    # .1*6000 + .3*2000 + .6*1000 = 1800mm/year in, as evaporation or surplus.
    np.testing.assert_allclose((soil.annual_aet_mm + soil.annual_surplus_mm)[land], 1800., atol=1.)
    drained = soil.annual_surplus_mm - soil.on_grid(soil.quick_mm.sum(axis=0))
    np.testing.assert_allclose(hyd.groundwater_recharge_mm_yr[land], .5 * drained[land], rtol=1e-6)
    np.testing.assert_allclose(hyd.groundwater_baseflow_mm_yr[land], .5 * drained[land], rtol=1e-6)


def test_export_keeps_measured_source_group_without_upgrading_legacy_objects():
    _, _, hyd = production()
    del hyd._substrate_permeability
    hyd.run(erosion_passes=0)
    fields = hyd.export_fields()
    assert int(fields[VERSION]) == 1 and fields[VERSION].dtype == np.int16
    for name in (RECHARGE, BASEFLOW):
        assert fields[name].dtype == np.float32
        np.testing.assert_array_equal(fields[name], getattr(hyd, name).astype(np.float32))
    del hyd.groundwater_flux_schema
    assert not GROUP & set(hyd.export_fields())


def test_saved_world_gate_rejects_source_corruption(tmp_path):
    from world.scientific_validation import validate_saved_world
    fields, _ = saved_fixture(tmp_path)
    # A supported minimal legacy archive can contain this newer optional group.
    fields.update(elevation=np.where(fields['land'], 100., -100.).astype(np.float32),
                  temp_annual=np.full((6, 12), 20., np.float32),
                  temp_warmest=np.full((6, 12), 25., np.float32),
                  temp_coldest=np.full((6, 12), 15., np.float32),
                  precip_annual=np.full((6, 12), 100., np.float32),
                  biome_id=np.zeros((6, 12), np.int16))
    np.savez(tmp_path / 'world_data.npz', **fields)
    result = next(r for r in validate_saved_world(tmp_path)['checks'] if r['id'] == 'budget.groundwater_source')
    assert result['status'] == 'pass', result
    fields[BASEFLOW][2, 3] = 0.
    np.savez(tmp_path / 'world_data.npz', **fields)
    result = next(r for r in validate_saved_world(tmp_path)['checks'] if r['id'] == 'budget.groundwater_source')
    assert result['status'] == 'error', result


def test_export_rejects_a_stale_source_report_and_preserves_prior_download(tmp_path):
    from world.scientific_export import export_scientific_bundle
    fields, survey = saved_fixture(tmp_path)
    fields['elevation'] = np.where(fields['land'], 100., -100.).astype(np.float32)
    np.savez(tmp_path / 'world_data.npz', **fields)
    previous = tmp_path / 'scientific_data_bundle.zip'
    previous.write_bytes(b'previous-download')
    survey['aquifers'][0]['annual_recharge_km3'] += 1.
    (tmp_path / 'aquifers.json').write_text(json.dumps(survey))
    with pytest.raises(ValueError, match='native source'):
        export_scientific_bundle(str(tmp_path))
    assert previous.read_bytes() == b'previous-download'
    assert not list(tmp_path.glob('.scientific-data-*'))


def test_groundwater_arrays_survive_both_checkpoint_paths():
    from world.stage_checkpoint import READ, TERRAIN_READ, _cut, _Unpickler
    _, _, hyd = production()
    del hyd._substrate_permeability  # The test-only lambda is not production state.
    for keep in (READ['Hydrology'], TERRAIN_READ['Hydrology']):
        # Make these large enough to exercise the dropped-array rule too.
        hyd.groundwater_recharge_mm_yr = np.full((90, 180), 20.)
        hyd.groundwater_baseflow_mm_yr = np.full((90, 180), 20.)
        state, dropped = _cut(hyd, set(keep))
        assert not {RECHARGE, BASEFLOW} & set(dropped)
        payload = pickle.dumps(state, protocol=5)
        restored = _Unpickler(io.BytesIO(payload), None, []).load()
        for name in GROUP:
            np.testing.assert_array_equal(restored[name], getattr(hyd, name))


def test_saved_source_volume_uses_native_polar_area_and_non_earth_radius(tmp_path):
    fields, _ = saved_fixture(tmp_path)
    before = {name: values.copy() for name, values in fields.items()}
    result = saved_check(tmp_path, fields)
    assert result.status == 'pass', result
    assert result.evidence['verified_aquifers'] > 0
    for name in fields:
        np.testing.assert_array_equal(fields[name], before[name])


@pytest.mark.parametrize('name', sorted(GROUP))
def test_partial_recorded_source_is_an_error(tmp_path, name):
    fields, _ = saved_fixture(tmp_path)
    del fields[name]
    assert saved_check(tmp_path, fields).status == 'error'


def test_removing_all_fields_cannot_turn_a_recorded_report_into_legacy(tmp_path):
    fields, _ = saved_fixture(tmp_path)
    for name in GROUP:
        del fields[name]
    assert saved_check(tmp_path, fields).status == 'error'


def test_legacy_absence_remains_absent(tmp_path):
    assert saved_check(tmp_path, {}) is None
    (tmp_path / 'aquifers.json').write_text(json.dumps({'aquifers': []}))
    assert saved_check(tmp_path, {}) is None


@pytest.mark.parametrize('companion', ['graph', 'report'])
def test_a_companion_source_declaration_cannot_be_downgraded_to_absence(tmp_path, companion):
    if companion == 'graph':
        (tmp_path / 'hydrology_graph.json').write_text(json.dumps({'groundwater': {'flux': {'schema_version': 1}}}))
    else:
        (tmp_path / 'aquifers.json').write_text(json.dumps({'recharge_provenance': {'schema_version': None, 'field': RECHARGE}}))
    assert saved_check(tmp_path, {}).status == 'error'


@pytest.mark.parametrize('mutation', [
    lambda f: f.update({VERSION: np.array(True)}),
    lambda f: f.update({VERSION: np.array(2, np.int16)}),
    lambda f: f.update({'groundwater_model_version': np.array(1, np.int16)}),
    lambda f: f.update({RECHARGE: np.ones((1, 1))}),
    lambda f: f[RECHARGE].__setitem__((2, 3), -1.),
    lambda f: f[RECHARGE].__setitem__((2, 3), np.nan),
    lambda f: f[RECHARGE].__setitem__((2, 0), 1.),
    lambda f: f[BASEFLOW].__setitem__((2, 3), 1.),
    lambda f: f['runoff_annual_mm'].__setitem__((2, 3), 1.),
    lambda f: f.update({RECHARGE: f[RECHARGE].astype(complex)}),
    lambda f: f['aquifer_id'].__setitem__((2, 3), 99),
    lambda f: f['aquifer_thickness_m'].__setitem__((2, 3), np.nan),
])
def test_malformed_or_inconsistent_native_sources_are_rejected(tmp_path, mutation):
    fields, _ = saved_fixture(tmp_path)
    mutation(fields)
    assert saved_check(tmp_path, fields).status == 'error'


@pytest.mark.parametrize('mutation', [
    lambda a: a['recharge_provenance'].update(field='runoff_annual_mm'),
    lambda a: a['recharge_provenance'].update(schema_version=True),
    lambda a: a.update(aquifer_count=999),
    lambda a: a.update(fossil_aquifer_count=999),
    lambda a: a['aquifers'][0].update(id='wrong'),
    lambda a: a['aquifers'][0].update(cells=1),
    lambda a: a['aquifers'][0].update(annual_recharge_km3=999.),
    lambda a: a['aquifers'][0].update(stored_water_km3=999.),
    lambda a: a['aquifers'][0].update(renewable=not a['aquifers'][0]['renewable']),
    lambda a: a['aquifers'][0].update(annual_recharge_km3=True),
])
def test_report_cannot_relabel_or_misstate_its_native_source(tmp_path, mutation):
    fields, survey = saved_fixture(tmp_path)
    mutation(survey)
    (tmp_path / 'aquifers.json').write_text(json.dumps(survey))
    assert saved_check(tmp_path, fields).status == 'error'


def test_rounding_bound_accepts_one_ulp_but_not_an_unrelated_depth(tmp_path):
    fields, _ = saved_fixture(tmp_path)
    land = fields['land']
    fields[BASEFLOW][land] = np.nextafter(fields[BASEFLOW][land], np.float32(np.inf))
    assert saved_check(tmp_path, fields).status == 'pass'
    fields[BASEFLOW][land] += .01
    assert saved_check(tmp_path, fields).status == 'error'


@pytest.mark.parametrize('file', ['aquifers.json', 'hydrology_graph.json', 'world_config.json'])
def test_corrupt_or_missing_current_evidence_is_an_error(tmp_path, file):
    fields, _ = saved_fixture(tmp_path)
    (tmp_path / file).write_text('null')
    assert saved_check(tmp_path, fields).status == 'error'


@pytest.mark.parametrize('radius', [0., -1., float('nan'), True, '100'])
def test_source_volumes_cannot_guess_a_radius(tmp_path, radius):
    fields, _ = saved_fixture(tmp_path)
    (tmp_path / 'world_config.json').write_text(json.dumps({'width': 12, 'height': 6, 'radius_km': radius}))
    assert saved_check(tmp_path, fields).status == 'error'


def test_a_graph_cannot_relabel_a_measured_source(tmp_path):
    fields, _ = saved_fixture(tmp_path)
    graph = json.loads((tmp_path / 'hydrology_graph.json').read_text())
    graph['groundwater']['flux']['recharge_field'] = 'runoff_annual_mm'
    (tmp_path / 'hydrology_graph.json').write_text(json.dumps(graph))
    assert saved_check(tmp_path, fields).status == 'error'


def test_missing_report_and_symlinked_source_evidence_are_rejected(tmp_path):
    fields, _ = saved_fixture(tmp_path)
    path = tmp_path / 'aquifers.json'
    saved = path.read_bytes()
    path.unlink()
    assert saved_check(tmp_path, fields).status == 'error'
    other = tmp_path / 'elsewhere.json'
    other.write_bytes(saved)
    path.symlink_to(other)
    assert saved_check(tmp_path, fields).status == 'error'


@pytest.mark.parametrize('bad', [np.ones((1, 1)), np.full((6, 12), -1.), np.full((6, 12), np.nan), np.ones((6, 12)), np.ones((6, 12), complex)])
def test_aquifer_builder_refuses_invalid_source_depths(bad):
    grid, land, hyd = production()
    with pytest.raises(ValueError, match='recharge'):
        build_aquifers(grid, hyd.elev, land, recharge_mm=bad)


def test_unrecorded_manual_and_missing_sources_do_not_claim_modern_provenance():
    grid, land, hyd = production()
    manual = build_aquifers(grid, hyd.elev, land, recharge_mm=np.where(land, 20., 0.))
    absent = build_aquifers(grid, hyd.elev, land)
    assert manual['recharge_provenance']['schema_version'] is None
    assert absent['recharge_provenance']['schema_version'] is None
    assert all(b['annual_recharge_km3'] is None and b['renewable'] is None for b in absent['aquifers'])
    with pytest.raises(ValueError, match='source field'):
        build_aquifers(grid, hyd.elev, land, recharge_field=RECHARGE)
