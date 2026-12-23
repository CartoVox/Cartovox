"""Region detail: ground near the shore that is eased rather than clipped flat,
rivers joined across procedural tile seams, the finest step's reach graph and
the step above's divides held on a finer step
(docs/scientific-evidence/region-detail-2026-10-29/README.md)."""

import numpy as np
import pytest

from world import continent_generation as cg
from world import continent_terrain as ctr
from world import downscale as ds
from world import region_steps as rs
from world.continent_hydrology import OFFSETS, REACH_ENDS, basin_walls
from world.regional_refinement_geometry import (
    conserve_by_room,
    conserve_within,
    conserve_within_room,
)

SEA = 0.0
MARGIN = 0.5


def _coast(seed=3, factor=8):
    """Three by three parent cells from a mountain to a shallow shelf, with
    a low plain and a shelf cell at the shore's bounds, and noisy detail."""
    coarse = np.array([[60.0, 20.0, 4.0], [12.0, 0.6, -0.6], [3.0, -1.5, -12.0]])
    rng = np.random.default_rng(seed)
    fine = ds._bilinear(coarse, factor) + rng.normal(0.0, 2.0, (3 * factor, 3 * factor))
    land = ds._expand(coarse > SEA, factor).astype(bool)
    low = np.where(land, SEA + MARGIN, -np.inf)
    high = np.where(land, np.inf, SEA - MARGIN)
    return coarse, fine, land, low, high, factor


def test_the_means_are_kept_with_no_cell_pressed_onto_its_bound():
    coarse, fine, land, low, high, f = _coast()
    clipped = conserve_within(fine, coarse, f, low, high)
    eased = conserve_within_room(fine, coarse, f, low, high)
    for out in (clipped, eased):
        assert np.abs(ds._block_mean(out, f) - coarse).max() < 1e-9
        assert (out[land] >= SEA + MARGIN - 1e-9).all() and (out[~land] <= SEA - MARGIN + 1e-9).all()

    def on_bound(out):
        return int((np.abs(np.abs(out - SEA) - MARGIN) < 1e-12).sum())

    # Clipping sets cells of the low plain and the shelf exactly on their
    # bounds, the same height; easing leaves none there, every cell its own
    # height, and both blocks some relief.
    assert on_bound(clipped) > 20
    assert on_bound(eased) == 0
    plain = eased[f:2 * f, f:2 * f]
    shelf = eased[f:2 * f, 2 * f:]
    assert np.unique(plain).size == plain.size and np.unique(shelf).size == shelf.size
    assert plain.std() > 0.05 and shelf.std() > 0.05
    # Cells keep their order, but for the few put back inside a bound.
    raw = fine[f:2 * f, f:2 * f].ravel()
    kept = plain.ravel()
    assert np.corrcoef(np.argsort(np.argsort(raw)), np.argsort(np.argsort(kept)))[0, 1] > 0.8


def test_where_no_bound_presses_the_correction_is_conserves():
    rng = np.random.default_rng(1)
    coarse = rng.uniform(200.0, 900.0, (4, 4))
    fine = ds._bilinear(coarse, 8) + rng.normal(0.0, 20.0, (32, 32))
    free = conserve_within_room(fine, coarse, 8, np.full(fine.shape, -np.inf),
                                np.full(fine.shape, np.inf))
    assert np.abs(ds._block_mean(free, 8) - coarse).max() < 1e-9
    # Plain cells take a smooth correction: no step at the blocks' edges
    # beyond the detail's own.
    steps = np.abs(np.diff(free - fine, axis=1))
    assert steps[:, 7::8].mean() < 3.0 * steps.mean()


def test_a_block_of_cells_with_no_room_still_reaches_its_mean():
    block = np.zeros((4, 4), dtype=np.int64)
    z = np.full((4, 4), 0.5)
    out = conserve_by_room(z, block, np.array([0.3]), np.full((4, 4), 0.5), np.inf,
                           lambda values: np.broadcast_to(values[0], (4, 4)))
    assert out.mean() == pytest.approx(0.3)


