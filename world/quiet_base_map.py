"""A quiet base map for sheets that draw their own story over the world.

The trade flows (world/trade_flows.py) and the travel reach
(world/travel_reach.py) each lay coloured lines or bands over the whole
world as a picture to keep. Both want the same ground beneath: parchment
land shaded by its height and a pale sea, quiet enough that what is drawn
over it reads first.
"""
from __future__ import annotations

import os
from typing import Optional

import numpy as np


def quiet_base(world_dir: str) -> Optional[np.ndarray]:
    """The world's equirectangular RGB base (rows north to south, floats in
    0..1), or None when the saved world has no elevation and land."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path) as archive:
        if "elevation" not in archive.files or "land" not in archive.files:
            return None
        elevation = np.asarray(archive["elevation"], dtype=float)
        land = np.asarray(archive["land"]).astype(bool)
    north, east = np.gradient(elevation)
    slope = east - north
    shade = np.clip(1.0 + 0.18 * slope / (np.percentile(np.abs(slope[land]), 99) + 1e-9 if land.any() else 1.0),
                    0.8, 1.15)
    height = np.clip(elevation / 4000.0, 0.0, 1.0)
    rgb = np.empty(elevation.shape + (3,))
    sea = np.array([0.80, 0.87, 0.90])
    low, high = np.array([0.93, 0.89, 0.78]), np.array([0.78, 0.70, 0.58])
    rgb[:] = sea
    tone = low + (high - low) * height[..., None]
    rgb[land] = np.clip(tone[land] * shade[land][:, None], 0.0, 1.0)
    return rgb
