"""An old revision never certifies a partly replaced world after process exit."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import numpy as np
import pytest

import studio
from world import publication
from world.manifest import ensure_manifest, load_manifest, update_manifest


def saved_world(root):
    world = root / "world_trust"
    world.mkdir(parents=True)
    shape = (4, 8)
    np.savez(world / "world_data.npz", elevation=np.full(shape, 100.),
             land=np.ones(shape, bool), biome_id=np.full(shape, 12, dtype=np.int16),
             temp_annual=np.full(shape, 10.), temp_warmest=np.full(shape, 20.),
             temp_coldest=np.full(shape, 0.), precip_annual=np.full(shape, 800.))
    (world / "world_config.json").write_text(json.dumps({"seed": 5, "width": 8, "height": 4, "radius_km": 6371}))
    (world / "world_summary.json").write_text(json.dumps({"planet": {"highest_point_m": 100}}))
    (world / "world_lore.json").write_text('{"world_name":"Old world"}')
    (world / "climate_coupling.json").write_text('{}')
    (world / "WORLDBOOK.md").write_text("Old world")
    for relative in ("01_relief.png", "projection_sources/01_relief.png", "plates/world.png",
                     "codex/_generated/Overview.md", "handbooks/Realm.md", "arms/realm_1.svg",
                     "city_plans/C1.png", "vectors/world_map.svg", "realm_handbooks.zip", "vectors_bundle.zip"):
        path = world / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old delivered output")
    ensure_manifest(str(world), world_id=world.name, seed=5, project_status="completed")
    # This is exactly the old recovery heuristic; it proves nothing about the
    # archive, which is not part of the revision's copied small files.
    update_manifest(str(world), {"active_revision": "r0001"})
    return world


def seal(world):
    publication.begin(world)
    publication.writing(world)
    return publication.finish(world)


@pytest.mark.parametrize('numerical,summary', [(False, False), (False, True), (True, False)])
def test_disabled_outputs_are_retired_with_exact_bytes_after_commit(tmp_path, numerical, summary):
    world = saved_world(tmp_path)
    original = {name: (world/name).read_bytes() for name in ('world_data.npz', 'world_summary.json')}
    writing = world / 'my-draft.md'
    writing.write_text('Do not move my writing.')
    publication.begin(world)
    with pytest.raises(RuntimeError, match='after publication'):
        publication.retire_disabled_outputs(world, numerical=numerical, summary=summary)
    assert all((world/name).read_bytes() == value for name, value in original.items())
    publication.writing(world)
    with pytest.raises(ValueError, match='disabled outputs'):
        publication.finish(world, numerical=numerical, summary=summary)
    publication.retire_disabled_outputs(world, numerical=numerical, summary=summary)
    publication.retire_disabled_outputs(world, numerical=numerical, summary=summary)  # repeat is harmless
    record = publication.finish(world, numerical=numerical, summary=summary)
    for name, enabled in (('world_data.npz', numerical), ('world_summary.json', summary)):
        if enabled:
            assert (world/name).read_bytes() == original[name]
        else:
            assert not (world/name).exists()
            assert name not in record['files']
            assert (world/record['retired_outputs'][name]).read_bytes() == original[name]
            from world.storage import classify_path, backup_excludes
            assert classify_path(record['retired_outputs'][name]) == 'revisions'
            assert not backup_excludes(record['retired_outputs'][name])
    assert publication.verify(world)['verified']
    assert writing.read_text() == 'Do not move my writing.'
    disabled_name = 'world_data.npz' if not numerical else 'world_summary.json'
    (world/disabled_name).write_bytes(original[disabled_name])
    assert not publication.verify(world)['verified']


def test_retirement_does_not_follow_recovery_directory_symlinks(tmp_path):
    world = saved_world(tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (world/'.retired-generated').symlink_to(outside, target_is_directory=True)
    publication.begin(world)
    publication.writing(world)
    before = (world/'world_data.npz').read_bytes()
    with pytest.raises(ValueError, match='symlink'):
        publication.retire_disabled_outputs(world, numerical=False, summary=True)
    assert (world/'world_data.npz').read_bytes() == before
    assert not list(outside.iterdir())


def test_interrupt_after_retirement_puts_the_retired_outputs_back(tmp_path):
    world = saved_world(tmp_path)
    original = seal(world)
    before = (world/'world_data.npz').read_bytes()
    publication.begin(world)
    publication.writing(world)
    publication.retire_disabled_outputs(world, numerical=False, summary=False)
    assert not (world/'world_data.npz').exists()
    result = publication.recover(world)
    assert result['verified'] and result['build_id'] == original['build_id']
    assert (world/'world_data.npz').read_bytes() == before
    assert len(list(world.glob('.retired-generated/*/*'))) == 2


def test_interrupt_after_retirement_without_a_finished_build_stays_incomplete(tmp_path):
    world = saved_world(tmp_path)
    publication.begin(world)
    publication.writing(world)
    publication.retire_disabled_outputs(world, numerical=False, summary=False)
    result = publication.recover(world)
    assert not result['verified']
    assert not (world/'world_data.npz').exists()
    assert len(list(world.glob('.retired-generated/*/*'))) == 2


def test_old_revision_alone_cannot_certify_mixed_numerical_fields(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    with np.load(world / "world_data.npz") as archive:
        fields = dict(archive)
    fields["elevation"][:] = 900
    np.savez(world / "world_data.npz", **fields)
    update_manifest(str(world), {"project_status": "editing"})
    monkeypatch.setattr("world.paths.worlds_root", lambda: tmp_path)
    assert studio._reconcile_interrupted_generations() == [
        {"world_id": world.name, "status": "incomplete"}]
    assert json.loads((world / "world_summary.json").read_text())["planet"]["highest_point_m"] == 100
    with np.load(world / "world_data.npz") as archive:
        assert archive["elevation"].max() == 900
    assert not load_manifest(str(world))["interrupted_job"]["publication"]["verified"]


@pytest.mark.parametrize("relative", [
    "world_data.npz", "world_summary.json", "world_lore.json", "WORLDBOOK.md",
    "climate_coupling.json",
    "01_relief.png", "projection_sources/01_relief.png", "plates/world.png",
    "handbooks/Realm.md", "arms/realm_1.svg",
    "city_plans/C1.png", "vectors/world_map.svg", "realm_handbooks.zip", "vectors_bundle.zip",
])
def test_every_delivered_surface_participates_in_completion_evidence(tmp_path, relative):
    world = saved_world(tmp_path)
    original = seal(world)
    before = (world / relative).read_bytes()
    publication.begin(world)
    publication.writing(world)
    (world / relative).write_bytes(b"partially replaced")
    result = publication.verify(world, original)
    assert not result["verified"]
    assert relative in result["changed"]
    assert (world / relative).read_bytes() == b"partially replaced"
    # The copy kept before the build wrote puts it back as the finished build left it.
    assert publication.recover(world)["verified"]
    assert (world / relative).read_bytes() == before


def test_derived_cache_is_outside_the_completion_seal(tmp_path):
    world = saved_world(tmp_path)
    record = seal(world)
    assert "codex/_generated/Overview.md" not in record["files"]
    # A compact backup omits generated pages; their absence or a redraw
    # never makes the restored simulation look interrupted.
    (world / "codex/_generated/Overview.md").unlink()
    assert publication.verify(world)["verified"]
    (world / "codex/_generated/Overview.md").write_bytes(b"redrawn page")
    assert publication.verify(world)["verified"]


@pytest.mark.parametrize("boundary", range(5))
def test_abrupt_process_exit_at_publication_boundaries(tmp_path, monkeypatch, boundary):
    world = saved_world(tmp_path)
    original = seal(world)
    update_manifest(str(world), {"project_status": "editing"})
    # A real worker exit bypasses exception handlers and finally blocks.
    worker = tmp_path / "worker.py"
    worker.write_text('''import json, os, sys
from pathlib import Path
import numpy as np
from world import publication
root=Path(sys.argv[1]); boundary=int(sys.argv[2])
publication.begin(root)
if boundary == 0: os._exit(73)
publication.writing(root)
with np.load(root / "world_data.npz") as archive: fields=dict(archive)
fields["elevation"][:]=900
np.savez(root / "world_data.npz", **fields)
if boundary == 1: os._exit(73)
(root / "world_summary.json").write_text(json.dumps({"planet":{"highest_point_m":900}}))
if boundary == 2: os._exit(73)
(root / "01_relief.png").write_bytes(b"new map")
if boundary == 3: os._exit(73)
publication.finish(root)
os._exit(73)
''')
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONDONTWRITEBYTECODE": "1"}
    stopped = subprocess.run([sys.executable, str(worker), str(world), str(boundary)],
                             env=env, capture_output=True, text=True, timeout=30)
    assert stopped.returncode == 73, stopped.stderr
    # Unrelated writing that happened while the job was running is never rolled back.
    writing = world / "codex/novels/my-book/manuscript.json"
    writing.parent.mkdir(parents=True)
    writing.write_text('{"text":"Keep the sentence I just wrote"}')
    monkeypatch.setattr("world.paths.worlds_root", lambda: tmp_path)
    # A finished build is promoted; any other exit puts the last finished
    # build's files back from the copy kept before the build wrote anything.
    expected = "completed"
    assert studio._reconcile_interrupted_generations() == [{"world_id": world.name, "status": expected}]
    assert writing.read_text() == '{"text":"Keep the sentence I just wrote"}'
    assert studio._reconcile_interrupted_generations() == []
    assert not (world / ".publication-rollback").exists()
    if boundary < 4:
        assert json.loads((world / publication.FILENAME).read_text())["build_id"] == original["build_id"]
        assert publication.verify(world)["verified"]
        assert json.loads((world / "world_summary.json").read_text())["planet"]["highest_point_m"] == 100
        assert (world / "01_relief.png").read_bytes() == b"old delivered output"
    if boundary == 4:
        assert publication.verify(world)["verified"]
    if expected == "completed":
        from world.manager import _entry_from_dir
        assert _entry_from_dir(world.name)["ready"]
        manifest = load_manifest(str(world))
        assert manifest["revisions"][-1]["metadata"]["publication_build_id"] == publication.last_completed_build_id(world)


def test_a_finished_first_build_is_recovered_with_its_first_revision(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    update_manifest(str(world), {"active_revision": None, "revisions": [], "project_status": "generating"})
    seal(world)
    monkeypatch.setattr("world.paths.worlds_root", lambda: tmp_path)
    assert studio._reconcile_interrupted_generations() == [{"world_id": world.name, "status": "completed"}]
    from world.manager import _entry_from_dir
    assert _entry_from_dir(world.name)["ready"]
    before = load_manifest(str(world))["revisions"]
    assert len(before) == 1 and before[0]["kind"] == "recovered_generation"
    assert studio._reconcile_interrupted_generations() == []
    assert load_manifest(str(world))["revisions"] == before


def test_recovery_rechecks_jobs_launched_after_the_directory_scan(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    seal(world)
    update_manifest(str(world), {"project_status": "editing"})
    monkeypatch.setattr("world.paths.worlds_root", lambda: tmp_path)
    original = os.listdir

    def launch_during_scan(path):
        if os.path.realpath(path) == os.path.realpath(tmp_path):
            with studio.JOBS_LOCK:
                studio.JOBS[world.name] = {"status": "running"}
        return original(path)

    monkeypatch.setattr(os, "listdir", launch_during_scan)
    try:
        assert studio._reconcile_interrupted_generations() == []
        assert load_manifest(str(world))["project_status"] == "editing"
    finally:
        with studio.JOBS_LOCK:
            studio.JOBS.pop(world.name, None)


def test_missing_added_and_corrupt_completion_evidence_is_not_promoted(tmp_path):
    world = saved_world(tmp_path)
    seal(world)
    (world / "22_new_map.png").write_bytes(b"new")
    assert publication.verify(world)["added"] == ["22_new_map.png"]
    (world / "22_new_map.png").unlink()
    (world / "world_summary.json").unlink()
    assert publication.verify(world)["missing"] == ["world_summary.json"]
    (world / publication.FILENAME).write_text("{broken")
    assert not publication.recover(world)["verified"]


def test_invalid_archive_cannot_seal_the_publication(tmp_path):
    world = saved_world(tmp_path)
    publication.begin(world)
    publication.writing(world)
    (world / "world_data.npz").write_bytes(b"broken")
    with pytest.raises(ValueError, match="publication validation failed"):
        publication.finish(world)
    assert json.loads((world / publication.FILENAME).read_text())["phase"] == "writing"


def test_failed_geographic_check_retains_its_evidence_without_sealing_or_repairing(tmp_path):
    from world.lore_evidence import check_saved_lore
    world = saved_world(tmp_path)
    previous = seal(world)
    begun = publication.begin(world)
    publication.writing(world)
    # Real checker failure: evidence-bearing lore cannot be verified against a
    # missing saved route source. The old completed snapshot must stay separate.
    (world / "world_lore.json").write_text(
        '{"world_name":"Updated world","geographic_evidence_version":1}')
    writing = world / "codex/novels/my-book/manuscript.json"
    writing.parent.mkdir(parents=True)
    writing.write_text('{"text":"Keep this new sentence"}')
    before = {path.relative_to(world): path.read_bytes() for path in world.rglob("*")
              if path.is_file() and path.name not in (publication.FILENAME, "world.json")}
    expected = check_saved_lore(world).to_dict()
    assert expected["status"] == "error"
    with pytest.raises(ValueError, match="lore.geographic_evidence") as failure:
        publication.finish(world)
    assert "transport_source.json" in str(failure.value)
    journal = json.loads((world / publication.FILENAME).read_text())
    assert journal["phase"] == "writing" and journal["build_id"] == begun["build_id"]
    assert journal["previous"] == previous and "files" not in journal
    diagnostic = journal["validation_failure"]
    assert diagnostic["checked_at"] >= begun["started_at"]
    assert not diagnostic["passed"] and not diagnostic["integrity_passed"]
    assert diagnostic["failed_checks"] == [expected]
    assert diagnostic["counts"]["error"] == 1
    assert {path: (world / path).read_bytes() for path in before} == before
    # Abandoning the unsealed build puts the last finished one back and
    # keeps the failed checks beside it; the author's new writing stays.
    assert publication.abandon(world, begun, committed=True)
    assert publication.verify(world)["verified"]
    assert json.loads((world / "world_lore.json").read_text()) == {"world_name": "Old world"}
    journal = json.loads((world / publication.FILENAME).read_text())
    assert journal["build_id"] == previous["build_id"]
    assert journal["rolled_back"]["build_id"] == begun["build_id"]
    assert publication.rolled_back(world)["validation_failure"] == diagnostic
    assert load_manifest(str(world))["project_status"] == "completed"
    assert writing.read_text() == '{"text":"Keep this new sentence"}'


def _failing_checks(monkeypatch):
    check = {"id": "hydrology.terrain_repair", "status": "error", "location": None,
             "message": "delta differs from its saved before/after heights", "evidence": {}}
    monkeypatch.setattr("world.scientific_validation.validate_saved_world", lambda _world: {
        "schema_version": 1, "counts": {"pass": 0, "warning": 0, "error": 1},
        "passed": False, "integrity_passed": False, "checks": [check]})


def _tree(world):
    return {path.relative_to(world).as_posix(): path.read_bytes()
            for path in world.rglob("*") if path.is_file()
            and path.name not in (publication.FILENAME, "world.json")}


def test_a_failed_build_puts_back_every_file_it_replaced_added_or_removed(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    previous = seal(world)
    before = _tree(world)
    begun = publication.begin(world)
    assert begun["rollback"]
    publication.writing(world)
    with np.load(world / "world_data.npz") as archive:
        fields = dict(archive)
    fields["elevation"][:] = 900
    np.savez(world / "world_data.npz", **fields)  # written in place, as maps are
    (world / "22_new_map.png").write_bytes(b"new map")
    (world / "plates/new_region").mkdir()
    (world / "plates/new_region/sheet.png").write_bytes(b"new plate")
    (world / "01_relief.png").unlink()
    (world / "overrides.json").write_text('{"elevation_nudges":[{"id":"failing"}]}')
    (world / "lore_overrides.json").write_text('{"links":"followed"}')
    # The author's own writing while the build ran is theirs, not the build's.
    manuscript = world / "codex/novels/my-book/manuscript.json"
    manuscript.parent.mkdir(parents=True)
    manuscript.write_text('{"text":"Keep this new sentence"}')
    (world / "campaigns.json").write_text('{"campaigns":[]}')
    (world / "world_brief.json").write_text('{"premise":"typed while it rebuilt"}')
    _failing_checks(monkeypatch)
    with pytest.raises(ValueError, match="hydrology.terrain_repair"):
        publication.finish(world)
    assert publication.abandon(world, begun, committed=True)
    after = _tree(world)
    assert after.pop("codex/novels/my-book/manuscript.json") == b'{"text":"Keep this new sentence"}'
    assert after.pop("campaigns.json") == b'{"campaigns":[]}'
    assert after.pop("world_brief.json") == b'{"premise":"typed while it rebuilt"}'
    assert after == before
    assert not (world / "plates/new_region").exists()
    assert not (world / ".publication-rollback").exists()
    assert publication.verify(world)["build_id"] == previous["build_id"]
    assert publication.rolled_back(world)["build_id"] == begun["build_id"]
    assert load_manifest(str(world))["project_status"] == "completed"


def test_a_world_that_no_longer_matched_its_record_is_put_back_as_it_was(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    seal(world)
    (world / "01_relief.png").write_bytes(b"redrawn after the build was sealed")
    before, journal = _tree(world), json.loads((world / publication.FILENAME).read_text())
    begun = publication.begin(world)
    publication.writing(world)
    (world / "01_relief.png").write_bytes(b"failed build's map")
    _failing_checks(monkeypatch)
    with pytest.raises(ValueError):
        publication.finish(world)
    assert publication.abandon(world, begun, committed=True)
    assert _tree(world) == before
    restored = json.loads((world / publication.FILENAME).read_text())
    assert restored.pop("rolled_back")["build_id"] == begun["build_id"]
    assert restored == journal


def test_a_cancel_before_the_commit_drops_the_kept_copy(tmp_path):
    world = saved_world(tmp_path)
    seal(world)
    begun = publication.begin(world)
    assert (world / ".publication-rollback").is_dir()
    assert not publication.abandon(world, begun, committed=False)
    assert not (world / ".publication-rollback").exists()
    assert publication.recover(world)["verified"]


def test_a_finished_build_drops_the_kept_copy(tmp_path):
    world = saved_world(tmp_path)
    seal(world)
    publication.begin(world)
    publication.writing(world)
    (world / "01_relief.png").write_bytes(b"new map")
    publication.finish(world)
    assert not (world / ".publication-rollback").exists()
    assert (world / "01_relief.png").read_bytes() == b"new map"
    assert publication.rolled_back(world) is None


def test_without_room_for_a_copy_a_failed_build_is_left_incomplete_as_before(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    seal(world)

    def full_disk(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("world.publication_rollback._copy", full_disk)
    begun = publication.begin(world)
    assert begun["rollback"] is False and not (world / ".publication-rollback").exists()
    publication.writing(world)
    (world / "world_lore.json").write_text('{"world_name":"Failed world"}')
    _failing_checks(monkeypatch)
    with pytest.raises(ValueError, match="publication validation failed"):
        publication.finish(world)
    assert not publication.abandon(world, begun, committed=True)
    assert json.loads((world / "world_lore.json").read_text()) == {"world_name": "Failed world"}
    assert json.loads((world / publication.FILENAME).read_text())["phase"] == "writing"
    assert load_manifest(str(world))["project_status"] == "incomplete"


def test_failure_log_is_bounded_but_journal_keeps_all_checker_issues(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    publication.begin(world)
    publication.writing(world)
    issues = [f"Mismatch {index}\nwith " + "x" * 400 for index in range(30)]
    check = {"id": "lore.geographic_evidence", "status": "error",
             "message": "Generated lore disagrees with saved map evidence",
             "evidence": {"issues": issues, "issue_count": len(issues)}, "location": None}
    monkeypatch.setattr("world.scientific_validation.validate_saved_world", lambda _world: {
        "schema_version": 1, "counts": {"pass": 0, "warning": 0, "error": 1},
        "passed": False, "integrity_passed": False, "checks": [check]})
    with pytest.raises(ValueError) as failure:
        publication.finish(world)
    text = str(failure.value)
    assert len(text) <= 2400 and "\n" not in text
    assert "Mismatch 0" in text and "Mismatch 29" not in text
    journal = json.loads((world / publication.FILENAME).read_text())
    assert journal["validation_failure"]["failed_checks"] == [check]
    assert journal["phase"] == "writing" and not publication.verify(world)["verified"]


def test_a_settings_rebuild_that_fails_its_checks_keeps_the_previous_settings(tmp_path, monkeypatch):
    """The Erosion Lab writes the new settings before the rebuild begins, so
    the kept copy holds them; the job puts the old ones back itself."""
    from types import SimpleNamespace
    from world import world_update_job_runners as runners

    world = saved_world(tmp_path)
    seal(world)
    before = _tree(world)

    def rebuild(*_args, commit_callback, **_kwargs):
        begun = publication.begin(world)
        try:
            commit_callback()
            publication.writing(world)
            (world / "world_summary.json").write_text('{"planet":{"highest_point_m":900}}')
            publication.finish(world)
        except BaseException:
            publication.abandon(world, begun, committed=True)
            raise

    monkeypatch.setattr("world.override.resimulate_with_overrides", rebuild)
    _failing_checks(monkeypatch)
    failed = []
    handle = SimpleNamespace(log=lambda *_: None, progress=lambda *_: None, cancel=lambda: None,
                             protect=lambda *_: None,
                             fail=lambda error, step=None, **kwargs: failed.append((step, kwargs)))
    updated = {**json.loads((world / "world_config.json").read_text()), "erosion_passes": 9}
    runners.run_erosion_accept(handle, runners.ErosionAcceptSpec(
        world.name, str(world), 5, "balanced", "More erosion", {"passes": 9}, updated))
    assert failed == [(runners._UNCHANGED_STEP, {"world_unchanged": True})]
    assert _tree(world) == before
    assert publication.verify(world)["verified"]
    assert load_manifest(str(world))["project_status"] == "completed"


def test_unwritable_diagnostic_does_not_mask_the_original_validation_error(tmp_path, monkeypatch):
    world = saved_world(tmp_path)
    publication.begin(world)
    publication.writing(world)
    (world / "world_data.npz").write_bytes(b"broken")
    before = (world / publication.FILENAME).read_bytes()

    def full_disk(*_args, **_kwargs):
        raise OSError("disk is full")

    monkeypatch.setattr(publication, "atomic_write_json", full_disk)
    with pytest.raises(ValueError, match="World publication validation failed") as failure:
        publication.finish(world)
    assert "Could not save failure details: OSError" in str(failure.value)
    assert (world / publication.FILENAME).read_bytes() == before
    assert not publication.recover(world)["verified"]


def test_author_files_and_retired_outputs_do_not_change_completion(tmp_path):
    world = saved_world(tmp_path)
    seal(world)
    for relative in ("lore_overrides.json", "name_choices.json", "codex/Author_Notes.md",
                     "codex/novels/my-book/manuscript.json", "plates/retired/previous.png"):
        path = world / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("an author edit or retained earlier output")
    assert publication.verify(world)["verified"]


def test_publication_never_follows_output_symlinks(tmp_path):
    world = saved_world(tmp_path)
    seal(world)
    outside = tmp_path / "outside.txt"
    outside.write_text("leave me alone")
    (world / "plates/outside.txt").symlink_to(outside)
    assert not publication.verify(world)["verified"]
    assert outside.read_text() == "leave me alone"


def test_completion_waits_for_http_render_writes(tmp_path):
    from world.folder_access import reading
    world = saved_world(tmp_path)
    publication.begin(world)
    publication.writing(world)
    started = threading.Event()
    done = threading.Event()
    errors = []

    def complete():
        started.set()
        try:
            publication.finish(world)
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()

    with reading(str(world)):
        thread = threading.Thread(target=complete)
        thread.start()
        assert started.wait(2)
        assert not done.wait(.05)
        (world / "01_relief.png").write_bytes(b"last HTTP render")
    thread.join(5)
    assert done.is_set() and not errors
    assert publication.verify(world)["verified"]
