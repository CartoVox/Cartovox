"""A printable globe: the world's relief on a closed sphere, in millimetres.

A tester, 2026-09-27: "i tried to do the print stl export option and i was
very surprised that it did a flat map and not a globe!! we need a globe option
for 3d printing". The flat solid in terrain_interchange stays as it was; this
is the other shape the same setup offers.

The sphere is built from rings of latitude whose vertex counts follow their
circumference, the reduced grid weather models use, rather than a lat/lon grid
that crowds a thousand slivers into each pole. Every triangle is close to
equilateral from pole to pole, and every cut a printed globe needs is itself a
ring: the equator between hemispheres, the flat the globe stands on, the stand
socket and the drain hole. So the solid is closed by construction instead of
by boolean geometry, which is where hand-made printable meshes usually leak.

Each body is a surface of revolution in its topology. It is described as a
profile: an ordered list of rings, walked so that the solid is on the left of
the walk in the half-plane (distance from the axis, height). Neighbouring
rings are stitched by angle, and with every ring anticlockwise seen from the
north the outward normal of each strip is the walk direction crossed with the
ring direction, so one rule orients the outer sphere, the flat, the inside of
a socket and the inner wall of a hollow shell alike.
"""
from __future__ import annotations

import math

import numpy as np

#: What a desktop printer and slicer can take; a value outside is refused.
GLOBE_LIMITS = {
    'diameter_mm': (50.0, 300.0, 'Globe diameter', 'mm'),
    'exaggeration': (1.0, 100.0, 'Relief exaggeration', 'times'),
    'wall_mm': (1.2, 10.0, 'Wall thickness', 'mm'),
}
#: The defaults, and why:
#: - 150 mm fits every common printer bed and is a desk globe's size.
#: - 20x puts an Everest-high peak on an Earth-sized world about 2 mm proud of
#:   a 150 mm globe: ten layers at 0.2 mm, so ranges can be felt, while the
#:   ball still reads as a ball. True scale would be a tenth of a millimetre.
#: - A smooth sea is how relief globes are made: the oceans print clean and
#:   the land stands up from them. The sea floor stays an option.
#: - Hollow with a 2.4 mm wall (six lines of a 0.4 mm nozzle): a solid 150 mm
#:   ball is 1.8 litres, and even at slicer infill a hollow shell takes about
#:   half the plastic and time.
#: - A flat at the south pole, so the globe sits on the bed while it prints
#:   and on a shelf after, without a stand.
#: - No drain hole by default: a filament printer seals a cavity happily. A
#:   resin print needs one to let the resin out, and a socket is one too.
GLOBE_DEFAULTS = {
    'diameter_mm': 150.0, 'exaggeration': 20.0, 'wall_mm': 2.4, 'sea': 'flat',
    'body': 'hollow', 'stand': 'flat', 'drain': False, 'split': 'whole',
}
GLOBE_BODIES = ('hollow', 'solid')
GLOBE_STANDS = ('flat', 'socket', 'none')
GLOBE_SPLITS = ('whole', 'halves')

#: The finest edge worth modelling. Detail below a nozzle's width is sliced
#: away; the triangle budget below is what bounds a large globe.
MIN_EDGE_MM = 0.3
#: The fewest samples round the equator. A small world's grid still makes a
#: round ball: the relief between samples is interpolated, not faceted.
MIN_AROUND = 256
#: The outer surface's share of the export ceiling, leaving room for the
#: shell, flats and pins.
GLOBE_TRIANGLE_BUDGET = 2_000_000
#: How far a smooth inner wall's chords may cut inside its sphere. The inner
#: wall carries no relief, so it can be much coarser than the outer.
INNER_SAG_MM = 0.02
#: Printing clearance between parts that fit together.
CLEARANCE_MM = 0.2


