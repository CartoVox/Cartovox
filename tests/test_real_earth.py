"""One portable, measured Earth foundation behind both one-click builds."""
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from studio_routes import jobs
from world import earth_reference, job_runners, real_earth
from world.generation_quality import enforce_studio_quality
from world.name_continuity import FEATURE_LISTS
from world.web_assets import WebAssets

ASSETS = Path(__file__).resolve().parents[1] / 'web/assets/reference'


def test_offline_pack_contains_attributed_quarter_degree_metres(tmp_path, monkeypatch):
    from desktop.build.web_pack import build_pack
    web = tmp_path / 'web'
    folder = web / 'assets/reference'
    folder.mkdir(parents=True)
    for file in ASSETS.iterdir():
        (folder / file.name).write_bytes(file.read_bytes())
    pack = tmp_path / 'web.pack'
    build_pack(web, pack)
    assets = WebAssets(str(tmp_path / 'no-loose-assets'), str(pack))
    monkeypatch.setattr(WebAssets, 'default', lambda: assets)
    raw = real_earth.foundation(True)['bytes']
    metadata = json.loads(assets.read('assets/reference/' + real_earth.BUNDLE.replace('.npz', '.json'))[0])
    assert hashlib.sha256(raw).hexdigest() == metadata['sha256']
    with np.load(io.BytesIO(raw), allow_pickle=False) as archive:
        assert str(archive['license']) == metadata['license'] == 'CC0-1.0'
        assert str(archive['dataset']) == metadata['dataset']
        assert str(archive['source']) == metadata['source']
        elevation = archive['elevation']
    assert elevation.shape == (720, 1440) and elevation.dtype == np.int16
    assert elevation[int((90 - 28) * 4), int((180 + 86) * 4)] > 2000
    assert elevation[360, 160] < -1000
    with np.load(io.BytesIO(real_earth._asset('earth-physical-names.npz'))) as archive:
        assert set(json.loads(str(archive['names']))) == {'ranges', 'deserts', 'waters', 'oceans', 'rivers', 'lakes'}

    from world.observed_earth import MANIFEST, open_bundle
    manifest = json.loads(real_earth._asset(MANIFEST))
    assert {r['id'] for r in manifest['sources']} == {
        'terraclimate', 'noaa_normals', 'koppen', 'modis', 'hydrolakes', 'swbd', 'sword', 'natural_earth'}
    assert manifest['bundle']['bytes'] < 45_000_000
    with open_bundle() as archive:
        packing = {'schema_version', 'width', 'height', 'temp_scale', 'temp_offset',
                   'precip_scale', 'nodata_temperature', 'nodata_precipitation'}
        assert set(archive.files) == set(manifest['assets']) | packing
        assert archive['lake_subcells'].shape == (4,720,1440)
        assert archive['quick_lake_subcells'].shape == (4,360,720)


@pytest.mark.parametrize(('tier', 'mode', 'width'), [('quick', 'named', 720), ('full', 'generated', 1440), ('full', 'observed', 1440)])
def test_routes_build_on_the_same_ground_and_real_planet(tmp_path, monkeypatch, tier, mode, width):
    captured = []
    monkeypatch.setattr(job_runners, 'run_generation', lambda _handle, spec: captured.append(spec))
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))

    def launch(job):
        assert job.memory_estimate_bytes == real_earth.build_cost(tier, 'standard')['peak_bytes']
        job.runner(None)
        return {'world_id': job.world_id}, 200

    request = {'tier': tier, 'seed': 42}
    if mode == 'observed':
        request.update(earth_mode='observed', physical_names=False)
    if mode == 'generated':
        request['physical_names'] = False
    response = jobs.post_real_earth(request, {'worlds_root': lambda: str(tmp_path), 'launch': launch})
    assert response.status == 200
    spec, = captured
    assert spec.atlas_options['projection'] == 'equirectangular' and not spec.atlas
    assert spec.terrain_bytes == (ASSETS / real_earth.BUNDLE).read_bytes()
    cfg = job_runners.compose_config(spec, spec.out_dir)[0]
    cfg, _ = enforce_studio_quality(cfg, tier=tier)
    assert (cfg.width, cfg.height, cfg.real_earth) == (width, width // 2, mode)
    assert cfg.terrain_ground == 'as_supplied' and cfg.terrain_source_sea_level_m == cfg.sea_level_m == 0
    assert (cfg.radius_km, cfg.axial_tilt_deg, cfg.day_length_hours) == (6371, 23.44, 24)
    assert cfg.civilisation == 'full' and cfg.glaciation_enabled and cfg.glacial_history_strength == 1
    assert cfg.fantasy_enabled == (mode != "observed")
    assert earth_reference.is_earthlike(cfg)
    assert spec.world_brief is None and spec.nation_brief is None


def test_original_world_config_remains_current_without_an_earth_choice(tmp_path):
    from world.config import CONFIG, write_world_config, load_saved_config
    record = write_world_config(tmp_path, CONFIG)
    assert 'real_earth' not in record
    cfg, migration = load_saved_config(record)
    assert cfg.real_earth == '' and migration['is_current']


def test_full_cost_is_available_without_building_and_rechecked_before_launch(monkeypatch):
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    quick, full = [jobs.post_real_earth({'tier': t, 'estimate_only': True}, {}).body['cost']
                   for t in ('quick', 'full')]
    assert full['peak_bytes'] > quick['peak_bytes'] and full['seconds'] > quick['seconds']
    assert full['seconds'] >= 506 and quick['seconds'] >= 112
    assert full['peak_bytes'] >= 8615795712 and quick['peak_bytes'] >= 3425846272
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (quick['peak_bytes'], 32 << 30))
    refused = jobs.post_real_earth({'tier': 'full'}, {})
    assert refused.status == 409 and refused.body['cost']['smaller'] == 'Choose Quick Earth.'
    for request in ({'tier': 'sketch'}, {'tier': 'full', 'physical_names': 'yes'}):
        assert jobs.post_real_earth(request, {}).status == 400


