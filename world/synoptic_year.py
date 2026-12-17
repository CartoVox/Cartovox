"""Weather by the day (world/weather_synoptic.py) on the weather year's grid.

The "By the day" layers read the half hour nearest the chosen hour of the
step's day: the radar (rain, snow, fronts), cloud, temperature, pressure
(with fronts) and wind. Fronts are drawn the weather map's way: cold fronts
blue, warm fronts red.
"""

from __future__ import annotations

from typing import Dict, Tuple

import numpy as np

DAY_LAYERS = ("day_radar", "day_cloud", "day_temperature", "day_pressure", "day_wind")
#: Layers fronts are drawn on.
FRONT_LAYERS = frozenset({"day_radar", "day_pressure"})
COLD_FRONT_RGB = (46, 112, 255)
WARM_FRONT_RGB = (236, 48, 48)
#: The radar's top colour, mm an hour: heavy rain.
RADAR_TOP_MM_H = 8.0


def bounds(year) -> Dict[str, Tuple[float, float]]:
    """The keys' ranges, from the saved year's own (no run needed)."""
    t = year.bounds.get("temperature", (-30.0, 30.0))
    p = year.bounds.get("pressure", (-10.0, 10.0))
    w = year.bounds.get("wind", (0.0, 15.0))
    rain_top = RADAR_TOP_MM_H if year.rain_mm_day else float(year.bounds.get("rain", (0, 1))[1]) / 4.0
    span = max(abs(p[0]), abs(p[1])) * 3.0
    return {
        "day_radar": (0.0, rain_top),
        "day_cloud": (0.0, 100.0),
        "day_temperature": t,
        "day_pressure": (-max(span, 20.0), max(span, 20.0)),
        "day_wind": (0.0, max(2.0 * float(w[1]), 20.0)),
    }


def moment(year, step: int, steps: int, hour: float):
    from .weather_synoptic import moment_at
    return moment_at(year, step, steps, hour)


def scalar(year, layer: str, step: int, steps: int, hour: float) -> np.ndarray:
    from .weather_synoptic import on_year_grid
    _day, m = moment(year, step, steps, hour)
    if layer == "day_radar":
        values = m.rain
    elif layer == "day_cloud":
        values = 100.0 * m.cloud
    elif layer == "day_temperature":
        values = m.temperature
    elif layer == "day_pressure":
        values = m.pressure
    elif layer == "day_wind":
        values = np.hypot(m.wind_u, m.wind_v)
    else:
        raise ValueError(f"Unknown weather layer {layer!r}")
    return np.asarray(on_year_grid(year, values), dtype=np.float32)


def radar_colour(year, step: int, steps: int, hour: float, unit: np.ndarray,
                 colour: np.ndarray) -> np.ndarray:
    """Snow takes the snow ramp where it falls; rain keeps the radar's."""
    from .weather_synoptic import on_year_grid
    from .weather_year import ramp_rgb
    _day, m = moment(year, step, steps, hour)
    snow = on_year_grid(year, m.snow.astype(np.uint8), nearest=True) > 0
    if snow.any():
        colour = colour.copy()
        colour[snow] = ramp_rgb("day_snow", unit[snow])
    return colour


def front_masks(year, step: int, steps: int, hour: float, shape) -> Tuple[np.ndarray, np.ndarray]:
    """Cold and warm front pixels at a display grid of ``shape``."""
    _day, m = moment(year, step, steps, hour)
    h, w = m.front.shape
    rows = np.minimum((np.arange(shape[0]) * h) // shape[0], h - 1)
    cols = np.minimum((np.arange(shape[1]) * w) // shape[1], w - 1)
    fine = m.front[rows][:, cols]
    return fine == 1, fine == 2


def ink_fronts(year, layer: str, step: int, steps: int, hour: float, rgb: np.ndarray,
               alpha: bool = False) -> np.ndarray:
    if layer not in FRONT_LAYERS:
        return rgb
    cold, warm = front_masks(year, step, steps, hour, rgb.shape[:2])
    rgb[cold, :3] = COLD_FRONT_RGB
    rgb[warm, :3] = WARM_FRONT_RGB
    if alpha:
        rgb[cold | warm, 3] = 255
    return rgb
