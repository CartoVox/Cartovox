"""A flat world's first build (docs/design/flat-worlds.md, P1; experimental).

With ``world_shape = "flat"`` the world is simulated on a plane, with no
globe behind it: the planar grid (world/planar_grid.py), the sun's
insolation field (world/flat_sun.py), plates and relief on the plane
(world/flat_tectonics.py), and P1's climate, water and biomes
(world/flat_climate.py). :func:`build` runs them end to end and writes the
flat world's folder:

* ``world_config.json``: every setting, as any world's;
* ``flat_world.npz``: the fields (elevation, land, the outline, plates,
  sunlight by month, temperature by month, winds, rain, discharge, rivers,
  lakes, biomes);
* ``flat_world.json``: what was built and its measures;
* ``maps/*.png``: relief, biomes, sunlight, temperature, rain, winds and
  plates (:data:`MAPS`).

It is not yet a Library world (P2): Create shows its maps
(studio_routes/flat_worlds.py). Nothing here is read by a globe or a disc.
"""

from __future__ import annotations

import io
import math
import os
import time
from typing import Any, Callable, Dict, Optional

import numpy as np

from .planar_grid import planar_grid_for

SCHEMA_VERSION = 1
MAPS = ("relief", "biomes", "sunlight", "temperature", "rain", "winds", "plates")
#: The longest side of a drawn map, px.
MAP_LONG_SIDE_PX = 1200
VOID_RGB = (18, 20, 26)
WALL_RGB = (58, 52, 48)
RIVER_RGB = (52, 110, 184)


def is_flat(cfg) -> bool:
    return str(getattr(cfg, "world_shape", "globe") or "globe") == "flat"


def build(cfg, log_callback: Optional[Callable[[str], None]] = None,
          progress_callback: Optional[Callable[[float, str], None]] = None) -> Dict[str, Any]:
    """Build a flat world into ``cfg.out_dir`` and return its summary."""
    from . import flat_climate, flat_sun, flat_tectonics
    from .config import write_world_config
    from .manifest import atomic_write_json

    def say(text: str) -> None:
        if log_callback is not None:
            log_callback(text)

    def progress(fraction: float, label: str) -> None:
        if progress_callback is not None:
            progress_callback(fraction, label)

    started = time.time()
    timings: Dict[str, float] = {}

    def lap(name: str, since: float) -> float:
        now = time.time()
        timings[name] = round(now - since, 3)
        return now

    out_dir = cfg.out_dir
    os.makedirs(out_dir, exist_ok=True)
    grid = planar_grid_for(cfg)
    say(f"flat world (experimental): {grid.w}x{grid.h} cells of {grid.cell_km:.1f} km, "
        f"{grid.edge} edge, {flat_sun.clean_sun(cfg.flat_sun)} sun")
    progress(0.05, "plates")
    rng = np.random.default_rng(int(cfg.seed))
    t = time.time()
    tec = flat_tectonics.build(grid, cfg, rng)
    t = lap("tectonics", t)
    say(f"  {len(tec.plates)} plates; land {tec.land[grid.inside].mean():.1%}, "
        f"relief {tec.elevation[grid.inside].min():.0f} m to {tec.elevation.max():.0f} m")
    progress(0.35, "sunlight")
    sun = flat_sun.sunlight(grid, cfg)
    t = lap("sunlight", t)
    progress(0.45, "climate")
    clim = flat_climate.simulate(grid, cfg, sun, tec.elevation, tec.land)
    t = lap("climate", t)
    progress(0.8, "maps")
    write_world_config(out_dir, cfg)
    np.savez_compressed(
        os.path.join(out_dir, "flat_world.npz"),
        elevation=tec.elevation.astype(np.float32), land=tec.land, inside=grid.inside,
        plate_id=tec.plate_id.astype(np.int16), boundary=tec.btype,
        continental=tec.continental,
        insolation_monthly=sun.monthly.astype(np.float32),
        daylight_monthly=sun.daylight.astype(np.float32),
        temperature_c=clim.temperature_c.astype(np.float32),
        temperature_monthly_c=clim.monthly_c.astype(np.float32),
        wind_e=clim.wind_e.astype(np.float32), wind_n=clim.wind_n.astype(np.float32),
        precipitation_mm=clim.precipitation_mm.astype(np.float32),
        discharge_m3s=clim.discharge_m3s.astype(np.float32), river=clim.river,
        lake=clim.lake, downstream=clim.downstream.astype(np.int32),
        biome=clim.biome)
    os.makedirs(os.path.join(out_dir, "maps"), exist_ok=True)
    for name, image in draw_maps(grid, tec, sun, clim).items():
        image.save(os.path.join(out_dir, "maps", f"{name}.png"), optimize=True)
    t = lap("maps", t)
    summary = _summary(cfg, grid, tec, sun, clim)
    summary["timings_s"] = dict(timings, total=round(time.time() - started, 3))
    atomic_write_json(os.path.join(out_dir, "flat_world.json"), summary)
    progress(1.0, "done")
    say(f"  done in {summary['timings_s']['total']:.1f} s")
    return summary


