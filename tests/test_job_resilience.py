"""Phase 6.4 — job resilience: checkpoints, failure classes, output state,
memory budgets, and queueing of conflicting high-memory jobs."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

import studio
from world import world_update_job_runners
from world import jobs
from world.jobs import (
    GenerationCancelled, JobLaunch, JobRegistry, MemoryGate, classify_failure,
    explain_interrupted_job, output_state, read_checkpoint,
)
from world.manifest import ensure_manifest, load_manifest, update_manifest


def _registry() -> JobRegistry:
    return JobRegistry("test", gate=MemoryGate())


@pytest.mark.parametrize('kind', ['atlas_variants', 'atlas_deferred'])
@pytest.mark.parametrize('mode', [None, 'run', 'atlas'])
def test_standalone_atlas_cancellation_waits_for_plate_publication(kind, mode):
    registry = _registry()
    registry.jobs['plates'] = jobs.new_job('plates', 1, 'balanced', 'start', 'Loading',
                                         cancellable=True, kind=kind)
    log, progress, cancel = registry.reporters('plates')
    progress(.1, 'Reading saved fields')
    assert registry.jobs['plates']['atlas_phase'] is True
    result, status = registry.request_cancel('plates', mode=mode)
    assert status == 200 and result['status'] == 'deferring_atlas'
    assert registry.jobs['plates']['skip_remaining_atlas']
    assert not registry.jobs['plates'].get('cancel_requested')
    progress(.5, 'completed plate 1 of 2')
    log('Published the completed plate and saved the remaining plan')
    cancel()  # Cooperative cancellation cannot interrupt the publication.


class _StubHandle:
    """The parts of ``JobHandle`` a rebuild runner actually calls."""

    def __init__(self):
        self.completed = False
        self.failed = None
        self.cancelled_with = None
        self.logs = []

    def log(self, *_args, **_kwargs):
        pass

    def progress(self, *_args, **_kwargs):
        pass

    def cancel(self):
        pass

    def protect(self, _message):
        pass

    def append_logs(self, lines):
        self.logs.extend(lines)

    def complete(self, *_args, **_kwargs):
        self.completed = True

    def fail(self, exc, *_args, **_kwargs):
        self.failed = exc

    def cancelled(self, exc, *_args, **_kwargs):
        self.cancelled_with = exc


def test_finished_job_card_retains_atlas_completeness_without_the_full_output():
    job = jobs.new_job('world_a', 1, 'balanced', 'start', 'render', kind='atlas_deferred')
    job.update(status='completed', outputs={'atlas_render': {'deferred': [{'file': 'north.png'}]}})
    card = jobs.job_card('world_a', job)
    assert card['kind'] == 'atlas_deferred'
    assert card['atlas_deferred_count'] == 1
    assert 'outputs' not in card


def test_a_finished_upgrade_card_keeps_the_name_review_for_the_finish_screen():
    job = jobs.new_job('world_full', 1, 'balanced', 'start', 'done', kind='resolution_upgrade')
    job.update(status='completed', outputs={
        'resolution_upgrade': {'source_world_id': 'world_quick'},
        'name_review': {'waiting': 2, 'capitals': 1},
    })
    card = jobs.job_card('world_full', job)
    assert card['outputs'] == {'name_review': {'waiting': 2, 'capitals': 1}}
    assert 'resolution_upgrade' not in card['outputs']


def test_a_finished_version_update_card_keeps_the_report_the_finish_needs():
    """A reloaded version-update finish reads the report for Review."""
    job = jobs.new_job('world_a', 1, 'balanced', 'start', 'done', kind='version_update')
    job.update(status='completed', outputs={'version_update': {
        'from_label': 'Delta V4', 'to_label': 'Delta V6',
        'kept': {'world_id': 'world_kept', 'name': 'Kept'},
        'report': {'names': {'yours': 2, 'kept': 1, 'waiting': 0},
                   'entries_waiting': 0, 'capitals_waiting': 1,
                   'land_kept_pct': 99.0},
        'summary': '1 waiting for review',
    }})
    card = jobs.job_card('world_a', job)
    report = card['outputs']['version_update']['report']
    assert report['names']['waiting'] == 0
    assert report['entries_waiting'] == 0
    assert report['capitals_waiting'] == 1
    assert 'kept' not in card['outputs']['version_update']


def test_a_disc_maps_job_card_says_it_is_the_disc():
    # The dock reads the subject: "Disc map ready", and no pointer to the
    # Tools' closer maps a disc world puts away.
    job = jobs.new_job('world_a', 1, 'balanced', 'start', 'render', kind='region_map')
    job.update(status='completed', subject='disc')
    assert jobs.job_card('world_a', job)['subject'] == 'disc'
    assert 'subject' not in jobs.job_card('world_a', jobs.new_job(
        'world_a', 1, 'balanced', 'start', 'render', kind='generation'))


def test_a_disc_maps_job_is_the_disc_from_its_launch():
    # Queued or just started, before its runner has said a word, the card
    # already names the disc, never "Region map".
    registry = _registry()
    release = threading.Event()
    body, status = _launch(registry, 'world_disc', lambda handle: release.wait(5),
                           kind='region_map', subject='disc')
    try:
        assert status == 200, body
        assert registry.jobs['world_disc']['subject'] == 'disc'
        assert jobs.job_card('world_disc', registry.jobs['world_disc'])['subject'] == 'disc'
    finally:
        release.set()


def _launch(registry, world_id, runner, **overrides):
    spec = JobLaunch(
        world_id=world_id, seed=1, preset="balanced",
        first_line="[   0.0s] start", first_step="Starting",
        runner=runner, **overrides)
    return registry.launch(spec)


def _wait(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_failure_classification_distinguishes_render_from_simulation():
    simulation = classify_failure(RuntimeError("tectonics diverged"))
    assert simulation["kind"] == "simulation" and not simulation["retryable"]

    render = classify_failure(RuntimeError("font"), kind="atlas_deferred")
    assert render["kind"] == "render" and render["retryable"]

    plate = classify_failure(RuntimeError("plate"), atlas_phase=True)
    assert plate["kind"] == "render"

    memory = classify_failure(MemoryError("1.89 GiB"), kind="atlas_variants")
    assert memory["kind"] == "memory" and "Draft" in memory["advice"]

    cancelled = classify_failure(GenerationCancelled("by the author"))
    assert cancelled["kind"] == "cancelled"


def test_output_state_reports_what_exists_on_disk(tmp_path):
    missing = output_state(str(tmp_path / "nowhere"))
    assert missing["world_dir_exists"] is False

    world = tmp_path / "world_x"
    world.mkdir()
    (world / "01_relief.png").write_bytes(b"png")
    (world / "02_biomes.png").write_bytes(b"png")
    np.savez(world / "world_data.npz", elevation=np.zeros((2, 2)))
    (world / "plates").mkdir()
    (world / "plates" / "00-world.png").write_bytes(b"png")
    (world / "world_summary.json").write_text(json.dumps({
        "atlas_render": {"deferred": [{"file": "a"}, {"file": "b"}]}}))
    ensure_manifest(str(world), world_id="world_x", seed=1,
                    project_status="generating")
    state = output_state(str(world))
    assert state["numerical_archive"] is True
    assert state["map_count"] == 2
    assert state["plate_count"] == 1
    assert state["deferred_plate_count"] == 2
    assert state["manifest_status"] == "generating"
    assert "2 saved maps" in state["summary"]
    assert "2 deferred" in state["summary"]


def test_completed_job_writes_checkpoint_and_output_state(tmp_path):
    registry = _registry()
    world = tmp_path / "world_done"
    world.mkdir()
    seen = {}

    def runner(handle):
        handle.progress(0.4, "Rendering the atlas plates — plate 1 of 2, world")
        seen["running"] = read_checkpoint(str(world))
        handle.complete("Finished", outputs={"atlas_requested": True})

    payload, status = _launch(registry, "world_done", runner,
                              world_dir=str(world), kind="atlas_deferred")
    assert (payload["status"], status) == ("started", 200)
    assert _wait(lambda: registry.jobs["world_done"]["status"] == "completed")
    assert seen["running"]["status"] == "running"
    assert seen["running"]["atlas"]["phase"] is True
    # complete() publishes the status under the lock and writes the checkpoint
    # just after it, outside the lock; on a loaded machine a poller can land
    # in between, so wait for the file too.
    assert _wait(lambda: (read_checkpoint(str(world)) or {}).get("status") == "completed")
    checkpoint = read_checkpoint(str(world))
    assert checkpoint["status"] == "completed"
    assert checkpoint["kind"] == "atlas_deferred"
    assert checkpoint["output_state"]["world_dir_exists"] is True
    assert checkpoint["resume"]["route"].endswith("/atlas/render-deferred")
    job = registry.jobs["world_done"]
    assert job["outputs"]["atlas_requested"] is True
    assert job["outputs"]["state"]["summary"]
    assert job["memory"]["estimate_bytes"] == 0


def test_failed_job_records_failure_class_and_cancel_records_state(tmp_path):
    registry = _registry()
    world = tmp_path / "world_fail"
    world.mkdir()

    def failing(handle):
        raise MemoryError("Unable to allocate 1.89 GiB")

    _launch(registry, "world_fail", failing, world_dir=str(world),
            kind="atlas_variants")
    assert _wait(lambda: registry.jobs["world_fail"]["status"] == "failed")
    job = registry.jobs["world_fail"]
    assert job["failure"]["kind"] == "memory"
    assert job["failure"]["retryable"] is True
    assert job["outputs"]["state"]["world_dir_exists"] is True
    card = registry.jobs_snapshot()["finished"][0]
    assert card["failure"]["kind"] == "memory"

    def cancelling(handle):
        handle.cancelled(GenerationCancelled("stop"), "Cancelled safely",
                         "[cancelled] stopped")

    _launch(registry, "world_cancel", cancelling, world_dir=str(world))
    assert _wait(lambda: registry.jobs["world_cancel"]["status"] == "cancelled")
    cancelled = registry.jobs["world_cancel"]
    assert cancelled["failure"]["kind"] == "cancelled"
    assert cancelled["outputs"]["state"]["summary"]


def test_conflicting_high_memory_jobs_queue_instead_of_competing(tmp_path):
    registry = _registry()
    release = threading.Event()
    order = []

    def slow(handle):
        order.append("first-start")
        release.wait(5)
        order.append("first-end")
        handle.complete("done")

    def second(handle):
        order.append("second-start")
        handle.complete("done")

    first, status = _launch(registry, "world_a", slow)
    assert status == 200
    queued, status = _launch(registry, "world_b", second)
    assert status == 202
    assert queued["status"] == "queued" and queued["queued_behind"] == "world_a"
    job_b = registry.jobs["world_b"]
    assert job_b["status"] == "queued"
    # The step names no opaque id; the queue says what it waits behind.
    assert "world_a" not in job_b["current_step"]
    assert "Waiting for other work to finish" in job_b["current_step"]
    snapshot = registry.jobs_snapshot()
    assert [row["world_id"] for row in snapshot["running"]] == [
        "world_a", "world_b"]
    assert snapshot["running"][1]["queued_behind"] == "world_a"
    behind = snapshot["running"][1]["queue"]["behind"]
    assert behind["id"] == "world_a" and behind["kind"] == "generation"
    assert behind["step"] == "Starting" and behind["world_id"] == "world_a"
    status = registry.status_snapshot("world_b", "", 0)
    assert status["queue"]["waited"] >= 0 and status["queue"]["behind"]["id"] == "world_a"
    # Its processing time has not begun.
    assert status["elapsed"] == 0.0
    # The queued job has not started, so it does not block closing the app.
    assert [row["world_id"] for row in registry.active_snapshot()] == [
        "world_a"]

    # Light jobs never wait behind the gate.
    light, status = _launch(registry, "world_light",
                            lambda handle: handle.complete("ok"),
                            memory_class=jobs.LIGHT_MEMORY)
    assert status == 200
    assert _wait(lambda: registry.jobs["world_light"]["status"] == "completed")

    assert order == ["first-start"]
    release.set()
    assert _wait(lambda: registry.jobs["world_b"]["status"] == "completed")
    assert order == ["first-start", "first-end", "second-start"]
    assert "queued_behind" not in registry.jobs["world_b"]
    # The wait is kept apart from the processing time it did not count.
    assert registry.jobs["world_b"]["waited"] >= 0 and "queued_at" not in registry.jobs["world_b"]


def test_a_build_queued_behind_a_candidate_search_names_it_and_its_progress():
    """The audit: a build waited behind "an opaque job ID with elapsed 0s"."""
    from world.search_jobs import SearchJobs
    gate = MemoryGate()
    searches = SearchJobs(gate=gate)
    registry = JobRegistry("generation", gate=gate)
    release = threading.Event()

    def search(progress, cancelled):
        progress({"completed": 482, "budget": 512})
        release.wait(5)
        return {"results": [], "budget": 512}

    started, _ = searches.launch(search)
    assert _wait(lambda: searches.describe(started["job_id"])["completed"] == 482)
    queued, status = _launch(registry, "new_world", lambda handle: handle.complete("ok"))
    assert status == 202
    snapshot = registry.status_snapshot("new_world", "", 0)
    behind = snapshot["queue"]["behind"]
    assert behind["kind"] == "candidate_search" and behind["id"] == started["job_id"]
    assert (behind["completed"], behind["budget"], behind["progress"]) == (482, 512, 94.1)
    assert behind["started_at"]
    # The log names the work too, not only its opaque id.
    line = next(row for row in registry.jobs["new_world"]["logs"] if row.startswith("[queue] queued"))
    assert line.startswith(f"[queue] queued behind the candidate search ({started['job_id']})")
    release.set()
    assert _wait(lambda: registry.jobs["new_world"]["status"] == "completed")


def test_queued_job_can_be_cancelled_before_it_starts():
    registry = _registry()
    release = threading.Event()
    started = []

    def slow(handle):
        release.wait(5)
        handle.complete("done")

    _launch(registry, "world_a", slow)
    _launch(registry, "world_b", lambda handle: started.append("b") or
            handle.complete("done"), cancellable=True)
    payload, status = registry.request_cancel("world_b")
    assert (payload["status"], status) == ("cancelled", 200)
    release.set()
    assert _wait(lambda: registry.jobs["world_a"]["status"] == "completed")
    time.sleep(0.05)
    assert started == []
    assert registry.jobs["world_b"]["status"] == "cancelled"
    # The gate is free again for the next job.
    _launch(registry, "world_c", lambda handle: handle.complete("ok"))
    assert _wait(lambda: registry.jobs["world_c"]["status"] == "completed")


def test_same_world_conflict_and_exclusive_generation_rule():
    registry = _registry()
    release = threading.Event()

    def slow(handle):
        release.wait(5)
        handle.complete("done")

    _launch(registry, "world_a", slow)
    payload, status = _launch(registry, "world_a", slow,
                              world_conflict={"error": "busy world"})
    assert (payload, status) == ({"error": "busy world"}, 409)

    def conflict(other_id, job):
        return {"error": f"{other_id} is running", "status": "generation_in_progress"}

    payload, status = _launch(registry, "world_new", slow, exclusive=True,
                              exclusive_conflict=conflict)
    assert status == 409 and payload["status"] == "generation_in_progress"
    release.set()
    assert _wait(lambda: registry.jobs["world_a"]["status"] == "completed")


def test_runner_exceptions_never_leave_a_job_running(tmp_path):
    registry = _registry()

    def broken(handle):
        raise RuntimeError("unexpected")

    _launch(registry, "world_broken", broken, world_dir=str(tmp_path))
    assert _wait(lambda: registry.jobs["world_broken"]["status"] == "failed")
    assert registry.jobs["world_broken"]["failure"]["kind"] == "simulation"
    assert "[ERROR]" in registry.jobs["world_broken"]["logs"][-1]


def test_a_base_exception_ends_the_job_failed_and_frees_the_queue(tmp_path):
    """A stage's own BaseException (CheckpointMiss is one) used to end the
    thread with the job still "running" at its last percentage, holding the
    one-build-at-a-time gate, so the next build waited behind it forever."""
    from world.stage_checkpoint import CheckpointMiss
    registry = _registry()

    def broken(handle):
        handle.update(current_step="Hydrology", progress=31.0)
        raise CheckpointMiss("the season field 'precip_raw'")

    _launch(registry, "world_miss", broken, world_dir=str(tmp_path))
    assert _wait(lambda: registry.jobs["world_miss"]["status"] == "failed")
    job = registry.jobs["world_miss"]
    assert "precip_raw" in job["error"] and job["current_step"].startswith("Failed")
    # fail() publishes the status before writing the final checkpoint.
    # Confirm it releases the gate before testing immediate admission.
    assert _wait(lambda: registry.gate.occupant() is None)
    payload, status = _launch(registry, "world_next",
                              lambda handle: handle.complete("ok"))
    assert status == 200 and payload["status"] != "queued", payload
    assert _wait(lambda: registry.jobs["world_next"]["status"] == "completed")


def test_memory_budget_reports_fit_or_honest_unknown():
    with patch("world.plate_memory.machine_memory",
               return_value=(8 * 1024 ** 3, 16 * 1024 ** 3)):
        fits = jobs.memory_budget(4 * 1024 ** 3)
        too_big = jobs.memory_budget(12 * 1024 ** 3)
    assert fits["fits"] is True and too_big["fits"] is False
    assert "GB free" in fits["note"]
    with patch("world.plate_memory.machine_memory", return_value=(0, 0)):
        unknown = jobs.memory_budget(4 * 1024 ** 3)
    assert unknown["fits"] is None
    assert jobs.memory_budget(None)["fits"] is None


def test_interrupted_generation_is_explained_from_its_checkpoint(tmp_path):
    root = tmp_path / "worlds"
    world = root / "world_cut"
    world.mkdir(parents=True)
    ensure_manifest(str(world), world_id="world_cut", seed=3,
                    project_status="generating")
    checkpoint = jobs.Checkpoint("world_cut", "generation", str(world))
    job = jobs.new_job("world_cut", 3, "balanced", "start", "Hydrology")
    job["progress"] = 41.0
    checkpoint.write(job, force=True)

    explanation = explain_interrupted_job(str(world))
    assert "stopped during Hydrology at 41%" in explanation["explanation"]
    assert explanation["resume"]["resumable"] is False

    with patch("world.paths.worlds_root", lambda: root):
        changed = studio._reconcile_interrupted_generations()
    assert changed == [{"world_id": "world_cut", "status": "interrupted"}]
    manifest = load_manifest(str(world))
    assert manifest["project_status"] == "interrupted"
    assert manifest["interrupted_job"]["stage"] == "Hydrology"
    # A finished checkpoint is not an interruption.
    job["status"] = "completed"
    checkpoint.write(job, force=True)
    assert explain_interrupted_job(str(world)) is None


def _resimulate_world(tmp_path, world_id="world_edit"):
    root = tmp_path / "worlds"
    world = root / world_id
    world.mkdir(parents=True)
    ensure_manifest(str(world), world_id=world_id, seed=5,
                    project_status="completed")
    update_manifest(str(world), {"active_revision": "rev-1"})
    return root, world


def _resimulate_spec(world_id, world):
    return world_update_job_runners.ResimulateSpec(
        world_id=world_id, world_dir=str(world), seed=5, preset="balanced",
        overrides={}, override_strategy="append")


def test_a_rebuild_marks_the_world_editing_and_restores_it_when_it_finishes(
        tmp_path):
    _root, world = _resimulate_world(tmp_path)
    seen = []

    def fake_resimulate(*_args, **kwargs):
        seen.append(load_manifest(str(world))["project_status"])
        kwargs["commit_callback"]()

    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", fake_resimulate), \
            patch("world.world_update_job_runners.record_revision"), \
            patch("world.diff.diff_world", lambda _dir: ""):
        world_update_job_runners.run_resimulate(
            handle, _resimulate_spec("world_edit", world))

    # The Library must not call a half-rewritten world ready.
    assert seen == ["editing"]
    assert load_manifest(str(world))["project_status"] == "completed"
    assert handle.completed is True


def test_a_rebuild_that_fails_before_its_commit_leaves_the_world_untouched(
        tmp_path):
    _root, world = _resimulate_world(tmp_path, "world_early")

    def fail_early(*_args, **_kwargs):
        raise RuntimeError("stage blew up before writing anything")

    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", fail_early):
        world_update_job_runners.run_resimulate(
            handle, _resimulate_spec("world_early", world))

    assert load_manifest(str(world))["project_status"] == "completed"
    assert handle.failed is not None


def test_a_rebuild_that_fails_after_its_commit_is_reported_incomplete(tmp_path):
    _root, world = _resimulate_world(tmp_path, "world_late")

    def fail_after_commit(*_args, **kwargs):
        kwargs["commit_callback"]()
        raise RuntimeError("the maps never finished")

    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", fail_after_commit):
        world_update_job_runners.run_resimulate(
            handle, _resimulate_spec("world_late", world))

    # The archive holds rebuilt fields that no revision describes.
    assert load_manifest(str(world))["project_status"] == "incomplete"
    assert handle.failed is not None


@pytest.mark.parametrize("before", ["incomplete", "interrupted", "failed"])
@pytest.mark.parametrize("error_type", [RuntimeError, GenerationCancelled])
@pytest.mark.parametrize("runner", ["resimulate", "erosion"])
def test_cancelling_or_failing_recovery_does_not_certify_an_unfinished_world(
        tmp_path, before, error_type, runner):
    _root, world = _resimulate_world(tmp_path)
    update_manifest(str(world), {"project_status": before})
    (world / "world_config.json").write_text('{"seed":5,"erosion_passes":2}')
    previous = (world / "world_config.json").read_bytes()
    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", side_effect=error_type("stopped")):
        if runner == "resimulate":
            world_update_job_runners.run_resimulate(handle, _resimulate_spec(world.name, world))
        else:
            world_update_job_runners.run_erosion_accept(handle, _erosion_spec(world))
    assert load_manifest(str(world))["project_status"] == before
    assert (world / "world_config.json").read_bytes() == previous
    assert not handle.completed


@pytest.mark.parametrize("error_type", [RuntimeError, GenerationCancelled])
def test_a_revision_restore_is_unready_before_its_first_file_changes(tmp_path, error_type):
    _root, world = _resimulate_world(tmp_path)
    handle = _StubHandle()
    seen = []

    def restore(*_args):
        seen.append(load_manifest(str(world))["project_status"])
        (world / "world_config.json").write_text('{"seed":5,"erosion_passes":7}')
        return {"files": ["world_config.json"]}

    with patch("world.world_update_job_runners.check_revision"), \
            patch("world.world_update_job_runners.record_revision"), \
            patch("world.world_update_job_runners.restore_revision_files", restore), \
            patch("world.override.resimulate_with_overrides", side_effect=error_type("stopped")):
        world_update_job_runners.run_restore(handle, world_update_job_runners.RestoreSpec(
            world.name, str(world), 5, "balanced", "rev-1"))
    assert seen == ["editing"]
    assert load_manifest(str(world))["project_status"] == "incomplete"
    assert not handle.completed


def test_a_damaged_revision_is_refused_before_the_world_is_checkpointed(tmp_path):
    from world.manifest import record_revision, revision_file

    _root, world = _resimulate_world(tmp_path)
    (world / "world_config.json").write_text('{"seed":5}')
    record_revision(str(world), kind="generation")
    with open(revision_file(str(world), "r0001", "world_config.json"), "w") as handle:
        handle.write('{"seed":6}')
    before = load_manifest(str(world))
    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides") as rebuild:
        world_update_job_runners.run_restore(handle, world_update_job_runners.RestoreSpec(
            world.name, str(world), 5, "balanced", "r0001"))
    assert "world_config.json has changed" in str(handle.failed)
    assert not rebuild.called
    # No "Before restoring" revision, and the world does not read incomplete.
    assert load_manifest(str(world)) == before


def test_a_restore_names_the_version_it_brings_back(tmp_path):
    """The revision rows said "Restored r0001"; they say the version's name."""
    _root, world = _resimulate_world(tmp_path)
    manifest = load_manifest(str(world))
    manifest["revisions"] = [{"id": "r0001", "kind": "generation", "label": "Initial generation"}]
    (world / "world.json").write_text(json.dumps(manifest))
    labels = []

    def record(_world_dir, *, kind, label, **_rest):
        labels.append((kind, str(label), label.message()))

    handle = _StubHandle()
    with patch("world.world_update_job_runners.check_revision"), \
            patch("world.world_update_job_runners.record_revision", record), \
            patch("world.world_update_job_runners.restore_revision_files",
                  lambda *_args: {"files": []}), \
            patch("world.override.resimulate_with_overrides"):
        world_update_job_runners.run_restore(handle, world_update_job_runners.RestoreSpec(
            world.name, str(world), 5, "balanced", "r0001"))
    assert [row[:2] for row in labels] == [
        ("pre_restore", "Before restoring Initial generation"),
        ("restore", "Restored Initial generation")]
    # The name stays a message of its own, so it is said in the reader's language.
    assert labels[1][2]["values"]["revision"] == {"key": "Initial generation", "values": {}}


