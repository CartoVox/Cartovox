"""Real Earth's named regions through the region-world path (K5b)."""
from pathlib import Path

import pytest

from studio_routes import jobs
from world import earth_regions, job_runners, real_earth

ASSETS = Path(__file__).resolve().parents[1] / 'web/assets/reference'


def test_every_named_region_is_a_region_map_size():
    ids = [row['id'] for row in earth_regions.REGIONS]
    first = ids.index(earth_regions.FIRST_COUNTRY)
    assert ids[:first] == ['europe', 'africa', 'asia', 'north-america', 'south-america',
                           'oceania', 'antarctica', 'mediterranean']
    assert ids[first:] == ['southern-scandinavia', 'scandinavia', 'iceland', 'british-isles', 'france',
                           'central-europe', 'iberia', 'italy', 'balkans', 'anatolia', 'egypt-levant',
                           'india', 'southeast-asia', 'japan', 'new-zealand', 'caribbean']
    for row in earth_regions.region_rows():
        region = earth_regions.named(row['id'])
        assert region['name'] == row['name']
        assert 10 <= min(region['width_km'], region['height_km'])
        assert max(region['width_km'], region['height_km']) <= 8000
        assert earth_regions.size(region)['unit'] == 'km'
        assert earth_regions.label(region).endswith(' km')


def test_a_drawn_box_becomes_a_region_and_bad_boxes_are_refused():
    region = earth_regions.drawn_box({'west': -10, 'south': 36, 'east': 30, 'north': 60})
    assert region['id'] == 'box' and region['name'] == 'Drawn region'
    assert (region['lat'], region['lon']) == (48.0, 10.0)
    assert 2500 < region['width_km'] < 3200
    with pytest.raises(earth_regions.EarthRegionError):
        earth_regions.drawn_box({'west': 10, 'south': 36, 'east': -10, 'north': 60})
    with pytest.raises(earth_regions.EarthRegionError):
        earth_regions.drawn_box({'west': 0, 'south': 20, 'east': 1, 'north': 20.01})
    with pytest.raises(earth_regions.EarthRegionError):
        earth_regions.clean({'region': 'atlantis'})
    with pytest.raises(earth_regions.EarthRegionError):
        earth_regions.clean({'region': 'box', 'box': {'west': 170, 'south': -10,
                                                      'east': -170, 'north': 10}})


def test_the_quote_covers_the_host_and_the_region(monkeypatch):
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    monkeypatch.setattr('world.region_maps.machine_room', lambda *_a, **_k: {
        'disk_free_bytes': 32 << 30, 'disk_total_bytes': 64 << 30,
        'memory_available_bytes': 32 << 30, 'memory_total_bytes': 32 << 30, 'cpus': 8})
    europe = earth_regions.named('europe')
    quick = earth_regions.quote(europe, 'quick', 'standard', room=(32 << 30, 32 << 30))
    full = earth_regions.quote(europe, 'full', 'standard', room=(32 << 30, 32 << 30))
    assert full['seconds'] > quick['seconds']
    assert full['peak_bytes'] >= 10 << 30 and quick['peak_bytes'] >= 4 << 30
    assert quick['fits'] is True and full['fits'] is True


