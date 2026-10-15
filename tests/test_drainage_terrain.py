"""Visible ground repair, preservation and independent saved-evidence checks."""
from dataclasses import replace, asdict
from types import SimpleNamespace
import json
import numpy as np
import pytest

from world.config import CONFIG
from world.sphere import Grid
from world.drainage_terrain import repair, MODEL_VERSION
from world.drainage_validation import reach_elevation_report, saved_checks
from world.scientific_validation import validate_archive_fields


def island():
    grid = Grid(64, 32, CONFIG.radius_km)
    yy, xx = np.mgrid[:32, :64]
    r2 = ((yy-16)/11)**2 + ((xx-32)/18)**2
    land = r2 < 1
    z = np.where(land, 120+(1-r2)*900, -3000.)
    z[16, 32] -= 40
    cfg = replace(CONFIG, width=64, height=32,
                  hydro_micro_depression_area_km2=1e9, hydro_micro_depression_depth_m=100.)
    return grid, cfg, z, land


def test_real_priority_flood_fill_is_visible_bounded_and_preserves_input():
    grid, cfg, z, land = island()
    original = z.copy()
    result, delta, report = repair(grid, cfg, z, land)
    assert report['changed_cells'] > 0
    assert 0 < delta[16, 32] <= 40
    assert report['maximum_cut_m'] == 0
    np.testing.assert_array_equal(z, original)
    np.testing.assert_array_equal(result[~land], z[~land])
    np.testing.assert_array_equal(result.astype('f4').astype(float)-delta, z.astype('f4'))


def test_real_fill_rejects_protected_ground_whole():
    grid, cfg, z, land = island()
    protected = np.zeros(land.shape, bool)
    protected[16, 32] = True
    result, delta, report = repair(grid, cfg, z, land, protected=protected)
    np.testing.assert_array_equal(result, z)
    assert not delta.any()
    assert any(a['status'] == 'protected' for a in report['actions'])


@pytest.mark.parametrize('shift', [0, 11])
def test_real_escape_cuts_a_descending_corridor_across_longitude_seam(shift):
    grid = Grid(16, 8, 10.)
    cfg = replace(CONFIG, width=16, height=8, radius_km=10.,
                  hydro_micro_depression_depth_m=0., hydro_breach_max_depth_m=95.)
    land = np.zeros((8, 16), bool); land[1:7, 1:15] = True
    z = np.where(land, 500., -100.)
    z[4, 4:15] = [100., 140., 130., 90., 80., 70., 60., 40., 30., 20., 10.]
    z, land = np.roll(z, shift, axis=1), np.roll(land, shift, axis=1)
    result, delta, report = repair(grid, cfg, z, land)
    corridor = result[4, (np.arange(4, 15)+shift)%16]
    assert np.all(np.diff(corridor) <= 0)
    assert report['maximum_cut_m'] == 40.
    assert report['maximum_fill_m'] == 0.
    np.testing.assert_array_equal(result[~land], z[~land])


def escape(monkeypatch, *, levels=(100., 140., 130., 90.), max_steps=3, max_cut=50., protected=()):
    # Known escape forest: pit100 -> obstruction140 -> obstruction130 ->90.
    # This tests repair acceptance independently of flood construction.
    grid = Grid(8, 4, 10.)
    cfg = replace(CONFIG, width=8, height=4, radius_km=10.,
                  hydro_breach_max_length_cells=max_steps, hydro_breach_max_depth_m=max_cut)
    z = np.full((4, 8), 200.)
    land = np.ones(z.shape, bool)
    cells = np.array([9, 10, 11, 12])
    z.ravel()[cells] = levels
    potential = z.copy()
    potential.ravel()[cells[:3]] = max(levels[:3])
    parents = np.full(z.shape, -1)
    parents.ravel()[cells[:-1]] = cells[1:]
    basin = SimpleNamespace(id=0, conditioning='breach', pit=9,
        cells=np.array([[1, 1]]), spill_elevation_m=max(levels))
    conditioned = SimpleNamespace(flood_parent=parents, filled_elevation=potential, basins=[basin])
    monkeypatch.setattr('world.drainage_terrain.condition_terrain', lambda *_, **__: conditioned)
    mask = np.zeros(z.shape, bool)
    mask.ravel()[list(protected)] = True
    return grid, cfg, z, land, mask, conditioned


