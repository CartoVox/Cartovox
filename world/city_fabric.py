"""The fabric of a town: streets first, then blocks, lots, and buildings.

The plan drawer used to work the way every naive one does. It chose a
silhouette, drew street curves inside it, and scattered house rectangles along
those curves at a spacing that had nothing to do with the houses already there.
Nothing tied a building to its neighbour, so the rectangles piled up: measured
over seven capitals of one world, **between 56% and 66% of all built area was
drawn on top of another building**. A reader does not see overlap as overlap --
they see a smear of roofs with no streets in it, and every town smeared the
same way whatever its street pattern claimed.

This module inverts it, which is the same inversion the interactive settlement
engine went through in ``docs/settlement-engine.md``. The street network comes
first and the ground between the streets is the subject: those are the blocks.
Each block is cut into lots, and each lot gets one building fitted against its
own frontage. Buildings cannot overlap because lots partition their block and a
building stays inside its lot -- it is a property of the construction, not a
rejection test that might run out of tries.

Everything here works in the plan's unit square with y running down, and takes
its randomness from one seeded generator so a world redraws identically.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

Point = Tuple[float, float]
Polygon = List[Point]


# ---------------------------------------------------------------------------
# Geometry. Convex polygons only, which is what every producer below returns:
# a half-plane is convex, so clipping a convex polygon against one keeps it
# convex, and the whole pipeline stays closed under its own operations.
# ---------------------------------------------------------------------------

def polygon_area(poly: Sequence[Point]) -> float:
    total = 0.0
    count = len(poly)
    for index in range(count):
        x0, y0 = poly[index]
        x1, y1 = poly[(index + 1) % count]
        total += x0 * y1 - x1 * y0
    return abs(total) * 0.5


def polygon_centroid(poly: Sequence[Point]) -> Point:
    count = len(poly)
    cross_sum = 0.0
    cx = cy = 0.0
    for index in range(count):
        x0, y0 = poly[index]
        x1, y1 = poly[(index + 1) % count]
        cross = x0 * y1 - x1 * y0
        cross_sum += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(cross_sum) < 1e-12:            # degenerate: fall back to the mean
        return (sum(p[0] for p in poly) / count, sum(p[1] for p in poly) / count)
    return (cx / (3.0 * cross_sum), cy / (3.0 * cross_sum))


def clip_halfplane(poly: Sequence[Point], nx: float, ny: float,
                   offset: float) -> Polygon:
    """The part of ``poly`` where ``nx*x + ny*y <= offset``.

    Sutherland-Hodgman against a single edge. Exact for a convex subject, which
    is the only kind this module makes.
    """
    out: Polygon = []
    count = len(poly)
    if not count:
        return out
    for index in range(count):
        ax, ay = poly[index]
        bx, by = poly[(index + 1) % count]
        da = nx * ax + ny * ay - offset
        db = nx * bx + ny * by - offset
        if da <= 0.0:
            out.append((ax, ay))
        if (da < 0.0 < db) or (db < 0.0 < da):
            t = da / (da - db)
            out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
    return out


def split_polygon(poly: Sequence[Point], nx: float, ny: float,
                  offset: float) -> Tuple[Polygon, Polygon]:
    """Both halves of a convex polygon cut by one line."""
    return (clip_halfplane(poly, nx, ny, offset),
            clip_halfplane(poly, -nx, -ny, -offset))


def clip_to_convex(poly: Sequence[Point], clip: Sequence[Point]) -> Polygon:
    """``poly`` trimmed to a convex ``clip`` polygon, wound either way."""
    count = len(clip)
    if count < 3:
        return list(poly)
    signed = 0.0
    for index in range(count):
        x0, y0 = clip[index]
        x1, y1 = clip[(index + 1) % count]
        signed += x0 * y1 - x1 * y0
    winding = 1.0 if signed > 0 else -1.0
    out = list(poly)
    for index in range(count):
        ax, ay = clip[index]
        bx, by = clip[(index + 1) % count]
        # ``clip_halfplane`` keeps the side a normal points away from, so this
        # is the *outward* normal for this winding. Using the inward one here
        # keeps the outside of every edge and returns nothing at all.
        nx, ny = (by - ay) * winding, (ax - bx) * winding
        length = math.hypot(nx, ny)
        if length < 1e-12:
            continue
        nx, ny = nx / length, ny / length
        out = clip_halfplane(out, nx, ny, nx * ax + ny * ay)
        if len(out) < 3:
            return []
    return out


def longest_edge(poly: Sequence[Point]) -> Tuple[int, float]:
    """Index and length of the longest edge -- a lot's frontage, usually."""
    best_index, best_length = 0, 0.0
    count = len(poly)
    for index in range(count):
        x0, y0 = poly[index]
        x1, y1 = poly[(index + 1) % count]
        length = math.hypot(x1 - x0, y1 - y0)
        if length > best_length:
            best_index, best_length = index, length
    return best_index, best_length


