"""Typed contracts for read-only application and tool-catalog routes."""

from __future__ import annotations

from pathlib import Path

from studio_routes import read
from studio_routes.parsers import JsonResponse


ROOT = Path(__file__).resolve().parents[1]


def test_health_and_browser_identity_are_minimal_and_versioned():
    assert read.get_health() == JsonResponse({
        "status": "ok", "app": "Atlas Studio",
    })
    assert read.get_app_info() == JsonResponse({
        "name": read.APP_DISPLAY_NAME,
        "version": read.APP_VERSION,
        "mode": "browser",
    })


def test_app_state_copies_jobs_and_only_running_work_blocks_close():
    job = {
        "world_id": "world_one",
        "status": "running",
        "progress": 12,
        "current_step": "Climate",
        "cancellable": True,
    }
    busy = read.get_app_state([job])
    idle = read.get_app_state([])

    assert busy == JsonResponse({
        "active_jobs": [job], "safe_to_close": False,
    })
    assert busy.body["active_jobs"][0] is not job
    assert idle == JsonResponse({
        "active_jobs": [], "safe_to_close": True,
    })


def test_generation_activity_preserves_the_redacted_snapshot_contract():
    snapshot = {
        "running": [{"world_id": "world_one"}],
        "finished": [],
        "busy": True,
        "note": "One full simulation at a time.",
    }
    response = read.get_generation_activity(snapshot)
    assert response == JsonResponse(snapshot)
    assert response.body is not snapshot


def test_build_history_delegates_without_changing_its_envelope(monkeypatch):
    history = {
        "schema_version": 4,
        "count": 1,
        "builds": [{"seconds": 12.5}],
        "note": "Local timings.",
    }
    monkeypatch.setattr(read, "build_history_summary", lambda: history)
    assert read.get_build_history() == JsonResponse(history)


def test_every_tool_catalog_delegates_without_filtering_options(monkeypatch):
    calls = []

    def catalog(name):
        return lambda: calls.append(name) or {
            "tool": name, "options": ["one", "two"],
        }

    monkeypatch.setattr(read, "render_catalog", catalog("render"))
    monkeypatch.setattr(read, "report_catalog", catalog("report"))
    monkeypatch.setattr(read, "director_catalog", catalog("director"))
    monkeypatch.setattr(read, "erosion_catalog", catalog("erosion"))

    assert read.get_render_studio_catalog().body["options"] == ["one", "two"]
    assert read.get_tester_report_catalog().body["options"] == ["one", "two"]
    assert read.get_tectonic_director_catalog().body["options"] == ["one", "two"]
    assert read.get_erosion_lab_catalog().body["options"] == ["one", "two"]
    assert calls == ["render", "report", "director", "erosion"]


def test_compatibility_dispatchers_only_delegate_and_serialize_read_routes():
    source = (ROOT / "studio.py").read_text(encoding="utf-8")
    routes = (
        ('if path == "/api/health"', "get_health()"),
        ('elif path == "/api/app-state"',
         "get_app_state(active_jobs_snapshot())"),
        ('elif path == "/api/app-info"', "get_app_info()"),
        ('elif path == "/api/render-studio"',
         "get_render_studio_catalog()"),
        ('elif path == "/api/tester-report"',
         "get_tester_report_catalog()"),
        ('elif path == "/api/tectonic-director"',
         "get_tectonic_director_catalog()"),
        ('elif path == "/api/erosion-lab"', "get_erosion_lab_catalog()"),
        ('elif path == "/api/generate/active"',
         "get_generation_activity(generation_jobs_snapshot())"),
        ('elif path == "/api/build-history"', "get_build_history()"),
    )
    for marker, call in routes:
        start = source.index(marker)
        next_route = source.index("elif path ==", start + len(marker))
        route = source[start:next_route]
        assert call in route
        assert route.count("response.body, response.status") == 1
        for removed_inline_service in (
            "from desktop.version import",
            "from world.render_studio import",
            "from world.tester_report import",
            "from world.tectonic_director import",
            "from world.erosion_lab import",
            "from world.build_history import summary",
        ):
            assert removed_inline_service not in route