def globe_settings(values=None):
    """Checked globe settings; a value out of range is refused by name."""
    values = dict(values or {})
    out = dict(GLOBE_DEFAULTS)
    for key, (low, high, name, unit) in GLOBE_LIMITS.items():
        if values.get(key) in (None, ''):
            continue
        try:
            number = float(values[key])
        except (TypeError, ValueError):
            raise ValueError(f'{name} must be a number') from None
        if not np.isfinite(number) or not low <= number <= high:
            suffix = ' mm' if unit == 'mm' else ' times'
            raise ValueError(f'{name} must be between {low:g} and {high:g}{suffix}')
        out[key] = number
    for key, allowed, message in (
            ('sea', ('flat', 'floor'), 'Choose a flat sea or the sea floor'),
            ('body', GLOBE_BODIES, 'Choose a hollow or a solid globe'),
            ('stand', GLOBE_STANDS, 'Choose a flat, a socket or no stand'),
            ('split', GLOBE_SPLITS, 'Choose a whole globe or two halves')):
        value = values.get(key) or out[key]
        if value not in allowed:
            raise ValueError(message)
        out[key] = value
    drain = values.get('drain')
    if drain not in (None, ''):
        out['drain'] = str(drain).lower() in {'1', 'true', 'yes', 'on'}
    return out


def globe_edge_mm(diameter_mm, columns):
    """The target edge length: the world's own sampling, within the limits.

    ``columns`` is how many samples the chosen detail takes around the
    equator, so a globe at Half detail carries as many samples round its
    equator as a flat print at Half carries across.
    """
    radius = diameter_mm / 2.0
    budget = math.sqrt(8.0 * math.pi * radius * radius / GLOBE_TRIANGLE_BUDGET)
    around = max(int(columns), MIN_AROUND)
    return max(math.pi * diameter_mm / around, MIN_EDGE_MM, budget)


def _count(rho, edge):
    """Vertices on a ring of radius ``rho``: even, so the ring is symmetric
    under a half turn, and at least six."""
    return max(6, 2 * int(math.floor(math.pi * rho / edge + 0.5)))


def _steps(start, end, edge):
    """Values from ``start`` (excluded) to ``end`` (included), ``edge`` apart
    or a little less."""
    count = max(1, int(math.ceil(abs(end - start) / edge - 1e-9)))
    return [start + (end - start) * k / count for k in range(1, count + 1)]


class _Profile:
    """An ordered list of rings; stitching them makes one closed surface."""

    def __init__(self):
        self.rings = []

    def ring(self, count, place, offset=None):
        """Add a ring of ``count`` vertices; ``place(angles)`` positions them.

        Alternate rings are turned half a step so that two rings of the same
        count stitch into near-equilateral triangles rather than right ones.
        A ring given the ``offset`` of its neighbour and the same count sits
        on the same rays instead, which is how a jagged edge meets a plane.
        """
        if offset is None:
            offset = 0.5 * (len(self.rings) % 2)
        offset = offset if count > 1 else 0.0
        angles = 2.0 * np.pi * (np.arange(count) + offset) / count
        points = np.asarray(place(angles), dtype=float).reshape(count, 3)
        self.rings.append((points, count, offset))
        return points

    def circle(self, radius, z, count, shape=None, offset=None):
        def place(angles):
            rho = radius * (shape(angles) if shape else 1.0)
            return np.column_stack((rho * np.cos(angles), rho * np.sin(angles),
                                    np.full(len(angles), float(z))))
        return self.ring(count, place, offset)

    def meet(self, reach, stop, z, edge):
        """The circle that first meets the last, jagged ring on a plane.

        It shares the jagged ring's rays (its count and turn), so every quad
        between them lies inside its own sector and nothing can cross however
        rough the relief. Returns the circle's radius.
        """
        _p, count, offset = self.rings[-1]
        radius = reach - min(edge, (reach - stop) / 2.0)
        self.circle(radius, z, count, offset=offset)
        return radius

    def axis(self, z):
        return self.ring(1, lambda _angles: [[0.0, 0.0, float(z)]])

    def mesh(self, closed=False):
        vertices = np.concatenate([points for points, _n, _o in self.rings])
        starts = np.cumsum([0] + [n for _p, n, _o in self.rings])
        bands = [(k, k + 1) for k in range(len(self.rings) - 1)]
        if closed:
            bands.append((len(self.rings) - 1, 0))
        faces = [_stitch(starts[a], self.rings[a][1], self.rings[a][2],
                         starts[b], self.rings[b][1], self.rings[b][2]) for a, b in bands]
        return vertices, np.concatenate(faces).astype(np.int64)