def test_detail_is_eased_into_the_room_above_the_shore_and_smoothly():
    f = 8
    coarse_land = np.ones((5, 5), dtype=bool)
    coarse_land[:, 3:] = False
    smooth = ds._bilinear(np.where(coarse_land, 3.0, -3.0), f)
    detail = np.full(smooth.shape, 40.0)
    held = np.zeros(smooth.shape, dtype=bool)
    eased = ctr.within_room(detail, smooth, held, f, coarse_land, SEA, MARGIN)
    interior = ds._expand(rs_neighbourhood_min(rs_neighbourhood_min(coarse_land)), f).astype(bool)
    # Deep inland the detail fits the room left above the shore.
    assert (eased[interior] <= smooth[interior] - MARGIN + 1e-6).all()
    # The easing changes smoothly along a row: no jump at a parent cell edge.
    row = eased[2 * f + f // 2]
    assert np.abs(np.diff(row)).max() < 0.25 * np.abs(row).max()


def rs_neighbourhood_min(mask):
    from world.regional_refinement_geometry import _neighbourhood
    return _neighbourhood(mask, np.min)


def test_the_guard_puts_a_cell_back_inside_its_bound_keeping_differences():
    low = np.full(6, 0.5)
    high = np.full(6, np.inf)
    values = np.array([-10.0, -4.0, 0.0, 0.4, 0.5, 3.0])
    out = ctr.guard_by_room(values, low, high)
    assert (out >= 0.5).all()
    assert np.unique(out[:4]).size == 4


# ---------------------------------------------------------------------------
# A parent cell whose sea the coast forms hold nearly whole
# ---------------------------------------------------------------------------

def _held_coast(held_sea):
    """One parent sea cell of 8 by 8 fine cells, -200 m deep: its western
    24 cells land the guard keeps above the datum, its 40 sea cells a
    shallow shelf, of which the coast forms hold the first ``held_sea``
    (a fjord in the next cell holds the sea round it)."""
    from world.regional_coasts import CoastShape
    f = 8
    land = np.zeros((f, f), dtype=bool)
    land[:, :3] = True
    rng = np.random.default_rng(4)
    z = np.where(land, rng.uniform(20.0, 80.0, land.shape), rng.uniform(-30.0, -10.0, land.shape))
    hold = np.zeros(land.size, dtype=bool)
    hold[np.flatnonzero(~land.ravel())[:held_sea]] = True
    hold = hold.reshape(land.shape)
    shaped = CoastShape(elevation=z.copy(), water=np.zeros(land.shape, dtype=bool),
                        floor=np.full(land.shape, np.inf), kind=np.zeros(land.shape, np.int8),
                        hold=hold)
    return z, land, shaped, np.array([[-200.0]]), f


def _settle(z, land, shaped, target, f, conserve):
    from world import regional_coasts as coasts
    out, _report = coasts.settle(z, target, f, keep_land=land, keep_sea=np.zeros(land.shape, bool),
                                 held=np.zeros(land.shape, bool), sea_level=SEA, shaped=shaped,
                                 coarse_land=np.zeros((1, 1), dtype=bool), margin=MARGIN,
                                 conserve=conserve)
    return out


@pytest.mark.parametrize("conserve", [conserve_within_room, conserve_within])
def test_a_cell_held_nearly_whole_shares_its_mean_over_its_sea_not_one_cell(conserve):
    # 39 of its 40 sea cells held: the one left took the whole cell's
    # correction, a pit kilometres deep beside a 20 m shelf.
    z, land, shaped, target, f = _held_coast(39)
    out = _settle(z, land, shaped, target, f, conserve)
    assert out.mean() == pytest.approx(-200.0, abs=1e-6)
    assert out[~land].min() > -1000.0, out[~land].min()
    # Each cell stays its side of the shore, and the sea keeps its pattern.
    assert (out[land] > SEA).all() and (out[~land] < SEA).all()
    assert np.corrcoef(z[~land], out[~land])[0, 1] > 0.5


def test_a_cell_with_enough_free_sea_keeps_its_held_cells_as_they_were():
    from world.regional_refinement_geometry import release_pinned
    z, land, shaped, target, f = _held_coast(20)
    block = np.zeros(land.size, dtype=np.int64)
    low = np.where(land, SEA + MARGIN, -np.inf)
    high = np.where(land, np.inf, SEA - MARGIN)
    kept = release_pinned(z, block, target.ravel(), low, high, shaped.hold)
    assert np.array_equal(kept, shaped.hold)
    out = _settle(z, land, shaped, target, f, conserve_within_room)
    assert np.array_equal(out[shaped.hold], z[shaped.hold])


@pytest.mark.parametrize("conserve", [conserve_within_room, conserve_within])
def test_what_the_sea_built_keeps_its_depth_when_a_pinned_cell_is_let_go(conserve):
    # 39 of 40 sea cells held, 12 of them a lagoon at its own depth: the
    # rest of the held sea shares the cell's mean, the lagoon stays as laid.
    z, land, shaped, target, f = _held_coast(39)
    forms = np.zeros(land.size, dtype=bool)
    forms[np.flatnonzero(shaped.hold.ravel())[:12]] = True
    shaped.forms = forms.reshape(land.shape)
    z = np.where(shaped.forms, SEA - 3.0, z)
    shaped.elevation = z.copy()
    out = _settle(z, land, shaped, target, f, conserve)
    assert out.mean() == pytest.approx(-200.0, abs=1e-6)
    assert np.array_equal(out[shaped.forms], z[shaped.forms])
    assert out[~land & ~shaped.forms].min() > -1000.0


def test_a_child_maps_trench_stops_at_its_floor_with_every_mean_kept():
    """A child map's settle clips (``conserve_within``): its sea stops at
    the floor, a 9 km trench cell no longer reaching 14 km."""
    from world import regional_coasts as coasts
    rng = np.random.default_rng(2)
    f = 8
    coarse = np.full((3, 3), -2000.0)
    coarse[1, 1] = -9000.0
    z = np.minimum(ds._bilinear(coarse, f) + rng.normal(0.0, 800.0, (24, 24)), -1.0)
    none = np.zeros(z.shape, dtype=bool)
    kw = dict(keep_land=none, keep_sea=~none, held=none, sea_level=SEA, shaped=None,
              coarse_land=np.zeros(coarse.shape, dtype=bool), margin=MARGIN)
    unbound, _ = coasts.settle(z, coarse, f, **kw)
    assert unbound.min() < -12000.0
    out, _ = coasts.settle(z, coarse, f, floor=np.full(z.shape, -9300.0), **kw)
    assert out.min() >= -9300.0
    assert np.allclose(out.reshape(3, f, 3, f).mean(axis=(1, 3)), coarse, atol=1e-6)


def test_a_dry_hollow_among_high_ground_keeps_above_the_floor():
    """docs/scientific-evidence/trench-depth-2026-11-06: a dry hollow below
    the datum is held land with no bound either side, so on a procedural
    step (blocks of 2 by 2) beside high ground the detail and the means put
    back dug lone pits kilometres deep in it (-4.0 and -4.4 km on a disc's
    High step, its world -300 m) and raised towers beside them. Above the
    sea floor's bound its cells stay near the world's depth, means exact."""
    rng = np.random.default_rng(1)
    f = 2
    coarse = np.full((6, 6), 2500.0)
    coarse[2:4, 2:4] = -300.0
    fine = np.kron(coarse, np.ones((f, f))) + rng.normal(0.0, 1500.0, (12, 12))
    held = np.kron(coarse < SEA, np.ones((f, f), dtype=bool))
    low = np.where(held, -np.inf, SEA + MARGIN)
    high = np.full(fine.shape, np.inf)
    unbound = conserve_within_room(fine, coarse, f, low, high, iterations=24)
    assert unbound[held].min() < -2000.0
    floor = np.full(fine.shape, -300.0 - ctr.SEA_FLOOR_MARGIN_M)
    out = conserve_within_room(fine, coarse, f, low, high, iterations=24, floor=floor)
    assert out[held].min() >= floor[held].min() - 1e-6
    assert out[held].max() < 1000.0
    assert np.allclose(out.reshape(6, f, 6, f).mean(axis=(1, 3)), coarse, atol=1e-6)


# ---------------------------------------------------------------------------
# Rivers across a procedural step's seams, and its reach graph
# ---------------------------------------------------------------------------

def _tile(tmp_path, tid, core, fields, shape):
    """One procedural tile archive holding ``fields`` (frame-shaped) on its
    core, its window the core itself."""
    r0, r1, c0, c1 = core
    owned = np.zeros(shape, dtype=bool)
    owned[r0:r1, c0:c1] = True
    arrays = {"owned": owned[r0:r1, c0:c1].copy(),
              "window": np.array([r0, r1, c0, c1, 4], dtype=np.int64)}
    for name, value in fields.items():
        arrays[name] = np.asarray(value)[r0:r1, c0:c1].copy()
    path = str(tmp_path / f"{tid}.npz")
    cg.write_archive(path, arrays)
    return {"id": tid, "path": path, "bounds": [r0, r1, c0, c1], "core": [r0, r1, c0, c1]}


def _code(dy, dx):
    return OFFSETS.index((dy, dx))


def _two_tiles(tmp_path):
    """A frame 12 by 20, two tiles side by side (seam at column 10). A river
    runs east along row 4 in the left tile and is routed by the right tile
    along row 6 to the sea at the frame's east edge; the left one ends on
    the right tile's dry land at the seam."""
    shape = (12, 20)
    z = np.tile(np.linspace(60.0, 1.0, shape[1]), (shape[0], 1))
    z[4, :] -= 3.0
    z[5, 10:13] -= 2.0
    land = np.ones(shape, dtype=bool)
    land[:, 18:] = False
    z[~land] = -5.0
    river = np.zeros(shape, dtype=bool)
    code = np.full(shape, -1, dtype=np.int8)
    area = np.zeros(shape, dtype=np.float32)
    flow = np.zeros(shape, dtype=np.float32)
    river[4, 2:10] = True
    code[4, 2:10] = _code(0, 1)
    area[4, 2:10] = np.linspace(100.0, 800.0, 8)
    flow[4, 2:10] = np.linspace(1.0, 8.0, 8)
    river[6, 10:18] = True
    code[6, 10:18] = _code(0, 1)
    area[6, 10:18] = 900.0
    flow[6, 10:18] = 9.0
    fields = {"elevation": z.astype(np.float32), "land": land,
              "lake": np.zeros(shape, dtype=bool), "is_river": river, "flow_direction": code,
              "drainage_km2": area, "discharge_mean_m3s": flow}
    tiles = [_tile(tmp_path, "0-0", (0, 12, 0, 10), fields, shape),
             _tile(tmp_path, "0-1", (0, 12, 10, 20), fields, shape)]
    return tiles, shape


def test_a_river_ending_on_dry_land_at_a_seam_is_carried_on_to_water(tmp_path):
    tiles, shape = _two_tiles(tmp_path)
    before = [cg.file_digest(t["path"]) for t in tiles]
    done = rs.close_river_seams(tiles, shape)
    assert done["ends"] == 1 and done["closed"] == 1 and done["cells"] >= 1
    assert set(done["rewritten"]) == {"0-1"}
    assert cg.file_digest(tiles[1]["path"]) == done["rewritten"]["0-1"] != before[1]
    assert cg.file_digest(tiles[0]["path"]) == before[0]
    fields, known = rs.read_window(tiles, (0, shape[0], 0, shape[1]),
                                   ("is_river", "flow_direction", "land", "lake",
                                    "drainage_km2"))
    arrays, summary = rs.trace_reaches(tiles, _Frame(shape))
    assert summary["ends"]["land"] == 0 and summary["ends_on_land_at_tile_edge"] == 0
    assert summary["ends"]["sea"] == 1 and summary["cycles"] == 0
    assert summary["river_cells_off_the_graph"] == 0
    # The carried river keeps its catchment, and running the pass again
    # changes nothing.
    carried = fields["is_river"] & (np.arange(shape[1])[None, :] >= 10) \
        & (fields["drainage_km2"] >= 800.0)
    assert carried.sum() >= 1
    # It joins the right tile's copy of the same river at its head, so the
    # next step does not count the catchment twice.
    from world.continent_hydrology import _frame_receivers
    code = np.where(fields["is_river"], fields["flow_direction"], -1)
    receiver, _off = _frame_receivers(code)
    head = 6 * shape[1] + 10
    assert (receiver == head).sum() == 1
    again = rs.close_river_seams(tiles, shape)
    assert again["ends"] == 0 and again["rewritten"] == {}


class _Frame:
    def __init__(self, shape):
        self.h, self.w = shape
        self.shape = shape
        self.cell_km = 0.04
        self.x_min_km = 0.0
        self.y_max_km = self.h * self.cell_km


def test_the_reach_graph_follows_junctions_and_orders_its_reaches(tmp_path):
    shape = (9, 9)
    river = np.zeros(shape, dtype=bool)
    code = np.full(shape, -1, dtype=np.int8)
    area = np.zeros(shape, dtype=np.float32)
    # Two heads join at (4, 4); the trunk runs east to the sea at column 8.
    for r, c in ((1, 1), (2, 2), (3, 3)):
        river[r, c], code[r, c], area[r, c] = True, _code(1, 1), 10.0 * r
    for r, c in ((7, 1), (6, 2), (5, 3)):
        river[r, c], code[r, c], area[r, c] = True, _code(-1, 1), 10.0 * (8 - r)
    for c in range(4, 8):
        river[4, c], code[4, c], area[4, c] = True, _code(0, 1), 100.0 + c
    land = np.ones(shape, dtype=bool)
    land[:, 8] = False
    fields = {"elevation": np.zeros(shape, np.float32), "land": land,
              "lake": np.zeros(shape, bool), "is_river": river, "flow_direction": code,
              "drainage_km2": area, "discharge_mean_m3s": area / 10.0}
    tiles = [_tile(tmp_path, "0-0", (0, 9, 0, 9), fields, shape)]
    arrays, summary = rs.trace_reaches(tiles, _Frame(shape))
    assert summary["reaches"] == 3 and summary["river_cells"] == 10
    assert summary["ends"]["junction"] == 2 and summary["ends"]["sea"] == 1
    trunk = int(np.flatnonzero(arrays["reach_end"] == REACH_ENDS["sea"])[0])
    assert sorted(arrays["reach_order"].tolist()) == [1, 1, 2]
    assert arrays["reach_order"][trunk] == 2
    assert (arrays["reach_downstream"][arrays["reach_end"] == REACH_ENDS["junction"]]
            == trunk).all()
    assert arrays["reach_drainage_km2"][trunk] == pytest.approx(107.0)
    # Each reach is a polyline on the plane; the trunk ends on the sea.
    start, count = arrays["reach_start"][trunk], arrays["reach_count"][trunk]
    assert count == 5
    assert arrays["points_km"][start + count - 1][0] == pytest.approx(8.5 * 0.04)


def _lake_outflow_fields(shape):
    """A lake on (4, 1) and (4, 2) whose water runs east into a head at
    (4, 3), and on along row 4 to the sea at column 8."""
    river = np.zeros(shape, dtype=bool)
    code = np.full(shape, -1, dtype=np.int8)
    area = np.zeros(shape, dtype=np.float32)
    lake = np.zeros(shape, dtype=bool)
    lake[4, 1:3] = True
    code[4, 1:3] = _code(0, 1)
    for c in range(3, 8):
        river[4, c], code[4, c], area[4, c] = True, _code(0, 1), 50.0 + c
    land = np.ones(shape, dtype=bool)
    land[:, 8] = False
    return {"elevation": np.zeros(shape, np.float32), "land": land, "lake": lake,
            "is_river": river, "flow_direction": code, "drainage_km2": area,
            "discharge_mean_m3s": area / 10.0}


def test_a_river_leaving_a_lake_begins_on_the_lake(tmp_path):
    # It used to begin on the dry cell below the lake, half a cell and more
    # off its shore, as if the lake had no outflow.
    from world.continent_hydrology import reach_graph
    shape = (9, 9)
    fields = _lake_outflow_fields(shape)
    tiles = [_tile(tmp_path, "0-0", (0, 9, 0, 9), fields, shape)]
    for arrays, _summary in (rs.trace_reaches(tiles, _Frame(shape)),
                             reach_graph(_Frame(shape), fields)):
        assert arrays["reach_start"].size == 1
        start, count = arrays["reach_start"][0], arrays["reach_count"][0]
        # The lake cell it leaves (4, 2), its five river cells, the sea cell.
        assert count == 7
        assert arrays["points_km"][start] == pytest.approx((2.5 * 0.04, (9 - 4.5) * 0.04))
        assert arrays["points_km"][start + 1] == pytest.approx((3.5 * 0.04, (9 - 4.5) * 0.04))


def test_a_head_beside_a_lake_that_does_not_drain_it_begins_on_its_own_cell(tmp_path):
    from world.continent_hydrology import reach_graph
    shape = (9, 9)
    fields = _lake_outflow_fields(shape)
    fields["flow_direction"][4, 1:3] = -1          # a closed lake
    tiles = [_tile(tmp_path, "0-0", (0, 9, 0, 9), fields, shape)]
    for arrays, _summary in (rs.trace_reaches(tiles, _Frame(shape)),
                             reach_graph(_Frame(shape), fields)):
        assert arrays["reach_count"][0] == 6
        assert arrays["points_km"][0][0] == pytest.approx(3.5 * 0.04)


def test_a_lake_draining_into_a_junction_drains_by_a_reach_of_its_own(tmp_path):
    # Its water ran straight into a junction two rivers feed, and no line
    # left the lake. The reaches already there keep their points.
    from world.continent_hydrology import reach_graph
    shape = (9, 9)
    fields = _lake_outflow_fields(shape)
    for r in range(5, 8):                          # tributaries from the south
        fields["is_river"][r, 3] = True            # and from the north
        fields["flow_direction"][r, 3] = _code(-1, 0)
        fields["drainage_km2"][r, 3] = 20.0
        fields["is_river"][r - 4, 3] = True
        fields["flow_direction"][r - 4, 3] = _code(1, 0)
        fields["drainage_km2"][r - 4, 3] = 30.0
    fields["drainage_km2"][4, 3] = 200.0
    closed = {key: np.array(value) for key, value in fields.items()}
    closed["flow_direction"][4, 1:3] = -1
    for drawn, plain in ((rs.trace_reaches([_tile(tmp_path, "0-0", (0, 9, 0, 9), fields, shape)],
                                           _Frame(shape)),
                          rs.trace_reaches([_tile(tmp_path, "0-1", (0, 9, 0, 9), closed, shape)],
                                           _Frame(shape))),
                         (reach_graph(_Frame(shape), fields), reach_graph(_Frame(shape), closed))):
        arrays, before = drawn[0], plain[0]
        old = before["reach_start"].size
        assert arrays["reach_start"].size == old + 1
        count = before["reach_start"][-1] + before["reach_count"][-1]
        assert np.array_equal(arrays["points_km"][:count], before["points_km"][:count])
        assert np.array_equal(arrays["reach_downstream"][:old], before["reach_downstream"][:old])
        start = arrays["reach_start"][-1]
        assert arrays["reach_count"][-1] == 2
        # From the lake cell (4, 2) to the junction at (4, 3), where the
        # reach leaving it begins.
        assert arrays["points_km"][start] == pytest.approx((2.5 * 0.04, (9 - 4.5) * 0.04))
        assert arrays["points_km"][start + 1] == pytest.approx((3.5 * 0.04, (9 - 4.5) * 0.04))
        trunk = arrays["reach_downstream"][-1]
        assert arrays["points_km"][arrays["reach_start"][trunk]] == pytest.approx(
            arrays["points_km"][start + 1])


def test_a_lake_draining_into_a_river_part_way_along_drains_by_a_reach_of_its_own(tmp_path):
    # Its water ran into a river cell part-way along a reach, not at a
    # junction, and no line left the lake. The reaches already there keep
    # their points, numbers and orders.
    from world.continent_hydrology import reach_graph
    from world.continent_views import _eased
    shape = (9, 9)
    fields = _lake_outflow_fields(shape)
    fields["lake"][4, 1:3] = False
    fields["flow_direction"][4, 1:3] = -1
    for c in range(1, 3):                          # the river begins at (4, 1)
        fields["is_river"][4, c] = True
        fields["flow_direction"][4, c] = _code(0, 1)
        fields["drainage_km2"][4, c] = 40.0 + c
    fields["lake"][2:4, 4] = True                  # a lake north of (4, 4)
    fields["flow_direction"][2, 4] = _code(1, 0)
    fields["flow_direction"][3, 4] = _code(1, 0)
    fields["drainage_km2"][3, 4] = 12.0
    fields["drainage_km2"][4, 4] = 66.0
    fields["discharge_mean_m3s"] = fields["drainage_km2"] / 10.0
    closed = {key: np.array(value) for key, value in fields.items()}
    closed["flow_direction"][3, 4] = -1
    region = rs.trace_reaches([_tile(tmp_path, "0-0", (0, 9, 0, 9), fields, shape)], _Frame(shape))
    for drawn, plain in ((region,
                          rs.trace_reaches([_tile(tmp_path, "0-1", (0, 9, 0, 9), closed, shape)],
                                           _Frame(shape))),
                         (reach_graph(_Frame(shape), fields), reach_graph(_Frame(shape), closed))):
        arrays, before = drawn[0], plain[0]
        old = before["reach_start"].size
        assert arrays["reach_start"].size == old + 1
        count = before["reach_start"][-1] + before["reach_count"][-1]
        assert np.array_equal(arrays["points_km"][:count], before["points_km"][:count])
        for name in ("reach_downstream", "reach_order", "reach_count"):
            assert np.array_equal(arrays[name][:old], before[name][:old])
        start = arrays["reach_start"][-1]
        assert arrays["reach_count"][-1] == 2 and arrays["reach_order"][-1] == 1
        # From the lake cell (3, 4) to the river's cell (4, 4), a point of
        # the reach it flows on in.
        assert arrays["points_km"][start] == pytest.approx((4.5 * 0.04, (9 - 3.5) * 0.04))
        assert arrays["points_km"][start + 1] == pytest.approx((4.5 * 0.04, (9 - 4.5) * 0.04))
        river = arrays["reach_downstream"][-1]
        span = arrays["points_km"][arrays["reach_start"][river]:
                                   arrays["reach_start"][river] + arrays["reach_count"][river]]
        assert (span == arrays["points_km"][start + 1]).all(axis=1).sum() == 1
        # Eased as a map draws it, it still ends on the river's line.
        eased = _eased(arrays["points_km"].astype(float), arrays["reach_start"],
                       arrays["reach_count"], arrays["reach_downstream"])
        at = int(np.flatnonzero((span == arrays["points_km"][start + 1]).all(axis=1))[0])
        assert np.array_equal(eased[start + 1], eased[arrays["reach_start"][river] + at])
        assert np.array_equal(eased[:count], _eased(arrays["points_km"].astype(float),
                                                    arrays["reach_start"],
                                                    arrays["reach_count"])[:count])
    # The region's reach carries the lake's own water: what the river
    # gathers at (4, 4) beyond the cell above it.
    assert region[0]["reach_drainage_km2"][-1] == pytest.approx(66.0 - 53.0)


# ---------------------------------------------------------------------------
# The step above's divides
# ---------------------------------------------------------------------------

class _Crop:
    """A step above of 2 by 4 cells, read at each fine cell as its own."""

    def __init__(self, fields, factor):
        self.fields = fields
        self.shape = fields["channel_receiver"].shape
        rows, cols = self.shape
        self._cells = (np.repeat(np.arange(rows), factor)[:, None].repeat(cols * factor, 1),
                       np.repeat(np.arange(cols), factor)[None, :].repeat(rows * factor, 0))

    def cell_of(self, _lat, _lon):
        return self._cells


class _Window:
    def __init__(self, shape):
        self.shape = shape
        self.lat = self.lon = None


def test_a_finer_step_keeps_the_divides_of_the_step_above():
    f = 4
    # Columns 0-1 drain west to cell (0, 0); columns 2-3 east to (0, 3).
    receiver = np.array([[-1, 0, 3, -1], [0, 1, 2, 3]])
    crop = _Crop({"channel_receiver": receiver}, f)
    window = _Window((2 * f, 4 * f))
    flowing = np.ones(window.shape, dtype=bool)
    walls = basin_walls(window, crop, flowing)
    # One side of the divide between columns 1 and 2 of the step above, and
    # nowhere else.
    columns = np.flatnonzero(walls.any(axis=0))
    assert columns.size == 1 and columns[0] in (2 * f - 1, 2 * f)
    assert walls[:, columns[0]].all()
    # Water that ends in one lake ends in the whole lake: no divide inside it.
    lake = np.zeros((2, 4), dtype=bool)
    lake[0, 0] = lake[0, 3] = True
    crop = _Crop({"channel_receiver": receiver, "lake": lake,
                  "lake_id": np.where(lake, 7, -1)}, f)
    assert not basin_walls(window, crop, flowing).any()


def test_a_procedural_steps_streams_start_on_as_many_cells_as_the_step_aboves_rivers():
    from types import SimpleNamespace
    from world.regional_refinement_settings import MIN_CHANNEL_CELLS
    cfg = SimpleNamespace(river_threshold_km2=9000.0)
    window = SimpleNamespace(cell_km=0.15, factor=8)
    above_km = 0.15 * 8
    # The step above (1.2 km cells, four to a cell of its own step above)
    # starts its rivers at 9000 / 4² km²: as many of its cells as this
    # step's streams start on of its own.
    stream = rs.own_stream_km2(cfg, 4, window)
    assert stream == pytest.approx(9000.0 / 16 / 64)
    assert stream / 0.15 ** 2 == pytest.approx(9000.0 / 16 / above_km ** 2)
    # Never on fewer than the channels' fewest cells, and none without the
    # step above's factor.
    assert rs.own_stream_km2(cfg, 400, window) == pytest.approx(MIN_CHANNEL_CELLS * 0.15 ** 2)
    assert rs.own_stream_km2(cfg, None, window) is None


def test_streams_crossing_in_an_x_join_instead():
    w = 4
    receiver = np.full((4, w), -1, dtype=np.int64)
    # A carried river steps south-west across the square (1, 1)-(2, 2); a
    # stream steps south-east across it, and a smaller one crosses the
    # stream lower down.
    receiver[1, 2], receiver[2, 1] = 2 * w + 1, 3 * w + 1
    receiver[0, 0], receiver[1, 1], receiver[2, 2] = 1 * w + 1, 2 * w + 2, 3 * w + 3
    receiver[2, 3] = 3 * w + 2
    rivers = receiver >= 0
    kept = np.zeros(rivers.shape, dtype=bool)
    kept[1, 2] = kept[2, 1] = True
    drainage = np.where(rivers, 10.0, 0.0)
    drainage[2, 3] = 1.0
    out = rs.uncrossed(receiver, rivers, kept, drainage)
    # The stream joins the carried river where that river steps to; the
    # carried river keeps its course.
    assert out[1, 1] == 2 * w + 1
    assert out[1, 2] == receiver[1, 2] and out[2, 1] == receiver[2, 1]
    # Of two streams, the smaller joins the larger where it steps to.
    assert out[2, 3] == 3 * w + 3 and out[2, 2] == receiver[2, 2]
    # Never onto a cell whose water comes back.
    loop = receiver.copy()
    loop[2, 1] = 1 * w + 1
    out = rs.uncrossed(loop, rivers, kept, drainage)
    assert out[1, 1] == receiver[1, 1]


def _pitted_slope(f=8):
    """A slope falling east, with a round hollow 12 m deep and a narrow
    groove 20 m deep along one row, a stream running east through both."""
    from types import SimpleNamespace
    shape = (5 * f, 6 * f)
    rows, cols = np.indices(shape)
    z = 200.0 - 0.2 * cols
    round_hollow = np.hypot(rows - 12, cols - 14) < 5
    z = np.where(round_hollow, z - 12.0 * (1.0 - np.hypot(rows - 12, cols - 14) / 5.0) - 4.0, z)
    groove = (rows == 30) & (cols >= 20) & (cols < 26)
    z = np.where(groove, z - 20.0, z)
    flowing = np.ones(shape, dtype=bool)
    seeds = np.zeros(shape, dtype=bool)
    seeds[:, -1] = True
    from world.regional_refinement_hydrology import priority_flood
    filled = priority_flood(z, flowing, seeds)[0]
    streams = np.zeros(shape, dtype=bool)
    streams[12, :] = streams[30, :] = True
    frame = SimpleNamespace(w=shape[1])
    window = SimpleNamespace(factor=f, row0=0, col0=0, frame=frame)
    return window, z, flowing, streams, filled, round_hollow, groove


def test_a_hollow_on_a_stream_holds_a_pond_and_a_groove_is_filled():
    from world.continent_hydrology import FINE_ID_BASE
    window, z, flowing, streams, filled, round_hollow, groove = _pitted_slope()
    pond, level, ids, fill = rs.stream_ponds(window, z, flowing, streams, filled)
    # The round hollow is a pond at its spill level, one lake.
    assert pond[round_hollow].mean() > 0.8 and not pond[~round_hollow].any()
    assert np.allclose(level[pond], filled[pond])
    assert np.unique(ids[pond]).size == 1 and ids[pond][0] >= FINE_ID_BASE
    # The groove is filled to where its water leaves it, not ponded.
    assert not pond[groove].any()
    assert np.isfinite(fill[groove]).all()
    assert np.allclose(fill[groove], filled[groove])
    # A carried river makes no pond, and fills only small hollows.
    pond, _level, _ids, fill = rs.stream_ponds(window, z, flowing, streams, filled, ponds=False)
    assert not pond.any()
    assert np.isfinite(fill[groove]).all() and not np.isfinite(fill[round_hollow]).any()


def test_a_real_earth_pond_stands_only_on_a_surveyed_lake():
    window, z, flowing, streams, filled, round_hollow, _groove = _pitted_slope()
    none = np.zeros(z.shape, dtype=bool)
    pond, _level, _ids, fill = rs.stream_ponds(window, z, flowing, streams, filled, surveyed=none)
    # No lake there on Earth: the hollow is filled to its spill level.
    assert not pond.any()
    inside = round_hollow & (filled - z > 1.0)
    assert np.allclose(fill[inside], filled[inside])
    # A surveyed lake over a third of the hollow keeps the whole pond.
    cols = np.indices(z.shape)[1]
    some = round_hollow & (cols < 14)
    kept = rs.stream_ponds(window, z, flowing, streams, filled, surveyed=some)
    anywhere = rs.stream_ponds(window, z, flowing, streams, filled)
    assert all(np.array_equal(x, y, equal_nan=True) for x, y in zip(kept, anywhere))


def test_a_carried_course_leaves_the_window_where_it_runs_off():
    # The boundary's exit lay where the straight link crossed the edge, on
    # the valley's side; the course's own last cell inside is the exit.
    course = [(10.5, float(c) + 0.5) for c in range(14, 22)]
    inward = [(float(r) + 0.5, 5.5) for r in range(-3, 6)]
    exits = rs.course_exits([(course, 0, 1, False), (inward, 2, 3, False)], (20, 20))
    assert exits.sum() == 1 and exits[10, 19]


def test_a_carried_river_crosses_a_filled_hollow_along_its_floor():
    # A corridor three cells wide: its floor along the middle row, its sides
    # 5-20 m higher, and a rise across it near its outlet that fills floor
    # and sides above it to one hollow. The plain flood crossed the filled
    # hollow breadth first, 26 of its 30 cells up the sides; this one keeps
    # to the floor and leaves over the rim's lowest cell.
    z = np.full((3, 30), 25.0)
    z[:, :3] = 60.0
    z[1, :] = np.linspace(20.0, 5.0, 30)
    z[1, 3] = 30.0
    mask = np.ones(z.shape, dtype=bool)
    seeds = np.zeros(z.shape, dtype=bool)
    seeds[1, 0] = True
    filled, parent, order = rs.floor_flood(z, mask, seeds)
    assert np.allclose(filled[1, 4:], 25.0) and order[0] == 30
    cell = 1 * 30 + 29
    path = []
    while cell >= 0:
        path.append(divmod(int(cell), 30))
        cell = int(parent.ravel()[cell])
    assert path[-1] == (1, 0) and sum(row != 1 for row, _col in path) <= 1
    assert sorted(order.tolist()) == list(range(z.size))


def test_a_carried_river_crossing_a_ridge_runs_in_a_valley_that_falls_along_it():
    # A finer step held the step above's course over a ridge its own detail
    # stood across it, and the river was cut through it as a trench. Its
    # ground now falls along the course, the ridge cut and the hollow below
    # it filled alike, with the sides rising to the ground at the
    # corridor's edge; a tributary joining it falls to the trunk's floor.
    f = 8
    rows, cols = np.mgrid[0:40, 0:64].astype(float)
    z = 200.0 - 2.0 * cols + 140.0 * np.exp(-((cols - 30.0) / 3.0) ** 2) \
        - 30.0 * np.exp(-((cols - 44.0) / 3.0) ** 2)
    trunk = [(20.5, c + 0.5) for c in range(2, 60)]
    branch = [(r + 0.5, 40.5) for r in range(4, 21)]
    valleys = [(trunk[:41], 1, 2, False), (trunk[40:], 2, 3, True), (branch, 4, 2, False)]
    shaped, floors = ctr.course_valleys(z, valleys, f, SEA + MARGIN)
    along = [shaped[int(r), int(c)] for r, c in trunk]
    assert np.all(np.diff(along) <= 1e-9)
    down = [shaped[int(r), int(c)] for r, c in branch]
    assert np.all(np.diff(down) <= 1e-9)
    # Cut and filled alike: the ridge is cut, the hollow below it filled.
    assert shaped[20, 30] < z[20, 30] - 50.0 and shaped[20, 44] > z[20, 44] + 5.0
    # The sea's end is at the shore; land stays land.
    assert shaped[20, 59] == pytest.approx(SEA + MARGIN)
    assert (shaped[z >= SEA + MARGIN] >= SEA + MARGIN).all()
    # The floor along the course is held; past the corridor nothing moves.
    reach = ctr.CORRIDOR_HALF_WIDTH_CELLS * f
    assert floors[20, 2:60].all() and floors[4:21, 40].all() and not floors[10, 10:20].any()
    far = np.abs(rows - 20.5) > reach + 1
    far &= np.abs(cols - 40.5) > reach + 1
    assert np.array_equal(shaped[far], z[far])


def test_carried_valley_uses_the_same_parent_floor_in_overlapping_nested_windows():
    from types import SimpleNamespace

    factor = 8
    frame = SimpleNamespace(radius_km=6371.0, x_min_km=0.0, y_max_km=24.0)

    def valley(left, right, discharge, ground):
        window = SimpleNamespace(factor=factor, frame=frame, cell_km=1.0,
                                 row0=0, col0=left * factor,
                                 coarse_shape=(3, right - left),
                                 shape=(24, (right - left) * factor))
        # Two parent cells of margin around the child window. Receiver
        # indices are local to each parent crop.
        shape = (7, right - left + 4)
        source, mouth = (3, 3 - left), (3, 4 - left)
        fields = {
            "elevation": np.full(shape, 180.0),
            "land": np.ones(shape, dtype=bool),
            "lake": np.zeros(shape, dtype=bool),
            "is_river": np.zeros(shape, dtype=bool),
            "_routed": np.ones(shape, dtype=bool),
            "channel_receiver": np.full(shape, -1, dtype=int),
            "discharge_mean_m3s": np.zeros(shape),
        }
        fields["elevation"][source] = 220.0
        fields["elevation"][mouth] = 120.0
        fields["is_river"][source] = True
        fields["channel_receiver"][source] = np.ravel_multi_index(mouth, shape)
        fields["discharge_mean_m3s"][source] = discharge
        crop = rs.LevelCrop(window, fields, margin=2)
        boundary = rs.level_boundary(window, crop, seed=46)
        assert len(boundary["valleys"]) == 1
        points = np.asarray(boundary["valleys"][0][0])
        profile, = boundary["valley_floors"]
        z = np.full(window.shape, ground)
        shaped, floor = ctr.course_valleys(z, boundary["valleys"], factor, SEA + MARGIN,
                                           profiles=boundary["valley_floors"])
        return points, profile, shaped, floor

    points, full_profile, full, full_floor = valley(0, 5, 1000.0, 300.0)
    left_points, left_profile, left, left_floor = valley(0, 2, 1000.0, 300.0)
    right_points, right_profile, right, right_floor = valley(2, 5, 1000.0, 500.0)
    assert left_points[-1, 1] >= left.shape[1] and right_points[0, 1] < 0
    np.testing.assert_array_equal(left_points, points)
    np.testing.assert_array_equal(right_points + (0, 16), points)
    np.testing.assert_array_equal(left_profile, full_profile)
    np.testing.assert_array_equal(right_profile, full_profile)
    np.testing.assert_array_equal(np.concatenate((left_floor, right_floor), axis=1), full_floor)
    joined = np.concatenate((left, right), axis=1)
    np.testing.assert_array_equal(joined[full_floor], full[full_floor])
    assert left_floor.any() and right_floor.any()

    _, small_profile, _, _ = valley(0, 5, 1.0, 300.0)
    np.testing.assert_array_equal(full_profile[[0, -1]], [220.0, 120.0])
    np.testing.assert_array_equal(full_profile[[0, -1]], small_profile[[0, -1]])
    assert np.all(np.diff(full_profile) < 0)
    assert np.all(full_profile[1:-1] < small_profile[1:-1])


def test_carried_valley_follows_parent_links_when_water_shortcuts_a_window_excursion(monkeypatch):
    from types import SimpleNamespace

    factor = 8
    frame = SimpleNamespace(radius_km=6371.0, x_min_km=0.0, y_max_km=40.0)
    source, bend, returning = (2, 1), (1, 2), (2, 3)

    def read_parent(_tiles, bounds, _names):
        r0, r1, c0, c1 = bounds
        shape = (r1 - r0, c1 - c0)
        data = {
            "elevation": np.full(shape, 180.0),
            "land": np.ones(shape, dtype=bool),
            "is_river": np.zeros(shape, dtype=bool),
            "flow_direction": np.full(shape, -1, dtype=np.int8),
            "drainage_km2": np.zeros(shape),
            "discharge_mean_m3s": np.zeros(shape),
        }
        src, mid, dst = [(r - r0, c - c0) for r, c in (source, bend, returning)]
        data["elevation"][src], data["elevation"][mid], data["elevation"][dst] = 220, 170, 120
        data["is_river"][src] = data["is_river"][mid] = True
        data["flow_direction"][src] = OFFSETS.index((-1, 1))
        data["flow_direction"][mid] = OFFSETS.index((1, 1))
        data["drainage_km2"][src], data["drainage_km2"][mid] = 100, 220
        data["discharge_mean_m3s"][src], data["discharge_mean_m3s"][mid] = 1000, 2000
        return data, np.ones(shape, dtype=bool)

    monkeypatch.setattr(rs, "read_window", read_parent)
    monkeypatch.setattr(rs, "_ring_points", lambda _window, _margin: (None, None))
    monkeypatch.setattr(rs, "_world_crop", lambda _task: None)
    monkeypatch.setattr(rs, "_world_fields", lambda *_: {})
    task = {"parent": {"offset": (0, 0), "kind": "simulated", "tiles": [],
                       "water_names": ("is_river", "flow_direction", "drainage_km2",
                                       "discharge_mean_m3s")}}

    def valley(top):
        window = SimpleNamespace(factor=factor, frame=frame, cell_km=1.0,
                                 row0=top * factor, row1=40, col0=0, col1=40,
                                 coarse_shape=(5 - top, 5),
                                 shape=((5 - top) * factor, 40))
        crop = rs.water_crop(task, window)
        boundary = rs.level_boundary(window, crop, seed=46)
        shaped, floors = ctr.course_valleys(np.full(window.shape, 300.0), boundary["valleys"],
                                            factor, SEA + MARGIN,
                                            profiles=boundary["valley_floors"])
        return crop, boundary, shaped, floors

    _, original, full, full_floor = valley(0)
    clipped_crop, clipped, subwindow, subwindow_floor = valley(2)
    m = rs.WATER_MARGIN_BLOCKS
    src, mid, dst = [(r + m - 2, c + m) for r, c in (source, bend, returning)]
    assert clipped_crop.fields["channel_receiver"][src] == np.ravel_multi_index(
        dst, clipped_crop.shape)
    assert clipped_crop.fields["discharge_mean_m3s"][mid] == 1000
    assert clipped["inflow_discharge"].sum() == 1000
    assert not clipped["exits"].any()
    for original_profile, clipped_profile in zip(original["valley_floors"],
                                                 clipped["valley_floors"], strict=True):
        np.testing.assert_array_equal(original_profile, clipped_profile)
    overlap = full_floor[2 * factor:]
    assert overlap.any()
    np.testing.assert_array_equal(subwindow_floor, overlap)
    np.testing.assert_array_equal(subwindow[overlap], full[2 * factor:][overlap])


# ---------------------------------------------------------------------------
# On a generated region
# ---------------------------------------------------------------------------

def test_a_generated_region_joins_its_seams_and_traces_its_finest_rivers(tmp_path, monkeypatch):
    from tests import test_region_maps as trm
    from world import continent_tiles as ct
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    cn._ANALYSES.clear()
    world = trm._world(tmp_path)
    extent = {"kind": "centre", "lat": 3.75, "lon": -165.0, "width": 300, "height": 160}
    rid = rm.create_region(str(world), extent, room=trm._room())["id"]
    record = rg.generate(str(world), rid, "high", workers=1, room=trm._room())
    steps = record["steps"]
    assert all("seams" in s for s in steps if s["kind"] == "procedural")
    assert all("seams" not in s for s in steps if s["kind"] == "simulated")
    finest = steps[-1]
    reaches = finest["reaches"]
    path = rg.reaches_path(str(world), rid, "high", len(steps) - 1)
    assert cg.file_digest(path) == reaches["digest"]
    assert reaches["reaches"] > 10 and reaches["cycles"] == 0
    assert reaches["ends_on_land_at_tile_edge"] == 0
    assert reaches["river_cells_off_the_graph"] == 0
    arrays = cg.read_tile(path)
    assert arrays["points_km"].shape[1] == 2
    assert int(arrays["reach_count"].sum()) == arrays["points_km"].shape[0]
    # Built again, nothing is redone and the graph is the same file.
    again = rg.generate(str(world), rid, "high", workers=1, room=trm._room())
    assert again["steps"][-1]["reaches"]["digest"] == reaches["digest"]
    assert [[t["digest"] for t in s["tiles"]] for s in again["steps"]] \
        == [[t["digest"] for t in s["tiles"]] for s in steps]
    cn._ANALYSES.clear()


def test_fjords_are_carved_once_by_the_first_step_fine_enough_to_draw_them():
    class Window:
        def __init__(self, cell_km, factor):
            self.cell_km, self.factor = cell_km, factor

    # Under a world's 100 km cells or a first step's 10 km, a fjord is not
    # drawn yet; under a 1.3 km step it is, and a finer step refines it.
    assert not rs.fjords_drawn_above(Window(10.3, 10))
    assert not rs.fjords_drawn_above(Window(1.29, 8))
    assert rs.fjords_drawn_above(Window(0.16, 8))
    assert rs.fjords_drawn_above(Window(0.04, 4))


def _fjord_valley(factor=8, cell_km=1.3):
    """A valley five parent cells long running west to a sea one parent cell
    wide, its water routed down the slopes to the valley floor and then
    west, under a world that would cut a fjord up all of it."""
    rows, cols = 4 * factor, 6 * factor
    r = np.arange(rows)[:, None]
    c = np.arange(cols)[None, :]
    valley = rows // 2
    z = np.where(c < factor, -40.0, 6.0 * (c - factor + 0.5) + 4.0 * np.abs(r - valley))
    land = z > 0
    receiver = np.where(r == valley, r * cols + c - 1, (r + np.sign(valley - r)) * cols + c)
    receiver = np.where(land, receiver, -1)
    drainage = np.full(rows * cols, cell_km * cell_km)
    for cell in np.argsort(-z.ravel()):
        if receiver.flat[cell] >= 0:
            drainage[receiver.flat[cell]] += drainage[cell]
    coarse_z = ds._block_mean(z, factor)
    return z, land, receiver, drainage.reshape(rows, cols), coarse_z, coarse_z > 0


def test_a_finer_steps_fjord_stops_at_the_step_aboves_coastal_band():
    from world import regional_coasts as coasts
    from world.regional_refinement_geometry import _neighbourhood
    f = 8
    z, land, receiver, drainage, coarse_z, coarse_land = _fjord_valley(f)
    keep_land = ds._expand(_neighbourhood(coarse_land, np.min), f).astype(bool)
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), f).astype(bool)

    def fjord(reach):
        shaped = coasts.carve(z, land, {"fjord_density": np.where(coarse_land, 1.0, 0.0)},
                              coarse_z, coarse_land, {"factor": f}, None, sea_level=SEA,
                              receiver=receiver, drainage=drainage, dy_km=1.3,
                              dx_km=np.full(z.shape[0], 1.3), keep_sea=keep_sea,
                              protected=np.zeros(z.shape, dtype=bool), fjord_reach=reach)
        return shaped.kind == coasts.KINDS["fjord"]

    # Free, the fjord runs up the whole valley, through land the step above
    # holds with its river in it.
    free = fjord(None)
    assert free[:, 4 * f:].any()
    # Held to the step above's coastal band (its land cells with sea beside
    # them), it is cut there, its head and breadth too, and nowhere further in.
    held = fjord(~keep_land)
    assert held.any() and not held[keep_land].any()
    assert held[:, f:2 * f].any()