def test_estimate_uses_this_machines_earth_history(monkeypatch):
    from world import build_history
    from world.build_stamp import current_stamp
    work = {'source_kind': 'real_earth', 'machine': build_history.timing_machine(),
            'generator': current_stamp(), 'memory_profile': 'standard', 'build_kind': 'generation'}
    row = {'tier': 'full', 'seconds': 3000, 'workload': work}
    monkeypatch.setattr(build_history, 'load', lambda: [row, dict(row, workload='old format')])
    assert real_earth.build_cost('full', 'standard')['seconds'] == 3600
    row['workload'] = dict(work, source_kind='procedural')
    assert real_earth.build_cost('full', 'standard')['seconds'] < 3600


def test_physical_labels_require_matching_geography_and_leave_peoples_generated():
    measured = {records: [] for _, records, _ in FEATURE_LISTS}
    named = {bucket: {} for bucket, _, _ in FEATURE_LISTS}
    named.update(etymology={}, rivers_far={}, cities={'C1': 'Our hearth'}, realms={'C1': 'Our realm'},
                 peoples={'C1': 'Our people'}, ocean_sites=[], water_sites=[], lake_sites=[])
    grid = SimpleNamespace(w=1440, h=720)
    with np.load(ASSETS / 'earth-physical-names.npz') as ref:
        labels = json.loads(str(ref['names']))
        samples = [('waters', 'Mediterranean Sea'), ('ranges', 'Andes'), ('lakes', 'Huron'),
                   ('oceans', 'Pacific Ocean'), ('rivers', 'Nile'), ('deserts', 'Sahara')]
        for bucket, label in samples:
            _, records, prefix = next(row for row in FEATURE_LISTS if row[0] == bucket)
            rr, cc = np.nonzero(ref[bucket] == labels[bucket].index(label))
            index = len(rr) // 2
            point = {'row': int(rr[index]), 'col': int(cc[index])}
            measured[records].append(point)
            key = prefix + '1'
            named[bucket][key] = 'Generated'
            named['etymology'][bucket] = {key: {'name': 'Generated'}}
            sites = {'oceans': 'ocean_sites', 'waters': 'water_sites', 'lakes': 'lake_sites'}.get(bucket)
            if sites:
                named[sites].append(dict(point, name='Generated'))
            if bucket == 'rivers':
                trace = rr[index-2:index+3] * grid.w + cc[index-2:index+3]
        measured['deserts'].append({'row': 360, 'col': 160})
        named['deserts']['D2'] = 'Unmatched'
    real_earth.name_features(grid, measured, SimpleNamespace(rivers=[{'path': trace}]), named)
    for bucket, label in samples:
        assert label in named[bucket].values()
        assert not named['etymology'][bucket]
    assert named['lake_sites'][0]['name'] == 'Huron'
    assert named['deserts']['D2'] == 'Unmatched'
    assert [named[k]['C1'] for k in ('cities', 'realms', 'peoples')] == ['Our hearth', 'Our realm', 'Our people']