def _summary(cfg, grid, tec, sun, clim) -> Dict[str, Any]:
    from .biomes import GENERATED_BIOMES
    inside = grid.inside
    land = tec.land
    area = grid.cell_km ** 2

    def stat(values):
        values = np.asarray(values)
        if not values.size:
            return None
        return {"min": round(float(values.min()), 1), "mean": round(float(values.mean()), 1),
                "max": round(float(values.max()), 1)}

    biomes = {}
    for index, count in zip(*np.unique(clim.biome[land], return_counts=True)):
        biomes[GENERATED_BIOMES[int(index)][0]] = round(float(count) / max(int(land.sum()), 1), 4)
    return {
        "schema_version": SCHEMA_VERSION,
        "experimental": True,
        "world_shape": "flat",
        "seed": int(cfg.seed),
        "grid": {"width": grid.w, "height": grid.h, "cell_km": round(grid.cell_km, 3)},
        "sheet_km": [round(grid.width_km, 1), round(grid.height_km, 1)],
        "outline": str(cfg.flat_outline),
        "edge": grid.edge,
        "sun": sun.model,
        "sun_path_km": list(sun.path_km),
        "world_area_km2": round(grid.world_area_km2),
        "land_share": round(float(land[inside].mean()), 4),
        "land_area_km2": round(float(land.sum()) * area),
        "plates": len(tec.plates),
        "elevation_m": stat(tec.elevation[inside]),
        "insolation_wm2": stat(sun.annual[inside]),
        "temperature_c": stat(clim.temperature_c[land]),
        "rain_mm": stat(clim.precipitation_mm[land]),
        "wind_ms": stat(np.hypot(clim.wind_e, clim.wind_n)[inside]),
        "river_cells": int(clim.river.sum()),
        "lake_cells": int(clim.lake.sum()),
        "largest_discharge_m3s": round(float(clim.discharge_m3s.max()), 1),
        "biome_shares": biomes,
        "maps": [f"maps/{name}.png" for name in MAPS],
    }


# ---------------------------------------------------------------------------
# The maps
# ---------------------------------------------------------------------------

def _ramp(values, stops):
    """Colours along a ramp of (value, (r, g, b)) stops."""
    values = np.asarray(values, dtype=float)
    xs = np.array([s[0] for s in stops], dtype=float)
    out = np.empty(values.shape + (3,))
    for k in range(3):
        out[..., k] = np.interp(values, xs, [s[1][k] for s in stops])
    return out


