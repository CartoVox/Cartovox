"""Unified Ringworld World Map slope-cell rebuild, post-grain canyon erosion,
and auto-fed submap / Empire Builder adaptive terrain mesh.

Runs the Fritsch-Carlson monotone PCHIP XY slope-to-cell-size curve directly
on the Ringworld **World Map** (on the world's own saved macro grid, so its
continents stay where they are, cascading sparse 64x64 software micro-patches
down to a 32nd of a cell or finer), strictly separating terrain generation
from fluvial carving:

1. Clean un-eroded macro tectonic relief (``flat_world.prepare_ground`` +
   saved sculpt/edits + ``settle_hollows`` + strict 1-cell upland pit cap +
   gentle binomial de-staircase) -> zero artificial craters.
2. Stage-1 sparse adaptive slope-grain & Euclidean-SDF shoreline patches
   (``world_steep/<per>/<cy>-<cx>.npz``) with sub-Nyquist slope-aligned ridge
   folds, convex ``-Hessian`` spine lift, smooth binomial high-pass conservation
   (no 2x2 block-locking), cylindrical ``wrap_x`` halo handling, and 1-cell
   upland pit guards.
3. Stage-2 post-grain hydrology & wandering vector river splines
   (``flat_sun`` + ``flat_climate`` + ``flat_atlas.river_reaches`` +
   ``river_course.courses_for_reaches``) -> dynamic plateau canyon promotion
   (evaluating the XY curve on incised canyon wall slopes) -> tapered incisions and
   side ravines in the detail tiers. The saved routing surface stays fixed
   so the rivers the map computes later follow those same bends.
4. Stage-3 full World re-simulation (``flat_climate`` with
   ``authored_ground=True``, ``flat_ground``, ``flat_regions``,
   ``flat_peoples`` keeping surviving places, ``flat_publish``, ``flat_atlas``,
   ``draw_maps``) into out-of-tree staging, then atomic swap with
   ``world_slope_prev`` for instant (< 50 ms) bidirectional A/B rollback.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import threading
import time
from collections import OrderedDict
from dataclasses import replace
from functools import lru_cache
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import continent_slope_detail as csd
from .ui_text import Text
from .windows_safe import replace_file

RECORD_NAME = "world_slope_detail.json"
STEEP_DIR_NAME = "world_steep"
PREV_META_NAME = "previous_world_meta.json"
SCHEMA_VERSION = 1

STEEP_PERS: Tuple[int, ...] = (2, 4, 8, 16, 32, 64)
OVERRIDE_CHOICES_PER: Tuple[int, ...] = (4, 8, 16, 32, 64)
SHORELINE_CHOICES_PER: Tuple[int, ...] = (4, 8, 16, 32)
RIVER_CHOICES_PER: Tuple[int, ...] = (4, 8, 16, 32)

PATCH_CELLS = 64
PARENT_PATCH_CELLS = PATCH_CELLS // 2
CHUNK_CELLS = 512
PARENT_HALO = 6

RIM_WALL_M = 9000.0
DEFAULT_WORLD_BUDGET_BYTES = 1536 * 1024 ** 2
# Measured on 64² patches at 2..32x on a 624x104 ring (seed 4242).
# Includes the first routing octave, shoreline work, incision and packing.
# The world loop is serial, irrespective of the continent worker setting.
PATCH_SECONDS = {2: .0105, 4: .0036, 8: .0029, 16: .0020, 32: .0019, 64: .0019}
WORLD_SLOPE_GROWTH = 1.10
STEEP_BYTES_PER_CELL = 1.90  # quantised heights + masks, deflated
BYTES_PER_ACTIVE_PATCH_RAM = 26 * 1024  # float32 bed, two masks, array/index overhead
DEFAULT_TARGET_SECONDS = 25.0
WORLD_SEED_SALT = 0x5109E7

#: Where the rebuild stages its new world and keeps the one it replaced, inside
#: the world folder: a derived cache (world/storage.py CACHE_DIRS), so a
#: project backup skips it, Storage can reclaim it, and a rename into the
#: world never crosses a volume (Windows libraries on another drive).
WORK_DIR_NAME = ".slope-detail"
#: Never copied into the staging folder: caches, history, built pictures the
#: rebuild draws again, and the slope grain itself (written fresh).
_STAGE_SKIP_DIRS = frozenset({WORK_DIR_NAME, STEEP_DIR_NAME, "plates", "renders", "exports",
                              "previews", "projections", "continents"})

_LOCK = threading.RLock()
_STATES: "OrderedDict[str, Tuple[tuple, Optional[Dict[str, Any]]]]" = OrderedDict()
_PREVIEW_CACHE: "OrderedDict[str, Tuple[tuple, Dict[str, Any]]]" = OrderedDict()
_CHUNK_CACHE: "OrderedDict[str, Dict[str, np.ndarray]]" = OrderedDict()
_CHUNK_CACHE_MAX = 48


# ---------------------------------------------------------------------------
# Guardrails & out-of-tree staging / rollback paths
# ---------------------------------------------------------------------------

def is_supported_world(world_dir: str) -> bool:
    """A single flat, torus or ring sheet in its own folder. A ring system's
    sheets live in sub-folders and are rebuilt through the system, as every
    other flat rebuild refuses them (studio_routes/flat_world_edits.py)."""
    from .ring_system import is_ring_system
    return csd.is_supported_world(world_dir) and not is_ring_system(world_dir)


def require_supported_world(world_dir: str) -> None:
    if not is_supported_world(world_dir):
        raise ValueError(Text("The Slope Detail Curve works on flat worlds, doughnut worlds and single ringworlds."))


def work_dir(world_dir: str) -> str:
    return os.path.join(world_dir, WORK_DIR_NAME)


def world_staging_dir(world_dir: str) -> str:
    return os.path.join(work_dir(world_dir), "staging")


def world_previous_dir(world_dir: str) -> str:
    return os.path.join(work_dir(world_dir), "previous")


def record_path(world_dir: str) -> str:
    return os.path.join(world_dir, RECORD_NAME)


def steep_root(base_dir: str) -> str:
    return os.path.join(base_dir, STEEP_DIR_NAME)


def steep_level_name(per: int) -> str:
    return f"steep_{int(per)}"


def _load_cfg_and_dict(world_dir: str) -> Tuple[Any, Dict[str, Any]]:
    from .config import load_saved_config
    from .manifest import read_json
    cfg_dict = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(cfg_dict)
    return replace(cfg, out_dir=world_dir), cfg_dict


def _macro_target_config(cfg: Any, cfg_dict: Mapping[str, Any], hw: Mapping[str, Any]) -> Tuple[Any, Any]:
    """Return ``(cfg, grid)``: the world's own saved grid, always.

    The fork raised a coarse world's grid to ~8.8 km cells before the
    rebuild. Plates are seeded per grid, so that drew different continents
    (measured on a 12 000 x 2 000 km ring: 624x104 -> 1362x227 cells and
    new coasts everywhere), and every pin, label and place-keyed author
    edit landed on other ground. The finer ground is the sparse tiers'
    job; the macro grid stays the one the author built."""
    from .planar_grid import planar_grid_for

    return cfg, planar_grid_for(cfg)


def _hardware_profile(world_dir: str, macro_cell_km: Optional[float] = None) -> Dict[str, Any]:
    from . import performance as perf
    from .job_costs import machine_room

    saved = perf.read()
    raw_cpus = int(os.cpu_count() or 1)
    cores = int(saved.get("build_cores") or raw_cpus)
    pace = str(saved.get("map_pace") or "adaptive")
    avail_ram, total_ram = machine_room(reclaim=False)
    try:
        disk_free = int(shutil.disk_usage(world_dir).free)
    except OSError:
        disk_free = 0
    avail_gib = avail_ram / (1024 ** 3) if avail_ram else 0.0
    if pace == "quiet" or cores <= 4 or (total_ram > 0 and avail_gib < 6.0):
        auto_max_per = 8
        tier = "low"
    elif cores <= 8 or (total_ram > 0 and avail_gib < 15.0):
        auto_max_per = 16
        tier = "balanced"
    else:
        auto_max_per = 32
        tier = "high"

    choices = []
    if macro_cell_km is not None and macro_cell_km > 0:
        for per in OVERRIDE_CHOICES_PER:
            choices.append({
                "per": int(per),
                "cell_km": round(float(macro_cell_km) / per, 6),
                "is_auto": per == auto_max_per,
                "is_override": per > auto_max_per,
            })

    return {
        "cores": cores,
        "total_cores": raw_cpus,
        "workers": csd._build_workers(cores, pace),
        "pace": pace,
        "tier": tier,
        "avail_ram_bytes": int(avail_ram),
        "total_ram_bytes": int(total_ram),
        "free_disk_bytes": disk_free,
        "auto_max_per": int(auto_max_per),
        "auto_min_cell_km": round(float(macro_cell_km) / auto_max_per, 6) if macro_cell_km else None,
        "override_choices_per": list(OVERRIDE_CHOICES_PER),
        "override_choices": choices,
    }


def _compute_sdf_wrapped(mask: np.ndarray, *, wrap_x: bool = False,
                         wrap_y: bool = False, clamp: float = 8.0) -> np.ndarray:
    """Zero-overshoot Euclidean SDF with cylindrical/toroidal wrap padding."""
    m = np.asarray(mask, dtype=bool)
    px = min(int(math.ceil(clamp)) + 2, m.shape[1]) if wrap_x and m.shape[1] > 1 else 0
    py = min(int(math.ceil(clamp)) + 2, m.shape[0]) if wrap_y and m.shape[0] > 1 else 0
    if not (px or py):
        return csd._compute_sdf(m, clamp=clamp)
    mode_x = "wrap" if px else "edge"
    padded = np.pad(m, ((0, 0), (px, px)), mode=mode_x) if px else m
    if py:
        padded = np.pad(padded, ((py, py), (0, 0)), mode="wrap")
    sdf = csd._compute_sdf(padded, clamp=clamp)
    sy = slice(py, py + m.shape[0]) if py else slice(None)
    sx = slice(px, px + m.shape[1]) if px else slice(None)
    return np.ascontiguousarray(sdf[sy, sx], dtype=np.float32)


def _cap_one_cell_upland_pits(elev: np.ndarray, land: np.ndarray,
                              keep_mask: Optional[np.ndarray],
                              sea_level_m: float, *,
                              wrap_x: bool = False, wrap_y: bool = False,
                              passes: int = 3) -> np.ndarray:
    """Cap strict 1-cell closed upland pits to their lowest 8-neighbor.
    Never dams any valley, channel, lake basin, or sub-sea-level hollow."""
    z = np.asarray(elev, dtype=np.float32).copy()
    h, w = z.shape
    if h < 3 or w < 3:
        return z
    eligible = np.asarray(land, dtype=bool) & (z > sea_level_m + 5.0)
    if keep_mask is not None:
        eligible &= ~np.asarray(keep_mask, dtype=bool)
    eligible &= (z - sea_level_m) <= RIM_WALL_M
    if not eligible.any():
        return z
    for _ in range(passes):
        py_m = "wrap" if wrap_y else "edge"
        px_m = "wrap" if wrap_x else "edge"
        pad = np.pad(z, ((1, 1), (0, 0)), mode=py_m)
        pad = np.pad(pad, ((0, 0), (1, 1)), mode=px_m)
        min_nb = np.full((h, w), np.inf, dtype=np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                np.minimum(min_nb, pad[1 + dy:1 + dy + h, 1 + dx:1 + dx + w], out=min_nb)
        pits = eligible & (z < min_nb)
        if not pits.any():
            break
        z = np.where(pits, min_nb, z).astype(np.float32)
    return z


def _soften_wrapped(arr: np.ndarray, passes: int, *,
                    wrap_x: bool = False, wrap_y: bool = False) -> np.ndarray:
    """Binomial (1, 2, 1) smoothing honoring cylindrical/toroidal sheet wrapping."""
    out = np.asarray(arr, dtype=np.float32)
    h, w = out.shape
    for _ in range(passes):
        if wrap_x and w > 1:
            out = (np.roll(out, 1, axis=1) + 2.0 * out + np.roll(out, -1, axis=1)) * np.float32(0.25)
        else:
            p = np.pad(out, ((0, 0), (1, 1)), mode="edge")
            out = (p[:, :-2] + 2.0 * out + p[:, 2:]) * np.float32(0.25)
        if wrap_y and h > 1:
            out = (np.roll(out, 1, axis=0) + 2.0 * out + np.roll(out, -1, axis=0)) * np.float32(0.25)
        else:
            p = np.pad(out, ((1, 1), (0, 0)), mode="edge")
            out = (p[:-2, :] + 2.0 * out + p[2:, :]) * np.float32(0.25)
    return out


def _bilinear_sample_wrapped(arr: np.ndarray, rows: np.ndarray, cols: np.ndarray,
                             *, wrap_x: bool = False, wrap_y: bool = False) -> np.ndarray:
    h, w = arr.shape
    r = np.asarray(rows, dtype=np.float64)
    c = np.asarray(cols, dtype=np.float64)
    if wrap_y and h > 1:
        r = np.mod(r, h)
        r0 = np.floor(r).astype(np.int64) % h
        r1 = (r0 + 1) % h
        fr = r - np.floor(r)
    else:
        r = np.clip(r, 0.0, max(0.0, h - 1.0))
        r0 = np.minimum(np.floor(r).astype(np.int64), max(0, h - 1))
        r1 = np.minimum(r0 + 1, max(0, h - 1))
        fr = r - r0
    if wrap_x and w > 1:
        c = np.mod(c, w)
        c0 = np.floor(c).astype(np.int64) % w
        c1 = (c0 + 1) % w
        fc = c - np.floor(c)
    else:
        c = np.clip(c, 0.0, max(0.0, w - 1.0))
        c0 = np.minimum(np.floor(c).astype(np.int64), max(0, w - 1))
        c1 = np.minimum(c0 + 1, max(0, w - 1))
        fc = c - c0
    a = arr[r0, c0] * (1.0 - fc) + arr[r0, c1] * fc
    b = arr[r1, c0] * (1.0 - fc) + arr[r1, c1] * fc
    return a * (1.0 - fr) + b * fr


def _steepest_slope_wrapped(elev: np.ndarray, cell_km: float, *,
                            wrap_x: bool = False, wrap_y: bool = False) -> np.ndarray:
    z = np.asarray(elev, dtype=np.float32)
    h, w = z.shape
    if h < 2 or w < 2:
        return np.zeros((h, w), dtype=np.float32)
    cm = np.float32(max(float(cell_km) * 1000.0, 1.0))
    diag = np.float32(math.sqrt(2.0)) * cm
    pad = np.pad(z, ((1, 1), (0, 0)), mode="wrap" if wrap_y else "edge")
    pad = np.pad(pad, ((0, 0), (1, 1)), mode="wrap" if wrap_x else "edge")
    max_grad = np.zeros((h, w), dtype=np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            dist = diag if (dy != 0 and dx != 0) else cm
            diff = np.abs(z - pad[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]) / dist
            np.maximum(max_grad, diff, out=max_grad)
    return np.rad2deg(np.arctan(max_grad)).astype(np.float32)


def _coast_mask_wrapped(mask: np.ndarray, *, wrap_x: bool = False, wrap_y: bool = False) -> np.ndarray:
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape
    if h < 2 or w < 2:
        return np.zeros_like(m)
    pad = np.pad(m, ((1, 1), (0, 0)), mode="wrap" if wrap_y else "edge")
    pad = np.pad(pad, ((0, 0), (1, 1)), mode="wrap" if wrap_x else "edge")
    out = np.zeros_like(m)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            out |= pad[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] != m
    return out


# ---------------------------------------------------------------------------
# Fast profile & cost estimator (cached in memory for responsive curve drags)
# ---------------------------------------------------------------------------

def _preview_inputs(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    real_dir = os.path.realpath(world_dir)
    wd_path = os.path.join(real_dir, "world_data.npz")
    cfg_path = os.path.join(real_dir, "world_config.json")
    try:
        stamps = (
            os.stat(wd_path).st_mtime_ns if os.path.isfile(wd_path) else 0,
            os.stat(cfg_path).st_mtime_ns if os.path.isfile(cfg_path) else 0,
        )
    except OSError:
        stamps = (0, 0)
    with _LOCK:
        hit = _PREVIEW_CACHE.get(real_dir)
        if hit and hit[0] == stamps:
            _PREVIEW_CACHE.move_to_end(real_dir)
            return hit[1]

    cfg, cfg_dict = _load_cfg_and_dict(real_dir)
    hw_probe = _hardware_profile(real_dir)
    cfg_scaled, grid = _macro_target_config(cfg, cfg_dict, hw_probe)
    sea_level = float(getattr(cfg, "sea_level_m", 0.0) or 0.0)
    if os.path.isfile(wd_path):
        with np.load(wd_path, allow_pickle=False) as wd:
            raw_elev = np.asarray(wd["elevation"], dtype=np.float32)
            raw_land = np.asarray(wd["land"], dtype=bool)
            raw_riv = np.asarray(wd["is_river"], dtype=bool) if "is_river" in wd.files else np.zeros_like(raw_land)
            raw_lake = np.asarray(wd["lake"], dtype=bool) if "lake" in wd.files else np.zeros_like(raw_land)
    else:
        raise FileNotFoundError(Text("Build the world map before using the Slope Detail Curve."))

    if raw_elev.shape != (grid.h, grid.w):
        rr = np.linspace(0.0, raw_elev.shape[0] - 1.0, grid.h, dtype=np.float64)[:, None]
        cc = np.linspace(0.0, raw_elev.shape[1] - 1.0, grid.w, dtype=np.float64)[None, :]
        elev = _bilinear_sample_wrapped(raw_elev, rr, cc, wrap_x=grid.wraps, wrap_y=grid.wraps_y).astype(np.float32)
        land_sdf = _compute_sdf_wrapped(raw_land, wrap_x=grid.wraps, wrap_y=grid.wraps_y, clamp=4.0)
        land = _bilinear_sample_wrapped(land_sdf, rr, cc, wrap_x=grid.wraps, wrap_y=grid.wraps_y) > 0.0
        # Upsample river corridor preview mask cleanly via nearest-neighbor.
        ri = np.clip(np.rint(rr).astype(np.int64), 0, raw_riv.shape[0] - 1)
        ci = np.clip(np.rint(cc).astype(np.int64), 0, raw_riv.shape[1] - 1)
        river = raw_riv[ri, ci] & land
        lake = raw_lake[ri, ci] & land
    else:
        elev, land, river, lake = raw_elev, raw_land, raw_riv, raw_lake

    valid = csd._land_valid_mask(elev, land, sea_level)
    slope = _steepest_slope_wrapped(elev, grid.cell_km, wrap_x=grid.wraps, wrap_y=grid.wraps_y)
    coast = _coast_mask_wrapped(land, wrap_x=grid.wraps, wrap_y=grid.wraps_y) | _coast_mask_wrapped(lake, wrap_x=grid.wraps, wrap_y=grid.wraps_y)
    summary = read_json(os.path.join(real_dir, "flat_world.json"), {}) or {}
    payload = {
        "timings": summary.get("timings_s") if isinstance(summary, Mapping) else None,
        "cfg": cfg_scaled,
        "cfg_dict": cfg_dict,
        "grid": grid,
        "macro_cell_km": float(grid.cell_km),
        "sea_level_m": sea_level,
        "valid": valid,
        "slope": slope,
        "coast": coast,
        "river": river,
    }
    with _LOCK:
        _PREVIEW_CACHE[real_dir] = (stamps, payload)
        _PREVIEW_CACHE.move_to_end(real_dir)
        while len(_PREVIEW_CACHE) > 4:
            _PREVIEW_CACHE.popitem(last=False)
    return payload


def _folder_bytes(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def previous_world_info(world_dir: str) -> Dict[str, Any]:
    """The kept previous version: whether it can still be swapped back (the
    world has not been rebuilt some other way since) and what it holds."""
    from .manifest import read_json
    prev = world_previous_dir(world_dir)
    meta = read_json(os.path.join(prev, PREV_META_NAME), {}) or {}
    if (not os.path.isdir(prev) or not meta.get("entries")
            or meta.get("live") != _live_stamp(world_dir)):
        return {"exists": False, "disk_bytes": 0, "timestamp": None, "finest_cell_km": None,
                "kept_bytes": 0}
    return {
        "exists": True,
        "disk_bytes": int(meta.get("disk_bytes") or 0),
        "kept_bytes": _folder_bytes(prev),
        "timestamp": meta.get("timestamp"),
        "finest_cell_km": meta.get("finest_cell_km"),
        "slope_curve_active": bool(meta.get("slope_curve_active")),
    }


def _world_cost(cells, tiers, resident, timings=None, climate_seconds=None):
    """Flat simulation + publishing and the serial patch passes.

    The 255×64 and 624×104 builds spent 5.6 and 10.5 s outside the
    patches. Peak RSS includes Studio's already resident code and maps.
    Only the extra working set has to fit in currently available RAM.
    """
    seconds = 4.0 + cells * .000100
    # Moisture convergence can cost seconds even on a small sheet. Reuse
    # its own measured solve. On a slope rebuild the flat build charges
    # the entire terrain callback to climate, so replace that interval
    # with only the timed simulation and price the new curve separately.
    if isinstance(timings, Mapping):
        try:
            base = float(timings["total"])
            if not timings.get("climate_parts"):
                base += float(climate_seconds) - float(timings["climate"])
            # Fall back for missing timings or a build on a very different machine.
            if .5 * seconds <= base <= 3 * seconds:
                seconds = base + cells * .000012
        except (KeyError, TypeError, ValueError, OverflowError):
            pass
    patch_ram = 0
    for tier in tiers:
        seconds += tier["patches"] * PATCH_SECONDS[tier["per"]]
        patch_ram += tier["patches"] * BYTES_PER_ACTIVE_PATCH_RAM
    working = 80_000_000 + cells * 3800 + patch_ram
    peak = max(150_000_000, resident) + working
    return round(seconds, 2), peak, peak - resident


def _estimate_world_from_preview(world_dir: str, inp: Mapping[str, Any],
                                 config: Mapping[str, Any], hw: Mapping[str, Any],
                                 budget_bytes: int) -> Dict[str, Any]:
    grid = inp["grid"]
    std_cell_km = float(inp["macro_cell_km"])
    max_per = int(config.get("max_per") or hw["auto_max_per"])
    if max_per not in STEEP_PERS:
        max_per = int(hw["auto_max_per"])
    min_cell_km = std_cell_km / max_per
    knots = csd.clean_knots(config.get("knots"), std_cell_km, min_cell_km)
    shoreline_enabled = bool(config.get("shoreline_enabled", True))
    shoreline_per = int(config.get("shoreline_per") or 8)
    if shoreline_per not in SHORELINE_CHOICES_PER:
        shoreline_per = 8
    rivers_enabled = bool(config.get("rivers_enabled", True))
    rivers_per = int(config.get("rivers_per") or 8)
    if rivers_per not in RIVER_CHOICES_PER:
        rivers_per = 8

    valid = inp["valid"]
    slope = inp["slope"]
    coast = inp["coast"]
    river = inp["river"]
    max_oct = int(round(math.log2(max_per)))
    has_river = bool(rivers_enabled and river.any())

    tiers = []
    total_patches = 0
    total_cells = 0
    for k in range(1, max_oct + 1):
        per = 2 ** k
        cell_km = std_cell_km / per
        projected_slope = slope * (WORLD_SLOPE_GROWTH ** (k - 1))
        ell = csd.eval_pchip_log2(knots, projected_slope, std_cell_km, min_cell_km)
        active = valid & (ell > (k - 1) + 0.05)
        is_shore = shoreline_enabled and per <= shoreline_per
        is_riv = has_river and per <= rivers_per
        if is_shore:
            active |= coast
        if is_riv:
            active |= river
        patches = csd._grid_patch_coverage(active, PATCH_CELLS // per)
        active_cells = patches * PATCH_CELLS * PATCH_CELLS
        est_bytes = int(active_cells * STEEP_BYTES_PER_CELL)
        tiers.append({
            "level": steep_level_name(per),
            "per": per,
            "cell_km": round(cell_km, 6),
            "patches": int(patches),
            "active_cells": int(active_cells),
            "bytes": est_bytes,
            "shoreline": bool(is_shore),
            "rivers": bool(is_riv),
        })
        total_patches += patches
        total_cells += active_cells

    steep_disk_bytes = int(sum(t["bytes"] for t in tiers))
    from .process_memory import current_rss_bytes
    cells = grid.w * grid.h
    # The staged publication holds the world archives, lore, names and
    # maps as well as the grain. Compare like with like on subsequent runs.
    macro_sim_bytes = cells * 450
    est_disk = steep_disk_bytes + macro_sim_bytes
    cur_rec = read_record(world_dir)
    current_disk = macro_sim_bytes + int(cur_rec.get("disk_bytes") or 0)
    est_seconds, est_ram, additional = _world_cost(
        cells, tiers, current_rss_bytes(), inp.get("timings"), cur_rec.get("climate_seconds"))
    avail_ram = int(hw.get("avail_ram_bytes") or 0)
    return {
        "scope": "world",
        "max_per": max_per,
        "min_cell_km": round(min_cell_km, 6),
        "macro_cell_km": round(std_cell_km, 6),
        "macro_grid": [int(grid.w), int(grid.h)],
        "knots": knots,
        "shoreline_enabled": shoreline_enabled,
        "shoreline_per": shoreline_per,
        "rivers_enabled": rivers_enabled,
        "rivers_per": rivers_per,
        "keep_existing_base": False,
        "tiers": tiers,
        "total_patches": int(total_patches),
        "total_active_cells": int(total_cells),
        "estimated_bytes": int(est_disk),
        "steep_bytes": int(steep_disk_bytes),
        "base_bytes": int(macro_sim_bytes),
        "current_bytes": int(current_disk),
        "delta_bytes": int(est_disk - current_disk),
        "budget_bytes": int(budget_bytes),
        "peak_ram_bytes": est_ram,
        "estimated_seconds": est_seconds,
        "fits_memory": True if avail_ram <= 0 else (additional <= int(avail_ram * 0.85)),
        "fits_budget": est_disk <= int(budget_bytes),
        "previous": previous_world_info(world_dir),
    }


def read_record(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    rec = read_json(record_path(world_dir), None)
    return dict(rec) if isinstance(rec, Mapping) else {}


def world_profile(world_dir: str) -> Dict[str, Any]:
    """Full profile payload for ``GET /api/worlds/{id}/world-slope-curve``."""
    require_supported_world(world_dir)
    inp = _preview_inputs(world_dir)
    grid = inp["grid"]
    std_cell_km = float(inp["macro_cell_km"])
    hw = _hardware_profile(world_dir, std_cell_km)
    rec = read_record(world_dir)
    budget = int(rec.get("budget_bytes") or DEFAULT_WORLD_BUDGET_BYTES)

    valid_slopes = inp["slope"][inp["valid"]]
    edges = np.linspace(0.0, csd.SLOPE_MAX_DEG, csd.HIST_BINS + 1)
    hist_std, _ = np.histogram(np.clip(valid_slopes, 0.0, csd.SLOPE_MAX_DEG), bins=edges)
    hist_proj = hist_std.astype(np.float64).copy()
    fractal = csd.DEFAULT_FRACTAL_STEEP_FACTOR
    for k in (1, 2):
        h_k, _ = np.histogram(np.clip(valid_slopes * (fractal ** k), 0.0, csd.SLOPE_MAX_DEG), bins=edges)
        hist_proj = np.maximum(hist_proj, h_k * (0.45 ** k))

    saved_curve = rec.get("slope_curve")
    if isinstance(saved_curve, Mapping) and saved_curve.get("knots"):
        active_config = dict(saved_curve)
    else:
        max_per = int(hw["auto_max_per"])
        knots = csd.auto_fit_knots(
            std_cell_km, max_per, inp["slope"], inp["valid"], inp["coast"],
            hw, budget, shoreline_enabled=True, shoreline_per=8,
            fractal_factor=fractal, target_seconds=DEFAULT_TARGET_SECONDS,
        )
        active_config = {
            "knots": knots,
            "max_per": max_per,
            "shoreline_enabled": True,
            "shoreline_per": 8,
            "rivers_enabled": True,
            "rivers_per": 8,
            "keep_existing_base": False,
        }

    estimate = _estimate_world_from_preview(world_dir, inp, active_config, hw, budget)
    levels_summary: Dict[str, Any] = {}
    for lname, row in (rec.get("levels") or {}).items():
        tiles = row.get("tiles") or {}
        levels_summary[lname] = {
            "cell_km": round(float(row.get("cell_km") or 0.0), 6),
            "per_standard": int(row.get("factor") or 1),
            "tiles": int(sum(int(t.get("patches") or 1) for t in tiles.values())),
            "chunks": len(tiles),
            "bytes": int(sum(int(t.get("bytes") or 0) for t in tiles.values())),
        }

    active = state(world_dir) is not None
    previous = previous_world_info(world_dir)
    status = "current" if active else ("stale" if rec.get("stale") or rec.get("slope_curve_active") else "none")
    return {
        "supported": True,
        "scope": "world",
        "continent": 0,
        "std_cell_km": round(std_cell_km, 6),
        "frame": {"width": int(grid.w), "height": int(grid.h), "cell_km": round(std_cell_km, 6)},
        "hardware": hw,
        "fractal_steep_factor": round(fractal, 4),
        "histogram": {
            "min_deg": 0.0,
            "max_deg": csd.SLOPE_MAX_DEG,
            "step_deg": csd.HIST_STEP_DEG,
            "bins": [int(v) for v in hist_std.tolist()],
            "projected": [round(float(v), 2) for v in hist_proj.tolist()],
        },
        "shoreline_choices": [
            {"per": int(p), "cell_km": round(std_cell_km / p, 6)} for p in SHORELINE_CHOICES_PER
        ],
        "river_choices": [
            {"per": int(p), "cell_km": round(std_cell_km / p, 6)} for p in RIVER_CHOICES_PER
        ],
        "shoreline_patches": csd._sample_coast_patches(inp["coast"]),
        "curve": active_config,
        "estimate": estimate,
        "detail": {
            "status": status,
            "levels": levels_summary if active else {},
            "disk_bytes": int(rec.get("disk_bytes") or 0) if active else 0,
            "budget_bytes": budget,
            "slope_curve_active": active,
            "previous": previous,
        },
        "previous": previous,
    }


def estimate_world_curve(world_dir: str, config: Mapping[str, Any]) -> Dict[str, Any]:
    require_supported_world(world_dir)
    inp = _preview_inputs(world_dir)
    std_cell_km = float(inp["macro_cell_km"])
    hw = _hardware_profile(world_dir, std_cell_km)
    rec = read_record(world_dir)
    budget = int(rec.get("budget_bytes") or DEFAULT_WORLD_BUDGET_BYTES)
    fractal = csd.DEFAULT_FRACTAL_STEEP_FACTOR

    if config.get("action") == "auto_fit":
        max_per = int(config.get("max_per") or hw["auto_max_per"])
        if max_per not in STEEP_PERS:
            max_per = int(hw["auto_max_per"])
        shoreline_enabled = bool(config.get("shoreline_enabled", True))
        shoreline_per = int(config.get("shoreline_per") or 8)
        if shoreline_per not in SHORELINE_CHOICES_PER:
            shoreline_per = 8
        rivers_enabled = bool(config.get("rivers_enabled", True))
        rivers_per = int(config.get("rivers_per") or 8)
        if rivers_per not in RIVER_CHOICES_PER:
            rivers_per = 8
        target_seconds = float(config.get("target_seconds") or DEFAULT_TARGET_SECONDS)
        knots = csd.auto_fit_knots(
            std_cell_km, max_per, inp["slope"], inp["valid"], inp["coast"],
            hw, budget, shoreline_enabled=shoreline_enabled,
            shoreline_per=shoreline_per, fractal_factor=fractal,
            target_seconds=target_seconds,
        )
        cfg = {
            "knots": knots,
            "max_per": max_per,
            "shoreline_enabled": shoreline_enabled,
            "shoreline_per": shoreline_per,
            "rivers_enabled": rivers_enabled,
            "rivers_per": rivers_per,
            "keep_existing_base": False,
        }
        return {"curve": cfg, "estimate": _estimate_world_from_preview(world_dir, inp, cfg, hw, budget)}

    return {"estimate": _estimate_world_from_preview(world_dir, inp, config, hw, budget)}


# ---------------------------------------------------------------------------
# Sub-Nyquist crater-free 2x subdivision kernel (smooth conservation)
# ---------------------------------------------------------------------------

def _sheet_noise(y, x, frequency, seed, period):
    """Join the triangular noise across a wrapped axis over two wavelengths."""
    from .shaded_atlas import _tri_octave

    def blend(a, length):
        if not length:
            return None
        span = min(length, 2 / frequency)
        if a.max() < length - .5 - span:
            return None
        t = np.clip((a + .5 - length + span) / span, 0, 1).astype(np.float32)
        return t * t * (3 - 2 * t)

    h, w = period
    fx, fy = blend(x, w), blend(y, h)

    def row(r):
        value = _tri_octave(r, x, frequency, seed)
        if fx is not None:
            value += fx * (_tri_octave(r, x - w, frequency, seed) - value)
        return value

    result = row(y)
    if fy is not None:
        result += fy * (row(y - h) - result)
    return result


@lru_cache(maxsize=48)
def _subdivision_axis(length, halo):
    """Compose the linear prefilter and half-cell taps once per patch size.
    Each 64-cell patch needs the same height, gradient and Hessian operators.
    Applying them to the identity gives the three small 1D matrices."""
    from . import shaded_atlas as sa

    samples = np.arange(2 * (length - 2 * halo)) * .5 + halo - .25
    coeff = sa._prefilter_line(np.eye(length))
    return tuple(sum(weight[:, None] * coeff[index]
                     for index, weight in taps(samples, length))
                 for taps in (sa.bspline_taps, sa.bspline_taps_d1, sa.bspline_taps_d2))


def _refine_world_patch(
    p_elev: np.ndarray, p_land: np.ndarray, p_lake: np.ndarray,
    p_valid: np.ndarray, p_coast: np.ndarray,
    r0: int, c0: int, core_h: int, core_w: int,
    parent_cell_km: float, level_k: int, knots: Sequence[Sequence[float]],
    std_cell_km: float, min_cell_km: float,
    sea_level_m: float, seed: int,
    shoreline_enabled: bool, shoreline_per: int,
    std_land_sdf: np.ndarray,
    std_lake_sdf: Optional[np.ndarray],
    wrap_x: bool, wrap_y: bool,
    std_h: int, std_w: int,
    routing: bool = False,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Subdivide parent patch window by 2x using sub-Nyquist slope-aligned ridge
    folds, smooth 3-pass binomial high-pass conservation (zero 2x2 block-locking),
    zero-overshoot Euclidean SDF shorelines, and strict 1-cell upland pit guards."""
    from . import shaded_atlas as sa

    ph, pw = p_elev.shape
    halo_r = (ph - core_h) // 2
    halo_c = (pw - core_w) // 2
    per = 2 ** level_k
    sl_r = slice(halo_r, halo_r + core_h)
    sl_c = slice(halo_c, halo_c + core_w)

    gy_std = (r0 * 2 + np.arange(core_h * 2, dtype=np.float64) + 0.5) / float(per) - 0.5
    gx_std = (c0 * 2 + np.arange(core_w * 2, dtype=np.float64) + 0.5) / float(per) - 0.5
    gy_2d = gy_std[:, None]
    gx_2d = gx_std[None, :]

    period = (std_h if wrap_y else 0, std_w if wrap_x else 0)

    def noise(y, x, freq, salt):
        if routing:
            return sa._tri_octave(y, x, freq, salt)
        return _sheet_noise(y, x, freq, salt, period)

    rows, dr, drr = _subdivision_axis(ph, halo_r)
    cols, dc, dcc = _subdivision_axis(pw, halo_c)
    along = rows @ p_elev
    slope = dr @ p_elev
    if level_k == 1:
        # Gentle domain warp at k=1 shatters macro tectonic grid-plaid alignment cleanly.
        dw_y = 0.26 * (0.68 * noise(gy_2d, gx_2d, 0.55, seed + 31)
                       + 0.32 * noise(gy_2d, gx_2d, 1.15, seed + 47))
        dw_x = 0.26 * (0.68 * noise(gy_2d, gx_2d, 0.55, seed + 59)
                       + 0.32 * noise(gy_2d, gx_2d, 1.15, seed + 73))
        coef = sa.bspline_coefficients(p_elev)
        sub_r = halo_r + np.arange(core_h * 2) * .5 - .25
        sub_c = halo_c + np.arange(core_w * 2) * .5 - .25
        base = sa.bspline_read(coef, sub_r[:, None] + dw_y, sub_c[None, :] + dw_x)
    else:
        base = along @ cols.T

    z_rr = drr @ p_elev @ cols.T
    z_cc = along @ dcc.T
    z_rc = slope @ dc.T
    zr = slope @ cols.T
    zc = along @ dc.T

    # Convex watershed spine sharpening (strictly >= 0 so never digs craters).
    h_tr = -(z_rr + z_cc)
    h_diff = -(z_rr - z_cc)
    lam_max = np.maximum(0.0, 0.5 * (h_tr + np.sqrt(np.maximum(0.0, h_diff * h_diff + 4.0 * z_rc * z_rc))))

    parent_core = p_elev[sl_r, sl_c].astype(np.float64)
    parent_valid = p_valid[sl_r, sl_c]
    parent_land = p_land[sl_r, sl_c]
    parent_lake = p_lake[sl_r, sl_c]
    parent_coast = p_coast[sl_r, sl_c]

    p_slope = _steepest_slope_wrapped(p_elev, parent_cell_km)[sl_r, sl_c]
    ell = csd.eval_pchip_log2(knots, p_slope, std_cell_km, min_cell_km)
    alpha_slope = np.clip(ell - float(level_k - 1), 0.0, 1.0)
    shore_active = shoreline_enabled and (per <= shoreline_per)
    alpha_coast = np.where(parent_coast, 1.0, 0.0) if shore_active else 0.0
    alpha_parent = np.maximum(alpha_slope * parent_valid, alpha_coast).astype(np.float64)

    p_pad = np.pad(p_elev[sl_r, sl_c], 1, mode="edge")
    p_max = p_pad[1:-1, 1:-1].copy()
    p_min = p_pad[1:-1, 1:-1].copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            nb = p_pad[1 + dy:1 + dy + core_h, 1 + dx:1 + dx + core_w]
            np.maximum(p_max, nb, out=p_max)
            np.minimum(p_min, nb, out=p_min)
    local_relief = (p_max - p_min).astype(np.float64)

    # Sub-Nyquist sweeping slope-aligned alpine spurs (0.11 & 0.22 cycles/cell -> 4.5-9 cells/wavelength)
    # with scale-consistent Hurst decay across octaves and softened slope mask so summits blend cleanly.
    inv_g = 1.0 / np.maximum(np.hypot(zr, zc), 25.0)
    wx = noise(gy_2d, gx_2d, 0.08 * per, seed + 101 * level_k)
    wy = noise(gy_2d, gx_2d, 0.08 * per, seed + 211 * level_k)
    sy_w = gy_2d + (0.20 / per) * (wx - 0.45 * (zr * inv_g) * wy)
    sx_w = gx_2d + (0.20 / per) * (wy - 0.45 * (zc * inv_g) * wx)
    n1 = noise(sy_w, sx_w, 0.11 * per, seed + 17 * level_k)
    n2 = noise(sy_w, sx_w, 0.22 * per, seed + 53 * level_k + 13)
    fbm = (0.72 * n1 + 0.28 * n2).astype(np.float64)
    crest = np.power(np.maximum(0.0, 1.0 - np.abs(fbm)), 1.30)
    ridge = 0.65 * (crest - 0.56) + 0.35 * fbm

    alpha_smooth = _soften_wrapped(alpha_parent.astype(np.float32), 2).astype(np.float64)
    if routing:
        alpha_2x = np.repeat(np.repeat(alpha_smooth, 2, axis=0), 2, axis=1)
        relief_2x = np.repeat(np.repeat(local_relief, 2, axis=0), 2, axis=1)
    else:
        # A nearest-cell multiplier leaves square steps in the spurs.
        import cv2
        alpha_2x = cv2.resize(alpha_smooth, (core_w * 2, core_h * 2))
        relief_2x = cv2.resize(local_relief, (core_w * 2, core_h * 2))
    valid_2x = np.repeat(np.repeat(parent_valid, 2, axis=0), 2, axis=1)

    oct_decay = 0.72 ** max(0, level_k - 1)
    spine_gain = 0.18 * (0.82 ** max(0, level_k - 1))
    ridge_frac = (0.13 if level_k == 1 else 0.095) * oct_decay
    spine_term = np.clip(lam_max, 0.0, relief_2x * 0.55) * spine_gain
    detail_term = np.where(valid_2x, relief_2x * ridge_frac * ridge, 0.0)
    raw_delta = alpha_2x * (spine_term + detail_term)

    # Smooth 3-pass binomial high-pass conservation (eliminates 2x2 square block seams).
    low_delta = _soften_wrapped(raw_delta.astype(np.float32), 3).astype(np.float64)
    elev_2x = base + np.where(valid_2x, raw_delta - low_delta, 0.0)

    # Pin Ringworld rim walls untouched.
    is_wall = np.repeat(np.repeat((parent_core - sea_level_m) > RIM_WALL_M, 2, axis=0), 2, axis=1)
    if is_wall.any():
        wall_val = np.repeat(np.repeat(parent_core, 2, axis=0), 2, axis=1)
        elev_2x = np.where(is_wall, wall_val, elev_2x)

    # Zero-overshoot Euclidean SDF shorelines & lakes with wrap-safe domain warp.
    parent_land_2x = np.repeat(np.repeat(parent_land, 2, axis=0), 2, axis=1)
    land_2x = parent_land_2x.copy()
    lake_2x = np.repeat(np.repeat(parent_lake, 2, axis=0), 2, axis=1)

    sr_c = np.rint(gy_2d).astype(np.int64)
    sc_c = np.rint(gx_2d).astype(np.int64)
    sr_c = np.mod(sr_c, std_h) if wrap_y else np.clip(sr_c, 0, std_h - 1)
    sc_c = np.mod(sc_c, std_w) if wrap_x else np.clip(sc_c, 0, std_w - 1)
    near_land_shore = np.abs(std_land_sdf[sr_c, sc_c]) <= 1.35
    near_lake_shore = (std_lake_sdf is not None) & (np.abs(std_lake_sdf[sr_c, sc_c]) <= 1.35) if std_lake_sdf is not None else None

    if shore_active and (near_land_shore.any() or (near_lake_shore is not None and near_lake_shore.any())):
        w1y = noise(gy_2d, gx_2d, 1.3, seed + 911)
        w1x = noise(gy_2d, gx_2d, 1.3, seed + 983)
        w2y = noise(gy_2d, gx_2d, 2.9, seed + 1423)
        w2x = noise(gy_2d, gx_2d, 2.9, seed + 1511)
        dy_w = 0.22 * (0.72 * w1y + 0.28 * w2y)
        dx_w = 0.22 * (0.72 * w1x + 0.28 * w2x)
        if near_land_shore.any():
            phi_l = _bilinear_sample_wrapped(std_land_sdf, gy_2d + dy_w, gx_2d + dx_w,
                                             wrap_x=wrap_x, wrap_y=wrap_y)
            land_2x = np.where(near_land_shore, phi_l > 0.0, land_2x)
            flipped_to_sea = parent_land_2x & (~land_2x)
            flipped_to_land = (~parent_land_2x) & land_2x
            if flipped_to_sea.any():
                sea_cap = sea_level_m - 0.8 - 2.5 * np.clip(-phi_l, 0.0, 2.0)
                elev_2x = np.where(flipped_to_sea, np.minimum(elev_2x, sea_cap), elev_2x)
            if flipped_to_land.any():
                land_floor = sea_level_m + 0.8 + 2.2 * np.clip(phi_l, 0.0, 2.0)
                elev_2x = np.where(flipped_to_land, np.maximum(elev_2x, land_floor), elev_2x)
        if near_lake_shore is not None and near_lake_shore.any() and std_lake_sdf is not None:
            phi_k = _bilinear_sample_wrapped(std_lake_sdf, gy_2d + dy_w, gx_2d + dx_w,
                                             wrap_x=wrap_x, wrap_y=wrap_y)
            lake_2x = np.where(near_lake_shore, (phi_k > 0.0) & land_2x, lake_2x & land_2x)
    else:
        lake_2x &= land_2x

    # 2-pass strict 1-cell upland pit guard so zero craters survive any octave.
    elev_out = _cap_one_cell_upland_pits(elev_2x, land_2x, lake_2x, sea_level_m,
                                         wrap_x=False, wrap_y=False, passes=2)
    return elev_out.astype(np.float32), land_2x, lake_2x