def test_a_rebuild_abandoned_by_a_force_quit_is_reconciled_on_next_start(
        tmp_path):
    root, world = _resimulate_world(tmp_path, "world_killed")
    update_manifest(str(world), {"project_status": "editing"})

    with patch("world.paths.worlds_root", lambda: root):
        changed = studio._reconcile_interrupted_generations()

    # A revision ID does not prove that the archive and reports still agree.
    assert changed == [{"world_id": "world_killed", "status": "incomplete"}]
    assert load_manifest(str(world))["project_status"] == "incomplete"


def test_a_rebuild_abandoned_without_any_revision_is_reconciled_incomplete(
        tmp_path):
    root = tmp_path / "worlds"
    world = root / "world_norev"
    world.mkdir(parents=True)
    ensure_manifest(str(world), world_id="world_norev", seed=5,
                    project_status="editing")

    with patch("world.paths.worlds_root", lambda: root):
        changed = studio._reconcile_interrupted_generations()

    assert changed == [{"world_id": "world_norev", "status": "incomplete"}]


def test_studio_keeps_its_compatibility_aliases_on_the_shared_registry():
    assert studio.JOBS is jobs.REGISTRY.jobs
    assert studio.JOBS_LOCK is jobs.REGISTRY.lock
    assert studio.RENDER_JOBS is jobs.RENDER_REGISTRY.jobs
    assert studio.GenerationCancelled is GenerationCancelled
    with studio.JOBS_LOCK:
        studio.JOBS["world_alias"] = jobs.new_job(
            "world_alias", 1, "balanced", "start", "start", cancellable=True)
    try:
        assert studio.generation_jobs_snapshot()["busy"] is True
        payload, status = jobs.REGISTRY.request_cancel(
            "world_alias", mode="atlas")
        assert status == 200 and payload["status"] == "cancelling"
    finally:
        studio.JOBS.pop("world_alias", None)


