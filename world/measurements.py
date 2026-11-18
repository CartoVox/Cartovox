"""Shared measurements for saved-world facts and their descriptions.

Areas are supplied by the world's spherical grid; radius is always explicit.
An empty region has no mean. Invalid data is an error, never an implicit zero
or an invitation to silently drop cells from a reported measurement.
"""
from __future__ import annotations

import math
from typing import Any, NamedTuple, Optional, Tuple

import numpy as np

MEASUREMENT_VERSION = 1

#: What a realm's share of the world is a share of, in the lore, the
#: Worldbook and Living History alike: a lake is water a realm borders or
#: holds, not ground, so it is in neither the realm's land nor the world's.
LAND_BASIS = "the world's land outside lakes"


def land_outside_lakes(land, lake=None):
    """The land mask that realm shares are measured on (:data:`LAND_BASIS`).

    ``lake`` may be missing (a world saved without lakes has none); a lake
    mask of another shape is an error, not an invitation to count lakes.
    """
    land = np.asarray(land, dtype=bool)
    if lake is None:
        return land
    lake = np.asarray(lake, dtype=bool)
    if lake.shape != land.shape:
        raise ValueError("The lake mask must lie on the land grid")
    return land & ~lake


def cells_within_km(shape, row, col, radius_km, reach_km):
    """Cell-centre samples inside a spherical cap, with exact arc distances.

    Search only candidate latitude bands and longitude spans. Longitude wraps;
    crossing the north pole never wraps into the southern edge of the raster.
    The centre cell is retained on coarse grids, without inventing finer data.
    """
    h, w = map(int, shape)
    if h < 1 or w < 1 or not 0 <= row < h:
        raise ValueError("Invalid sampling grid or row")
    if not np.isfinite([radius_km, reach_km]).all() or radius_km <= 0 or reach_km < 0:
        raise ValueError("Sampling radius must be positive and reach nonnegative")
    col = int(col) % w
    angle = min(float(reach_km) / radius_km, math.pi)
    steps = int(math.ceil(angle * h / math.pi))
    phi0 = math.pi / 2 - (row + .5) * math.pi / h
    limit = math.sin(angle / 2) ** 2
    found_rows, found_cols, distances = [], [], []
    for r in range(max(0, row - steps), min(h, row + steps + 1)):
        phi = math.pi / 2 - (r + .5) * math.pi / h
        north = math.sin((phi - phi0) / 2) ** 2
        if north > limit + 1e-15:
            continue
        ratio = np.clip((limit - north) / (math.cos(phi) * math.cos(phi0)), 0, 1)
        span = int(math.floor(2 * math.asin(math.sqrt(ratio)) * w / (2 * math.pi) + 1e-9))
        columns = np.arange(w) if span >= w // 2 else np.arange(col - span, col + span + 1) % w
        half_lon = (columns - col) * math.pi / w
        haversine = north + math.cos(phi) * math.cos(phi0) * np.sin(half_lon) ** 2
        distance = 2 * radius_km * np.arcsin(np.sqrt(np.clip(haversine, 0, 1)))
        keep = distance <= reach_km + 1e-8
        found_rows.extend([r] * int(keep.sum()))
        found_cols.extend(columns[keep])
        distances.extend(distance[keep])
    return np.asarray(found_rows, dtype=np.intp), np.asarray(found_cols, dtype=np.intp), np.asarray(distances)


def nearest_mask_distance_km(mask, radius_km, *, max_distance_km=None):
    """Nearest cell-centre arc distance within a bounded latitude band.

    On a fixed latitude row the closest longitude minimizes spherical distance.
    Find it with sorted circular columns, then minimize over eligible rows. This
    is exact up to float32 output precision, with no optional spatial dependency
    or full XYZ grid. Missing/out-of-range sources have infinite distance.
    """
    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or not all(mask.shape) or not math.isfinite(radius_km) or radius_km <= 0:
        raise ValueError("A nonempty grid and positive finite planet radius are required")
    if max_distance_km is not None and (not math.isfinite(max_distance_km) or max_distance_km < 0):
        raise ValueError("Distance limit must be finite and nonnegative")
    out = np.full(mask.shape, np.inf, dtype=np.float32)
    out[mask] = 0
    if not mask.any() or mask.all():
        return out
    h, w = mask.shape
    angle = min(max_distance_km / radius_km, math.pi) if max_distance_km is not None else math.pi
    steps = int(math.ceil(angle * h / math.pi))
    latitude = math.pi / 2 - (np.arange(h) + .5) * math.pi / h
    columns = np.arange(w)
    limit = math.sin(angle / 2) ** 2
    for source_row in np.flatnonzero(mask.any(axis=1)):
        sources = np.flatnonzero(mask[source_row])
        index = np.searchsorted(sources, columns)
        left, right = sources[(index - 1) % len(sources)], sources[index % len(sources)]
        delta = np.minimum((columns - left) % w, (right - columns) % w)
        longitude_term = np.sin(delta * math.pi / w) ** 2
        rows = np.arange(max(0, source_row - steps), min(h, source_row + steps + 1))
        north = np.sin((latitude[rows] - latitude[source_row]) / 2) ** 2
        haversine = north[:, None] + (np.cos(latitude[rows]) * math.cos(latitude[source_row]))[:, None] * longitude_term
        bounded = np.where(haversine <= limit + 1e-15, haversine, np.inf)
        out[rows] = np.minimum(out[rows], bounded)
    flat = out.ravel()
    for start in range(0, flat.size, 65536):
        part = flat[start:start + 65536]
        known = np.isfinite(part)
        part[known] = 2 * radius_km * np.arcsin(np.sqrt(np.clip(part[known].astype(float), 0, 1)))
    return out


