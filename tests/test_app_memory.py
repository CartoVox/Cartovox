"""The whole app's memory, with the build's share (world/app_memory.py).

A tester's build window said the worker used 11 GB while Task Manager said
CartoVox used 23.9: the window host and its web view's processes were not in
the figure. These check that the reading adds them, counts each process the
way the platform's monitor does, and never fails a status poll.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from world import app_memory


def test_this_process_is_counted_as_the_platform_counts_it():
    value = app_memory.process_bytes(os.getpid())
    assert value is not None and value > 10 * 1024 ** 2
    assert app_memory.process_bytes(2 ** 22 + 12345) is None


def test_a_server_without_a_window_reports_only_itself(monkeypatch):
    monkeypatch.delenv(app_memory.WORKER_ENV, raising=False)
    reading = app_memory.measure()
    assert reading["window_bytes"] is None
    assert reading["app_bytes"] == reading["worker_bytes"] > 0
    assert reading["measure"] == app_memory.MEASURE.get(sys.platform, app_memory.MEASURE["linux"])


def test_the_desktop_worker_adds_its_window_and_the_web_view(monkeypatch):
    """The window host is the worker's parent; its web view's processes are
    found per platform (children on Windows and Linux, the processes it is
    responsible for on macOS). A child process stands in for one here."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        host = os.getppid()
        monkeypatch.setenv(app_memory.WORKER_ENV, "1")
        monkeypatch.setattr(app_memory, "window_processes",
                            lambda parent, worker, helpers=(): [child.pid] if parent == host else [])
        monkeypatch.setattr(app_memory, "helper_processes", lambda worker: [])
        reading = app_memory.measure()
        host_bytes = app_memory.process_bytes(host)
        assert reading["processes"] == 3
        assert reading["window_bytes"] >= host_bytes
        assert reading["app_bytes"] == reading["worker_bytes"] + reading["window_bytes"]
    finally:
        child.kill()
        child.wait()


def test_build_helpers_count_as_the_build_not_the_window(monkeypatch):
    """The worker's own children (tile and region helpers) are the build's.
    On a Windows Ultra disc they were 5 GB counted as a 21 MB window's."""
    helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        worker, host = os.getpid(), os.getppid()
        assert helper.pid in app_memory.helper_processes(worker)
        monkeypatch.setenv(app_memory.WORKER_ENV, "1")
        sizes = {worker: 400_000_000, helper.pid: 5_000_000_000, host: 21_000_000}
        monkeypatch.setattr(app_memory, "process_bytes", lambda pid: sizes.get(pid, 0))
        # The real tree was read above; from here the worker's children are
        # only the helper, whatever else the test runner has started (an
        # xdist worker keeps its own pools and earlier tests' children).
        monkeypatch.setattr(app_memory, "_darwin_children",
                            lambda parent: [helper.pid] if parent == worker else [])
        # Every platform lists the helper among the host's processes too
        # (descendants on Windows and Linux, responsibility on macOS).
        monkeypatch.setattr(app_memory, "_darwin_responsible", lambda root: [helper.pid])
        monkeypatch.setattr(app_memory, "_windows_parents",
                            lambda: {worker: host, helper.pid: worker})
        monkeypatch.setattr(app_memory, "_linux_parents",
                            lambda: {worker: host, helper.pid: worker})
        reading = app_memory.measure()
        assert reading["helper_count"] == 1
        assert reading["worker_bytes"] == 5_400_000_000
        assert reading["window_bytes"] == 21_000_000
        assert reading["app_bytes"] == 5_421_000_000
    finally:
        helper.kill()
        helper.wait()


def test_descendants_follow_the_tree_and_leave_the_rest():
    parents = {10: 1, 11: 10, 12: 11, 13: 10, 20: 1, 21: 20, 10_000: 10_000}
    assert sorted(app_memory._descendants(10, parents)) == [11, 12, 13]
    assert app_memory._descendants(99, parents) == []


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS finds WebKit's services by responsibility")
def test_macos_finds_the_processes_an_app_is_responsible_for():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        responsible = app_memory._darwin().responsibility_get_pid_responsible_for_pid(child.pid)
        assert child.pid in app_memory._darwin_responsible(responsible)
    finally:
        child.kill()
        child.wait()


def test_a_failed_reading_never_fails_the_status_poll(monkeypatch):
    monkeypatch.setattr(app_memory, "_CACHE", (0.0, None))

    def broken():
        raise RuntimeError("no process table")

    monkeypatch.setattr(app_memory, "measure", broken)
    assert app_memory.measure_cached()["app_bytes"] is None


def test_a_build_clears_what_the_server_read_for_open_worlds(monkeypatch):
    """Opening a Full world filled about 200 MB of read caches that stayed
    beside the build simulating next to them (world/read_caches.py)."""
    from world import climate_explain, gazetteer, hazard_maps, read_caches, upsample
    from world.stage_checkpoint import _code_fingerprint
    monkeypatch.setitem(climate_explain._MODEL_CACHE, ("probe", 1.0), {"model": 1})
    monkeypatch.setitem(gazetteer._INDEX_CACHE, "probe", ((), {}))
    monkeypatch.setitem(upsample._COURSES, "probe", [])
    cached = [value for value in vars(hazard_maps).values() if hasattr(value, "cache_info")]
    assert cached
    _code_fingerprint()
    assert read_caches.release() >= 2
    assert not climate_explain._MODEL_CACHE and not gazetteer._INDEX_CACHE
    assert not upsample._COURSES
    assert all(value.cache_info().currsize == 0 for value in cached)
    # The process's identity is read once per process and is left alone.
    assert _code_fingerprint.cache_info().currsize == 1


def test_a_machine_short_of_memory_gets_the_builds_freed_memory_back(monkeypatch):
    from world import allocator
    trimmed = []
    monkeypatch.setattr(allocator, "trim", lambda: trimmed.append(1))
    monkeypatch.setattr(allocator, "_last_relief", 0.0)
    gib = 1024 ** 3
    assert allocator.relieve(20 * gib, 32 * gib, now=100.0) is False       # roomy
    assert allocator.relieve(int(1.5 * gib), 32 * gib, now=100.0) is True   # short
    assert allocator.relieve(int(1.5 * gib), 32 * gib, now=105.0) is False  # not again yet
    assert allocator.relieve(int(1.5 * gib), 32 * gib, now=111.0) is True
    assert allocator.relieve(0, 0, now=200.0) is False                      # unreadable
    assert len(trimmed) == 2
    assert allocator.parked_bytes() >= 0


def test_the_job_status_reports_the_app_beside_the_worker():
    from world.jobs import worker_health
    health = worker_health({"started_at": 0, "last_activity_at": 0})
    assert health["app_bytes"] >= health["worker_bytes"] > 0
    assert health["memory_measure"]
    assert "window_bytes" in health
