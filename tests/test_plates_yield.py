"""A search or build the author asks for wins over background plate drawing.

Board item 54 (re-audit 2, #1): opening the example world draws its atlas
plates in the background for about 80 s. A candidate search pressed then
queued behind them at the memory gate and started only when the last plate
was drawn (measured: 74.7 s before it ran, against 1.6 s for the whole search
on an idle machine). Plate drawing now gives way: the search or build starts
at once, the plates pause at their next drawing stage, and carry on after.
"""
from __future__ import annotations

import threading
import time

import pytest

from world import atlas_job_runners
from world.jobs import JobLaunch, JobRegistry, MemoryGate, YIELDING_KINDS
from world.search_jobs import SearchJobs


def _wait(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _plates(registry, world_id="example", kind="atlas_variants", stages=400):
    """A background plate job that reports a stage every few milliseconds."""
    seen = {"stages": 0}

    def runner(handle):
        for index in range(stages):
            if handle.stop_requested():
                break
            handle.yielding_progress(index / stages, f"stage {index}")
            seen["stages"] += 1
            time.sleep(0.005)
        handle.complete("plates drawn")

    payload, status = registry.launch(JobLaunch(
        world_id=world_id, seed=1, preset="balanced", first_line="start",
        first_step="Loading", runner=runner, kind=kind, cancellable=True))
    assert status == 200 and payload["status"] == "started"
    return seen


def test_the_gate_lets_other_work_start_beside_plates_but_not_more_plates():
    gate = MemoryGate()
    gate.acquire("generation", "example", "atlas_variants")
    assert gate.blocker("candidate_search") is None
    assert gate.blocker("generation") is None
    assert gate.blocker("atlas_deferred") == "example"
    assert not gate.preempted("generation", "example")
    gate.acquire("candidate_search", "s1", "candidate_search")
    assert gate.preempted("generation", "example")
    # Anything queued now waits behind the search, not the paused plates.
    assert gate.blocker("generation") == "s1" and gate.occupant() == "s1"
    threading.Timer(0.2, lambda: gate.release("candidate_search", "s1")).start()
    waited = gate.wait_while_preempted("generation", "example")
    assert 0.1 < waited < 3 and not gate.preempted("generation", "example")


def test_a_stop_ends_the_pause():
    gate = MemoryGate()
    gate.acquire("generation", "example", "atlas_deferred")
    gate.acquire("candidate_search", "s1", "candidate_search")
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    waited = gate.wait_while_preempted("generation", "example", stop=stop.is_set, poll=0.05)
    assert waited < 3 and gate.preempted("generation", "example")


def test_the_queue_moves_on_while_plates_stay_paused():
    gate = MemoryGate()
    started = []
    gate.acquire("generation", "example", "atlas_variants")
    gate.acquire("generation", "build", "generation")
    assert gate.blocker("candidate_search") == "build"
    gate.enqueue("candidate_search", "s1", lambda: started.append("s1"), "candidate_search")
    gate.release("generation", "build")
    assert started == ["s1"]
    assert gate.preempted("generation", "example")
    # More plates queued behind plates still wait for them.
    gate.release("candidate_search", "s1")
    gate.enqueue("generation", "other", lambda: started.append("other"), "atlas_deferred")
    gate.release("generation", "nothing")
    assert started == ["s1"]
    gate.release("generation", "example")
    assert started == ["s1", "other"]


def test_a_search_starts_at_once_and_the_plates_pause_for_it():
    gate = MemoryGate()
    registry = JobRegistry("generation", gate=gate)
    searches = SearchJobs(gate=gate)
    seen = _plates(registry)
    assert _wait(lambda: seen["stages"] > 3)
    release = threading.Event()

    def search(progress, cancelled):
        progress({"completed": 1, "budget": 4})
        release.wait(5)
        return {"results": [], "budget": 4}

    payload, status = searches.launch(search)
    job_id = payload["job_id"]
    assert status == 202 and "queue" not in payload
    assert _wait(lambda: searches.describe(job_id)["status"] == "running")
    # The plates stop drawing and say why while the search runs.
    assert _wait(lambda: registry.jobs["example"].get("paused_for"))
    paused_at = seen["stages"]
    time.sleep(0.15)
    assert seen["stages"] == paused_at
    job = registry.jobs["example"]
    assert "paused for your candidate search" in str(job["current_step"])
    assert job["status"] == "running"
    release.set()
    assert _wait(lambda: registry.jobs["example"]["status"] == "completed")
    job = registry.jobs["example"]
    assert seen["stages"] == 400 and job["paused_seconds"] > 0.1
    assert [line.split(" after")[0] for line in job["logs"] if line.startswith("[yield]")] == [
        "[yield] plates paused for the candidate search", "[yield] plates resumed"]


def test_a_build_starts_beside_plates_instead_of_being_refused():
    gate = MemoryGate()
    registry = JobRegistry("generation", gate=gate)
    seen = _plates(registry)
    assert _wait(lambda: seen["stages"] > 3)
    release = threading.Event()

    def build(handle):
        release.wait(5)
        handle.complete("built")

    payload, status = registry.launch(JobLaunch(
        world_id="new_world", seed=2, preset="balanced", first_line="start",
        first_step="Starting", runner=build, kind="generation", exclusive=True))
    assert status == 200 and payload["status"] == "started"
    assert _wait(lambda: registry.jobs["example"].get("paused_for"))
    assert "other work" in str(registry.jobs["example"]["current_step"])
    release.set()
    assert _wait(lambda: registry.jobs["example"]["status"] == "completed")
    assert registry.jobs["new_world"]["status"] == "completed"


def test_a_stop_asked_for_while_paused_stops_the_plates():
    gate = MemoryGate()
    registry = JobRegistry("generation", gate=gate)
    seen = _plates(registry, kind="atlas_deferred")
    assert _wait(lambda: seen["stages"] > 3)
    gate.acquire("candidate_search", "s1", "candidate_search")
    assert _wait(lambda: registry.jobs["example"].get("paused_for"))
    registry.request_cancel("example")
    assert _wait(lambda: registry.jobs["example"]["status"] == "completed")
    assert seen["stages"] < 400
    gate.release("candidate_search", "s1")


@pytest.mark.parametrize("run, render", [
    ("run_atlas_variants", "render_saved_atlas_variants"),
    ("run_deferred_atlas", "render_deferred_atlas"),
])
def test_both_background_plate_runners_draw_with_the_yielding_progress(monkeypatch, tmp_path, run, render):
    from world import deferred_atlas
    told = {}

    def fake(world_dir, **options):
        told["progress"] = options["progress_callback"]
        raise RuntimeError("stop here")

    monkeypatch.setattr(deferred_atlas, render, fake)

    class Handle:
        def yielding_progress(self, fraction, message):
            pass

        def progress(self, fraction, message):
            pass

        def stop_requested(self):
            return False

        def log(self, line):
            pass

        def fail(self, *_args, **_kwargs):
            told["failed"] = True

    handle = Handle()
    spec = (atlas_job_runners.AtlasVariantsSpec(str(tmp_path), "named", True, False, "")
            if run == "run_atlas_variants" else
            atlas_job_runners.DeferredAtlasSpec(str(tmp_path), "", "named", "", "", None))
    if run == "run_atlas_variants":
        monkeypatch.setattr("world.atlas_freshness.sources", lambda _dir: {})
    getattr(atlas_job_runners, run)(handle, spec)
    assert told["progress"] == handle.yielding_progress and told.get("failed")
    assert {"atlas_variants", "atlas_deferred"} == set(YIELDING_KINDS)