def test_cut_reaches_lower_potential_and_does_not_change_input(monkeypatch):
    g, cfg, z, land, mask, _ = escape(monkeypatch)
    result, delta, report = repair(g, cfg, z, land, protected=mask)
    np.testing.assert_array_equal(result.ravel()[9:13], [100, 100, 100, 90])
    np.testing.assert_array_equal(z.ravel()[9:13], [100, 140, 130, 90])
    assert delta.sum() == -70
    assert report['actions'][0]['path_cells'] == 3


def test_escape_follows_a_lower_pocket_instead_of_cutting_back_up(monkeypatch):
    g, cfg, z, land, mask, conditioned = escape(
        monkeypatch, levels=(100., 140., 80., 70.))
    # Extend the parent forest over a second obstruction after the low pocket.
    z.ravel()[12:15] = [130., 90., 70.]
    conditioned.flood_parent.ravel()[11:14] = [12, 13, 14]
    conditioned.filled_elevation.ravel()[9:14] = 140.
    conditioned.filled_elevation.ravel()[14] = 70.
    cfg = replace(cfg, hydro_breach_max_length_cells=5)
    result, _, report = repair(g, cfg, z, land, protected=mask)
    np.testing.assert_array_equal(result.ravel()[9:15], [100, 100, 80, 80, 80, 70])
    assert report['actions'][0]['escape_path'] == list(range(9, 15))
    assert report['actions'][0]['path_cells'] == 5


@pytest.mark.parametrize('constraint', ['depth', 'length', 'protection'])
def test_lower_pocket_escape_is_rejected_whole_when_it_cannot_finish(monkeypatch, constraint):
    g, cfg, z, land, mask, conditioned = escape(
        monkeypatch, levels=(100., 140., 80., 70.))
    z.ravel()[12:15] = [130., 90., 70.]
    conditioned.flood_parent.ravel()[11:14] = [12, 13, 14]
    conditioned.filled_elevation.ravel()[9:14] = 140.
    conditioned.filled_elevation.ravel()[14] = 70.
    cfg = replace(cfg, hydro_breach_max_length_cells=5,
                  hydro_breach_max_depth_m=49. if constraint == 'depth' else 50.)
    if constraint == 'length':
        cfg = replace(cfg, hydro_breach_max_length_cells=4)
    if constraint == 'protection':
        mask.ravel()[13] = True
    result, delta, report = repair(g, cfg, z, land, protected=mask)
    np.testing.assert_array_equal(result, z)
    assert not delta.any()
    assert report['actions'][0]['status'] == {
        'depth': 'depth_limit', 'length': 'length_limit', 'protection': 'protected'}[constraint]


def test_later_fill_cannot_raise_an_unchanged_low_point_on_an_escape(monkeypatch):
    g, cfg, z, land, mask, conditioned = escape(
        monkeypatch, levels=(100., 140., 80., 70.))
    conditioned.basins.append(SimpleNamespace(id=1, conditioning='fill', pit=11,
        cells=np.array([[1, 3]]), spill_elevation_m=150.))
    result, _, report = repair(g, cfg, z, land, protected=mask)
    np.testing.assert_array_equal(result.ravel()[9:13], [100, 100, 80, 70])
    assert report['actions'][-1]['status'] == 'cut_conflict'


@pytest.mark.parametrize('settings,status', [
    ({'max_steps': 2}, 'length_limit'),
    ({'max_cut': 39.}, 'depth_limit'),
    ({'protected': (10,)}, 'protected'),
    ({'levels': (-1., 40., 30., -10.)}, 'below_sea_level'),
])
def test_rejected_cut_never_leaves_a_partial_trench(monkeypatch, settings, status):
    g, cfg, z, land, mask, _ = escape(monkeypatch, **settings)
    result, delta, report = repair(g, cfg, z, land, protected=mask)
    np.testing.assert_array_equal(result, z)
    assert not delta.any()
    assert report['actions'][0]['status'] == status


