"""Rivers laid along a line: the channel inclusion mask (world/river_inclusion.py).

The 36x18 world of tests/test_river_course_move.py, under that file's
equatorial rainforest year (its ``RAIN_MM`` at ``TEMPERATURE_C``).
"""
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
from test_river_course_move import RAIN_MM, TEMPERATURE_C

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


def _run(z, operations, rain=RAIN_MM):
    hyd = Hydrology(GRID, CFG, z, z > 0., np.full(z.shape, rain), np.full(z.shape, TEMPERATURE_C))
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
    # Its watershed follows the receiving shore cell (not area rank); epoch
    # 244's scaled lowland meander swings the gentle 0.00043 slope outlet one
    # cell south to (16, 1) before entering the sea.
    assert row["basins"] == [16 * W + 1] and row["mouth"]["ends_in"] == "the sea"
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
    lake = next(node for node in hyd.lake_nodes if node.id == int(hyd.lake_id[11, 7]))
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
                      np.full((H, W), RAIN_MM), np.full((H, W), TEMPERATURE_C)).run()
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


# ---------------------------------------------------------------------------
# The valley a held line cuts in the erosion passes (carve_valleys)
# ---------------------------------------------------------------------------

def _line_mask():
    mask = np.zeros(H * W, dtype=bool)
    mask[_cells()] = True
    return mask.reshape(H, W)


def _grow(flat):
    grid = flat.reshape(H, W)
    out = grid.copy()
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            shifted = np.roll(grid, dc, axis=1)
            if dr > 0:
                out[dr:] |= shifted[:-dr]
            elif dr < 0:
                out[:dr] |= shifted[-dr:]
            else:
                out |= shifted
    return out.reshape(-1)


def test_a_valley_pass_cuts_down_the_line_and_never_raises_or_opens_a_hollow():
    from world.river_inclusion import (VALLEY_CELLS, VALLEY_DEPTH_M, VALLEY_MAX_CUT_M,
                                       carve_valleys)
    z = _terrain(bump=True)
    carved = carve_valleys(GRID, z, z > 0., _line_mask())
    cut = z - carved
    assert cut.min() >= 0. and cut.max() <= VALLEY_MAX_CUT_M + 1e-9
    cells = _cells()
    flat = carved.reshape(-1)
    # The lowest cell, where the line hands its water on, keeps its height.
    assert flat[cells[-1]] == z.reshape(-1)[cells[-1]]
    # The hill on the line is cut by the most a pass allows, and every other
    # cell by the pass's depth (the one above the mouth to just above it) --
    # except the cell behind the hill, which is not deepened into a hollow
    # while the hill stands higher.
    assert cut[8, 11] == pytest.approx(VALLEY_MAX_CUT_M)
    assert cut[7, 12] == 0.
    others = [cell for cell in cells[:-1] if cell not in (8 * W + 11, 7 * W + 12)]
    assert (cut.reshape(-1)[others] >= VALLEY_DEPTH_M - 1.).all()
    # No cut cell is left below the channel downstream of it.
    for here, below in zip(cells, cells[1:]):
        if flat[here] < z.reshape(-1)[here]:
            assert flat[here] > flat[below]
    # The banks come down too, and nothing beyond the valley moves.
    beside = _grow(_line_mask().reshape(-1)) & ~_line_mask().reshape(-1)
    assert (cut.reshape(-1)[beside & (z.reshape(-1) > 0.)] > 0.).any()
    near = _line_mask().reshape(-1)
    for _ring in range(VALLEY_CELLS):
        near = _grow(near)
    assert (cut.reshape(-1)[~near] == 0.).all()
    # The sea and land at or below the datum are never cut.
    assert (cut[z <= 0.] == 0.).all()


def test_without_a_line_a_valley_pass_changes_nothing():
    from world.river_inclusion import carve_valleys
    z = _terrain(bump=True)
    np.testing.assert_array_equal(carve_valleys(GRID, z, z > 0., np.zeros((H, W), bool)), z)


def test_the_erosion_passes_wear_a_hill_on_the_line_away_so_the_water_follows_it():
    """The climb the routing alone reports is cut through by two passes."""
    eroding = replace(CFG, erosion_passes=2)
    z = _terrain(bump=True)
    hyd = Hydrology(GRID, eroding, z, z > 0., np.full(z.shape, RAIN_MM),
                    np.full(z.shape, TEMPERATURE_C))
    configure_hydrology_feature_removals(GRID, hyd, [LINE])
    hyd.run()
    (row,) = apply_hydrology_feature_removals(GRID, hyd, [LINE])
    assert row["status"] == "applied", row
    assert row["blocked"] == {"climbs": 0, "flat": 0, "pit": 0}
    assert row["valley_cut_m"]["max"] >= 300.
    assert row["valley_cut_m"]["mean"] > 30.
    assert hyd.elev[8, 11] < hyd.elev[7, 12]
    assert hyd.is_river.reshape(-1)[_cells()].all()
    assert _audit(hyd).status == "pass"
    # Without the line the same passes leave the hill standing.
    plain = Hydrology(GRID, eroding, z, z > 0., np.full(z.shape, RAIN_MM),
                      np.full(z.shape, TEMPERATURE_C))
    configure_hydrology_feature_removals(GRID, plain, [])
    plain.run()
    assert plain.elev[8, 11] > plain.elev[7, 12]
    assert getattr(plain, "line_valley_cut_m", None) is None


def test_kept_ground_on_a_line_is_not_cut():
    from world.terrain_protection import TerrainProtection
    eroding = replace(CFG, erosion_passes=2)
    z = _terrain(bump=True)
    kept = np.zeros((H, W), dtype=bool)
    kept[8, 11] = True
    hyd = Hydrology(GRID, eroding, z, z > 0., np.full(z.shape, RAIN_MM),
                    np.full(z.shape, TEMPERATURE_C),
                    terrain_protection=TerrainProtection(kept, z[kept].copy()))
    configure_hydrology_feature_removals(GRID, hyd, [LINE])
    hyd.run()
    assert hyd.elev[8, 11] == z[8, 11]
    assert hyd.line_valley_cut_m[8, 11] == 0.


@pytest.mark.parametrize("passes", [0, 2])
def test_explicit_valley_dimensions_replay_on_the_ordinary_line(passes):
    from world.river_inclusion import valley_profiles
    z = _terrain()
    land = z > 0

    def build(ops):
        water = Hydrology(GRID, CFG, z.copy(), land, None, None)
        configure_hydrology_feature_removals(GRID, water, ops)
        profiles = valley_profiles(GRID, ops, getattr(water, "channel_inclusion_mask", None), land)
        return water.run(erosion_passes=passes, water=False, valley_profiles=profiles).elev

    baseline = build([])
    zero = build([{**LINE, "cut_depth_m": 0, "valley_width_km": 300}])
    np.testing.assert_array_equal(baseline, zero)
    narrow = build([{**LINE, "cut_depth_m": 10, "valley_width_km": 0}])
    wide = build([{**LINE, "cut_depth_m": 20, "valley_width_km": 300}])
    centre = _line_mask()
    assert (baseline - narrow).max() == pytest.approx(10)
    assert (baseline - wide).max() == pytest.approx(20)
    np.testing.assert_array_equal(narrow[~centre], baseline[~centre])
    assert (wide[~centre] < narrow[~centre]).any()
    np.testing.assert_array_equal(wide[~land], baseline[~land])
    np.testing.assert_array_equal(build([{**LINE, "enabled": False, "cut_depth_m": 20,
                                          "valley_width_km": 300}]), baseline)
