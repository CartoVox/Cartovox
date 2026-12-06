"""Butterfly maps: the globe unfolded from a polyhedron, the sea charts' projections.

A butterfly map wraps the sphere in a polyhedron, projects each patch of the
globe onto its face from the sphere's centre (a gnomonic projection, so
every great circle -- a ship's shortest course -- is a straight line within a
face), and unfolds the faces into one flat sheet with the North Pole at the
top and the lobes spread beneath it like wings. The oceans stay whole and the
distortion never grows large, which is why both are used for sea charts.

* **Cahill butterfly** (Bernard Cahill, 1909): the regular octahedron, eight
  triangular faces, one per octant of the globe.
* **Waterman butterfly** (Steve Waterman, 1996): the octahedron with its
  corners cut, each face a hexagon with a small triangle at each corner,
  which keeps the continents off the fold lines.

The faces, the order they unfold in and the layout follow the widely used
construction of Jason Davies' polyhedral projections (d3-geo-polyhedral):
the same octahedron, the same unfolding tree and, for Waterman, the same
corner cut (at 3/sqrt(10) and 1/sqrt(10) along each edge). The browser
carries a copy of this module in web/map-projection.js; tests hold the two
to one another.

Everything is in sheet fractions like the other projections: (0, 0) top
left, (1, 1) bottom right, with transparent sky between the lobes.
"""
from __future__ import annotations

import functools
import math
from typing import Dict, List, Sequence, Tuple

import numpy as np

#: The octahedron: the poles and four points on the equator, by (lon, lat).
OCTAHEDRON = ((0.0, 90.0), (-90.0, 0.0), (0.0, 0.0), (90.0, 0.0), (180.0, 0.0), (0.0, -90.0))
#: Its eight faces, one per octant, and which face each unfolds from.
OCTAHEDRON_FACES = ((0, 2, 1), (0, 3, 2), (5, 1, 2), (5, 2, 3), (0, 1, 4), (0, 4, 3), (5, 4, 1), (5, 3, 4))
BUTTERFLY_PARENTS = (-1, 0, 0, 1, 0, 1, 4, 5)
#: Where Waterman cuts each edge: 3/sqrt(10) of one end, 1/sqrt(10) of the other.
WATERMAN_NEAR, WATERMAN_FAR = 3.0 / math.sqrt(10.0), 1.0 / math.sqrt(10.0)
#: The tie rule every polyhedral sheet chooses a face by, here and in
#: web/map-projection.js (FACE_TIE): a point within this much of a face (its
#: edge planes, or for the icosahedron its centre's lead over the nearest
#: centre) is on it, and of the faces a point is on -- along an edge, at a
#: corner, at a pole -- the lowest-numbered one draws it. On a cut edge the
#: two faces sit apart on the sheet, so both lenses must break the tie alike.
FACE_TIE = 1e-9
EPSILON = FACE_TIE


def cartesian(lon_deg: float, lat_deg: float) -> np.ndarray:
    lon, lat = math.radians(lon_deg), math.radians(lat_deg)
    return np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)])


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector)