@pytest.mark.parametrize('tier', ['quick', 'full'])
@pytest.mark.parametrize('mode', ['simulated', 'observed'])
@pytest.mark.parametrize('region', ['europe', 'box'])
def test_the_host_route_builds_real_earth_and_keeps_the_region_record(tmp_path, monkeypatch, tier, mode, region):
    captured = []
    monkeypatch.setattr(job_runners, 'run_generation', lambda _handle, spec: captured.append(spec))
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    monkeypatch.setattr('world.region_maps.machine_room', lambda *_a, **_k: {
        'disk_free_bytes': 32 << 30, 'disk_total_bytes': 64 << 30,
        'memory_available_bytes': 32 << 30, 'memory_total_bytes': 32 << 30, 'cpus': 8})

    def launch(job):
        job.runner(None)
        return {'world_id': job.world_id}, 200

    context = {'worlds_root': lambda: str(tmp_path), 'launch': launch}
    body = {'tier': tier, 'earth_mode': mode, 'region': region, 'seed': 42}
    if region == 'box':
        body['box'] = {'west': -10, 'east': 22.5, 'south': 36, 'north': 60}
    response = jobs.post_real_earth(body, context)
    assert response.status == 200
    assert response.body['world_id'] and response.body['region']['id'] == region
    spec, = captured
    assert spec.terrain_bytes == (ASSETS / real_earth.BUNDLE).read_bytes()
    assert spec.atlas is False and spec.atlas_options['projection'] == 'equirectangular'
    cfg = job_runners.compose_config(spec, spec.out_dir)[0]
    assert cfg.real_earth == ('observed' if mode == 'observed' else 'named')
    assert cfg.fantasy_enabled == (mode == 'simulated')
    record = spec.manifest_extras['region_world']
    assert record['real_earth']['tier'] == tier
    assert record['real_earth']['physical_names'] is True
    assert record['real_earth'].get('earth_mode', 'simulated') == mode
    assert record['region'] is None
    if region == 'europe':
        assert record['size']['width_km'] == 5000 and record['brief'] == 'Europe'
    else:
        assert record['earth_extent'] == {'kind': 'rectangle', **body['box']}


def test_a_region_estimate_does_not_launch_and_prefers_quick_when_full_cannot_fit(monkeypatch):
    launched = []
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    monkeypatch.setattr('world.region_maps.machine_room', lambda *_a, **_k: {
        'disk_free_bytes': 32 << 30, 'disk_total_bytes': 64 << 30,
        'memory_available_bytes': 32 << 30, 'memory_total_bytes': 32 << 30, 'cpus': 8})
    monkeypatch.setattr(jobs, '_launch', lambda _context, job: launched.append(job))
    response = jobs.post_real_earth({'tier': 'full', 'region': 'africa', 'estimate_only': True},
                                    {'worlds_root': lambda: '/tmp'})
    assert response.status == 200 and response.body['cost']['fits'] is True and not launched
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (5 << 30, 32 << 30))
    refused = jobs.post_real_earth({'tier': 'full', 'region': 'africa'},
                                   {'worlds_root': lambda: '/tmp'})
    assert refused.status == 409 and str(refused.body['cost']['smaller']).startswith('Choose Quick Earth')
    for request in ({'tier': 'quick', 'region': 'atlantis'},
                    {'tier': 'quick', 'region': 'box'},
                    {'tier': 'quick', 'region': 'europe', 'physical_names': 'yes'}):
        assert jobs.post_real_earth(request, {'worlds_root': lambda: '/tmp'}).status == 400


def test_the_preview_is_earth_as_a_small_equirectangular_png():
    import io
    from PIL import Image
    from studio_routes import earth
    response = earth.get_preview({'width': ['720']})
    assert response.content_type == 'image/png'
    with Image.open(io.BytesIO(response.body)) as image:
        assert image.size == (720, 360)
    small = earth.get_preview({'width': ['100']})
    with Image.open(io.BytesIO(small.body)) as image:
        assert image.size == (180, 90)


def test_the_missing_names_are_never_a_silent_region(tmp_path, monkeypatch):
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    monkeypatch.setattr('world.region_maps.machine_room', lambda *_a, **_k: {
        'disk_free_bytes': 32 << 30, 'disk_total_bytes': 64 << 30,
        'memory_available_bytes': 32 << 30, 'memory_total_bytes': 32 << 30, 'cpus': 8})
    response = jobs.post_real_earth({'tier': 'quick', 'region': 'box',
                                     'box': {'west': -10, 'south': 36, 'east': 30, 'north': 60},
                                     'estimate_only': True}, {'worlds_root': lambda: str(tmp_path)})
    assert response.status == 200 and response.body['cost']['fits'] is True
    assert earth_regions.clean({'region': 'box', 'box': {'west': -10, 'south': 36,
                                                          'east': 30, 'north': 60}})['id'] == 'box'


