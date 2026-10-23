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
