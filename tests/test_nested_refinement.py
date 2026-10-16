"""Child maps inherit the saved immediate parent, including authored ground.

These use routed physical fields and real persisted records/cache/backups;
the world-only result is also measured to expose accidental fallback.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from tests.test_regional_refinement_followups import parent as source_world
from world import (
    regional_refinement_geometry,
    regional_refinement_hydrology,
    regional_refinement_settings,
    regional_refinement_simulation,
)
from world import regional_inheritance as inheritance
from world import regional_refinement as rr
from world.regional_projects import load_regional_projects, update_regional_projects


def command(world, project, action, **kwargs):
    data = update_regional_projects(str(world), {"action": action, "project_id": project["id"], **kwargs})
    return next(row for row in data["projects"] if row["id"] == project["id"])


def create(world, title, lat, lon, radius=250, parent=None):
    data = update_regional_projects(str(world), {"action": "create", "title": title,
        "lat": lat, "lon": lon, "radius_km": radius, "parent_project_id": parent})
    return next(row for row in data["projects"] if row["id"] == data["active_id"])


@pytest.fixture
def nested_world(source_world, tmp_path):
    source, _fields, capital, _seat = source_world
    world = tmp_path / "world_nested"
    shutil.copytree(source, world)
    # A saved world's channel forest, in world-grid indices, as generation writes it.
    with np.load(world / "world_data.npz") as archive:
        saved = {name: archive[name] for name in archive.files}
    saved["channel_receiver"] = saved["flow_receiver_a"]
    np.savez_compressed(world / "world_data.npz", **saved)
    parent = create(world, "Edited reach", capital["lat"], capital["lon"] + 3, 700)
    parent = command(world, parent, "refine", factor=4)
    parent = command(world, parent, "sculpt", edit={"tool": "raise", "radius_km": 200,
        "delta_m": 1000, "strength": 1, "path": [[capital["lon"], capital["lat"]]]})
    site = parent["refinement"]["settlements"]["C1"]
    child = create(world, "Nested county", site["lat"], site["lon"], parent=parent["id"])
    return world, parent, child


def arrays(world, project):
    return rr._cached_arrays(str(world), project)


def test_nested_ground_uses_the_sculpted_parent_and_keeps_its_features(nested_world):
    world, parent, child = nested_world
    original = copy.deepcopy(inheritance.projects_by_id(str(world))[parent["id"]])
    parent_arrays = {name: value.copy() for name, value in arrays(world, parent).items() if isinstance(value, np.ndarray)}
    child = command(world, child, "refine", factor=8)
    record = child["refinement"]
    assert record["algorithm"] == inheritance.ALGORITHM
    assert (record["factor"], record["source_factor"], record["relative_factor"]) == (8, 4, 2)
    assert record["source_project_id"] == parent["id"] and not record["stale"]
    assert record["measurements"]["conservation"]["elevation_max_error_m"] < 0.001
    assert record["measurements"]["conservation"]["temperature_max_error_c"] < 0.001
    assert record["measurements"]["rivers"]["reproduced_share"] >= 0.9
    site = record["settlements"]["C1"]
    source_site = parent["refinement"]["settlements"]["C1"]
    assert site["from_lat"] == source_site["lat"] and site["from_lon"] == source_site["lon"]
    assert abs(site["lat"] - source_site["lat"]) <= 0.25
    assert abs(site["lon"] - source_site["lon"]) <= 0.25
    assert {road["id"] for road in record["roads"]} <= {road["id"] for road in parent["refinement"]["roads"]}
    assert any(road["id"] == "road_1" for road in record["roads"])
    direct = rr.run(str(world), child["bounds"], 8)
    # Different margins/shapes require comparison at the same geographic point.
    from world.regional_refinement_places import _to_fine
    data = arrays(world, child)
    cy, cx = _to_fine(data["window"], site["lon"], site["lat"])
    wy, wx = _to_fine(direct["window"], site["lon"], site["lat"])
    assert abs(data["elevation"][int(cy), int(cx)] - direct["elevation"][int(wy), int(wx)]) > 100
    assert inheritance.projects_by_id(str(world))[parent["id"]] == original
    for name, values in parent_arrays.items():
        assert np.array_equal(arrays(world, parent)[name], values), name


def test_same_resolution_reuses_exact_cells_and_keeps_the_world_cap(nested_world):
    world, parent, child = nested_world
    parent = command(world, parent, "refine", factor=16)
    child = command(world, child, "refine", factor="auto")
    assert [row["factor"] for row in child["refine_options"]] == [16]
    assert child["refinement"]["relative_factor"] == 1
    fields, grid, _sites, _roads = inheritance.parent_inputs(str(world), parent)
    window = inheritance.source_window(child["bounds"], grid, 1)
    child_arrays = arrays(world, child)
    for name in ("elevation", "land", "drainage_km2", "is_river", "biome_id", "realm"):
        assert np.array_equal(child_arrays[name], regional_refinement_geometry._take(fields, name, window, fields[name].dtype)), name
    assert child["refinement"]["settlements"]["C1"] == parent["refinement"]["settlements"]["C1"]
    grandchild = create(world, "Town reach", child["center"]["lat"], child["center"]["lon"], 100, child["id"])
    grandchild = command(world, grandchild, "refine", factor="auto")
    assert grandchild["refinement"]["factor"] == 16
    assert grandchild["refinement"]["relative_factor"] == 1
    assert grandchild["refinement"]["fine_cell_km"] == child["refinement"]["fine_cell_km"]
    # Retained cells route on their own grid: no world-grid channel receiver
    # rides along into a child, or into a child built from it.
    for project in (child, grandchild):
        data = arrays(world, project)
        assert "channel_receiver" not in data
        assert data["receiver"].max() < data["elevation"].size
    grand_fields, _grid, _sites, _roads = inheritance.parent_inputs(str(world), child)
    assert "channel_receiver" not in grand_fields
    with pytest.raises(ValueError, match="16x|parent's resolution"):
        command(world, grandchild, "refine", factor=32)


def test_child_sculpting_changes_only_the_child_and_survives_cache_loss(nested_world):
    world, parent, child = nested_world
    child = command(world, child, "refine", factor=8)
    parent_record = copy.deepcopy(inheritance.projects_by_id(str(world))[parent["id"]])
    child = command(world, child, "sculpt", edit={"tool": "lower", "radius_km": 80,
        "delta_m": 500, "path": [[child["center"]["lon"], child["center"]["lat"]]]})
    original = {name: array.copy() for name, array in arrays(world, child).items() if isinstance(array, np.ndarray)}
    sheet = rr.refined_sheet(str(world), child, "relief")
    shutil.rmtree(world / regional_refinement_settings.CACHE_DIR)
    restored = arrays(world, child)
    for name, array in original.items():
        assert np.array_equal(restored[name], array), name
    assert rr.refined_sheet(str(world), child, "relief") == sheet
    assert inheritance.projects_by_id(str(world))[parent["id"]] == parent_record
    assert child["refinement"]["edit_count"] == 1


def test_ancestry_freshness_rejects_parent_edits_missing_parents_and_cycles(nested_world):
    world, parent, child = nested_world
    child = command(world, child, "refine", factor=8)
    command(world, parent, "clear_sculpt")
    current = inheritance.projects_by_id(str(world))
    assert not rr.is_fresh(str(world), current[child["id"]])
    assert rr.refined_sheet(str(world), current[child["id"]], "relief") is None
    child = command(world, child, "refine", factor=8)
    assert not child["refinement"]["stale"]
    update_regional_projects(str(world), {"action": "delete", "project_id": parent["id"]})
    current = inheritance.projects_by_id(str(world))[child["id"]]
    assert not rr.is_fresh(str(world), current)
    with pytest.raises(ValueError, match="parent is missing"):
        command(world, current, "refine", factor=8)
    payload = json.loads((world / "regional_projects.json").read_text())
    payload["projects"][0]["parent_project_id"] = child["id"]
    (world / "regional_projects.json").write_text(json.dumps(payload))
    decorated = load_regional_projects(str(world))["projects"][0]
    assert "circular" in decorated["inheritance"]["message"]
    assert decorated["refinement"]["stale"]


def test_invalid_nesting_and_coarser_than_parent_are_refused_without_writes(nested_world):
    world, parent, child = nested_world
    before = (world / "regional_projects.json").read_bytes()
    with pytest.raises(ValueError, match="extends beyond"):
        create(world, "Outside", parent["center"]["lat"] + 8, parent["center"]["lon"], parent=parent["id"])
    with pytest.raises(ValueError, match="parent's resolution"):
        command(world, child, "refine", factor=2)
    with pytest.raises(ValueError, match="circular|extends beyond"):
        command(world, parent, "update", updates={"parent_project_id": child["id"]})
    assert (world / "regional_projects.json").read_bytes() == before


def test_legacy_nested_record_is_explicitly_migrated_with_its_own_strokes(nested_world):
    world, parent, child = nested_world
    legacy = dict(child)
    legacy.pop("parent_project_id")
    record = rr.refine_project(str(world), legacy, 4)
    payload = json.loads((world / "regional_projects.json").read_text())
    saved = next(row for row in payload["projects"] if row["id"] == child["id"])
    saved["refinement"] = record
    saved["refined_edits"] = [{"tool": "raise", "path": [[child["center"]["lon"], child["center"]["lat"]]],
                               "radius_km": 40, "delta_m": 100}]
    (world / "regional_projects.json").write_text(json.dumps(payload))
    child = next(row for row in load_regional_projects(str(world))["projects"] if row["id"] == child["id"])
    assert child["inheritance"]["legacy"] and child["refinement"]["stale"]
    migrated = command(world, child, "refine", factor=8)
    assert migrated["refinement"]["algorithm"] == inheritance.ALGORITHM
    assert migrated["refinement"]["edit_count"] == 1 and not migrated["refinement"]["stale"]


def test_parent_annotations_are_read_only_inherited_without_copying_ownership(nested_world):
    world, parent, child = nested_world
    command(world, parent, "save_pin", pin={"id": "parent_pin", "title": "Border stone",
        "lat": child["center"]["lat"], "lon": child["center"]["lon"]})
    command(world, parent, "save_route", route={"id": "parent_route", "title": "Old track",
        "coordinates": [[child["center"]["lon"] - 1, child["center"]["lat"]],
                        [child["center"]["lon"] + 1, child["center"]["lat"]]]})
    data = load_regional_projects(str(world))
    child = next(row for row in data["projects"] if row["id"] == child["id"])
    assert child["parent_pins"][0]["id"] == "parent_pin" and not child["pins"]
    assert child["parent_routes"][0]["id"] == "parent_route" and not child["routes"]
    saved = inheritance.projects_by_id(str(world))[child["id"]]
    assert "parent_pins" not in saved and "parent_routes" not in saved


def test_dateline_window_uses_local_parent_cells_without_wraparound():
    grid = {"height": 720, "width": 1440, "row0": 330, "col0": 1400, "rows": 80, "cols": 100}
    window = inheritance.source_window([-4, 4, -184, -176], grid, 2)
    assert window["col0"] > 1400 and window["col1"] < 1500
    assert window["cols"].min() >= 0 and window["cols"].max() < 100
    index = 30 * 100 + 40
    row, col, inside = regional_refinement_hydrology._local(index, window, 100)
    assert row == 360 - window["row0"] and col == 1440 - window["col0"] and inside


def test_incoming_rivers_carry_the_immediate_parents_catchment(nested_world):
    world, parent, child = nested_world
    result = inheritance.run(str(world), child, 8, [])
    fields, grid, _sites, _roads = inheritance.parent_inputs(str(world), parent)
    window = inheritance.source_window(child["bounds"], grid, 2)
    land = regional_refinement_geometry._take(fields, "land", window, bool)
    expected = regional_refinement_hydrology.parent_boundary(fields, window, land, result["dy_km"] * 2 * result["dx_km"][::2] * 2)
    assert expected["inflow_area"].sum() > 0
    assert np.array_equal(result["boundary"]["inflow_area"], expected["inflow_area"])
    assert np.array_equal(result["boundary"]["inflow_discharge"], expected["inflow_discharge"])
    assert result["drainage_km2"][result["is_river"]].max() >= expected["inflow_area"].max()
    crossings = result["measurements"]["rivers"]
    assert crossings["edge_crossings"] > 0
    assert crossings["edge_crossings_matched"] >= 0.6 * crossings["edge_crossings"]


def test_backup_retains_ancestry_and_authored_strokes_for_rebuild(nested_world, tmp_path):
    from world.project_backup import export_project_backup, import_project_backup
    from world.manifest import record_revision
    world, parent, child = nested_world
    child = command(world, child, "refine", factor=8)
    expected = arrays(world, child)["elevation"].copy()
    record_revision(str(world), kind="fixture", label="Nested authored world")
    exported = export_project_backup(str(world))
    destination = tmp_path / "restored"
    destination.mkdir()
    restored_id = import_project_backup(exported, str(destination))["world_id"]
    restored = destination / restored_id
    projects = inheritance.projects_by_id(str(restored))
    assert projects[child["id"]]["parent_project_id"] == parent["id"]
    assert projects[parent["id"]]["refined_edits"] == parent["refined_edits"]
    assert not rr.is_fresh(str(restored), projects[child["id"]])
    parent = command(restored, projects[parent["id"]], "refine", factor=4)
    child = command(restored, projects[child["id"]], "refine", factor=8)
    assert not child["refinement"]["stale"]
    assert np.array_equal(arrays(restored, child)["elevation"], expected)


def test_parent_changed_during_simulation_cannot_replace_child_record_or_cache(nested_world, monkeypatch):
    world, parent, child = nested_world
    child = command(world, child, "refine", factor=8)
    saved = inheritance.projects_by_id(str(world))[child["id"]]
    cache_path = Path(rr.refinement_dir(str(world), child["id"], child["refinement"]["input_digest"])) / "refinement.npz"
    cache = cache_path.read_bytes()
    original = regional_refinement_simulation.simulate
    changed = False

    def simulate(*args, **kwargs):
        nonlocal changed
        result = original(*args, **kwargs)
        if kwargs.get("source_grid") is not None and not changed:
            changed = True
            command(world, parent, "clear_sculpt")
        return result

    monkeypatch.setattr(regional_refinement_simulation, "simulate", simulate)
    with pytest.raises(ValueError, match="parent changed"):
        command(world, child, "refine", factor=8)
    assert inheritance.projects_by_id(str(world))[child["id"]] == saved
    assert cache_path.read_bytes() == cache


def test_world_transport_changes_make_the_whole_ancestry_stale(nested_world):
    world, parent, child = nested_world
    child = command(world, child, "refine", factor=8)
    path = world / "world_features.geojson"
    path.write_bytes(path.read_bytes())
    assert not rr.is_fresh(str(world), parent)
    assert not rr.is_fresh(str(world), child)
    child = next(row for row in load_regional_projects(str(world))["projects"] if row["id"] == child["id"])
    assert not child["inheritance"]["ready"]
    assert not child["refine_options"]