def oriented_extent(poly: Sequence[Point], ux: float, uy: float) -> Tuple[
        float, float, float, float]:
    """Bounds of ``poly`` in the frame (u, n) where n is u turned left."""
    nx, ny = -uy, ux
    us = [x * ux + y * uy for x, y in poly]
    ns = [x * nx + y * ny for x, y in poly]
    return min(us), max(us), min(ns), max(ns)


def shrink_polygon(poly: Sequence[Point], amount: float) -> Polygon:
    """Pull every edge inward by ``amount``.

    A true straight-skeleton offset is not needed here and is easy to get
    wrong on a thin lot; clipping against every inset edge is exact for a
    convex polygon and collapses cleanly to nothing when the lot is too
    narrow to hold a setback, which is the answer a thin lot should give.
    """
    count = len(poly)
    if count < 3 or amount <= 0.0:
        return list(poly)
    signed = 0.0
    for index in range(count):
        x0, y0 = poly[index]
        x1, y1 = poly[(index + 1) % count]
        signed += x0 * y1 - x1 * y0
    winding = 1.0 if signed > 0 else -1.0
    out = list(poly)
    for index in range(count):
        ax, ay = poly[index]
        bx, by = poly[(index + 1) % count]
        nx, ny = (by - ay) * winding, (ax - bx) * winding    # outward
        length = math.hypot(nx, ny)
        if length < 1e-12:
            continue
        nx, ny = nx / length, ny / length
        out = clip_halfplane(out, nx, ny, nx * ax + ny * ay - amount)
        if len(out) < 3:
            return []
    return out


def point_in_polygon(x: float, y: float, poly: Sequence[Point]) -> bool:
    inside = False
    count = len(poly)
    j = count - 1
    for i in range(count):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            if x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
                inside = not inside
        j = i
    return inside


def distance_to_polyline(x: float, y: float, line: Sequence[Point]) -> float:
    best = float("inf")
    for (x0, y0), (x1, y1) in zip(line[:-1], line[1:]):
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        if length_sq <= 0:
            best = min(best, math.hypot(x - x0, y - y0))
            continue
        t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length_sq))
        best = min(best, math.hypot(x - (x0 + dx * t), y - (y0 + dy * t)))
    return best


# ---------------------------------------------------------------------------
# Wards. Each one states how big its lots are, how much of a lot is built on,
# and whether its buildings line up with the street.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Ward:
    key: str
    label: str
    lot_area: float          # target lot area as a share of a nominal block
    coverage: float          # share of the lot the building takes
    setback: float           # gap from the lot edge, in plan units
    aligned: bool = True     # false for the quarters that grew unplanned
    roof: str = "tile"


# Coverage is the share of a *plot* that is roofed, and a plot is already
# only part of a block: a dense quarter at half its plots' area comes out at
# roughly a third of the block, which is what a tight old town measures.
# Filling more than that leaves no gap between neighbours at plan scale, and
# the drawn sheet turns into one dark mass with a wall round it.
WARDS: Dict[str, Ward] = {
    "market": Ward("market", "Market Quarter", 0.075, 0.56, 0.0016, True, "tile"),
    "townhouse": Ward("townhouse", "Old Town", 0.095, 0.50, 0.0018, True, "tile"),
    "craft": Ward("craft", "Artisans' Ward", 0.115, 0.44, 0.0020, True, "slate"),
    "docks": Ward("docks", "The Harbour", 0.140, 0.42, 0.0022, True, "slate"),
    "temple": Ward("temple", "Temple Quarter", 0.180, 0.32, 0.0030, True, "tile"),
    "gentry": Ward("gentry", "Gentry Row", 0.200, 0.28, 0.0034, True, "tile"),
    "toft": Ward("toft", "Garden Ward", 0.300, 0.20, 0.0042, True, "thatch"),
    "slum": Ward("slum", "The Warrens", 0.048, 0.62, 0.0009, False, "thatch"),
}


