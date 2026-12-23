"""A Quick world can become a true full-simulation derivative.

This is deliberately separate from density rendering: it evaluates the saved
recipe on a finer grid, writes into a new project, and says that downstream
geography and canon may move.
"""

from __future__ import annotations

import re

import dataclasses
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import studio

from world import world_update_job_runners
from world.config import CONFIG
from world.manifest import ensure_manifest, load_manifest, update_manifest
from world.resolution_upgrade import (prepare_resolution_upgrade,
                                      resolution_upgrade_plan)


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
WORLD_DASHBOARD = (ROOT / "web" / "world-dashboard.js").read_text(
    encoding="utf-8")
GENERATION_RUNNER = (ROOT / "web" / "generation-runner.js").read_text(
    encoding="utf-8")
SERVER = (ROOT / "studio_routes" / "jobs.py").read_text(encoding="utf-8")
RUNNERS = (ROOT / "world" / "world_update_job_runners.py").read_text(encoding="utf-8")


def _quick_world(directory: Path, *, width: int = 720, height: int = 360):
    directory.mkdir()
    cfg = dataclasses.replace(
        CONFIG, seed=7319, width=width, height=height,
        moisture_iterations=140 if width < 1440 else 260,
        current_iterations=500 if width < 1440 else 900,
        out_dir=str(directory))
    (directory / "world_config.json").write_text(json.dumps(
        {field.name: getattr(cfg, field.name)
         for field in dataclasses.fields(cfg)}), encoding="utf-8")
    ensure_manifest(
        str(directory), world_id=directory.name, seed=cfg.seed,
        preset="balanced", name="The Quick One", resolved_config=cfg)
    return cfg


def test_quick_plan_adds_real_simulation_cells_and_states_continuity_limit(
        tmp_path):
    source = tmp_path / "world_quick"
    _quick_world(source)

    plan = resolution_upgrade_plan(str(source))

    assert plan["source"]["width"] == 720
    assert plan["target"]["width"] == 1440
    assert plan["target"]["height"] == 720
    assert plan["target"]["moisture_iterations"] == 260
    assert "coastlines" in plan["notice"]
    assert "names" in plan["notice"]


def test_a_full_world_is_not_offered_a_noop_upgrade(tmp_path):
    source = tmp_path / "world_full"
    _quick_world(source, width=1440, height=720)

    with pytest.raises(ValueError, match="already uses the full simulation"):
        resolution_upgrade_plan(str(source))


def test_a_sketch_can_climb_one_rung_without_paying_for_full(tmp_path):
    """The ladder is the point: Sketch to Quick is a 4x step, not a 16x one."""
    source = tmp_path / "world_sketch"
    _quick_world(source, width=360, height=180)

    to_quick = resolution_upgrade_plan(str(source), "quick")
    assert to_quick["source"]["width"] == 360
    assert to_quick["target"]["width"] == 720
    assert to_quick["target_tier"] == "quick"

    to_full = resolution_upgrade_plan(str(source), "full")
    assert to_full["target"]["width"] == 1440
    assert to_full["target_tier"] == "full"


def test_a_quick_world_is_not_offered_a_sideways_rebuild(tmp_path):
    source = tmp_path / "world_quick"
    _quick_world(source)

    with pytest.raises(ValueError, match="already uses the quick simulation"):
        resolution_upgrade_plan(str(source), "quick")


def test_an_unknown_target_tier_is_refused_rather_than_guessed(tmp_path):
    source = tmp_path / "world_quick"
    _quick_world(source)

    with pytest.raises(ValueError, match="Unknown simulation tier"):
        resolution_upgrade_plan(str(source), "publication")


