"""Relative exploration scales from the composed current world and replays exactly."""
import copy
from unittest.mock import patch

import pytest

from tests.test_neighbour_variations import fake_preview
from world.config import apply_dict_overrides
from world.presets import get_preset_config
from world.search import controlled_variations
from world.variation_controls import AXES,normalise,spans


@pytest.mark.parametrize('raw',[{'amount_mode':'unknown'},{'amount_mode':False},
    *[{'amount_mode':'relative','relative_percent':value}
      for value in [0,101,-1,True,'25',None,float('nan'),float('inf'),10**1000]]])
def test_invalid_relative_amounts_fail_before_preview_or_job(raw):
    from studio_routes.actions import post_variations
    with patch('world.search._cached_preview') as preview,patch('studio_routes.actions.progressive_search') as job:
        assert post_variations({'progressive':True,'variation_options':raw},{},{}).status==400
        with pytest.raises(ValueError):controlled_variations(7,{},variation_options=raw)
        preview.assert_not_called();job.assert_not_called()


@pytest.mark.parametrize('axis',list(AXES))
@pytest.mark.parametrize('direction',['increase','decrease'])
@pytest.mark.parametrize('percent',[1,25,100])
def test_relative_offsets_follow_current_values_direction_bounds_and_strength(axis,direction,percent):
    original={'n_plates':17,'continental_relief_m':1400}
    saved=copy.deepcopy(original)
    options={'axes':[axis],'amount_mode':'relative','relative_percent':percent,'strength':2,
        'dimensions':{axis:{'strength':.5,'direction':direction}},'sequence_seed':0}
    with patch('world.search._cached_preview',side_effect=fake_preview):
        answer=controlled_variations(7,{},count=6,expert_overrides=original,variation_options=options)
        replay=controlled_variations(7,{},count=6,expert_overrides=original,variation_options=options)
    assert answer==replay and original==saved
    cfg=apply_dict_overrides(get_preset_config(answer['archetype']),answer['compiled_overrides'])
    assert len(answer['results'])==6
    for row in answer['results']:
        assert row['seed']==7 and set(row['variation_overrides'])==set(AXES[axis][1])
        for field,value in row['variation_overrides'].items():
            current=getattr(cfg,field)
            delta=value-current
            assert abs(delta)<=abs(current)*percent/100+1e-6
            deeper=field in ('shelf_depth_outer_m','trench_depth_m','rift_floor_m')
            sign=-1 if (direction=='increase')==deeper else 1
            assert delta*sign>=-1e-6


def test_relative_offsets_use_magnitude_and_only_reactivate_zero_settings_on_request():
    options={'axes':['seafloor','coasts'],'amount_mode':'relative','relative_percent':10,
        'dimensions':{'seafloor':{'direction':'increase'}}}
    sampled=[]
    def preview(*args,**kwargs):
        sampled.append(args[4].get('coast_raggedness',0));return fake_preview(*args,**kwargs)
    with patch('world.search._cached_preview',side_effect=preview):
        keep=controlled_variations(7,{},count=6,expert_overrides={'coast_raggedness':0},variation_options=options)
        activate=controlled_variations(7,{},count=6,expert_overrides={'coast_raggedness':0},
            variation_options={**options,'keep_disabled':False})
    assert all(row['variation_overrides']['coast_raggedness']==0 for row in keep['results'])
    # Ranking may prefer zero-coast trials; activation must nevertheless be sampled.
    assert any(value>0 for value in sampled)
    assert all(-9790<=row['variation_overrides']['trench_depth_m']<=-8900 for row in keep['results'])


def test_standard_amounts_keep_the_exact_original_stream_and_ignore_inactive_percent():
    with patch('world.search._cached_preview',side_effect=fake_preview):
        before=controlled_variations(7,{},count=6)
        after=controlled_variations(7,{},count=6,variation_options={'amount_mode':'standard','relative_percent':'invalid'})
    assert before==after
    assert normalise({'amount_mode':'relative'})['relative_percent']==25
    with pytest.raises(ValueError):spans(normalise({'amount_mode':'relative'}))
