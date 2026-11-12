"""A force-closed update keeps its complete previous version reachable."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import studio
from world import manager, version_update
from world.build_stamp import STAMP_FIELD
from world.manifest import load_manifest


def _library(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(data))
    worlds = data / "worlds"
    source = worlds / "world_original"
    source.mkdir(parents=True)
    (source / "world.json").write_text(json.dumps({
        "id": source.name, "name": "Tollmere", "seed": 7,
        "project_status": "completed", "active_revision": "r0001"}), encoding="utf-8")
    (source / "world_config.json").write_text(json.dumps({
        "seed": 7, "width": 96, "height": 48, "out_dir": str(source),
        STAMP_FIELD: {"generator_epoch": 1, "app_version": "0.9.5",
                      "release": "Delta V4"}}), encoding="utf-8")
    (source / "world_summary.json").write_text("{}", encoding="utf-8")
    (source / "names.json").write_text("original generated names", encoding="utf-8")
    (source / "world_data.npz").write_bytes(b"previous numerical archive")
    novels = source / "codex" / "novels" / "book_author"
    novels.mkdir(parents=True)
    (novels / "manuscript.json").write_text('{"prose":"The brass compass"}', encoding="utf-8")
    return data, worlds, source


def _stage(worlds, source, *, ready=True):
    public = worlds / "world_kept"
    private = Path(version_update.staged_copy_dir(str(public)))
    version_update.keep_previous_version(
        str(source), str(private), public.name, "Tollmere (Delta V4)")
    if ready:
        version_update.prepare_staged_copy(str(private), str(public), source.name)
    return private, public


def test_kept_copy_and_space_estimate_skip_all_cache_folders(tmp_path, monkeypatch):
    _, worlds, source = _library(tmp_path, monkeypatch)
    monkeypatch.setattr(version_update, '_clonefile', lambda: None)
    before = version_update.folder_bytes(str(source))
    for relative in ('.render-cache', '.stage-cache', '.geosites-cache',
                     '.future-cache', '.cache', 'codex/.lookup.cache'):
        folder = source / relative
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'scratch.bin').write_bytes(b'cache' * 1000)
    assert version_update.folder_bytes(str(source)) == before
    private, _ = _stage(worlds, source)
    assert not [path for path in private.rglob('*') if path.is_dir()
                and ('cache' in path.name)]
    assert (private / 'world_data.npz').read_bytes() == (source / 'world_data.npz').read_bytes()


@pytest.mark.parametrize("clone", [False, True])
def test_a_kept_copy_does_not_carry_the_originals_edit_session(tmp_path, monkeypatch, clone):
    from world import edit_session

    _, worlds, source = _library(tmp_path, monkeypatch)
    if not clone:
        monkeypatch.setattr(version_update, '_clonefile', lambda: None)
    edit_session.claim(str(source))
    assert (source / edit_session.FILENAME).exists()
    private, _ = _stage(worlds, source)
    # Copied, it named this process from a folder it never claimed: stale at
    # the next launch, and on Windows every write to the copy then failed.
    assert not (private / edit_session.FILENAME).exists()
    assert (source / edit_session.FILENAME).exists()
    edit_session.release(str(source), edit_session.state(str(source))['token'])


def test_cancel_before_update_commit_preserves_checkpoint(tmp_path, monkeypatch):
    from test_version_update import _Handle
    from world import override
    from world.jobs import GenerationCancelled
    from world.world_update_job_runners import VersionUpdateSpec, run_version_update

    _, worlds, source = _library(tmp_path, monkeypatch)
    cache = source / '.stage-cache'
    cache.mkdir()
    checkpoint = cache / 'simulation.ckpt'
    checkpoint.write_bytes(b'original resumable simulation')
    def stopped(*args, **kwargs):
        assert kwargs['reuse_checkpoint'] is False
        assert checkpoint.read_bytes() == b'original resumable simulation'
        raise GenerationCancelled('Stopped before publication')
    monkeypatch.setattr(override, '_resimulate_with_overrides', stopped)
    handle = _Handle()
    run_version_update(handle, VersionUpdateSpec(
        source.name, str(source), 7, 'balanced', 'world_kept', str(worlds / 'world_kept'), 'Old world'))
    assert handle.result[0] == 'cancelled'
    assert checkpoint.read_bytes() == b'original resumable simulation'


def test_restart_after_process_exit_publishes_the_complete_old_world(tmp_path, monkeypatch):
    data, worlds, source = _library(tmp_path, monkeypatch)
    worker = tmp_path / "force_close_worker.py"
    worker.write_text('''import os
from pathlib import Path
from world import override
from world.world_update_job_runners import VersionUpdateSpec, run_version_update
from world.paths import worlds_root
class Handle:
    def progress(self, *args, **kwargs): pass
    def log(self, *args, **kwargs): pass
    def cancel(self, *args, **kwargs): pass
    def protect(self, *args, **kwargs): pass
    def fail(self, *args, **kwargs): raise AssertionError(args)
def stopped(*args, **kwargs):
    (Path(worlds_root()) / "world_original" / "names.json").write_text("new unsaved names")
    os._exit(73)
override._resimulate_with_overrides = stopped
root = Path(worlds_root())
run_version_update(Handle(), VersionUpdateSpec(
    "world_original", str(root / "world_original"), 7, "balanced",
    "world_kept", str(root / "world_kept"), "Tollmere (Delta V4)"))
''', encoding="utf-8")
    repo = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo)
    result = subprocess.run([sys.executable, str(worker)], cwd=repo, env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 73, result.stderr
    private = Path(version_update.staged_copy_dir(str(worlds / "world_kept")))
    assert private.is_dir() and not (worlds / "world_kept").exists()
    assert (source / "names.json").read_text() == "new unsaved names"
    assert "world_kept" not in {row["id"] for row in manager.list_worlds()}

    assert studio._reconcile_interrupted_generations() == [
        {"world_id": source.name, "status": "incomplete"}]
    kept = worlds / "world_kept"
    assert not private.exists()
    assert "world_kept" in {row["id"] for row in manager.list_worlds()}
    assert (kept / "names.json").read_text() == "original generated names"
    assert (kept / "world_data.npz").read_bytes() == b"previous numerical archive"
    assert (kept / "codex/novels/book_author/manuscript.json").read_bytes() == (
        source / "codex/novels/book_author/manuscript.json").read_bytes()
    assert json.loads((kept / "world_config.json").read_text())["out_dir"] == str(kept)
    assert not (kept / version_update.STAGED_COPY_MARKER).exists()
    interruption = load_manifest(str(source))["interrupted_job"]
    assert interruption["previous_version"]["world_id"] == "world_kept"
    assert "previous version is in the Library" in interruption["explanation"]
    # Publication is idempotent, and the ordinary existing recovery action
    # restores the old generated input, archive and authored manuscript.
    assert studio._reconcile_interrupted_generations() == []
    version_update.put_back(str(worlds), kept.name)
    assert (source / "names.json").read_text() == "original generated names"
    assert (source / "world_data.npz").read_bytes() == b"previous numerical archive"
    assert (source / "codex/novels/book_author/manuscript.json").read_text() == (
        '{"prose":"The brass compass"}')


def test_a_live_update_keeps_its_copy_private(tmp_path, monkeypatch):
    _, worlds, source = _library(tmp_path, monkeypatch)
    private, public = _stage(worlds, source)
    with studio.JOBS_LOCK:
        previous = studio.JOBS.get(source.name)
        studio.JOBS[source.name] = {"status": "running", "kind": "version_update"}
    try:
        studio._reconcile_interrupted_generations()
        assert private.exists() and not public.exists()
    finally:
        with studio.JOBS_LOCK:
            if previous is None:
                studio.JOBS.pop(source.name, None)
            else:
                studio.JOBS[source.name] = previous
    studio._reconcile_interrupted_generations()
    assert public.exists() and not private.exists()


def test_recovering_one_world_does_not_publish_another_worlds_copy(tmp_path, monkeypatch):
    _, worlds, source = _library(tmp_path, monkeypatch)
    private, public = _stage(worlds, source)
    studio._reconcile_interrupted_generations("world_other")
    assert private.exists() and not public.exists()
    studio._reconcile_interrupted_generations(source.name)
    assert public.exists() and not private.exists()


def test_an_occupied_destination_is_preserved_and_recovery_can_retry(tmp_path, monkeypatch):
    _, worlds, source = _library(tmp_path, monkeypatch)
    private, public = _stage(worlds, source)
    public.mkdir()
    sentinel = public / "sentinel.txt"
    sentinel.write_text("another project", encoding="utf-8")
    studio._reconcile_interrupted_generations()
    assert private.exists() and sentinel.read_text() == "another project"
    sentinel.unlink()
    public.rmdir()
    studio._reconcile_interrupted_generations()
    assert public.exists() and not private.exists()


@pytest.mark.parametrize("malformation", ["incomplete", "wrong_source", "wrong_id",
                                          "wrong_status", "path_source", "corrupt_marker"])
def test_unrecognised_or_incomplete_copies_are_left_alone(tmp_path, monkeypatch, malformation):
    _, worlds, source = _library(tmp_path, monkeypatch)
    private, public = _stage(worlds, source, ready=malformation != "incomplete")
    marker = private / version_update.STAGED_COPY_MARKER
    if malformation in {"wrong_source", "path_source"}:
        payload = json.loads(marker.read_text())
        payload["source_world_id"] = "world_other" if malformation == "wrong_source" else "../world_original"
        marker.write_text(json.dumps(payload), encoding="utf-8")
    if malformation in {"wrong_id", "wrong_status"}:
        manifest = private / "world.json"
        payload = json.loads(manifest.read_text())
        payload["id" if malformation == "wrong_id" else "project_status"] = (
            "world_other" if malformation == "wrong_id" else "editing")
        manifest.write_text(json.dumps(payload), encoding="utf-8")
    if malformation == "corrupt_marker":
        marker.write_text("{broken", encoding="utf-8")
    before = {str(path.relative_to(private)): path.read_bytes()
              for path in private.rglob("*") if path.is_file()}
    studio._reconcile_interrupted_generations()
    assert private.exists() and not public.exists()
    after = {str(path.relative_to(private)): path.read_bytes()
             for path in private.rglob("*") if path.is_file()}
    assert after == before


@pytest.mark.parametrize("link", ["folder", "marker", "manifest"])
def test_symlinks_cannot_publish_an_external_copy(tmp_path, monkeypatch, link):
    _, worlds, source = _library(tmp_path, monkeypatch)
    private, public = _stage(worlds, source)
    path = private if link == "folder" else private / (
        version_update.STAGED_COPY_MARKER if link == "marker" else "world.json")
    external = tmp_path / "external-copy"
    path.rename(external)
    try:
        path.symlink_to(external, target_is_directory=link == "folder")
    except OSError as error:
        pytest.skip(f"This host cannot create test symlinks: {error}")
    studio._reconcile_interrupted_generations()
    assert path.is_symlink() and external.exists() and not public.exists()


def test_a_failed_publication_keeps_the_copy_for_a_later_retry(tmp_path, monkeypatch):
    _, worlds, source = _library(tmp_path, monkeypatch)
    private, public = _stage(worlds, source)
    rename = version_update.os.rename

    def unavailable(src, dst):
        if str(src) == str(private):
            raise PermissionError("The Library disk is temporarily unavailable")
        return rename(src, dst)

    with monkeypatch.context() as blocked:
        blocked.setattr(version_update.os, "rename", unavailable)
        studio._reconcile_interrupted_generations()
        assert private.exists() and not public.exists()
        assert (private / "names.json").read_text() == "original generated names"
    studio._reconcile_interrupted_generations()
    assert public.exists() and not private.exists()


@pytest.mark.parametrize("status", ["incomplete", "failed", "interrupted"])
def test_the_previous_version_can_replace_a_terminal_failed_world(tmp_path, monkeypatch, status):
    from studio_routes.jobs import post_version_update
    from world.manifest import update_manifest
    from world.trash import list_trash

    _, worlds, source = _library(tmp_path, monkeypatch)
    _, public = _stage(worlds, source)
    version_update.recover_staged_copies(str(worlds))
    update_manifest(str(source), {"project_status": status})
    (source / "world_data.npz").write_bytes(b"failed updated archive")
    response = post_version_update(public.name, str(public), {"action": "put-back"},
                                   {"worlds_root": lambda: str(worlds)})
    assert response.status == 200, response
    assert response.body["world_id"] == source.name
    assert (source / "world_data.npz").read_bytes() == b"previous numerical archive"
    assert (source / "codex/novels/book_author/manuscript.json").read_text() == (
        '{"prose":"The brass compass"}')
    assert load_manifest(str(source))["project_status"] == "completed"
    assert not public.exists()
    assert any(row["world_id"] == source.name for row in list_trash())


@pytest.mark.parametrize("status", ["generating", "editing", "queued"])
def test_manifest_states_that_may_be_running_are_not_replaced(tmp_path, monkeypatch, status):
    from world.manifest import update_manifest

    _, worlds, source = _library(tmp_path, monkeypatch)
    _, public = _stage(worlds, source)
    version_update.recover_staged_copies(str(worlds))
    update_manifest(str(source), {"project_status": status})
    before = (source / "world.json").read_bytes()
    with pytest.raises(RuntimeError, match="job to finish"):
        version_update.put_back(str(worlds), public.name)
    assert public.exists() and (source / "world.json").read_bytes() == before


@pytest.mark.parametrize("busy_target", ["source", "kept"])
@pytest.mark.parametrize("busy_status", ["running", "queued"])
def test_the_restore_api_still_blocks_live_jobs(tmp_path, monkeypatch, busy_target, busy_status):
    from studio_routes.jobs import post_version_update
    from world.jobs import REGISTRY
    from world.manifest import update_manifest

    _, worlds, source = _library(tmp_path, monkeypatch)
    _, public = _stage(worlds, source)
    version_update.recover_staged_copies(str(worlds))
    update_manifest(str(source), {"project_status": "incomplete"})
    busy_id = source.name if busy_target == "source" else public.name
    monkeypatch.setattr(REGISTRY, "status_snapshot", lambda ident, *_args:
                        {"status": busy_status if ident == busy_id else "completed"})
    before = (source / "world.json").read_bytes()
    response = post_version_update(public.name, str(public), {"action": "put-back"},
                                   {"worlds_root": lambda: str(worlds)})
    assert response.status == 409 and response.body["reason"] == "busy"
    assert public.exists() and (source / "world.json").read_bytes() == before


def test_use_this_version_waits_for_a_reader_that_needs_the_document_lock(tmp_path, monkeypatch):
    """A page reading the kept copy holds its folder (world/folder_access.py)
    and then waits for the document lock to read a snapshot. Use this version
    waits for that reader before it moves the folders; with the server's save
    wrapper holding the document lock across that wait, the reader could not
    finish and both waited for ever (the version-update journeys, gate of
    2026-11-12). The request goes through the same wrapper here."""
    import threading
    from world.document_lock import document_lock
    from world.folder_access import reading
    from world.manifest import update_manifest

    _, worlds, source = _library(tmp_path, monkeypatch)
    _, public = _stage(worlds, source)
    version_update.recover_staged_copies(str(worlds))
    update_manifest(str(source), {"project_status": "incomplete"})
    started, read = threading.Event(), threading.Event()

    def reader():
        with reading(str(public)):
            started.set()
            # Use this version starts waiting for this reader meanwhile.
            threading.Event().wait(0.3)
            with document_lock(str(public), timeout=None, shared=True):
                read.set()

    threading.Thread(target=reader, daemon=True).start()
    assert started.wait(5)
    handler = type("Handler", (), {"command": "POST"})()
    handler._resolve_world_dir = lambda world_id, must_exist=False: str(worlds / world_id)
    result = {}
    restore = threading.Thread(daemon=True, target=lambda: result.update(
        studio.StudioHandler._with_project_edit(
            handler, f"/api/worlds/{public.name}/version-update", {"action": "put-back"},
            lambda: version_update.put_back(str(worlds), public.name))))
    restore.start()
    restore.join(10)
    assert not restore.is_alive(), "Use this version and a reader waited for each other"
    assert read.is_set() and result["world_id"] == source.name
