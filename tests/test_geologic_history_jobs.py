"""Deep Time runs outside requests and publishes only complete histories."""
from dataclasses import replace
import json
import os
from pathlib import Path
import threading
import time

import numpy as np
import pytest

from studio_routes.geologic_history import dispatch_history_route
from world import geologic_history_jobs as jobs
from world.geologic_history import CycleConfig, GeologicCycle, save_history
from world.jobs import Checkpoint, JobLaunch, JobRegistry, MemoryGate, checkpoint_path
from world.manifest import atomic_write_json


def wait_for_history(worlds_root, response, timeout=60):
    """Test-only polling, never part of a request adapter."""
    assert response.status == 202, response.body
    history_id = response.body["history_id"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = dispatch_history_route("GET", response.body["job_url"], worlds_root=str(worlds_root)).body
        if status["status"] in ("completed", "failed", "cancelled"):
            assert status["status"] == "completed", status
            return dispatch_history_route("GET", f"/api/geologic-history/{history_id}", worlds_root=str(worlds_root)).body
        time.sleep(.02)
    raise AssertionError("Geological job did not finish")


@pytest.fixture
def registry(monkeypatch):
    registry = JobRegistry("test_deep_time", MemoryGate())
    monkeypatch.setattr(jobs, "REGISTRY", registry)
    return registry


def _submit(tmp_path, **values):
    return dispatch_history_route("POST", "/api/geologic-history/run", worlds_root=str(tmp_path),
        body={"seed": 7, "height": 48, "duration_myr": 100, "step_myr": 10,
              "snapshot_interval_myr": 50, "n_plates": 5, **values})


def _terminal(root, history_id, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = jobs.history_job_status(str(root), history_id)
        if status["status"] in ("completed", "failed", "cancelled"):
            return status
        time.sleep(.01)
    raise AssertionError(status)


def test_run_returns_before_solver_and_cancel_stops_worker_without_losing_completed_history(tmp_path, registry, monkeypatch):
    started = threading.Event()
    stopped = threading.Event()
    class Cycle:
        def __init__(self, *args): pass
        def run(self, *, progress_callback, cancel_callback):
            started.set()
            try:
                while True:
                    cancel_callback()
                    progress_callback(.25, "Working through geological time")
                    time.sleep(.01)
            finally:
                stopped.set()
    monkeypatch.setattr(jobs, "GeologicCycle", Cycle)
    completed = tmp_path / ".geologic-history/history_saved"
    completed.mkdir(parents=True)
    original = b'{"kind":"geologic-cycle-history","snapshots":[]}'
    (completed / "history.json").write_bytes(original)
    began = time.monotonic()
    response = _submit(tmp_path)
    assert response.status == 202 and time.monotonic() - began < 1
    assert started.wait(1)
    history_id = response.body["history_id"]
    assert dispatch_history_route("GET", f"/api/geologic-history/{history_id}", worlds_root=str(tmp_path)).status == 404
    cancel = dispatch_history_route("POST", response.body["cancel_url"], worlds_root=str(tmp_path))
    assert cancel.status == 200
    assert stopped.wait(2)
    status = _terminal(tmp_path, history_id)
    assert status["status"] == "cancelled"
    assert not (tmp_path / ".geologic-history" / history_id).exists()
    assert not (Path(jobs.job_dir(str(tmp_path), history_id)) / "output").exists()
    assert (completed / "history.json").read_bytes() == original


def test_deep_time_runs_beside_a_world_build_and_never_blocks_one(tmp_path, registry, monkeypatch):
    """Deep Time took no turn from world builds before it became a job."""
    registry.gate.acquire("other", "existing_world", "generation")
    release = threading.Event()
    class Cycle:
        def __init__(self, *args): pass
        def run(self, *, progress_callback, cancel_callback):
            release.wait(5)
            raise ValueError("stopped by the test")
    monkeypatch.setattr(jobs, "GeologicCycle", Cycle)
    try:
        response = _submit(tmp_path)
        assert response.status == 202 and response.body["status"] == "started"
        registry.gate.release("other", "existing_world")
        body, status = registry.launch(JobLaunch(world_id="world_build", seed=1, preset="balanced",
            first_line="x", first_step="x", runner=lambda handle: handle.complete("done"),
            exclusive=True))
        assert (status, body["status"]) == (200, "started"), body
    finally:
        release.set()
    _terminal(tmp_path, response.body["history_id"])


def test_worker_failure_cleans_staging_and_reports_error_after_registry_retirement(tmp_path, registry, monkeypatch):
    def broken(*args): raise ValueError("bounded solver failure")
    monkeypatch.setattr(jobs, "GeologicCycle", broken)
    response = _submit(tmp_path)
    history_id = response.body["history_id"]
    status = _terminal(tmp_path, history_id)
    assert status["status"] == "failed" and "bounded solver failure" in status["error"]
    folder = Path(jobs.job_dir(str(tmp_path), history_id))
    assert not (folder / "output").exists()
    # The registry says so first; its record on disk follows a moment later.
    deadline = time.monotonic() + 10
    while json.loads(Path(checkpoint_path(str(folder))).read_text())["status"] != "failed":
        assert time.monotonic() < deadline
        time.sleep(.01)
    with registry.lock:
        registry.jobs.pop(history_id)
        registry._checkpoints.pop(history_id)
    assert "bounded solver failure" in jobs.history_job_status(str(tmp_path), history_id)["error"]


def test_restart_marks_incomplete_run_failed_and_preserves_other_histories(tmp_path, registry):
    history_id = "history_interrupted"
    directory = Path(jobs.job_dir(str(tmp_path), history_id))
    (directory / "output").mkdir(parents=True)
    (directory / "output/partial.png").write_bytes(b"partial")
    atomic_write_json(str(directory / "request.json"), {"kind": jobs.KIND, "history_id": history_id, "owner_pid": os.getpid()})
    atomic_write_json(checkpoint_path(str(directory)), {"status": "running", "progress": 40, "stage": "Simulating"})
    status = jobs.history_job_status(str(tmp_path), history_id)
    assert status["status"] == "failed" and "server stopped" in status["error"]
    assert not (directory / "output").exists()


def test_a_cancel_after_the_commit_point_says_so_plainly(tmp_path, registry, monkeypatch):
    release = threading.Event()
    class Cycle:
        def __init__(self, *args): pass
        def run(self, *, progress_callback, cancel_callback):
            release.wait(5)
            raise ValueError("stopped by the test")
    monkeypatch.setattr(jobs, "GeologicCycle", Cycle)
    history_id = _submit(tmp_path).body["history_id"]
    try:
        with registry.lock:
            registry.jobs[history_id]["cancellable"] = False
        body, status = jobs.cancel_history(str(tmp_path), history_id)
        assert status == 409 and "being saved" in body["error"]
        assert "rebuild" not in body["error"]
    finally:
        release.set()
    _terminal(tmp_path, history_id)


def _foreign_run(root, history_id, pid, *, beat_age=None, status="running", age=0.):
    directory = Path(jobs.job_dir(str(root), history_id))
    (directory / "output").mkdir(parents=True)
    atomic_write_json(str(directory / "request.json"), {"kind": jobs.KIND, "history_id": history_id,
        "owner_pid": pid, "owner_token": "another-server"})
    atomic_write_json(checkpoint_path(str(directory)), {"status": status, "progress": 37})
    if age:
        for entry in [directory, *directory.iterdir()]:
            os.utime(entry, (time.time() - age,) * 2)
    if beat_age is not None:
        beat = directory / jobs.HEARTBEAT_FILENAME
        beat.write_bytes(b"")
        os.utime(beat, (time.time() - beat_age,) * 2)
    return directory


# The parent's pid differs from run to run, so it is no stable test id.
@pytest.mark.parametrize("pid", [1, os.getppid()], ids=["init", "parent"])
def test_a_reused_or_foreign_pid_does_not_keep_a_dead_run_running(tmp_path, registry, pid):
    """PID 1 answers PermissionError and the parent process is alive: neither
    is the server that started the run. Only its heartbeat says it runs."""
    directory = _foreign_run(tmp_path, "history_foreign", pid, beat_age=1)
    status = jobs.history_job_status(str(tmp_path), "history_foreign")
    assert status["status"] == "running" and "another local server" in status["current_step"]
    assert (directory / "output").exists()
    os.utime(directory / jobs.HEARTBEAT_FILENAME, (time.time() - jobs.STALE_AFTER_SECONDS - 1,) * 2)
    status = jobs.history_job_status(str(tmp_path), "history_foreign")
    assert status["status"] == "failed" and "server stopped" in status["error"]
    assert not (directory / "output").exists()
    gone = _foreign_run(tmp_path, "history_no_heartbeat", pid)
    assert jobs.history_job_status(str(tmp_path), "history_no_heartbeat")["status"] == "failed"
    assert not (gone / "output").exists()


def test_a_new_cycle_sweeps_what_earlier_runs_left(tmp_path, registry, monkeypatch):
    monkeypatch.setattr(jobs, "GeologicCycle", lambda *args: (_ for _ in ()).throw(ValueError("stop")))
    day = jobs.FINISHED_RETENTION_SECONDS
    interrupted = _foreign_run(tmp_path, "history_interrupted", 1, age=2 * day)
    finished = _foreign_run(tmp_path, "history_finished", 1, status="failed", age=2 * day)
    recent = _foreign_run(tmp_path, "history_recent", 1, status="cancelled")
    live = _foreign_run(tmp_path, "history_live", os.getppid(), beat_age=0, age=2 * day)
    unreadable = Path(jobs.job_dir(str(tmp_path), "history_unreadable"))
    (unreadable / "output").mkdir(parents=True)
    (unreadable / "request.json").write_text("{not json")
    _terminal(tmp_path, _submit(tmp_path).body["history_id"])
    assert not (interrupted / "output").exists()
    assert not finished.exists()
    assert recent.exists() and not (recent / "output").exists()
    assert (live / "output").exists()
    assert (unreadable / "output").exists()


def test_cancel_refuses_other_job_kind_and_other_data_root(tmp_path, registry):
    history_id = "history_other"
    registry.jobs[history_id] = {"status": "running", "kind": "generation", "cancellable": True}
    registry._checkpoints[history_id] = Checkpoint(history_id, "generation", jobs.job_dir(str(tmp_path), history_id))
    assert jobs.cancel_history(str(tmp_path), history_id)[1] == 409
    registry.jobs[history_id]["kind"] = jobs.KIND
    assert jobs.cancel_history(str(tmp_path / "another-root"), history_id)[1] == 409
    assert not registry.jobs[history_id].get("cancel_requested")


def test_actual_async_job_matches_direct_solver_and_saved_fields_exactly(tmp_path, registry):
    response = _submit(tmp_path)
    manifest = wait_for_history(tmp_path, response)
    cfg = replace(CycleConfig(), seed=7, width=96, height=48, duration_myr=100,
        step_myr=10, snapshot_interval_myr=50, n_plates=5, breakup_end_myr=36, convergence_start_myr=46)
    direct = GeologicCycle(cfg).run()
    expected_dir = tmp_path / "direct"
    save_history(direct, str(expected_dir), render_frames=True)
    expected = json.loads((expected_dir / "history.json").read_text())
    final = tmp_path / ".geologic-history" / response.body["history_id"]
    archived = dict(manifest)
    archived.pop("id")
    assert archived.pop("continuation")["available"] is True
    # The route's own reading of the saved eras, not a saved field.
    assert [row["name"] for row in archived.pop("supercontinents")]
    # So is the orbit the run used, read from its saved config.
    assert isinstance(archived.pop("orbit_run", {}), dict)
    assert isinstance(archived.pop("timeline_events"), list)
    for snapshot in archived["snapshots"]: snapshot.pop("frame_url", None)
    assert archived == expected
    with np.load(final / "history_data.npz") as actual, np.load(expected_dir / "history_data.npz") as baseline:
        assert actual.files == baseline.files
        for field in actual.files:
            np.testing.assert_array_equal(actual[field], baseline[field], err_msg=field)
    assert (final / "selected_foundation.json").read_bytes() == (expected_dir / "selected_foundation.json").read_bytes()
    for frame in expected["snapshots"]:
        assert (final / frame["frame"]).read_bytes() == (expected_dir / frame["frame"]).read_bytes()


@pytest.mark.parametrize("evidence", ["request", "checkpoint", "manifest"])
@pytest.mark.parametrize("raw", ["[1]", "{broken"])
def test_unreadable_recovery_is_terminal_and_preserves_unknown_outputs(tmp_path, registry, evidence, raw):
    history_id = "history_unreadable"
    directory = Path(jobs.job_dir(str(tmp_path), history_id))
    (directory / "output").mkdir(parents=True)
    partial = directory / "output/partial.png"
    partial.write_bytes(b"preserve unknown ownership")
    request = directory / "request.json"
    checkpoint = Path(checkpoint_path(str(directory)))
    final = tmp_path / ".geologic-history" / history_id
    final.mkdir(parents=True)
    manifest = final / "history.json"
    atomic_write_json(str(request), {"kind": jobs.KIND, "history_id": history_id, "owner_pid": os.getpid()})
    atomic_write_json(str(checkpoint), {"status": "running", "progress": 40})
    atomic_write_json(str(manifest), {"kind": "geologic-cycle-history", "snapshots": []})
    {"request": request, "checkpoint": checkpoint, "manifest": manifest}[evidence].write_text(raw)
    response = dispatch_history_route("GET", f"/api/geologic-history/{history_id}/job", worlds_root=str(tmp_path))
    assert response.status == 200
    assert response.body["status"] == "failed" and not response.body["cancellable"]
    assert "preserved" in response.body["error"]
    assert partial.read_bytes() == b"preserve unknown ownership"
    assert manifest.exists()
    assert jobs.cancel_history(str(tmp_path), history_id)[1] == 409
    assert dispatch_history_route("GET", "/api/geologic-histories", worlds_root=str(tmp_path)).status == 200


@pytest.mark.parametrize("status", ["completed", "unknown_status"])
def test_missing_published_output_or_unknown_checkpoint_state_is_terminal(tmp_path, registry, status):
    history_id = "history_missing_output"
    directory = Path(jobs.job_dir(str(tmp_path), history_id))
    (directory / "output").mkdir(parents=True)
    atomic_write_json(str(directory / "request.json"), {"kind": jobs.KIND, "history_id": history_id})
    atomic_write_json(checkpoint_path(str(directory)), {"status": status, "progress": 100})
    result = jobs.history_job_status(str(tmp_path), history_id)
    assert result["status"] == "failed" and "preserved" in result["error"]
    assert (directory / "output").exists()


def test_live_completed_job_with_lost_output_is_terminal(tmp_path, registry):
    response = _submit(tmp_path)
    wait_for_history(tmp_path, response)
    history_id = response.body["history_id"]
    (tmp_path / ".geologic-history" / history_id / "history.json").unlink()
    result = jobs.history_job_status(str(tmp_path), history_id)
    assert result["status"] == "failed" and not result["cancellable"]


def test_reconnect_captures_original_tempo_and_physical_settings(tmp_path, registry):
    registry.gate.acquire("other", "existing_world", "generation")
    response = _submit(tmp_path, tectonic_tempo="measured", duration_myr=600, lookahead_myr=100)
    assert response.status == 202, response.body
    status = jobs.history_job_status(str(tmp_path), response.body["history_id"])
    assert status["controls"] == {"tectonic_tempo": "measured"}
    assert status["config"]["duration_myr"] == 700
    assert status["config"]["lookahead_myr"] == 100
    jobs.cancel_history(str(tmp_path), response.body["history_id"])
    registry.gate.release("other", "existing_world")


def test_worker_process_shutdown_recovery(tmp_path, registry):
    """Terminate a real disposable local worker, then reconnect with no owner."""
    import subprocess
    import sys
    import textwrap
    script = textwrap.dedent('''
        import json, sys, time
        from pathlib import Path
        from world import geologic_history_jobs as jobs
        from world.jobs import JobRegistry, MemoryGate
        from studio_routes.geologic_history import dispatch_history_route
        root = sys.argv[1]
        jobs.REGISTRY = JobRegistry('shutdown_witness', MemoryGate())
        class PausedCycle:
            def __init__(self, *args): pass
            def run(self, *, progress_callback, cancel_callback):
                while True:
                    cancel_callback(); progress_callback(.25, 'Shutdown witness'); time.sleep(.01)
        jobs.GeologicCycle = PausedCycle
        response = dispatch_history_route('POST', '/api/geologic-history/run', worlds_root=root,
            body={'height':48, 'duration_myr':100})
        identity = response.body['history_id']
        while not (Path(jobs.job_dir(root, identity)) / 'output').exists(): time.sleep(.01)
        assert jobs.REGISTRY.active_snapshot()[0]['kind'] == jobs.KIND
        Path(root, 'ready.json').write_text(json.dumps({'id':identity}))
        while True: time.sleep(.1)
    ''')
    process = subprocess.Popen([sys.executable, "-c", script, str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        ready = tmp_path / "ready.json"
        deadline = time.monotonic() + 10
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.01)
        assert ready.exists(), process.communicate(timeout=1) if process.poll() is not None else "worker not ready"
        history_id = json.loads(ready.read_text())["id"]
        process.terminate()
        process.communicate(timeout=5)
        result = jobs.history_job_status(str(tmp_path), history_id)
        assert result["status"] == "failed" and "server stopped" in result["error"]
        assert not (Path(jobs.job_dir(str(tmp_path), history_id)) / "output").exists()
        assert not (tmp_path / ".geologic-history" / history_id).exists()
    finally:
        if process.poll() is None:
            process.kill(); process.communicate(timeout=5)


@pytest.mark.parametrize("owner", [None, -1, True, "123"])
def test_incomplete_recovery_without_valid_owner_preserves_outputs(tmp_path, registry, owner):
    history_id = "history_unknown_owner"
    directory = Path(jobs.job_dir(str(tmp_path), history_id))
    (directory / "output").mkdir(parents=True)
    partial = directory / "output/partial"
    partial.write_bytes(b"keep")
    atomic_write_json(str(directory / "request.json"), {"kind": jobs.KIND,
        "history_id": history_id, "owner_pid": owner})
    atomic_write_json(checkpoint_path(str(directory)), {"status": "running"})
    result = jobs.history_job_status(str(tmp_path), history_id)
    assert result["status"] == "failed" and "owner" in result["error"]
    assert partial.read_bytes() == b"keep"


@pytest.mark.parametrize("field,value", [("config", [1]), ("snapshots", [1]),
    ("snapshots", {}), ("selected_foundation", [1])])
def test_nested_malformed_publication_is_unavailable_and_not_listed(tmp_path, registry, field, value):
    history_id = "history_malformed_publication"
    directory = Path(jobs.job_dir(str(tmp_path), history_id))
    directory.mkdir(parents=True)
    atomic_write_json(str(directory / "request.json"), {"kind": jobs.KIND, "history_id": history_id})
    atomic_write_json(checkpoint_path(str(directory)), {"status": "completed"})
    final = tmp_path / ".geologic-history" / history_id
    final.mkdir(parents=True)
    manifest = {"kind": "geologic-cycle-history", "config": {}, "snapshots": [], field: value}
    atomic_write_json(str(final / "history.json"), manifest)
    original = (final / "history.json").read_bytes()
    status = jobs.history_job_status(str(tmp_path), history_id)
    assert status["status"] == "failed" and "preserved" in status["error"]
    assert dispatch_history_route("GET", "/api/geologic-histories", worlds_root=str(tmp_path)).body == {"histories": []}
    assert dispatch_history_route("GET", f"/api/geologic-history/{history_id}", worlds_root=str(tmp_path)).status == 404
    assert (final / "history.json").read_bytes() == original


def test_continuation_resumes_terminal_checkpoint_and_preserves_original(tmp_path, registry):
    from world.geologic_checkpoint import load_checkpoint
    source = wait_for_history(tmp_path, _submit(tmp_path))
    source_id = source['id']
    source_dir = tmp_path / '.geologic-history' / source_id
    original = {p.relative_to(source_dir): p.read_bytes() for p in source_dir.rglob('*') if p.is_file()}
    response = dispatch_history_route('POST', f'/api/geologic-history/{source_id}/continue',
        worlds_root=str(tmp_path), body={'extra_myr': 100, 'seed': 999, 'duration_myr': 999})
    result = wait_for_history(tmp_path, response)
    assert result['id'] != source_id
    assert result['continued_from']['history_id'] == source_id
    assert result['continued_from']['forcing_duration_myr'] == 100
    assert result['config']['duration_myr'] == 200
    assert result['selected_foundation']['selected_age_myr'] == source['selected_foundation']['selected_age_myr']
    assert original == {p.relative_to(source_dir): p.read_bytes() for p in source_dir.rglob('*') if p.is_file()}
    result_dir = tmp_path / '.geologic-history' / result['id']
    cycle, history = load_checkpoint(result_dir)
    cfg = replace(CycleConfig(), seed=7, width=96, height=48, duration_myr=100,
        step_myr=10, snapshot_interval_myr=50, n_plates=5, breakup_end_myr=36, convergence_start_myr=46)
    expected = GeologicCycle(cfg).run(end_myr=200)
    for got, wanted in zip(history.snapshots, expected.snapshots):
        for name in ('elevation_m', 'plate_id', 'temperature_c', 'crust_thickness_km'):
            np.testing.assert_array_equal(getattr(got.state, name), getattr(wanted.state, name))
    assert cycle.cfg.duration_myr == 100
    assert history.event_ledger == expected.event_ledger
    with np.load(source_dir / 'history_data.npz') as prior, np.load(result_dir / 'history_data.npz') as later:
        for key in prior.files:
            np.testing.assert_array_equal(prior[key], later[key])
    # The continued run can itself be extended from its new terminal state.
    second = dispatch_history_route('POST', f'/api/geologic-history/{result["id"]}/continue',
        worlds_root=str(tmp_path), body={'extra_myr': 400})
    again = wait_for_history(tmp_path, second)
    assert again['config']['duration_myr'] == 600
    assert again['continued_from']['forcing_duration_myr'] == 100


def test_continuation_rejects_legacy_mismatch_and_bad_intervals(tmp_path, registry):
    source = wait_for_history(tmp_path, _submit(tmp_path))
    route = f'/api/geologic-history/{source["id"]}/continue'
    for extra in (float('nan'), -100, 21, 450):
        response = dispatch_history_route('POST', route, worlds_root=str(tmp_path), body={'extra_myr': extra})
        assert response.status == 400
    directory = tmp_path / '.geologic-history' / source['id']
    manifest_path = directory / 'history.json'
    saved = json.loads(manifest_path.read_text())
    saved['config']['seed'] = 444
    atomic_write_json(str(manifest_path), saved)
    response = dispatch_history_route('POST', route, worlds_root=str(tmp_path))
    assert response.status == 400 and 'does not match' in response.body['error']
    (directory / 'continuation.json').unlink()
    response = dispatch_history_route('POST', route, worlds_root=str(tmp_path))
    assert response.status == 400 and 'no continuation checkpoint' in response.body['error']


@pytest.mark.parametrize('outcome', ['cancel', 'fail'])
def test_interrupted_continuation_keeps_every_original_file(tmp_path, registry, monkeypatch, outcome):
    source = wait_for_history(tmp_path, _submit(tmp_path))
    source_dir = tmp_path / '.geologic-history' / source['id']
    before = {p.relative_to(source_dir): p.read_bytes() for p in source_dir.rglob('*') if p.is_file()}
    original_step = GeologicCycle.step
    began, release = threading.Event(), threading.Event()
    def held_step(self, dt):
        began.set()
        release.wait(5)
        if outcome == 'fail':
            raise ValueError('continuation failure for test')
        return original_step(self, dt)
    monkeypatch.setattr(GeologicCycle, 'step', held_step)
    response = dispatch_history_route('POST', f'/api/geologic-history/{source["id"]}/continue',
        worlds_root=str(tmp_path), body={'extra_myr': 100})
    assert response.status == 202, response.body
    assert began.wait(2)
    if outcome == 'cancel':
        cancel = dispatch_history_route('POST', response.body['cancel_url'], worlds_root=str(tmp_path))
        assert cancel.status == 200
    release.set()
    terminal = _terminal(tmp_path, response.body['history_id'])
    assert terminal['status'] == ('cancelled' if outcome == 'cancel' else 'failed')
    assert not (tmp_path / '.geologic-history' / response.body['history_id']).exists()
    assert before == {p.relative_to(source_dir): p.read_bytes() for p in source_dir.rglob('*') if p.is_file()}
