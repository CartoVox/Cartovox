"""Variation choices control the actual replayable candidate inputs."""
from unittest.mock import patch

import pytest

from world.generation_inputs import inputs_hash
from world.search import controlled_variations
from world.variation_controls import AXES, DEFAULT_AXES, normalise, spans
from tests.test_neighbour_variations import fake_preview


@pytest.mark.parametrize('bad', [[], {'axes':[]}, {'axes':['nope']}, {'axes':'coasts'},
    {'strength':float('nan')}, {'strength':True}, {'strength':4}, {'ranking':'random'}, {'keep_disabled':'yes'}])
def test_bad_controls_are_rejected_before_search(bad):
    with patch('world.search._cached_preview') as preview:
        with pytest.raises(ValueError):
            controlled_variations(7, {}, variation_options=bad)
        preview.assert_not_called()


def test_defaults_keep_the_original_four_settings_and_bounds():
    assert normalise()['axes'] == list(DEFAULT_AXES)
    assert spans(normalise()) == {'coast_raggedness':.12,'craton_warp':.008,
                                 'craton_gulf_warp':.016,'continental_relief_m':60.}


@pytest.mark.parametrize('axis', list(AXES))
def test_only_selected_dimensions_change_and_each_choice_replays(axis):
    calls = []
    def preview(*args, **kwargs):
        calls.append(args[4].copy())
        return fake_preview(*args, **kwargs)
    options = {'axes':[axis], 'strength':2, 'ranking':'fit'}
    with patch('world.search._cached_preview', side_effect=preview):
        result = controlled_variations(7, {}, count=6, variation_options=options)
    assert len(result['results']) == 6
    allowed = set(AXES[axis][1])
    for row in result['results']:
        assert set(row['variation_overrides']) == allowed
        assert row['inputs_hash'] == inputs_hash({'brief':{},'overrides':row['variation_overrides']})
    assert all(row.get('n_plates') == calls[0].get('n_plates') for row in calls)
    assert result['variation_options']['ranking'] == 'fit'


def test_large_shortlist_is_bounded_and_strength_is_measured_from_parent():
    with patch('world.search._cached_preview', side_effect=fake_preview):
        result = controlled_variations(7, {}, count=999,
            variation_options={'axes':['relief'],'strength':.25})
    assert result['result_count'] == 48 and result['budget'] == 96
    assert all(abs(row['variation_overrides']['continental_relief_m']-900)<=15 for row in result['results'])


def test_off_switches_can_be_deliberately_reactivated():
    with patch('world.search._cached_preview', side_effect=fake_preview):
        result = controlled_variations(7, {}, count=6, expert_overrides={'coast_raggedness':0},
            variation_options={'axes':['coasts'],'keep_disabled':False})
    assert result['results'] and all(row['variation_overrides']['coast_raggedness']>0 for row in result['results'])
