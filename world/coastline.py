"""Coastlines as closed rings, traced once and shared by every export.

The land used to leave CartoVox as one axis-aligned rectangle per run of wet
cells -- 8,899 of them for a single Quick world. Every rectangle was accurate
and the set of them was useless: opened in QGIS it is a staircase, it cannot be
styled as a coastline, and it carries no islands or lakes as such, only boxes.

Marching squares gives the line the simulation actually solved for, interpolated
between cell centres rather than snapped to their edges. The same tracer already
draws the SVG coastline in `world.export`, so this introduces nothing new to
install and nothing new to disagree with.

What this module adds over a bare contour is the part that makes the result a
*polygon* rather than a pile of lines: each closed ring is tested to find out
whether land or water lies inside it, water rings are matched to the smallest
land ring that contains them, and the pair is emitted as a GeoJSON polygon with
holes. That is the difference between a continent with a lake in it and a
continent with a lake drawn on top of it.

Limits worth stating rather than hiding:

* A landmass crossing the antimeridian is split there, because the grid is
  traced as it is stored. RFC 7946 asks for exactly that split.
* The poles are grid edges, so a ring that reaches one closes along the edge.
* Rings smaller than a single cell are dropped: they carry no information and
  cost as many bytes as a coastline.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

#: Rings with fewer points than this cannot enclose an area worth exporting.
MIN_RING_POINTS = 4


def _segments(field: np.ndarray, level: float) -> List[np.ndarray]:
    """Marching-squares rings in (column, row) cell coordinates."""
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    figure = plt.figure()
    try:
        axes = figure.add_subplot()
        contours = axes.contour(np.asarray(field, dtype=float), levels=[level])
        return [np.asarray(segment) for segment in contours.allsegs[0]]
    finally:
        plt.close(figure)


def _closed(ring: np.ndarray) -> np.ndarray:
    """Return ``ring`` with its first point repeated at the end."""
    if not np.allclose(ring[0], ring[-1]):
        return np.vstack([ring, ring[:1]])
    return ring


def _signed_area(ring: np.ndarray) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]) / 2.0)


def _edge_probes(ring: np.ndarray):
    """Yield ``(outward, inward)`` point pairs straddling the ring's edges."""
    count = len(ring) - 1
    if count < 1:
        return
    # Several edges spread around the ring, because any single one can sit on
    # a one-cell isthmus where both offsets read the same.
    for index in np.linspace(0, count - 1, min(count, 9)).round().astype(int):
        start, end = ring[index], ring[index + 1]
        edge = end - start
        length = float(np.hypot(*edge))
        if length < 1e-9:
            continue
        normal = np.array([-edge[1], edge[0]]) / length
        middle = (start + end) / 2.0
        yield middle + normal * 0.7, middle - normal * 0.7


def _inside_probe(ring: np.ndarray) -> Tuple[float, float] | None:
    """A point just inside ``ring``, hard against its own boundary.

    Deliberately not a point deep inside: a lake with an island in it would
    answer from the island, and a lake's hole would be filed under that island
    rather than under the continent the lake actually sits in.
    """
    from matplotlib.path import Path as PolygonPath

    path = PolygonPath(ring)
    for first, second in _edge_probes(ring):
        for candidate in (first, second):
            if path.contains_point(candidate):
                return (float(candidate[0]), float(candidate[1]))
    return None


def _at(land: np.ndarray, x: float, y: float) -> bool:
    height, width = land.shape
    column = int(np.clip(round(x), 0, width - 1))
    row = int(np.clip(round(y), 0, height - 1))
    return bool(land[row, column])


def _encloses_land(ring: np.ndarray, land: np.ndarray) -> bool:
    """Whether land, rather than water, lies inside ``ring``.

    Sampling one point deep inside the ring is wrong: a lake containing an
    island answers "land" from its own middle. The question is only ever
    settled immediately beside the line, where the ring by construction has
    water on one side and land on the other -- so both sides are sampled, and
    the one the ring encloses decides.
    """
    from matplotlib.path import Path as PolygonPath

    path = PolygonPath(ring)
    votes = 0
    for plus, minus in _edge_probes(ring):
        land_plus, land_minus = _at(land, *plus), _at(land, *minus)
        if land_plus == land_minus:
            continue
        inside = plus if path.contains_point(plus) else minus
        votes += 1 if _at(land, *inside) else -1
    return votes > 0


