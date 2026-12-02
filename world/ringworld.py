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
            "ring_rim_height_m": 1500, "ring_rim_sea_percent": 2.0, "ring_daylight": 0.5, "day_length_hours": 24,
            "stellar_irradiance_wm2": 700, "target_land_fraction": 0.35}


LANDFORMS = ("continental", "archipelago", "spine", "strait", "braided")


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
    for key, low, high in (
            ("ring_pattern_strength", 0, 1), ("craton_warp", 0, 0.5),
            ("max_orogeny_m", 500, 12000), ("flat_wind_turn_deg", -85, 85)):
        if key in raw:
            value = raw[key]
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(Text("A ringworld setting is outside its allowed range."))
            out[key] = float(value)
    sectors = raw.get("ring_sectors", 4)
    if type(sectors) is not int or not 1 <= sectors <= 24:
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_sectors"] = sectors
    screens = raw.get("ring_screens", 1)
    if type(screens) is not int or not 1 <= screens <= 32:
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_screens"] = screens
    for key, allowed in (("ring_landform", LANDFORMS),
                         ("rotation_direction", ("prograde", "retrograde")),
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


def shape_continents(score, grid, cfg, coast_noise):
    """Bias continental crust before sea-level selection, periodic at the seam."""
    if cfg.ring_landform == "continental" or not cfg.ring_pattern_strength:
        return score
    phase = math.tau * ((cfg.seed * 0.618033988749895) % 1)
    angle = math.tau * grid.x2d_km / grid.width_km
    across = 2 * grid.y2d_km / grid.height_km
    wave = np.sin(cfg.ring_sectors * angle + phase)
    centre = 0.28 * wave + 0.22 * coast_noise
    if cfg.ring_landform == "archipelago":
        pattern = 0.9 * np.cos(cfg.ring_sectors * angle + phase) - 2 * (across - centre) ** 2
    elif cfg.ring_landform == "braided":
        pattern = -3 * np.minimum(abs(across - 0.62 * wave), abs(across + 0.62 * wave))
    elif cfg.ring_landform == "strait":
        pattern = 1.6 * abs(across - centre)
    else:  # a meandering continental spine
        pattern = -2.4 * abs(across - centre)
    return (1 - 0.8 * cfg.ring_pattern_strength) * score + cfg.ring_pattern_strength * pattern


def wall_profile(grid):
    """Fraction of full wall height across a rim, highest at the last cell."""
    inset = (grid.height_km - grid.cell_km) / 2 - np.abs(grid.y2d_km)
    return np.clip(1 - inset / (0.04 * grid.height_km), 0, 1)


def finish_rims(grid, cfg, elevation, coast_noise):
    """Shape the two physical ends while keeping the longitudinal seam open."""
    wall = wall_profile(grid)
    if cfg.ring_rim_sea_percent > 0:
        wall_width = .04 * grid.height_km if cfg.ring_rim_height_m > 0 else 0
        sea = max(grid.cell_km, grid.height_km * cfg.ring_rim_sea_percent / 100)
        inset = (grid.height_km - grid.cell_km) / 2 - np.abs(grid.y2d_km) - wall_width
        # Keep the requested minimum channel, then taper the coast at a
        # varying distance from the wall using the belt's own periodic noise.
        shore = sea * (1 + np.clip(0.5 + 2 * coast_noise, 0, 1))
        blend = np.clip((inset - shore) / (2 * sea), 0, 1)
        blend = blend**2 * (3 - 2 * blend)
        elevation = np.minimum(elevation, -450) * (1 - blend) + elevation * blend
    if cfg.ring_rim_height_m > 0:
        elevation = np.where(wall > 0, (1 - wall) * np.maximum(elevation, 0)
                             + cfg.ring_rim_height_m * wall, elevation)
    return elevation


def candidate(request):
    """Render the same first terrain stage as a build, without creating a project."""
    import base64
    import dataclasses
    import io
    from .composition import compose
    from .flat_tectonics import build
    from .flat_world import live_picture
    from .generation_quality import enforce_studio_quality
    from .planar_grid import planar_grid_for

    cfg = compose(None, None, request["overrides"], preset=request["preset"])["config"]
    cfg, _ = enforce_studio_quality(dataclasses.replace(cfg, seed=request["seed"]), tier=request["tier"])
    grid = planar_grid_for(cfg)
    tectonics = build(grid, cfg, np.random.default_rng(cfg.seed))
    land = tectonics.land
    # Count each cell edge once, including the longitudinal seam but neither rim.
    edges = np.count_nonzero(land != np.roll(land, 1, axis=1)) + np.count_nonzero(land[1:] != land[:-1])
    picture = live_picture(grid, "relief", {"land": land, "elevation": tectonics.elevation})
    picture.thumbnail((720, 300))
    def png(image):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")

    relief = picture.convert("RGB")
    return {"seed": cfg.seed, "land_fraction": float(land.mean()),
            "coast_km": round(edges * grid.cell_km), "peak_m": round(float(tectonics.elevation.max())),
            "image": png(relief), "portrait": png(portrait(relief, cfg))}


def properties(cfg):
    radius = cfg.flat_width_km / math.tau
    speed = math.sqrt(cfg.gravity * radius * 1000)
    return {"landform": cfg.ring_landform, "sectors": cfg.ring_sectors,
            "pattern_strength": cfg.ring_pattern_strength, "radius_km": radius, "circumference_km": cfg.flat_width_km,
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
