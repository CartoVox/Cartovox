"""A what-if prevailing wind on a region world (board TP-7).

A region world is one region of a host planet (world/region_worlds.py). The
region has no circulation of its own: its winds, and the rain they carry,
are the host planet's. An author who wants the storms to come in from the
south-east instead can type that wind here and see what it does.

**What is solved.** Inside the region, and across a ring round it that
fades to nothing over :data:`TAPER_KM`, the season's surface wind and the
wind the moisture rides are replaced by the typed one. The climate's own
moisture transport is then solved again with that wind
(world/climate_window.py). Windward slopes lift the air and rain, lee slopes
dry, the fetch over the sea feeds the coast the wind blows onto, and the
air outside the ring is the host planet's own. Temperature, pressure, the
sea and the planet's rain calibration stay as they were.

**Where it is allowed.** Only on a region world, and only inside its region.
A typed wind over a whole planet would make climates that cannot exist: a
steady wind blowing against the planet's own pressure field everywhere, with
nothing to drive it (TEMPESTARIUM-GAP "Do not copy"). Inside one region it
is a local what-if. The weather systems of the planet still pass round it.

**Preview.** :func:`preview` solves the climate's window round the region
twice on the saved ground: once with the planet's own winds and once with
the typed wind. The ratio of the two rains is laid on the saved rain (the
delta-change method world/local_climate.py uses), so anything the window
cannot know about the world outside cancels. The region's fine rain is then
re-shaped by the same orographic rule its tiles use
(world/continent_climate.py), turned to face the new wind, and each world
cell's total is held to the what-if total. Nothing is written.

**Applying** sets the world's ``region_wind`` setting and rebuilds the world
from its climate onward, keeping its terrain (world/climate_rebuild.py). The
region's tiles then follow the world's new rain and winds. Undo sets the
previous value back the same way.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

from .ui_text import Text

#: The typed wind's speed, metres per second at the surface: from a light
#: breeze that still sets a weather side, to a strong gale held all season.
SPEED_LIMITS_MS = (1.0, 20.0)
#: When no speed is typed: a moderate prevailing wind.
DEFAULT_SPEED_MS = 7.0
#: The typed wind fades into the planet's own across this ring round the
#: region, so no wall of converging air stands at its edge.
TAPER_KM = 500.0
#: The ring is at least this many host cells wide, so a region smaller than
#: one host cell is still held by the cells round it.
TAPER_MIN_CELLS = 3.0
#: The climate window reaches this far past the ring: the upwind fetch that
#: feeds the region's air, and the downwind lee it dries.
WINDOW_MARGIN_KM = 1500.0
#: The change factor laid on the saved rain is held inside these bounds, as
#: a local rebuild's is (world/local_climate.py RATIO_LIMITS).
RATIO_LIMITS = (0.2, 5.0)
#: Rain below this share of the window's mean counts as no rain when the
#: factor is taken, so a dry cell does not swing on noise.
RATIO_FLOOR_SHARE = 0.01

#: The setting's fields, in order.
FIELDS = ("from_deg", "speed_ms", "lat", "lon", "width_km", "height_km")

#: Compass points, in degrees the wind blows from.
_POINTS = {
    "n": 0.0, "nne": 22.5, "ne": 45.0, "ene": 67.5, "e": 90.0, "ese": 112.5,
    "se": 135.0, "sse": 157.5, "s": 180.0, "ssw": 202.5, "sw": 225.0,
    "wsw": 247.5, "w": 270.0, "wnw": 292.5, "nw": 315.0, "nnw": 337.5,
}
_WORDS = {"north": "n", "south": "s", "east": "e", "west": "w"}


class WhatIfWindError(ValueError):
    """A typed wind this world cannot take."""


def parse_direction(text: Any) -> float:
    """Degrees (0 = from the north, 90 = from the east) of a typed direction.

    Takes a compass point ("SE", "ssw"), the words ("south-east", "south
    east", "southeast", "from the west"), or a bearing ("135", "135°").
    """
    if isinstance(text, bool):
        raise WhatIfWindError(Text("Type a direction such as SE or 135."))
    if isinstance(text, (int, float)):
        value = float(text)
    else:
        raw = str(text or "").strip().lower()
        raw = re.sub(r"^(from|out of)\s+(the\s+)?", "", raw)
        raw = re.sub(r"\s*(wind|winds|erly|erlies)$", "", raw).strip()
        number = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(°|deg|degrees)?", raw)
        if number:
            value = float(number.group(1))
        else:
            letters = re.sub(r"[\s\-_]", "", raw)
            for word, letter in _WORDS.items():
                letters = letters.replace(word, letter)
            if letters not in _POINTS:
                raise WhatIfWindError(Text("Type a direction such as SE, south-west or 135."))
            value = _POINTS[letters]
    if not math.isfinite(value) or not 0.0 <= value <= 360.0:
        raise WhatIfWindError(Text("A bearing runs from 0 to 360 degrees."))
    return value % 360.0


def clean_speed(value: Any) -> float:
    if value is None or value == "":
        return DEFAULT_SPEED_MS
    try:
        speed = float(value)
    except (TypeError, ValueError):
        raise WhatIfWindError(Text("Type the wind’s speed in metres per second.")) from None
    low, high = SPEED_LIMITS_MS
    if not math.isfinite(speed) or not low <= speed <= high:
        raise WhatIfWindError(Text("The wind’s speed must be {low} to {high} m/s.", low=f"{low:g}", high=f"{high:g}"))
    return speed


def compass(from_deg: float) -> str:
    """The nearest of the sixteen compass points, in capitals."""
    names = list(_POINTS)
    return names[int(round(float(from_deg) / 22.5)) % 16].upper()


def vector(from_deg: float, speed_ms: float) -> Tuple[float, float]:
    """East and north components of a wind blowing from ``from_deg``."""
    toward = math.radians(float(from_deg) + 180.0)
    return float(speed_ms) * math.sin(toward), float(speed_ms) * math.cos(toward)


def setting(from_deg: float, speed_ms: float, region: Mapping[str, Any]) -> Tuple[float, ...]:
    """The ``region_wind`` setting for a region world's region record."""
    lat, lon = (float(x) for x in region["centre"])
    size = region["size"]
    return tuple(round(float(x), 6) for x in (from_deg, speed_ms, lat, lon,
                                              size["width_km"], size["height_km"]))


def normalise(raw: Any) -> Tuple[float, ...]:
    """A stored ``region_wind`` as the config holds it: () or six numbers."""
    if raw is None or raw == "" or (isinstance(raw, (list, tuple)) and not raw):
        return ()
    if not isinstance(raw, (list, tuple)) or len(raw) != len(FIELDS):
        raise ValueError("region_wind must be empty or six numbers: "
                         + ", ".join(FIELDS))
    values = tuple(float(x) for x in raw)
    if not all(math.isfinite(x) for x in values):
        raise ValueError("region_wind must be finite numbers")
    from_deg, speed, lat, lon, width, height = values
    low, high = SPEED_LIMITS_MS
    if not (0.0 <= from_deg <= 360.0 and low <= speed <= high and -90.0 <= lat <= 90.0
            and -540.0 <= lon <= 540.0 and width > 0.0 and height > 0.0):
        raise ValueError("region_wind is out of range")
    return values


def describe(value: Sequence[float]) -> Dict[str, Any]:
    from_deg, speed = float(value[0]), float(value[1])
    return {"from_deg": round(from_deg, 1), "compass": compass(from_deg),
            "speed_ms": round(speed, 1)}


# ---------------------------------------------------------------------------
# On the host planet's grid
# ---------------------------------------------------------------------------

def weight(grid, value: Sequence[float]) -> np.ndarray:
    """1 inside the region, fading to 0 across the ring round it."""
    from .region_worlds import forward_laea
    _f, _s, lat0, lon0, width, height = (float(x) for x in value)
    x, y = forward_laea(lat0, lon0, grid.lat2d_deg, grid.lon2d_deg, float(grid.radius_km))
    # The far side of the planet folds onto the plane's rim: never inside.
    phi0, lam0 = math.radians(lat0), math.radians(lon0)
    phi, lam = np.deg2rad(grid.lat2d_deg), np.deg2rad(grid.lon2d_deg)
    near = (math.sin(phi0) * np.sin(phi)
            + math.cos(phi0) * np.cos(phi) * np.cos(lam - lam0)) > 0.0
    dx = np.maximum(np.abs(x) - 0.5 * width, 0.0)
    dy = np.maximum(np.abs(y) - 0.5 * height, 0.0)
    distance = np.hypot(dx, dy)
    cell_km = math.pi * float(grid.radius_km) / float(grid.h)
    taper = max(TAPER_KM, TAPER_MIN_CELLS * cell_km)
    t = np.clip(1.0 - distance / taper, 0.0, 1.0)
    w = t * t * (3.0 - 2.0 * t)
    return np.where(near, w, 0.0)


def climate_wind(grid, cfg) -> Optional[Tuple[np.ndarray, float, float]]:
    """``(weight, u, v)`` for a climate solve, or None when unset."""
    value = tuple(getattr(cfg, "region_wind", ()) or ())
    if not value:
        return None
    value = normalise(value)
    u, v = vector(value[0], value[1])
    return weight(grid, value), u, v


def lay(su, sv, cu, cv, held, surface_ratio):
    """The season's surface and carrier winds with the typed wind laid on."""
    w, u, v = held
    su = su + w * (u - su)
    sv = sv + w * (v - sv)
    cu = cu + w * (u / surface_ratio - cu)
    cv = cv + w * (v / surface_ratio - cv)
    return su, sv, cu, cv


def window(grid, value: Sequence[float]):
    """The climate window round the region, its ring and the fetch past it."""
    from .local_climate import window_around
    reach = weight(grid, value) > 0.0
    if not reach.any():
        raise WhatIfWindError(Text("The region does not lie on its planet’s grid."))
    cell_km = math.pi * float(grid.radius_km) / float(grid.h)
    win, inside = window_around(grid, reach, int(math.ceil(WINDOW_MARGIN_KM / cell_km)))
    return win, inside, reach


# ---------------------------------------------------------------------------
# The preview: the host planet's rain under the typed wind
# ---------------------------------------------------------------------------

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def saved_ground(world_dir: str):
    """The host planet's saved ground and climate, read back as a rebuild
    reads them (world/stage_checkpoint.py); WhatIfWindError when it cannot be."""
    from . import stage_checkpoint as sc
    from .override import get_world_overrides
    from .sphere import Grid
    ctx = sc._planning_ctx(world_dir, get_world_overrides(world_dir))
    if ctx is None:
        raise WhatIfWindError(Text("This world does not record the seed it was built with."))
    ctx.grid = Grid(ctx.cfg.width, ctx.cfg.height, ctx.cfg.radius_km)
    # The preview only reads the saved climate as its boundary and takes a
    # ratio of two solves on it: ground saved by another build's code is
    # still the world's ground.
    try:
        terrain, why = sc._resume_terrain(ctx, allowed=("code",))
    except Exception as exc:  # noqa: BLE001 - said to the author, never a crash
        terrain, why = None, type(exc).__name__
    if terrain is None:
        raise WhatIfWindError(Text("The planet’s saved climate cannot be read back: {reason}.", reason=why))
    return ctx, terrain


def host_rain(ctx, terrain, value: Sequence[float]) -> Dict[str, Any]:
    """Each season's rain (mm/year) on the host grid under ``value``.

    The climate window round the region is solved twice from the saved air,
    with the world's present winds and with the typed wind; the ratio of the
    two rains is laid on the saved rain (as world/local_climate.py lays an
    edit's). Returns the seasons' rain, the ratio and the solve's facts."""
    import dataclasses
    from .climate import Climate
    from .local_climate import _window
    from .soil_water import climate_evaporation
    grid, cfg, clim = ctx.grid, ctx.cfg, terrain.clim
    elev = np.asarray(terrain.elev, dtype=float)
    land = np.asarray(terrain.land, dtype=bool)
    started = time.perf_counter()
    reach = weight(grid, value) > 0.0
    win, inside, boundary, soil_reach = _window(grid, cfg, clim, reach)
    evaporation = climate_evaporation(grid, cfg, clim, land, precip_scale=boundary.precip_scale,
                                      within=soil_reach)
    configs = {"present": cfg, "whatif": dataclasses.replace(cfg, region_wind=tuple(value))}

    def run(key):
        return Climate(grid, configs[key], elev, land, orbital_state=clim.orbital_state).run(
            window=win, boundary=boundary, land_evaporation=evaporation)

    from .generation_performance import workers_for
    if workers_for(cfg) > 1:
        from concurrent.futures import ThreadPoolExecutor
        from .allocator import allocation_scope

        def scoped(key):
            with allocation_scope():
                return run(key)
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="whatif-wind") as pool:
            runs = dict(zip(configs, pool.map(scoped, configs)))
    else:
        runs = {key: run(key) for key in configs}
    rain, ratios = {}, {}
    for name in SEASONS:
        before = np.asarray(runs["present"].seasons[name]["precip_raw"], dtype=float)
        after = np.asarray(runs["whatif"].seasons[name]["precip_raw"], dtype=float)
        floor = RATIO_FLOOR_SHARE * max(float(np.mean(before[inside])), 1e-12)
        ratio = np.where(inside, np.clip((after + floor) / (before + floor), *RATIO_LIMITS), 1.0)
        ratios[name] = ratio
        rain[name] = np.asarray(clim.seasons[name]["precip_mm"], dtype=float) * ratio
    return {"rain": rain, "ratio": ratios, "inside": inside, "reach": reach,
            "weights": np.asarray(clim.season_weights, dtype=float),
            "saved": {name: np.asarray(clim.seasons[name]["precip_mm"], dtype=float)
                      for name in SEASONS},
            "winds": {name: (np.asarray(clim.seasons[name]["wind_u"], dtype=float),
                             np.asarray(clim.seasons[name]["wind_v"], dtype=float))
                      for name in SEASONS},
            "seconds": round(time.perf_counter() - started, 2),
            "window_cells": int(inside.sum())}


