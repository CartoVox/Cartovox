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


@pytest.mark.parametrize('dimensions',[[],{'unknown':{}},{'coasts':[]},{'coasts':{'strength':0}},
    {'relief':{'strength':True}},{'waterline':{'strength':float('inf')}},{'mountains':{'direction':'up'}}])
def test_invalid_dimension_settings_are_rejected_before_a_preview(dimensions):
    with patch('world.search._cached_preview') as preview:
        with pytest.raises(ValueError): controlled_variations(7,{},variation_options={'dimensions':dimensions})
        preview.assert_not_called()


@pytest.mark.parametrize('axis',list(AXES))
@pytest.mark.parametrize('direction',['increase','decrease'])
def test_each_direction_and_strength_controls_actual_replayable_offsets(axis,direction):
    from world.config import apply_dict_overrides
    from world.presets import get_preset_config
    from world.variation_controls import intervals
    options={'axes':[axis],'strength':2,'dimensions':{axis:{'strength':.25,'direction':direction}}}
    with patch('world.search._cached_preview',side_effect=fake_preview):
        result=controlled_variations(7,{},count=6,variation_options=options)
    assert len(result['results'])==6
    cfg=apply_dict_overrides(get_preset_config(result['archetype']),result['compiled_overrides'])
    for row in result['results']:
        for field,(low,high) in intervals(normalise(options)).items():
            difference=row['variation_overrides'][field]-getattr(cfg,field)
            assert low-1e-6<=difference<=high+1e-6,(axis,direction,field,difference)
        assert row['inputs_hash']==inputs_hash({'brief':{},'overrides':row['variation_overrides']})
    assert result['variation_options']['dimensions'][axis]=={'strength':.25,'direction':direction}


def test_broad_shelf_exploration_keeps_the_actual_terrain_profile_ordered():
    from world.config import CONFIG
    with patch('world.search._cached_preview',side_effect=fake_preview):
        result=controlled_variations(7,{},count=48,variation_options={'axes':['shelves'],
            'strength':3,'dimensions':{'shelves':{'strength':3}}})
    for row in result['results']:
        width=row['variation_overrides']['shelf_outer_km']
        knots=[-1400,-width*2.26,-width,-width*.52,-CONFIG.shelf_inner_km,110,420,1400]
        assert all(first<second for first,second in zip(knots,knots[1:]))
        assert CONFIG.slope_depth_m<=row['variation_overrides']['shelf_depth_outer_m']<=CONFIG.shelf_depth_inner_m


def test_a_zero_trench_can_deepen_when_activation_is_explicitly_allowed():
    with patch('world.search._cached_preview',side_effect=fake_preview):
        result=controlled_variations(7,{},count=6,expert_overrides={'trench_depth_m':0},
            variation_options={'axes':['seafloor'],'keep_disabled':False,
                'dimensions':{'seafloor':{'direction':'increase'}}})
    assert all(row['variation_overrides']['trench_depth_m']<0 for row in result['results'])


@pytest.mark.parametrize('axis',list(AXES)[8:])
def test_extra_terrain_dimensions_change_real_terrain_without_changing_defaults(axis):
    import dataclasses
    import numpy as np
    from world.config import CONFIG
    from world.preview import structure_for_config
    # A small valid planet resolves short ranges and coast transitions at
    # this cheap test grid. Coarse previews of larger planets may suppress
    # sub-grid detail; the native generator deliberately keeps that floor.
    cfg=dataclasses.replace(CONFIG,width=240,height=120,radius_km=800)
    _,_,before,_=structure_for_config(cfg,7)
    changes={field:getattr(cfg,field)+(-span if field=='rift_floor_m' else span)
             for field,span in AXES[axis][1].items()}
    _,_,after,_=structure_for_config(dataclasses.replace(cfg,**changes),7)
    assert np.isfinite(after).all()
    assert np.any(before!=after),axis
    assert cfg.seed==CONFIG.seed and cfg.n_plates==CONFIG.n_plates


@pytest.mark.parametrize('field,axis',[('craton_radius_km','cratons'),('hotspot_island_km','volcanic_islands')])
def test_radius_exploration_never_reaches_the_singular_zero(field,axis):
    with patch('world.search._cached_preview',side_effect=fake_preview):
        answer=controlled_variations(7,{},count=6,expert_overrides={field:2},variation_options={
            'axes':[axis],'strength':3,'dimensions':{axis:{'direction':'decrease'}}})
    assert answer['results']
    assert all(1<=row['variation_overrides'][field]<=2 for row in answer['results'])


def test_a_zero_rift_floor_stays_off_or_can_be_explicitly_deepened():
    def vary(keep):
        with patch('world.search._cached_preview',side_effect=fake_preview):
            return controlled_variations(7,{},count=6,expert_overrides={'rift_floor_m':0},
                variation_options={'axes':['rift_relief'],'keep_disabled':keep,
                    'dimensions':{'rift_relief':{'direction':'increase'}}})
    assert all(row['variation_overrides']['rift_floor_m']==0 for row in vary(True)['results'])
    assert all(row['variation_overrides']['rift_floor_m']<0 for row in vary(False)['results'])
