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
    clear = gp.physical_cores.cache_clear
    clear()
    yield
    clear()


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
    monkeypatch.setattr(gp.Path, "read_text", lambda path, **_kwargs:
                        "0-3" if path.name == "cpus" else
                        "0,2" if path.parts[-3] in ("cpu0", "cpu2") else "1,3")
    assert gp._linux_cores() == 2


def test_windows_efficiency_classes_count_physical_records():
    def record(efficiency, size=48):
        return bytes(4) + size.to_bytes(4, "little") + bytes((1, efficiency)) + bytes(size - 10)

    assert gp._performance_processors(record(0) * 4) == 4
    assert gp._performance_processors(record(0) * 8 + record(1, 64) * 6) == 6
    assert gp._performance_processors(record(1)[:-1]) == 0


def test_studio_preflight_and_child_agree_on_four_cores(monkeypatch):
    monkeypatch.setattr(gp, "physical_cores", lambda: 4)
    monkeypatch.setattr("world.performance.usable_cpus", lambda: 8)
    cfg = SimpleNamespace(width=1440, height=720)
    room = {"available_bytes": 8 * 1024**3, "estimate_bytes": 2 * 1024**3}
    assert gp.workers_for(cfg, memory=room) == 3
    gp.install_budget()
    assert gp.workers_for(cfg, memory=room) == 3


def test_seasons_can_only_borrow_idle_slots(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(transport_kernel, "available", lambda: True)
    gp.install_budget(8)
    together = threading.Barrier(4)

    def season():
        with gp.season_allocation(4, 1) as width, transport_kernel.thread_scope(width):
            together.wait(timeout=5)
            with gp.SidePool(1) as nested:
                nested.submit(lambda: None).result(timeout=3)
            return width

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(lambda _: season(), range(4))) == 8
        # An active side task leaves only three slots for borrowing.
        with gp._SLOTS:
            def busy(_):
                with gp.season_allocation(4, 1) as width:
                    together.wait(timeout=5)
                    return width
            assert sum(pool.map(busy, range(4))) == 7


def test_publication_can_use_idle_capacity_and_returns_it(monkeypatch):
    from contextlib import ExitStack
    gp.install_budget(8)
    monkeypatch.setattr(gp, "_admit_artwork", lambda count, *_: count)
    with ExitStack() as reservations:
        assert gp.publication_workers(1000, reservations=reservations) == 6
        assert gp.foreground_cores() == transport_kernel.threads() == 1
        with gp._SLOTS:
            assert not gp._SLOTS.acquire(blocking=False)
    assert gp.foreground_cores() == 4
    with ExitStack() as reservations:
        assert gp.publication_workers(1000, reservations=reservations) == 6


def test_single_core_stage_writer_cannot_pack_in_parallel(monkeypatch):
    from world import stage_points
    gp.install_budget(1)
    batch = stage_points._Batch()
    callers = []
    monkeypatch.setattr(batch, "_keep", lambda *args: callers.append(threading.get_ident()))
    try:
        batch.submit("test", [], {}, 0)
        batch.wait()
        assert callers == [threading.get_ident()]
    finally:
        batch.close()


@pytest.mark.parametrize("cores", [1, 2, 4, 8])
def test_map_publication_products_share_the_foreground_and_bound_nested_pools(cores):
    from world.publication_work import Product, run_products

    budget = gp.install_budget(cores)
    lock = threading.Lock()
    running = peak = 0

    def work():
        nonlocal running, peak
        assert gp.foreground_cores() == 1
        with lock:
            running += 1
            peak = max(peak, running)
        try:
            # Stage compression can still occupy a side slot when a
            # checkpoint product joins its writers.
            with gp.SidePool(2) as extra:
                assert extra.submit(gp.kernel_threads).result(timeout=3) == 1
            time.sleep(.01)
        finally:
            with lock:
                running -= 1

    run_products([Product(str(i), (), work) for i in range(6)], workers=6)
    assert 1 <= peak <= budget.foreground
    assert gp.foreground_cores() == budget.foreground
