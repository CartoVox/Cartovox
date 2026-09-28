"""The health report asks the validator's river-network questions.

``validate_science.py --world`` measured uphill reaches and bifurcation
ratios for a while, and the documentation called them warning-level, but
``simulation_health.json`` never consulted the module: a world whose rivers
climbed hills scored 100 with zero warnings.
"""

from dataclasses import replace

import numpy as np

from world.config import CONFIG
from world.health import build_simulation_health, build_saved_simulation_health
from world.hydrology_metrics import network_form_metrics
from world.manifest import atomic_savez_compressed, atomic_write_json
from world.sphere import Grid


W, H = 80, 20


def _network(*, uphill: int = 0, branching: int = 4, basins: int = 1):
    """A dendritic tree with a Horton ratio of exactly ``branching``:
    ``branching`` first-order reaches into each of ``branching`` second-order
    trunks, all into one third-order stem. Cells run along row 5 from column
    10, which is land in the fixture below, so the elevation field can raise
    the end of ``uphill`` reaches without touching the ocean. ``basins``
    repeats the tree on the rows below: the Tokunaga ratio is only read once
    five streams reach order three."""
    reaches = []
    next_id = 0
    cell = 5 * W + 10

    def add(order, downstream, length):
        nonlocal next_id, cell
        start, end = cell, cell + 1
        cell += 2
        reaches.append({"id": next_id, "start": start, "end": end,
                        "stream_order": order, "downstream_reach": downstream,
                        "length_km": length})
        next_id += 1
        return next_id - 1

    for basin in range(basins):
        cell = (5 + basin) * W + 10
        stem = add(3, -1, 120.0)
        for _trunk in range(branching):
            trunk = add(2, stem, 60.0)
            for _leaf in range(branching):
                add(1, trunk, 20.0)
        assert cell < (6 + basin) * W, "each synthetic basin must stay on its row"
    # Land east of column 8, ocean to the west, as the health fixture has it.
    _yy, xx = np.mgrid[:H, :W]
    land = xx >= 8
    elevation = np.where(land, 300.0, -3500.0)
    # Raise the end cell of the first `uphill` first-order reaches.
    raised = 0
    for reach in reaches:
        if reach["stream_order"] == 1 and raised < uphill:
            elevation.flat[reach["end"]] = 900.0
            raised += 1
    drainage = np.where(land, 4000.0, 0.0)
    return reaches, elevation, land, drainage


def _report(reaches, elevation, land, drainage):
    grid = Grid(W, H, CONFIG.radius_km)
    cfg = replace(CONFIG, width=W, height=H, target_ice_fraction=-1.0)
    arrays = {
        "temp_annual": np.full((H, W), 14.0), "temp_warmest": np.full((H, W), 24.0),
        "temp_coldest": np.full((H, W), 4.0), "precip_annual": np.full((H, W), 1000.0),
        "drainage_km2": drainage, "is_river": land & (np.arange(W)[None, :] == 20),
        "lake": np.zeros((H, W), bool), "salt_pan": np.zeros((H, W), bool),
        "ice_fraction": np.zeros((H, W)),
    }
    return build_simulation_health(
        grid, cfg, elevation=elevation, land=land, arrays=arrays,
        river_reaches=reaches)


def _check(report, check_id):
    return next(item for item in report["checks"] if item["id"] == check_id)


def test_a_dendritic_network_passes_and_states_its_ratio():
    reaches, elevation, land, drainage = _network(branching=4, basins=5)
    report = _report(reaches, elevation, land, drainage)
    descend = _check(report, "hydrology.reach_monotonicity")
    assert descend["status"] == "pass"
    assert descend["evidence"]["uphill_count"] == 0
    form = _check(report, "hydrology.network_form")
    assert form["status"] == "pass"
    # Two side tributaries per stream on top of the two that start it: 2 + 2.
    assert abs(form["evidence"]["bifurcation_ratio_tokunaga"] - 4.0) < 1e-6
    assert abs(form["evidence"]["bifurcation_ratio_basin_median"] - 4.0) < 1e-6
    assert form["evidence"]["reference_range"] == [3.0, 5.0]
    # Hack's exponent is reported, never scored.
    assert all(item["score_effect"] == 0 for item in report["checks"]
               if item["id"] == "hydrology.hack_exponent")


