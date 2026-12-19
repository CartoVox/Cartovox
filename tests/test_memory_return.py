"""The server hands memory back after work (world/read_caches.py).

A tester had to close and reopen CartoVox before a region map would start:
each build, map and export left the server's read caches full, and the
memory check read them as memory in use. These check that repeated builds
in one process do not climb, that a release empties every cache, that the
memory checks count the caches as memory the app can free, and that a quiet
server releases them by itself.
"""

from __future__ import annotations

import dataclasses
import gc
import multiprocessing
import os
import shutil
import tracemalloc
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace

import pytest

from world import read_caches

GB = 1024 ** 3


@pytest.fixture(autouse=True)
def _no_release_from_other_tests_jobs(monkeypatch):
    """A job an earlier test started can finish during these and release
    the caches under them."""
    from world import jobs
    monkeypatch.setattr(jobs, "_hand_back_memory", lambda caches: None)


def _footprint() -> int:
    from world.app_memory import process_bytes
    return int(process_bytes(os.getpid()) or 0)


def test_repeated_builds_in_one_process_do_not_climb(tmp_path):
    """Four builds of a tiny world back to back, as the server runs them: the
    Python heap left after each (tracemalloc) and the process's memory as
    the platform counts it stay level once the first build has loaded the
    code and its tables."""
    # Physical footprint belongs to the entire process. An xdist worker
    # carries allocator arenas and background jobs from unrelated tests.
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        pool.submit(_measure_repeated_builds, tmp_path).result()


def _measure_repeated_builds(tmp_path):
    from generate import build_world
    from world.config import CONFIG
    cfg = dataclasses.replace(
        CONFIG, seed=11, width=96, height=48, moisture_iterations=12,
        current_iterations=20, erosion_passes=1, n_cradles=2, n_secondary=3,
        n_towns=8, generate_city_maps=False)

    def build(index: int) -> None:
        out = tmp_path / f"w{index}"
        build_world(dataclasses.replace(cfg, out_dir=str(out)), atlas_enabled=False)
        shutil.rmtree(out)
        read_caches.release()

    build(0)
    tracemalloc.start()
    try:
        build(1)
        gc.collect()
        traced = [tracemalloc.get_traced_memory()[0]]
        process = [_footprint()]
        for index in range(2, 4):
            build(index)
            gc.collect()
            traced.append(tracemalloc.get_traced_memory()[0])
            process.append(_footprint())
    finally:
        tracemalloc.stop()
    # Each build keeps nothing of the last: what is left grows by about a
    # tenth of a megabyte a build (names, log records), where keeping one
    # build's fields would add several.
    assert traced[-1] - traced[0] < 2 * 1024 ** 2, traced
    # The process itself, as the platform counts it: level within allocator
    # noise (8 MB over two builds on an M5 Pro), never a staircase.
    assert process[-1] - process[0] < 64 * 1024 ** 2, process


def test_a_release_empties_every_read_cache(monkeypatch):
    import importlib
    filled = []
    for name, attr, _lock in read_caches.DICT_CACHES:
        module = importlib.import_module(name)
        cache = getattr(module, attr)
        monkeypatch.setitem(cache, ("probe",), SimpleNamespace(nbytes=1024, base=None))
        filled.append(cache)
    assert read_caches.held_bytes() >= 1024 * len(filled)
    assert read_caches.release() >= len(filled)
    assert all(not cache for cache in filled)
    assert read_caches.held_bytes() == 0


def test_a_busy_cache_is_left_for_the_next_release(monkeypatch):
    from world import continent_views
    monkeypatch.setattr(read_caches, "LOCK_WAIT_S", 0.01)
    monkeypatch.setitem(continent_views._TILES, ("probe",), b"x" * 10)
    with continent_views._LOCK:
        import threading
        done = []
        thread = threading.Thread(target=lambda: done.append(read_caches.release()))
        thread.start()
        thread.join(5)
    assert done and continent_views._TILES
    read_caches.release()
    assert not continent_views._TILES