@dataclass
class Block:
    polygon: Polygon
    ward: str
    depth: float             # 0 at the square, 1 at the edge of the built area
    frontage: Optional[Tuple[Point, Point]] = None


@dataclass
class Building:
    polygon: Polygon
    ward: str
    roof: str
    storeys: int = 1


@dataclass
class Fabric:
    blocks: List[Block] = field(default_factory=list)
    buildings: List[Building] = field(default_factory=list)
    streets: List[List[Point]] = field(default_factory=list)
    ward_centres: Dict[str, Point] = field(default_factory=dict)
    districts: List[dict] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Block families. Each archetype lays its streets differently, and because the
# blocks *are* the ground between the streets, the difference is what a reader
# actually sees -- not a line colour under an identical smear of roofs.
# ---------------------------------------------------------------------------

def radial_blocks(centre: Point, radius: float, rng: np.random.Generator, *,
                  ring_count: int, spoke_count: int, wobble: float,
                  inner: float) -> Tuple[List[Polygon], List[List[Point]]]:
    """Annular sectors: a town that grew in rings about its square.

    The blocks are built in polar coordinates and are therefore exact and
    disjoint by construction -- there is no intersection test anywhere in this
    function, which is the whole point of planning the streets first.
    """
    cx, cy = centre
    # Ring radii spread with a square-root so the inner rings are tight and
    # the outer ones broad, which is how a town that grew outward ends up.
    fractions = [inner + (1.0 - inner) * ((k / ring_count) ** 0.82)
                 for k in range(ring_count + 1)]
    ring_radii = [radius * f for f in fractions]
    spoke_base = float(rng.random()) * math.tau
    spokes = [spoke_base + k * math.tau / spoke_count
              + float(rng.normal(0.0, 0.055)) for k in range(spoke_count)]
    spokes.sort()
    # A wobble per ring and per spoke, so the circuit is drawn by hand and not
    # struck with a compass. Shared down each spoke so the streets stay
    # continuous from the square to the wall.
    ring_wobble = rng.normal(0.0, wobble, (len(ring_radii), spoke_count))
    blocks: List[Polygon] = []
    streets: List[List[Point]] = []

    def ring_point(ring: int, index: int) -> Point:
        angle = spokes[index % spoke_count]
        r = ring_radii[ring] * (1.0 + float(ring_wobble[ring][index % spoke_count]))
        return (cx + r * math.cos(angle), cy + r * math.sin(angle))

    for ring in range(ring_count):
        for index in range(spoke_count):
            quad = [ring_point(ring, index), ring_point(ring, index + 1),
                    ring_point(ring + 1, index + 1), ring_point(ring + 1, index)]
            if polygon_area(quad) > 1e-9:
                blocks.append(quad)
    for ring in range(ring_count + 1):
        streets.append([ring_point(ring, index)
                        for index in range(spoke_count + 1)])
    for index in range(spoke_count):
        streets.append([ring_point(ring, index) for ring in range(ring_count + 1)])
    return blocks, streets


def grid_blocks(centre: Point, radius: float, rng: np.random.Generator, *,
                orient: float, pitch: float,
                irregularity: float) -> Tuple[List[Polygon], List[List[Point]]]:
    """Insulae: a town that was laid out rather than grown.

    The two street families are perpendicular and the blocks between them are
    rectangles, so a chartered city finally looks like one. The old drawer
    produced grid *lines* and then hung the same radial rows of houses off the
    avenues, which is why a republic and a crown march came out identical.
    """
    cx, cy = centre
    ux, uy = math.cos(orient), math.sin(orient)
    nx, ny = -uy, ux
    reach = radius * 1.25
    steps = int(reach / pitch) + 2
    # Streets are not perfectly evenly spaced even on a grid; the pitch drifts
    # a little so the insulae are not all one size.
    us = [0.0]
    for _ in range(steps):
        us.append(us[-1] + pitch * (1.0 + irregularity * float(rng.normal(0, 0.35))))
    us = [-u for u in reversed(us[1:])] + us
    vs = [0.0]
    for _ in range(steps):
        vs.append(vs[-1] + pitch * (1.0 + irregularity * float(rng.normal(0, 0.35))))
    vs = [-v for v in reversed(vs[1:])] + vs

    def to_world(u: float, v: float) -> Point:
        return (cx + ux * u + nx * v, cy + uy * u + ny * v)

    blocks: List[Polygon] = []
    for i in range(len(us) - 1):
        for j in range(len(vs) - 1):
            blocks.append([to_world(us[i], vs[j]), to_world(us[i + 1], vs[j]),
                           to_world(us[i + 1], vs[j + 1]), to_world(us[i], vs[j + 1])])
    streets: List[List[Point]] = []
    for u in us:
        streets.append([to_world(u, vs[0]), to_world(u, vs[-1])])
    for v in vs:
        streets.append([to_world(us[0], v), to_world(us[-1], v)])
    return blocks, streets


