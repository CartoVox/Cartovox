"""What a subducting slab builds, isolated by switching boundary classes off.

The same plates are classified once; relief is then built with and without a
class's distance field, so the difference is that class's own relief.
"""
import copy
from dataclasses import replace

import numpy as np
import pytest

from world.config import CONFIG
from world.sphere import Grid
from world.tectonics import ANDEAN_CRUST_KM, ARC, SUBDUCT, Tectonics

WIDTH = 192


def classified(seed):
    # No ocean-floor noise, so a difference over the ocean is the boundary's.
    cfg = replace(CONFIG, seed=seed, width=WIDTH, height=WIDTH // 2, oceanic_relief_m=0.0)
    grid = Grid(WIDTH, WIDTH // 2, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(seed))
    tec.build_plates()
    tec.classify_boundaries()
    return tec


def relief_without(tec, *classes):
    """Build relief on a copy with ``classes`` absent; returns (copy, elevation)."""
    built = copy.deepcopy(tec)
    real = built._field

    def field(btype):
        if btype in classes:
            shape = built.plate_id.shape
            return (np.full(shape, built.grid.radius_km * np.pi), np.zeros(shape),
                    np.full(shape, -1, dtype=np.int32))
        return real(btype)

    built._field = field
    return built, built.build_relief()


@pytest.mark.parametrize("seed", [3, 7, 11])
def test_an_andean_belt_stands_on_crust_not_on_the_ocean_floor_behind_it(seed):
    tec = classified(seed)
    full, with_margin = relief_without(tec)
    _, without_margin = relief_without(tec, SUBDUCT)
    margin = with_margin - without_margin
    distance, _, overriding = full._field(SUBDUCT)
    over = full.plate_id == overriding
    signed = full.craton_distance
    # Ocean floor of the overriding plate, beyond the volcanic front and far
    # from any continent: a back-arc plateau used to stand here.
    open_floor = over & (distance > 400.0) & (distance < 900.0) & (signed < ANDEAN_CRUST_KM[0] - 180.0)
    assert open_floor.sum() > 100
    assert np.abs(margin[open_floor]).max() < 1.0
    # The cordillera on the continent behind the trench is still built.
    on_crust = over & (distance < 300.0) & (signed > -100.0)
    assert on_crust.sum() > 50
    assert margin[on_crust].mean() > 800.0


@pytest.mark.parametrize("seed", [3, 7, 11])
def test_one_slab_cuts_one_trench_where_andean_and_arc_trenches_overlap(seed):
    tec = classified(seed)
    full_tec, both = relief_without(tec)
    _, only_andean = relief_without(tec, ARC)
    _, only_arc = relief_without(tec, SUBDUCT)
    _, neither = relief_without(tec, SUBDUCT, ARC)
    _, _, sub_over = full_tec._field(SUBDUCT)
    _, _, arc_over = full_tec._field(ARC)
    ocean = full_tec.craton_distance < -160.0
    # The descending side of both: only trenches (and the outer rise) here.
    descending = ocean & (full_tec.plate_id != sub_over) & (full_tec.plate_id != arc_over)
    stacked = (descending & (only_andean - neither < -1000.0)
               & (only_arc - neither < -1000.0))
    assert stacked.sum() > 10
    deeper_single = np.minimum(only_andean, only_arc)
    assert (both[stacked] >= deeper_single[stacked] - 1e-6).all()


@pytest.mark.parametrize("seed", [3, 7, 11])
def test_the_two_rows_of_a_trench_send_the_same_plate_down(seed):
    # Each row of a boundary used to pick its own overriding plate; where
    # facing rows disagreed both plates were cut, and the trench became a
    # broad deep with no landward wall.
    tec = classified(seed)
    grid, pid, other = tec.grid, tec.plate_id, tec.other_plate
    trench = np.isin(tec.btype, (SUBDUCT, ARC))
    assert trench.sum() > 100
    down = np.where(tec.b_overriding == pid, other, pid)
    facing = (grid.neighbors8(pid) == other[None]) & (grid.neighbors8(other) == pid[None])
    facing &= (grid.neighbors8(trench.astype(np.int8)) > 0) & trench[None]
    disagree = facing & (grid.neighbors8(down) != down[None])
    assert facing.sum() > 100
    assert disagree.sum() == 0


def test_no_trench_depth_cuts_no_trench_and_leaves_the_abyss_alone():
    # The soft floor under the deepest soundings was the trench depth
    # itself times 1.12: at 0 it pressed every sea up to about a kilometre.
    def built(trench_depth_m):
        cfg = replace(CONFIG, seed=7, width=WIDTH, height=WIDTH // 2,
                      trench_depth_m=trench_depth_m)
        tec = Tectonics(Grid(WIDTH, WIDTH // 2, cfg.radius_km), cfg,
                        np.random.default_rng(7))
        elevation = tec.run()
        return elevation[~tec.land]

    usual, none = built(CONFIG.trench_depth_m), built(0.0)
    assert usual.min() < -9500.0
    assert none.min() > CONFIG.abyssal_floor_m - 300.0
    assert abs(np.median(none) - np.median(usual)) < 150.0


def test_boundary_relief_keeps_the_stencils_own_reach(monkeypatch):
    # G1: GR3's east-west row spread (epoch 228) is for climate. The
    # boundary distance, intensity and carried fields are smoothed only to
    # hide the jump flood's seams, so the relief must be bit for bit what it
    # is with the row spread switched off; with it, every trench came out
    # shallower (cells cut a kilometre deep 22 -> 9 at seed 3).
    from world.sphere import Grid
    _, spread = relief_without(classified(3))
    monkeypatch.setattr(Grid, "isotropic", lambda self, out, variance: out)
    _, stencil = relief_without(classified(3))
    assert np.array_equal(spread, stencil)