def route_length_km(grid, points) -> float:
    """Sum spherical arc lengths along the route's saved grid-cell path
    (straight steps on a flat world's sheet)."""
    points = np.asarray(points)
    if len(points) < 2:
        return 0.0
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError("Route points must be finite row/column pairs")
    if getattr(grid, "plane", False):
        # A flat world's sheet: straight steps of its square cells, the
        # nearest way round on a torus (world/planar_grid.py).
        steps = np.abs(np.diff(np.asarray(points, dtype=float), axis=0))
        if getattr(grid, "wraps", False):
            steps = np.minimum(steps, np.array([grid.h, grid.w], dtype=float) - steps)
        return float(np.hypot(steps[:, 0], steps[:, 1]).sum() * float(grid.cell_km))
    rows = np.clip(points[:, 0], 0, grid.h - 1).astype(int)
    columns = np.mod(points[:, 1], grid.w).astype(int)
    # Work on route points only: saved-world audits must not allocate an
    # entire spherical grid just to check a handful of connections.
    lat = np.deg2rad(90.0 - (rows + .5) * (180.0 / grid.h))
    lon = np.deg2rad(-180.0 + (columns + .5) * (360.0 / grid.w))
    xyz = np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    return float(np.arccos(np.clip(
        np.einsum("ij,ij->i", xyz[:-1], xyz[1:]), -1, 1)).sum() * grid.radius_km)


def area_mean(values, cell_area, mask=None) -> float | None:
    """Area-weighted mean over a region, in the input field's units."""
    values = np.asarray(values, dtype=float)
    area = np.asarray(cell_area, dtype=float)
    if values.shape != area.shape:
        raise ValueError("Values and cell areas must share a shape")
    if mask is not None:
        mask = np.asarray(mask, dtype=bool)
        if mask.shape != values.shape:
            raise ValueError("Measurement mask must share the field's shape")
        values, area = values[mask], area[mask]
    if not np.isfinite(area).all() or (area < 0).any():
        raise ValueError("Cell areas must be finite and nonnegative")
    positive = area > 0
    if not positive.any():
        return None
    if not np.isfinite(values[positive]).all():
        raise ValueError("Measured cells contain non-finite values")
    return float(np.average(values[positive], weights=area[positive]))


