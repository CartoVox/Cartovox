"""The developable inner surface of a rotating cylindrical habitat.

Distances on the unrolled band are Euclidean with one periodic axis. A lamp
at the centre illuminates the floor at normal incidence along the midline.
Shadow screens set the illuminated fraction independently of mechanical spin.
"""
from __future__ import annotations

import math

import numpy as np

from .ui_text import Text

DEFAULTS = {"flat_width_km": 12000, "flat_height_km": 2000, "gravity": 9.80665,
            "ring_rim_height_m": 1500, "ring_daylight": 0.5, "day_length_hours": 24,
            "stellar_irradiance_wm2": 700, "target_land_fraction": 0.35}


def settings(raw):
    from .config import LIMITS
    out = {"world_shape": "flat", "flat_edge": "ring", "flat_outline": "rectangle",
           "flat_season_swing": 0.0, "flat_wind_turn_deg": 0.0}
    for key, default in DEFAULTS.items():
        value = raw.get(key, default)
        low, high = (0.05, 0.9) if key == "target_land_fraction" else LIMITS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        out[key] = float(value)
    if out["flat_height_km"] > out["flat_width_km"] / 2:
        raise ValueError(Text("The belt width must be at most half its circumference."))
    screens = raw.get("ring_screens", 1)
    if type(screens) is not int or not 1 <= screens <= 32:
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_screens"] = screens
    for key, allowed in (("rotation_direction", ("prograde", "retrograde")),
                         ("generated_lore", ("suggestions", "none")),
                         ("civilisation", ("full", "authored", "none")),
                         ("realm_source", ("generated", "authored"))):
        choice = raw.get(key, allowed[0])
        if choice not in allowed:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        out[key] = choice
    languages = raw.get("generated_languages", True)
    if not isinstance(languages, bool):
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["generated_languages"] = languages
    return out


def properties(cfg):
    radius = cfg.flat_width_km / math.tau
    speed = math.sqrt(cfg.gravity * radius * 1000)
    return {"radius_km": radius, "circumference_km": cfg.flat_width_km,
            "width_km": cfg.flat_height_km, "gravity_ms2": cfg.gravity,
            "speed_kms": speed / 1000, "rotation_hours": cfg.flat_width_km / (3.6 * speed),
            "rim_height_m": cfg.ring_rim_height_m, "daylight_fraction": cfg.ring_daylight,
            "screens": cfg.ring_screens, "rotation_direction": cfg.rotation_direction,
            "cycle_hours": cfg.day_length_hours, "lamp_wm2": cfg.stellar_irradiance_wm2}


def sunlight(grid, cfg):
    from .flat_sun import FlatSunlight, MONTHS
    radius = grid.width_km / math.tau
    incidence = radius / np.hypot(radius, grid.y2d_km)
    flux = cfg.stellar_irradiance_wm2 * incidence ** 3 * cfg.ring_daylight
    shape = (MONTHS, grid.h, grid.w)
    return FlatSunlight(np.broadcast_to(flux, shape), np.full(shape, cfg.ring_daylight),
                        "central", (0.0,) * MONTHS)


def clock_offset(cfg, x_fraction):
    direction = -1 if cfg.rotation_direction == "retrograde" else 1
    return direction * cfg.ring_screens * x_fraction


def lit_at(x_fraction, clock_fraction, daylight):
    phase = (clock_fraction + x_fraction) % 1.0
    return np.abs(phase - 0.5) <= daylight / 2


def portrait(relief, cfg):
    """Orthographic view of the actual mapped belt, textured on its inside."""
    from PIL import Image
    texture = np.asarray(relief.convert("RGB"))
    width, height = 600, 340
    half_belt = math.pi * cfg.flat_height_km / cfg.flat_width_km
    # Keep a clear sightline through the opening even on the widest belts.
    tilt = math.atan(half_belt + 0.65)
    cs, sn = math.cos(tilt), math.sin(tilt)
    scale = min((width - 16) / 2, (height - 16) / (2 * (sn + cs * half_belt)))
    py, px = np.indices((height, width))
    x = (px + .5 - width / 2) / scale
    y = (height / 2 - py - .5) / scale
    z = np.sqrt(np.maximum(0, 1 - x * x))
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    for side in (-1, 1):
        depth = side * z
        across = (y + depth * sn) / cs
        on = (np.abs(x) <= 1) & (np.abs(across) <= half_belt)
        col = ((np.arctan2(x, depth) / math.tau + .5) * texture.shape[1]).astype(int) % texture.shape[1]
        row = np.clip(((1 - across / half_belt) * .5 * texture.shape[0]).astype(int), 0, texture.shape[0] - 1)
        ink = texture[row, col] if side < 0 else np.array([64, 79, 92]) * (.62 + .38 * z[..., None])
        rgba[on, :3] = ink[on]
        lip = on & ((half_belt - np.abs(across)) * scale < 1.8)
        rgba[lip, :3] = (177, 181, 165)
        rgba[on, 3] = 255
    return Image.fromarray(rgba)
