"""Explicit seed sources preserve the existing ranking and automatic stream."""
from unittest.mock import patch

import pytest

from world.search import search_candidates, wire_result
from world.search_seed_plan import MAX_SEED, normalise, prepare
from tests.test_neighbour_variations import fake_preview


def search(brief, *, seed_plan=None, count=12, budget=30, **options):
    """The search as the route runs it: the plan read once, then trusted."""
    plan, count, budget = prepare(seed_plan, count, budget)
    return search_candidates(brief, seed_plan=plan, count=count, budget=budget, **options)


@pytest.mark.parametrize('raw', [False,[],{'mode':'unknown'}, {'mode':'stream','seed':True},
    {'mode':'stream','seed':-1},{'mode':'stream','seed':MAX_SEED+1},
    {'mode':'stream','seed':float('nan')},{'mode':'stream','seed':1.5},
    {'mode':'stream','seed':'42'}, {'mode':'sequential','start':0,'step':0},
    {'mode':'list','seeds':[]},{'mode':'list','seeds':[1]*513},
    {'mode':'list','seeds':'1 -2'},{'mode':'list','seeds':'1 2.5'},
    {'mode':'list','seeds':'1e3'}, {'mode':'list','seeds':[False]},
    {'mode':'list','seeds':[MAX_SEED+1]}, {'mode':'stream','seed':10**1000}])
def test_invalid_sources_never_start_a_job_or_preview(raw):
    from studio_routes.actions import post_search
    with patch('world.search._cached_preview') as preview, patch('studio_routes.actions.progressive_search') as job:
        response=post_search({'seed_plan':raw,'progressive':True},{},{})
        assert response.status==400
        preview.assert_not_called();job.assert_not_called()


def test_list_delimiters_deduplication_and_depth_are_explicit():
    plan,count,budget=prepare({'mode':'list','seeds':'0, 42; 0\n2147483647, '},24,512)
    assert plan=={'mode':'list','seeds':[0,42,MAX_SEED]}
    assert (count,budget)==(3,3)
    assert normalise(None) is None and normalise({'mode':'auto'}) is None
    with pytest.raises(ValueError): prepare({'mode':'sequential','start':MAX_SEED,'step':1},6,24)


@pytest.mark.parametrize('plan,expected', [({'mode':'list','seeds':[0,42,0,MAX_SEED]},[0,42,MAX_SEED]),
    ({'mode':'sequential','start':0,'step':7},list(range(0,42,7))),
    ({'mode':'sequential','start':MAX_SEED-5,'step':1},list(range(MAX_SEED-5,MAX_SEED+1)))])
def test_exact_sources_rank_every_seed_once_and_the_plan_rides_on_the_result(plan,expected):
    calls=[];progress=[]
    def preview(seed,*args,**kwargs):
        calls.append(seed);return fake_preview(seed,*args,**kwargs)
    with patch('world.search._cached_preview',side_effect=preview):
        result=search({},count=6,budget=6,seed_plan=plan,on_progress=progress.append)
    assert calls==expected and result['budget']==len(expected)
    assert {row['seed'] for row in result['results']}==set(expected)
    assert result['search_seed'] is None and result['seed_plan']['mode']==plan['mode']
    assert [row['completed'] for row in progress]==list(range(1,len(expected)+1))
    # Each card carries its own seed; a 512-seed list is not copied onto every card.
    assert all('seed_plan' not in row for row in [*result['results'],*wire_result(result)['results']])
    assert all('seed_plan' not in row for poll in progress for row in poll['results'])


@pytest.mark.parametrize('seed',[0,60613,MAX_SEED])
def test_fixed_sequence_matches_legacy_stream_and_replays_exact_ranking(seed):
    with patch('world.search._cached_preview',side_effect=fake_preview):
        automatic=search({},count=6,budget=24,search_seed=seed)
        fixed=search({},count=6,budget=24,seed_plan={'mode':'stream','seed':seed},search_seed=7)
        replay=search({},count=6,budget=24,seed_plan={'mode':'stream','seed':seed})
    assert fixed==replay
    assert fixed['inputs_hash']==automatic['inputs_hash'] and 'seed_plan' not in automatic
    assert fixed['results']==automatic['results']


def test_explicit_search_keeps_required_separation_and_cancellation():
    from world.brief import starter_brief
    brief=starter_brief();brief['must_have']=['many islands']
    with patch('world.search._cached_preview',side_effect=fake_preview):
        result=search(brief,count=6,budget=6,seed_plan={'mode':'sequential','start':0},diversity_weight=0)
        assert result['search_contract'] and result['diversity_weight']==0
        assert all(row['contract']['passed']==(index<result['pass_count']) for index,row in enumerate(result['results']))
        with pytest.raises(InterruptedError):
            search({},seed_plan={'mode':'list','seeds':[0,1]},cancelled=lambda:True)


def test_search_route_and_chosen_world_promise_retain_source_without_adding_inputs():
    from studio_routes.actions import post_search
    from world.candidate_promise import promise_record
    plan={'mode':'list','seeds':[0,42,42]}
    with patch('world.search._cached_preview',side_effect=fake_preview):
        response=post_search({'brief':{},'seed_plan':plan,'count':6,'budget':512},{},{})
    assert response.status==200
    # JsonResponse exposes its Python payload as body.
    result=response.body
    assert result['budget']==2 and result['seed_plan']['seeds']==[0,42]
    row=result['results'][0]
    assert 'seed_plan' not in row
    record=promise_record(row,seed=row['seed'],build_inputs_hash=row['inputs_hash'])
    assert record['seed']==row['seed'] and record['inputs_match'] is True and 'seed_plan' not in record
    held=promise_record({**row,'seed_plan':result['seed_plan']},seed=row['seed'],build_inputs_hash=row['inputs_hash'])
    assert held==record


def test_the_route_prepares_once_and_the_search_runs_what_it_read():
    from studio_routes.actions import post_search
    with patch('world.search_seed_plan.prepare',side_effect=prepare) as reads,\
            patch('world.search.search_candidates',return_value={'results':[],'budget':3}) as run:
        response=post_search({'brief':{},'seed_plan':{'mode':'list','seeds':'4 5 6'},'count':12,'budget':512},{},{})
    assert response.status==200 and reads.call_count==1
    assert run.call_args.kwargs['seed_plan']=={'mode':'list','seeds':[4,5,6]}
    assert (run.call_args.kwargs['count'],run.call_args.kwargs['budget'])==(3,3)


def test_progressive_job_polls_retain_source_and_the_same_final_order():
    import time
    from studio_routes.actions import post_search
    from world.jobs import MemoryGate
    from world.search_jobs import SearchJobs
    jobs=SearchJobs(MemoryGate())
    plan={'mode':'sequential','start':0,'step':7}
    with patch('world.search_jobs.SEARCH_JOBS',jobs),patch('world.search._cached_preview',side_effect=fake_preview):
        expected=wire_result(search({},count=6,budget=24,seed_plan=plan))
        started=post_search({'progressive':True,'brief':{},'count':6,'budget':24,'seed_plan':plan},{},{})
        assert started.status==202
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            answer=post_search({'job_id':started.body['job_id']},{},{})
            if answer.body['status'] in {'completed','failed'}: break
            time.sleep(.005)
    assert answer.body['status']=='completed'
    assert answer.body['seed_plan']==plan and answer.body['search_seed'] is None
    assert [row['seed'] for row in answer.body['results']]==[row['seed'] for row in expected['results']]