def organic_blocks(outline: Sequence[Point], rng: np.random.Generator, *,
                   target_area: float, irregularity: float,
                   bias: Optional[Point] = None) -> Tuple[
                       List[Polygon], List[List[Point]]]:
    """Blocks from recursive division: a town nobody planned.

    Cutting the whole interior again and again gives lanes that meet at odd
    angles and blocks of genuinely different sizes and shapes, which no
    parametric curve family produces. Each cut is a half-plane, so every piece
    stays convex and the pieces always tile the interior exactly.
    """
    blocks: List[Polygon] = []
    streets: List[List[Point]] = []
    stack: List[Tuple[Polygon, int]] = [(list(outline), 0)]
    while stack:
        poly, depth = stack.pop()
        area = polygon_area(poly)
        if area <= target_area or depth > 11 or len(poly) < 3:
            if area > target_area * 0.06:
                blocks.append(poly)
            continue
        # Cut across the long way, so pieces tend towards squarish rather than
        # towards slivers. The angle is jittered by the irregularity.
        index, _ = longest_edge(poly)
        ax, ay = poly[index]
        bx, by = poly[(index + 1) % len(poly)]
        # Across the long side, for the same reason ``subdivide`` does.
        along = math.atan2(by - ay, bx - ax)
        angle = along + float(rng.normal(0.0, 0.42 * irregularity))
        nx, ny = math.cos(angle), math.sin(angle)
        cx, cy = polygon_centroid(poly)
        if bias is not None and depth < 2:
            # The first cuts run through the centre of the town, so the main
            # lanes point at the square instead of wandering.
            cx = cx * 0.45 + bias[0] * 0.55
            cy = cy * 0.45 + bias[1] * 0.55
        jitter = math.sqrt(area) * float(rng.normal(0.0, 0.10 * irregularity))
        offset = nx * cx + ny * cy + jitter
        left, right = split_polygon(poly, nx, ny, offset)
        if len(left) < 3 or len(right) < 3:
            blocks.append(poly)
            continue
        seam = [p for p in left if abs(nx * p[0] + ny * p[1] - offset) < 1e-9]
        if len(seam) == 2:
            streets.append(list(seam))
        stack.append((left, depth + 1))
        stack.append((right, depth + 1))
    return blocks, streets


def terrace_blocks(outline: Sequence[Point], axis: float, pitch: float,
                   rng: np.random.Generator) -> Tuple[List[Polygon], List[List[Point]]]:
    """Level streets run across the slope. Short, offset stairs join successive levels."""
    ux, uy = math.cos(axis), math.sin(axis)
    nx, ny = -uy, ux
    levels = [nx*x + ny*y for x, y in outline]
    bottom, top = min(levels), max(levels)
    bands = max(2, round((top - bottom) / pitch))
    remainder = list(outline)
    blocks, streets = [], []

    def cut(poly, dx, dy, offset):
        lower, upper = split_polygon(poly, dx, dy, offset)
        edge = [p for p in lower if abs(dx*p[0] + dy*p[1] - offset) < 1e-9]
        if len(edge) == 2:
            streets.append(edge)
        return lower, upper

    for i in range(1, bands + 1):
        if i == bands:
            band = remainder
        else:
            level = bottom + (top - bottom)*i/bands
            band, remainder = cut(remainder, nx, ny, level)
        if len(band) < 3:
            continue
        along = [ux*x + uy*y for x, y in band]
        end = max(along)
        step = pitch * 1.9
        station = min(along) + step*rng.uniform(.45, 1.0)
        while station < end - step*.3:
            parcel, band = cut(band, ux, uy, station)
            if len(parcel) >= 3:
                blocks.append(parcel)
            station += step
        if len(band) >= 3:
            blocks.append(band)
    return blocks, streets


