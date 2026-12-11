"""Fit to my memory: the grid a memory budget chooses, end to end."""

from unittest.mock import patch

from test_studio_job_routes import _dispatch
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.generation_preflight import fit_grid


def test_generate_launch_uses_the_fit_grid_and_records_the_choice(tmp_path):
    budget = 3 * 1024 ** 3
    with worker_limit(1):
        chosen = fit_grid(CONFIG, budget_bytes=budget)
        response, launcher = _dispatch(
            tmp_path, '/api/generate',
            {'seed': 3, 'preset': 'balanced', 'tier': 'full', 'atlas': False,
             'fit': True, 'fit_budget_bytes': budget})
    assert response.status == 200
    with patch('world.job_runners.run_generation') as run:
        launcher.launches[0].runner('handle')
    spec = run.call_args.args[1]
    assert spec.fit_grid == (chosen['width'], chosen['height'])
    assert spec.tier == chosen['base_tier']
    assert spec.manifest_extras['fit_memory']['width'] == chosen['width']
    assert spec.manifest_extras['fit_memory']['height'] == chosen['height']
    assert spec.manifest_extras['fit_memory']['cells'] == chosen['cells']
    assert spec.manifest_extras['fit_memory']['too_small'] is chosen['too_small']
    assert (launcher.launches[0].memory_estimate_bytes
            == chosen['estimate_bytes'])


def test_a_budget_that_cannot_fit_sketch_keeps_the_coarsest_grid(tmp_path):
    budget = 1
    response, launcher = _dispatch(
        tmp_path, '/api/generate',
        {'seed': 3, 'preset': 'balanced', 'tier': 'full', 'atlas': False,
         'fit': True, 'fit_budget_bytes': budget})
    assert response.status == 200
    with patch('world.job_runners.run_generation') as run:
        launcher.launches[0].runner('handle')
    spec = run.call_args.args[1]
    assert spec.fit_grid == (360, 180)
    assert spec.tier == 'sketch'
    assert spec.manifest_extras['fit_memory']['too_small'] is True
    assert 'fit to 360×180' in launcher.launches[0].first_line


def test_fit_refuses_the_low_memory_profile(tmp_path):
    response, launcher = _dispatch(
        tmp_path, '/api/generate',
        {'seed': 3, 'preset': 'balanced', 'tier': 'quick', 'atlas': False,
         'fit': True, 'fit_budget_bytes': 3 * 1024 ** 3,
         'memory_profile': 'low_memory'})
    assert response.status == 400
    assert 'Fit to my memory' in response.body['error']
    assert launcher.launches == []


def test_the_world_record_exposes_the_fit_choice(tmp_path):
    from world.manifest import ensure_manifest, update_manifest
    from world.manager import _entry_from_dir
    world = tmp_path / 'fit_world'
    ensure_manifest(str(world), world_id='fit_world', seed=3, preset='balanced')
    fit = {'width': 720, 'height': 360, 'cells': 259200, 'cell_km': 55.6,
           'estimate_bytes': 3_000_000_000, 'budget_bytes': 4_000_000_000,
           'too_small': False, 'resampled': False, 'tier': 'quick'}
    update_manifest(str(world), {'fit_memory': fit})
    entry = _entry_from_dir('fit_world', worlds_root=str(tmp_path))
    assert entry['fit_memory'] == fit


def test_the_fit_card_is_priced_before_the_author_picks_it(monkeypatch):
    """QA116S: Create's Build step showed "Checking…" on the Fit to my memory
    card until it was picked: the checklist priced it only once a budget
    was sent. It is priced from the default budget a first pick sends, the
    chosen run is unchanged, and Low memory (which hides the card) skips it."""
    from world import read_caches
    from world.creation_checklist import plan
    gib = 1024 ** 3
    monkeypatch.setattr(read_caches, 'room_for_work', lambda: (6 * gib, 16 * gib))
    plain = plan(preset_config=CONFIG, tier='quick', atlas=False, history=[],
                 width=720, height=360)
    fit = plain['choices']['fit']
    assert fit['budget_bytes'] == 6 * gib
    assert fit['width'] == fit_grid(CONFIG, budget_bytes=6 * gib)['width']
    assert fit['time'] and fit['memory']
    assert 'fit' not in plain['preflight'] or not plain['preflight'].get('fit')
    atlas = plan(preset_config=CONFIG, tier='full', atlas=True, history=[],
                 width=1440, height=720)
    assert atlas['choices']['fit']['budget_bytes'] == 6 * gib
    low = plan(preset_config=CONFIG, tier='quick', atlas=False, history=[],
               width=720, height=360, memory_profile='low_memory')
    assert 'fit' not in low['choices']
