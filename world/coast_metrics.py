"""Measures of a coastline on the world grid.

The Coast Lab (world/coast_lab.py) counts a coast before and after the sea
shaped it with these, and the V11 coast harness (scripts/measure_coasts.py)
measures its reference worlds the same way:

* shoreline length: every land/sea cell edge at its true length;
* the box-counting dimension of the shore cells (boxes of 2 to 32 cells,
  within 70 degrees of the equator, where the grid is least stretched);
* capes and bays by the headland test of world/coastal_erosion.py, the
  share of land within ``HEADLAND_KM`` of a shore cell;
* landmasses by size class (four-connected, longitude wrapping).

Each is a plain function of a land mask, so a coast is measured the same way
whichever step drew it.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import numpy as np

#: Landmass size classes, km² (the island and continent lines of world/analysis.py).
SIZE_CLASSES = (("islet", 0.0), ("small_island", 4.0e4), ("large_island", 2.5e5),
                ("subcontinent", 1.0e6), ("continent", 2.0e6))
BOX_SIZES = (2, 4, 8, 16, 32)
#: Share of land within the headland reach at or below which a shore cell is a
#: cape, and at or above which it is a bay.
CAPE_SHARE = 0.445
BAY_SHARE = 0.62


def components(mask: np.ndarray) -> np.ndarray:
    """Four-connected pieces of ``mask`` (longitude wraps): 0.. on it, -1 off it."""
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    index = np.arange(mask.size, dtype=np.int64).reshape(h, w)
    east = mask & np.roll(mask, -1, axis=1)
    south = mask[:-1] & mask[1:]
    u = np.concatenate([index[east], index[:-1][south]])
    v = np.concatenate([np.roll(index, -1, axis=1)[east], index[1:][south]])
    parent = np.arange(mask.size, dtype=np.int64)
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
    labels = np.full(mask.size, -1, dtype=np.int64)
    cells = np.flatnonzero(mask.ravel())
    if cells.size:
        labels[cells] = np.unique(parent[cells], return_inverse=True)[1]
    return labels.reshape(h, w)


class PlaneGrid:
    """A flat map's square cells, as the measures here read a grid: a disc
    world's own map (world/disc_worlds.py ``disc_map``). Its edges are past
    the rim, sea, so the measures' wrap round the columns joins nothing."""

    plane = True

    def __init__(self, shape, cell_km: float):
        self.h, self.w = (int(n) for n in shape)
        self.cell_km = float(cell_km)
        # Every row is measured: the plane is not stretched toward a pole.
        self.lat_deg = np.zeros(self.h)
        self.cell_area_km2 = np.full((self.h, self.w), self.cell_km ** 2)

    def smooth_km(self, field, length_km, isotropic=True):
        """The globe grid's cascade of halving offsets (world/sphere.py
        ``Grid.smooth_km``), in the plane's own cells."""
        o = max(1, int(round(length_km / self.cell_km)))
        out = field
        while o >= 1:
            out = (out + np.roll(out, o, axis=1) + np.roll(out, -o, axis=1)
                   + np.roll(out, o, axis=0) + np.roll(out, -o, axis=0)) / 5.0
            o //= 2
        return out


def shore_cells(land: np.ndarray) -> np.ndarray:
    """Land cells with a sea cell beside them (four neighbours)."""
    land = np.asarray(land, dtype=bool)
    sea = ~land
    touching = np.roll(sea, 1, axis=1) | np.roll(sea, -1, axis=1)
    touching[1:] |= sea[:-1]
    touching[:-1] |= sea[1:]
    return land & touching


