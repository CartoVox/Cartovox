"""Rivers laid along a line: the channel inclusion mask (world/river_inclusion.py)."""
from dataclasses import replace

import numpy as np
import pytest

from world.config import CONFIG
from world.depression_storage import StorageGeometry
from world.feature_edits import (apply_hydrology_feature_removals,
                                 configure_hydrology_feature_removals)
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.lake_validation import check_lake_routing
from world.river_inclusion import line_cells, route_lines
from world.sphere import Grid
from world.surface_flow import forest_layers, split_drainage

W, H = 36, 18
CFG = replace(CONFIG, width=W, height=H, radius_km=400., erosion_passes=0)
GRID = Grid(W, H, CFG.radius_km)


def _lon(column):
    return (column + .5) / W * 360. - 180.


def _lat(row):
    return 90. - (row + .5) / H * 180.


#: Runs from (3, 17) down a westward slope to (14, 2), across the grain of
#: the ground: left alone, water runs due west and never follows it.
LINE = {"id": "edit_test_line_0001", "domain": "hydrology", "action": "draw",
        "feature_type": "river", "points": [[_lon(17), _lat(3)], [_lon(2), _lat(14)]]}


def _terrain(bump=False, hollow=False):
    rows, columns = np.mgrid[0:H, 0:W]
    z = columns * 30. + 4. * np.abs(rows - 9) + .01 * rows
    z[:, 0] = -50.
    if bump:
        z[8, 11] += 400.        # a hill on the line
    if hollow:
        z[11, 7] = 150.         # a closed hollow on the line...
        z[11, 6] = 175.         # ...whose saddle is the line's next cell
    return z


def _run(z, operations, rain=900.):
    hyd = Hydrology(GRID, CFG, z, z > 0., np.full(z.shape, rain), np.full(z.shape, 15.))
    configure_hydrology_feature_removals(GRID, hyd, operations)
    hyd.run()
    return hyd, apply_hydrology_feature_removals(GRID, hyd, operations)


def _audit(hyd):
    fields = hyd.export_fields() | dict(land=hyd.land, elevation=hyd.elev)
    return check_lake_routing(fields, build_hydrology_graph(hyd), radius_km=CFG.radius_km)


def _cells():
    return line_cells(LINE, W, H)


def test_a_line_is_one_cell_wide_and_unbroken():
    cells = [divmod(int(cell), W) for cell in _cells()]
    assert cells[0] == (3, 17) and cells[-1] == (14, 2)
    for (r0, c0), (r1, c1) in zip(cells, cells[1:]):
        assert max(abs(r0 - r1), abs(c0 - c1)) == 1
    for (r0, c0), (r2, c2) in zip(cells, cells[2:]):
        # No staircase corner: the cells either side of one never touch.
        assert max(abs(r0 - r2), abs(c0 - c2)) == 2


def test_a_line_across_the_slope_becomes_one_continuous_river_carrying_its_water():
    base, _ = _run(_terrain(), [])
    hyd, (row,) = _run(_terrain(), [LINE])
    cells = _cells()
    assert not base.is_river.reshape(-1)[cells].all()
    assert hyd.is_river.reshape(-1)[cells].all()
    assert row["status"] == "applied" and row["routed_cells"] == row["affected_cells"] == cells.size
    assert row["basins"] == [1] and row["mouth"]["ends_in"] == "the sea"
    # Water is routed, not painted: each cell hands all of it to the next.
    down = hyd.channel_downstream
    assert all(int(down[a]) == int(b) for a, b in zip(cells, cells[1:]))
    assert (hyd.flow_fraction_a.reshape(-1)[cells[:-1]] == 1.).all()
    discharge = hyd.discharge_mean_m3s.reshape(-1)[cells]
    assert (np.diff(discharge) > 0.).all()
    assert row["mouth"]["discharge_mean_m3s"] == pytest.approx(discharge[-1], rel=1e-6)
    assert _audit(hyd).status == "pass"


def test_a_step_that_would_climb_is_reported_and_the_water_leaves_the_line_there():
    hyd, (row,) = _run(_terrain(bump=True), [LINE])
    assert row["status"] == "partial"
    assert row["blocked"] == {"climbs": 1, "flat": 0, "pit": 0}
    (cell,) = row["blocked_cells"]
    assert (cell["lon"], cell["lat"], cell["reason"]) == (_lon(12), _lat(7), "climbs")
    blocked = 7 * W + 12
    assert int(hyd.channel_downstream[blocked]) != 8 * W + 11
    assert hyd.elev[8, 11] > hyd.elev[7, 12]
    assert _audit(hyd).status == "pass"