def _stitch(a0, na, oa, b0, nb, ob):
    """Triangles between ring A and the next ring B, merged by angle.

    Walking both rings anticlockwise, each step advances whichever ring's next
    vertex comes first. With the profile running from A to B, the triangles
    face (walk direction) x (anticlockwise), which is outward by the profile's
    rule. A single-vertex ring (a pole, or the axis at a flat's centre) never
    advances, so it becomes a fan and never a sliver.
    """
    keys, advance_b = [], []
    if na > 1:
        keys.append((np.arange(na) + 1 + oa) / na)
        advance_b.append(np.zeros(na, dtype=bool))
    if nb > 1:
        keys.append((np.arange(nb) + 1 + ob) / nb)
        advance_b.append(np.ones(nb, dtype=bool))
    key = np.concatenate(keys)
    is_b = np.concatenate(advance_b)[np.argsort(key, kind='stable')]
    i = np.cumsum(~is_b) - ~is_b
    j = np.cumsum(is_b) - is_b
    first = a0 + i % na
    second = b0 + j % nb
    third = np.where(is_b, b0 + (j + 1) % nb, a0 + (i + 1) % na)
    return np.column_stack((first, second, third))


def _keyed(flat_share, towards=0.0):
    """A D shape: a circle with one flat side facing longitude ``towards``.

    A pin of this shape fits its hole one way only, so the two halves of a
    globe can only be joined with the continents lined up.
    """
    def shape(angles):
        cosine = np.cos(angles - towards)
        return np.where(cosine > flat_share, flat_share / np.maximum(cosine, 1e-9), 1.0)
    return shape


class _Surface:
    """The displaced outer surface: radius from the world's own heights."""

    def __init__(self, surface, radius_mm, mm_per_m):
        self.surface = surface
        self.radius = radius_mm
        self.scale = mm_per_m
        self.poles = (float(surface[0].mean()), float(surface[-1].mean()))

    def heights(self, colat, angles):
        """Bilinear heights, wrapping in longitude across the date line."""
        h, w = self.surface.shape
        longitude = np.where(angles < np.pi, angles, angles - 2.0 * np.pi)
        fr = np.clip(colat / np.pi * h - 0.5, 0.0, h - 1.0)
        fc = (longitude + np.pi) / (2.0 * np.pi) * w - 0.5
        r0 = np.minimum(np.floor(fr).astype(int), h - 1)
        r1 = np.minimum(r0 + 1, h - 1)
        tr = fr - r0
        c_floor = np.floor(fc)
        tc = fc - c_floor
        c0 = c_floor.astype(int) % w
        c1 = (c0 + 1) % w
        grid = self.surface
        top = grid[r0, c0] * (1 - tc) + grid[r0, c1] * tc
        bottom = grid[r1, c0] * (1 - tc) + grid[r1, c1] * tc
        return top * (1 - tr) + bottom * tr

    def radii(self, colat, angles, floor_z=None):
        """Distance from the centre along each ray.

        Relief that would reach below the flat is cut back along its own ray
        to the flat's plane, not pushed up to it: every vertex stays on the
        ray it was sampled on, so the surface is a graph over the sphere and
        cannot fold over itself.
        """
        radius = self.radius + self.heights(colat, angles) * self.scale
        towards_south = -math.cos(colat)
        if floor_z is not None and towards_south > 0.0:
            radius = np.minimum(radius, -floor_z / towards_south)
        return radius

    def ring(self, profile, colat, edge, floor_z=None, offset=None):
        """One ring of latitude on the relief; ``floor_z`` is the flat's plane."""
        if colat <= 0.0 or colat >= np.pi:
            height = self.poles[0 if colat <= 0.0 else 1]
            z = (self.radius + height * self.scale) * (1.0 if colat <= 0.0 else -1.0)
            return profile.axis(z)

        def place(angles):
            radius = self.radii(colat, angles, floor_z)
            points = np.column_stack((radius * math.sin(colat) * np.cos(angles),
                                      radius * math.sin(colat) * np.sin(angles),
                                      radius * math.cos(colat)))
            if abs(colat - np.pi / 2.0) < 1e-12:
                points[:, 2] = 0.0      # the equator is exactly the cut plane
            return points
        return profile.ring(_count(self.radius * math.sin(colat), edge), place, offset)


