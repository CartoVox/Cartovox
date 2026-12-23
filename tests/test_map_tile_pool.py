"""The World map's tile workers (world/map_tile_pool.py): the same bytes as
the server's own drawing, a tile drawn in the server whenever the workers
cannot, the open world followed, and the author's tiles ahead of the tiles
drawn ahead of them."""
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
import json
import threading
import time

import numpy as np
import pytest

from world import map_tile_pool, map_tiles


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "world_test"
    root.mkdir()
    yy, xx = np.mgrid[:48, :96]
    elevation = (1000 * np.sin(xx * 2 * np.pi / 96) + 400 * np.cos(yy * np.pi / 48)).astype(np.float32)
    lake = (xx - 25) ** 2 + (yy - 23) ** 2 < 15
    np.savez_compressed(root / "world_data.npz", elevation=elevation,
                        land=elevation > 0, lake=lake, salt_pan=np.zeros_like(lake),
                        is_river=np.zeros_like(lake), biome_id=np.where(elevation > 0, 12, 0),
                        canopy=np.zeros_like(elevation))
    (root / "world_config.json").write_text(json.dumps({"width": 96, "height": 48,
                                                        "lake_display_profile": "scientific"}))
    (root / "world_summary.json").write_text('{}')
    (root / "hydrology_graph.json").write_text(json.dumps({"river_reaches": [{
        "id": 0, "start": {"row": 18, "column": 17},
        "end": {"row": 29, "column": 36}, "cells": [18 * 96 + 17, 23 * 96 + 26, 29 * 96 + 36],
        "stream_order": 2, "mean_discharge_m3s": 15}]}))
    return root


@pytest.fixture
def installed(monkeypatch):
    """Install a pool as the server's for one test; closed afterwards."""
    made = []

    def install(pool):
        made.append(pool)
        monkeypatch.setattr(map_tile_pool, "_POOL", pool)
        return pool

    yield install
    for pool in made:
        pool.close()


class Manual:
    """An executor whose drawings run when the test says; a preparation
    (loading the source) runs at once, in the test's process."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pending = []
        self.order = []
        self.shut = False
        self.prepared = []

    def submit(self, fn, *args):
        if self.shut:
            raise RuntimeError("cannot schedule new futures after shutdown")
        future = Future()
        if fn is map_tile_pool._worker_prepare:
            self.prepared.append(args[0])
            future.set_result(fn(*args))
            return future
        with self.lock:
            self.pending.append((future, fn, args))
            self.order.append(args[0])
        return future

    def run(self, plan=None):
        """Run the pending drawing of ``plan`` (the oldest if None)."""
        with self.lock:
            index = 0 if plan is None else next(
                i for i, (_f, _fn, args) in enumerate(self.pending) if args[0] is plan)
            future, fn, args = self.pending.pop(index)
        try:
            future.set_result(fn(*args))
        except BaseException as exc:  # noqa: BLE001 - handed to the waiter
            future.set_exception(exc)

    def run_all(self):
        while self.pending:
            self.run()

    def shutdown(self, wait=True, cancel_futures=False):
        self.shut = True
        if cancel_futures:
            with self.lock:
                for future, _fn, _args in self.pending:
                    future.cancel()
                self.pending.clear()


def _wait(condition, limit=10.0):
    deadline = time.monotonic() + limit
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _kinds(plans):
    return [(plan.level, plan.x, plan.y) for plan in plans]


def test_workers_draw_the_same_bytes_as_the_server(world, installed):
    """Real worker processes, spawned: each tile, picture and ink, is the
    server's own drawing to the byte."""
    tiles = [("relief", 1, 1, 0), ("relief", 3, 5, 3), ("biomes", 2, 3, 1)]
    here = {}
    for view, level, x, y in tiles:
        png = map_tiles.render_tile(str(world), view, level, x, y)
        here[(view, level, x, y)] = (png.read_bytes(), png.with_suffix(".json").read_bytes())
    for path in (world / ".map-tiles").iterdir():
        path.unlink()
    pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 2))
    pool.warm_ahead = False
    assert pool.target(str(world)) and pool.wait_ready(120)
    assert pool.stats["shared_bytes"] >= 96 * 48 * 4
    for view, level, x, y in tiles:
        png = map_tiles.render_tile(str(world), view, level, x, y)
        assert (png.read_bytes(), png.with_suffix(".json").read_bytes()) == here[(view, level, x, y)]
    assert pool.stats["drawn"] == len(tiles) and pool.stats["here"] == 0