def test_render_registry_queues_behind_generation_and_reports_failure_class():
    gate = MemoryGate()
    generation = JobRegistry("generation", gate=gate)
    renders = jobs.RenderJobRegistry(gate=gate)
    release = threading.Event()

    def slow(handle):
        release.wait(5)
        handle.complete("done")

    _launch(generation, "world_a", slow)
    payload, status = renders.launch(
        "world_a", "full-4096", "statement",
        lambda report: {"honesty": {"statement": "ok"}})
    assert status == 202 and payload["status"] == "queued"
    assert renders.snapshot("world_a")["status"] == "queued"
    duplicate, status = renders.launch(
        "world_a", "full-4096", "statement", lambda report: {})
    assert status == 409 and duplicate["status"] == "render_in_progress"
    release.set()
    assert _wait(lambda: renders.snapshot("world_a")["status"] == "completed")

    def failing(report):
        raise MemoryError("layer")

    payload, status = renders.launch("world_b", "full-16k", "s", failing)
    assert status == 200
    assert _wait(lambda: renders.snapshot("world_b")["status"] == "failed")
    assert renders.snapshot("world_b")["failure"]["kind"] == "memory"


def test_running_status_reports_worker_health_and_last_activity():
    """The status a dashboard polls says whether the process is alive."""
    registry = _registry()
    release = threading.Event()

    def runner(handle):
        handle.progress(0.2, "Climate — winds")
        release.wait(timeout=5)
        handle.complete("Finished")

    payload, status = _launch(registry, "world_health", runner)
    assert (payload["status"], status) == ("started", 200)
    assert _wait(lambda: registry.jobs["world_health"]["progress"] >= 20)
    snapshot = registry.status_snapshot("world_health", "", 0)
    worker = snapshot["worker"]
    # The whole app beside the worker (world/app_memory.py).
    assert set(worker) == {"rss_bytes", "app_bytes", "worker_bytes", "window_bytes", "helper_count",
                           "memory_measure", "parked_bytes", "available_bytes", "total_bytes",
                           "idle_seconds"}
    assert worker["rss_bytes"] > 0
    assert 0 <= worker["idle_seconds"] < 5
    with registry.lock:
        registry.jobs["world_health"]["last_activity_at"] -= 400
    stale = registry.status_snapshot("world_health", "", 0)["worker"]
    assert stale["idle_seconds"] >= 400
    release.set()
    assert _wait(lambda: registry.jobs["world_health"]["status"] == "completed")
    assert "worker" not in registry.status_snapshot("world_health", "", 0)


