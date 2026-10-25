"""Adding and removing one branch of a river (world/river_branches.py).

The 36x18 world of tests/test_river_course_move.py: one valley draining west
along row 9 to the sea, with a side valley from the north-east joining it at
column 15, under that file's equatorial rainforest year (its
``RAIN_MM`` at ``TEMPERATURE_C``).
"""
from dataclasses import replace

import numpy as np
import pytest

from world import river_branches
from world.config import CONFIG
from world.feature_edits import (apply_hydrology_feature_removals,
                                 configure_hydrology_feature_removals)
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.lake_validation import check_lake_routing
from world.sphere import Grid
from test_river_course_move import RAIN_MM, TEMPERATURE_C

W, H = 36, 18
CFG = replace(CONFIG, width=W, height=H, radius_km=400., erosion_passes=0)
GRID = Grid(W, H, CFG.radius_km)


@pytest.fixture(autouse=True)
def _rivers_stay_in_the_laid_valley(monkeypatch):
    """The valley's sides rise 8 m a cell against its 30 m fall, gentle enough
    that the relief the terrain does not carry (world/channel_wander.py)
    swings the river out of it on this 70 km grid. These tests read the
    course the valley lays, so the swing is switched off here."""
    from world import channel_wander
    monkeypatch.setattr(channel_wander, "MIN_CELLS_PER_WAVE", float("inf"))


def _lon(column):
    return (column + .5) / W * 360. - 180.


def _lat(row):
    return 90. - (row + .5) / H * 180.


def _terrain():
    rows, columns = np.mgrid[0:H, 0:W]
    z = columns * 30. + 8. * np.abs(rows - 9) + .01 * rows
    z[:, 0] = -50.
    for row in range(1, 9):
        z[row, 25 - row] -= 20.
        z[row, 26 - row] -= 10.
        z[row - 1, 25 - row] -= 10.
    return z


def _run(operations):
    z = _terrain()
    hyd = Hydrology(GRID, CFG, z, z > 0., np.full(z.shape, RAIN_MM),
                    np.full(z.shape, TEMPERATURE_C))
    configure_hydrology_feature_removals(GRID, hyd, operations)
    hyd.run()
    return hyd, apply_hydrology_feature_removals(GRID, hyd, operations)


def _removal(row, column):
    return {"id": "edit_branch_0001", "domain": "hydrology", "feature_type": "river",
            "action": "remove_branch", "lon": _lon(column), "lat": _lat(row)}


def _audit(hyd):
    fields = hyd.export_fields() | dict(land=hyd.land, elevation=hyd.elev)
    return check_lake_routing(fields, build_hydrology_graph(hyd), radius_km=CFG.radius_km)


def test_removing_a_branch_takes_its_channels_and_keeps_its_water():
    base, _ = _run([])
    side = 4 * W + 20
    assert base.is_river.reshape(-1)[side]
    hyd, (row,) = _run([_removal(4, 20)])
    assert row["status"] == "applied" and row["affected_cells"] > 3
    river = hyd.is_river.reshape(-1)
    before = base.is_river.reshape(-1)
    gone = before & ~river
    # The side valley's channel, from its head to the junction, and nothing
    # of the main river.
    assert not river[side]
    main = [9 * W + column for column in range(1, 30) if column != 16] + [8 * W + 16]
    assert river[main].all()
    assert gone.sum() == row["affected_cells"]
    # The ground and the water are as they were: only the channel is gone.
    np.testing.assert_array_equal(hyd.elev, base.elev)
    np.testing.assert_array_equal(hyd.discharge_mean_m3s, base.discharge_mean_m3s)
    joins = row["joins"]
    assert abs(joins["lat"] - _lat(9)) < 11 and row["paths"]
    # No channel is left running into the removed bed.
    excluded = np.asarray(hyd.channel_exclusion_mask).reshape(-1)
    down = np.asarray(hyd.channel_downstream).reshape(-1)
    cells = np.flatnonzero(river & (down >= 0))
    assert not excluded[down[cells]].any()
    assert _audit(hyd).status == "pass"


def test_the_main_stem_is_not_a_branch():
    base, _ = _run([])
    hyd, (row,) = _run([_removal(9, 20)])
    assert row["status"] == "unmatched" and "main stem" in row["reason"]
    np.testing.assert_array_equal(hyd.is_river, base.is_river)


def test_a_click_beside_the_river_finds_it_and_open_ground_does_not():
    base, _ = _run([])
    river = base.is_river.reshape(-1)
    assert river_branches.river_cell(river, W, H, _lon(20), _lat(4)) == 4 * W + 20
    assert river_branches.river_cell(river, W, H, _lon(10), _lat(1)) is None
    _hyd, (row,) = _run([_removal(1, 10)])
    assert row["status"] == "unmatched"


def test_the_tool_reads_a_branch_and_a_join_off_the_saved_world(tmp_path):
    base, _ = _run([])
    fields = base.export_fields()
    np.savez(tmp_path / "world_data.npz", land=base.land, is_river=base.is_river,
             channel_receiver=np.asarray(base.channel_downstream).reshape(H, W),
             discharge_mean_m3s=fields["discharge_mean_m3s"],
             drainage_basin_id=fields["drainage_basin_id"])
    check = river_branches.check_removal(str(tmp_path), _lon(20), _lat(4))
    assert check["found"] and check["cells"] > 3 and check["paths"]
    assert "branch of the river" in check["message"]
    main = river_branches.check_removal(str(tmp_path), _lon(20), _lat(9))
    assert not main["found"] and "main stem" in main["message"]
    # A branch drawn from the hills to the river joins it at its end.
    join = river_branches.check_join(str(tmp_path), [[_lon(12), _lat(15)], [_lon(12), _lat(9)]])
    assert join["end"] == "last" and join["joins"] == {"lon": _lon(12), "lat": _lat(9)}
    nowhere = river_branches.check_join(str(tmp_path), [[_lon(12), _lat(15)], [_lon(14), _lat(14)]])
    assert nowhere["joins"] is None
