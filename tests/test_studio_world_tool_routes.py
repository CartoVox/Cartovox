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
    # 9 before the oblique view was served back, 10 before the layered .psd.
    assert len(patterns) == len(set(patterns)) == 11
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


def test_the_layered_photoshop_route_writes_a_one_off_file(tmp_path):
    from world.render_psd import PsdWriteError
    world = _world(tmp_path)
    bundle = world / "renders" / "publication"
    bundle.mkdir(parents=True)

    def write(source, target):
        Path(target).write_bytes(b"8BPS")
        return {"version": 1, "layers": 2, "bytes": 4}

    with (
        patch("world.render_studio.resolve_render", return_value=str(bundle)),
        patch("world.render_psd.bundle_psd", side_effect=write) as written,
    ):
        response = _dispatch(tmp_path, "render-studio/psd", {"name": ["publication"]})
    assert written.call_args.args[0] == str(bundle)
    assert isinstance(response, FileResponse)
    assert response.remove_after and response.path.endswith(".psd")
    assert response.download_name == f"{WORLD_ID}_publication.psd"
    assert response.content_type == "image/vnd.adobe.photoshop"
    Path(response.path).unlink()

    refusal = Text("This render is drawn in tiles, so it has no whole layers to put in a "
                   "Photoshop file. Render at 8K or smaller for a layered .psd.")
    with (
        patch("world.render_studio.resolve_render", return_value=str(bundle)),
        patch("world.render_psd.bundle_psd", side_effect=PsdWriteError(refusal)),
    ):
        response = _dispatch(tmp_path, "render-studio/psd", {"name": ["publication"]})
    assert response.status == 409 and response.body == error_body(PsdWriteError(refusal))
    # The one-off file is gone when the write is refused.
    assert not list((world / "renders").glob(".layers-*"))


def test_render_previews_remain_readable_during_a_project_write(tmp_path, monkeypatch):
    from threading import Event, Thread

    import studio
    from studio_routes import world_actions
    from world import document_lock, folder_access, render_studio

    world = _world(tmp_path)
    held, release = Event(), Event()
    lock = document_lock.document_lock

    def save_project():
        with lock(world):
            held.set()
            release.wait(10)

    plan = {"resolution": {"width": 256, "height": 256}, "layers": []}
    monkeypatch.setattr(world_actions, "render_studio_plan", lambda *_: (plan, None))
    temporary_outputs = []

    def preview(world_dir, out, **_options):
        assert world_dir == str(world)
        temporary_outputs.append(Path(out))
        temporary_outputs[-1].write_bytes(b"preview PNG")

    monkeypatch.setattr(render_studio, "preview", preview)
    monkeypatch.setattr(render_studio, "preview_layers", lambda *_a, **_k: ({"layers": []}, []))
    monkeypatch.setattr(studio, "worlds_dir", lambda: str(tmp_path))
    handler = studio.StudioHandler.__new__(studio.StudioHandler)
    handler.command = "POST"
    handler._authorize_mutation = lambda: True
    handler._content_length = lambda: 2
    handler._read_json_body = lambda _limit: ({"resolution": 256}, True)
    responses = []

    def send_bytes(data, content_type, *, cache_control):
        assert folder_access._READERS.get(folder_access._key(world)) == 1
        assert cache_control == "no-store"
        responses.append(content_type)

    handler._send_bytes = send_bytes
    handler._send_json = lambda body, status: responses.append((status, body["reason"]))
    writer = Thread(target=save_project)
    writer.start()
    try:
        assert held.wait(3)
        monkeypatch.setattr(document_lock, "document_lock", lambda path, **_wait: lock(path, timeout=0))
        for action in ("preview", "preview-layers", "render"):
            handler.path = f"/api/worlds/{WORLD_ID}/render-studio/{action}"
            handler.do_POST()
        assert writer.is_alive()
        assert responses == [
            "image/png", "application/octet-stream", (409, "project_sync_conflict"),
        ]
        assert len(temporary_outputs) == 1 and not temporary_outputs[0].exists()
        assert not folder_access._READERS.get(folder_access._key(world))
    finally:
        release.set()
        writer.join(5)
    assert not writer.is_alive()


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
