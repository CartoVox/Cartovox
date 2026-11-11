"""Phase 5.2 Library, status-read, and recoverable-delete extraction."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from professionalization_world import build_professionalization_world
from studio_routes.library import LIBRARY_ROUTES, dispatch_library_route
from studio_routes.registry import route_inventory
from world.ui_text import Text, error_body


WORLD_ID = "world_professionalization"


def _dispatch(root: Path, method: str, path: str, query=None, context=None):
    return dispatch_library_route(
        method, path, query=query or {}, worlds_root=str(root),
        context=context or {})


def test_library_registry_is_unique_governed_and_matches_examples():
    keys = [(route.method, route.pattern) for route in LIBRARY_ROUTES]
    assert len(keys) == len(set(keys))
    inventory = {
        (row["method"], row["pattern"]) for row in route_inventory()
    }
    assert set(keys) <= inventory
    for route in LIBRARY_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID)
        assert route.expression.fullmatch(path), route.pattern


def test_library_dispatch_validates_world_reads_but_delete_stays_idempotent(
        tmp_path):
    missing = _dispatch(
        tmp_path, "GET", f"/api/worlds/{WORLD_ID}",
        context={"reconcile": lambda *_args: None})
    assert missing.status == 404 and missing.body["error"] == "World not found"
    # The reader's language says it from the message beside it (world/ui_text.py).
    assert missing.body["i18n"] == {"error": {"key": "World not found", "values": {}}}

    calls = []
    deleted = _dispatch(
        tmp_path, "DELETE", f"/api/worlds/{WORLD_ID}",
        context={"delete_world": lambda world_id: (
            calls.append(world_id) or False, False)})
    assert calls == [WORLD_ID]
    assert deleted.body == {"success": False}


def test_search_preserves_filters_refresh_and_numeric_validation(tmp_path):
    with (
        patch("world.search_index.load_index", return_value={}) as load,
        patch("world.manager.rebuild_search_index",
              return_value={"records": []}) as rebuild,
        patch("world.search_index.search",
              return_value={"results": []}) as search,
    ):
        response = _dispatch(
            tmp_path, "GET", "/api/search",
            {"q": ["harbor"], "limit": ["12"], "kind": ["place"]},
            {"worlds_root": lambda: str(tmp_path)})
    load.assert_called_once_with(str(tmp_path))
    # Rebuilt into the root the index was read from, never this module's.
    rebuild.assert_called_once_with(str(tmp_path))
    search.assert_called_once_with(
        {"records": []}, "harbor", limit=12, world_id="",
        kinds=["place"])
    assert response.body == {"results": []}

    # Unpatched on purpose: a malformed request must be refused before the
    # route rebuilds anything, so no index appears in this root or any other.
    invalid = _dispatch(
        tmp_path, "GET", "/api/search", {"limit": ["many"]},
        {"worlds_root": lambda: str(tmp_path)})
    assert invalid.status == 400
    assert invalid.body == {"error": "limit must be a number"}
    assert not (tmp_path / "search_index.json").exists()


def test_world_listing_rebuild_trash_and_status_delegate_explicit_context(
        tmp_path):
    reconciled = []
    with patch(
            "world.manager.list_worlds",
            return_value=[{"id": WORLD_ID}]) as listing:
        response = _dispatch(
            tmp_path, "GET", "/api/worlds", context={
                "reconcile": lambda *args: reconciled.append(args),
            })
    listing.assert_called_once_with()
    assert reconciled == [()]
    assert response.body["worlds"] == [{"id": WORLD_ID}]
    # Where the worlds are on disk, for Show folder (a world's folder is its id).
    assert response.body["folder"] and response.body["separator"]

    with patch("world.manager.rebuild_index", return_value={"worlds": []}):
        assert _dispatch(
            tmp_path, "GET", "/api/library/rebuild").body == {"worlds": []}

    expired = {"entry_id": "trash_1", "name": "Old", "size_bytes": 42}
    with (
        patch("world.trash.prune_trash", return_value=[expired]),
        patch("world.trash.trash_state", return_value={"entries": []}),
    ):
        response = _dispatch(tmp_path, "GET", "/api/trash")
    assert response.body["expired_now"] == [expired]

    status_calls = []
    response = _dispatch(
        tmp_path, "GET", "/api/generate/status",
        {"world_id": [WORLD_ID], "seed": ["42"], "since": ["3"]},
        {"generation_status": lambda *args: (
            status_calls.append(args) or {"status": "running"})})
    assert status_calls == [(WORLD_ID, "42", 3)]
    assert response.body == {"status": "running"}


def test_build_record_and_world_detail_use_saved_project_facts(tmp_path):
    world = build_professionalization_world(tmp_path)
    record = _dispatch(
        tmp_path, "GET", f"/api/worlds/{WORLD_ID}/build-record")
    assert record.status == 200
    assert record.body["recorded"] is True
    assert record.body["world_id"] == WORLD_ID
    assert record.body["seed"] == 20260830
    assert "resolution" in record.body and "sources" in record.body

    reconciled = []
    with patch("world.manager.get_world", return_value={
            "id": WORLD_ID, "name": "Fixture World"}):
        detail = _dispatch(
            tmp_path, "GET", f"/api/worlds/{WORLD_ID}", context={
                "reconcile": lambda world_id: reconciled.append(world_id),
            })
    assert reconciled == [WORLD_ID]
    assert detail.body["name"] == "Fixture World"
    assert "config_migration" in detail.body
    assert world.is_dir()


def test_world_detail_says_which_build_made_the_world(tmp_path):
    import json
    from world.build_stamp import STAMP_FIELD, current_stamp
    world = build_professionalization_world(tmp_path)

    def detail():
        with patch("world.manager.get_world", return_value={"id": WORLD_ID}):
            return _dispatch(tmp_path, "GET", f"/api/worlds/{WORLD_ID}",
                             context={"reconcile": lambda _world_id: None}).body

    # The fixture predates the stamp, like every world saved before it.
    assert detail()["generator"]["status"] == "missing"
    config_path = world / "world_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config_path.write_text(json.dumps({**config, STAMP_FIELD: current_stamp()}),
                           encoding="utf-8")
    body = detail()
    assert body["generator"] is None
    # The stamp is not a setting the saved config dropped.
    assert "made_with" not in body["config_migration"].get("unknown_fields", [])


def test_recoverable_delete_preserves_active_job_conflict(tmp_path):
    response = _dispatch(
        tmp_path, "DELETE", f"/api/worlds/{WORLD_ID}", context={
            "delete_world": lambda _world_id: (True, False),
        })
    assert response.status == 409
    assert response.body == {
        **error_body(Text(
            "This project has an active job. Cancel it and wait for termination "
            "before removing the project.")),
        "world_id": WORLD_ID,
        "status": "generation_in_progress",
    }
