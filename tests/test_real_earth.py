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
        buckets = set(json.loads(str(archive['names'])))
        assert {'ranges', 'deserts', 'waters', 'oceans', 'rivers', 'lakes', 'continents',
                'peaks', 'regions', 'islands', 'capes', 'glaciers'} <= buckets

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


def _grid():
    from world.sphere import Grid
    return Grid(360, 180, 6371.0)


def _reference(**overrides):
    """A small synthetic Natural Earth archive, shaped like the packaged one."""
    import numpy as np
    names = {
        'continents': ['', 'Real Continent'], 'oceans': ['', 'Real Ocean'],
        'waters': ['', 'Real Sea'], 'ranges': ['', 'Real Range'],
        'lakes': ['', 'Real Lake'], 'deserts': ['', 'Real Desert'],
        'rivers': ['', 'Real River'], 'peaks': ['', 'Real Peak'],
        'regions': ['', 'Real Plateau'],
    }
    kinds = {bucket: [''] * len(rows) for bucket, rows in names.items()}
    kinds['waters'][1] = 'sea'
    kinds['lakes'][1] = 'lake'
    kinds['regions'][1] = 'plateau'
    masks = {bucket: np.zeros((180, 360), dtype=np.uint16) for bucket in names}
    out = {'names': names, 'kinds': kinds, 'masks': masks, 'river_mouths': None,
           'peak_elevations': [0], 'peak_ranges': [0]}
    out.update(overrides)
    return out


def _named():
    return {'continents': {}, 'oceans': {}, 'waters': {}, 'ranges': {}, 'lakes': {},
            'deserts': {}, 'rivers': {}, 'cities': {'C1': 'Our hearth'},
            'realms': {'C1': 'Our realm'}, 'peoples': {'C1': 'Our people'},
            'etymology': {bucket: {} for bucket in
                          ('continents', 'oceans', 'waters', 'ranges', 'lakes', 'deserts', 'rivers')},
            'rivers_far': {}, 'ocean_sites': [], 'water_sites': [], 'lake_sites': []}


def _range(row, col, cells):
    return {'row': row, 'col': col, 'summit': {'row': row, 'col': col},
            'max_elev_m': 7000.0, 'cells': np.asarray(cells, dtype=np.int32)}


def test_physical_labels_match_by_overlap_and_leave_peoples_generated():
    import numpy as np
    reference = _reference()
    reference['masks']['ranges'][90:93, 180:183] = 1
    reference['masks']['lakes'][100:104, 200:204] = 1
    reference['masks']['deserts'][110:116, 220:226] = 1
    reference['masks']['waters'][120:124, 240:244] = 1
    reference['masks']['oceans'][130:134, 260:264] = 1
    reference['masks']['continents'][140:150, 280:290] = 1
    measured = {'mountain_ranges': [_range(91, 181, [[90, 180], [91, 181], [92, 182]])],
                'lakes': [{'row': 102, 'col': 202, 'cells': np.array([[101, 201], [102, 202]])}],
                'deserts': [{'row': 113, 'col': 223, 'cells': np.array([[112, 222], [113, 223]])}],
                'water_bodies': [{'row': 122, 'col': 242, 'kind': 'sea',
                            'cells': np.array([[121, 241], [122, 242]])}],
                'ocean_sites': [{'row': 132, 'col': 262}],
                'landmasses': [{'row': 145, 'col': 285, 'cells': np.array([[144, 284], [145, 285]])}],
                'rivers': []}
    named = _named()
    for bucket, key in (('ranges', 'M1'), ('lakes', 'K1'), ('deserts', 'D1'), ('waters', 'W1'),
                        ('oceans', 'O1'), ('continents', 'L1')):
        named[bucket][key] = 'Generated'
        named['etymology'][bucket][key] = {'name': 'Generated'}
    named['ocean_sites'] = [{'row': 132, 'col': 262, 'name': 'Generated'}]
    named['water_sites'] = [{'row': 122, 'col': 242, 'name': 'Generated'}]
    named['lake_sites'] = [{'row': 102, 'col': 202, 'name': 'Generated'}]
    real_earth.name_features(_grid(), measured, SimpleNamespace(rivers=[]), named, reference=reference)
    assert named['ranges']['M1'] == 'Real Range'
    assert named['lakes']['K1'] == 'Real Lake'
    assert named['deserts']['D1'] == 'Real Desert'
    assert named['waters']['W1'] == 'Real Sea'
    assert named['oceans']['O1'] == 'Real Ocean'
    assert named['continents']['L1'] == 'Real Continent'
    assert named['lake_sites'][0]['name'] == 'Real Lake'
    assert named['water_sites'][0]['name'] == 'Real Sea'
    assert named['ocean_sites'][0]['name'] == 'Real Ocean'
    for bucket in ('ranges', 'lakes', 'deserts', 'waters', 'oceans', 'continents'):
        assert named['etymology'][bucket] == {}
    assert [named[k]['C1'] for k in ('cities', 'realms', 'peoples')] == [
        'Our hearth', 'Our realm', 'Our people']


