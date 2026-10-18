"""Sea floor the coast closed off fills with sediment (tectonics.fill_relict_pockets).

An enclosed pocket smaller than an inland sea is land holding a lake
(world/sea_basins.py), but its bed was still the ocean's, kilometres deep, so
a desert evaporated it to dry ground three kilometres below the sea -- deeper
than any dry land on Earth (the Dead Sea shore, -430 m). What is pinned: the
bed of such a pocket is raised to a floor between -430 and -450 m keeping its
order, and nothing else moves: not the sea, not continental hollows (rifts,
pull-apart basins), not shallow pockets, not the cells kept.
"""

from __future__ import annotations

import numpy as np

from world import tectonics
from world.sea_basins import land_mask
from world.sphere import Grid


def _world():
    grid = Grid(720, 360, 6100.0)
    rows, cols = np.mgrid[:360, :720]
    elevation = np.full((360, 720), -4000.0)
    continent = (rows >= 140) & (rows < 220) & (cols >= 200) & (cols < 500)
    elevation[continent] = 300.0
    continental = continent.copy()
    # A pocket of sea floor the coast closed off: oceanic crust, enclosed.
    pocket = (rows >= 160) & (rows < 164) & (cols >= 250) & (cols < 255)
    elevation[pocket] = -2500.0 - 100.0 * (cols[pocket] - 250) - 7.0 * (rows[pocket] - 160)
    continental[pocket] = False
    # A shallow one, above the fill line.
    shallow = (rows >= 200) & (rows < 203) & (cols >= 250) & (cols < 253)
    elevation[shallow] = -200.0
    continental[shallow] = False
    # A deep continental hollow (a rift or pull-apart basin).
    rift = (rows >= 180) & (rows < 183) & (cols >= 400) & (cols < 408)
    elevation[rift] = -900.0
    land = land_mask(grid, elevation)
    assert land[pocket].all() and land[rift].all() and land[shallow].all()
    return grid, elevation, land, continental, pocket, shallow, rift


def test_a_closed_off_pocket_of_sea_floor_is_raised_to_a_sediment_floor():
    grid, elevation, land, continental, pocket, _shallow, _rift = _world()
    out, filled = tectonics.fill_relict_pockets(grid, elevation, land, continental)
    assert np.array_equal(filled, pocket)
    assert out[pocket].min() >= tectonics.POCKET_FLOOR_M - 1e-6
    assert out[pocket].max() <= tectonics.POCKET_FILL_FROM_M + 1e-6
    # The old bed's order survives: its deepest point is still the floor's.
    assert np.argmin(np.where(pocket, out, np.inf)) == np.argmin(np.where(pocket, elevation, np.inf))
    assert np.array_equal(np.argsort(out[pocket]), np.argsort(elevation[pocket]))


def test_nothing_but_the_pocket_moves():
    grid, elevation, land, continental, pocket, shallow, rift = _world()
    out, _filled = tectonics.fill_relict_pockets(grid, elevation, land, continental)
    assert np.array_equal(out[~pocket], elevation[~pocket])
    assert np.array_equal(out[rift], elevation[rift]) and np.array_equal(out[shallow], elevation[shallow])
    # The land mask is the same: a pocket stays land holding a lake.
    assert np.array_equal(land_mask(grid, out), land)


def test_kept_cells_and_a_world_without_pockets_are_untouched():
    grid, elevation, land, continental, pocket, _shallow, _rift = _world()
    out, filled = tectonics.fill_relict_pockets(grid, elevation, land, continental, keep=pocket)
    assert not filled.any() and out is elevation
    plain = np.where(pocket, 300.0, elevation)
    out, filled = tectonics.fill_relict_pockets(grid, plain, land_mask(grid, plain), continental | pocket)
    assert not filled.any() and out is plain