def test_rivers_climbing_hills_are_a_scored_warning():
    reaches, elevation, land, drainage = _network(uphill=3)
    report = _report(reaches, elevation, land, drainage)
    descend = _check(report, "hydrology.reach_monotonicity")
    assert descend["status"] == "warning"
    assert descend["title"] == "Some river reaches flow uphill on the delivered terrain"
    assert descend["evidence"]["uphill_count"] == 3
    assert descend["affected_share"] > 0.05
    assert descend["evidence"]["maximum_rise_m"] == 600.0
    assert descend["score_effect"] < 0
    baseline = _report(*_network(uphill=0))
    assert report["score"] < baseline["score"]


def test_a_network_outside_the_dendritic_band_is_a_scored_warning():
    reaches, elevation, land, drainage = _network(branching=2, basins=5)
    report = _report(reaches, elevation, land, drainage)
    form = _check(report, "hydrology.network_form")
    assert form["status"] == "warning"
    # A binary tree: no side tributaries at all.
    assert abs(form["evidence"]["bifurcation_ratio_tokunaga"] - 2.0) < 1e-6
    assert abs(form["evidence"]["bifurcation_ratio_basin_median"] - 2.0) < 1e-6
    assert "dendritic" in form["title"]


def test_without_reaches_the_network_checks_are_skipped_not_guessed():
    reaches, elevation, land, drainage = _network()
    report = _report([], elevation, land, drainage)
    ids = {item["id"] for item in report["checks"]}
    assert "hydrology.reach_monotonicity" not in ids
    assert "hydrology.network_form" not in ids
    # One third-order stream is too few to read side-branching from.
    few = {item["id"] for item in _report(*_network(basins=4))["checks"]}
    assert "hydrology.reach_monotonicity" in few
    assert "hydrology.network_form" not in few


def test_the_health_report_and_the_validator_measure_the_same_numbers():
    reaches, elevation, land, drainage = _network(uphill=2, branching=3, basins=5)
    report = _report(reaches, elevation, land, drainage)
    form = network_form_metrics(reaches, elevation=elevation, drainage_km2=drainage,
                                radius_km=CONFIG.radius_km)
    descend = _check(report, "hydrology.reach_monotonicity")
    assert descend["evidence"]["uphill_share"] == round(
        form["metrics"]["reach_uphill_share"], 6)
    branching = _check(report, "hydrology.network_form")
    assert branching["evidence"]["bifurcation_ratio_basin_median"] == round(
        form["metrics"]["bifurcation_ratio_basin_median"], 4)
    assert branching["evidence"]["bifurcation_ratio_tokunaga"] == round(
        form["metrics"]["bifurcation_ratio_tokunaga"], 4)


def test_a_saved_world_is_inspected_from_its_river_graph(tmp_path):
    reaches, elevation, land, drainage = _network(uphill=3)
    atomic_savez_compressed(str(tmp_path / "world_data.npz"),
                            elevation=elevation.astype(np.float32), land=land,
                            drainage_km2=drainage.astype(np.float32))
    atomic_write_json(str(tmp_path / "world_config.json"),
                      {"width": W, "height": H, "seed": 1})
    graph_reaches = [dict(reach, start={"cell": reach["start"]},
                          end={"cell": reach["end"]}) for reach in reaches]
    atomic_write_json(str(tmp_path / "hydrology_graph.json"),
                      {"river_reaches": graph_reaches})
    report = build_saved_simulation_health(str(tmp_path))
    descend = _check(report, "hydrology.reach_monotonicity")
    assert descend["status"] == "warning"
    assert descend["evidence"]["uphill_count"] == 3


