"""Coasts worn back by the waves that reach them.

A tester asked for coasts shaped by erosion. On a real shore the sea does
not wear every coast alike: a cape that faces a long reach of open ocean
takes the full weight of the swell and is cut back to a rock platform a few
tens of metres down, a soft shore between harder ground is hollowed into a
bay, and where the rock is hard the land does not give way at all -- it
stands as a cliff. A shore that faces away from the wind barely changes.

``coastal_erosion`` (0 to 2, 0.6 by default) is that wear, applied once to
the ground the tectonics raised and before anything reads its heights. 0
skips the step entirely, so a world built at 0 is byte-for-byte what it was
before the step existed.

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
  are resistant; low coastal plains on quiet margins are soft. A seeded
  lithology field (its own noise, not a shared random stream) swings the
  rock along a coast sharply between ground the sea cannot cut and ground it
  hollows freely, in stretches of one to three hundred km -- the same on
  every grid -- the way hard and soft beds alternate on a discordant coast.
  A cape is harder than the shore around it (:data:`CAPE_ROCK`): it stands
  out into the sea because its rock outlasted the coast beside it.
* **Its shape.** A shore cell with little land around it is a headland and
  takes a little more of the wave's energy; soft shore with hard coast on
  both sides of it along the shore lies between headlands
  (:func:`_between_headlands`).

What it does: differential erosion. Exposed soft ground between hard
headlands is cut back a cell at a time to a shallow wave-cut platform, as
far as the wave drive reaches or until the headlands shelter it, so the sea
carves bays and the hard stretches stand out as capes. An open soft shore
with nothing hard beside it retreats much less (:data:`BAY_BASE`), so
straight coasts do not simply move inland. The retreat stays bounded:
:data:`RETREAT_KM` x :data:`MAX_DRIVE` per unit of the setting at the most
(234 km at 0.6), and nothing on hard rock or in the lee. Islets of hard or
high rock stand -- most small islands are rock that outlasted the coast
around them -- and only low, soft ones wear away; a hard headland the sea
cuts off is left as a stack. Exposed resistant shores keep their
ground and gain a cliff: the first cells inland are raised toward a minimum
height that scales with the setting, never above the ground behind them, so
no hollow is made where water could not drain. Sheltered coasts are left as
they are, and so is ground the author asked to keep and every coast an
author imported or drew (:func:`held_ground`).

A narrow neck of land is not cut through by accident: when the wear would
part two sizeable bodies of land (:data:`ISTHMUS_SIDE_KM2` each), the cut is
held back -- unless the neck is soft rock that the swell reaches from both
flanks, which is how a sea breaches an isthmus into a strait. Those breaches
are few (:data:`BREACHES_PER_UNIT` per unit of the setting, the most exposed
first) and a resistant isthmus is never severed. Cutting the tip off a cape
into a stack or an islet is not a breach and goes on as before.

What the step did to each cell is kept (``tec.coastal_wear_m``: metres,
negative where the sea cut the ground away, positive where a cliff was
raised) and saved in the world's archive as ``coastal_wear_m``.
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
#: How far soft ground in the open swell between headlands retreats per
#: unit of the setting at a drive of 1 (see :func:`retreat_km`); the drive
#: reaches :data:`MAX_DRIVE` at the most.
RETREAT_KM = 260.0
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
#: The rock along a coast: how much it swings between hard and soft, how
#: sharply it changes from one to the other, and how often. A frequency of
#: 25 on the unit sphere and two octaves give stretches of one to three
#: hundred km, a few cells at 720 x 360 and twice as many at 1440 x 720; a
#: finer octave would be noise from cell to cell at Quick.
LITHOLOGY_CONTRAST = 0.8
LITHOLOGY_SHARPNESS = 5.0
LITHOLOGY_FREQ = 25.0
LITHOLOGY_OCTAVES = 2
#: How much more of the swell a cape takes than a straight shore (drive x
#: base + gain x headland).
HEADLAND_BASE = 1.0
HEADLAND_GAIN = 0.4
#: How much harder the rock of a cape is than the shore around it (x the
#: headland measure of the coast before the wear).
CAPE_ROCK = 0.5
#: Rock this hard does not give way to the waves (see :func:`retreat_km`).
HARD_ROCK = 0.55
#: Soft shore with hard coast on both sides of it along the shore, within
#: this reach, lies between headlands: its drive is scaled by
#: :data:`BAY_BASE` + :data:`BAY_GAIN`, an open soft shore's by
#: :data:`BAY_BASE` alone.
BAY_KM = 150.0
#: Hard ground this near the sea is coast a bay can be cut between.
BAY_COAST_KM = 110.0
#: Hard coast counts as lying along the shore within the cone where the
#: shore's line takes at least this share of the distance (0.4: 66 degrees).
BAY_CONE = 0.4
BAY_BASE = 0.3
BAY_GAIN = 2.0
#: An island smaller than this is an islet ...
ISLET_KM2 = 40_000.0
#: ... and the waves wear it away only where it is lower than this and its
#: rock softer than :data:`ISLET_SOFT`: most islets are rock that outlasted
#: the coast around them.
ISLET_LOW_M = 20.0
ISLET_SOFT = 0.3
#: A piece of the coast the cut leaves standing alone goes with it only if
#: its rock is softer than this; a harder one stays, a stack.
STACK_ROCK = 0.5
#: A cut that would part two bodies of land each at least this large is
#: cutting through an isthmus, not taking a stack off a cape.
ISTHMUS_SIDE_KM2 = 20_000.0
#: An isthmus is breached only through rock this soft or softer (0..1, see
#: :func:`resistance`) ...
BREACH_ROCK = 0.3
#: ... along no more than this length of neck ...
BREACH_KM = 250.0
#: ... where the swell reaches both flanks at least this hard (the share of
#: a fully open shore's exposure, from the waves arriving on each side).
BREACH_EXPOSURE = 0.08
#: Land with water this many cells away on both sides, along a row, a
#: column or a diagonal, is a neck: what one pass of the wear could cut
#: through.
NECK_CELLS = 2
#: The most breaches a world takes per unit of the setting.
BREACHES_PER_UNIT = 5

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
    lith = noise.fbm(grid.xyz, LITHOLOGY_OCTAVES, LITHOLOGY_FREQ, 2.2, 0.55, offset=31.7)
    rock = rock + LITHOLOGY_CONTRAST * np.tanh(LITHOLOGY_SHARPNESS * lith)
    return np.clip(rock, 0.0, 1.0)


# ---------------------------------------------------------------------------
# The step
# ---------------------------------------------------------------------------

def _roots(n: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """The root of each of ``n`` nodes joined by the edges ``u``--``v``.

    Hooks each root to the smaller root beside it, shortcuts, and repeats,
    as world/sea_basins.water_components does.
    """
    # The same roots, by union-find, compiled (world/ground_kernel.py).
    from . import ground_kernel
    compiled = ground_kernel.min_roots(n, u, v)
    if compiled is not None:
        return compiled
    parent = np.arange(n, dtype=np.int64)
    u = np.asarray(u, dtype=np.int64)
    v = np.asarray(v, dtype=np.int64)
    while u.size:
        pu, pv = parent[u], parent[v]
        differ = pu != pv
        if not differ.any():
            break
        u, v, pu, pv = u[differ], v[differ], pu[differ], pv[differ]
        np.minimum.at(parent, np.maximum(pu, pv), np.minimum(pu, pv))
        while True:
            jumped = parent[parent]
            if np.array_equal(jumped, parent):
                break
            parent = jumped
    return parent


def _components(mask: np.ndarray) -> np.ndarray:
    """Four-connected bodies of ``mask`` (longitude wraps): 0.. on it, -1 off it.

    Four neighbours, not the surface-water graph's eight: two pieces of land
    that touch only at a corner have a strait between them.
    """
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    index = np.arange(mask.size, dtype=np.int64).reshape(h, w)
    east = mask & np.roll(mask, -1, axis=1)
    south = mask[:-1] & mask[1:]
    parent = _roots(mask.size,
                    np.concatenate([index[east], index[:-1][south]]),
                    np.concatenate([np.roll(index, -1, axis=1)[east], index[1:][south]]))
    labels = np.full(mask.size, -1, dtype=np.int64)
    cells = np.flatnonzero(mask.ravel())
    labels[cells] = np.unique(parent[cells], return_inverse=True)[1]
    return labels.reshape(h, w)


def _contacts(regions: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """Unique ``(region, label)`` pairs where a region cell has a 4-neighbour
    of that label."""
    pairs = []
    for shift in ("east", "west", "south", "north"):
        if shift in ("east", "west"):
            near = np.roll(labels, -1 if shift == "east" else 1, axis=1)
        else:
            near = np.full_like(labels, -1)
            if shift == "south":
                near[:-1] = labels[1:]
            else:
                near[1:] = labels[:-1]
        both = (regions >= 0) & (near >= 0)
        pairs.append(np.stack([regions[both], near[both]], axis=1))
    joined = np.concatenate(pairs)
    return np.unique(joined, axis=0) if joined.size else joined.reshape(0, 2)


def _flank_exposure(grid, open_land: np.ndarray, rows: np.ndarray, cols: np.ndarray,
                    normal: Tuple[float, float], waves) -> Tuple[float, float]:
    """How hard the swell reaches a neck from each of its two flanks.

    ``normal`` (east, north) points from one flank to the other; each of the
    swell's directions counts toward the flank its waves come in on, and one
    running along the neck toward neither. Measured on ``open_land`` (the
    neck already cut), the most exposed cell of the neck for each flank.
    """
    east, north, energy = waves
    plus = np.zeros(rows.size)
    minus = np.zeros(rows.size)
    weight = sum(share for _angle, share in _SPREAD)
    for angle, share in _SPREAD:
        a = math.radians(angle)
        ca, sa = math.cos(a), math.sin(a)
        te = east[rows] * ca - north[rows] * sa
        tn = east[rows] * sa + north[rows] * ca
        reach = fetch_km(grid, open_land, rows, cols, -te, -tn)
        wave = share * np.clip((reach - FETCH_FLOOR_KM)
                               / (FETCH_CAP_KM - FETCH_FLOOR_KM), 0.0, 1.0)
        # Upwind of the neck on the normal's side: the waves come in on it.
        side = -te * normal[0] - tn * normal[1]
        plus += np.where(side > 0.2, wave, 0.0)
        minus += np.where(side < -0.2, wave, 0.0)
    scale = energy[rows] / weight
    return float((plus * scale).max()), float((minus * scale).max())


def _shifted(mask: np.ndarray, dr: int, dc: int) -> np.ndarray:
    """``mask`` at ``(row + dr, col + dc)``; False off the top and bottom."""
    out = np.roll(mask, -dc, axis=1) if dc else mask.copy()
    if dr > 0:
        out = np.concatenate([out[dr:], np.zeros((dr, mask.shape[1]), dtype=bool)])
    elif dr < 0:
        out = np.concatenate([np.zeros((-dr, mask.shape[1]), dtype=bool), out[:dr]])
    return out


def _necks(land: np.ndarray) -> np.ndarray:
    """Land with water within :data:`NECK_CELLS` on both sides of it, along
    a row, a column or either diagonal."""
    water = ~land
    narrow = np.zeros(land.shape, dtype=bool)
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        ahead = np.zeros(land.shape, dtype=bool)
        behind = np.zeros(land.shape, dtype=bool)
        for i in range(1, NECK_CELLS + 1):
            ahead |= _shifted(water, i * dr, i * dc)
            behind |= _shifted(water, -i * dr, -i * dc)
        narrow |= ahead & behind
    return land & narrow


def _guard_isthmuses(grid, land: np.ndarray, go: np.ndarray, rock: np.ndarray,
                     waves, breaches_left: int):
    """``go`` with every cut that would sever an isthmus held back, bar the
    breaches the sea makes through soft necks it reaches from both flanks.

    A stretch of cut shore that would part two bodies of land of at least
    :data:`ISTHMUS_SIDE_KM2` is cutting through an isthmus. Its cells on the
    neck itself (:func:`_necks`) are kept, which leaves the rest of that
    shore to wear as before; should that not hold the land together, the
    whole stretch is kept. A short, soft neck the swell reaches from both
    flanks is breached instead, while ``breaches_left`` lasts.

    Returns ``(go, breaches, held)``: the cut that may go ahead, the breaches
    opened (each ``{"lat", "lon", "cells"}``), and the cells held back.
    """
    held = np.zeros(go.shape, dtype=bool)
    breaches = []
    if not go.any():
        return go, breaches, held
    go = go.copy()
    h, w = go.shape
    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    radius = float(grid.radius_km)
    cell_km = math.pi * radius / h
    neck = _necks(land)
    allowed = np.zeros(go.shape, dtype=bool)
    for _ in range(16):
        after = land & ~go
        labels = _components(after)
        if labels.max() < 1:
            break
        sizes = np.bincount(labels[after], weights=area[after])
        regions = _components(go & ~allowed)
        pairs = _contacts(regions, labels)
        if not pairs.size:
            break
        # Stretches of cut shore joined through the small pieces they leave
        # between them (an islet between two cuts) are one cut; a cut that
        # touches two large bodies is cutting through an isthmus. A small
        # piece touching one large body is a stack or an islet off a cape.
        n_regions = int(regions.max()) + 1
        big = sizes[pairs[:, 1]] >= ISTHMUS_SIDE_KM2
        group = _roots(n_regions + labels.max() + 1, pairs[~big, 0],
                       n_regions + pairs[~big, 1])[:n_regions]
        sides = np.unique(np.stack([group[pairs[big, 0]], pairs[big, 1]], axis=1), axis=0)
        roots, counts = np.unique(sides[:, 0], return_counts=True)
        candidates = []
        for root in roots[counts >= 2]:
            parts = sides[sides[:, 0] == root, 1]
            parts = parts[np.argsort(-sizes[parts], kind="stable")]
            stretch = np.isin(regions, np.flatnonzero(group == root))
            cells = stretch & neck
            if not cells.any():
                cells = stretch
            rr, cc = np.nonzero(cells)
            score = -1.0
            if (breaches_left > 0 and rr.size * cell_km <= BREACH_KM
                    and float(rock[cells].max()) <= BREACH_ROCK):
                # The neck's line, between where it meets its two biggest bodies.
                c0, lat0 = cc[0], float(np.deg2rad(grid.lat_deg[rr].mean()))
                ends = []
                for part in parts[:2]:
                    pr, pc = np.nonzero(_touching(stretch) & (labels == part))
                    dc = (pc - c0 + w // 2) % w - w // 2
                    ends.append((dc.mean() * 2.0 * math.pi * radius / w * math.cos(lat0),
                                 -pr.mean() * cell_km))
                ax, ay = ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]
                length = math.hypot(ax, ay)
                if length > 0.0:
                    flanks = _flank_exposure(grid, after, rr, cc,
                                             (-ay / length, ax / length), waves)
                    if min(flanks) >= BREACH_EXPOSURE:
                        score = min(flanks) * (1.0 - float(rock[cells].max()))
            candidates.append((score, int(root), stretch, cells))
        if not candidates:
            break
        # The most exposed, softest necks are breached first; every other
        # cut through an isthmus is held back.
        candidates.sort(key=lambda item: (-item[0], item[1]))
        for score, _root, stretch, cells in candidates:
            if score >= 0.0 and breaches_left > 0:
                allowed |= stretch
                breaches_left -= 1
                rr, cc = np.nonzero(cells)
                breaches.append({"lat": round(float(grid.lat_deg[rr].mean()), 2),
                                 "lon": round(float(grid.lon_deg[cc[0]]), 2),
                                 "cells": int(rr.size)})
            else:
                go &= ~cells
                held |= cells
    return go, breaches, held


def _headland(grid, land: np.ndarray) -> np.ndarray:
    """0 (straight shore or bay) .. 1 (a cape with little land around it)."""
    frac = grid.smooth_km(land.astype(np.float64), HEADLAND_KM)
    return np.clip((0.62 - frac) / 0.35, 0.0, 1.0)


def _between_headlands(grid, land: np.ndarray, shore: np.ndarray,
                       hard: np.ndarray) -> np.ndarray:
    """1 on soft shore with hard coast on both sides of it along the shore
    within :data:`BAY_KM`, 0 elsewhere.

    The shore's line runs across the slope of the land share around it.
    Hard ground at the coast (within :data:`BAY_COAST_KM` of the sea) is
    looked for within :data:`BAY_KM` in two cones (:data:`BAY_CONE`), one
    each way along that line; ground straight behind the shore is in
    neither.
    """
    out = np.zeros(land.shape, dtype=np.float64)
    rows, cols = np.nonzero(shore & ~hard)
    if rows.size == 0:
        return out
    h, w = land.shape
    cell_km = math.pi * float(grid.radius_km) / h
    coast = ~land
    for _ in range(max(1, int(round(BAY_COAST_KM / cell_km)))):
        coast = coast | _touching(coast)
    hard_coast = hard & land & coast
    share = grid.smooth_km(land.astype(np.float64), BAY_KM)
    east = 0.5 * (np.roll(share, -1, axis=1) - np.roll(share, 1, axis=1))
    north = np.zeros_like(share)
    north[1:-1] = 0.5 * (share[:-2] - share[2:])
    gx, gy = east[rows, cols], north[rows, cols]
    norm = np.hypot(gx, gy)
    ok = norm > 1e-9
    tx = np.where(ok, -gy / np.maximum(norm, 1e-9), 0.0)
    ty = np.where(ok, gx / np.maximum(norm, 1e-9), 0.0)
    # A cell's width in km, never taken narrower than a third of its height.
    wide_km = cell_km * np.maximum(np.cos(np.deg2rad(np.asarray(grid.lat_deg)[rows])), 0.35)
    reach_rows = max(1, int(math.ceil(BAY_KM / cell_km)))
    reach_cols = max(1, int(math.ceil(BAY_KM / float(wide_km.min()))))
    plus = np.zeros(rows.size, dtype=bool)
    minus = np.zeros(rows.size, dtype=bool)
    for dr in range(-reach_rows, reach_rows + 1):
        rr = rows + dr
        inside = (rr >= 0) & (rr < h)
        rr = np.clip(rr, 0, h - 1)
        dy = -dr * cell_km
        for dc in range(-reach_cols, reach_cols + 1):
            dx = dc * wide_km
            dist = np.hypot(dx, dy)
            along = dx * tx + dy * ty
            near = inside & (dist <= BAY_KM) & (np.abs(along) >= BAY_CONE * dist) & (dist > 0)
            if not near.any():
                continue
            hit = near & hard_coast[rr, (cols + dc) % w]
            plus |= hit & (along > 0)
            minus |= hit & (along < 0)
    out[rows, cols] = (plus & minus & ok).astype(np.float64)
    return out


def retreat_km(strength: float, exposed: np.ndarray, soft: np.ndarray,
               headland: np.ndarray, confined: Optional[np.ndarray] = None) -> np.ndarray:
    """How far each shore cell's ground is worn back, in km.

    ``confined`` (0..1, :func:`_between_headlands`) marks soft ground between
    hard headlands, which is hollowed into a bay; an open soft shore with
    nothing hard beside it retreats less (:data:`BAY_BASE`).
    """
    open_sea = np.clip(exposed / FULL_EXPOSURE, 0.0, 1.0)
    give = np.clip((soft - 0.45) / 0.45, 0.0, 1.0)
    drive = open_sea * give * (HEADLAND_BASE + HEADLAND_GAIN * headland)
    if confined is not None:
        drive = drive * (BAY_BASE + BAY_GAIN * confined)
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
    # A cape stands out into the sea because its rock outlasted the shore
    # around it.
    rock = np.clip(rock + CAPE_ROCK * _headland(grid, land0), 0.0, 1.0)
    soft = 1.0 - rock
    keep = np.zeros(out.shape, dtype=bool) if held is None else held
    # Islets of hard or high rock stand; only low, soft ones wear away.
    bodies = _components(land0)
    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    body_km2 = np.bincount(bodies[land0], weights=area[land0])
    islet = land0 & (body_km2[np.maximum(bodies, 0)] < ISLET_KM2)
    standing = islet & ~((out < ISLET_LOW_M) & (rock < ISLET_SOFT))
    cell_km = math.pi * float(grid.radius_km) / grid.h
    most_km = RETREAT_KM * strength * MAX_DRIVE
    passes = max(0, min(12, int(math.ceil(most_km / cell_km - 0.5))))

    land = land0.copy()
    cut = np.zeros(out.shape, dtype=bool)
    exposed_last = None
    breaches_left = int(round(BREACHES_PER_UNIT * strength))
    breaches = []
    spared = np.zeros(out.shape, dtype=bool)
    for k in range(passes):
        shore = _shore(land)
        exposed = exposure(grid, land, shore, waves)
        exposed_last = exposed
        # Only shore the swell reaches can be hollowed; the rest need not be asked.
        confined = _between_headlands(grid, land, shore & (exposed > 0.0), rock >= HARD_ROCK)
        reach = retreat_km(strength, exposed, soft, _headland(grid, land), confined)
        # The k-th cell back from the shore gives way once the retreat
        # passes its middle.
        go = (shore & (reach > (k + 0.5) * cell_km) & ~keep & ~standing
              & (out < UNCUTTABLE_M))
        go, opened, held_back = _guard_isthmuses(grid, land, go, rock, waves, breaches_left)
        breaches += opened
        breaches_left -= len(opened)
        spared |= held_back
        if not go.any():
            break
        depth = PLATFORM_M[0] + (PLATFORM_M[1] - PLATFORM_M[0]) * exposed
        # Never raised: a hollow already below the platform (a basin the sea
        # reaches once the shore in front of it is cut) keeps its floor.
        out[go] = np.minimum(out[go], -depth[go])
        land &= ~go
        cut |= go

    # A single cell of soft ground the cut left standing alone, where it was
    # part of the coast before, goes with the ground around it; a hard one
    # stays, a stack off the new shore.
    if cut.any():
        alone = (land & ~_touching(land) & _touching(land0) & _touching(cut)
                 & (rock < STACK_ROCK) & ~keep & ~standing & (out < UNCUTTABLE_M))
        if alone.any():
            out[alone] = np.minimum(out[alone], -PLATFORM_M[0])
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
    # so every cell keeps a path down to the sea and no hollow is made. A
    # hollow below the datum (a basin the lake model fills or leaves dry) is
    # not a cliff and is never raised.
    for r in range(rings, 0, -1):
        band = (ring == r) & (carried > out) & (out > 0.0)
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
        "breaches": len(breaches),
        "breached_necks": breaches,
        "isthmus_cells_held": int((spared & land).sum()),
    }
    return out, report


def held_ground(cfg, elev, terrain_import=None, terrain_protection=None
                ) -> Optional[np.ndarray]:
    """Ground the waves may not touch: the author's kept areas, and every
    imported or drawn map's own sheet (the whole world when it covers it),
    whether the author asked for the ground as supplied or rebuilt. A map
    keeps the coast it was drawn with, as it keeps it from the deltas
    (world/override.py); only the generated ground around a sheet that
    covers part of the world is worn."""
    if setting(cfg) <= 0.0:
        return None
    shape = np.shape(elev)
    mask = _held_mask(terrain_protection, shape)
    if terrain_import is not None:
        coverage = getattr(terrain_import, "coverage", None)
        sheet = (np.ones(shape, dtype=bool) if coverage is None
                 else np.asarray(coverage, dtype=bool).copy())
        authored = getattr(terrain_import, "authored_land", None)
        if authored is not None and np.shape(authored) == shape:
            sheet |= np.asarray(authored, dtype=bool)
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
    held = _held_mask(terrain_protection, before.shape)
    if held is not None and held[land_mask(grid, before)].all():
        # Every coast is held (an imported or drawn map over the whole
        # world): nothing could change, so nothing is done.
        return elev, None
    started = time.perf_counter()
    worn, report = erode(cfg, grid, before, tec, held)
    worn = worn.astype(before.dtype, copy=False)
    report["seconds"] = round(time.perf_counter() - started, 2)
    if tec is not None:
        tec.elevation = worn
        tec.land = land_mask(grid, worn)
        # What the waves did, cell by cell, for the archive.
        tec.coastal_wear_m = (worn.astype(np.float64)
                              - before.astype(np.float64)).astype(np.float32)
    return worn, report
