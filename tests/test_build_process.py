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
    if action == "cancel-uncaught":
        # A runner stopped before its own handler covers it: the next report
        # after Cancel raises in the child and nothing in the runner catches
        # it (REGION-CANCEL: a build cancelled while it was still set up).
        deadline = time.monotonic() + 10
        while not handle.stop_requested():
            if time.monotonic() > deadline:
                raise AssertionError("missed cancel")
            time.sleep(.01)
        handle.log("one more line")
        raise AssertionError("the report after Cancel did not raise")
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


def _publish_map(handle, action):
    """A deliberately slow continuation in a real spawned interpreter."""
    from concurrent.futures import CancelledError
    from pathlib import Path

    from tests.test_publication_work import map_files, passed
    from world import publication_work as work

    source = Path(handle.checkpoint.world_dir)
    target = source.with_name('renamed')
    map_files(source)
    # A closure over a local object cannot cross the spawn boundary.
    marker = object()

    def save_checkpoint(root):
        assert marker is not None and Path(root) == target
        (target.parent / 'writer').write_text(str(os.getpid()))

    def products(root, plan, checkpoint, cancelled, completed, **_):
        checkpoint(root)
        completed('arms')
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if cancelled():
                raise CancelledError()
            if (target.parent / 'release').exists():
                if action == 'crash':
                    os._exit(37)
                return passed()
            time.sleep(.01)
        raise AssertionError('Studio never received the map')

    work._products = products
    assert work.enabled(source)
    work.open_map(source, {'seed': 42}, save_checkpoint,
                  lambda: (target.parent / 'drained').touch())
    source.rename(target)
    handle.registry.world_moved(handle.world_id, 'renamed', str(target))
    handle.complete('Map ready', outputs={'map': True})


def _until(predicate):
    deadline = time.monotonic() + 30
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(.01)


def _handoff(tmp_path, action):
    from world import publication, publication_work

    registry = JobRegistry(gate=MemoryGate())
    target = tmp_path / 'renamed'
    registry.launch(JobLaunch('build', 42, 'balanced', 'starting', 'working',
                              BuildTask(_publish_map, action), world_dir=str(tmp_path / 'build')))
    job = _wait(registry, 'build')
    assert job['status'] == 'completed' and job['outputs']['map'], job['logs']
    assert registry.status_snapshot('renamed', '', 0)['world_id'] == 'renamed'
    assert registry.gate.occupant() == 'build'
    assert publication.recover(target)['map_ready']
    _until(lambda: 'arms' not in publication_work.status(target)['pending'])
    assert publication_work.status(target)['state'] == 'writing'
    assert int((tmp_path / 'writer').read_text()) != os.getpid()
    return registry, target


def test_spawn_opens_renamed_map_before_the_writers_and_keeps_memory_reserved(tmp_path):
    from world import publication, publication_work

    registry, target = _handoff(tmp_path, 'finish')
    _start(registry, 'another')
    assert registry.jobs['another']['status'] == 'queued'
    (tmp_path / 'release').touch()
    assert publication_work.wait(target)
    assert (tmp_path / 'drained').exists()
    assert publication.verify(target)['verified']
    assert _wait(registry, 'another')['status'] == 'completed'


def _check_interrupted_publication(tmp_path, monkeypatch, action):
    from tests.test_publication_work import passed
    from world import publication, publication_work

    registry, target = _handoff(tmp_path, action)
    if action == 'pause':
        assert publication_work.status(target, 'pause')['state'] == 'stopping'
    else:
        (tmp_path / 'release').touch()
    _until(lambda: registry.gate.occupant() is None)
    assert publication_work.status(target)['state'] == ('paused' if action == 'pause' else 'failed')
    assert (tmp_path / 'drained').exists() == (action == 'pause')
    assert registry.jobs['build']['status'] == 'completed'
    assert publication.recover(target)['map_ready']

    def recover(root, plan, checkpoint, cancelled, completed, **_):
        assert plan['seed'] == 42 and checkpoint is None
        return passed()

    monkeypatch.setattr(publication_work, '_products', recover)
    assert publication_work.wait(target)
    assert publication.verify(target)['verified']


def test_pause_reaches_spawned_writer_and_drains_before_retry(tmp_path, monkeypatch):
    _check_interrupted_publication(tmp_path, monkeypatch, 'pause')


def test_child_exit_after_map_handoff_leaves_map_open_and_retryable(tmp_path, monkeypatch):
    _check_interrupted_publication(tmp_path, monkeypatch, 'crash')


def test_a_cancel_the_runner_does_not_catch_still_ends_cancelled():
    """The page waiting on the job returns to where the author was only on
    ``cancelled``; a cancel escaping the runner was recorded as ``failed``."""
    registry = JobRegistry(gate=MemoryGate())
    _start(registry, "cancel-uncaught")
    _wait(registry, "cancel-uncaught", lambda row: row["progress"] == 25)
    assert registry.request_cancel("cancel-uncaught")[1] == 200
    job = _wait(registry, "cancel-uncaught")
    assert job["status"] == "cancelled", (job["status"], job.get("error"))
    assert not any("AssertionError" in line for line in job["logs"])
