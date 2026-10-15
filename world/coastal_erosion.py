"""Coasts worn back by the waves that reach them.

A tester asked for coasts shaped by erosion. On a real shore the sea does
not wear every coast alike: a cape that faces a long reach of open ocean
takes the full weight of the swell and is cut back to a rock platform a few
tens of metres down, a soft shore between harder ground is hollowed into a
bay, and where the rock is hard the land does not give way at all -- it
stands as a cliff. A shore that faces away from the wind barely changes.

``coastal_erosion`` (0 to 2) is that wear, applied once to the ground the
tectonics raised and before anything reads its heights. 0 skips the step
entirely, so every world is byte-for-byte what it was.

What it reads, kept honest and simple, because the climate has not run yet:

* **Which way the waves come from.** The idealised wind belts by latitude --
  trade easterlies to 30 degrees, westerlies to 60, polar easterlies beyond,
  mirrored east-west for a retrograde spin -- with the westerlies carrying
  the heaviest seas, as the Southern Ocean's do.
* **How much sea they cross.** From every shore cell the open water upwind
  is walked until it meets land, up to :data:`FETCH_CAP_KM`, in five
  directions around the wind to stand for the spread of a swell. A coast
  facing a long fetch is hit hardest; one with land upwind is sheltered.
* **What the coast is made of.** Ground already standing high near the shore,
  coasts near an ocean trench or a mountain belt, and flood-basalt provinces
  are resistant; low coastal plains on quiet margins are soft. A slow,
  seeded lithology field (its own noise, not a shared random stream) varies
  the rock along a coast, so hard and soft stretches alternate the way they
  do on a discordant coast and the sea cuts bays between headlands.
* **Its shape.** A shore cell with little land around it is a headland and
  takes more of the wave's energy.

What it does: exposed soft ground is cut back a cell at a time to a shallow
wave-cut platform, as far as the wave drive on the shore reaches, so the
retreat stays bounded: :data:`RETREAT_KM` per unit of the setting on a fully
exposed, soft, straight shore, up to :data:`MAX_DRIVE` times that on a soft
cape (135 km at 1, about five cells at 1440 x 720), and nothing on hard rock
or in the lee. Exposed resistant shores keep their
ground and gain a cliff: the first cells inland are raised toward a minimum
height that scales with the setting, never above the ground behind them, so
no hollow is made where water could not drain. Sheltered coasts are left as
they are, and so is ground the author asked to keep.
"""
from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional, Tuple

import numpy as np

from .sea_basins import land_mask
from .sphere import Noise3D

#: The setting's range.
MAX_SETTING = 2.0
#: The longest open-water reach that still adds to a swell.
FETCH_CAP_KM = 1800.0
#: A strait or sound narrower than this raises no sea worth the name.
FETCH_FLOOR_KM = 150.0
#: How far an exposed, soft, straight shore retreats per unit of the
#: setting; a soft headland goes up to :data:`MAX_DRIVE` times as far.
RETREAT_KM = 90.0
#: Depth of the wave-cut platform left where land was cut away.
PLATFORM_M = (12.0, 40.0)
#: The cliff a fully exposed, fully resistant shore stands at per unit.
CLIFF_M = 140.0
#: How far inland the cliff profile reaches.
CLIFF_REACH_KM = 60.0
#: Ground this high is a hill the sea cuts into, not a shore it removes.
UNCUTTABLE_M = 450.0
#: Exposure (0..1, see :func:`exposure`) at which a shore counts as fully
#: open to the swell.
FULL_EXPOSURE = 0.3
#: The wave drive below which a shore does not retreat at all, and the most
#: it can reach (a sharp, soft headland in the open swell).
DRIVE_FLOOR = 0.15
MAX_DRIVE = 1.5
#: The reach over which a shore is judged a cape or a bay.
HEADLAND_KM = 120.0
#: Own noise stream for the rock along a coast.
LITHOLOGY_SEED_SALT = 0x5EA_C0A57

# Boundary types, as world.tectonics numbers them.
_COLLIDE, _SUBDUCT, _ARC = 1, 2, 3


