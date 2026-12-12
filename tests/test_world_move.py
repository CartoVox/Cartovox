"""A world's folder follows its name (world/world_move.py).

Every reference kind the move must carry is built here by hand and checked
after the move: inside the folder, in scenes, in rebuild drafts, and in the
provenance other worlds keep. The refusals (a job running, another session
editing, a draft building) and the rollback are pinned too, because a move
that half-happens is worse than none.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path
from threading import Event

import pytest

from world import world_move as wm
from world.jobs import REGISTRY, JobRegistry, new_job

CREATED = 1_700_000_000


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_world(root: Path, world_id: str, name: str = "Dhurrond",
               created_at=CREATED) -> Path:
    folder = root / world_id
    folder.mkdir(parents=True)
    real = os.path.realpath(folder)
    _write(folder / "world.json", {
        "schema_version": 1, "id": world_id, "name": name, "seed": 11,
        "created_at": created_at, "active_revision": "r0001",
        "revisions": [{"id": "r0001"}],
        "resolved_config": {"seed": 11, "out_dir": real}})
    _write(folder / "world_config.json", {"seed": 11, "out_dir": real})
    _write(folder / "world_recipe.json", {"id": world_id, "out_dir": real})
    _write(folder / ".atlas-jobs" / "checkpoint.json", {
        "world_id": world_id,
        "resume": {"route": f"/api/worlds/{world_id}/atlas/render-deferred"}})
    _write(folder / "regional_projects.json",
           {"projects": [{"id": "p1", "parent_world_id": world_id}]})
    _write(folder / "revisions" / "r0001" / "world_config.json",
           {"seed": 11, "out_dir": real})
    return folder


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "data" / "worlds"
    root.mkdir(parents=True)
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    return root


def test_inside_the_folder_every_id_and_path_moves(library):
    old = make_world(library, "world-1a2b3c4d")
    real_old = os.path.realpath(old)
    result = wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    new = library / "dhurrond-1a2b3c4d"
    assert result["world_id"] == "dhurrond-1a2b3c4d" and not old.exists()
    manifest = _read(new / "world.json")
    assert manifest["id"] == "dhurrond-1a2b3c4d"
    assert manifest["former_ids"] == ["world-1a2b3c4d"]
    assert manifest["resolved_config"]["out_dir"] == os.path.realpath(new)
    assert _read(new / "world_recipe.json") == {
        "id": "dhurrond-1a2b3c4d", "out_dir": os.path.realpath(new)}
    checkpoint = _read(new / ".atlas-jobs" / "checkpoint.json")
    assert checkpoint["world_id"] == "dhurrond-1a2b3c4d"
    assert checkpoint["resume"]["route"] == "/api/worlds/dhurrond-1a2b3c4d/atlas/render-deferred"
    assert _read(new / "regional_projects.json")["projects"][0]["parent_world_id"] \
        == "dhurrond-1a2b3c4d"
    # History is immutable, and an author rename leaves the simulation's
    # inputs alone so no drawn view goes stale (the build replaces out_dir).
    assert _read(new / "revisions" / "r0001" / "world_config.json")["out_dir"] == real_old
    assert _read(new / "world_config.json")["out_dir"] == real_old


def test_a_first_build_rewrites_the_config_too(library):
    make_world(library, "world-1a2b3c4d")
    wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d",
                  rewrite_inputs=True)
    new = library / "dhurrond-1a2b3c4d"
    assert _read(new / "world_config.json")["out_dir"] == os.path.realpath(new)


def test_scene_links_hotspots_and_tables_follow(library):
    make_world(library, "world-1a2b3c4d")
    scenes = library.parent / "scenes"
    link = {"world_id": "world-1a2b3c4d", "world_created_at": CREATED,
            "world_revision": "r0001", "world_name": "Dhurrond"}
    _write(scenes / "scene_a" / "scene.json", {"id": "scene_a", "link": link})
    # Same old id, another world (a scene from another machine): untouched.
    _write(scenes / "scene_b" / "scene.json", {"id": "scene_b", "link": {
        **link, "world_created_at": CREATED + 5}})
    _write(scenes / "scene_a" / "hotspots.json", {"hotspots": [
        {"kind": "article", "world_id": "world-1a2b3c4d", "path": "realms/C1.md"}]})
    _write(scenes / "scene_a" / "tabletop.json", {
        "campaign_world": {"id": "world-1a2b3c4d", "created_at": CREATED},
        "tokens": [{"id": "t1", "source_world": {"id": "world-1a2b3c4d",
                                                  "created_at": CREATED}}]})
    _write(scenes / "scene_a" / "settlement-source.json", {"geojson": {"metadata": {
        "cartovox_generator": {"recipe": {"worldContext": {"source": {
            "world_id": "world-1a2b3c4d", "world_created_at": CREATED}}}}}}})
    result = wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    assert result["references"] == ["1 scene linked to it"]
    assert _read(scenes / "scene_a" / "scene.json")["link"]["world_id"] == "dhurrond-1a2b3c4d"
    assert _read(scenes / "scene_b" / "scene.json")["link"]["world_id"] == "world-1a2b3c4d"
    assert _read(scenes / "scene_a" / "hotspots.json")["hotspots"][0]["world_id"] \
        == "dhurrond-1a2b3c4d"
    table = _read(scenes / "scene_a" / "tabletop.json")
    assert table["campaign_world"]["id"] == "dhurrond-1a2b3c4d"
    assert table["tokens"][0]["source_world"]["id"] == "dhurrond-1a2b3c4d"
    source = _read(scenes / "scene_a" / "settlement-source.json")
    assert source["geojson"]["metadata"]["cartovox_generator"]["recipe"][
        "worldContext"]["source"]["world_id"] == "dhurrond-1a2b3c4d"


def test_other_worlds_provenance_follows_but_never_their_own_id(library):
    make_world(library, "world-1a2b3c4d")
    other = make_world(library, "copy-99999999", name="Copy")
    _write(other / "lineage.json", {"source_world_id": "world-1a2b3c4d"})
    _write(other / "rebuild_origin.json", {"draft_id": "a" * 32,
                                          "source_world_id": "world-1a2b3c4d"})
    _write(other / "resolution_upgrade.json", {"source_world_id": "world-1a2b3c4d"})
    _write(other / "version_update.json", {"kept": {"world_id": "world-1a2b3c4d"}})
    manifest = _read(other / "world.json")
    manifest["kept_version"] = {"world_id": "world-1a2b3c4d", "name": "Dhurrond"}
    _write(other / "world.json", manifest)
    result = wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    assert result["references"] == ["1 world that records where it came from"]
    for name, path in (("lineage.json", ["source_world_id"]),
                       ("rebuild_origin.json", ["source_world_id"]),
                       ("resolution_upgrade.json", ["source_world_id"]),
                       ("version_update.json", ["kept", "world_id"]),
                       ("world.json", ["kept_version", "world_id"])):
        value = _read(other / name)
        for key in path:
            value = value[key]
        assert value == "dhurrond-1a2b3c4d", name
    assert _read(other / "world.json")["id"] == "copy-99999999"


def test_another_worlds_former_ids_are_its_own_history(library):
    # A world that once lived in province_fixture moved to its name; a new
    # folder later made under that id and moved must leave its history be.
    earlier = make_world(library, "meridian-11111111", name="Meridian")
    manifest = _read(earlier / "world.json")
    manifest["former_ids"] = ["province_fixture"]
    _write(earlier / "world.json", manifest)
    make_world(library, "province_fixture", name="Meridian")
    wm.move_world(str(library), "province_fixture", "meridian-22222222")
    assert _read(earlier / "world.json")["former_ids"] == ["province_fixture"]
    assert _read(library / "meridian-22222222" / "world.json")["former_ids"] == [
        "province_fixture"]


def test_a_fresh_rebuilt_draft_stays_fresh(library):
    from world import rebuild_drafts as drafts
    source = make_world(library, "world-1a2b3c4d")
    identifier = "b" * 32
    _write(library / ".rebuild-drafts" / identifier / "draft.json", {
        "id": identifier, "source_id": "world-1a2b3c4d",
        "target_id": "dhurrond-rebuilt-copy-bbbbbbbb", "status": "ready",
        "signature_version": 4,
        "source_signature": drafts.signature(source, 4)})
    result = wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    assert result["references"] == ["1 rebuilt draft of it"]
    state = _read(library / ".rebuild-drafts" / identifier / "draft.json")
    assert state["source_id"] == "dhurrond-1a2b3c4d"
    assert state["source_signature"] == drafts.signature(library / "dhurrond-1a2b3c4d", 4)


def test_a_draft_being_built_keeps_the_folder(library):
    make_world(library, "world-1a2b3c4d")
    _write(library / ".rebuild-drafts" / ("c" * 32) / "draft.json", {
        "source_id": "world-1a2b3c4d", "status": "building"})
    with pytest.raises(wm.MoveRefused, match="rebuilt draft"):
        wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    assert (library / "world-1a2b3c4d").is_dir()


def test_a_running_job_keeps_the_folder_and_says_why(library):
    make_world(library, "world-1a2b3c4d")
    with REGISTRY.lock:
        REGISTRY.jobs["world-1a2b3c4d"] = new_job("world-1a2b3c4d", 11, "balanced", "", "")
    try:
        answer = wm.follow_name(str(library), "world-1a2b3c4d")
    finally:
        with REGISTRY.lock:
            REGISTRY.jobs.pop("world-1a2b3c4d", None)
    assert answer["world_id"] == "world-1a2b3c4d"
    assert answer["folder_kept"].startswith("The folder is still called world-1a2b3c4d, because a job")
    assert (library / "world-1a2b3c4d").is_dir()


def test_another_editing_session_keeps_the_folder(library):
    folder = make_world(library, "world-1a2b3c4d")
    _write(folder / ".cartovox-edit-session.json", {
        "schema": 1, "session": "elsewhere", "machine": "another-machine",
        "pid": 4242, "updated": time.time()})
    answer = wm.follow_name(str(library), "world-1a2b3c4d")
    assert "another CartoVox window or device" in answer["folder_kept"]
    assert folder.is_dir()


def test_a_failed_rewrite_puts_everything_back(library, monkeypatch):
    make_world(library, "world-1a2b3c4d")
    scenes = library.parent / "scenes"
    _write(scenes / "scene_a" / "scene.json", {"link": {
        "world_id": "world-1a2b3c4d", "world_created_at": CREATED}})
    before = {path: path.read_bytes() for path in library.rglob("*.json")}
    real = wm._Plan.write
    calls = []

    def failing(self, relocate=lambda path: path):
        calls.append(self)
        if len(calls) == 2:  # the outside plan
            raise OSError("disk full")
        return real(self, relocate)

    monkeypatch.setattr(wm._Plan, "write", failing)
    with pytest.raises(wm.MoveRefused, match="could not all be updated"):
        wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    assert (library / "world-1a2b3c4d").is_dir()
    assert not (library / "dhurrond-1a2b3c4d").exists()
    assert {path: path.read_bytes() for path in library.rglob("*.json")} == before
    assert _read(scenes / "scene_a" / "scene.json")["link"]["world_id"] == "world-1a2b3c4d"


def test_a_follow_keeps_the_suffix_and_skips_a_matching_folder(library):
    make_world(library, "dhurrond-1a2b3c4d")
    assert wm.follow_name(str(library), "dhurrond-1a2b3c4d") == {"world_id": "dhurrond-1a2b3c4d"}
    manifest = _read(library / "dhurrond-1a2b3c4d" / "world.json")
    manifest["name"] = "Ember Coast"
    _write(library / "dhurrond-1a2b3c4d" / "world.json", manifest)
    moved = wm.follow_name(str(library), "dhurrond-1a2b3c4d")
    assert moved["world_id"] == "ember-coast-1a2b3c4d"
    assert moved["moved_from"] == "dhurrond-1a2b3c4d"


def test_old_ids_still_reach_the_world(library):
    from studio_routes.request import resolve_world_directory
    make_world(library, "world-1a2b3c4d")
    wm.move_world(str(library), "world-1a2b3c4d", "dhurrond-1a2b3c4d")
    wm.move_world(str(library), "dhurrond-1a2b3c4d", "ember-coast-1a2b3c4d")
    for old in ("world-1a2b3c4d", "dhurrond-1a2b3c4d"):
        folder, error = resolve_world_directory(str(library), old)
        assert error is None and folder == os.path.realpath(library / "ember-coast-1a2b3c4d")
    assert resolve_world_directory(str(library), "nowhere-00000000")[1].status == 404
    # Renamed back: its old name is its folder again, not an alias.
    wm.move_world(str(library), "ember-coast-1a2b3c4d", "dhurrond-1a2b3c4d")
    assert wm.resolve_alias(str(library), "dhurrond-1a2b3c4d") is None
    assert wm.resolve_alias(str(library), "ember-coast-1a2b3c4d") == "dhurrond-1a2b3c4d"


def test_a_new_world_is_named_at_the_end_of_its_first_build(library):
    registry = JobRegistry("test")
    make_world(library, "world-1a2b3c4d")
    with registry.lock:
        registry.jobs["world-1a2b3c4d"] = new_job("world-1a2b3c4d", 11, "balanced", "", "")
    lines = []

    class Handle:
        world_id = "world-1a2b3c4d"
        log = staticmethod(lines.append)

    Handle.registry = registry
    named = wm.name_new_world(Handle, str(library), "world-1a2b3c4d", "Dhurrond")
    assert named == ("dhurrond-1a2b3c4d", str(library / "dhurrond-1a2b3c4d"))
    assert "[library] saved in the folder dhurrond-1a2b3c4d" in lines
    # The page polling the build's id is told where the world went, and a
    # read by the new id finds the same job.
    assert registry.status_snapshot("world-1a2b3c4d", "", 0)["world_id"] == "dhurrond-1a2b3c4d"
    assert registry.status_snapshot("dhurrond-1a2b3c4d", "", 0)["world_id"] == "dhurrond-1a2b3c4d"
    assert registry.jobs_snapshot()["running"][0]["world_id"] == "dhurrond-1a2b3c4d"


def test_the_saved_simulation_answers_the_rebuild_after_a_move():
    import dataclasses
    from world import stage_checkpoint as sc
    from world.config import CONFIG
    one = dataclasses.replace(CONFIG, out_dir="/library/world-1a2b3c4d")
    two = dataclasses.replace(CONFIG, out_dir="/library/dhurrond-1a2b3c4d")
    assert sc._simulated_config(one) == sc._simulated_config(two)
    assert sc._terrain_config(one) == sc._terrain_config(two)


@pytest.mark.parametrize("rollback", [False, True])
def test_plate_request_waits_for_folder_rename_to_settle(library, monkeypatch, rollback):
    from studio_routes.world_read import dispatch_world_read_route

    old_id, new_id = "world-1a2b3c4d", "dhurrond-1a2b3c4d"
    old = make_world(library, old_id)
    plate = Path("plates/00-world.webp")
    (old / plate).parent.mkdir()
    (old / plate).write_bytes(b"saved plate")
    rewriting = Event()
    resolving = Event()
    release_move = Event()
    write_plan = wm._Plan.write
    resolve_alias = wm.resolve_alias

    def hold_rewrite(plan, *args):
        rewriting.set()
        assert release_move.wait(5)
        if rollback:
            raise OSError("cannot rewrite moved files")
        return write_plan(plan, *args)

    def watch_resolution(*args):
        resolving.set()
        return resolve_alias(*args)

    def load_plate(world_id, path):
        return dispatch_world_read_route(f"/api/worlds/{world_id}/file/{path}",
                                         query={}, worlds_root=str(library))

    monkeypatch.setattr(wm._Plan, "write", hold_rewrite)
    monkeypatch.setattr(wm, "resolve_alias", watch_resolution)
    with ThreadPoolExecutor(max_workers=2) as pool:
        move = pool.submit(wm.move_world, str(library), old_id, new_id)
        try:
            assert rewriting.wait(5)
            assert not old.is_dir()
            request = pool.submit(load_plate, old_id, plate)
            assert resolving.wait(5)
            with pytest.raises(TimeoutError):
                request.result(timeout=0.1)
        finally:
            release_move.set()
        if rollback:
            with pytest.raises(wm.MoveRefused, match="cannot rewrite"):
                move.result(timeout=5)
        else:
            assert move.result(timeout=5)["world_id"] == new_id
        response = request.result(timeout=5)

    assert response.status == 200
    assert Path(response.path).resolve() == (library / (old_id if rollback else new_id) / plate).resolve()
    assert Path(response.path).read_bytes() == b"saved plate"
    missing = load_plate("missing-world", plate)
    assert missing.status == 404
    assert missing.body["error"] == "World not found"


def test_renaming_through_the_route_moves_the_folder_and_says_so(library):
    from studio_routes.world_mutations import (
        KEPT_HEADER, MOVED_HEADER, dispatch_world_mutation_route)
    make_world(library, "world-1a2b3c4d")
    response = dispatch_world_mutation_route(
        "PATCH", "/api/worlds/world-1a2b3c4d", body={"name": "Ember Coast"},
        worlds_root=str(library))
    assert response.status == 200
    assert response.headers[MOVED_HEADER] == "world-1a2b3c4d ember-coast-1a2b3c4d"
    assert response.body["id"] == "ember-coast-1a2b3c4d"
    assert response.body["folder"]["moved_from"] == "world-1a2b3c4d"
    assert (library / "ember-coast-1a2b3c4d").is_dir()
    # A favourite is not a rename: nothing moves, nothing is said.
    response = dispatch_world_mutation_route(
        "PATCH", "/api/worlds/ember-coast-1a2b3c4d", body={"is_favorite": True},
        worlds_root=str(library))
    assert not (response.headers or {}).get(MOVED_HEADER)
    assert "folder" not in response.body
    # Not safe: the folder stays and the answer says why, in one line.
    with REGISTRY.lock:
        REGISTRY.jobs["ember-coast-1a2b3c4d"] = new_job(
            "ember-coast-1a2b3c4d", 11, "balanced", "", "")
    try:
        response = dispatch_world_mutation_route(
            "PATCH", "/api/worlds/ember-coast-1a2b3c4d", body={"name": "Ashen Reach"},
            worlds_root=str(library))
    finally:
        with REGISTRY.lock:
            REGISTRY.jobs.pop("ember-coast-1a2b3c4d", None)
    assert response.headers[KEPT_HEADER] == "1"
    assert "a job is running" in response.body["folder"]["folder_kept"]
    assert (library / "ember-coast-1a2b3c4d").is_dir()


def test_a_moved_world_still_building_is_never_taken_for_an_interrupted_run(library):
    """The Library's listing reconciles 'generating' worlds that no job
    owns. A new world's folder takes its name before its build finishes, so
    the job must own the world under its new id too, or the listing marks
    the build interrupted while it is still saving (a page that refreshed
    the Library then could not open the world)."""
    import studio
    folder = make_world(library, "world-1a2b3c4d")
    manifest = _read(folder / "world.json")
    manifest["project_status"] = "generating"
    _write(folder / "world.json", manifest)
    with REGISTRY.lock:
        REGISTRY.jobs["world-1a2b3c4d"] = new_job("world-1a2b3c4d", 11, "balanced", "", "")

    class Handle:
        world_id = "world-1a2b3c4d"
        registry = REGISTRY
        log = staticmethod(lambda line: None)

    try:
        named = wm.name_new_world(Handle, str(library), "world-1a2b3c4d", "Dhurrond")
        assert named[0] == "dhurrond-1a2b3c4d"
        studio._reconcile_interrupted_generations()
        studio._reconcile_interrupted_generations("dhurrond-1a2b3c4d")
        assert _read(library / "dhurrond-1a2b3c4d" / "world.json")["project_status"] == "generating"
    finally:
        with REGISTRY.lock:
            REGISTRY.jobs.pop("world-1a2b3c4d", None)
            REGISTRY.aliases.pop("dhurrond-1a2b3c4d", None)


def test_lore_map_follows_a_rename_between_preparation_and_snapshot(library, monkeypatch):
    from studio_routes.world_reference_reads import get_lore_map
    from world import lore_map, political_maps

    old = make_world(library, "world-1a2b3c4d")
    new = library / "dhurrond-1a2b3c4d"

    def prepare(folder):
        wm.move_world(str(library), old.name, new.name)

    def overlay(folder, *, prepare):
        assert not prepare
        assert Path(folder) == new
        return {"features": []}

    monkeypatch.setattr(political_maps, "ensure_saved", prepare)
    monkeypatch.setattr(lore_map, "build_lore_overlay", overlay)
    response = get_lore_map(old.name, str(old), {}, {})
    assert response.status == 200 and response.body["features"] == []
    assert not old.exists()


def test_dossier_read_follows_renames_while_waiting_for_its_snapshot(library, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from studio_routes.world_manuscript_reads import get_gazetteer_entry
    from world import gazetteer, political_maps, relations_graph
    from world.document_lock import document_lock

    old = make_world(library, "world-1a2b3c4d")
    middle = library / "dhurrond-1a2b3c4d"
    final = library / "ember-coast-1a2b3c4d"
    waiting = Event()
    snapshots = []

    def publication_pending(folder):
        if folder == str(old):
            waiting.set()
        if folder == str(middle):
            # The second save lands as the reader heads for its new lock.
            wm.move_world(str(library), middle.name, final.name)
        return False

    def dossier(folder, entry_id, *, editing=False):
        assert not editing
        snapshots.append(Path(folder))
        if entry_id != "realms:C1" or not Path(folder).is_dir():
            raise KeyError(entry_id)
        return {"id": entry_id, "sections": []}

    monkeypatch.setattr(political_maps, "publication_pending", publication_pending)
    monkeypatch.setattr(gazetteer, "build_gazetteer_entry", dossier)
    monkeypatch.setattr(relations_graph, "neighbourhood", lambda *_: {})

    with ThreadPoolExecutor(max_workers=1) as executor:
        with document_lock(str(old)):
            # The route has resolved the old URL, and is waiting for the save.
            answer = executor.submit(get_gazetteer_entry, old.name, str(old),
                                     {"id": ["realms:C1"]}, {})
            assert waiting.wait(10)
            wm.move_world(str(library), old.name, middle.name)
        response = answer.result(timeout=10)

    assert response.status == 200
    assert response.body["id"] == "realms:C1"
    assert snapshots == [final]
    missing = get_gazetteer_entry(old.name, str(old), {"id": ["realms:absent"]}, {})
    assert missing.status == 404
    assert missing.body == {"error": "realms:absent"}
