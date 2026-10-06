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


def test_the_generate_route_actually_consults_the_guard():
    """A guard nothing calls is a comment. This pins the route to it, and to
    naming the run in the way — "try again later" is not actionable."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "studio_routes", "jobs.py"),
              encoding="utf-8") as handle:
        source = handle.read()
    with open(os.path.join(root, "world", "jobs.py"),
              encoding="utf-8") as handle:
        registry = handle.read()
    route = source.split("def post_generate(", 1)[1].split(
        "def post_revision_restore", 1)[0]
    assert "exclusive=True" in route
    assert "exclusive_conflict=_generation_conflict" in route
    conflict = source.split("def _generation_conflict(", 1)[1].split(
        "def _project_conflict", 1)[0]
    assert '"generation_in_progress"' in conflict
    assert "CartoVox builds one world at a time" in conflict
    launch = registry.split("def launch(self", 1)[1].split(
        "def _start(self", 1)[0]
    assert "generation_in_progress()" in launch
    assert "409" in launch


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


def test_the_dock_lives_outside_the_workspaces():
    """Parented to <main> it would scroll away with whichever tab was open,
    and the whole point is that it is visible from every one of them."""
    markup = _web("index.html")
    assert 'id="generation-dock"' in markup
    after_main = markup.split("</main>", 1)[1]
    assert 'id="generation-dock"' in after_main


def test_the_dock_says_navigation_will_not_stop_the_run():
    markup = _web("index.html")
    dock = markup.split('id="generation-dock"', 1)[1].split("</div>\n\n", 1)[0]
    assert "will\n        not stop it" in dock or "not stop it" in dock
    assert 'id="dock-reassurance"' in markup


def test_leaving_the_modal_is_an_action_that_says_what_it_does():
    """A bare close button on a progress dialog reads as "stop"."""
    markup = _web("index.html")
    assert 'id="btn-work-elsewhere"' in markup
    assert "Work elsewhere while this runs" in markup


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


def test_the_client_reattaches_to_a_run_it_has_forgotten():
    jobs = _web("generation-jobs.js")
    assert "/api/generate/active" in jobs
    assert "async function restore()" in jobs


def test_the_dock_clears_the_space_it_covers():
    css = _web("generation-dock.css")
    assert "body.has-generation-dock .main-content" in css


def test_the_dock_does_not_sit_on_the_mobile_workspace_nav():
    """Below 820px the shell moves its nav to a fixed bottom bar, which is
    where the dock was."""
    dock_css = _web("generation-dock.css")
    shell_css = _web("dashboard-shell.css")
    assert "max-width: 820px" in shell_css, \
        "the shell's mobile breakpoint moved; the dock offset follows it"
    assert "max-width: 820px" in dock_css
    assert "62px" in dock_css and "62px" in shell_css


def test_only_the_controls_that_would_start_a_second_run_are_disabled():
    """Everything else has to stay usable — that is the item."""
    jobs = _web("generation-jobs.js")
    block = jobs.split("const CONFLICTING_CONTROLS", 1)[1].split("]", 1)[0]
    for allowed in ("btn-generate-full", "btn-settings-generate",
                    "btn-quick-preview"):
        assert allowed in block
    # Reading, exporting and every other world stay available.
    for forbidden in ("btn-export", "btn-open-world", "btn-atlas"):
        assert forbidden not in block
