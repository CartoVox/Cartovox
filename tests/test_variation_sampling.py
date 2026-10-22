"""Sampling controls are bounded provenance and preserve exact world inputs."""
import copy
from unittest.mock import patch

import pytest

from tests.test_neighbour_variations import fake_preview
from world.search import controlled_variations, wire_result
from world.variation_controls import normalise, prepare, sampling_record


@pytest.mark.parametrize('raw',[{'trial_budget':True},{'trial_budget':23},{'trial_budget':513},
    {'trial_budget':24.5},{'trial_budget':'48'},{'trial_budget':float('nan')},
    {'sequence_seed':-1},{'sequence_seed':2147483648},{'sequence_seed':1.5},
    {'sequence_seed':False},{'sequence_seed':'0'},{'sequence_seed':float('inf')},
    {'sequence_seed':10**1000}])
def test_invalid_sampling_cannot_start_a_preview_or_progressive_job(raw):
    from studio_routes.actions import post_variations
    with patch('world.search._cached_preview') as preview,patch('studio_routes.actions.progressive_search') as job:
        answer=post_variations({'progressive':True,'variation_options':raw},{},{})
        assert answer.status==400
        preview.assert_not_called();job.assert_not_called()
        with pytest.raises(ValueError): controlled_variations(7,{},variation_options=raw)


def test_trial_depth_must_cover_the_requested_result_count():
    from studio_routes.actions import post_variations
    with patch('world.search._cached_preview') as preview:
        answer=post_variations({'count':48,'variation_options':{'trial_budget':24}},{},{})
        assert answer.status==400 and 'at least' in answer.body['error']
        preview.assert_not_called()
    assert prepare(None,6)[1:]==(6,24)
    assert prepare(None,48)[1:]==(48,96)
    assert prepare({'trial_budget':512},48)[1:]==(48,512)
    assert 'trial_budget' not in normalise() and 'sequence_seed' not in normalise()


@pytest.mark.parametrize('sequence',[0,42,2147483647])
def test_custom_sequence_replays_progress_and_preserves_seed_and_unselected_inputs(sequence):
    options={'axes':['mountains'],'strength':2,'trial_budget':48,'sequence_seed':sequence}
    original={'n_plates':17,'coastal_erosion':1.3};saved=copy.deepcopy(original)
    calls=[];progress=[]
    def preview(seed,*args,**kwargs):
        calls.append((seed,copy.deepcopy(args[3])));return fake_preview(seed,*args,**kwargs)
    with patch('world.search._cached_preview',side_effect=preview):
        result=controlled_variations(7,{},count=6,expert_overrides=original,variation_options=options,on_progress=progress.append)
        replay=controlled_variations(7,{},count=6,expert_overrides=original,variation_options=options)
    assert result==replay and original==saved
    assert result['budget']==48 and len(result['results'])==6
    assert [row['completed'] for row in progress]==list(range(1,49))
    assert all(seed==7 and cfg['n_plates']==17 and cfg['coastal_erosion']==1.3 for seed,cfg in calls)
    for row in result['results']:
        assert set(row['variation_overrides'])=={'max_orogeny_m','dissection_m'}
        assert row['variation_sampling']=={'trial_budget':48,'sequence_seed':sequence}
    wired=wire_result(result);wired['results'][0]['variation_sampling']['trial_budget']=99
    assert result['results'][0]['variation_sampling']['trial_budget']==48


def test_default_offsets_are_identical_and_only_an_explicit_sequence_changes_them():
    with patch('world.search._cached_preview',side_effect=fake_preview):
        default=controlled_variations(7,{},count=6)
        explicit=controlled_variations(7,{},count=6,variation_options={'sequence_seed':7 ^ 0x5F3759DF})
        another=controlled_variations(7,{},count=6,variation_options={'sequence_seed':0})
    assert [{k:v for k,v in row.items() if k!='variation_sampling'} for row in explicit['results']]==default['results']
    assert [row['inputs_hash'] for row in default['results']]!=[row['inputs_hash'] for row in another['results']]
    assert all('variation_sampling' not in row for row in default['results'])


def test_sampling_is_bounded_in_the_chosen_candidate_promise():
    from world.candidate_promise import promise_record
    source={'trial_budget':48,'sequence_seed':0}
    row={'seed':7,'inputs_hash':'same','variation_sampling':source}
    record=promise_record(row,seed=7,build_inputs_hash='same')
    assert record['variation_sampling']==source and record['inputs_match'] is True
    for bad in [[],{'sequence_seed':0},{**source,'other':'ignored'},dict(trial_budget=None,sequence_seed=None)]:
        assert sampling_record(bad) is None
        assert 'variation_sampling' not in promise_record({**row,'variation_sampling':bad},seed=7,build_inputs_hash='same')


def test_custom_sampling_survives_progressive_route_polls():
    import time
    from studio_routes.actions import post_variations
    from world.jobs import MemoryGate
    from world.search_jobs import SearchJobs
    jobs=SearchJobs(MemoryGate())
    options={'trial_budget':48,'sequence_seed':0,'axes':['mountains']}
    with patch('world.search_jobs.SEARCH_JOBS',jobs),patch('world.search._cached_preview',side_effect=fake_preview):
        expected=controlled_variations(7,{},count=6,variation_options=options)
        started=post_variations({'progressive':True,'parent_seed':7,'brief':{},'count':6,
                                 'variation_options':options},{},{})
        assert started.status==202
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            answer=post_variations({'job_id':started.body['job_id']},{},{})
            if answer.body['status'] in {'completed','failed'}: break
            time.sleep(.005)
    assert answer.body['status']=='completed' and answer.body['budget']==48
    assert answer.body['variation_options']==normalise(options)
    assert [row['choice_id'] for row in answer.body['results']]==[row['choice_id'] for row in expected['results']]
    assert all(row['variation_sampling']=={'trial_budget':48,'sequence_seed':0} for row in answer.body['results'])
