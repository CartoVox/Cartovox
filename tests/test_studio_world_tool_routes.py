"""Phase 5.2 Render Studio and tester-report GET route extraction."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from studio_routes.parsers import FileResponse
from studio_routes.registry import route_inventory
from world.ui_text import Text, error_body
from studio_routes.world_tools import (
    WORLD_TOOL_ROUTES, dispatch_world_tool_route,
)


WORLD_ID = "world_tools"


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    return world


def _dispatch(root: Path, suffix: str, query=None, context=None):
    return dispatch_world_tool_route(
        f"/api/worlds/{WORLD_ID}/{suffix}", query=query or {},
        worlds_root=str(root), context=context or {})


def test_world_tool_registry_is_unique_governed_and_matches_examples():
    patterns = [route.pattern for route in WORLD_TOOL_ROUTES]
    # 9 before the oblique view was served back.
    assert len(patterns) == len(set(patterns)) == 10
    inventory = {
        row["pattern"] for row in route_inventory() if row["method"] == "GET"
    }
    assert set(patterns) <= inventory
    for route in WORLD_TOOL_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID).replace(
            "{path}", "unknown")
        assert route.expression.fullmatch(path), route.pattern


def test_tool_dispatch_validates_world_and_preserves_job_context(tmp_path):
    assert dispatch_world_tool_route(
        "/api/not-a-tool", query={}, worlds_root=str(tmp_path)) is None
    missing = _dispatch(tmp_path, "render-studio/renders")
    assert missing.status == 404 and missing.body == error_body(Text("World not found"))
    _world(tmp_path)
    response = _dispatch(
        tmp_path, "render-studio/job",
        context={"render_job": lambda world_id: {
            "status": "running", "world_id": world_id,
        }})
    assert response.body == {"status": "running", "world_id": WORLD_ID}
    unknown = _dispatch(tmp_path, "render-studio/unknown")
    assert unknown.status == 404
    assert unknown.body == error_body(Text("Unknown API endpoint"))


def test_render_routes_list_view_and_archive_saved_outputs(tmp_path):
    world = _world(tmp_path)
    bundle = world / "renders" / "publication"
    bundle.mkdir(parents=True)
    composite = bundle / "composite.png"
    with patch(
            "world.render_studio.list_renders",
            return_value=[{"name": "publication"}]) as listing:
        response = _dispatch(tmp_path, "render-studio/renders")
    listing.assert_called_once_with(str(world))
    assert response.body == {"renders": [{"name": "publication"}]}

    with (
        patch("world.render_studio.resolve_render",
              return_value=str(bundle)) as resolve,
        patch("world.render_studio.ensure_composite",
              return_value=str(composite)) as ensure,
    ):
        response = _dispatch(
            tmp_path, "render-studio/view", {"name": ["publication"]})
    resolve.assert_called_once_with(str(world), "publication")
    ensure.assert_called_once_with(str(bundle))
    assert isinstance(response, FileResponse)
    assert response.path == str(composite)
    assert response.content_type == "image/png"
    assert response.cache_control == "private, no-cache, must-revalidate"

    with (
        patch("world.render_studio.resolve_render",
              return_value=str(bundle)),
        patch("world.render_studio.archive") as archive,
    ):
        response = _dispatch(
            tmp_path, "render-studio/download", {"name": ["publication"]})
    archive.assert_called_once_with(str(bundle), str(bundle) + ".zip")
    assert response.download_name == f"{WORLD_ID}_publication.zip"


def test_render_routes_keep_actionable_error_statuses(tmp_path):
    _world(tmp_path)
    with patch(
            "world.render_studio.resolve_render",
            side_effect=ValueError("Invalid render name")):
        invalid = _dispatch(
            tmp_path, "render-studio/download", {"name": ["../escape"]})
    assert invalid.status == 400
    assert invalid.body == {"error": "Invalid render name"}

    with patch(
            "world.render_studio.resolve_render",
            side_effect=FileNotFoundError("No such render")):
        missing = _dispatch(
            tmp_path, "render-studio/view", {"name": ["missing"]})
    assert missing.status == 404
    assert missing.body == {"error": "No such render"}


def test_tester_report_routes_list_and_archive_saved_reports(tmp_path):
    world = _world(tmp_path)
    report = world / "tester-reports" / "report-1"
    report.mkdir(parents=True)
    with patch(
            "world.tester_report.list_reports",
            return_value=[{"name": "report-1"}]) as listing:
        response = _dispatch(tmp_path, "tester-report/reports")
    listing.assert_called_once_with(str(world))
    assert response.body == {"reports": [{"name": "report-1"}]}

    with (
        patch("world.tester_report.resolve_report",
              return_value=str(report)) as resolve,
        patch("world.tester_report.archive") as archive,
    ):
        response = _dispatch(
            tmp_path, "tester-report/download", {"name": ["report-1"]})
    resolve.assert_called_once_with(str(world), "report-1")
    archive.assert_called_once_with(str(report), str(report) + ".zip")
    assert isinstance(response, FileResponse)
    assert response.download_name == "report-1.zip"
