"""The coasts the sea built, drawn at a finer map's own scale.

The world builds barrier islands, lagoons, spits, reefs, cays and atolls
(world/coastal_deposits.py), but at 26.6 km a cell most of them are saved as
densities on its shore and shelf cells, and only the biggest systems as
cells. A child map or an HD region with cells of a few kilometres draws them
from those fields (world/regional_coasts.py calls :func:`build`):

* **Built cells stay as built.** A parent barrier, spit or atoll island cell
  is land on the finer map at the world's own low height, a lagoon cell
  water at its depth, an inlet open water; each fine cell takes the built
  kind of the parent cell nearest it in the bilinear sense, so the chain is
  drawn as one rounded shape rather than as squares.
* **Barriers.** Where a shore's ``barrier_density`` is at least
  :data:`BARRIER_MIN`, a strip :data:`BARRIER_WIDTH_KM` wide stands
  :data:`LAGOON_KM` off the finer coast (both by density, at least one fine
  cell of lagoon), in water no deeper than the world's
  :data:`world.coastal_deposits.BARRIER_SEAWARD_DEPTH_M`, +1 to +3 m; the
  water behind it is the lagoon (-2 to -5 m). Each strip is cut by an inlet
  every 50-100 km along it. Distances off the coast are taken in cells of
  the map's mean cell size (east-west and north-south alike).
* **Every lagoon reaches the open sea.** All the water laid here (lagoons,
  inlets, an atoll's) is joined to the sea under the parent's open sea, or
  the map's edge, by its cheapest way: through the sea, else through a
  barrier (a new inlet), else through a cell or two of the generated coast
  where it pinched the water off. The sea on that way is held at its depth
  with the lagoon, so putting the parent's means back cannot lift a dam
  across it. Water whose only way out is a canal through the land (a pool
  the generated coast closed) or past a lake is not called a lagoon; a
  lagoon the world built takes any way there is.
* **Spits.** The world does not save its drift, only where a spit belongs
  (``spit_density`` at a corner of the coast the drift runs off). A spit
  starts at the finer coast's land nearest that corner and runs on away
  from the land behind it (the centroid of the parent land around the
  corner) for :data:`SPIT_KM` by density, while the water stays shallow.
* **Reefs** are a seabed class, not new ground: ``fringing`` reefs are the
  sea within :data:`FRINGING_KM` of the finer coast where the world saved
  one, ``barrier`` reefs the outer edge of their field (the water behind
  is the reef's lagoon), ``bank`` reefs patches of their field in
  proportion to its density, and an atoll's reef a ring
  :data:`ATOLL_RADIUS_SHARE` of the parent cell across its middle, with its
  lagoon inside. An atoll island the world built is drawn as a ring of land
  round a lagoon with one pass to the sea.
* **Cays** are single fine cells raised on the barrier and bank reefs in
  proportion to ``cay_density`` (and motus on an atoll's ring).

A spit, cay or barrier is drawn at least one fine cell wide, a map's
cartographic exaggeration, where it covers :data:`DRAW_SHARE` of a fine
cell: an 8x map of the Full grid (3.3 km cells) draws a 1 km spit as a line
of single cells, a 4x map (6.7 km) leaves it to the finer maps. A parent sea
cell keeps more than half its fine cells as water (:data:`MAX_SEA_BLOCK_LAND`).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import numpy as np

from . import downscale as ds
from .coastal_deposits import BARRIER_SEAWARD_DEPTH_M, LAGOON_DEPTH_M
from .regional_refinement_geometry import _neighbourhood

#: The saved fields this module reads (world/coastal_deposits.py FIELDS).
FIELDS = ("coastal_deposit_kind", "barrier_density", "spit_density", "reef_kind",
          "reef_density", "cay_density")

#: Least barrier density drawn as a strip.
BARRIER_MIN = 0.3
#: A barrier island's width and its lagoon's, km, from density 0 to 1
#: (barrier islands are about 0.5-5 km wide, their lagoons 1-20 km).
BARRIER_WIDTH_KM = (1.0, 3.0)
LAGOON_KM = (1.5, 8.0)
#: A barrier's crest, metres above the sea, from density 0 to 1.
BARRIER_HEIGHT_M = (1.0, 3.0)
#: Inlets along a barrier: one every so many km (drawn per strip).
INLET_SPACING_KM = (50.0, 100.0)
#: Least spit density drawn, its length from density 0 to 1, its width and
#: crest, and how deep the water it runs out over may be.
SPIT_MIN = 0.3
SPIT_KM = (4.0, 20.0)
SPIT_WIDTH_KM = 1.0
SPIT_HEIGHT_M = 1.5
#: A fringing reef's reach off the coast, km.
FRINGING_KM = 1.5
#: The most of a fringing reef's and a bank's field the reef itself covers,
#: at a reef density of 1: a bank is reefs among sand and channels.
FRINGING_COVER = 0.9
BANK_COVER = 0.55
#: Reefs grow no deeper than this, m.
REEF_FLOOR_M = 50.0
#: An atoll's ring: radius as a share of the parent cell, and its width, km.
ATOLL_RADIUS_SHARE = 0.35
ATOLL_RING_KM = 2.0
#: A built atoll island: its ring of land between these shares of the
#: parent cell from the middle, round its lagoon.
ATOLL_ISLAND_SHARES = (0.25, 0.56)
ATOLL_ISLAND_HEIGHT_M = 2.0
#: Cays and motus: their size, km, the share of reef they take at a cay
#: density of 1, and their crest.
CAY_KM = 1.0
CAY_SHARE = 0.08
MOTU_SHARE = 0.25
CAY_HEIGHT_M = 1.5
#: Most of a parent sea cell's fine cells that may be land: fewer than
#: half, so the parent's sea is still sea at its own scale.
MAX_SEA_BLOCK_LAND = 0.49
#: Least share of a fine cell a spit, a cay or a barrier must cover to be
#: drawn; it is drawn a whole cell wide. At half a cell (the coast forms'
#: ``COVER_SHARE``) a 1 km spit or cay waited for a 16x map, so an 8x map of
#: a reef coast drew none; at a quarter an 8x map draws them, still one cell
#: across, and a 4x map does not.
DRAW_SHARE = 0.25
#: A way from a lagoon to the open sea pays one per cell of sea it crosses
#: and, per cell it opens, a raised cell (a new inlet) one :data:`_CUT`, the
#: coast's generated ground two (four under the parent's land). A way that
#: would open more than :data:`MAX_CUT` of them (a canal through the land
#: to a pool the generated coast closed) is not taken: that water is not a
#: lagoon.
_CUT = 100_000
MAX_CUT = 4
#: Own noise stream, so a world's deposits move nothing else.
SEED_SALT = 0xDE9_051F

#: Codes in a finer map's ``coast_kind`` (after world/regional_coasts.KINDS).
KINDS = {"barrier": 4, "lagoon": 5, "inlet": 6, "spit": 7, "cay": 8, "atoll_island": 9,
         "fringing_reef": 10, "barrier_reef": 11, "reef_lagoon": 12, "bank_reef": 13,
         "atoll_reef": 14}


@dataclass
class Deposits:
    raised: np.ndarray
    top: np.ndarray
    water: np.ndarray
    floor: np.ndarray
    kind: np.ndarray
    report: Dict[str, Any] = field(default_factory=dict)


def build(z, land, coarse, coarse_z, coarse_land, factor, *, sea_level, dy_km, dx_km,
          keep_sea, protected, avoid, rng) -> Optional[Deposits]:
    """The deposits on ``z`` (fine ground, ``land`` its land), or None.

    ``avoid`` is water the coast forms already drew (fjords and drowned
    valleys), which nothing here is laid on.
    """
    if not any(name in coarse for name in FIELDS):
        return None
    shape = z.shape
    rows, cols = coarse_land.shape
    dx_km = np.asarray(dx_km, dtype=float)
    cell_rows = np.sqrt(float(dy_km) * dx_km)[:, None] * np.ones((1, shape[1]))
    cell_km = float(np.median(cell_rows))
    parent_km = cell_km * factor
    import cv2
    distance = cv2.distanceTransform((~land).astype(np.uint8), cv2.DIST_L2, 5) * cell_km
    near_protected = _neighbourhood(protected, np.max)
    open_sea = ~land & ~avoid & ~near_protected
    parent_sea = ds._expand(~coarse_land, factor).astype(bool)
    # Reef patches a parent cell across and smaller, so a bank is drawn as
    # reefs among channels rather than as speckle.
    uniform = _uniform(ds._fbm(rng, shape, octaves=3, start=max(rows, cols)))
    uniform_cays = _uniform(ds._fbm(rng, shape, octaves=2, start=4 * max(rows, cols)))
    depth = sea_level - z

    raised = np.zeros(shape, dtype=bool)
    top = np.full(shape, -np.inf)
    water = np.zeros(shape, dtype=bool)
    floor = np.full(shape, np.inf)
    kind = np.zeros(shape, dtype=np.int8)
    priority = np.zeros(shape, dtype=np.int8)
    report: Dict[str, Any] = {}

    def lift(mask, height, code, rank):
        nonlocal raised, top
        mask = mask & ~raised & ~water
        raised |= mask
        top = np.where(mask, sea_level + height, top)
        kind[mask] = code
        priority[mask] = rank

    def sink(mask, depth_m, code):
        nonlocal water, floor
        mask = mask & ~raised & ~water
        water |= mask
        floor = np.where(mask, depth_m, floor)
        kind[mask] = code

    # -- the cells the world built ------------------------------------------
    built = coarse.get("coastal_deposit_kind")
    built_zone = np.zeros(shape, dtype=bool)
    if built is not None and np.any(built > 0):
        built = np.asarray(built).astype(np.int64)
        on_land = ds._bilinear(np.isin(built, (1, 4)).astype(float), factor)
        lagoon = ds._bilinear((built == 2).astype(float), factor)
        inlet = ds._bilinear((built == 3).astype(float), factor)
        height = np.clip(ds._bilinear(coarse_z, factor) - sea_level, *BARRIER_HEIGHT_M)
        sink((inlet >= 0.3) & (inlet >= on_land) & ~protected,
             sea_level - LAGOON_DEPTH_M[1], KINDS["inlet"])
        lift((on_land >= 0.3) & (on_land >= lagoon) & ~protected, height, KINDS["barrier"], 4)
        sink((lagoon >= 0.3) & ~protected,
             sea_level - np.clip(depth, *LAGOON_DEPTH_M), KINDS["lagoon"])
        report["built_cells_kept"] = int((built > 0).sum())
        for row, col in zip(*np.nonzero(built == 5)):
            outer_reef = _atoll_island(int(row), int(col), factor, parent_km, dy_km, dx_km,
                                       sea_level, shape, z, lift, sink)
            kind[outer_reef & ~land & ~raised & ~water & (kind == 0)] = KINDS["atoll_reef"]
        built_zone = ds._expand(_neighbourhood(built > 0, np.max), factor).astype(bool)
    built_water = water.copy()

    # -- spits past the corners ----------------------------------------------
    density = coarse.get("spit_density")
    spits = 0
    if density is not None and SPIT_WIDTH_KM >= DRAW_SHARE * cell_km:
        built_c = np.zeros(coarse_land.shape, bool) if built is None else built > 0
        shore = land & _neighbourhood(~land, np.max)
        for row, col in zip(*np.nonzero(~coarse_land & (density >= SPIT_MIN) & ~built_c)):
            cells = _spit(int(row), int(col), float(density[row, col]), coarse_land, factor,
                          shore, land, open_sea, depth, dy_km, dx_km, cell_km)
            if cells is not None and cells.any():
                lift(cells, SPIT_HEIGHT_M, KINDS["spit"], 2)
                spits += 1
    report["spits"] = spits

    # -- barrier islands and their lagoons -----------------------------------
    density = coarse.get("barrier_density")
    if density is not None:
        strength = np.clip(ds._bilinear(_onto_land(density, coarse_land), factor), 0.0, 1.0)
        width = BARRIER_WIDTH_KM[0] + (BARRIER_WIDTH_KM[1] - BARRIER_WIDTH_KM[0]) * strength
        start = np.maximum(LAGOON_KM[0] + (LAGOON_KM[1] - LAGOON_KM[0]) * strength,
                           1.9 * cell_rows)
        # Offshore in the parent's own sea cells: the parent's land stays land.
        zone = ((strength >= BARRIER_MIN) & (width >= DRAW_SHARE * cell_rows)
                & open_sea & ~built_zone & parent_sea)
        strip = (zone & (distance >= start) & (distance < start + np.maximum(width, cell_rows))
                 & (depth <= BARRIER_SEAWARD_DEPTH_M))
        inlets, lengths = _inlets(strip, cell_km, rng)
        if lengths:
            report["barrier_strip_km"] = sorted(round(v, 1) for v in lengths)[::-1][:12]
        behind = strip.copy()
        for _ in range(int(math.ceil(float(np.max(start, initial=0.0)) / cell_km)) + 1):
            behind = _neighbourhood(behind, np.max)
        lift(strip & ~inlets, BARRIER_HEIGHT_M[0]
             + (BARRIER_HEIGHT_M[1] - BARRIER_HEIGHT_M[0]) * strength, KINDS["barrier"], 3)
        sink(inlets, sea_level - LAGOON_DEPTH_M[1], KINDS["inlet"])
        sink(zone & behind & (distance < start),
             sea_level - np.clip(depth, *LAGOON_DEPTH_M), KINDS["lagoon"])

    # -- reefs, atolls and cays ------------------------------------------------
    reef = coarse.get("reef_kind")
    if reef is not None and np.any(reef > 0):
        reef = np.asarray(reef).astype(np.int64)
        cover = np.clip(ds._bilinear(_onto_land(coarse.get("reef_density", (reef > 0) * 1.0),
                                                coarse_land), factor), 0.0, 1.0)
        seabed = ~land & ~raised & ~water & ~avoid & (depth <= REEF_FLOOR_M) & (depth > 0.0)

        def field_of(code):
            return ds._bilinear(_onto_land((reef == code).astype(float), coarse_land),
                                factor) >= 0.5

        def chance(code, share):
            # Each reef field's cover, fading across its edge rather than
            # stopping at the parent cells' sides.
            return share * cover * np.clip(ds._bilinear(
                _onto_land((reef == code).astype(float), coarse_land), factor), 0.0, 1.0)

        fringing = seabed & (distance <= max(FRINGING_KM, 1.01 * cell_km)) \
            & (uniform < chance(1, FRINGING_COVER))
        kind[fringing] = KINDS["fringing_reef"]
        barrier_field = seabed & (ds._bilinear((reef == 2).astype(float), factor) >= 0.5)
        crest = barrier_field & _seaward_edge(barrier_field, land | raised, distance)
        kind[barrier_field & ~crest] = KINDS["reef_lagoon"]
        kind[crest] = KINDS["barrier_reef"]
        banks = seabed & (uniform < chance(3, BANK_COVER))
        kind[banks] = KINDS["bank_reef"]
        rings = 0
        for row, col in zip(*np.nonzero((reef == 4) & ~coarse_land)):
            ring, inside = _atoll_ring(int(row), int(col), factor, parent_km, cell_km,
                                       dy_km, dx_km, shape)
            ring &= ~land & ~raised & ~water
            kind[ring] = KINDS["atoll_reef"]
            kind[inside & ~land & ~raised & ~water & (kind == 0)] = KINDS["reef_lagoon"]
            if CAY_KM >= DRAW_SHARE * cell_km:
                lift(ring & (uniform_cays > 1.0 - MOTU_SHARE), CAY_HEIGHT_M, KINDS["cay"], 1)
            rings += 1
        report["atoll_rings"] = rings
        cays = coarse.get("cay_density")
        if cays is not None and CAY_KM >= DRAW_SHARE * cell_km:
            share = np.clip(ds._bilinear(cays, factor), 0.0, 1.0) * CAY_SHARE
            lift(np.isin(kind, (KINDS["barrier_reef"], KINDS["bank_reef"]))
                 & (uniform_cays > 1.0 - share), CAY_HEIGHT_M, KINDS["cay"], 1)

    raised = _keep_parent_sea(raised, land, coarse_land, factor, priority)
    kind = np.where(np.isin(kind, (KINDS["barrier"], KINDS["spit"], KINDS["cay"],
                                   KINDS["atoll_island"])) & ~raised, 0, kind).astype(np.int8)
    interior = ds._expand(_neighbourhood(coarse_land, np.min), factor).astype(bool)
    opened, channel, stranded = _open_lagoons(raised, land, water, keep_sea, interior,
                                              parent_sea, near_protected, built_water)
    # Water with no short way to the sea is not a lagoon: ground sunk here
    # goes back, and a pool the generated coast closed stays as laid.
    kind[stranded] = 0
    water &= ~(stranded & land)
    raised &= ~opened
    kind[opened] = KINDS["inlet"]
    water |= opened
    floor = np.where(opened, sea_level - LAGOON_DEPTH_M[1], floor)
    # The sea on each way out is held at its own depth.
    water |= channel
    floor = np.where(channel, np.minimum(z, sea_level), floor)
    if not raised.any() and not water.any() and not kind.any():
        return None
    for name, code in KINDS.items():
        cells = int((kind == code).sum())
        if cells:
            report[f"{name}_cells"] = cells
    if (kind == KINDS["barrier"]).any():
        report["barrier_islands"] = int(cv2.connectedComponents(
            (kind == KINDS["barrier"]).astype(np.uint8), connectivity=8)[0] - 1)
    if (kind == KINDS["inlet"]).any():
        report["inlets"] = int(cv2.connectedComponents(
            (kind == KINDS["inlet"]).astype(np.uint8), connectivity=8)[0] - 1)
    return Deposits(raised=raised, top=np.where(raised, top, -np.inf), water=water,
                    floor=np.where(water, floor, np.inf), kind=kind, report=report)


def _uniform(noise):
    """Noise ranked onto 0..1, so a share of it is a share of the cells."""
    flat = noise.ravel()
    out = np.empty(flat.size)
    out[np.argsort(flat, kind="stable")] = (np.arange(flat.size) + 0.5) / flat.size
    return out.reshape(noise.shape)


def _onto_land(values, coarse_land):
    """A field saved on sea cells, carried onto the land beside them, so the
    fine cells at the shore read it at its full value."""
    values = np.asarray(values, dtype=float)
    sea_only = np.where(coarse_land, 0.0, values)
    return np.where(coarse_land, _neighbourhood(sea_only, np.max), values)


def _inlets(strip, cell_km, rng):
    """Cells of each barrier strip left open every 50-100 km along it, and
    each strip's length (its longest run of steps)."""
    out = np.zeros(strip.shape, dtype=bool)
    lengths = []
    if not strip.any():
        return out, lengths
    import cv2
    count, labels = cv2.connectedComponents(strip.astype(np.uint8), connectivity=8)
    height, width = strip.shape
    for label in range(1, count):
        cells = np.flatnonzero(labels.ravel() == label)
        spacing = float(rng.uniform(*INLET_SPACING_KM))
        member = set(cells.tolist())
        end = _farthest(int(cells[0]), member, width)[0]
        far, along = _farthest(end, member, width)
        lengths.append((along[far] + 1) * cell_km)
        if lengths[-1] < spacing:
            continue
        for cell, steps in along.items():
            position = steps * cell_km - 0.5 * spacing
            if position >= 0.0 and position % spacing < cell_km:
                out.flat[cell] = True
    return out, lengths


