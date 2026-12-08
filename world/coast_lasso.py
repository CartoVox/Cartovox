"""Deterministic shoreline relief within a filled sculpt stroke."""
from __future__ import annotations

import numpy as np


TOOL = "coast_lasso"
CONTROLS = {
    "roughness_km": (250.0, 1500.0, "coast roughness"),
    "bays_km": (500.0, 1500.0, "bay width"),
    "islands_km": (250.0, 1500.0, "island size"),
    "shelf_depth_m": (120.0, 1000.0, "shelf depth"),
}


def heights(params, base, weight, xyz, planet_radius_km):
    """Redraw the low coastal relief and taper inward from the loop.

    The contours depend only on elevation and position on the sphere, so
    one tile can draw them without knowing the extent of its neighbours.
    The original shore controls where coastline detail can be added. Shelf
    depth is applied last and preserves the sign of the new shore.
    """
    from .sculpt_stroke import PortableNoise

    roughness = params["roughness_km"]
    bays = params["bays_km"]
    islands = params["islands_km"]
    shelf = params["shelf_depth_m"]
    noise = PortableNoise(params["seed"])
    offset = (params["seed"] % 997) * 0.013

    def texture(length, phase):
        frequency = planet_radius_km / length
        return noise.fbm(xyz[:, 0], xyz[:, 1], xyz[:, 2],
                         octaves=2, freq=frequency, offset=offset + phase)

    def fade(value):
        t = np.clip(value, 0.0, 1.0)
        return t * t * (3.0 - 2.0 * t)

    coast = fade(1.0 - np.abs(base) / 650.0)
    out = base.copy()
    if roughness > 0.0:
        amplitude = min(420.0, roughness * 18.0)
        out += weight * coast * amplitude * texture(roughness, 0.0)
    if bays > 0.0:
        # Broad, one-sided cuts rather than another layer of roughness.
        inlets = fade((texture(bays, 37.0) + 0.15) / 0.55)
        out -= weight * coast * min(950.0, bays * 50.0) * inlets
    if islands > 0.0:
        # Leave a water gap at the original shore. Round noise peaks in
        # shallow water become distinct banks and, where high enough, islets.
        offshore = fade((-base - 25.0) / 95.0) * fade((base + 700.0) / 480.0)
        banks = fade((texture(islands, 79.0) - 0.06) / 0.36)
        out += weight * offshore * min(1050.0, islands * 100.0) * banks
    if shelf > 0.0:
        depth = -out
        share = fade(depth / 60.0) * fade((1000.0 - depth) / 580.0)
        out += weight * share * (-shelf - out)
    return out
