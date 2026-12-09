"""Irregular volcanic edifices: seamounts, shields and their eroded flanks.

A Gaussian bump is radially symmetric by construction, and at map scale that
reads as a smooth cone with a summit like a nipple. Real seamounts are not:
they erupt along two or three rift zones, their flanks carry bars and gullies,
the older ones are worn and tilted, and large shields end in a summit caldera
rather than a point. :func:`edifice` builds that shape as a fraction of the
requested height, on the grid's own latitude and longitude.

Shapes are drawn from a caller-owned generator, so adding an edifice never
renumbers the world's other random draws.
"""
from __future__ import annotations

import numpy as np

#: An edifice at or above this height grows a summit caldera.
CALDERA_HEIGHT_M = 1800.0


def edifice(lat2d: np.ndarray, lon2d: np.ndarray, *,
            centre_lat: float, centre_lon: float, radius_km: float,
            planet_radius_km: float, height_m: float,
            rng: np.random.Generator) -> np.ndarray:
    """The edifice's relative profile (0..1) on a grid of radians.

    ``centre_lat`` and ``centre_lon`` are radians, matching ``Grid.lat2d``
    and ``Grid.lon2d``. ``height_m`` only decides whether the summit is a
    crater or a caldera; the caller scales the profile to its own height.
    """
    lat0 = float(centre_lat)
    lon0 = float(centre_lon)
    dy = (np.asarray(lat2d, dtype=np.float64) - lat0) * planet_radius_km
    dlon = (np.asarray(lon2d, dtype=np.float64) - lon0 + np.pi) % (2.0 * np.pi) - np.pi
    # The local east scale shrinks toward the poles; keep it finite there.
    dx = dlon * planet_radius_km * max(abs(np.cos(lat0)), 0.15)
    distance = np.hypot(dx, dy)
    theta = np.arctan2(dx, dy)
    radius = max(float(radius_km), 1.0)

    # Two or three rift zones reach farther than the flanks between them.
    arms = int(rng.integers(2, 4))
    phase = float(rng.uniform(0.0, 2.0 * np.pi))
    arm = np.maximum(0.0, np.cos(arms * (theta - phase)))
    reach = radius * (0.80 + 0.52 * arm ** 2)
    base = np.exp(-((distance / reach) ** 1.55))

    # Coherent flank relief: broad spurs, gullies and a small radial grain.
    rough = (1.0
             + 0.13 * np.sin(3.0 * theta + float(rng.uniform(0.0, 2.0 * np.pi)))
             + 0.09 * np.cos(5.0 * theta + float(rng.uniform(0.0, 2.0 * np.pi)))
             + 0.05 * np.sin(7.0 * theta + float(rng.uniform(0.0, 2.0 * np.pi))))
    gullies = 1.0 - 0.16 * arm * np.clip(distance / (0.75 * radius), 0.0, 1.0)
    profile = base * rough * gullies

    # The arms are low ridges running out from the flanks, not a smooth cone.
    ridge = 0.30 * arm ** 4 * np.exp(-((distance / (1.35 * radius)) ** 2))
    profile = profile + ridge

    # Erosion beheads the youngest summit; a big shield collapses a caldera.
    crater = np.exp(-((distance / (0.13 * radius)) ** 2))
    depth = 0.55 if float(height_m) >= CALDERA_HEIGHT_M else 0.30
    profile = profile * (1.0 - depth * crater)
    # A caldera keeps a rim: lift the ring just outside the collapse.
    if float(height_m) >= CALDERA_HEIGHT_M:
        rim = np.exp(-(((distance - 0.22 * radius) / (0.07 * radius)) ** 2))
        profile = profile + 0.10 * rim

    peak = float(profile.max())
    return profile / peak if peak > 0.0 else profile
