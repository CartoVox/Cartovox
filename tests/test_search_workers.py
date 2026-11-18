"""Create's candidate cards drawn side by side (world/search_workers.py).

The workers are admitted by measured memory a worker and the machine's
cores, Low memory draws one card at a time, the cards come back in the
seeds' order so a search on several workers finds the same candidates in
the same order as one at a time, and a cancelled search stops.
"""
import pytest

import world.search as search
import world.search_workers as workers
from studio_routes.actions import card_policy
from world.brief import starter_brief
from world.generation_performance import RESERVE_BYTES, current_limit, worker_limit

GB = 1024**3
SMALL = {"width": 60, "height": 30}


def test_admission_is_bounded_by_cards_cores_and_memory():
    per = workers.worker_bytes(240, 120)
    # Too few cards for a worker to pay for itself.
    assert workers.admitted(workers.MIN_PARALLEL_CARDS - 1, per, 64 * GB, 64 * GB, cpus=18) == 1
    # The cores less one, and never past the cap.
    assert workers.admitted(36, per, 64 * GB, 64 * GB, cpus=4) == 3
    assert workers.admitted(36, per, 64 * GB, 64 * GB, cpus=64) == workers.MAX_WORKERS
    # Memory free now less the reserve, in whole workers.
    assert workers.admitted(36, per, RESERVE_BYTES + 3 * per, 64 * GB, cpus=18) == 3
    assert workers.admitted(36, per, RESERVE_BYTES, 64 * GB, cpus=18) == 1
    # At most half the memory installed, however much reads as free.
    assert workers.admitted(36, per, 64 * GB, 2 * per, cpus=18) == 1
    # Memory that cannot be read is no room.
    assert workers.admitted(36, per, 0, 0, cpus=18) == 1


def test_a_placed_climate_costs_a_worker_more():
    assert workers.worker_bytes(240, 120, climate=True) > workers.worker_bytes(240, 120)


def test_low_memory_draws_one_card_at_a_time():
    with card_policy({"memory_profile": "low_memory"}):
        assert current_limit() == 1
        assert workers.workers_for(36, 240, 120) == 1
    with card_policy({"memory_profile": "standard"}):
        assert current_limit() > 1
    with worker_limit(1):
        assert workers.workers_for(512, 240, 120, climate=True) == 1


def _search(monkeypatch, count, **options):
    monkeypatch.setattr(workers, "workers_for", lambda *_args, **_kw: count)
    search._PREVIEW_CACHE.clear()
    reports = []
    result = search.search_candidates(starter_brief("balanced"), count=4, budget=8,
                                      search_seed=11, on_progress=reports.append,
                                      **SMALL, **options)
    return search.wire_result(result), [(row["completed"], [card["seed"] for card in row["results"]])
                                        for row in reports]


def test_cards_drawn_side_by_side_are_the_cards_drawn_one_at_a_time(monkeypatch):
    alone, alone_reports = _search(monkeypatch, 1)
    together, together_reports = _search(monkeypatch, 3)
    assert together == alone
    # The browser hears the same reports in the same order.
    assert together_reports == alone_reports
    assert [row[0] for row in together_reports] == list(range(1, 9))


def test_variations_drawn_side_by_side_match(monkeypatch):
    def run(count):
        monkeypatch.setattr(workers, "workers_for", lambda *_args, **_kw: count)
        search._PREVIEW_CACHE.clear()
        return search.wire_result(search.controlled_variations(
            1234, starter_brief("balanced"), count=4, budget=8, **SMALL))
    assert run(3) == run(1)


def test_cards_come_back_in_the_order_asked():
    requests = [search._preview_options(seed, "balanced", 60, 30, {}, False)[1]
                for seed in (5, 3, 9, 1)]
    seeds = [card["seed"] for card in workers.draw_cards(requests, 2)]
    assert seeds == [5, 3, 9, 1]


def test_a_cancelled_draw_stops():
    requests = [search._preview_options(seed, "balanced", 60, 30, {}, False)[1]
                for seed in range(1, 9)]
    taken = []
    drawn = workers.draw_cards(requests, 2, cancelled=lambda: len(taken) >= 2)
    with pytest.raises(InterruptedError):
        for card in drawn:
            taken.append(card)
    assert len(taken) == 2


def test_a_cancelled_search_stops(monkeypatch):
    monkeypatch.setattr(workers, "workers_for", lambda *_args, **_kw: 2)
    search._PREVIEW_CACHE.clear()
    seen = []
    with pytest.raises(InterruptedError):
        search.search_candidates(starter_brief("balanced"), count=4, budget=8, search_seed=12,
                                 on_progress=seen.append, cancelled=lambda: len(seen) >= 3,
                                 **SMALL)
    assert len(seen) == 3