def _farthest(start, member, width):
    """Breadth-first steps from ``start`` over ``member``: the farthest cell
    and every cell's steps."""
    steps = {start: 0}
    queue = deque([start])
    last = start
    while queue:
        cell = queue.popleft()
        last = cell
        row, col = divmod(cell, width)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                other = (row + dr) * width + (col + dc)
                if (dr or dc) and 0 <= col + dc < width and other in member and other not in steps:
                    steps[other] = steps[cell] + 1
                    queue.append(other)
    return last, steps


def _spit(row, col, density, coarse_land, factor, shore, land, open_sea, depth,
          dy_km, dx_km, cell_km):
    """The fine cells of the spit at parent sea cell (row, col), or None."""
    rows, cols = coarse_land.shape
    r0, r1 = max(row - 2, 0), min(row + 3, rows)
    c0, c1 = max(col - 2, 0), min(col + 3, cols)
    ground = np.argwhere(coarse_land[r0:r1, c0:c1])
    if not ground.size:
        return None
    # From the land behind the corner out through it (east, north in km).
    behind = ground.mean(axis=0) + (r0 - row, c0 - col)
    fine_row = row * factor + factor // 2
    east = -behind[1] * float(dx_km[min(fine_row, len(dx_km) - 1)]) * factor
    north = behind[0] * float(dy_km) * factor
    norm = math.hypot(east, north)
    if norm <= 1e-9:
        return None
    east, north = east / norm, north / norm
    # Its root: the finer coast's land nearest the corner.
    fr0, fr1 = max((row - 1) * factor, 0), min((row + 2) * factor, land.shape[0])
    fc0, fc1 = max((col - 1) * factor, 0), min((col + 2) * factor, land.shape[1])
    roots = np.argwhere(shore[fr0:fr1, fc0:fc1])
    if not roots.size:
        return None
    roots = roots + (fr0, fc0)
    centre = np.array([row * factor + factor / 2.0, col * factor + factor / 2.0])
    root = roots[int(np.argmin(((roots - centre) ** 2).sum(axis=1)))]
    cells = np.zeros(land.shape, dtype=bool)
    length = SPIT_KM[0] + (SPIT_KM[1] - SPIT_KM[0]) * density
    left = False
    step = 0.5 * cell_km
    for k in range(1, int(length / step) + 1):
        r = int(round(root[0] - north * k * step / float(dy_km)))
        c = int(round(root[1] + east * k * step / float(dx_km[min(max(r, 0), len(dx_km) - 1)])))
        if not (0 <= r < land.shape[0] and 0 <= c < land.shape[1]):
            break
        if land[r, c]:
            if left:
                break
            continue
        if not open_sea[r, c] or depth[r, c] > BARRIER_SEAWARD_DEPTH_M:
            break
        left = True
        cells[r, c] = True
    return cells


