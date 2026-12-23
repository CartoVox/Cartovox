"""Sparse, software-only slope-curve & shoreline-ribbon detail for Ringworlds.

Builds cascading 2x dyadic software micro-patches (64x64 cells per patch,
packed into sparse 512x512 chunk archives under ``continents/<n>/steep/<per>/``)
driven by:

* A Fritsch-Carlson monotone piecewise cubic Hermite (PCHIP) XY spline mapping
  local terrain steepness (degrees) to target cell size (km, log2 axis), and
* An optional 1D shoreline-ribbon refinement band so bays, coves, headlands,
  and estuaries stay sharp for SVG coastline vector tracing without spending
  disk on inland plains or open ocean.

All work is scoped strictly to flat-sheet / Ringworld worlds
(:func:`world.flat_closer.sheet_for` is not None).  Regeneration builds into
staging under ``continents/<n>/.slope-detail/`` (a derived cache) and swaps
atomically with the previous detail for instant rollback / A-B compare.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import continent_generation as cg
from . import continents as cn
from .ui_text import Text
from .windows_safe import replace_file

#: Dyadic subdivision ratios (cells per Standard cell) supported in software.
STEEP_PERS: Tuple[int, ...] = (2, 4, 8, 16, 32, 64, 128)
STEEP_LEVELS: Tuple[str, ...] = tuple(f"steep_{per}" for per in STEEP_PERS)
OVERRIDE_CHOICES_PER: Tuple[int, ...] = (4, 8, 16, 32, 64, 128)
SHORELINE_CHOICES_PER: Tuple[int, ...] = (4, 8, 16, 32)
RIVER_CHOICES_PER: Tuple[int, ...] = (4, 8, 16, 32)
RIVER_BUCKET_CELLS = 4

#: Micro-patch size (cells at target tier) and chunk archive span (cells).
PATCH_CELLS = 64
PARENT_PATCH_CELLS = PATCH_CELLS // 2
CHUNK_CELLS = 512
PARENT_HALO = 8

#: Slope histogram binning: 0.0..45.0 deg in 0.5 deg bins (90 bins).
SLOPE_MAX_DEG = 45.0
HIST_BINS = 90
HIST_STEP_DEG = SLOPE_MAX_DEG / HIST_BINS
CURVE_MAX_DEG = 40.0

#: Ringworld rim-wall exclusion threshold (metres above sea level).
RIM_WALL_M = 9000.0

#: Empirical storage & compute estimates for sparse uint16-quantized chunks
#: (measured ~1.98 B/cell compressed on Pandora Continent #1).
STEEP_BYTES_PER_CELL = 2.0
BYTES_PER_PATCH = int(PATCH_CELLS * PATCH_CELLS * STEEP_BYTES_PER_CELL)
SECONDS_PER_PATCH_ONE_CORE = 0.0024
BASE_WORKER_RAM_BYTES = 180 * 1024 ** 2
BYTES_PER_ACTIVE_PATCH_RAM = 28 * 1024
DEFAULT_TARGET_SECONDS = 12.0

#: Fractal steepening ratio applied per octave when projecting Standard slopes
#: into higher-resolution histogram bins (used when no finer tiles are built).
DEFAULT_FRACTAL_STEEP_FACTOR = 1.32

#: Relative sub-cell relief amplitudes.
SPINE_GAIN_FRAC = 0.22
RIDGE_DETAIL_FRAC = 0.14
COAST_NOISE_FRAC = 0.08
STEEP_SEED_SALT = 0x57EE9

#: Staging / rollback entries inside ``continents/<n>/``.
DETAIL_ENTRIES: Tuple[str, ...] = ("detail.json", "fine", "finest", "steep")
PREV_META_NAME = "previous_meta.json"
_SWAP_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# Guardrails & out-of-tree backup paths
# ---------------------------------------------------------------------------

def is_supported_world(world_dir: str) -> bool:
    """True only for flat-sheet / Ringworld worlds (spherical worlds deferred)."""
    from .flat_closer import sheet_for
    return sheet_for(world_dir) is not None


def require_supported_world(world_dir: str) -> None:
    if not is_supported_world(world_dir):
        raise ValueError(
            "Slope Detail Curve is currently scoped to Ringworld and flat-sheet worlds."
        )


def _world_backup_dir(world_dir: str, number: int) -> str:
    """Staging and the replaced detail live inside the continent's own folder
    (``continents/`` is a derived cache, world/storage.py): skipped by project
    backups, reclaimable, removed with the continent, never across volumes."""
    return os.path.join(cg.continent_dir(world_dir, number), ".slope-detail")


def staging_dir(world_dir: str, number: int) -> str:
    return os.path.join(_world_backup_dir(world_dir, number), "staging")


def previous_dir(world_dir: str, number: int) -> str:
    return os.path.join(_world_backup_dir(world_dir, number), "previous")


def _steep_root(base_dir: str) -> str:
    return os.path.join(base_dir, "steep")


def steep_level_name(per: int) -> str:
    return f"steep_{int(per)}"


def steep_per_of(level: str) -> int:
    if not isinstance(level, str) or not level.startswith("steep_"):
        raise ValueError(f"Unknown steep level {level!r}")
    per = int(level.split("_", 1)[1])
    if per not in STEEP_PERS:
        raise ValueError(f"Unsupported steep subdivision ratio {per}")
    return per


def _sea_level(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        return float(config.get("sea_level_m") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _world_seed(world_dir: str, number: int) -> int:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return int(cg.continent_seed(int(config.get("seed") or 0), int(number))) ^ STEEP_SEED_SALT


# ---------------------------------------------------------------------------
# Hardware telemetry & dynamic minimum cell floor
# ---------------------------------------------------------------------------

def _build_workers(cores: int, pace: str) -> int:
    if pace == "quiet":
        return 1
    if pace == "balanced":
        return max(1, cores // 2)
    return max(1, min(cores, 16))


def hardware_profile(world_dir: str, std_cell_km: Optional[float] = None) -> Dict[str, Any]:
    """Detect live CPU cores, free RAM, free disk, and recommended auto floor."""
    from . import performance as perf
    from .job_costs import machine_room

    saved = perf.read()
    raw_cpus = int(os.cpu_count() or 1)
    configured = saved.get("build_cores")
    cores = int(configured) if configured else raw_cpus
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
    if std_cell_km is not None and std_cell_km > 0:
        for per in OVERRIDE_CHOICES_PER:
            choices.append({
                "per": int(per),
                "cell_km": round(float(std_cell_km) / per, 6),
                "is_auto": per == auto_max_per,
                "is_override": per > auto_max_per,
            })

    return {
        "cores": cores,
        "total_cores": raw_cpus,
        "workers": _build_workers(cores, pace),
        "pace": pace,
        "tier": tier,
        "avail_ram_bytes": int(avail_ram),
        "total_ram_bytes": int(total_ram),
        "free_disk_bytes": disk_free,
        "auto_max_per": int(auto_max_per),
        "auto_min_cell_km": round(float(std_cell_km) / auto_max_per, 6) if std_cell_km else None,
        "override_choices_per": list(OVERRIDE_CHOICES_PER),
        "override_choices": choices,
    }


# ---------------------------------------------------------------------------
# Fritsch-Carlson monotone PCHIP spline in log2(std_cell_km / cell_km)
# ---------------------------------------------------------------------------

def clean_knots(knots: Any, std_cell_km: float, min_cell_km: float) -> List[List[float]]:
    """Validate, clamp, deduplicate, and sort ``[slope_deg, cell_km]`` knots."""
    if not isinstance(knots, (list, tuple)) or len(knots) < 2:
        raise ValueError("Slope curve needs at least two knots.")
    min_cell_km = max(float(min_cell_km), 1e-4)
    std_cell_km = max(float(std_cell_km), min_cell_km)
    rows: List[Tuple[float, float]] = []
    for item in knots:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("Each knot must be [slope_deg, cell_km].")
        try:
            x = float(item[0])
            y = float(item[1])
        except (TypeError, ValueError):
            raise ValueError("Knot values must be numbers.") from None
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("Knot values must be finite.")
        x = min(max(x, 0.0), SLOPE_MAX_DEG)
        y = min(max(y, min_cell_km), std_cell_km)
        rows.append((x, y))
    rows.sort(key=lambda pair: pair[0])
    # Deduplicate near-identical x values, keeping the finest (last) cell size.
    cleaned: List[List[float]] = []
    for x, y in rows:
        if cleaned and abs(x - cleaned[-1][0]) < 1e-3:
            cleaned[-1][1] = y
        else:
            cleaned.append([round(x, 4), round(y, 6)])
    if len(cleaned) < 2:
        raise ValueError("Slope curve needs at least two distinct slope angles.")
    return cleaned


def _pchip_slopes(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Fritsch-Carlson monotone piecewise cubic Hermite tangents."""
    n = x.size
    m = np.zeros(n, dtype=np.float64)
    if n < 2:
        return m
    h = np.diff(x)
    delta = np.diff(y) / np.maximum(h, 1e-12)
    if n == 2:
        m[0] = m[1] = delta[0]
        return m
    for k in range(1, n - 1):
        d0, d1 = delta[k - 1], delta[k]
        if d0 * d1 <= 0.0:
            m[k] = 0.0
        else:
            w1 = 2.0 * h[k] + h[k - 1]
            w2 = h[k] + 2.0 * h[k - 1]
            m[k] = (w1 + w2) / (w1 / d0 + w2 / d1)

    # Non-overshooting endpoint tangents (standard PCHIP three-point formula).
    def _edge(h0, h1, d0, d1):
        val = ((2.0 * h0 + h1) * d0 - h0 * d1) / max(h0 + h1, 1e-12)
        if np.sign(val) != np.sign(d0):
            return 0.0
        if np.sign(d0) != np.sign(d1) and abs(val) > abs(3.0 * d0):
            return 3.0 * d0
        return val

    m[0] = _edge(h[0], h[1], delta[0], delta[1])
    m[-1] = _edge(h[-1], h[-2], delta[-1], delta[-2])
    return m


def eval_pchip_log2(knots: Sequence[Sequence[float]], slopes_deg: Any,
                    std_cell_km: float, min_cell_km: float) -> np.ndarray:
    """Evaluate continuous octave depth ``log2(std_cell_km / target_cell_km)``.

    Returns values clipped to ``[0, log2(std_cell_km / min_cell_km)]`` with zero
    overshoot between knots while preserving intentional local extrema (U-curves).
    """
    cleaned = clean_knots(knots, std_cell_km, min_cell_km)
    xs = np.array([k[0] for k in cleaned], dtype=np.float64)
    ys = np.array([math.log2(max(std_cell_km, 1e-9) / max(k[1], 1e-9)) for k in cleaned],
                  dtype=np.float64)
    max_oct = math.log2(max(std_cell_km, 1e-9) / max(min_cell_km, 1e-9))
    ms = _pchip_slopes(xs, ys)

    s = np.asarray(slopes_deg, dtype=np.float64)
    scalar = s.ndim == 0
    s_flat = np.atleast_1d(s).ravel()
    out = np.empty_like(s_flat, dtype=np.float64)

    left = s_flat <= xs[0]
    right = s_flat >= xs[-1]
    out[left] = ys[0]
    out[right] = ys[-1]
    mid = ~(left | right)
    if mid.any():
        sm = s_flat[mid]
        idx = np.clip(np.searchsorted(xs, sm, side="right") - 1, 0, xs.size - 2)
        h = xs[idx + 1] - xs[idx]
        t = (sm - xs[idx]) / np.maximum(h, 1e-12)
        t2 = t * t
        t3 = t2 * t
        h00 = 2.0 * t3 - 3.0 * t2 + 1.0
        h10 = t3 - 2.0 * t2 + t
        h01 = -2.0 * t3 + 3.0 * t2
        h11 = t3 - t2
        out[mid] = (h00 * ys[idx] + h10 * h * ms[idx]
                    + h01 * ys[idx + 1] + h11 * h * ms[idx + 1])

    out = np.clip(out, 0.0, max(0.0, max_oct))
    if scalar:
        return np.float64(out[0])
    return out.reshape(s.shape)