class Face:
    """One face: a convex patch of the sphere, its plane and its place on the sheet."""

    def __init__(self, vertices: Sequence[np.ndarray], centre: np.ndarray):
        self.vertices = [np.asarray(v, dtype=np.float64) for v in vertices]
        self.centre = _unit(np.asarray(centre, dtype=np.float64))
        # A tangent basis with (e1, e2, centre) right-handed: seen from outside
        # the globe every face keeps its own handedness, so unfolding one onto
        # another is a rotation and never a mirror.
        seed = np.array([0.0, 0.0, 1.0]) if abs(self.centre[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        self.e1 = _unit(np.cross(seed, self.centre))
        self.e2 = np.cross(self.centre, self.e1)
        # Great-circle edges as inward normals: a point is on this face when it
        # is on the inner side of every edge.
        normals = []
        count = len(self.vertices)
        # Oriented by the face's own middle, not its projection centre: a
        # corner projected from its corner has that point on two of its edges.
        middle = _unit(sum(self.vertices))
        for index in range(count):
            a, b = self.vertices[index], self.vertices[(index + 1) % count]
            normal = np.cross(a, b)
            if normal @ middle < 0:
                normal = -normal
            normals.append(normal / np.linalg.norm(normal))
        self.normals = np.asarray(normals)
        # The similarity that places this face's plane on the sheet: z' = s z + t.
        self.scale = complex(1.0, 0.0)
        self.shift = complex(0.0, 0.0)
        self.outline = np.zeros((count, 2))

    def plane(self, points: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Gnomonic coordinates of unit vectors (N, 3) in this face's plane."""
        depth = points @ self.centre
        return (points @ self.e1) / depth, (points @ self.e2) / depth

    def place(self, u: np.ndarray, v: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        z = self.scale * (u + 1j * v) + self.shift
        return z.real, z.imag

    def unplace(self, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        z = ((x + 1j * y) - self.shift) / self.scale
        return z.real, z.imag

    def contains(self, points: np.ndarray) -> np.ndarray:
        return np.all(points @ self.normals.T >= -EPSILON, axis=1) & (points @ self.centre > 0)


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    return bool(np.linalg.norm(a - b) < 1e-9)


def _unfold(faces: List[Face], parents: Sequence[int]) -> None:
    """Lay every face beside its parent, sharing the edge they have in common."""
    placed = [False] * len(faces)
    pending = list(range(len(faces)))
    while pending:
        progress = False
        for index in list(pending):
            parent = parents[index]
            face = faces[index]
            if parent < 0:
                face.scale, face.shift = complex(1.0, 0.0), complex(0.0, 0.0)
            elif placed[parent]:
                other = faces[parent]
                shared = [v for v in face.vertices if any(_same(v, w) for w in other.vertices)]
                if len(shared) < 2:
                    raise ValueError(f"face {index} shares no edge with face {parent}")
                a, b = shared[0], shared[1]
                ua, va = face.plane(a[None, :])
                ub, vb = face.plane(b[None, :])
                pa = other.place(*other.plane(a[None, :]))
                pb = other.place(*other.plane(b[None, :]))
                za, zb = complex(ua[0], va[0]), complex(ub[0], vb[0])
                target_a, target_b = complex(pa[0][0], pa[1][0]), complex(pb[0][0], pb[1][0])
                face.scale = (target_b - target_a) / (zb - za)
                face.shift = target_a - face.scale * za
            else:
                continue
            placed[index] = True
            pending.remove(index)
            progress = True
        if not progress:
            raise ValueError("the unfolding tree does not reach every face")
    for face in faces:
        u, v = face.plane(np.asarray(face.vertices))
        x, y = face.place(u, v)
        face.outline = np.stack([x, y], axis=1)


class Butterfly:
    """A polyhedral map: faces unfolded, turned North up and fitted to a sheet."""

    def __init__(self, faces: List[Face], parents: Sequence[int]):
        _unfold(faces, parents)
        self.faces = faces
        # North up: the North Pole's point on the sheet sits on the vertical
        # through the middle of the prime meridian's fold, with the fold hanging
        # straight down from it.
        north = cartesian(0.0, 90.0)
        below = cartesian(0.0, 45.0)
        pole = self._sheet_point(north)
        middle = self._sheet_point(below)
        angle = math.atan2(middle[1] - pole[1], middle[0] - pole[0])
        turn = complex(math.cos(-math.pi / 2 - angle), math.sin(-math.pi / 2 - angle))
        for face in faces:
            face.scale *= turn
            face.shift *= turn
            face.outline = np.stack(face.place(*face.plane(np.asarray(face.vertices))), axis=1)
        points = np.concatenate([face.outline for face in faces])
        self.x_min, self.y_min = points.min(axis=0)
        self.x_max, self.y_max = points.max(axis=0)
        self.aspect = float((self.x_max - self.x_min) / (self.y_max - self.y_min))
        self.joined = joined_faces([face.outline for face in faces])

    def _sheet_point(self, point: np.ndarray) -> Tuple[float, float]:
        for face in self.faces:
            if face.contains(point[None, :])[0]:
                x, y = face.place(*face.plane(point[None, :]))
                return float(x[0]), float(y[0])
        raise ValueError("a point lies on no face")

    @staticmethod
    def _points(lon_deg, lat_deg) -> np.ndarray:
        lon = np.radians(np.asarray(lon_deg, dtype=np.float64)).ravel()
        lat = np.radians(np.asarray(lat_deg, dtype=np.float64)).ravel()
        return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=1)

    def face_of(self, points: np.ndarray) -> np.ndarray:
        """The face each unit vector is drawn on, by :data:`FACE_TIE`: the
        lowest-numbered face that holds it (-1 for none, which the edge
        tolerance never leaves)."""
        index = np.full(points.shape[0], -1, dtype=np.int64)
        for number, face in enumerate(self.faces):
            hit = (index < 0) & face.contains(points)
            index[hit] = number
        return index

    def face_index(self, lon_deg, lat_deg) -> np.ndarray:
        """The face each point is drawn on, as :meth:`forward` chooses it."""
        return self.face_of(self._points(lon_deg, lat_deg))

    def forward(self, lon_deg: np.ndarray, lat_deg: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Sheet fractions of longitudes and latitudes in degrees."""
        points = self._points(lon_deg, lat_deg)
        x = np.full(points.shape[0], np.nan)
        y = np.full(points.shape[0], np.nan)
        faces = self.face_of(points)
        for number, face in enumerate(self.faces):
            hit = faces == number
            if hit.any():
                fx, fy = face.place(*face.plane(points[hit]))
                x[hit], y[hit] = fx, fy
        return self.to_fraction(x, y)

    def to_fraction(self, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        return ((x - self.x_min) / (self.x_max - self.x_min),
                (self.y_max - y) / (self.y_max - self.y_min))

    def inverse(self, fx: np.ndarray, fy: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Degrees at sheet fractions, and whether each point is on the world."""
        fx = np.asarray(fx, dtype=np.float64)
        shape = fx.shape
        fx = fx.ravel()
        fy = np.broadcast_to(np.asarray(fy, dtype=np.float64), shape).ravel()
        x = self.x_min + fx * (self.x_max - self.x_min)
        y = self.y_max - fy * (self.y_max - self.y_min)
        lon = np.zeros_like(x)
        lat = np.zeros_like(x)
        valid = np.zeros(x.shape, dtype=bool)
        for face in self.faces:
            inside = ~valid & _in_polygon(x, y, face.outline)
            if not inside.any():
                continue
            u, v = face.unplace(x[inside], y[inside])
            points = (face.centre[None, :] + u[:, None] * face.e1[None, :] + v[:, None] * face.e2[None, :])
            points /= np.linalg.norm(points, axis=1, keepdims=True)
            lon[inside] = np.degrees(np.arctan2(points[:, 1], points[:, 0]))
            lat[inside] = np.degrees(np.arcsin(np.clip(points[:, 2], -1.0, 1.0)))
            valid |= inside
        return lon.reshape(shape), lat.reshape(shape), valid.reshape(shape)


def joined_faces(outlines: Sequence[np.ndarray], tolerance: float = 1e-9) -> np.ndarray:
    """Which faces meet along an edge on the sheet, as a square boolean
    matrix (a face meets itself): two faces whose outlines share two
    corners. A line that steps between faces that do not meet there has
    crossed a cut, and the sheet parts it (world/presentation.py
    ``crosses_cut``)."""
    count = len(outlines)
    joined = np.eye(count, dtype=bool)
    for i in range(count):
        for j in range(i + 1, count):
            a = np.asarray(outlines[i], dtype=np.float64)
            b = np.asarray(outlines[j], dtype=np.float64)
            gaps = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
            if int((gaps.min(axis=1) < tolerance).sum()) >= 2:
                joined[i, j] = joined[j, i] = True
    return joined


def _in_polygon(x: np.ndarray, y: np.ndarray, outline: np.ndarray) -> np.ndarray:
    """Points inside (or on the edge of) a convex polygon, either winding."""
    count = len(outline)
    sides = []
    for index in range(count):
        ax, ay = outline[index]
        bx, by = outline[(index + 1) % count]
        sides.append((bx - ax) * (y - ay) - (by - ay) * (x - ax))
    sides = np.asarray(sides)
    tolerance = 1e-12
    return np.all(sides >= -tolerance, axis=0) | np.all(sides <= tolerance, axis=0)


def _octahedron_faces() -> List[List[np.ndarray]]:
    vertices = [cartesian(lon, lat) for lon, lat in OCTAHEDRON]
    return [[vertices[i] for i in face] for face in OCTAHEDRON_FACES]


@functools.lru_cache(maxsize=None)
def cahill() -> Butterfly:
    faces = [Face(corners, sum(corners)) for corners in _octahedron_faces()]
    return Butterfly(faces, BUTTERFLY_PARENTS)


@functools.lru_cache(maxsize=None)
def waterman() -> Butterfly:
    faces: List[Face] = []
    corners_of: List[List[List[np.ndarray]]] = []
    for corners in _octahedron_faces():
        count = len(corners)
        hexagon = []
        previous = corners[-1]
        for current in corners:
            hexagon.append(_unit(previous * WATERMAN_NEAR + current * WATERMAN_FAR))
            hexagon.append(_unit(current * WATERMAN_NEAR + previous * WATERMAN_FAR))
            previous = current
        faces.append(Face(hexagon, sum(hexagon)))
        corners_of.append([[corners[i], hexagon[(2 * i + 2) % (2 * count)], hexagon[(2 * i + 1) % (2 * count)]]
                           for i in range(count)])
    parents = list(BUTTERFLY_PARENTS)
    for octant, triangles in enumerate(corners_of):
        for triangle in triangles:
            # Each small corner is projected from its own corner of the globe.
            faces.append(Face(triangle, triangle[0]))
            parents.append(octant)
    return Butterfly(faces, parents)


BUTTERFLIES: Dict[str, "functools._lru_cache_wrapper"] = {"cahill": cahill, "waterman": waterman}


def butterfly(projection: str) -> Butterfly:
    return BUTTERFLIES[projection]()
