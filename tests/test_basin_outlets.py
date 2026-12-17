"""Humid basins cut their outlets; dry, glacial, rift and author basins keep theirs.

One small planet with a sea to the west and a walled basin inland whose
lowest saddle faces the sea. Wet, the basin fills and overflows, and its
outflow cuts the saddle down; dry, its lake stays below the saddle as a
closed lake. Ice that scoured the basin floor, a rift graben under it, or
an author's ground on its rim keep the lake where it stands.
"""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import basin_outlets
from world.basin_outlets import incise, lowering_m
from world.config import CONFIG
from world.hydrology import Hydrology
from world.sphere import Grid

H, W = 20, 40
CENTRE = (10, 14)


def basin_world():
    cfg = replace(CONFIG, width=W, height=H, radius_km=300., erosion_passes=0)
    grid = Grid(W, H, cfg.radius_km)
    yy, xx = np.mgrid[:H, :W]
    radius = np.hypot(yy - CENTRE[0], xx - CENTRE[1])
    # A plain falling west to the sea, a basin floor at 100 m inside a rim
    # 900 m high, broken by one saddle at 500 m on its west side.
    z = 40.0 + 25.0 * xx
    z = np.where(radius <= 3.5, 100.0 + 20.0 * radius, z)
    rim = (radius > 3.5) & (radius <= 5.0)
    z = np.where(rim, 900.0, z)
    z[CENTRE[0], CENTRE[1] - 4] = 500.0
    z[CENTRE[0], CENTRE[1] - 5] = 500.0
    # The rim is thinnest at the notch's outer cell: its diagonal neighbours
    # (radius 5.1) are plain. Since 21e264f22 (LK-B1) overflow leaves a flat
    # saddle by the nearest lower exit, so it stepped diagonally off the
    # inner saddle cell and never crossed the outer one. Wall the notch's
    # flanks so the saddle is the two-cell notch this world describes.
    z[CENTRE[0] - 1, CENTRE[1] - 5] = 900.0
    z[CENTRE[0] + 1, CENTRE[1] - 5] = 900.0
    z[:, :3] = -400.0
    land = z > 0
    return cfg, grid, z, land


def settle_with(cfg, grid, land, rain_mm, temperature_c):
    def settle(ground):
        return Hydrology(grid, cfg, np.asarray(ground, dtype=float), land,
                         np.full(land.shape, float(rain_mm)),
                         np.full(land.shape, float(temperature_c))).settle_lakes()
    return settle


def basin_lake(model):
    row, col = CENTRE
    for node in model.lake_nodes:
        if (np.asarray(node.cells) == [row, col]).all(axis=1).any():
            return node
    return None


def test_the_cut_grows_with_the_outflow_and_is_capped_at_a_fast_rivers_rate():
    assert lowering_m(0.0) == 0.0
    assert 0.0 < lowering_m(10.0) < lowering_m(100.0) < lowering_m(1000.0)
    assert lowering_m(1000.0) == pytest.approx(
        basin_outlets.INCISION_RATE_M_YR * basin_outlets.BASIN_AGE_YR)
    assert lowering_m(1e9) == pytest.approx(
        basin_outlets.MAXIMUM_INCISION_RATE_M_YR * basin_outlets.BASIN_AGE_YR)


def test_a_humid_basin_cuts_its_outlet_and_its_lake_drains():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    before = basin_lake(settle(z))
    assert before is not None and before.hydrologically_open and before.outflow_m3yr > 0
    result = incise(grid, cfg, z, land, settle)
    change = result.change_m
    assert result.report["outcomes"].get("applied", 0) >= 1
    # Only land is cut, only downward, and the saddle is lowered.
    assert np.all(change <= 0) and not np.any(change[~land])
    row, col = CENTRE
    assert result.elevation[row, col - 4] < 500.0 and result.elevation[row, col - 5] < 500.0
    # The saved change gives back the ground before it, at archive precision.
    np.testing.assert_array_equal(
        result.elevation.astype(np.float32).astype(float) - change,
        z.astype(np.float32).astype(float))
    # Nothing moves outside the basin and its outlet channel down to the west.
    yy, xx = np.mgrid[:H, :W]
    radius = np.hypot(yy - row, xx - col)
    # The channel swings on the plain (world/channel_wander.py), but stays
    # one channel: it steps across a column at most once as it bends.
    channel = (np.abs(yy - row) <= 3) & (xx < col - 3)
    assert not np.any(change[(radius > 5.0) & ~channel])
    assert ((change < 0) & (radius > 5.0)).sum(axis=0).max() <= 2
    after = basin_lake(settle(result.elevation))
    assert after is None or (after.level_m < before.level_m - 50.0
                             and after.area_km2 < before.area_km2)