# ---------------------------------------------------------------------------
# The preview on the region's own ground
# ---------------------------------------------------------------------------

#: The preview is worked out on the region's finest simulated step no wider
#: than this many cells (its climate is solved there; finer steps are drawn).
PREVIEW_CELLS = 640
#: Pixels across the preview's pictures, on their longer side.
PICTURE_PX = 360


def _bilinear(grid, field: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """``field`` on the host grid read between its cell centres, wrapping east-west."""
    fr = (90.0 - lat) / 180.0 * grid.h - 0.5
    fc = ((lon + 180.0) % 360.0) / 360.0 * grid.w - 0.5
    r0 = np.clip(np.floor(fr).astype(int), 0, grid.h - 2)
    tr = np.clip(fr - r0, 0.0, 1.0)
    c0 = np.floor(fc).astype(int)
    tc = fc - c0
    c0 %= grid.w
    c1 = (c0 + 1) % grid.w
    f = np.asarray(field, dtype=float)
    top = f[r0, c0] * (1 - tc) + f[r0, c1] * tc
    bottom = f[r0 + 1, c0] * (1 - tc) + f[r0 + 1, c1] * tc
    return top * (1 - tr) + bottom * tr


def _lift(surface: np.ndarray, u: np.ndarray, v: np.ndarray, cell_km: float) -> np.ndarray:
    """The region tiles' orographic factor (world/continent_climate.py
    ``tile_climate``): windward slopes lifted, lee slopes dried."""
    from . import downscale as ds
    speed = np.maximum(np.hypot(u, v), 1e-6)
    grad_y, grad_x = np.gradient(surface)
    ascent = (grad_x * u - grad_y * v) / (cell_km * 1000.0) / speed
    lift = np.clip(1.0 + ascent * ds.OROGRAPHIC_GAIN_PER_M * 1000.0,
                   ds.RAIN_SHADOW_MIN, ds.OROGRAPHIC_MAX)
    return np.where(speed > 1e-3, lift, 1.0)


def preview_step(steps):
    """The step the preview is worked out on (:data:`PREVIEW_CELLS`)."""
    simulated = [sf for sf in steps if sf.kind == "simulated"] or list(steps[:1])
    fitting = [sf for sf in simulated if max(sf.frame.w, sf.frame.h) <= PREVIEW_CELLS]
    return fitting[-1] if fitting else simulated[0]


def region_rain(world_dir: str, rid: str, level: str, grid, host: Mapping[str, Any],
                value: Sequence[float], sea_level: float = 0.0) -> Dict[str, Any]:
    """The region's saved and what-if rain (mm/year) on its preview step.

    Each season's saved fine rain is re-shaped by the orographic rule its
    tiles were built with, turned from the saved wind to the typed one, and
    scaled so the fine cells under each host cell keep the host's what-if
    change (the factors read smoothly between host cells, so no host cell's
    square shows)."""
    from .region_generation import level_fields
    from .region_views import _plan
    plan, _record = _plan(world_dir, rid, level)
    sf = preview_step(plan["steps"])
    frame = sf.frame
    names = ["elevation", "land", "precip_annual", *(f"season_{s}_precip_mm" for s in SEASONS)]
    fields = level_fields(world_dir, rid, level, names, step=sf.step, plan=plan)
    rows, cols = np.arange(frame.h), np.arange(frame.w)
    x = frame.x_min_km + (cols + 0.5) * frame.cell_km
    y = frame.y_max_km - (rows + 0.5) * frame.cell_km
    lat, lon = (np.asarray(a, dtype=float) for a in frame.inverse_km(*np.meshgrid(x, y)))
    z = np.asarray(fields["elevation"], dtype=float)
    surface = np.maximum(z, sea_level)
    held = _bilinear(grid, weight(grid, value), lat, lon)
    wu, wv = vector(value[0], value[1])
    # Host cell of each fine cell, for the means kept under it.
    hr = np.clip(((90.0 - lat) / 180.0 * grid.h).astype(int), 0, grid.h - 1)
    hc = (((lon + 180.0) % 360.0) / 360.0 * grid.w).astype(int) % grid.w
    cell = (hr * grid.w + hc).ravel()
    weights = np.asarray(host["weights"], dtype=float)
    weights = weights / max(float(weights.sum()), 1e-12)
    saved_total = np.zeros(z.shape)
    whatif_total = np.zeros(z.shape)
    for k, season in enumerate(SEASONS):
        saved = np.maximum(np.asarray(fields[f"season_{season}_precip_mm"], dtype=float), 0.0)
        u0 = _bilinear(grid, host["winds"][season][0], lat, lon)
        v0 = _bilinear(grid, host["winds"][season][1], lat, lon)
        u1, v1 = u0 + held * (wu - u0), v0 + held * (wv - v0)
        shaped = saved * _lift(surface, u1, v1, frame.cell_km) / _lift(surface, u0, v0, frame.cell_km)
        # The orographic re-shaping moves rain inside a host cell; the host's
        # own change sets how much there is.
        count = np.bincount(cell, minlength=grid.h * grid.w)
        before = np.bincount(cell, saved.ravel(), minlength=grid.h * grid.w)
        after = np.bincount(cell, shaped.ravel(), minlength=grid.h * grid.w)
        keep = np.divide(before, after, out=np.ones_like(before), where=(after > 0) & (count > 0))
        factor = (keep.reshape(grid.h, grid.w)
                  * np.asarray(host["ratio"][season], dtype=float))
        # Host cells the region does not reach hold the ratio alone.
        factor = np.where(count.reshape(grid.h, grid.w) > 0, factor,
                          np.asarray(host["ratio"][season], dtype=float))
        whatif = shaped * _bilinear(grid, factor, lat, lon)
        saved_total += weights[k] * saved
        whatif_total += weights[k] * whatif
    # The saved year is the map's own; the what-if year moves it by the
    # seasons' change.
    annual = np.maximum(np.asarray(fields["precip_annual"], dtype=float), 0.0)
    change = np.divide(whatif_total, saved_total, out=np.ones_like(saved_total),
                       where=saved_total > 1e-6)
    land = np.asarray(fields["land"], dtype=bool) if "land" in fields else z > sea_level
    return {"step": sf.step, "cell_km": float(frame.cell_km), "elevation": z, "land": land,
            "saved": annual, "whatif": annual * change, "lat": lat, "lon": lon,
            "host_cell": cell.reshape(z.shape)}


# ---------------------------------------------------------------------------
# The preview as the panel shows it
# ---------------------------------------------------------------------------

#: The change map's ends: rain halved (blue is wetter, brown drier) or doubled.
CHANGE_RANGE = 2.0
#: Slopes steeper than this (rise per run, on the preview's smoothed ground)
#: are counted as facing the wind or in its lee.
SLOPE_MIN = 0.01
#: Previews kept, and saved ground kept (one world at a time).
_PREVIEWS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_PREVIEWS_KEPT = 8
_GROUND: Dict[str, Any] = {}
_LOCK = threading.Lock()


def region_record(world_dir: str) -> Dict[str, Any]:
    """The region a region world opens on; WhatIfWindError on any other world."""
    from .manifest import load_manifest, read_json
    import os
    manifest = load_manifest(world_dir) or {}
    record = manifest.get("region_world") or {}
    if not record or record.get("stage") != "region" or not record.get("region"):
        raise WhatIfWindError(Text("A what-if wind is made on a region world’s own region."))
    if record.get("disc") or record.get("shape") in ("disc", "flat"):
        raise WhatIfWindError(Text("A what-if wind is made on a region of a round planet."))
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if str(saved.get("world_shape") or "globe") != "globe":
        raise WhatIfWindError(Text("A what-if wind is made on a region of a round planet."))
    size = record.get("size") or {}
    if not (record.get("centre") and size.get("width_km") and size.get("height_km")):
        raise WhatIfWindError(Text("This region world does not record where its region lies."))
    return record


def _stamp(world_dir: str) -> tuple:
    import os
    from .stage_checkpoint import TERRAIN_DATA_NAME, cache_dir
    path = os.path.join(cache_dir(world_dir), TERRAIN_DATA_NAME)
    try:
        info = os.stat(path)
    except OSError:
        raise WhatIfWindError(Text("This world has no saved climate to solve again; rebuild it once.")) from None
    return (os.path.realpath(world_dir), info.st_mtime_ns, info.st_size)


def _ground(world_dir: str):
    stamp = _stamp(world_dir)
    with _LOCK:
        if _GROUND.get("stamp") == stamp:
            return _GROUND["ctx"], _GROUND["terrain"], stamp
    ctx, terrain = saved_ground(world_dir)
    with _LOCK:
        _GROUND.clear()
        _GROUND.update(stamp=stamp, ctx=ctx, terrain=terrain)
    return ctx, terrain, stamp


def _png(rgb: np.ndarray, size: Tuple[int, int]) -> str:
    import base64
    import io
    from PIL import Image
    image = Image.fromarray(np.clip(np.round(rgb), 0, 255).astype(np.uint8), "RGB")
    image = image.resize(size, Image.BOX if image.width > size[0] else Image.BILINEAR)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=6)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _change_rgb(ratio: np.ndarray, land: np.ndarray, shade: np.ndarray) -> np.ndarray:
    """Drier brown, unchanged pale, wetter blue, on a log scale to x2 / x0.5."""
    t = np.clip(np.log(np.maximum(ratio, 1e-6)) / math.log(CHANGE_RANGE), -1.0, 1.0)[..., None]
    pale = np.array([244.0, 243.0, 239.0])
    wet = np.array([37.0, 99.0, 168.0])
    dry = np.array([166.0, 97.0, 38.0])
    rgb = np.where(t >= 0, pale + (wet - pale) * t, pale + (dry - pale) * (-t))
    lit = (0.78 + 0.3 * shade)[..., None]
    return np.where(land[..., None], rgb * lit, np.array([206.0, 214.0, 222.0]))


