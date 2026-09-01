"""Phase 5.2 parameterized saved-world read route extraction."""

from __future__ import annotations

from pathlib import Path

from professionalization_world import build_professionalization_world
from studio_routes.registry import route_inventory
from studio_routes.world_read import (
    WORLD_READ_ROUTES, dispatch_world_read_route,
)


WORLD_ID = "world_professionalization"


def _dispatch(root: Path, suffix: str, query=None):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/{suffix}",
        query=query or {}, worlds_root=str(root))


def test_parameterized_world_registry_is_unique_and_governed():
    patterns = [route.pattern for route in WORLD_READ_ROUTES]
    assert len(patterns) == len(set(patterns)) == 19
    inventory = {
        row["pattern"] for row in route_inventory() if row["method"] == "GET"
    }
    assert set(patterns) <= inventory
    assert {
        "/api/worlds/{world_id}/maps",
        "/api/worlds/{world_id}/cell",
        "/api/worlds/{world_id}/campaigns",
        "/api/worlds/{world_id}/physiography/{path}",
    } <= set(patterns)


def test_parameterized_dispatch_validates_one_immediate_world_child(tmp_path):
    assert dispatch_world_read_route(
        "/api/not-a-world-route", query={}, worlds_root=str(tmp_path)) is None
    missing = dispatch_world_read_route(
        "/api/worlds/missing/maps", query={}, worlds_root=str(tmp_path))
    assert missing.status == 404 and missing.body == {"error": "World not found"}
    traversal = dispatch_world_read_route(
        "/api/worlds/../maps", query={}, worlds_root=str(tmp_path))
    assert traversal.status == 400
    assert traversal.body == {"error": "Invalid world"}


def test_fixture_exercises_saved_reports_maps_and_cell_inspection(tmp_path):
    world = build_professionalization_world(tmp_path)
    assert world.name == WORLD_ID

    assert _dispatch(tmp_path, "domestication").body["schema_version"] == 1
    assert _dispatch(tmp_path, "aquifers").body["aquifers"][0]["name"] == (
        "Meridian Basin Aquifer")
    physiography = _dispatch(tmp_path, "physiography")
    assert physiography.body["regions"][0]["name"] == "Western Lowlands"
    detail = _dispatch(tmp_path, "physiography/land_0")
    assert detail.status == 200
    assert detail.body_etag is True
    assert detail.cache_control == "private, no-cache, must-revalidate"

    maps = _dispatch(tmp_path, "maps")
    assert maps.status == 200
    assert any(view["id"] == "relief" for view in maps.body["views"])
    cell = _dispatch(tmp_path, "cell", {"lat": ["-3.75"], "lon": ["-116.25"]})
    assert cell.status == 200
    assert cell.body["coordinates"]["cell_center_latitude"] == -3.75


def test_every_registered_world_read_route_matches_the_fixture(tmp_path):
    build_professionalization_world(tmp_path)
    query = {
        "lat": ["-3.75"], "lon": ["-116.25"], "day": ["42.5"],
        "campaign_id": ["campaign_fixture"], "before": ["missing"],
    }
    for route in WORLD_READ_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID).replace(
            "{path}", "land_0")
        response = dispatch_world_read_route(
            path, query=query, worlds_root=str(tmp_path))
        assert response is not None, route.pattern
        assert response.status in {200, 404}, route.pattern


def test_fixture_exercises_authoring_and_explanation_reads(tmp_path):
    build_professionalization_world(tmp_path)

    campaigns = _dispatch(tmp_path, "campaigns")
    assert campaigns.body["active_id"] == "campaign_fixture"
    chronicle = _dispatch(tmp_path, "historical-map")
    assert chronicle.body["active_era_id"] == "era_fixture"
    projects = _dispatch(tmp_path, "regional-projects")
    assert projects.body["projects"] == []
    lore = _dispatch(tmp_path, "lore-map")
    assert lore.status == 200 and lore.body["features"]
    names = _dispatch(tmp_path, "names")
    assert names.body["registry"]["records"]
    edits = _dispatch(tmp_path, "edits")
    assert edits.body["world_id"] == WORLD_ID
    assert edits.body["operations"] == []

    calendar = _dispatch(tmp_path, "calendar", {"day": ["42.5"]})
    assert calendar.status == 200 and "date" in calendar.body
    climate = _dispatch(
        tmp_path, "climate-why", {"lat": ["-3.75"], "lon": ["-116.25"]})
    assert climate.status == 200 and climate.body["method"]


def test_extracted_routes_keep_actionable_error_shapes(tmp_path):
    build_professionalization_world(tmp_path)
    bad_day = _dispatch(tmp_path, "calendar", {"day": ["tomorrow"]})
    assert bad_day.status == 400
    assert bad_day.body == {"error": "day must be a number"}
