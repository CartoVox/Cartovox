"""Exercise interrupted writes through the loopback server in a disposable library."""
from contextlib import contextmanager
import errno
from http.client import HTTPConnection, RemoteDisconnected
from io import BytesIO
import json
import multiprocessing
import os
from pathlib import Path
import threading
import zipfile

import numpy as np
import pytest


def _frozen(handle, *args, _boundary, _marker, _inner, **kwargs):
    """Run in the spawned build child (8b114d9c4): stop at the boundary.

    Studio's builds and rebuilds run in their own interpreter, so a patch in
    the server never reaches them. This runs first in the child, installs the
    boundary there, and when it is reached writes the child's pid to
    ``_marker`` and waits until the server's death ends it.
    """
    def reached():
        Path(_marker).write_text(str(os.getpid()))
        threading.Event().wait()

    if _boundary == "rebuild":
        from world import publication
        begin = publication.begin

        def start_rebuild(directory):
            begin(directory)
            reached()

        publication.begin = start_rebuild
    elif _boundary == "continent":
        from world import continent_generation, continent_tiles, continents
        continents.TILE_CELLS = continent_tiles.TILE_CELLS = 48
        continent_generation.worker_count = lambda _: 1
        original_save = continent_generation._save

        def keep_tile(directory, number, record):
            original_save(directory, number, record)
            if any(tile.get("digest") for tile in record["levels"]["standard"]["tiles"]):
                reached()

        continent_generation._save = keep_tile
    return _inner(handle, *args, **kwargs)


def _boundary_marker(root):
    return Path(root) / "build-child-at-boundary"


def _wait_for_child_at_boundary(root, seconds):
    """The spawned child's pid once it stopped at the boundary, else None."""
    import time
    marker = _boundary_marker(root)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if marker.exists() and marker.read_text().strip():
            return int(marker.read_text())
        time.sleep(0.1)
    return None


def _gone(pid, seconds=20):
    """True once ``pid`` has exited (the child left with its server)."""
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def _serve(root, boundary, events):
    os.environ["CARTOVOX_DATA_DIR"] = root
    import studio
    from world import manifest, scientific_export

    def intercept(module, filename):
        original = module.replace_file

        def replace(source, target):
            if Path(target).name == filename:
                if boundary == "full":
                    raise OSError(errno.ENOSPC, "No space left on device")
                events.send("replacing")
                threading.Event().wait()
            return original(source, target)

        module.replace_file = replace

    if boundary in {"save", "full"}:
        intercept(manifest, "campaigns.json")
    elif boundary == "export":
        intercept(scientific_export, "scientific_data_bundle.zip")
    elif boundary in {"rebuild", "continent"}:
        from world import build_process
        if boundary == "continent":
            from world import continent_tiles, continents
            continents.TILE_CELLS = continent_tiles.TILE_CELLS = 48
        build_init = build_process.BuildTask.__init__

        def frozen_task(task, function, *args, **kwargs):
            build_init(task, _frozen, *args, _boundary=boundary,
                       _marker=str(_boundary_marker(root)), _inner=function, **kwargs)

        build_process.BuildTask.__init__ = frozen_task
    elif boundary == "deep-time":
        from world.geologic_history import GeologicCycle
        run = GeologicCycle.run

        def begin_cycle(cycle, *, progress_callback, **kwargs):
            def progress(fraction, label):
                progress_callback(fraction, label)
                if fraction > 0:
                    events.send("cycle advanced")
                    threading.Event().wait()
            return run(cycle, progress_callback=progress, **kwargs)

        GeologicCycle.run = begin_cycle
    studio._reconcile_interrupted_generations()
    for port in range(8800, 8899, 2):
        try:
            server, port = studio.create_server(port)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("No local test port available")
    with server:
        events.send((port, server.atlas_session_token))
        server.serve_forever()


