"""Low memory pins work size even when Advanced asks for a much larger grid."""
from dataclasses import replace
from unittest.mock import patch

import pytest

from world.config import CONFIG
from world.generation_preflight import preflight, make_choices
from world.low_memory import BOUNDS, normalize, resolve, validate_run


def test_profile_bounds_storage_and_render_size_but_keeps_the_world_parameters():
    source = replace(CONFIG, width=5760, height=2880, climate_samples_per_year=12,
                     data_map_detail_scale=4, globe_size=2000, seed=123, axial_tilt_deg=65)
    result, corrections = resolve(source, 'low_memory')
    assert all(getattr(result, key) == value for key, value in BOUNDS.items())
    assert result.seed == 123 and result.axial_tilt_deg == 65
    assert result.radius_km == source.radius_km
    assert {'width', 'height', 'climate_samples_per_year', 'data_map_detail_scale'} <= set(corrections)
    unchanged, corrections = resolve(source, 'standard')
    assert unchanged is source and corrections == {}


@pytest.mark.parametrize('value', ['huge', 'fast', True, {}, 4])
def test_unknown_profiles_are_not_silently_selected(value):
    with pytest.raises(ValueError, match='Standard or Low memory'):
        normalize(value)


@pytest.mark.parametrize('tier,atlas', [('full', False), ('sketch', False), ('quick', True)])
def test_incompatible_runs_fail_before_a_world_is_created(tier, atlas):
    with pytest.raises(ValueError, match='plates deferred'):
        validate_run('low_memory', tier=tier, atlas=atlas)


def test_preflight_offers_profile_on_8gb_and_quotes_the_bounded_grid(monkeypatch, tmp_path):
    from world import generation_preflight as gp
    samples = []
    original = gp.time_estimate
    def quote(*args, **kwargs):
        samples.append(kwargs['samples_per_year'])
        return original(*args, **kwargs)
    monkeypatch.setattr(gp, 'time_estimate', quote)
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (3 * 1024**3, 8 * 1024**3))
    ordinary = preflight(cfg=CONFIG, tier='full', storage_path=tmp_path)
    assert ordinary['low_memory_profile']['offered'] and not ordinary['low_memory_profile']['active']
    chosen = preflight(cfg=CONFIG, tier='quick', memory_profile='low_memory', storage_path=tmp_path,
                       overrides={'width': 5760, 'height': 2880, 'climate_samples_per_year': 12},
                       width=2880, height=1440, samples_per_year=12)
    assert chosen['low_memory_profile']['active']
    assert chosen['shape']['grid']['width'] == 720 and chosen['shape']['grid']['height'] == 360
    assert samples[-1] == 4
    assert chosen['memory']['estimate_bytes'] < 4_000_000_000
    choices = make_choices(cfg=CONFIG, overrides={'width': 5760}, memory_profile='low_memory', storage_path=tmp_path)
    assert choices['quick']['memory'] == chosen['memory']['estimate_text']
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (12 * 1024**3, 16 * 1024**3))
    assert not preflight(cfg=CONFIG, tier='full')['low_memory_profile']['offered']


def test_http_launch_carries_profile_and_rejects_conflicting_inputs(tmp_path):
    from test_studio_job_routes import _dispatch
    for body in [{'memory_profile': 'low_memory', 'tier': 'full', 'atlas': False},
                 {'memory_profile': 'low_memory', 'tier': 'quick', 'atlas': True},
                 {'memory_profile': 'unbounded', 'tier': 'quick', 'atlas': False}]:
        response, launcher = _dispatch(tmp_path, '/api/generate', body)
        assert response.status == 400 and not launcher.launches
    with patch('studio_routes.jobs.create_world_identity', return_value='world_profile'):
        response, launcher = _dispatch(tmp_path, '/api/generate', {
            'memory_profile': 'low_memory', 'tier': 'quick', 'atlas': False,
            'overrides': {'width': 5760}})
    assert response.status == 200
    with patch('world.job_runners.run_generation') as run:
        launcher.launches[0].runner('handle')
    spec = run.call_args.args[1]
    assert spec.memory_profile == 'low_memory' and spec.tier == 'quick' and not spec.atlas
    assert 0 < launcher.launches[0].memory_estimate_bytes < 4_000_000_000


def test_every_profile_declares_its_simulation_peak_not_only_low_memory(tmp_path):
    """Standard builds launched with no estimate, so their logs read
    "[memory] peak memory could not be estimated" on every machine."""
    from test_studio_job_routes import _dispatch
    from world.generation_preflight import tier_estimate_bytes
    with patch('world.plate_memory.machine_memory', lambda: (48 * 1024**3, 64 * 1024**3)), \
            patch('os.cpu_count', lambda: 8):
        with patch('studio_routes.jobs.create_world_identity', return_value='world_standard'):
            response, launcher = _dispatch(tmp_path, '/api/generate', {
                'memory_profile': 'standard', 'tier': 'full', 'atlas': False})
        assert response.status == 200
        declared = launcher.launches[0].memory_estimate_bytes
        assert declared == tier_estimate_bytes('full', 'standard') > 0
        # Standard solves seasons side by side in spare memory, and says it takes
        # the room; Low memory solves one at a time on its smaller grid.
        assert tier_estimate_bytes('quick', 'low_memory') < tier_estimate_bytes('quick', 'standard')


