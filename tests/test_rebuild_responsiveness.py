"""Responsiveness during world rebuilds (AS-010 / B21).

Verifies that:
- Library listing (world/manager.py) reuses stat-checked summary facts, skips
  redundant index.json rewrites, and skips walking a world folder while a live
  build/rebuild job is actively writing to it.
- Job status polls and progress checkpoints (world/jobs.py) never hold
  REGISTRY.lock during OS health probes or checkpoint disk I/O, and restore
  sys.getswitchinterval() cleanly after active jobs end.
- Memory caches (world/app_memory.py, world/jobs.py) refresh expired readings
  in the background rather than blocking /api/generate/status.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from world import app_memory, jobs, manager


def _seed_world(root: Path, wid: str = "w_resp") -> Path:
    wdir = root / wid
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "world.json").write_text(json.dumps({
        "schema_version": 2,
        "id": wid,
        "name": "Aethel",
        "seed": 42,
        "preset": "earthlike",
        "created_at": 1700000000,
        "updated_at": 1700000000,
        "project_status": "completed",
        "active_revision": "r0001",
        "revisions": [{"id": "r0001", "kind": "generate"}],
    }), encoding="utf-8")
    (wdir / "world_summary.json").write_text(json.dumps({
        "names": {"world": "Aethel"},
        "planet": {"land_area_km2": 150_000_000, "land_fraction": 0.30,
                   "highest_point_m": 6200, "deepest_point_m": -8400},
        "landmasses": [{"id": 1, "area_km2": 80_000_000}],
    }), encoding="utf-8")
    return wdir


def test_library_index_skips_unchanged_summary_parses_and_index_rewrites(tmp_path, monkeypatch):
    wdir = _seed_world(tmp_path)
    calls = 0
    real_read_json = manager.read_json

    def counting_read(path, default=None):
        nonlocal calls
        if str(path).endswith("world_summary.json"):
            calls += 1
        return real_read_json(path, default)

    monkeypatch.setattr(manager, "read_json", counting_read)
    with manager._SUMMARY_FACTS_LOCK:
        manager._SUMMARY_FACTS_CACHE.clear()

    first = manager.rebuild_index(str(tmp_path))
    assert calls == 1
    assert first["worlds"][0]["stats"]["continent_count"] == 1
    index_path = tmp_path / "index.json"
    mtime1 = index_path.stat().st_mtime_ns

    # Second rebuild with nothing changed parses world_summary.json 0 times
    # and does not rewrite index.json.
    second = manager.rebuild_index(str(tmp_path))
    assert calls == 1
    assert index_path.stat().st_mtime_ns == mtime1
    assert second["worlds"][0]["stats"] == first["worlds"][0]["stats"]

    # Touching world_summary.json invalidates the stat signature and re-reads.
    (wdir / "world_summary.json").write_text(json.dumps({
        "names": {"world": "Aethel"},
        "planet": {"land_area_km2": 200_000_000, "land_fraction": 0.40,
                   "highest_point_m": 7100, "deepest_point_m": -9000},
        "landmasses": [{"id": 1, "area_km2": 90_000_000}, {"id": 2, "area_km2": 50_000_000}],
    }), encoding="utf-8")
    third = manager.rebuild_index(str(tmp_path))
    assert calls == 2
    assert third["worlds"][0]["stats"]["continent_count"] == 2


def test_library_index_reuses_cached_disk_use_and_stats_during_live_job(tmp_path, monkeypatch):
    wdir = _seed_world(tmp_path)
    first = manager.rebuild_index(str(tmp_path))
    cached_bytes = first["worlds"][0]["disk_bytes"]

    # Write a new file while simulating a live build job for this world.
    (wdir / "extra_temp.bin").write_bytes(b"x" * 65536)
    monkeypatch.setattr(manager, "_live_job_ids", lambda: {"w_resp"})
    during = manager.rebuild_index(str(tmp_path))
    assert during["worlds"][0]["disk_bytes"] == cached_bytes

    # Once the job ends, the next listing measures the updated size.
    monkeypatch.setattr(manager, "_live_job_ids", lambda: set())
    after = manager.rebuild_index(str(tmp_path))
    assert after["worlds"][0]["disk_bytes"] >= cached_bytes + 65536


def test_status_snapshot_and_checkpoint_write_do_not_hold_registry_lock(tmp_path, monkeypatch):
    reg = jobs.JobRegistry("test-resp")
    wid = "w_lock"
    reg.jobs[wid] = jobs.new_job(wid, 1, "earthlike", "start", "Step 1")
    reg._checkpoints[wid] = jobs.Checkpoint(wid, "resimulate", str(tmp_path))

    lock_held_in_health = []
    real_health = jobs.worker_health

    def spy_health(job):
        acquired = reg.lock.acquire(blocking=False)
        lock_held_in_health.append(not acquired)
        if acquired:
            reg.lock.release()
        return real_health(job)

    monkeypatch.setattr(jobs, "worker_health", spy_health)
    snap = reg.status_snapshot(wid, "", 0)
    assert snap["status"] == "running"
    assert lock_held_in_health == [False]

    lock_held_in_cp = []
    real_write = jobs.Checkpoint.write

    def spy_write(self, job, *, force=False):
        acquired = reg.lock.acquire(blocking=False)
        lock_held_in_cp.append(not acquired)
        if acquired:
            reg.lock.release()
        return real_write(self, job, force=force)

    monkeypatch.setattr(jobs.Checkpoint, "write", spy_write)
    _log_cb, progress_cb, _cancel_cb = reg.reporters(wid)
    progress_cb(0.5, "Step 2")
    assert lock_held_in_cp == [False]


def test_background_job_switch_interval_restores_cleanly():
    before = sys.getswitchinterval()
    jobs._enter_background_job()
    try:
        assert sys.getswitchinterval() <= 0.002
    finally:
        jobs._leave_background_job()
    assert abs(sys.getswitchinterval() - before) < 1e-6


def test_app_memory_measure_cached_refreshes_expired_reading_in_background(monkeypatch):
    done = threading.Event()
    calls = []

    def slow_measure():
        calls.append(1)
        if len(calls) > 1:
            time.sleep(0.05)
            done.set()
        return {"app_bytes": 100 * len(calls), "worker_bytes": 100, "window_bytes": None,
                "helper_count": 0, "processes": 1, "measure": "test"}

    monkeypatch.setattr(app_memory, "measure", slow_measure)
    with app_memory._CACHE_LOCK:
        app_memory._CACHE = (0.0, None)
        app_memory._REFRESHING = False

    first = app_memory.measure_cached()
    assert first["app_bytes"] == 100
    # Expire TTL manually; next call returns cached reading immediately (< 20 ms)
    # and refreshes asynchronously.
    with app_memory._CACHE_LOCK:
        app_memory._CACHE = (0.0, first)
    t0 = time.perf_counter()
    second = app_memory.measure_cached()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert second["app_bytes"] == 100
    assert elapsed_ms < 25.0
    assert done.wait(timeout=2.0)
    assert app_memory.measure_cached()["app_bytes"] == 200


def test_the_index_rebuilds_while_the_caller_holds_the_job_lock(tmp_path):
    """put_back rebuilds the index inside REGISTRY.lock; the live-job lookup
    must not wait on a lock its own thread holds."""
    import threading
    from world import manager
    from world.jobs import REGISTRY
    done = threading.Event()

    def rebuild():
        with REGISTRY.lock:
            manager.rebuild_index(str(tmp_path))
        done.set()

    worker = threading.Thread(target=rebuild, daemon=True)
    worker.start()
    assert done.wait(5), "rebuild_index hung on REGISTRY.lock held by its own thread"
