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


def test_rivers_sharing_a_mouth_cell_keep_their_own_basin_areas():
    # A drowned confluence: the trunk and its tributary now reach the sea in
    # the same cell, which holds both basins' drainage. Each keeps its own.
    reaches = [
        {"id": 1, "length_km": 900.0, "downstream_reach": -1,
         "cells": [0, 1, 2], "start": {"cell": 0}, "end": {"cell": 2}},
        {"id": 2, "length_km": 120.0, "downstream_reach": -1,
         "cells": [3, 2], "start": {"cell": 3}, "end": {"cell": 2}},
        {"id": 3, "length_km": 300.0, "downstream_reach": -1,
         "cells": [4, 5], "start": {"cell": 4}, "end": {"cell": 5}},
    ]
    drainage = np.array([100.0, 4800.0, 5300.0, 400.0, 50.0, 700.0])
    assert sorted(hm.main_stem_lengths(reaches, drainage)) == [
        (400.0, 120.0), (700.0, 300.0), (4800.0, 900.0)]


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

    land = np.ones((2, 4), dtype=bool)
    land[:, 3] = False
    balance_fields = {
        "land": land,
        "runoff_annual_mm": np.where(land, 500.0, 0.0),
        "discharge_mean_m3s": np.zeros((2, 4)),
    }
    basins_rows = [{"terminal_kind": "ocean", "terminal_cell": 7}]
    balance = hm.water_balance(balance_fields, basins_rows, radius_km=1000.0)
    assert balance["ratio"] == 0.0 and balance["outlet_count"] == 1
    # Split hillslope flow enters the sea at two cells; only one is the
    # channel tree's basin terminal. All water entering the sea counts.
    half = balance["land_runoff_m3_per_year"] / (365.25 * 86400.0) / 2
    balance_fields["discharge_mean_m3s"][0, 3] = half
    balance_fields["discharge_mean_m3s"][1, 3] = half
    whole = hm.water_balance(balance_fields, basins_rows, radius_km=1000.0)
    assert whole["ratio"] == pytest.approx(1.0)
    assert whole["basin_outlet_m3_per_year"] == pytest.approx(whole["ocean_outlet_m3_per_year"] / 2)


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


@pytest.mark.parametrize('source,summary,expected,count,origin', [
    ({'hydrology': {'deltas': [{'row': 1, 'col': 4}]}},
     {'deltas': [{'row': 2, 'col': 1}]}, 1.0, 1, 'atlas_source'),
    ({}, {'deltas': [{'row': 1, 'col': 4}, {'row': 2, 'col': 1}]},
     0.5, 2, 'world_summary'),
    ({'hydrology': []}, {'deltas': [{'row': 1, 'col': 4}]},
     1.0, 1, 'world_summary'),
    ({'hydrology': {'deltas': [{'row': None, 'col': 4}]}},
     {'deltas': [{'row': 1, 'col': 4}]}, 1.0, 1, 'world_summary'),
    ({'hydrology': {'deltas': []}}, {'deltas': [{'row': 1, 'col': 4}]},
     None, 0, 'atlas_source'),
    ({'hydrology': {'deltas': [{'row': 10**1000, 'col': 4}]}},
     {'deltas': [{'row': 1, 'col': 4}]}, 1.0, 1, 'world_summary'),
    ({'hydrology': {'deltas': [{'row': 1, 'col': 10**1000}]}},
     {'deltas': [{'row': 1, 'col': 4}]}, 1.0, 1, 'world_summary'),
    ({}, {}, None, None, None),
])
def test_saved_delta_diagnostics_use_real_atlas_or_summary_positions_without_writes(
        tmp_path, source, summary, expected, count, origin):
    land = np.ones((4, 6), dtype=bool)
    land[:, 5] = False
    np.savez(tmp_path / 'world_data.npz', land=land)
    (tmp_path / 'atlas_source.json').write_text(json.dumps(source))
    (tmp_path / 'world_summary.json').write_text(json.dumps(summary))
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    report = hm.hydrology_metrics(tmp_path)
    assert report['metrics']['delta_coastal_share'] == expected
    assert report['detail']['deltas']['count'] == count
    assert report['detail']['deltas']['source'] == origin
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