def test_a_feature_one_cell_off_still_matches_its_real_name():
    import numpy as np
    reference = _reference()
    reference['masks']['ranges'][90:93, 180:183] = 1
    measured = {'mountain_ranges': [_range(89, 179, [[89, 179], [90, 180], [91, 181]])],
                'lakes': [], 'deserts': [], 'water_bodies': [], 'ocean_sites': [],
                'landmasses': [], 'rivers': []}
    named = _named()
    named['ranges']['M1'] = 'Generated'
    real_earth.name_features(_grid(), measured, SimpleNamespace(rivers=[]), named, reference=reference)
    assert named['ranges']['M1'] == 'Real Range'


def test_two_features_cannot_take_one_real_name():
    import numpy as np
    reference = _reference()
    reference['masks']['ranges'][90:93, 180:183] = 1
    cells = np.array([[90, 180], [91, 181], [92, 182]])
    measured = {'mountain_ranges': [_range(91, 181, cells), _range(91, 181, cells)],
                'lakes': [], 'deserts': [], 'water_bodies': [], 'ocean_sites': [],
                'landmasses': [], 'rivers': []}
    named = _named()
    named['ranges'].update({'M1': 'Generated', 'M2': 'Generated'})
    real_earth.name_features(_grid(), measured, SimpleNamespace(rivers=[]), named, reference=reference)
    assert named['ranges']['M1'] == 'Real Range'
    assert named['ranges']['M2'] == 'Generated'


def test_a_river_needs_both_the_real_valley_and_the_real_mouth():
    import numpy as np
    reference = _reference()
    reference['masks']['rivers'][99, 50:311] = 1
    mouths = np.zeros((180, 360), dtype=np.uint16)
    mouths[100, 309] = 1
    reference['river_mouths'] = mouths
    path = np.array([101 * 360 + col for col in range(50, 311)])
    measured = {'rivers': [{'row': 101, 'col': 180}], 'mountain_ranges': [], 'lakes': [],
                'deserts': [], 'water_bodies': [], 'ocean_sites': [], 'landmasses': []}
    named = _named()
    named['rivers']['R1'] = 'Generated'
    named['etymology']['rivers']['R1'] = {'name': 'Generated'}
    real_earth.name_features(_grid(), measured,
                             SimpleNamespace(rivers=[{'path': path, 'mouth': 101 * 360 + 309}]),
                             named, reference=reference)
    assert named['rivers']['R1'] == 'Real River'
    named = _named()
    named['rivers']['R1'] = 'Generated'
    real_earth.name_features(_grid(), measured,
                             SimpleNamespace(rivers=[{'path': path, 'mouth': 150 * 360 + 50}]),
                             named, reference=reference)
    assert named['rivers']['R1'] == 'Generated'