def strip_blocks(centre: Point, radius: float, rng: np.random.Generator, *,
                 axis: float, length: float, depth: float,
                 irregularity: float) -> Tuple[List[Polygon], List[List[Point]]]:
    """Two rows of plots facing one street: a town that is really a road.

    Most settlements on a highway or a single valley floor are this, and the
    old drawer had no way to draw one -- everything it made was a disc.
    """
    cx, cy = centre
    ux, uy = math.cos(axis), math.sin(axis)
    nx, ny = -uy, ux
    blocks: List[Polygon] = []
    pitch = depth * 1.35
    steps = max(2, int(length / pitch))
    edges = [-length / 2 + length * k / steps for k in range(steps + 1)]
    for k in range(steps):
        u0, u1 = edges[k], edges[k + 1]
        for side in (-1.0, 1.0):
            near = depth * 0.16
            far = depth * (1.0 + irregularity * float(rng.normal(0, 0.28)))
            far = max(near + depth * 0.35, far)
            corners = [
                (cx + ux * u0 + nx * side * near, cy + uy * u0 + ny * side * near),
                (cx + ux * u1 + nx * side * near, cy + uy * u1 + ny * side * near),
                (cx + ux * u1 + nx * side * far, cy + uy * u1 + ny * side * far),
                (cx + ux * u0 + nx * side * far, cy + uy * u0 + ny * side * far)]
            blocks.append(corners)
    streets = [[(cx - ux * length * 0.62, cy - uy * length * 0.62),
                (cx + ux * length * 0.62, cy + uy * length * 0.62)]]
    for k in range(1, steps):
        u = edges[k]
        streets.append([(cx + ux * u - nx * depth * 1.2, cy + uy * u - ny * depth * 1.2),
                        (cx + ux * u + nx * depth * 1.2, cy + uy * u + ny * depth * 1.2)])
    return blocks, streets


# ---------------------------------------------------------------------------
# Lots and buildings
# ---------------------------------------------------------------------------

def subdivide(block: Sequence[Point], target_area: float,
              rng: np.random.Generator, irregularity: float,
              limit: int = 9) -> List[Polygon]:
    """Cut a block into lots of roughly ``target_area``.

    Splitting across the long axis keeps lots from degenerating into slivers,
    and because each split is a half-plane the lots tile their block exactly.
    That exactness is what guarantees the buildings cannot overlap.
    """
    lots: List[Polygon] = []
    stack: List[Tuple[Polygon, int]] = [(list(block), 0)]
    while stack:
        poly, depth = stack.pop()
        if len(poly) < 3:
            continue
        area = polygon_area(poly)
        if area <= target_area or depth >= limit:
            if area > target_area * 0.12:
                lots.append(poly)
            continue
        index, _ = longest_edge(poly)
        ax, ay = poly[index]
        bx, by = poly[(index + 1) % len(poly)]
        # Cut ACROSS the long side. The cut's normal runs along that side, so
        # the cut line is perpendicular to it and a 10-by-2 block becomes two
        # 5-by-2 plots. Taking the normal perpendicular instead -- which is
        # the easy thing to write and what this did -- slices it into two
        # 10-by-1 ribbons, and after four rounds of that a town is drawn as
        # combs of parallel slivers rather than as houses.
        along = math.atan2(by - ay, bx - ax)
        cx, cy = polygon_centroid(poly)
        # Split off centre so the lots down a street are not all one width --
        # but never so far off centre that the cut shaves a sliver. A sliver
        # is below the target the moment it is made, so it stops splitting
        # and stays, and a plan full of them has no houses on it.
        left = right = None
        for attempt in range(4):
            fade = 1.0 - attempt * 0.3
            angle = along + float(
                rng.normal(0.0, 0.18 * irregularity * fade))
            nx, ny = math.cos(angle), math.sin(angle)
            jitter = math.sqrt(area) * float(rng.normal(
                0.0, (0.11 + 0.12 * irregularity) * fade))
            offset = nx * cx + ny * cy + jitter
            first, second = split_polygon(poly, nx, ny, offset)
            if len(first) < 3 or len(second) < 3:
                continue
            smaller = min(polygon_area(first), polygon_area(second))
            if smaller >= area * 0.26 or attempt == 3:
                left, right = first, second
                break
        if left is None or right is None:
            lots.append(poly)
            continue
        stack.append((left, depth + 1))
        stack.append((right, depth + 1))
    return lots