def _seaward_edge(field, ground, distance):
    """Cells of ``field`` beside water outside it that lies farther from
    the ground: the field's outer edge."""
    outer = ~field & ~ground
    padded_outer = np.pad(outer, 1, constant_values=False)
    padded_distance = np.pad(distance, 1, mode="edge")
    height, width = field.shape
    edge = np.zeros(field.shape, dtype=bool)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if not (dr or dc):
                continue
            window = (slice(1 + dr, 1 + dr + height), slice(1 + dc, 1 + dc + width))
            edge |= padded_outer[window] & (padded_distance[window] > distance)
    return field & edge


def _ring_geometry(row, col, factor, dy_km, dx_km, shape):
    centre_r = row * factor + factor / 2.0 - 0.5
    centre_c = col * factor + factor / 2.0 - 0.5
    reach = 2 * factor
    r0, r1 = max(int(centre_r) - reach, 0), min(int(centre_r) + reach + 2, shape[0])
    c0, c1 = max(int(centre_c) - reach, 0), min(int(centre_c) + reach + 2, shape[1])
    rr, cc = np.mgrid[r0:r1, c0:c1]
    dx = np.asarray(dx_km, dtype=float)[rr]
    rho = np.hypot((rr - centre_r) * float(dy_km), (cc - centre_c) * dx)
    return (slice(r0, r1), slice(c0, c1)), rho, rr, cc, centre_r, centre_c


