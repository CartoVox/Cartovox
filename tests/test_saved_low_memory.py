"""Saved Low memory is a worker policy, never a second set of physical inputs."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
import json
from types import SimpleNamespace

import pytest

from world.config import CONFIG
from world.generation_performance import current_limit, worker_limit
from world.jobs import GenerationCancelled
from world.low_memory import saved_profile, saved_worker_limit, worker_policy
from world.manifest import atomic_write_json, ensure_manifest, load_manifest, update_manifest


def saved_world(path, profile='low_memory', *, legacy=False):
    """A saved world whose manifest records ``profile`` (``legacy``: only an
    old generation revision's metadata does, as before the manifest field)."""
    path.mkdir(exist_ok=True)
    cfg = replace(CONFIG, seed=60613, width=180, height=90, out_dir=str(path))
    (path / 'world_config.json').write_text(json.dumps(asdict(cfg)))
    ensure_manifest(str(path), seed=cfg.seed, preset='balanced', resolved_config=cfg)
    changes = {'revisions': [
        {'kind': 'generation', 'metadata': {'memory_profile': profile}},
        {'kind': 'sculpt', 'metadata': {}}], 'active_revision': 'r0002'}
    if not legacy:
        changes['memory_profile'] = profile
    atomic_write_json(str(path / 'world.json'), {**load_manifest(str(path)), **changes})
    return str(path)


@pytest.mark.parametrize('profile,expected', [('low_memory', 'low_memory'),
    ('standard', 'standard'), ('fast', 'standard'), (None, 'standard')])
def test_profile_survives_newer_revisions_and_old_profiles(tmp_path, profile, expected):
    world = saved_world(tmp_path, profile)
    assert saved_profile(world) == expected
    update_manifest(world, {'memory_profile': 'standard'})
    assert saved_profile(world) == 'standard'


@pytest.mark.parametrize('profile', ['low_memory', 'standard'])
def test_a_world_that_recorded_no_profile_is_standard(tmp_path, profile):
    """The manifest field is the only record; an older world's revision
    metadata is not read, so it simply uses spare memory like any other."""
    world = saved_world(tmp_path, profile, legacy=True)
    assert saved_profile(world) == 'standard'
    assert saved_worker_limit(world) is None


def test_missing_or_metadata_free_legacy_profile_stays_adaptive(tmp_path):
    assert saved_profile(str(tmp_path)) == 'standard'
    ensure_manifest(str(tmp_path), seed=1)
    atomic_write_json(str(tmp_path / 'world.json'), {**load_manifest(str(tmp_path)),
        'revisions': [None, {'kind': 'generation', 'metadata': []}]})
    assert saved_profile(str(tmp_path)) == 'standard'


@pytest.mark.parametrize('profile,expected', [('low_memory', 1), ('standard', None)])
def test_only_a_low_memory_world_solves_one_season_at_a_time(tmp_path, profile, expected):
    from world.low_memory import saved_worker_policy
    world = saved_world(tmp_path, profile)
    # A cap an older resolution upgrade wrote is not a setting: it is ignored.
    atomic_write_json(str(tmp_path / 'world.json'),
                      {**load_manifest(world), 'generation_worker_limit': 1})
    assert saved_worker_limit(world) == expected
    with worker_limit(2):
        with saved_worker_policy(world):
            assert current_limit() == (1 if expected == 1 else 2)
        assert current_limit() == 2


@pytest.mark.parametrize('profile,expected', [('low_memory', 1), ('standard', 2), ('fast', 2)])
@pytest.mark.parametrize('outcome', ['success', 'error', 'cancel', 'commit_error'])
def test_public_rebuild_restores_enclosing_policy_on_every_exit(tmp_path, monkeypatch, profile, expected, outcome):
    from world import override
    world = saved_world(tmp_path, profile)
    before_config = (tmp_path / 'world_config.json').read_bytes()
    seen = []

    def simulate(*_args, commit_callback, **_kwargs):
        seen.append(current_limit())
        if outcome == 'error':
            raise ValueError('simulation failed')
        if outcome == 'cancel':
            raise GenerationCancelled('cancelled')
        commit_callback()
        return {'finished': True}

    def commit():
        seen.append(current_limit())
        if outcome == 'commit_error':
            raise OSError('commit failed')

    monkeypatch.setattr(override, '_resimulate_with_overrides', simulate)
    with worker_limit(2):
        if outcome == 'success':
            assert override.resimulate_with_overrides('draft', 60613, 'balanced', {},
                output_dir=world, register=False, commit_callback=commit) == {'finished': True}
        else:
            error = {'error': ValueError, 'cancel': GenerationCancelled, 'commit_error': OSError}[outcome]
            with pytest.raises(error):
                override.resimulate_with_overrides('draft', 60613, 'balanced', {},
                    output_dir=world, register=False, commit_callback=commit)
        assert current_limit() == 2
    assert seen and all(value == expected for value in seen)
    assert current_limit() == 4
    assert (tmp_path / 'world_config.json').read_bytes() == before_config


def test_low_memory_scope_does_not_change_another_threads_run():
    with ThreadPoolExecutor(max_workers=1) as executor, worker_limit(2):
        with worker_policy('low_memory'):
            assert current_limit() == 1
            assert executor.submit(current_limit).result() == 4
            with worker_policy('standard'):
                assert current_limit() == 1
        assert current_limit() == 2
    assert current_limit() == 4


@pytest.mark.parametrize('profile,expected', [('low_memory', 1), ('standard', 2)])
@pytest.mark.parametrize('entrypoint', ['climate_lab', 'quick_look'])
def test_saved_world_comparisons_share_worker_policy_and_restore_after_failure(tmp_path, monkeypatch, profile, expected, entrypoint):
    world = saved_world(tmp_path, profile)
    seen = []
    if entrypoint == 'climate_lab':
        from world import climate_lab
        import numpy as np
        monkeypatch.setattr(climate_lab, '_read_fields', lambda *_a: {
            'elevation': np.zeros((4, 8)), 'land': np.ones((4, 8), dtype=bool)})

        def solve(self, *_a, **_kw):
            seen.append(current_limit())
            raise ValueError('stop at season')

        monkeypatch.setattr('world.climate.Climate.run', solve)
        call = lambda: climate_lab.compare_climate(world, {'axial_tilt_deg': 30}, width=8, height=4)
    else:
        from world import quick_look
        import numpy as np
        from world.sphere import Grid
        monkeypatch.setattr('world.sculpt_preview.calculate_delta', lambda *_a: (
            Grid(8, 4, 6100), np.zeros((4, 8)), np.zeros((4, 8))))
        monkeypatch.setattr(quick_look, '_BEFORE_CACHE', {})

        def cascade(*_a, **_kw):
            seen.append(current_limit())
            raise ValueError('stop at season')

        monkeypatch.setattr(quick_look, '_cascade', cascade)
        call = lambda: quick_look.quick_look(world, 'draft', [], width=8)
    with worker_limit(2):
        with pytest.raises(ValueError, match='stop at season'):
            call()
        assert current_limit() == 2
    assert seen == [expected]


def test_full_upgrade_of_a_low_memory_world_is_standard_and_uses_spare_memory(tmp_path):
    from world.resolution_upgrade import prepare_resolution_upgrade
    source = tmp_path / 'source'
    saved_world(source)
    assert saved_worker_limit(str(source)) == 1
    target = tmp_path / 'target'
    cfg, _ = prepare_resolution_upgrade(str(source), str(target), 'target')
    assert saved_profile(str(target)) == 'standard'
    # Nothing would ever clear a carried cap, so the finer world would solve
    # its seasons one at a time for ever. It carries none.
    assert saved_worker_limit(str(target)) is None
    assert 'generation_worker_limit' not in load_manifest(str(target))
    assert cfg.width == 1440 and cfg.height == 720
    assert cfg.moisture_iterations == 260 and cfg.current_iterations == 900
    assert saved_profile(str(source)) == 'low_memory'
    assert load_manifest(str(target))['revisions'] == []


@pytest.mark.parametrize('profile,limit', [('low_memory', 1), ('standard', 4)])
def test_new_generation_records_profile_before_initial_build_can_fail(tmp_path, monkeypatch, profile, limit):
    import generate
    from studio_routes.jobs import _atlas_options
    from world.job_runners import GenerationSpec, run_generation
    from world import manager
    directory = tmp_path / 'world'
    ensure_manifest(str(directory), seed=60613)
    update_manifest(str(directory), {'memory_profile': 'low_memory'})
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    monkeypatch.setattr(manager, 'rebuild_index', lambda: None)
    observed = []

    def build(*_a, **_kw):
        observed.append((current_limit(), saved_profile(str(directory))))
        raise ValueError('initial build failed')

    monkeypatch.setattr(generate, 'build_world', build)
    options, _ = _atlas_options({})
    spec = GenerationSpec(world_id='world', out_dir=str(directory), seed=60613,
        preset='balanced', atlas=False, atlas_options=options, tier='quick',
        world_name='', user_overrides={}, world_brief=None, foundation_history_id='',
        foundation_path='', terrain_bytes=None, terrain_filename='', terrain_source_bytes=None,
        terrain_source_filename='', terrain_preparation=None, nation_brief=None,
        tectonic_intent=None, memory_profile=profile)
    failures = []
    handle = SimpleNamespace(log=lambda *_a: None, checkpoint=SimpleNamespace(),
        progress=lambda *_a: None, cancel=lambda: None, skip_atlas_requested=lambda: False,
        fail=lambda *args: failures.append(args))
    run_generation(handle, spec)
    assert observed == [(limit, profile)]
    assert failures and saved_profile(str(directory)) == profile
    assert saved_worker_limit(str(directory)) == (1 if profile == 'low_memory' else None)
    assert current_limit() == 4
