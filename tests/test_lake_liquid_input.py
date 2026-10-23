"""Production lake input must follow the shared precipitation/snow partition."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG
from world.hydrology import Hydrology
from world.sphere import Grid
from world.hydrology_export import build_hydrology_graph
from world.surface_liquid_validation import ANNUAL, GROUP, SEASONS, VERSION, check_source, saved_check


def basin(temperature=-20., rain=1000., climate=None, evaporation=0., two_levels=False):
    cfg = replace(CONFIG, width=12, height=6, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=evaporation, lake_seepage_mm_yr=0.)
    grid = Grid(12, 6, 20.)
    z = np.full((6, 12), 1000.)
    z[:, 0] = -10.; z[:, 1] = 500.; z[3, 5] = 100.
    if two_levels:
        z[3, 6] = 200.
    land = z > 0
    hyd = Hydrology(grid, cfg, z, land, np.full(z.shape, rain),
                    np.full(z.shape, temperature), climate=climate).run()
    return grid, hyd


def test_frozen_precipitation_cannot_create_direct_liquid_lake_outflow():
    _, hyd = basin()
    assert not hyd.runoff_annual_mm.any()
    assert np.all(hyd.snow_accumulation_mm_yr[hyd.land] == 1000.)
    assert sum(n.precipitation_m3yr for n in hyd.lake_nodes) == 0.
    assert sum(n.outflow_m3yr for n in hyd.lake_nodes) == 0.


def test_warm_nonuniform_rain_is_integrated_over_the_actual_water_footprint():
    shape = (6, 12)
    rain = np.full(shape, 10.)
    rain[3, 5] = 5000.
    climate = SimpleNamespace(season_weights=np.array([1.]), seasons={
        'annual': {'precip_mm': rain, 'temperature': np.full(shape, 20.)}})
    grid, hyd = basin(20., 100., climate, evaporation=3., two_levels=True)
    # Settled closed lake: the 100 m floor is covered and the lake is pinned
    # part-way across the 200 m cell, which receives its share of the rain.
    (node,) = hyd.lake_nodes
    assert not node.hydrologically_open and node.cells.tolist() == [[3, 5]]
    assert node.level_m == 200. and node.routing['shoreline_cells'] == [3 * 12 + 6]
    share = node.routing['shoreline_fraction']
    assert 0. < share < 1.
    weights = np.zeros(shape)
    weights[3, 5] = 1.
    weights[3, 6] = share
    expected = np.sum(rain * weights * grid.cell_area_km2) * 1000.
    assert node.precipitation_m3yr == pytest.approx(expected, rel=1e-13)
    # A wetter world fills the whole hollow and passes the rest to the sea.
    # (Open water evaporates by Penman's rule, about twice the old
    # temperature rule over the dry 200 m cell, so half the scale.)
    grid, wet = basin(20., 100., climate, evaporation=1., two_levels=True)
    (full,) = wet.lake_nodes
    assert full.hydrologically_open and full.cells.tolist() == [[3, 5], [3, 6]]


def seasonal_basin():
    weights = np.array([.1, .2, .3, .4])
    rain = [1000., 20., 40., 100.]
    temp = [-20., 20., 20., 20.]
    climate = SimpleNamespace(season_weights=weights, seasons={
        name: {'precip_mm': np.full((6, 12), p), 'temperature': np.full((6, 12), t)}
        for name, p, t in zip(SEASONS, rain, temp)})
    grid, hyd = basin(15., float(weights @ rain), climate)
    return grid, hyd


def fixture(root=None):
    grid, hyd = seasonal_basin()
    fields = hyd.export_fields() | {'land': hyd.land, 'precip_annual': hyd.precip.astype(np.float32)}
    graph = build_hydrology_graph(hyd)
    if root is not None:
        import json
        (root / 'hydrology_graph.json').write_text(json.dumps(graph))
        (root / 'world_config.json').write_text(json.dumps({'radius_km': grid.radius_km}))
    return grid, fields, graph


def test_winter_snow_becomes_liquid_at_thaw_with_duration_weighted_once():
    grid, hyd = seasonal_basin()
    # Winter100mm is retained then released in spring. The other seasons
    # contribute4,12,40mm rain, respectively, already duration weighted.
    expected = [0., 104., 12., 40.]
    np.testing.assert_allclose(hyd.surface_liquid_seasonal_mm[:, hyd.land],
                               np.broadcast_to(np.array(expected)[:, None], (4, hyd.land.sum())))
    assert not hyd.surface_liquid_seasonal_mm[:, ~hyd.land].any()
    assert not hyd.snow_accumulation_mm_yr.any()
    for node in hyd.lake_nodes:
        y, x = node.cells.T
        np.testing.assert_allclose(node.routing['direct_liquid_seasonal_m3'],
                                   np.array(expected) * grid.cell_area_km2[y, x].sum() * 1000.)


def test_glacier_background_melt_is_not_added_as_direct_lake_precipitation():
    _, hyd = basin(20., 100.)
    hyd.glaciation = SimpleNamespace(intensity=np.ones(hyd.land.shape))
    hyd._seasonal_runoff()
    assert np.all(hyd.surface_liquid_annual_mm[hyd.land] == 100.)
    assert hyd.snowmelt_fraction.any()  # Existing separate glacier source remains.


def test_saved_liquid_source_proof_matches_native_budget_and_surplus():
    grid, fields, graph = fixture()
    result = check_source(fields, graph, radius_km=grid.radius_km)
    assert result['atmospheric_annual_closure_checked']
    assert result['lake_count'] > 0


@pytest.mark.parametrize('name', sorted(GROUP))
def test_partial_liquid_source_cannot_be_presented_as_legacy(name):
    grid, fields, graph = fixture()
    del fields[name]
    with pytest.raises(ValueError, match='incomplete'):
        check_source(fields, graph, radius_km=grid.radius_km)


@pytest.mark.parametrize('mode', ['annual', 'phase', 'budget', 'seasonal_budget', 'ocean',
                                  'nan', 'version', 'proof', 'surplus', 'radius', 'overflow'])
def test_corrupt_liquid_source_or_consistent_wrong_budget_is_rejected(mode):
    grid, fields, graph = fixture()
    radius = grid.radius_km
    node = graph['lakes'][0]
    if mode == 'annual':
        fields[ANNUAL][3, 5] += 10.
    elif mode == 'phase':
        fields['surface_liquid_spring_mm'][3, 5] += 10.
    elif mode == 'budget':
        # Preserve the old balance equality: only source-footprint proof detects this.
        node['annual_water_balance_m3']['direct_precipitation'] += 1000.
        node['annual_water_balance_m3']['storage_change'] += 1000.
    elif mode == 'seasonal_budget':
        node['routing']['direct_liquid_seasonal_m3'][1] += 1000.
    elif mode == 'ocean':
        fields[ANNUAL][0, 0] = 10.
    elif mode == 'nan':
        fields[ANNUAL][3, 5] = np.nan
    elif mode == 'version':
        fields[VERSION] = np.array(True)
    elif mode == 'proof':
        graph['lake_routing']['surface_liquid']['annual_field'] = 'runoff_annual_mm'
    elif mode == 'surplus':
        fields['snow_accumulation_mm_yr'][3, 5] += 10.
    elif mode == 'radius':
        radius *= 2
    elif mode == 'overflow':
        radius = 1e151
    with pytest.raises(ValueError):
        check_source(fields, graph, radius_km=radius)


def test_legacy_absence_stays_absent_but_companion_only_claim_is_an_error():
    grid, fields, graph = fixture()
    for name in GROUP:
        fields.pop(name)
    with pytest.raises(ValueError, match='incomplete'):
        check_source(fields, graph, radius_km=grid.radius_km)
    del graph['lake_routing']['surface_liquid']
    with pytest.raises(ValueError, match='incomplete'):
        check_source(fields, graph, radius_km=grid.radius_km)
    for node in graph['lakes']:
        del node['routing'][VERSION]
        del node['routing']['direct_liquid_seasonal_m3']
    assert check_source(fields, graph, radius_km=grid.radius_km) is None


def test_liquid_source_arrays_survive_both_large_checkpoint_paths():
    from world.stage_checkpoint import READ, TERRAIN_READ, _cut
    _, hyd = seasonal_basin()
    hyd.surface_liquid_seasonal_mm = np.full((4, 90, 180), 20.)
    hyd.surface_liquid_annual_mm = np.full((90, 180), 80.)
    for keep in (READ['Hydrology'], TERRAIN_READ['Hydrology']):
        state, dropped = _cut(hyd, set(keep))
        assert not {'surface_liquid_seasonal_mm', ANNUAL} & set(dropped)
        np.testing.assert_array_equal(state[ANNUAL], hyd.surface_liquid_annual_mm)
        np.testing.assert_array_equal(state['surface_liquid_seasonal_mm'], hyd.surface_liquid_seasonal_mm)
        assert state[VERSION] == 1


def test_export_rejects_wrong_liquid_source_and_preserves_prior_download(tmp_path):
    from world.scientific_export import export_scientific_bundle
    import json
    _, fields, graph = fixture(tmp_path)
    graph['lakes'][0]['annual_water_balance_m3']['direct_precipitation'] += 1000.
    (tmp_path / 'hydrology_graph.json').write_text(json.dumps(graph))
    np.savez(tmp_path / 'world_data.npz', **fields)
    previous = tmp_path / 'scientific_data_bundle.zip'
    previous.write_bytes(b'previous-download')
    with pytest.raises(ValueError, match='native footprint'):
        export_scientific_bundle(str(tmp_path))
    assert previous.read_bytes() == b'previous-download'
    assert not list(tmp_path.glob('.scientific-data-*'))


def test_saved_checker_reports_failure_without_mutating_arrays(tmp_path):
    _, fields, _ = fixture(tmp_path)
    before = {name: values.copy() for name, values in fields.items()}
    assert saved_check(tmp_path, fields).status == 'pass'
    for name in fields:
        np.testing.assert_array_equal(fields[name], before[name])
    fields[ANNUAL][3, 5] += 10.
    assert saved_check(tmp_path, fields).status == 'error'


def test_saved_world_gate_rejects_a_balanced_but_wrong_lake_source(tmp_path):
    import json
    from world.scientific_validation import validate_saved_world
    _, fields, graph = fixture(tmp_path)
    fields.update(elevation=np.where(fields['land'], 100., -100.).astype(np.float32),
                  temp_annual=np.full((6, 12), 15., np.float32),
                  temp_warmest=np.full((6, 12), 25., np.float32),
                  temp_coldest=np.full((6, 12), 5., np.float32),
                  biome_id=np.zeros((6, 12), np.int16))
    np.savez(tmp_path / 'world_data.npz', **fields)
    result = next(c for c in validate_saved_world(tmp_path)['checks'] if c['id'] == 'budget.lake_liquid_source')
    assert result['status'] == 'pass', result
    graph['lakes'][0]['annual_water_balance_m3']['direct_precipitation'] += 1000.
    graph['lakes'][0]['annual_water_balance_m3']['storage_change'] += 1000.
    (tmp_path / 'hydrology_graph.json').write_text(json.dumps(graph))
    result = next(c for c in validate_saved_world(tmp_path)['checks'] if c['id'] == 'budget.lake_liquid_source')
    assert result['status'] == 'error', result
