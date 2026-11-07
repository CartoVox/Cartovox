"""Air come down a range's lee rains less (``LEE_DESCENT_RAIN_STEEPNESS``).

Packet docs/scientific-evidence/rain-shadows-2026-11-07. The share of a
front's lift that still rains is read from the descent the carrier's air has
made since the high ground it crossed: none upwind of a range or over flat
ground, most behind a high crest, recovering downstream over the distance the
wind covers in ``LEE_DESCENT_RECOVERY_HOURS``.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid

RANGE_COLUMNS = slice(60, 63)


def _climate(crest_m):
    """A wide continent at every latitude with a north-south range across it."""
    grid = Grid(256, 128, CONFIG.radius_km)
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 30) & (xx < 140)
    elevation = np.where(land, 200.0, -3000.0)
    if crest_m:
        elevation[:, RANGE_COLUMNS] = crest_m
    cfg = replace(CONFIG, width=grid.w, height=grid.h)
    return grid, Climate(grid, cfg, elevation, land)


def _keep(crest_m, westerly_ms=14.0):
    grid, climate = _climate(crest_m)
    u = np.full(grid.lat2d.shape, westerly_ms)
    v = np.zeros_like(u)
    envelope = climate._blocking_barrier()["envelope"]
    keep = climate._lee_descent_keep(u, v, envelope)
    row = int(np.argmin(np.abs(grid.lat2d_deg[:, 0] - 45.0)))
    return grid, keep, row


def test_flat_ground_keeps_every_lift():
    grid, keep, _ = _keep(0.0)
    # Near the poles a 1,500 km read along a parallel reaches the coasts.
    mid = np.abs(grid.lat2d_deg[:, 0]) < 60.0
    assert np.allclose(keep[mid, 34:134], 1.0)
    # Off the far coast the air has come down only the plain's 200 m.
    assert keep.min() > 0.85


def test_a_high_range_dries_its_lee_and_not_its_windward_side():
    _, keep, row = _keep(2500.0)
    windward = keep[row, 40:60]
    lee_foot = keep[row, 63:67]
    far_lee = keep[row, 70:74]
    assert windward.min() > 0.99
    assert lee_foot.max() < 0.3
    # The air mixes back toward its surroundings downstream.
    assert lee_foot.max() < far_lee.min() < 1.0


def test_a_low_hill_barely_matters():
    _, keep, row = _keep(500.0)
    assert keep[row, 63:67].min() > 0.75


def test_a_faster_wind_carries_the_shadow_further():
    _, slow, row = _keep(2500.0, westerly_ms=6.0)
    _, fast, _ = _keep(2500.0, westerly_ms=18.0)
    assert fast[row, 68:74].mean() < slow[row, 68:74].mean()
    # Far beyond the range both have recovered.
    assert np.allclose(fast[row, 80:120], 1.0)


@pytest.mark.parametrize("crest_m", (1500.0, 3000.0))
def test_the_shadow_deepens_with_the_crest(crest_m):
    _, low, row = _keep(crest_m / 2.0)
    _, high, _ = _keep(crest_m)
    assert high[row, 63:75].mean() < low[row, 63:75].mean()
