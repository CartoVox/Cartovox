"""Same-seed settings remain distinct choices and reproduce their pictured inputs."""
import copy
from unittest.mock import patch

import numpy as np
import pytest

from world.generation_inputs import compiled_overrides, inputs_hash
from world.search import controlled_variations, wire_result
from world.search_jobs import SearchJobs


def vary(parent_seed, brief, *, count=24, variation_options=None, **options):
    """Variations as the route runs them: the options read once, then trusted."""
    from world.variation_controls import prepare
    variation_options, count, budget = prepare(variation_options, count)
    return controlled_variations(parent_seed, brief, count=count, budget=budget,
                                 variation_options=variation_options, **options)


def fake_preview(seed, preset, width, height, overrides, include_image, **kwargs):
    from tests.test_story_contract import metrics
    fields = metrics()
    fields['shape_signature'] = [0.] * 288
    fields['largest_land_share'] = float(overrides.get('coast_raggedness', 1.)) / 2.
    return dict(seed=seed, preset=preset, metrics=fields, stats={},
                thumbnail=f"picture:{overrides}", preview={'resolution': [width, height]})


def test_neighbours_keep_seed_fixed_and_take_the_closest_passing_settings():
    original = {'n_plates': 17, 'target_land_fraction': .4}
    untouched = copy.deepcopy(original)
    calls, progress = [], []
    def preview(*args, **kwargs):
        calls.append((args, kwargs))
        return fake_preview(*args, **kwargs)
    with patch('world.search._cached_preview', side_effect=preview):
        plain = vary(60613, {}, count=24, expert_overrides=original)
        streamed = vary(60613, {}, count=24, expert_overrides=original,
                                        on_progress=progress.append)
    assert plain == streamed and original == untouched
    assert len(plain['results']) == 24 and plain['budget'] == 48
    assert all(args[0] == 60613 for args, kwargs in calls)
    assert all(args[4]['n_plates'] == 17 and args[4]['target_land_fraction'] == .4
               for args, kwargs in calls)
    keys = [row['choice_id'] for row in plain['results']]
    assert len(set(keys)) == 24 and all(2147483647 < key < 2**53 for key in keys)
    distances = [row['parent_distance'] for row in plain['results']]
    assert distances == sorted(distances)
    assert all(row['variation_kind'] == 'neighbour' for row in plain['results'])
    assert len(progress) == 48 and progress[-1]['completed'] == 48
    for row in plain['results']:
        assert row['inputs_hash'] == inputs_hash({'brief': {},
                   'overrides': {**original, **row['variation_overrides']}})
        assert row['seed'] == row['parent_seed'] == 60613
    sent = wire_result(plain)
    assert [row['choice_id'] for row in sent['results']] == keys
    sent['results'][0]['variation_overrides']['coast_raggedness'] = -99
    assert plain['results'][0]['variation_overrides']['coast_raggedness'] >= 0


def test_progress_listener_cannot_mutate_the_final_neighbour_set():
    def report(data):
        for row in data['results']:
            row['choice_id'] = 0
            row['variation_overrides'].clear()
            row['contract']['checks'].clear()
    with patch('world.search._cached_preview', side_effect=fake_preview):
        plain = vary(7, {}, count=3)
        streamed = vary(7, {}, count=3, on_progress=report)
    assert plain == streamed


def test_cancelled_variations_do_not_compute_a_parent():
    with patch('world.search._cached_preview') as preview:
        with pytest.raises(InterruptedError):
            vary(7, {}, cancelled=lambda: True)
    preview.assert_not_called()


def test_zero_coast_intents_stay_zero_in_all_variations():
    with patch('world.search._cached_preview', side_effect=fake_preview):
        result = vary(7, {}, count=2, expert_overrides={
            'coast_raggedness': 0., 'craton_warp': 0., 'craton_gulf_warp': 0.})
    assert all(row['variation_overrides'][key] == 0.
               for row in result['results']
               for key in ('coast_raggedness', 'craton_warp', 'craton_gulf_warp'))


def test_unchangeable_controls_do_not_create_duplicate_choice_cards():
    with patch('world.search._cached_preview', side_effect=fake_preview) as preview:
        result = vary(7, {}, expert_overrides={
            'coast_raggedness': 0., 'craton_warp': 0., 'craton_gulf_warp': 0.,
            'continental_relief_m': 0.})
    assert result['result_count'] == 0 and not result['results']
    assert any('no nearby variation' in message['message'] for message in result['messages'])
    assert preview.call_count == 1  # the unchanged parent, no repeated neighbours


def test_progress_poll_keeps_two_same_seed_cards_and_their_thumbnails():
    job = dict(rev=0, fields={}, rows={}, order=[])
    rows = [dict(seed=7, choice_id=key, thumbnail=f'picture{key}',
                 variation_overrides={'coast_raggedness': float(key)}) for key in (100, 101)]
    SearchJobs._update(job, {'results': rows})
    first = SearchJobs._snapshot(job)
    assert first['order'] == [100, 101] and len(first['results']) == 2
    rows[1]['parent_distance'] = .02
    SearchJobs._update(job, {'results': rows})
    delta = SearchJobs._snapshot(job, since=first['rev'])
    assert delta['order'] == [100, 101] and len(delta['results']) == 1
    assert delta['results'][0]['choice_id'] == 101
    assert 'thumbnail' not in delta['results'][0]


def test_same_seed_neighbor_settings_rebuild_the_same_plate_layout():
    from world.config import apply_dict_overrides
    from world.presets import get_preset_config
    from world.preview import structure_for_config
    import dataclasses
    cfg = dataclasses.replace(get_preset_config('balanced'), width=60, height=30, seed=60613)
    _, parent, _, _ = structure_for_config(cfg, 60613)
    changes = {'craton_warp': cfg.craton_warp + .006, 'craton_gulf_warp': cfg.craton_gulf_warp - .01,
               'coast_raggedness': cfg.coast_raggedness + .09,
               'continental_relief_m': cfg.continental_relief_m + 30.}
    _, neighbour, _, _ = structure_for_config(apply_dict_overrides(cfg, changes), 60613)
    np.testing.assert_array_equal([plate.seed_xyz for plate in parent.plates],
                                  [plate.seed_xyz for plate in neighbour.plates])
    assert len(parent.cratons) == len(neighbour.cratons)