def test_stage_progress_inside_a_plate_keeps_the_plate_clock():
    """A stage suffix must not restart the per-plate timer the ETA reads."""
    registry = _registry()
    seen = {}

    def runner(handle):
        handle.progress(0.40, "Rendering the atlas plates — plate 1 of 2, world")
        with handle.lock:
            seen["started"] = handle.job()["atlas_plate_started_at"]
        time.sleep(0.06)
        handle.progress(
            0.45, "Rendering the atlas plates — plate 1 of 2, world — "
            "stamping mountains, forests and towns")
        with handle.lock:
            seen["after_stage"] = handle.job()["atlas_plate_started_at"]
            seen["active"] = handle.job()["atlas_active_plate"]
        handle.progress(
            0.50, "Rendering the atlas plates — completed plate 1 of 2: world")
        with handle.lock:
            seen["times"] = list(handle.job()["atlas_plate_times"])
        handle.complete("Finished")

    _launch(registry, "world_stage", runner)
    assert _wait(lambda: registry.jobs["world_stage"]["status"] == "completed")
    assert seen["after_stage"] == seen["started"]
    assert seen["active"] == 1
    assert len(seen["times"]) == 1 and seen["times"][0] >= 0.05


def _erosion_spec(world):
    return world_update_job_runners.ErosionAcceptSpec(
        world_id="world_erode", world_dir=str(world), seed=5, preset="balanced",
        label="Erosion: deeper valleys", settings={"erosion_passes": 4},
        updated_config={"seed": 5, "erosion_passes": 4})


