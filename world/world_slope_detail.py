"""Unified Ringworld World Map slope-cell rebuild, post-grain canyon erosion,
and auto-fed submap / Empire Builder adaptive terrain mesh.

Runs the Fritsch-Carlson monotone PCHIP XY slope-to-cell-size curve directly
on the Ringworld **World Map** (targeting ~8.8 km macro simulation cells on
high/balanced hardware, cascading sparse 64x64 software micro-patches down to
~275 m or ~137 m), strictly separating terrain generation from fluvial carving:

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
   (evaluating the XY curve on incised canyon wall slopes) -> wide compound
   terraced cliff-bench-cliff & dendritic side-ravine canyon carving
   (purely erosive ``np.minimum``, zero damming, zero beading), downsampled
   back onto the macro sheet.
4. Stage-3 full World re-simulation (``flat_climate`` with
   ``authored_ground=True``, ``flat_ground``, ``flat_regions``,
   ``flat_peoples`` keeping surviving places, ``flat_publish``, ``flat_atlas``,
   ``draw_maps``) into out-of-tree staging, then atomic swap with
   ``world_slope_prev`` for instant (< 50 ms) bidirectional A/B rollback.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import threading
import time
from collections import OrderedDict
from dataclasses import replace
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import continent_slope_detail as csd
from .ui_text import Text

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
TARGET_MACRO_KM_HIGH = 8.8
TARGET_MACRO_KM_LOW = 17.6
MAX_MACRO_CELLS_HIGH = 1_400_000
MAX_MACRO_CELLS_LOW = 360_000
STEEP_BYTES_PER_CELL = 2.0
BYTES_PER_PATCH = int(PATCH_CELLS * PATCH_CELLS * STEEP_BYTES_PER_CELL)
SECONDS_PER_PATCH_ONE_CORE = 0.0022
BASE_WORKER_RAM_BYTES = 260 * 1024 ** 2
BYTES_PER_ACTIVE_PATCH_RAM = 26 * 1024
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
    """Return ``(cfg_scaled, grid)`` targeting ~8.8 km macro cells on balanced/high
    hardware (~17.6 km on low-tier), or keeping saved dimensions when already <= 9.5 km."""
    from .planar_grid import planar_grid_for

    cur_grid = planar_grid_for(cfg)
    sheet_w = float(cur_grid.width_km)
    sheet_h = float(cur_grid.height_km)
    if cur_grid.cell_km <= 9.5:
        return cfg, cur_grid

    is_low = str(hw.get("tier") or "") == "low"
    target_km = TARGET_MACRO_KM_LOW if is_low else TARGET_MACRO_KM_HIGH
    max_cells = MAX_MACRO_CELLS_LOW if is_low else MAX_MACRO_CELLS_HIGH
    desired_cells = int(round((sheet_w * sheet_h) / (target_km * target_km)))
    desired_cells = max(int(cfg.width) * int(cfg.height), min(max_cells, desired_cells))
    aspect = max(0.05, sheet_w / max(sheet_h, 1.0))
    new_h = max(16, int(round(math.sqrt(desired_cells / aspect))))
    new_w = max(16, int(round(new_h * aspect)))
    # Preserve exact aspect ratio so planar_grid_for produces square ~target_km cells.
    scaled_cfg = replace(cfg, width=int(new_w), height=int(new_h))
    grid = planar_grid_for(scaled_cfg)
    return scaled_cfg, grid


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
    payload = {
        "cfg": cfg_scaled,
        "cfg_dict": cfg_dict,
        "grid": grid,
        "macro_cell_km": float(grid.cell_km),
        "sea_level_m": sea_level,
        "valid": valid,
        "slope": slope,
        "coast": coast,
        "river": river,
        "disk_bytes_current": int(os.path.getsize(wd_path)),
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
    fractal = csd.DEFAULT_FRACTAL_STEEP_FACTOR
    max_oct = int(round(math.log2(max_per)))
    coast_patches = csd._sample_coast_patches(coast)
    river_patches = csd._sample_coast_patches(river) if river.any() else {}

    tiers = []
    total_patches = 0
    total_cells = 0
    for k in range(1, max_oct + 1):
        per = 2 ** k
        cell_km = std_cell_km / per
        projected_slope = slope * (fractal ** max(0, k - 1))
        ell = csd.eval_pchip_log2(knots, projected_slope, std_cell_km, min_cell_km)
        active = valid & (ell > (k - 1) + 0.05)
        is_shore = shoreline_enabled and per <= shoreline_per
        is_riv = rivers_enabled and river.any() and per <= rivers_per
        if per <= PATCH_CELLS:
            block = PATCH_CELLS // per
            combined = active
            if is_shore:
                combined = combined | coast
            if is_riv:
                combined = combined | river
            patches = csd._grid_patch_coverage(combined, block)
        else:
            raw_cells = float(active.sum())
            patches = int(round(raw_cells * (per / PATCH_CELLS) * 0.45)) if raw_cells > 0 else 0
            if is_shore:
                patches += coast_patches.get(str(per), 0)
            if is_riv:
                patches += river_patches.get(str(per), 0)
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
    macro_sim_bytes = int(grid.w * grid.h * 26)
    est_disk = steep_disk_bytes + macro_sim_bytes
    cur_rec = read_record(world_dir)
    current_disk = int(cur_rec.get("disk_bytes") or inp.get("disk_bytes_current") or 0)
    workers = max(1, int(hw.get("workers", 4)))
    est_ram = int(BASE_WORKER_RAM_BYTES + total_patches * BYTES_PER_ACTIVE_PATCH_RAM + grid.w * grid.h * 180)
    macro_secs = 4.0 + 13.0 * (grid.w * grid.h / 1_000_000.0)
    est_seconds = round(macro_secs + total_patches * SECONDS_PER_PATCH_ONE_CORE / max(1.0, min(workers, 4.0) * 0.72), 2)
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
        "fits_memory": True if avail_ram <= 0 else (est_ram <= int(avail_ram * 0.85)),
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
    base_macro_elev: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Subdivide parent patch window by 2x using sub-Nyquist slope-aligned ridge
    folds, smooth 3-pass binomial high-pass conservation (zero 2x2 block-locking),
    zero-overshoot Euclidean SDF shorelines, and strict 1-cell upland pit guards."""
    from . import shaded_atlas as sa
    from .continent_views import _cubic_read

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

    p64 = np.asarray(p_elev, dtype=np.float64)
    coef = sa.bspline_coefficients(p64, dtype=np.float64)
    rr = np.arange(halo_r, halo_r + core_h, dtype=np.float64)
    cc = np.arange(halo_c, halo_c + core_w, dtype=np.float64)
    sub_r = np.empty(core_h * 2, dtype=np.float64)
    sub_r[0::2] = rr - 0.25
    sub_r[1::2] = rr + 0.25
    sub_c = np.empty(core_w * 2, dtype=np.float64)
    sub_c[0::2] = cc - 0.25
    sub_c[1::2] = cc + 0.25

    t_r = sa.bspline_taps(sub_r, ph)
    t_c = sa.bspline_taps(sub_c, pw)
    t_rd1 = sa.bspline_taps_d1(sub_r, ph)
    t_cd1 = sa.bspline_taps_d1(sub_c, pw)
    t_rd2 = sa.bspline_taps_d2(sub_r, ph)
    t_cd2 = sa.bspline_taps_d2(sub_c, pw)

    if level_k == 1 and base_macro_elev is not None:
        # Gentle domain warp at k=1 shatters macro tectonic grid-plaid alignment cleanly.
        dw_y = 0.26 * (0.68 * sa._tri_octave(gy_2d, gx_2d, 0.55, seed + 31)
                       + 0.32 * sa._tri_octave(gy_2d, gx_2d, 1.15, seed + 47))
        dw_x = 0.26 * (0.68 * sa._tri_octave(gy_2d, gx_2d, 0.55, seed + 59)
                       + 0.32 * sa._tri_octave(gy_2d, gx_2d, 1.15, seed + 73))
        base = sa.bspline_read(coef, sub_r[:, None] + dw_y, sub_c[None, :] + dw_x)
    else:
        base = _cubic_read(coef, t_r, t_c)

    z_rr = _cubic_read(coef, t_rd2, t_c)
    z_cc = _cubic_read(coef, t_r, t_cd2)
    z_rc = _cubic_read(coef, t_rd1, t_cd1)
    zr = _cubic_read(coef, t_rd1, t_c)
    zc = _cubic_read(coef, t_r, t_cd1)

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
    wx = sa._tri_octave(gy_2d, gx_2d, 0.08 * per, seed + 101 * level_k)
    wy = sa._tri_octave(gy_2d, gx_2d, 0.08 * per, seed + 211 * level_k)
    sy_w = gy_2d + (0.20 / per) * (wx - 0.45 * (zr * inv_g) * wy)
    sx_w = gx_2d + (0.20 / per) * (wy - 0.45 * (zc * inv_g) * wx)
    n1 = sa._tri_octave(sy_w, sx_w, 0.11 * per, seed + 17 * level_k)
    n2 = sa._tri_octave(sy_w, sx_w, 0.22 * per, seed + 53 * level_k + 13)
    fbm = (0.72 * n1 + 0.28 * n2).astype(np.float64)
    crest = np.power(np.maximum(0.0, 1.0 - np.abs(fbm)), 1.30)
    ridge = 0.65 * (crest - 0.56) + 0.35 * fbm

    alpha_smooth = _soften_wrapped(alpha_parent.astype(np.float32), 2).astype(np.float64)
    alpha_2x = np.repeat(np.repeat(alpha_smooth, 2, axis=0), 2, axis=1)
    relief_2x = np.repeat(np.repeat(local_relief, 2, axis=0), 2, axis=1)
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
        w1y = sa._tri_octave(gy_2d, gx_2d, 1.3, seed + 911)
        w1x = sa._tri_octave(gy_2d, gx_2d, 1.3, seed + 983)
        w2y = sa._tri_octave(gy_2d, gx_2d, 2.9, seed + 1423)
        w2x = sa._tri_octave(gy_2d, gx_2d, 2.9, seed + 1511)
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
    downstream: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Build spatially bucketed, wrap-safe hydraulic canyon segments from
    ``courses_for_reaches`` polylines with smooth headwater tapers, continuous
    confluence/outlet overlap, downstream monotone thalwegs, and wall steepness."""
    h, w = int(grid.h), int(grid.w)
    base_cell_km = float(grid.cell_km)
    wrap_x = bool(grid.wraps)
    wrap_y = bool(grid.wraps_y)
    down_flat = None if downstream is None else np.asarray(downstream, dtype=np.int64).reshape(-1)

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

        # Extend tributary endpoint onto its downstream receiver cell center so zero
        # caterpillar gaps occur at confluences or lake outlets.
        if path_c.size > 0 and down_flat is not None:
            last_c = int(path_c[-1])
            if 0 <= last_c < down_flat.size:
                rec_c = int(down_flat[last_c])
                if 0 <= rec_c < h * w and rec_c != last_c:
                    rx_t = float(rec_c % w) + 0.5
                    ry_t = float(rec_c // w) + 0.5
                    if wrap_x:
                        rx_t += w * round((float(pts_a[-1, 0]) - rx_t) / w)
                    if wrap_y:
                        ry_t += h * round((float(pts_a[-1, 1]) - ry_t) / h)
                    if math.hypot(rx_t - float(pts_a[-1, 0]), ry_t - float(pts_a[-1, 1])) > 0.25:
                        pts_a = np.vstack([pts_a, [rx_t, ry_t]])
                        path_c = np.append(path_c, rec_c)

        cs = pts_a[:, 0] - 0.5
        rs = pts_a[:, 1] - 0.5
        q_m = float(rch.get("max_discharge_m3s") or rch.get("mean_discharge_m3s") or 20.0)
        is_headwater = (not bool(rch.get("upstream_reaches"))) and (q_m < 45.0)
        ds_km = np.hypot(np.diff(rs), np.diff(cs)) * base_cell_km
        s_km = np.concatenate(([0.0], np.cumsum(ds_km)))
        hw_t = np.clip(s_km / 45.0, 0.0, 1.0) if is_headwater else np.ones_like(s_km)
        hw_fade = hw_t * hw_t * (3.0 - 2.0 * hw_t)

        z_plat = np.atleast_1d(_bilinear_sample_wrapped(z_base, rs, cs, wrap_x=wrap_x, wrap_y=wrap_y)).astype(np.float64)
        q_fac = 0.35 + 0.65 * float(np.clip(math.log1p(max(0.0, q_m)) / 7.5, 0.15, 1.0))
        inc_target = hw_fade * np.clip(0.58 * np.maximum(0.0, z_plat - (sea_level_m + 65.0)) * q_fac, 4.0, 950.0)
        zb = np.where(z_plat > sea_level_m + 1.0, np.maximum(sea_level_m + 0.5, z_plat - inc_target), z_plat)
        for i in range(1, zb.size):
            if zb[i] > zb[i - 1]:
                zb[i] = zb[i - 1]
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
            "q_m": q_m, "zb": zb,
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

    for item in prepared:
        rs, cs = item["rs"], item["cs"]
        z_plat, hw_fade, q_m, zb = item["z_plat"], item["hw_fade"], item["q_m"], item["zb"]
        depth = np.maximum(0.0, z_plat - zb)
        w_chan = float(np.clip(0.16 + 0.052 * (max(q_m, 0.05) ** 0.42), 0.16, 1.8))
        w_val = (0.25 + 0.75 * hw_fade) * np.clip(
            w_chan * 2.0 + 11.5 * (depth / 1000.0) * (0.65 + 0.35 * min(1.0, math.log1p(max(0.0, q_m)) / 7.5)),
            0.9, 11.5,
        )
        wc_arr = w_chan * (0.20 + 0.80 * hw_fade)

        for i in range(zb.size - 1):
            wv_max = float(max(w_val[i], w_val[i + 1]))
            d_max = float(max(depth[i], depth[i + 1]))
            wc_avg = float(0.5 * (wc_arr[i] + wc_arr[i + 1]))
            wall_deg = math.degrees(math.atan2(d_max, max(wv_max - 0.5 * wc_avg, 0.2) * 1000.0))
            c_a, c_b = float(cs[i]), float(cs[i + 1])
            r_a, r_b = float(rs[i]), float(rs[i + 1])
            if wrap_x:
                # Re-center segment into [0, w) and duplicate when straddling the wrap seam.
                mid_c = 0.5 * (c_a + c_b)
                shift = math.floor(mid_c / w) * w
                c_a -= shift
                c_b -= shift
                copies = [0.0]
                pad_c = (wv_max * 1.55) / base_cell_km + 0.1
                if min(c_a, c_b) - pad_c < 0.0:
                    copies.append(float(w))
                if max(c_a, c_b) + pad_c >= float(w):
                    copies.append(-float(w))
            else:
                copies = [0.0]
            for dx in copies:
                r0_l.append(r_a); c0_l.append(c_a + dx)
                r1_l.append(r_b); c1_l.append(c_b + dx)
                zb0_l.append(float(zb[i])); zb1_l.append(float(zb[i + 1]))
                wv0_l.append(float(w_val[i])); wv1_l.append(float(w_val[i + 1]))
                wc0_l.append(float(wc_arr[i])); wc1_l.append(float(wc_arr[i + 1]))
                d0_l.append(float(depth[i])); d1_l.append(float(depth[i + 1]))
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
    }


def _carve_compound_canyons_on_patch(
    elev: np.ndarray, land: np.ndarray, lake: np.ndarray,
    r0: int, c0: int, per: int, base_cell_km: float,
    seed: int, canyon_idx: Mapping[str, Any],
) -> Tuple[np.ndarray, np.ndarray]:
    """Carve compound cliff-bench-cliff + dendritic side-ravine canyons on one
    patch using purely erosive ``np.minimum`` (zero damming, zero beading)."""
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

    from . import shaded_atlas as sa
    seg_ids = np.unique(np.concatenate(parts))
    child_km = base_cell_km / float(per)
    gy_std = (r0 + np.arange(ph, dtype=np.float64) + 0.5) / float(per) - 0.5
    gx_std = (c0 + np.arange(pw, dtype=np.float64) + 0.5) / float(per) - 0.5
    gy_p, gx_p = gy_std[:, None], gx_std[None, :]
    py_2d, px_2d = gy_p.astype(np.float32), gx_p.astype(np.float32)

    # Sweeping amphitheater & headland-buttress frequencies (3.6-7.6 km wavelengths)
    # for clean Grand-Canyon walls with zero Nyquist coral pitting.
    rim_w1 = sa._tri_octave(gy_p, gx_p, 1.15, seed + 0x711)
    rim_w2 = sa._tri_octave(gy_p, gx_p, 2.45, seed + 0x823)
    spur_w = sa._tri_octave(gy_p, gx_p, 4.2, seed + 0x935)
    wall_mod = np.clip(1.0 + 0.26 * (0.65 * rim_w1 + 0.35 * rim_w2) + 0.14 * spur_w,
                       0.68, 1.45).astype(np.float32)

    sr0_a, sc0_a = canyon_idx["r0"], canyon_idx["c0"]
    sr1_a, sc1_a = canyon_idx["r1"], canyon_idx["c1"]
    szb0, szb1 = canyon_idx["zb0"], canyon_idx["zb1"]
    swv0, swv1 = canyon_idx["wv0"], canyon_idx["wv1"]
    swc0, swc1 = canyon_idx["wc0"], canyon_idx["wc1"]
    sd0, sd1 = canyon_idx["d0"], canyon_idx["d1"]
    cell_km_f = np.float32(base_cell_km)

    u_min = np.full((ph, pw), 1.0, dtype=np.float32)
    d_min_km = np.full((ph, pw), np.inf, dtype=np.float32)
    wc_sel_min = np.full((ph, pw), 0.16, dtype=np.float32)
    di_sel_min = np.zeros((ph, pw), dtype=np.float32)
    zb_num = np.zeros((ph, pw), dtype=np.float32)
    zb_den = np.zeros((ph, pw), dtype=np.float32)
    rr_i = np.arange(ph)[:, None]
    cc_i = np.arange(pw)[None, :]

    for start in range(0, seg_ids.size, 24):
        ids = seg_ids[start:start + 24]
        ar = sr0_a[ids][:, None, None]
        ac = sc0_a[ids][:, None, None]
        abr = sr1_a[ids][:, None, None] - ar
        abc = sc1_a[ids][:, None, None] - ac
        L2 = abr * abr + abc * abc + np.float32(1e-12)
        apr = py_2d[None, :, :] - ar
        apc = px_2d[None, :, :] - ac
        t = np.clip((apr * abr + apc * abc) / L2, np.float32(0.0), np.float32(1.0))
        dist_km = np.sqrt((apr - t * abr) ** 2 + (apc - t * abc) ** 2) * cell_km_f
        wv = swv0[ids][:, None, None] + t * (swv1[ids] - swv0[ids])[:, None, None]
        wc = swc0[ids][:, None, None] + t * (swc1[ids] - swc0[ids])[:, None, None]
        zb = szb0[ids][:, None, None] + t * (szb1[ids] - szb0[ids])[:, None, None]
        di = sd0[ids][:, None, None] + t * (sd1[ids] - sd0[ids])[:, None, None]
        w_eff = np.maximum(wv * wall_mod[None, :, :], np.float32(1.25 * child_km))
        dist_eff = np.maximum(np.float32(0.0), dist_km - np.maximum(np.float32(0.32 * child_km), np.float32(0.45) * wc))
        u_e = np.clip(dist_eff / w_eff, np.float32(0.0), np.float32(1.0))
        inside = u_e < np.float32(1.0)
        if not inside.any():
            continue
        one_minus = np.float32(1.0) - u_e * u_e
        wt = np.where(inside, one_minus * one_minus, np.float32(0.0))
        zb_num += np.sum(wt * zb, axis=0)
        zb_den += np.sum(wt, axis=0)
        arg_u = np.argmin(u_e, axis=0)
        u_best = u_e[arg_u, rr_i, cc_i]
        d_best = dist_km[arg_u, rr_i, cc_i]
        wc_b = wc[arg_u, rr_i, cc_i]
        di_b = di[arg_u, rr_i, cc_i]
        better = u_best < u_min
        u_min = np.where(better, u_best, u_min)
        di_sel_min = np.where(better, di_b, di_sel_min)
        closer = d_best < d_min_km
        d_min_km = np.where(closer, d_best, d_min_km)
        wc_sel_min = np.where(closer, wc_b, wc_sel_min)

    active = land & (~lake) & (u_min < np.float32(1.0)) & (zb_den > np.float32(0.0))
    if not active.any():
        return elev, np.zeros_like(land)
    zb_b = np.where(zb_den > np.float32(0.0), zb_num / np.maximum(zb_den, np.float32(1e-12)), elev)
    # Strictly monotone stepped stratum profile modulated by buttress/alcove convexity.
    u = np.clip(u_min, np.float32(0.0), np.float32(1.0))
    p_wall = np.clip(np.float32(1.05) - np.float32(0.22) * spur_w, np.float32(0.82), np.float32(1.28)).astype(np.float32)
    u_m = np.power(u, p_wall)
    canyon_gate = np.clip((di_sel_min - np.float32(100.0)) / np.float32(240.0), np.float32(0.0), np.float32(1.0))
    base_prof = np.float32(3.0) * u_m * u_m - np.float32(2.0) * u_m * u_m * u_m
    bench_step = np.float32(0.075) * canyon_gate * np.sin(np.float32(2.0 * math.pi) * u_m)
    phi = np.clip(base_prof + bench_step, np.float32(0.0), np.float32(1.0))
    z_canyon = zb_b + phi * np.maximum(np.float32(0.0), elev - zb_b)
    out_elev = np.where(active & (elev > zb_b), np.minimum(elev, z_canyon), elev).astype(np.float32)
    riv_mask = land & (~lake) & (d_min_km <= np.maximum(np.float32(0.55 * child_km), np.float32(0.35) * wc_sel_min))
    out_elev = _cap_one_cell_upland_pits(out_elev, land, lake | riv_mask, 0.0,
                                         wrap_x=False, wrap_y=False, passes=2)
    return out_elev, riv_mask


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

    # Copy overlapping built parent patches with cylindrical seam wrapping.
    n_py = (ph + PATCH_CELLS - 1) // PATCH_CELLS
    n_px = (pw + PATCH_CELLS - 1) // PATCH_CELLS
    bh, bw = br1 - br0, bc1 - bc0
    for wr_idx in range(br0, br1):
        pass  # avoid pixel loops; iterate patch tiles overlapping wrapped intervals
    r_tiles = range(br0 // PATCH_CELLS, (br1 - 1) // PATCH_CELLS + 1)
    c_tiles = range(bc0 // PATCH_CELLS, (bc1 - 1) // PATCH_CELLS + 1)
    for tpy in r_tiles:
        if not wrap_y and (tpy < 0 or tpy >= n_py):
            continue
        ppy = tpy % n_py if wrap_y else tpy
        tr0 = tpy * PATCH_CELLS
        for tpx in c_tiles:
            if not wrap_x and (tpx < 0 or tpx >= n_px):
                continue
            ppx = tpx % n_px if wrap_x else tpx
            patch = parent_patches.get((ppy, ppx))
            if patch is None:
                continue
            tc0 = tpx * PATCH_CELLS
            tr1, tc1 = tr0 + patch[0].shape[0], tc0 + patch[0].shape[1]
            ar0, ar1 = max(br0, tr0), min(br1, tr1)
            ac0, ac1 = max(bc0, tc0), min(bc1, tc1)
            if ar0 >= ar1 or ac0 >= ac1:
                continue
            ds = (slice(ar0 - br0, ar1 - br0), slice(ac0 - bc0, ac1 - bc0))
            ss = (slice(ar0 - tr0, ar1 - tr0), slice(ac0 - tc0, ac1 - tc0))
            oe[ds] = patch[0][ss]
            ol[ds] = patch[1][ss]
            olk[ds] = patch[2][ss]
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
    from .manifest import atomic_write_json
    written, removed = _staged_changes(stage, before)
    entries = sorted(set(written) | set(removed))
    prev = world_previous_dir(world_dir)
    holding = prev + ".incoming"
    with _LOCK:
        _remove(holding)
        _exchange(world_dir, stage, entries, holding)
        meta = dict(prev_meta, entries=entries, live=_live_stamp(world_dir))
        atomic_write_json(os.path.join(holding, PREV_META_NAME), meta)
        _remove(prev)
        os.replace(holding, prev)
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
    with _LOCK:
        _remove(holding)
        _exchange(world_dir, prev, entries, holding)
        atomic_write_json(os.path.join(holding, PREV_META_NAME),
                          dict(cur_meta, entries=entries, live=_live_stamp(world_dir)))
        _remove(prev)
        os.replace(holding, prev)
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
    from . import flat_atlas, flat_climate, flat_hydrology, flat_world
    from .manifest import atomic_write_json
    from .river_course import courses_for_reaches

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

            hollows = flat_hydrology.settle_hollows(grid, tec.elevation, tec.land)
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

            def _build_patch(k: int, py: int, px: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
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
                return _refine_world_patch(
                    pe, pl, plk, pv, pcst,
                    pr0, pc0, p_core_h, p_core_w,
                    std_cell_km / (2 ** (k - 1)), k, knots, std_cell_km, min_cell_km,
                    sea_level, seed, shoreline_enabled, shoreline_per,
                    land_sdf, lake_sdf, wrap_x, wrap_y, grid.h, grid.w,
                    base_macro_elev=z_macro if k == 1 else None,
                )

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
                    cur_map[(py, px)] = _build_patch(k, py, px)
                tier_patches[k] = cur_map
                tier_active[k] = set(coords)
                log(f"[world-slope] Stage 1 steep_{per} ({tier_cell_km:.3f} km): {len(cur_map)} grain patches")

            # ------------------------------------------------------------------
            # Stage 2: Post-grain river splines, dynamic canyon promotion & carve
            # ------------------------------------------------------------------
            _check_stop()
            progress(0.40, Text("Routing rivers over the finer ground…"))
            # Apply Stage-1 shoreline elevation reconciliation gently on k=1 macro cells.
            z_route = z_macro.copy()
            land_route = tec.land.copy()
            if 1 in tier_patches and tier_patches[1]:
                k1_sum = np.zeros((grid.h, grid.w), dtype=np.float64)
                k1_cnt = np.zeros((grid.h, grid.w), dtype=np.float64)
                for (py, px), (pe, _pl, _plk) in tier_patches[1].items():
                    r0, c0 = py * PATCH_CELLS, px * PATCH_CELLS
                    mr0, mc0 = r0 // 2, c0 // 2
                    ch_m = min(pe.shape[0] // 2, grid.h - mr0)
                    cw_m = min(pe.shape[1] // 2, grid.w - mc0)
                    if ch_m > 0 and cw_m > 0:
                        blk = pe[:ch_m * 2, :cw_m * 2].reshape(ch_m, 2, cw_m, 2).mean(axis=(1, 3))
                        k1_sum[mr0:mr0 + ch_m, mc0:mc0 + cw_m] += blk
                        k1_cnt[mr0:mr0 + ch_m, mc0:mc0 + cw_m] += 1.0
                has_k1 = k1_cnt > 0.0
                z_route = np.where(has_k1, k1_sum / np.maximum(k1_cnt, 1.0), z_route).astype(np.float32)

            clim_route = flat_climate.simulate(
                grid, cfg_stage, sun, z_route, land_route,
                globe_biomes=tec.globe_biomes,
                authored_ground=False,
            )
            reaches = [dict(r) for r in flat_atlas.river_reaches(
                clim_route.river & land_route & ~clim_route.lake, clim_route.downstream,
                clim_route.water.drainage_km2, clim_route.water.discharge_mean_m3s,
                elevation=z_route, land=land_route,
                discharge_min_m3s=clim_route.water.discharge_min_m3s,
                discharge_peak_m3s=clim_route.water.discharge_peak_m3s,
                cell_km=std_cell_km, wraps=(wrap_x, wrap_y),
            ) if len(r.get("path", ())) >= 2]
            courses_for_reaches(
                reaches, grid.w, grid.h, land=land_route, lake=clim_route.lake, elevation=z_route,
                receiver=clim_route.downstream, dlon_km=np.full((grid.h, grid.w), std_cell_km),
                dlat_km=std_cell_km, meander_scale=float(cfg.channel_meander_scale or 1.0),
                seed=int(cfg.seed), planar=(wrap_x, wrap_y),
            )

            canyon_idx = _build_world_canyon_segments(
                reaches, z_route, grid, sea_level, downstream=clim_route.downstream,
            ) if rivers_enabled else {"buckets": {}, "segment_count": 0}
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
                        pad_c = (wv_max * 1.55) / std_cell_km + 0.15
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
            finest_macro_sum = np.zeros((grid.h, grid.w), dtype=np.float64)
            finest_macro_cnt = np.zeros((grid.h, grid.w), dtype=np.float64)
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
                        # Record finest canyon incision onto macro sheet via lower-envelope blend.
                        if k == 1 or prv_out.any():
                            mr0, mc0 = r0 // per, c0 // per
                            mr1 = min(grid.h, (r0 + pe_out.shape[0] + per - 1) // per)
                            mc1 = min(grid.w, (c0 + pe_out.shape[1] + per - 1) // per)
                            if k == 1:
                                ch_m = min(pe_out.shape[0] // 2, grid.h - mr0)
                                cw_m = min(pe_out.shape[1] // 2, grid.w - mc0)
                                if ch_m > 0 and cw_m > 0:
                                    blk = pe_out[:ch_m * 2, :cw_m * 2].reshape(ch_m, 2, cw_m, 2).mean(axis=(1, 3))
                                    finest_macro_sum[mr0:mr0 + ch_m, mc0:mc0 + cw_m] += blk
                                    finest_macro_cnt[mr0:mr0 + ch_m, mc0:mc0 + cw_m] += 1.0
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
                tier_patches[k] = {}

            # Update macro elevation with incised canyon terrain while keeping zero 1-cell non-river craters.
            has_macro = finest_macro_cnt > 0.0
            tec.elevation = np.where(has_macro, finest_macro_sum / np.maximum(finest_macro_cnt, 1.0), z_route).astype(np.float32)
            tec.elevation = _cap_one_cell_upland_pits(
                tec.elevation, tec.land, clim_route.lake | clim_route.river, sea_level,
                wrap_x=wrap_x, wrap_y=wrap_y, passes=3,
            )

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

    return {
        "elevation": cur_elev,
        "land": cur_land,
        "is_river": cur_river,
        "lake": cur_lake,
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
