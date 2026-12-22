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

The maps draw the same coast, finer
-----------------------------------

The World map's tiles and the cartographic styles do not trace the cells as
they are: a staircase of cells, smoothed with a blur, still reads as one at
four times the whole world's zoom. They draw where a *sign field* crosses
zero (``sign_field``): +1 on land and -1 at sea, smoothed across about a
cell, with every cell centre holding at least ``SIGN_MARGIN`` of its own
sign. On top of that sits a seeded fractal edge (``fractal_warp``): the
field is read a little away from each point, by a few octaves of value noise
laid on the world's own cells, by nothing at a cell's centre and by under
half a cell at its edge. So a coast wanders as a drawn coast does, and still
never crosses a saved cell's centre: every land cell's centre is drawn as land and
every sea cell's as sea, whatever the zoom. The finer octaves fade in only
once they are a few pixels long on screen, so a coast gains detail as the
map is zoomed instead of shimmering at the whole world's fit.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

#: Rings with fewer points than this cannot enclose an area worth exporting.
MIN_RING_POINTS = 4
#: The drawn coast's sign field (``sign_field``): how far a cell's sign is
#: smoothed into its neighbours, in cells, and the least a cell centre keeps
#: of its own side, so no lone cell or one-cell strait is smoothed away.
SIGN_SMOOTHING_CELLS = 0.7
SIGN_MARGIN = 0.3
#: The fractal edge (``fractal_warp``): its octaves, as lattice points a
#: cell, each one's share against the one before, and how far, in cells,
#: it may move a point the coast is read at. The move is nothing at a cell's
#: centre and at most FRACTAL_REACH_CELLS at its edge, so no cell centre
#: changes side and a coast moves less than half a cell.
FRACTAL_OCTAVES = (0.5, 1.0, 2.0, 4.0, 8.0)
FRACTAL_PERSISTENCE = 0.72
FRACTAL_REACH_CELLS = 0.45
#: Value noise rarely reaches its bounds; this much gain lets the edge use
#: its reach, clipped at it.
FRACTAL_GAIN = 2.2
#: Pixels an octave's lattice step must span on screen before it shows,
#: and over how many more pixels it fades in: finer than this it is noise.
FRACTAL_MIN_PX = 3.0
FRACTAL_FADE_PX = 3.0
#: The edge's salt. One for every map, so a tile and a style's window of
#: the same world draw the same coast.
FRACTAL_SALT = 0x5EA


def _smooth(field: np.ndarray, sigma: float, wrap: bool = True) -> np.ndarray:
    """A small Gaussian blur in cells: longitude wraps (unless ``wrap`` is
    off, for a window), the poles repeat."""
    import math
    reach = max(1, int(math.ceil(sigma * 3)))
    offsets = np.arange(-reach, reach + 1)
    weights = np.exp(-0.5 * (offsets / sigma) ** 2)
    weights /= weights.sum()
    rows, columns = field.shape

    def shifted(k):
        if wrap:
            return np.roll(field, k, axis=1)
        return field[:, np.clip(np.arange(columns) - k, 0, columns - 1)]
    across = sum(w * shifted(int(k)) for k, w in zip(offsets, weights))
    return sum(w * across[np.clip(np.arange(rows) - k, 0, rows - 1)]
               for k, w in zip(offsets, weights)).astype(np.float32)


def sign_field(cells: np.ndarray, wrap: bool = True) -> np.ndarray:
    """+1 on one side of a two-class mask and -1 on the other, smoothed, for
    drawing the boundary between them as a curve.

    The coast was traced where the land-signed heights cross zero: between a
    rim 1 m high and a sea 4 km deep that is a hundredth of a cell from the
    land's centres, so the coast ran along the cells' staircase and drew a
    drawn round island as an octagon of steps. The sign is symmetric, so the
    curve runs half way between the two sides' centres, and smoothed, so it
    rounds the staircase. Every cell centre keeps at least SIGN_MARGIN of
    its own sign: a sampler that passes through its samples (bicubic, and
    bilinear) keeps every saved cell on its own side.
    """
    cells = np.asarray(cells, dtype=bool)
    sign = _smooth(np.where(cells, 1.0, -1.0).astype(np.float32), SIGN_SMOOTHING_CELLS, wrap)
    return np.where(cells, np.maximum(sign, SIGN_MARGIN),
                    np.minimum(sign, -SIGN_MARGIN)).astype(np.float32)