def test_later_fill_cannot_close_an_applied_cut(monkeypatch):
    g, cfg, z, land, mask, conditioned = escape(monkeypatch)
    conditioned.basins.append(SimpleNamespace(id=1, conditioning='fill', pit=10,
        cells=np.array([[1, 2], [1, 3]]), spill_elevation_m=150.))
    result, _, report = repair(g, cfg, z, land, protected=mask)
    np.testing.assert_array_equal(result.ravel()[9:13], [100, 100, 100, 90])
    assert report['actions'][-1]['status'] == 'cut_conflict'


def evidence(tmp_path):
    grid, cfg, z, land = island()
    protected = np.zeros(land.shape, bool)
    protected[0, 0] = True
    result, delta, report = repair(grid, cfg, z, land, protected=protected)
    reaches = [{'cells': [1056, 1057, 1058]}]
    report.update(reach_elevation_report(result, reaches, path_key='cells'))
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair': report}))
    (tmp_path/'world_config.json').write_text(json.dumps(asdict(cfg)))
    (tmp_path/'hydrology_graph.json').write_text(json.dumps({'river_reaches': reaches}))
    arrays = {'elevation': result.astype('f4'), 'land': land,
              'drainage_terrain_before_m': z.astype('f4'),
              'drainage_terrain_delta_m': delta, 'drainage_terrain_protected': protected,
              'drainage_terrain_schema': np.array(MODEL_VERSION, np.int16)}
    return arrays


def test_saved_proof_recomputes_heights_volumes_and_every_channel_edge(tmp_path):
    arrays = evidence(tmp_path)
    results = saved_checks(tmp_path, arrays)
    assert results[0].status == 'pass'
    profile = reach_elevation_report(np.array([[10., 20., 0.]]), [{'path': [0, 1, 2]}])
    assert profile['remaining_uphill_reaches'] == 0
    assert profile['remaining_uphill_channel_edges'] == 1
    assert profile['maximum_channel_edge_rise_m'] == 10


def test_delta_built_after_the_repair_is_its_own_ground(tmp_path):
    arrays = evidence(tmp_path)
    fan = np.zeros(arrays['land'].shape, bool)
    fan[16, 50] = True                      # open sea beside the island's shore
    arrays['delta_built_ground'] = np.zeros_like(fan)
    assert saved_checks(tmp_path, arrays)[0].status == 'pass'
    built = dict(arrays, delta_built_ground=fan, elevation=np.where(fan, 2.0, arrays['elevation']).astype('f4'),
                 land=arrays['land'] | fan)
    assert saved_checks(tmp_path, built)[0].status == 'pass'
    # Without its record the same ground is an unexplained change of the repair.
    unrecorded = {key: value for key, value in built.items() if key != 'delta_built_ground'}
    assert saved_checks(tmp_path, unrecorded)[0].status == 'error'
    # A fan is never laid on land the repair saw, nor left under water.
    on_land = np.zeros_like(fan)
    on_land[16, 40] = True
    assert saved_checks(tmp_path, dict(built, delta_built_ground=on_land))[0].status == 'error'
    drowned = dict(built, elevation=np.where(fan, -1.0, arrays['elevation']).astype('f4'))
    failed = saved_checks(tmp_path, drowned)[0]
    assert failed.status == 'error' and 'Delta-built ground' in failed.message