def setting(cfg) -> float:
    try:
        value = float(getattr(cfg, "coastal_erosion", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return min(MAX_SETTING, max(0.0, value))


# ---------------------------------------------------------------------------
# Small grid helpers (4-neighbour, longitude wraps, poles do not)
# ---------------------------------------------------------------------------

def _touching(mask: np.ndarray) -> np.ndarray:
    """Cells with a 4-neighbour in ``mask``."""
    out = np.roll(mask, 1, axis=1) | np.roll(mask, -1, axis=1)
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    return out


def _shore(land: np.ndarray) -> np.ndarray:
    return land & _touching(~land)


def _neighbour_max(field: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Largest ``field`` among each cell's valid 4-neighbours (-inf if none)."""
    src = np.where(valid, field, -np.inf)
    out = np.maximum(np.roll(src, 1, axis=1), np.roll(src, -1, axis=1))
    out[1:] = np.maximum(out[1:], src[:-1])
    out[:-1] = np.maximum(out[:-1], src[1:])
    return out


def _neighbour_min(field: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Smallest ``field`` among each cell's valid 4-neighbours (+inf if none)."""
    return -_neighbour_max(-field, valid)


# ---------------------------------------------------------------------------
# Waves: direction, weight and fetch
# ---------------------------------------------------------------------------

def wave_climate(grid, spin="prograde"):
    """Per-row unit vector the waves travel along, and their relative energy.

    The surface wind of the three-cell circulation: easterly from the equator
    to 30 degrees, westerly to 60, easterly again to the pole, with the trades
    and polar winds bent toward the equator and the westerlies toward the
    pole. A retrograde spin mirrors the east-west part. ``spin`` is the
    world's config, or a bare direction: ``config.rotation_sign`` reads it,
    so a planet turned over by a tilt past 90 degrees mirrors too.
    """
    lat = np.asarray(grid.lat_deg, dtype=np.float64)
    phi = np.deg2rad(np.abs(lat))
    belt = -np.sin(6.0 * phi)            # <0 easterly belts, >0 westerlies
    from .config import rotation_sign
    toward_east = np.where(belt >= 0.0, 1.0, -1.0) * rotation_sign(spin)
    toward_north = 0.45 * np.sign(lat) * np.where(belt >= 0.0, 1.0, -1.0)
    norm = np.hypot(toward_east, toward_north)
    east, north = toward_east / norm, toward_north / norm
    # The westerlies raise the heaviest seas; a swell still arrives in the
    # calms between belts; sea ice damps the polar seas.
    strength = np.where(belt >= 0.0, 1.0, 0.75) * np.abs(belt)
    energy = 0.35 + 0.65 * strength
    energy = energy * np.where(np.abs(lat) > 66.0, 0.5, 1.0)
    return east, north, energy


#: Directions around the wind a swell arrives from, and their weights.
_SPREAD = ((-60.0, 0.5), (-30.0, 0.87), (0.0, 1.0), (30.0, 0.87), (60.0, 0.5))


def fetch_km(grid, land: np.ndarray, rows: np.ndarray, cols: np.ndarray,
             from_east: np.ndarray, from_north: np.ndarray,
             cap_km: float = FETCH_CAP_KM) -> np.ndarray:
    """Open water upwind of each shore cell, in km, marching toward ``from``.

    ``from_east``/``from_north`` are per-cell unit vectors pointing upwind.
    The walk leaves its own cell, counts the water it crosses and stops at the
    first land, the cap or a pole. If the first cell it reaches is land the
    shore faces away from the waves: fetch 0.
    """
    h, w = land.shape
    n = rows.size
    out = np.zeros(n, dtype=np.float64)
    if n == 0:
        return out
    step_km = 0.5 * math.pi * float(grid.radius_km) / h
    radius = float(grid.radius_km)
    lat = np.deg2rad(np.asarray(grid.lat_deg)[rows]).astype(np.float64)
    lon = np.deg2rad(np.asarray(grid.lon_deg)[cols]).astype(np.float64)
    active = np.ones(n, dtype=bool)
    in_water = np.zeros(n, dtype=bool)
    steps = int(math.ceil(cap_km / step_km)) + 4
    dlat_row = math.pi / h
    for _ in range(steps):
        idx = np.flatnonzero(active)
        if idx.size == 0:
            break
        la = lat[idx]
        coslat = np.maximum(np.cos(la), 0.05)
        la = la + from_north[idx] * step_km / radius
        lo = lon[idx] + from_east[idx] * step_km / (radius * coslat)
        lat[idx] = la
        lon[idx] = lo
        r = np.floor((math.pi / 2.0 - la) / dlat_row).astype(np.int64)
        off = (r < 0) | (r >= h)
        c = np.floor(((lo + math.pi) % (2.0 * math.pi)) / (2.0 * math.pi / w)).astype(np.int64) % w
        r = np.clip(r, 0, h - 1)
        same = (r == rows[idx]) & (c == cols[idx]) & ~in_water[idx]
        hit_land = land[r, c] & ~same
        water = ~land[r, c]
        out[idx] += np.where(water & ~off, step_km, 0.0)
        in_water[idx] |= water
        stop = off | hit_land | (out[idx] >= cap_km)
        active[idx[stop]] = False
    return np.minimum(out, cap_km)


def exposure(grid, land: np.ndarray, shore: np.ndarray, waves) -> np.ndarray:
    """0..1 wave exposure of every shore cell (0 elsewhere)."""
    east, north, energy = waves
    rows, cols = np.nonzero(shore)
    total = np.zeros(rows.size)
    weight = 0.0
    for angle, share in _SPREAD:
        a = math.radians(angle)
        ca, sa = math.cos(a), math.sin(a)
        # Rotate the travel direction, then walk the other way: upwind.
        te = east[rows] * ca - north[rows] * sa
        tn = east[rows] * sa + north[rows] * ca
        reach = fetch_km(grid, land, rows, cols, -te, -tn)
        # Wave energy grows with the fetch; a strait or a sheltered sound
        # narrower than :data:`FETCH_FLOOR_KM` raises no sea worth the name.
        total += share * np.clip((reach - FETCH_FLOOR_KM)
                                 / (FETCH_CAP_KM - FETCH_FLOOR_KM), 0.0, 1.0)
        weight += share
    out = np.zeros(land.shape, dtype=np.float64)
    out[rows, cols] = total / weight * energy[rows]
    # Even out the cell-to-cell flicker of a ragged outline along the shore.
    num = grid.smooth(out, passes=1, weight=0.6)
    den = grid.smooth(shore.astype(np.float64), passes=1, weight=0.6)
    smoothed = np.where(den > 1e-9, num / np.maximum(den, 1e-9), 0.0)
    return np.where(shore, np.clip(0.5 * out + 0.5 * smoothed, 0.0, 1.0), 0.0)


# ---------------------------------------------------------------------------
# Rock
# ---------------------------------------------------------------------------

def resistance(cfg, grid, elev: np.ndarray, tec) -> np.ndarray:
    """0 (soft sediment) .. 1 (hard rock) for every cell, from what tectonics knows."""
    land = land_mask(grid, elev)
    # Ground already standing high within a cell or two of the shore.
    high = np.where(land, elev, 0.0)
    near = np.maximum(high, _neighbour_max(high, land))
    near = np.maximum(near, _neighbour_max(near, land))
    relief = np.clip((near - 60.0) / 600.0, 0.0, 1.0)
    rock = 0.55 * relief
    active_km = getattr(tec, "active_margin_km", None)
    if isinstance(active_km, np.ndarray) and active_km.shape == elev.shape:
        rock = rock + 0.4 * np.exp(-(np.asarray(active_km, dtype=np.float64) / 450.0) ** 2)
    btype = getattr(tec, "btype", None)
    b_int = getattr(tec, "b_intensity", None)
    if (isinstance(btype, np.ndarray) and isinstance(b_int, np.ndarray)
            and btype.shape == elev.shape):
        convergent = np.isin(btype, (_COLLIDE, _SUBDUCT, _ARC))
        rock = rock + 0.5 * np.clip(np.where(convergent, b_int, 0.0), 0.0, 1.0)
    igneous = getattr(tec, "igneous_province_intensity", None)
    if isinstance(igneous, np.ndarray) and igneous.shape == elev.shape:
        rock = rock + 0.6 * np.clip(igneous, 0.0, 1.0)
    # Hard and soft stretches alternate along a coast at a few hundred km.
    noise = Noise3D((int(getattr(cfg, "seed", 0)) ^ LITHOLOGY_SEED_SALT) & 0x7FFFFFFF)
    lith = noise.fbm(grid.xyz, 3, 18.0, 2.2, 0.55, offset=31.7)
    rock = rock + 0.35 * np.tanh(3.0 * lith)
    return np.clip(rock, 0.0, 1.0)


# ---------------------------------------------------------------------------
# The step
# ---------------------------------------------------------------------------

def _headland(grid, land: np.ndarray) -> np.ndarray:
    """0 (straight shore or bay) .. 1 (a cape with little land around it)."""
    frac = grid.smooth_km(land.astype(np.float64), HEADLAND_KM)
    return np.clip((0.62 - frac) / 0.35, 0.0, 1.0)


def retreat_km(strength: float, exposed: np.ndarray, soft: np.ndarray,
               headland: np.ndarray) -> np.ndarray:
    """How far each shore cell's ground is worn back, in km."""
    open_sea = np.clip(exposed / FULL_EXPOSURE, 0.0, 1.0)
    give = np.clip((soft - 0.45) / 0.45, 0.0, 1.0)
    drive = open_sea * give * (0.6 + 1.4 * headland)
    return RETREAT_KM * strength * np.clip(
        (drive - DRIVE_FLOOR) / (1.0 - DRIVE_FLOOR), 0.0, MAX_DRIVE)


def _held_mask(terrain_protection, shape) -> Optional[np.ndarray]:
    if terrain_protection is None:
        return None
    mask = getattr(terrain_protection, "mask", terrain_protection)
    mask = np.asarray(mask, dtype=bool)
    if mask.shape != shape or not mask.any():
        return None
    return mask


def erode(cfg, grid, elev: np.ndarray, tec, held: Optional[np.ndarray] = None
          ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """``elev`` worn by the waves at the configured strength, and what changed."""
    strength = setting(cfg)
    out = np.array(elev, dtype=np.float64, copy=True)
    # Waves come from the sea: an enclosed lake's shore is not worn here.
    land0 = land_mask(grid, out)
    waves = wave_climate(grid, cfg)
    rock = resistance(cfg, grid, out, tec)
    soft = 1.0 - rock
    keep = np.zeros(out.shape, dtype=bool) if held is None else held
    cell_km = math.pi * float(grid.radius_km) / grid.h
    most_km = RETREAT_KM * strength * MAX_DRIVE
    passes = max(0, min(12, int(math.ceil(most_km / cell_km - 0.5))))

    land = land0.copy()
    cut = np.zeros(out.shape, dtype=bool)
    exposed_last = None
    for k in range(passes):
        shore = _shore(land)
        exposed = exposure(grid, land, shore, waves)
        exposed_last = exposed
        reach = retreat_km(strength, exposed, soft, _headland(grid, land))
        # The k-th cell back from the shore gives way once the retreat
        # passes its middle.
        go = shore & (reach > (k + 0.5) * cell_km) & ~keep & (out < UNCUTTABLE_M)
        if not go.any():
            break
        depth = PLATFORM_M[0] + (PLATFORM_M[1] - PLATFORM_M[0]) * exposed
        out[go] = -depth[go]
        land &= ~go
        cut |= go

    # A single cell of soft ground the cut left standing alone, where it was
    # part of the coast before, goes with the ground around it; a hard one
    # stays, a stack off the new shore.
    if cut.any():
        alone = (land & ~_touching(land) & _touching(land0) & _touching(cut)
                 & (rock < 0.5) & ~keep & (out < UNCUTTABLE_M))
        if alone.any():
            out[alone] = -PLATFORM_M[0]
            land &= ~alone
            cut |= alone

    # Cliffs on the exposed hard shores that held.
    shore = _shore(land)
    exposed = exposure(grid, land, shore, waves) if (cut.any() or exposed_last is None) \
        else exposed_last
    hard = np.clip((rock - 0.35) / 0.45, 0.0, 1.0)
    target = strength * CLIFF_M * np.clip(exposed / FULL_EXPOSURE, 0.0, 1.0) * hard
    target = np.where(shore & ~keep, target, 0.0)
    rings = max(1, int(round(CLIFF_REACH_KM / cell_km)))
    # Ring distance from the shore, 1 = the shore itself.
    ring = np.zeros(out.shape, dtype=np.int32)
    ring[shore] = 1
    frontier = shore
    for r in range(2, rings + 2):
        frontier = _touching(frontier) & land & (ring == 0)
        ring[frontier] = r
    # Carry the shore's target inland, a little less each ring.
    carried = target.copy()
    for r in range(2, rings + 1):
        band = ring == r
        inherited = _neighbour_max(carried, ring == r - 1)
        carried[band] = np.maximum(inherited[band], 0.0) * 0.9
    carried[keep] = 0.0
    before_cliff = out.copy()
    # Outer ring first: no cell is raised above the lowest ground behind it,
    # so every cell keeps a path down to the sea and no hollow is made.
    for r in range(rings, 0, -1):
        band = (ring == r) & (carried > out)
        if not band.any():
            continue
        behind = _neighbour_min(out, land & (ring > r) | (land & (ring == 0)))
        raised = np.minimum(carried, behind)
        out[band] = np.maximum(out[band], raised[band])
    cliff = (out - before_cliff) > 5.0

    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    lost = float(area[cut].sum())
    land_km2 = float(area[land0].sum())
    frac0 = grid.smooth(land0.astype(np.float64), passes=3, weight=0.6)
    report = {
        "setting": round(strength, 3),
        "passes": int(passes),
        "cells_eroded": int(cut.sum()),
        "km2_lost": round(lost, 1),
        "land_share_lost": round(lost / land_km2, 5) if land_km2 else 0.0,
        "headland_cells_eroded": int((cut & (frac0 < 0.5)).sum()),
        "bay_cells_eroded": int((cut & (frac0 >= 0.62)).sum()),
        "cliff_cells": int((cliff & shore).sum()),
        "cliff_ground_cells": int(cliff.sum()),
        "tallest_cliff_raise_m": round(float((out - before_cliff).max()), 1),
        "held_cells": int(keep.sum()),
    }
    return out, report


def held_ground(cfg, elev, terrain_import=None, terrain_protection=None
                ) -> Optional[np.ndarray]:
    """Ground the waves may not touch: the author's kept areas, and an
    import the author asked to keep as supplied (its sheet, or the world)."""
    if setting(cfg) <= 0.0:
        return None
    shape = np.shape(elev)
    mask = _held_mask(terrain_protection, shape)
    if terrain_import is not None:
        from .terrain_import import ground_as_supplied
        if ground_as_supplied(cfg):
            coverage = getattr(terrain_import, "coverage", None)
            sheet = (np.ones(shape, dtype=bool) if coverage is None
                     else np.asarray(coverage, dtype=bool))
            mask = sheet if mask is None else (mask | sheet)
    return mask


def apply_coastal_erosion(cfg, grid, elev: np.ndarray, tec, terrain_protection=None
                          ) -> Tuple[np.ndarray, Optional[Dict[str, Any]]]:
    """The build's ground worn by ``coastal_erosion``, and what was done.

    At 0 the ground is returned untouched (the same object) with no report.
    ``terrain_protection`` is a :class:`world.terrain_protection.TerrainProtection`
    or a boolean mask: ground the author asked to keep is neither cut nor
    raised. Updates ``tec.elevation`` and ``tec.land`` when it changes them.
    """
    if setting(cfg) <= 0.0:
        return elev, None
    before = np.asarray(elev)
    if not (before > 0.0).any() or (before > 0.0).all():
        return elev, None
    started = time.perf_counter()
    held = _held_mask(terrain_protection, before.shape)
    worn, report = erode(cfg, grid, before, tec, held)
    worn = worn.astype(before.dtype, copy=False)
    report["seconds"] = round(time.perf_counter() - started, 2)
    if tec is not None:
        tec.elevation = worn
        tec.land = land_mask(grid, worn)
    return worn, report
