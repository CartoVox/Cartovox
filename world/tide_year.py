"""The solved tide (world/tide_solver.py) on the weather year's grid.

The weather year's Tides layer shows the range at springs with the main
tide's co-tidal lines and amphidromes over it; its Sea level layer shows
the tide's height at any hour of any day. Both read one complex field per
constituent, resampled once onto the year's grid and held on the year.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

#: Co-tidal lines every this many degrees of the main constituent's phase:
#: twelve a cycle, one an hour for a semidiurnal tide on Earth.
COTIDAL_STEP_DEG = 30.0
COTIDAL_RGB = (236, 242, 250)
COTIDAL_ALPHA = 0.7
AMPHIDROME_RGB = (255, 214, 102)
#: Cells whose amplitude is below this share of the median are inside an
#: amphidrome's calm, where the phase lines all meet and would blot.
CALM_SHARE = 0.05


def available(year) -> bool:
    """Whether a world can have a solved tide: tides on and some sea.
    Cheap; does not solve."""
    from .weather_year import _load_config
    try:
        cfg = _load_config(year.source_world)
    except Exception:
        return False
    return bool(getattr(cfg, "tides_enabled", True)) and bool((~year.land).any())


def state(year, store: bool = True) -> Optional[Dict[str, Any]]:
    """The tide on the year's grid, solved (or read from the cache) on
    first use and held on the year; None where the world has none.
    ``store`` false solves without writing the cache (world_tides)."""
    if year.tides is not None:
        return year.tides or None
    from . import tide_solver as ts
    solution = None
    if available(year):
        solution = ts.world_tides(year.source_world, store=store)
    if solution is None:
        year.tides = {}
        return None
    shape = year.shape
    fields = ts.fields_on(solution, shape)
    spring = ts.spring_range(solution, fields).astype(np.float32)
    main = ts.dominant(solution, 2) or ts.dominant(solution, 1)
    sea = ~year.land
    amplitude = 0.5 * spring
    high = float(np.percentile(amplitude[sea], 99.0)) if sea.any() else 1.0
    year.bounds["sea_level"] = (-max(high, 0.05), max(high, 0.05))
    top = float(np.percentile(spring[sea], 99.0)) if sea.any() else 1.0
    year.bounds["tide"] = (0.0, max(top, 0.1))
    day_hours = float((year.calendar.get("day") or {}).get("hours") or 24.0)
    year.tides = {
        "solution": solution,
        "fields": fields,
        "spring": spring,
        "main": main.name if main else None,
        "day_hours": day_hours,
        "amphidromes": ts.amphidromes(solution, main.name) if main else [],
    }
    return year.tides


def hours_at(year, step: int, steps: int, hour: float) -> float:
    """Hours since the calendar's epoch at ``hour`` of a step's day."""
    from .weather_year import step_date
    tide = state(year)
    day_hours = tide["day_hours"] if tide else 24.0
    day = math.floor(float(step_date(year, step, steps)["day_of_year"]))
    return day * day_hours + float(hour)


def sea_level(year, step: int, steps: int, hour: float) -> np.ndarray:
    """The tide's height (m above mean sea level) over the sea at ``hour``
    of the step's day; NaN on land."""
    from . import tide_solver as ts
    tide = state(year)
    if tide is None:
        return np.full(year.shape, np.nan, dtype=np.float32)
    height = ts.height(tide["solution"], hours_at(year, step, steps, hour), tide["fields"])
    return np.where(year.land, np.nan, height).astype(np.float32)


def spring_range(year) -> Optional[np.ndarray]:
    tide = state(year)
    return None if tide is None else np.where(year.land, 0.0, tide["spring"]).astype(np.float32)


def _phase_on(year, shape: Tuple[int, int]) -> Tuple[np.ndarray, np.ndarray]:
    from . import tide_solver as ts
    tide = state(year)
    solution = tide["solution"]
    c = next(c for c in solution.constituents if c.name == tide["main"])
    z = ts.resample(solution, solution.responses[c.response], shape)
    return np.angle(z), np.abs(z) * c.amplitude


def cotidal_mask(year, shape: Tuple[int, int], sea: np.ndarray) -> np.ndarray:
    """Pixels on a co-tidal line of the main constituent: where its phase
    crosses a multiple of ``COTIDAL_STEP_DEG`` between neighbours."""
    if state(year) is None or not state(year).get("main"):
        return np.zeros(shape, dtype=bool)
    phase, amplitude = _phase_on(year, shape)
    band = np.floor(np.degrees(phase) / COTIDAL_STEP_DEG).astype(np.int32)
    lines = np.zeros(shape, dtype=bool)
    lines[:, :-1] |= band[:, :-1] != band[:, 1:]
    lines[:-1, :] |= band[:-1, :] != band[1:, :]
    calm = amplitude < CALM_SHARE * float(np.median(amplitude[sea])) if sea.any() else amplitude < 0
    return lines & sea & ~calm


def amphidrome_mask(year, shape: Tuple[int, int]) -> np.ndarray:
    """Small rings on the main constituent's amphidromes."""
    tide = state(year)
    out = np.zeros(shape, dtype=bool)
    if tide is None or not tide["amphidromes"]:
        return out
    b = tide["solution"].basin
    h, w = b.shape
    rows = np.arange(shape[0])[:, None]
    cols = np.arange(shape[1])[None, :]
    radius = max(2.5, shape[1] / 220.0)
    for point in tide["amphidromes"]:
        r = (point["row"] + 0.5) * shape[0] / h - 0.5
        c = (point["col"] + 0.5) * shape[1] / w - 0.5
        d = np.hypot(rows - r, cols - c)
        out |= (d <= radius) & (d >= radius - 1.6)
    return out