def test_checklist_rejects_a_profile_that_cannot_match_the_requested_run(tmp_path, monkeypatch):
    from studio_routes.creation import post_creation_checklist
    monkeypatch.setattr('studio_routes.creation.worlds_dir', lambda: str(tmp_path))
    response = post_creation_checklist({'memory_profile': 'low_memory', 'tier': 'full', 'atlas': False})
    assert response.status == 400


def test_recipe_retains_the_profile_and_rejects_an_incompatible_recipe():
    from world.world_recipe import normalise_recipe
    raw = {'kind': 'cartovox-world-recipe', 'schema_version': 1, 'seed': 3,
           'preset': 'balanced', 'tier': 'quick', 'atlas': False, 'memory_profile': 'low_memory'}
    result = normalise_recipe(raw)
    assert result['problems'] == [] and result['recipe']['memory_profile'] == 'low_memory'
    bad = normalise_recipe({**raw, 'atlas': True})
    assert bad['recipe'] is None and any('plates deferred' in problem for problem in bad['problems'])
    # Standard is every run that is not Low memory: an older recipe's Fast is the default.
    older = normalise_recipe({**raw, 'tier': 'full', 'memory_profile': 'fast'})
    assert older['problems'] == [] and older['recipe']['memory_profile'] == 'standard'


