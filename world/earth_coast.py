"""Real Earth's coastline finer than the build grid (RD50).

At the bundled 0.5 degree grid a strait narrower than a cell is land, so
Vancouver Island joined the mainland and the Strait of Georgia vanished on
every zoomed map. The app ships Natural Earth's 1:10m land as a bitmap of
1/128 degree (tools/earth_coast_data.py); a Real Earth world's map tiles draw
their coast from it wherever the saved world still has Earth's coast.

Where it does not, the world's own coast stands: a world whose land no
longer matches Earth (a raised sea, a different datum) never reads the
bitmap, and ground the author sculpted keeps its saved coast.
"""
from __future__ import annotations

import io
import json
import math
import os
from functools import lru_cache

import numpy as np

BUNDLE = "earth-coast-ne10m.npz"
#: Bitmap samples a degree: about 0.9 km at the equator.
SAMPLES_PER_DEGREE = 128
#: The bitmap is kept in blocks of one degree: whole land, whole water, or
#: one packed block of samples where a coast runs.
SEA, LAND, COAST = 0, 1, 2
#: Share of build cells between 60 S and 75 N whose saved land must match
#: the bitmap's majority before the bitmap is trusted at all. An unchanged
#: Real Earth build agrees on about 98% at 0.5 degrees (the misses are the
#: sub-cell straits and islets this module exists for).
AGREEMENT = 0.94
#: Latitudes the agreement is measured over: Antarctic ice shelves are land
#: in ETOPO's ice surface and water in Natural Earth's land.
AGREEMENT_LATITUDES = (-60.0, 75.0)
#: Sculpted ground keeps its own coast this far beyond the brush (brush radii).
EDIT_REACH = 2.0
#: Sculpt operations that do not move ground at the place they name.
_NOT_GROUND = {"plate_motion", "mountain_guide", "protect"}