def _to_lonlat(ring: np.ndarray, width: int, height: int) -> List[List[float]]:
    """Cell coordinates to degrees, measured from cell centres.

    The contour runs between cell *centres*, so column 0 is the centre of the
    westmost cell rather than the meridian behind it; the half-cell offset is
    what keeps a traced coast on top of the rendered one.
    """
    lon = -180.0 + (ring[:, 0] + 0.5) * 360.0 / width
    lat = 90.0 - (ring[:, 1] + 0.5) * 180.0 / height
    lon = np.clip(lon, -180.0, 180.0)
    lat = np.clip(lat, -90.0, 90.0)
    return [[round(float(x), 5), round(float(y), 5)] for x, y in zip(lon, lat)]


def _wound(points: List[List[float]], clockwise: bool) -> List[List[float]]:
    """RFC 7946 winding: exterior rings counter-clockwise, holes clockwise."""
    ring = np.asarray(points, dtype=float)
    area = float(np.sum(ring[:-1, 0] * ring[1:, 1] - ring[1:, 0] * ring[:-1, 1]))
    is_clockwise = area < 0
    return points[::-1] if is_clockwise != clockwise else points


def land_polygons(land: np.ndarray) -> List[List[List[List[float]]]]:
    """Return GeoJSON MultiPolygon coordinates for the land in ``land``.

    Each entry is one polygon: an exterior ring followed by any water rings it
    encloses, so lakes and inland seas are holes rather than land.
    """
    from matplotlib.path import Path as PolygonPath

    land = np.asarray(land, dtype=bool)
    if land.ndim != 2:
        raise ValueError("Land must be a 2D mask")
    height, width = land.shape
    if not land.any():
        return []

    # Padded with a ring of water so that every landmass traces as a *closed*
    # ring. Without it, a coast running off the edge of the grid leaves an open
    # contour, and joining its two ends with a straight line cuts the continent
    # in half -- measured at 213,402 land cells lost on a Full world.
    padded = np.pad(land, 1, mode="constant", constant_values=False)

    exteriors: List[Tuple[float, np.ndarray]] = []
    holes: List[np.ndarray] = []
    for segment in _segments(padded.astype(float), 0.5):
        if len(segment) < MIN_RING_POINTS:
            continue
        # Back into the real grid's coordinates.
        ring = _closed(segment) - 1.0
        area = abs(_signed_area(ring))
        # Below one cell of area the ring is a speck of noise, not an island.
        if area < 1.0:
            continue
        if _encloses_land(ring, land):
            exteriors.append((area, ring))
        else:
            holes.append(ring)

    # Largest first, so a hole is matched to the tightest land around it: an
    # island in a lake in a continent belongs to the lake's parent, not the
    # continent's.
    exteriors.sort(key=lambda row: row[0], reverse=True)
    paths = [PolygonPath(ring) for _area, ring in exteriors]
    grouped: List[List[np.ndarray]] = [[ring] for _area, ring in exteriors]

    for hole in holes:
        sample = _inside_probe(hole)
        if sample is None:
            continue
        for index in range(len(paths) - 1, -1, -1):
            if paths[index].contains_point(sample):
                grouped[index].append(hole)
                break

    polygons = []
    for rings in grouped:
        exterior = _wound(_to_lonlat(rings[0], width, height), clockwise=False)
        polygon = [exterior]
        for hole in rings[1:]:
            polygon.append(
                _wound(_to_lonlat(hole, width, height), clockwise=True))
        polygons.append(polygon)
    return polygons


def land_feature(land: np.ndarray, *,
                 properties: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """One GeoJSON Feature carrying every landmass as a real coastline."""
    polygons = land_polygons(land)
    details = {"type": "Land", "name": "Coastlines",
               "landmass_count": len(polygons),
               "hole_count": sum(len(rings) - 1 for rings in polygons)}
    details.update(properties or {})
    return {"type": "Feature", "properties": details,
            "geometry": {"type": "MultiPolygon", "coordinates": polygons}}
