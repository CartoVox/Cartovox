"""Seasonal temperatures at a place's own height.

The archive keeps each season's temperature at half resolution, the mean of
each 2x2 box of cells (climate.seasonal_frames). A box that holds a valley
town and a mountain is the temperature of their average height, so a season
read from it could sit degrees outside the town's own coldest and warmest
months. Each reading here is moved by the world's lapse rate from the box's
mean height to the place's own.

The climate lapses temperature on each cell's height and then smooths the
field (two passes at weight 0.4, as it smooths its monthly extremes), so the
height that matters is the same smoothed height, not the raw cell's.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

import numpy as np

#: The smoothing the climate applies to every temperature field it saves
#: (climate.Climate: seasons and the twelve phases behind coldest/warmest).
SMOOTH_PASSES, SMOOTH_WEIGHT = 2, 0.4


def _smoothed_heights(elevation: np.ndarray, radius_km: float) -> np.ndarray:
    from .sphere import Grid
    height, width = elevation.shape
    ground = np.maximum(np.asarray(elevation, dtype=np.float64), 0.0)
    return Grid(width, height, radius_km).smooth(ground, passes=SMOOTH_PASSES, weight=SMOOTH_WEIGHT)


def _array(data: Any, name: str) -> np.ndarray:
    """A whole saved field, from an open archive or a tiled cell reader."""
    saved = getattr(data, "saved", None)
    return np.asarray(saved[name] if saved is not None else data[name])


def _frame(data: Any, season: str) -> Optional[np.ndarray]:
    name = f"season_{season}_temperature"
    files = set(getattr(data, "files", data))
    if name not in files or "elevation" not in files:
        return None
    frame = _array(data, name).astype(np.float32)
    return frame if frame.ndim == 2 else None


def season_temperature_at(data: Any, season: str, row: int, col: int,
                          lapse_c_per_km: float, radius_km: float = 6371.0,
                          heights: Optional[np.ndarray] = None) -> Optional[float]:
    """One season's temperature at native cell (row, col), at its height."""
    from .grid_sampling import box_grid
    frame = _frame(data, season)
    if frame is None:
        return None
    elevation = _array(data, "elevation")
    height, width = elevation.shape
    smoothed = _smoothed_heights(elevation, radius_km) if heights is None else heights
    fh, fw = frame.shape
    fr = min(fh - 1, max(0, int(row) * fh // height))
    fc = min(fw - 1, max(0, (int(col) % width) * fw // width))
    box = float(box_grid(smoothed, frame.shape)[fr, fc])
    own = float(smoothed[int(row), int(col) % width])
    return float(frame[fr, fc]) + float(lapse_c_per_km) * (box - own) / 1000.0


def season_temperature_grid(data: Any, season: str, lapse_c_per_km: float,
                            radius_km: float = 6371.0) -> Optional[np.ndarray]:
    """One season's temperature on the native grid, each cell at its height."""
    from .grid_sampling import box_grid, linear_grid
    frame = _frame(data, season)
    if frame is None:
        return None
    elevation = _array(data, "elevation")
    smoothed = _smoothed_heights(elevation, radius_km)
    boxes = box_grid(smoothed, frame.shape)
    return (linear_grid(frame, elevation.shape).astype(np.float64)
            + float(lapse_c_per_km) * (linear_grid(boxes, elevation.shape) - smoothed) / 1000.0)


def lapse_rate(config: Mapping[str, Any]) -> float:
    """The world's lapse rate (C per km), as its climate used it."""
    try:
        return float(config.get("lapse_rate_c_per_km") or 6.2)
    except (TypeError, ValueError):
        return 6.2
