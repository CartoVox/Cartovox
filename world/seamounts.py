"""Irregular volcanic edifices: shields, seamounts and their rift zones.

A Gaussian bump is radially symmetric by construction, and at map scale that
reads as a smooth cone with a summit like a nipple. A real shield volcano or
seamount is a broad, slightly elongated shield, cut by two or three low rift
zones at irregular angles, with worn flanks and -- on the largest shields --
a shallow summit caldera inside a low rim.

:func:`edifice` builds that shape as a fraction of the requested height, on
the grid's own latitude and longitude. The shapes are drawn from a
caller-owned generator, so adding an edifice never renumbers the world's
other random draws. Nothing is aligned to the map's axes: the shield and its
caldera have their own random azimuth, and the rift zones sit at their own
unequal angles.
"""
from __future__ import annotations

import numpy as np

#: A shield at or above this height grows a summit caldera; smaller ones do
#: not get a pit at all.
CALDERA_HEIGHT_M = 2200.0

#: How many radii from its centre an edifice is worked out. The most drawn
#: out shield is exp(-41) of its height there, far less than a height's last
#: digit, and a hundred-kilometre volcano is a few cells of a planet: over
#: the whole grid the chains took three quarters of the tectonics.
REACH_RADII = 12.0


def edifice(lat2d: np.ndarray, lon2d: np.ndarray, *,
            centre_lat: float, centre_lon: float, radius_km: float,
            planet_radius_km: float, height_m: float,
            rng: np.random.Generator) -> np.ndarray:
    """The edifice's relative profile (0..1) on a grid of radians.

    ``centre_lat`` and ``centre_lon`` are radians, matching ``Grid.lat2d``
    and ``Grid.lon2d``. ``height_m`` decides whether the shield is large
    enough for a summit caldera; the caller scales the profile to its height.
    """
    lat0 = float(centre_lat)
    lon0 = float(centre_lon)
    radius = max(float(radius_km), 1.0)
    reach = REACH_RADII * radius
    lat2d, lon2d = np.broadcast_arrays(np.asarray(lat2d, dtype=np.float64),
                                       np.asarray(lon2d, dtype=np.float64))
    whole = np.zeros(lat2d.shape)
    near = np.flatnonzero(np.abs(lat2d - lat0) * planet_radius_km <= reach)
    dlon = (lon2d.ravel()[near] - lon0 + np.pi) % (2.0 * np.pi) - np.pi
    # The local east scale shrinks toward the poles; keep it finite there.
    dx = dlon * planet_radius_km * max(abs(np.cos(lat0)), 0.15)
    close = np.abs(dx) <= reach
    near, dx = near[close], dx[close]
    if not near.size:
        return whole
    dy = (lat2d.ravel()[near] - lat0) * planet_radius_km

    # A broad shield, slightly elongated, at its own random azimuth.
    aspect = float(rng.uniform(1.1, 1.6))
    azimuth = float(rng.uniform(0.0, np.pi))
    ca, sa = np.cos(azimuth), np.sin(azimuth)
    u = dx * ca + dy * sa
    v = -dx * sa + dy * ca
    q = np.hypot(u / (aspect * radius), v / radius)
    profile = np.exp(-(q ** 1.85))

    distance_share = np.hypot(dx, dy) / radius
    flank = np.clip((distance_share - 0.3) / 0.25, 0.0, 1.0)
    flank = flank * flank * (3.0 - 2.0 * flank)
    # Two or three low rift zones, at irregular angles and unequal lengths.
    # They begin out on the flank rather than at the summit, so they lengthen
    # the shield without drawing a star of ridges through the caldera.
    count = int(rng.integers(2, 4))
    base = float(rng.uniform(0.0, 2.0 * np.pi))
    for index in range(count):
        angle = base + index * (2.0 * np.pi / count) + float(rng.uniform(-0.52, 0.52))
        pa, pb = np.cos(angle), np.sin(angle)
        along = dx * pa + dy * pb
        across = -dx * pb + dy * pa
        length = radius * float(rng.uniform(0.7, 1.2))
        width = radius * float(rng.uniform(0.18, 0.26))
        amplitude = float(rng.uniform(0.04, 0.08))
        centre = length * float(rng.uniform(0.55, 0.8))
        ridge = (amplitude * np.exp(-((across / width) ** 2))
                 * np.exp(-(((along - centre) / (0.34 * length)) ** 2))
                 * flank)
        profile = profile + ridge

    # Worn flanks: low harmonics and a few shallow radial gullies, all with
    # their own phase so no pair mirrors across an axis. They stay out of the
    # summit and caldera, where any angular texture reads as a star.
    rough = (1.0 + flank * (
        0.025 * np.sin(3.0 * np.arctan2(dy, dx) + float(rng.uniform(0.0, 2 * np.pi)))
        + 0.020 * np.cos(5.0 * np.arctan2(dy, dx) + float(rng.uniform(0.0, 2 * np.pi)))))
    profile = profile * rough

    # A big shield's caldera: a smooth, shallow pit inside a low rim, with no
    # angular structure. Smaller edifices keep their unbroken summit.
    if float(height_m) >= CALDERA_HEIGHT_M:
        pit_aspect = float(rng.uniform(1.0, 1.25))
        pit_azimuth = float(rng.uniform(0.0, np.pi))
        pc, ps = np.cos(pit_azimuth), np.sin(pit_azimuth)
        pu = dx * pc + dy * ps
        pv = -dx * ps + dy * pc
        pit_distance = np.hypot(pu / (0.22 * radius * pit_aspect),
                                pv / (0.22 * radius))
        pit = np.exp(-(pit_distance ** 2))
        rim = np.exp(-(((pit_distance - 1.35) / 0.32) ** 2))
        profile = profile * (1.0 - 0.14 * pit) + 0.035 * rim

    peak = float(profile.max())
    whole.reshape(-1)[near] = profile / peak if peak > 0.0 else profile
    return whole