def test_a_summit_takes_the_principal_peak_of_its_real_range():
    import numpy as np
    reference = _reference(peak_elevations=[0, 8848, 8611], peak_ranges=[0, 1, 1])
    reference['names']['peaks'] = ['', 'Mount Everest', 'K2']
    reference['kinds']['peaks'] = ['', 'mountain', 'mountain']
    reference['masks']['peaks'][89:91, 179:181] = 1
    reference['masks']['peaks'][88, 180] = 2
    named = _named()
    named['ranges']['M1'] = 'Himalayas'
    named['peaks'] = {'S1': 'Generated'}
    named['etymology']['peaks'] = {'S1': {'name': 'Generated'}}
    named['peak_sites'] = [{'id': 'S1', 'row': 90, 'col': 180, 'name': 'Generated'}]
    measured = {'mountain_ranges': [_range(90, 180, [[90, 180]])], 'lakes': [], 'deserts': [],
                'water_bodies': [], 'ocean_sites': [], 'landmasses': [], 'rivers': []}
    real_earth.name_peaks(_grid(), measured, named, reference=reference)
    assert named['peaks']['S1'] == 'Mount Everest'
    assert named['peak_sites'][0]['name'] == 'Mount Everest'
    assert named['etymology']['peaks'] == {}


def test_a_region_takes_a_real_name_only_for_a_matching_landform():
    reference = _reference()
    reference['masks']['regions'][90:93, 180:183] = 1
    regions = [{'id': 'phys_0001', 'name': 'Generated', 'landform': 'plateau'},
               {'id': 'phys_0002', 'name': 'Generated', 'landform': 'basin'}]
    anchors = {'phys_0001': (91, 181), 'phys_0002': (91, 182)}
    named = _named()
    real_earth.name_regions(_grid(), regions, anchors, named, reference=reference)
    assert regions[0]['name'] == 'Real Plateau'
    assert regions[1]['name'] == 'Generated'
    assert named['real_earth_names']['regions'] == 1


def test_credit_counts_what_is_real_and_says_what_is_invented():
    text = real_earth.credit({'real_earth_names': {'oceans': 5, 'waters': 12, 'ranges': 17}})
    assert text.startswith('Real names: 5 oceans, 12 seas, gulfs and straits, 17 mountain ranges')
    assert 'nations and cities are invented' in text
    assert 'Natural Earth' in text


def test_fit_earth_previews_and_launches_the_chosen_grid(tmp_path, monkeypatch):
    from types import SimpleNamespace
    gib = 1024 ** 3
    captured = []
    monkeypatch.setattr(job_runners, 'run_generation', lambda _handle, spec: captured.append(spec))
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (64 * gib, 64 * gib))
    monkeypatch.setattr('world.region_maps.machine_room', lambda *_a, **_k: {
        'disk_free_bytes': 128 * gib, 'disk_total_bytes': 256 * gib,
        'memory_available_bytes': 64 * gib, 'memory_total_bytes': 64 * gib,
        'cpus': 18})
    from world import read_caches
    monkeypatch.setattr(read_caches, 'room_for_work', lambda: (64 * gib, 64 * gib))

    from world.config import CONFIG
    from world.generation_preflight import fit_grid
    budget = 16 * gib
    chosen = fit_grid(CONFIG, budget_bytes=budget)
    preview = jobs.post_real_earth(
        {'tier': 'fit', 'fit_budget_bytes': budget, 'estimate_only': True}, {})
    assert preview.status == 200
    fit = preview.body['fit']
    assert (fit['width'], fit['height']) == (chosen['width'], chosen['height'])
    assert fit['resampled'] is (chosen['width'] > 1440)
    assert preview.body['cost']['peak_bytes'] == fit['estimate_bytes']

    def launch(job):
        job.runner(None)
        return {'world_id': job.world_id}, 200

    response = jobs.post_real_earth(
        {'tier': 'fit', 'fit_budget_bytes': budget, 'seed': 42},
        {'worlds_root': lambda: str(tmp_path), 'launch': launch})
    assert response.status == 200
    spec, = captured
    assert spec.fit_grid == (chosen['width'], chosen['height'])
    assert spec.tier == chosen['base_tier']
    assert spec.manifest_extras['fit_memory']['resampled'] is (chosen['width'] > 1440)


