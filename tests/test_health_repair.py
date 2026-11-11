"""A health finding's repair changes nothing until the author applies it.

Two kinds of repair (world/health.py): a prepared Sculpt stroke, which the
browser adds as an ordinary pending edit -- the live terrain draws it, Quick
look reads it, the Sculptor's rebuild review applies it -- and a setting,
which is previewed on the saved world (world/health_repair.py) and applied
by an in-place rebuild with a restore point. Every file in the world is
hashed around each preview.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from world.config import CONFIG
from world.health import build_simulation_health
from world.health_repair import repair_plan, repair_preview
from world.sculpt_stroke import validate_stroke
from world.sphere import Grid

WORLD_ID = "repair_world"
HEIGHT, WIDTH = 36, 72


def _folder_hashes(directory: str):
    hashes = {}
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            with open(path, "rb") as handle:
                hashes[os.path.relpath(path, directory)] = (
                    hashlib.sha256(handle.read()).hexdigest(), os.stat(path).st_mtime_ns)
    return hashes


def _speckled_biomes(land):
    """Land of one biome with isolated cells of another every few cells."""
    from world.biomes import BIOME_INDEX

    biome = np.where(land, BIOME_INDEX["temperate_forest"], 0).astype(np.int16)
    rows, columns = np.nonzero(land)
    picked = (rows % 3 == 1) & (columns % 3 == 1)
    biome[rows[picked], columns[picked]] = BIOME_INDEX["temperate_grass"]
    return biome


def _write_world(directory: Path) -> dict:
    grid = Grid(WIDTH, HEIGHT, CONFIG.radius_km)
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    land = (xx >= 10) & (xx < 60) & (yy >= 6) & (yy < 30)
    land[(yy - 18) ** 2 + (xx - 34) ** 2 <= 30] = False
    elevation = np.where(land, 400.0, -2500.0).astype(np.float32)
    fields = {
        "elevation": elevation, "land": land, "biome_id": _speckled_biomes(land),
        "lake": np.zeros(land.shape, bool), "salt_pan": np.zeros(land.shape, bool),
        "temp_annual": np.full(land.shape, 14.0, np.float32),
        "temp_warmest": np.full(land.shape, 24.0, np.float32),
        "temp_coldest": np.full(land.shape, 4.0, np.float32),
        "precip_annual": np.full(land.shape, 1000.0, np.float32),
    }
    directory.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(directory / "world_data.npz", **fields)
    config = {"seed": 7, "width": WIDTH, "height": HEIGHT, "radius_km": CONFIG.radius_km,
              "biome_smoothing_passes": 1, "hydro_breach_max_depth_m": 95.0}
    (directory / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    cfg = replace(CONFIG, width=WIDTH, height=HEIGHT, target_ice_fraction=-1.0,
                  global_mean_precip_mm=1000.0)
    # Hairpins: one branch that doubles back on itself three times.
    path = [row * WIDTH + column for row, column in
            [(12, 20), (12, 21), (12, 20), (12, 21), (12, 20), (12, 21), (13, 21)]]
    hydrology = SimpleNamespace(river_branches=[{"path": path}])
    report = build_simulation_health(grid, cfg, elevation=elevation, land=land,
                                     arrays={key: value for key, value in fields.items()
                                             if key not in {"elevation", "land"}},
                                     hydrology=hydrology)
    (directory / "simulation_health.json").write_text(json.dumps(report), encoding="utf-8")
    return report


@pytest.fixture
def world(tmp_path):
    directory = tmp_path / WORLD_ID
    report = _write_world(directory)
    return directory, {check["id"]: check for check in report["checks"]}


def test_the_prepared_strokes_are_ordinary_valid_sculpt_edits(world):
    _directory, checks = world
    for check_id, tool in (("terrain.compact_inland_seas", "noise"),
                           ("hydrology.hairpin_turns", "smooth")):
        repair = checks[check_id]["repair"]
        assert repair["kind"] == "prepared_sculpt", check_id
        edit = repair["edit"]
        params = validate_stroke(edit)
        assert params["tool"] == tool and 1 <= len(params["nodes"]) <= 8
        # The stroke runs through the finding's own place.
        place = checks[check_id]["place"]
        bounds = place["bounds"]
        for node in edit["path"]:
            assert bounds["south"] - 5 <= node["lat"] <= bounds["north"] + 5, (check_id, node)


def test_a_quick_look_at_a_prepared_stroke_writes_nothing(world):
    from world.quick_look import quick_look

    directory, checks = world
    before = _folder_hashes(str(directory))
    edit = dict(checks["terrain.compact_inland_seas"]["repair"]["edit"], id="edit_repair_look1",
                enabled=True)
    result = quick_look(str(directory), WORLD_ID, [edit], width=72)
    assert result["before"] != result["after"]
    assert _folder_hashes(str(directory)) == before


def test_a_setting_repair_is_planned_and_previewed_without_writing(world):
    directory, checks = world
    repair = checks["ecology.biome_speckle"]["repair"]
    assert (repair["setting"], repair["current"], repair["value"]) == ("biome_smoothing_passes", 1, 2)
    before = _folder_hashes(str(directory))
    plan = repair_plan(str(directory), "ecology.biome_speckle")
    assert plan["fields"] == {"biome_smoothing_passes": 2}
    assert plan["label"] == "Health repair: biome smoothing 1 → 2"
    preview = repair_preview(str(directory), plan)
    assert preview["cells"] > 0 and preview["place"]["cell_count"] == preview["cells"]
    assert "one more pass reaches" in preview["message"]
    assert _folder_hashes(str(directory)) == before
    with pytest.raises(ValueError):
        repair_plan(str(directory), "data.production_resolution")
    with pytest.raises(ValueError):
        repair_plan(str(directory), "terrain.compact_inland_seas")


def test_the_route_previews_then_launches_an_in_place_rebuild_with_a_restore_point(world):
    from studio_routes.jobs import dispatch_job_route

    directory, _checks = world
    launches = []

    def dispatch(body):
        return dispatch_job_route(
            f"/api/worlds/{WORLD_ID}/health-repair", body=body,
            worlds_root=str(directory.parent),
            context={"worlds_root": lambda: str(directory.parent),
                     "launch": lambda spec: launches.append(spec) or (
                         {"status": "started", **spec.started_response}, 200)})

    for body in ({}, {"check_id": ""}, {"check_id": "terrain.compact_inland_seas"}):
        assert dispatch(body).status == 400, body
    before = _folder_hashes(str(directory))
    preview = dispatch({"check_id": "ecology.biome_speckle", "preview": True})
    assert preview.status == 200 and not launches
    assert preview.body["preview"]["cells"] > 0
    assert preview.body["preview"]["i18n"]["message"]["key"].startswith("On the saved map")
    assert _folder_hashes(str(directory)) == before
    started = dispatch({"check_id": "ecology.biome_speckle"})
    assert started.status == 200
    spec = launches[0]
    assert spec.kind == "health_repair" and spec.cancellable is False
    with patch("world.world_update_job_runners.run_erosion_accept") as run:
        spec.runner("handle")
    accepted = run.call_args.args[1]
    assert (accepted.revision_kind, accepted.subject) == ("health_repair", "health_repair")
    assert accepted.updated_config["biome_smoothing_passes"] == 2
    assert accepted.repair == {"check_id": "ecology.biome_speckle",
                               "title": "Smooth isolated biome cells",
                               "tool": "biome_smoothing_passes"}
    # The recipe is untouched until the worker runs.
    assert _folder_hashes(str(directory)) == before


def test_the_rebuild_reports_what_came_of_a_setting_repair(tmp_path):
    from world.health import compare_health_reports

    previous = {"score": 90, "checks": [{"id": "ecology.biome_speckle", "status": "warning",
                                         "title": "Some biomes are scattered as single specks"}]}
    current = {"score": 95, "checks": [{"id": "ecology.biome_speckle", "status": "pass",
                                        "title": "Biome regions are spatially coherent"}]}
    comparison = compare_health_reports(current, previous, repair_attempts=[
        {"check_id": "ecology.biome_speckle", "title": "Smooth isolated biome cells",
         "tool": "biome_smoothing_passes"}])
    assert comparison["attempted_repairs"][0]["outcome"] == "resolved"
    # Eased but still standing: the measure says by how much.
    previous["checks"][0]["evidence"] = {"isolated_land_cell_share": 0.0651}
    current["checks"][0].update(status="warning", evidence={"isolated_land_cell_share": 0.0545})
    eased = compare_health_reports(current, previous, repair_attempts=[
        {"check_id": "ecology.biome_speckle", "tool": "biome_smoothing_passes"}])
    repaired = eased["attempted_repairs"][0]
    assert repaired["measure"] == "isolated_land_cell_share"
    assert (repaired["outcome"], repaired["before"], repaired["after"]) == ("reduced", 0.0651, 0.0545)