def saved_escape(tmp_path, monkeypatch):
    g, cfg, z, land, mask, _ = escape(monkeypatch)
    result, delta, report = repair(g, cfg, z, land, protected=mask)
    reaches = [{'cells': [9, 10, 11, 12]}]
    report.update(reach_elevation_report(result, reaches, path_key='cells'))
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair': report}))
    (tmp_path/'world_config.json').write_text(json.dumps(asdict(cfg)))
    (tmp_path/'hydrology_graph.json').write_text(json.dumps({'river_reaches': reaches}))
    arrays = {'elevation': result.astype('f4'), 'land': land,
              'drainage_terrain_before_m': z.astype('f4'),
              'drainage_terrain_delta_m': delta, 'drainage_terrain_protected': mask,
              'drainage_terrain_schema': np.array(MODEL_VERSION, np.int16)}
    return arrays, report


def test_saved_monotone_corridor_is_checked_independently(tmp_path, monkeypatch):
    arrays, report = saved_escape(tmp_path, monkeypatch)
    assert saved_checks(tmp_path, arrays)[0].status == 'pass'
    # All field identities remain valid; only the claimed path is changed.
    report['actions'][0]['escape_path'] = [9, 10, 19, 12]
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair': report}))
    failed = saved_checks(tmp_path, arrays)[0]
    assert failed.status == 'error' and 'climbs' in failed.message


@pytest.mark.parametrize('corruption', ['missing', 'fractional', 'repeated', 'outside', 'skip', 'length', 'bound'])
def test_saved_monotone_corridor_rejects_malformed_or_unbounded_paths(tmp_path, monkeypatch, corruption):
    arrays, report = saved_escape(tmp_path, monkeypatch)
    action = report['actions'][0]
    if corruption == 'missing': del action['escape_path']
    if corruption == 'fractional': action['escape_path'][1] = 10.5
    if corruption == 'repeated': action['escape_path'][2] = 10
    if corruption == 'outside': action['escape_path'][2] = 32
    if corruption == 'skip': action['escape_path'][2] = 31
    if corruption == 'length': action['path_cells'] = 2
    if corruption == 'bound':
        cfg = json.loads((tmp_path/'world_config.json').read_text())
        cfg['hydro_breach_max_length_cells'] = 2
        report['maximum_path_cells'] = 2
        (tmp_path/'world_config.json').write_text(json.dumps(cfg))
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair': report}))
    assert saved_checks(tmp_path, arrays)[0].status == 'error'


def test_saved_legacy_repair_remains_readable_without_new_path_claim(tmp_path, monkeypatch):
    arrays, report = saved_escape(tmp_path, monkeypatch)
    arrays['drainage_terrain_schema'] = np.array(1, np.int16)
    report['model_version'] = 1
    del report['actions'][0]['escape_path']
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair': report}))
    assert saved_checks(tmp_path, arrays)[0].status == 'pass'
    # A version-1 receipt cannot satisfy a supplied version-2 marker.
    arrays['drainage_terrain_schema'] = np.array(2, np.int16)
    assert saved_checks(tmp_path, arrays)[0].status == 'error'


@pytest.mark.parametrize('corruption', ['delta', 'protection', 'version', 'missing', 'report', 'fractional_count', 'bounds', 'geometry'])
def test_saved_proof_rejects_corruption(tmp_path, corruption):
    arrays = evidence(tmp_path)
    if corruption == 'delta': arrays['drainage_terrain_delta_m'][16, 32] += 1
    if corruption == 'protection': arrays['drainage_terrain_protected'][16, 32] = True
    if corruption == 'version': arrays['drainage_terrain_schema'] = np.array(999)
    if corruption == 'missing': del arrays['drainage_terrain_delta_m']
    if corruption == 'report':
        p = tmp_path/'climate_coupling.json'
        data = json.loads(p.read_text()); data['terrain_repair']['filled_volume_km3'] += 1
        p.write_text(json.dumps(data))
    if corruption == 'fractional_count':
        p = tmp_path/'climate_coupling.json'
        data = json.loads(p.read_text()); data['terrain_repair']['changed_cells'] += 1e-11
        p.write_text(json.dumps(data))
    if corruption == 'bounds':
        p = tmp_path/'world_config.json'
        data = json.loads(p.read_text()); data['hydro_micro_depression_depth_m'] = 1
        p.write_text(json.dumps(data))
    if corruption == 'geometry':
        (tmp_path/'hydrology_graph.json').write_text(json.dumps({'river_reaches': []}))
    assert saved_checks(tmp_path, arrays)[0].status == 'error'


