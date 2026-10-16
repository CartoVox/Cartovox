"""A reach is sized by its own water: its path runs on to the confluence it
ends at, which is the next reach's first cell and already carries the water
of every reach meeting there (world/hydrology.py ``own_paths``)."""
import json
from dataclasses import replace

import numpy as np

from world import hydrology as H
from world.config import CONFIG
from world.lake_facts import saved_facts
from world.river_lines import _course_steps
from world.sphere import Grid

ROWS, COLUMNS = 13, 24


def forked_valley():
    """A trunk along row 6 draining west to the sea, joined at (6, 10) by a
    side valley from the north."""
    cfg = replace(CONFIG, width=COLUMNS, height=ROWS, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0., river_threshold_km2=60.)
    rows, cols = np.mgrid[0:ROWS, 0:COLUMNS]
    z = cols * 20. + np.abs(rows - 6) * 30. + 5.
    side = 12 * 20. + (6 - rows) * 12. + np.abs(cols - 12) * 45. + 5.
    z = np.where(rows < 6, np.minimum(z, side), z)
    z[:, :1] = -10.
    return H.Hydrology(Grid(COLUMNS, ROWS, cfg.radius_km), cfg, z, z > 0.,
                       np.full(z.shape, 6000.), np.full(z.shape, 15.)).run()


def test_a_tributary_is_sized_by_its_own_flow_not_the_trunk_below():
    model = forked_valley()
    q = model.discharge_mean_m3s.reshape(-1)
    land = model.land.reshape(-1)
    joining = [reach for reach in model.river_reaches if reach["downstream_reach"] >= 0]
    assert len(joining) == 2
    for reach in joining:
        path = np.asarray(reach["path"])
        own = path[:-1][land[path[:-1]]]
        assert reach["mean_discharge_m3s"] == float(q[own].max())
        assert reach["end_mean_discharge_m3s"] == float(q[own[-1]])
        # The confluence carries both branches; neither is measured there.
        assert float(q[path[-1]]) > 1.1 * reach["mean_discharge_m3s"]
        bankfull = max(reach["peak_discharge_m3s"], reach["mean_discharge_m3s"], 0.01)
        assert abs(reach["bankfull_width_m"] - 4.8 * bankfull ** 0.5) < 1e-6
    side, trunk = sorted(joining, key=lambda reach: reach["mean_discharge_m3s"])
    below = model.river_reaches[side["downstream_reach"]]
    assert below["mean_discharge_m3s"] > trunk["mean_discharge_m3s"] > side["mean_discharge_m3s"]
    # The confluence is drawn as the river below it.
    flat_width = model.channel_width_m.reshape(-1)
    assert flat_width[int(side["path"][-1])] == np.float32(below["bankfull_width_m"])


def test_own_paths_drop_only_a_shared_end_and_an_arms_branch_cell():
    reaches = [
        {"id": 0, "path": [0, 1, 2]},            # joins reach 2 at its first cell
        {"id": 1, "path": [5, 2]},               # joins reach 2 too
        {"id": 2, "path": [2, 3, 4]},            # runs to the sea
        {"id": 3, "path": [7, 8, 9]},            # meets reach 4 at a mouth
        {"id": 4, "path": [10, 9]},
        {"id": 5, "path": [3, 11, 12], "distributary_of": 2},
        {"id": 6, "path": [13]},
    ]
    own = {rid: cells.tolist() for rid, cells in H.own_paths(reaches).items()}
    assert own == {0: [0, 1], 1: [5], 2: [2, 3, 4], 3: [7, 8], 4: [10],
                   5: [11, 12], 6: [13]}


def test_a_confluence_counts_once_in_the_catchment_above():
    reaches = [{"id": 0, "path": [0, 1, 4], "upstream_reaches": []},
               {"id": 1, "path": [2, 3, 4], "upstream_reaches": []},
               {"id": 2, "path": [4, 5], "upstream_reaches": [0, 1]}]
    elevation = np.array([900, 600, 800, 500, 300, 100], dtype=float)
    temperature = np.array([2, 4, 3, 5, 30, 8], dtype=float)
    ice = np.zeros(6)
    above = H.upstream_catchment(reaches, elevation, temperature, ice)
    assert abs(above[2]["temperature_c"] - temperature.mean()) < 1e-9
    assert abs(above[0]["temperature_c"] - 3.0) < 1e-9


def test_readers_name_a_confluence_for_the_river_below(tmp_path):
    graph = {"river_reaches": [
        {"id": 0, "cells": [0, 1, 4], "downstream_reach": 2, "river_course": 7},
        {"id": 1, "cells": [2, 3, 4], "downstream_reach": 2, "river_course": 3},
        {"id": 2, "cells": [4, 5], "downstream_reach": -1, "river_course": 3},
    ]}
    _steps, ranks = _course_steps(graph)
    assert ranks == {0: 7, 1: 7, 2: 3, 3: 3, 4: 3, 5: 3}
    (tmp_path / "hydrology_graph.json").write_text(json.dumps(graph), encoding="utf-8")
    assert saved_facts(str(tmp_path))["river_cells"] == ranks
