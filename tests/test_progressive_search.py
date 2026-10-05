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
            row['metrics']['shape_signature'][0] = -999
            row['contract']['score'] = -999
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
