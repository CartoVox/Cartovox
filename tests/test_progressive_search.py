"""Progress never changes deterministic results or leaks queued search work."""
import copy
import threading
import time
from unittest.mock import patch

import pytest

from world.brief import starter_brief
from world.jobs import MemoryGate
from world.search import search_candidates
from world.search_jobs import SearchJobs
from tests.test_story_contract import metrics


def test_progress_is_detached_and_final_ranking_identical():
    def preview(seed, *_args, **_kwargs):
        fields = metrics()
        fields['shape_signature'] = [seed % 13] * 288
        return {'seed': seed, 'metrics': fields, 'thumbnail': 'test', 'stats': {}}
    progress = []
    def report(data):
        progress.append(copy.deepcopy(data))
        for row in data['results']:
            row['metrics']['coast_complexity'] = -999
            row['contract']['score'] = -999
            row['contract']['checks'].clear()
    with patch('world.search._cached_preview', side_effect=preview):
        plain = search_candidates(starter_brief(), budget=9, count=3)
        streamed = search_candidates(starter_brief(), budget=9, count=3,
                                     on_progress=report)
    assert streamed == plain
    assert [row['completed'] for row in progress] == list(range(1, 10))
    assert all(row['contract']['passed'] for item in progress for row in item['results'])
    assert progress[0]['results'] and progress[0]['completed'] < plain['budget']


def test_cancel_stops_before_evaluating_the_next_seed():
    with patch('world.search._cached_preview') as preview:
        with pytest.raises(InterruptedError):
            search_candidates(starter_brief(), cancelled=lambda: True)
    preview.assert_not_called()


def _released(gate):
    deadline = time.monotonic() + 5
    while gate.occupant() is not None and time.monotonic() < deadline:
        time.sleep(.005)
    assert gate.occupant() is None


def test_jobs_publish_early_then_final_without_duplicate_launches():
    gate = MemoryGate()
    jobs = SearchJobs(gate)
    early, finish, done = threading.Event(), threading.Event(), threading.Event()
    def runner(report, cancelled):
        report({'completed': 1, 'budget': 2, 'results': [{'seed': 7}]})
        early.set()
        assert finish.wait(5)
        done.set()
        return {'budget': 2, 'results': [{'seed': 8}]}
    data, status = jobs.launch(runner)
    try:
        assert status == 202 and early.wait(5)
        snapshot, _ = jobs.poll(data['job_id'])
        assert snapshot['status'] == 'running' and snapshot['results'][0]['seed'] == 7
        snapshot['results'][0]['seed'] = 999
        assert jobs.poll(data['job_id'])[0]['results'][0]['seed'] == 7
        assert jobs.launch(runner)[1] == 409
    finally:
        finish.set()
    assert done.wait(5)
    _released(gate)
    final, _ = jobs.poll(data['job_id'])
    assert final['status'] == 'completed' and final['results'] == [{'seed': 8}]


def test_cancelled_queued_search_never_runs_and_history_is_bounded():
    gate = MemoryGate()
    gate.acquire('world', 'building', 'generation')
    jobs = SearchJobs(gate)
    called = threading.Event()
    def runner(*_args):
        called.set()
        return {'budget': 0, 'results': []}
    ids = []
    for _ in range(10):
        data, status = jobs.launch(runner)
        assert status == 202 and data['status'] == 'queued'
        ids.append(data['job_id'])
        assert jobs.poll(ids[-1], cancel=True)[0]['status'] == 'cancelled'
    assert len(jobs.jobs) == 8
    assert gate.pending() == []
    assert jobs.poll(ids[0])[1] == 404
    gate.release('world', 'building')
    _released(gate)
    assert not called.is_set()


def test_async_route_polls_same_job_and_reports_worker_errors():
    from studio_routes.actions import post_search, post_variations
    jobs = SearchJobs(MemoryGate())
    with patch('world.search_jobs.SEARCH_JOBS', jobs):
        assert post_variations({'job_id': 'unknown'}, {}, {}).status == 404
        started = post_search({'progressive': True, 'width': 'bad'}, {}, {})
        assert started.status == 202
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            answer = post_search({'job_id': started.body['job_id']}, {}, {})
            if answer.body['status'] == 'failed':
                break
            time.sleep(.005)
        assert answer.body['status'] == 'failed'
        assert 'bad' in answer.body['error']