@contextmanager
def _server(root, boundary=None):
    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    process = context.Process(target=_serve, args=(str(root), boundary, writer))
    process.start()
    writer.close()
    try:
        assert reader.poll(60), "The test server did not start"
        port, token = reader.recv()
        yield port, {"X-Atlas-Session": token, "Content-Type": "application/json"}, reader, process
    finally:
        if process.is_alive():
            process.kill()
        process.join(15)
        reader.close()
        process.close()


def _request(server, path, body=None, *, method=None):
    conn = HTTPConnection("127.0.0.1", server[0], timeout=60)
    try:
        target = path if path.startswith("/api/") else "/api/worlds/world_trust/" + path
        conn.request(method or ("GET" if body is None else "PATCH"), target,
                     None if body is None else json.dumps(body), server[1])
        response = conn.getresponse()
        data = response.read()
        return response.status, json.loads(data) if "json" in response.getheader("Content-Type", "") else data
    finally:
        conn.close()


@pytest.fixture
def saved(tmp_path):
    from world.campaign import update_campaigns
    from world.manifest import ensure_manifest
    world = tmp_path / "worlds" / "world_trust"
    world.mkdir(parents=True)
    np.savez(world / "world_data.npz", elevation=np.arange(32).reshape((4, 8)))
    (world / "world_config.json").write_text('{"radius_km":3200}')
    (world / "world_summary.json").write_text('{"planet":{}}')
    ensure_manifest(str(world), world_id=world.name, project_status="completed")
    campaign = update_campaigns(str(world), {"action": "create", "name": "Original"})["campaigns"][0]
    return world, {"action": "update", "campaign_id": campaign["id"],
                   "profile_revision": campaign["profile_revision"], "updates": {"name": "Revised"}}


@pytest.mark.parametrize("boundary", ["save", "export"])
def test_server_killed_before_replace_keeps_last_save_and_can_retry(tmp_path, saved, boundary):
    world, command = saved
    from world.scientific_export import export_scientific_bundle
    export = boundary == "export"
    destination = Path(export_scientific_bundle(str(world))) if export else world / "campaigns.json"
    before = destination.read_bytes()
    archive = (world / "world_data.npz").read_bytes()
    path, body = ("export/scientific_zip", None) if export else ("campaigns", command)
    with _server(tmp_path, boundary) as server:
        conn = HTTPConnection("127.0.0.1", server[0], timeout=60)
        try:
            conn.request("GET" if export else "PATCH", "/api/worlds/world_trust/" + path,
                         None if export else json.dumps(body), server[1])
            assert server[2].poll(60), "Request did not reach atomic replacement"
            assert server[2].recv() == "replacing"
            server[3].kill()
            server[3].join(15)
            with pytest.raises((RemoteDisconnected, ConnectionResetError)):
                conn.getresponse()
        finally:
            conn.close()
    assert destination.read_bytes() == before
    with _server(tmp_path) as recovered:
        assert _request(recovered, "campaigns")[1]["campaigns"][0]["name"] == "Original"
        status, result = _request(recovered, path, body)
        assert status == 200
        if export:
            with zipfile.ZipFile(BytesIO(result)) as bundle:
                assert bundle.testzip() is None
        else:
            assert result["campaigns"][0]["name"] == "Revised"
    assert (world / "world_data.npz").read_bytes() == archive


