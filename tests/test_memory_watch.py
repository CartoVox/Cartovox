"""A build that outgrows the computer is stopped, with a reason (LOW-END)."""
import os
import signal
import sys
import time

import pytest

from world.build_process import BuildTask
from world.jobs import JobLaunch, JobRegistry, MemoryGate
from world.memory_watch import KILLED, STOPPED, MemoryWatch


def test_only_a_lasting_shortage_stops_a_build():
    now, starved = [0.0], [True]
    watch = MemoryWatch(starved=lambda: starved[0], lasting=10, clock=lambda: now[0])
    seen = []
    for second in range(1, 12):
        now[0] = float(second)
        starved[0] = second != 5
        seen.append(watch.exhausted())
    assert not any(seen)
    for second in range(12, 17):
        now[0] = float(second)
        seen.append(watch.exhausted())
    assert seen[-1] is True

    def unreadable():
        raise OSError("no such reading")
    now[0] += 5
    assert MemoryWatch(starved=unreadable, lasting=0, clock=lambda: now[0]).exhausted() is False


def test_this_platform_can_be_read():
    MemoryWatch().exhausted()


def _wait_here(handle, how):
    if how == "killed":
        os.kill(os.getpid(), signal.SIGKILL)
    handle.log("ready")
    time.sleep(60)


def _failed(how, *, cancellable=True):
    registry = JobRegistry(gate=MemoryGate())
    _, status = registry.launch(JobLaunch("w", 1, "balanced", "starting", "working",
                                          BuildTask(_wait_here, how), cancellable=cancellable))
    assert status in (200, 202)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        with registry.lock:
            job = dict(registry.jobs["w"])
        if job["status"] == "failed":
            return job
        time.sleep(.05)
    raise AssertionError(job)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX signals")
def test_a_build_the_system_killed_is_a_memory_failure_not_a_broken_simulation():
    job = _failed("killed")
    assert job["error"] == KILLED and job["failure"]["kind"] == "memory"


def test_a_starved_computer_stops_the_build_and_says_so(monkeypatch):
    monkeypatch.setattr(MemoryWatch, "exhausted", lambda self: True)
    started = time.monotonic()
    job = _failed("waiting")
    assert job["error"] == STOPPED and job["failure"]["kind"] == "memory"
    assert time.monotonic() - started < 30


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux's own score")
def test_linux_ends_the_build_before_the_authors_other_apps():
    import subprocess
    code = ("from world.memory_watch import go_first\ngo_first()\n"
            "print(open('/proc/self/oom_score_adj').read())")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert int(out.stdout) >= 800