def _lake(basin_id, is_open, regime, outlet):
    from types import SimpleNamespace
    # A balanced budget, so the lake checks this fixture also passes through stay quiet.
    return SimpleNamespace(basin_id=basin_id, hydrologically_open=is_open, regime=regime, outlet_cell=outlet,
                           inflow_m3yr=1.0e9, precipitation_m3yr=0.0, evaporation_m3yr=0.0 if is_open else 1.0e9,
                           seepage_m3yr=0.0, outflow_m3yr=1.0e9 if is_open else 0.0, storage_change_m3yr=0.0)


def _closed_hydrology(sinks):
    """Stand-in hydrology: closed lakes over depressions of the given (cells, depth)."""
    from types import SimpleNamespace
    basins, lakes = [], []
    for index, (cells, depth, regime) in enumerate(sinks):
        pit = 7 * W + 12 + index * 4
        basins.append(SimpleNamespace(id=index, cells=np.arange(pit, pit + cells), pit=pit,
                                      maximum_depth_m=depth))
        lakes.append(_lake(index, False, regime, -1))
    lakes.append(_lake(99, True, "open", 5 * W + 30))
    return SimpleNamespace(conditioning=SimpleNamespace(basins=basins), lake_nodes=lakes)


def _closed_report(hydrology):
    grid = Grid(W, H, 6371.0)
    _yy, xx = np.mgrid[:H, :W]
    land = xx >= 8
    report = build_simulation_health(grid, replace(CONFIG, width=W, height=H),
                                     elevation=np.where(land, 300.0, -3500.0), land=land,
                                     hydrology=hydrology)
    return grid, next((c for c in report["checks"] if c["id"] == "hydrology.closed_basins"), None)


def test_closed_basins_are_told_apart_by_shape_as_information():
    grid, check = _closed_report(_closed_hydrology(
        [(1, 420.0, "seasonal_salt_pan"), (2, 900.0, "seasonal_salt_pan"),
         (3, 260.0, "closed_saline"), (40, 180.0, "closed_saline")]))
    assert check["status"] == "info" and check["score_effect"] == 0
    evidence = check["evidence"]
    assert (evidence["closed_basins"], evidence["broad_basins"], evidence["pits"]) == (4, 1, 3)
    assert evidence["pit_depth_median_m"] == 420 and evidence["pit_depth_max_m"] == 900
    assert evidence["regimes"] == {"closed_saline": 2, "seasonal_salt_pan": 2}
    assert "1 broad sink and 3 pits of one to three cells, 420 m deep at the median" in check["message"]
    assert "hydro_breach_max_depth_m (now 95 m); 660 m would breach about three in four, and the broad sink with it." \
        in check["suggested_action"]
    # The deepest pit is where the report points.
    assert (check["location"]["row"], check["location"]["column"]) == divmod(7 * W + 12 + 4, W)


def test_broad_sinks_alone_are_reported_without_a_lever_and_no_lakes_no_check():
    _grid, check = _closed_report(_closed_hydrology([(40, 180.0, "closed_saline")]))
    assert check["message"] == "1 closed basin ends in a lake or salt pan, a broad sink."
    assert check["recommended_action"] == "" and "location" not in check
    _grid, none = _closed_report(None)
    assert none is None


def test_the_report_says_the_ice_has_no_isostatic_adjustment():
    grid = Grid(W, H, 6371.0)
    _yy, xx = np.mgrid[:H, :W]
    land = xx >= 8
    report = build_simulation_health(grid, replace(CONFIG, width=W, height=H),
                                     elevation=np.where(land, 300.0, -3500.0), land=land)
    glaciation = next(row for row in report["model_scope"] if row["system"] == "Glaciation")
    assert "No glacial isostatic adjustment" in glaciation["limit"]
    assert "Deep Time" in glaciation["limit"]
