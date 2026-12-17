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
    # The fixture's inland sea is 2,500 m deep under its shore, out of a
    # roughen stroke's reach, so its prepared stroke raises shallows.
    for check_id, tool in (("terrain.compact_inland_seas", "land"),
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
    from world.build_estimate import quote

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
    finish = {"quality": "draft", "selection": {"include_regions": False}}
    (directory / "plates").mkdir()
    (directory / "world_summary.json").write_text(json.dumps({
        "atlas_render": finish,
        "atlas_plates": [{"file": "world.png"}, {"file": "continent.png"}],
    }), encoding="utf-8")
    before = _folder_hashes(str(directory))
    with patch("world.build_estimate.quote", wraps=quote) as estimate:
        preview = dispatch({"check_id": "ecology.biome_speckle", "preview": True})
    assert estimate.call_args.kwargs["plates"] == (2, 2)
    assert estimate.call_args.kwargs["finish"] == finish
    assert preview.body["estimate"]["range_seconds"][1] > 0
    assert "range_text" in preview.body["estimate"]["i18n"]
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


def test_basin_outlet_is_a_revision_bound_cut_with_a_downstream_reach(tmp_path):
    from types import SimpleNamespace
    from world.health_repair import basin_plan, verify_basin_repair
    from world.hydrography import priority_flood
    from world.sphere import Grid
    from world.terrain_protection import TerrainProtection

    grid = Grid(16, 8, 6100.)
    elevation = np.full((grid.h, grid.w), -100., dtype=np.float32)
    elevation[2:6, 3:11] = 60
    elevation[3, 4] = 20
    elevation[3, 6:11] = 10
    land = elevation > 0
    pit = 3 * grid.w + 4
    other_pit = 4 * grid.w + 8
    filled, receiver = priority_flood(grid, elevation, land)
    labels = np.where(land, 1, 0).astype(np.int32)
    labels.ravel()[pit] = pit + 1
    labels.ravel()[other_pit] = other_pit + 1
    protected = np.zeros(land.shape, dtype=bool)
    archive = tmp_path / 'world_data.npz'

    def write():
        np.savez(archive, elevation=elevation, land=land, drainage_basin_id=labels,
                 channel_receiver=receiver, depression_depth_m=np.maximum(0, filled - elevation),
                 drainage_terrain_protected=protected)

    write()
    (tmp_path / 'world_config.json').write_text(json.dumps({'radius_km': 6100., 'sea_level_m': 0.}))
    (tmp_path / 'simulation_health.json').write_text(json.dumps({'schema_version': 3, 'checks': [
        {'id': 'hydrology.closed_basins', 'evidence': {'outlet_candidates': [{'cell': pit}]}}]}))
    baseline = archive.read_bytes()
    plan, ops = basin_plan(str(tmp_path), pit)
    assert archive.read_bytes() == baseline
    assert plan['downstream_cells'] >= 1
    assert plan['downstream']['cells']
    assert all(row['after_m'] < row['before_m'] for row in plan['cuts'])
    assert {row['cell'] for row in plan['cuts']}.isdisjoint([other_pit])
    assert basin_plan(str(tmp_path), pit)[0]['token'] == plan['token']
    (tmp_path / 'world.json').write_text(json.dumps({'active_revision': 'r0002'}))
    assert basin_plan(str(tmp_path), pit)[0]['token'] != plan['token']
    with pytest.raises(ValueError, match='Choose a basin'):
        basin_plan(str(tmp_path), other_pit)

    repaired = elevation.copy()
    protection = TerrainProtection.from_elevation(grid, elevation, ops)
    protection.restore(repaired)
    assert np.flatnonzero(repaired != elevation).tolist() == sorted(row['cell'] for row in plan['cuts'])
    _, repaired_receiver = priority_flood(grid, repaired, land)
    repaired_basins = labels.copy()
    repaired_basins.ravel()[pit] = 1
    hyd = SimpleNamespace(drainage_basin_id=repaired_basins, channel_downstream=repaired_receiver)
    verify_basin_repair(str(tmp_path), plan, repaired, land, hyd)
    repaired_basins.ravel()[other_pit] = 1
    with pytest.raises(ValueError, match='other closed basins'):
        verify_basin_repair(str(tmp_path), plan, repaired, land, hyd)
    protected[:] = land
    write()
    with pytest.raises(ValueError, match='No safe outlet'):
        basin_plan(str(tmp_path), pit)



def test_verified_biome_draft_can_correct_labels_without_touching_imported_heights(world, tmp_path):
    import shutil

    from world.health_repair import BIOME_WARNING, verify_warning_draft, warning_draft_plan

    directory, _checks = world
    config = json.loads((directory / "world_config.json").read_text())
    config["terrain_heightmap_path"] = "source-relief.npy"
    np.save(directory / "source-relief.npy", np.zeros((HEIGHT, WIDTH), dtype=np.float32))
    (directory / "world_config.json").write_text(json.dumps(config))
    original = _folder_hashes(str(directory))
    plan = warning_draft_plan(str(directory), BIOME_WARNING, "a" * 32)
    assert plan["settings"] == {"biome_smoothing_passes": 2}
    assert not plan["overrides"]
    assert _folder_hashes(str(directory)) == original

    draft = tmp_path / "trial"
    shutil.copytree(directory, draft)
    path = draft / "simulation_health.json"
    report = json.loads(path.read_text())
    row = next(check for check in report["checks"] if check["id"] == BIOME_WARNING)
    row["evidence"]["isolated_land_cell_share"] *= .75
    path.write_text(json.dumps(report))
    archive = draft / "world_data.npz"
    with np.load(archive) as saved:
        data = dict(saved)
    data["biome_id"][10, 11] = 7
    np.savez_compressed(archive, **data)
    accepted = verify_warning_draft(plan, directory, draft)
    assert accepted["safe_to_apply"] and accepted["elevation_cells"] == 0
    assert accepted["biome_cells"] == 1 and accepted["after"] < accepted["before"]

    data["elevation"][10, 11] += np.float32(.0001)
    np.savez_compressed(archive, **data)
    refused = verify_warning_draft(plan, directory, draft)
    assert not refused["safe_to_apply"] and refused["elevation_cells"] == 1
    assert _folder_hashes(str(directory)) == original


def test_verified_shore_draft_never_prepares_over_authored_ground(world, monkeypatch):
    from world import health_repair

    directory, _checks = world
    original = _folder_hashes(str(directory))
    plan = health_repair.warning_draft_plan(str(directory), health_repair.SHORE_WARNING, "b" * 32)
    assert plan["planned_cells"] > 0
    assert len(plan["overrides"]["elevation_nudges"]) == 1
    assert _folder_hashes(str(directory)) == original

    monkeypatch.setattr(health_repair, "_authored_ground",
                        lambda path, grid: np.ones((grid.h, grid.w), dtype=bool))
    with pytest.raises(ValueError, match="overlaps painted or protected ground"):
        health_repair.warning_draft_plan(str(directory), health_repair.SHORE_WARNING, "b" * 32)
    config = json.loads((directory / "world_config.json").read_text())
    config["terrain_heightmap_path"] = "a-copy-of-the-source.npy"
    (directory / "world_config.json").write_text(json.dumps(config))
    with pytest.raises(ValueError, match="imported or fixed ground"):
        health_repair.warning_draft_plan(str(directory), health_repair.SHORE_WARNING, "b" * 32)
