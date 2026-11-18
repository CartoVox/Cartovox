"""Which water is the sea, and which is a lake.

A cell under the datum is not sea because it is low. It is sea because the
ocean reaches it. Water the world ocean never reaches -- a hollow in a
continent that the relief happens to dip below sea level, or a pond an
author painted on an imported sheet -- is a lake: it has no ocean tide, no
salt from the ocean, no shipping lane and no sea name, and whether it holds
water at all is the lake model's call (world/settled_water.py settles an
enclosed below-datum basin like any other hollow, fresh, saline or a dry
pan, from its own water budget).

The one exception is size. An enclosed basin as large as an inland sea
(``INLAND_SEA_MIN_AREA_KM2``, the worldbook's line, between Lake Superior
and the Caspian) stays sea: at that size it keeps its own salt, its own
waves and its own name, as the Caspian does. Its tide is its own too, which
world/tides.py works out from :func:`sea_basins`.

Connection is read on the graph water itself flows on
(world/surface_topology.py): eight neighbours, longitude wrapping and the
poles folded, so a strait one cell wide -- or two water cells touching
corner to corner -- joins a bay to the sea.

This is the single place that decides it. The land mask every stage reads
is :func:`land_mask` (or :func:`lakes_are_land` on a mask an author
confirmed), so tides, coasts, ports, sea ice, names and the cell inspector
all see the same sea. Such a hollow keeps its depth through glaciation and
erosion, which otherwise hold land a metre above the datum, and renderers
that draw a coast where the heights cross zero sign them by the saved land
first (:func:`land_signed_elevation`).
"""

from __future__ import annotations

from typing import Tuple

import numpy as np

#: The smallest enclosed basin that is a sea rather than a lake (km²). The
#: worldbook names enclosed basins from this size as inland seas
#: (worldbook.measure_water_bodies) and the coastal geosites already read
#: smaller enclosed water as lakes (world/geosite_coastal.py).
INLAND_SEA_MIN_AREA_KM2 = 90_000.0

#: How far from the datum :func:`land_signed_elevation` puts a cell whose
#: height disagrees with its saved land or sea.
SIGN_MARGIN_M = 1.0