def test_a_lake_on_the_line_passes_its_outflow_on_along_it():
    hyd, (row,) = _run(_terrain(hollow=True), [LINE])
    assert hyd.lake[11, 7]
    assert row["status"] == "applied" and row["under_water"] == 1
    (transfer,) = hyd.lake_routing["transfers"]
    assert [divmod(cell, W) for cell in transfer["cells"][:4]] == [
        (11, 7), (11, 6), (12, 5), (13, 4)]
    cells = [int(cell) for cell in _cells()]
    steps = np.diff(hyd.discharge_mean_m3s.reshape(-1)[cells])
    # Water only grows along the line, except across the lake, which loses
    # what it evaporates and seeps away on the way to its outlet.
    out_of_lake = cells.index(11 * W + 7)
    lake = hyd.lake_nodes[int(hyd.lake_id[11, 7])]
    losses = (lake.evaporation_m3yr + lake.seepage_m3yr) / hyd.lake_routing["seconds_per_year"]
    assert (np.delete(steps, out_of_lake) > 0.).all()
    assert steps[out_of_lake] >= -losses * (1. + 1e-9)
    assert _audit(hyd).status == "pass"


def test_a_line_with_no_water_in_it_is_reported_dry_not_drawn():
    hyd, (row,) = _run(_terrain(), [LINE], rain=0.)
    assert not hyd.is_river.any()
    assert row["dry_cells"] == row["routed_cells"] == row["affected_cells"]
    assert row["status"] == "partial"


def test_a_line_at_sea_is_unmatched_and_changes_nothing():
    sea = dict(LINE, points=[[_lon(0), _lat(2)], [_lon(0), _lat(12)]])
    base, _ = _run(_terrain(), [])
    hyd, (row,) = _run(_terrain(), [sea])
    assert row["status"] == "unmatched"
    np.testing.assert_array_equal(hyd.is_river, base.is_river)


def test_a_drawn_line_is_not_a_river_removal():
    hyd, (row,) = _run(_terrain(), [LINE])
    assert row["action"] == "draw" and row["status"] == "applied"
    assert not np.asarray(getattr(hyd, "channel_exclusion_mask", np.zeros((H, W), bool))).any()


def test_no_line_leaves_every_hydrology_field_as_it_was():
    plain = Hydrology(GRID, CFG, _terrain(hollow=True), _terrain(hollow=True) > 0.,
                      np.full((H, W), 900.), np.full((H, W), 15.)).run()
    configured, _ = _run(_terrain(hollow=True), [{"domain": "hydrology", "feature_type": "lake",
                                                  "lat": 80., "lon": 170.}])
    assert not hasattr(configured, "channel_inclusion_mask")
    a, b = plain.export_fields(), configured.export_fields()
    assert a.keys() == b.keys()
    for key in a:
        np.testing.assert_array_equal(a[key], b[key], err_msg=key)


@pytest.mark.parametrize("seed", range(6))
def test_line_routing_never_climbs_and_stays_acyclic_on_rough_ground(seed):
    rng = np.random.default_rng(seed)
    z = np.round(rng.uniform(1., 400., (H, W)), -1)  # rounded: many flats
    z[:, :2] = -20.
    land = z > 0.
    mask = np.zeros((H, W), dtype=bool)
    for _ in range(3):
        start = rng.integers([2, 3], [H - 2, W - 3])
        end = rng.integers([2, 3], [H - 2, W - 3])
        operation = {"points": [[_lon(start[1]), _lat(start[0])], [_lon(end[1]), _lat(end[0])]]}
        mask.reshape(-1)[line_cells(operation, W, H)] = True
    geometry = StorageGeometry(GRID, z, land, channel_inclusion=mask & land)
    lines = geometry.channel_inclusion
    cells, targets = lines.redirect
    heads = geometry.surface_heads.reshape(-1)
    assert (heads[targets] <= heads[cells]).all()
    assert (geometry.flow.receiver.reshape(-1)[cells] == targets).all()
    assert (geometry.split_flow.receiver_a.reshape(-1)[cells] == targets).all()
    assert (geometry.split_flow.fraction_b.reshape(-1)[cells] == 0.).all()
    # Every line cell is routed along it, is a line's lowest cell, or is
    # reported with the reason it cannot be.
    line = lines.line
    accounted = (lines.target >= 0) | lines.outlet | (lines.blocked > 0)
    assert accounted[line].all() and not accounted[~line].any()
    forest_layers(geometry.flow.receiver.reshape(-1))


def test_split_drainage_without_a_redirect_is_unchanged():
    z = _terrain(bump=True)
    plain = split_drainage(GRID, z, z > 0.)
    same = split_drainage(GRID, z, z > 0., redirect=None)
    for name in ("receiver_a", "receiver_b", "fraction_a", "fraction_b", "angle_rad", "order"):
        np.testing.assert_array_equal(getattr(plain, name), getattr(same, name))


def test_route_lines_points_each_cell_at_the_next_cell_toward_the_lowest():
    z = _terrain()
    geometry = StorageGeometry(GRID, z, z > 0.)
    mask = np.zeros(H * W, dtype=bool)
    mask[_cells()] = True
    native, lines = route_lines(GRID, geometry.surface_heads, z > 0., geometry.flow,
                                mask.reshape(H, W))
    cells = _cells()
    assert lines.outlet[cells[-1]] and lines.outlet.sum() == 1
    assert [int(native.receiver.reshape(-1)[a]) for a in cells[:-1]] == [int(b) for b in cells[1:]]