def _colats(start, end, step):
    """Latitude rings from ``start`` (excluded) to ``end`` (included)."""
    return _steps(start, end, step)


def _inner_colats(profile, radius, start, end, edge):
    """Rings of the smooth inner wall, walked from ``start`` to ``end``."""
    step = edge / radius
    for colat in _colats(start, end, step):
        if colat <= 1e-12 or colat >= np.pi - 1e-12:
            profile.axis(radius if colat < 1.0 else -radius)
            continue
        z = 0.0 if abs(colat - np.pi / 2.0) < 1e-12 else radius * math.cos(colat)
        profile.circle(radius * math.sin(colat), z, _count(radius * math.sin(colat), edge))


def globe_plan(cfg, columns, radius_km, low_m, high_m):
    """The geometry a globe will have, before any vertex is placed."""
    diameter = cfg['diameter_mm']
    radius = diameter / 2.0
    edge = globe_edge_mm(diameter, columns)
    mm_per_m = radius / (float(radius_km) * 1000.0) * cfg['exaggeration']
    hollow = cfg['body'] == 'hollow'
    # The hole at the south pole: a socket for a stand's rod (8 mm dowel or
    # threaded rod with printing clearance; 6 mm on a small globe), or a drain
    # hole to let resin out of a hollow shell. A socket in a hollow globe runs
    # through into the cavity, so it drains as well.
    hole = 0.0
    if cfg['stand'] == 'socket':
        hole = (8.4 if diameter >= 100 else 6.4) / 2.0
    elif hollow and cfg['drain']:
        hole = 2.5
    flat = 0.0
    if cfg['stand'] != 'none' or hole:
        flat = max(min(max(0.2 * diameter, 12.0), 40.0), 2.0 * hole + 8.0) / 2.0
        if cfg['stand'] == 'none':
            flat = hole + 3.0
    return {
        'radius': radius, 'edge': edge, 'mm_per_m': mm_per_m, 'hole': hole, 'flat': flat,
        'socket_depth': min(15.0, 0.4 * radius),
        'relief_mm': [round(low_m * mm_per_m, 2), round(high_m * mm_per_m, 2)],
    }