def _atoll_ring(row, col, factor, parent_km, cell_km, dy_km, dx_km, shape):
    """The reef ring of an atoll on parent cell (row, col), and its lagoon."""
    window, rho, *_ = _ring_geometry(row, col, factor, dy_km, dx_km, shape)
    radius = ATOLL_RADIUS_SHARE * parent_km
    half = 0.5 * max(ATOLL_RING_KM, cell_km)
    ring = np.zeros(shape, dtype=bool)
    inside = np.zeros(shape, dtype=bool)
    ring[window] = np.abs(rho - radius) <= half
    inside[window] = rho < radius - half
    return ring, inside


def _atoll_island(row, col, factor, parent_km, dy_km, dx_km, sea_level, shape, ground, lift,
                  sink):
    """An atoll island the world built: a ring of land round its lagoon, with
    one pass to the west, and reef flat on the rest of its cell. Returns the
    reef ring just outside it."""
    window, rho, rr, cc, centre_r, centre_c = _ring_geometry(row, col, factor, dy_km, dx_km,
                                                             shape)
    inner, outer = (share * parent_km for share in ATOLL_ISLAND_SHARES)

    def full(values):
        out = np.zeros(shape, dtype=bool)
        out[window] = values
        return out

    ring = full((rho >= inner) & (rho <= outer))
    lagoon = full(rho < inner)
    gap = full((np.abs(rr - centre_r) <= 0.5) & (cc < centre_c) & (rho <= outer))
    block = np.zeros(shape, dtype=bool)
    block[row * factor:(row + 1) * factor, col * factor:(col + 1) * factor] = True
    sink(gap & (ring | lagoon), sea_level - LAGOON_DEPTH_M[1], KINDS["inlet"])
    lift(ring, ATOLL_ISLAND_HEIGHT_M, KINDS["atoll_island"], 4)
    sink(lagoon, sea_level - LAGOON_DEPTH_M[1], KINDS["reef_lagoon"])
    # Outside the ring its own cell is the reef flat: what the generated
    # ground left as land there goes under the sea.
    sink(block & ~ring & ~lagoon & (ground > sea_level), sea_level - LAGOON_DEPTH_M[0],
         KINDS["atoll_reef"])
    return full((rho > outer) & (rho <= outer + ATOLL_RING_KM))