def elevation_sign_field(heights: np.ndarray, *, wrap: bool = True) -> np.ndarray:
    """A bounded signed elevation for an interpolated native shoreline.

    Extreme depth next to a low headland must not pull the shore to its
    centre. Compress elevations before interpolation, retain some of the
    original height contrast, and anchor every saved centre to its side.
    """
    heights = np.asarray(heights, dtype=np.float32)
    land = heights > 0
    magnitude = np.abs(heights)
    balance = 0.65 + 0.7 * magnitude / (magnitude + 250.0)
    terrain = np.where(land, balance, -balance)
    return (0.55 * sign_field(land, wrap=wrap) + 0.45 * terrain).astype(np.float32)


def _lattice_hash(ix: np.ndarray, iy: np.ndarray, salt: int) -> np.ndarray:
    """A number in [-1, 1) for each integer lattice point and salt."""
    x = np.asarray(ix, dtype=np.int64).astype(np.uint64)
    y = np.asarray(iy, dtype=np.int64).astype(np.uint64)
    h = (x * np.uint64(0x9E3779B97F4A7C15)) ^ (y * np.uint64(0xC2B2AE3D27D4EB4F)) \
        ^ np.uint64((int(salt) * 0x165667B19E3779F9) % (1 << 64))
    h ^= h >> np.uint64(33)
    h *= np.uint64(0xFF51AFD7ED558CCD)
    h ^= h >> np.uint64(33)
    return (h >> np.uint64(40)).astype(np.float32) / float(1 << 23) - 1.0


def _corners(iu, iv, wrap: int, key: int):
    """The lattice values at each point's four corners: hashed once on the
    lattice the points span and gathered, where that lattice is smaller
    than the points; hashed at each point otherwise."""
    if iu.size:
        u0, v0 = int(iu.min()), int(iv.min())
        width, height = int(iu.max()) - u0 + 2, int(iv.max()) - v0 + 2
        if width * height <= iu.size:
            uu, vv = np.meshgrid(np.arange(u0, u0 + width), np.arange(v0, v0 + height))
            table = _lattice_hash(uu % wrap, vv, key).ravel()
            at = (iv - v0) * width + (iu - u0)
            return tuple(np.take(table, at + offset) for offset in (0, 1, width, width + 1))
    return (_lattice_hash(iu % wrap, iv, key), _lattice_hash((iu + 1) % wrap, iv, key),
            _lattice_hash(iu % wrap, iv + 1, key), _lattice_hash((iu + 1) % wrap, iv + 1, key))


def _noise_fields(gx, gy, columns, cell_px, salts):
    """Value noise in [-1, 1] at cell positions, its octaves faded by how
    many pixels their lattice step spans; None when none shows."""
    fields = [None] * len(salts)
    total = 0.0
    for octave, frequency in enumerate(FRACTAL_OCTAVES):
        weight = FRACTAL_PERSISTENCE ** octave
        total += weight
        step_px = float(cell_px) / frequency
        fade = float(np.clip((step_px - FRACTAL_MIN_PX) / FRACTAL_FADE_PX, 0.0, 1.0))
        if fade <= 0.0:
            continue
        # Whole lattice steps round the world, so the noise wraps.
        wrap = max(1, int(round(columns * frequency)))
        u = gx * (wrap / float(columns))
        v = gy * frequency
        iu, iv = np.floor(u), np.floor(v)
        fu, fv = (u - iu).astype(np.float32), (v - iv).astype(np.float32)
        fu = fu * fu * fu * (fu * (fu * 6 - 15) + 10)
        fv = fv * fv * fv * (fv * (fv * 6 - 15) + 10)
        iu, iv = iu.astype(np.int64), iv.astype(np.int64)
        for i, salt in enumerate(salts):
            key = int(salt) * 31 + octave
            a, b, c, d = _corners(iu, iv, wrap, key)
            top = a + (b - a) * fu
            bottom = c + (d - c) * fu
            term = (weight * fade) * (top + (bottom - top) * fv)
            fields[i] = term if fields[i] is None else fields[i] + term
    if fields[0] is None:
        return fields
    return [np.clip(field * (FRACTAL_GAIN / total), -1.0, 1.0) for field in fields]


def _fractal_noise(gx, gy, columns: int, cell_px: float, salt: int):
    return _noise_fields(gx, gy, columns, cell_px, (salt,))[0]


def fractal_shows(cell_px: float) -> bool:
    """Whether any octave of the fractal edge shows ``cell_px`` pixels a
    cell (``fractal_warp`` is None otherwise)."""
    return float(cell_px) / min(FRACTAL_OCTAVES) > FRACTAL_MIN_PX