def hillshade(grid, elevation):
    """Light from the north-west, 0 to 1 (0.5 on the flat)."""
    de, dn = grid.gradient(np.maximum(elevation, 0.0) / 1000.0)
    # Exaggerated so a sketch-sized cell still shows its ranges.
    de, dn = de * 40.0, dn * 40.0
    light = np.array([-1.0, 1.0, 1.4])
    light /= np.linalg.norm(light)
    normal = np.stack([-de, -dn, np.ones_like(de)], axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    return np.clip(normal @ light, 0.0, 1.0)


SEA_RAMP = ((-7000.0, (14, 34, 70)), (-3500.0, (24, 52, 98)), (-200.0, (46, 96, 152)),
            (0.0, (78, 134, 190)))
LAND_RAMP = ((0.0, (92, 140, 84)), (300.0, (128, 160, 96)), (900.0, (190, 178, 120)),
             (1800.0, (168, 132, 96)), (3000.0, (140, 120, 112)), (4500.0, (236, 236, 240)))
SUN_RAMP = ((0.0, (12, 14, 30)), (150.0, (70, 46, 110)), (300.0, (196, 92, 70)),
            (450.0, (246, 196, 92)), (650.0, (255, 248, 214)))
TEMP_RAMP = ((-30.0, (60, 70, 160)), (-10.0, (110, 150, 214)), (0.0, (214, 230, 240)),
             (10.0, (156, 206, 146)), (20.0, (246, 214, 110)), (30.0, (214, 86, 50)))
RAIN_RAMP = ((0.0, (232, 208, 160)), (250.0, (214, 196, 120)), (750.0, (140, 190, 110)),
             (1500.0, (60, 150, 140)), (3000.0, (30, 70, 150)))


def _finish(grid, rgb, *, shade=None, rivers=None, smooth=True):
    from PIL import Image
    rgb = np.asarray(rgb, dtype=float)
    if shade is not None:
        rgb = rgb * (0.55 + 0.75 * shade[..., None])
    if rivers is not None:
        rgb[rivers] = RIVER_RGB
    rgb[~grid.inside] = VOID_RGB
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    scale = max(1, int(round(MAP_LONG_SIDE_PX / max(grid.w, grid.h))))
    resample = Image.Resampling.BILINEAR if smooth else Image.Resampling.NEAREST
    image = image.resize((grid.w * scale, grid.h * scale), resample)
    if grid.edge == "walled":
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        thick = max(3, scale * 2)
        draw.rectangle([0, 0, image.width - 1, image.height - 1], outline=WALL_RGB, width=thick)
    return image


def draw_maps(grid, tec, sun, clim) -> Dict[str, Any]:
    """The flat world's maps, as PIL images by name (:data:`MAPS`)."""
    from .biomes import BIOME_INDEX, GENERATED_BIOMES
    elev = tec.elevation
    land = tec.land
    shade = hillshade(grid, elev)
    water = clim.river | clim.lake
    relief = np.where(land[..., None], _ramp(elev, LAND_RAMP), _ramp(elev, SEA_RAMP))
    relief[clim.lake] = RIVER_RGB
    maps = {"relief": _finish(grid, relief, shade=np.where(land, shade, 0.36), rivers=water)}
    colours = np.array([row[2] for row in GENERATED_BIOMES], dtype=float)
    biome = np.where(clim.biome >= 0, clim.biome, BIOME_INDEX["ocean"])
    maps["biomes"] = _finish(grid, colours[biome], shade=np.where(land, shade, 0.36),
                             rivers=clim.river, smooth=False)
    coast = land != grid.roll_x(land, 1)
    coast |= land != grid.roll_y(land, 1)

    def with_coast(rgb):
        rgb = np.asarray(rgb, dtype=float).copy()
        rgb[coast] = rgb[coast] * 0.35
        return rgb

    maps["sunlight"] = _finish(grid, with_coast(_ramp(sun.annual, SUN_RAMP)))
    maps["temperature"] = _finish(grid, with_coast(_ramp(clim.temperature_c, TEMP_RAMP)))
    maps["rain"] = _finish(grid, with_coast(_ramp(clim.precipitation_mm, RAIN_RAMP)))
    maps["winds"] = _draw_winds(grid, with_coast(_ramp(clim.temperature_c, TEMP_RAMP) * 0.55
                                                 + 0.45 * 200.0), clim)
    plates = _plate_colours(tec.plate_id)
    plates[tec.btype == 1] = (214, 64, 52)
    plates[tec.btype == 2] = (64, 120, 214)
    plates[tec.btype == 3] = (236, 236, 236)
    maps["plates"] = _finish(grid, with_coast(plates), smooth=False)
    return maps


def _plate_colours(plate_id):
    rng = np.random.default_rng(7)
    palette = rng.uniform(90, 200, size=(int(plate_id.max()) + 1, 3))
    return palette[plate_id]


def _draw_winds(grid, rgb, clim):
    """Arrows down the wind over a faded temperature map."""
    from PIL import ImageDraw
    image = _finish(grid, rgb)
    draw = ImageDraw.Draw(image)
    scale = image.width / grid.w
    step = max(4, int(round(max(grid.w, grid.h) / 36)))
    peak = max(float(np.hypot(clim.wind_e, clim.wind_n).max()), 1e-9)
    for row in range(step // 2, grid.h, step):
        for col in range(step // 2, grid.w, step):
            if not grid.inside[row, col]:
                continue
            u = float(clim.wind_e[row, col])
            v = float(clim.wind_n[row, col])
            length = step * scale * 0.45 * math.hypot(u, v) / peak
            if length < 2.0:
                continue
            angle = math.atan2(-v, u)
            x0 = (col + 0.5) * scale
            y0 = (row + 0.5) * scale
            x1 = x0 + math.cos(angle) * length
            y1 = y0 + math.sin(angle) * length
            draw.line([(x0, y0), (x1, y1)], fill=(24, 28, 40), width=2)
            # The arrow's head: two strokes back from its tip.
            for side in (0.5, -0.5):
                draw.line([(x1, y1), (x1 - 6.0 * math.cos(angle + side),
                                      y1 - 6.0 * math.sin(angle + side))],
                          fill=(24, 28, 40), width=2)
    return image


def map_png(out_dir: str, name: str) -> bytes:
    """A saved map's PNG bytes."""
    if name not in MAPS:
        raise KeyError(name)
    with open(os.path.join(out_dir, "maps", f"{name}.png"), "rb") as handle:
        return handle.read()


def png_bytes(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