# --- the shortlist kept up to date, and the polls that carry it -------------

def _ranked_from_scratch(pool, count):
    """The ranking as it was written before it was kept incrementally."""
    from world.metrics import shape_distance
    from world.search import _quality
    if not pool:
        return []
    remaining = sorted(pool, key=_quality, reverse=True)
    selected, nearest = [remaining.pop(0)], [None]
    while remaining and len(selected) < count:
        def rank(candidate):
            gap = min(shape_distance(candidate, chosen) for chosen in selected)
            return _quality(candidate) + min(gap, 0.35) * 48.0
        winner = max(remaining, key=rank)
        nearest.append(round(min(shape_distance(winner, item) for item in selected), 3))
        selected.append(winner)
        remaining.remove(winner)
    return list(zip([row['seed'] for row in selected], nearest))


@pytest.mark.parametrize('trial', range(12))
def test_the_kept_shortlist_is_the_whole_pool_ranked_again_after_every_seed(trial):
    import numpy as np
    from world.search import _Shortlist
    rng = np.random.default_rng(trial)
    pool, shortlist = [], _Shortlist(int(rng.integers(1, 13)))
    for seed in range(int(rng.integers(1, 60))):
        # Few distinct values, so ties in quality and in rank are common.
        row = {'seed': seed, 'contract': {'score': float(rng.choice([50, 75, 100]))},
               'metrics': {'shape_signature': [int(v) for v in rng.integers(0, 3, 288)],
                           'coast_complexity': float(rng.choice([0, 20, 40])),
                           'largest_land_share': float(rng.choice([.3, .5])),
                           'major_continent_count': int(rng.integers(1, 4)),
                           'island_count': int(rng.integers(0, 3))}}
        pool.append(row)
        shortlist.add(row)
        expected = _ranked_from_scratch(pool, shortlist.count)
        assert [(pick[0]['seed'], pick[2]) for pick in shortlist.picks] == expected


def test_every_shortlisted_world_says_how_far_it_is_from_its_nearest_pick():
    from world.search import _diverse_shortlist
    rows = [{'seed': seed, 'contract': {'score': 100.0},
             'metrics': {'shape_signature': [seed] * 288}} for seed in range(4)]
    picked = _diverse_shortlist(rows, 3)
    assert all(row['nearest_selected_distance'] is not None for row in picked)
    assert _diverse_shortlist(rows[:1], 3)[0]['nearest_selected_distance'] is None


def test_a_poll_carries_only_what_changed_and_each_picture_once():
    gate = MemoryGate()
    jobs = SearchJobs(gate)
    steps, go = threading.Semaphore(0), threading.Semaphore(0)
    # The launch answers with the whole state, so a report made before it
    # returns is in that answer, not in the next poll. Hold the first report
    # until the launch has answered, so the poll below is the one to carry it.
    launched = threading.Semaphore(0)

    def runner(report, cancelled):
        assert launched.acquire(timeout=5)
        report({'brief': {'thesis': 'x'}, 'completed': 1, 'budget': 3,
                'results': [{'seed': 1, 'thumbnail': 'one', 'quality_score': 5}]})
        steps.release()
        assert go.acquire(timeout=5)
        report({'brief': {'thesis': 'x'}, 'completed': 2, 'budget': 3,
                'results': [{'seed': 2, 'thumbnail': 'two', 'quality_score': 9},
                            {'seed': 1, 'thumbnail': 'one', 'quality_score': 6}]})
        steps.release()
        assert go.acquire(timeout=5)
        return {'brief': {'thesis': 'x'}, 'budget': 3,
                'results': [{'seed': 2, 'thumbnail': 'two', 'quality_score': 9},
                            {'seed': 1, 'thumbnail': 'one', 'quality_score': 6}]}

    data, _ = jobs.launch(runner)
    launched.release()
    assert steps.acquire(timeout=5)
    first, _ = jobs.poll(data['job_id'], since=data['rev'])
    assert first['brief'] == {'thesis': 'x'} and first['order'] == [1]
    assert first['results'] == [{'seed': 1, 'thumbnail': 'one', 'quality_score': 5}]
    go.release()
    assert steps.acquire(timeout=5)
    second, _ = jobs.poll(data['job_id'], since=first['rev'])
    # The new world comes with its picture; the changed one without; the
    # brief, unchanged, not at all.
    assert 'brief' not in second and second['order'] == [2, 1]
    assert second['results'] == [{'seed': 2, 'thumbnail': 'two', 'quality_score': 9},
                                 {'seed': 1, 'quality_score': 6}]
    go.release()
    _released(gate)
    final, _ = jobs.poll(data['job_id'], since=second['rev'])
    assert final['status'] == 'completed' and final['results'] == []
    assert final['order'] == [2, 1] and final['completed'] == 3
    # A poll without a revision is the whole state, as it always was.
    whole, _ = jobs.poll(data['job_id'])
    assert [row.get('thumbnail') for row in whole['results']] == ['two', 'one']


