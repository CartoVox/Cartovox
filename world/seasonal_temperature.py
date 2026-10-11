"""Seasonal temperatures at a place's own height.

The archive keeps each season's temperature at half resolution, the mean of
each 2x2 box of cells (climate.seasonal_frames). A box that holds a valley
town and a mountain is the temperature of their average height, so a season
read from it could sit degrees outside the town's own coldest and warmest
months. Each reading here is the frame interpolated to the cell (as
``grid_sampling.linear_grid`` grows every half-resolution field) and moved by
the world's lapse rate from the interpolated box height to the cell's own.

The climate lapses temperature on each cell's height and then smooths the
field (two passes at weight 0.4, as it smooths its monthly extremes), so the
height that matters is the same smoothed height, not the raw cell's.

Against the full-resolution seasons a build solves (compact 576601 and Dim
Star 576601, land cells): the frame grown without the lapse is 0.72-0.83 °C
off (RMSE, up to 9.7 °C), the nearest box moved by the lapse 0.21-0.41 °C
(up to 4.5 °C), the interpolated reading 0.08-0.31 °C (up to 3.3 °C).
A place and the grid read the same value at its cell.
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
    """One season's temperature at native cell (row, col), at its height:
    ``season_temperature_grid`` at that cell, without the whole grid."""
    from .grid_sampling import box_grid, linear_at
    frame = _frame(data, season)
    if frame is None:
        return None
    elevation = _array(data, "elevation")
    shape = elevation.shape
    row, col = int(row), int(col) % shape[1]
    smoothed = _smoothed_heights(elevation, radius_km) if heights is None else heights
    boxes = box_grid(smoothed, frame.shape)
    return (float(linear_at(frame, shape, row, col))
            + float(lapse_c_per_km) * (float(linear_at(boxes, shape, row, col))
                                       - float(smoothed[row, col])) / 1000.0)


def season_temperature_grid(data: Any, season: str, lapse_c_per_km: float,
                            radius_km: float = 6371.0,
                            heights: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """One season's temperature on the native grid, each cell at its height.

    ``heights`` is ``_smoothed_heights`` of the saved elevation, given when
    several seasons are read at once."""
    from .grid_sampling import box_grid, linear_grid
    frame = _frame(data, season)
    if frame is None:
        return None
    elevation = _array(data, "elevation")
    smoothed = _smoothed_heights(elevation, radius_km) if heights is None else heights
    boxes = box_grid(smoothed, frame.shape)
    return (linear_grid(frame, elevation.shape).astype(np.float64)
            + float(lapse_c_per_km) * (linear_grid(boxes, elevation.shape) - smoothed) / 1000.0)


def lapse_rate(config: Mapping[str, Any]) -> float:
    """The world's lapse rate (C per km), as its climate used it."""
    try:
        return float(config.get("lapse_rate_c_per_km") or 6.2)
    except (TypeError, ValueError):
        return 6.2