def test_a_place_drawn_in_all_its_views_is_the_same_bytes_as_each_alone(world, installed):
    """An export draws every view of a place on one worker
    (map_tiles.render_place): the same files, whoever draws them, and
    nothing is drawn twice."""
    views = ("relief", "biomes")
    alone = {view: map_tiles.render_tile(str(world), view, 2, 3, 1) for view in views}
    alone = {view: (path, path.read_bytes(), path.with_suffix(".json").read_bytes()) for view, path in alone.items()}
    layers = {view: map_tiles.revision(str(world), view) for view in views}

    def again():
        for path in (world / ".map-tiles").iterdir():
            path.unlink()
        asked = []
        for _twice in range(2):
            paths = map_tiles.render_place(str(world), layers, 2, 3, 1, before=lambda: asked.append(True))
            assert [(path, path.read_bytes(), path.with_suffix(".json").read_bytes()) for path in paths] == \
                [alone[view] for view in views]
        assert asked == [True]
    again()
    pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 1))
    pool.warm_ahead = False
    assert pool.target(str(world)) and pool.wait_ready(120)
    again()
    assert pool.stats["drawn"] == 2 and pool.stats["here"] == 0
    with pytest.raises(map_tiles.StaleTileRevision):
        map_tiles.render_place(str(world), {"relief": "older"}, 2, 3, 1)


def test_an_export_leaves_workers_to_the_map_while_the_author_looks(monkeypatch):
    from world import offline_web_map
    asked = [True]
    monkeypatch.setattr(map_tile_pool, "active", lambda: type(
        "Pool", (), {"asked_lately": staticmethod(lambda _seconds: asked[0])}))
    turns = offline_web_map._Turns(4)
    with turns, turns:
        third = threading.Thread(target=turns.__enter__, daemon=True)
        third.start()
        third.join(.3)
        assert third.is_alive() and turns.busy == 2
        asked[0] = False
        third.join(5)
        assert not third.is_alive() and turns.busy == 3


def test_workers_draw_at_the_servers_revision_after_its_code_changed(world, installed,
                                                                     monkeypatch):
    """Run from source, a tile's revision names the renderer code
    (render_cache.renderer_source_hash), worked out once a process. Workers
    are spawned after the server: renderer code saved between the two (a
    second session editing world/, a pull) gave them another revision, and
    every World map tile they drew came back "The world changed while the
    tile was drawing." (409) until the app restarted. They draw at the
    server's revision, handed over as they start."""
    from world import render_cache
    monkeypatch.setattr(render_cache, "renderer_source_hash",
                        lambda: "the renderer code the server started with")
    render_cache.app_revision.cache_clear()
    try:
        server_revision = map_tiles.revision(str(world), "relief")
        pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 1))
        pool.warm_ahead = False
        assert pool.target(str(world)) and pool.wait_ready(120)
        png = map_tiles.render_tile(str(world), "relief", 1, 1, 0,
                                    expected_revision=server_revision)
        assert png.is_file() and png.name.startswith(server_revision)
        assert pool.stats["drawn"] == 1 and pool.stats["here"] == 0
    finally:
        render_cache.app_revision.cache_clear()


class Broken(Manual):
    """Workers that load the world, then die drawing a tile."""

    def submit(self, fn, *args):
        if fn is map_tile_pool._worker_prepare:
            return super().submit(fn, *args)
        future = Future()
        future.set_exception(BrokenProcessPool("a worker died"))
        return future


def test_a_broken_pool_draws_the_tile_in_the_server(world, installed, monkeypatch):
    monkeypatch.setattr(map_tiles, "warm_source", lambda *a, **k: None)
    started = []

    def start(size, gathered):
        started.append(size)
        return Broken()

    pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 2, executor_for=start,
                                            log=lambda _line: None))
    pool.warm_ahead = False
    for x in range(map_tile_pool.MAX_BREAKS + 2):
        png = map_tiles.render_tile(str(world), "relief", 2, x, 1)
        assert png.is_file() and png.with_suffix(".json").is_file()
    # A new pool after each break, until the session gives up on them.
    assert len(started) == map_tile_pool.MAX_BREAKS
    assert pool.stats["breaks"] == map_tile_pool.MAX_BREAKS
    assert pool.stats["here"] == map_tile_pool.MAX_BREAKS
    assert pool.draw(map_tiles.tile_plan(str(world), "relief", 2, 7, 1)) is False