def _sides(z: np.ndarray, land: np.ndarray, cell_km: float, from_deg: float):
    """Slopes facing the typed wind and slopes in its lee, on smoothed ground."""
    r = 4
    padded = np.pad(z, r, mode="edge")
    c = np.pad(np.cumsum(np.cumsum(padded, 0), 1), ((1, 0), (1, 0)))
    k = 2 * r + 1
    smooth = (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)
    gy, gx = np.gradient(smooth)
    gn = -gy  # rows run south
    tu, tv = vector(from_deg, 1.0)
    climb = gx * tu + gn * tv
    steep = land & (np.hypot(gx, gn) / (cell_km * 1000.0) > SLOPE_MIN)
    return steep & (climb > 0), steep & (climb < 0)


def preview(world_dir: str, direction: Any, speed: Any = None) -> Dict[str, Any]:
    """The region's rain under a typed wind, as the panel shows it. Writes nothing."""
    from . import continent_views as cv
    record = region_record(world_dir)
    from_deg, speed_ms = parse_direction(direction), clean_speed(speed)
    value = setting(from_deg, speed_ms, record)
    started = time.perf_counter()
    ctx, terrain, stamp = _ground(world_dir)
    key = (stamp, value)
    with _LOCK:
        if key in _PREVIEWS:
            _PREVIEWS.move_to_end(key)
            return {**_PREVIEWS[key], "cached": True}
    load_s = time.perf_counter() - started
    host = host_rain(ctx, terrain, value)
    region_started = time.perf_counter()
    sea = float(getattr(ctx.cfg, "sea_level_m", 0.0))
    rain = region_rain(world_dir, record["region"], record["level"], ctx.grid, host, value, sea)
    z, land = rain["elevation"], rain["land"]
    shade = cv.hill_shade(np.maximum(z, sea), rain["cell_km"])
    h, w = z.shape
    scale = PICTURE_PX / max(h, w)
    size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))

    def picture(values):
        return _png(cv.colour("precipitation", {"precip_annual": values, "elevation": z}, land,
                              shade), size)

    ratio = np.divide(rain["whatif"], rain["saved"], out=np.ones_like(rain["saved"]),
                      where=rain["saved"] > 1e-6)
    windward, lee = _sides(z, land, rain["cell_km"], from_deg)

    def mean(values, mask):
        return round(float(values[mask].mean()), 1) if mask.any() else None

    present = tuple(getattr(ctx.cfg, "region_wind", ()) or ())
    out = {
        "what_if": True,
        "wind": describe(value),
        "present_wind": describe(present) if present else None,
        "region": record["region"], "level": record["level"],
        "step_cell_km": round(rain["cell_km"], 3),
        "rain_mm": {
            "saved": mean(rain["saved"], land), "what_if": mean(rain["whatif"], land),
            "saved_windward": mean(rain["saved"], windward), "saved_lee": mean(rain["saved"], lee),
            "what_if_windward": mean(rain["whatif"], windward),
            "what_if_lee": mean(rain["whatif"], lee),
        },
        "land_share_wetter": round(float((ratio[land] > 1.05).mean()), 3) if land.any() else 0.0,
        "land_share_drier": round(float((ratio[land] < 0.95).mean()), 3) if land.any() else 0.0,
        "pictures": {"saved": picture(rain["saved"]), "what_if": picture(rain["whatif"]),
                     "change": _png(_change_rgb(ratio, land, shade), size)},
        "seconds": {"saved_ground": round(load_s, 2), "planet": host["seconds"],
                    "region": round(time.perf_counter() - region_started, 2),
                    "total": round(time.perf_counter() - started, 2)},
        "window_cells": host["window_cells"],
        "setting": list(value),
    }
    with _LOCK:
        _PREVIEWS[key] = out
        while len(_PREVIEWS) > _PREVIEWS_KEPT:
            _PREVIEWS.popitem(last=False)
    return out