def test_an_erosion_rebuild_that_never_commits_puts_the_previous_settings_back(
        tmp_path):
    _root, world = _resimulate_world(tmp_path, "world_erode")
    previous = b'{"seed": 5, "erosion_passes": 2}'
    (world / "world_config.json").write_bytes(previous)
    seen = []

    def fail_early(*_args, **_kwargs):
        seen.append((load_manifest(str(world))["project_status"],
                     json.loads((world / "world_config.json").read_text())["erosion_passes"]))
        raise RuntimeError("stage blew up before writing anything")

    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", fail_early):
        world_update_job_runners.run_erosion_accept(handle, _erosion_spec(world))
    # The rebuild saw the new settings and an editing world ...
    assert seen == [("editing", 4)]
    # ... and because it never wrote the world, the old settings are back.
    assert (world / "world_config.json").read_bytes() == previous
    assert load_manifest(str(world))["project_status"] == "completed"
    assert handle.failed is not None

    def cancelled(*_args, **_kwargs):
        raise GenerationCancelled("cancelled at a safe boundary")

    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", cancelled):
        world_update_job_runners.run_erosion_accept(handle, _erosion_spec(world))
    assert (world / "world_config.json").read_bytes() == previous


def test_an_erosion_rebuild_that_commits_keeps_its_settings(tmp_path):
    _root, world = _resimulate_world(tmp_path, "world_erode")
    (world / "world_config.json").write_bytes(b'{"seed": 5, "erosion_passes": 2}')

    def fail_after_commit(*_args, **kwargs):
        kwargs["commit_callback"]()
        raise RuntimeError("the maps never finished")

    handle = _StubHandle()
    with patch("world.override.resimulate_with_overrides", fail_after_commit):
        world_update_job_runners.run_erosion_accept(handle, _erosion_spec(world))
    # The archive now holds fields built with the new settings, so the new
    # settings stay beside them, and the world says it is incomplete.
    assert json.loads((world / "world_config.json").read_text())["erosion_passes"] == 4
    assert load_manifest(str(world))["project_status"] == "incomplete"


def test_a_failed_run_keeps_its_error_across_a_restart(tmp_path):
    from world.jobs import explain_failed_job
    registry = _registry()
    world = tmp_path / "world_lost"
    world.mkdir()

    def failing(handle):
        raise RuntimeError("the moisture solve diverged at step 12")

    _launch(registry, "world_lost", failing, world_dir=str(world))
    assert _wait(lambda: registry.jobs["world_lost"]["status"] == "failed")
    # A new process has only the checkpoint to go on.
    checkpoint = read_checkpoint(str(world))
    assert checkpoint["error"] == "the moisture solve diverged at step 12"
    explained = explain_failed_job(str(world))
    assert explained["error"] == "the moisture solve diverged at step 12"
    assert explained["failure_kind"] == "simulation" and explained["advice"]
    assert explain_failed_job(str(tmp_path)) is None