def test_preparation_creates_a_separate_project_and_copies_author_state(
        tmp_path):
    source = tmp_path / "world_quick"
    _quick_world(source)
    update_manifest(str(source), {"creation_name_key": "a1b2c3d4e5f6a1b2c3d4e5f6"})
    (source / "lore_overrides.json").write_text(
        json.dumps({"renames": {"realms": {"realm:1": "Home"}}}),
        encoding="utf-8")
    (source / "nation_brief.json").write_text(
        json.dumps({"realms": [{"name": "Home"}]}), encoding="utf-8")
    target = tmp_path / "world_full_copy"

    cfg, prepared = prepare_resolution_upgrade(
        str(source), str(target), "world_full_copy")

    assert source.exists()
    assert cfg.width == 1440 and cfg.height == 720
    assert cfg.out_dir == str(target)
    assert (target / "lore_overrides.json").is_file()
    assert (target / "nation_brief.json").is_file()
    manifest = load_manifest(str(target))
    assert manifest["id"] == "world_full_copy"
    assert manifest["project_status"] == "generating"
    assert manifest["name"] == "The Quick One - Full simulation"
    assert manifest["creation_name_key"] == "a1b2c3d4e5f6a1b2c3d4e5f6"
    assert prepared["source"]["width"] == 720
    assert prepared["target"]["width"] == 1440


def test_the_finer_world_takes_the_book_and_the_city_plans_with_it(tmp_path):
    """Upgraded, a world opened with no chapters, no city plans, no map
    documents and none of the regions the author had drawn."""
    source, target = tmp_path / "world_quick", tmp_path / "world_full_copy"
    _quick_world(source)
    kept = ("codex/novels/tide/chapter-one.md", "cities/t4/city.json", "map_documents/map-composition.json",
            "regions/mine/region.json", "regions/mine/drawing.npz")
    left = ("codex/_generated/page.md", "previews/one.png", "history_states/a.json", "sculpt_levels.json",
            "regions/mine/built.npz")
    for relative in (*kept, *left):
        (source / relative).parent.mkdir(parents=True, exist_ok=True)
        (source / relative).write_text(relative, encoding="utf-8")
    prepare_resolution_upgrade(str(source), str(target), "world_full_copy")
    for relative in kept:
        assert (target / relative).read_text(encoding="utf-8") == relative
    assert not [relative for relative in left if (target / relative).exists()]


@pytest.mark.parametrize('feature', ['lake', 'river', 'brief'])
def test_preserved_terrain_is_refused_before_the_upgrade_starts(tmp_path, feature):
    """Kept basins, valleys and areas hold heights saved on this grid; a
    finer rebuild cannot read them, so the plan refuses rather than letting
    the rebuild stop part-way (and switched-off edits do not count)."""
    import numpy as np
    from world.terrain_footprint import encode_mask
    source = tmp_path / "world_quick"
    _quick_world(source)
    basin = np.zeros((360, 720), dtype=bool); basin[100:104, 200:205] = True
    keep = {"id": "keep_1", "domain": "hydrology", "action": "keep", "mode": "protect",
            "protection_scope": "terrain", "lat": 30.0, "lon": -70.0, "radius_km": 50.0,
            "source_feature_id": f"{feature}:1", "feature_type": feature, "source_radius_km": CONFIG.radius_km,
            "footprint": encode_mask(basin)}
    overrides = ({"region_briefs": [{"id": "r1", "text": "Keep this coastline exactly as it is.",
                                     "lat": 10.0, "lon": 20.0, "radius_km": 200.0}]}
                 if feature == 'brief' else {"elevation_nudges": [keep]})
    (source / "overrides.json").write_text(json.dumps(overrides), encoding="utf-8")
    with pytest.raises(ValueError, match="keeps the saved heights of 1 area"):
        resolution_upgrade_plan(str(source))
    with pytest.raises(ValueError, match="Switch those edits off"):
        prepare_resolution_upgrade(str(source), str(tmp_path / "copy"), "copy")
    assert not (tmp_path / "copy").exists()
    if feature != 'brief':
        (source / "overrides.json").write_text(json.dumps({"elevation_nudges": [{**keep, "enabled": False}]}),
                                               encoding="utf-8")
        assert resolution_upgrade_plan(str(source))["target"]["width"] == 1440


