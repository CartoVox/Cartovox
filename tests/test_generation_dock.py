"""UX4 — safe work while one world generates.

Generation was already asynchronous and closing the modal already left the run
going. What was missing was anything that *said so*, and anything that
survived a reload — so the run became invisible, and the client's only guard
against starting a second one was a variable the reload had just reset.

These check the two halves: that the server will not start a second full
simulation whatever the client believes, and that a client coming back can
find the run it forgot.
"""

import os
import sys
import time
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from world import jobs
import studio
from tests.test_generation_runner_module import NODE, _run


@pytest.fixture(autouse=True)
def clean_jobs():
    """Every test starts with an empty registry and leaves one behind."""
    with studio.JOBS_LOCK:
        studio.JOBS.clear()
    yield
    with studio.JOBS_LOCK:
        studio.JOBS.clear()


def _running(world_id="world_aaaa", **extra):
    job = jobs.new_job(world_id, 4242, "balanced", "[   0.0s] starting",
                       "Tectonics", cancellable=True)
    job.update(extra)
    return job


# ---------------------------------------------------------------------------
# One at a time
# ---------------------------------------------------------------------------

def test_the_snapshot_reports_a_running_job():
    with studio.JOBS_LOCK:
        studio.JOBS["world_aaaa"] = _running()
    snapshot = studio.generation_jobs_snapshot()
    assert snapshot["busy"] is True
    assert [row["world_id"] for row in snapshot["running"]] == ["world_aaaa"]
    assert snapshot["finished"] == []


def test_a_finished_job_moves_out_of_running_but_is_still_reported():
    """A build outlives the page that started it, so a returning client has
    two questions: is something running, and did mine finish while I was
    away."""
    with studio.JOBS_LOCK:
        job = _running()
        job["status"] = "completed"
        job["progress"] = 100
        studio.JOBS["world_aaaa"] = job
    snapshot = studio.generation_jobs_snapshot()
    assert snapshot["busy"] is False
    assert snapshot["running"] == []
    assert [row["world_id"] for row in snapshot["finished"]] == ["world_aaaa"]


def test_finished_jobs_come_back_newest_first():
    with studio.JOBS_LOCK:
        for index, world_id in enumerate(("world_old", "world_mid", "world_new")):
            job = _running(world_id)
            job["status"] = "completed"
            job["started_at"] = 1000.0 + index
            studio.JOBS[world_id] = job
    order = [row["world_id"]
             for row in studio.generation_jobs_snapshot()["finished"]]
    assert order == ["world_new", "world_mid", "world_old"]


def test_a_job_card_never_carries_the_transcript():
    """The dock is redrawn on every poll and on every workspace. Logs are the
    detail view's job and are large."""
    with studio.JOBS_LOCK:
        studio.JOBS["world_aaaa"] = _running()
    card = studio.generation_jobs_snapshot()["running"][0]
    assert "logs" not in card
    assert {"world_id", "status", "progress", "current_step"} <= set(card)


# ---------------------------------------------------------------------------
# The desktop contract this snapshot already had
# ---------------------------------------------------------------------------

def test_the_close_safety_keys_are_still_there():
    """The desktop shell reads active_jobs to decide whether closing is safe.
    UX4 added keys to each record; removing one would make the shell think a
    running build was safe to kill."""
    with studio.JOBS_LOCK:
        studio.JOBS["world_aaaa"] = _running()
    jobs = studio.active_jobs_snapshot()
    assert len(jobs) == 1
    for key in ("world_id", "current_step", "progress", "cancellable"):
        assert key in jobs[0], f"desktop lifecycle reads {key}"


def test_only_running_jobs_block_closing():
    with studio.JOBS_LOCK:
        done = _running("world_done")
        done["status"] = "completed"
        studio.JOBS["world_done"] = done
    assert studio.active_jobs_snapshot() == []


# ---------------------------------------------------------------------------
# The guard the client could not keep
# ---------------------------------------------------------------------------

def test_a_running_build_is_reported_as_in_progress():
    """The client's own guard is a variable a page reload resets, which is
    exactly the moment an author has most reason to think nothing is running.
    So the rule lives here as well."""
    with studio.JOBS_LOCK:
        studio.JOBS["world_first"] = _running("world_first")
        busy = studio.generation_in_progress()
    assert busy is not None
    world_id, job = busy
    assert world_id == "world_first"
    assert job["status"] == "running"


def test_nothing_running_means_nothing_in_the_way():
    with studio.JOBS_LOCK:
        assert studio.generation_in_progress() is None


def test_a_finished_job_does_not_block_the_next_build():
    with studio.JOBS_LOCK:
        done = _running("world_done")
        done["status"] = "completed"
        studio.JOBS["world_done"] = done
    snapshot = studio.generation_jobs_snapshot()
    assert snapshot["busy"] is False


# ---------------------------------------------------------------------------
# The client contract
# ---------------------------------------------------------------------------

def _web(name):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", name), encoding="utf-8") as handle:
        return handle.read()


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("watching,active_world,opened", [
    (False, "world-other", []),
    (True, "world-other", ["world-generated"]),
    (False, "world-generated", ["world-generated"]),
])
def test_completion_offers_the_world_rather_than_taking_you_to_it(
        watching, active_world, opened):
    """Work elsewhere stays put; an already-open rebuild still refreshes."""
    assert 'id="btn-dock-open"' in _web("index.html")
    result = _run("""
      const calls={open:[],dock:[],errors:[]};
      const state={activeWorldId:ACTIVE_WORLD,isGenerating:false};
      const controller=generationRunner.create({document,state,elements,
        fetch:async()=>({ok:true,json:async()=>({status:'completed',progress:100,
          world_id:'world-generated',logs:[]})}),
        setInterval,clearInterval,loadArchive:async()=>{},
        loadWorldIntoStudio:async id=>calls.open.push(id),
        showDock:job=>calls.dock.push(job),
        logError:(...args)=>calls.errors.push(args.map(String).join(' '))});
      if(WATCHING)elements.generationModal.classList.remove('hidden');
      controller.init();controller.poll('world-generated',{kind:'generation'});
      timerCallbacks.get(2)().then(()=>process.stdout.write(JSON.stringify({calls,
        offerVisible:!elements.btnViewGeneratedWorld.classList.contains('hidden'),
        generating:state.isGenerating})));
    """.replace("ACTIVE_WORLD", repr(active_world))
        .replace("WATCHING", str(watching).lower()))
    assert result["calls"]["open"] == opened
    assert result["calls"]["dock"][-1]["status"] == "completed"
    assert result["offerVisible"] is True
    assert result["generating"] is False
    assert result["calls"]["errors"] == []


