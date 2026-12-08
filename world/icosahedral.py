"""The polyhedral world map: the globe on the twenty faces of an icosahedron.

The classic hex-grid world map of Traveller and the other role-playing games
(and, rotated to keep the land whole, Buckminster Fuller's Dymaxion map):
the sphere is cut into the twenty spherical triangles of a regular
icosahedron, each triangle is flattened onto a flat equilateral triangle,
and the triangles are laid out as one strip -- five round the North Pole on
top, ten round the equator in the middle, five round the South Pole below.
Neighbouring faces meet edge to edge, so the sheet can be cut out along its
outline and folded back into an icosahedron.

Each face is flattened with Snyder's equal-area polyhedral projection (John
P. Snyder, "An equal-area map projection for polyhedral globes",
Cartographica 29(1), 1992). A face is split into six right triangles by its
centre, its corners and the middles of its edges. A ray leaving the centre
at azimuth ``a`` (measured from the middle of the nearest edge) goes to the
ray at ``a'`` on the flat face that cuts off the same area, and a point on
the ray at angular distance ``z`` goes to the radius that keeps the area
inside it. The result is exactly equal-area: every patch of the world keeps
its area on the sheet, the edges of a face are straight, and a point on an
edge lands at the same place on both faces that share it. Angles are bent
by up to about 17 degrees near the corners, Snyder's figure for the
icosahedron.

Net coordinates use a face edge as the unit length, x to the east and y to
the north (y up); sheet fractions are (0, 0) top left, (1, 1) bottom right,
with transparent sky between the triangles. The browser carries a copy of
the pole-up form in web/map-projection.js; tests hold the two together.
"""
from __future__ import annotations

import functools
import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .polyhedral import FACE_TIE

SQRT3 = math.sqrt(3.0)
#: A face edge is one unit; a row of triangles is this tall.
ROW = SQRT3 / 2.0
#: The net spans x from -0.5 to 5 and y from 0 to three rows.
NET_LEFT, NET_RIGHT = -0.5, 5.0
NET_TOP = 3.0 * ROW
ASPECT = (NET_RIGHT - NET_LEFT) / NET_TOP
#: Latitude of the two rings of five corners, and where the upper ring starts:
#: the middle band then runs from 180°W at its left corner to 180°E at its
#: right, so the prime meridian is near the middle of the sheet.
RING_LAT = math.degrees(math.atan(0.5))
UPPER_LON0 = -144.0
LOWER_LON0 = -180.0

#: Hexes per face edge on offer (the Traveller convention: a hex is a fixed
#: share of the world's circumference, ten or twenty to a triangle's side).
HEX_COUNTS = (5, 8, 10, 15, 20, 30)
DEFAULT_HEXES = 10
ORIENTATIONS = ("pole", "fewest-cuts")


def _unit(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float64)
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)


def cartesian(lon_deg, lat_deg) -> np.ndarray:
    """Unit vectors (N, 3) of longitudes and latitudes in degrees."""
    lon = np.radians(np.asarray(lon_deg, dtype=np.float64)).ravel()
    lat = np.radians(np.asarray(lat_deg, dtype=np.float64)).ravel()
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=1)