def spherical_distance_km(left, right, radius_km: float) -> float:
    """Shortest great-circle distance between (latitude, longitude) points."""
    if not math.isfinite(radius_km) or radius_km <= 0:
        raise ValueError("Planet radius must be finite and positive")
    lat1, lon1 = map(math.radians, left)
    lat2, lon2 = map(math.radians, right)
    if not all(map(math.isfinite, (lat1, lon1, lat2, lon2))):
        raise ValueError("Coordinates must be finite")
    if abs(lat1) > math.pi / 2 or abs(lat2) > math.pi / 2:
        raise ValueError("Latitude must lie between -90 and 90 degrees")
    chord = (math.sin((lat2 - lat1) / 2) ** 2
             + math.cos(lat1) * math.cos(lat2)
             * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * radius_km * math.asin(math.sqrt(max(0.0, min(1.0, chord))))


def spherical_midpoint(left, right) -> tuple[float, float]:
    """Midpoint on the shortest arc, including crossings of the date line.

    Antipodes have no unique shortest-arc midpoint. Raise rather than invent a
    geographically meaningful location for such a relationship.
    """
    spherical_distance_km(left, right, 1.0)  # validate coordinates
    def vector(point):
        lat, lon = map(math.radians, point)
        return np.array([math.cos(lat) * math.cos(lon),
                         math.cos(lat) * math.sin(lon), math.sin(lat)])
    point = vector(left) + vector(right)
    norm = float(np.linalg.norm(point))
    if norm < 1e-12:
        raise ValueError("Antipodal points have no unique midpoint")
    point /= norm
    return (math.degrees(math.asin(float(np.clip(point[2], -1, 1)))),
            math.degrees(math.atan2(point[1], point[0])))


def spherical_polyline_distance_km(point, line, radius_km: float) -> float:
    """Distance to the closest minor great-circle arc of a (lat, lon) line.

    Project onto each segment's great-circle plane, retaining the projection
    only when it lies on the minor arc. Endpoints cover the other cases,
    including repeated vertices and a point at the circle's pole. Antipodal
    endpoints have no unique arc and must not silently define a border.
    """
    spherical_distance_km(point, point, radius_km)
    points = np.asarray(line, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 2 or not len(points)
            or not np.isfinite(points).all() or (np.abs(points[:, 0]) > 90).any()):
        raise ValueError("A line needs finite latitude/longitude points with valid latitudes")

    def vectors(coords):
        lat, lon = np.radians(coords).T
        return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))

    def angles(a, b):
        return np.arctan2(np.linalg.norm(np.cross(a, b), axis=-1), np.sum(a * b, axis=-1))

    p, = vectors(np.asarray([point]))
    vertices = vectors(points)
    best = float(angles(vertices, p).min())
    a, b = vertices[:-1], vertices[1:]
    normals = np.cross(a, b)
    lengths = np.linalg.norm(normals, axis=1)
    if ((lengths < 1e-12) & (np.sum(a * b, axis=1) < 0)).any():
        raise ValueError("Antipodal endpoints have no unique border arc")
    usable = lengths > 1e-12
    a, b, normals = a[usable], b[usable], normals[usable] / lengths[usable, None]
    projections = p - (normals @ p)[:, None] * normals
    lengths = np.linalg.norm(projections, axis=1)
    usable = lengths > 1e-12
    a, b, projections = a[usable], b[usable], projections[usable] / lengths[usable, None]
    on_arc = angles(a, projections) + angles(projections, b) <= angles(a, b) + 1e-12
    if on_arc.any():
        best = min(best, float(angles(projections[on_arc], p).min()))
    return best * radius_km


def label_adjacency(labels) -> dict[int, set[int]]:
    """Edge-sharing nonnegative regions on an equirectangular world grid.

    Longitude wraps. The two polar edges never touch one another, and meeting
    at a pole's single point is not a shared land border. Inspect every cell:
    subsampling can erase an intervening sea or a narrow third territory.
    """
    labels = np.asarray(labels)
    if labels.ndim != 2 or not np.issubdtype(labels.dtype, np.integer):
        raise ValueError("Region labels must be a two-dimensional integer grid")
    neighbours: dict[int, set[int]] = {}
    for left, right in ((labels, np.roll(labels, -1, axis=1)),
                        (labels[:-1], labels[1:])):
        shared = (left >= 0) & (right >= 0) & (left != right)
        pairs = np.stack((left[shared], right[shared]), axis=1)
        for a, b in np.unique(np.sort(pairs, axis=1), axis=0):
            a, b = int(a), int(b)
            neighbours.setdefault(a, set()).add(b)
            neighbours.setdefault(b, set()).add(a)
    return neighbours


def label_border_samples(labels) -> dict[tuple[int, int], tuple[tuple[int, int], tuple[int, int]]]:
    """One actual pair of edge-sharing cells for each adjacent region pair.

    A sample locates a real border segment; it is not a border centroid or a
    claim that a nearby named river or range follows that border.
    """
    labels = np.asarray(labels)
    if labels.ndim != 2 or not np.issubdtype(labels.dtype, np.integer):
        raise ValueError("Region labels must be a two-dimensional integer grid")
    samples = {}
    for axis, left, right in ((1, labels, np.roll(labels, -1, axis=1)),
                              (0, labels[:-1], labels[1:])):
        shared = (left >= 0) & (right >= 0) & (left != right)
        rows, cols = np.nonzero(shared)
        pairs = np.sort(np.stack((left[shared], right[shared]), axis=1), axis=1)
        unique, first = np.unique(pairs, axis=0, return_index=True)
        for pair, index in zip(unique, first):
            key = tuple(map(int, pair))
            row, col = int(rows[index]), int(cols[index])
            other = (row, (col + 1) % labels.shape[1]) if axis == 1 else (row + 1, col)
            samples.setdefault(key, ((row, col), other))
    return samples