def test_a_failed_drawing_is_drawn_again_but_tile_errors_reach_the_route(world, installed, monkeypatch):
    executor = Manual()
    pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 2,
                                            executor_for=lambda size, gathered: executor))
    pool.warm_ahead = False
    monkeypatch.setattr(map_tiles, "warm_source", lambda *a, **k: None)
    assert pool.target(str(world)) and pool.wait_ready(5)

    def failing(plan):
        raise map_tile_pool._carried(MemoryError("out of memory in the worker"))

    monkeypatch.setattr(map_tiles, "draw_planned", failing)
    plan = map_tiles.tile_plan(str(world), "relief", 2, 1, 1)
    result = []
    thread = threading.Thread(target=lambda: result.append(pool.draw(plan)))
    thread.start()
    _wait(lambda: executor.pending)
    executor.run()
    thread.join(5)
    assert result == [False] and pool.stats["here"] == 1

    def changed(plan):
        raise map_tile_pool._carried(map_tiles.TileChangedWhileDrawing("moved"))

    monkeypatch.setattr(map_tiles, "draw_planned", changed)
    errors = []

    def ask():
        try:
            pool.draw(plan)
        except map_tiles.TileChangedWhileDrawing as exc:
            errors.append(exc)

    thread = threading.Thread(target=ask)
    thread.start()
    _wait(lambda: executor.pending)
    executor.run()
    thread.join(5)
    assert len(errors) == 1


def test_the_pool_follows_the_open_world(world, tmp_path, installed, monkeypatch):
    import shutil
    other = tmp_path / "other"
    shutil.copytree(world, other)
    third = tmp_path / "third"
    shutil.copytree(world, third)
    executors, sizes = [], {str(world): 4, str(other): 4, str(third): 2}

    def start(size, gathered):
        executors.append(Manual())
        return executors[-1]

    loaded = []
    monkeypatch.setattr(map_tiles, "warm_source", lambda folder, levels=(): loaded.append(folder))
    pool = installed(map_tile_pool.TilePool(
        size_for=lambda folder, _held: sizes[folder], executor_for=start))
    pool.warm_ahead = False
    assert pool.target(str(world)) and pool.wait_ready(5)
    # Its drawn parts are not kept: one worker makes them, then every
    # worker loads the world (one preparation each).
    assert loaded == [str(world)] * 5 and pool.size == 4
    from world import kept_answers
    monkeypatch.setattr(kept_answers, "arrays_held", lambda *a, **k: True)
    loaded.clear()
    assert pool.target(str(world))
    assert loaded == [], "the same world is not loaded again"
    # Until its saved fields change (an edit, a rebuild): then the workers
    # load it again, together, rather than each at its next tile.
    (world / "world_summary.json").write_text('{"edited": true}')
    assert pool.target(str(world)) and pool.wait_ready(5)
    assert loaded == [str(world)] * 4
    loaded.clear()
    # Another world: the same workers load it, and the opening view drawn
    # ahead is the new world's.
    assert pool.target(str(other)) and pool.wait_ready(5)
    assert loaded == [str(other)] * 4 and len(executors) == 1
    assert {job[0] for job in pool._seed} == {str(other)}
    # A world that wants fewer workers (more cells each): a smaller pool.
    assert pool.target(str(third)) and pool.wait_ready(5)
    assert len(executors) == 2 and executors[0].shut and pool.size == 2
    # A tile of another world, while the open one is in use, is drawn in
    # the server (an export beside the open world); once the open world has
    # been left a while, it takes the workers over.
    loaded.clear()
    monkeypatch.setattr(map_tiles, "draw_planned", lambda plan: (
        plan.png_path.write_bytes(b"png"), plan.json_path.write_text("{}")))
    plan = map_tiles.tile_plan(str(world), "relief", 2, 1, 1)
    assert pool.draw(plan) is False and loaded == []
    monkeypatch.setattr(map_tile_pool, "TAKE_OVER_AFTER_S", 0.0)
    result = []
    thread = threading.Thread(target=lambda: result.append(pool.draw(plan)))
    thread.start()
    _wait(lambda: executors[-1].pending)
    executors[-1].run()
    thread.join(5)
    assert result == [True] and loaded == [str(world)] * 2
    # Wound down (before a build), the next tile starts them again.
    pool.stop()
    assert executors[-1].shut and pool.held_bytes() == 0


