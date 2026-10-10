"""A cancel reaches the loops that report nothing (tester round 2026-09-23).

"When I am trying to cancel a world simulation, it often just ignores me
when I am pressing the Cancel Run button." A cancel was honoured only at the
next progress tick or log line, and the road network, the realm flood,
naming and lore have neither for long stretches on a large world. Those
loops now call `world.progress.checkpoint()`, which reaches the run's own
cancel probe through a thread-local.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

from world import progress
from world.jobs import GenerationCancelled
from world.progress import cancel_scope, checkpoint

ROOT = Path(__file__).resolve().parents[1]


def _refuse():
    raise GenerationCancelled("Cancelled by the author")


def test_outside_a_run_a_checkpoint_does_nothing():
    checkpoint()


def test_inside_a_run_a_checkpoint_asks_the_probe(monkeypatch):
    monkeypatch.setattr(progress, "CHECKPOINT_INTERVAL_S", 0.0)
    with cancel_scope(_refuse):
        with pytest.raises(GenerationCancelled):
            checkpoint()
    checkpoint()  # the scope is gone with the run


def test_the_probe_is_throttled_so_it_can_sit_in_an_inner_loop(monkeypatch):
    monkeypatch.setattr(progress, "CHECKPOINT_INTERVAL_S", 60.0)
    calls = []
    with cancel_scope(lambda: calls.append(1)):
        for _ in range(10000):
            checkpoint()
    assert len(calls) == 1


def test_a_scope_belongs_to_its_own_thread(monkeypatch):
    """Two runs never hear each other's cancel."""
    monkeypatch.setattr(progress, "CHECKPOINT_INTERVAL_S", 0.0)
    heard = []

    def other():
        try:
            checkpoint()
            heard.append("clear")
        except GenerationCancelled:
            heard.append("cancelled")

    with cancel_scope(_refuse):
        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
    assert heard == ["clear"]


def test_a_long_route_search_stops_when_cancelled(monkeypatch):
    from world.transport_routing import NativeRouter
    monkeypatch.setattr(progress, "CHECKPOINT_INTERVAL_S", 0.0)
    # Uneven costs make the native A* expand far more than one checkpoint
    # interval of cells before it can reach the far corner.
    cost = np.random.default_rng(7).uniform(1., 10., (400, 400))
    router = NativeRouter(np.ones((400, 400), dtype=bool), 6371.)
    with cancel_scope(_refuse):
        with pytest.raises(GenerationCancelled):
            router.solve(cost, (0, 0), (399, 399))
    # And the same search completes when nobody has cancelled.
    small = NativeRouter(np.ones((40, 40), dtype=bool), 6371.)
    path = small.solve(np.ones((40, 40)), (0, 0), (39, 39))
    assert path[0] == (0, 0) and path[-1] == (39, 39)


def test_building_and_rebuilding_install_the_probe():
    generate = (ROOT / "generate.py").read_text(encoding="utf-8")
    override = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    assert "cancel_scope(cancel_callback)" in generate
    assert "cancel_scope(cancel_callback)" in override
    settlement = (ROOT / "world" / "settlement.py").read_text(encoding="utf-8")
    routing = (ROOT / "world" / "transport_routing.py").read_text(encoding="utf-8")
    # Realm flooding in settlements; route and shore searches in the router.
    assert settlement.count("checkpoint()") >= 1
    assert routing.count("checkpoint()") >= 2


def test_a_cancel_pressed_before_the_run_has_an_id_is_kept():
    controls = (ROOT / "web" / "create-generation-controls.js").read_text(
        encoding="utf-8")
    runner = (ROOT / "web" / "generation-runner.js").read_text(encoding="utf-8")
    assert "state.cancelWhenStarted = true;" in controls
    assert "if (state.cancelWhenStarted && state.activeJobId) {" in runner
    # After "Stop after this plate" the button cancels the whole run.
    assert "&& !data.skip_remaining_atlas;" in runner