def test_a_returning_shortlist_card_reaches_a_browser_that_never_saw_it():
    job = {'rev': 0, 'fields': {}, 'rows': {}, 'order': []}
    kept = {'seed': 1, 'thumbnail': 'one'}
    returning = {'seed': 2, 'thumbnail': 'two'}

    # The worker ranked the second card briefly between two browser polls.
    SearchJobs._update(job, {'results': [kept, returning]})
    SearchJobs._update(job, {'results': [kept]})
    seen = SearchJobs._snapshot(job)
    assert seen['results'] == [kept]

    SearchJobs._update(job, {'results': [returning, kept]})
    delta = SearchJobs._snapshot(job, since=seen['rev'])
    assert delta['order'] == [2, 1]
    assert delta['results'] == [returning]
    assert SearchJobs._snapshot(job, since=delta['rev'])['results'] == []


def test_the_browser_receives_what_it_reads_and_taste_reads_it_back():
    from world.search import wire_candidate
    from world.taste import assess_candidate_taste, normalize_taste_profile
    fields = metrics(plate_count=9)
    fields['shape_signature'] = [i % 16 for i in range(288)]
    candidate = {'seed': 4, 'preset': 'balanced', 'thumbnail': 'pic',
                 'elapsed_ms': 3, 'preview': {'note': 'small'},
                 'stats': {'continent_count': 3, 'island_count': 16,
                           'land_fraction_pct': 30, 'usable_land_pct': 50},
                 'metrics': fields,
                 'contract': {'archetype': 'balanced', 'passed': True,
                              'status': 'match', 'score': 100, 'checks': []},
                 'taste': {'applied': False, 'bonus': 0.0, 'explanation': 'off'}}
    row = wire_candidate(candidate)
    assert set(row) == {'seed', 'preset', 'thumbnail', 'stats', 'metrics',
                        'contract', 'taste'}
    assert set(row['stats']) == {'continent_count', 'island_count', 'land_fraction_pct'}
    assert 'plate_count' not in row['metrics'] and 'archetype' not in row['contract']
    assert row['metrics']['shape_signature'] == '0123456789abcdef' * 18
    # A favourite carries the packed signature back, and taste reads it.
    profile = normalize_taste_profile({'influence': 'strong',
                                       'liked': [{'seed': 4, 'metrics': row['metrics']}]})
    assert profile['liked'][0]['metrics']['shape_signature'] == fields['shape_signature']
    assert assess_candidate_taste(candidate, profile)['liked_distance'] == 0.0


# --- ranking by how safely a card's checks hold at the build --------------

def _passing(seed, *, coast, largest, continents=4):
    """A balanced world that passes both of its preferences."""
    from world.metrics import evaluate_brief_contract
    fields = metrics(continents)
    fields.update(largest_land_share=largest, coast_complexity=coast,
                  shape_signature=[seed % 16] * 288)
    return {'seed': seed, 'metrics': fields,
            'contract': evaluate_brief_contract(starter_brief(), fields)}