def test_the_authors_tiles_go_before_the_tiles_drawn_ahead(world, installed, monkeypatch):
    executor = Manual()
    monkeypatch.setattr(map_tiles, "warm_source", lambda *a, **k: None)
    monkeypatch.setattr(map_tiles, "draw_planned", lambda plan: (
        plan.png_path.write_bytes(b"png"), plan.json_path.write_text("{}")))
    pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 2,
                                            executor_for=lambda size, gathered: executor))
    assert pool.target(str(world)) and pool.wait_ready(5)
    # Idle, the workers draw the opening view ahead: one at a time, so a
    # worker is always free for the author.
    _wait(lambda: len(executor.order) == 1)
    time.sleep(0.2)
    assert len(executor.order) == 1 and executor.order[0].level == map_tile_pool.OPENING_LEVELS[0]
    drawn_ahead = executor.order[0]
    results = []

    def ask(x, y):
        results.append(map_tiles.render_tile(str(world), "relief", 4, x, y))

    first = threading.Thread(target=ask, args=(10, 5))
    first.start()
    _wait(lambda: len(executor.order) == 2)
    assert _kinds(executor.order[1:]) == [(4, 10, 5)]
    # Both workers busy: the next tile of the author's waits, and goes first
    # when a worker is free, before anything drawn ahead.
    second = threading.Thread(target=ask, args=(11, 5))
    second.start()
    _wait(lambda: pool._waiting)
    executor.run(drawn_ahead)
    _wait(lambda: len(executor.order) == 3)
    assert _kinds(executor.order[2:]) == [(4, 11, 5)]
    time.sleep(0.2)
    assert len(executor.order) == 3, "nothing drawn ahead while both are busy"
    executor.run_all()
    first.join(5)
    second.join(5)
    assert len(results) == 2
    # Now ahead of where the author looks: the rest of their level round
    # those tiles first, then the level a zoom in asks for.
    def drawn_ahead_to(count):
        while executor.pending or len(executor.order) < count:
            if executor.pending:
                executor.run()
            else:
                _wait(lambda: executor.pending)

    drawn_ahead_to(12)
    pool.stop()
    ahead = _kinds(executor.order[3:12])
    assert all(level == 4 for level, _x, _y in ahead), ahead
    assert (4, 10, 5) not in ahead and (4, 11, 5) not in ahead
    # The tiles drawn ahead went through the same files and locks.
    assert not map_tiles._DRAWING


def test_a_tile_asked_for_while_it_is_drawn_ahead_waits_for_that_drawing(world, installed,
                                                                          monkeypatch):
    executor = Manual()
    monkeypatch.setattr(map_tiles, "warm_source", lambda *a, **k: None)
    monkeypatch.setattr(map_tiles, "draw_planned", lambda plan: (
        plan.png_path.write_bytes(b"png"), plan.json_path.write_text("{}")))
    pool = installed(map_tile_pool.TilePool(size_for=lambda _world, _held: 3,
                                            executor_for=lambda size, gathered: executor))
    assert pool.target(str(world)) and pool.wait_ready(5)
    _wait(lambda: executor.order)
    plan = executor.order[0]
    done = []
    asking = threading.Thread(target=lambda: done.append(map_tiles.render_tile(
        str(world), plan.view, plan.level, plan.x, plan.y,
        projection=plan.options["projection"])))
    asking.start()
    time.sleep(0.2)
    assert not done
    executor.run(plan)
    asking.join(5)
    assert done == [plan.png_path]
    # Drawn once: the author's request found the drawing ahead's files.
    assert sum(1 for p in executor.order if (p.level, p.x, p.y) == (plan.level, plan.x, plan.y)) == 1
    pool.stop()


