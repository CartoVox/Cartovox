"""Work a build draws beside the rest (world/override.py ``_drawn_beside``).

The city plans are drawn beside the data maps, and the saved world's checks
run beside the checkpoints: the result, the error and the log lines come
back on the build's thread, in order; the run's worker policy goes with the
work; Low memory draws in place.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from world import override
from world.generation_performance import current_limit, worker_limit


def _draw(value, *, log):
    log(f"drew {value}")
    log("twice")
    return value, threading.current_thread().name, current_limit()


def test_beside_returns_on_the_callers_thread_with_its_log_in_order():
    ctx = SimpleNamespace(drawn_beside=[])
    lines = []
    with worker_limit(3):
        wait = override._drawn_beside(ctx, _draw, 7, log=lines.append)
    value, thread, limit = wait()
    assert value == 7 and thread.startswith("drawn-beside") and limit == 3
    assert lines == ["drew 7", "twice"]
    # The publication's own wait, after it, neither raises nor logs again.
    assert wait(quiet=True)[0] == 7 and lines == ["drew 7", "twice"]
    assert ctx.drawn_beside == [wait]


def test_low_memory_draws_in_place():
    ctx = SimpleNamespace(drawn_beside=[])
    lines = []
    with worker_limit(1):
        wait = override._drawn_beside(ctx, _draw, 2, log=lines.append)
        assert lines == ["drew 2", "twice"]
    assert wait()[1] == threading.current_thread().name
    assert ctx.drawn_beside == []


def test_an_error_beside_is_raised_where_it_is_taken():
    def broken():
        raise ValueError("no plans")
    ctx = SimpleNamespace(drawn_beside=[])
    with worker_limit(2):
        wait = override._drawn_beside(ctx, broken)
    with pytest.raises(ValueError, match="no plans"):
        wait()
    assert wait(quiet=True) is None