def test_packaged_measurement_is_valid_and_stale_or_failed_evidence_is_hidden(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from world import low_memory
    from world.build_stamp import current_stamp
    source = Path(__file__).resolve().parents[1] / 'assets/low-memory/measurement.json'
    assert low_memory.measured_status()['status'] in {'qualified', 'stale', 'over_budget', 'partial'}
    hashes = {'generate.py': 'test-source-hash'}
    monkeypatch.setattr(low_memory, 'source_identity', lambda: hashes)
    runtime = low_memory.runtime_identity()
    binding = low_memory.identity_sha256(hashes)
    complete = {'status': 'complete', 'source_unchanged': True, 'source_identity_sha256': binding,
                'profile': low_memory.PROFILE, 'bounds': dict(low_memory.BOUNDS), 'runtime': runtime}
    data = {'schema_version': 2, 'profile': low_memory.PROFILE, 'bounds': dict(low_memory.BOUNDS),
            'target_bytes': low_memory.LIMIT_BYTES, 'made_with': current_stamp(),
            'runtime': runtime,
            'source_hashes': hashes, 'source_identity_sha256': binding,
            'cold_process_runs': [dict(complete, preset=preset, seed=seed, peak_rss_bytes=2_000_000_000,
                                      grid=[720, 360], exit_code=0, missing_styles=[])
                                  for preset, seed in low_memory.REFERENCE_CASES],
            'integrated_run': dict(complete, server_high_water_plus_children_sampled_peak_bytes=3_400_000_000,
                                   scope='Source server and browser; no native hardware qualification.',
                                   sample_count=150, sample_access_errors=[])}
    local = tmp_path / 'measurement.json'
    monkeypatch.setattr('world.paths.resource_path', lambda *_a: local)
    def publish():
        local.write_text(json.dumps(data))
        return low_memory.measured_status()
    assert publish()['reference']['peak_bytes'] == 3_400_000_000
    runtime['platform'] = 'Windows-11-AMD64'
    runtime['architecture'] = 'AMD64'
    monkeypatch.setattr(low_memory, 'runtime_identity', lambda: runtime)
    assert 'Windows AMD64' in publish()['reference']['text']
    assert 'Apple Silicon' not in publish()['reference']['text']
    data['made_with'] = {'stale': True}
    assert publish()['status'] == 'stale'
    data['made_with'] = current_stamp()
    data['integrated_run']['status'] = 'partial'
    assert publish()['status'] == 'partial'
    data['integrated_run']['status'] = 'complete'
    data['cold_process_runs'][0]['source_unchanged'] = False
    assert publish()['reference'] is None
    data['cold_process_runs'][0]['source_unchanged'] = True
    data['cold_process_runs'][0]['peak_rss_bytes'] = low_memory.LIMIT_BYTES
    assert publish()['status'] == 'over_budget'
    data['cold_process_runs'][0]['peak_rss_bytes'] = 2_000_000_000
    # The figure belongs to the release: an installed (frozen) copy, a
    # different machine or a later edit to the source still quotes it ...
    monkeypatch.setattr(low_memory.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(low_memory, 'source_identity', lambda: {'generate.py': 'edited later'})
    monkeypatch.setattr(low_memory, 'runtime_identity', lambda: {'different': 'runtime'})
    assert publish()['status'] == 'qualified'
    monkeypatch.setattr(low_memory.sys, 'frozen', False)
    # ... and another version or generator epoch does not.
    data['made_with'] = dict(current_stamp(), app_version='0.0.1')
    assert publish()['status'] == 'stale'
    data['made_with'] = dict(current_stamp(), generator_epoch=current_stamp()['generator_epoch'] - 1)
    assert publish()['status'] == 'stale'
    data['made_with'] = current_stamp()
    # A record whose own runs disagree about the source they measured is hidden.
    data['source_identity_sha256'] = 'tampered'
    assert publish()['reference'] is None
    data['source_identity_sha256'] = binding
    data['integrated_run']['sample_access_errors'] = ['denied']
    assert publish()['status'] == 'partial'
    data['integrated_run']['sample_access_errors'] = []
    data['cold_process_runs'].pop()
    assert publish()['status'] == 'partial'
    spec = (source.parents[2] / 'desktop/build/cartovox.spec').read_text()
    assert '(str(ROOT / "assets" / "low-memory"), "assets/low-memory")' in spec


@pytest.mark.parametrize('profile,limit', [('low_memory', 1), ('standard', 4)])
def test_the_runner_solves_low_memory_seasons_one_at_a_time(tmp_path, monkeypatch, profile, limit):
    """Standard builds use spare memory for the climate seasons; Low memory
    keeps to one at a time, so its peak stays the one it quotes."""
    from types import SimpleNamespace
    import generate
    from studio_routes.jobs import _atlas_options
    from world import manager
    from world.generation_performance import current_limit
    from world.job_runners import GenerationSpec, run_generation
    seen = {}

    class StopAtBuild(Exception):
        pass

    def build(cfg, **_kwargs):
        seen['limit'] = current_limit()
        raise StopAtBuild()

    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    monkeypatch.setattr(generate, 'build_world', build)
    monkeypatch.setattr(manager, 'rebuild_index', lambda: None)
    options, _error = _atlas_options({})
    spec = GenerationSpec(
        world_id='w', out_dir=str(tmp_path / 'w'), seed=5, preset='balanced', atlas=False,
        atlas_options=options, tier='quick', world_name='', user_overrides={},
        world_brief=None, foundation_history_id='', foundation_path='',
        terrain_bytes=None, terrain_filename='', terrain_source_bytes=None,
        terrain_source_filename='', terrain_preparation=None, nation_brief=None,
        tectonic_intent=None, memory_profile=profile)
    handle = SimpleNamespace(log=lambda *a: None, checkpoint=SimpleNamespace(),
                             progress=lambda *a: None, cancel=lambda: None,
                             skip_atlas_requested=lambda: False, fail=lambda *a: None)
    run_generation(handle, spec)
    assert seen['limit'] == limit and current_limit() == 4


def test_an_installed_app_shows_plain_words_not_developer_reasons(monkeypatch):
    """A frozen app can never qualify the source-run reference, so every
    8 GB user saw "needs remeasurement for this runtime"."""
    from world import low_memory
    monkeypatch.setattr(low_memory.sys, 'frozen', True, raising=False)
    # The packaged record belongs to this release, so an installed copy would
    # quote it; one recorded for another release must read as plain words.
    monkeypatch.setattr(low_memory, 'release_identity',
                        lambda: {'app_version': '0.0.1', 'generator_epoch': 0})
    status = low_memory.measured_status()
    assert status['reference'] is None
    assert status['text'] == low_memory.UNMEASURED_TEXT
    offer = low_memory.offer({'total_bytes': 8 * 1024 ** 3})
    for text in (status['text'], offer['measurement']['text']):
        assert not any(word in text.lower() for word in
                       ('remeasure', 'runtime', 'reference', 'source', 'qualif'))
        assert not any(ch.isdigit() for ch in text), 'no unqualified figure'


def test_saved_json_is_read_in_pieces_and_reads_the_same(tmp_path):
    """A large world file is decoded a piece at a time (the macOS allocator
    kept every resized whole-file buffer resident), and reads exactly what a
    whole-file read does, including characters cut across a piece boundary."""
    import json
    from world.manifest import TEXT_PIECE_CHARS, load_json, read_json, read_text
    names = ['Ljósgarðr — the high pass', 'Ærith 40°N', '东方', 'map 🗺️', 'plain']
    value = {'rows': [{'name': names[i % len(names)], 'i': i}
                      for i in range(3 * TEXT_PIECE_CHARS // 40)]}
    path = tmp_path / 'world_summary.json'
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    assert len(path.read_text(encoding='utf-8')) > 2 * TEXT_PIECE_CHARS
    assert read_text(path) == path.read_text(encoding='utf-8')
    assert load_json(path) == value == read_json(str(path))
    assert read_json(str(tmp_path / 'missing.json'), {}) == {}
