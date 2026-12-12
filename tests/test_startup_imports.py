"""What a launch's first reads import, and what the server reads ahead.

The reads between a launch and the reopened world's first map each paid for
imports they did not use: the health probe the window waits on imported the
render stack, the title picture and every tile revision imported the
rebuild engine (Matplotlib with it) to read overrides.json, the kept map
catalogue imported its builder to read it back, the rebuild drafts' list
imported the sculpt review, the Library list imported the manuscript
package. Each check runs in a fresh interpreter, so what it finds imported
is what the read itself imported (docs/PERFORMANCE.md, app start).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _imported_after(script: str, tmp_path: Path) -> set[str]:
    """The modules a fresh interpreter holds after ``script`` runs."""
    body = textwrap.dedent(script) + "\nimport sys, json\nprint(json.dumps(sorted(sys.modules)))\n"
    env = dict(os.environ, CARTOVOX_DATA_DIR=str(tmp_path / "data"), PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, "-c", body], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return set(json.loads(result.stdout.strip().splitlines()[-1]))


def test_the_health_probe_a_launch_waits_on_imports_no_render_stack(tmp_path):
    modules = _imported_after("""
        from studio_routes.registry import dispatch_exact_route
        response = dispatch_exact_route("GET", "/api/health", query={}, context={})
        assert response.status == 200, response
    """, tmp_path)
    assert "studio_routes.read" not in modules
    assert "world.render_studio" not in modules
    assert "world.erosion_lab" not in modules
    assert "matplotlib" not in modules


def test_http_health_skips_lazy_routes_and_the_native_probe_bypasses_proxies(monkeypatch):
    from http.client import HTTPConnection
    import urllib.request
    from desktop.lifecycle import _default_readiness_probe
    import studio

    def dispatch(*args, **kwargs):
        raise AssertionError("the health probe entered the lazy registry")

    monkeypatch.setattr(studio, "dispatch_exact_route", dispatch)
    server, port = studio.create_server(0)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    worker.start()
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/health?probe=desktop")
        response = connection.getresponse()
        assert response.status == 200
        assert json.load(response) == {"status": "ok", "app": "CartoVox"}
        monkeypatch.setattr(urllib.request, "getproxies", lambda: {"http": "http://127.0.0.1:0"})
        monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
        monkeypatch.setattr(urllib.request, "_opener", None)
        assert _default_readiness_probe(f"http://127.0.0.1:{port}")
    finally:
        connection.close()
        server.shutdown()
        worker.join(timeout=3)
        server.server_close()


def test_a_tile_revision_reads_overrides_without_the_rebuild_engine(tmp_path):
    world = tmp_path / "w"
    world.mkdir()
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [
        {"id": "n1", "lat": 1.0, "lon": 2.0, "radius_km": 50, "delta_m": 200}]}))
    modules = _imported_after(f"""
        from world import map_tiles
        assert map_tiles._drawn_edits_stamp({str(world)!r}) not in ("", "unreadable")
    """, tmp_path)
    assert "world.override" not in modules
    assert "matplotlib" not in modules


def test_the_rebuild_drafts_list_imports_no_sculpt_review(tmp_path):
    modules = _imported_after("import world.rebuild_drafts", tmp_path)
    assert "world.sculpt_review" not in modules
    assert "world.override" not in modules
    assert "matplotlib" not in modules


def test_a_kept_map_catalogue_is_read_back_without_its_builder(tmp_path):
    from world import kept_answers

    world = tmp_path / "worlds" / "w1"
    world.mkdir(parents=True)
    (world / "world_data.npz").write_bytes(b"arrays")
    (world / "world_summary.json").write_text("{}")
    kept_answers.kept(str(world), "maps", lambda: {"views": ["relief"]}, parts="w1")
    modules = _imported_after(f"""
        from world import kept_answers
        assert kept_answers.map_catalog("w1", {str(world)!r}) == {{"views": ["relief"]}}
    """, tmp_path)
    assert "world.map_catalog" not in modules
    assert "matplotlib" not in modules


def test_the_library_card_looks_for_its_showcase_and_region_where_they_are_kept():
    """manager._entry_from_dir asks for the manuscript package and the region
    reader only when their files say there is something to read."""
    from world.manuscript.base import NOVELS_DIR
    from world.manuscript.books import SHOWCASE_FILE
    from world.region_worlds import MANIFEST_KEY

    source = (ROOT / "world" / "manager.py").read_text(encoding="utf-8")
    assert os.path.join(NOVELS_DIR, SHOWCASE_FILE) == os.path.join("codex", "novels", "showcase.json")
    assert '"codex", "novels", "showcase.json"' in source
    assert MANIFEST_KEY == "region_world"
    assert '.get("region_world"), Mapping)' in source


@pytest.mark.parametrize("content", [
    None,
    {},
    {"elevation_nudges": [{"id": "a", "lat": 0, "lon": 0, "radius_km": 10, "delta_m": 5}],
     "custom_pois": [{"id": "p1", "name": "Old well"}, {"id": "p2", "name": "Ford"}]},
    "not json",
    ["a", "list"],
])
def test_the_light_overrides_reader_answers_as_the_rebuild_engine_does(tmp_path, content):
    from world import override, saved_overrides
    from world.manifest import UnreadableProjectFile

    world = tmp_path / "w"
    world.mkdir()
    if content is not None:
        text = content if isinstance(content, str) else json.dumps(content)
        (world / "overrides.json").write_text(text)
    answers = []
    for reader in (override.get_world_overrides, saved_overrides.get_world_overrides):
        try:
            answers.append(("ok", reader(str(world))))
        except UnreadableProjectFile as exc:
            answers.append(("unreadable", str(exc)))
    assert answers[0] == answers[1]
    assert (override.unbuilt_story_pins(str(world))
            == saved_overrides.unbuilt_story_pins(str(world)))


def test_quiet_means_no_request_running_and_none_for_a_while():
    from world import server_activity

    server_activity.request_began()
    assert server_activity.quiet_for() == 0.0
    assert server_activity.wait_for_quiet(0.01, 0.05) is False
    server_activity.request_ended()
    began = time.monotonic()
    assert server_activity.wait_for_quiet(0.03, 2.0) is True
    assert time.monotonic() - began >= 0.025


def test_a_request_waiting_for_quiet_does_not_count_itself():
    from world import server_activity

    server_activity.request_began()
    try:
        # Itself running: quiet once no other request is.
        assert server_activity.wait_for_quiet(0.01, 2.0, besides=1) is True
        server_activity.request_began()
        assert server_activity.wait_for_quiet(0.01, 0.05, besides=1) is False
        server_activity.request_ended()
    finally:
        server_activity.request_ended()


def test_the_first_search_pace_waits_for_a_quiet_server(monkeypatch):
    from studio_routes import actions
    from world import preview, server_activity

    waits = []
    monkeypatch.setattr(preview, "_PACE", {})
    monkeypatch.setattr(server_activity, "wait_for_quiet",
                        lambda quiet, limit, **options: waits.append((quiet, limit, options)) or True)
    monkeypatch.setattr(preview, "generate_preview", lambda *args, **kwargs: None)
    actions.post_search_pace({}, {}, {})
    actions.post_search_pace({}, {}, {})
    # Once: the second is answered from the process's own timing.
    assert waits == [(actions.PACE_QUIET_SECONDS, actions.PACE_QUIET_LIMIT_SECONDS, {"besides": 1})]


def test_the_tile_source_is_not_kept_for_a_low_memory_world(tmp_path, monkeypatch):
    from world import kept_answers, map_tiles, server_activity

    world = tmp_path / "w"
    world.mkdir()
    (world / "world_data.npz").write_bytes(b"arrays")
    (world / "project.json").write_text(json.dumps({"memory_profile": "low_memory"}))
    kept_calls = []
    monkeypatch.setattr(server_activity, "wait_for_quiet", lambda *a, **k: True)
    monkeypatch.setattr(map_tiles, "keep_source", lambda folder: kept_calls.append(folder))
    monkeypatch.setattr(kept_answers, "arrays_held", lambda *a, **k: False)
    monkeypatch.setattr("world.low_memory.saved_profile", lambda folder: "low_memory")
    kept_answers.keep_tile_source_when_quiet(str(world))
    assert kept_calls == []
    monkeypatch.setattr("world.low_memory.saved_profile", lambda folder: "standard")
    kept_answers.keep_tile_source_when_quiet(str(world))
    assert kept_calls == [str(world)]
    # Nor beside running work, which wants the memory.
    from world import jobs
    monkeypatch.setattr(jobs.REGISTRY, "active_snapshot", lambda: [{"kind": "generation"}])
    kept_answers.keep_tile_source_when_quiet(str(world))
    assert kept_calls == [str(world)]


def test_kept_arrays_are_held_by_their_key_alone(tmp_path):
    import numpy as np
    from world import kept_answers

    world = tmp_path / "w"
    world.mkdir()
    (world / "world_summary.json").write_text("{}")
    assert not kept_answers.arrays_held(str(world), "parts", parts=1)
    kept_answers.kept_arrays(str(world), "parts", lambda: {"a": np.arange(4)}, parts=1)
    assert kept_answers.arrays_held(str(world), "parts", parts=1)
    (world / "world_summary.json").write_text('{"moved": true}')
    assert not kept_answers.arrays_held(str(world), "parts", parts=1)


def test_the_head_of_a_world_starts_the_servers_read_ahead(monkeypatch):
    """GET /api/worlds/<id>?part=head is an open's first read; the server
    reads ahead what it asks for next (studio_routes/library.py warm_open)
    when the server passes it the means, and only then."""
    from studio_routes import library

    record = {"id": "w1", "record_part": "head", "name": "W"}
    monkeypatch.setattr("world.manager.get_world", lambda world_id, head=False, ring_id=None: dict(record))
    monkeypatch.setattr("world.build_stamp.world_generator_notice", lambda folder: None)
    warmed = []
    context = {"reconcile": lambda *_args: None,
               "warm_open": lambda world_id, folder: warmed.append((world_id, folder))}
    response = library.get_world_detail("w1", "/worlds/w1", {"part": ["head"]}, {}, context)
    assert response.status == 200
    assert warmed == [("w1", "/worlds/w1")]
    # A caller with no read-ahead (the tests, a tool) is answered the same.
    response = library.get_world_detail("w1", "/worlds/w1", {"part": ["head"]}, {},
                                        {"reconcile": lambda *_args: None})
    assert response.status == 200 and len(warmed) == 1


def test_a_ready_region_head_sends_the_saved_look_without_warming_the_globe(tmp_path, monkeypatch):
    from studio_routes import library
    from world import presentation

    record = {"id": "w1", "record_part": "head", "region_world": {"built": True}}
    monkeypatch.setattr("world.manager.get_world", lambda world_id, head=False, ring_id=None: dict(record))
    monkeypatch.setattr("world.build_stamp.world_generator_notice", lambda folder: None)
    presentation.save_presentation(str(tmp_path), {"home_view": "imported_map", "map_style": "satellite"})
    warmed = []
    context = {"reconcile": lambda *_: None, "warm_open": lambda *args: warmed.append(args)}
    response = library.get_world_detail("w1", str(tmp_path), {"part": ["head"], "maps": ["opening"]}, {}, context)
    look = response.body["region_opening_presentation"]
    assert look["home_view"] == "imported_map" and look["map_style"] == "satellite"
    assert look["appearance_revision"] == presentation.appearance_revision(str(tmp_path))
    assert not warmed


def test_the_read_ahead_reads_the_catalogue_then_keeps_the_tile_source(tmp_path, monkeypatch):
    from studio_routes import library
    from world import kept_answers

    world = tmp_path / "w1"
    world.mkdir()
    (world / "world_data.npz").write_bytes(b"arrays")
    order = []
    monkeypatch.setattr(kept_answers, "map_catalog",
                        lambda world_id, folder: order.append(("catalogue", world_id)))
    monkeypatch.setattr(kept_answers, "keep_tile_source_when_quiet",
                        lambda folder, log=None, load=False: order.append(("tiles", folder)))
    thread = library.warm_open("w1", str(world))
    thread.join(timeout=60)
    assert not thread.is_alive()
    assert order == [("catalogue", "w1"), ("tiles", str(world))]


def test_setting_reach_is_measured_once_when_two_reads_ask_at_once(monkeypatch):
    from world import setting_help

    calls = []
    real = setting_help._measure_reads

    def counted():
        calls.append(1)
        time.sleep(0.05)
        return real()

    monkeypatch.setattr(setting_help, "_reach_cache", None)
    monkeypatch.setattr(setting_help, "_measure_reads", counted)
    threads = [threading.Thread(target=setting_help.measure_reads) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls == [1]


def test_opening_picture_still_primes_the_dossier_readers(tmp_path, monkeypatch):
    from studio_routes import library
    from world import kept_answers

    record = {"id": "w1", "record_part": "head"}
    monkeypatch.setattr("world.manager.get_world", lambda *a, **kw: dict(record))
    monkeypatch.setattr("world.build_stamp.world_generator_notice", lambda folder: None)
    ready = threading.Event()
    monkeypatch.setattr(kept_answers, "warm_dossiers_when_quiet", lambda *a: ready.set())
    context = {"reconcile": lambda *_: None, "warm_open": lambda *_: pytest.fail("already has a picture")}
    library.get_world_detail("w1", str(tmp_path), {"part": ["head"], "maps": ["opening"]}, {}, context)
    assert ready.wait(timeout=2)
