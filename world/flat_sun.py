"""A flat world's sunlight (docs/design/flat-worlds.md, section 3.1).

A flat world has no latitude, so its sunlight is not a function of one: it
is a field the author's sun makes. A sun here is a point of light riding at
``flat_sun_height_km`` over the plane. On flat ground its flux falls off as
the inverse square of the slant distance times the sine of its height
angle, ``S * (H / d)^3``. Its light reaches only so far (``flat_sun_reach``,
a share of the sheet's half-diagonal): past that the ground is in night, so
a flat world's day and night come from where its sun is, not from a
spinning planet.

The sun models (``flat_sun``):

* ``circling``: the sun circles the world's middle once a day. Its path's
  radius swings over the year by ``flat_season_swing``: in the months round
  midyear it rides near the middle, round the turn of the year out toward
  the edges. Seasons, day and night, a warm ring under its mean path.
* ``fixed``: the sun stands still over the middle: permanent day beneath it,
  a twilight band where its reach ends, permanent night beyond, no seasons.
* ``twin``: two suns circling half a day apart, the second
  :data:`TWIN_SECOND` as bright and its path swinging against the first's
  (out toward the edges while the first rides in): shorter nights, a
  gentler swing.

The light is scaled so the world's mean over the year is the planet's
``stellar_irradiance_wm2 / 4`` (342 W/m2 for Earth's 1361), so the
brightness setting means on a flat world what it means on a globe.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

SUNS = ("circling", "fixed", "twin")
MONTHS = 12
#: Places on its path a circling sun is read at through one day.
DAY_STEPS = 36
#: A circling sun's mean path radius, as a share of the sheet's half-diagonal.
PATH_SHARE = 0.5
#: The second of twin suns, as bright as the first by this share.
TWIN_SECOND = 0.6
#: The twilight band at the edge of a sun's reach, as a share of the reach.
TWILIGHT_SHARE = 0.08


@dataclass
class FlatSunlight:
    """Daily-mean sunlight on the ground, W/m2, month by month."""

    monthly: np.ndarray        # (12, h, w)
    daylight: np.ndarray       # (12, h, w): share of the day some sun is up
    model: str
    path_km: tuple             # each month's path radius, the first sun's (0 for a fixed sun)

    @property
    def annual(self) -> np.ndarray:
        return self.monthly.mean(axis=0)

    @property
    def swing(self) -> np.ndarray:
        """The difference between the brightest and darkest month."""
        return self.monthly.max(axis=0) - self.monthly.min(axis=0)


def clean_sun(value) -> str:
    value = str(value or "circling")
    return value if value in SUNS else "circling"


def _lit(reach_km: float, r_km: np.ndarray) -> np.ndarray:
    """How much of a sun's light reaches ground ``r_km`` from beneath it:
    all of it inside its reach, none past it, a smooth twilight between."""
    band = TWILIGHT_SHARE * reach_km
    t = np.clip((reach_km + band - r_km) / (2.0 * band), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _flux(grid, sun_x: float, sun_y: float, height_km: float, reach_km: float):
    """One sun's flux on the ground (before scaling) and its light share."""
    east, north = grid.offsets_km(sun_x, sun_y)
    r2 = east * east + north * north
    lit = _lit(reach_km, np.sqrt(r2))
    flux = (height_km / np.sqrt(r2 + height_km * height_km)) ** 3 * lit
    return flux, lit


def sunlight(grid, cfg, *, ring_system_lighting=None) -> FlatSunlight:
    """The flat world's sunlight for its sun model, month by month."""
    if grid.edge == "ring":
        from . import ringworld
        if ring_system_lighting and ring_system_lighting.get("planet_ring"):
            from .planet_ring import Light
            return Light(ring_system_lighting["planet_ring"]).ring_sunlight(grid, cfg)
        if ring_system_lighting:
            return ringworld.sunlight(
                grid, cfg,
                eclipse=ring_system_lighting.get("eclipse"),
                orbital_season=ring_system_lighting.get("orbital_season"),
            )
        return ringworld.sunlight(grid, cfg)
    if grid.edge == "torus":
        from . import torus_world
        return torus_world.sunlight(grid, cfg)
    model = clean_sun(getattr(cfg, "flat_sun", "circling"))
    height_km = max(1.0, float(getattr(cfg, "flat_sun_height_km", 3000.0)))
    half_diagonal = 0.5 * math.hypot(grid.width_km, grid.height_km)
    reach_km = max(1.0, float(getattr(cfg, "flat_sun_reach", 1.2)) * half_diagonal)
    swing = float(np.clip(float(getattr(cfg, "flat_season_swing", 0.35)), 0.0, 0.9))
    shape = (grid.h, grid.w)
    monthly = np.zeros((MONTHS,) + shape)
    daylight = np.zeros((MONTHS,) + shape)
    paths = []
    if model == "fixed":
        flux, lit = _flux(grid, 0.0, 0.0, height_km, reach_km)
        monthly[:] = flux
        daylight[:] = lit >= 0.5
        paths = [0.0] * MONTHS
    else:
        # Each sun: its place on the path half a day apart, its brightness,
        # and which way its path swings over the year.
        suns = [(0.0, 1.0, 1.0)]
        if model == "twin":
            suns.append((math.pi, TWIN_SECOND, -1.0))
        mean_radius = PATH_SHARE * half_diagonal
        for month in range(MONTHS):
            phase = 2.0 * math.pi * (month + 0.5) / MONTHS
            # Round the turn of the year the path rides out toward the
            # edges; round midyear it rides in toward the middle.
            radius = mean_radius * (1.0 + swing * math.cos(phase))
            paths.append(radius)
            up = np.zeros(shape)
            total = np.zeros(shape)
            for step in range(DAY_STEPS):
                angle = 2.0 * math.pi * step / DAY_STEPS
                any_up = np.zeros(shape, dtype=bool)
                for offset, brightness, sense in suns:
                    path = mean_radius * (1.0 + sense * swing * math.cos(phase))
                    flux, lit = _flux(grid, path * math.cos(angle + offset),
                                      path * math.sin(angle + offset), height_km, reach_km)
                    total += brightness * flux
                    any_up |= lit >= 0.5
                up += any_up
            monthly[month] = total / DAY_STEPS
            daylight[month] = up / DAY_STEPS
    inside = grid.inside
    mean = float(monthly.mean(axis=0)[inside].mean())
    target = float(getattr(cfg, "stellar_irradiance_wm2", 1361.0)) / 4.0
    if mean > 0.0:
        monthly *= target / mean
    return FlatSunlight(monthly=monthly, daylight=daylight, model=model,
                        path_km=tuple(round(float(r), 1) for r in paths))