def shoreline_km(grid, land: np.ndarray) -> float:
    """Every land/sea cell edge at its true length, in km.

    An east-west neighbour shares a meridian edge (one cell tall); a
    north-south neighbour a parallel edge (one cell wide at that edge)."""
    land = np.asarray(land, dtype=bool)
    if getattr(grid, "plane", False):
        edges = (land != np.roll(land, -1, axis=1)).sum() + (land[:-1] != land[1:]).sum()
        return float(edges * grid.cell_km)
    h, w = land.shape
    lat = np.asarray(grid.lat_deg, dtype=np.float64)
    tall_km = math.pi * float(grid.radius_km) / h
    across = land != np.roll(land, -1, axis=1)
    edge_lat = np.deg2rad(0.5 * (lat[:-1] + lat[1:]))
    wide_km = 2.0 * math.pi * float(grid.radius_km) / w * np.cos(edge_lat)
    stacked = land[:-1] != land[1:]
    return float(across.sum() * tall_km + (stacked.sum(axis=1) * wide_km).sum())


def box_dimension(grid, land: np.ndarray) -> Tuple[Optional[float], Dict[str, int]]:
    """The box-counting dimension of the shore cells, and the box counts."""
    shore = shore_cells(land)
    lat = np.asarray(grid.lat_deg, dtype=np.float64)
    rows = np.flatnonzero(np.abs(lat) <= 70.0)
    window = shore[rows[0]:rows[-1] + 1] if rows.size else shore
    counts = []
    for size in BOX_SIZES:
        hh = int(math.ceil(window.shape[0] / size)) * size
        ww = int(math.ceil(window.shape[1] / size)) * size
        padded = np.zeros((hh, ww), dtype=bool)
        padded[:window.shape[0], :window.shape[1]] = window
        boxes = padded.reshape(hh // size, size, ww // size, size).any(axis=(1, 3))
        counts.append(int(boxes.sum()))
    usable = [(s, n) for s, n in zip(BOX_SIZES, counts) if n > 0]
    dimension = None
    if len(usable) >= 3:
        slope, _ = np.polyfit(np.log([1.0 / s for s, _ in usable]),
                              np.log([n for _, n in usable]), 1)
        dimension = round(float(slope), 4)
    return dimension, dict(zip(map(str, BOX_SIZES), counts))


def capes_and_bays(grid, land: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Shore cells that are capes and shore cells that are bays."""
    from .coastal_erosion import HEADLAND_KM
    land = np.asarray(land, dtype=bool)
    shore = shore_cells(land)
    frac = grid.smooth_km(land.astype(np.float64), HEADLAND_KM)
    return shore & (frac <= CAPE_SHARE), shore & (frac >= BAY_SHARE)


def landmass_classes(grid, land: np.ndarray) -> Dict[str, int]:
    """How many landmasses fall in each of :data:`SIZE_CLASSES`."""
    land = np.asarray(land, dtype=bool)
    labels = components(land)
    n = int(labels.max()) + 1 if land.any() else 0
    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    sizes = np.bincount(labels[land], weights=area[land], minlength=n)
    classes = {}
    for index, (name, low) in enumerate(SIZE_CLASSES):
        high = SIZE_CLASSES[index + 1][1] if index + 1 < len(SIZE_CLASSES) else math.inf
        classes[name] = int(((sizes >= low) & (sizes < high)).sum())
    return classes


def measure(grid, land: np.ndarray, within: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Every measure above for one land mask; its land share of the cells
    ``within`` (a disc's, inside its rim), or of the whole grid."""
    land = np.asarray(land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    if within is not None:
        area = np.where(within, area, 0.0)
    cape, bay = capes_and_bays(grid, land)
    dimension, counts = box_dimension(grid, land)
    classes = landmass_classes(grid, land)
    return {
        "land_share": round(float(area[land].sum() / area.sum()), 5),
        "shoreline_km": round(shoreline_km(grid, land), 0),
        "box_dimension": dimension,
        "box_counts": counts,
        "shore_cells": int(shore_cells(land).sum()),
        "cape_cells": int(cape.sum()),
        "bay_cells": int(bay.sum()),
        "capes": int(components(cape).max() + 1),
        "bays": int(components(bay).max() + 1),
        "landmasses": classes,
        "landmass_count": int(sum(classes.values())),
        "islets": classes["islet"],
    }