def water_components(grid, water: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Connected bodies of ``water`` on the surface-water graph.

    Returns ``(labels, areas_km2)``: ``labels`` is ``-1`` off the water and
    ``0..n-1`` on it, numbered largest body first (ties by first cell), and
    ``areas_km2[i]`` is body ``i``'s area.
    """
    from .surface_topology import neighbours
    water = np.asarray(water, dtype=bool)
    shape = water.shape
    labels = np.full(shape, -1, dtype=np.int64)
    if not water.any():
        return labels, np.zeros(0, dtype=np.float64)
    flat = water.ravel()
    cells = np.flatnonzero(flat)
    area = np.asarray(grid.cell_area_km2, dtype=np.float64).ravel()[cells]
    # The same bodies, numbered the same way, compiled (world/ground_kernel.py).
    from . import ground_kernel
    compiled = ground_kernel.water_bodies(neighbours(grid), flat)
    if compiled is not None:
        inverse, first = compiled
        return _numbered(labels, cells, inverse, first, area)
    adjacent = neighbours(grid)[:, cells]
    # Each water-water edge once (the graph is reciprocal) is enough.
    source = np.broadcast_to(cells[None, :], adjacent.shape)
    keep = flat[adjacent] & (adjacent > source)
    u = source[keep]
    v = adjacent[keep]
    parent = np.arange(flat.size, dtype=np.int64)
    # Hook every root to the smallest root beside it, then shortcut every
    # pointer to its root; repeat until no edge joins two roots.
    while u.size:
        pu, pv = parent[u], parent[v]
        differ = pu != pv
        if not differ.any():
            break
        u, v = u[differ], v[differ]
        pu, pv = pu[differ], pv[differ]
        np.minimum.at(parent, np.maximum(pu, pv), np.minimum(pu, pv))
        while True:
            jumped = parent[parent]
            if np.array_equal(jumped, parent):
                break
            parent = jumped
    roots = parent[cells]
    unique, first, inverse = np.unique(roots, return_index=True,
                                       return_inverse=True)
    return _numbered(labels, cells, inverse, first, area)


def _numbered(labels, cells, inverse, first, area):
    """``water_components``' labels and areas from each water cell's body
    (``inverse``) and each body's first cell among them (``first``)."""
    areas = np.bincount(inverse, weights=area, minlength=first.size)
    # Largest first; equal areas keep their scan order, so the numbering is
    # a property of the map rather than of the sort.
    order = np.lexsort((first, -areas))
    rank = np.empty_like(order)
    rank[order] = np.arange(order.size)
    labels.ravel()[cells] = rank[inverse]
    return labels, areas[order]


def sea_basins(grid, water: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The sea's basins among ``water``: ``(labels, areas_km2)``.

    Label ``0`` is the world ocean (the largest body, whatever its size);
    ``1..`` are enclosed inland seas of at least ``INLAND_SEA_MIN_AREA_KM2``,
    largest first. Everything else -- land, and water too small and too
    enclosed to be sea -- is ``-1``.
    """
    labels, areas = water_components(grid, water)
    if not areas.size:
        return labels, areas
    seas = np.flatnonzero((areas >= INLAND_SEA_MIN_AREA_KM2)
                          | (np.arange(areas.size) == 0))
    renumber = np.full(areas.size, -1, dtype=np.int64)
    renumber[seas] = np.arange(seas.size)
    out = np.where(labels >= 0, renumber[np.maximum(labels, 0)], -1)
    return out, areas[seas]


def enclosed_water(grid, water: np.ndarray) -> np.ndarray:
    """Water no sea reaches and too small to be one: the lakes among it."""
    water = np.asarray(water, dtype=bool)
    labels, _ = sea_basins(grid, water)
    return water & (labels < 0)


def lakes_are_land(grid, land: np.ndarray) -> np.ndarray:
    """``land`` with every enclosed lake-sized water body made land.

    Lakes live on land in this model (the ``lake`` mask is a subset of
    ``land``), so a water body the sea does not reach becomes a hollow the
    lake model fills -- or leaves dry -- from its own water budget.
    """
    land = np.asarray(land, dtype=bool)
    return land | enclosed_water(grid, ~land)


def land_mask(grid, elevation: np.ndarray, level: float = 0.0) -> np.ndarray:
    """The world's land: ground above ``level``, and every hollow below it
    that the sea does not reach (see :func:`lakes_are_land`)."""
    return lakes_are_land(grid, np.asarray(elevation) > level)


def land_signed_elevation(elevation: np.ndarray, land) -> np.ndarray:
    """``elevation`` with its sign made to agree with the saved ``land`` mask.

    Renderers draw the coast where a smoothly resampled elevation crosses
    zero. A lake's hollow below the datum is land all the same, so it must
    not be drawn as sea: such cells read a metre above the datum here (and
    saved sea above it a metre below), as an import reconciles its own
    mask. Shading still reads the true heights.
    Where the mask already agrees -- every world without such a hollow --
    the very same array comes back.
    """
    elevation = np.asarray(elevation)
    if land is None or np.shape(land) != elevation.shape:
        return elevation
    land = np.asarray(land, dtype=bool)
    hollow = land & (elevation <= 0.0)
    raised = ~land & (elevation > 0.0)
    if not (hollow.any() or raised.any()):
        return elevation
    out = np.where(hollow, SIGN_MARGIN_M, elevation)
    out = np.where(raised, -SIGN_MARGIN_M, out)
    return out.astype(elevation.dtype, copy=False)



def land_heights(source) -> np.ndarray:
    """The heights a render source's coast is drawn from: its elevation,
    signed by the saved land mask (``land_elevation``) when it carries one
    (world/render_studio.Source does)."""
    return getattr(source, "land_elevation", source.elevation)
