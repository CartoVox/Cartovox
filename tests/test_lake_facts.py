"""Saved lake and closed-hollow budgets for one inspected cell."""
import json
import os

import pytest

from world.lake_facts import saved_facts


def write(root, *, inflow=3.0e9, year_days=400.0):
    graph = {
        "lake_routing": {"model_version": 2, "seconds_per_year": year_days * 86400.0,
                         "terminal_hollow_records": [
                             {"hierarchy_node": 9, "pit": 41, "shoreline_cells": [41, 42],
                              "shoreline_fraction": 0.5, "wet_area_km2": 120.0,
                              "inflow_m3yr": 1.0e8, "outflow_m3yr": 0.0, "kind": "playa"}]},
        "lakes": [{"id": 0, "hydrologically_open": True, "area_km2": 900.0, "volume_km3": 4.0,
                   "residence_time_years": 2.0,
                   "outlet": {"cell": 7, "latitude": 1.5, "longitude": 2.5},
                   "annual_water_balance_m3": {"inflow": inflow, "direct_precipitation": 1.0e8,
                                               "evaporation": 5.0e8, "seepage": 1.0e8,
                                               "outflow": inflow - 5.0e8, "storage_change": 0.0},
                   "routing": {"level_basis": "saddle", "shoreline_fraction": 1.0}}],
    }
    (root / "hydrology_graph.json").write_text(json.dumps(graph), encoding="utf-8")
    (root / "world_config.json").write_text(json.dumps({"year_length_days": year_days}),
                                           encoding="utf-8")


def test_rates_use_the_worlds_year_and_hollows_are_found_by_cell(tmp_path):
    write(tmp_path)
    facts = saved_facts(str(tmp_path))
    year = 400.0 * 86400.0
    lake = facts["lakes"][0]
    assert lake["spills"] and lake["level_basis"] == "saddle"
    assert lake["inflow_m3s"] == pytest.approx(3.0e9 / year)
    assert lake["outflow_m3s"] == pytest.approx(2.5e9 / year)
    assert lake["outlet"] == {"latitude": 1.5, "longitude": 2.5}
    for cell in (41, 42):
        assert facts["hollows"][cell]["kind"] == "playa"
        assert facts["hollows"][cell]["wet_share"] == 0.5
    assert 43 not in facts["hollows"]


def test_a_replaced_graph_is_read_again_and_a_missing_one_is_empty(tmp_path):
    write(tmp_path)
    first = saved_facts(str(tmp_path))["lakes"][0]["inflow_m3s"]
    write(tmp_path, inflow=6.0e9)
    os.utime(tmp_path / "hydrology_graph.json", ns=(1, 2))
    assert saved_facts(str(tmp_path))["lakes"][0]["inflow_m3s"] == pytest.approx(2 * first)
    assert saved_facts(str(tmp_path / "absent")) == {"lakes": {}, "hollows": {}, "river_cells": {}}


def test_each_channel_cell_names_the_river_its_water_runs_in(tmp_path):
    """Reaches carry the rank of the named river they belong to (world/
    river_courses); a cell above a lake the river crosses is the same river."""
    write(tmp_path)
    graph = json.loads((tmp_path / "hydrology_graph.json").read_text(encoding="utf-8"))
    graph["river_reaches"] = [{"id": 0, "cells": [3, 4, 5], "river_course": 2},
                              {"id": 1, "cells": [5, 6], "river_course": 2},
                              {"id": 2, "cells": [9, 10], "river_course": 0}]
    (tmp_path / "hydrology_graph.json").write_text(json.dumps(graph), encoding="utf-8")
    os.utime(tmp_path / "hydrology_graph.json", ns=(3, 4))
    assert saved_facts(str(tmp_path))["river_cells"] == {3: 2, 4: 2, 5: 2, 6: 2}