@pytest.mark.parametrize('records', [
    'not records', [{'lat': 0, 'lon': 0}], [None],
    [{'row': 1.5, 'col': 4}], [{'row': True, 'col': 4}],
    [{'row': 4, 'col': 4}], [{'row': 1, 'col': -1}],
    [{'row': float('nan'), 'col': 4}],
    [{'row': 10**1000, 'col': 4}], [{'row': 1, 'col': 10**1000}],
    [{'row': -(10**1000), 'col': 4}],
])
def test_malformed_delta_positions_are_unavailable_not_invented(tmp_path, records):
    np.savez(tmp_path / 'world_data.npz', land=np.ones((4, 6), dtype=bool))
    (tmp_path / 'world_summary.json').write_text(json.dumps({'deltas': records}))
    report = hm.hydrology_metrics(tmp_path)
    assert report['metrics']['delta_coastal_share'] is None
    assert report['detail']['deltas']['count'] is None


def test_basin_bifurcation_is_measured_within_one_network():
    from world.hydrology_metrics import (basin_bifurcation,
                                         horton_bifurcation_ratio,
                                         terminal_reach_of)

    # A textbook network: 27 first-order, 9 second, 3 third, 1 fourth -> Rb 3.
    reaches = []
    next_id = 0

    def add(order, downstream):
        nonlocal next_id
        next_id += 1
        reaches.append({"id": next_id, "stream_order": order,
                        "downstream_reach": downstream})
        return next_id

    trunk = add(4, None)
    for _ in range(3):
        third = add(3, trunk)
        for _ in range(3):
            second = add(2, third)
            for _ in range(3):
                add(1, second)
    # Plus five separate coastal basins that stop at order two.
    for _ in range(5):
        mouth = add(2, None)
        add(1, mouth)
        add(1, mouth)
    terminal = terminal_reach_of(reaches)
    assert terminal[2] == trunk and terminal[next_id] == next_id - 2
    result = basin_bifurcation(reaches)
    assert result["basin_count"] == 6
    assert result["basins_with_three_orders"] == 1
    assert result["median"] == pytest.approx(3.0)
    assert horton_bifurcation_ratio({1: 4, 2: 2}) is None
    assert horton_bifurcation_ratio({1: 16, 2: 4, 3: 1}) == pytest.approx(4.0)


def test_every_band_names_its_source_and_every_metric_has_a_band_or_a_reason():
    assert set(hm.REFERENCE_SOURCES) == set(hm.REFERENCE_RANGES)
    assert set(hm.REFERENCE_RANGES) | set(hm.UNBANDED) == set(hm.HYDROLOGY_METRIC_LABELS)
    assert not set(hm.REFERENCE_RANGES) & set(hm.UNBANDED)
    assert all(text.strip() for text in [*hm.REFERENCE_SOURCES.values(), *hm.UNBANDED.values()])


def _tokunaga_tree(order, a, c):
    """A deterministic Tokunaga tree as saved reach records: every stream of
    order k starts where two order k-1 streams meet and takes a * c**(j-1)
    side tributaries of order k-j along its length. Only ``downstream_reach``
    links are given, as the health report's live reaches carry them."""
    reaches = []

    def add(order_, upstream):
        reach_id = len(reaches)
        reaches.append({"id": reach_id, "stream_order": order_,
                        "downstream_reach": -1})
        for value in upstream:
            reaches[value]["downstream_reach"] = reach_id
        return reach_id

    def stream(k):
        if k == 1:
            return add(1, [])
        last = add(k, [stream(k - 1), stream(k - 1)])
        sides = sorted((j for j in range(1, k)
                        for _ in range(round(a * c ** (k - j - 1)))), reverse=True)
        for j in sides:
            last = add(k, [last, stream(j)])
        return last

    stream(order)
    return reaches