def test_profile_reaches_host_and_region_workers(tmp_path, monkeypatch):
    from world import region_maps
    from world.manifest import ensure_manifest, update_manifest

    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    captured = []
    monkeypatch.setattr(job_runners, 'run_generation', lambda _, spec: captured.append(spec))

    def launch(job):
        job.runner(None)
        return {'world_id': job.world_id}, 200

    body = {'region': 'europe', 'tier': 'quick', 'memory_profile': 'low_memory'}
    context = {'worlds_root': lambda: str(tmp_path), 'launch': launch}
    estimate = jobs.post_real_earth({**body, 'estimate_only': True}, context)
    assert estimate.body['cost']['stages']['region_workers'] == 1
    assert jobs.post_real_earth(body, context).status == 200
    spec, = captured
    assert spec.memory_profile == 'low_memory'
    ensure_manifest(str(tmp_path), world_id='test', seed=42)
    update_manifest(str(tmp_path), {**spec.manifest_extras, 'memory_profile': spec.memory_profile})
    assert region_maps.machine_room(str(tmp_path))['cpus'] == 1
    assert jobs.post_real_earth({**body, 'tier': 'full'}, context).status == 400


def test_drawn_extent_and_disk_are_checked_before_the_host(tmp_path, monkeypatch):
    from world import region_maps
    box = {'west': -14, 'east': 25, 'south': 62, 'north': 70}
    region = earth_regions.drawn_box(box)
    assert earth_regions.extent(region) == {'kind': 'rectangle', **box}
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    monkeypatch.setattr(region_maps, 'machine_room', lambda path: {
        'disk_free_bytes': 1024, 'disk_total_bytes': 32 << 30, 'cpus': 8})
    response = jobs.post_real_earth({'region': 'box', 'box': box, 'tier': 'quick'},
                                    {'worlds_root': lambda: str(tmp_path)})
    assert response.status == 409 and response.body['refused']
    assert 'disk' in response.body['error'] and response.body['i18n']['error']


def test_foreign_mode_and_missing_observations_cannot_build_simulated_ground(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'world.observed_earth', None)
    body = {'tier': 'quick', 'region': 'europe'}
    assert jobs.post_real_earth({**body, 'earth_mode': 'other'}, {}).status == 400
    unavailable = jobs.post_real_earth({**body, 'earth_mode': 'observed'}, {})
    assert unavailable.status == 409 and unavailable.body['i18n']['error']


@pytest.mark.parametrize("tier", ["quick", "full"])
def test_every_preset_quotes_its_measured_two_stages(tier, monkeypatch):
    from world import region_maps
    from world.transport_kernel import available

    rows = earth_regions.REGION_MEASUREMENTS[tier]
    # The country-sized windows quote the planner alone, as a drawn box does.
    ids = [row['id'] for row in earth_regions.REGIONS]
    assert set(rows) == set(ids[:ids.index(earth_regions.FIRST_COUNTRY)])
    for key in ids[ids.index(earth_regions.FIRST_COUNTRY):]:
        quote = earth_regions.quote(earth_regions.named(key), tier, 'standard', host={
            'seconds': 100, 'peak_bytes': 4 << 30, 'available_bytes': 24 << 30, 'total_bytes': 32 << 30})
        assert quote['fits'] and quote['stages']['region_seconds'] > 0
    room = (24 << 30, 32 << 30)
    monkeypatch.setattr(region_maps, 'machine_room', lambda *_: {'cpus': 24})
    host = {'seconds': 100, 'peak_bytes': 4 << 30, 'available_bytes': room[0], 'total_bytes': room[1]}
    host_seconds = 100 if available() else earth_regions.FALLBACK_HOST[tier][0]
    for key, run in rows.items():
        quote = earth_regions.quote(earth_regions.named(key), tier, 'standard', host=host)
        stages = quote['stages']
        assert stages['host_seconds'] == host_seconds
        assert stages['region_peak_bytes'] > 0 and stages['region_disk_bytes'] > 0
        assert quote['seconds'] == pytest.approx(host_seconds + stages['region_seconds'], abs=.11)
        assert quote['peak_bytes'] == max(stages['host_peak_bytes'], stages['region_peak_bytes']) + (256 << 20)
        if tier == 'quick':  # The Quick benchmark used this reference room.
            assert stages['region_seconds'] == pytest.approx(run.seconds, abs=.1)
            assert stages['region_peak_bytes'] / 2**30 == pytest.approx(run.peak_gib, abs=.01)
