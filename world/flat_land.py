"""Land levelled to a low plain, for an author who will raise their own relief.

Two testers asked for the same thing in different words: "I want to flatten
my generated map so I can add my own chosen elevations", and "is it possible
to simulate the world completely flat at first, then go back and edit the
elevation manually?" A Flatten brush levels what it is dragged over, which
is no way to clear a planet; and there was no way to ask for flat land at
all.

Levelled land keeps its coastline, and the sea is left exactly as it was.
It is not a table top, though. A plain of one height has no downhill, so
every river on it would run in a straight line to the nearest shore. The
plain rises from 10 m at the shore to the chosen height about 800 km inland,
and keeps a faint trace -- 2 % -- of the relief it replaced, so water still
finds the old valleys: a 6,000 m range survives as a 120 m swell. Anything
the author sculpts afterwards stands on that.

One function serves both uses: ``land_relief = "flat"`` levels a world as it
is built, and a Sculptor ``level`` record levels an existing one, in its place
in the edit history, so edits made after it build on the plain.
``web/sculpt-engine.js`` mirrors :func:`level_land` for the live preview.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from .terrain_import import coast_distance_cells

#: Height of the plain at the shore, and how far inland it takes to rise to
#: the chosen height.
SHORE_M = 10.0
REACH_KM = 800.0
#: The share of the replaced relief the plain keeps, so rivers drain.
TRACE = 0.02
DEFAULT_HEIGHT_M = 200.0
MIN_HEIGHT_M = 20.0
MAX_HEIGHT_M = 3000.0
LAND_RELIEF = ("generated", "flat")


def level_height(operation: Mapping[str, Any]) -> float:
    """The plain's inland height a ``level`` record asks for, or ValueError."""
    raw = operation.get("target_m", DEFAULT_HEIGHT_M)
    try:
        value = float(DEFAULT_HEIGHT_M if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("Levelled land needs a height in metres") from exc
    if not math.isfinite(value) or not MIN_HEIGHT_M <= value <= MAX_HEIGHT_M:
        raise ValueError(f"Levelled land stands {MIN_HEIGHT_M:.0f} to "
                         f"{MAX_HEIGHT_M:.0f} m above the sea")
    return value


def level_land(grid, elevation: np.ndarray, height_m: float = DEFAULT_HEIGHT_M) -> np.ndarray:
    """``elevation`` with every land cell (above 0 m) levelled; sea untouched."""
    out = np.array(elevation, dtype=np.float64, copy=True)
    land = out > 0.0
    if not land.any():
        return out
    cell_km = math.pi * float(grid.radius_km) / float(grid.h)
    limit = int(math.ceil(REACH_KM / cell_km)) + 2
    distance = coast_distance_cells(land, limit)
    reach = np.clip((distance - 1) * cell_km / REACH_KM, 0.0, 1.0)
    rise = reach * reach * (3.0 - 2.0 * reach)
    plain = SHORE_M + (float(height_m) - SHORE_M) * rise
    out[land] = plain[land] + TRACE * out[land]
    return out


def apply_land_relief(cfg, grid, elevation: np.ndarray):
    """The build's ground with ``land_relief`` applied, and what was done.

    Called once the tectonics (or an import) have raised the land and before
    anything reads its heights, in the first build and in every rebuild, so
    sculpt edits always stand on the same plain.
    """
    if str(getattr(cfg, "land_relief", "generated")) != "flat":
        return elevation, None
    before = np.asarray(elevation)
    levelled = level_land(grid, before, DEFAULT_HEIGHT_M).astype(before.dtype)
    land = before > 0.0
    return levelled, {
        "land_relief": "flat",
        "height_m": DEFAULT_HEIGHT_M,
        "highest_before_m": round(float(before[land].max()), 1) if land.any() else 0.0,
        "highest_after_m": round(float(levelled[land].max()), 1) if land.any() else 0.0,
    }


def land_mask(elevation: np.ndarray) -> np.ndarray:
    """The cells a ``level`` record changes: all the land it finds."""
    return np.asarray(elevation) > 0.0