def test_disk_full_corrupt_file_and_independent_editors(tmp_path, saved):
    world, command = saved
    path = world / "campaigns.json"
    original = path.read_bytes()
    with _server(tmp_path, "full") as server:
        status, error = _request(server, "campaigns", command)
        assert status == 507 and "Free some space" in error["error"]
        assert path.read_bytes() == original
    with _server(tmp_path) as server:
        assert _request(server, "campaigns", command)[0] == 200
        stale = {**command, "updates": {"name": "Other window"}}
        status, error = _request(server, "campaigns", stale)
        assert status == 409 and error["conflict"]["profile"]
        assert _request(server, "campaigns")[1]["campaigns"][0]["name"] == "Revised"

        def edit(action, **values):
            return _request(server, "manuscript", {"action": action, "book": "Book", **values})

        assert edit("create_book", title="Book")[0] == 200
        assert edit("create_chapter", title="One")[0] == 200
        _, chapter = _request(server, "manuscript/chapter?book=Book&chapter=One")
        fields = {"chapter": "One", "base_version": chapter["version"]}
        assert edit("save_chapter", markdown="First window", **fields)[0] == 200
        status, result = edit("save_chapter", markdown="Second window", **fields)
        assert status == 409 and result["conflict"]["markdown"] == "First window"
        backup = path.read_bytes()
        path.write_bytes(b'{"campaigns":[')
        for body in (None, command):
            status, error = _request(server, "campaigns", body)
            assert status == 400 and "from a world backup" in error["error"]
            assert path.read_bytes() == b'{"campaigns":['
        path.write_bytes(backup)
        assert _request(server, "campaigns")[1]["campaigns"][0]["name"] == "Revised"

def test_continent_survives_server_exit_and_reuses_the_finished_tile(tmp_path, monkeypatch):
    from test_continent_generation import _saved_world
    from world import continent_generation as gen, continent_tiles, continents
    world = _saved_world(tmp_path / "worlds", name="world_trust")
    original = (world / "world_data.npz").read_bytes()
    with _server(tmp_path, "continent") as server:
        status, started = _request(server, "continents/1/generate", {}, method="POST")
        assert status == 200, started
        child = _wait_for_child_at_boundary(tmp_path, 90)
        assert child, "the build child never saved its first tile"
    assert _gone(child), "the build child outlived the server"
    monkeypatch.setattr(continents, "TILE_CELLS", 48)
    monkeypatch.setattr(continent_tiles, "TILE_CELLS", 48)
    partial = continents.continent_record(str(world), 1)
    assert partial["status"] == "partial"
    done = next(tile for tile in partial["levels"]["standard"]["tiles"] if tile.get("digest"))
    tile = Path(gen.tile_path(str(world), 1, done["id"]))
    stamp = tile.stat().st_mtime_ns
    assert gen.generate(str(world), 1, workers=1)["status"] == "generated"
    assert tile.stat().st_mtime_ns == stamp
    assert (world / "world_data.npz").read_bytes() == original


def test_deep_time_reports_interruption_after_server_exit(tmp_path, saved):
    world, _ = saved
    original = (world / "world_data.npz").read_bytes()
    with _server(tmp_path, "deep-time") as server:
        status, started = _request(server, "/api/geologic-history/run",
                                   {"height": 48, "duration_myr": 100, "step_myr": 15}, method="POST")
        assert status in (200, 202), started
        assert server[2].poll(90) and server[2].recv() == "cycle advanced"
    with _server(tmp_path) as server:
        status, result = _request(server, "/api/geologic-history/" + started["history_id"] + "/job")
        assert status == 200 and result["status"] == "failed"
        assert "Start a new cycle" in result["error"]
        assert _request(server, "campaigns")[1]["campaigns"][0]["name"] == "Original"
    assert (world / "world_data.npz").read_bytes() == original

def test_server_killed_during_rebuild_reopens_the_previous_world(tmp_path):
    from test_publication_recovery import saved_world, seal
    from world import publication
    world = saved_world(tmp_path / "worlds")
    record = seal(world)
    original = (world / "world_data.npz").read_bytes()
    with _server(tmp_path, "rebuild") as server:
        status, result = _request(server, "resimulate", {"rebuild_scope": "whole"}, method="POST")
        assert status == 200, result
        child = _wait_for_child_at_boundary(tmp_path, 60)
        assert child, "the rebuild child never began its publication"
    assert _gone(child), "the rebuild child outlived the server"
    with _server(tmp_path) as recovered:
        assert _request(recovered, "campaigns")[0] == 200
        assert publication.verify(world)["verified"]
        assert json.loads((world / publication.FILENAME).read_bytes())["build_id"] == record["build_id"]
        assert (world / "world_data.npz").read_bytes() == original