def test_legacy_missing_repair_is_explicitly_unverified(tmp_path):
    assert saved_checks(tmp_path, {})[0].status == 'warning'


def test_large_fill_keeps_tiny_original_height_without_inverse_subtraction(tmp_path):
    from world.climate_coupling import field_fingerprint
    arrays = evidence(tmp_path)
    pos = (16, 32)
    # Float64 cannot recover 1e-20 by subtracting two values near 1,000m.
    arrays['drainage_terrain_before_m'][pos] = np.float32(1e-20)
    arrays['elevation'][pos] = np.float32(20.)
    arrays['drainage_terrain_delta_m'] = arrays['elevation'].astype(float)-arrays['drainage_terrain_before_m'].astype(float)
    reconstructed = arrays['elevation'].astype(float)-arrays['drainage_terrain_delta_m']
    assert reconstructed[pos] != arrays['drainage_terrain_before_m'][pos]
    p = tmp_path/'climate_coupling.json'
    outer = json.loads(p.read_text()); report = outer['terrain_repair']
    report['before_fingerprint'] = field_fingerprint(arrays['drainage_terrain_before_m'])
    report['after_fingerprint'] = field_fingerprint(arrays['elevation'])
    delta = arrays['drainage_terrain_delta_m']
    grid = Grid(64, 32, CONFIG.radius_km)
    report.update(changed_cells=int(np.count_nonzero(delta)),
        maximum_fill_m=float(max(0., delta.max())), maximum_cut_m=float(max(0., -delta.min())),
        filled_volume_km3=float((np.maximum(delta, 0)*grid.cell_area_km2).sum()/1000),
        cut_volume_km3=float((np.maximum(-delta, 0)*grid.cell_area_km2).sum()/1000))
    graph = json.loads((tmp_path/'hydrology_graph.json').read_text())
    report.update(reach_elevation_report(arrays['elevation'], graph['river_reaches'], path_key='cells'))
    p.write_text(json.dumps(outer))
    assert saved_checks(tmp_path, arrays)[0].status == 'pass'


def test_ground_checkpoint_keeps_exact_height_difference_precision():
    import io
    from world import stage_checkpoint
    from world.hydrology import Hydrology
    before, after = np.float32(124.66743), np.float32(57.899998)
    expected = float(after)-float(before)
    assert float(np.float32(expected)) != expected
    delta = np.full((48, 96), expected)
    ordinary = np.full((48, 96), 1/3)
    hyd = Hydrology.__new__(Hydrology)
    hyd.terrain_repair_delta_m = delta
    hyd.elev = ordinary
    ctx = SimpleNamespace(grid=object(), cfg=object(), story_cfg=object())
    stages = {id(hyd): (hyd, vars(hyd), ())}
    stream = io.BytesIO()
    pickler = stage_checkpoint._Pickler(stream, ctx, stages, round_floats=True)
    pickler.dump(hyd)
    assert np.all(delta == expected)
    assert np.all(ordinary == float(np.float32(1/3)))


@pytest.mark.parametrize('field', ['drainage_terrain_schema', 'drainage_terrain_delta_m', 'drainage_terrain_before_m', 'drainage_terrain_protected'])
def test_partial_group_cannot_masquerade_as_legacy(field):
    from tests.test_scientific_validation import _valid_legacy_fields
    arrays = _valid_legacy_fields()
    arrays[field] = np.array(999) if field.endswith('schema') else np.zeros((4, 8))
    assert not validate_archive_fields(arrays)['passed']