# ---------------------------------------------------------------------------
# Slope metrics, profile & hardware-optimal Auto-Fit solver
# ---------------------------------------------------------------------------

def steepest_slope_deg(elev: np.ndarray, cell_km: float) -> np.ndarray:
    """8-connected steepest-neighbor slope angle in degrees on ``elev`` (m)."""
    z = np.asarray(elev, dtype=np.float32)
    h, w = z.shape
    if h < 2 or w < 2:
        return np.zeros((h, w), dtype=np.float32)
    cm = np.float32(max(float(cell_km) * 1000.0, 1.0))
    diag = np.float32(math.sqrt(2.0)) * cm
    padded = np.pad(z, 1, mode="edge")
    max_grad = np.zeros((h, w), dtype=np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            dist = diag if (dy != 0 and dx != 0) else cm
            diff = np.abs(z - padded[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]) / dist
            np.maximum(max_grad, diff, out=max_grad)
    return np.rad2deg(np.arctan(max_grad)).astype(np.float32)


def _land_valid_mask(elev: np.ndarray, land: np.ndarray, sea_level_m: float,
                     airless: Optional[np.ndarray] = None) -> np.ndarray:
    valid = np.asarray(land, dtype=bool) & ((np.asarray(elev, dtype=np.float32) - sea_level_m) <= RIM_WALL_M)
    if airless is not None:
        valid &= ~np.asarray(airless, dtype=bool)
    return valid


def _coast_mask(land: np.ndarray) -> np.ndarray:
    ground = np.asarray(land, dtype=bool)
    h, w = ground.shape
    if h < 2 or w < 2:
        return np.zeros_like(ground)
    padded = np.pad(ground, 1, mode="edge")
    coast = np.zeros_like(ground)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            coast |= padded[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] != ground
    return coast


def _grid_patch_coverage(mask: np.ndarray, block_cells: int) -> int:
    """Count non-empty ``block_cells x block_cells`` tiles touching ``mask``."""
    if not mask.any():
        return 0
    h, w = mask.shape
    bh = max(1, int(block_cells))
    if bh == 1:
        return int(mask.sum())
    ph = (h + bh - 1) // bh
    pw = (w + bh - 1) // bh
    padded = np.zeros((ph * bh, pw * bh), dtype=bool)
    padded[:h, :w] = mask
    return int(padded.reshape(ph, bh, pw, bh).any(axis=(1, 3)).sum())


def _compute_sdf(mask: np.ndarray, clamp: float = 8.0) -> np.ndarray:
    """Zero-overshoot Euclidean signed distance field (in cell units):
    positive inside ``mask``, negative outside, zero halfway across edges."""
    import cv2 as _cv2
    m = np.asarray(mask, dtype=np.uint8)
    if not m.any():
        return np.full(m.shape, -clamp, dtype=np.float32)
    if m.all():
        return np.full(m.shape, clamp, dtype=np.float32)
    d_in = _cv2.distanceTransform(m, _cv2.DIST_L2, 5)
    d_out = _cv2.distanceTransform((1 - m).astype(np.uint8), _cv2.DIST_L2, 5)
    return np.clip(np.where(mask, d_in - 0.5, -(d_out - 0.5)), -clamp, clamp).astype(np.float32)


def _debead_standard_elevation(elev: np.ndarray, land: np.ndarray,
                               is_river: np.ndarray, lake: np.ndarray) -> np.ndarray:
    """Cap strict 1-cell closed non-river upland pits on Standard so terrain keeps
    its natural macro valleys without creating artificial rim-dammed craters."""
    z = np.asarray(elev, dtype=np.float32).copy()
    h, w = z.shape
    if h < 3 or w < 3:
        return z
    eligible = (
        np.asarray(land, dtype=bool)
        & ~np.asarray(lake, dtype=bool)
        & ~np.asarray(is_river, dtype=bool)
        & (z > 5.0)
        & (z <= RIM_WALL_M)
    )
    if not eligible.any():
        return z
    for _ in range(3):
        pad = np.pad(z, 1, mode="edge")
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


def _bilinear_sample(arr: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    h, w = arr.shape
    r = np.clip(np.asarray(rows, dtype=np.float64), 0.0, max(0.0, h - 1.0))
    c = np.clip(np.asarray(cols, dtype=np.float64), 0.0, max(0.0, w - 1.0))
    r0 = np.minimum(np.floor(r).astype(np.int64), max(0, h - 1))
    c0 = np.minimum(np.floor(c).astype(np.int64), max(0, w - 1))
    r1 = np.minimum(r0 + 1, max(0, h - 1))
    c1 = np.minimum(c0 + 1, max(0, w - 1))
    fr = r - r0
    fc = c - c0
    a = arr[r0, c0] * (1.0 - fc) + arr[r0, c1] * fc
    b = arr[r1, c0] * (1.0 - fc) + arr[r1, c1] * fc
    return a * (1.0 - fr) + b * fr


def _build_river_spline_index(world_dir: str, number: int,
                              inp: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Build a spatially bucketed hydraulic river-spline index from ``reaches.npz``."""
    from . import continent_views as cv

    raw = inp.get("reaches_data")
    if raw is None:
        rpath = cg.reaches_path(world_dir, number)
        if not rpath or not os.path.isfile(rpath):
            return None
        needed = ("points_km", "reach_start", "reach_count",
                  "reach_discharge_m3s", "reach_downstream")
        with np.load(rpath, allow_pickle=False) as d:
            if not all(k in d.files for k in needed):
                return None
            raw = {k: np.asarray(d[k]) for k in needed}

    pts_km = np.asarray(raw.get("points_km"), dtype=np.float64)
    starts = np.asarray(raw.get("reach_start"), dtype=np.int64)
    counts = np.asarray(raw.get("reach_count"), dtype=np.int64)
    discharge = np.asarray(raw.get("reach_discharge_m3s"), dtype=np.float64)
    downstream = np.asarray(raw.get("reach_downstream"), dtype=np.int64)
    if pts_km.size == 0 or starts.size == 0:
        return None

    eased = cv._eased(pts_km, starts, counts, downstream)
    std_frame = inp["frame"]
    std_cell_km = float(std_frame.cell_km)
    std_h, std_w = int(std_frame.h), int(std_frame.w)
    elev = np.asarray(inp["elevation"], dtype=np.float32)
    z_amb = np.asarray(inp["z_ambient"], dtype=np.float32)
    is_river = np.asarray(inp["is_river"], dtype=bool)
    sea_level = float(inp.get("sea_level_m", 0.0))

    col_s = (eased[:, 0] - float(std_frame.x_min_km)) / std_cell_km - 0.5
    row_s = (float(std_frame.y_max_km) - eased[:, 1]) / std_cell_km - 0.5
    n_pts = row_s.size
    z_amb_v = _bilinear_sample(z_amb, row_s, col_s)

    z_raw_v = _bilinear_sample(elev, row_s, col_s)
    rr_int = np.clip(np.rint(row_s).astype(np.int64), 0, std_h - 1)
    cc_int = np.clip(np.rint(col_s).astype(np.int64), 0, std_w - 1)
    for i in range(n_pts):
        ra = max(0, int(rr_int[i]) - 1)
        rb = min(std_h, int(rr_int[i]) + 2)
        ca = max(0, int(cc_int[i]) - 1)
        cb = min(std_w, int(cc_int[i]) + 2)
        rm = is_river[ra:rb, ca:cb]
        if rm.any():
            z_raw_v[i] = float(elev[ra:rb, ca:cb][rm].min())
    z_bed = np.minimum(z_raw_v, z_amb_v - 1.5)

    n_reaches = int(starts.size)
    for k in range(n_reaches):
        st, cnt = int(starts[k]), int(counts[k])
        if cnt < 3:
            continue
        seg = z_bed[st:st + cnt]
        for _ in range(2):
            seg[1:-1] = 0.25 * seg[:-2] + 0.5 * seg[1:-1] + 0.25 * seg[2:]

    indeg = np.zeros(n_reaches, dtype=np.int32)
    for k in range(n_reaches):
        ds = int(downstream[k])
        if 0 <= ds < n_reaches and ds != k:
            indeg[ds] += 1
    queue = [int(k) for k in range(n_reaches) if indeg[k] == 0]
    order: List[int] = []
    q_idx = 0
    while q_idx < len(queue):
        u = queue[q_idx]
        q_idx += 1
        order.append(u)
        ds = int(downstream[u])
        if 0 <= ds < n_reaches and ds != u:
            indeg[ds] -= 1
            if indeg[ds] == 0:
                queue.append(ds)
    if len(order) < n_reaches:
        seen = set(order)
        order.extend(k for k in range(n_reaches) if k not in seen)

    above_sea = z_amb_v > sea_level
    z_bed = np.where(above_sea, np.maximum(z_bed, sea_level + 0.25), z_bed)
    for u in order:
        st, cnt = int(starts[u]), int(counts[u])
        if cnt <= 0:
            continue
        for i in range(st + 1, st + cnt):
            if z_bed[i] > z_bed[i - 1]:
                z_bed[i] = z_bed[i - 1]
        ds = int(downstream[u])
        if 0 <= ds < n_reaches and ds != u and counts[ds] > 0:
            end_pt = eased[st + cnt - 1]
            dst_st, dst_cnt = int(starts[ds]), int(counts[ds])
            dst_pts = eased[dst_st:dst_st + dst_cnt]
            d2 = np.sum((dst_pts - end_pt[None, :]) ** 2, axis=1)
            hit = int(np.argmin(d2))
            if z_bed[dst_st + hit] > z_bed[st + cnt - 1]:
                z_bed[dst_st + hit] = z_bed[st + cnt - 1]
                for i in range(dst_st + hit + 1, dst_st + dst_cnt):
                    if z_bed[i] > z_bed[i - 1]:
                        z_bed[i] = z_bed[i - 1]

    for u in order:
        st, cnt = int(starts[u]), int(counts[u])
        if cnt <= 0:
            continue
        for i in range(st + 1, st + cnt):
            if z_bed[i] > z_bed[i - 1]:
                z_bed[i] = z_bed[i - 1]

    q_pt = np.full(n_pts, 0.05, dtype=np.float64)
    for k in range(n_reaches):
        st, cnt = int(starts[k]), int(counts[k])
        if cnt > 0:
            q_pt[st:st + cnt] = max(float(discharge[k]), 0.05)
    depth_pt = np.maximum(0.0, z_amb_v - z_bed)
    w_chan_pt = np.clip(0.16 + 0.052 * (q_pt ** 0.42), 0.16, 1.8)
    w_val_pt = np.clip(w_chan_pt * 2.0 + 11.5 * (depth_pt / 1000.0) * (0.65 + 0.35 * np.clip(np.log1p(q_pt) / 7.5, 0.0, 1.0)), 0.9, 11.5)

    seg_i0: List[int] = []
    seg_i1: List[int] = []
    for k in range(n_reaches):
        st, cnt = int(starts[k]), int(counts[k])
        if cnt < 2:
            continue
        idx = np.arange(st, st + cnt - 1, dtype=np.int64)
        seg_i0.extend(idx.tolist())
        seg_i1.extend((idx + 1).tolist())
    if not seg_i0:
        return None

    i0 = np.asarray(seg_i0, dtype=np.int64)
    i1 = np.asarray(seg_i1, dtype=np.int64)
    r0_a = row_s[i0].astype(np.float32)
    c0_a = col_s[i0].astype(np.float32)
    r1_a = row_s[i1].astype(np.float32)
    c1_a = col_s[i1].astype(np.float32)
    zb0_a = z_bed[i0].astype(np.float32)
    zb1_a = z_bed[i1].astype(np.float32)
    wv0_a = w_val_pt[i0].astype(np.float32)
    wv1_a = w_val_pt[i1].astype(np.float32)
    wc0_a = w_chan_pt[i0].astype(np.float32)
    wc1_a = w_chan_pt[i1].astype(np.float32)
    d0_a = depth_pt[i0].astype(np.float32)
    d1_a = depth_pt[i1].astype(np.float32)

    bh = (std_h + RIVER_BUCKET_CELLS - 1) // RIVER_BUCKET_CELLS
    bw = (std_w + RIVER_BUCKET_CELLS - 1) // RIVER_BUCKET_CELLS
    buckets: Dict[Tuple[int, int], List[int]] = {}
    corridor_mask = np.zeros((std_h, std_w), dtype=bool)
    canyon_slope_std = np.zeros((std_h, std_w), dtype=np.float32)

    for s_idx in range(i0.size):
        wv_max = float(max(wv0_a[s_idx], wv1_a[s_idx]))
        wc_avg = float(0.5 * (wc0_a[s_idx] + wc1_a[s_idx]))
        d_max = float(max(d0_a[s_idx], d1_a[s_idx]))
        pad_cells = (wv_max * 1.32) / std_cell_km + 0.15
        ra = max(0, int(math.floor(min(float(r0_a[s_idx]), float(r1_a[s_idx])) - pad_cells)))
        rb = min(std_h - 1, int(math.ceil(max(float(r0_a[s_idx]), float(r1_a[s_idx])) + pad_cells)))
        ca = max(0, int(math.floor(min(float(c0_a[s_idx]), float(c1_a[s_idx])) - pad_cells)))
        cb = min(std_w - 1, int(math.ceil(max(float(c0_a[s_idx]), float(c1_a[s_idx])) + pad_cells)))
        if ra > rb or ca > cb:
            continue
        corridor_mask[ra:rb + 1, ca:cb + 1] = True
        wall_deg = math.degrees(math.atan2(d_max, max(wv_max - 0.5 * wc_avg, 0.15) * 1000.0))
        if wall_deg > 0.0:
            np.maximum(canyon_slope_std[ra:rb + 1, ca:cb + 1], np.float32(wall_deg),
                       out=canyon_slope_std[ra:rb + 1, ca:cb + 1])
        by0, by1 = ra // RIVER_BUCKET_CELLS, rb // RIVER_BUCKET_CELLS
        bx0, bx1 = ca // RIVER_BUCKET_CELLS, cb // RIVER_BUCKET_CELLS
        for by in range(by0, by1 + 1):
            for bx in range(bx0, bx1 + 1):
                buckets.setdefault((by, bx), []).append(s_idx)

    np_buckets = {k: np.asarray(v, dtype=np.int32) for k, v in buckets.items()}
    return {
        "r0": r0_a, "c0": c0_a, "r1": r1_a, "c1": c1_a,
        "zb0": zb0_a, "zb1": zb1_a,
        "wv0": wv0_a, "wv1": wv1_a,
        "wc0": wc0_a, "wc1": wc1_a,
        "d0": d0_a, "d1": d1_a,
        "buckets": np_buckets,
        "bucket_h": bh,
        "bucket_w": bw,
        "corridor_mask": corridor_mask,
        "canyon_slope_std": canyon_slope_std,
        "segment_count": int(i0.size),
    }


def _carve_patch_rivers(re_amb: np.ndarray, rl: np.ndarray,
                        gy_std: np.ndarray, gx_std: np.ndarray,
                        child_cell_km: float, std_cell_km: float,
                        seed: int, spline_idx: Optional[Mapping[str, Any]],
                        level_k: int = 1
                        ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Analytically carve hydraulic river channels/gorges from ``re_amb`` along
    the continuous ``reaches.npz`` spline segments touching this patch."""
    if spline_idx is None:
        return re_amb, np.zeros_like(rl), np.ones_like(re_amb, dtype=np.float32)

    by0 = max(0, int(math.floor(float(gy_std.min()))) // RIVER_BUCKET_CELLS)
    by1 = min(int(spline_idx["bucket_h"]) - 1, max(0, int(math.floor(float(gy_std.max()))) // RIVER_BUCKET_CELLS))
    bx0 = max(0, int(math.floor(float(gx_std.min()))) // RIVER_BUCKET_CELLS)
    bx1 = min(int(spline_idx["bucket_w"]) - 1, max(0, int(math.floor(float(gx_std.max()))) // RIVER_BUCKET_CELLS))
    buckets = spline_idx["buckets"]
    parts = []
    for by in range(by0, by1 + 1):
        for bx in range(bx0, bx1 + 1):
            arr = buckets.get((by, bx))
            if arr is not None:
                parts.append(arr)
    if not parts:
        return re_amb, np.zeros_like(rl), np.ones_like(re_amb, dtype=np.float32)

    seg_ids = np.unique(np.concatenate(parts))
    if seg_ids.size == 0:
        return re_amb, np.zeros_like(rl), np.ones_like(re_amb, dtype=np.float32)

    from . import shaded_atlas as sa
    ph, pw = re_amb.shape
    py_2d = gy_std[:, None].astype(np.float32)
    px_2d = gx_std[None, :].astype(np.float32)

    eta1 = sa._tri_octave(gy_std[:, None], gx_std[None, :], 1.15, seed + 0x711 + 17 * level_k)
    eta2 = sa._tri_octave(gy_std[:, None], gx_std[None, :], 2.45, seed + 0x823 + 31 * level_k)
    spur_w = sa._tri_octave(gy_std[:, None], gx_std[None, :], 4.2, seed + 0x935 + 13 * level_k)
    wall_mod = np.clip(1.0 + 0.26 * (0.65 * eta1 + 0.35 * eta2) + 0.14 * spur_w, 0.68, 1.45).astype(np.float32)

    u_min = np.full((ph, pw), 1.0, dtype=np.float32)
    d_min_km = np.full((ph, pw), np.inf, dtype=np.float32)
    wc_at_min = np.full((ph, pw), 0.14, dtype=np.float32)
    d_inc_at_min = np.zeros((ph, pw), dtype=np.float32)
    zb_num = np.zeros((ph, pw), dtype=np.float32)
    zb_den = np.zeros((ph, pw), dtype=np.float32)

    sr0 = spline_idx["r0"]
    sc0 = spline_idx["c0"]
    sr1 = spline_idx["r1"]
    sc1 = spline_idx["c1"]
    szb0 = spline_idx["zb0"]
    szb1 = spline_idx["zb1"]
    swv0 = spline_idx["wv0"]
    swv1 = spline_idx["wv1"]
    swc0 = spline_idx["wc0"]
    swc1 = spline_idx["wc1"]
    sd0 = spline_idx["d0"]
    sd1 = spline_idx["d1"]
    cell_km_f = np.float32(std_cell_km)

    rr_idx = np.arange(ph)[:, None]
    cc_idx = np.arange(pw)[None, :]
    for start in range(0, seg_ids.size, 32):
        ids = seg_ids[start:start + 32]
        a_r = sr0[ids][:, None, None]
        a_c = sc0[ids][:, None, None]
        b_r = sr1[ids][:, None, None]
        b_c = sc1[ids][:, None, None]
        ab_r = b_r - a_r
        ab_c = b_c - a_c
        ab_len2 = ab_r * ab_r + ab_c * ab_c + np.float32(1e-12)
        ap_r = py_2d[None, :, :] - a_r
        ap_c = px_2d[None, :, :] - a_c
        t = np.clip((ap_r * ab_r + ap_c * ab_c) / ab_len2, np.float32(0.0), np.float32(1.0))
        dr = ap_r - t * ab_r
        dc = ap_c - t * ab_c
        dist_km = np.sqrt(dr * dr + dc * dc) * cell_km_f

        wv = swv0[ids][:, None, None] + t * (swv1[ids] - swv0[ids])[:, None, None]
        wv = np.maximum(wv, np.float32(1.25 * child_cell_km))
        w_eff = np.maximum(wv * wall_mod[None, :, :], np.float32(0.05))
        dist_eff = np.maximum(np.float32(0.0), dist_km - np.float32(0.36 * child_cell_km))
        u_e = np.clip(dist_eff / w_eff, np.float32(0.0), np.float32(1.0))
        inside = u_e < np.float32(1.0)
        if not inside.any():
            continue

        zb = szb0[ids][:, None, None] + t * (szb1[ids] - szb0[ids])[:, None, None]
        wc = swc0[ids][:, None, None] + t * (swc1[ids] - swc0[ids])[:, None, None]
        di = sd0[ids][:, None, None] + t * (sd1[ids] - sd0[ids])[:, None, None]

        one_minus_u2 = np.float32(1.0) - u_e * u_e
        wt = np.where(inside, one_minus_u2 * one_minus_u2, np.float32(0.0))
        zb_num += np.sum(wt * zb, axis=0)
        zb_den += np.sum(wt, axis=0)

        u_best = np.min(u_e, axis=0)
        np.minimum(u_min, u_best, out=u_min)
        arg_u = np.argmin(u_e, axis=0)
        d_sel = dist_km[arg_u, rr_idx, cc_idx]
        wc_sel = wc[arg_u, rr_idx, cc_idx]
        di_sel = di[arg_u, rr_idx, cc_idx]
        better = d_sel < d_min_km
        np.minimum(d_min_km, d_sel, out=d_min_km)
        wc_at_min = np.where(better, wc_sel, wc_at_min)
        d_inc_at_min = np.where(better, di_sel, d_inc_at_min)

    active = rl & (u_min < np.float32(1.0)) & (zb_den > np.float32(0.0))
    if not active.any():
        return re_amb, np.zeros_like(rl), np.ones_like(re_amb, dtype=np.float32)

    zb_blend = np.where(zb_den > np.float32(0.0), zb_num / np.maximum(zb_den, np.float32(1e-12)), re_amb)
    u_safe = np.clip(u_min, np.float32(0.0), np.float32(1.0))
    p_wall = np.clip(np.float32(1.05) - np.float32(0.22) * spur_w, np.float32(0.82), np.float32(1.28)).astype(np.float32)
    u_m = np.power(u_safe, p_wall)
    canyon_gate = np.clip((d_inc_at_min - np.float32(100.0)) / np.float32(240.0), np.float32(0.0), np.float32(1.0))
    base_prof = np.float32(3.0) * u_m * u_m - np.float32(2.0) * u_m * u_m * u_m
    bench_step = np.float32(0.075) * canyon_gate * np.sin(np.float32(2.0 * math.pi) * u_m)
    phi = np.clip(base_prof + bench_step, np.float32(0.0), np.float32(1.0))
    incised = zb_blend + phi * np.maximum(np.float32(0.0), re_amb - zb_blend)
    # Purely erosive carve (never raises valley floors or dams side tributaries).
    re_carved = np.where(active & (re_amb > zb_blend), np.minimum(re_amb, incised), re_amb).astype(np.float32)
    riv_mask = rl & (d_min_km <= np.maximum(np.float32(0.60 * child_cell_km), np.float32(0.35) * wc_at_min))
    rim_gate = np.where(active, phi * phi, np.float32(1.0)).astype(np.float32)
    return re_carved, riv_mask, rim_gate


def _standard_inputs(world_dir: str, number: int) -> Dict[str, Any]:
    from . import continent_views as cv
    analysis = cn.analyse(world_dir)
    continent = cn._find(analysis, number)
    std_cf = continent["frames"]["standard"]
    std_frame = std_cf.frame
    fields = cv.arrays(world_dir, number, ("elevation", "land", "is_river", "lake"))
    elev = np.asarray(fields["elevation"], dtype=np.float32)
    land = np.asarray(fields["land"], dtype=bool)
    river = np.asarray(fields["is_river"], dtype=bool) if "is_river" in fields else np.zeros_like(land)
    lake = np.asarray(fields["lake"], dtype=bool) if "lake" in fields else np.zeros_like(land)
    sea_level = _sea_level(world_dir)
    try:
        from .ringworld import frame_airless
        airless = frame_airless(world_dir, std_frame)
    except Exception:
        airless = None
    valid = _land_valid_mask(elev, land, sea_level, airless)
    z_ambient = _debead_standard_elevation(elev, land, river, lake)
    slope = steepest_slope_deg(z_ambient, std_frame.cell_km)
    coast = _coast_mask(land) | _coast_mask(lake)
    if airless is not None:
        coast &= ~np.asarray(airless, dtype=bool)
    land_sdf = _compute_sdf(land)
    lake_sdf = _compute_sdf(lake) if lake.any() else None
    out: Dict[str, Any] = {
        "frame": std_frame,
        "cf": std_cf,
        "elevation": elev,
        "z_ambient": z_ambient,
        "land": land,
        "is_river": river,
        "lake": lake,
        "land_sdf": land_sdf,
        "lake_sdf": lake_sdf,
        "valid": valid,
        "slope": slope,
        "coast": coast,
        "sea_level_m": sea_level,
        "airless": airless,
    }
    out["spline_index"] = _build_river_spline_index(world_dir, number, out)
    return out


def _fractal_steep_factor(world_dir: str, number: int, std_slope: np.ndarray,
                          valid: np.ndarray) -> float:
    """Estimate slope-steepening ratio per octave from built finer detail when present."""
    from . import continent_detail as cd
    try:
        st = cd.state(world_dir, number)
    except Exception:
        return DEFAULT_FRACTAL_STEEP_FACTOR
    if not st or not st.get("levels"):
        return DEFAULT_FRACTAL_STEEP_FACTOR
    # Prefer simulated Fine/Finest for unbiased calibration.
    ref = None
    for row in reversed(st["levels"]):
        if row.get("level") in ("fine", "finest"):
            ref = row
            break
    if ref is None or not valid.any():
        return DEFAULT_FRACTAL_STEEP_FACTOR
    try:
        per = int(ref["per"])
        ff = ref["step"].frame
        fe, known = cd.read(ref, (0, ff.h, 0, ff.w), ("elevation", "land"))
        f_valid = np.asarray(fe["land"], dtype=bool) & known & (fe["elevation"] <= RIM_WALL_M)
        if int(f_valid.sum()) < 256:
            return DEFAULT_FRACTAL_STEEP_FACTOR
        f_slope = steepest_slope_deg(fe["elevation"], ff.cell_km)
        s_p95 = float(np.percentile(std_slope[valid], 95))
        f_p95 = float(np.percentile(f_slope[f_valid], 95))
        if s_p95 <= 0.2 or f_p95 <= s_p95:
            return DEFAULT_FRACTAL_STEEP_FACTOR
        octaves = max(1.0, math.log2(per))
        ratio = (f_p95 / s_p95) ** (1.0 / octaves)
        return float(min(max(ratio, 1.12), 1.65))
    except Exception:
        return DEFAULT_FRACTAL_STEEP_FACTOR


def _sample_coast_patches(coast: np.ndarray) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for per in STEEP_PERS:
        # One 64x64 patch at tier `per` spans `64 / per` Standard cells.
        # Below 1 Standard cell, each Standard coast cell spawns ~2^k linear patches.
        if per <= PATCH_CELLS:
            block = max(1, PATCH_CELLS // per)
            out[str(per)] = _grid_patch_coverage(coast, block)
        else:
            scale = per // PATCH_CELLS
            out[str(per)] = int(_grid_patch_coverage(coast, 1) * scale)
    return out


def auto_fit_knots(std_cell_km: float, max_per: int, slope_std: np.ndarray,
                   valid: np.ndarray, coast: np.ndarray, hw: Mapping[str, Any],
                   budget_bytes: int, *, shoreline_enabled: bool = True,
                   shoreline_per: int = 8, fractal_factor: float = DEFAULT_FRACTAL_STEEP_FACTOR,
                   target_seconds: float = DEFAULT_TARGET_SECONDS) -> List[List[float]]:
    """Solve equal-vertical-error curve ``C*(theta) = clip(eps / tan(theta), min, std)``.

    Uses binary search over ``eps`` (metres) so projected sparse disk bytes and
    build time stay comfortably inside the machine's live compute envelope.
    """
    min_cell_km = float(std_cell_km) / int(max_per)
    max_oct = int(round(math.log2(int(max_per))))
    valid_slopes = slope_std[valid]
    if valid_slopes.size == 0:
        return [[0.0, round(std_cell_km, 4)], [CURVE_MAX_DEG, round(std_cell_km, 4)]]

    sample_angles = [0.0, 2.5, 5.5, 9.5, 16.0, 30.0]
    disk_cap = max(32 * 1024 ** 2, int(min(
        budget_bytes * 0.85,
        hw.get("free_disk_bytes", budget_bytes) * 0.25 if hw.get("free_disk_bytes") else budget_bytes * 0.85,
    )))
    ram_cap = int(hw.get("avail_ram_bytes", 0) * 0.45) if hw.get("avail_ram_bytes") else 4 * 1024 ** 3
    workers = max(1, int(hw.get("workers", 4)))
    coast_patches = _sample_coast_patches(coast)

    def _knots_for_eps(eps_m: float) -> List[List[float]]:
        out = []
        for deg in sample_angles:
            tan_t = math.tan(math.radians(max(deg, 0.85)))
            target_km = (eps_m / 1000.0) / tan_t
            target_km = min(max(target_km, min_cell_km), float(std_cell_km))
            out.append([deg, round(target_km, 5)])
        return out

    def _cost_for_eps(eps_m: float) -> Tuple[float, float, float]:
        knots = _knots_for_eps(eps_m)
        # Estimate patch count quickly across all tiers using parent-projected slopes.
        total_patches = 0
        for k in range(1, max_oct + 1):
            per = 2 ** k
            projected = valid_slopes * (fractal_factor ** max(0, k - 1))
            ell_max = float(eval_pchip_log2(knots, projected.max(), std_cell_km, min_cell_km)) if projected.size else 0.0
            if ell_max <= (k - 1) + 0.05 and not (shoreline_enabled and per <= shoreline_per):
                continue
            # Count cells active on this tier by evaluating spline on sampled slopes.
            ell = eval_pchip_log2(knots, projected, std_cell_km, min_cell_km)
            active_share = float((ell > (k - 1) + 0.05).mean())
            if per <= PATCH_CELLS:
                # Account for 64x64 patch clustering factor relative to raw active cells.
                block = PATCH_CELLS // per
                total_std_patches = max(1, _grid_patch_coverage(valid, block))
                est = int(round(total_std_patches * min(1.0, active_share * (1.0 + 3.2 * (1.0 / max(block, 1))) + 0.0)))
                # Better direct spatial check on coarse tiers (per <= 16).
                if per <= 16:
                    hit = np.zeros_like(valid, dtype=bool)
                    hit[valid] = ell > (k - 1) + 0.05
                    if shoreline_enabled and per <= shoreline_per:
                        hit |= coast
                    est = _grid_patch_coverage(hit, block)
                elif shoreline_enabled and per <= shoreline_per:
                    est = max(est, coast_patches.get(str(per), 0))
            else:
                linear_scale = (per // PATCH_CELLS) ** 2
                est = int(round(max(0, active_share * valid.size * linear_scale / (PATCH_CELLS * PATCH_CELLS))))
                if shoreline_enabled and per <= shoreline_per:
                    est += coast_patches.get(str(per), 0)
            total_patches += est
        est_bytes = total_patches * BYTES_PER_PATCH
        est_ram = BASE_WORKER_RAM_BYTES + total_patches * BYTES_PER_ACTIVE_PATCH_RAM
        est_sec = 0.4 + total_patches * SECONDS_PER_PATCH_ONE_CORE / max(1.0, min(workers, 4.0) * 0.72)
        return est_bytes, est_ram, est_sec

    lo, hi = 8.0, 2000.0
    best = hi
    for _ in range(28):
        mid = 0.5 * (lo + hi)
        est_b, est_r, est_s = _cost_for_eps(mid)
        if est_b <= disk_cap and est_r <= ram_cap and est_s <= target_seconds:
            best = mid
            hi = mid
        else:
            lo = mid
    # Clamp gentle floor to Standard so flat plains stay pruned unless user lowers it.
    knots = _knots_for_eps(best)
    knots[0][1] = round(float(std_cell_km), 5)
    return knots


def _estimate_from_inputs(world_dir: str, number: int, inp: Mapping[str, Any],
                          config: Mapping[str, Any], hw: Mapping[str, Any],
                          budget_bytes: int, fractal_factor: float) -> Dict[str, Any]:
    std_frame = inp["frame"]
    std_cell_km = float(std_frame.cell_km)
    max_per = int(config.get("max_per") or hw["auto_max_per"])
    if max_per not in STEEP_PERS:
        max_per = int(hw["auto_max_per"])
    min_cell_km = std_cell_km / max_per
    knots = clean_knots(config.get("knots"), std_cell_km, min_cell_km)
    shoreline_enabled = bool(config.get("shoreline_enabled", True))
    shoreline_per = int(config.get("shoreline_per") or 8)
    if shoreline_per not in SHORELINE_CHOICES_PER:
        shoreline_per = 8
    rivers_enabled = bool(config.get("rivers_enabled", True))
    rivers_per = int(config.get("rivers_per") or 8)
    if rivers_per not in RIVER_CHOICES_PER:
        rivers_per = 8
    keep_existing_base = bool(config.get("keep_existing_base", False))

    valid = inp["valid"]
    slope = inp["slope"]
    coast = inp["coast"]
    spline_idx = inp.get("spline_index")
    river_mask_std = spline_idx["corridor_mask"] if (rivers_enabled and spline_idx is not None) else None
    eff_slope = slope
    max_oct = int(round(math.log2(max_per)))
    coast_patches = _sample_coast_patches(coast)

    tiers = []
    total_patches = 0
    total_cells = 0
    # Compute tier-by-tier using Standard mask dilated/projected by fractal factor.
    for k in range(1, max_oct + 1):
        per = 2 ** k
        cell_km = std_cell_km / per
        projected_slope = eff_slope * (fractal_factor ** max(0, k - 1))
        ell = eval_pchip_log2(knots, projected_slope, std_cell_km, min_cell_km)
        active = valid & (ell > (k - 1) + 0.05)
        is_shore = shoreline_enabled and per <= shoreline_per
        is_riv = rivers_enabled and river_mask_std is not None and per <= rivers_per
        if per <= PATCH_CELLS:
            block = PATCH_CELLS // per
            combined = active
            if is_shore:
                combined = combined | coast
            if is_riv:
                combined = combined | river_mask_std
            patches = _grid_patch_coverage(combined, block)
        else:
            # Fine tiers beyond 64x Standard: count Standard cells active and scale by
            # sub-patch density calibrated for sparse mountain spines.
            raw_cells = float(active.sum())
            scale_factor = float(per / PATCH_CELLS)
            patches = int(round(raw_cells * scale_factor * 0.45)) if raw_cells > 0 else 0
            if is_shore:
                patches += coast_patches.get(str(per), 0)
            if is_riv:
                patches += _sample_coast_patches(river_mask_std).get(str(per), 0)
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
    base_bytes = 0
    from . import continent_detail as cd
    cur = cd.summary(world_dir, number)
    current_disk = int(cur.get("disk_bytes") or 0)
    if keep_existing_base:
        for name in ("fine", "finest"):
            base_bytes += int(((cur.get("levels") or {}).get(name) or {}).get("bytes") or 0)
    est_disk = steep_disk_bytes + base_bytes
    workers = max(1, int(hw.get("workers", 4)))
    est_ram = int(BASE_WORKER_RAM_BYTES + total_patches * BYTES_PER_ACTIVE_PATCH_RAM)
    est_seconds = round(0.45 + total_patches * SECONDS_PER_PATCH_ONE_CORE / max(1.0, min(workers, 4.0) * 0.72), 2)
    avail_ram = int(hw.get("avail_ram_bytes") or 0)
    fits_memory = True if avail_ram <= 0 else (est_ram <= int(avail_ram * 0.85))
    fits_budget = est_disk <= int(budget_bytes)
    delta_bytes = est_disk - current_disk
    return {
        "max_per": max_per,
        "min_cell_km": round(min_cell_km, 6),
        "knots": knots,
        "shoreline_enabled": shoreline_enabled,
        "shoreline_per": shoreline_per,
        "rivers_enabled": rivers_enabled,
        "rivers_per": rivers_per,
        "keep_existing_base": keep_existing_base,
        "tiers": tiers,
        "total_patches": int(total_patches),
        "total_active_cells": int(total_cells),
        "estimated_bytes": int(est_disk),
        "steep_bytes": int(steep_disk_bytes),
        "base_bytes": int(base_bytes),
        "current_bytes": int(current_disk),
        "delta_bytes": int(delta_bytes),
        "budget_bytes": int(budget_bytes),
        "peak_ram_bytes": est_ram,
        "estimated_seconds": est_seconds,
        "fits_memory": bool(fits_memory),
        "fits_budget": bool(fits_budget),
        "previous": previous_info(world_dir, number),
    }


def previous_info(world_dir: str, number: int) -> Dict[str, Any]:
    """Metadata describing the instant-rollback snapshot in ``detail_prev``."""
    prev = previous_dir(world_dir, number)
    rec_path = os.path.join(prev, "detail.json")
    if not os.path.isdir(prev) or not os.path.isfile(rec_path):
        return {"exists": False, "disk_bytes": 0, "timestamp": None, "finest_cell_km": None}
    from .manifest import read_json
    meta = read_json(os.path.join(prev, PREV_META_NAME), {}) or {}
    rec = read_json(rec_path, {}) or {}
    disk = 0
    for level_row in (rec.get("levels") or {}).values():
        for tile in (level_row.get("tiles") or {}).values():
            disk += int(tile.get("bytes") or 0) + int(tile.get("water_bytes") or 0) + int(tile.get("surface_bytes") or 0)
    cell_kms = [float(r["cell_km"]) for r in (rec.get("levels") or {}).values() if r.get("cell_km") and r.get("tiles")]
    return {
        "exists": True,
        "disk_bytes": int(disk or meta.get("disk_bytes") or 0),
        "timestamp": meta.get("timestamp"),
        "finest_cell_km": round(min(cell_kms), 6) if cell_kms else None,
        "slope_curve_active": bool(rec.get("slope_curve_active")),
    }


def continent_profile(world_dir: str, number: int) -> Dict[str, Any]:
    """Full profile payload for ``GET /api/worlds/{id}/continent-slope-curve``."""
    require_supported_world(world_dir)
    from . import continent_detail as cd
    inp = _standard_inputs(world_dir, number)
    std_frame = inp["frame"]
    std_cell_km = float(std_frame.cell_km)
    hw = hardware_profile(world_dir, std_cell_km)
    rec = cd.read_record(world_dir, number)
    budget = int(rec.get("budget_bytes") or cd.DEFAULT_BUDGET_BYTES)
    fractal = _fractal_steep_factor(world_dir, number, inp["slope"], inp["valid"])

    # Build 90-bin slope histogram combining Standard and octave-projected slopes.
    valid_slopes = inp["slope"][inp["valid"]]
    edges = np.linspace(0.0, SLOPE_MAX_DEG, HIST_BINS + 1)
    hist_std, _ = np.histogram(np.clip(valid_slopes, 0.0, SLOPE_MAX_DEG), bins=edges)
    # Show multi-scale envelope peaking across 2x-4x slope scales so steep alpine bins read clearly.
    hist_proj = hist_std.astype(np.float64).copy()
    for k in (1, 2):
        h_k, _ = np.histogram(np.clip(valid_slopes * (fractal ** k), 0.0, SLOPE_MAX_DEG), bins=edges)
        hist_proj = np.maximum(hist_proj, h_k * (0.45 ** k))

    saved_curve = rec.get("slope_curve")
    if isinstance(saved_curve, Mapping) and saved_curve.get("knots"):
        active_config = dict(saved_curve)
    else:
        max_per = int(hw["auto_max_per"])
        knots = auto_fit_knots(std_cell_km, max_per, inp["slope"], inp["valid"], inp["coast"],
                               hw, budget, shoreline_enabled=True, shoreline_per=8,
                               fractal_factor=fractal)
        active_config = {
            "knots": knots,
            "max_per": max_per,
            "shoreline_enabled": True,
            "shoreline_per": 8,
            "rivers_enabled": True,
            "rivers_per": 8,
            "keep_existing_base": False,
        }

    estimate = _estimate_from_inputs(world_dir, number, inp, active_config, hw, budget, fractal)
    return {
        "supported": True,
        "continent": int(number),
        "std_cell_km": round(std_cell_km, 6),
        "frame": {"width": int(std_frame.w), "height": int(std_frame.h), "cell_km": round(std_cell_km, 6)},
        "hardware": hw,
        "fractal_steep_factor": round(fractal, 4),
        "histogram": {
            "min_deg": 0.0,
            "max_deg": SLOPE_MAX_DEG,
            "step_deg": HIST_STEP_DEG,
            "bins": [int(v) for v in hist_std.tolist()],
            "projected": [round(float(v), 2) for v in hist_proj.tolist()],
        },
        "shoreline_choices": [
            {"per": int(p), "cell_km": round(std_cell_km / p, 6)} for p in SHORELINE_CHOICES_PER
        ],
        "river_choices": [
            {"per": int(p), "cell_km": round(std_cell_km / p, 6)} for p in RIVER_CHOICES_PER
        ],
        "shoreline_patches": _sample_coast_patches(inp["coast"]),
        "curve": active_config,
        "estimate": estimate,
        "detail": cd.summary(world_dir, number),
        "previous": previous_info(world_dir, number),
    }


def estimate_curve(world_dir: str, number: int, config: Mapping[str, Any]) -> Dict[str, Any]:
    """Fast server-side cost quote / auto-fit solver."""
    require_supported_world(world_dir)
    from . import continent_detail as cd
    inp = _standard_inputs(world_dir, number)
    std_cell_km = float(inp["frame"].cell_km)
    hw = hardware_profile(world_dir, std_cell_km)
    rec = cd.read_record(world_dir, number)
    budget = int(rec.get("budget_bytes") or cd.DEFAULT_BUDGET_BYTES)
    fractal = _fractal_steep_factor(world_dir, number, inp["slope"], inp["valid"])

    if config.get("action") == "auto_fit":
        max_per = int(config.get("max_per") or hw["auto_max_per"])
        if max_per not in STEEP_PERS:
            max_per = int(hw["auto_max_per"])
        shoreline_enabled = bool(config.get("shoreline_enabled", True))
        shoreline_per = int(config.get("shoreline_per") or 8)
        rivers_enabled = bool(config.get("rivers_enabled", True))
        rivers_per = int(config.get("rivers_per") or 8)
        if rivers_per not in RIVER_CHOICES_PER:
            rivers_per = 8
        target_seconds = float(config.get("target_seconds") or DEFAULT_TARGET_SECONDS)
        knots = auto_fit_knots(std_cell_km, max_per, inp["slope"], inp["valid"], inp["coast"],
                               hw, budget, shoreline_enabled=shoreline_enabled,
                               shoreline_per=shoreline_per, fractal_factor=fractal,
                               target_seconds=target_seconds)
        cfg = {
            "knots": knots,
            "max_per": max_per,
            "shoreline_enabled": shoreline_enabled,
            "shoreline_per": shoreline_per,
            "rivers_enabled": rivers_enabled,
            "rivers_per": rivers_per,
            "keep_existing_base": bool(config.get("keep_existing_base", False)),
        }
        return {"curve": cfg, "estimate": _estimate_from_inputs(world_dir, number, inp, cfg, hw, budget, fractal)}

    return {"estimate": _estimate_from_inputs(world_dir, number, inp, config, hw, budget, fractal)}


# ---------------------------------------------------------------------------
# Pure-software 2x subdivision kernel (bit-exact seams, 2x2 mean conserved)
# ---------------------------------------------------------------------------

def _refine_parent_window(p_elev: np.ndarray, p_land: np.ndarray, p_river: np.ndarray,
                          p_lake: np.ndarray, p_valid: np.ndarray, p_coast: np.ndarray,
                          r0: int, c0: int, core_h: int, core_w: int,
                          cell_km: float, level_k: int, knots: Sequence[Sequence[float]],
                          std_cell_km: float, min_cell_km: float,
                          sea_level_m: float, seed: int,
                          shoreline_enabled: bool, shoreline_per: int,
                          std_land_sdf: Optional[np.ndarray] = None,
                          std_lake_sdf: Optional[np.ndarray] = None
                          ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Subdivide parent window ``p_elev`` (including halo) by 2x and crop core.

    ``r0, c0`` are the global parent-grid coordinates of the core's top-left cell;
    ``p_elev`` covers ``[r0 - halo, r0 + core_h + halo) x [c0 - halo, c0 + core_w + halo)``.
    Returns ``(elev_2x, land_2x, river_2x, lake_2x)`` of shape ``(2*core_h, 2*core_w)``.
    """
    from . import shaded_atlas as sa

    ph, pw = p_elev.shape
    halo_r = (ph - core_h) // 2
    halo_c = (pw - core_w) // 2
    p64 = np.asarray(p_elev, dtype=np.float64)
    coef = sa.bspline_coefficients(p64, dtype=np.float64)

    # Sub-cell center coordinates in local parent index space.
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
    t_rd2 = sa.bspline_taps_d2(sub_r, ph)
    t_cd2 = sa.bspline_taps_d2(sub_c, pw)

    def _eval(taps_y, taps_x):
        out = np.zeros((sub_r.size, sub_c.size), dtype=np.float64)
        for iy, wy in taps_y:
            row_vals = coef[iy, :]
            acc = np.zeros((sub_r.size, sub_c.size), dtype=np.float64)
            for ix, wx in taps_x:
                acc += row_vals[:, ix] * wx[None, :]
            out += acc * wy[:, None]
        return out

    base = _eval(t_r, t_c)
    z_rr = _eval(t_rd2, t_c)
    z_cc = _eval(t_r, t_cd2)
    t_rd1 = sa.bspline_taps_d1(sub_r, ph)
    t_cd1 = sa.bspline_taps_d1(sub_c, pw)
    z_rc = _eval(t_rd1, t_cd1)
    zr = _eval(t_rd1, t_c)
    zc = _eval(t_r, t_cd1)

    # Largest convex eigenvalue of -Hessian(z): sharpens watershed divides smoothly.
    h_tr = -(z_rr + z_cc)
    h_diff = -(z_rr - z_cc)
    lam_max = 0.5 * (h_tr + np.sqrt(np.maximum(0.0, h_diff * h_diff + 4.0 * z_rc * z_rc)))
    spine_curv = np.maximum(0.0, lam_max)

    # Local parent slope, relief & masks upsampled to 2x2 blocks.
    sl_r = slice(halo_r, halo_r + core_h)
    sl_c = slice(halo_c, halo_c + core_w)
    parent_core = p_elev[sl_r, sl_c].astype(np.float64)
    parent_valid = p_valid[sl_r, sl_c]
    parent_land = p_land[sl_r, sl_c]
    parent_river = p_river[sl_r, sl_c]
    parent_lake = p_lake[sl_r, sl_c]
    parent_coast = p_coast[sl_r, sl_c]

    p_slope = steepest_slope_deg(p_elev, cell_km)[sl_r, sl_c]
    ell = eval_pchip_log2(knots, p_slope, std_cell_km, min_cell_km)
    alpha_slope = np.clip(ell - float(level_k - 1), 0.0, 1.0)
    per = 2 ** level_k
    shore_active = shoreline_enabled and (per <= shoreline_per)
    alpha_coast = np.where(parent_coast, 1.0, 0.0) if shore_active else 0.0
    alpha_parent = np.maximum(alpha_slope * parent_valid, alpha_coast).astype(np.float64)

    # Local 3x3 vertical relief on parent core (metres).
    p_pad = np.pad(p_elev[sl_r, sl_c], 1, mode="edge")
    p_max = p_pad[1:-1, 1:-1].copy()
    p_min = p_pad[1:-1, 1:-1].copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            nb = p_pad[1 + dy:1 + dy + core_h, 1 + dx:1 + dx + core_w]
            np.maximum(p_max, nb, out=p_max)
            np.minimum(p_min, nb, out=p_min)
    local_relief = (p_max - p_min).astype(np.float64)

    # Pointwise global coordinates for bit-exact seams across adjacent chunks/patches.
    gy = ((r0 + np.arange(core_h, dtype=np.float64))[:, None] * 2.0
          + np.array([0.0, 1.0])[None, :]).ravel() / max(1.0, float(per))
    gx = ((c0 + np.arange(core_w, dtype=np.float64))[:, None] * 2.0
          + np.array([0.0, 1.0])[None, :]).ravel() / max(1.0, float(per))
    gy_2d = gy[:, None]
    gx_2d = gx[None, :]
    inv_g = 1.0 / np.maximum(np.hypot(zr, zc), 25.0)
    wx = sa._tri_octave(gy_2d, gx_2d, 0.08 * per, seed + 101 * level_k)
    wy = sa._tri_octave(gy_2d, gx_2d, 0.08 * per, seed + 211 * level_k)
    sy_w = gy_2d + (0.20 / max(1.0, float(per))) * (wx - 0.45 * (zr * inv_g) * wy)
    sx_w = gx_2d + (0.20 / max(1.0, float(per))) * (wy - 0.45 * (zc * inv_g) * wx)
    n1 = sa._tri_octave(sy_w, sx_w, 0.11 * per, seed + 17 * level_k)
    n2 = sa._tri_octave(sy_w, sx_w, 0.22 * per, seed + 53 * level_k + 13)
    fbm = (0.72 * n1 + 0.28 * n2).astype(np.float64)
    # Positive-skewed arête crest fold (sub-Nyquist, zero speckle craters).
    crest = np.power(np.maximum(0.0, 1.0 - np.abs(fbm)), 1.30)
    ridge = (0.65 * (crest - 0.56) + 0.35 * fbm).astype(np.float64)

    alpha_smooth = sa._soften(alpha_parent.astype(np.float32), 2).astype(np.float64)
    alpha_2x = np.repeat(np.repeat(alpha_smooth, 2, axis=0), 2, axis=1)
    relief_2x = np.repeat(np.repeat(local_relief, 2, axis=0), 2, axis=1)
    valid_2x = np.repeat(np.repeat(parent_valid, 2, axis=0), 2, axis=1)
    coast_2x = np.repeat(np.repeat(parent_coast, 2, axis=0), 2, axis=1)

    oct_decay = 0.72 ** max(0, level_k - 1)
    spine_term = np.clip(spine_curv, 0.0, relief_2x * 0.55) * (0.18 * (0.82 ** max(0, level_k - 1)))
    river_2x_parent = np.repeat(np.repeat(parent_river, 2, axis=0), 2, axis=1)
    if river_2x_parent.any():
        spine_term = np.where(river_2x_parent, 0.0, spine_term)
    detail_term = np.where(valid_2x, relief_2x * (0.10 * oct_decay) * ridge, 0.0)
    coast_term = np.where(coast_2x & shore_active,
                          np.maximum(relief_2x, 25.0) * COAST_NOISE_FRAC * n1, 0.0)
    delta = alpha_2x * (spine_term + detail_term + coast_term)

    # Pointwise high-pass conservation without 2x2 block-clamping (prevents square crater artifacts).
    low_delta = sa._soften(delta.astype(np.float32), 3).astype(np.float64)
    elev_2x = base + np.where(valid_2x, delta - low_delta, 0.0)

    # Pin Ringworld rim walls untouched.
    is_wall = np.repeat(np.repeat((parent_core - sea_level_m) > RIM_WALL_M, 2, axis=0), 2, axis=1)
    if is_wall.any():
        wall_val = np.repeat(np.repeat(parent_core, 2, axis=0), 2, axis=1)
        elev_2x = np.where(is_wall, wall_val, elev_2x)

    # Zero-overshoot Euclidean SDF + domain-warped marine shorelines, lagoons, and lakes.
    # Evaluated from the Standard SDF directly (when supplied) so 1x1 lagoons/lakes round
    # smoothly into circles across all octaves with zero corner-locking and zero patch seams.
    parent_land_2x = np.repeat(np.repeat(parent_land, 2, axis=0), 2, axis=1)
    land_2x = parent_land_2x.copy()
    lake_2x = np.repeat(np.repeat(parent_lake, 2, axis=0), 2, axis=1)

    parent_coast_land = _coast_mask(p_land)[sl_r, sl_c]
    parent_coast_lake = _coast_mask(p_lake)[sl_r, sl_c] if p_lake.any() else np.zeros((core_h, core_w), dtype=bool)
    need_warp = shore_active and (parent_coast_land.any() or parent_coast_lake.any())
    if need_warp:
        # Global continuous Standard-cell coordinates of child cell centers.
        gy_std_2d = ((r0 + np.arange(core_h, dtype=np.float64))[:, None] * 2.0
                     + np.array([0.0, 1.0])[None, :]).ravel()[:, None]
        gx_std_2d = ((c0 + np.arange(core_w, dtype=np.float64))[:, None] * 2.0
                     + np.array([0.0, 1.0])[None, :]).ravel()[None, :]
        gy_std_2d = (gy_std_2d + 0.5) / float(per) - 0.5
        gx_std_2d = (gx_std_2d + 0.5) / float(per) - 0.5
        # Multi-octave organic domain warp locked to Standard coordinates (in Standard cells).
        w1y = sa._tri_octave(gy_std_2d, gx_std_2d, 1.4, seed + 911)
        w1x = sa._tri_octave(gy_std_2d, gx_std_2d, 1.4, seed + 983)
        w2y = sa._tri_octave(gy_std_2d, gx_std_2d, 3.1, seed + 1423)
        w2x = sa._tri_octave(gy_std_2d, gx_std_2d, 3.1, seed + 1511)
        w_amp = 0.24 if std_land_sdf is not None else (0.20 * (0.65 ** (level_k - 1)))
        dy_w = w_amp * (0.72 * w1y + 0.28 * w2y)
        dx_w = w_amp * (0.72 * w1x + 0.28 * w2x)

    if shore_active and parent_coast_land.any():
        if std_land_sdf is not None:
            phi_2x = _bilinear_sample(std_land_sdf, gy_std_2d + dy_w, gx_std_2d + dx_w)
            # Also cover any Standard coast boundary cell when evaluating from Standard SDF.
            sr_c = np.clip(np.rint(gy_std_2d).astype(np.int64), 0, std_land_sdf.shape[0] - 1)
            sc_c = np.clip(np.rint(gx_std_2d).astype(np.int64), 0, std_land_sdf.shape[1] - 1)
            coast_land_2x = np.abs(std_land_sdf[sr_c, sc_c]) <= 1.25
        else:
            phi_coast = _compute_sdf(p_land, clamp=4.0)
            phi_2x = _bilinear_sample(phi_coast, sub_r[:, None] + dy_w, sub_c[None, :] + dx_w)
            coast_land_2x = np.repeat(np.repeat(parent_coast_land, 2, axis=0), 2, axis=1)
        land_2x = np.where(coast_land_2x, phi_2x > 0.0, land_2x)
        # Reconcile elevation ONLY on cells whose land/sea class flipped, preserving
        # dry below-sea-level sunken basins intact.
        flipped_to_sea = parent_land_2x & (~land_2x)
        flipped_to_land = (~parent_land_2x) & land_2x
        if flipped_to_sea.any():
            sea_cap = sea_level_m - 0.6 - 2.5 * np.clip(-phi_2x, 0.0, 2.0)
            elev_2x = np.where(flipped_to_sea, np.minimum(elev_2x, sea_cap), elev_2x)
        if flipped_to_land.any():
            land_floor = sea_level_m + 0.6 + 2.0 * np.clip(phi_2x, 0.0, 2.0)
            elev_2x = np.where(flipped_to_land, np.maximum(elev_2x, land_floor), elev_2x)

    if p_lake.any() or std_lake_sdf is not None:
        if shore_active and (parent_coast_lake.any() or std_lake_sdf is not None):
            if std_lake_sdf is not None and need_warp:
                lake_phi_2x = _bilinear_sample(std_lake_sdf, gy_std_2d + dy_w, gx_std_2d + dx_w)
                sr_k = np.clip(np.rint(gy_std_2d).astype(np.int64), 0, std_lake_sdf.shape[0] - 1)
                sc_k = np.clip(np.rint(gx_std_2d).astype(np.int64), 0, std_lake_sdf.shape[1] - 1)
                coast_lake_2x = np.abs(std_lake_sdf[sr_k, sc_k]) <= 1.25
                lake_2x = np.where(coast_lake_2x, (lake_phi_2x > 0.0) & land_2x, lake_2x & land_2x)
            elif parent_coast_lake.any():
                phi_lake = _compute_sdf(p_lake, clamp=4.0)
                lake_phi_2x = _bilinear_sample(phi_lake, sub_r[:, None] + dy_w, sub_c[None, :] + dx_w)
                coast_lake_2x = np.repeat(np.repeat(parent_coast_lake, 2, axis=0), 2, axis=1)
                lake_2x = np.where(coast_lake_2x, (lake_phi_2x > 0.0) & land_2x, lake_2x & land_2x)
            else:
                lake_2x &= land_2x
        else:
            lake_2x &= land_2x

    # Carry rivers onto the lowest sub-cell(s) of each 2x2 parent block.
    river_2x = np.zeros_like(land_2x)
    if parent_river.any():
        rr_i, rc_i = np.nonzero(parent_river)
        blocks = elev_2x.reshape(core_h, 2, core_w, 2)[rr_i, :, rc_i, :].reshape(-1, 4)
        min_idx = np.argmin(blocks, axis=1)
        dy_m, dx_m = np.divmod(min_idx, 2)
        river_2x[rr_i * 2 + dy_m, rc_i * 2 + dx_m] = True

    # 2-pass strict 1-cell non-river upland pit guard so sub-cell noise never forms craters.
    # Preserves dry below-sea-level sunken basins (elev_2x <= sea_level_m + 5.0) intact.
    pit_elig = land_2x & (~lake_2x) & (~river_2x) & (elev_2x > sea_level_m + 5.0) & ((elev_2x - sea_level_m) <= RIM_WALL_M)
    if pit_elig.any() and elev_2x.shape[0] >= 3 and elev_2x.shape[1] >= 3:
        eh, ew = elev_2x.shape
        for _ in range(2):
            ep = np.pad(elev_2x, 1, mode="edge")
            mn = np.full((eh, ew), np.inf, dtype=np.float64)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    np.minimum(mn, ep[1 + dy:1 + dy + eh, 1 + dx:1 + dx + ew], out=mn)
            elev_2x = np.where(pit_elig & (elev_2x < mn), mn, elev_2x)

    # Dry below-sea-level sunken basin stays negative: preserve exact parent_core mean offset
    # for dry sub-sea cells (only flipped coastal cells are reconciled to sea level).
    sunk_parent = parent_land_2x & (np.repeat(np.repeat(parent_core, 2, axis=0), 2, axis=1) < sea_level_m)
    if sunk_parent.any():
        p_sunk_val = np.repeat(np.repeat(parent_core, 2, axis=0), 2, axis=1)
        elev_2x = np.where(sunk_parent & (~(parent_land_2x & (~land_2x))),
                           np.minimum(elev_2x, p_sunk_val + 0.5), elev_2x)

    return elev_2x.astype(np.float32), land_2x, river_2x, lake_2x


# ---------------------------------------------------------------------------
# Sparse chunk builder, out-of-tree staging & atomic rollback swap
# ---------------------------------------------------------------------------

def _read_parent_patch(prev_tier: Optional[Mapping[str, Any]], std_inp: Mapping[str, Any],
                       r0: int, r1: int, c0: int, c1: int,
                       level_k: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Read parent fields over ``[r0, r1) x [c0, c1)`` with edge clamping."""
    if level_k == 1 or prev_tier is None:
        base_e, base_l = std_inp["elevation"], std_inp["land"]
        base_r, base_k = std_inp["is_river"], std_inp["lake"]
    else:
        base_e, base_l = prev_tier["elevation"], prev_tier["land"]
        base_r, base_k = prev_tier["is_river"], prev_tier["lake"]
    h, w = base_e.shape
    rr = np.clip(np.arange(r0, r1), 0, h - 1)
    cc = np.clip(np.arange(c0, c1), 0, w - 1)
    ix = np.ix_(rr, cc)
    return base_e[ix], base_l[ix], base_r[ix], base_k[ix]


def _write_chunk_archive(path: str, r0: int, r1: int, c0: int, c1: int,
                         elev: np.ndarray, land: np.ndarray,
                         river: np.ndarray, lake: np.ndarray,
                         owned: np.ndarray, active_cores: List[List[int]]) -> Tuple[str, int]:
    from .continent_generation import write_archive
    from .region_steps import pack_heights

    arrays: Dict[str, np.ndarray] = {
        "owned": np.asarray(owned, dtype=bool),
        "window": np.array([int(r0), int(r1), int(c0), int(c1), 2], dtype=np.int64),
        "land": np.where(owned, land, False).astype(np.bool_),
        "is_river": np.where(owned, river, False).astype(np.bool_),
        "lake": np.where(owned, lake, False).astype(np.bool_),
        "active_cores": np.array(active_cores, dtype=np.int32).reshape(-1, 4),
    }
    arrays.update(pack_heights(elev, owned))
    digest = write_archive(path, arrays)
    return digest, int(os.path.getsize(path))


def _atomic_swap_detail(world_dir: str, number: int, source_dir: str,
                        save_prev: bool = True, prev_meta: Optional[Mapping[str, Any]] = None) -> None:
    """Atomically move ``source_dir`` entries into ``continents/<n>/``, saving
    the displaced build into out-of-tree ``detail_prev``."""
    from .manifest import atomic_write_json

    target_dir = cg.continent_dir(world_dir, number)
    os.makedirs(target_dir, exist_ok=True)
    prev = previous_dir(world_dir, number)
    os.makedirs(os.path.dirname(prev), exist_ok=True)

    with _SWAP_LOCK:
        old_backup_tmp = None
        if save_prev:
            old_backup_tmp = prev + ".tmp_swap"
            shutil.rmtree(old_backup_tmp, ignore_errors=True)
            os.makedirs(old_backup_tmp, exist_ok=True)
            for name in DETAIL_ENTRIES:
                cur_path = os.path.join(target_dir, name)
                if os.path.exists(cur_path):
                    replace_file(cur_path, os.path.join(old_backup_tmp, name))
            if prev_meta is not None:
                atomic_write_json(os.path.join(old_backup_tmp, PREV_META_NAME), dict(prev_meta))
            old_prev_trash = prev + ".trash"
            shutil.rmtree(old_prev_trash, ignore_errors=True)
            if os.path.exists(prev):
                replace_file(prev, old_prev_trash)
            replace_file(old_backup_tmp, prev)
            shutil.rmtree(old_prev_trash, ignore_errors=True)
        else:
            for name in DETAIL_ENTRIES:
                cur_path = os.path.join(target_dir, name)
                if os.path.isdir(cur_path):
                    shutil.rmtree(cur_path, ignore_errors=True)
                elif os.path.exists(cur_path):
                    os.remove(cur_path)

        for name in DETAIL_ENTRIES:
            src_path = os.path.join(source_dir, name)
            if os.path.exists(src_path):
                replace_file(src_path, os.path.join(target_dir, name))

        shutil.rmtree(source_dir, ignore_errors=True)
        _clear_all_caches()


def _clear_all_caches() -> None:
    from . import continent_detail as cd
    from . import continent_views as cv
    from . import region_steps as rs

    with cd._LOCK:
        cd._STATES.clear()
    with cv._LOCK:
        cv._TILES.clear()
        cv._REFINED.clear()
    rs.clear_field_cache()


def swap_previous_detail(world_dir: str, number: int) -> Dict[str, Any]:
    """Instant (< 50 ms) bidirectional A/B swap between active detail and ``detail_prev``."""
    require_supported_world(world_dir)
    from . import continent_detail as cd
    from .manifest import atomic_write_json

    prev = previous_dir(world_dir, number)
    if not os.path.isdir(prev) or not os.path.isfile(os.path.join(prev, "detail.json")):
        raise FileNotFoundError("No previous detail snapshot is available to swap back.")

    target_dir = cg.continent_dir(world_dir, number)
    os.makedirs(target_dir, exist_ok=True)
    cur_summary = cd.summary(world_dir, number)
    cur_meta = {
        "disk_bytes": int(cur_summary.get("disk_bytes") or 0),
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    with _SWAP_LOCK:
        tmp = prev + ".tmp_ab"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        for name in DETAIL_ENTRIES:
            cur_path = os.path.join(target_dir, name)
            if os.path.exists(cur_path):
                replace_file(cur_path, os.path.join(tmp, name))
        atomic_write_json(os.path.join(tmp, PREV_META_NAME), cur_meta)

        for name in DETAIL_ENTRIES:
            prev_path = os.path.join(prev, name)
            if os.path.exists(prev_path):
                replace_file(prev_path, os.path.join(target_dir, name))
        shutil.rmtree(prev, ignore_errors=True)
        replace_file(tmp, prev)
        _clear_all_caches()

    return {
        "status": "swapped",
        "continent": int(number),
        "detail": cd.summary(world_dir, number),
        "previous": previous_info(world_dir, number),
    }


def _link_or_copy_tree(src: str, dst: str) -> None:
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        sp = entry.path
        dp = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _link_or_copy_tree(sp, dp)
        elif entry.is_file(follow_symlinks=False):
            try:
                os.link(sp, dp)
            except OSError:
                shutil.copy2(sp, dp)


def generate_slope_detail(world_dir: str, number: int, config: Mapping[str, Any], *,
                          progress: Optional[Callable[[float, str], None]] = None,
                          stop: Optional[Callable[[], bool]] = None,
                          log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Build cascading sparse software micro-patches into out-of-tree staging
    and atomically swap them into ``continents/<n>/``."""
    require_supported_world(world_dir)
    from . import continent_detail as cd
    from .manifest import atomic_write_json

    progress = progress or (lambda _f, _label: None)
    stop = stop or (lambda: False)
    log = log or (lambda _line: None)
    started = time.perf_counter()

    standard = cn.continent_record(world_dir, number)
    stamp = cd.standard_stamp(world_dir, number, standard)
    if stamp is None:
        raise cd.DetailRefused("Generate the continent map, or update it, before building slope detail.")

    inp = _standard_inputs(world_dir, number)
    std_frame = inp["frame"]
    std_cell_km = float(std_frame.cell_km)
    hw = hardware_profile(world_dir, std_cell_km)
    cur_record = cd.read_record(world_dir, number)
    budget = int(config.get("budget_bytes") or cur_record.get("budget_bytes") or cd.DEFAULT_BUDGET_BYTES)
    max_per = int(config.get("max_per") or hw["auto_max_per"])
    if max_per not in STEEP_PERS:
        raise ValueError(f"Unsupported max_per {max_per}")
    min_cell_km = std_cell_km / max_per
    knots = clean_knots(config.get("knots"), std_cell_km, min_cell_km)
    shoreline_enabled = bool(config.get("shoreline_enabled", True))
    shoreline_per = int(config.get("shoreline_per") or 8)
    if shoreline_per not in SHORELINE_CHOICES_PER:
        shoreline_per = 8
    rivers_enabled = bool(config.get("rivers_enabled", True))
    rivers_per = int(config.get("rivers_per") or 8)
    if rivers_per not in RIVER_CHOICES_PER:
        rivers_per = 8
    keep_existing_base = bool(config.get("keep_existing_base", False))
    sea_level = float(inp["sea_level_m"])
    seed = _world_seed(world_dir, number)
    max_oct = int(round(math.log2(max_per)))
    spline_idx = inp.get("spline_index")
    use_spline_rivers = bool(rivers_enabled and spline_idx is not None)
    std_base_elev = inp["z_ambient"] if use_spline_rivers else inp["elevation"]
    river_mask_std = spline_idx["corridor_mask"] if use_spline_rivers else None
    eff_slope_std = inp["slope"]

    clean_cfg = {
        "knots": knots,
        "max_per": max_per,
        "shoreline_enabled": shoreline_enabled,
        "shoreline_per": shoreline_per,
        "rivers_enabled": rivers_enabled,
        "rivers_per": rivers_per,
        "keep_existing_base": keep_existing_base,
    }

    stage = staging_dir(world_dir, number)
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(_steep_root(stage), exist_ok=True)

    new_levels: Dict[str, Any] = {}
    if keep_existing_base and cur_record.get("stamp") == stamp:
        for base_name in ("fine", "finest"):
            src_base = os.path.join(cg.continent_dir(world_dir, number), base_name)
            if os.path.isdir(src_base) and ((cur_record.get("levels") or {}).get(base_name) or {}).get("tiles"):
                _link_or_copy_tree(src_base, os.path.join(stage, base_name))
                new_levels[base_name] = cur_record["levels"][base_name]

    # Cascading sparse state across octaves: keeps only dicts of active parent patches
    # keyed by `(pr_block, pc_block)` so high tiers (per=32/64/128) use tiny RAM!
    parent_patches: Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    total_patches_built = 0
    total_bytes_built = 0

    try:
        for k in range(1, max_oct + 1):
            if stop():
                raise cg.GenerationStopped("Slope detail build cancelled.")
            per = 2 ** k
            level_name = steep_level_name(per)
            tier_cell_km = std_cell_km / per
            parent_cell_km = std_cell_km / (2 ** (k - 1))
            fh = std_frame.h * per
            fw = std_frame.w * per
            ph = std_frame.h * (2 ** (k - 1))
            pw = std_frame.w * (2 ** (k - 1))
            tier_dir = os.path.join(_steep_root(stage), str(per))
            os.makedirs(tier_dir, exist_ok=True)

            is_shore_tier = shoreline_enabled and (per <= shoreline_per)
            is_river_tier = use_spline_rivers and (per <= rivers_per)
            progress(0.05 + 0.88 * ((k - 1) / max_oct),
                     Text("Adding {cell} ground…",
                          cell=(f"{tier_cell_km:.1f} km" if tier_cell_km >= 1.0 else f"{int(round(tier_cell_km * 1000))} m")))

            # Determine active 64x64 micro-patches at tier k.
            active_patch_coords: List[Tuple[int, int]] = []
            if k == 1:
                std_valid = inp["valid"]
                std_coast = inp["coast"]
                ell_std = eval_pchip_log2(knots, eff_slope_std, std_cell_km, min_cell_km)
                trigger_std = (std_valid & (ell_std > 0.05))
                if is_shore_tier:
                    trigger_std = trigger_std | std_coast
                if is_river_tier and river_mask_std is not None:
                    trigger_std = trigger_std | river_mask_std
                n_py = (fh + PATCH_CELLS - 1) // PATCH_CELLS
                n_px = (fw + PATCH_CELLS - 1) // PATCH_CELLS
                for py in range(n_py):
                    pr0 = py * PARENT_PATCH_CELLS
                    pr1 = min(pr0 + PARENT_PATCH_CELLS, ph)
                    for px in range(n_px):
                        pc0 = px * PARENT_PATCH_CELLS
                        pc1 = min(pc0 + PARENT_PATCH_CELLS, pw)
                        if trigger_std[pr0:pr1, pc0:pc1].any():
                            active_patch_coords.append((py, px))
            else:
                # Only children of active parent patches can activate (strict 2:1 hierarchy).
                seen: set = set()
                p_per = 2 ** (k - 1)
                for (ppy, ppx) in parent_patches:
                    pe, pl, prv, plk = parent_patches[(ppy, ppx)]
                    p_valid = _land_valid_mask(pe, pl, sea_level)
                    p_slope = steepest_slope_deg(pe, parent_cell_km)
                    p_coast = (_coast_mask(pl) | _coast_mask(plk)) if is_shore_tier else np.zeros_like(pl)
                    ell_p = eval_pchip_log2(knots, p_slope, std_cell_km, min_cell_km)
                    trig = (p_valid & (ell_p > (k - 1) + 0.05))
                    if is_shore_tier:
                        trig = trig | p_coast
                    if is_river_tier:
                        trig = trig | prv
                    if not trig.any():
                        continue
                    # Each 64x64 parent patch splits into up to 4 child 64x64 patches.
                    for dy in (0, 1):
                        for dx in (0, 1):
                            sub = trig[dy * PARENT_PATCH_CELLS:(dy + 1) * PARENT_PATCH_CELLS,
                                       dx * PARENT_PATCH_CELLS:(dx + 1) * PARENT_PATCH_CELLS]
                            if sub.size and sub.any():
                                cpy, cpx = ppy * 2 + dy, ppx * 2 + dx
                                if cpy * PATCH_CELLS < fh and cpx * PATCH_CELLS < fw:
                                    seen.add((cpy, cpx))
                active_patch_coords = sorted(seen)

            if not active_patch_coords:
                parent_patches = {}
                new_levels[level_name] = {
                    "factor": int(per),
                    "cell_km": round(tier_cell_km, 9),
                    "kind": "software_steep",
                    "tiles": {},
                }
                continue

            # Helper to fetch any parent cell box from either Standard (k=1) or sparse parent_patches (k>1).
            def _fetch_parent_box(br0: int, br1: int, bc0: int, bc1: int):
                if k == 1:
                    rr = np.clip(np.arange(br0, br1), 0, ph - 1)
                    cc = np.clip(np.arange(bc0, bc1), 0, pw - 1)
                    ix = np.ix_(rr, cc)
                    return (std_base_elev[ix], inp["land"][ix],
                            inp["is_river"][ix], inp["lake"][ix])
                bh = br1 - br0
                bw = bc1 - bc0
                oe = np.empty((bh, bw), dtype=np.float32)
                ol = np.zeros((bh, bw), dtype=bool)
                orv = np.zeros((bh, bw), dtype=bool)
                olk = np.zeros((bh, bw), dtype=bool)
                # Fill missing halo cells smoothly from Standard via bilinear fallback.
                scale_to_std = 2 ** (k - 1)
                sr_f = (np.arange(br0, br1, dtype=np.float64) + 0.5) / scale_to_std - 0.5
                sc_f = (np.arange(bc0, bc1, dtype=np.float64) + 0.5) / scale_to_std - 0.5
                oe[...] = _bilinear_sample(std_base_elev, sr_f[:, None], sc_f[None, :]).astype(np.float32)
                sr = np.clip(np.rint(sr_f).astype(np.int64), 0, std_frame.h - 1)
                sc = np.clip(np.rint(sc_f).astype(np.int64), 0, std_frame.w - 1)
                s_ix = np.ix_(sr, sc)
                ol[...] = inp["land"][s_ix]
                orv[...] = inp["is_river"][s_ix]
                olk[...] = inp["lake"][s_ix]
                py_min = max(0, br0 // PATCH_CELLS)
                py_max = min((ph - 1) // PATCH_CELLS, (br1 - 1) // PATCH_CELLS)
                px_min = max(0, bc0 // PATCH_CELLS)
                px_max = min((pw - 1) // PATCH_CELLS, (bc1 - 1) // PATCH_CELLS)
                for ppy in range(py_min, py_max + 1):
                    for ppx in range(px_min, px_max + 1):
                        patch = parent_patches.get((ppy, ppx))
                        if patch is None:
                            continue
                        tr0, tc0 = ppy * PATCH_CELLS, ppx * PATCH_CELLS
                        tr1, tc1 = tr0 + patch[0].shape[0], tc0 + patch[0].shape[1]
                        ar0, ar1 = max(br0, tr0), min(br1, tr1)
                        ac0, ac1 = max(bc0, tc0), min(bc1, tc1)
                        if ar0 >= ar1 or ac0 >= ac1:
                            continue
                        ds = (slice(ar0 - br0, ar1 - br0), slice(ac0 - bc0, ac1 - bc0))
                        ss = (slice(ar0 - tr0, ar1 - tr0), slice(ac0 - tc0, ac1 - tc0))
                        oe[ds] = patch[0][ss]
                        ol[ds] = patch[1][ss]
                        orv[ds] = patch[2][ss]
                        olk[ds] = patch[3][ss]
                return oe, ol, orv, olk

            # Group active micro-patches into 512x512 chunks for fast I/O and O(1) reads.
            chunks: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
            patches_per_chunk = CHUNK_CELLS // PATCH_CELLS
            for (py, px) in active_patch_coords:
                chunks.setdefault((py // patches_per_chunk, px // patches_per_chunk), []).append((py, px))

            next_parent_patches: Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
            level_tiles: Dict[str, Any] = {}
            chunk_list = sorted(chunks.items())
            for ci, ((cy, cx), plist) in enumerate(chunk_list):
                if stop():
                    raise cg.GenerationStopped("Slope detail build cancelled.")
                # Tight bounding box covering only active micro-patches in this chunk.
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
                    r0 = py * PATCH_CELLS
                    r1 = min(fh, r0 + PATCH_CELLS)
                    c0 = px * PATCH_CELLS
                    c1 = min(fw, c0 + PATCH_CELLS)
                    pr0, pc0 = r0 // 2, c0 // 2
                    p_core_h = (r1 - r0) // 2
                    p_core_w = (c1 - c0) // 2
                    if p_core_h <= 0 or p_core_w <= 0:
                        continue
                    pe, pl, prv, plk = _fetch_parent_box(
                        pr0 - PARENT_HALO, pr0 + p_core_h + PARENT_HALO,
                        pc0 - PARENT_HALO, pc0 + p_core_w + PARENT_HALO,
                    )
                    pv = _land_valid_mask(pe, pl, sea_level)
                    pcst = (_coast_mask(pl) | _coast_mask(plk)) if is_shore_tier else np.zeros_like(pl)
                    re_amb, rl, rrv, rlk = _refine_parent_window(
                        pe, pl, prv, plk, pv, pcst,
                        pr0, pc0, p_core_h, p_core_w,
                        parent_cell_km, k, knots, std_cell_km, min_cell_km,
                        sea_level, seed, shoreline_enabled, shoreline_per,
                        std_land_sdf=inp.get("land_sdf"),
                        std_lake_sdf=inp.get("lake_sdf"),
                    )
                    if use_spline_rivers:
                        gy_std = (np.arange(r0, r0 + re_amb.shape[0], dtype=np.float64) + 0.5) / per - 0.5
                        gx_std = (np.arange(c0, c0 + re_amb.shape[1], dtype=np.float64) + 0.5) / per - 0.5
                        re_out, rrv_carved, _rim_gate = _carve_patch_rivers(
                            re_amb, rl, gy_std, gx_std, tier_cell_km, std_cell_km,
                            seed, spline_idx, level_k=k,
                        )
                        rrv_out = rrv_carved
                    else:
                        re_out = re_amb
                        rrv_out = rrv
                    ds = (slice(r0 - cr0, r0 - cr0 + re_out.shape[0]),
                          slice(c0 - cc0, c0 - cc0 + re_out.shape[1]))
                    c_elev[ds] = re_out
                    c_land[ds] = rl
                    c_river[ds] = rrv_out
                    c_lake[ds] = rlk
                    c_owned[ds] = True
                    active_cores.append([r0, r0 + re_out.shape[0], c0, c0 + re_out.shape[1]])
                    if k < max_oct:
                        # Pass bead-free ambient elevation to next octave; spline re-carves cleanly per tier.
                        next_parent_patches[(py, px)] = (re_amb, rl, rrv_out, rlk)

                if not c_owned.any():
                    continue
                chunk_id = f"{cy}-{cx}"
                chunk_path = os.path.join(tier_dir, f"{chunk_id}.npz")
                digest, nbytes = _write_chunk_archive(
                    chunk_path, cr0, cr1, cc0, cc1,
                    c_elev, c_land, c_river, c_lake, c_owned, active_cores,
                )
                level_tiles[chunk_id] = {
                    "digest": digest,
                    "water_digest": digest,
                    "surface_digest": digest,
                    "bytes": nbytes,
                    "water_bytes": 0,
                    "surface_bytes": 0,
                    "cells": int(c_owned.sum()),
                    "patches": len(active_cores),
                    "bounds": [int(cr0), int(cr1), int(cc0), int(cc1)],
                    "active_cores": active_cores,
                    "seconds": 0.0,
                }
                total_patches_built += len(active_cores)
                total_bytes_built += nbytes
                if (ci + 1) % 8 == 0 or ci + 1 == len(chunk_list):
                    frac = ((k - 1) + (ci + 1) / max(1, len(chunk_list))) / max_oct
                    progress(0.05 + 0.88 * frac,
                             Text("Adding {cell} ground: {done} of {total} chunks",
                                  cell=(f"{tier_cell_km:.1f} km" if tier_cell_km >= 1.0 else f"{int(round(tier_cell_km * 1000))} m"),
                                  done=ci + 1, total=len(chunk_list)))

            new_levels[level_name] = {
                "factor": int(per),
                "cell_km": round(tier_cell_km, 9),
                "kind": "software_steep",
                "tiles": level_tiles,
            }
            parent_patches = next_parent_patches
            log(f"[slope-detail] {level_name} ({tier_cell_km:.3f} km): "
                f"{len(active_patch_coords)} patches in {len(level_tiles)} chunks")

        staged_record = {
            "schema_version": cd.SCHEMA_VERSION,
            "algorithm": cd.ALGORITHM,
            "budget_bytes": budget,
            "stamp": stamp,
            "slope_curve": clean_cfg,
            "slope_curve_active": True,
            "levels": new_levels,
        }
        atomic_write_json(os.path.join(stage, cd.RECORD_NAME), staged_record)

        prev_summary = cd.summary(world_dir, number, standard)
        prev_meta = {
            "disk_bytes": int(prev_summary.get("disk_bytes") or 0),
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _atomic_swap_detail(world_dir, number, stage, save_prev=True, prev_meta=prev_meta)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise

    seconds = round(time.perf_counter() - started, 3)
    out = cd.summary(world_dir, number, standard)
    progress(1.0, Text("Slope detail is ready"))
    return {
        "continent": int(number),
        "seconds": seconds,
        "total_patches": int(total_patches_built),
        "steep_bytes": int(total_bytes_built),
        "detail": out,
        "previous": previous_info(world_dir, number),
    }


def run_job(handle, world_dir: str, number: int, config: Mapping[str, Any]) -> None:
    """Background job runner behind ``POST .../continents/{n}/slope-detail``."""
    from .jobs import GenerationCancelled
    try:
        result = generate_slope_detail(
            world_dir, number, config,
            progress=handle.progress, stop=handle.stop_requested, log=handle.log,
        )
    except (GenerationCancelled, cg.GenerationStopped) as exc:
        handle.cancelled(exc, Text("Slope detail stopped; the map is unchanged"),
                         "[slope-detail] cancelled; staging discarded")
        return
    except Exception as exc:
        handle.fail(exc, Text("Slope detail failed: {error}", error=str(exc)))
        return
    handle.complete(
        Text("Slope detail ready ({patches} patches in {secs} s)",
             patches=result["total_patches"], secs=result["seconds"]),
        outputs=result,
    )