def _keep_parent_sea(raised, land, coarse_land, factor, priority):
    """At most :data:`MAX_SEA_BLOCK_LAND` of a parent sea cell's fine cells
    land: the built and the barrier cells stay, cays go first."""
    if not raised.any():
        return raised
    rows, cols = coarse_land.shape
    blocks = lambda values: values.reshape(rows, factor, cols, factor).sum(axis=(1, 3))
    ceiling = int(MAX_SEA_BLOCK_LAND * factor * factor)
    after = blocks((land | raised).astype(np.int64))
    over = ~coarse_land & (after > ceiling)
    if not over.any():
        return raised
    budget = np.maximum(ceiling - blocks(land.astype(np.int64)), 0).ravel()
    block_of = ((np.arange(raised.shape[0])[:, None] // factor) * cols
                + (np.arange(raised.shape[1])[None, :] // factor)).ravel()
    cells = np.flatnonzero(raised.ravel() & over.ravel()[block_of])
    cells = cells[np.lexsort((-priority.ravel()[cells], block_of[cells]))]
    owner = block_of[cells]
    rank = np.arange(cells.size) - np.searchsorted(owner, owner, side="left")
    out = raised.copy().ravel()
    out[cells[rank >= budget[owner]]] = False
    return out.reshape(raised.shape)


def _open_lagoons(raised, land, water, keep_sea, interior, parent_sea, near_protected, built):
    """Join every stretch of water the deposits laid to the open sea (the sea
    under the parent's open sea, or the map's edge) by its cheapest way
    there: through the sea, else through a raised cell, else through the
    coast's generated ground (dearer under the parent's land), never across
    the parent's interior land or beside a lake.

    Returns the raised and ground cells to open as inlets, the sea cells on
    each way (held at their own depth, so putting the parent's means back
    cannot lift them into a dam), and the deposit water with no way out
    short of :data:`MAX_CUT` (a stretch with ``built`` water, the world's own
    lagoon, takes any way there is).
    A stretch is a run of ``water`` joined side to side, and a way runs side
    to side, so a lagoon reaches the sea whether water meeting only at a
    corner is read as joined or not.
    """
    import cv2
    import heapq
    shape = raised.shape
    empty = np.zeros(shape, dtype=bool)
    if not water.any():
        return empty, empty, empty
    blocked = (land & ~water) | raised
    edge = np.zeros(shape, dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    seed = ~blocked & (keep_sea | edge)
    step = np.where(~blocked, 1, _CUT * np.where(raised, 1, np.where(parent_sea, 2, 4)))
    step = np.where(interior | (blocked & near_protected) | seed, 0, step).ravel().tolist()
    # Cheapest cost to the open sea, and the next cell on the way there.
    height, width = shape
    unreached = np.iinfo(np.int64).max
    best = np.where(seed.ravel(), 0, unreached).tolist()
    toward = [-1] * (height * width)
    border = seed & _neighbourhood(~seed & ~interior, np.max)
    heap = [(0, int(cell)) for cell in np.flatnonzero(border)]
    # Past the dearest way a laid lagoon may take, only the world's own
    # lagoons need the search to go on.
    ceiling = unreached - 1 if (water & built).any() else (MAX_CUT + 1) * _CUT
    while heap:
        cost, cell = heapq.heappop(heap)
        if cost > best[cell]:
            continue
        row, col = divmod(cell, width)
        for r, c in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
            if not (0 <= r < height and 0 <= c < width):
                continue
            other = r * width + c
            price = step[other]
            if price and cost + price < min(best[other], ceiling):
                best[other] = cost + price
                toward[other] = cell
                heapq.heappush(heap, (cost + price, other))
    best = np.asarray(best, dtype=np.int64)
    opened = empty.copy().ravel()
    channel = empty.copy().ravel()
    stranded = empty.copy().ravel()
    count, labels = cv2.connectedComponents(water.astype(np.uint8), connectivity=4)
    flat = labels.ravel()
    order = np.argsort(flat, kind="stable")
    starts = np.searchsorted(flat[order], np.arange(count + 1))
    blocked_flat = blocked.ravel()
    seed_flat = seed.ravel()
    built_flat = built.ravel()
    for label in range(1, count):
        cells = order[starts[label]:starts[label + 1]]
        cell = int(cells[np.argmin(best[cells])])
        if best[cell] == unreached or (best[cell] >= (MAX_CUT + 1) * _CUT
                                       and not built_flat[cells].any()):
            stranded[cells] = True
            continue
        while not seed_flat[cell]:
            if blocked_flat[cell]:
                opened[cell] = True
            else:
                channel[cell] = True
            cell = toward[cell]
    channel &= ~water.ravel()
    return opened.reshape(shape), channel.reshape(shape), stranded.reshape(shape)