def test_dashboard_distinguishes_drawing_quality_from_simulation_upgrade():
    dashboard = WORLD_DASHBOARD[
        WORLD_DASHBOARD.index("function render(world"):
        WORLD_DASHBOARD.index("function prepareGenerationModal")]
    assert 'data-ui-action="upgrade-simulation-resolution"' in dashboard
    assert "Rebuild at full simulation resolution" in dashboard
    assert "same seed and saved recipe" in dashboard
    assert "Broad geography should remain familiar" in dashboard
    assert "This project stays untouched" in dashboard
    assert "The simulation remains" in dashboard

    poller = GENERATION_RUNNER[
        GENERATION_RUNNER.index("function poll"):
        GENERATION_RUNNER.index("function init")]
    assert "const resolutionUpgrade = data.outputs?.resolution_upgrade" in poller
    assert poller.index("const finished = resolutionUpgrade") \
        < poller.index("atlasRender.available_later")


def test_client_confirmation_and_server_route_preserve_the_quick_project():
    client = WORLD_DASHBOARD[
        WORLD_DASHBOARD.index("async function upgradeResolution"):
        WORLD_DASHBOARD.index("async function loadBuildRecord")]
    assert "/upgrade-resolution" in client
    assert "complete Map Library" in client
    assert "This project remains untouched" in client

    route = SERVER[
        SERVER.index("def post_upgrade_resolution("):
        SERVER.index("def post_resimulate(")]
    # Minted against the library the route was given, not the module default.
    assert re.search(r"target_world_id = create_world_identity\(\s*worlds_root,", route)
    assert "source_world_id" in route
    assert 'kind="resolution_upgrade"' in route
    runner = RUNNERS[
        RUNNERS.index("def run_resolution_upgrade("):
        RUNNERS.index("class ResimulateSpec")]
    assert "prepare_resolution_upgrade" in runner
    assert 'kind="resolution_upgrade"' in runner
    assert "delete_world(spec.target_world_id)" in runner


def test_route_queues_the_derivative_under_a_new_identity(tmp_path):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    source = worlds / "world_quick"
    _quick_world(source)
    payload = b"{}"
    handler = studio.StudioHandler.__new__(studio.StudioHandler)
    handler.path = "/api/worlds/world_quick/upgrade-resolution"
    handler.command = "POST"
    handler.rfile = io.BytesIO(payload)
    handler.headers = {
        "Host": "127.0.0.1:43127", "Content-Length": str(len(payload))}
    handler.server = SimpleNamespace(
        server_address=("127.0.0.1", 43127),
        atlas_session_token="test-session-token")
    responses = []
    handler._send_json = lambda body, status=200: responses.append((body, status))

    import studio_routes.jobs as job_routes
    import world.jobs as job_registry

    studio.JOBS.clear()
    fake_thread = SimpleNamespace(start=lambda: None)
    with patch("world.paths.worlds_root", lambda: worlds), \
            patch.object(studio.StudioHandler, "_authorize_mutation",
                         return_value=True), \
            patch.object(job_routes, "create_world_identity",
                         return_value="world_full_copy"), \
            patch.object(job_registry.threading, "Thread",
                         return_value=fake_thread):
        studio.StudioHandler._dispatch_post(handler)

    response, status = responses[-1]
    assert status == 200
    assert response["source_world_id"] == "world_quick"
    assert response["world_id"] == "world_full_copy"
    assert response["resolution_upgrade"]["target"]["width"] == 1440
    assert "world_full_copy" in studio.JOBS
    assert "world_quick" not in studio.JOBS
    studio.JOBS.clear()
    # The faked thread never runs the job, so nothing frees the process-wide
    # memory gate it took; left held, every later high-memory launch in this
    # process queues behind a copy that will never finish.
    studio.REGISTRY.gate.release(studio.REGISTRY.name, "world_full_copy")