# ---------------------------------------------------------------------------
# A frame of square cells that does not wrap (a continent's or a region's
# equal-area frame, world/frames.py ``LAEAFrame``): the world's distance and
# neighbourhood rules measured on its plane (docs/continent-maps.md, C7).
# ---------------------------------------------------------------------------

def is_plane(frame) -> bool:
    """Whether ``frame`` is a grid of square ``cell_km`` cells that does not
    wrap, on which the rules below measure; the world's own grid is not."""
    return frame is not None and not getattr(frame, "wraps", True) and hasattr(frame, "cell_km")


def plane_distance_km(mask, cell_km: float) -> np.ndarray:
    """Distance (km) from every cell to the nearest True cell of ``mask`` on
    a plane of square ``cell_km`` cells; inf where ``mask`` holds none.

    The exact Euclidean distance between cell centres. On an equal-area
    frame the plane distance is the ground distance to within the
    projection's few per cent across a continent.
    """
    import cv2
    mask = np.asarray(mask, dtype=bool)
    if not mask.any():
        return np.full(mask.shape, np.inf, dtype=np.float32)
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2,
                                 cv2.DIST_MASK_PRECISE) * np.float32(cell_km)


def edge_km(plane) -> np.ndarray:
    """Distance (km) from every cell's centre to the frame's nearest edge."""
    h, w = plane.frame.h, plane.frame.w
    rows = np.minimum(np.arange(h) + 0.5, h - np.arange(h) - 0.5)
    cols = np.minimum(np.arange(w) + 0.5, w - np.arange(w) - 0.5)
    return np.minimum(rows[:, None], cols[None, :]) * plane.cell_km


def joined_distance_km(fine_km, plane, beyond_km) -> np.ndarray:
    """A distance measured on the frame where nothing beyond its edge can be
    nearer (the nearest is closer than the edge), else the nearer of that
    and ``beyond_km``, the world's own distance (resampled onto the frame),
    which cannot be nearer than the edge."""
    fine = np.asarray(fine_km, dtype=float)
    edge = edge_km(plane)
    world = np.nan_to_num(np.asarray(beyond_km, dtype=float), nan=np.inf)
    return np.where(fine <= edge, fine, np.minimum(fine, np.maximum(world, edge)))


def world_cell_span(frame, world_rows: int) -> int:
    """How many of ``frame``'s cells span one of the world's cells (its
    north-south height, ``world_rows`` rows from pole to pole): the step at
    which a rule the world states between neighbouring cells reads the same
    ground on a finer frame."""
    world_km = math.pi * float(frame.radius_km) / max(int(world_rows), 1)
    return max(1, int(round(world_km / float(frame.cell_km))))


def span_neighbours(values, span: int):
    """The 3 x 3 neighbourhood of every cell at the world's ground scale on
    a frame that does not wrap: the mean over ``span`` by ``span`` cells
    (as a world cell is), read ``span`` cells off in each direction, the
    edges clamped. With ``span`` 1 these are the plain clamped neighbours."""
    a = np.asarray(values, dtype=float)
    h, w = a.shape
    if span > 1:
        lo = span // 2
        hi = span - lo
        padded = np.pad(a, ((lo, hi), (lo, hi)), mode="edge")
        total = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        a = (total[span:span + h, span:span + w] - total[:h, span:span + w]
             - total[span:span + h, :w] + total[:h, :w]) / (span * span)
    rows = np.arange(h)
    cols = np.arange(w)
    return [a[np.clip(rows + dr * span, 0, h - 1)][:, np.clip(cols + dc * span, 0, w - 1)]
            for dr in (-1, 0, 1) for dc in (-1, 0, 1)]


class Plane(NamedTuple):
    """A frame that does not wrap, as the world's rules measure on it:
    the ``frame``, its ``cell_km``, the world's grid ``world_shape`` and
    ``span``, the frame's cells across one world cell."""
    frame: Any
    cell_km: float
    world_shape: Tuple[int, int]
    span: int


def plane_of(frame, world_shape) -> Optional[Plane]:
    """The plane of ``frame`` for a world of ``world_shape``, or None on the
    world's own grid (whose rules stay as they are)."""
    if not is_plane(frame):
        return None
    shape = (int(world_shape[0]), int(world_shape[1]))
    return Plane(frame, float(frame.cell_km), shape, world_cell_span(frame, shape[0]))


def plane_cells(plane: Plane, lat, lon):
    """Rows and columns of points on the plane's frame, in cell units (cell
    (r, c) spans r..r+1 and c..c+1), NaN where the frame cannot reach."""
    fx, fy = plane.frame.fractions(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
    return np.asarray(fy, dtype=float) * plane.frame.h, np.asarray(fx, dtype=float) * plane.frame.w
