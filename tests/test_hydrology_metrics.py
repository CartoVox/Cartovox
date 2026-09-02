"""Phase 8.3 — hydrology metrics measured before any river retuning."""

from __future__ import annotations

import json

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from world import hydrology_metrics as hm


def _reaches():
    # Two sources joining into one trunk: orders 1,1 -> 2; a third order-1
    # reach elsewhere feeding the trunk keeps the ratio at 3/1.
    return [
        {"id": 1, "stream_order": 1, "length_km": 40.0, "downstream_reach": 4,
         "start": {"cell": 0}, "end": {"cell": 1}},
        {"id": 2, "stream_order": 1, "length_km": 30.0, "downstream_reach": 4,
         "start": {"cell": 2}, "end": {"cell": 1}},
        {"id": 3, "stream_order": 1, "length_km": 10.0, "downstream_reach": 4,
         "start": {"cell": 3}, "end": {"cell": 1}},
        {"id": 4, "stream_order": 2, "length_km": 60.0, "downstream_reach": -1,
         "start": {"cell": 1}, "end": {"cell": 5}},
    ]


def test_stream_orders_and_bifurcation_ratio():
    orders = hm.stream_order_distribution(_reaches())
    assert orders["counts"] == {"1": 3, "2": 1}
    assert orders["maximum_order"] == 2
    assert orders["bifurcation_ratio_mean"] == pytest.approx(3.0)
    assert hm.stream_order_distribution([])["bifurcation_ratio_mean"] is None


def test_main_stem_follows_the_longest_chain_and_hack_fits_a_power_law():
    drainage = np.zeros(6)
    drainage[5] = 5000.0
    pairs = hm.main_stem_lengths(_reaches(), drainage)
    assert pairs == [(5000.0, 100.0)]  # 40 km source + 60 km trunk
    synthetic = [(float(area), 1.4 * area ** 0.6) for area in
                 (100, 250, 600, 1500, 4000, 9000, 20000, 50000, 120000)]
    fit = hm.hack_exponent(synthetic)
    assert fit["exponent"] == pytest.approx(0.6, abs=1e-6)
    assert fit["coefficient"] == pytest.approx(1.4, rel=1e-6)
    assert hm.hack_exponent(synthetic[:3])["exponent"] is None


def test_hypsometry_monotonicity_seasonal_closure_and_water_balance():
    elevation = np.array([np.linspace(100.0, 400.0, 8),
                          np.linspace(100.0, 250.0, 8)])
    basins = np.array([[0] * 8, [1] * 8])
    land = np.ones((2, 8), dtype=bool)
    hypsometry = hm.basin_hypsometry(elevation, basins, land, largest=2)
    assert hypsometry["mean"] == pytest.approx(0.5)
    assert hm.basin_hypsometry(elevation, basins, ~land)["mean"] is None

    flat = np.array([300.0, 250.0, 280.0, 260.0, 150.0, 50.0])
    monotonic = hm.reach_monotonicity(_reaches(), flat)
    assert monotonic["reach_count"] == 4
    assert monotonic["uphill_count"] == 0
    climbing = flat.copy()
    climbing[1] = 400.0
    assert hm.reach_monotonicity(_reaches(), climbing)["uphill_share"] == 0.75

    fields = {"discharge_mean_m3s": np.full((2, 2), 10.0)}
    for season in hm.SEASONS:
        fields[f"discharge_{season}_m3s"] = np.full((2, 2), 10.0)
    assert hm.seasonal_flow_closure(fields)["closure"] == 0.0
    fields["discharge_midsummer_m3s"] = np.full((2, 2), 30.0)
    assert hm.seasonal_flow_closure(fields)["closure"] == pytest.approx(0.5)
    assert hm.seasonal_flow_closure({})["closure"] is None

    balance_fields = {
        "land": np.ones((2, 4), dtype=bool),
        "runoff_annual_mm": np.full((2, 4), 500.0),
        "discharge_mean_m3s": np.zeros((2, 4)),
    }
    basins_rows = [{"terminal_kind": "ocean", "terminal_cell": 7}]
    balance = hm.water_balance(balance_fields, basins_rows, radius_km=1000.0)
    assert balance["ratio"] == 0.0 and balance["outlet_count"] == 1
    balance_fields["discharge_mean_m3s"][1, 3] = (
        balance["land_runoff_m3_per_year"] / (365.25 * 86400.0))
    assert hm.water_balance(balance_fields, basins_rows,
                            radius_km=1000.0)["ratio"] == pytest.approx(1.0)


def test_delta_placement_and_diagnosis_name_a_stage():
    land = np.ones((4, 6), dtype=bool)
    land[:, 5] = False
    placement = hm.delta_placement(
        [{"row": 1, "col": 4}, {"row": 2, "col": 1}], land)
    assert placement == {"count": 2, "coastal": 1, "coastal_share": 0.5}
    findings = hm.diagnose({
        "bifurcation_ratio_mean": 12.0, "hack_exponent": 0.55,
        "hypsometric_integral_mean": 0.3, "reach_uphill_share": 0.2,
        "seasonal_flow_closure": 0.0, "water_balance_ratio": 0.8,
        "delta_coastal_share": 0.5,
    })
    stages = {row["metric"]: row["stage"] for row in findings}
    assert stages == {
        "bifurcation_ratio_mean": "thresholding",
        "reach_uphill_share": "terrain conditioning",
        "delta_coastal_share": "display extraction",
    }
    assert hm.diagnose({}) == []


def test_saved_world_metrics_are_measured_without_writing(tmp_path):
    world = build_professionalization_world(tmp_path)
    before = sorted(path.name for path in world.iterdir())
    report = hm.hydrology_metrics(world)
    assert sorted(path.name for path in world.iterdir()) == before
    assert set(report["metrics"]) == set(hm.HYDROLOGY_METRIC_LABELS)
    assert report["scope"].startswith("Regional, non-CFD")
    assert report["reference_ranges"]["bifurcation_ratio_mean"] == [3.0, 5.0]
    assert isinstance(report["diagnosis"], list)
    json.dumps(report)