def degrees(points: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    points = np.asarray(points, dtype=np.float64)
    lon = np.degrees(np.arctan2(points[:, 1], points[:, 0]))
    lat = np.degrees(np.arcsin(np.clip(points[:, 2], -1.0, 1.0)))
    return lon, lat


# ---------------------------------------------------------------------------
# The icosahedron and its net
# ---------------------------------------------------------------------------

def _vertices() -> Dict[str, np.ndarray]:
    """The twelve corners: N, S, the upper ring U0..U4 and the lower L0..L4."""
    out = {"N": np.array([0.0, 0.0, 1.0]), "S": np.array([0.0, 0.0, -1.0])}
    for k in range(5):
        out[f"U{k}"] = cartesian(UPPER_LON0 + 72.0 * k, RING_LAT)[0]
        out[f"L{k}"] = cartesian(LOWER_LON0 + 72.0 * k, -RING_LAT)[0]
    return out


def _net_faces() -> List[Tuple[Tuple[str, str, str], Tuple[Tuple[float, float], ...]]]:
    """The twenty faces as (corner names, their places on the net), top row
    first, then the middle band left to right, then the bottom row.

    Upper ring corner U_k sits at (k, 2 rows), lower ring L_k at
    (k - 1/2, 1 row), the North Pole's five copies on top and the South
    Pole's five at the bottom, as in the tester's sheet.
    """
    def upper(k):
        return (float(k), 2.0 * ROW)

    def lower(k):
        return (k - 0.5, ROW)

    faces = []
    for k in range(5):
        faces.append(((f"U{k}", f"U{(k + 1) % 5}", "N"), (upper(k), upper(k + 1), (k + 0.5, 3.0 * ROW))))
    for k in range(5):
        faces.append(((f"L{k}", f"L{(k + 1) % 5}", f"U{k}"), (lower(k), lower(k + 1), upper(k))))
        faces.append(((f"U{k}", f"U{(k + 1) % 5}", f"L{(k + 1) % 5}"), (upper(k), upper(k + 1), lower(k + 1))))
    for k in range(5):
        faces.append(((f"L{k}", f"L{(k + 1) % 5}", "S"), (lower(k), lower(k + 1), (float(k), 0.0))))
    # Reading order: the top row, then the band, then the bottom row.
    return faces


@functools.lru_cache(maxsize=None)
def _geometry():
    """Snyder's constants for the icosahedron, from its own corners."""
    corners = _vertices()
    a, b, c = (corners[name] for name in ("U0", "U1", "N"))
    centre = _unit(a + b + c)
    middle = _unit(a + b)
    g = math.acos(float(np.clip(centre @ a, -1, 1)))       # centre to corner, 37.377°
    h = math.acos(float(np.clip(centre @ middle, -1, 1)))  # centre to edge, 20.905°
    # Each of a face's six right triangles holds a sixtieth of the sphere;
    # the flat face's inradius r makes the flat triangle hold the same.
    sub_area = 4.0 * math.pi / 120.0
    r = math.sqrt(2.0 * sub_area / math.tan(math.pi / 3.0))
    return g, h, r, sub_area


class Face:
    """One face: its corners on the globe, its frame and its place on the net."""

    def __init__(self, index: int, names: Sequence[str], corners: Sequence[np.ndarray],
                 net: Sequence[Tuple[float, float]]):
        corners = [np.asarray(v, dtype=np.float64) for v in corners]
        net = [complex(*p) for p in net]
        self.index = index
        self.centre = _unit(sum(corners))
        # Corners anticlockwise seen from outside the globe; the net's
        # triangles are laid anticlockwise too, so no face is mirrored.
        if np.cross(corners[1] - corners[0], corners[2] - corners[0]) @ self.centre < 0:
            corners = [corners[0], corners[2], corners[1]]
            net = [net[0], net[2], net[1]]
            names = [names[0], names[2], names[1]]
        self.names = tuple(names)
        self.corners = np.asarray(corners)
        self.net = np.array([[p.real, p.imag] for p in net])
        # Azimuth is measured from the middle of the first edge, so the
        # first corner is at -60°, the second at +60°, the third at 180°.
        middle = _unit(corners[0] + corners[1])
        tangent = middle - (middle @ self.centre) * self.centre
        self.e1 = tangent / np.linalg.norm(tangent)
        self.e2 = np.cross(self.centre, self.e1)
        # Edge planes as inward normals, for clipping on the globe.
        normals = []
        for i in range(3):
            normal = np.cross(corners[i], corners[(i + 1) % 3])
            if normal @ self.centre < 0:
                normal = -normal
            normals.append(normal / np.linalg.norm(normal))
        self.normals = np.asarray(normals)
        # The similarity from the face's own flat frame to the net.
        _g, _h, r, _area = _geometry()
        local = [2.0 * r * complex(math.cos(t), math.sin(t))
                 for t in (-math.pi / 3.0, math.pi / 3.0, math.pi)]
        self.scale = (net[1] - net[0]) / (local[1] - local[0])
        self.shift = net[0] - self.scale * local[0]
        check = self.scale * local[2] + self.shift
        if abs(check - net[2]) > 1e-9:
            raise ValueError(f"face {index} does not fit its place on the net")

    # -- the flat face --------------------------------------------------

    def flat(self, points: np.ndarray) -> np.ndarray:
        """Snyder's equal-area flat coordinates (complex) of unit vectors.

        Points beyond the face are carried on by the same formulas, so a
        line clipped to the face lands exactly on its edge.
        """
        g, h, r, sub_area = _geometry()
        points = np.asarray(points, dtype=np.float64)
        cos_z = np.clip(points @ self.centre, -1.0, 1.0)
        azimuth = np.arctan2(points @ self.e2, points @ self.e1)
        sector = np.round(azimuth / (2.0 * math.pi / 3.0))
        offset = azimuth - sector * (2.0 * math.pi / 3.0)
        alpha = np.minimum(np.abs(offset), math.pi / 3.0)
        # The spherical right triangle (centre, edge middle, the ray's
        # point on the edge) has excess alpha + Q - 90°, cos Q = cos h sin alpha.
        area = alpha + np.arccos(np.clip(math.cos(h) * np.sin(alpha), -1.0, 1.0)) - math.pi / 2.0
        alpha_flat = np.arctan(SQRT3 * area / sub_area)
        edge_z = np.arctan(math.tan(h) / np.cos(alpha))
        edge_rho = r / np.cos(alpha_flat)
        rho = edge_rho * np.sqrt(np.maximum(1.0 - cos_z, 0.0) / (1.0 - np.cos(edge_z)))
        theta = sector * (2.0 * math.pi / 3.0) + np.sign(offset) * alpha_flat
        return rho * np.exp(1j * theta)

    def unflat(self, flat: np.ndarray) -> np.ndarray:
        """Unit vectors at flat coordinates (complex) of this face."""
        _g, h, r, sub_area = _geometry()
        flat = np.asarray(flat, dtype=np.complex128).ravel()
        rho = np.abs(flat)
        theta = np.angle(flat)
        sector = np.round(theta / (2.0 * math.pi / 3.0))
        offset = theta - sector * (2.0 * math.pi / 3.0)
        alpha_flat = np.minimum(np.abs(offset), math.pi / 3.0)
        target = sub_area * np.tan(alpha_flat) / SQRT3
        # Solve alpha + acos(cos h sin alpha) - 90° = target by Newton's
        # method; the area grows steadily with alpha, so it settles fast.
        alpha = alpha_flat.copy()
        cos_h = math.cos(h)
        for _ in range(12):
            sin_a = np.sin(alpha)
            value = alpha + np.arccos(np.clip(cos_h * sin_a, -1.0, 1.0)) - math.pi / 2.0 - target
            slope = 1.0 - cos_h * np.cos(alpha) / np.sqrt(np.maximum(1.0 - (cos_h * sin_a) ** 2, 1e-15))
            alpha = np.clip(alpha - value / np.where(np.abs(slope) < 1e-12, 1e-12, slope),
                            0.0, math.pi / 3.0)
        edge_z = np.arctan(math.tan(h) / np.cos(alpha))
        edge_rho = r / np.cos(alpha_flat)
        cos_z = 1.0 - (rho / edge_rho) ** 2 * (1.0 - np.cos(edge_z))
        z = np.arccos(np.clip(cos_z, -1.0, 1.0))
        azimuth = sector * (2.0 * math.pi / 3.0) + np.sign(offset) * alpha
        direction = (np.cos(azimuth)[:, None] * self.e1[None, :]
                     + np.sin(azimuth)[:, None] * self.e2[None, :])
        return np.cos(z)[:, None] * self.centre[None, :] + np.sin(z)[:, None] * direction

    # -- on the net -----------------------------------------------------

    def to_net(self, points: np.ndarray) -> np.ndarray:
        """Net coordinates (N, 2) of unit vectors, through this face."""
        z = self.scale * self.flat(points) + self.shift
        return np.stack([z.real, z.imag], axis=1)

    def from_net(self, xy: np.ndarray) -> np.ndarray:
        xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
        flat = ((xy[:, 0] + 1j * xy[:, 1]) - self.shift) / self.scale
        return self.unflat(flat)

    def contains(self, points: np.ndarray, tolerance: float = 1e-12) -> np.ndarray:
        return np.all(np.asarray(points) @ self.normals.T >= -tolerance, axis=1)


class Icosahedron:
    """The twenty faces on their net, turned on the globe by ``rotation``.

    ``rotation`` takes a point of the world to a point of the icosahedron's
    own frame; the identity puts a corner on each pole (the Traveller sheet).
    """

    def __init__(self, rotation: Optional[np.ndarray] = None, *, layout=None):
        self.rotation = np.eye(3) if rotation is None else np.asarray(rotation, dtype=np.float64)
        corners = _vertices()
        self.faces = [Face(i, names, [corners[n] for n in names], net)
                      for i, (names, net) in enumerate(_net_faces() if layout is None else layout)]
        xy = np.concatenate([face.net for face in self.faces])
        self.left, self.bottom = xy.min(axis=0)
        self.right, self.top = xy.max(axis=0)
        self.aspect = (self.right - self.left) / (self.top - self.bottom)
        self.centres = np.asarray([face.centre for face in self.faces])
        # Which net triangle of the regular triangular lattice holds each face:
        # lattice (i, j) with x = i + j/2, y = j * ROW; "up" triangles have a
        # flat bottom edge.
        self.cells: Dict[Tuple[int, int, bool], int] = {}
        for face in self.faces:
            mid = face.net.mean(axis=0)
            self.cells[self._cell(mid[0], mid[1])] = face.index

    @staticmethod
    def _lattice(x, y):
        j = np.asarray(y, dtype=np.float64) / ROW
        i = np.asarray(x, dtype=np.float64) - j / 2.0
        return i, j

    def _cell(self, x: float, y: float) -> Tuple[int, int, bool]:
        i, j = self._lattice(x, y)
        ci, cj = int(math.floor(i)), int(math.floor(j))
        return ci, cj, bool((i - ci) + (j - cj) < 1.0)

    # -- which face -----------------------------------------------------

    def turn(self, points: np.ndarray) -> np.ndarray:
        return np.asarray(points, dtype=np.float64) @ self.rotation.T

    def unturn(self, points: np.ndarray) -> np.ndarray:
        return np.asarray(points, dtype=np.float64) @ self.rotation

    def face_of(self, turned: np.ndarray) -> np.ndarray:
        """The face holding each point (already turned): the nearest centre.

        A regular polyhedron's faces are exactly the regions nearest each
        face's centre, so every point has a face and no point has none. A
        point on an edge or corner is near two or more centres at once;
        by the shared tie rule (world/polyhedral.py ``FACE_TIE``, and
        web/map-projection.js) every centre within ``FACE_TIE`` of the
        nearest counts, and the lowest-numbered of them draws the point.
        """
        closeness = np.asarray(turned) @ self.centres.T
        near = closeness >= closeness.max(axis=1, keepdims=True) - FACE_TIE
        return np.argmax(near, axis=1)

    # -- forward and inverse ---------------------------------------------

    def face_index(self, lon_deg, lat_deg) -> np.ndarray:
        """The face each longitude and latitude in degrees is drawn on."""
        return self.face_of(self.turn(cartesian(lon_deg, lat_deg)))

    @functools.cached_property
    def joined(self) -> np.ndarray:
        """Which faces meet along an edge on the sheet (square, boolean; a
        face meets itself): the nineteen joined edges of :meth:`edges`."""
        joined = np.eye(len(self.faces), dtype=bool)
        for row in self.edges():
            if row["joined"]:
                (a, _p, _q), (b, _r, _s) = row["sides"]
                joined[a, b] = joined[b, a] = True
        return joined

    def forward_net(self, lon_deg, lat_deg) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Net x, y and the face of each longitude and latitude in degrees."""
        points = self.turn(cartesian(lon_deg, lat_deg))
        faces = self.face_of(points)
        x = np.empty(len(points))
        y = np.empty(len(points))
        for index in np.unique(faces):
            hit = faces == index
            xy = self.faces[int(index)].to_net(points[hit])
            x[hit], y[hit] = xy[:, 0], xy[:, 1]
        return x, y, faces

    def inverse_net(self, x, y) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Degrees at net x, y, and whether each point is on a face."""
        x = np.asarray(x, dtype=np.float64).ravel()
        y = np.asarray(y, dtype=np.float64).ravel()
        i, j = self._lattice(x, y)
        ci = np.floor(i).astype(np.int64)
        cj = np.floor(j).astype(np.int64)
        up = (i - ci) + (j - cj) < 1.0
        faces = np.full(x.shape, -1, dtype=np.int64)
        for (fi, fj, fup), index in self.cells.items():
            faces[(ci == fi) & (cj == fj) & (up == fup)] = index
        # A point on the outline itself (a corner of the strip, or an edge
        # whose lattice cell is sky) belongs to the face it touches.
        loose = np.flatnonzero(faces < 0)
        if loose.size:
            for face in self.faces:
                a, b, c = face.net
                inside = np.ones(loose.size, dtype=bool)
                for p, q in ((a, b), (b, c), (c, a)):
                    side = ((q[0] - p[0]) * (y[loose] - p[1]) - (q[1] - p[1]) * (x[loose] - p[0]))
                    inside &= side >= -1e-9
                faces[loose[inside & (faces[loose] < 0)]] = face.index
        lon = np.zeros_like(x)
        lat = np.zeros_like(x)
        for index in np.unique(faces[faces >= 0]):
            hit = faces == index
            points = self.unturn(self.faces[int(index)].from_net(np.stack([x[hit], y[hit]], axis=1)))
            lon[hit], lat[hit] = degrees(points)
        return lon, lat, faces >= 0

    def forward(self, lon_deg, lat_deg) -> Tuple[np.ndarray, np.ndarray]:
        """Sheet fractions of longitudes and latitudes in degrees."""
        x, y, _faces = self.forward_net(lon_deg, lat_deg)
        return self.to_fraction(x, y)

    def inverse(self, fx, fy) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Degrees at sheet fractions, and whether each point is on the world."""
        fx = np.asarray(fx, dtype=np.float64)
        shape = fx.shape
        fy = np.broadcast_to(np.asarray(fy, dtype=np.float64), shape)
        x = self.left + fx.ravel() * (self.right - self.left)
        y = self.top - fy.ravel() * (self.top - self.bottom)
        lon, lat, valid = self.inverse_net(x, y)
        return lon.reshape(shape), lat.reshape(shape), valid.reshape(shape)

    # -- edges ----------------------------------------------------------

    def edges(self) -> List[Dict[str, object]]:
        """The thirty edges: their corners and, per face, their place on the net.

        ``joined`` is True when the two faces meet along the edge on the
        sheet; the other eleven are cut, and meet only when folded.
        """
        found: Dict[Tuple[str, str], Dict[str, object]] = {}
        for face in self.faces:
            for k in range(3):
                a, b = face.names[k], face.names[(k + 1) % 3]
                key = tuple(sorted((a, b)))
                row = found.setdefault(key, {"corners": key, "sides": []})
                row["sides"].append((face.index, face.net[k], face.net[(k + 1) % 3]))
        for row in found.values():
            (_fa, a0, a1), (_fb, b0, b1) = row["sides"]
            row["joined"] = bool(min(np.abs(a0 - b0).max() + np.abs(a1 - b1).max(),
                                     np.abs(a0 - b1).max() + np.abs(a1 - b0).max()) < 1e-9)
        return list(found.values())

    def cut_edges_on_globe(self) -> List[Tuple[np.ndarray, np.ndarray]]:
        """Each cut edge's two corners as world unit vectors."""
        corners = _vertices()
        out = []
        for row in self.edges():
            if not row["joined"]:
                a, b = row["corners"]
                out.append((self.unturn(corners[a][None, :])[0], self.unturn(corners[b][None, :])[0]))
        return out

    def to_fraction(self, x, y):
        return (x - self.left) / (self.right - self.left), (self.top - y) / (self.top - self.bottom)

    def outlines(self) -> List[np.ndarray]:
        """The twenty triangles on the sheet, in sheet fractions."""
        out = []
        for face in self.faces:
            fx, fy = self.to_fraction(face.net[:, 0], face.net[:, 1])
            out.append(np.stack([fx, fy], axis=1))
        return out


def to_fraction(x, y) -> Tuple[np.ndarray, np.ndarray]:
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    return (x - NET_LEFT) / (NET_RIGHT - NET_LEFT), (NET_TOP - y) / NET_TOP


def from_fraction(fx, fy) -> Tuple[np.ndarray, np.ndarray]:
    fx = np.asarray(fx, dtype=np.float64)
    fy = np.asarray(fy, dtype=np.float64)
    return NET_LEFT + fx * (NET_RIGHT - NET_LEFT), NET_TOP - fy * NET_TOP


@functools.lru_cache(maxsize=1)
def pole_up() -> Icosahedron:
    """The Traveller sheet: a corner on each pole, the prime meridian mid-sheet."""
    return Icosahedron()


# ---------------------------------------------------------------------------
# Choosing the turn: as little land on the cut edges as possible
# ---------------------------------------------------------------------------

def _rotation(pole: np.ndarray, spin: float) -> np.ndarray:
    """The rotation taking ``pole`` (a world unit vector) to the north pole,
    then turning ``spin`` radians round it."""
    pole = pole / np.linalg.norm(pole)
    z = np.array([0.0, 0.0, 1.0])
    axis = np.cross(pole, z)
    s = float(np.linalg.norm(axis))
    c = float(pole @ z)
    if s < 1e-12:
        tilt = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        k = axis / s
        cross = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        tilt = np.eye(3) + s * cross + (1 - c) * cross @ cross
    cs, sn = math.cos(spin), math.sin(spin)
    spin_matrix = np.array([[cs, -sn, 0.0], [sn, cs, 0.0], [0.0, 0.0, 1.0]])
    return spin_matrix @ tilt


def _land_lookup(land: np.ndarray):
    land = np.asarray(land, dtype=bool)
    rows, cols = land.shape

    def lookup(points: np.ndarray) -> np.ndarray:
        lon, lat = degrees(points)
        col = np.clip(((lon + 180.0) / 360.0 * cols).astype(np.int64), 0, cols - 1)
        row = np.clip(((90.0 - lat) / 180.0 * rows).astype(np.int64), 0, rows - 1)
        return land[row, col]
    return lookup


def arc_samples(a, b, samples):
    """Equally spaced midpoints along a great-circle edge."""
    t = (np.arange(samples) + 0.5) / samples
    angle = math.acos(float(np.clip(a @ b, -1.0, 1.0)))
    return (np.sin((1.0 - t) * angle)[:, None] * a
            + np.sin(t * angle)[:, None] * b) / math.sin(angle)


def land_on_cuts(ico: Icosahedron, land: np.ndarray, samples: int = 48) -> float:
    """The share of the cut edges' length that runs over land."""
    lookup = _land_lookup(land)
    hits = []
    for a, b in ico.cut_edges_on_globe():
        hits.append(lookup(arc_samples(a, b, samples)))
    return float(np.mean(np.concatenate(hits)))


def fewest_cuts_rotation(land: np.ndarray, *, poles: int = 400, spins: int = 12,
                         samples: int = 32, solid=None) -> np.ndarray:
    """Fuller's choice: the turn of the icosahedron whose cut edges cross the
    least land. Searched over evenly spread directions for the top corner and
    a twelfth of a fifth of a turn round it (the solid repeats every 72°),
    then refined round the best; deterministic for a given land mask."""
    land = np.asarray(land, dtype=bool)
    if land.ndim != 2 or not land.any() or land.all():
        return np.eye(3) if solid is None else solid.rotation
    # Score every candidate at once: corners of every cut edge under every
    # rotation, sampled along the arcs.
    lookup = _land_lookup(land)
    base = Icosahedron() if solid is None else solid
    corners = _vertices()
    cut = [(corners[a], corners[b]) for a, b in
           (row["corners"] for row in base.edges() if not row["joined"])]
    arcs = []
    for a, b in cut:
        arcs.append(arc_samples(a, b, samples))
    arcs = np.concatenate(arcs)            # points in the icosahedron's frame

    def score(rotation: np.ndarray) -> float:
        return float(np.mean(lookup(arcs @ rotation)))   # back to the world

    golden = math.pi * (3.0 - math.sqrt(5.0))
    k = np.arange(poles)
    z = 1.0 - (k + 0.5) / poles             # the upper half is enough: the
    z = z[z > -1e-9]                         # solid is symmetric through its centre
    radius = np.sqrt(np.maximum(0.0, 1.0 - z * z))
    lon = golden * np.arange(len(z))
    directions = np.stack([radius * np.cos(lon), radius * np.sin(lon), z], axis=1)
    best = (score(base.rotation), base.rotation)
    step = (2.0 * math.pi / 5.0) / spins
    for pole in directions:
        for s in range(spins):
            rotation = _rotation(pole, s * step)
            if solid is not None:
                rotation = rotation @ base.rotation
            value = score(rotation)
            if value < best[0] - 1e-12:
                best = (value, rotation)
    # Refine: small turns round the three axes, halving the step.
    value, rotation = best
    delta = math.radians(4.0)
    while delta > math.radians(0.25):
        improved = False
        for axis in range(3):
            for sign in (-1.0, 1.0):
                turn = _axis_turn(axis, sign * delta) @ rotation
                candidate = score(turn)
                if candidate < value - 1e-12:
                    value, rotation, improved = candidate, turn, True
        if not improved:
            delta /= 2.0
    return rotation


#: A turned icosahedron as a projection id: the prefix, then the turn's unit
#: quaternion (w, x, y, z) in millionths, each signed p or m. The id carries
#: the turn itself, so every request, cache key and file name that names a
#: projection names the turn too, and the browser (web/map-projection.js)
#: rebuilds the very same rotation from the same digits.
TURN_PREFIX = "icosahedron-turn-"
_TURN_ID = re.compile(r"icosahedron-turn-([pm]\d{7})-([pm]\d{7})-([pm]\d{7})-([pm]\d{7})")


def is_turn_id(value: object) -> bool:
    return isinstance(value, str) and _TURN_ID.fullmatch(value) is not None


def _quaternion(rotation: np.ndarray) -> np.ndarray:
    """The unit quaternion (w, x, y, z) of a rotation matrix, w >= 0."""
    m = np.asarray(rotation, dtype=np.float64)
    trace = float(m[0, 0] + m[1, 1] + m[2, 2])
    if trace > 0:
        s = 2.0 * math.sqrt(trace + 1.0)
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        q = [(m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif m[1, 1] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s]
    else:
        s = 2.0 * math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s]
    q = np.asarray(q, dtype=np.float64)
    q /= np.linalg.norm(q)
    return -q if q[0] < 0 else q


def turn_id(rotation: np.ndarray) -> str:
    """The projection id of the icosahedron turned by ``rotation``."""
    digits = np.round(_quaternion(rotation) * 1e6).astype(np.int64)
    return TURN_PREFIX + "-".join(f"{'m' if d < 0 else 'p'}{abs(int(d)):07d}" for d in digits)


def rotation_of(turn: str) -> np.ndarray:
    """The rotation a turn id names (the quaternion's digits, made unit
    again); raises ValueError for anything else."""
    match = _TURN_ID.fullmatch(str(turn or ""))
    if match is None:
        raise ValueError("not a turned icosahedron")
    q = np.array([(-1.0 if part[0] == "m" else 1.0) * int(part[1:]) / 1e6
                  for part in match.groups()])
    norm = float(np.linalg.norm(q))
    if norm < 1e-6:
        raise ValueError("not a turned icosahedron")
    w, x, y, z = q / norm
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


@functools.lru_cache(maxsize=8)
def turned(turn: str) -> Icosahedron:
    """The icosahedron a turn id names."""
    return Icosahedron(rotation_of(turn))


def _axis_turn(axis: int, angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    if axis == 0:
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == 1:
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


# ---------------------------------------------------------------------------
# Hexes, fold tabs and the clip of lines and shapes to a face
# ---------------------------------------------------------------------------

def hex_corners(per_edge: int) -> Tuple[float, np.ndarray]:
    """A pointy-topped hex's corner offsets for ``per_edge`` hexes to an edge.

    Hex centres sit on the triangular lattice of step 1/per_edge that has a
    centre on every corner of the net, so the hexes line up with every face
    and match across every edge when the sheet is folded (the twelve
    corners become pentagons, as on any hex-mapped icosahedron).
    """
    step = 1.0 / int(per_edge)
    radius = step / SQRT3
    angles = np.radians(np.arange(6) * 60.0 + 30.0)
    return step, np.stack([radius * np.cos(angles), radius * np.sin(angles)], axis=1)


def hex_centres(face: Face, per_edge: int, *, inside_only: bool = False
                ) -> List[Tuple[int, int, float, float]]:
    """(row, column, x, y) of the hex centres on a face, rows from its flat
    edge. ``inside_only`` leaves out the hexes split by the face's edges."""
    n = int(per_edge)
    a, b, c = face.net
    # The face's flat edge, and the corner opposite it.
    order = np.argsort([a[1], b[1], c[1]])
    ys = face.net[order, 1]
    if abs(ys[0] - ys[1]) < 1e-9:
        base = sorted([face.net[order[0]], face.net[order[1]]], key=lambda p: p[0])
        apex = face.net[order[2]]
    else:
        base = sorted([face.net[order[1]], face.net[order[2]]], key=lambda p: p[0])
        apex = face.net[order[0]]
    left, right = base
    out = []
    lo, hi = (1, n - 1) if inside_only else (0, n)
    for row in range(lo, hi + 1):
        start = left + (apex - left) * row / n
        stop = right + (apex - right) * row / n
        count = n - row
        for col in range(0, count + 1):
            if inside_only and (col == 0 or col == count):
                continue
            point = start + (stop - start) * (col / count if count else 0.0)
            out.append((row, col, float(point[0]), float(point[1])))
    return out


def clip_segments_to_triangle(segments: np.ndarray, triangle: np.ndarray) -> np.ndarray:
    """Segments (N, 2, 2) clipped to a triangle (Cyrus-Beck); empty ones dropped."""
    segments = np.asarray(segments, dtype=np.float64)
    start, end = segments[:, 0], segments[:, 1]
    direction = end - start
    t0 = np.zeros(len(segments))
    t1 = np.ones(len(segments))
    centre = triangle.mean(axis=0)
    keep = np.ones(len(segments), dtype=bool)
    for k in range(3):
        p, q = triangle[k], triangle[(k + 1) % 3]
        normal = np.array([-(q - p)[1], (q - p)[0]])
        if normal @ (centre - p) < 0:
            normal = -normal
        num = (start - p) @ normal
        den = direction @ normal
        parallel = np.abs(den) < 1e-15
        keep &= ~(parallel & (num < -1e-12))
        with np.errstate(divide="ignore", invalid="ignore"):
            t = -num / den
        entering = ~parallel & (den > 0)
        leaving = ~parallel & (den < 0)
        t0 = np.where(entering, np.maximum(t0, t), t0)
        t1 = np.where(leaving, np.minimum(t1, t), t1)
    keep &= t1 - t0 > 1e-9
    out = np.stack([start + direction * t0[:, None], start + direction * t1[:, None]], axis=1)
    return out[keep]


def hex_segments(ico: Icosahedron, per_edge: int) -> np.ndarray:
    """Every hex edge on the sheet, clipped to the faces, in net units (N, 2, 2)."""
    step, corners = hex_corners(per_edge)
    pieces = []
    for face in ico.faces:
        centres = np.array([(x, y) for _r, _c, x, y in hex_centres(face, per_edge)])
        # Each hex draws its six sides; the shared ones are removed below.
        starts = centres[:, None, :] + corners[None, :, :]
        ends = centres[:, None, :] + np.roll(corners, -1, axis=0)[None, :, :]
        segments = np.stack([starts.reshape(-1, 2), ends.reshape(-1, 2)], axis=1)
        clipped = clip_segments_to_triangle(segments, face.net)
        pieces.append(clipped)
    segments = np.concatenate(pieces) if pieces else np.zeros((0, 2, 2))
    # A side shared by two hexes (or split by a joined edge) is drawn once:
    # key each side by its two ends, in either order.
    ends = np.round(segments / step * 1e5).astype(np.int64)
    swap = (ends[:, 0, 0] > ends[:, 1, 0]) | ((ends[:, 0, 0] == ends[:, 1, 0]) & (ends[:, 0, 1] > ends[:, 1, 1]))
    ends[swap] = ends[swap][:, ::-1]
    _unique, first = np.unique(ends.reshape(-1, 4), axis=0, return_index=True)
    return segments[np.sort(first)]


def fold_tabs(ico: Icosahedron, depth: float = 0.12, inset: float = 0.22) -> List[np.ndarray]:
    """Glue tabs for a cut-and-fold globe: one trapezoid on one side of each
    cut edge, pointing away from its face (net units)."""
    tabs = []
    for row in ico.edges():
        if row["joined"]:
            continue
        index, p, q = row["sides"][0]
        face = ico.faces[index]
        centre = face.net.mean(axis=0)
        along = q - p
        normal = np.array([along[1], -along[0]])
        if normal @ (p - centre) < 0:
            normal = -normal
        normal = normal / np.linalg.norm(normal) * depth
        tabs.append(np.array([p, q, q - along * inset + normal, p + along * inset + normal]))
    return tabs


def _clip_plane_ring(points: np.ndarray, normal: np.ndarray) -> Optional[np.ndarray]:
    """One Sutherland-Hodgman pass of a closed ring of unit vectors against
    the half-space normal . p >= 0 (a great circle); crossings sit exactly on it."""
    offset = points @ normal
    inside = offset >= 0
    if inside.all():
        return points
    if not inside.any():
        return None
    previous = np.roll(points, 1, axis=0)
    previous_offset = np.roll(offset, 1)
    crossing = inside != np.roll(inside, 1)
    denominator = np.where(crossing, previous_offset - offset, 1.0)
    t = np.where(crossing, previous_offset / denominator, 0.0)
    crossings = previous + (points - previous) * t[:, None]
    crossings = crossings / np.maximum(np.linalg.norm(crossings, axis=1, keepdims=True), 1e-15)
    stacked = np.stack([crossings, points], axis=1)
    keep = np.stack([crossing, inside], axis=1)
    out = stacked[keep]
    return out if len(out) >= 3 else None


def _clip_plane_line(points: np.ndarray, normal: np.ndarray) -> List[np.ndarray]:
    offset = points @ normal
    inside = offset >= 0
    if inside.all():
        return [points]
    if not inside.any():
        return []

    def cross(a: int, b: int) -> np.ndarray:
        t = offset[a] / (offset[a] - offset[b])
        point = points[a] + (points[b] - points[a]) * t
        return point / np.linalg.norm(point)

    pieces = []
    count = len(points)
    index = 0
    while index < count:
        if not inside[index]:
            index += 1
            continue
        start = index
        while index < count and inside[index]:
            index += 1
        run = [points[start:index]]
        if start > 0:
            run.insert(0, cross(start - 1, start)[None, :])
        if index < count:
            run.append(cross(index - 1, index)[None, :])
        piece = np.vstack(run)
        if len(piece) >= 2:
            pieces.append(piece)
    return pieces


def clip_ring_to_faces(solid, turned: np.ndarray) -> List[Tuple[int, np.ndarray]]:
    """A closed ring of turned unit vectors as (face, ring) pieces, each the
    part of the ring on one face, its cuts lying exactly on the face's edges."""
    faces = solid.face_of(turned)
    if faces[0] >= 0 and (faces == faces[0]).all():
        return [(int(faces[0]), turned)]
    out = []
    for index, face in enumerate(solid.faces):
        ring = turned
        for normal in face.normals:
            ring = _clip_plane_ring(ring, normal)
            if ring is None:
                break
        if ring is not None:
            out.append((index, ring))
    return out


def clip_line_to_faces(solid, turned: np.ndarray) -> List[Tuple[int, np.ndarray]]:
    faces = solid.face_of(turned)
    if faces[0] >= 0 and (faces == faces[0]).all():
        return [(int(faces[0]), turned)]
    out = []
    for index, face in enumerate(solid.faces):
        # A segment can cross a corner face even when neither sample belongs
        # to it. Reject only faces whose plane excludes the whole line.
        if np.any(np.all(turned @ face.normals.T < 0.0, axis=0)):
            continue
        pieces = [turned]
        for normal in face.normals:
            pieces = [part for piece in pieces for part in _clip_plane_line(piece, normal)]
        out.extend((index, piece) for piece in pieces if len(piece) >= 2)
    return out


# ---------------------------------------------------------------------------
# Latitude bands, named for the world's own tilt
# ---------------------------------------------------------------------------

def latitude_bands(tilt_deg: float) -> List[Tuple[str, float, float]]:
    """(name, south, north) of each band from the North Pole to the South:
    the tropics at the world's tilt, the polar circles at 90° minus it."""
    tilt = float(np.clip(tilt_deg, 1.0, 44.0))
    polar = 90.0 - tilt
    temperate_low = max(tilt + 1.0, min(35.0, (tilt + polar) / 2.0 - 5.0))
    temperate_high = min(polar - 1.0, max(55.0, (tilt + polar) / 2.0 + 5.0))
    edges = [("Arctic", polar, 90.0), ("Subarctic", temperate_high, polar),
             ("Temperate", temperate_low, temperate_high),
             ("Subtropical", tilt, temperate_low), ("Tropical", 0.0, tilt)]
    north = [(name, south, top) for name, south, top in edges]
    south = [("Tropical", -tilt, 0.0), ("Subtropical", -temperate_low, -tilt),
             ("Temperate", -temperate_high, -temperate_low),
             ("Subantarctic", -polar, -temperate_high), ("Antarctic", -90.0, -polar)]
    return north + south


def net_bounds_at(y: float) -> Tuple[float, float]:
    """The left and right edge of the net (in net x) at height y."""
    if y >= 2.0 * ROW:
        t = (y - 2.0 * ROW) / ROW
        return 0.0 + 0.5 * t, 5.0 - 0.5 * t
    if y >= ROW:
        t = (y - ROW) / ROW
        return -0.5 + 0.5 * t, 4.5 + 0.5 * t
    t = y / ROW
    return 0.0 - 0.5 * t, 4.0 + 0.5 * t
