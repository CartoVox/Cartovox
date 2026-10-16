"""Phase 9.9 — reversible sea-level scenarios remain separate from canon."""

from io import BytesIO
import json

import numpy as np
from PIL import Image
import pytest

from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.map_catalog import build_map_catalog
from world.sea_level_scenario import (
    scenario_fields,
    scenario_metrics,
    spherical_cell_areas_km2,
)


def _saved_world(path):
    elevation = np.array([
        [-500.0, -80.0, 15.0, 400.0],
        [-500.0, -80.0, 15.0, 400.0],
    ], dtype=np.float32)
    land = np.array([
        [False, False, True, True],
        [False, False, True, True],
    ])
    np.savez_compressed(path / "world_data.npz", elevation=elevation, land=land)
    (path / "world_config.json").write_text(json.dumps({
        "width": 4, "height": 2, "radius_km": 1000.0,
    }), encoding="utf-8")
    return elevation, land


def test_scenarios_are_monotonic_from_the_saved_canonical_mask():
    elevation = np.array([[-200.0, -40.0, 10.0, 300.0]])
    canonical = np.array([[False, False, True, True]])

    lower = scenario_fields(elevation, canonical, -50)
    higher = scenario_fields(elevation, canonical, 20)
    canon = scenario_fields(elevation, canonical, 0)

    assert np.array_equal(canon["scenario_land"], canonical)
    assert np.array_equal(lower["scenario_land"], [[False, True, True, True]])
    assert np.array_equal(higher["scenario_land"], [[False, False, False, True]])
    assert not np.shares_memory(canon["scenario_land"], canonical)
    assert np.array_equal(canonical, [[False, False, True, True]])


def test_area_evidence_uses_spherical_cells_and_reports_no_canonical_mutation():
    elevation = np.array([[-200.0, -40.0, 10.0, 300.0]])
    canonical = np.array([[False, False, True, True]])
    areas = spherical_cell_areas_km2((18, 36), 1000.0)
    assert np.sum(areas) == pytest.approx(4.0 * np.pi * 1_000_000.0)

    lower = scenario_metrics(elevation, canonical, -50, radius_km=1000.0)
    higher = scenario_metrics(elevation, canonical, 20, radius_km=1000.0)
    assert lower["exposed_area_km2"] > 0
    assert lower["submerged_area_km2"] == 0
    assert higher["submerged_area_km2"] > 0
    assert higher["exposed_area_km2"] == 0
    assert lower["canonical_world_changed"] is False
    assert lower["downstream_systems_resimulated"] is False


def test_catalog_and_renderer_expose_a_bounded_parameterized_scenario(tmp_path):
    _saved_world(tmp_path)
    spec = dynamic_map_spec(str(tmp_path), "sea_level_scenario")
    assert spec["mode"] == "variants"
    assert [row["key"] for row in spec["variants"]] == [
        "scenario_coastline", "coastline_change", "relative_elevation"]
    parameter = spec["parameters"][0]
    assert parameter["key"] == "sea_level_delta"
    assert parameter["default"] == "0"
    assert {row["key"] for row in parameter["options"]} == {
        "-200", "-100", "-50", "-20", "0", "20", "50", "100", "200"}
    assert all(len(row["metrics"]) == 3 for row in parameter["options"])
    assert spec["scenario_contract"] == {
        "canonical_sea_level_delta_m": 0,
        "canonical_world_changed": False,
        "revisions_changed": False,
        "downstream_systems_resimulated": False,
        "adoption_workflow": (
            "Use Terrain Sculptor and Review & re-simulate to make a "
            "deliberate canonical terrain change."
        ),
    }

    lower = np.asarray(Image.open(BytesIO(render_dynamic_map(
        str(tmp_path), "sea_level_scenario", sea_level_delta="-100",
        scale=2))).convert("RGB"))
    higher = np.asarray(Image.open(BytesIO(render_dynamic_map(
        str(tmp_path), "sea_level_scenario", sea_level_delta="100",
        scale=2))).convert("RGB"))
    assert lower.shape[:2] == (4, 8)
    assert not np.array_equal(lower, higher)
    with pytest.raises(ValueError, match="sea_level_delta must be one of"):
        render_dynamic_map(
            str(tmp_path), "sea_level_scenario", sea_level_delta="10")

    view = next(row for row in build_map_catalog(
        "scenario_world", str(tmp_path))["views"]
        if row["id"] == "sea_level_scenario")
    assert view["available"] is True
    assert view["contract"]["evidence"]["primary_class"] == "scenario"
    assert view["contract"]["source"]["fields"] == [
        {"id": "elevation", "unit": "m"},
        {"id": "land", "unit": "boolean mask"},
    ]
    assert "sea_level_delta" in view["contract"]["cache"]["key"]["inputs"]
