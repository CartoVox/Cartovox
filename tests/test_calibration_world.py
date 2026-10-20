"""Phase 7.1/7.2 — full saved-world collectors and extended validation."""

from __future__ import annotations

import builtins
import importlib
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from world import calibration_world as cw
from world.scientific_validation import (
    basin_outlet_consistency, moisture_budget_from_provenance,
    moisture_source_closure, reach_graph_consistency,
    river_flow_against_saved_elevation, settlement_reachability,
    settlement_route_graph,
    validate_saved_world,
)


ROOT = Path(__file__).resolve().parents[1]


def test_full_cohort_uses_shipping_iterations_instead_of_compact_limits(monkeypatch, tmp_path):
    from world.presets import get_preset_config
    import generate
    observed = []
    monkeypatch.setattr(generate, "build_world", lambda config, **kwargs: observed.append(config) or {})
    full = cw.WORLD_COHORTS["full"]
    assert (full.width, full.height) == (1440, 720)
    cw.build_saved_world(991, preset="balanced", width=full.width, height=full.height,
                         out_dir=str(tmp_path))
    expected = get_preset_config("balanced")
    assert observed[0].moisture_iterations == expected.moisture_iterations
    assert observed[0].current_iterations == expected.current_iterations


def test_mountain_grain_measures_neighbour_relief_without_changing_archive(tmp_path):
    elevation = np.full((6, 12), 2000.0)
    elevation[2, 5] = 3000.0
    archive = tmp_path / "world_data.npz"
    np.savez(archive, land=np.ones(elevation.shape, dtype=bool), elevation=elevation)
    before = archive.read_bytes()
    metrics = cw.collect_world_metrics(tmp_path)["metrics"]
    assert metrics["mountain_cell_share"] == 1.0
    assert metrics["mountain_neighbour_relief_p90_m"] > 0
    assert archive.read_bytes() == before


@pytest.mark.parametrize("module_name", [
    "world.calibration_world", "world.atlas_stages",
])
def test_diagnostics_modules_import_without_unix_resource(monkeypatch, module_name):
    original_import = builtins.__import__

    def without_resource(name, *args, **kwargs):
        if name == "resource":
            raise ModuleNotFoundError("No module named 'resource'")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_resource)
    module = importlib.import_module(module_name)
    importlib.reload(module)


def test_every_world_metric_is_labelled_and_collectors_tolerate_missing_inputs(
        tmp_path):
    world = build_professionalization_world(tmp_path)
    collected = cw.collect_world_metrics(world)
    metrics = collected["metrics"]
    assert set(metrics) == set(cw.WORLD_METRICS)
    assert all(isinstance(label, str) and label for label in cw.WORLD_METRICS.values())
    # Structural and climate fields come straight from the compact archive.
    assert 0.0 < metrics["land_fraction"] < 1.0
    assert metrics["land_component_count"] >= 1
    assert metrics["land_temperature_mean_c"] is not None
    assert metrics["land_precipitation_mean_mm"] > 0
    assert metrics["river_cell_share"] > 0
    assert metrics["realm_count"] == 2
    assert 0.0 <= metrics["realm_balance"] <= 1.0
    assert metrics["output_bytes"] > 0
    # Inputs the fixture does not carry are reported missing, not invented.
    assert "moisture_closure_relative" in collected["missing"]
    assert "build_seconds" in collected["missing"]
    assert not collected["notes"]

    empty = cw.collect_world_metrics(tmp_path / "nowhere")
    assert empty["metrics"]["land_fraction"] is None
    assert empty["metrics"]["health_score"] is None
    assert empty["metrics"]["moisture_ocean_share"] is None
    assert "world_data.npz missing" in empty["notes"][0]


def test_component_labelling_wraps_longitude_and_gini_balance():
    mask = np.zeros((4, 8), dtype=bool)
    mask[1, 0] = mask[1, 7] = True  # one landmass across the seam
    mask[3, 3] = True
    labels = cw._flood_components(mask)
    assert labels[1, 0] == labels[1, 7]
    assert labels[3, 3] != labels[1, 0]
    assert labels.max() == 1
    assert cw._gini([5, 5, 5]) == pytest.approx(0.0)
    assert cw._gini([0, 0, 10]) > 0.6
    assert cw._gini([]) is None


def test_ocean_metrics_measure_saved_fields_and_exclude_land(tmp_path):
    land = np.zeros((4, 8), dtype=bool)
    land[:, 0] = True
    u = np.tile([999., 3., -3., 3., -3., 3., -3., 3.], (4, 1))
    v = u * (4. / 3.)
    anomaly = np.tile([999., 1., -1., 1., -1., 1., -1., 0.], (4, 1))
    np.savez(tmp_path / "world_data.npz", land=land, current_u=u, current_v=v,
             sst_anomaly=anomaly, temp_annual=np.where(land, 999., 20.))
    metrics = cw.collect_world_metrics(tmp_path)["metrics"]
    assert metrics["current_speed_p98"] == pytest.approx(5.)
    assert metrics["current_neighbor_opposition_share"] == pytest.approx(24 / 45)
    assert metrics["ocean_temperature_mean_c"] == pytest.approx(20.)
    assert metrics["sst_anomaly_abs_p97_c"] == pytest.approx(1.)
    assert metrics["sst_anomaly_zonal_mean_max_c"] == pytest.approx(0.)