def globe_mesh(elevation, land=None, radius_km=6371.0, columns=360, settings=None):
    """The world as a closed printable globe, and a report of what it is.

    Returns vertices (mm, Z towards the north pole, placed on the bed at Z=0),
    triangles facing outward, and the report. Two halves come as separate
    closed bodies in one file with a keyed pin (solid) or a coupling ring
    (hollow) that joins them.
    """
    cfg = globe_settings(settings)
    elevation = np.asarray(elevation, dtype=float)
    if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
        raise ValueError('Saved terrain must be a finite 2D elevation grid')
    surface = elevation
    if cfg['sea'] == 'flat':
        ocean = (~np.asarray(land, dtype=bool)) if land is not None else elevation < 0
        surface = np.where(ocean, 0.0, elevation)
    low_m, high_m = float(min(surface.min(), 0.0)), float(max(surface.max(), 0.0))
    plan = globe_plan(cfg, columns, radius_km, low_m, high_m)
    radius, edge = plan['radius'], plan['edge']
    relief = _Surface(surface, radius, plan['mm_per_m'])
    hollow = cfg['body'] == 'hollow'
    halves = cfg['split'] == 'halves'
    step = edge / radius
    hole, flat = plan['hole'], plan['flat']
    floor_z = rim = None
    if flat:
        floor_z = -math.sqrt(radius * radius - flat * flat)
        rim = np.pi - math.asin(flat / radius)
    south_end = rim if flat else np.pi

    # Where the relief comes closest to the centre sets the inner wall, so
    # the thinnest wall anywhere is the one asked for. The flat is not part
    # of that: the cavity gets its own floor a wall's thickness above it,
    # rather than every other wall thickening to clear it.
    probe = _Profile()
    nearest = min(
        float(np.linalg.norm(relief.ring(probe, colat, edge), axis=1).min())
        for colat in [0.0] + _colats(0.0, np.pi / 2.0, step) + _colats(np.pi / 2.0, south_end, step))
    inner = nearest - cfg['wall_mm'] if hollow else 0.0
    inner_floor = None
    if hollow and flat and floor_z + cfg['wall_mm'] > -inner:
        inner_floor = floor_z + cfg['wall_mm']
    if hollow and inner < max(5.0, hole + 2.0):
        raise ValueError('That wall is too thick for a globe this size; choose a thinner wall')
    inner_edge = max(edge, math.sqrt(8.0 * INNER_SAG_MM * inner)) if hollow else edge
    # Where a through hole meets the cavity.
    cavity_bottom = None
    if hollow and hole:
        cavity_bottom = inner_floor if inner_floor is not None else -math.sqrt(inner * inner - hole * hole)
    hole_count = _count(hole, edge) if hole else 0
    # The equator ring is unturned, so a cut face can be made to meet it
    # before it is built (the south half is walked from the inside out).
    equator_count = _count(radius, edge)
    equator_reach = float(relief.radii(
        np.pi / 2.0, 2.0 * np.pi * np.arange(equator_count) / equator_count).min())

    def north(profile):
        """North pole down to the equator, on the relief."""
        relief.ring(profile, 0.0, edge)
        for colat in _colats(0.0, np.pi / 2.0, step):
            relief.ring(profile, colat, edge, offset=0.0 if colat == np.pi / 2.0 else None)

    def south(profile):
        """Equator (excluded) down to the south pole, the flat and the hole.

        Returns True when the walk ends on the axis, False when it ends at
        the through hole's top, which the caller joins to the inner wall.
        """
        last = None
        for colat in _colats(np.pi / 2.0, south_end, step):
            last = relief.ring(profile, colat, edge, floor_z)
        if not flat:
            return True
        # The flat, inward from the rim to the hole or the centre.
        reach = float(np.hypot(last[:, 0], last[:, 1]).min())
        for rho in _steps(profile.meet(reach, hole, floor_z, edge), hole, edge):
            if rho <= 1e-9:
                profile.axis(floor_z)
            else:
                profile.circle(rho, floor_z, hole_count if abs(rho - hole) < 1e-9 else _count(rho, edge))
        if not hole:
            return True
        if hollow:
            # Through into the cavity: up the hole's wall to the inner sphere.
            for z in _steps(floor_z, cavity_bottom, edge)[:-1]:
                profile.circle(hole, z, hole_count)
            return False
        top = floor_z + plan['socket_depth']
        for z in _steps(floor_z, top, edge):
            profile.circle(hole, z, hole_count)
        for rho in _steps(hole, 0.0, edge):
            if rho <= 1e-9:
                profile.axis(top)
            else:
                profile.circle(rho, top, _count(rho, edge))
        return True

    def inner_from_bottom(profile, end):
        """The inner wall walked upward from its bottom to colatitude ``end``.

        Over a flat the cavity has a floor of its own, outward from the hole
        (or the centre) to where it meets the inner sphere.
        """
        if hole:
            profile.circle(hole, cavity_bottom, hole_count)
        else:
            profile.axis(inner_floor if inner_floor is not None else -inner)
        if inner_floor is None:
            start = np.pi - math.asin(hole / inner) if hole else np.pi
        else:
            reach = math.sqrt(inner * inner - inner_floor * inner_floor)
            for rho in _steps(hole, reach, inner_edge):
                profile.circle(rho, inner_floor, _count(rho, inner_edge))
            start = np.pi - math.asin(reach / inner)
        _inner_colats(profile, inner, start, end, inner_edge)

    bodies = []
    if not halves:
        outer = _Profile()
        north(outer)
        on_axis = south(outer)
        if hollow and not on_axis:
            inner_from_bottom(outer, 0.0)
        bodies.append(('globe', *outer.mesh()))
        if hollow and on_axis:
            shell = _Profile()
            inner_from_bottom(shell, 0.0)
            bodies.append(('inner wall', *shell.mesh()))
    else:
        pin = min(max(0.05 * cfg['diameter_mm'], 2.5), 6.0)
        depth = min(10.0, 0.1 * cfg['diameter_mm'])
        keyed = _keyed(0.6)
        stop = inner if hollow else pin
        cut = equator_reach - min(edge, (equator_reach - stop) / 2.0)
        top_half = _Profile()
        north(top_half)
        top_half.circle(cut, 0.0, equator_count, offset=0.0)
        if hollow:
            # The rim, inward to the inner wall, then the inner wall upward.
            for rho in _steps(cut, inner, edge)[:-1]:
                top_half.circle(rho, 0.0, _count(rho, edge))
            top_half.circle(inner, 0.0, _count(inner, inner_edge))
            _inner_colats(top_half, inner, np.pi / 2.0, 0.0, inner_edge)
        else:
            # The cut face, inward to a keyed hole going up into the half.
            pin_count = _count(pin, edge)
            for rho in _steps(cut, pin, edge):
                top_half.circle(rho, 0.0, pin_count if abs(rho - pin) < 1e-9 else _count(rho, edge),
                                keyed if abs(rho - pin) < 1e-9 else None)
            for z in _steps(0.0, depth, edge):
                top_half.circle(pin, z, pin_count, keyed)
            for rho in _steps(pin, 0.0, edge):
                if rho <= 1e-9:
                    top_half.axis(depth)
                else:
                    top_half.circle(rho, depth, _count(rho, edge), keyed)
        bodies.append(('north half', *top_half.mesh()))

        bottom_half = _Profile()
        if hollow:
            inner_from_bottom(bottom_half, np.pi / 2.0)
            for rho in _steps(inner, cut, edge)[:-1]:
                bottom_half.circle(rho, 0.0, _count(rho, edge))
        else:
            # Up from the bottom of the keyed hole, then out along the cut.
            bottom_half.axis(-depth)
            pin_count = _count(pin, edge)
            for rho in reversed(_steps(pin, 0.0, edge)[:-1]):
                bottom_half.circle(rho, -depth, _count(rho, edge), keyed)
            bottom_half.circle(pin, -depth, pin_count, keyed)
            for z in _steps(-depth, 0.0, edge):
                bottom_half.circle(pin, z, pin_count, keyed)
            for rho in _steps(pin, cut, edge)[:-1]:
                bottom_half.circle(rho, 0.0, _count(rho, edge))
        bottom_half.circle(cut, 0.0, equator_count, offset=0.0)
        relief.ring(bottom_half, np.pi / 2.0, edge, offset=0.0)
        on_axis = south(bottom_half)
        vertices, faces = bottom_half.mesh(closed=not on_axis)
        # Turned over about the X axis, a proper rotation, so it prints on
        # its cut face like the north half.
        vertices = vertices * np.array([1.0, -1.0, -1.0])
        bodies.append(('south half', vertices, faces))

        joiner = _Profile()
        if hollow:
            # A ring that slips inside both cavities and centres the halves.
            lip = min(4.0, 0.1 * inner)
            outside = math.sqrt(inner * inner - lip * lip) - 1.5 * CLEARANCE_MM
            inside = outside - 2.0
            count = _count(outside, edge)
            joiner.circle(inside, 2.0 * lip, count)
            for rho in _steps(inside, outside, edge):
                joiner.circle(rho, 2.0 * lip, count)
            for z in _steps(2.0 * lip, 0.0, edge):
                joiner.circle(outside, z, count)
            for rho in _steps(outside, inside, edge):
                joiner.circle(rho, 0.0, count)
            for z in _steps(0.0, 2.0 * lip, edge)[:-1]:
                joiner.circle(inside, z, count)
            bodies.append(('coupling ring', *joiner.mesh(closed=True)))
        else:
            # The keyed pin, a clearance smaller all round, standing upright.
            size = pin - CLEARANCE_MM
            shape = _keyed((0.6 * pin - CLEARANCE_MM) / size)
            length = 2.0 * depth - 3.0 * CLEARANCE_MM
            count = _count(size, edge)
            joiner.axis(length)
            for rho in _steps(0.0, size, edge):
                joiner.circle(rho, length, count if abs(rho - size) < 1e-9 else _count(rho, edge), shape)
            for z in _steps(length, 0.0, edge):
                joiner.circle(size, z, count, shape)
            for rho in _steps(size, 0.0, edge):
                if rho <= 1e-9:
                    joiner.axis(0.0)
                else:
                    joiner.circle(rho, 0.0, _count(rho, edge), shape)
            bodies.append(('keyed pin', *joiner.mesh()))

    # Onto the bed: the whole globe on its flat (or lowest point), the halves
    # and the joiner side by side on their flat faces.
    parts, vertex_count, extent = [], 0, 0.0
    for name, vertices, _faces in bodies:
        extent = max(extent, float(np.hypot(vertices[:, 0], vertices[:, 1]).max()))
    offsets = {'north half': (-(extent + 5.0), 0.0), 'south half': (extent + 5.0, 0.0),
               'keyed pin': (0.0, extent + 12.0), 'coupling ring': (0.0, 2.0 * extent + 10.0)}
    base = min(float(v[:, 2].min()) for _n, v, _f in bodies) if not halves else None
    centre = [0.0, 0.0, -base] if base is not None else None
    all_vertices, all_faces = [], []
    for name, vertices, faces in bodies:
        shift_x, shift_y = offsets.get(name, (0.0, 0.0))
        lift = -base if base is not None else -float(vertices[:, 2].min())
        vertices = vertices + np.array([shift_x, shift_y, lift])
        all_vertices.append(vertices)
        all_faces.append(faces + vertex_count)
        vertex_count += len(vertices)
        parts.append({'name': name, 'triangles': int(len(faces))})
    vertices = np.concatenate(all_vertices)
    faces = np.concatenate(all_faces)
    a, b, c = (vertices[faces[:, k]] for k in range(3))
    volume = float(np.einsum('ij,ij->i', a, np.cross(b, c)).sum() / 6.0)
    report = {
        'shape': 'globe', **cfg, 'triangles': int(len(faces)), 'edge_mm': round(edge, 3),
        'size_mm': [round(float(v), 1) for v in vertices.max(axis=0) - vertices.min(axis=0)],
        'relief_m': [round(low_m), round(high_m)], 'relief_mm': plan['relief_mm'],
        'inner_radius_mm': round(inner, 2) if hollow else None,
        'hole_mm': round(2.0 * hole, 1) if hole else None,
        'flat_mm': round(2.0 * flat, 1) if flat else None,
        'volume_cm3': round(volume / 1000.0, 1), 'parts': parts,
        # Where the sphere's centre ended up on the bed (a whole globe only).
        'centre_mm': centre,
    }
    return vertices, faces, report


def globe_header(report):
    """An STL header that says what the file is, in 80 ASCII bytes."""
    body = 'solid' if report['body'] == 'solid' else f"hollow, {report['wall_mm']:g} mm wall"
    halves = '; two halves' if report['split'] == 'halves' else ''
    return (f"CartoVox globe; {report['diameter_mm']:g} mm; "
            f"{report['exaggeration']:g}x relief; {report['sea']} sea; {body}{halves}")