def test_the_copied_records_say_which_grid_they_were_counted_on(tmp_path):
    source = tmp_path / "world_quick"
    _quick_world(source)
    summary = json.loads((source / "world_summary.json").read_text(encoding="utf-8")) \
        if (source / "world_summary.json").is_file() else {}
    summary["frame"] = {"schema_version": 1, "seam_shift_cells": 40, "held": False}
    (source / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (source / "name_sites.json").write_text(json.dumps(
        {"schema_version": 1, "story_seed": 1, "sites": {}}), encoding="utf-8")
    target = tmp_path / "world_full_copy"
    prepare_resolution_upgrade(str(source), str(target), "world_full_copy")
    copied = json.loads((target / "world_summary.json").read_text(encoding="utf-8"))
    assert copied["frame"]["grid_width"] == 720
    assert json.loads((target / "name_sites.json").read_text(encoding="utf-8"))["grid_rows"] == 360
    # The source project is never touched.
    assert "grid_width" not in json.loads((source / "world_summary.json").read_text(encoding="utf-8"))["frame"]


def test_the_upgrade_carries_names_and_records_its_build(tmp_path):
    calls = {}

    def fake_resimulate(*args, **kwargs):
        calls["resimulate"] = kwargs
        return {"atlas_render": {}}

    def fake_record(*args, **kwargs):
        calls["record"] = kwargs

    source = tmp_path / "world_quick"
    _quick_world(source)
    target = tmp_path / "world_full_copy"
    spec = world_update_job_runners.ResolutionUpgradeSpec(
        "world_quick", str(source), "world_full_copy", str(target), 7319, "balanced", "full")
    handle = SimpleNamespace(checkpoint=SimpleNamespace(world_dir=None), log=lambda *a, **k: None,
                             progress=lambda *a, **k: None, cancel=lambda *a, **k: None,
                             complete=lambda *a, **k: calls.setdefault("complete", True),
                             fail=lambda exc, *a, **k: calls.setdefault("fail", exc))
    with patch("world.override.resimulate_with_overrides", fake_resimulate), \
            patch("world.build_history.record", fake_record), \
            patch("world.manager.rebuild_index"), patch("world.manager.invalidate_search_index"):
        world_update_job_runners.run_resolution_upgrade(handle, spec)
    assert "fail" not in calls, calls.get("fail")
    assert calls["resimulate"]["name_continuity"] is True
    assert calls["record"]["tier"] == "full"


def test_the_upgrade_finish_reports_names_and_a_renamed_capital_waiting(tmp_path):
    """The finish screen reads the job outputs: names that need a place, and
    a renamed capital that waits in the name review."""
    source = tmp_path / "world_quick"
    _quick_world(source)
    target = tmp_path / "world_full_copy"
    spec = world_update_job_runners.ResolutionUpgradeSpec(
        "world_quick", str(source), "world_full_copy", str(target), 7319, "balanced", "full")
    done = {}

    def fake_resimulate(*args, **kwargs):
        target.mkdir(exist_ok=True)
        (target / "world_name_reconciliation.json").write_text(json.dumps({
            "released_names": [
                {"bucket": "cities", "feature_id": "C1", "name": "Highcairn",
                 "rename": "Highcairn", "released_by": "rebuild"},
            ],
            "released_entries": [
                {"section": "history", "bucket": "cities", "feature_id": "t2",
                 "name": "Port Wren", "released_by": "rebuild"},
            ],
        }), encoding="utf-8")
        return {"atlas_render": {}}

    handle = SimpleNamespace(checkpoint=SimpleNamespace(world_dir=None), log=lambda *a, **k: None,
                             progress=lambda *a, **k: None, cancel=lambda *a, **k: None,
                             complete=lambda *a, **k: done.update(args=a, kwargs=k),
                             fail=lambda exc, *a, **k: done.setdefault("fail", exc))
    with patch("world.override.resimulate_with_overrides", fake_resimulate), \
            patch("world.build_history.record"), \
            patch("world.manager.rebuild_index"), patch("world.manager.invalidate_search_index"):
        world_update_job_runners.run_resolution_upgrade(handle, spec)
    assert "fail" not in done, done.get("fail")
    outputs = done["kwargs"]["outputs"]
    assert outputs["name_review"] == {"waiting": 2, "capitals": 1}
    said = str(done["args"][0])
    assert "need a new place" in said
    assert "renamed capital waits in the name review" in said