# ---------------------------------------------------------------------------
# Stage-2 post-grain compound dendritic canyon spline index & carver
# ---------------------------------------------------------------------------

def _build_world_canyon_segments(
    reaches: Sequence[Mapping[str, Any]],
    z_base: np.ndarray,
    grid: Any,
    sea_level_m: float,
    discharge: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Follow the map stroke through the last join, including across the seam.
    A reach already ends at its junction. Appending another receiver would
    cut a straight shortcut across the next reach's bend."""
    from .flat_relief_tiles import river_centreline
    h, w = int(grid.h), int(grid.w)
    base_cell_km = float(grid.cell_km)
    wrap_x = bool(grid.wraps)
    wrap_y = bool(grid.wraps_y)
    slope = _steepest_slope_wrapped(z_base, base_cell_km, wrap_x=wrap_x, wrap_y=wrap_y)
    slope = _soften_wrapped(slope, 2, wrap_x=wrap_x, wrap_y=wrap_y)
    flow = None if discharge is None else discharge.ravel()

    r0_l: List[float] = []
    c0_l: List[float] = []
    r1_l: List[float] = []
    c1_l: List[float] = []
    zb0_l: List[float] = []
    zb1_l: List[float] = []
    wv0_l: List[float] = []
    wv1_l: List[float] = []
    wc0_l: List[float] = []
    wc1_l: List[float] = []
    d0_l: List[float] = []
    d1_l: List[float] = []
    wd_l: List[float] = []

    prepared = []
    cell_to_reaches: Dict[int, List[Tuple[int, int]]] = {}
    id_to_idx: Dict[Any, int] = {}
    for rch in reaches:
        pts = rch.get("geometry_xy")
        raw_path = rch.get("path")
        path_c = np.asarray(() if raw_path is None else raw_path, dtype=np.int64)
        if pts is None or len(pts) < 2:
            if path_c.size < 2:
                continue
            pts_a = np.column_stack((path_c % w, path_c // w)).astype(np.float64) + 0.5
        else:
            pts_a = np.asarray(pts, dtype=np.float64).copy()
        if wrap_x:
            pts_a[:, 0] = np.unwrap(pts_a[:, 0], period=w)
        if wrap_y:
            pts_a[:, 1] = np.unwrap(pts_a[:, 1], period=h)
        cs, rs = (river_centreline(pts_a) - 0.5).T
        ds_km = np.hypot(np.diff(rs), np.diff(cs)) * base_cell_km
        s_km = np.concatenate(([0.0], np.cumsum(ds_km)))
        hw_t = np.clip(s_km / max(8.0, 1.25 * base_cell_km), 0, 1)
        hw_fade = np.ones_like(hw_t) if rch.get("upstream_reaches") else hw_t**2 * (3 - 2 * hw_t)

        def sample(field):
            return _bilinear_sample_wrapped(field, rs, cs, wrap_x=wrap_x, wrap_y=wrap_y).astype(float)

        z_plat = sample(z_base)
        q = float(rch.get("max_discharge_m3s") or rch.get("mean_discharge_m3s") or 20.0)
        if flow is not None and path_c.size > 1:
            # The last cell belongs to the river we join, or the sea.
            q = np.interp(s_km, np.linspace(0, s_km[-1], len(path_c))[:-1], flow[path_c[:-1]])
        q_fac = np.clip(np.log1p(np.maximum(q, 0)) / 7.5, .05, 1)
        grade = np.clip(sample(slope) / 2.5, 0, 1)
        # Gentle high plateaux still cut gorges. Broad lowland reaches lose
        # the gorge even when the upstream thalweg is much lower.
        upland = np.clip((z_plat - sea_level_m - 90) / 700, 0, 1)
        fade = hw_fade * upland**2 * (3 - 2 * upland)
        strength = (.3 + .7 * q_fac) * (.62 + .38 * grade)
        target = fade * strength * np.clip(.62 * (z_plat - sea_level_m), 0, 920)
        zb = np.minimum.accumulate(z_plat - target)
        r_idx = len(prepared)
        if rch.get("id") is not None:
            id_to_idx[rch.get("id")] = r_idx
        if path_c.size > 0:
            pr_a = (path_c // w).astype(np.float64)
            pc_a = (path_c % w).astype(np.float64)
            for ci_cell in range(path_c.size):
                cell_id = int(path_c[ci_cell])
                dr_v = rs - pr_a[ci_cell]
                dc_v = cs - pc_a[ci_cell]
                if wrap_x:
                    dc_v = dc_v - w * np.round(dc_v / w)
                if wrap_y:
                    dr_v = dr_v - h * np.round(dr_v / h)
                hit_v = int(np.argmin(dr_v * dr_v + dc_v * dc_v))
                cell_to_reaches.setdefault(cell_id, []).append((r_idx, hit_v))
        prepared.append({
            "rs": rs, "cs": cs, "z_plat": z_plat, "hw_fade": hw_fade,
            "flow": q_fac, "grade": grade, "target": target, "zb": zb,
            "end_cell": int(path_c[-1]) if path_c.size > 0 else -1,
            "downstream_reach": rch.get("downstream_reach"),
        })

    # Propagate confluence thalweg bed elevations in descending start-elevation order
    # via both reach ID links and shared junction cells.
    order = sorted(range(len(prepared)), key=lambda idx: float(prepared[idx]["z_plat"][0]), reverse=True)
    for u in order:
        item = prepared[u]
        end_zb = float(item["zb"][-1])
        ds_id = item.get("downstream_reach")
        if ds_id is not None and ds_id in id_to_idx:
            v = id_to_idx[ds_id]
            if v != u:
                zb_v = prepared[v]["zb"]
                if end_zb < zb_v[0]:
                    zb_v[0] = end_zb
                    for j in range(1, zb_v.size):
                        if zb_v[j] > zb_v[j - 1]:
                            zb_v[j] = zb_v[j - 1]
        end_c = item["end_cell"]
        if end_c < 0:
            continue
        for v, hit_idx in cell_to_reaches.get(end_c, ()):
            if v == u:
                continue
            zb_v = prepared[v]["zb"]
            if end_zb < zb_v[hit_idx]:
                zb_v[hit_idx] = end_zb
                for j in range(hit_idx + 1, zb_v.size):
                    if zb_v[j] > zb_v[j - 1]:
                        zb_v[j] = zb_v[j - 1]

    def shifts(a, b, period, pad):
        if not period:
            return (0,)
        first = math.ceil((-.5 - max(a, b) - pad) / period)
        last = math.floor((period - .5 - min(a, b) + pad) / period)
        return [i * period for i in range(first, last + 1)]

    for item in prepared:
        rs, cs = item["rs"], item["cs"]
        zb, q, grade = item["zb"], item["flow"], item["grade"]
        depth = np.minimum(item["z_plat"] - zb, 1.25 * item["target"])
        w_chan = .14 + 1.1 * q**2
        w_val = (.45 + .55 * item["hw_fade"]) * np.clip(
            (.65 + 2 * q + .012 * depth) * (1.1 - .25 * grade), .6, 15)
        wc_arr = np.broadcast_to(w_chan, depth.shape)

        for i in range(zb.size - 1):
            wv_max = float(max(w_val[i], w_val[i + 1]))
            d_max = float(max(depth[i], depth[i + 1]))
            wc_avg = float(0.5 * (wc_arr[i] + wc_arr[i + 1]))
            wall_deg = math.degrees(math.atan2(d_max, max(wv_max - 0.5 * wc_avg, 0.2) * 1000.0))
            c_a, c_b = float(cs[i]), float(cs[i + 1])
            r_a, r_b = float(rs[i]), float(rs[i + 1])
            pad = wv_max * 1.55 / base_cell_km + .5

            for dy in shifts(r_a, r_b, h if wrap_y else 0, pad):
                for dx in shifts(c_a, c_b, w if wrap_x else 0, pad):
                    r0_l.append(r_a + dy)
                    c0_l.append(c_a + dx)
                    r1_l.append(r_b + dy)
                    c1_l.append(c_b + dx)
                    zb0_l.append(float(zb[i]))
                    zb1_l.append(float(zb[i + 1]))
                    wv0_l.append(float(w_val[i]))
                    wv1_l.append(float(w_val[i + 1]))
                    wc0_l.append(float(wc_arr[i]))
                    wc1_l.append(float(wc_arr[i + 1]))
                    d0_l.append(float(depth[i]))
                    d1_l.append(float(depth[i + 1]))
                    wd_l.append(wall_deg)

    if not r0_l:
        return {"buckets": {}, "segment_count": 0, "wall_deg": np.zeros(0, dtype=np.float32)}

    r0_a = np.asarray(r0_l, dtype=np.float32)
    c0_a = np.asarray(c0_l, dtype=np.float32)
    r1_a = np.asarray(r1_l, dtype=np.float32)
    c1_a = np.asarray(c1_l, dtype=np.float32)
    wv0_a = np.asarray(wv0_l, dtype=np.float32)
    wv1_a = np.asarray(wv1_l, dtype=np.float32)
    wd_a = np.asarray(wd_l, dtype=np.float32)

    buckets: Dict[Tuple[int, int], List[int]] = {}
    for sid in range(r0_a.size):
        wv_max = float(max(wv0_a[sid], wv1_a[sid]))
        pad_c = (wv_max * 1.55) / base_cell_km + 0.1
        ra = max(0, int(math.floor(min(float(r0_a[sid]), float(r1_a[sid])) - pad_c)))
        rb = min(h - 1, int(math.ceil(max(float(r0_a[sid]), float(r1_a[sid])) + pad_c)))
        ca = max(0, int(math.floor(min(float(c0_a[sid]), float(c1_a[sid])) - pad_c)))
        cb = min(w - 1, int(math.ceil(max(float(c0_a[sid]), float(c1_a[sid])) + pad_c)))
        for br in range(ra, rb + 1):
            for bc in range(ca, cb + 1):
                buckets.setdefault((br, bc), []).append(sid)

    return {
        "r0": r0_a, "c0": c0_a, "r1": r1_a, "c1": c1_a,
        "zb0": np.asarray(zb0_l, dtype=np.float32), "zb1": np.asarray(zb1_l, dtype=np.float32),
        "wv0": wv0_a, "wv1": wv1_a,
        "wc0": np.asarray(wc0_l, dtype=np.float32), "wc1": np.asarray(wc1_l, dtype=np.float32),
        "d0": np.asarray(d0_l, dtype=np.float32), "d1": np.asarray(d1_l, dtype=np.float32),
        "wall_deg": wd_a,
        "buckets": {k: np.asarray(v, dtype=np.int32) for k, v in buckets.items()},
        "segment_count": int(r0_a.size),
        "period": (h if wrap_y else 0, w if wrap_x else 0),
    }


def _carve_compound_canyons_on_patch(
    elev: np.ndarray, land: np.ndarray, lake: np.ndarray,
    r0: int, c0: int, per: int, base_cell_km: float,
    seed: int, canyon_idx: Mapping[str, Any],
) -> Tuple[np.ndarray, np.ndarray]:
    """Sweep tapered valley sections along the spline, lowering dry ground only."""
    buckets = canyon_idx.get("buckets") or {}
    if not buckets:
        return elev, np.zeros_like(land)
    ph, pw = elev.shape
    sr0 = max(0, int(math.floor(r0 / float(per))))
    sr1 = int(math.floor((r0 + ph - 1) / float(per)))
    sc0 = max(0, int(math.floor(c0 / float(per))))
    sc1 = int(math.floor((c0 + pw - 1) / float(per)))
    parts = []
    for br in range(sr0, sr1 + 1):
        for bc in range(sc0, sc1 + 1):
            arr = buckets.get((br, bc))
            if arr is not None:
                parts.append(arr)
    if not parts:
        return elev, np.zeros_like(land)

    ids = np.unique(np.concatenate(parts))
    cell = base_cell_km / per
    # Work only on the pixels touched by each short chord. A full patch
    # times every spline leg is particularly costly on the coarsest tier.
    a, b = canyon_idx["r0"][ids], canyon_idx["c0"][ids]
    c, d = canyon_idx["r1"][ids], canyon_idx["c1"][ids]
    pad = np.maximum(1.55 * np.maximum(canyon_idx["wv0"][ids], canyon_idx["wv1"][ids]) / cell, 1.5)
    y0 = np.maximum(0, np.floor((np.minimum(a, c) + .5) * per - .5 - r0 - pad)).astype(int)
    x0 = np.maximum(0, np.floor((np.minimum(b, d) + .5) * per - .5 - c0 - pad)).astype(int)
    y1 = np.minimum(ph, np.ceil((np.maximum(a, c) + .5) * per + .5 - r0 + pad)).astype(int)
    x1 = np.minimum(pw, np.ceil((np.maximum(b, d) + .5) * per + .5 - c0 + pad)).astype(int)
    count = np.maximum(0, y1 - y0) * np.maximum(0, x1 - x0)
    if not count.any():
        return elev, np.zeros_like(land)

    gy = (r0 + np.arange(ph)[:, None] + .5) / per - .5
    gx = (c0 + np.arange(pw)[None, :] + .5) / per - .5
    period = canyon_idx["period"]
    # Fold the flanks along irregular tributary gullies. Their influence
    # goes to zero at the bed. No displacement of the channel itself.
    flank = _sheet_noise(gy, gx, .85, seed + 0x711, period)
    gullies = _sheet_noise(gy, gx, 2.6, seed + 0x935, period)
    spread = np.clip(1 + .48 * flank + .36 * np.exp(-24 * gullies**2), .65, 1.55)
    cut = np.zeros_like(elev, dtype=np.float32)
    river = np.zeros_like(land)
    for start in range(0, len(ids), 256):
        batch = count[start:start + 256]
        i = np.repeat(np.arange(start, start + len(batch)), batch)
        offset = np.arange(len(i)) - np.repeat(np.cumsum(batch) - batch, batch)
        row, col = np.divmod(offset, x1[i] - x0[i])
        row += y0[i]
        col += x0[i]
        sid = ids[i]
        dr, dc = c[i] - a[i], d[i] - b[i]
        ry, cx = gy[row, 0] - a[i], gx[0, col] - b[i]
        t = np.clip((ry * dr + cx * dc) / (dr*dr + dc*dc + 1e-12), 0, 1)
        distance = np.hypot(ry - t * dr, cx - t * dc) * base_cell_km

        def along(name):
            return (1 - t) * canyon_idx[name + "0"][sid] + t * canyon_idx[name + "1"][sid]

        radius = along("wv") * spread[row, col]
        width = np.maximum(radius, 1.5 * cell)
        u = np.minimum(distance / width, 1)
        # A rounded V with a soft toe, attenuated below the cell size.
        # Take the deepest continuous incision at joins, independent of
        # vertex density. Summing point samples leaves a necklace of pits.
        profile = (1 - u)**2 * (1 + .5 * u) * (radius / width)
        depth = np.minimum(np.maximum(elev[row, col] - along("zb"), 0), along("d"))
        np.maximum.at(cut, (row, col), depth * profile)
        wet = distance <= np.maximum(.55 * cell, .35 * along("wc"))
        river[row[wet], col[wet]] = True

    dry = land & ~lake
    return np.where(dry, elev - cut, elev).astype(np.float32), river & dry


# ---------------------------------------------------------------------------
# Full 3-stage Ringworld rebuild + out-of-tree atomic swap
# ---------------------------------------------------------------------------

def _write_world_chunk(path: str, r0: int, r1: int, c0: int, c1: int,
                       elev: np.ndarray, land: np.ndarray,
                       river: np.ndarray, lake: np.ndarray,
                       owned: np.ndarray, active_cores: List[List[int]]) -> Tuple[str, int]:
    return csd._write_chunk_archive(path, r0, r1, c0, c1, elev, land, river, lake, owned, active_cores)


def _fetch_patch_parent_box(
    k: int, br0: int, br1: int, bc0: int, bc1: int,
    parent_patches: Mapping[Tuple[int, int], Tuple[np.ndarray, np.ndarray, np.ndarray]],
    base_elev: np.ndarray, base_land: np.ndarray, base_lake: np.ndarray,
    ph: int, pw: int, wrap_x: bool, wrap_y: bool,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fetch parent window over ``[br0, br1) x [bc0, bc1)`` using cylindrical
    wrapping and smooth bilinear fallback from macro ground (never nearest-neighbor)."""
    std_h, std_w = base_elev.shape
    if k == 1:
        rr = np.arange(br0, br1)
        cc = np.arange(bc0, bc1)
        rr = np.mod(rr, std_h) if wrap_y else np.clip(rr, 0, std_h - 1)
        cc = np.mod(cc, std_w) if wrap_x else np.clip(cc, 0, std_w - 1)
        ix = np.ix_(rr, cc)
        return base_elev[ix], base_land[ix], base_lake[ix]

    scale_to_std = float(2 ** (k - 1))
    sr = (np.arange(br0, br1, dtype=np.float64) + 0.5) / scale_to_std - 0.5
    sc = (np.arange(bc0, bc1, dtype=np.float64) + 0.5) / scale_to_std - 0.5
    oe = _bilinear_sample_wrapped(base_elev, sr[:, None], sc[None, :],
                                  wrap_x=wrap_x, wrap_y=wrap_y).astype(np.float32)
    sri = np.mod(np.rint(sr).astype(np.int64), std_h) if wrap_y else np.clip(np.rint(sr).astype(np.int64), 0, std_h - 1)
    sci = np.mod(np.rint(sc).astype(np.int64), std_w) if wrap_x else np.clip(np.rint(sc).astype(np.int64), 0, std_w - 1)
    ol = base_land[np.ix_(sri, sci)].copy()
    olk = base_lake[np.ix_(sri, sci)].copy()

    # Split at the physical seam *and* patch boundaries. Modulo the
    # number of tiles gets a short last tile's neighbours wrong.
    def runs(lo, hi, length, wrap):
        start = lo if wrap else max(0, lo)
        while start < (hi if wrap else min(hi, length)):
            index, offset = divmod(start % length, PATCH_CELLS)
            count = min(hi - start, PATCH_CELLS - offset, length - start % length)
            yield index, slice(start - lo, start - lo + count), slice(offset, offset + count)
            start += count

    cols = list(runs(bc0, bc1, pw, wrap_x))
    for py, dst_r, src_r in runs(br0, br1, ph, wrap_y):
        for px, dst_c, src_c in cols:
            patch = parent_patches.get((py, px))
            if patch is not None:
                for target, field in zip((oe, ol, olk), patch):
                    target[dst_r, dst_c] = field[src_r, src_c]
    return oe, ol, olk


def _clear_all_caches() -> None:
    from . import continent_detail as cd
    from . import continent_views as cv
    from . import map_tiles as mt
    from . import region_steps as rs

    with _LOCK:
        _STATES.clear()
        _PREVIEW_CACHE.clear()
        _CHUNK_CACHE.clear()
        _BASE_CACHE.clear()
    with mt._LOCK:
        mt._SOURCES.clear()
    with cd._LOCK:
        cd._STATES.clear()
    with cv._LOCK:
        cv._TILES.clear()
        cv._ARRAYS.clear()
        cv._REFINED.clear()
    rs.clear_field_cache()


# ---------------------------------------------------------------------------
# The saved world the grain was built on, staging and the A/B swap
# ---------------------------------------------------------------------------

def _file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def base_signature(folder: str) -> Optional[Dict[str, Any]]:
    """The ``world_data.npz`` a grain belongs to: size and mtime for the fast
    check, SHA-256 so a copied world (new mtimes) still matches."""
    path = os.path.join(folder, "world_data.npz")
    try:
        st = os.stat(path)
    except OSError:
        return None
    return {"bytes": int(st.st_size), "mtime_ns": int(st.st_mtime_ns), "sha256": _file_sha256(path)}


def _base_matches(world_dir: str, base: Any) -> bool:
    """Whether the saved world is still the one the grain was built on. Any
    other rebuild (an edit, a version update, a restored revision) writes a
    new ``world_data.npz``, and the grain of the old ground must not be laid
    over the new one."""
    if not isinstance(base, Mapping):
        return False
    path = os.path.join(world_dir, "world_data.npz")
    try:
        st = os.stat(path)
    except OSError:
        return False
    if int(base.get("bytes") or -1) != int(st.st_size):
        return False
    if int(base.get("mtime_ns") or -1) == int(st.st_mtime_ns):
        return True
    return base.get("sha256") == _file_sha256(path)


def _remove(path: str) -> None:
    from .windows_safe import remove_tree
    if os.path.isdir(path) and not os.path.islink(path):
        remove_tree(path)
    elif os.path.lexists(path):
        os.remove(path)


def _stage_skips(name: str) -> bool:
    from .storage import BACKUP_FILES, CACHE_DIRS, CACHE_FILES, REVISION_DIRS, TEMP_PREFIXES
    return (name in _STAGE_SKIP_DIRS or name in CACHE_DIRS or name in CACHE_FILES
            or name in REVISION_DIRS or name in BACKUP_FILES
            or name.startswith(TEMP_PREFIXES) or name.startswith(".cartovox-"))


def _stamp(path: str) -> Any:
    """What tells a staged entry the rebuild wrote it: size and mtime of a
    file, of every file under a folder."""
    if os.path.isdir(path) and not os.path.islink(path):
        rows = []
        for root, dirs, files in os.walk(path):
            dirs.sort()
            for name in sorted(files):
                full = os.path.join(root, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                rows.append((os.path.relpath(full, path), st.st_size, st.st_mtime_ns))
        return ("dir", tuple(rows))
    try:
        st = os.stat(path)
    except OSError:
        return None
    return ("file", st.st_size, st.st_mtime_ns)


def _prepare_stage(world_dir: str, stage: str) -> Dict[str, Any]:
    """Copy the world into ``stage`` so the flat build reads it exactly as an
    in-place rebuild would (its places and names, author files, sculpt marks),
    and return each copied entry's stamp. Caches, history and pictures the
    build draws again are left out. Copies, never hard links: a writer that
    opens an existing file truncates every link to it."""
    _remove(stage)
    os.makedirs(stage, exist_ok=True)
    for entry in os.scandir(world_dir):
        if _stage_skips(entry.name):
            continue
        target = os.path.join(stage, entry.name)
        if entry.is_dir(follow_symlinks=False):
            shutil.copytree(entry.path, target, symlinks=True)
        elif entry.is_file(follow_symlinks=False):
            shutil.copy2(entry.path, target)
    return {name: _stamp(os.path.join(stage, name)) for name in os.listdir(stage)}


def _staged_changes(stage: str, before: Mapping[str, Any]) -> Tuple[List[str], List[str]]:
    """Top-level entries the build wrote (new or changed) and removed."""
    now = set(os.listdir(stage))
    written = sorted(name for name in now
                     if name not in before or _stamp(os.path.join(stage, name)) != before[name])
    removed = sorted(name for name in before if name not in now)
    return written, removed


#: The author's canon the exchanged lore is written from: neither is itself
#: exchanged, so lore exchanged under a changed one is written again from it.
_CANON = ("lore_overrides.json", "name_choices.json")


def _author_files(stamps: Mapping[str, Any]) -> Dict[str, List[int]]:
    """The author's own files among top-level entries' stamps (:func:`_stamp`),
    by path: chapters and pages under ``codex``, campaigns and the like, never
    what a build draws."""
    from .storage import classify_path
    found: Dict[str, List[int]] = {}
    for name, stamp in stamps.items():
        rows = [] if stamp is None else (
            [("", *stamp[1:])] if stamp[0] == "file" else stamp[1])
        for inside, size, mtime in rows:
            rel = f"{name}/{inside.replace(os.sep, '/')}" if inside else name
            if rel in _CANON or (classify_path(rel) == "authored" and rel != "world_lore.json"
                                 and not rel.startswith("codex/_generated/")):
                found[rel] = [int(size), int(mtime)]
    return found


def _live_author_files(world_dir: str, entries: Sequence[str]) -> Dict[str, List[int]]:
    return _author_files({name: _stamp(os.path.join(world_dir, name)) for name in {*entries, *_CANON}})


def _keep_author_edits(world_dir: str, incoming: str, entries: Sequence[str],
                       known: Mapping[str, Any]) -> bool:
    """Bring what the author wrote since ``known`` (:func:`_author_files`) into
    ``incoming``, which is about to take the live ``entries``' place. Returns
    whether the canon changed. A file of the author's that the build also
    wrote cannot be both: the exchange is refused and nothing is moved."""
    live = _live_author_files(world_dir, entries)
    edited = sorted(rel for rel in {*live, *known} if live.get(rel) != known.get(rel)
                    and rel.split("/", 1)[0] in {*entries, *_CANON})
    if any("/" not in rel and rel in entries for rel in edited):
        raise ValueError(Text("You have edited this world since, so its maps were not exchanged. Your edits are kept."))
    for rel in edited:
        if "/" not in rel:
            continue
        target = os.path.join(incoming, *rel.split("/"))
        if rel in live:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(os.path.join(world_dir, *rel.split("/")), target)
        elif os.path.lexists(target):
            os.remove(target)
    return any(rel in _CANON for rel in edited)


def _write_canon_again(world_dir: str) -> None:
    from .lore_override import reapply_to_world
    try:
        reapply_to_world(world_dir)
    except (OSError, ValueError) as exc:
        # The canon itself is safe; the next lore save writes it out.
        logging.getLogger(__name__).warning("lore not written again after the exchange: %s", exc)


def _exchange(world_dir: str, other: str, entries: Sequence[str], holding: str) -> None:
    """Move ``entries`` of the live world into ``holding`` and the same names
    from ``other`` into the world, undoing every move if one fails."""
    from .windows_safe import rename_path
    os.makedirs(holding, exist_ok=True)
    done: List[Tuple[str, str]] = []
    try:
        for name in entries:
            live = os.path.join(world_dir, name)
            if os.path.lexists(live):
                rename_path(live, os.path.join(holding, name))
                done.append((os.path.join(holding, name), live))
        for name in entries:
            incoming = os.path.join(other, name)
            if os.path.lexists(incoming):
                live = os.path.join(world_dir, name)
                rename_path(incoming, live)
                done.append((live, incoming))
    except BaseException:
        for moved, origin in reversed(done):
            try:
                rename_path(moved, origin)
            except OSError:
                pass
        raise


def _after_swap(world_dir: str) -> None:
    for cache_name in (".map-tiles", ".render-cache"):
        try:
            _remove(os.path.join(world_dir, cache_name))
        except OSError:
            pass
    _clear_all_caches()


def _commit_stage(world_dir: str, stage: str, before: Mapping[str, Any],
                  prev_meta: Mapping[str, Any]) -> List[str]:
    """Swap what the build wrote into the world; the entries it replaced go to
    ``previous`` (one previous only, the older one deleted)."""
    from .document_lock import document_lock
    from .manifest import atomic_write_json
    written, removed = _staged_changes(stage, before)
    entries = sorted(set(written) | set(removed))
    prev = world_previous_dir(world_dir)
    holding = prev + ".incoming"
    # The author goes on writing while the world is built; a save in progress
    # is waited for, not a reason to throw the build away.
    with document_lock(world_dir, timeout=None), _LOCK:
        _remove(holding)
        canon_changed = _keep_author_edits(world_dir, stage, entries, _author_files(before))
        _exchange(world_dir, stage, entries, holding)
        if canon_changed:
            _write_canon_again(world_dir)
        meta = dict(prev_meta, entries=entries, live=_live_stamp(world_dir),
                    author=_live_author_files(world_dir, entries))
        atomic_write_json(os.path.join(holding, PREV_META_NAME), meta)
        _remove(prev)
        replace_file(holding, prev)
        _remove(stage)
        _after_swap(world_dir)
    return entries


def _live_stamp(world_dir: str) -> Optional[List[int]]:
    try:
        st = os.stat(os.path.join(world_dir, "world_data.npz"))
    except OSError:
        return None
    return [int(st.st_size), int(st.st_mtime_ns)]


def forget(world_dir: str) -> None:
    """The world is being built again some other way (an edit, a version
    update): its grain and the A/B copy belong to the old ground. The curve
    the author drew is kept, marked not active, so the panel offers it again."""
    from .manifest import atomic_write_json
    for path in (work_dir(world_dir), steep_root(world_dir)):
        try:
            _remove(path)
        except OSError:
            pass
    record = read_record(world_dir)
    if record:
        kept = {key: record[key] for key in ("schema_version", "scope", "slope_curve", "budget_bytes")
                if key in record}
        atomic_write_json(record_path(world_dir), dict(kept, slope_curve_active=False, levels={},
                                                        disk_bytes=0, stale=True))
    with _LOCK:
        _STATES.pop(os.path.realpath(world_dir), None)


def swap_previous_world_detail(world_dir: str) -> Dict[str, Any]:
    """Instant A/B swap between the active World build and the previous one."""
    require_supported_world(world_dir)
    from .document_lock import document_lock
    from .manifest import atomic_write_json, read_json

    prev = world_previous_dir(world_dir)
    meta = read_json(os.path.join(prev, PREV_META_NAME), {}) or {}
    entries = [str(name) for name in (meta.get("entries") or []) if isinstance(name, str)]
    if not os.path.isdir(prev) or not entries:
        raise FileNotFoundError(Text("There is no previous version of the world map to swap back."))
    if meta.get("live") != _live_stamp(world_dir):
        # Something else rebuilt the world since: swapping half of it back
        # would mix two worlds. The copy is of no use any more.
        _remove(prev)
        raise ValueError(Text("The world has been rebuilt since, so the previous version can no longer be swapped back."))
    if any(os.sep in name or "/" in name or name in ("", ".", "..") for name in entries):
        raise ValueError(Text("The record of the previous version is damaged."))

    cur_rec = read_record(world_dir)
    cur_levels = cur_rec.get("levels") or {}
    cur_cells = [float(r["cell_km"]) for r in cur_levels.values() if r.get("cell_km") and r.get("tiles")]
    cur_meta = {
        "disk_bytes": int(cur_rec.get("disk_bytes") or 0),
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "finest_cell_km": round(min(cur_cells), 6) if cur_cells else None,
        "slope_curve_active": bool(cur_rec.get("slope_curve_active")),
    }
    holding = prev + ".incoming"
    with document_lock(world_dir), _LOCK:
        _remove(holding)
        known = meta.get("author")
        if not isinstance(known, dict):
            # A copy put aside by 1.3 or older has no such record: its pages
            # give way to the author's, its maps are exchanged as they were.
            known = {rel: stamp for rel, stamp in _live_author_files(world_dir, entries).items()
                     if "/" not in rel and rel in entries}
        canon_changed = _keep_author_edits(world_dir, prev, entries, known)
        _exchange(world_dir, prev, entries, holding)
        if canon_changed:
            _write_canon_again(world_dir)
        atomic_write_json(os.path.join(holding, PREV_META_NAME),
                          dict(cur_meta, entries=entries, live=_live_stamp(world_dir),
                               author=_live_author_files(world_dir, entries)))
        _remove(prev)
        replace_file(holding, prev)
        _after_swap(world_dir)
    _record_history(world_dir, "slope_detail_swap", "Slope detail: swapped with the previous version")
    return {
        "status": "swapped",
        "scope": "world",
        "previous": previous_world_info(world_dir),
    }


def _record_history(world_dir: str, kind: str, label: str) -> None:
    """A revision in the world's history and the library's cards brought up
    to date, as every flat rebuild does (studio_routes/flat_world_edits.py)."""
    from .manager import invalidate_search_index, rebuild_index
    from .manifest import record_revision
    try:
        cfg, _cfg_dict = _load_cfg_and_dict(world_dir)
        record_revision(world_dir, kind=kind, label=label, resolved_config=cfg)
    except (OSError, ValueError):
        pass
    try:
        rebuild_index()
        invalidate_search_index()
    except OSError:
        pass


def generate_world_slope_detail(
    world_dir: str,
    config: Mapping[str, Any],
    *,
    progress: Optional[Callable[[float, str], None]] = None,
    stop: Optional[Callable[[], bool]] = None,
    log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Full 3-stage Ringworld World Map rebuild using the XY slope-to-cell-size
    curve, post-grain vector river routing, dynamic canyon promotion and
    compound dendritic canyon carving. Stage 3 is the flat world's own build
    (:func:`world.flat_world.build` with this module's terrain), run on a copy
    of the world in staging and swapped in, so names, places, author data and
    publish steps are exactly those of any flat rebuild."""
    require_supported_world(world_dir)
    from . import flat_atlas, flat_climate, flat_hydrology, flat_world, held_lakes
    from .manifest import atomic_write_json
    from .flat_relief_tiles import routed_reaches
    from .planar_grid import sheet_of

    progress = progress or (lambda _f, _label: None)
    stop = stop or (lambda: False)
    log = log or (lambda _line: None)
    started = time.perf_counter()

    def _check_stop() -> None:
        if stop():
            raise RuntimeError("World slope rebuild cancelled.")

    stage = world_staging_dir(world_dir)
    progress(0.01, Text("Copying the world to a staging folder…"))
    before = _prepare_stage(world_dir, stage)

    try:
        cfg0, cfg_dict = _load_cfg_and_dict(world_dir)
        hw = _hardware_profile(world_dir)
        cfg, grid = _macro_target_config(cfg0, cfg_dict, hw)
        cfg_stage = replace(cfg, out_dir=stage)
        std_cell_km = float(grid.cell_km)
        sea_level = float(getattr(cfg, "sea_level_m", 0.0) or 0.0)
        wrap_x, wrap_y = bool(grid.wraps), bool(grid.wraps_y)
        seed = int(cfg.seed) ^ WORLD_SEED_SALT

        max_per = int(config.get("max_per") or hw["auto_max_per"])
        if max_per not in STEEP_PERS:
            raise ValueError(f"Unsupported max_per {max_per}")
        min_cell_km = std_cell_km / max_per
        knots = csd.clean_knots(config.get("knots"), std_cell_km, min_cell_km)
        shoreline_enabled = bool(config.get("shoreline_enabled", True))
        shoreline_per = int(config.get("shoreline_per") or 8)
        if shoreline_per not in SHORELINE_CHOICES_PER:
            shoreline_per = 8
        rivers_enabled = bool(config.get("rivers_enabled", True))
        rivers_per = int(config.get("rivers_per") or 8)
        if rivers_per not in RIVER_CHOICES_PER:
            rivers_per = 8
        budget = int(config.get("budget_bytes") or DEFAULT_WORLD_BUDGET_BYTES)
        max_oct = int(round(math.log2(max_per)))

        clean_cfg = {
            "knots": knots,
            "max_per": max_per,
            "shoreline_enabled": shoreline_enabled,
            "shoreline_per": shoreline_per,
            "rivers_enabled": rivers_enabled,
            "rivers_per": rivers_per,
            "keep_existing_base": False,
        }
        outcome: Dict[str, Any] = {}

        def terrain(_grid, _cfg, tec, sun, *, step):
            """Stages 1 and 2 on the ground the flat build prepared (plates,
            workshop sheet, sculpt and nudges already applied): the grain,
            the rivers routed over it and the canyons carved; returns the
            climate the build goes on with."""
            def progress(fraction: float, label: str) -> None:
                step(min(1.0, max(0.0, fraction / 0.72)), label)

            _check_stop()

            hollows = flat_hydrology.settle_hollows(
                grid, tec.elevation, tec.land, held=held_lakes.for_build(_cfg, grid))
            z_macro = hollows.filled_ground.astype(np.float32)
            z_macro = _cap_one_cell_upland_pits(z_macro, tec.land, hollows.kept, sea_level,
                                                wrap_x=wrap_x, wrap_y=wrap_y, passes=3)
            z_smooth = 0.50 * z_macro + 0.50 * _soften_wrapped(z_macro, 1, wrap_x=wrap_x, wrap_y=wrap_y)
            z_macro = np.where(tec.land & ((z_macro - sea_level) <= RIM_WALL_M), z_smooth, z_macro).astype(np.float32)
            z_macro = _cap_one_cell_upland_pits(z_macro, tec.land, hollows.kept, sea_level,
                                                wrap_x=wrap_x, wrap_y=wrap_y, passes=2)

            land_sdf = _compute_sdf_wrapped(tec.land, wrap_x=wrap_x, wrap_y=wrap_y, clamp=8.0)
            lake_sdf = _compute_sdf_wrapped(hollows.kept, wrap_x=wrap_x, wrap_y=wrap_y, clamp=6.0) if hollows.kept.any() else None
            macro_valid = csd._land_valid_mask(z_macro, tec.land, sea_level)
            macro_slope = _steepest_slope_wrapped(z_macro, std_cell_km, wrap_x=wrap_x, wrap_y=wrap_y)
            macro_coast = _coast_mask_wrapped(tec.land, wrap_x=wrap_x, wrap_y=wrap_y)

            # Keep sparse patch elevation/land/lake in RAM across octaves so Stage 2 can
            # promote missing plateau canyons and carve purely erosive dendritic gorges.
            tier_patches: Dict[int, Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}
            tier_active: Dict[int, set] = {}

            def _build_patch(k: int, py: int, px: int, *, routing=False) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
                per = 2 ** k
                fh, fw = grid.h * per, grid.w * per
                ph, pw = grid.h * (2 ** (k - 1)), grid.w * (2 ** (k - 1))
                r0, c0 = py * PATCH_CELLS, px * PATCH_CELLS
                r1, c1 = min(fh, r0 + PATCH_CELLS), min(fw, c0 + PATCH_CELLS)
                pr0, pc0 = r0 // 2, c0 // 2
                p_core_h, p_core_w = max(1, (r1 - r0) // 2), max(1, (c1 - c0) // 2)
                prev_map = tier_patches.get(k - 1) or {}
                pe, pl, plk = _fetch_patch_parent_box(
                    k,
                    pr0 - PARENT_HALO, pr0 + p_core_h + PARENT_HALO,
                    pc0 - PARENT_HALO, pc0 + p_core_w + PARENT_HALO,
                    prev_map, z_macro, tec.land, hollows.kept,
                    ph, pw, wrap_x, wrap_y,
                )
                pv = csd._land_valid_mask(pe, pl, sea_level)
                is_shore = shoreline_enabled and (per <= shoreline_per)
                pcst = (_coast_mask_wrapped(pl) | _coast_mask_wrapped(plk)) if is_shore else np.zeros_like(pl)
                # Run the high-pass and pit guards through a shared apron
                # rather than repeating a patch's own boundary pixels.
                extra = 0 if routing else 2
                refined = _refine_world_patch(
                    pe, pl, plk, pv, pcst,
                    pr0 - extra, pc0 - extra, p_core_h + 2 * extra, p_core_w + 2 * extra,
                    std_cell_km / (2 ** (k - 1)), k, knots, std_cell_km, min_cell_km,
                    sea_level, seed, shoreline_enabled, shoreline_per,
                    land_sdf, lake_sdf, wrap_x, wrap_y, grid.h, grid.w,
                    routing=routing,
                )
                if extra:
                    trim = 2 * extra
                    return tuple(a[trim:-trim, trim:-trim].copy() for a in refined)
                return refined

            z_route = z_macro.copy()
            for k in range(1, max_oct + 1):
                _check_stop()
                per = 2 ** k
                tier_cell_km = std_cell_km / per
                fh, fw = grid.h * per, grid.w * per
                ph, pw = grid.h * (2 ** (k - 1)), grid.w * (2 ** (k - 1))
                is_shore_tier = shoreline_enabled and (per <= shoreline_per)
                progress(0.10 + 0.28 * ((k - 1) / max_oct),
                         Text("Adding {cell} ground on steep slopes…",
                              cell=(f"{tier_cell_km:.1f} km" if tier_cell_km >= 1.0 else f"{int(round(tier_cell_km * 1000))} m")))

                coords: set = set()
                if k == 1:
                    ell_std = csd.eval_pchip_log2(knots, macro_slope, std_cell_km, min_cell_km)
                    trig_std = (macro_valid & (ell_std > 0.05)) | (macro_coast if is_shore_tier else False)
                    n_py = (fh + PATCH_CELLS - 1) // PATCH_CELLS
                    n_px = (fw + PATCH_CELLS - 1) // PATCH_CELLS
                    for py in range(n_py):
                        pr0, pr1 = py * PARENT_PATCH_CELLS, min(ph, (py + 1) * PARENT_PATCH_CELLS)
                        for px in range(n_px):
                            pc0, pc1 = px * PARENT_PATCH_CELLS, min(pw, (px + 1) * PARENT_PATCH_CELLS)
                            if trig_std[pr0:pr1, pc0:pc1].any():
                                coords.add((py, px))
                else:
                    prev_map = tier_patches.get(k - 1) or {}
                    parent_cell_km = std_cell_km / (2 ** (k - 1))
                    for (ppy, ppx), (pe, pl, plk) in prev_map.items():
                        pv = csd._land_valid_mask(pe, pl, sea_level)
                        ps = _steepest_slope_wrapped(pe, parent_cell_km)
                        ell_p = csd.eval_pchip_log2(knots, ps, std_cell_km, min_cell_km)
                        trig = pv & (ell_p > (k - 1) + 0.05)
                        if is_shore_tier:
                            trig = trig | _coast_mask_wrapped(pl) | _coast_mask_wrapped(plk)
                        if not trig.any():
                            continue
                        for dy in (0, 1):
                            for dx in (0, 1):
                                sub = trig[dy * PARENT_PATCH_CELLS:(dy + 1) * PARENT_PATCH_CELLS,
                                           dx * PARENT_PATCH_CELLS:(dx + 1) * PARENT_PATCH_CELLS]
                                if sub.size and sub.any():
                                    cpy, cpx = ppy * 2 + dy, ppx * 2 + dx
                                    if cpy * PATCH_CELLS < fh and cpx * PATCH_CELLS < fw:
                                        coords.add((cpy, cpx))

                cur_map: Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
                for (py, px) in sorted(coords):
                    if k == 1:
                        # Retain the original basin solve exactly, independent
                        # of the wrapped noise and apron on the drawn surface.
                        pe, _, _ = _build_patch(k, py, px, routing=True)
                        h, w = pe.shape[0] // 2, pe.shape[1] // 2
                        y, x = py * PARENT_PATCH_CELLS, px * PARENT_PATCH_CELLS
                        z_route[y:y+h, x:x+w] = pe.reshape(h, 2, w, 2).mean(axis=(1, 3))
                    cur_map[(py, px)] = _build_patch(k, py, px)
                tier_patches[k] = cur_map
                tier_active[k] = set(coords)
                log(f"[world-slope] Stage 1 steep_{per} ({tier_cell_km:.3f} km): {len(cur_map)} grain patches")

            # ------------------------------------------------------------------
            # Stage 2: Post-grain river splines, dynamic canyon promotion & carve
            # ------------------------------------------------------------------
            _check_stop()
            progress(0.40, Text("Routing rivers over the finer ground…"))
            land_route = tec.land.copy()
            climate_start = time.perf_counter()
            clim_route = flat_climate.simulate(
                grid, cfg_stage, sun, z_route, land_route,
                globe_biomes=tec.globe_biomes,
                authored_ground=False,
            )
            outcome["climate_seconds"] = round(time.perf_counter() - climate_start, 3)
            # Freeze the macro bed before fitting the splines. Feeding a
            # coarse canyon back into the slope used for meander placement
            # moved the ink away from the channel (and cut it twice).
            tec.elevation = _cap_one_cell_upland_pits(
                z_route, tec.land, clim_route.lake | clim_route.river, sea_level,
                wrap_x=wrap_x, wrap_y=wrap_y, passes=3)
            reaches = []
            canyon_idx = {"segment_count": 0}
            if rivers_enabled:
                fields = flat_world.river_fields(clim_route.water)
                fields.update(land=tec.land, elevation=tec.elevation, is_river=clim_route.river,
                              discharge_mean_m3s=clim_route.discharge_m3s.astype(np.float32))
                sheet = sheet_of(cfg_dict)
                reaches = routed_reaches(
                    flat_atlas.sheet_reaches(fields, grid, cfg), grid.w, grid.h,
                    land=tec.land, lake=clim_route.lake, elevation=tec.elevation,
                    receiver=fields["channel_receiver"], wraps=(wrap_x, wrap_y),
                    cell_km=(sheet.width_km / grid.w, sheet.height_km / grid.h),
                    meander_scale=float(cfg.channel_meander_scale or 1.0), seed=int(cfg.seed))
                canyon_idx = _build_world_canyon_segments(
                    reaches, tec.elevation, grid, sea_level, discharge=fields["discharge_mean_m3s"])
                del fields
            log(f"[world-slope] Stage 2 routed {len(reaches)} river reaches -> {canyon_idx['segment_count']} canyon segments")

            # Dynamic canyon promotion: promote flat-plateau river corridors to the curve's target tier.
            if rivers_enabled and canyon_idx.get("segment_count", 0) > 0:
                progress(0.48, Text("Finding canyons across the plateaus…"))
                wd_a = canyon_idx["wall_deg"]
                ell_canyon = csd.eval_pchip_log2(knots, wd_a, std_cell_km, min_cell_km)
                req_oct = np.maximum(math.log2(max(1, rivers_per)), ell_canyon)
                sr0_a, sc0_a = canyon_idx["r0"], canyon_idx["c0"]
                sr1_a, sc1_a = canyon_idx["r1"], canyon_idx["c1"]
                swv0_a, swv1_a = canyon_idx["wv0"], canyon_idx["wv1"]

                for k in range(1, max_oct + 1):
                    _check_stop()
                    per = 2 ** k
                    fh, fw = grid.h * per, grid.w * per
                    n_py = (fh + PATCH_CELLS - 1) // PATCH_CELLS
                    n_px = (fw + PATCH_CELLS - 1) // PATCH_CELLS
                    hits = np.flatnonzero(req_oct >= (k - 0.15))
                    if hits.size == 0:
                        continue
                    need: set = set()
                    for sid in hits.tolist():
                        wv_max = float(max(swv0_a[sid], swv1_a[sid]))
                        pad_c = (wv_max * 1.55) / std_cell_km + 0.5
                        ra = max(0, int(math.floor((min(float(sr0_a[sid]), float(sr1_a[sid])) - pad_c) * per / PATCH_CELLS)))
                        rb = min(n_py - 1, int(math.floor((max(float(sr0_a[sid]), float(sr1_a[sid])) + pad_c) * per / PATCH_CELLS)))
                        ca = max(0, int(math.floor((min(float(sc0_a[sid]), float(sc1_a[sid])) - pad_c) * per / PATCH_CELLS)))
                        cb = min(n_px - 1, int(math.floor((max(float(sc0_a[sid]), float(sc1_a[sid])) + pad_c) * per / PATCH_CELLS)))
                        for py in range(ra, rb + 1):
                            for px in range(ca, cb + 1):
                                need.add((py, px))

                    # Ensure ancestor chain exists from k-1 down so zero halo gaps appear.
                    missing = sorted(need - tier_active[k])
                    if not missing:
                        continue
                    for (py, px) in missing:
                        # Recursively ensure parent patch exists when k > 1.
                        if k > 1:
                            ppy, ppx = py // 2, px // 2
                            stack = []
                            ck, cpy, cppx = k - 1, ppy, ppx
                            while ck >= 1 and (cpy, cppx) not in tier_active[ck]:
                                stack.append((ck, cpy, cppx))
                                ck -= 1
                                cpy //= 2
                                cppx //= 2
                            for sk, spy, spx in reversed(stack):
                                tier_patches[sk][(spy, spx)] = _build_patch(sk, spy, spx)
                                tier_active[sk].add((spy, spx))
                        tier_patches[k][(py, px)] = _build_patch(k, py, px)
                        tier_active[k].add((py, px))
                    log(f"[world-slope] promoted {len(missing)} canyon patches at steep_{per}")

            # Carve compound dendritic canyons into every active patch & write sparse 512x512 chunks.
            new_levels: Dict[str, Any] = {}
            total_patches_built = 0
            total_bytes_built = 0
            patches_per_chunk = CHUNK_CELLS // PATCH_CELLS

            for k in range(1, max_oct + 1):
                _check_stop()
                per = 2 ** k
                level_name = steep_level_name(per)
                tier_cell_km = std_cell_km / per
                fh, fw = grid.h * per, grid.w * per
                tier_dir = os.path.join(steep_root(stage), str(per))
                os.makedirs(tier_dir, exist_ok=True)
                pmap = tier_patches.get(k) or {}
                if not pmap:
                    new_levels[level_name] = {
                        "factor": int(per),
                        "cell_km": round(tier_cell_km, 9),
                        "kind": "world_steep",
                        "tiles": {},
                    }
                    continue

                progress(0.54 + 0.14 * ((k - 1) / max_oct),
                         Text("Carving canyons and storing {cell} ground…",
                              cell=(f"{tier_cell_km:.1f} km" if tier_cell_km >= 1.0 else f"{int(round(tier_cell_km * 1000))} m")))

                chunks: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
                for (py, px) in pmap:
                    chunks.setdefault((py // patches_per_chunk, px // patches_per_chunk), []).append((py, px))

                level_tiles: Dict[str, Any] = {}
                for (cy, cx), plist in sorted(chunks.items()):
                    _check_stop()
                    cr0 = min(py * PATCH_CELLS for py, _ in plist)
                    cr1 = min(fh, max((py + 1) * PATCH_CELLS for py, _ in plist))
                    cc0 = min(px * PATCH_CELLS for _, px in plist)
                    cc1 = min(fw, max((px + 1) * PATCH_CELLS for _, px in plist))
                    ch, cw = cr1 - cr0, cc1 - cc0
                    c_elev = np.zeros((ch, cw), dtype=np.float32)
                    c_land = np.zeros((ch, cw), dtype=bool)
                    c_river = np.zeros((ch, cw), dtype=bool)
                    c_lake = np.zeros((ch, cw), dtype=bool)
                    c_owned = np.zeros((ch, cw), dtype=bool)
                    active_cores: List[List[int]] = []

                    for (py, px) in plist:
                        r0, c0 = py * PATCH_CELLS, px * PATCH_CELLS
                        pe, pl, plk = pmap[(py, px)]
                        if rivers_enabled and canyon_idx.get("segment_count", 0) > 0:
                            pe_out, prv_out = _carve_compound_canyons_on_patch(
                                pe, pl, plk, r0, c0, per, std_cell_km, seed, canyon_idx,
                            )
                        else:
                            pe_out, prv_out = pe, np.zeros_like(pl)
                        ds = (slice(r0 - cr0, r0 - cr0 + pe_out.shape[0]),
                              slice(c0 - cc0, c0 - cc0 + pe_out.shape[1]))
                        c_elev[ds] = pe_out
                        c_land[ds] = pl
                        c_river[ds] = prv_out
                        c_lake[ds] = plk
                        c_owned[ds] = True
                        active_cores.append([r0, r0 + pe_out.shape[0], c0, c0 + pe_out.shape[1]])

                    if not c_owned.any():
                        continue
                    chunk_id = f"{cy}-{cx}"
                    chunk_path = os.path.join(tier_dir, f"{chunk_id}.npz")
                    digest, nbytes = _write_world_chunk(
                        chunk_path, cr0, cr1, cc0, cc1,
                        c_elev, c_land, c_river, c_lake, c_owned, active_cores,
                    )
                    level_tiles[chunk_id] = {
                        "digest": digest,
                        "water_digest": digest,
                        "surface_digest": digest,
                        "bytes": nbytes,
                        "cells": int(c_owned.sum()),
                        "patches": len(active_cores),
                        "bounds": [int(cr0), int(cr1), int(cc0), int(cc1)],
                        "active_cores": active_cores,
                    }
                    total_patches_built += len(active_cores)
                    total_bytes_built += nbytes

                new_levels[level_name] = {
                    "factor": int(per),
                    "cell_km": round(tier_cell_km, 9),
                    "kind": "world_steep",
                    "tiles": level_tiles,
                }
                # Release RAM for lower tiers now that chunks are flushed cleanly to disk.
                pmap.clear()

            # ------------------------------------------------------------------
            # Stage 3: Reuse single authoritative hydrology & lapse-adjust temps
            # ------------------------------------------------------------------
            _check_stop()
            progress(0.72, Text("Matching the climate to the carved canyons…"))
            dz_km = np.where(tec.land, (z_route - tec.elevation) / 1000.0, 0.0) * flat_climate.LAPSE_C_PER_KM
            clim_route.temperature_c = np.asarray(clim_route.temperature_c + dz_km, dtype=np.float64)
            clim_route.monthly_c = np.asarray(clim_route.monthly_c + dz_km[None, :, :], dtype=np.float64)
            clim_route.ground_m = tec.elevation
            outcome.update(levels=new_levels, patches=total_patches_built, bytes=total_bytes_built)
            return clim_route


        stage_progress = lambda f, label: progress(min(0.97, f), label)
        flat_world.build(cfg_stage, log_callback=log, progress_callback=stage_progress, terrain=terrain)
        _check_stop()

        stamp_digest = hashlib.sha256(
            json.dumps([int(grid.w), int(grid.h), round(std_cell_km, 6), clean_cfg]).encode("utf-8")
        ).hexdigest()[:16]
        staged_rec = {
            "schema_version": SCHEMA_VERSION,
            "scope": "world",
            "slope_curve_active": True,
            "budget_bytes": budget,
            "stamp": stamp_digest,
            "grid": {
                "width": int(grid.w),
                "height": int(grid.h),
                "cell_km": round(std_cell_km, 9),
                "wraps": wrap_x,
                "wraps_y": wrap_y,
            },
            "slope_curve": clean_cfg,
            "disk_bytes": int(outcome["bytes"]),
            "climate_seconds": outcome["climate_seconds"],
            "levels": outcome["levels"],
            "base": base_signature(stage),
        }
        atomic_write_json(os.path.join(stage, RECORD_NAME), staged_rec)

        prev_rec = read_record(world_dir)
        prev_levels = prev_rec.get("levels") or {}
        prev_cells = [float(r["cell_km"]) for r in prev_levels.values() if r.get("cell_km") and r.get("tiles")]
        prev_meta = {
            "disk_bytes": int(prev_rec.get("disk_bytes") or 0),
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "finest_cell_km": round(min(prev_cells), 6) if prev_cells else None,
            "slope_curve_active": bool(prev_rec.get("slope_curve_active")),
        }
        _check_stop()
        progress(0.98, Text("Swapping the rebuilt world in…"))
        _commit_stage(world_dir, stage, before, prev_meta)
    except BaseException:
        try:
            _remove(stage)
        except OSError:
            pass
        raise
    _record_history(world_dir, "slope_detail", "Slope Detail Curve rebuild")

    seconds = round(time.perf_counter() - started, 3)
    progress(1.0, Text("Slope detail rebuild complete"))
    return {
        "scope": "world",
        "seconds": seconds,
        "macro_grid": [int(grid.w), int(grid.h)],
        "macro_cell_km": round(std_cell_km, 6),
        "total_patches": int(outcome["patches"]),
        "steep_bytes": int(outcome["bytes"]),
        "previous": previous_world_info(world_dir),
    }


def run_world_job(handle, world_dir: str, config: Mapping[str, Any]) -> None:
    """Background job runner behind ``POST /api/worlds/{id}/world-slope-detail``."""
    from .jobs import GenerationCancelled
    try:
        result = generate_world_slope_detail(
            world_dir, config,
            progress=handle.progress, stop=handle.stop_requested, log=handle.log,
        )
    except (GenerationCancelled, RuntimeError) as exc:
        if "cancel" in str(exc).lower():
            handle.cancelled(exc, Text("Slope detail rebuild stopped; the world is unchanged"),
                             "[world-slope] cancelled; staging discarded")
            return
        handle.fail(exc, Text("Slope detail rebuild failed: {error}", error=str(exc)))
        return
    except Exception as exc:
        handle.fail(exc, Text("Slope detail rebuild failed: {error}", error=str(exc)))
        return
    handle.complete(
        Text("Slope detail rebuild ready ({patches} patches in {secs} s)",
             patches=result["total_patches"], secs=result["seconds"]),
        outputs=result,
    )


# ---------------------------------------------------------------------------
# Fast multi-resolution window readers (tiles, continent submaps, Empire Sim)
# ---------------------------------------------------------------------------

def state(world_dir: str) -> Optional[Dict[str, Any]]:
    """Mtime-cached active ``world_steep`` index, or None when unbuilt."""
    real_dir = os.path.realpath(world_dir)
    rp = record_path(real_dir)
    wdp = os.path.join(real_dir, "world_data.npz")
    try:
        stamps = (
            os.stat(rp).st_mtime_ns,
            os.stat(wdp).st_mtime_ns if os.path.isfile(wdp) else 0,
        )
    except OSError:
        return None
    with _LOCK:
        hit = _STATES.get(real_dir)
        if hit and hit[0] == stamps:
            _STATES.move_to_end(real_dir)
            return hit[1]
    rec = read_record(real_dir)
    if not rec.get("slope_curve_active") or not _base_matches(real_dir, rec.get("base")):
        found = None
    else:
        grid_info = rec.get("grid") or {}
        base_dir = steep_root(real_dir)
        levels = []
        for lname, row in (rec.get("levels") or {}).items():
            tiles_map = row.get("tiles") or {}
            if not tiles_map:
                continue
            per = int(row.get("factor") or lname.split("_", 1)[1])
            tdir = os.path.join(base_dir, str(per))
            listed = []
            for tid, info in sorted(tiles_map.items()):
                p = os.path.join(tdir, f"{tid}.npz")
                b = info.get("bounds")
                if b and len(b) == 4 and os.path.isfile(p):
                    listed.append({
                        "id": tid,
                        "path": p,
                        "bounds": [int(v) for v in b],
                        "active_cores": info.get("active_cores") or [b],
                    })
            if listed:
                levels.append({
                    "level": lname,
                    "per": per,
                    "cell_km": float(row.get("cell_km") or (float(grid_info.get("cell_km") or 8.8) / per)),
                    "tiles": listed,
                })
        levels.sort(key=lambda item: item["per"])
        found = {
            "stamp": rec.get("stamp"),
            "grid": grid_info,
            "levels": levels,
            "slope_curve": rec.get("slope_curve"),
        } if levels else None
    with _LOCK:
        _STATES[real_dir] = (stamps, found)
        _STATES.move_to_end(real_dir)
        while len(_STATES) > 8:
            _STATES.popitem(last=False)
    return found


_BASE_CACHE: "OrderedDict[str, Tuple[tuple, Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]]]" = OrderedDict()


def base_arrays(world_dir: str) -> Optional[Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]]:
    """The saved world's elevation, land and lake, read once per saved file
    (a continent tile asks for them on every window)."""
    path = os.path.join(os.path.realpath(world_dir), "world_data.npz")
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (st.st_size, st.st_mtime_ns)
    with _LOCK:
        hit = _BASE_CACHE.get(path)
        if hit is not None and hit[0] == key:
            return hit[1]
    with np.load(path, allow_pickle=False) as wd:
        found = (np.asarray(wd["elevation"], dtype=np.float32), np.asarray(wd["land"], dtype=bool),
                 np.asarray(wd["lake"], dtype=bool) if "lake" in wd.files else None)
    with _LOCK:
        _BASE_CACHE[path] = (key, found)
        _BASE_CACHE.move_to_end(path)
        while len(_BASE_CACHE) > 2:
            _BASE_CACHE.popitem(last=False)
    return found


def _load_chunk_cached(path: str) -> Dict[str, np.ndarray]:
    with _LOCK:
        hit = _CHUNK_CACHE.get(path)
        if hit is not None:
            _CHUNK_CACHE.move_to_end(path)
            return hit
    with np.load(path, allow_pickle=False) as d:
        owned = np.asarray(d["owned"], dtype=bool)
        offset = float(np.asarray(d["elevation_offset"]).ravel()[0])
        step = float(np.asarray(d["elevation_step"]).ravel()[0])
        elev = np.where(owned, offset + np.asarray(d["elevation_q"], dtype=np.float64) * step, 0.0)
        out = {
            "owned": owned,
            "elevation": elev.astype(np.float32),
            "land": np.asarray(d["land"], dtype=bool),
            "is_river": np.asarray(d["is_river"], dtype=bool),
            "lake": np.asarray(d["lake"], dtype=bool),
        }
    with _LOCK:
        _CHUNK_CACHE[path] = out
        _CHUNK_CACHE.move_to_end(path)
        while len(_CHUNK_CACHE) > _CHUNK_CACHE_MAX:
            _CHUNK_CACHE.popitem(last=False)
    return out


def _read_tier_wrapped(row: Mapping[str, Any], r0: int, r1: int, c0: int, c1: int,
                       fh: int, fw: int, wrap_x: bool, wrap_y: bool) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Read a single ``world_steep`` tier over ``[r0, r1) x [c0, c1)`` with
    cylindrical wrap-safe chunk lookup."""
    oh, ow = max(0, r1 - r0), max(0, c1 - c0)
    oe = np.zeros((oh, ow), dtype=np.float32)
    ol = np.zeros((oh, ow), dtype=bool)
    orv = np.zeros((oh, ow), dtype=bool)
    olk = np.zeros((oh, ow), dtype=bool)
    known = np.zeros((oh, ow), dtype=bool)
    if oh == 0 or ow == 0:
        return oe, ol, orv, olk, known

    x_shifts = (-fw, 0, fw) if wrap_x else (0,)
    y_shifts = (-fh, 0, fh) if wrap_y else (0,)
    for sx in x_shifts:
        qc0, qc1 = c0 - sx, c1 - sx
        if qc1 <= 0 or qc0 >= fw:
            continue
        for sy in y_shifts:
            qr0, qr1 = r0 - sy, r1 - sy
            if qr1 <= 0 or qr0 >= fh:
                continue
            for t in row["tiles"]:
                tr0, tr1, tc0, tc1 = t["bounds"]
                ar0, ar1 = max(qr0, tr0), min(qr1, tr1)
                ac0, ac1 = max(qc0, tc0), min(qc1, tc1)
                if ar0 >= ar1 or ac0 >= ac1:
                    continue
                chunk = _load_chunk_cached(t["path"])
                ss = (slice(ar0 - tr0, ar1 - tr0), slice(ac0 - tc0, ac1 - tc0))
                ds = (slice((ar0 + sy) - r0, (ar1 + sy) - r0), slice((ac0 + sx) - c0, (ac1 + sx) - c0))
                m = chunk["owned"][ss]
                if not m.any():
                    continue
                oe[ds] = np.where(m, chunk["elevation"][ss], oe[ds])
                ol[ds] = np.where(m, chunk["land"][ss], ol[ds])
                orv[ds] = np.where(m, chunk["is_river"][ss], orv[ds])
                olk[ds] = np.where(m, chunk["lake"][ss], olk[ds])
                known[ds] |= m
    return oe, ol, orv, olk, known


def has_built_tiles_in_box(ws: Mapping[str, Any], max_per: int,
                           r0_base: float, r1_base: float,
                           c0_base: float, c1_base: float) -> bool:
    """Fast O(chunks) check whether any ``world_steep`` chunk overlaps a base-cell box."""
    grid_info = ws.get("grid") or {}
    base_w = int(grid_info.get("width") or 1)
    wrap_x = bool(grid_info.get("wraps", False))
    for row in ws.get("levels") or ():
        per = int(row["per"])
        if per > max_per:
            continue
        fw = base_w * per
        xr0, xr1 = r0_base * per, r1_base * per
        for sx in ((-fw, 0, fw) if wrap_x else (0,)):
            xc0, xc1 = c0_base * per - sx, c1_base * per - sx
            if xc1 <= 0 or xc0 >= fw:
                continue
            for t in row["tiles"]:
                tr0, tr1, tc0, tc1 = t["bounds"]
                if tr0 < xr1 and tr1 > xr0 and tc0 < xc1 and tc1 > xc0:
                    return True
    return False


def read_feathered_world_window(
    world_dir: str,
    max_per_needed: int,
    r0_base: float,
    r1_base: float,
    c0_base: float,
    c1_base: float,
    base_elev: np.ndarray,
    base_land: np.ndarray,
    base_lake: Optional[np.ndarray] = None,
) -> Optional[Dict[str, Any]]:
    """Cascade active ``world_steep`` tiers up to ``max_per_needed`` over base-cell
    box ``[r0_base, r1_base) x [c0_base, c1_base)`` with smooth edge feathering."""
    ws = state(world_dir)
    if not ws:
        return None
    grid_info = ws.get("grid") or {}
    std_h, std_w = base_elev.shape
    wrap_x = bool(grid_info.get("wraps", False))
    wrap_y = bool(grid_info.get("wraps_y", False))
    chosen = [row for row in ws["levels"] if int(row["per"]) <= max_per_needed]
    if not chosen:
        chosen = [ws["levels"][0]]
    top_row = chosen[-1]
    top_per = int(top_row["per"])
    fh, fw = std_h * top_per, std_w * top_per

    tr0 = max(0, int(math.floor(r0_base * top_per))) if not wrap_y else int(math.floor(r0_base * top_per))
    tr1 = min(fh, int(math.ceil(r1_base * top_per))) if not wrap_y else int(math.ceil(r1_base * top_per))
    tc0 = int(math.floor(c0_base * top_per)) if wrap_x else max(0, int(math.floor(c0_base * top_per)))
    tc1 = int(math.ceil(c1_base * top_per)) if wrap_x else min(fw, int(math.ceil(c1_base * top_per)))
    if tr1 <= tr0 or tc1 <= tc0:
        return None

    # Base macro terrain sampled smoothly onto the target window.
    sr = (np.arange(tr0, tr1, dtype=np.float64) + 0.5) / float(top_per) - 0.5
    sc = (np.arange(tc0, tc1, dtype=np.float64) + 0.5) / float(top_per) - 0.5
    cur_elev = _bilinear_sample_wrapped(base_elev, sr[:, None], sc[None, :], wrap_x=wrap_x, wrap_y=wrap_y).astype(np.float32)
    land_sdf = _compute_sdf_wrapped(base_land, wrap_x=wrap_x, wrap_y=wrap_y, clamp=6.0)
    cur_land = _bilinear_sample_wrapped(land_sdf, sr[:, None], sc[None, :], wrap_x=wrap_x, wrap_y=wrap_y) > 0.0
    cur_lake = np.zeros_like(cur_land)
    if base_lake is not None and np.any(base_lake):
        lk_sdf = _compute_sdf_wrapped(base_lake, wrap_x=wrap_x, wrap_y=wrap_y, clamp=6.0)
        cur_lake = (_bilinear_sample_wrapped(lk_sdf, sr[:, None], sc[None, :], wrap_x=wrap_x, wrap_y=wrap_y) > 0.0) & cur_land
    cur_river = np.zeros_like(cur_land)
    # How much of each window cell is built grain (0 on the macro ground the
    # map draws its own way, 1 inside a patch, feathered between).
    cover = np.zeros(cur_land.shape, dtype=np.float32)

    # Cascade built tiers coarsest -> finest with 4-cell smooth boundary feather.
    for row in chosen:
        per = int(row["per"])
        lfh, lfw = std_h * per, std_w * per
        lr0 = int(math.floor(tr0 * per / float(top_per))) - 1
        lr1 = int(math.ceil(tr1 * per / float(top_per))) + 2
        lc0 = int(math.floor(tc0 * per / float(top_per))) - 1
        lc1 = int(math.ceil(tc1 * per / float(top_per))) + 2
        if not wrap_y:
            lr0, lr1 = max(0, lr0), min(lfh, lr1)
        if not wrap_x:
            lc0, lc1 = max(0, lc0), min(lfw, lc1)
        le, ll, lrv, llk, lknown = _read_tier_wrapped(row, lr0, lr1, lc0, lc1, lfh, lfw, wrap_x, wrap_y)
        if not lknown.any():
            continue
        # Fill unowned (~lknown) cells from cur_elev / cur_land BEFORE sampling or cropping
        # so bilinear interpolation across sparse patch edges never mixes real elevation with 0.0 m.
        cr_l = (np.arange(lr0, lr1, dtype=np.float64) + 0.5) * (top_per / float(per)) - 0.5 - tr0
        cc_l = (np.arange(lc0, lc1, dtype=np.float64) + 0.5) * (top_per / float(per)) - 0.5 - tc0
        if lknown.all():
            le_pad, ll_pad = le, ll
        else:
            bg_e = _bilinear_sample_wrapped(cur_elev, cr_l[:, None], cc_l[None, :]).astype(np.float32)
            bg_l = _bilinear_sample_wrapped(cur_land.astype(np.float32), cr_l[:, None], cc_l[None, :]) >= 0.5
            le_pad = np.where(lknown, le, bg_e).astype(np.float32)
            ll_pad = np.where(lknown, ll, bg_l)

        if per == top_per:
            # Exact 1:1 crop inside target window.
            rr_s = slice(tr0 - lr0, tr1 - lr0)
            cc_s = slice(tc0 - lc0, tc1 - lc0)
            fe, fl, frv, flk, fk = le_pad[rr_s, cc_s], ll_pad[rr_s, cc_s], lrv[rr_s, cc_s], llk[rr_s, cc_s], lknown[rr_s, cc_s]
        else:
            qr = ((np.arange(tr0, tr1, dtype=np.float64) + 0.5) * per / float(top_per) - 0.5) - lr0
            qc = ((np.arange(tc0, tc1, dtype=np.float64) + 0.5) * per / float(top_per) - 0.5) - lc0
            fk_f = _bilinear_sample_wrapped(lknown.astype(np.float32), qr[:, None], qc[None, :])
            fk = fk_f >= 0.5
            fe = _bilinear_sample_wrapped(le_pad, qr[:, None], qc[None, :]).astype(np.float32)
            fl_sdf = csd._compute_sdf(ll_pad, clamp=6.0)
            fl = _bilinear_sample_wrapped(fl_sdf, qr[:, None], qc[None, :]) > 0.0
            ri = np.clip(np.rint(qr).astype(np.int64), 0, le.shape[0] - 1)
            ci = np.clip(np.rint(qc).astype(np.int64), 0, le.shape[1] - 1)
            frv = lrv[np.ix_(ri, ci)]
            flk = llk[np.ix_(ri, ci)] & fl

        if fk.all():
            cur_elev, cur_land, cur_river, cur_lake = fe, fl, frv, flk
            cover[:] = 1.0
        else:
            import cv2 as _cv2
            dist_in = _cv2.distanceTransform(fk.astype(np.uint8), _cv2.DIST_L2, 3)
            t_r = np.clip((dist_in - np.float32(0.5)) / np.float32(10.0), np.float32(0.0), np.float32(1.0))
            w_f = (t_r * t_r * (np.float32(3.0) - np.float32(2.0) * t_r)).astype(np.float32)
            cur_elev = np.where(w_f >= 1.0, fe, np.where(w_f <= 0.0, cur_elev, cur_elev + w_f * (fe - cur_elev))).astype(np.float32)
            f_sdf = csd._compute_sdf(fl, clamp=6.0)
            b_sdf = csd._compute_sdf(cur_land, clamp=6.0)
            cur_land = (b_sdf + w_f * (f_sdf - b_sdf)) > 0.0
            cur_river = np.where(w_f >= 0.5, frv, cur_river)
            cur_lake = np.where(w_f >= 0.5, flk, cur_lake) & cur_land
            cover = np.maximum(cover, w_f)

    return {
        "elevation": cur_elev,
        "land": cur_land,
        "is_river": cur_river,
        "lake": cur_lake,
        "cover": cover,
        "per": top_per,
        "cell_km": float(grid_info.get("cell_km") or 8.8) / float(top_per),
        "r0": tr0, "r1": tr1, "c0": tc0, "c1": tc1,
    }


def sample_world_box(
    world_dir: str,
    r0_f: float,
    r1_f: float,
    c0_f: float,
    c1_f: float,
    out_h: int,
    out_w: int,
    sim_cell_km: float,
    base_elev: np.ndarray,
    base_land: np.ndarray,
    base_lake: Optional[np.ndarray] = None,
) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Sample ``(elev, land, slope)`` directly from the active World Map
    ``world_steep`` adaptive mesh for Empire Sim / Continent submaps."""
    ws = state(world_dir)
    if not ws:
        return None
    base_cell_km = float((ws.get("grid") or {}).get("cell_km") or 8.8)
    ratio = base_cell_km / max(float(sim_cell_km), 1e-4)
    if ratio <= 1.15:
        return None
    needed_per = int(2 ** math.ceil(math.log2(min(64.0, max(2.0, ratio)))))
    win = read_feathered_world_window(world_dir, needed_per, r0_f, r1_f + 1.0, c0_f, c1_f + 1.0,
                                      base_elev, base_land, base_lake)
    if win is None:
        return None
    per = int(win["per"])
    qr = np.linspace(r0_f * per + 0.5 * per - 0.5, r1_f * per + 0.5 * per - 0.5, out_h) - win["r0"]
    qc = np.linspace(c0_f * per + 0.5 * per - 0.5, c1_f * per + 0.5 * per - 0.5, out_w) - win["c0"]
    elev_out = _bilinear_sample_wrapped(win["elevation"], qr[:, None], qc[None, :]).astype(np.float32)
    l_sdf = csd._compute_sdf(win["land"], clamp=6.0)
    land_out = _bilinear_sample_wrapped(l_sdf, qr[:, None], qc[None, :]) > 0.0
    cell_m = max(100.0, float(sim_cell_km) * 1000.0)
    gy_e, gx_e = np.gradient(elev_out, cell_m)
    slope_out = np.clip(np.hypot(gx_e, gy_e), 0.0, 0.5).astype(np.float32)
    return elev_out, land_out, slope_out
