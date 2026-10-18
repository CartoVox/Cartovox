"""Pull-apart basins: where a continental transform opens, the ground drops.

The Dead Sea and Death Valley sit in the gap where a strike-slip fault steps
over and the block between its strands sinks. That is the one continental
hollow that falls below the sea's level far from any sea, and nothing in the
relief made it: a transform carried only symmetric ridging. What is pinned
(world/tectonics.py, Tectonics relief): the drop lies on continental
transforms that open, inland, as closed hollows below the datum, and only
there.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world.brief import compile_brief, starter_brief
from world.sea_basins import water_components
from world.sphere import Grid
from world import tectonics
from world.tectonics import TRANSFORM, Tectonics


SEED = 33


def _tectonics(monkeypatch=None, opening=True):
    cfg, _brief, _messages = compile_brief(starter_brief(), seed=SEED)
    cfg = dataclasses.replace(cfg, width=720, height=360)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(SEED))
    if not opening:
        classify = tec.classify_boundaries

        def closed():
            classify()
            tec.b_opening = np.zeros_like(tec.b_opening)
        monkeypatch.setattr(tec, "classify_boundaries", closed)
    elevation = tec.run()
    return grid, tec, elevation


@pytest.fixture(scope="module")
def world():
    return _tectonics()


def test_the_ground_drops_only_beside_continental_transforms_that_open(world):
    grid, tec, _elevation = world
    drop = tec.pull_apart
    assert drop.max() <= 0.0
    assert drop.min() < -600.0
    basin = drop < -200.0
    # Inland on continental crust, within a basin's width of a transform.
    assert tec.continental_mask[basin].all()
    assert tec.land[basin].all()
    near = tectonics.jump_flood_distance(grid, tec.btype == TRANSFORM)[0]
    assert float(near[basin].max()) < 3.0 * tectonics.PULL_APART_HALF_WIDTH_KM
    opening = tec.b_opening
    assert (opening[(tec.btype == TRANSFORM) & ~tec.continental_mask] == 0.0).all()


def test_a_pull_apart_is_a_closed_hollow_below_the_datum(world):
    grid, tec, elevation = world
    hollow = tec.land & (elevation < 0.0)
    labels, _areas = water_components(grid, hollow)
    sunk = {int(label) for label in labels[(tec.pull_apart < -300.0) & hollow]}
    assert sunk, "some stepover should sink below the sea's level"


def test_a_transform_that_does_not_open_drops_nothing(monkeypatch):
    _grid, tec, _elevation = _tectonics(monkeypatch, opening=False)
    assert not tec.pull_apart.any()
