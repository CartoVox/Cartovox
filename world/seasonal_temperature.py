"""Seasonal temperatures on the land grid: the one reading every reader makes.

The archive keeps each season's temperature at half resolution, the mean of
each 2x2 box of cells (climate.seasonal_frames). A box that holds a valley
town and a mountain is the temperature of their average height, so a season
read from it could sit degrees outside the town's own coldest and warmest
months. The annual mean is saved on the land grid and carries every ridge,
coast and valley the climate solved. Each season here keeps its own
departure from the annual mean at the frame's scale and takes the fine
detail from the annual mean: the frame grown to the grid, plus the annual
mean, less the annual mean's own box means grown the same way (the snow
map's reading since it was written). The frames grow as the snow map grew
them (koppen._resize_continuous: bicubic, longitude wrapping); the box
means are the ones the frames were made with (grid_sampling.box_grid).

Against the full-resolution seasons a build solves (compact 576601, compact
60613 and Dim Star 576601, land cells, all four seasons):

==========================  =========================  ============================
reading                     RMSE (max) °C              land cells across 10 °C
==========================  =========================  ============================
frame alone                 0.78, 0.52, 0.74 (9.7)     1,446, 1,673, 1,401
lapse rate to the cell      0.24, 0.11, 0.10 (3.3)     220, 212, 186
annual mean's detail        0.18, 0.08, 0.04 (2.8)     101, 113, 69
==========================  =========================  ============================

and at the 441 places of each world 0.031, 0.023 and 0.013 °C (lapse
rate: 0.058, 0.046, 0.044), with a season outside the place's own coldest
or warmest month at 2, 2 and 0 places (19, 19, 24). The Agricultural
calendar, Living History's food, the settlement verdicts, Köppen, the
storm and snow maps, a town's season table and the travel planner all read
it, and a place reads exactly what the grid draws at its cell.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

import numpy as np

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def _array(data: Any, name: str) -> np.ndarray:
    """A whole saved field, from an open archive or a tiled cell reader."""
    saved = getattr(data, "saved", None)
    return np.asarray(saved[name] if saved is not None else data[name])


def _files(data: Any) -> set:
    return set(getattr(data, "files", data))


def _grow(values: np.ndarray, shape: tuple) -> np.ndarray:
    from .koppen import _resize_continuous
    return _resize_continuous(np.asarray(values, dtype=float), shape)


def season_temperature_grids(data: Any, seasons: Iterable[str] = SEASONS
                             ) -> Dict[str, np.ndarray]:
    """Each season's temperature on the land grid (the grid of
    ``temp_annual``), by season; a season the archive does not keep is left
    out. Frames already on the land grid are read as they are.

    Inside a pinned cell scope (world/cell_data.py) all four seasons are
    made once and handed out read-only: a book of dossiers asked for them
    once per place, and growing the frames was half a Foundry module's
    export time."""
    seasons = tuple(seasons)
    memo = getattr(data, "memo", None)
    if isinstance(memo, dict):
        if "season_temperature" not in memo:
            grids = _season_grids(data, SEASONS)
            for grid in grids.values():
                grid.flags.writeable = False
            memo["season_temperature"] = grids
        return {season: grid for season, grid in memo["season_temperature"].items()
                if season in seasons}
    return _season_grids(data, seasons)


def _season_grids(data: Any, seasons: Iterable[str]) -> Dict[str, np.ndarray]:
    files = _files(data)
    if "temp_annual" not in files:
        return {}
    annual = _array(data, "temp_annual").astype(np.float64)
    shape = annual.shape
    out: Dict[str, np.ndarray] = {}
    detail: Dict[tuple, np.ndarray] = {}
    for season in seasons:
        name = f"season_{season}_temperature"
        if name not in files:
            continue
        frame = _array(data, name)
        if frame.ndim != 2:
            continue
        if frame.shape == shape:
            out[season] = frame.astype(np.float64)
            continue
        if frame.shape not in detail:
            from .grid_sampling import box_grid
            detail[frame.shape] = annual - _grow(box_grid(annual, frame.shape), shape)
        out[season] = _grow(frame, shape) + detail[frame.shape]
    return out


def season_temperature_grid(data: Any, season: str) -> Optional[np.ndarray]:
    """One season's temperature on the land grid (``season_temperature_grids``)."""
    return season_temperature_grids(data, (season,)).get(season)


def season_temperature_at(data: Any, season: str, row: int, col: int) -> Optional[float]:
    """One season's temperature at native cell (row, col): the grid's
    reading at that cell, to the bit."""
    grid = season_temperature_grid(data, season)
    if grid is None:
        return None
    return float(grid[int(row), int(col) % grid.shape[1]])
