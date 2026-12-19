"""The compute envelope is shared by all pools in a build interpreter."""
import threading
import time
from types import SimpleNamespace

import pytest

from world import generation_performance as gp
from world import transport_kernel


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(gp, "_BUILD", None)
    monkeypatch.setattr(gp, "_SLOTS", None)
    gp.physical_cores.cache_clear()
    yield
    gp.physical_cores.cache_clear()


@pytest.mark.parametrize("cores, seasons, kernel, side", [
    (1, 1, 1, 0), (4, 3, 1, 1), (8, 4, 1, 4), (18, 4, 4, 2)])
def test_seasons_times_kernel_plus_all_side_tasks(cores, seasons, kernel, side, monkeypatch):
    budget = gp.install_budget(cores)
    memory = {"available_bytes": 8 * 1024**3, "estimate_bytes": 2 * 1024**3}
    count = gp.workers_for(SimpleNamespace(width=1440, height=720), memory=memory)
    assert (count, gp.kernel_threads(count), budget.side) == (seasons, kernel, side)
    monkeypatch.setenv(transport_kernel.THREADS_ENV, "64")
    with transport_kernel.thread_scope(kernel):
        assert count * transport_kernel.threads() + side <= cores
    memory["available_bytes"] = 3 * 1024**3
    assert gp.workers_for(SimpleNamespace(width=1440, height=720), memory=memory) == 1


def test_independent_and_nested_side_pools_share_slots():
    budget = gp.install_budget(18)
    running = peak = 0
    lock = threading.Lock()

    def task():
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        with gp.SidePool(2) as nested:
            assert nested.submit(transport_kernel.threads).result(timeout=2) == 1
        time.sleep(.01)
        with lock:
            running -= 1

    with gp.SidePool(5) as first, gp.SidePool(5) as second:
        jobs = [pool.submit(task) for _ in range(6) for pool in (first, second)]
        for job in jobs:
            job.result(timeout=5)
    assert peak == budget.side


def test_mac_performance_cores_and_settings(monkeypatch):
    monkeypatch.setattr(gp.sys, "platform", "darwin")
    monkeypatch.setattr(gp.subprocess, "run", lambda cmd, **kw: SimpleNamespace(
        stdout="6" if cmd[-1] == "hw.perflevel0.physicalcpu" else "18"))
    assert gp.physical_cores() == 6
    monkeypatch.setattr("world.performance.usable_cpus", lambda: 4)
    assert gp.install_budget().cores == 4


def test_linux_hybrid_affinity_and_siblings(monkeypatch):
    monkeypatch.setattr(gp.os, "sched_getaffinity", lambda _: {0, 1, 2, 3, 5}, raising=False)
    monkeypatch.setattr(gp.Path, "read_text", lambda path:
                        "0-3" if path.name == "cpus" else
                        "0,2" if path.parts[-3] in ("cpu0", "cpu2") else "1,3")
    assert gp._linux_cores() == 2