def test_missing_currents_are_unavailable_rather_than_calm(tmp_path):
    np.savez(tmp_path / "world_data.npz", land=np.zeros((4, 8), dtype=bool))
    collected = cw.collect_world_metrics(tmp_path)
    for key in ("current_speed_p98", "current_neighbor_opposition_share",
                "sst_anomaly_abs_p97_c", "sst_anomaly_zonal_mean_max_c"):
        assert collected["metrics"][key] is None
        assert key in collected["missing"]


def test_full_world_cohort_records_every_seed_with_a_fake_builder(tmp_path):
    fixture = build_professionalization_world(tmp_path / "fixture")

    def builder(seed, *, preset, width, height, out_dir):
        if seed == 104729:
            raise RuntimeError("synthetic failure")
        shutil.copytree(fixture, out_dir)
        return {"build_seconds": 1.5 + seed % 3, "peak_rss_mb": 512.0}

    result = cw.run_world_calibration(
        "fast", out_dir=tmp_path / "out", world_builder=builder,
        seeds=(60613, 104729, 224737))
    summary = result["summary"]
    assert summary["kind"] == "full-world"
    assert summary["success_count"] == 2 and summary["failure_count"] == 1
    assert summary["failed_seeds"][0]["seed"] == 104729
    assert summary["execution"] == {
        "requested_jobs": 3, "attempted_jobs": 3, "failed_jobs": 1,
        "fallback_jobs": 0,
        "policy": "One attempt per seed; no fallback, retry or substitute world."}
    distributions = summary["distributions"]
    assert distributions["build_seconds"]["count"] == 2
    assert distributions["land_fraction"]["label"] == "land fraction"
    assert "moisture_closure_relative" not in distributions  # never invented
    raw = json.loads(Path(result["raw"]).read_text(encoding="utf-8"))
    assert raw["kind"] == "full-world"
    assert all(row["attempts"] == 1 and row["fallback_jobs"] == 0 for row in raw["records"])
    assert raw["records"][0]["missing_metrics"]
    assert raw["records"][0]["metrics"]["build_seconds"] > 0
    assert raw["records"][0]["metrics"]["peak_rss_mb"] == 512.0
    assert not {"build_seconds", "peak_rss_mb"}.intersection(
        raw["records"][0]["missing_metrics"])
    assert "moisture_closure_relative" in raw["records"][0]["missing_metrics"]
    assert Path(result["human_summary"]).read_text(encoding="utf-8").startswith(
        "# Atlas full-world calibration")
    assert Path(result["contact_sheet"]).is_file()
    assert result["baseline"]["metrics"]["build_seconds"]["median"] > 0
    # Worlds are disposable unless kept.
    assert not (tmp_path / "out" / "fast-balanced" / "worlds" / "seed-60613").exists()


def test_moisture_checks_close_or_explain():
    precip = np.full((2, 3), 100.0)
    closed = moisture_source_closure(precip, {
        "precip_ocean_source_mm": np.full((2, 3), 60.0),
        "precip_recycled_source_mm": np.full((2, 3), 39.9),
        "precip_unresolved_source_mm": np.full((2, 3), 0.1),
    })
    assert closed.status == "pass"
    leaking = moisture_source_closure(precip, {
        "precip_ocean_source_mm": np.full((2, 3), 60.0),
        "precip_recycled_source_mm": np.full((2, 3), 30.0),
        "precip_unresolved_source_mm": np.full((2, 3), 0.0),
    })
    assert leaking.status == "error" and leaking.evidence["violation_count"] == 6
    budget = moisture_budget_from_provenance({
        "budget": {"initial_storage": 1.0, "ocean_evaporation": 10.0,
                   "recycled_evapotranspiration": 2.0,
                   "numerical_transport_adjustment": 0.5,
                   "precipitation": 12.0, "final_storage": 1.5},
        "closure_tolerance_relative": 1e-8,
    })
    assert budget.status == "pass"
    assert moisture_budget_from_provenance({"budget": {}}).status == "warning"


def test_hydrology_graph_checks_name_terminals_outlets_and_reach_cycles():
    graph = {
        "drainage_basins": [{"id": 1, "terminal_kind": "ocean"},
                            {"id": 2, "terminal_kind": "closed_lake"}],
        "lakes": [{"id": 7, "hydrologically_open": True,
                   "outlet": {"cell": 12}},
                  {"id": 8, "hydrologically_open": False, "outlet": None}],
        "river_reaches": [{"id": 1, "downstream_reach": 2},
                          {"id": 2, "downstream_reach": -1}],
    }
    assert basin_outlet_consistency(graph).status == "pass"
    graph["lakes"][1]["outlet"] = {"cell": 3}
    assert basin_outlet_consistency(graph).status == "error"
    graph["lakes"][1]["outlet"] = None
    graph["drainage_basins"].append({"id": 3, "terminal_kind": "mystery"})
    assert basin_outlet_consistency(graph).evidence["unknown_terminal_count"] == 1
    cyclic = {"river_reaches": [{"id": 1, "downstream_reach": 2},
                                {"id": 2, "downstream_reach": 1}]}
    assert reach_graph_consistency(cyclic).status == "error"
    dangling = {"river_reaches": [{"id": 1, "downstream_reach": 9}]}
    assert reach_graph_consistency(dangling).evidence["invalid_downstream_count"] == 1
    assert basin_outlet_consistency({"drainage_basins": [], "lakes": []}).status == "warning"