def test_the_memory_checks_count_what_the_app_can_free(monkeypatch, tmp_path):
    """2 GB free of 8 with 3 GB in the read caches is 5 GB for work: the
    region and export checks, the world preflight and the job's memory line
    all read it so, and a level refused on the raw reading fits."""
    from world import continent_views, plate_memory
    from world import region_maps as rm
    from world.generation_performance import RESERVE_BYTES
    from world.jobs import memory_budget
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (2 * GB, 8 * GB))
    for key in list(continent_views._ARRAYS):
        monkeypatch.delitem(continent_views._ARRAYS, key)
    monkeypatch.setitem(continent_views._ARRAYS, ("probe",),
                        SimpleNamespace(nbytes=3 * GB, base=None))
    assert read_caches.room_for_work() == (5 * GB, 8 * GB)
    assert rm.machine_room(str(tmp_path))["memory_available_bytes"] == 5 * GB
    assert memory_budget(4 * GB)["fits"] is True

    tile = 1 * GB
    monkeypatch.setattr(rm, "worker_bytes", lambda sf, n: tile)
    steps = [SimpleNamespace(step=0, kind="simulated", tiles=[{"halo": (0, 10, 0, 10)}],
                             cells=100, factor=1,
                             frame=SimpleNamespace(cell_km=1.0, w=10, h=10))]
    monkeypatch.setattr(rm, "cost_kind", lambda sf: "simulated")
    raw = rm.estimate(steps, {"memory_available_bytes": 2 * GB, "cpus": 4})
    counted = rm.estimate(steps, rm.machine_room(str(tmp_path)))
    assert tile + RESERVE_BYTES > 2 * GB
    assert raw["fits"] is False and counted["fits"] is True
    message = raw["refusal"]["message"].lower()
    assert "close other apps" in message
    assert not any(word in message for word in ("restart", "reopen", "relaunch"))


def test_the_counted_memory_never_exceeds_the_machine(monkeypatch):
    from world import continent_views, plate_memory
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (6 * GB, 8 * GB))
    monkeypatch.setitem(continent_views._ARRAYS, ("probe",),
                        SimpleNamespace(nbytes=5 * GB, base=None))
    assert read_caches.room_for_work() == (8 * GB, 8 * GB)
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (0, 0))
    assert read_caches.room_for_work() == (0, 0)


def test_a_quiet_server_releases_once_per_quiet_spell(monkeypatch):
    now = [0.0]
    released = []
    busy = [False]
    monkeypatch.setattr(read_caches, "release", lambda: released.append(now[0]) or 0)
    idle = read_caches.IdleRelease(lambda: busy[0], after_s=45, busy_s=0.25,
                                   clock=lambda: now[0])
    now[0] = 30.0
    assert not idle.check()
    # A status poll is not work; a map drawn is.
    idle.request_done(0.01)
    now[0] = 50.0
    assert idle.check() and released == [50.0]
    now[0] = 200.0
    assert not idle.check() and released == [50.0]
    idle.request_done(1.2)
    now[0] = 230.0
    assert not idle.check()
    # A running build is never quiet, however long since the last request.
    busy[0] = True
    now[0] = 400.0
    assert not idle.check()
    busy[0] = False
    now[0] = 446.0
    assert idle.check() and released == [50.0, 446.0]


@pytest.mark.skipif(not os.sys.platform.startswith("linux"), reason="glibc only")
def test_linux_trims_the_heap():
    from world import allocator
    allocator.trim_heap()


def test_a_map_being_read_is_not_a_quiet_server(monkeypatch):
    now = [0.0]
    released = []
    monkeypatch.setattr(read_caches, "release", lambda: released.append(now[0]) or 0)
    idle = read_caches.IdleRelease(lambda: False, after_s=45, busy_s=0.25, clock=lambda: now[0])
    # Fast answers from memory or disk: a status poll is not reading, tiles are.
    for path in ("/api/worlds/w/continent-tile?number=2&view=relief&level=3&x=1&y=2",
                 "/api/worlds/w/continents/2/labels?z=3&x=1&y=2",
                 "/api/worlds/w/map-tile?z=2", "/api/worlds/w/region-cell?fx=0.1"):
        now[0] += 40.0
        idle.request_done(0.003, path)
        assert not idle.check()
    now[0] += 40.0
    idle.request_done(0.003, "/api/jobs/123")
    now[0] += 10.0
    assert idle.check() and released == [now[0]]
