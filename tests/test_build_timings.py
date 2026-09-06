"""A finished build says where its time went, and the sidecars stay lean."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from studio_routes.world_read import dispatch_world_read_route
from tests.professionalization_world import build_professionalization_world
from world import storage
from world.build_history import step_durations
from world.manifest import atomic_write_json, read_json
from world.progress import Progress, build_reporters

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

PIPELINE = (("one", "First", 1.0), ("two", "Second", 2.0), ("three", "Third", 1.0))


def test_progress_measures_each_phase_it_enters():
    progress = Progress(PIPELINE)
    now = {"t": 0.0}
    progress._clock = lambda: now["t"]
    progress.enter("one")
    now["t"] = 5.0
    progress.enter("two")
    progress.enter("unknown")            # ignored, never opens a phase
    now["t"] = 12.5
    progress.enter("three")
    now["t"] = 15.0
    assert progress.timings()[-1] == {"key": "three", "label": "Third", "seconds": 2.5}
    now["t"] = 20.0
    progress.finish()
    rows = progress.timings()
    assert [(row["key"], row["seconds"]) for row in rows] == [
        ("one", 5.0), ("two", 7.5), ("three", 7.5)]
    assert rows[0]["label"] == "First"


def test_step_durations_run_from_each_announcement_to_the_next():
    log = [{"label": "tectonics", "at": 0.0}, {"label": "climate", "at": 12.0},
           {"label": "maps", "at": 40.5}, {"label": "bad", "at": None}]
    rows = step_durations(log, 60.0)
    assert rows == [{"label": "tectonics", "seconds": 12.0},
                    {"label": "climate", "seconds": 28.5},
                    {"label": "maps", "seconds": 19.5}]
    assert step_durations([], 5.0) == []


def test_build_reporters_keep_log_details_out_of_step_timings(monkeypatch, capsys):
    import world.progress as module

    now = [100.0]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    progress = Progress(PIPELINE)
    progress._clock = lambda: now[0]
    messages = []
    step, timings = build_reporters(progress, 100.0, messages.append)
    step("first", phase="one")
    now[0] = 102.0
    step("  detail")
    step("[diagnostic]")
    now[0] = 105.0
    step("second", phase="two")
    now[0] = 109.0
    # Resimulation logs its first step before resolving this configuration.
    report = timings(48, 24)
    assert report["schema_version"] == 1
    assert report["grid"] == {"width": 48, "height": 24}
    assert report["total_seconds"] == 9.0
    assert report["steps"] == [
        {"label": "first", "seconds": 5.0},
        {"label": "second", "seconds": 4.0},
    ]
    assert [row["seconds"] for row in report["phases"]] == [5.0, 4.0]
    assert messages == ["[   0.0s] first", "[   2.0s]   detail",
                        "[   2.0s] [diagnostic]", "[   5.0s] second"]
    assert capsys.readouterr().out.splitlines() == messages


def test_build_reporters_stop_before_logging_a_cancelled_phase(capsys):
    import pytest
    from world.jobs import GenerationCancelled

    def cancel():
        raise GenerationCancelled()

    step, _timings = build_reporters(Progress(PIPELINE, cancel_check=cancel), 0)
    with pytest.raises(GenerationCancelled):
        step("first", phase="one")
    assert capsys.readouterr().out == ""


def test_generation_records_timings_beside_the_summary():
    source = (ROOT / "generate.py").read_text(encoding="utf-8")
    assert 'stats["build_timings"] = build_timings(cfg.width, cfg.height)' in source
    assert source.index('stats["build_timings"] = build_timings(cfg.width, cfg.height)') < source.index(
        'atomic_write_json(f"{o}/world_summary.json", stats)')
    assert "phases=" in source[source.index("record_build("):]
    resim = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    assert 'stats["build_timings"] = build_timings(cfg.width, cfg.height)' in resim


def test_the_build_record_carries_timings_and_the_dashboard_draws_them(tmp_path):
    world = build_professionalization_world(tmp_path)
    summary = read_json(str(world / "world_summary.json"), {})
    summary["build_timings"] = {
        "schema_version": 1, "total_seconds": 90.0,
        "grid": {"width": 40, "height": 20},
        "phases": [{"key": "climate", "label": "Climate", "seconds": 60.0},
                   {"key": "maps", "label": "Maps", "seconds": 30.0}],
        "steps": [],
    }
    atomic_write_json(str(world / "world_summary.json"), summary)
    from studio_routes.library import dispatch_library_route
    response = dispatch_library_route(
        "GET", "/api/worlds/world_professionalization/build-record",
        query={}, worlds_root=str(tmp_path), context={
            "reconcile": lambda *_args: None})
    assert response.status == 200
    assert response.body["build"]["total_seconds"] == 90.0
    assert response.body["build"]["phases"][0]["key"] == "climate"
    dashboard = (WEB / "world-dashboard.js").read_text(encoding="utf-8")
    assert "function renderBuildTimings" in dashboard
    assert "Built in" in dashboard and "was not recorded" in dashboard


def test_compact_json_keeps_the_data_and_drops_the_whitespace(tmp_path):
    payload = {"rows": [{"id": index, "value": index / 7} for index in range(200)],
               "name": "Über"}
    pretty = tmp_path / "pretty.json"
    compact = tmp_path / "compact.json"
    atomic_write_json(str(pretty), payload)
    atomic_write_json(str(compact), payload, compact=True)
    assert json.loads(pretty.read_text(encoding="utf-8")) == payload
    assert json.loads(compact.read_text(encoding="utf-8")) == payload
    assert compact.stat().st_size < pretty.stat().st_size * 0.7
    for relative, marker in (("world/deferred_atlas.py", "compact=True"),
                             ("world/hydrology_export.py", "compact=True"),
                             ("world/export.py", 'separators=(",", ":")')):
        assert marker in (ROOT / relative).read_text(encoding="utf-8"), relative


def test_previews_are_rebuildable_cache_and_never_touch_the_plate(tmp_path):
    assert storage.classify_path("previews/plates/00-world.jpg") == "derived_cache"
    assert storage.classify_path("plates/00-world.png") == "atlas_plates"
    world = build_professionalization_world(tmp_path)
    plate = world / "plates" / "00-world.png"
    before = plate.read_bytes()
    response = dispatch_world_read_route(
        "/api/worlds/world_professionalization/plate-preview/plates/00-world.png",
        query={}, worlds_root=str(tmp_path))
    assert response.status == 200
    preview = world / "previews" / "plates" / "00-world.jpg"
    assert preview.is_file()
    with Image.open(preview) as image:
        assert image.format == "JPEG" and image.width <= 360
    assert plate.read_bytes() == before
    again = dispatch_world_read_route(
        "/api/worlds/world_professionalization/plate-preview/plates/00-world.png",
        query={}, worlds_root=str(tmp_path))
    assert again.status == 200
    figure = dispatch_world_read_route(
        "/api/worlds/world_professionalization/plate-preview/plates/00-world.png",
        query={"w": ["720"]}, worlds_root=str(tmp_path))
    assert figure.status == 200
    assert (world / "previews" / "plates" / "00-world-720.jpg").is_file()
    odd = dispatch_world_read_route(
        "/api/worlds/world_professionalization/plate-preview/plates/00-world.png",
        query={"w": ["999"]}, worlds_root=str(tmp_path))
    assert odd.status == 400
    for bad in ("plates/../world_data.npz", "styles/style_ink.png", "plates/missing.png"):
        response = dispatch_world_read_route(
            f"/api/worlds/world_professionalization/plate-preview/{bad}",
            query={}, worlds_root=str(tmp_path))
        assert response.status in (400, 404), bad
    listing = dispatch_world_read_route(
        "/api/worlds/world_professionalization/plates", query={},
        worlds_root=str(tmp_path))
    assert all(row["preview_url"].startswith(
        "/api/worlds/world_professionalization/plate-preview/")
        for row in listing.body["plates"])
    browser = (WEB / "atlas-browser.js").read_text(encoding="utf-8")
    assert "selected.preview_url || selected.url" in browser
    assert 'loading="lazy"' in browser