@pytest.mark.parametrize("a, c, expected", [
    (1, 2, 4.0), (1, 3, 3.0 + 3 ** 0.5), (2, 2, 3.0 + 5 ** 0.5), (3, 0, 5.0)])
def test_the_tokunaga_ratio_is_exact_on_self_similar_trees(a, c, expected):
    assert hm.tokunaga_ratio(a, c) == pytest.approx(expected)
    for order in (5, 6):
        branching = hm.tokunaga_branching(_tokunaga_tree(order, a, c))
        assert branching["a"] == pytest.approx(a)
        assert branching["ratio"] == pytest.approx(expected)


def test_the_per_basin_fit_reads_a_perfect_network_low_on_small_basins():
    # The reason the Tokunaga ratio is the one judged: a network whose stream
    # counts fall by exactly four per order in the large-basin limit reads 3.3
    # through the per-basin fit at order three, 3.5 at order four, because the
    # fit runs through the outlet order, where the count is one by definition.
    readings = [hm.basin_bifurcation(_tokunaga_tree(order, 1, 2))["median"]
                for order in (3, 4, 5, 6)]
    assert readings == pytest.approx([3.317, 3.519, 3.650, 3.735], abs=1e-3)
    assert readings == sorted(readings) and readings[-1] < 4.0


def test_tokunaga_branching_edge_cases():
    # A binary tree has no side tributaries and halves its streams per order.
    binary = hm.tokunaga_branching(_tokunaga_tree(5, 0, 0))
    assert (binary["a"], binary["ratio"]) == (0.0, 2.0)
    # Fewer than three orders leaves T2 undefined: no ratio, not a guess.
    assert hm.tokunaga_branching(_reaches())["ratio"] is None
    # Nor is T2 read from too few third-order streams: an order-4 tree of
    # this shape has four of them (three of order three, the trunk).
    few = hm.tokunaga_branching(_tokunaga_tree(4, 1, 2))
    assert few["streams"] == {"1": 43, "2": 11, "3": 3, "4": 1}
    assert few["enough_streams"] is False and few["ratio"] is None
    assert hm.tokunaga_branching([])["ratio"] is None
    # A junction raising the order spends its two highest inflows starting the
    # new stream; the third order-1 reach into the order-2 trunk joins from the
    # side, as in the textbook fixture above.
    assert hm.tokunaga_branching(_reaches())["side_tributaries"] == {"1": 1}


def test_diagnosis_names_the_terrain_for_out_of_band_side_branching():
    findings = hm.diagnose({"bifurcation_ratio_tokunaga": 2.4,
                            "bifurcation_ratio_mean": 9.0})
    assert [(row["metric"], row["stage"]) for row in findings] == [
        ("bifurcation_ratio_tokunaga", "terrain conditioning")]
    scope = hm.diagnose({"bifurcation_ratio_tokunaga": 3.8,
                         "bifurcation_ratio_mean": 9.0})
    assert [(row["metric"], row["stage"]) for row in scope] == [
        ("bifurcation_ratio_mean", "measurement scope")]
    assert "bifurcation_ratio_basin_median" in hm.UNBANDED


def test_water_balance_uses_the_worlds_own_year():
    land = np.ones((2, 4), dtype=bool)
    land[:, 3] = False
    fields = {"land": land, "runoff_annual_mm": np.where(land, 500.0, 0.0),
              "discharge_mean_m3s": np.zeros((2, 4))}
    year = 435.5 * 86400.0          # a longer year than Earth's
    runoff = hm.water_balance(fields, [], radius_km=1000.0)["land_runoff_m3_per_year"]
    fields["discharge_mean_m3s"][0, 3] = runoff / year
    assert hm.water_balance(fields, [], radius_km=1000.0,
                            seconds_per_year=year)["ratio"] == pytest.approx(1.0)
    earth = hm.water_balance(fields, [], radius_km=1000.0)["ratio"]
    assert earth == pytest.approx(365.25 / 435.5)