def test_saved_elevation_flow_check_warns_only_for_river_rises():
    elevation = np.array([[10.0, 5.0, 1.0]])
    receivers = np.array([[1, 2, -1]])
    land = np.ones((1, 3), dtype=bool)
    result = river_flow_against_saved_elevation(
        elevation, receivers, land=land, is_river=np.ones((1, 3), dtype=bool),
        exception_mask=np.zeros((1, 3), dtype=bool))
    assert result.status == "pass"
    uphill = river_flow_against_saved_elevation(
        np.array([[1.0, 5.0, 10.0]]), receivers, land=land,
        is_river=np.ones((1, 3), dtype=bool),
        exception_mask=np.zeros((1, 3), dtype=bool))
    assert uphill.status == "warning"
    assert uphill.evidence["river_violation_share"] == 1.0
    excused = river_flow_against_saved_elevation(
        np.array([[1.0, 5.0, 10.0]]), receivers, land=land,
        is_river=np.ones((1, 3), dtype=bool),
        exception_mask=np.ones((1, 3), dtype=bool))
    assert excused.status == "pass" and excused.evidence["violation_count"] == 0


def test_settlement_network_reports_components_not_failures():
    source = {
        "civilization": {
            "cradles": [{"index": 1, "row": 0, "col": 0},
                        {"index": 2, "row": 0, "col": 5}],
            "secondary": [{"index": 3, "row": 4, "col": 4}],
            "towns": [{"index": 9, "row": 9, "col": 9}],
        },
        "settlement": {
            "sea_lane_ends": [[{"index": 1}, {"index": 2}, 100.0]],
            "roads": [[[0, 5], [2, 5], [4, 4]]],
        },
    }
    linked = settlement_reachability(source, width=10)
    assert linked.status == "pass"
    assert linked.evidence["component_count"] == 1
    assert linked.evidence["towns_off_network"] == 1
    source["settlement"]["roads"] = []
    split = settlement_reachability(source, width=10)
    assert split.status == "warning"
    assert split.evidence["component_count"] == 2
    assert split.evidence["isolated_count"] == 1
    source["settlement"]["sea_lane_ends"] = [[{"index": 1}, {"index": 42}, 1.0]]
    assert settlement_reachability(source, width=10).status == "error"


def test_a_road_ending_at_a_town_is_a_spur_not_an_unsaved_settlement():
    # Seen on a generated world: the endpoint matcher searched towns while the
    # graph held only major settlements, so a cradle-to-town road was reported
    # as an edge to an unsaved settlement. The town was saved all along.
    source = {
        "civilization": {
            "cradles": [{"index": 1, "row": 0, "col": 0}],
            "secondary": [{"index": 3, "row": 4, "col": 4}],
            "towns": [{"index": 9, "row": 9, "col": 9}],
        },
        "settlement": {
            "sea_lane_ends": [],
            "roads": [[[0, 0], [2, 2], [4, 4]], [[0, 0], [5, 5], [9, 9]]],
        },
    }
    nodes, edges = settlement_route_graph(source, width=10)
    assert nodes == ["cell:1", "cell:3"]
    assert edges == [("cell:1", "cell:3")], "the spur to the town is not an edge"
    result = settlement_reachability(source, width=10)
    assert result.status == "pass"
    assert result.evidence["invalid_edges"] == []
    assert result.evidence["towns_off_network"] == 1


def test_validate_saved_world_runs_every_family_on_the_fixture(tmp_path):
    world = build_professionalization_world(tmp_path)
    report = validate_saved_world(world)
    ids = {row["id"] for row in report["checks"]}
    assert {"archive.required_fields", "budget.moisture_sources",
            "hydrology.basin_outlets", "routes.connectivity"} <= ids
    legacy = next(row for row in report["checks"]
                  if row["id"] == "budget.moisture_sources")
    assert legacy["status"] == "warning"
    assert legacy["evidence"]["method"] == "legacy_ocean_fetch"
    assert report["kind"] == "atlas-saved-world-invariants"
    assert report["counts"]["pass"] >= 1
    with pytest.raises(FileNotFoundError):
        validate_saved_world(tmp_path / "missing")


def test_cli_accepts_a_world_folder(tmp_path, capsys):
    import validate_science

    world = build_professionalization_world(tmp_path)
    output = tmp_path / "report.json"
    code = validate_science.main(["--world", str(world), "--output", str(output)])
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["saved_world"]["world_dir"] == str(world)
    assert code in (0, 1)
    capsys.readouterr()