def test_the_safest_pass_ranks_first_and_a_ragged_coast_no_longer_does():
    """All twelve shown cards passed everything in 39 searches of 40, so a
    coast-complexity bonus decided "Best brief match" -- and coast is the
    measure that moves most between card and build. A pass that sits on its
    bound is the card whose build changes its answer."""
    from world.search import _quality
    edge = _passing(1, coast=60, largest=.81)      # a point under 82%
    safe = _passing(2, coast=20, largest=.50)
    assert edge['contract']['score'] == safe['contract']['score'] == 100
    assert safe['contract']['build_margin'] > edge['contract']['build_margin']
    assert _quality(safe) > _quality(edge)
    # The coast alone no longer moves the order.
    rugged = _passing(3, coast=60, largest=.50)
    assert _quality(rugged) == _quality(safe)


def test_a_must_haves_margin_weighs_more_than_a_preferences():
    from world.metrics import _margin
    def checks(must_margin, prefer_margin):
        return [{'scored': True, 'hard': True, '_margin': must_margin},
                {'scored': True, 'hard': False, '_margin': prefer_margin}]
    assert _margin(checks(2.0, -2.0)) > 0 > _margin(checks(-2.0, 2.0))
    # Beyond two drifts a check is as safe as it gets.
    assert _margin(checks(9.0, 9.0)) == _margin(checks(2.0, 2.0)) == 1.0
    # Unread checks have no margin.
    assert _margin([{'scored': False, 'hard': True, '_margin': -5.0}]) == 0.0


def test_a_margin_reads_the_drift_the_build_brings():
    """A coastline gains 72% of its complexity at the Quick build's grid, so
    a card just under a ceiling on it is the one that fails built, and a
    card just over a floor on it is safe."""
    from world.metrics import _build_margin
    assert _build_margin('coast_complexity', 28.0, None, 30.0, 1) < -1
    assert _build_margin('coast_complexity', 31.0, 30.0, None, 1) > 1
    # A count passes at its bound: half a step either side is the edge.
    assert _build_margin('major_continent_count', 7.0, 3, 7, 1) == 0.5
    assert _build_margin('dragon_population', 3.0, 1, None, 1) is None


def test_a_near_miss_on_a_preference_ranks_above_a_far_one():
    """Pass/fail alone scored a size ratio of 1.9 against "graded continent
    sizes" (at least 2) the same as 1.05, so a shortlist that could keep
    every wish but one showed cards that all gave up the same one."""
    from world.metrics import evaluate_brief_contract
    from world.search import _quality, _range_miss
    brief = {**starter_brief(), 'must_have': ['exactly 4 major continents'],
             'prefer': ['graded continent sizes']}

    def card(ratio):
        fields = metrics(4)
        fields.update(continent_size_ratio=ratio, shape_signature=[1] * 288)
        return {'seed': 1, 'metrics': fields,
                'contract': evaluate_brief_contract(brief, fields)}
    near, far, kept = card(1.9), card(1.05), card(2.4)
    assert near['contract']['score'] == far['contract']['score'] < kept['contract']['score']
    assert _quality(kept) > _quality(near) > _quality(far)
    graded = next(check for check in near['contract']['checks']
                  if check.get('metric') == 'continent_size_ratio')
    assert 0 < _range_miss(graded) < 0.2
    # An avoided range is missed by how far inside it the value sits.
    assert _range_miss({'kind': 'range', 'passed': False, 'value': 11.0,
                        'low': 10.0, 'high': 20.0, 'outside': True,
                        'metric': 'highest_peak_m'}) == pytest.approx(1 / 3)
    assert _range_miss({**graded, 'passed': True}) is None


def test_every_measured_rule_has_a_build_drift():
    """A rule with no drift row was left out of the margin, so the cards
    that kept it best ranked as if it had not been asked."""
    from world.metrics import CARD_TO_BUILD_DRIFT, RULE_PHRASES
    asked = {metric for _terms, (metric, *_bounds), _complaint in RULE_PHRASES}
    assert asked <= set(CARD_TO_BUILD_DRIFT)
