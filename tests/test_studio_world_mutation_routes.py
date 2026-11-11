"""Phase 5.2 synchronous saved-world mutation route extraction."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from studio_routes.registry import route_inventory
from world.ui_text import Text, error_body
from world.naming import names_revision
from studio_routes.world_mutations import (
    WORLD_MUTATION_ROUTES, dispatch_world_mutation_route,
)


WORLD_ID = "world_mutations"


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    return world


def _dispatch(root: Path, suffix: str = "", body=None):
    tail = f"/{suffix}" if suffix else ""
    return dispatch_world_mutation_route(
        "PATCH", f"/api/worlds/{WORLD_ID}{tail}",
        body=body or {}, worlds_root=str(root))


def test_mutation_registry_is_unique_governed_and_matches_examples():
    keys = [(route.method, route.pattern) for route in WORLD_MUTATION_ROUTES]
    # 10 before World-map hotspots gained their PATCH, 11 before a world's
    # Lexicon could change a root (PATCH lexicon); 13 once Living History's
    # pins could be set (PATCH history/pins).
    assert len(keys) == len(set(keys))
    assert ('PATCH', '/api/worlds/{world_id}/roll-tables') in keys
    inventory = {
        (row["method"], row["pattern"]) for row in route_inventory()
    }
    assert set(keys) <= inventory
    for route in WORLD_MUTATION_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID)
        assert route.expression.fullmatch(path), route.pattern


def test_mutation_dispatch_validates_method_and_immediate_world_child(tmp_path):
    assert dispatch_world_mutation_route(
        "POST", f"/api/worlds/{WORLD_ID}", body={},
        worlds_root=str(tmp_path)) is None
    assert dispatch_world_mutation_route(
        "PATCH", "/api/not-a-world", body={},
        worlds_root=str(tmp_path)) is None
    missing = _dispatch(tmp_path)
    assert missing.status == 404 and missing.body == error_body(Text("World not found"))
    traversal = dispatch_world_mutation_route(
        "PATCH", "/api/worlds/../names", body={},
        worlds_root=str(tmp_path))
    assert traversal.status == 400
    assert traversal.body == {"error": "Invalid world"}


def test_chronicle_projects_and_campaigns_delegate_with_stable_errors(tmp_path):
    world = _world(tmp_path)
    with patch(
            "world.historical_maps.update_historical_map",
            return_value={"active_era_id": "era_1"}) as update:
        response = _dispatch(tmp_path, "historical-map", {"action": "select"})
    update.assert_called_once_with(str(world), {"action": "select"})
    assert response.body == {"active_era_id": "era_1"}

    with patch(
            "world.regional_projects.update_regional_projects",
            side_effect=KeyError("Project not found")):
        response = _dispatch(tmp_path, "regional-projects", {"action": "remove"})
    assert response.status == 404
    assert response.body == {"error": "Project not found"}

    with (
        patch("world.campaign.update_campaigns",
              return_value={"active_id": "campaign_1"}) as update,
        patch("world.manager.invalidate_search_index") as invalidate,
    ):
        response = _dispatch(tmp_path, "campaigns", {"action": "select"})
    update.assert_called_once_with(str(world), {"action": "select"})
    # The cache beside the world that changed, not the module default.
    invalidate.assert_called_once_with(str(tmp_path))
    assert response.body == {"active_id": "campaign_1"}


def test_name_mutations_validate_batches_and_required_selection(tmp_path):
    _world(tmp_path)
    invalid_batch = _dispatch(
        tmp_path, "names/batch", {"selections": "not-a-list"})
    assert invalid_batch.status == 400
    assert invalid_batch.body == {
        "error": "Batch selections must be a list of at most 120 names",
    }
    too_many = _dispatch(
        tmp_path, "names/batch", {"selections": [{}] * 121})
    assert too_many.status == 400

    missing = _dispatch(tmp_path, "names", {"entity_id": "realm:one"})
    assert missing.status == 400
    assert missing.body == {
        "error": "entity_id and selected name are required",
    }


def test_batch_names_persist_canon_revision_and_search_invalidation(tmp_path):
    world = _world(tmp_path)
    selection = {"entity_id": "realms:r1", "selected": "New Realm"}
    with (
        patch("world.naming.choose_names",
              return_value={"applied": [selection]}) as choose,
        patch("world.lore_override.get_lore_overrides", return_value={}),
        patch("world.lore_override.save_lore_overrides") as save,
        patch("world.lore_override.reapply_to_world",
              return_value={"realms": [{"id": "r1"}]}) as reapply,
        patch("studio_routes.world_mutations.record_revision") as revision,
        patch("world.manager.invalidate_search_index") as invalidate,
    ):
        response = _dispatch(
            tmp_path, "names/batch", {"selections": [selection],
                "revision": names_revision(str(world))})
    choose.assert_called_once_with(str(world), [selection], locked=True)
    assert save.call_args.args[1]["renames"]["realms"]["r1"] == "New Realm"
    reapply.assert_called_once_with(str(world), incomplete=[])
    revision.assert_called_once()
    # The cache beside the world that changed, not the module default.
    invalidate.assert_called_once_with(str(tmp_path))
    assert response.body["applied"] == [selection]


def test_lore_and_metadata_mutations_preserve_side_effects(tmp_path):
    from world.lore_override import lore_overrides_revision
    world = _world(tmp_path)
    overrides = {"renames": {"realms": {"r1": "New Realm"}}}
    read = lore_overrides_revision(str(world))
    with (
        patch("world.lore_override.save_lore_overrides") as save,
        patch("world.lore_override.reapply_to_world",
              return_value={"realms": []}) as reapply,
        patch("studio_routes.world_mutations.record_revision") as revision,
        patch("world.manager.invalidate_search_index") as invalidate,
    ):
        response = _dispatch(
            tmp_path, "lore_overrides", {"overrides": overrides, "revision": read})
    save.assert_called_once_with(str(world), overrides)
    reapply.assert_called_once_with(str(world), incomplete=[])
    revision.assert_called_once()
    # The cache beside the world that changed, not the module default.
    invalidate.assert_called_once_with(str(tmp_path))
    # The document as saved (the save itself is mocked here, so nothing
    # was), with the revision the next save names.
    # Only the lore sections the save changed travel back, not the whole lore.
    assert response.body["lore_changes"] == {"set": {"realms": []}, "removed": []}
    assert response.body["revision"] == read
    assert set(response.body) == {"overrides", "revision", "lore_changes"}

    with patch(
            "world.manager.update_world",
            return_value={"id": WORLD_ID, "name": "Renamed"}) as update:
        response = _dispatch(tmp_path, body={"name": "Renamed"})
    update.assert_called_once_with(WORLD_ID, {"name": "Renamed"})
    assert response.body["name"] == "Renamed"