def test_a_lake_whose_outlet_an_earlier_pass_cut_is_not_cut_again():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    first = incise(grid, cfg, z, land, settle)
    assert first.report["outcomes"].get("applied", 0) >= 1
    # The saddle as an earlier pass left it uncut, but marked cut.
    row, col = CENTRE
    marked = np.zeros(land.shape, dtype=bool)
    marked[row, col - 5:col - 3] = True
    again = incise(grid, cfg, z, land, settle, already_cut=marked)
    assert not np.any(again.change_m)


def test_an_arid_basin_stays_closed_and_its_ground_is_not_cut():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 60, 28)
    model = settle(z)
    lake = basin_lake(model)
    # Dry: the basin holds a closed lake below its saddle, or a pan.
    assert lake is None or not lake.hydrologically_open
    result = incise(grid, cfg, z, land, settle)
    assert not np.any(result.change_m)
    np.testing.assert_array_equal(result.elevation, z)
    assert result.report["outcomes"].get("applied", 0) == 0


def test_a_glacially_scoured_basin_keeps_its_lake():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    radius = np.hypot(*np.mgrid[:H, :W] - np.array(CENTRE)[:, None, None])
    # The ice dug the whole floor out below an unscoured bedrock lip.
    glacial = SimpleNamespace(erosion_m=np.where(radius <= 3.5, 450.0, 0.0),
                              deposition_m=np.zeros(land.shape))
    result = incise(grid, cfg, z, land, settle, glacial=glacial)
    assert not np.any(result.change_m)
    kept = [row for row in result.report["lakes"] if row["held_by"] == "glacial"]
    assert kept and kept[0]["status"] == "kept"


def test_a_rift_lake_keeps_its_graben():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    row, col = CENTRE
    graben = np.full(land.shape, -1)
    # A graben under the whole basin: all of the lake lies within it.
    graben[row - 6:row + 7, col - 4:col + 5] = 0
    result = incise(grid, cfg, z, land, settle, graben=graben)
    assert not np.any(result.change_m)
    assert any(item["held_by"] == "rift" for item in result.report["lakes"])
    # A graben past one end of the lake: the lake drains back into its
    # graben and keeps it, its level held at the graben's edge.
    graben[:] = -1
    graben[row - 3:row + 4, col:col + 5] = 0
    narrowed = incise(grid, cfg, z, land, settle, graben=graben)
    (cut,) = [item for item in narrowed.report["lakes"] if item["status"] == "applied"]
    assert cut["held_by"] == "rift" and 105.0 < cut["new_level_m"] < 500.0


def test_a_rift_lake_over_a_transfer_zone_falls_back_into_its_own_graben():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    row, col = CENTRE
    # Two grabens meeting in the basin: the deepest water lies in the
    # eastern one, and the lake that spans both is held only at the level
    # its own graben holds.
    graben = np.full(land.shape, -1)
    graben[row - 6:row + 7, col:col + 5] = 1
    graben[row - 6:row + 7, col - 4:col] = 0
    result = incise(grid, cfg, z, land, settle, graben=graben)
    (cut,) = [item for item in result.report["lakes"] if item["status"] == "applied"]
    assert cut["held_by"] == "rift" and 105.0 < cut["new_level_m"] < 500.0
    # One graben under both, and nothing is cut.
    graben[graben >= 0] = 0
    whole = incise(grid, cfg, z, land, settle, graben=graben)
    assert not np.any(whole.change_m)


def test_author_and_protected_ground_is_never_cut():
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    row, col = CENTRE
    protected = np.zeros(land.shape, dtype=bool)
    # The author's ground is the saddle and the plain beyond it.
    protected[row - 1:row + 2, :col - 3] = True
    result = incise(grid, cfg, z, land, settle, protected=protected & land)
    assert not np.any(result.change_m[protected])
    # Their lake itself: nothing in it is touched.
    lake_cells = np.hypot(*np.mgrid[:H, :W] - np.array(CENTRE)[:, None, None]) <= 3.5
    held = incise(grid, cfg, z, land, settle, protected=lake_cells)
    assert not np.any(held.change_m)
    assert held.report["outcomes"].get("protected", 0) >= 1


