"""Storm surge at a landfall: how far a storm lifts the sea against a coast.

Two parts, both textbook and both from the world's own numbers:

* **Inverse barometer.** The sea stands about a centimetre higher for every
  hectopascal the air pressure falls. The pressure fall is read from the
  storm's wind by the gradient-wind balance Holland (1980) used for
  cyclones, ``dp = rho_air e V^2 / B``, with B = 1.5 (and the planet's own
  air density at the surface).
* **Wind setup.** Wind blowing across a shelf of width ``W`` and mean depth
  ``H`` piles water against the coast until the slope's push balances the
  wind's stress: ``eta = rho_air C_d U^2 W / (rho_water g H)``. Shallow,
  wide shelves surge most; a coast that drops straight into deep water
  hardly at all. ``C_d`` follows Large & Pond (1981) and stops rising at
  hurricane winds (Powell et al. 2003).

The shelf is measured on the saved sea floor round the landfall: the sea
within ``FETCH_KM`` of it, the share of that which is shelf (shallower than
``SHELF_DEPTH_M``) and its mean depth. Wind is taken blowing straight
onshore, so the surge is the worst this storm could raise here, as a
harbour master plans for. Waves, rivers and the storm's forward speed are
not modelled.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional

import numpy as np

WATER_DENSITY = 1025.0
#: Holland's B: how peaked the storm's pressure profile is.
HOLLAND_B = 1.5
SHELF_DEPTH_M = 200.0
MIN_SHELF_DEPTH_M = 5.0
#: How far out the wind works on the sea: a cyclone's band of strongest
#: winds, a frontal storm's broader fetch.
FETCH_KM = {"cyclone": 300.0, "frontal": 600.0}
#: The wind setup a shelf can hold before the linear balance fails and the
#: sea simply floods the land: a few metres more than the largest measured
#: (Bathurst Bay 1899 and Katrina 2005 reached about 8 to 13 m in total).
MAX_SETUP_M = 12.0


def drag_coefficient(wind: float) -> float:
    """Large & Pond (1981), held at the plateau Powell et al. (2003) found
    above hurricane force."""
    wind = max(float(wind), 0.0)
    if wind < 11.0:
        return 1.2e-3
    return min(1e-3 * (0.49 + 0.065 * wind), 2.5e-3)


def pressure_fall_hpa(wind: float, air_density: float) -> float:
    """The central pressure fall a storm with this peak wind holds."""
    return air_density * math.e * float(wind) ** 2 / HOLLAND_B / 100.0


class Shelf:
    """The saved sea floor of a world, read round landfalls."""

    def __init__(self, world_dir: str):
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            self.elevation = np.asarray(data["elevation"], dtype=np.float32)
            self.land = np.asarray(data["land"], dtype=bool)
        from .weather_year import _load_config
        cfg = _load_config(world_dir)
        self.gravity = max(float(getattr(cfg, "gravity", 9.81)), 1e-3)
        self.air_density = _surface_air_density(cfg)
        height, width = self.land.shape
        from .grid_for import grid_for
        grid = grid_for(world_dir, width, height, float(cfg.radius_km))
        self.planar = hasattr(grid, "cell_km") and hasattr(grid, "edge")
        if self.planar:
            self.cell_y_km = float(grid.height_km) / height
            self.cell_x_km = float(grid.width_km) / width
        else:
            self.cell_y_km = math.pi * float(cfg.radius_km) / height
            self.cell_x_km = 2.0 * math.pi * float(cfg.radius_km) / width
        self.wraps = (not self.planar) or bool(getattr(grid, "wraps", False))

    def measure(self, fraction_row: float, fraction_col: float, fetch_km: float
                ) -> Dict[str, float]:
        """Shelf width (km) and mean depth (m) round a point given as a
        share of the map's height and width."""
        height, width = self.land.shape
        row = int(min(height - 1, max(0, fraction_row * height)))
        col = int(fraction_col * width) % width
        lat_scale = 1.0
        if not self.planar:
            lat = math.radians(90.0 - (row + 0.5) * 180.0 / height)
            lat_scale = max(math.cos(lat), 0.05)
        reach_r = max(1, int(math.ceil(fetch_km / self.cell_y_km)))
        reach_c = max(1, int(math.ceil(fetch_km / (self.cell_x_km * lat_scale))))
        reach_c = min(reach_c, width // 2)
        rows = np.arange(max(0, row - reach_r), min(height, row + reach_r + 1))
        offsets = np.arange(-reach_c, reach_c + 1)
        cols = col + offsets
        if self.wraps:
            cols %= width
        else:
            keep = (cols >= 0) & (cols < width)
            cols, offsets = cols[keep], offsets[keep]
        dy = (rows[:, None] - row) * self.cell_y_km
        dx = offsets[None, :] * self.cell_x_km * lat_scale
        inside = np.hypot(dx, dy) <= fetch_km
        sea = ~self.land[np.ix_(rows, cols)] & inside
        depth = np.maximum(-self.elevation[np.ix_(rows, cols)], 0.0)
        shelf = sea & (depth <= SHELF_DEPTH_M)
        if not sea.any():
            return {"shelf_km": 0.0, "depth_m": SHELF_DEPTH_M}
        share = float(shelf.sum()) / float(sea.sum())
        mean_depth = float(depth[shelf].mean()) if shelf.any() else float(depth[sea].mean())
        return {"shelf_km": round(share * fetch_km, 1),
                "depth_m": round(max(mean_depth, MIN_SHELF_DEPTH_M), 1)}


def _surface_air_density(cfg) -> float:
    """Air at the world's surface pressure, 288 K, of Earth's mean
    molecular weight (the climate model's own air)."""
    pressure = float(getattr(cfg, "surface_pressure_bar", 1.0) or 1.0) * 1e5
    return pressure * 0.02897 / (8.314 * 288.0)


def surge(shelf: Shelf, fraction_row: float, fraction_col: float, wind: float,
          kind: str) -> Dict[str, Any]:
    """The surge a storm of peak ``wind`` (m/s) raises at a coast."""
    fetch = FETCH_KM.get(kind, FETCH_KM["frontal"])
    measured = shelf.measure(fraction_row, fraction_col, fetch)
    fall = pressure_fall_hpa(wind, shelf.air_density)
    barometric = fall * 100.0 / (WATER_DENSITY * shelf.gravity)
    stress = shelf.air_density * drag_coefficient(wind) * float(wind) ** 2
    setup = stress * measured["shelf_km"] * 1000.0 / (
        WATER_DENSITY * shelf.gravity * measured["depth_m"])
    setup = min(setup, MAX_SETUP_M)
    return {
        "surge_m": round(barometric + setup, 2),
        "setup_m": round(setup, 2),
        "barometric_m": round(barometric, 2),
        "pressure_fall_hpa": round(fall, 1),
        "shelf_km": measured["shelf_km"],
        "shelf_depth_m": measured["depth_m"],
    }


def high_water(year, fraction_row: float, fraction_col: float, day: float
               ) -> Optional[Dict[str, float]]:
    """The highest and lowest tide (m about mean sea level) on a day at the
    sea nearest a point, from the solved tide; None without one."""
    from .tide_year import day_series
    series = day_series(year, fraction_row, fraction_col, day)
    if series is None:
        return None
    heights = series["heights"]
    return {"high_m": round(float(heights.max()), 2), "low_m": round(float(heights.min()), 2)}


def add_surges(world_dir: str, year, events) -> None:
    """Give every landfall in ``events`` its surge, and, where the world has
    a tide, the day's high water and the storm tide the two make together."""
    shelf = None
    for event in events:
        for landfall in event.get("landfalls", ()):
            if shelf is None:
                shelf = Shelf(world_dir)
            fraction_row = (90.0 - float(landfall["lat"])) / 180.0
            fraction_col = ((float(landfall["lon"]) + 180.0) % 360.0) / 360.0
            landfall.update(surge(shelf, fraction_row, fraction_col,
                                  float(landfall["wind"]), event.get("kind", "frontal")))
            tide = high_water(year, fraction_row, fraction_col, float(landfall["day"]))
            if tide is not None:
                landfall["high_water_m"] = tide["high_m"]
                landfall["storm_tide_m"] = round(landfall["surge_m"] + tide["high_m"], 2)