class Coast:
    """The bitmap: ``state`` per one-degree block (rows north to south) and,
    for a ``COAST`` block, its samples at ``blocks[index]``, 8 a byte, west
    to east, the lowest bit first."""

    def __init__(self, state: np.ndarray, index: np.ndarray, blocks: np.ndarray):
        self.state, self.index, self.blocks = state, index, blocks

    def bits(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        side = SAMPLES_PER_DEGREE
        cols = cols % (360 * side)
        rows = np.clip(rows, 0, 180 * side - 1)
        block_row, block_col = rows // side, cols // side
        state = self.state[block_row, block_col]
        out = (state == LAND).astype(np.float32)
        coast = state == COAST
        if coast.any():
            row, col = rows[coast] % side, cols[coast] % side
            word = self.blocks[self.index[block_row[coast], block_col[coast]], row, col >> 3]
            out[coast] = (word >> (col & 7).astype(np.uint8)) & 1
        return out


@lru_cache(maxsize=1)
def bitmap() -> Coast | None:
    """The shipped coast bitmap, or None when the app does not carry it."""
    from .web_assets import WebAssets
    found = WebAssets.default().read("assets/reference/" + BUNDLE)
    if found is None:
        return None
    with np.load(io.BytesIO(found[0]), allow_pickle=False) as data:
        return Coast(data["state"], data["index"], data["blocks"])


#: Pixels a bitmap sample spans before the coast is drawn as a curve through
#: the samples (``land_sign``). Read bilinearly, a magnified one-bit bitmap is
#: its samples' staircase: at 20 km the Gulf of Uraba was a box (CZ3).
SMOOTH_FROM_PX = 1.0
#: Most samples the curve's window round a tile's pixels may hold; a wider
#: reach (a projection cut across the sheet) is read bilinearly.
SMOOTH_WINDOW = 1 << 22
#: How far the samples' sign is blurred into its neighbours (samples): a
#: staircase's steps round into one line, not a bead at every sample.
SMOOTH_SIGMA = 1.2
#: Samples round the pixels the window carries: the sign's blur (three
#: sigma) and the bicubic read (two), so tiles meet exactly.
SMOOTH_PAD = 8
#: The measured coast's own fractal edge (world/coastline.py).
FRACTAL_SALT = 0xC0A5


def land_sign(coast: Coast, longitude, latitude, sample_px: float | None = None) -> np.ndarray:
    """Land (+1) and water (-1) at points, zero on the coast.

    Drawn ``sample_px`` pixels a bitmap sample (SMOOTH_FROM_PX or more), the
    samples' smoothed sign is read bicubic along a seeded fractal edge, as
    the world's own coast is (world/coastline.py), so the coast is a curve
    and not the samples' staircase; every sample's centre keeps its side.
    Finer than that, or without ``sample_px``, bilinear."""
    u = (np.asarray(longitude, np.float64) + 180.0) * SAMPLES_PER_DEGREE - .5
    v = (90.0 - np.asarray(latitude, np.float64)) * SAMPLES_PER_DEGREE - .5
    if sample_px is not None and sample_px >= SMOOTH_FROM_PX and u.size:
        curve = _curved_sign(coast, u, v, float(sample_px))
        if curve is not None:
            return curve
    c0, r0 = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    fu, fv = (u - c0).astype(np.float32), (v - r0).astype(np.float32)
    top = coast.bits(r0, c0) * (1 - fu) + coast.bits(r0, c0 + 1) * fu
    bottom = coast.bits(r0 + 1, c0) * (1 - fu) + coast.bits(r0 + 1, c0 + 1) * fu
    return (2.0 * (top * (1 - fv) + bottom * fv) - 1.0).astype(np.float32)


def _curved_sign(coast: Coast, u, v, sample_px: float) -> np.ndarray | None:
    """``land_sign``'s curve at sample positions ``u``, ``v`` (a centre at
    a whole number), or None when the pixels reach too far for a window."""
    from . import coastline
    left, top = int(np.floor(u.min())) - SMOOTH_PAD, int(np.floor(v.min())) - SMOOTH_PAD
    right, bottom = int(np.floor(u.max())) + SMOOTH_PAD + 1, int(np.floor(v.max())) + SMOOTH_PAD + 1
    if (right - left) * (bottom - top) > SMOOTH_WINDOW:
        return None
    shape = (bottom - top, right - left)
    bits = coast.bits(np.broadcast_to(np.arange(top, bottom)[:, None], shape),
                      np.broadcast_to(np.arange(left, right)[None, :], shape))
    land = bits > .5
    sign = coastline._smooth(np.where(land, 1.0, -1.0).astype(np.float32), SMOOTH_SIGMA, wrap=False)
    # Every sample's centre keeps its side (coastline.sign_field).
    sign = np.where(land, np.maximum(sign, coastline.SIGN_MARGIN),
                    np.minimum(sign, -coastline.SIGN_MARGIN))
    out = coastline.sample_cubic(sign, u - left, v - top, wrap=False)
    # Only the band along the coast is read again along the fractal edge,
    # laid on the whole bitmap so neighbouring tiles draw one line.
    near = np.abs(out) < .98
    if near.any():
        warp = coastline.fractal_warp(u[near], v[near], 360 * SAMPLES_PER_DEGREE, sample_px,
                                      salt=FRACTAL_SALT)
        if warp is not None:
            out[near] = coastline.sample_cubic(sign, warp[0] - left, warp[1] - top, wrap=False)
    return out.astype(np.float32)


def cell_land_share(coast: Coast, rows: int, columns: int, samples: int = 4,
                    band: int = 64) -> np.ndarray:
    """The bitmap's land share of each cell of a global ``rows`` x ``columns``
    grid, read at ``samples`` x ``samples`` points a cell, ``band`` rows at a time."""
    offsets = (np.arange(samples) + .5) / samples
    longitude = -180.0 + (np.arange(columns)[:, None] + offsets[None, :]).ravel() * 360.0 / columns
    u = np.floor((longitude + 180.0) * SAMPLES_PER_DEGREE).astype(np.int64)
    share = np.empty((rows, columns), np.float32)
    for top in range(0, rows, band):
        count = min(band, rows - top)
        latitude = 90.0 - (np.arange(top, top + count)[:, None] + offsets[None, :]).ravel() * 180.0 / rows
        v = np.floor((90.0 - latitude) * SAMPLES_PER_DEGREE).astype(np.int64)
        land = coast.bits(np.broadcast_to(v[:, None], (v.size, u.size)),
                          np.broadcast_to(u[None, :], (v.size, u.size)))
        share[top:top + count] = land.reshape(count, samples, columns, samples).mean(axis=(1, 3))
    return share


def _edited(world_dir: str, rows: int, columns: int, radius_km: float) -> np.ndarray | None:
    """Cells the author's sculpting reached, with a margin, or None."""
    try:
        with open(os.path.join(world_dir, "overrides.json"), encoding="utf-8") as handle:
            nudges = json.load(handle).get("elevation_nudges") or []
    except (OSError, ValueError, AttributeError):
        return None
    places = []
    for nudge in nudges:
        if not isinstance(nudge, dict) or nudge.get("enabled") is False:
            continue
        if nudge.get("mode") in _NOT_GROUND:
            continue
        reach = EDIT_REACH * max(10.0, float(nudge.get("radius_km", 200.0) or 200.0))
        points = [(nudge.get("lat"), nudge.get("lon"))]
        for key in ("points", "path", "peaks"):
            for point in nudge.get(key) or ():
                if isinstance(point, dict):
                    points.append((point.get("lat"), point.get("lon")))
                elif isinstance(point, (list, tuple)) and len(point) >= 2:
                    points.append((point[0], point[1]))
        places += [(float(lat), float(lon), reach) for lat, lon in points
                   if lat is not None and lon is not None]
    if not places:
        return None
    latitude = np.deg2rad(90.0 - (np.arange(rows) + .5) * 180.0 / rows)[:, None]
    longitude = np.deg2rad(-180.0 + (np.arange(columns) + .5) * 360.0 / columns)[None, :]
    cell_km = math.pi * radius_km / rows
    edited = np.zeros((rows, columns), bool)
    for lat, lon, reach in places:
        lat, lon = math.radians(lat), math.radians(lon)
        cosine = (np.sin(latitude) * math.sin(lat)
                  + np.cos(latitude) * math.cos(lat) * np.cos(longitude - lon))
        edited |= np.arccos(np.clip(cosine, -1, 1)) * radius_km <= reach + cell_km
    return edited


def trusted_cells(world_dir: str, cfg, land: np.ndarray) -> np.ndarray | None:
    """The build cells whose coast the bitmap draws, or None for none."""
    if not getattr(cfg, "real_earth", ""):
        return None
    coast = bitmap()
    if coast is None:
        return None
    rows, columns = land.shape
    share = cell_land_share(coast, rows, columns)
    latitude = 90.0 - (np.arange(rows) + .5) * 180.0 / rows
    band = (latitude >= AGREEMENT_LATITUDES[0]) & (latitude <= AGREEMENT_LATITUDES[1])
    if np.mean((share[band] >= .5) == land[band].astype(bool)) < AGREEMENT:
        return None
    trusted = np.ones((rows, columns), bool)
    # The Antarctic coast is ETOPO's ice front, not Natural Earth's.
    trusted[latitude < AGREEMENT_LATITUDES[0]] = False
    edited = _edited(world_dir, rows, columns, float(getattr(cfg, "radius_km", 6371.0) or 6371.0))
    if edited is not None:
        trusted &= ~edited
    return trusted if trusted.any() else None


#: A basin the grid closed off is Earth's sea again when the measured coast
#: holds some of it as sea (its cells' mean land share under this) and every
#: cell on its way to the sea holds some measured water too: one of a cell's
#: sixteen samples (15/16 land) is a fjord 2 km wide in a quarter-degree
#: cell; Juan de Fuca's narrowest cell is 0.6 land. Lakes are land in
#: Natural Earth's coast, so a lake bed, the Dead Sea or a polder (1.0) is
#: never joined to the sea.
STRAIT_BASIN_LAND_SHARE = 0.95
STRAIT_LAND_SHARE = 0.95


def reopen_straits(grid, elevation: np.ndarray, land: np.ndarray):
    """Real Earth's sea where the grid pinched its strait shut (CZ3).

    Juan de Fuca and Johnstone Strait are narrower than a quarter degree,
    so the build grid closed them and the Strait of Georgia's basin, cut
    off from the ocean, became land below the datum and filled with lakes.
    Water the ocean does not reach (world/sea_basins.py), where Natural
    Earth's coast says it is sea, is joined back to the ocean along its
    wettest way out: the land cells on that way become sea at the bundled
    soundings or SHALLOW_M. A hollow the measured coast holds as land (the
    Dead Sea, Qattara, a lake bed under its surface, a polder) is not
    touched. Returns ``(elevation, land, cells)``, ``cells`` the reopened
    land; unchanged without the bitmap, or where the land is no longer
    Earth's (``trusted_cells``' agreement).
    """
    from .hydrography import _priority_flood_core
    from .sea_basins import sea_basins, water_components
    land = np.asarray(land, dtype=bool)
    none = np.zeros(land.shape, dtype=bool)
    coast = bitmap()
    if coast is None:
        return elevation, land, none
    water = ~land
    basins, _ = sea_basins(grid, water)
    enclosed = water & (basins < 0)
    if not enclosed.any():
        return elevation, land, none
    rows, columns = land.shape
    share = cell_land_share(coast, rows, columns)
    latitude = 90.0 - (np.arange(rows) + .5) * 180.0 / rows
    band = (latitude >= AGREEMENT_LATITUDES[0]) & (latitude <= AGREEMENT_LATITUDES[1])
    if np.mean((share[band] >= .5) == land[band]) < AGREEMENT:
        return elevation, land, none
    # The Antarctic coast is ETOPO's ice front: no way out through it.
    cost = np.where(band[:, None] | (latitude[:, None] > AGREEMENT_LATITUDES[1]),
                    share, 2.0).astype(np.float64)
    # Every cell's least-wet way to the sea: the largest land share on it.
    worst, parent, _ = _priority_flood_core(grid, cost, basins < 0)
    worst, parent = worst.ravel(), parent.ravel()
    labels, _ = water_components(grid, enclosed)
    flat = labels.ravel()
    cells = np.flatnonzero(flat >= 0)
    body = flat[cells]
    count = int(body.max()) + 1
    measured = np.bincount(body, weights=share.ravel()[cells], minlength=count)
    measured /= np.maximum(np.bincount(body, minlength=count), 1)
    # Each body's way out from its cell with the wettest way.
    order = np.lexsort((cells, worst[cells], body))
    first = order[np.r_[True, body[order][1:] != body[order][:-1]]]
    sea = (basins >= 0).ravel()
    opened = np.zeros(land.size, dtype=bool)
    for start in cells[first]:
        if measured[flat[start]] >= STRAIT_BASIN_LAND_SHARE or worst[start] >= STRAIT_LAND_SHARE:
            continue
        cell = int(start)
        while cell >= 0 and not sea[cell] and not opened[cell]:
            opened[cell] = True
            cell = int(parent[cell])
    opened = opened.reshape(land.shape) & land
    if not opened.any():
        return elevation, land, none
    elevation = np.asarray(elevation).copy()
    elevation[opened] = np.minimum(elevation[opened], SHALLOW_M)
    return elevation, land & ~opened, opened


def observed_shore(shore, trusted: np.ndarray, sx, sy, columns: int, rows: int,
                   scale: float | None = None) -> np.ndarray:
    """``shore`` with the bitmap's coast in trusted cells (pixel centres ``sx``,
    ``sy`` in build cells, a cell's centre at a whole number), drawn ``scale``
    pixels a build cell (``land_sign``'s curve once a sample is a pixel)."""
    # A fully measured window does not need the generated fractal shoreline.
    # A caller drawing it on demand can pass a zero-argument reader.
    shape = np.broadcast_shapes(np.shape(sx), np.shape(sy), () if callable(shore) else np.shape(shore))
    sx = np.broadcast_to(sx, shape)
    sy = np.broadcast_to(sy, shape)
    row = np.clip(np.rint(sy).astype(np.int64), 0, rows - 1)
    use = trusted[row, np.rint(sx).astype(np.int64) % columns]
    if not use.any():
        return shore() if callable(shore) else shore
    longitude = (sx[use] + .5) * 360.0 / columns - 180.0
    latitude = 90.0 - (sy[use] + .5) * 180.0 / rows
    out = (np.empty(shape, dtype=np.float32) if use.all() else
           np.array(shore() if callable(shore) else shore, dtype=np.float32, copy=True))
    sample_px = None if scale is None else float(scale) * columns / (360.0 * SAMPLES_PER_DEGREE)
    out[use] = land_sign(bitmap(), longitude, latitude, sample_px)
    return out


#: Depth given to measured water no sounding of the bundled relief reaches (m).
SHALLOW_M = -30.0
#: Height given to measured land no bundled sounding stands above (m).
LOW_M = 5.0


def measured_sides(land: np.ndarray, trusted: np.ndarray | None):
    """Ground the build put on the other side of Earth's coast, with its
    measured height: ``(water, depths, ground, heights)`` per build cell, or None.

    A strait narrower than a cell has no sea floor in the saved world, an
    islet narrower than one no ground; the tile draws each at the bundled
    ETOPO soundings on its side of sea level in that cell
    (world/real_earth.py), or an installed height pack's finer ones
    (world/earth_heights.py), not as a flat sheet at sea level.
    """
    coast = bitmap()
    if trusted is None or coast is None:
        return None
    rows, columns = land.shape
    land = land.astype(bool)
    share = cell_land_share(coast, rows, columns)
    water, ground = trusted & land & (share < 1.0), trusted & ~land & (share > 0.0)
    if not (water.any() or ground.any()):
        return None
    from .real_earth import BUNDLE as RELIEF, _asset
    with np.load(io.BytesIO(_asset(RELIEF)), allow_pickle=False) as data:
        relief = data["elevation"].astype(np.float32)
    samples = 4
    offsets = (np.arange(samples) + .5) / samples
    row, col = np.nonzero(water | ground)
    r = ((row[:, None, None] + offsets[None, :, None]) * relief.shape[0] / rows).astype(np.int64)
    c = ((col[:, None, None] + offsets[None, None, :]) * relief.shape[1] / columns).astype(np.int64)
    heights = relief[np.clip(r, 0, relief.shape[0] - 1), c % relief.shape[1]].reshape(row.size, -1)
    # An installed height pack measures the cell finer (world/earth_heights.py,
    # RD51); a cell the pack does not hold keeps the bundled soundings.
    from .earth_heights import finest
    pack = finest()
    if pack is not None:
        fine = 8
        offsets = (np.arange(fine) + .5) / fine
        lat = 90.0 - (row[:, None, None] + offsets[None, :, None]) * 180.0 / rows
        lon = -180.0 + (col[:, None, None] + offsets[None, None, :]) * 360.0 / columns
        lat, lon = np.broadcast_arrays(lat, lon)
        read, covered = pack.sample(lon.ravel(), lat.ravel())
        read, covered = read.reshape(row.size, -1), covered.reshape(row.size, -1).all(axis=1)
        if covered.any():
            merged = np.full(read.shape, np.nan, np.float32)
            merged[:, :heights.shape[1]] = heights
            merged[covered] = read[covered]
            heights = merged

    def mean(side, fallback):
        side = side & np.isfinite(heights)
        count = side.sum(axis=1)
        total = np.where(side, heights, 0.0).sum(axis=1)
        out = np.full((rows, columns), fallback, np.float32)
        out[row, col] = np.where(count > 0, total / np.maximum(count, 1), fallback)
        return out

    with np.errstate(invalid="ignore"):
        below, above = heights < 0, heights > 0
    return (water, np.minimum(mean(below, SHALLOW_M), SHALLOW_M),
            ground, np.maximum(mean(above, LOW_M), LOW_M))