def test_fresh_supplied_import_publishes_exact_protected_heights(tmp_path, monkeypatch):
    from PIL import Image
    from generate import build_world
    from world.publication import verify
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path/'application-data'))
    y, x = np.indices((48, 96))
    land = ((y-24)/16)**2+((x-48)/30)**2 < 1
    source = tmp_path/'input.png'
    Image.fromarray(np.where(land, 190+50*np.sin(x/6)**2, 35).astype(np.uint8)).save(source)
    root = tmp_path/'world'
    cfg = replace(CONFIG, seed=60613, width=96, height=48, out_dir=str(root),
        moisture_iterations=20, current_iterations=40, terrain_heightmap_path=str(source),
        terrain_image_mode='heightfield', terrain_sea_level_fraction=.5,
        terrain_sea_level_auto=False, terrain_ground='as_supplied', erosion_passes=3)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    with np.load(root/'world_data.npz') as fields:
        assert not fields['drainage_terrain_delta_m'].any()
        assert fields['drainage_terrain_protected'][fields['land']].all()
        np.testing.assert_array_equal(fields['elevation'], fields['drainage_terrain_before_m'])
        assert saved_checks(root, fields)[0].status == 'pass'
    assert verify(root)['verified']


def test_protected_parent_uses_bounded_native_detour_and_preserves_accepted_edges(monkeypatch):
    g, cfg, z, land, mask, conditioned = escape(monkeypatch, protected=(10,11),max_cut=65.)
    z.ravel()[[18,19,27,28]] = [125.,110.,50.,40.]
    conditioned.filled_elevation.ravel()[[18,19]] = 140.
    conditioned.filled_elevation.ravel()[[27,28]] = [140.,40.]
    # Later parent proposal would lower19 to50, stranding its accepted19->12.
    conditioned.flood_parent.ravel()[[27,19]] = [19,28]
    conditioned.basins.append(SimpleNamespace(id=1,conditioning='breach',pit=27,
        cells=np.array([[3,3]]),spill_elevation_m=160.))
    result, _, report = repair(g,cfg,z,land,protected=mask)
    first, second = report['actions']
    assert first['escape_method'] == 'bounded_search'
    assert first['parent_status'] == 'protected'
    assert first['escape_path'] == [9,18,19,12]
    assert second['parent_status'] == 'cut_conflict'
    assert second['escape_path'] == [27,28]
    assert result.ravel()[10] == 140.
    assert result.ravel()[19] == 100.
    for action in report['actions']:
        assert np.all(np.diff(result.ravel()[action['escape_path']]) <= 0)


@pytest.mark.parametrize('version',[1,2])
def test_prior_repair_versions_remain_readable_without_search_method(tmp_path,monkeypatch,version):
    arrays, report = saved_escape(tmp_path,monkeypatch)
    arrays['drainage_terrain_schema'] = np.array(version,np.int16)
    report['model_version'] = version
    del report['actions'][0]['escape_method']
    if version == 1:
        del report['actions'][0]['escape_path']
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair':report}))
    assert saved_checks(tmp_path,arrays)[0].status == 'pass'


def test_new_search_receipt_requires_known_method(tmp_path,monkeypatch):
    arrays, report = saved_escape(tmp_path,monkeypatch)
    report['actions'][0]['escape_method'] = 'unbounded'
    (tmp_path/'climate_coupling.json').write_text(json.dumps({'terrain_repair':report}))
    assert saved_checks(tmp_path,arrays)[0].status == 'error'


def test_parent_must_continue_through_a_lower_pocket_with_higher_filled_potential(monkeypatch):
    g,cfg,z,land,mask,conditioned = escape(monkeypatch)
    z.ravel()[12:15] = [40.,60.,30.]
    conditioned.filled_elevation.ravel()[12:15] = [60.,60.,30.]
    conditioned.flood_parent.ravel()[12:14] = [13,14]
    cfg = replace(cfg,hydro_breach_max_length_cells=5)
    result,_,report = repair(g,cfg,z,land,protected=mask)
    assert report['actions'][0]['escape_path'] == list(range(9,15))
    np.testing.assert_array_equal(result.ravel()[9:15],[100,100,100,40,40,30])
