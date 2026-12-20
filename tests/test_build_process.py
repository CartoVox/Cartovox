"""Exercise the real spawn and registry boundary, including abrupt exit."""
import os
import time

from world.build_process import BuildTask
from world.jobs import GenerationCancelled, JobLaunch, JobRegistry, MemoryGate
from world.ui_text import Text


def _run(handle, action):
    handle.log("child ready")
    handle.update(child_pid=os.getpid())
    handle.progress(.25, Text("Preparing the simulation…"), estimate=lambda: {"eta": 42})
    if action == "crash":
        os._exit(37)
    if action == "error":
        raise MemoryError("trouble")
    if action == "cancel":
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                handle.cancel()
                time.sleep(.01)
        except GenerationCancelled as exc:
            handle.cancelled(exc, "stopped", "acknowledged")
            return
        raise AssertionError("missed cancel")
    handle.protect("writing")
    handle.registry.world_moved(handle.world_id, "renamed", handle.checkpoint.world_dir)
    handle.complete(Text("Finished in {seconds}s", seconds=1), outputs={"answer": 42})


def _start(registry, name):
    _, status = registry.launch(JobLaunch(name, 1, "balanced", "starting", "working",
                                          BuildTask(_run, name), cancellable=True))
    assert status in (200, 202)


def _wait(registry, key, predicate=lambda job: job["status"] not in ("running", "queued")):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with registry.lock:
            job = dict(registry.jobs[key])
        if predicate(job):
            return job
        time.sleep(.01)
    raise AssertionError(job)


def test_crash_releases_gate_and_rename_reaches_studio():
    registry = JobRegistry(gate=MemoryGate())
    _start(registry, "crash")
    _start(registry, "build")
    failed = _wait(registry, "crash")
    assert failed["status"] == "failed" and "37" in failed["error"]
    done = _wait(registry, "build")
    assert done["status"] == "completed", done["logs"]
    assert done["child_pid"] != os.getpid()
    assert done["outputs"]["answer"] == 42
    assert "[commit] writing" in done["logs"]
    assert registry.status_snapshot("renamed", "", 0)["world_id"] == "renamed"


def test_progress_and_cooperative_cancel():
    registry = JobRegistry(gate=MemoryGate())
    _start(registry, "cancel")
    job = _wait(registry, "cancel", lambda row: row["progress"] == 25)
    assert job["eta"] == 42 and "child ready" in job["logs"]
    assert registry.request_cancel("cancel")[1] == 200
    assert _wait(registry, "cancel")["status"] == "cancelled"


def test_child_failure_keeps_class_and_traceback():
    registry = JobRegistry(gate=MemoryGate())
    _start(registry, "error")
    job = _wait(registry, "error")
    assert job["failure"]["kind"] == "memory"
    assert any("MemoryError: trouble" in line for line in job["logs"])


def _copy(folder, target):
    target.write_text(folder.name)
    return os.getpid()


def test_temporary_rebuild_returns_to_publication_in_studio(tmp_path):
    from world.build_process import rebuild_copy
    result = tmp_path / "result"
    assert rebuild_copy(_copy, tmp_path, result) != os.getpid()
    assert result.read_text() == tmp_path.name


def test_stop_withdraws_preview_even_if_the_child_reports_another_frame():
    from world.jobs import Checkpoint, JobHandle, new_job
    registry = JobRegistry(gate=MemoryGate())
    registry.jobs["preview"] = new_job("preview", 1, "balanced", "", "", cancellable=True)
    handle = JobHandle(registry, "preview", Checkpoint("preview", "generation", None))
    handle.update(live_preview={"file": "previews/live-relief.png"})
    assert registry.status_snapshot("preview", "", 0)["live_preview"]
    assert registry.request_cancel("preview")[1] == 200
    handle.update(live_preview={"file": "previews/live-climate.png"})
    snapshot = registry.status_snapshot("preview", "", 0)
    assert snapshot["status"] == "running" and snapshot["cancel_requested"]
    assert "live_preview" not in snapshot