def test_a_finer_coast_moves_its_parent_cells_mean_with_it():
    """A lone land cell the finer coast draws as a small island counts the
    sea round it on the fine cells it gave up, rather than a metre of sea
    held over the whole cell under its land's mean; a coast left alone
    moves no mean."""
    f = 8
    coarse_z = np.full((5, 5), -60.0)
    coarse_z[2, 2] = 6.0
    coarse_land = coarse_z > SEA
    kept = ds._expand(coarse_land, f).astype(bool)
    assert not ctr.moved_shore_means(coarse_z, coarse_land, kept, f, SEA, MARGIN).any()
    shore = np.zeros((5 * f, 5 * f), dtype=bool)
    shore[2 * f + 3:2 * f + 5, 2 * f + 3:2 * f + 5] = True
    moved = ctr.moved_shore_means(coarse_z, coarse_land, shore, f, SEA, MARGIN)
    assert np.count_nonzero(moved) == 1
    # Sixty of its sixty-four fine cells are the sea's, at the sea's depth.
    assert moved[2, 2] == pytest.approx(60 / 64 * (-60.0 - 6.0))
    # A sea cell half filled by the coast takes the land's height there.
    coarse_z[2, 3] = -4.0
    shore[2 * f:3 * f, 3 * f:3 * f + f // 2] = True
    moved = ctr.moved_shore_means(coarse_z, coarse_land, shore, f, SEA, MARGIN)
    assert moved[2, 3] > 0.0


def test_a_finer_steps_shallow_sea_and_low_land_are_not_the_step_aboves_squares():
    """Kept to the step above's means, the sea a shrunken island gave back
    stood a metre deep over the whole cell; moved with the coast it lies
    nearer its neighbours' depth, and its island is not raised to carry the
    cell's mean."""
    f = 8
    coarse_z = np.full((5, 5), -60.0)
    coarse_z[2, 2] = 6.0
    coarse_land = coarse_z > SEA
    shore = np.zeros((5 * f, 5 * f), dtype=bool)
    shore[2 * f + 3:2 * f + 5, 2 * f + 3:2 * f + 5] = True
    smooth = ds._bilinear(coarse_z, f)
    low = np.where(shore, SEA + MARGIN, -np.inf)
    high = np.where(shore, np.inf, SEA - MARGIN)
    block = (np.arange(5 * f)[:, None] // f * 5 + np.arange(5 * f)[None, :] // f).ravel()

    def kept(target):
        def spread(values):
            return ds._bilinear(np.asarray(values, dtype=float).reshape(5, 5), f).ravel()
        return conserve_by_room(smooth.ravel(), block, target.ravel(), low.ravel(),
                                high.ravel(), spread, iterations=24).reshape(smooth.shape)

    held = kept(coarse_z)
    moved = kept(coarse_z + ctr.moved_shore_means(coarse_z, coarse_land, shore, f, SEA, MARGIN))
    cell = (slice(2 * f, 3 * f), slice(2 * f, 3 * f))
    sea = ~shore[cell]
    # Held to +6 m, the cell's sea lies a few metres deep beside sea sixty
    # metres deep, and its island stands a hundred metres up.
    assert held[cell][sea].mean() > -6.0 and held[cell][~sea].max() > 100.0
    assert moved[cell][sea].mean() < -30.0 and moved[cell][~sea].max() < 50.0


def _world_window(height, width, f):
    """A whole small world as a crop, and a window of ``f`` by ``f`` fine
    cells to each world cell on its own latitude-longitude grid."""
    from types import SimpleNamespace

    from world.continent_tiles import WorldCrop
    rows = (np.arange(height * f) + 0.5) / f
    cols = (np.arange(width * f) + 0.5) / f
    lat = np.repeat((90.0 - rows * 180.0 / height)[:, None], width * f, axis=1)
    lon = np.repeat((cols * 360.0 / width - 180.0)[None, :], height * f, axis=0)
    window = SimpleNamespace(lat=lat, lon=lon, reached=np.ones(lat.shape, dtype=bool))
    return window, lambda fields: WorldCrop(height, width, 6371.0, 0, height, 0, width, fields)


def test_a_world_land_cells_mean_falls_with_the_sea_the_tile_drew_into_it():
    """On a continent (and a region's first step) a lone world land cell
    the tile draws as a small island counts the sea round it, no deeper than
    a coast's water, on the fine cells the coast gave the sea; land drawn
    into a sea cell keeps the
    sea's mean, and a coast left on the world's cells moves nothing."""
    f = 8
    world_z = np.full((6, 12), -60.0)
    world_z[2, 5] = 118.0
    window, make = _world_window(6, 12, f)
    crop = make({"elevation": world_z, "land": world_z > SEA})
    kept = ds._expand(world_z > SEA, f).astype(bool)
    assert not ctr.moved_world_means(window, crop, kept, SEA, MARGIN).any()
    drawn = np.zeros(kept.shape, dtype=bool)
    drawn[2 * f + 2:2 * f + 6, 5 * f + 2:5 * f + 6] = True
    # The coast also brings land into the sea cell beside it.
    drawn[2 * f:3 * f, 6 * f:6 * f + 2] = True
    moved = ctr.moved_world_means(window, crop, drawn, SEA, MARGIN)
    assert np.count_nonzero(moved) == 1
    # Its sea sixty metres deep round it is counted at a coast's depth.
    assert moved[2, 5] == pytest.approx(48 / 64 * (-ctr.COAST_SEA_DEPTH_M - 118.0))


def test_a_shoal_sinks_into_the_deeper_sea_round_it_but_not_beside_land():
    """A world sea cell a metre deep among deep water sinks a few metres,
    so its fine cells can slope rather than lie flat at the shore's margin;
    one in a bay of higher land does not."""
    world_z = np.full((6, 12), -120.0)
    world_z[2, 3] = -1.2
    world_z[3:6, 9:12] = 40.0
    world_z[4, 10] = -1.0
    window, make = _world_window(6, 12, 4)
    crop = make({"elevation": world_z, "land": world_z > SEA})
    sink = ctr.shoal_sink(crop, SEA)
    assert -ctr.LOW_PLAIN_LIFT_M <= sink[2, 3] < -5.0
    assert sink[4, 10] == 0.0
    assert np.count_nonzero(sink) == 1
