"""Restore cannot move a world while its HTTP preview or file is being read."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

import studio
from studio_routes.jobs import post_version_update
from world import folder_access, version_update
from world.jobs import REGISTRY
from world.manifest import update_manifest
from test_version_update_recovery import _library


def _kept(worlds, source):
    kept = worlds / "world_kept"
    version_update.keep_previous_version(str(source), str(kept), kept.name,
                                         "Tollmere (Delta V4)")
    update_manifest(str(source), {"project_status": "incomplete"})
    return kept


@pytest.mark.parametrize("drawing_owner", ["original", "kept"])
def test_restore_waits_for_render_and_file_transmission(tmp_path, monkeypatch, drawing_owner):
    _, worlds, source = _library(tmp_path, monkeypatch)
    kept = _kept(worlds, source)
    drawn = source if drawing_owner == "original" else kept
    rendering, finish_render, sending, finish_send, restore_requested = (Event() for _ in range(5))
    target = drawn / "projection_sources/01_relief@4x.png"
    picture = b"the finished preview"

    def render(directory, view, scale):
        assert directory == str(drawn) and view == "relief" and scale == 4
        rendering.set()
        assert finish_render.wait(5)
        # Reproduce the temp-cache write that failed when the folder moved.
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(picture)
        return str(target)

    def send_file(path, *args, **kwargs):
        sending.set()
        assert finish_send.wait(5)
        assert Path(path).read_bytes() == picture

    handler = studio.StudioHandler.__new__(studio.StudioHandler)
    # do_GET now checks the normal local-server/window context before taking
    # its folder lease. Keep that real guard active in this direct-handler test.
    handler.server = SimpleNamespace(server_address=('127.0.0.1', 0), atlas_window_key='')
    handler.headers = {}
    handler.command = 'GET'
    handler.path = f"/api/worlds/{drawn.name}/scaled-map?view=relief&scale=4"
    handler._trusted_host = lambda: True
    handler._cross_site_read = lambda: False
    handler._send_file = send_file
    handler._send_json = lambda *args, **kwargs: pytest.fail(f"preview failed: {args}")
    monkeypatch.setattr("world.upsample.render_scaled_source", render)
    monkeypatch.setattr("world.upsample.scaled_source_etag", lambda *args, **kwargs: '"preview"')

    def restore():
        restore_requested.set()
        return post_version_update(kept.name, str(kept), {"action": "put-back"},
                                   {"worlds_root": lambda: str(worlds)})

    with ThreadPoolExecutor(max_workers=2) as pool:
        read = pool.submit(handler.do_GET)
        replacement = None
        try:
            assert rendering.wait(5)
            replacement = pool.submit(restore)
            assert restore_requested.wait(5)
            assert not replacement.done()
            assert kept.exists() and source.exists()
            finish_render.set()
            assert sending.wait(5)
            assert not replacement.done(), "The read must cover sending its FileResponse too"
            finish_send.set()
            read.result(timeout=5)
            response = replacement.result(timeout=5)
            assert response.status == 200
            assert response.body["world_id"] == source.name
            assert not kept.exists()
            assert (source / "world_data.npz").read_bytes() == b"previous numerical archive"
            assert not kept.exists(), "No stale preview may recreate the kept folder"
        finally:
            finish_render.set()
            finish_send.set()


def test_readers_share_a_world_and_unrelated_worlds_continue_during_a_move(tmp_path):
    source, other = str(tmp_path / "world_source"), str(tmp_path / "world_other")
    shared, moved, release = Event(), Event(), Event()

    def read():
        with folder_access.reading(source):
            shared.set()
            assert release.wait(5)

    def move():
        with folder_access.moving(source):
            moved.set()
            assert release.wait(5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            with folder_access.reading(source):
                parallel = pool.submit(read)
                assert shared.wait(5), "Ordinary reads must stay concurrent"
                release.set()
                parallel.result(timeout=5)
            release.clear()
            writer = pool.submit(move)
            assert moved.wait(5)
            with folder_access.reading(other):
                assert not writer.done(), "Only the affected world should be reserved"
        finally:
            release.set()
        writer.result(timeout=5)


def test_reader_and_move_failures_release_their_paths(tmp_path):
    path = str(tmp_path / "world_source")
    with pytest.raises(RuntimeError), folder_access.reading(path):
        raise RuntimeError("disconnected preview")
    with pytest.raises(RuntimeError), folder_access.moving(path):
        raise RuntimeError("failed rename")
    with ThreadPoolExecutor(max_workers=1) as pool:
        def reopen():
            with folder_access.reading(path):
                return True
        assert pool.submit(reopen).result(timeout=5)


def test_a_job_started_during_the_preview_wait_prevents_restore(tmp_path, monkeypatch):
    _, worlds, source = _library(tmp_path, monkeypatch)
    kept = _kept(worlds, source)
    entered = Event()
    real_move = folder_access.moving

    from contextlib import contextmanager
    @contextmanager
    def waiting(*directories):
        entered.set()
        with real_move(*directories):
            yield
    monkeypatch.setattr(folder_access, "moving", waiting)

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            with folder_access.reading(str(kept)):
                result = pool.submit(post_version_update, kept.name, str(kept),
                                     {"action": "put-back"},
                                     {"worlds_root": lambda: str(worlds)})
                assert entered.wait(5)
                with REGISTRY.lock:
                    assert source.name not in REGISTRY.jobs
                    REGISTRY.jobs[source.name] = {"status": "queued"}
            response = result.result(timeout=5)
            assert response.status == 409 and "running job" in response.body["error"]
            assert kept.exists() and source.exists()
            assert (kept / "world_data.npz").read_bytes() == b"previous numerical archive"
        finally:
            with REGISTRY.lock:
                REGISTRY.jobs.pop(source.name, None)