def building_in_lot(lot: Sequence[Point], ward: Ward, rng: np.random.Generator,
                    frontage: Optional[Tuple[Point, Point]] = None
                    ) -> Optional[Polygon]:
    """Fit one building inside one lot, against its frontage.

    The footprint is the lot's own bounding box in the frontage frame, pulled
    back to the ward's coverage and then trimmed to the lot. Trimming is what
    makes a corner plot read as a corner plot instead of a rectangle poking
    through its neighbour's garden, and it is also why nothing here can
    escape its lot.
    """
    lot = list(lot)
    if len(lot) < 3:
        return None
    # The setback has to be a property of the plot, not a fixed distance.
    # Held at the ward's figure it swallowed narrow plots whole: four lots in
    # five came back empty, so a town that had planned 1,431 houses drew 293
    # and read as a village with a wall round it. Scaled to the plot's own
    # inradius, a terrace on a narrow plot keeps a narrow setback and still
    # gets built.
    area = polygon_area(lot)
    perimeter = 0.0
    for index in range(len(lot)):
        x0, y0 = lot[index]
        x1, y1 = lot[(index + 1) % len(lot)]
        perimeter += math.hypot(x1 - x0, y1 - y0)
    inradius = 2.0 * area / max(perimeter, 1e-9)
    inner = shrink_polygon(lot, min(ward.setback, inradius * 0.34))
    if len(inner) < 3:
        return None
    if ward.aligned and frontage is not None:
        (fx0, fy0), (fx1, fy1) = frontage
        angle = math.atan2(fy1 - fy0, fx1 - fx0)
    else:
        index, _ = longest_edge(inner)
        ax, ay = inner[index]
        bx, by = inner[(index + 1) % len(inner)]
        angle = math.atan2(by - ay, bx - ax)
    if not ward.aligned:
        # The quarters that grew without a surveyor sit askew, and without
        # somewhere askew the surveyed quarters stop reading as surveyed.
        angle += float(rng.normal(0.0, 0.55))
    ux, uy = math.cos(angle), math.sin(angle)
    nx, ny = -uy, ux
    u0, u1, n0, n1 = oriented_extent(inner, ux, uy)
    # Coverage is taken on each axis, deeper than wide, so a plot reads as a
    # house with a yard behind it rather than a slab filling the lot.
    span_u = (u1 - u0)
    span_n = (n1 - n0)
    take_u = math.sqrt(ward.coverage) * (0.86 + 0.28 * float(rng.random()))
    take_n = ward.coverage / max(take_u, 1e-6)
    take_u = min(take_u, 0.97)
    take_n = min(take_n, 0.97)
    mid_u = (u0 + u1) * 0.5
    # Sit the building against the street rather than in the middle of the plot.
    keep_n = span_n * take_n
    front_n = n0 + keep_n * 0.5 + (span_n - keep_n) * float(rng.random()) * 0.35
    half_u = span_u * take_u * 0.5
    box = [
        (ux * (mid_u - half_u) + nx * (front_n - keep_n * 0.5),
         uy * (mid_u - half_u) + ny * (front_n - keep_n * 0.5)),
        (ux * (mid_u + half_u) + nx * (front_n - keep_n * 0.5),
         uy * (mid_u + half_u) + ny * (front_n - keep_n * 0.5)),
        (ux * (mid_u + half_u) + nx * (front_n + keep_n * 0.5),
         uy * (mid_u + half_u) + ny * (front_n + keep_n * 0.5)),
        (ux * (mid_u - half_u) + nx * (front_n + keep_n * 0.5),
         uy * (mid_u - half_u) + ny * (front_n + keep_n * 0.5)),
    ]
    clipped = clip_to_convex(box, inner)
    if len(clipped) < 3 or polygon_area(clipped) <= 0:
        return None
    return clipped


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def _block_frontage(block: Sequence[Point], centre: Point
                    ) -> Tuple[Point, Point]:
    """The block edge a lot should face: the one nearest the square."""
    cx, cy = centre
    best = None
    best_distance = float("inf")
    count = len(block)
    for index in range(count):
        a = block[index]
        b = block[(index + 1) % count]
        mid = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
        distance = math.hypot(mid[0] - cx, mid[1] - cy)
        if distance < best_distance:
            best_distance, best = distance, (a, b)
    return best if best is not None else (block[0], block[1])