def test_a_pass_within_the_edited_ground_takes_only_the_lakes_that_meet_it():
    """A local rebuild cuts again only the lakes its edit reaches
    (world/local_rebuild.py): ``within`` takes a lake whose water or spill
    path meets it, as a whole pass would take it, and leaves out the rest."""
    from world.basin_outlets import lakes_meeting
    cfg, grid, z, land = basin_world()
    settle = settle_with(cfg, grid, land, 1800, 15)
    whole = incise(grid, cfg, z, land, settle)
    assert whole.report["outcomes"].get("applied", 0) >= 1
    row, col = CENTRE
    saddle = np.zeros(land.shape, dtype=bool)
    saddle[row, col - 4] = True
    met = incise(grid, cfg, z, land, settle, within=saddle)
    np.testing.assert_array_equal(met.change_m, whole.change_m)
    assert met.report["lakes"] == whole.report["lakes"]
    water, paths = lakes_meeting(grid, settle(z), saddle)
    assert water[row, col] and paths[saddle].all()
    # Ground no lake's water or spill path reaches: no lake is taken.
    far = np.zeros(land.shape, dtype=bool)
    far[1, W - 2] = True
    assert not any(mask.any() for mask in lakes_meeting(grid, settle(z), far))
    alone = incise(grid, cfg, z, land, settle, within=far)
    assert not np.any(alone.change_m) and alone.report["lakes_considered"] == 0


def test_a_channel_across_an_even_drained_floor_bends_and_reaches_the_water():
    """The least-cost channel across an even floor was a ruled line (one
    about 1,200 km long crossed a seed-23 world's drained floor); laid as a
    course that keeps getting nearer the water, it swings with the floor's
    unresolved relief and still arrives."""
    from world.channel_wander import wander_field
    from world.surface_topology import neighbours, step_lengths_m
    width, height = 360, 180
    grid = Grid(width, height, 26.6 * height / np.pi)  # 26.6 km cells, as Full
    adjacent = neighbours(grid)
    steps = step_lengths_m(grid, adjacent)
    level = 100.0
    rows, columns = range(70, 110), range(100, 170)
    floor = [r * width + c for r in rows for c in columns]
    z = np.full(width * height, 900.0)
    z[floor] = level + 10.0
    remaining = {r * width + c for r in range(86, 94) for c in range(100, 104)}
    for cell in remaining:
        z[cell] = level - 20.0
    start = 90 * width + 169
    ruled = basin_outlets._inner_path(start, floor, z, level, adjacent, remaining, None, steps)
    path = basin_outlets._inner_path(start, floor, z, level, adjacent, remaining,
                                     wander_field(grid, 23).ravel(), steps)
    assert path[-1] == start and ruled[-1] == start
    for course in (ruled, path):
        assert set(course) <= set(floor) and not set(course) & remaining
        assert any(other in remaining for other in adjacent[:, course[0]])
        assert all(b in adjacent[:, a] for a, b in zip(course[:-1], course[1:]))
    # The cheapest path keeps to one row; the laid course leaves it and
    # changes direction along the way.
    assert len({cell // width for cell in ruled}) <= 2
    course_rows = [cell // width for cell in path]
    assert max(course_rows) - min(course_rows) >= 3
    moves = {(b // width - a // width, b % width - a % width) for a, b in zip(path[:-1], path[1:])}
    assert len(moves) >= 3


def test_a_hollow_finer_than_the_relief_round_it_drains_whole():
    """One-cell lakes stood in every range of a generated world (LK2): a
    cell's neighbours differing by a kilometre hold valleys deeper than the
    5 m a drained floor kept, so nothing of the hollow is left standing."""
    cfg = replace(CONFIG, width=W, height=H, radius_km=300., erosion_passes=0)
    grid = Grid(W, H, cfg.radius_km)
    yy, xx = np.mgrid[:H, :W]
    z = 40.0 + 25.0 * xx
    row, col = CENTRE
    # A rough range round one cell 60 m below its lowest neighbour, the
    # saddle to the west.
    z[row - 1:row + 2, col - 1:col + 2] = [[1900.0, 1300.0, 1700.0],
                                           [1000.0, 940.0, 1500.0],
                                           [1600.0, 1200.0, 1800.0]]
    z[:, :3] = -400.0
    land = z > 0
    settle = settle_with(cfg, grid, land, 1800, 15)
    assert basin_lake(settle(z)) is not None
    result = incise(grid, cfg, z, land, settle)
    assert np.all(result.change_m <= 0)
    assert basin_lake(settle(result.elevation)) is None
    assert [r["held_by"] for r in result.report["lakes"] if r["pit"] == row * W + col] == ["subgrid"]