def test_pool_size_leaves_cores_and_memory():
    gb = 1024 ** 3
    cells = 1440 * 720
    # Cores less two, at most twelve.
    assert map_tile_pool.pool_size(cells, cpus=24, available=200 * gb, total=256 * gb) == 12
    assert map_tile_pool.pool_size(cells, cpus=8, available=200 * gb, total=256 * gb) == 6
    # Memory: available less the reserve, at most a quarter of what is
    # installed (they stay while a world is open).
    each = map_tile_pool.worker_bytes(cells)
    assert map_tile_pool.pool_size(cells, cpus=24, available=5 * gb, total=64 * gb) == int(
        (5 * gb - 2 * gb) // each)
    assert map_tile_pool.pool_size(cells, cpus=24, available=30 * gb, total=32 * gb) == int(
        (32 * gb // 4) // each) == 11
    # Fewer than two: none, the server draws.
    assert map_tile_pool.pool_size(cells, cpus=3, available=200 * gb, total=256 * gb) == 0
    assert map_tile_pool.pool_size(cells, cpus=24, available=2 * gb, total=4 * gb) == 0
    assert map_tile_pool.pool_size(cells, cpus=24, available=0, total=0) == 0
    # Settings' memory allowance, and the measuring override.
    assert map_tile_pool.pool_size(cells, cpus=24, available=64 * gb, total=64 * gb,
                                   allowance=3 * each) == 3
    assert map_tile_pool.pool_size(cells, cpus=1, available=0, total=0, setting="5") == 0
    assert map_tile_pool.pool_size(cells, cpus=8, available=16 * gb, total=32 * gb,
                                   setting="5") == 5
    assert map_tile_pool.pool_size(cells, cpus=8, available=16 * gb, total=32 * gb,
                                   allowance=2 * each, setting="8") == 2
    assert map_tile_pool.pool_size(cells, cpus=24, available=64 * gb, total=64 * gb,
                                   setting="0") == 0


def test_a_build_winds_the_workers_down(monkeypatch):
    from world import jobs
    stopped = []
    monkeypatch.setattr(map_tile_pool, "stop", lambda: stopped.append(True))
    jobs._release_read_caches()
    assert stopped == [True]


def test_scripts_draw_in_their_own_process(world):
    """Only the server enables the workers: a script's tile never spawns."""
    assert map_tile_pool.active() is None
    assert map_tile_pool.target(str(world)) is False
    assert map_tiles.render_tile(str(world), "relief", 0, 0, 0).is_file()


def test_a_large_pool_reserves_cpu_for_non_map_work_between_tile_requests():
    pool = map_tile_pool.TilePool()
    for size, speculative in ((1, 1), (2, 1), (3, 2), (12, 2)):
        pool._size = size
        assert pool._warm_slots() == speculative


def test_prepared_buffers_remain_read_only_and_live_after_unlink(world, tmp_path):
    import tempfile
    from world import shared_tile_source
    with tempfile.NamedTemporaryFile(dir=tmp_path) as file:
        snapshot = shared_tile_source.write(str(world), (1,), file.name)
        shared_tile_source.install(file.name, snapshot)
        first = map_tiles._SOURCES[snapshot[0]]
        shared_tile_source.install(file.name, snapshot)
        second = map_tiles._SOURCES[snapshot[0]]
    np.testing.assert_array_equal(first.elevation, second.elevation)
    assert first.level_run_lock is not second.level_run_lock
    assert first.level_runs is not second.level_runs
    with pytest.raises(ValueError):
        first.elevation[0, 0] = 33
    assert not second.land_side.flags.writeable


def test_small_machine_override_cannot_exceed_free_memory(monkeypatch, world):
    monkeypatch.setenv(map_tile_pool.ENV, "12")
    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (1024**3, 8 * 1024**3))
    assert map_tile_pool.machine_pool_size(str(world)) == 0


def test_workers_draw_beside_a_finished_builds_library_but_not_beside_a_build(monkeypatch, world):
    from world import jobs
    gate = jobs.MemoryGate()
    registry = jobs.JobRegistry(gate=gate)
    monkeypatch.setattr(jobs, "MEMORY_GATE", gate)
    monkeypatch.setattr(jobs, "REGISTRY", registry)
    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (16 * 1024**3, 32 * 1024**3))
    monkeypatch.setattr("world.generation_performance.physical_cores", lambda: 4)
    monkeypatch.setattr("world.performance.usable_cpus", lambda: 4)
    assert map_tile_pool.machine_pool_size(str(world)) == 2
    gate._running[("generation", "new")] = "generation"
    assert map_tile_pool.machine_pool_size(str(world)) == 0
    registry._publishing.add("new")
    assert map_tile_pool.machine_pool_size(str(world)) == 2
    # Create's Sketch refining into Quick or Full simulates a second time.
    from world import progressive
    finer = progressive._Refinement("full")
    monkeypatch.setitem(progressive._active, world, finer)
    assert map_tile_pool.machine_pool_size(str(world)) == 2
    finer.simulating = True
    assert map_tile_pool.machine_pool_size(str(world)) == 0
    finer.simulating = False
    gate._running[("render_studio", "poster")] = "render_studio"
    assert map_tile_pool.machine_pool_size(str(world)) == 0


def test_short_river_segments_are_buffers_too(tmp_path, monkeypatch):
    """A Full source can have over 25,000 sub-4 KiB arrays. Inlining these
    made the message too big and silently fell back to private copies."""
    import tempfile
    from types import SimpleNamespace
    from world import shared_tile_source
    lines = [np.arange(24, dtype=np.float32) + i for i in range(100)]
    key = (str(tmp_path), "revision")
    monkeypatch.setattr(map_tiles, "_SOURCES", {key: SimpleNamespace(runs=lines)})
    monkeypatch.setattr(map_tiles, "warm_source", lambda *_: None)
    with tempfile.NamedTemporaryFile(dir=tmp_path) as file:
        snapshot = shared_tile_source.write(str(tmp_path), (), file.name)
        shared_tile_source.install(file.name, snapshot)
    shared = map_tiles._SOURCES[key].runs
    np.testing.assert_equal(shared, lines)
    assert all(not segment.flags.writeable for segment in shared)