def fractal_warp(gx, gy, columns: int, cell_px: float, *, salt: int = 0):
    """Where to read a sign field for a seeded fractal edge: the cell
    positions ``gx``, ``gy`` (a centre at a whole number, on the world's
    own cells) moved by two octaves-of-noise fields, by nothing at a cell's
    centre and by up to FRACTAL_REACH_CELLS at its edge. Laid on the world,
    so tiles, windows and the antimeridian meet. Drawn ``cell_px`` pixels a
    cell; None when it is drawn too small for any octave to show."""
    gx = np.asarray(gx, dtype=np.float64)
    gy = np.asarray(gy, dtype=np.float64)
    dx, dy = _noise_fields(gx, gy, columns, cell_px, (2 * int(salt), 2 * int(salt) + 1))
    if dx is None:
        return None
    off_x, off_y = gx - np.round(gx), gy - np.round(gy)
    # 0 at a centre, 1 at a cell's edge.
    away = 1.0 - (np.cos(np.pi * off_x) * np.cos(np.pi * off_y)) ** 2
    reach = FRACTAL_REACH_CELLS * away
    return gx + dx * reach, gy + dy * reach


def sample_cubic(field: np.ndarray, x, y, *, wrap: bool = True) -> np.ndarray:
    """``field`` read bicubic (Keys, a = -0.5, through its samples) at cell
    positions ``x``, ``y``, a centre at a whole number: columns wrap
    (or hold, for a window), rows hold."""
    return cubic_sampler(np.shape(field), x, y, wrap=wrap)(field)


def cubic_sampler(shape, x, y, *, wrap=True):
    """Prepare the four Keys weights and indices on each axis once per set of points."""
    rows, columns = shape
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    ix, iy = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    tx, ty = (x - ix).astype(np.float32), (y - iy).astype(np.float32)

    def weights(t):
        t2, t3 = t * t, t * t * t
        return ((-0.5 * t3 + t2 - 0.5 * t), (1.5 * t3 - 2.5 * t2 + 1.0),
                (-1.5 * t3 + 2.0 * t2 + 0.5 * t), (0.5 * t3 - 0.5 * t2))
    wx, wy = weights(tx), weights(ty)
    cols = [((ix + i) % columns if wrap else np.clip(ix + i, 0, columns - 1))
            for i in (-1, 0, 1, 2)]
    lines = [np.clip(iy + j, 0, rows - 1) for j in (-1, 0, 1, 2)]

    def read(field):
        field = np.asarray(field, dtype=np.float32)
        out = np.zeros(x.shape, dtype=np.float32)
        for row, vertical in zip(lines, wy):
            across = np.zeros(x.shape, dtype=np.float32)
            for column, horizontal in zip(cols, wx):
                across += horizontal * field[row, column]
            out += vertical * across
        return out

    return read


def _segments(field: np.ndarray, level: float) -> List[np.ndarray]:
    """Marching-squares rings in (column, row) cell coordinates."""
    # The tracer Matplotlib's contour uses, without the figure round it: a
    # GIS file traces each of a world's thousands of lakes.
    import contourpy
    return [np.asarray(line) for line in
            contourpy.contour_generator(z=np.asarray(field, dtype=float)).lines(level)]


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
    """The cell at a point; past the grid is water, as the ring is traced."""
    height, width = land.shape
    column, row = int(round(x)), int(round(y))
    return 0 <= row < height and 0 <= column < width and bool(land[row, column])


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


def land_polygons(land: np.ndarray, *, _frame: Any = None) -> List[List[List[List[float]]]]:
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
        if area < 1.0:
            # The line cuts the corners off a lone cell, leaving half of it or
            # less. It is an island all the same (over half of a world's
            # islands are one cell), so it is drawn as the cell it is.
            x, y = np.round(ring[:-1].mean(axis=0))
            ring = np.array([[x - .5, y - .5], [x + .5, y - .5], [x + .5, y + .5],
                             [x - .5, y + .5], [x - .5, y - .5]])
            if _at(land, x, y):
                exteriors.append((area, ring))
            else:
                holes.append(ring)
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

    if _frame is not None:
        top, left, (height, width) = _frame
        grouped = [[ring + (left, top) for ring in rings] for rings in grouped]
    polygons = []
    for rings in grouped:
        exterior = _wound(_to_lonlat(rings[0], width, height), clockwise=False)
        polygon = [exterior]
        for hole in rings[1:]:
            polygon.append(
                _wound(_to_lonlat(hole, width, height), clockwise=True))
        polygons.append(polygon)
    return polygons


def window_polygons(window: np.ndarray, top: int, left: int,
                    shape: Tuple[int, int]) -> List[List[List[List[float]]]]:
    """:func:`land_polygons` of a window whose first cell is (top, left) of a
    grid of ``shape``, in that grid's degrees."""
    # The ring of water round it is what tells the inside from the outside.
    return land_polygons(np.pad(window, 1), _frame=(top - 1, left - 1, shape))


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