def assign_wards(blocks: List[Polygon], centre: Point, radius: float, *,
                 rng: np.random.Generator, water: Optional[Sequence[Point]],
                 slum_share: float, has_temple: bool,
                 has_docks: bool) -> List[Block]:
    """Rank blocks by where they sit and give each one a ward.

    Distance from the square decides most of it -- a town is dense in the
    middle and gardens at the edge, and that gradient is most of what makes a
    plan legible. The poor quarter is grown as one contiguous cluster rather
    than sprinkled, because a warren scattered evenly through a town is not a
    warren, it is noise.
    """
    cx, cy = centre
    scored = []
    for polygon in blocks:
        bx, by = polygon_centroid(polygon)
        depth = min(1.0, math.hypot(bx - cx, by - cy) / max(radius, 1e-6))
        to_water = (distance_to_polyline(bx, by, water)
                    if water is not None and len(water) > 1 else float("inf"))
        scored.append((polygon, depth, to_water, (bx, by)))

    out: List[Block] = []
    for polygon, depth, to_water, _ in scored:
        if has_docks and to_water < radius * 0.30:
            ward = "docks"
        elif depth < 0.20:
            ward = "market"
        elif depth < 0.46:
            ward = "townhouse"
        elif depth < 0.72:
            ward = "craft"
        else:
            ward = "toft"
        out.append(Block(polygon=polygon, ward=ward, depth=depth))

    if has_temple and out:
        # One block by the square becomes the temple precinct: big plots, low
        # coverage, which reads as a walled close rather than more houses.
        inner = sorted(range(len(out)), key=lambda i: out[i].depth)
        for index in inner[2:5]:
            out[index].ward = "temple"

    if slum_share > 0 and len(out) > 8:
        # Grown outward from one seed block so the warren is a district.
        seed_index = int(rng.integers(len(out)))
        origin = polygon_centroid(out[seed_index].polygon)
        order = sorted(range(len(out)), key=lambda i: math.hypot(
            polygon_centroid(out[i].polygon)[0] - origin[0],
            polygon_centroid(out[i].polygon)[1] - origin[1]))
        wanted = int(len(out) * min(0.5, slum_share))
        for index in order[:wanted]:
            if out[index].ward not in ("temple", "docks"):
                out[index].ward = "slum"

    gentry = [index for index, block in enumerate(out)
              if block.ward == "townhouse"]
    for index in gentry[:max(1, len(gentry) // 9)]:
        out[index].ward = "gentry"
    return out


def build_fabric(*, outline: Sequence[Point], centre: Point, radius: float,
                 archetype: str, rng: np.random.Generator,
                 block_scale: float = 1.0, lot_scale: float = 1.0,
                 irregularity: float = 0.5, slum_share: float = 0.14,
                 orient: float = 0.0, axis: float = 0.0, stretch: float = 1.0,
                 keep_out: Optional[Callable[[float, float], bool]] = None,
                 water: Optional[Sequence[Point]] = None,
                 has_docks: bool = False, has_temple: bool = True,
                 districts: bool = False) -> Fabric:
    """Plan one town: streets, then blocks, then lots, then buildings."""
    area = polygon_area(outline) or (math.pi * radius * radius)
    nominal_block = area * 0.016 * max(0.25, block_scale)

    if (districts and archetype not in {"strip", "terraces"}) or archetype == "banks":
        # Voronoi half-planes partition the ground exactly. Each quarter has its
        # own street family, but no pair of quarters can claim the same building
        # plot. Local detail is an authored design inference, not surveyed history.
        cx, cy = centre
        if archetype == "banks":
            # Bisect the town at the reach closest to its centre. Each bank has
            # its own street origin; the drawn water and bridge approaches remain exact.
            start, end = min(zip(water, water[1:]), key=lambda edge:
                math.hypot((edge[0][0]+edge[1][0])/2-cx, (edge[0][1]+edge[1][1])/2-cy))
            mx, my = (start[0]+end[0])/2, (start[1]+end[1])/2
            bearing = math.atan2(end[1]-start[1], end[0]-start[0])
            dx, dy = -math.sin(bearing)*radius*.4, math.cos(bearing)*radius*.4
            seeds = [(mx-dx, my-dy), (mx+dx, my+dy)]
            families = ["organic", "grid"]
            labels = ["Old quarter", "Merchant quarter"]
        else:
            seeds = [(cx-radius*.32, cy-radius*.18),
                     (cx+radius*.34, cy-radius*.14), (cx, cy+radius*.36)]
            families = [archetype, "organic", "grid" if archetype != "grid" else "rings"]
            labels = ["Old quarter", "Merchant quarter", "New quarter"]
        result = Fabric()
        for index, point in enumerate(seeds):
            cell = list(outline)
            for other in seeds:
                if other == point:
                    continue
                nx, ny = other[0]-point[0], other[1]-point[1]
                offset = (other[0]**2+other[1]**2-point[0]**2-point[1]**2)/2
                cell = clip_halfplane(cell, nx, ny, offset)
            if len(cell) < 3:
                continue
            middle = polygon_centroid(cell)
            reach = max(math.hypot(x-middle[0], y-middle[1]) for x,y in cell)
            local = build_fabric(outline=cell, centre=middle, radius=reach,
                archetype=families[index], rng=rng, block_scale=block_scale*1.7,
                lot_scale=lot_scale, irregularity=irregularity,
                slum_share=slum_share, orient=orient+index*.18, axis=axis,
                keep_out=keep_out, water=water, has_docks=has_docks,
                has_temple=has_temple)
            result.blocks.extend(local.blocks)
            result.buildings.extend(local.buildings)
            result.streets.extend(local.streets)
            result.districts.append({"name":labels[index], "centre":middle,
                "pattern":families[index], "polygon":cell, "streets":local.streets})
        for key in WARDS:
            members = [polygon_centroid(b.polygon) for b in result.blocks if b.ward == key]
            if members:
                result.ward_centres[key] = (sum(p[0] for p in members)/len(members),
                                           sum(p[1] for p in members)/len(members))
        return result

    if archetype == "grid":
        blocks, streets = grid_blocks(
            centre, radius, rng, orient=orient,
            pitch=math.sqrt(nominal_block) * 1.18, irregularity=irregularity)
    elif archetype == "rings":
        blocks, streets = radial_blocks(
            centre, radius, rng,
            ring_count=max(3, int(round(radius / math.sqrt(nominal_block) * 0.95))),
            spoke_count=max(7, int(round(math.tau * radius
                                         / math.sqrt(nominal_block) * 0.55))),
            wobble=0.035 + 0.05 * irregularity, inner=0.16)
    elif archetype == "terraces":
        blocks, streets = terrace_blocks(outline, axis, math.sqrt(nominal_block)*.75, rng)
    elif archetype == "strip":
        # The rows are sized off the town's own outline, not off a block
        # formula, so a street town fills its plot instead of leaving a
        # walled oval with a ribbon of houses down the middle of it.
        blocks, streets = strip_blocks(
            centre, radius, rng, axis=axis,
            length=radius * max(stretch, 1.0) * 1.85,
            depth=radius / max(stretch, 1.0) * 0.78,
            irregularity=irregularity)
    else:
        blocks, streets = organic_blocks(
            outline, rng, target_area=nominal_block,
            irregularity=irregularity, bias=centre)

    # Trim to the buildable ground. The outline is the town's edge; keep_out
    # covers the square, the water, the citadel yard and anything else that is
    # not housing. Blocks are trimmed rather than rejected so the built edge
    # follows the wall instead of stopping a block short of it.
    kept: List[Polygon] = []
    for polygon in blocks:
        trimmed = clip_to_convex(polygon, outline) if archetype != "organic" \
            else polygon
        if len(trimmed) < 3:
            continue
        if polygon_area(trimmed) < nominal_block * 0.05:
            continue
        bx, by = polygon_centroid(trimmed)
        if keep_out is not None and keep_out(bx, by):
            continue
        kept.append(trimmed)

    placed = assign_wards(kept, centre, radius, rng=rng, water=water,
                          slum_share=slum_share, has_temple=has_temple,
                          has_docks=has_docks)

    fabric = Fabric(blocks=placed, streets=streets)
    for block in placed:
        ward = WARDS[block.ward]
        block.frontage = _block_frontage(block.polygon, centre)
        # ``lot_area`` is a share of a block, not of the town: a townhouse
        # block holds about fourteen plots and a garden ward about four.
        target = nominal_block * ward.lot_area * max(0.3, lot_scale)
        for lot in subdivide(block.polygon, target, rng, irregularity):
            if keep_out is not None:
                lx, ly = polygon_centroid(lot)
                if keep_out(lx, ly):
                    continue
            footprint = building_in_lot(lot, ward, rng, block.frontage)
            if footprint is None:
                continue
            fabric.buildings.append(Building(
                polygon=footprint, ward=block.ward, roof=ward.roof,
                storeys=1 + int(block.depth < 0.35) + int(ward.key == "gentry")))
    for key in WARDS:
        members = [polygon_centroid(b.polygon) for b in placed if b.ward == key]
        if members:
            fabric.ward_centres[key] = (
                sum(p[0] for p in members) / len(members),
                sum(p[1] for p in members) / len(members))
    return fabric