def ink(year, rgb: np.ndarray, sea: np.ndarray, alpha: bool = False) -> np.ndarray:
    """Lay the co-tidal lines and amphidromes on a painted frame (RGB, or
    RGBA when ``alpha``) of the frame's shape."""
    shape = rgb.shape[:2]
    lines = cotidal_mask(year, shape, sea)
    rings = amphidrome_mask(year, shape)
    colour = np.array(COTIDAL_RGB, dtype=np.float32)
    rgb[lines, :3] = rgb[lines, :3] * (1 - COTIDAL_ALPHA) + colour * COTIDAL_ALPHA
    rgb[rings, :3] = AMPHIDROME_RGB
    if alpha:
        rgb[lines, 3] = np.maximum(rgb[lines, 3], 200.0)
        rgb[rings, 3] = 255.0
    return rgb


def _nearest_sea(sea: np.ndarray, row: int, col: int, wrap: bool, reach: int = 6):
    """The sea cell nearest (row, col) within ``reach`` rings, or None."""
    h, w = sea.shape
    for radius in range(reach + 1):
        best = None
        for dj in range(-radius, radius + 1):
            for di in range(-radius, radius + 1):
                if max(abs(dj), abs(di)) != radius:
                    continue
                j, i = row + dj, col + di
                if not 0 <= j < h:
                    continue
                if wrap:
                    i %= w
                elif not 0 <= i < w:
                    continue
                if sea[j, i] and (best is None or dj * dj + di * di < best[0]):
                    best = (dj * dj + di * di, (j, i))
        if best is not None:
            return best[1]
    return None


#: Samples a day the harbour's tide curve is read at.
DAY_SAMPLES = 288


def day_series(year, fraction_row: float, fraction_col: float, day: float
               ) -> Optional[Dict[str, Any]]:
    """The tide through one whole day of the calendar at the sea nearest a
    point (given as shares of the map's height and width): hours of the
    day and heights (m about mean sea level). None without a solved tide
    or with no sea in reach."""
    from . import tide_solver as ts
    # Journeys and storms promise to write nothing beside the world.
    tide = state(year, store=False)
    if tide is None:
        return None
    solution = tide["solution"]
    basin = solution.basin
    h, w = basin.shape
    row = int(min(h - 1, max(0, fraction_row * h)))
    col = int(fraction_col * w) % w
    found = _nearest_sea(basin.sea & ~basin.open, row, col, basin.wrap_x)
    if found is None:
        return None
    j, i = found
    day_hours = tide["day_hours"]
    hours = np.linspace(0.0, day_hours, DAY_SAMPLES + 1)
    start = math.floor(float(day)) * day_hours
    heights = np.zeros_like(hours)
    for c in solution.constituents:
        value = complex(solution.field(c.name)[j, i])
        heights += np.real(value * np.exp(1j * np.array(
            [ts.argument(c, start + hour) for hour in hours])))
    return {"hours": hours, "heights": heights, "day_hours": day_hours}


def harbour_day(year, fraction_row: float, fraction_col: float, day: float
                ) -> Optional[Dict[str, Any]]:
    """A harbour's tide table for one day: each high and low water with its
    hour and height, and the windows the water stands above mean sea level
    (when a deep-laden ship can cross the bar)."""
    series = day_series(year, fraction_row, fraction_col, day)
    if series is None:
        return None
    hours, heights = series["hours"], series["heights"]
    turns = []
    for k in range(1, len(hours) - 1):
        if heights[k] >= heights[k - 1] and heights[k] > heights[k + 1]:
            turns.append({"kind": "high", "hour": round(float(hours[k]), 2),
                          "height_m": round(float(heights[k]), 2)})
        elif heights[k] <= heights[k - 1] and heights[k] < heights[k + 1]:
            turns.append({"kind": "low", "hour": round(float(hours[k]), 2),
                          "height_m": round(float(heights[k]), 2)})
    windows = []
    above = heights > 0.0
    k = 0
    while k < len(hours):
        if above[k]:
            first = k
            while k + 1 < len(hours) and above[k + 1]:
                k += 1
            windows.append({"from_hour": round(float(hours[first]), 2),
                            "to_hour": round(float(hours[k]), 2)})
        k += 1
    return {
        "high_waters": [t for t in turns if t["kind"] == "high"],
        "low_waters": [t for t in turns if t["kind"] == "low"],
        "above_mean_windows": windows,
        "range_today_m": round(float(heights.max() - heights.min()), 2),
        "day_hours": round(float(series["day_hours"]), 3),
    }


def describe(year) -> Optional[Dict[str, Any]]:
    """The tide's numbers for the layer's note."""
    tide = state(year)
    if tide is None:
        return None
    sea = ~year.land
    spring = tide["spring"][sea]
    return {
        "main": tide["main"],
        "amphidromes": len(tide["amphidromes"]),
        "median_spring_range_m": round(float(np.median(spring)), 2) if spring.size else 0.0,
        "constituents": [c.name for c in tide["solution"].constituents],
    }