def _basin_river_world():
    """A real river along row 100 to a mouth at column 150, east of which is
    sea. The simulated big river runs the real valley, crosses a lake mid-course
    and meanders five rows south of the valley for most of its lowest stretch;
    a small coastal river two rows off the real line reaches the sea beside
    the real mouth in a basin of its own."""
    import numpy as np
    w = 360
    reference = _reference()
    reference['masks']['rivers'][100, 50:151] = 1
    mouths = np.zeros((180, 360), dtype=np.uint16)
    mouths[100, 150] = 1
    reference['river_mouths'] = mouths
    land = np.zeros((180, 360), dtype=bool)
    land[:, :152] = True
    basins = np.full((180, 360), 9, dtype=np.int32)
    basins[90:111, 40:152] = 1
    basins[102:104, 144:152] = 2
    lake_id = np.full((180, 360), -1, dtype=np.int32)
    lake_id[99:102, 100:110] = 7
    upper = [100 * w + col for col in range(50, 100)]
    lower = ([105 * w + col for col in range(110, 143)]
             + [row * w + 143 for row in range(105, 99, -1)]
             + [100 * w + col for col in range(144, 152)])
    small = [102 * w + col for col in range(145, 152)]
    rivers = [{'path': np.array(lower), 'mouth': 100 * w + 152},
              {'path': np.array(small), 'mouth': 102 * w + 152},
              {'path': np.array(upper), 'mouth': 100 * w + 100}]
    big = {'key': 100 * w + 151, 'members': [2, 0], 'path': rivers[0]['path'],
           'mouth': 100 * w + 152, 'drainage_km2': 900000.0, 'terminal_kind': 'ocean',
           'terminal_lake_id': -1, 'through_lakes': [7], 'flows_into': -1}
    little = {'key': 102 * w + 151, 'members': [1], 'path': rivers[1]['path'],
              'mouth': 102 * w + 152, 'drainage_km2': 9000.0, 'terminal_kind': 'ocean',
              'terminal_lake_id': -1, 'through_lakes': [], 'flows_into': -1}
    measured = {'rivers': [{'row': 105, 'col': lower[len(lower) // 2] % w},
                           {'row': 102, 'col': small[len(small) // 2] % w}],
                'mountain_ranges': [], 'lakes': [], 'deserts': [], 'water_bodies': [],
                'ocean_sites': [], 'landmasses': []}
    measured['rivers'][0]['row'] = lower[len(lower) // 2] // w
    hydrology = SimpleNamespace(rivers=rivers, river_courses=[big, little], land=land,
                                drainage_basin_id=basins, lake_id=lake_id)
    return reference, measured, hydrology


def test_a_river_through_a_lake_with_a_wandering_lowest_stretch_takes_its_basins_name():
    """CZ6: the valley vote on the lowest stretch alone missed the Amazon,
    Congo and Nile. The whole course, its lakes counted, keeps to the real
    river, the real river lies in its basin and it reaches the real mouth."""
    reference, measured, hydrology = _basin_river_world()
    named = _named()
    named['rivers'].update({'R1': 'Generated', 'R2': 'Small'})
    named['etymology']['rivers']['R1'] = {'name': 'Generated'}
    real_earth.name_features(_grid(), measured, hydrology, named, reference=reference)
    assert named['rivers'] == {'R1': 'Real River', 'R2': 'Small'}
    assert named['etymology']['rivers'] == {}
    assert named['real_earth_names']['rivers'] == 1


def test_a_small_coastal_river_beside_the_real_mouth_never_takes_the_big_name():
    """The small river is all in the valley of the real river's last cells and
    ends at its mouth (the old valley vote would name it), but the real river
    is not in its basin."""
    reference, measured, hydrology = _basin_river_world()
    hydrology.river_courses = hydrology.river_courses[1:]
    named = _named()
    named['rivers'].update({'R1': 'Generated', 'R2': 'Small'})
    real_earth.name_features(_grid(), measured, hydrology, named, reference=reference)
    assert named['rivers'] == {'R1': 'Generated', 'R2': 'Small'}
    # Without basins (a stand-in hydrology) the valley vote still applies.
    named = _named()
    named['rivers'].update({'R1': 'Generated', 'R2': 'Small'})
    real_earth.name_features(_grid(), measured, SimpleNamespace(rivers=hydrology.rivers),
                             named, reference=reference)
    assert named['rivers'] == {'R1': 'Generated', 'R2': 'Real River'}
