"""A seed's interior basins sit in one place on every grid.

The centres used to be drawn from the grid's own list of interior cells, so
the card (240 x 120), the Sketch, the Quick and the Full build of one seed
each flooded a different gulf, and a continent the card drew whole came out
in two. They are points on the sphere now, kept where the interior is deep.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from world.sphere import Grid
from world.tectonics import Tectonics

CAP_CENTRE = (np.radians(30.0), np.radians(40.0))
CAP_RADIUS = np.radians(25.0)


def _unit(lat, lon):
    return np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                     np.sin(lat)])


def _interior_at(xyz):
    """A continental interior: deepest at the cap's middle, none at its rim."""
    angle = np.arccos(np.clip(xyz @ _unit(*CAP_CENTRE), -1.0, 1.0))
    return np.clip(1.0 - angle / CAP_RADIUS, 0.0, 1.0)


def _centres(width, seed, count=4):
    grid = Grid(width, width // 2, 6371.0)
    host = SimpleNamespace(grid=grid, cfg=SimpleNamespace(seed=seed))
    return Tectonics._basin_centres(host, _interior_at(grid.xyz), count)


@pytest.mark.parametrize("seed", [1, 7, 60613, 1808296636])
def test_basin_centres_are_the_same_on_every_grid(seed):
    card = _centres(240, seed)
    assert len(card) == 4
    for width in (360, 720, 1440):
        assert _centres(width, seed) == card


@pytest.mark.parametrize("seed", [1, 7, 60613])
def test_basins_sit_in_the_deep_interior_and_apart(seed):
    centres = _centres(720, seed, count=6)
    points = np.array([_unit(lat, lon) for lat, lon in centres])
    # Read between cell centres, so the point itself is inside, not its cell.
    assert (_interior_at(points) > 0.29).all()
    # Each basin from a stream of its own: no two share a centre.
    assert len({(round(lat, 9), round(lon, 9)) for lat, lon in centres}) == 6


def test_a_basin_only_where_there_is_interior_to_hold_it():
    grid = Grid(240, 120, 6371.0)
    host = SimpleNamespace(grid=grid, cfg=SimpleNamespace(seed=5))
    assert Tectonics._basin_centres(host, np.zeros((120, 240)), 3) == []
