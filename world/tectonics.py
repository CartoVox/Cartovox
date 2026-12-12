"""
Plate tectonics: the layer everything else obeys.

Pipeline
  1. Scatter plate seeds on the sphere, grow noise-warped spherical Voronoi
     cells from them -> irregular plates.
  2. Give every plate a crust type, an age, and an Euler pole + angular rate.
  3. Read the relative velocity across every plate boundary and classify each
     boundary cell: collision, subduction, island arc, rift, ridge, transform.
  4. Turn those classes into relief with distance-decayed profiles, plus
     thermal subsidence of the seafloor away from ridges.
  5. Drift hotspot chains across the moving plates.
  6. Solve for the sea level that hits the target land fraction.
"""

import copy
import dataclasses

import numpy as np

from . import disc_shape, tectonic_math
from .sphere import (Grid, Noise3D, ground_offsets_km, jump_flood_distance,
                     smoothstep)

# Boundary classes
NONE, COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM = range(7)

# Spreading systems organize the whole planet, independently of its output
# raster. Reuse the fast search grid; do not make every card a larger solve.
MOTION_REFERENCE_SHAPE = (240, 120)

# Earth has roughly 40% continental crust and 29% dry land: the surplus is
# continental shelf, drowned but still continent. A world needs at least this
# ratio or its "land" is exposed ocean floor.
CRUST_TO_LAND = 1.35
#: Memory the craton search may keep its lobes' distance planes in
#: (``build_cratons``): all of a Quick world's, about half of a Full one's.
CRATON_DISTANCE_CACHE_BYTES = 256 * 1024 ** 2
#: A requested land share at or above this is a planet with no ocean at all.
DRY_WORLD_LAND_FRACTION = 0.995
#: How deep the old ocean basins stay on a dry world, as a share of the depth
#: they would have had under water. Seafloor sits kilometres below the
#: continents only because water loads and fills it; a basin 4 km deep
#: becomes a lowland about 300 m below the continental plains, and the
#: continents stay continents rather than plateaux of bare alpine rock.
DRY_BASIN_DEPTH_SHARE = 0.08
#: The lowest ground on a dry world, above the datum every lapse rate and
#: every "sea level" reading counts from.
DRY_WORLD_FLOOR_M = 5.0


#: How far below the latitude limit a continental nucleus starts to be eased
#: toward the equator, degrees (never more than half the limit).
LATITUDE_EASE_DEG = 15.0


def ease_latitude(lat, lim):
    """Move a latitude (radians) inside ``lim`` without disturbing the rest.

    Nuclei are drawn evenly over the sphere; only those poleward of
    ``lim - ease`` are eased, by a tanh, into the band just inside the limit,
    so no hard parallel piles them up. The tanh used to act on the whole
    range (``lim * tanh(lat / lim)``), which moved a nucleus drawn at 45° to
    38° and one at 60° to 45° under the default 58° limit: it halved the land
    poleward of 45° (a median 18% of land on Earth-like worlds, against 25%
    for no limit at all and a third on Earth) and left the boreal and tundra
    belts almost empty.
    """
    ease = min(np.deg2rad(LATITUDE_EASE_DEG), lim * 0.5)
    knee = lim - ease
    size = np.abs(lat)
    eased = knee + ease * tectonic_math.tanh((size - knee) / ease)
    return np.sign(lat) * np.where(size > knee, eased, size)


def away_from_equator(lat, low, lim):
    """Move a latitude (radians) at least ``low`` from the equator.

    The band from the equator to ``lim`` is spread over the band from
    ``low`` to ``lim``, linearly in the sine of the latitude: nuclei drawn
    evenly over the sphere stay evenly spread by area, only in a narrower
    band, and keep their hemisphere and the order they were drawn in.
    """
    lim = min(float(lim), np.pi / 2)
    low = min(float(low), lim - np.deg2rad(5.0))
    if low <= 0.0:
        return lat
    top = np.sin(lim)
    size = np.minimum(np.sin(np.abs(lat)), top)
    spread = np.sin(low) + size * (top - np.sin(low)) / top
    return np.where(lat < 0.0, -1.0, 1.0) * np.arcsin(spread)


def is_dry_world(cfg) -> bool:
    return float(getattr(cfg, "target_land_fraction", 0.3)) >= DRY_WORLD_LAND_FRACTION


def has_no_sea(cfg) -> bool:
    """A world with no sea at all: a dry world, or one whose seas a runaway
    greenhouse boiled away (world/runaway_greenhouse.py)."""
    from . import runaway_greenhouse
    return is_dry_world(cfg) or runaway_greenhouse.drains(cfg)


def fill_relict_pockets(grid, elevation, land, continental, keep=None):
    """Raise the beds of enclosed pockets of sea floor to a sediment floor.

    A pocket is a connected stretch of land below the datum (a hollow the
    ocean does not reach) that lies mostly on oceanic crust: sea floor the
    coast closed off. Its oceanic cells deeper than ``POCKET_FILL_FROM_M``
    are raised into the band down to ``POCKET_FLOOR_M``, keeping the old
    bed's order, so the deepest point stays where it was. Continental
    hollows (rifts, pull-apart basins, interior sags) and the ``keep`` cells
    are never touched; whether the raised floor then holds water is the lake
    model's call. Returns ``(elevation, filled_mask)``.
    """
    from .sea_basins import water_components
    elevation = np.asarray(elevation)
    land = np.asarray(land, dtype=bool)
    oceanic = ~np.asarray(continental, dtype=bool)
    deep = land & oceanic & (elevation < POCKET_FILL_FROM_M)
    if keep is not None:
        deep &= ~np.asarray(keep, dtype=bool)
    if not deep.any():
        return elevation, deep
    labels, _areas = water_components(grid, land & (elevation < 0.0))
    count = int(labels.max()) + 1
    inside = labels >= 0
    cells = np.bincount(labels[inside], minlength=count)
    on_ocean = np.bincount(labels[inside], weights=oceanic[inside].astype(float), minlength=count)
    relict = on_ocean > 0.5 * cells
    fill = deep & relict[np.maximum(labels, 0)] & inside
    if not fill.any():
        return elevation, fill
    lowest = np.full(count, np.inf)
    np.minimum.at(lowest, labels[fill], elevation[fill].astype(float))
    span = POCKET_FILL_FROM_M - lowest[labels[fill]]
    share = (POCKET_FILL_FROM_M - elevation[fill]) / np.maximum(span, 1e-6)
    out = np.array(elevation, copy=True)
    out[fill] = POCKET_FILL_FROM_M + (POCKET_FLOOR_M - POCKET_FILL_FROM_M) * share
    return out, fill

#: Open sea kept between two counted continents, and between two zones of
#: them that can still reach each other. Both are wide enough to survive the
#: coarsest grid the seed search measures on (240 columns, ~160 km a cell),
#: or two continents a strait apart would be counted as one.
CONTINENT_GAP_KM = 420.0
ZONE_GAP_KM = 900.0
#: The open ocean around a zone nobody can reach: twice the widest sea
#: between reachable zones. Width alone is not what makes it unreachable --
#: the sea-lane builder refuses any lane into or out of it (settlement.py) --
#: but an unreachable coast with its neighbour in sight would read as a lie.
ISOLATION_GAP_KM = 1800.0
#: How far land can reach past the edge of its crust into a moat: the coastal
#: plain, the grading of margins, a volcanic island.
ISOLATION_SLACK_KM = 300.0


def continent_plan(cfg):
    """How many continents, in how many zones, or None to leave the cratons.

    A zone count alone still counts: it needs at least one continent per
    zone, and otherwise as many as the craton assemblies would have made.
    Isolated zones are taken from the cold ones first, because the sentence
    authors write is "the frozen lands at the ends of the world cannot be
    reached", and cold zones sit at the poles.
    """
    target = int(getattr(cfg, "continent_target", 0) or 0)
    zones = int(getattr(cfg, "continent_zones", 0) or 0)
    if target <= 0 and zones <= 1:
        return None
    if target <= 0:
        target = max(zones, int(cfg.n_assemblies))
    zones = max(1, min(zones or 1, target))
    cold = max(0, min(int(getattr(cfg, "continent_cold_zones", 0) or 0), zones))
    isolated = max(0, min(
        int(getattr(cfg, "continent_isolated_zones", 0) or 0), zones))
    if zones == 1:
        cold = isolated = 0
    return {"continents": target, "zones": zones, "cold": cold,
            "isolated": isolated}


def isolated_zones(tec):
    """(zone centres, which are cut off) for the sea-lane builder, or None."""
    isolated = getattr(tec, "continent_zone_isolated", None)
    centres = getattr(tec, "continent_zone_centres", None)
    if isolated is None or centres is None or not np.any(isolated):
        return None
    return np.asarray(centres, dtype=float), [bool(v) for v in isolated]


# How many cells a landform needs before a grid can draw it rather than merely
# store it. Two is Nyquist and is not enough: a ridge one cell wide renders as
# speckle. Four gives a crest, two flanks, and a valley beside it.
CELLS_PER_LANDFORM = 4.0

#: The mean height an orogen's crust can hold, metres of uplift. Below the
#: knee a belt stands as high as its collision pays for; above it the excess
#: is held towards the limit, which is about where Tibet and the Altiplano sit
#: (4.5-5 km above the sea on a 400 m continental base). Only the belt's mean
#: is held: the crests of its ranges stand above it at full height.
#: Scaled by ``relief_scale``. Evidence: hypsometry-earth-checks-2026-10-15;
#: the limit rose from 4,000 m when the dissection pass stopped adding a net
#: few hundred metres on top of it (upland-band-2026-10-15).
OROGEN_MEAN_KNEE_M = 2000.0
OROGEN_MEAN_LIMIT_M = 4400.0
#: How far above the belt a range must rise, as a share of the belt's own
#: height, before its crest keeps the full height the hold took from the
#: mean. Lower crests keep less of it, by the cube of how close they come.
#: 0.4 until the dissection pass stopped lifting every crest a few hundred
#: metres (upland-band-2026-10-15); 0.25 keeps the summits about as high.
SUMMIT_CREST_SHARE = 0.25

#: The broad swells a continental interior rides on, lifted by the mantle
#: beneath rather than by any boundary: how high a swell's crest stands
#: (× ``relief_scale``), the noise frequency that spaces them (a wavelength
#: near ``2R/f``, about five thousand kilometres on Earth), the band of that
#: noise over which ground goes from unlifted to fully lifted (a fifth to a
#: third of the land 500 km from any coast stands 300 m or more up on one),
#: and how far inland of the coast, km, a swell climbs to full height.
#: Evidence: upland-band-2026-10-15.
CONTINENTAL_SWELL_M = 1200.0
CONTINENTAL_SWELL_FREQUENCY = 2.6
CONTINENTAL_SWELL_BAND = (0.0, 0.35)
CONTINENTAL_SWELL_INLAND_KM = (60.0, 520.0)

#: How much of a water body a swell fades away from: the world ocean always,
#: other water by how deep (m below the waterline) and how large (km²) it is.
#: A swell's coastal plain is a margin's; a shallow inland sea a few metres of
#: sea level can drain is not one, and counting it whole let three cells
#: 0-9 m deep decide 600 m of uplift on their shore (seed 350377, epoch 83).
#: An ice age's lowstand (~120 m) drains water shallower than the depth band's
#: middle. Evidence: swell-taper-2026-10-30.
SWELL_WATER_DEPTH_M = (40.0, 200.0)
SWELL_WATER_AREA_KM2 = (45_000.0, 180_000.0)

#: An Andean cordillera and its back-arc stand on the overriding plate's
#: continental crust, km of signed distance from the crust's edge (negative
#: offshore): full height inside the inner edge, which is where a collision's
#: belt stops too, none beyond the outer. A margin is called Andean when a
#: continent lies within about a thousand kilometres behind its trench, so
#: without this the belt was raised on the ocean floor between them -- a
#: submarine plateau one to two kilometres high, cut square wherever the
#: overriding plate ended. Evidence: docs/scientific-evidence/ocean-seams-2026-10-22.
ANDEAN_CRUST_KM = (-520.0, -220.0)

#: An island arc's trench reach as a share of ``trench_reach_km``: the 150 km
#: it was beside an Andean trench's 190, when only the Andean one followed
#: the setting.
ARC_TRENCH_REACH_SHARE = 150.0 / 190.0

#: Where the deepest soundings start to give, as a share of the trench depth
#: setting below the abyssal plain: about 9,960 m at the defaults, where it
#: was put when it was a fixed 1.12 of the setting.
TRENCH_FLOOR_SHARE = 0.49

#: How evenly a stretch of trench may split its vote on which plate goes down
#: (Tectonics._one_slab), as a share of a unanimous vote, before it has no
#: majority and the older plate goes down instead.
TRENCH_POLARITY_SPLIT = 0.2

#: Points tried for each interior basin before it is left out: enough that a
#: deep interior covering a thousandth of the planet still finds one 98 times
#: in 100.
BASIN_TRIES = 4096

#: Pull-apart basins on continental transforms (Tectonics relief). The floor
#: is the block's drop where the transform both shears fast and opens: the
#: Dead Sea's has fallen about 1.2 km below the plateau beside it and Death
#: Valley's about as far below the Panamint foothills. The opening band reads
#: the share of divergence in the transform's motion (Tectonics.b_opening),
#: the shear band its normalised intensity; the stepover band of a slow
#: along-strike field picks which stretches of the fault step over; the
#: half-width is the basin's (~40 km for the Dead Sea and Death Valley); and
#: the inland band keeps a basin from opening at a coast, where it would be a
#: gulf (the Gulf of California) rather than a hollow.
PULL_APART_FLOOR_M = -1500.0
PULL_APART_OPENING = (0.2, 0.6)
PULL_APART_SHEAR = (0.15, 0.45)
PULL_APART_STEPOVER = (0.58, 0.72)
PULL_APART_SEGMENT_SCALE = 5.5
PULL_APART_HALF_WIDTH_KM = 45.0
PULL_APART_INLAND_KM = (120.0, 320.0)

#: Stalled continental rifts (Tectonics.stalled_grabens). A rift basin is a
#: half-graben: one border fault drops a block 40-80 km wide (Tanganyika is
#: about 50 km across, Baikal 79 km), and the basins are 100-650 km long,
#: separated by transfer or accommodation zones where the border fault
#: changes side (Rosendahl 1987; Ebinger 1989). The graben is this wide on
#: every grid: a coarser cell holds it in proportion to the share of the cell
#: it covers. A segment's length is drawn from the spread times
#: RIFT_SEGMENT_KM / rift_segment_scale (318 km at the default 44), and the
#: shoulders peak this far outside the graben's walls, as the old profile's
#: did outside its 70 km trough.
RIFT_GRABEN_WIDTH_KM = 60.0
RIFT_SEGMENT_KM = 14000.0
RIFT_SEGMENT_SPREAD = (0.4, 1.6)
RIFT_SHOULDER_PEAK_KM = 65.0
RIFT_SHOULDER_WIDTH_KM = 95.0
#: The graben a rift lake keeps (world/basin_outlets.py): the ground at least
#: half covered by the graben floor (or, on a grid too coarse for that, the
#: boundary cells that hold it), away from the transfer zones.
RIFT_GRABEN_SHARE = 0.5

#: Relict sea floor the coast closed off (fill_relict_pockets). Such a pocket
#: is land holding a lake (world/sea_basins.py), but its bed is still the
#: ocean's, kilometres deep, and in a desert it evaporated to dry ground no
#: Earth basin has. Over geological time an enclosed basin fills with the
#: sediment and evaporites its catchment brings, so the bed is raised to a
#: floor between these two heights, flat but for the order of the old bed:
#: Earth's lowest dry land is the Dead Sea shore at about -430 m.
POCKET_FILL_FROM_M = -430.0
POCKET_FLOOR_M = -450.0

# How far a promoted deep-time lookup wanders, in history cells. Under one
# cell: enough to dissolve the magnified staircase, not enough to move a
# coastline the history actually resolved.
FOUNDATION_GRAIN_CELLS = 0.8
#: How strongly a guided plate leans toward the contacts it shares with
#: another guided plate across the author's continental crust, against its
#: unit drift away from the spreading anchor. Buoyant crust does not
#: subduct, so a continent-continent collision lasts for tens of millions of
#: years while a continental rift soon opens into an ocean and stops being
#: one; today's census follows (India-, Arabia- and Africa-Eurasia converge,
#: East Africa rifts, the Dead Sea slips). The point-anchor drift alone made
#: about half of such contacts rifts; see
#: docs/scientific-evidence/tester-geojson-plates-2026-10-17/README.md.
GUIDED_COLLISION_LEAN = 0.25
_CRUST_ADJUSTMENT_NOTICES = set()
BOUNDARY_NAMES = {
    COLLIDE: "continental collision",
    SUBDUCT: "oceanic subduction",
    ARC: "intra-oceanic arc",
    RIFT: "continental rift",
    RIDGE: "spreading ridge",
    TRANSFORM: "transform fault",
}


def _note_crust_adjustment(target_land_fraction, configured_fraction,
                           effective_fraction):
    """Emit one diagnostic per distinct adjustment in this server process."""
    key = tuple(round(float(value), 4) for value in (
        target_land_fraction, configured_fraction, effective_fraction))
    if key in _CRUST_ADJUSTMENT_NOTICES:
        return False
    _CRUST_ADJUSTMENT_NOTICES.add(key)
    print(f"    note: {target_land_fraction:.1%} land needs more "
          f"continental crust than the configured "
          f"{configured_fraction:.1%}; raising it to "
          f"{effective_fraction:.1%} so the land is continent rather than "
          f"drained sea floor.", flush=True)
    return True


def rift_segments(grid, rift, plate_id, mean_km, share, seed):
    """Cut each continental rift into half-graben segments along its strike.

    ``rift`` marks the rift's boundary cells. Each connected rift is measured
    along its own cells from one tip, and cut at transfer zones into segments
    ``RIFT_SEGMENT_SPREAD`` times ``mean_km`` long and at least
    ``CELLS_PER_LANDFORM`` cells (the last one takes the remainder).

    Returns three flat arrays over the grid, read on the rift cells: the
    along-strike graben share (0 on a transfer zone's crest, 1 over the
    middle ``share`` of a segment, which is graben at full depth), the
    segment's number (-1 off the rift), and the plate the segment's border
    fault drops. That side alternates from one segment to the next, as
    half-graben polarity does across East Africa's accommodation zones.
    """
    import heapq
    h, w = rift.shape
    flat = np.asarray(rift, dtype=bool).ravel()
    pid = np.asarray(plate_id).ravel()
    along = np.zeros(h * w)
    segment = np.full(h * w, -1, dtype=np.int32)
    deep = np.full(h * w, -1, dtype=np.int32)
    cell_km = float(grid.dlat_km)
    row_km = np.asarray(grid.dlon_km)[:, 0]
    # A segment is a landform: a grid draws its crest, the floor's rise and
    # its graben in CELLS_PER_LANDFORM cells.
    shortest = max(mean_km * RIFT_SEGMENT_SPREAD[0], CELLS_PER_LANDFORM * cell_km)

    def steps(index, anywhere=False):
        y, x = divmod(index, w)
        for dy in (-1, 0, 1):
            ny = y + dy
            if ny < 0 or ny >= h:
                continue
            east = 0.5 * (row_km[y] + row_km[ny])
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                other = ny * w + (x + dx) % w
                if anywhere or flat[other]:
                    yield other, float(np.hypot(dy * cell_km, dx * east))

    def walk(start, cells):
        reach = {start: 0.0}
        queue = [(0.0, start)]
        while queue:
            km, index = heapq.heappop(queue)
            if km > reach[index]:
                continue
            for other, step in steps(index):
                if other in cells and km + step < reach.get(other, np.inf):
                    reach[other] = km + step
                    heapq.heappush(queue, (km + step, other))
        return reach

    seen = np.zeros(h * w, dtype=bool)
    numbered = 0
    for first in np.flatnonzero(flat):
        if seen[first]:
            continue
        cells = {int(first)}
        stack = [int(first)]
        seen[first] = True
        while stack:
            for other, _ in steps(stack.pop()):
                if not seen[other]:
                    seen[other] = True
                    cells.add(other)
                    stack.append(other)
        # From the far tip, so the measure runs the rift's length.
        reach = walk(int(first), cells)
        tip = max(reach, key=lambda index: (reach[index], -index))
        reach = walk(tip, cells)
        index = np.fromiter(reach.keys(), dtype=np.int64)
        km = np.fromiter(reach.values(), dtype=float)
        total = float(km.max())
        rng = np.random.default_rng([abs(int(seed)), 0x52494654, int(first)])
        cuts = []
        position = 0.0
        while True:
            length = max(mean_km * rng.uniform(*RIFT_SEGMENT_SPREAD), shortest)
            if position + length + shortest > total:
                break
            position += length
            cuts.append(position)
        ends = np.array([0.0] + cuts + [total])
        number = np.searchsorted(np.asarray(cuts), km, side="right")
        length = ends[number + 1] - ends[number]
        # Distance to the nearest transfer zone; a rift's own tips are not one.
        to_cut = np.full(km.shape, np.inf)
        if cuts:
            before = number > 0
            to_cut[before] = km[before] - ends[number[before]]
            after = number < len(cuts)
            to_cut[after] = np.minimum(to_cut[after], ends[number[after] + 1] - km[after])
        # The crest reaches past the nearest rift cell on either side of the
        # cut (a diagonal step is under 0.71 of a cell each way), so every
        # grid draws it, and the graben floor rises to it over the rest of
        # the zone.
        crest = 0.75 * cell_km
        zone = np.maximum(0.5 * (1.0 - share) * length, crest + cell_km)
        rise = np.clip((to_cut - crest) / (zone - crest), 0.0, 1.0)
        along[index] = rise * rise * (3.0 - 2.0 * rise)
        segment[index] = numbered + number
        numbered += len(cuts) + 1
        # The plate across the boundary from each cell, and the one whose
        # side the segment's border fault drops.
        across = pid[index].copy()
        for k, cell in enumerate(index):
            for other, _ in steps(int(cell), anywhere=True):
                if pid[other] != pid[cell]:
                    across[k] = pid[other]
                    break
        polarity = (number + int(rng.integers(2))) % 2
        deep[index] = np.where(polarity == 1, np.maximum(pid[index], across),
                               np.minimum(pid[index], across))
    return along, segment, deep


class Plate:
    def __init__(self, pid, seed_xyz, continental, age_myr, euler_xyz, omega):
        self.id = pid
        self.seed_xyz = seed_xyz
        self.continental = continental
        self.age_myr = age_myr          # crustal age; older oceanic crust subducts
        self.euler = euler_xyz          # unit vector: rotation pole
        self.omega = omega              # deg / Myr

    def velocity(self, xyz):
        """Surface velocity field (cm/yr-ish units) as local (east, north)."""
        w = np.deg2rad(self.omega) * self.euler          # angular velocity vector
        v = np.cross(np.broadcast_to(w, xyz.shape), xyz)  # tangential, |r|=1
        return v


def _local_frame(grid: Grid):
    """Unit east and north vectors at every cell."""
    east = np.stack(
        [-np.sin(grid.lon2d), np.cos(grid.lon2d), np.zeros_like(grid.lon2d)], axis=-1
    )
    north = np.stack(
        [
            -np.sin(grid.lat2d) * np.cos(grid.lon2d),
            -np.sin(grid.lat2d) * np.sin(grid.lon2d),
            np.cos(grid.lat2d),
        ],
        axis=-1,
    )
    return east, north


def four_way_junction_mask(plate_id: np.ndarray) -> np.ndarray:
    """Return 2x2 raster blocks in which four distinct plates meet.

    Longitude wraps, latitude does not. A continuous spherical Voronoi mosaic
    almost surely has triple junctions; four-way crosses are a discretisation
    artefact introduced when four different cells sample the same tiny region.
    """
    pid = np.asarray(plate_id)
    if pid.ndim != 2:
        raise ValueError("plate_id must be a two-dimensional raster")
    if pid.shape[0] < 2 or pid.shape[1] < 2:
        return np.zeros((max(0, pid.shape[0] - 1), pid.shape[1]), dtype=bool)
    east = np.roll(pid, -1, axis=1)
    a, b = pid[:-1], east[:-1]
    c, d = pid[1:], east[1:]
    return ((a != b) & (a != c) & (a != d)
            & (b != c) & (b != d) & (c != d))


def count_four_way_junctions(plate_id: np.ndarray) -> int:
    """Count unresolved four-plate raster crosses."""
    return int(four_way_junction_mask(plate_id).sum())


def repair_four_way_junctions(plate_id: np.ndarray, scores: np.ndarray,
                              max_passes: int = 12):
    """Resolve raster four-way crosses into nearby triple junctions.

    At each cross, the corner with the smallest Voronoi-score cost is handed
    to one of the other plates already touching that block. This moves a
    boundary by one cell instead of inventing a new plate or blurring the
    entire mosaic.
    """
    pid = np.asarray(plate_id, dtype=np.int32).copy()
    affinity = np.asarray(scores, dtype=float)
    if affinity.ndim != 3 or affinity.shape[1:] != pid.shape:
        raise ValueError("plate scores must have shape (n_plates, height, width)")

    reassigned = 0
    passes = max(1, int(max_passes))
    for _ in range(passes):
        ys, xs = np.nonzero(four_way_junction_mask(pid))
        if not len(ys):
            break
        changed = 0
        for y, x in zip(ys, xs):
            x1 = (int(x) + 1) % pid.shape[1]
            cells = [(int(y), int(x)), (int(y), x1),
                     (int(y) + 1, int(x)), (int(y) + 1, x1)]
            labels = [int(pid[cy, cx]) for cy, cx in cells]
            if len(set(labels)) < 4:
                continue

            best = None
            for cy, cx in cells:
                own = int(pid[cy, cx])
                for candidate in labels:
                    if candidate == own:
                        continue
                    penalty = float(
                        affinity[own, cy, cx] - affinity[candidate, cy, cx])
                    option = (penalty, cy, cx, candidate)
                    if best is None or option < best:
                        best = option
            if best is not None:
                _, cy, cx, candidate = best
                pid[cy, cx] = candidate
                changed += 1
        reassigned += changed
        if not changed:
            break
    return pid, reassigned


class Tectonics:
    def __init__(self, grid: Grid, cfg, rng: np.random.Generator, *, plate_guide=None,
                 plate_motions=None, mountain_guide=None):
        self.grid = grid
        self.cfg = cfg
        self.rng = rng
        self.noise = Noise3D(cfg.seed + 101)
        self.east, self.north = _local_frame(grid)
        self.foundation = None
        foundation_path = str(getattr(cfg, "geologic_foundation_path", "") or "")
        if foundation_path:
            from .geologic_history import load_foundation
            self.foundation = load_foundation(
                foundation_path, base_dir=getattr(cfg, "out_dir", None))
        # Author-pinned plate seeds and craton nuclei, if any. None means
        # "generate normally", which must stay bit-for-bit what it always was.
        from .tectonic_intent import load_intent
        self.intent = load_intent(
            getattr(cfg, "tectonic_intent_path", ""),
            base_dir=getattr(cfg, "out_dir", None))
        self.intent_report = None
        self._progress = None
        # Which boundary cell each point belongs to, per boundary class, kept
        # from the jump flood so belt-segment properties can ride it inland.
        self._boundary_seed = {}
        self.plate_guide = plate_guide
        if plate_guide is not None:
            self._check_guide_intent()
        # Motions the author set with the editor's Plate motion tool, by
        # plate id (world/plate_motion.py). Empty keeps the generated motion.
        self.plate_motions = dict(plate_motions or {})
        self.author_motion_report = None
        # Where the author marked mountains (world/mountain_guide.py). None
        # builds every belt from the plates alone, bit for bit as before. On
        # an imported map the belts are built as their own field and laid on
        # the author's ground after its heights are calibrated.
        self.mountain_guide = mountain_guide
        self.mountain_guide_standalone = bool(getattr(cfg, "terrain_heightmap_path", ""))
        if mountain_guide is not None:
            self.mountain_guide_level = np.asarray(mountain_guide.level, dtype=np.int8)

    def _check_guide_intent(self):
        """An imported plate map draws its plates; an intent beside it may
        only give the map's own regions their motions (and pin hotspots)."""
        from .tectonic_intent import guide_compatible
        if self.foundation is not None:
            raise ValueError("A tectonic image guide cannot be combined with a deep-time foundation.")
        if not guide_compatible(self.intent):
            raise ValueError("A tectonic image guide draws its own plates: give its regions "
                             "motions in the Tectonic Director, without free plate seeds or "
                             "ancient shields.")

    def _report(self, fraction):
        """Report an internal tectonics boundary and check cancellation."""
        if self._progress is not None:
            self._progress(float(fraction))

    def recenter_longitude_metadata(self, shift, width):
        """Rotate non-raster coordinates with a longitude seam shift."""
        angle = 2.0 * np.pi * (int(shift) % int(width)) / float(width)
        cosine, sine = np.cos(angle), np.sin(angle)

        def rotate(vector):
            value = np.asarray(vector, dtype=float)
            return np.array([
                cosine * value[0] - sine * value[1],
                sine * value[0] + cosine * value[1],
                value[2],
            ])

        for plate in getattr(self, "plates", []):
            plate.seed_xyz = rotate(plate.seed_xyz)
            plate.euler = rotate(plate.euler)
        for anchor in getattr(self, "primary_ridge_anchors", []):
            anchor["xyz"] = rotate(anchor["xyz"])
        for craton in getattr(self, "cratons", []):
            craton["centre"] = rotate(craton["centre"])
            craton["lobes"] = [
                (rotate(centre), radius)
                for centre, radius in craton.get("lobes", [])
            ]
        centres = getattr(self, "continent_zone_centres", None)
        if centres is not None:
            self.continent_zone_centres = np.array(
                [rotate(centre) for centre in centres])
        for hotspot in getattr(self, "hotspots", []):
            hotspot["root"] = rotate(hotspot["root"])
            hotspot["chain"] = [
                (rotate(position), age_fraction)
                for position, age_fraction in hotspot.get("chain", [])
            ]
        delta_deg = np.rad2deg(angle)
        for basin in getattr(self, "interior_basins", []):
            basin["lon"] = float(
                (basin["lon"] + delta_deg + 180.0) % 360.0 - 180.0)
        # The province's raster moves with the seam; its published place
        # has to move with it.
        for province in getattr(self, "igneous_provinces", []):
            province["xyz"] = rotate(province["xyz"])
            province["lon"] = float(
                (province["lon"] + delta_deg + 180.0) % 360.0 - 180.0)

    # -- 1. plates --------------------------------------------------------

    def build_plates(self):
        cfg, rng, g = self.cfg, self.rng, self.grid
        if self.foundation is not None:
            self._build_foundation_plates()
            self._report(0.34)
            return
        n = cfg.n_plates
        guide = self.plate_guide
        reference_rng = (copy.deepcopy(rng) if guide is None
                         and g.w >= MOTION_REFERENCE_SHAPE[0]
                         and g.h >= MOTION_REFERENCE_SHAPE[1]
                         and (g.w, g.h) != MOTION_REFERENCE_SHAPE else None)
        if guide is not None:
            self._check_guide_intent()
            saved_regions = guide.get("report", {}).get("rebuild_snapshot") is True
            if saved_regions:
                from .terrain_snapshot import validate_saved_plates
                validate_saved_plates(guide["plate_id"])
            guide_count = int(np.max(guide["plate_id"])) + 1
            self.guide_plate_count = guide_count
            n = guide_count if (guide["plate_id"] >= 0).all() else max(n, guide_count)

        # Jittered Fibonacci spiral: plates end up different sizes but none
        # degenerate, which is what a real plate mosaic looks like.
        i = np.arange(n) + 0.5
        phi = np.arccos(1.0 - 2.0 * i / n)
        theta = np.pi * (1.0 + 5.0**0.5) * i
        seeds = np.stack(
            [np.sin(phi) * np.cos(theta), np.sin(phi) * np.sin(theta), np.cos(phi)],
            axis=-1,
        )
        seeds += rng.normal(0.0, 0.26, seeds.shape)
        seeds /= np.linalg.norm(seeds, axis=-1, keepdims=True)
        if guide is not None:
            for identity in range(guide_count):
                mask = guide["plate_id"] == identity
                centre = (g.xyz[mask] * g.cell_area_km2[mask, None]).sum(axis=0)
                norm = np.linalg.norm(centre)
                seeds[identity] = centre / norm if norm > 1e-9 else g.xyz[mask][0]

        # An author's plate seeds take the low ids; the spiral fills the rest.
        # The jitter draw above happens either way, so a world with no intent
        # consumes exactly the random stream it always did.
        # A plate map's regions are already the low ids, seeded on their own
        # ground; an intent beside it moves them rather than placing seeds.
        pinned = self._pinned_plates(n) if guide is None else []
        for index, plate in enumerate(pinned):
            seeds[index] = plate["seed_xyz"]

        self.plates = []
        for pid in range(n):
            e = rng.normal(size=3)
            e /= np.linalg.norm(e)
            omega = rng.uniform(cfg.plate_speed_min, cfg.plate_speed_max)
            age = rng.uniform(8, 178)          # seafloor age where crust is oceanic
            if pid < len(pinned) and pinned[pid].get("speed_cm_yr") is not None:
                from .plate_motion import omega_deg_per_myr
                omega = omega_deg_per_myr(pinned[pid]["speed_cm_yr"], g.radius_km)
            elif pid < len(pinned):
                omega *= float(pinned[pid].get("speed_scale") or 1.0)
            self.plates.append(Plate(pid, seeds[pid], False, age, e, omega))
        for pid, plate in enumerate(pinned):
            self.plates[pid].intent = plate
        if guide is not None:
            self._guided_motions(guide_count)

        # Noise-warped Voronoi: warping the *query point* before the nearest
        # seed test turns straight polygon edges into ragged natural sutures.
        self._report(0.08)
        # One implementation of the assignment, so an imported world that
        # re-fits the mosaic to its own coastline cannot drift from this one.
        self._assign_plate_cells(np.stack([p.seed_xyz for p in self.plates]))
        if guide is not None:
            owner = guide["plate_id"].astype(np.int32, copy=True)
            # Only guided regions reaching the patch edge may grow into its
            # exterior. Reusing their Voronoi ids anywhere outside could make
            # detached fragments of an enclosed authored plate.
            for identity in range(guide_count, n):
                empty = owner < 0
                if not empty.any():
                    break
                score = np.einsum("ijk,k->ij", g.xyz, self.plates[identity].seed_xyz)
                index = int(np.argmax(np.where(empty, score, -np.inf)))
                owner.flat[index] = identity
            self.plate_id = self._flood_plate_owners(owner)
            # Saved generated rasters can contain disconnected fragments.
            # A snapshot reproduces those exact owners; only newly authored
            # guides require connected regions after their exterior grows.
            if not saved_regions:
                from .tectonic_guide import components
                for identity in np.unique(self.plate_id):
                    if components(self.plate_id == identity)[1] != 1:
                        raise ValueError("Tectonic guide completion produced disconnected plates; review broader connected regions.")
            self.plate_junctions_before = count_four_way_junctions(self.plate_id)
            self.plate_junctions_after = self.plate_junctions_before
            self.plate_junction_cells_reassigned = 0
        self._report(0.16)

        self.build_cratons()
        if guide is not None:
            # Wherever the guide reaches, the author's land is the continental
            # crust. Relief is built from the craton field, not from the mask:
            # left to the generated cratons it raised their ranges under the
            # author's sea and laid the author's continents out as ocean floor,
            # so a guided collision across them raised nothing. The field is
            # the signed distance to the supplied coast, as a deep-time
            # foundation's crust is promoted (_build_foundation_plates).
            supplied_crust = g.smooth(guide["authored_land"].astype(float), passes=5, weight=.45) > .12
            covered = guide["plate_id"] >= 0
            if supplied_crust[covered].any() and (~supplied_crust[covered]).any():
                distance_in, _ = jump_flood_distance(g, ~supplied_crust)
                distance_out, _ = jump_flood_distance(g, supplied_crust)
                supplied_field = np.where(supplied_crust, distance_in, -distance_out)
                self.craton_field = np.where(covered, supplied_field, self.craton_field)
            self.continental_mask = np.where(covered, supplied_crust, self.continental_mask)
        self._report(0.36)
        self._assign_snapshot_motions(reference_rng)
        if guide is not None:
            self.tectonic_guide_report = {**guide["report"], "effective_plate_count": n,
                "constrained_cells": int(np.count_nonzero(guide["plate_id"] >= 0)),
                "motion_model": self.motion_model,
                "motion_source": self._guided_motion_source()}
        self._apply_author_motions()
        self._report(0.40)

        # Velocity field of whichever plate owns each cell
        vel = np.zeros(g.xyz.shape)
        for p in self.plates:
            m = self.plate_id == p.id
            v = p.velocity(g.xyz)
            vel[m] = v[m]
        self.vel_vec = vel
        self.vel_e = np.einsum("ijk,ijk->ij", vel, self.east)
        self.vel_n = np.einsum("ijk,ijk->ij", vel, self.north)
        self.vel_mag = np.hypot(self.vel_e, self.vel_n)
        self._report(0.43)

    def _pinned_cratons(self, slots):
        """Author craton nuclei, converted to unit vectors and capped to slots.

        The radius here is a *relative* intention. Every craton is rescaled
        together so continental crust hits `continental_crust_fraction`, so
        what the author pins is where the ancient crust is, not how much of
        the planet it covers. `applied_scale` in the report says what their
        radius became.
        """
        from .tectonic_intent import seed_xyz
        if self.intent is None:
            return []
        rows = list(self.intent.get("cratons") or [])
        kept = rows[:max(0, int(slots))]
        for row in kept:
            row["seed_xyz"] = seed_xyz(row["lat"], row["lon"])
        self._note_intent("cratons_pinned", len(kept))
        self._note_intent("cratons_dropped", len(rows) - len(kept))
        return kept

    def _pinned_plates(self, slots):
        """Author plate seeds, converted to unit vectors and capped to slots.

        More pinned plates than the world has slots is an author mistake worth
        reporting rather than silently truncating, so the overflow is counted
        into the intent report.
        """
        from .tectonic_intent import seed_xyz
        if self.intent is None:
            return []
        rows = list(self.intent.get("plates") or [])
        kept = rows[:max(0, int(slots))]
        for row in kept:
            row["seed_xyz"] = seed_xyz(row["lat"], row["lon"])
        self._note_intent("plates_pinned", len(kept))
        self._note_intent("plates_dropped", len(rows) - len(kept))
        return kept

    def _guided_motions(self, guide_count):
        """Motions the author gave an imported plate map's regions.

        Each record names its region by id. Its drift bearing (set by hand or
        resolved from its margins in `tectonic_intent.normalise`) is read at
        the region's own seed, so the record's latitude and longitude are
        replaced by that seed's; its speed scales the drawn angular speed.
        A region with no record keeps the simulated motion, and no draw is
        added, so a map with no motions given is built exactly as before.
        """
        if self.intent is None:
            return
        rows = [row for row in self.intent.get("plates") or []
                if row.get("guide_region") is not None]
        kept = 0
        for row in rows:
            region = int(row["guide_region"])
            if not 0 <= region < guide_count:
                continue
            plate = self.plates[region]
            x, y, z = (float(value) for value in plate.seed_xyz)
            plate.intent = {**row, "lat": float(np.degrees(np.arcsin(np.clip(z, -1.0, 1.0)))),
                            "lon": float(np.degrees(np.arctan2(y, x)))}
            if row.get("speed_cm_yr") is not None:
                # A speed drawn in cm/yr is the speed at the region's seed,
                # where its bearing is read and its pole is fitted.
                from .plate_motion import omega_deg_per_myr
                plate.omega = omega_deg_per_myr(row["speed_cm_yr"], self.grid.radius_km)
            else:
                plate.omega *= float(row.get("speed_scale") or 1.0)
            kept += 1
        self._note_intent("plates_pinned", kept)
        self._note_intent("plates_dropped", len(rows) - kept)

    def _apply_author_motions(self):
        """Fit each plate the author turned an Euler rotation to its arrow.

        The arrow sits on the plate's own cell nearest its centre; the pole
        is a quarter turn from it, square to the arrow, and the rate gives
        that cell the drawn speed. Applied after every generated motion and
        before any boundary is read, so each boundary the plate shares is
        classified again from the new relative motion and no other plate
        moves.
        """
        if not self.plate_motions:
            return
        from .plate_motion import anchor_index, fitted_rotation
        g = self.grid
        applied = []
        for identity, motion in sorted(self.plate_motions.items()):
            identity = int(identity)
            if not 0 <= identity < len(self.plates):
                continue
            index = anchor_index(g.xyz, g.cell_area_km2, self.plate_id == identity)
            if index is None:
                continue
            plate = self.plates[identity]
            plate.euler, plate.omega = fitted_rotation(
                g.xyz.reshape(-1, 3)[index], motion["bearing_deg"],
                motion["speed_cm_yr"], g.radius_km)
            applied.append({"plate": identity, "bearing_deg": motion["bearing_deg"],
                            "speed_cm_yr": motion["speed_cm_yr"]})
        self.author_motion_report = {"plates": applied} if applied else None

    def _guided_motion_source(self):
        directed = sum(1 for plate in self.plates[:int(getattr(self, "guide_plate_count", 0))]
                       if (getattr(plate, "intent", None) or {}).get("drift_bearing_deg") is not None)
        if not directed:
            return "simulated Euler rotations; geometry only supplied"
        return (f"author motions for {directed} of {self.guide_plate_count} supplied "
                "regions, read at each region's seed; the rest simulated")

    def _pinned_hotspots(self, slots):
        """Author hotspot roots, capped to the number of plumes this world has.

        A hotspot is already a fixed point that plates slide over; pinning one
        is therefore the purest case of author-supplied input to existing
        machinery. The track's direction and age still come from the plate
        motion above it, which is the thing the author constrains elsewhere.
        """
        from .tectonic_intent import seed_xyz
        if self.intent is None:
            return []
        rows = list(self.intent.get("hotspots") or [])
        kept = rows[:max(0, int(slots))]
        for row in kept:
            row["seed_xyz"] = seed_xyz(row["lat"], row["lon"])
        self._note_intent("hotspots_pinned", len(kept))
        self._note_intent("hotspots_dropped", len(rows) - len(kept))
        return kept

    def _note_intent(self, key, value):
        if self.intent_report is None:
            self.intent_report = {"schema_version": 1}
        self.intent_report[key] = value

    def _note_intent_if_active(self, key, value):
        """Record a fact only when an author intent is actually in play."""
        if self.intent_report is not None:
            self.intent_report[key] = value

    def _plate_boundary_candidates(self):
        """Return plate-pair contacts suitable for primary ridge anchors."""
        pid = self.plate_id
        xyz = self.grid.xyz
        continental = self.continental_mask
        pairs = []
        points = []
        oceanic = []
        weights = []
        span = np.sqrt(self.grid.cell_area_km2)

        # East contacts wrap around the map seam; south contacts stop at the
        # poleward row. Together they visit every contact without duplicating
        # all eight raster-neighbour directions.
        east_pid = np.roll(pid, -1, axis=1)
        east_xyz = np.roll(xyz, -1, axis=1)
        east_cont = np.roll(continental, -1, axis=1)
        east_mask = pid != east_pid
        if east_mask.any():
            a = pid[east_mask]
            b = east_pid[east_mask]
            pairs.append(np.sort(np.stack([a, b], axis=1), axis=1))
            mid = xyz[east_mask] + east_xyz[east_mask]
            mid /= np.maximum(np.linalg.norm(mid, axis=1, keepdims=True), 1e-12)
            points.append(mid)
            oceanic.append(~(continental[east_mask] | east_cont[east_mask]))
            weights.append(span[east_mask])

        south_mask = pid[:-1] != pid[1:]
        if south_mask.any():
            a = pid[:-1][south_mask]
            b = pid[1:][south_mask]
            pairs.append(np.sort(np.stack([a, b], axis=1), axis=1))
            mid = xyz[:-1][south_mask] + xyz[1:][south_mask]
            mid /= np.maximum(np.linalg.norm(mid, axis=1, keepdims=True), 1e-12)
            points.append(mid)
            oceanic.append(~(
                continental[:-1][south_mask] | continental[1:][south_mask]))
            weights.append(span[:-1][south_mask])

        if not pairs:
            return []
        pair_rows = np.concatenate(pairs, axis=0)
        point_rows = np.concatenate(points, axis=0)
        ocean_rows = np.concatenate(oceanic, axis=0)
        weight_rows = np.concatenate(weights, axis=0)
        unique, inverse = np.unique(pair_rows, axis=0, return_inverse=True)
        candidates = []
        for index, pair in enumerate(unique):
            contact = inverse == index
            samples = point_rows[contact]
            sample_weights = weight_rows[contact]
            centre = np.average(samples, axis=0, weights=sample_weights)
            norm = np.linalg.norm(centre)
            if norm < 1e-9:
                centre = samples[0]
            else:
                centre /= norm
                # A long curved boundary's spherical mean can fall inside one
                # of its plates. Snap the reported anchor back to the sampled
                # contact closest to that mean so R1/R2/R3 always mark the
                # actual ridge they organize.
                centre = samples[int(np.argmax(samples @ centre))]
            ocean_share = float(np.average(
                ocean_rows[contact].astype(float), weights=sample_weights))
            candidates.append({
                "pair": (int(pair[0]), int(pair[1])),
                "xyz": centre,
                "boundary_cells": int(contact.sum()),
                "boundary_length_km": float(sample_weights.sum()),
                "oceanic_share": ocean_share,
            })
        return candidates

    def _guided_collision_lean(self):
        """For each guided plate, the way toward the contacts it shares with
        another guided plate across the author's continental crust, as a unit
        tangent at its seed; plates with none are absent. Empty unguided."""
        guide = self.plate_guide
        if guide is None:
            return {}
        g, pid = self.grid, self.plate_id
        count = int(getattr(self, "guide_plate_count", 0))
        crust = self.continental_mask & (guide["plate_id"] >= 0) & (pid < count)
        pulls = {}
        for other, other_crust in (
                (np.roll(pid, -1, axis=1), np.roll(crust, -1, axis=1)),
                (np.roll(pid, 1, axis=1), np.roll(crust, 1, axis=1)),
                (np.vstack((pid[:1], pid[:-1])), np.vstack((crust[:1], crust[:-1]))),
                (np.vstack((pid[1:], pid[-1:])), np.vstack((crust[1:], crust[-1:])))):
            contact = crust & other_crust & (pid != other)
            for identity in np.unique(pid[contact]):
                cells = contact & (pid == identity)
                pull = (g.xyz[cells] * g.cell_area_km2[cells, None]).sum(axis=0)
                pulls[int(identity)] = pulls.get(int(identity), 0.0) + pull
        lean = {}
        for identity, pull in pulls.items():
            seed = self.plates[identity].seed_xyz
            tangent = pull - seed * float(np.dot(pull, seed))
            norm = float(np.linalg.norm(tangent))
            if norm > 1e-9:
                lean[identity] = tangent / norm
        return lean

    def _assign_snapshot_motions(self, reference_rng):
        """Choose the same global spreading systems on every production grid.

        Ranking contacts on the output raster changed the selected plate pairs
        and Euler poles between the shortlist and its build. Only this global
        choice uses a reference grid: plates, boundary detail and relief still
        run on the requested grid. Authored guides and history retain their own
        geometry. Small diagnostic grids retain the inexpensive native solve.
        """
        if reference_rng is None:
            self._assign_correlated_plate_motions()
            self.motion_reference_grid = (self.grid.w, self.grid.h)
            return
        width, height = MOTION_REFERENCE_SHAPE
        cfg = dataclasses.replace(self.cfg, width=width, height=height)
        reference = Tectonics(Grid(width, height, cfg.radius_km), cfg, reference_rng)
        reference.intent = self.intent
        reference.build_plates()
        for plate, source in zip(self.plates, reference.plates):
            plate.euler = source.euler.copy()
            for name in ("motion_anchor_id", "motion_alignment"):
                if hasattr(source, name):
                    setattr(plate, name, getattr(source, name))
        self.primary_ridge_anchors = copy.deepcopy(reference.primary_ridge_anchors)
        self.motion_model = reference.motion_model
        self.motion_reference_grid = MOTION_REFERENCE_SHAPE

    def _assign_correlated_plate_motions(self):
        """Organize snapshot Euler rotations around a few spreading systems.

        This is still a present-day kinematic solution, not a history replay.
        Primary anchors are placed on long, mostly oceanic plate contacts; each
        plate then receives an Euler pole whose local motion carries it broadly
        away from the closest anchor, with a smaller rotational component.
        Basinward contacts naturally become convergent leading edges.
        """
        cfg = self.cfg
        # Own deterministic stream: adding or tuning mantle organization must
        # not renumber later draws for islands, basins, or hotspot chains.
        rng = np.random.default_rng(cfg.seed * 104729 + 130363)
        candidates = self._plate_boundary_candidates()
        if not candidates:
            # No plate contact anywhere: one plate has taken the whole sphere,
            # which a heavy boundary warp at a very low plate count can do.
            # There is no spreading system to organize motion around, so leave
            # the independently drawn Euler poles alone rather than indexing
            # into an empty anchor list.
            self.primary_ridge_anchors = []
            self.motion_model = "uncorrelated_snapshot"
            return
        count = min(max(1, int(cfg.primary_ridge_count)), len(candidates))
        min_sep = np.deg2rad(float(cfg.ridge_anchor_separation_deg))

        # Prefer long oceanic contacts, but jitter equally plausible choices so
        # changing the seed still changes the planet's convective organization.
        for candidate in candidates:
            latitude_factor = 0.45 + 0.55 * np.sqrt(
                max(0.0, 1.0 - candidate["xyz"][2] ** 2))
            candidate["score"] = (
                candidate["boundary_length_km"]
                * (0.18 + 0.82 * candidate["oceanic_share"])
                * latitude_factor
                * float(rng.uniform(0.86, 1.14)))
        ordered = sorted(candidates, key=lambda row: row["score"], reverse=True)
        anchors = []
        for candidate in ordered:
            if all(np.arccos(np.clip(np.dot(candidate["xyz"], prior["xyz"]),
                                     -1.0, 1.0)) >= min_sep
                   for prior in anchors):
                anchors.append(candidate)
                if len(anchors) == count:
                    break
        if len(anchors) < count:
            selected_pairs = {candidate["pair"] for candidate in anchors}
            for candidate in ordered:
                if candidate["pair"] not in selected_pairs:
                    anchors.append(candidate)
                    selected_pairs.add(candidate["pair"])
                    if len(anchors) == count:
                        break

        coherence = float(np.clip(cfg.plate_motion_coherence, 0.0, 1.0))
        twist = float(np.clip(cfg.plate_motion_twist, 0.0, 1.0))
        twist_signs = rng.choice((-1.0, 1.0), size=len(anchors))
        lean = self._guided_collision_lean()
        for plate in self.plates:
            seed = plate.seed_xyz
            incident = [
                index for index, anchor in enumerate(anchors)
                if plate.id in anchor["pair"]
            ]
            if incident:
                anchor_id = min(
                    incident,
                    key=lambda index: np.arccos(np.clip(
                        np.dot(seed, anchors[index]["xyz"]), -1.0, 1.0)))
            else:
                anchor_id = int(np.argmin([
                    np.arccos(np.clip(np.dot(seed, anchor["xyz"]), -1.0, 1.0))
                    for anchor in anchors
                ]))
            anchor = anchors[anchor_id]["xyz"]
            away = seed * np.dot(seed, anchor) - anchor
            away_norm = np.linalg.norm(away)
            if away_norm < 1e-9:
                away = np.cross(seed, np.array([0.0, 0.0, 1.0]))
                away_norm = np.linalg.norm(away)
            away /= max(away_norm, 1e-12)

            random_direction = plate.velocity(seed)
            random_direction /= max(np.linalg.norm(random_direction), 1e-12)
            around = np.cross(anchor, seed)
            around /= max(np.linalg.norm(around), 1e-12)
            desired = (coherence * away
                       + (1.0 - coherence) * random_direction
                       + twist * twist_signs[anchor_id] * around)
            desired /= max(np.linalg.norm(desired), 1e-12)
            if plate.id in lean:
                desired = desired + GUIDED_COLLISION_LEAN * lean[plate.id]
                desired /= max(np.linalg.norm(desired), 1e-12)

            # An author who set a drift bearing overrides the anchor-derived
            # direction outright. This is the one place "these two converge
            # here" becomes expressible without a constraint solver: set the
            # poles, and the existing classifier discovers the convergence.
            pinned = getattr(plate, "intent", None)
            if pinned and pinned.get("drift_bearing_deg") is not None:
                from .tectonic_intent import bearing_vector
                desired = bearing_vector(pinned["lat"], pinned["lon"],
                                         pinned["drift_bearing_deg"])
                # Project onto the tangent plane at the seed, which the seed's
                # own lat/lon may differ from after longitude recentering.
                desired = desired - seed * float(np.dot(desired, seed))
                norm = float(np.linalg.norm(desired))
                if norm < 1e-9:
                    desired = away
                else:
                    desired /= norm

            # For a tangent desired velocity at r, (r x v) x r == v. The
            # resulting Euler pole therefore reproduces this direction at the
            # plate seed while remaining a genuine spherical rotation.
            euler = np.cross(seed, desired)
            euler /= max(np.linalg.norm(euler), 1e-12)
            plate.euler = euler
            plate.motion_anchor_id = anchor_id
            plate.motion_alignment = float(np.dot(desired, away))

        for index, anchor in enumerate(anchors):
            anchor["id"] = index
            anchor.pop("score", None)
        self.primary_ridge_anchors = anchors
        self.motion_model = "ridge_correlated_snapshot"

    def _foundation_grain(self, foundation, fields):
        """Redraw the history's plates and crust along a wandering lookup.

        A deep-time history runs on a grid a fraction of the finished world's
        width, so nearest-neighbour promotion magnifies every boundary into a
        staircase five or six cells on a step. On a plate boundary that is
        visible as a landform: the island arc built along one came out as a row
        of evenly stepped dots, which is what a tester saw and called "quite
        out there".

        Displacing the *lookup* by a smooth fraction of a history cell breaks
        the staircase into a ragged edge without moving anything at the scale
        the history actually resolved. Plates, crust type and terranes are all
        read through the same displacement, so they stay in register with each
        other — a continent cannot end up straddling the wrong plate.
        """
        g = self.grid
        height, width = foundation.shape
        # Wavelength of a few hundred kilometres, amplitude under one history
        # cell: detail this grid can draw, at a scale the history cannot.
        offsets = [self.noise.fbm(g.xyz, 3, 20.0, 2.1, 0.55, offset=k * 43.1)
                   for k in range(2)]
        rows = ((np.arange(g.h) + 0.5) * height / g.h - 0.5)[:, None]
        columns = ((np.arange(g.w) + 0.5) * width / g.w - 0.5)[None, :]
        row_index = np.clip(np.rint(rows + offsets[0] * FOUNDATION_GRAIN_CELLS),
                            0, height - 1).astype(np.int64)
        column_index = np.rint(
            columns + offsets[1] * FOUNDATION_GRAIN_CELLS).astype(np.int64) % width
        for name in ("plate_id", "crust_kind", "terrane_id", "event_mask"):
            if name not in fields:
                continue
            source = np.asarray(getattr(foundation, name))
            fields[name] = source[row_index, column_index].astype(
                fields[name].dtype)
        return fields

    def _build_foundation_plates(self):
        """Promote one selected deep-time era onto the finished-world grid."""
        cfg, g = self.cfg, self.grid
        foundation = self.foundation
        fields = self._foundation_grain(foundation, foundation.resample(g.h, g.w))
        self.foundation_fields = fields
        self.foundation_selected_age_myr = foundation.selected_age_myr
        self.foundation_plate_group_id = foundation.plate_group_id.astype(np.int16)

        self.plates = []
        ocean = fields["crust_kind"] == 0
        fallback_age = float(np.mean(fields["crust_age_myr"][ocean])) \
            if ocean.any() else 80.0
        for pid in range(foundation.plate_count):
            on_plate = (fields["plate_id"] == pid) & ocean
            age = (float(np.mean(fields["crust_age_myr"][on_plate]))
                   if on_plate.any() else fallback_age)
            continental_share = float(np.mean(
                fields["crust_kind"][fields["plate_id"] == pid])) \
                if (fields["plate_id"] == pid).any() else 0.0
            self.plates.append(Plate(
                pid, foundation.plate_seed_xyz[pid].astype(float),
                continental_share >= 0.5, age,
                foundation.plate_euler_xyz[pid].astype(float),
                float(foundation.plate_speed_deg_myr[pid])))

        self.plate_id = fields["plate_id"].astype(np.int32)
        dots = np.stack([
            np.einsum("ijk,k->ij", g.xyz, plate.seed_xyz)
            for plate in self.plates])
        self.plate_junctions_before = count_four_way_junctions(self.plate_id)
        self.plate_id, self.plate_junction_cells_reassigned = \
            repair_four_way_junctions(
                self.plate_id, dots,
                max_passes=cfg.plate_junction_repair_passes)
        self.plate_junctions_after = count_four_way_junctions(self.plate_id)

        continental = fields["crust_kind"] > 0
        distance_in, _ = jump_flood_distance(g, ~continental)
        distance_out, _ = jump_flood_distance(g, continental)
        signed = np.where(continental, distance_in, -distance_out)
        # The history grid carries the large-scale coastline. High-resolution
        # coherent detail removes its pixel stair-step without inventing a new
        # continent or changing the selected era's topology.
        margin_detail = self.noise.fbm(
            g.xyz, 5, 8.0, 2.05, 0.5, offset=517.0) * 85.0
        self.craton_field = signed + margin_detail
        self.continental_mask = self.craton_field > 0.0
        self.crust_fraction = float(
            g.cell_area_km2[self.continental_mask].sum() / g.total_area_km2)
        self.craton_scale = 1.0
        self.shape_temper = 1.0
        self.cratons = []
        self.foundation_terrane_id = fields["terrane_id"].astype(np.int16)
        self.foundation_crust_age_myr = fields["crust_age_myr"].astype(np.float32)
        self.foundation_crust_thickness_km = fields[
            "crust_thickness_km"].astype(np.float32)
        self.foundation_rift_progress = fields["rift_progress"].astype(np.float32)
        self.foundation_elevation_m = fields["elevation_m"].astype(np.float32)
        # What the era's crust went through and where its seas lay: the ore
        # belts and the fossil beds and limestone the resources read
        # (world/resources.py, world/deposits.py). None for an era saved
        # without them.
        self.foundation_event_mask = fields.get("event_mask")
        self.foundation_shelf_sea_myr = fields.get("shelf_sea_myr")
        self.foundation_warm_shelf_myr = fields.get("warm_shelf_myr")
        self._apply_author_motions()

        vel = np.zeros(g.xyz.shape)
        for plate in self.plates:
            mask = self.plate_id == plate.id
            value = plate.velocity(g.xyz)
            vel[mask] = value[mask]
        self.vel_vec = vel
        self.vel_e = np.einsum("ijk,ijk->ij", vel, self.east)
        self.vel_n = np.einsum("ijk,ijk->ij", vel, self.north)
        self.vel_mag = np.hypot(self.vel_e, self.vel_n)

    # -- 1b. cratons ------------------------------------------------------

    def _temperate_pull(self, v):
        """
        Slide a point on the sphere away from the poles, keeping its longitude.

        `craton_max_latitude_deg` sets where continental nuclei stop being
        placed. The squeeze is a tanh rather than a clamp: a hard cut-off piles
        every affected craton onto the same parallel and draws a visible
        straight edge across the map. It acts only in the last stretch below
        the limit (`ease_latitude`), so everywhere else nuclei keep the even
        spread they were drawn with.

        Note this positions the *nucleus*. A craton still grows outward by up to
        its own radius, so land reaches roughly `craton_radius_km` (~15 deg)
        further poleward than the limit itself.
        """
        if disc_shape.is_disc(self.cfg):
            # A disc's nuclei stand on the disc (world/disc_shape.py).
            return disc_shape.squeeze(v, self.cfg)
        lim_deg = self.cfg.craton_max_latitude_deg
        low_deg = float(self.cfg.craton_min_latitude_deg)
        if lim_deg >= 89.0 and low_deg <= 0.0:
            return v
        lim = np.deg2rad(lim_deg)
        lat = np.arcsin(np.clip(v[2], -1.0, 1.0))
        lon = np.arctan2(v[1], v[0])
        if lim_deg < 89.0:
            lat = ease_latitude(lat, lim)
        if low_deg > 0.0:
            # A temperate world: no nucleus in the tropics either.
            lat = away_from_equator(lat, np.deg2rad(low_deg), np.deg2rad(min(lim_deg, 90.0)))
        return np.array([np.cos(lat) * np.cos(lon),
                         np.cos(lat) * np.sin(lon),
                         np.sin(lat)])

    def _craton_query_points(self, temper):
        """Where each cell is measured from when asking how far a craton is.

        Domain warp: bending the query point before measuring distance to a
        craton is what turns cones into coastlines. It is applied to position
        rather than to the result, so the whole landmass deforms coherently
        instead of just getting a fuzzy edge.
        """
        cfg, g = self.cfg, self.grid
        warp = np.stack(
            [self.noise.fbm(g.xyz, 5, 1.45, 2.05, 0.55, offset=310.0 + 41.0 * k)
             for k in range(3)],
            axis=-1,
        )
        self._report(0.23)
        # A second warp an octave and a half below the first. The fine one
        # crinkles the shore; this one moves whole stretches of it, which is
        # what puts a Hudson Bay or a Bay of Biscay into an outline instead of
        # a uniform wobble.
        gulf = np.stack(
            [self.noise.fbm(g.xyz, 3, cfg.craton_gulf_scale, 2.0, 0.5,
                            offset=770.0 + 53.0 * k)
             for k in range(3)],
            axis=-1,
        )
        self._report(0.27)
        # The warp follows the world's temperament only as its square root:
        # applied in full, a lobed world did not merely grow gulfs, it tore its
        # continents into an archipelago.
        wq = g.xyz + warp * cfg.craton_warp \
            + gulf * cfg.craton_gulf_warp * np.sqrt(temper)
        wq /= np.linalg.norm(wq, axis=-1, keepdims=True)
        return wq

    def _crust_budget(self):
        """The share of the globe continental crust must cover.

        There has to be enough crust to stand the requested land on. Sea level
        is solved by bisection to hit `target_land_fraction` whatever the
        cost, so asking for more land than there is continental crust does not
        fail -- it drains the sea into the ocean basins until enough *seafloor*
        is exposed to make up the difference. The result is a world whose
        median ground sits above 2,000 m and whose biomes are two-fifths bare
        alpine rock: pale, dead, and with no explanation offered to whoever
        asked for 40% land. Earth carries about 1.35 times as much continental
        crust as it has dry land, the surplus being continental shelf; the
        same ratio is the floor here.
        """
        cfg = self.cfg
        want_crust = cfg.target_land_fraction * CRUST_TO_LAND
        crust_fraction = float(cfg.continental_crust_fraction)
        # A world with no ocean keeps its crust as configured: its land is the
        # continents *and* the dry ocean basins between them (see `run`).
        if want_crust > crust_fraction and not is_dry_world(cfg):
            _note_crust_adjustment(
                cfg.target_land_fraction, crust_fraction, min(want_crust, 0.92))
            crust_fraction = min(want_crust, 0.92)
        if disc_shape.is_disc(cfg):
            # The fractions are the disc's: its crust is all on the disc.
            crust_fraction *= disc_shape.cap_share(cfg)
        self.crust_fraction = crust_fraction
        return crust_fraction

    def build_cratons(self):
        """
        Continental crust is laid down as cratons, not as whole plates.

        A plate is a slab of lithosphere; a continent is the buoyant, ancient
        crust riding on top of one. Tying the two together forces every pair of
        neighbouring continental plates to weld into one supercontinent. Seeding
        cratons independently gives control over how many continents there are,
        how big they are and how far apart -- and it is what actually happens:
        real continents are collages of cratons stitched by old orogenies.
        """
        cfg, g, rng = self.cfg, self.grid, self.rng
        plan = continent_plan(cfg)
        if plan is not None:
            return self._build_counted_continents(plan)
        n = cfg.n_cratons

        def unit(v):
            return v / np.linalg.norm(v)

        temperate = self._temperate_pull

        # Cratons cluster into assembly zones instead of spreading evenly: some
        # weld into large composite continents, others sit alone as island
        # continents. Evenly spaced nuclei produce a board of near-identical
        # round islands, which is the one thing real geography never looks like.
        cand = rng.normal(size=(400, 3))
        cand /= np.linalg.norm(cand, axis=1, keepdims=True)
        cand = np.array([temperate(c) for c in cand])
        centres = [cand[0]]
        while len(centres) < cfg.n_assemblies:
            d = np.min(np.arccos(np.clip(cand @ np.array(centres).T, -1, 1)), axis=1)
            centres.append(cand[int(rng.choice(np.argsort(d)[-8:]))])
        centres = np.array(centres)

        pts = []
        for k in range(n):
            base = centres[k % len(centres)]
            if k >= len(centres) and rng.random() < cfg.lone_craton_chance:
                base = centres[int(rng.integers(len(centres)))]
                spread = rng.uniform(0.30, 0.62)      # radians away: a loner
            else:
                spread = rng.uniform(0.0, 0.20)       # welded into the assembly
            off = rng.normal(size=3)
            off = unit(off - off.dot(base) * base)
            pts.append(temperate(unit(base * np.cos(spread) + off * np.sin(spread))))
        pts = np.array(pts)

        # A few large cratons and several small ones, like the real inventory.
        radii = rng.lognormal(np.log(cfg.craton_radius_km), 0.42, n)
        radii = np.clip(radii, cfg.craton_radius_km * 0.42, cfg.craton_radius_km * 2.0)

        # Author nuclei replace the first entries, after both draws above, so
        # an unconstrained world consumes the identical random stream.
        pinned_cratons = self._pinned_cratons(n)
        for index, craton in enumerate(pinned_cratons):
            pts[index] = craton["seed_xyz"]
            radii[index] = craton["radius_km"]

        # This world's temperament. Drawn once per world from a lognormal, so
        # most planets sit near the configured shaping and a rare one comes out
        # far more lobed than the rest -- variety between worlds, not just
        # within one.
        spread = max(0.0, float(cfg.craton_shape_spread))
        temper = float(rng.lognormal(0.0, spread)) if spread > 0 else 1.0
        temper = float(np.clip(temper, 0.55, 2.2))
        self.shape_temper = temper

        self.cratons = []
        for k in range(n):
            # Lobes are laid down as a random walk out from the nucleus, so a
            # craton comes out elongated and branching rather than circular.
            # The walk has to actually leave the nucleus to do that: at half a
            # radius per step with arms nearly as wide as the parent, every
            # craton was a clump of overlapping discs, and a union of
            # overlapping discs is a potato whatever you do to its edge.
            lobes = []
            cursor, r = pts[k], radii[k]
            reach = cfg.craton_lobe_reach * temper
            for _ in range(int(rng.integers(3, 8))):
                lobes.append((cursor, r))
                off = rng.normal(size=3)
                off = unit(off - off.dot(cursor) * cursor)
                ang = r / g.radius_km * rng.uniform(0.65, 1.35) * reach
                cursor = unit(cursor * np.cos(ang) + off * np.sin(ang))
                r = radii[k] * cfg.craton_lobe_taper * rng.uniform(0.75, 1.25)
            entry = {"centre": pts[k], "radius_km": float(radii[k]),
                     "lobes": lobes}
            if k < len(pinned_cratons):
                entry["intent_id"] = pinned_cratons[k]["id"]
                entry["intent_name"] = pinned_cratons[k]["name"]
            self.cratons.append(entry)

        wq = self._craton_query_points(temper)

        # Continental-ness as a signed distance: >0 inside continental crust.
        # A lobe's distance to every cell does not depend on the scale the
        # search below tries, so the first CRATON_DISTANCE_CACHE_BYTES of
        # them are worked out once and read back on every try: the same
        # planes, so the same field.
        lobes = [(c, r) for cr in self.cratons for c, r in cr["lobes"]]
        plane_bytes = max(1, int(np.prod(self.plate_id.shape)) * 8)
        kept = CRATON_DISTANCE_CACHE_BYTES // plane_bytes
        distances = {}

        def field(scale):
            best = np.full(self.plate_id.shape, -1e9)
            for index, (c, r) in enumerate(lobes):
                reach = distances.get(index)
                if reach is None:
                    reach = tectonic_math.craton_distance(wq, c, g.radius_km)
                    if index < kept:
                        distances[index] = reach
                best = np.maximum(best, r * scale - reach)
            return best

        # Rescale the whole inventory so continental crust covers the configured
        # fraction of the globe; that is what fixes the land budget.
        crust_fraction = self._crust_budget()
        scale = 1.0
        for _ in range(24):
            f = field(scale)
            frac = float(g.cell_area_km2[f > 0].sum() / g.total_area_km2)
            if abs(frac - crust_fraction) < 0.004:
                break
            scale *= (crust_fraction / max(frac, 1e-4)) ** 0.45
        self.craton_scale = scale
        # What an author's pinned radius actually became after the global
        # crust-fraction rescale. Reported, not hidden.
        self._note_intent_if_active("applied_scale", round(float(scale), 4))
        self.craton_field = field(scale)
        self.continental_mask = self.craton_field > 0.0
        self._report(0.35)

    # -- 1c. a counted world ----------------------------------------------

    def _pull_to(self, v, lim_deg):
        """`_temperate_pull` against a latitude limit other than the config's."""
        if disc_shape.is_disc(self.cfg):
            return disc_shape.squeeze(v, self.cfg)
        low_deg = float(self.cfg.craton_min_latitude_deg)
        if lim_deg >= 89.0 and low_deg <= 0.0:
            return v
        lim = np.deg2rad(lim_deg)
        lat = np.arcsin(np.clip(v[..., 2], -1.0, 1.0))
        lon = np.arctan2(v[..., 1], v[..., 0])
        if lim_deg < 89.0:
            lat = ease_latitude(lat, lim)
        if low_deg > 0.0:
            lat = away_from_equator(lat, np.deg2rad(low_deg), np.deg2rad(min(lim_deg, 90.0)))
        return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                         np.sin(lat)], axis=-1)

    def _zone_centres(self, plan, lim_deg):
        """Where each zone of continents is centred.

        Cold zones take the poles, north first; a third or fourth cold zone
        sits at high latitude between them. The rest are spread as far apart
        as the temperate band allows, so each zone gets its own stretch of
        latitude and with it its own climate.
        """
        rng = self.rng
        zones, cold = plan["zones"], plan["cold"]
        centres = []
        for k in range(cold):
            if k < 2:
                lat = np.pi / 2 if k == 0 else -np.pi / 2
            else:
                lat = np.deg2rad(68.0) * (1 if k % 2 == 0 else -1)
            lon = rng.uniform(-np.pi, np.pi)
            centres.append([np.cos(lat) * np.cos(lon),
                            np.cos(lat) * np.sin(lon), np.sin(lat)])
        cand = rng.normal(size=(600, 3))
        cand /= np.linalg.norm(cand, axis=1, keepdims=True)
        cand = self._pull_to(cand, lim_deg)
        warm = zones - cold
        if cold and warm > 1:
            # Farthest from the poles is the equator, and three zones on the
            # equator share one climate. Stagger them from north to south
            # instead, around the globe, so each has a latitude of its own.
            reach = np.deg2rad(min(lim_deg, 35.0 if cold >= 2 else 45.0))
            phase = rng.uniform(-np.pi, np.pi)
            for k in range(warm):
                lat = reach * (1.0 - 2.0 * k / (warm - 1))
                if cold == 1:
                    lat -= reach * 0.5         # away from the one cold pole
                lon = phase + 2.0 * np.pi * k / warm
                centres.append([np.cos(lat) * np.cos(lon),
                                np.cos(lat) * np.sin(lon), np.sin(lat)])
        if not centres and zones:
            centres.append(cand[0])
        while len(centres) < zones:
            d = np.min(np.arccos(np.clip(cand @ np.array(centres).T, -1, 1)),
                       axis=1)
            centres.append(cand[int(rng.choice(np.argsort(d)[-6:]))])
        if disc_shape.is_disc(self.cfg):
            # A disc's zones, cold ones too, lie on the disc.
            return disc_shape.squeeze(np.array(centres, dtype=float), self.cfg)
        return np.array(centres, dtype=float)

    def _zone_split(self, xyz, centres, gaps):
        """Signed distance, km, from each point to the edge of its zone's moat.

        Zones are the spherical Voronoi cells of their centres, measured on
        the true sphere rather than the warped one, because an isolated zone
        is a promise: every point of zone A kept at least g/2 from the great
        circle that bisects A and B, and every point of B likewise, puts any
        two of them at least g apart -- the path between them has to cross
        that circle. Positive inside a zone's usable ground, negative in the
        moat. Returns (zone of each point, split, split against isolated
        neighbours only).
        """
        R = self.grid.radius_km
        dots = np.einsum("...k,zk->...z", xyz, centres)
        zone = np.argmax(dots, axis=-1)
        split = np.full(zone.shape, 1e9)
        isolated = np.full(zone.shape, 1e9)
        count = len(centres)
        for a in range(count):
            mine = zone == a
            if not mine.any():
                continue
            for b in range(count):
                if a == b:
                    continue
                norm = float(np.linalg.norm(centres[a] - centres[b]))
                if norm < 1e-9:
                    continue
                edge = R * np.arcsin(np.clip(
                    (dots[..., a] - dots[..., b]) / norm, -1.0, 1.0))
                value = edge - gaps[a, b] / 2.0
                split = np.where(mine, np.minimum(split, value), split)
                if gaps[a, b] > ZONE_GAP_KM:
                    isolated = np.where(mine, np.minimum(isolated, value),
                                        isolated)
        return zone, split, isolated

    @staticmethod
    def _reachable_from(mask, owner, starts):
        """Cells of `mask` joined to their owner's start cell within `owner`.

        A flood by repeated neighbour steps, four-connected, wrapping in
        longitude. It stops when a pass adds nothing, which is a continent's
        width in cells: tens of passes, each a handful of array operations.
        """
        reach = np.zeros(mask.shape, dtype=bool)
        for c, (row, col) in enumerate(starts):
            if mask[row, col] and owner[row, col] == c:
                reach[row, col] = True
        while True:
            grown = reach.copy()
            for shift in (1, -1):
                side = np.roll(reach, shift, axis=1) \
                    & (np.roll(owner, shift, axis=1) == owner)
                grown |= side
            grown[1:] |= reach[:-1] & (owner[:-1] == owner[1:])
            grown[:-1] |= reach[1:] & (owner[1:] == owner[:-1])
            grown &= mask
            if np.array_equal(grown, reach):
                return reach
            reach = grown

    def _build_counted_continents(self, plan):
        """Lay down the number of continents the author asked for.

        The craton assemblies make four to six continents on nearly every
        seed, because five clusters of cratons on a sphere touch wherever
        their shelves do; given thirty clusters, they still made about ten,
        welded across their shelves and orogens. Here each
        continent is its own nucleus, placed as far from the others as its
        zone allows, sized from the land budget so thirty of them fit, and
        kept apart by a moat: a band of open sea along the line halfway
        between each pair. The moat follows the continents' own warped
        shapes, so their facing coasts are curved rather than ruled.
        """
        cfg, g, rng = self.cfg, self.grid, self.rng
        R = g.radius_km
        target, zones = plan["continents"], plan["zones"]
        crust_fraction = self._crust_budget()
        # Each continent's share of the crust, as a disc. Arms and gulfs
        # spread it, and the rescale below settles the real size.
        radius = float(np.sqrt(crust_fraction * g.total_area_km2
                               / target / np.pi))
        # Thirty nuclei squeezed into the temperate band touch each other;
        # the band opens toward the poles as the count rises.
        need = min(1.0, target * np.pi * (radius + CONTINENT_GAP_KM) ** 2
                   / (0.55 * g.total_area_km2))
        lim_deg = float(np.clip(np.rad2deg(np.arcsin(need)),
                                cfg.craton_max_latitude_deg, 78.0))

        # Zones, and the gap each pair keeps. Cold zones come first, so the
        # first `isolated` of them are the ones cut off.
        centres = self._zone_centres(plan, lim_deg)
        isolated = np.arange(zones) < plan["isolated"]
        # The sea between zones that can still reach each other: the default
        # strait-and-sea width, or an ocean an author asked to be wide.
        zone_gap = max(ZONE_GAP_KM, float(getattr(cfg, "continent_zone_gap_km", ZONE_GAP_KM)))
        gaps = np.full((zones, zones), zone_gap)
        gaps[isolated, :] = max(ISOLATION_GAP_KM, zone_gap)
        gaps[:, isolated] = max(ISOLATION_GAP_KM, zone_gap)
        self.continent_zone_centres = centres
        self.continent_zone_cold = np.arange(zones) < plan["cold"]
        self.continent_zone_isolated = isolated

        # Nuclei: farthest-point sampling inside each zone's usable ground,
        # with the zone's own edge counted as a neighbour so continents stay
        # off the moat. Cold zones draw from the whole sphere; the rest from
        # the temperate band.
        raw = rng.normal(size=(5000, 3))
        raw /= np.linalg.norm(raw, axis=1, keepdims=True)
        if disc_shape.is_disc(cfg):
            raw = disc_shape.squeeze(raw, cfg)
        pulled = self._pull_to(raw, lim_deg)
        sets = {True: (raw,) + self._zone_split(raw, centres, gaps)[:2],
                False: (pulled,) + self._zone_split(pulled, centres, gaps)[:2]}
        per_zone = [target // zones + (1 if k < target % zones else 0)
                    for k in range(zones)]
        nuclei, zone_of = [], []
        for z in range(zones):
            cand, owner, split = sets[bool(self.continent_zone_cold[z])]
            inside = (owner == z) & (split > 0.6 * radius)
            if inside.sum() < per_zone[z]:
                inside = owner == z
            if not inside.any():
                inside = np.argsort(-(cand @ centres[z]))[:per_zone[z] * 4]
                pool, room = cand[inside], np.full(len(inside), R)
            else:
                pool, room = cand[inside], split[inside]
            chosen = [pool[int(rng.integers(len(pool)))]]
            while len(chosen) < per_zone[z]:
                apart = np.min(np.arccos(np.clip(
                    pool @ np.array(chosen).T, -1, 1)), axis=1) * R
                score = np.minimum(apart, 2.0 * np.maximum(room, 0.0))
                chosen.append(pool[int(rng.choice(np.argsort(score)[-4:]))])
            nuclei.extend(chosen)
            zone_of.extend([z] * len(chosen))

        # A continent is one craton or two welded ones, sizes close to the
        # budget: asked for thirty, an author means thirty, not four giants
        # and a scatter of islands under the counting threshold.
        temper = float(np.clip(rng.lognormal(0.0, max(
            0.0, float(cfg.craton_shape_spread))), 0.55, 2.2)) \
            if cfg.craton_shape_spread > 0 else 1.0
        self.shape_temper = temper
        reach = cfg.craton_lobe_reach * temper * 0.7

        def unit(v):
            return v / np.linalg.norm(v)

        def offset(point, angle):
            off = rng.normal(size=3)
            off = unit(off - off.dot(point) * point)
            return unit(point * np.cos(angle) + off * np.sin(angle))

        self.cratons = []
        continent_lobes = []
        for c, (nucleus, zone) in enumerate(zip(nuclei, zone_of)):
            size = radius * float(np.clip(rng.lognormal(0.0, 0.22), 0.6, 1.5))
            seeds = [(nucleus, size * 0.85)]
            if rng.random() < 0.55:
                seeds.append((offset(nucleus, 0.6 * size / R),
                              size * rng.uniform(0.5, 0.75)))
            lobes_here = []
            for centre, r0 in seeds:
                lobes, cursor, r = [], centre, r0
                for _ in range(int(rng.integers(2, 5))):
                    lobes.append((cursor, r))
                    cursor = offset(cursor,
                                    r / R * rng.uniform(0.65, 1.35) * reach)
                    r = r0 * cfg.craton_lobe_taper * rng.uniform(0.75, 1.25)
                self.cratons.append({"centre": centre, "radius_km": float(r0),
                                     "lobes": lobes, "continent": c,
                                     "zone": int(zone)})
                lobes_here.extend(lobes)
            continent_lobes.append(lobes_here)

        wq = self._craton_query_points(temper)
        _, zone_split, isolated_split = self._zone_split(g.xyz, centres, gaps)

        count = len(continent_lobes)
        # As in build_cratons: a lobe's distances do not depend on the scale
        # being tried, so they are kept, up to CRATON_DISTANCE_CACHE_BYTES.
        distances = {}
        room = [CRATON_DISTANCE_CACHE_BYTES]

        def fields(scale, grow, step):
            q = wq[::step, ::step]
            first = np.full(q.shape[:2], -1e9)
            second = np.full(q.shape[:2], -1e9)
            owner = np.zeros(q.shape[:2], dtype=np.int32)
            for c, lobes in enumerate(continent_lobes):
                own = np.full(q.shape[:2], -1e9)
                for index, (centre, r) in enumerate(lobes):
                    reach = distances.get((step, c, index))
                    if reach is None:
                        reach = tectonic_math.craton_distance(q, centre, R)
                        if reach.nbytes <= room[0]:
                            distances[(step, c, index)] = reach
                            room[0] -= reach.nbytes
                    own = np.maximum(own, r * scale * grow[c] - reach)
                second = np.maximum(second, np.minimum(first, own))
                owner = np.where(own > first, c, owner)
                first = np.maximum(first, own)
            # Halved, so the moat edge reads as a distance: walking toward
            # the midline raises one field and lowers the other.
            split = np.minimum((first - second - CONTINENT_GAP_KM) / 2.0,
                               zone_split[::step, ::step])
            return np.minimum(first, split), split, owner

        # The same rescale as the cratons, measured on a coarser sample of
        # the grid: a hundred lobes at full resolution for every step of the
        # search would cost more than the rest of the tectonics. Each
        # continent is also grown or shrunk toward its own share, because a
        # moat cuts crowded continents and spares lonely ones, and a
        # continent trimmed below the counting threshold is one the author
        # asked for and did not get.
        share = rng.lognormal(0.0, 0.18, count)
        grading = float(cfg.continent_size_grading)
        if grading != 1.0:
            # "Two large and two small": the first half of the nuclei, which
            # sit wherever farthest-point sampling put them, take the larger
            # shares. Read after the draw, so the random stream is the same.
            share = share * np.where(np.arange(count) < count // 2, grading, 1.0)
        share /= share.sum()
        step = max(1, g.w // 360)
        area = g.cell_area_km2[::step, ::step]
        scale, grow = 1.0, np.ones(count)
        for _ in range(24):
            crust, _, owner = fields(scale, grow, step)
            frac = float(area[crust > 0].sum() / area.sum())
            held = np.bincount(owner[crust > 0], weights=area[crust > 0],
                               minlength=count) / area.sum()
            want = share * crust_fraction
            even = np.abs(held / np.maximum(want, 1e-9) - 1.0).max() < 0.08
            if abs(frac - crust_fraction) < 0.004 and even:
                break
            scale *= (crust_fraction / max(frac, 1e-4)) ** 0.45
            grow = np.clip(grow * (want / np.maximum(held, want * 0.05))
                           ** 0.3, 0.4, 2.5)
            grow /= tectonic_math.exp(np.mean(np.log(grow)))
        self.craton_scale = scale
        crust, split, owner = fields(scale, grow, 1)
        # The moat above is measured in the warped space the shapes live in,
        # and a strong warp can squeeze it to less than a cell, which is a
        # land bridge. Measured again on the true sphere, from the line where
        # one continent's ground gives way to the next, it holds everywhere.
        edge = ((owner != np.roll(owner, 1, axis=1))
                | (owner != np.roll(owner, -1, axis=1)))
        edge[1:] |= owner[1:] != owner[:-1]
        edge[:-1] |= owner[:-1] != owner[1:]
        if edge.any():
            to_edge, _ = jump_flood_distance(g, edge)
            split = np.minimum(split, to_edge - CONTINENT_GAP_KM / 2.0)
        # An arm that reaches round a neighbour is cut off by that
        # neighbour's moat and would float free as a continent nobody asked
        # for. Keep only the ground each nucleus can walk to over its own
        # crust; the rest goes under the shelf.
        crust = np.minimum(crust, split)
        # Each continent is walked from the deepest point of its own ground,
        # which is its body even where a neighbour's arm reaches its nucleus.
        starts = [np.unravel_index(int(np.argmax(np.where(
            owner == c, crust, -np.inf))), owner.shape) for c in range(count)]
        held = self._reachable_from(crust > 0.0, owner, starts)
        cut = (crust > 0.0) & ~held
        if cut.any() and held.any():
            # Its margin goes down with it. Only the crust itself used to be
            # sunk, so the slope around it -- still a few tens of kilometres
            # below zero -- was lifted by the coast warp into a ring of shelf
            # in open ocean: the outline of a continent with nothing inside.
            # The margin is the ground nearer the cut-off crust than any
            # held crust, out to a moat's width.
            to_cut, _ = jump_flood_distance(g, cut)
            to_held, _ = jump_flood_distance(g, held)
            cut |= (to_cut < to_held) & (crust > -CONTINENT_GAP_KM)
        split = np.where(cut, np.minimum(split, -CONTINENT_GAP_KM / 2.0), split)
        self.craton_field = np.minimum(crust, split)
        self.continent_split = split
        # A moat wider than the reachable-zone sea is kept clear of islands,
        # whether its zone is cut off or only a wide ocean away: one volcanic
        # stepping stone would make the ocean crossable.
        self.isolation_split = (isolated_split
                                if isolated.any() or zone_gap > ZONE_GAP_KM else None)
        self.continental_mask = self.craton_field > 0.0
        self._report(0.35)

    # -- 2. boundaries ----------------------------------------------------

    def refit_plates_to_land(self, land, *, max_continental=None):
        """Re-seed the plate mosaic on a coastline the author supplied.

        An imported map arrives after the plates are already drawn. The run
        simulates a plate mosaic, builds relief from it, and then the imported
        heightfield replaces that relief wholesale -- so the world keeps a
        plate mosaic belonging to continents that no longer exist. Everything
        downstream that reads plates reads it: the tectonics sheet, the
        geological survey, bedrock, resources, earthquake and volcanic
        country. Boundaries slice through the author's continents at random,
        and none of their mountains sit anywhere a mountain would be.

        A tester asked for this in one line: "maybe work on having the imports
        generate tectonics so that itll generate stuff right."

        So the mosaic is drawn again, this time around the landmasses that
        actually exist: one plate seeded at the centre of each major landmass,
        the rest of the seeds kept where they fell in open ocean. Plate
        motions, ages and craton crust are not touched -- only where the
        boundaries lie -- so this re-fits the mosaic rather than re-running
        the tectonic history.

        Returns a small report, or None when there is nothing to fit to.
        """
        from .analysis import label_components

        g = self.grid
        land = np.asarray(land, dtype=bool)
        if land.shape != self.plate_id.shape or not land.any():
            return None
        plate_count = len(self.plates)
        if plate_count < 2:
            return None

        # Half the mosaic at most: a world whose every plate is centred on a
        # continent has no ocean plates left to subduct beneath them, and the
        # boundaries all end up on land again for the opposite reason.
        cap = max(1, plate_count // 2 if max_continental is None
                  else int(max_continental))

        labels, components = label_components(g, land)
        # Biggest first, by measured area rather than by cell count: cells
        # near the poles cover far less ground than cells at the equator.
        ranked = sorted(components,
                        key=lambda row: float(row.get("area_km2") or 0.0),
                        reverse=True)[:cap]
        if not ranked:
            return None

        seeds = np.stack([p.seed_xyz for p in self.plates])
        # Keep the generated seeds that already sit in open water; they become
        # the ocean plates the continents move against.
        ocean_seed_ids = [pid for pid in range(plate_count)
                          if not self._seed_is_on(land, seeds[pid])]

        # Seeding a plate at each landmass *centre* and taking the nearest
        # seed was the obvious thing and it is wrong: measured on a real
        # imported world it put MORE boundary on the author's land than the
        # generated mosaic did (40.0% -> 43.7%), because the boundary between
        # two continental seeds still has to fall somewhere, and the shortest
        # line between them runs over the ground in between.
        #
        # So the flood starts from every cell of a landmass at once, not from
        # its centre. Each landmass is one connected component, so it is
        # wholly claimed before the flood leaves the shore, and a boundary
        # cannot cross land at all. What is left to divide is the water, and
        # the ocean seeds divide it -- which is where ridges are anyway.
        owner = np.full(land.shape, -1, dtype=np.int32)
        fitted = []
        for index, component in enumerate(ranked):
            mask = self._component_mask(labels, component)
            if mask is None or not mask.any():
                continue
            pid = ocean_seed_ids.pop() if ocean_seed_ids else index
            owner[mask] = pid
            centre = self._component_centre_from_mask(mask)
            if centre is not None:
                seeds[pid] = centre
                self.plates[pid].seed_xyz = centre
            fitted.append(pid)

        if not fitted:
            return None

        # Land the cap left out is flooded like water rather than keeping its
        # old plate id. Pinning it was measurably worse: a small island with a
        # plate to itself turns its whole coastline into a plate boundary, and
        # a world of islands ends up with more boundary on land than the
        # mosaic it replaced. A small island belongs to a bigger plate, which
        # is what the flood gives it.
        for pid in range(plate_count):
            if pid in fitted:
                continue
            index = int(np.argmax(np.einsum("ijk,k->ij", g.xyz, seeds[pid])))
            if owner.flat[index] < 0:
                owner.flat[index] = pid

        self.plate_id = self._flood_plate_owners(owner)
        self.plate_junctions_before = count_four_way_junctions(self.plate_id)
        self.plate_junctions_after = self.plate_junctions_before
        self.plate_junction_cells_reassigned = 0
        self._refresh_plate_velocities()
        self.classify_boundaries()
        return {
            "kind": "import_plate_refit",
            "plates": plate_count,
            "landmasses_fitted": len(fitted),
            "continental_plate_ids": sorted(fitted),
        }

    def _flood_plate_owners(self, owner):
        """Grow every seeded region outward together until the world is full.

        Equal-speed growth from all seeds at once, so the line where two
        regions meet is the midline between them. Longitude wraps; latitude
        does not, matching how landmasses are labelled.
        """
        owner = owner.astype(np.int32, copy=True)
        while True:
            empty = owner < 0
            if not empty.any():
                break
            filled = None
            for shifted in (
                np.roll(owner, 1, axis=1), np.roll(owner, -1, axis=1),
                np.vstack([owner[:1], owner[:-1]]),
                np.vstack([owner[1:], owner[-1:]]),
            ):
                take = empty & (shifted >= 0)
                if not take.any():
                    continue
                owner[take] = shifted[take]
                empty = owner < 0
                filled = True
            if not filled:
                # Nothing reachable is left unassigned; the rest is isolated.
                owner[owner < 0] = 0
                break
        return owner

    def _seed_is_on(self, mask, seed_xyz):
        """Whether a plate seed falls on a cell the mask covers."""
        dots = np.einsum("ijk,k->ij", self.grid.xyz, seed_xyz)
        index = int(np.argmax(dots))
        return bool(mask.flat[index])

    def _component_mask(self, labels, component):
        """One landmass as a boolean mask over the grid.

        `label_components` reports a component's cells as (row, column)
        pairs, not as flat indices. Reading them as flat indices produced a
        mask scattered across the wrong half of the world, which is how the
        first two attempts at this measured worse than the mosaic they were
        replacing.
        """
        cells = np.asarray(component.get("cells"))
        if cells.ndim == 2 and cells.shape[1] == 2 and cells.size:
            mask = np.zeros(labels.shape, dtype=bool)
            mask[cells[:, 0].astype(np.int64), cells[:, 1].astype(np.int64)] = True
            return mask
        return labels == int(component.get("id", -1))

    def _component_centre_from_mask(self, mask):
        """A landmass centre as a unit vector, averaged on the sphere.

        A mean of latitudes and longitudes is wrong for anything crossing the
        seam -- a continent spanning 170°E to 170°W would be centred in the
        middle of the wrong ocean. Averaging the cells' own unit vectors has
        no seam to cross.
        """
        if not mask.any():
            return None
        centre = self.grid.xyz[mask].mean(axis=0)
        norm = float(np.linalg.norm(centre))
        if not np.isfinite(norm) or norm < 1e-9:
            return None
        return centre / norm

    def _assign_plate_cells(self, seeds):
        """The Voronoi assignment, warped and repaired, from given seeds.

        Lifted out of `build_plates` so a re-fit runs exactly the same
        assignment rather than a second implementation of it that drifts.
        """
        cfg, g = self.cfg, self.grid
        warp = np.stack(
            [
                self.noise.fbm(g.xyz, 4, 1.7, 2.0, 0.55, offset=k * 31.7)
                for k in range(3)
            ],
            axis=-1,
        )
        q = g.xyz + warp * cfg.plate_boundary_warp
        q /= np.linalg.norm(q, axis=-1, keepdims=True)
        dots = np.stack([np.einsum("ijk,k->ij", q, seed) for seed in seeds])
        self.plate_id = np.argmax(dots, axis=0).astype(np.int32)
        self.plate_junctions_before = count_four_way_junctions(self.plate_id)
        self.plate_id, self.plate_junction_cells_reassigned = \
            repair_four_way_junctions(
                self.plate_id, dots,
                max_passes=cfg.plate_junction_repair_passes)
        self.plate_junctions_after = count_four_way_junctions(self.plate_id)

    def _refresh_plate_velocities(self):
        """Velocity of whichever plate now owns each cell."""
        g = self.grid
        vel = np.zeros(g.xyz.shape)
        for plate in self.plates:
            mask = self.plate_id == plate.id
            if not mask.any():
                continue
            v = plate.velocity(g.xyz)
            vel[mask] = v[mask]
        self.vel_vec = vel
        self.vel_e = np.einsum("ijk,ijk->ij", vel, self.east)
        self.vel_n = np.einsum("ijk,ijk->ij", vel, self.north)
        self.vel_mag = np.hypot(self.vel_e, self.vel_n)

    def classify_boundaries(self):
        g, cfg = self.grid, self.cfg
        pid = self.plate_id
        nb = g.neighbors8(pid)

        # A cell is on a boundary if any neighbour belongs to another plate.
        differs = nb != pid[None, :, :]
        if hasattr(self, "foundation_plate_group_id"):
            groups = self.foundation_plate_group_id
            own_group = groups[pid]
            neighbour_group = groups[np.clip(nb, 0, None)]
            # Plates welded by a deep-time suture now share one motion. Their
            # inherited contact remains provenance, not an active transform.
            differs &= neighbour_group != own_group[None, :, :]
        is_boundary = differs.any(axis=0)

        # Direction toward the neighbouring plate, in grid steps.
        # Order matches Grid.neighbors8: N,NE,E,SE,S,SW,W,NW. roll_x(a,-1)
        # fetches the cell to the east, so that neighbour lies at +east.
        off_e = np.array([0, 1, 1, 1, 0, -1, -1, -1], dtype=np.float64)
        off_n = np.array([1, 1, 0, -1, -1, -1, 0, 1], dtype=np.float64)

        wsum = differs.sum(axis=0).astype(np.float64)
        ne = (differs * off_e[:, None, None]).sum(axis=0) / np.maximum(wsum, 1)
        nn = (differs * off_n[:, None, None]).sum(axis=0) / np.maximum(wsum, 1)
        mag = np.hypot(ne, nn)
        ne = np.where(mag > 1e-9, ne / np.maximum(mag, 1e-9), 0.0)
        nn = np.where(mag > 1e-9, nn / np.maximum(mag, 1e-9), 0.0)

        # The dominant "other" plate at each boundary cell.
        other = np.where(is_boundary, nb[0], pid)
        for k in range(8):
            other = np.where(differs[k], nb[k], other)

        # Relative velocity of the other plate w.r.t. ours, at this location.
        ov_e = np.zeros_like(self.vel_e)
        ov_n = np.zeros_like(self.vel_n)
        for p in self.plates:
            m = other == p.id
            if not m.any():
                continue
            v = p.velocity(self.grid.xyz)
            ov_e[m] = np.einsum("ijk,ijk->ij", v, self.east)[m]
            ov_n[m] = np.einsum("ijk,ijk->ij", v, self.north)[m]

        rel_e = ov_e - self.vel_e
        rel_n = ov_n - self.vel_n
        rel_mag = np.hypot(rel_e, rel_n)

        # Positive = the two plates close on each other.
        converge = -(rel_e * ne + rel_n * nn)
        shear = np.abs(-rel_e * nn + rel_n * ne)

        btype = np.full(pid.shape, NONE, dtype=np.int8)

        # Crust type is read per cell, not per plate: what collides is the
        # crust sitting at the suture, and a single plate can carry both.
        own_cont = self.continental_mask
        nb_cont = g.neighbors8(self.continental_mask)
        other_cont = np.zeros_like(own_cont)
        for k in range(8):
            other_cont = np.where(differs[k], nb_cont[k], other_cont)

        ages = np.array([p.age_myr for p in self.plates])
        own_age = ages[pid]
        other_age = ages[np.clip(other, 0, None)]

        frac = np.divide(converge, np.maximum(rel_mag, 1e-9))
        conv = is_boundary & (frac > 0.30)
        div = is_boundary & (frac < -0.30)
        trans = is_boundary & ~conv & ~div

        # An Andean margin is a plate boundary running *offshore* of a
        # continent, not along its shoreline: the trench sits a few hundred
        # kilometres out in oceanic crust, and the arc is built on the
        # continental plate behind it. Testing crust type only in the boundary
        # cell therefore almost never finds one -- it needs the craton edge to
        # coincide with the plate edge to the pixel -- and the world ends up
        # with no coastal cordilleras at all. Ask instead which side has
        # continental crust within reach.
        # Look a few hundred kilometres to either side along the boundary
        # normal, not at the immediately adjacent cell: two neighbouring cells
        # are ~26 km apart and effectively always agree about whether a
        # continent is nearby, so a same-cell comparison never fires.
        d_cont, _ = jump_flood_distance(g, self.continental_mask)
        cont_near = (d_cont < cfg.arc_continent_reach_km).astype(np.float64)

        R = cfg.arc_probe_km
        jj, ii = np.meshgrid(np.arange(g.h), np.arange(g.w), indexing="ij")
        step_y = R / g.dlat_km
        step_x = R / np.maximum(g.dlon_km, 1e-6)

        def probe(sign):
            # +1 probes across the boundary, -1 probes back into our own plate
            y = np.clip(np.rint(jj - sign * nn * step_y).astype(np.int64), 0, g.h - 1)
            x = np.rint(ii + sign * ne * step_x).astype(np.int64) % g.w
            return cont_near[y, x] > 0.5

        other_near = probe(+1)
        near = probe(-1)

        # -- convergent --
        cc = conv & own_cont & other_cont
        btype[cc] = COLLIDE
        oo = conv & ~own_cont & ~other_cont
        btype[oo] = ARC
        co = conv & (own_cont ^ other_cont)
        btype[co] = SUBDUCT
        # Intra-oceanic convergence with a continent close behind one side is
        # an Andean margin, not an island arc.
        andean = conv & ~cc & (near ^ other_near)
        btype[andean] = SUBDUCT

        # Overriding plate: continental crust always wins; between two oceanic
        # plates the older, colder, denser slab goes down.
        over = np.where(own_cont & ~other_cont, pid, np.where(other_cont & ~own_cont, other, -1))
        # On an Andean margin the plate carrying the nearby continent overrides.
        over = np.where((btype == SUBDUCT) & (over < 0),
                        np.where(near, pid, other), over)
        older_is_self = own_age > other_age
        over = np.where(
            (btype == ARC), np.where(older_is_self, other, pid), over
        )
        over = self._one_slab(over, btype, other, fixed=co,
                              older_is_self=older_is_self)
        overriding = np.where(btype != NONE, over, -1).astype(np.int32)

        # -- divergent --
        rr = div & own_cont & other_cont
        btype[rr] = RIFT
        btype[div & ~(own_cont & other_cont)] = RIDGE

        # -- transform --
        btype[trans] = TRANSFORM

        intensity = np.where(conv, np.abs(converge), 0.0)
        intensity = np.where(div, np.abs(converge), intensity)
        intensity = np.where(trans, shear, intensity)
        # Normalise to 0..1 against a plausible maximum closing rate.
        vmax = float(np.percentile(intensity[is_boundary], 96)) if is_boundary.any() else 1.0
        intensity = np.clip(intensity / max(vmax, 1e-9), 0.0, 1.4)

        self.is_boundary = is_boundary
        self.btype = btype
        self.b_intensity = intensity
        # How far a continental transform also opens (0 pure strike-slip or
        # closing, 1 at the divergent edge of the transform class): the
        # transtension pull-apart basins grow from (relief, below).
        self.b_opening = np.where(trans & own_cont & other_cont,
                                  np.clip(-frac / 0.30, 0.0, 1.0), 0.0)
        self.b_overriding = overriding
        self.other_plate = other
        self.rel_speed = rel_mag

    def _one_slab(self, over, btype, other, fixed, older_is_self):
        """One plate goes down along a stretch of trench, not cell by cell.

        A boundary is two rows of cells, one on each plate, and each row
        chose its overriding plate by itself: an island arc's row by which
        plate is younger, an Andean row by which side a continent lies
        nearer, and the probe behind that flickers where the continent is
        about as far as it reaches. Where facing rows chose differently both
        plates were cut -- a deep twice a trench's width with no landward
        wall, the broad hole a tester found in open ocean -- and where the
        choice flickered along the strike the trench changed sides every
        few cells and came apart into a string of short lens-shaped pits.
        On Earth a subduction zone keeps its dip along its length and turns
        over only where the boundary itself is broken.

        So a stretch of trench -- the connected trench cells between one
        pair of plates, both rows -- votes, and every cell in it takes the
        majority. Cells with continental crust at the boundary, where the
        ocean side must go down, count four times, so a continental margin
        keeps its dip; they follow the vote too, because a cell reads its
        crust from one neighbour, and a stray continental cell in an island
        arc is that reading, not a continent. A stretch split nearly evenly
        has no majority to follow, and the older, colder plate goes down,
        as it does under an island arc.
        """
        trench = np.isin(btype, (SUBDUCT, ARC))
        if not trench.any():
            return over
        pid = self.plate_id
        h, w = pid.shape
        n_plates = int(pid.max()) + 1
        low = np.minimum(pid, other)
        pair = np.where(trench, low * n_plates + np.maximum(pid, other), -1)
        # +1 where the stretch's lower-numbered plate goes down, -1 where
        # the other one does, weighted.
        goes_down = np.where(over == pid, other, pid)
        vote = np.where(goes_down == low, 1.0, -1.0) * np.where(fixed, 4.0, 1.0)
        weight = np.where(fixed, 4.0, 1.0)
        verdict = np.zeros(pid.shape)
        seen = np.zeros(pid.shape, dtype=bool)
        for y0, x0 in np.argwhere(trench):
            if seen[y0, x0]:
                continue
            key = pair[y0, x0]
            seen[y0, x0] = True
            stack, stretch = [(int(y0), int(x0))], []
            while stack:
                y, x = stack.pop()
                stretch.append((y, x))
                for dy in (-1, 0, 1):
                    ny = y + dy
                    if ny < 0 or ny >= h:
                        continue
                    for dx in (-1, 0, 1):
                        nx = (x + dx) % w
                        if not seen[ny, nx] and pair[ny, nx] == key:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
            ys, xs = np.array(stretch).T
            verdict[ys, xs] = vote[ys, xs].sum() / weight[ys, xs].sum()
        # The plate that stays up: the higher-numbered one where the lower
        # goes down.
        held = np.where(verdict > 0.0, np.maximum(pid, other), low)
        split = np.abs(verdict) <= TRENCH_POLARITY_SPLIT
        held = np.where(split, np.where(older_is_self, other, pid), held)
        return np.where(trench, held, over)

    # -- 3. relief --------------------------------------------------------

    def _field(self, btype_value):
        """Distance (km) to nearest boundary of a class + its carried metadata."""
        mask = self.btype == btype_value
        if not mask.any():
            big = np.full(self.plate_id.shape, self.grid.radius_km * np.pi)
            z = np.zeros(self.plate_id.shape)
            return big, z, np.full(self.plate_id.shape, -1, dtype=np.int32)
        dist, seed = jump_flood_distance(self.grid, mask)
        self._boundary_seed[btype_value] = seed
        inten = self.b_intensity.reshape(-1)[np.maximum(seed, 0)]
        over = self.b_overriding.reshape(-1)[np.maximum(seed, 0)]
        # Nearest-seed territories leave faint radial seams where they meet.
        # A light smoothing of the distance and intensity fields removes them
        # without changing the geology.
        dist = self.grid.smooth(dist, passes=2, weight=0.5, isotropic=False)
        inten = self.grid.smooth(inten, passes=2, weight=0.5, isotropic=False)
        return dist, inten, over

    def _carry(self, btype_value, field):
        """Read a field where the boundary is and carry it inland unchanged.

        Anything that is a property of a *stretch of belt* -- how its ranges
        are spaced, where they step sideways, which stretch stands highest --
        must be constant across the strike, or it deforms the very structure
        it is supposed to vary. Sampled in three dimensions instead, a noise
        field with any useful wavelength also changes across the width of the
        belt, which bends the ranges into each other's valleys and smears the
        comb straight back into the single hump it was meant to replace.

        The jump flood already knows which boundary cell each point belongs
        to, so carrying the value on those same seeds makes the field constant
        across the strike by construction, for free, and with the belt's own
        segmentation rather than a wavelength guessed against it.
        """
        seed = self._boundary_seed.get(btype_value)
        if seed is None:
            return np.zeros(self.plate_id.shape)
        carried = np.asarray(field).reshape(-1)[np.maximum(seed, 0)]
        return self.grid.smooth(carried, passes=2, weight=0.5, isotropic=False)

    def _drawable_km(self, wavelength_km):
        """The finest wavelength, in km, this grid can draw as landform.

        Without this floor a half-resolution diagnostic run asks for ranges
        two cells apart, draws them one cell wide, and delivers a field of
        speckle -- which the biome coherence check then reports as raster
        noise, correctly. Coarser ranges on a coarser grid is the honest
        answer; one-cell ranges is not.
        """
        cell_km = np.pi * self.grid.radius_km / max(self.grid.h, 1)
        return max(float(wavelength_km), CELLS_PER_LANDFORM * cell_km)

    def _drawable_frequency(self):
        """The same ceiling, for noise frequency rather than kilometres.

        Frequency ``f`` on unit vectors has a wavelength near ``2R/f`` and a
        row of cells is ``pi R / h`` across, so a wavelength spans ``2h/(pi f)``
        cells and the ceiling is ``2h / (pi * CELLS_PER_LANDFORM)``.
        """
        return 2.0 * self.grid.h / (np.pi * CELLS_PER_LANDFORM)

    def _resolved_octaves(self, freq, lacunarity, maximum=6):
        """Octaves whose finest wavelength this grid can still draw.

        Capping the octave count here rather than in the caller is what lets a
        half-resolution diagnostic run and a production grid describe the
        *same* world at different sharpness: the coarse grid drops the octaves
        it could only have faked, and keeps every one it can actually draw.
        """
        limit = max(self._drawable_frequency(), float(freq))
        count, f = 1, float(freq)
        while count < maximum and f * lacunarity <= limit:
            f *= lacunarity
            count += 1
        return count

    def _range_comb(self, btype, distance_km, spacing_km, offset, share):
        """Parallel ranges at the spacing a fold belt sets, across the strike.

        A mountain belt is not one hill. Compression stacks thrust sheets and
        each sheet surfaces as its own range running along the front: the
        Andes carry three cordilleras with intermontane basins between them,
        the Zagros and the Valley-and-Ridge are combs of them. Modelling a
        belt as a single Gaussian in distance-to-boundary throws all of that
        away, and what is left is a smooth ridge with one summit -- correct in
        height, correct in position, and unmistakably a blob.

        The distance field already *is* the across-strike coordinate, so the
        comb is simply a periodic function of it. Three fields then keep it
        from looking milled, which is the other way this goes wrong:

        * `wander` steps the whole comb sideways by up to a couple of spacings
          along the belt, so ranges offset and overlap en echelon instead of
          running its whole length in lockstep.
        * `stretch` opens and closes the spacing, so no two stretches of one
          orogen have the same internal grain.
        * `along` lets a range rise and die along its own length, which is
          what makes a belt read as a system of named ranges rather than as
          corrugated iron.

        All three are read at the boundary and carried inland, never sampled
        in place -- see `_carry` for why that distinction is the whole trick.

        Returned as a multiplier centred on one, so a belt keeps the height
        its collision paid for: the ranges rise by as much as the basins
        between them fall.
        """
        g, n = self.grid, self.noise
        spacing_km = self._drawable_km(spacing_km)
        wander = self._carry(
            btype, n.fbm(g.xyz, 4, 24.0, 2.05, 0.55, offset=offset)
        ) * spacing_km * 2.1
        stretch = 0.70 + 0.60 * (0.5 + 0.5 * self._carry(
            btype, n.fbm(g.xyz, 3, 11.0, 2.0, 0.5, offset=offset + 13.0)))
        phase = (distance_km + wander) / np.maximum(spacing_km * stretch, 1.0)
        # |cos| is a comb of round ridges; the exponent above one narrows the
        # crests and widens the floors between them, which is the asymmetry
        # that erosion leaves in a real range and rounded humps do not have.
        comb = np.abs(np.cos(np.pi * phase)) ** 1.45
        along = 0.40 + 0.60 * smoothstep(0.22, 0.78, 0.5 + 0.5 * self._carry(
            btype, n.fbm(g.xyz, 3, 17.0, 2.0, 0.5, offset=offset + 29.0)))
        comb = (comb - float(np.mean(comb))) / max(float(np.std(comb)), 1e-6)
        return np.clip(1.0 + float(share) * along * comb * 0.72, 0.10, 2.1)

    def build_relief(self):
        cfg, g, rng = self.cfg, self.grid, self.rng
        n = self.noise

        # --- continental-ness: 1 deep inside continental crust, 0 in ocean.
        signed = self.craton_field.copy()

        # --- how ragged a margin is depends on what kind of margin it is -----
        #
        # The three warps below are what make a coastline rather than a circle,
        # and they were applied at one strength the whole way round every
        # continent. That is why continents read as the same kind of object
        # however different their geology: each is a rounded mass with an
        # evenly ragged fringe, front and back alike.
        #
        # Real outlines are not uniform, and the asymmetry is the first thing
        # anyone reads off a world map. A coast riding over a subduction zone
        # is held straight by the trench behind it -- Chile runs four thousand
        # kilometres with barely a gulf, and the whole American west coast is
        # a line. A rifted margin is free to wander into bays, estuaries and
        # island scatters, which is the Atlantic on both of its sides.
        #
        # So the warp is damped over the trench and lifted away from it, not
        # merely damped: the coastline is the part of this world a reader
        # already likes, and the point here is to spend its detail where the
        # geology says it belongs rather than to spend less of it. One
        # continent then has a straight ocean-facing front and a bayed,
        # island-strewn back, and its silhouette says which way the plates
        # were moving.
        active_source = np.isin(self.btype, (SUBDUCT, ARC))
        if active_source.any():
            self.active_margin_km, _ = jump_flood_distance(g, active_source)
        else:
            self.active_margin_km = np.full(
                self.btype.shape, g.radius_km * np.pi)
        straight = tectonic_math.exp(-((self.active_margin_km / 520.0) ** 2))

        # Ragged margins: warp the signed distance across three scales so the
        # coastline gains gulfs, then peninsulas, then a fringe of islands.
        #
        # A promoted deep-time era used to have all three damped to a third of
        # their strength, which was the right instinct aimed at the wrong
        # target. The worry was that the warp would invent continents the
        # history never produced, and only the first term is big enough to do
        # that: a 360 km excursion is a quarter of a continent. The other two
        # are a peninsula and an island, and damping them is what made every
        # deep-time world read as a set of smooth blobs while an ordinary one
        # beside it had a coastline. So the split is by scale, and it says what
        # each stage is actually for: the history owns where the continents
        # are, and the finished grid -- which resolves ten times finer than the
        # history ever did -- owns the shape of their shores.
        #
        # 0.55 rather than 1.0 is measured, not taste. Scored as the overlap
        # between the finished land and the era's own continental crust, the
        # first term costs about a point of agreement between here and full
        # strength on every seed tried -- but at 0.8 and above one seed in
        # three lost a continent outright, two of the era's masses merging
        # into one across a bay the warp dug. Half strength keeps every
        # continent the history made on all of them and still buys the bays.
        coast_detail = (1.18 - 0.68 * straight) if cfg.coast_margin_typing \
            else np.ones_like(straight)
        raggedness = float(cfg.coast_raggedness)
        if raggedness != 1.0:
            coast_detail = coast_detail * raggedness
        continent_scale = (0.55 if self.foundation is not None else 1.0)
        signed = signed + n.fbm(g.xyz, 6, 3.2, 2.1, 0.52, offset=7.7) \
            * 360.0 * coast_detail * continent_scale
        signed += n.fbm(g.xyz, 4, 9.5, 2.0, 0.5, offset=51.3) \
            * 165.0 * coast_detail
        signed += n.fbm(g.xyz, 4, 26.0, 2.0, 0.5, offset=88.9) \
            * 70.0 * coast_detail

        # Rifted-off continental fragments: microcontinents and large offshore
        # islands stranded in ocean crust. These give island realms somewhere
        # to exist that is not a volcanic arc.
        #
        # A promoted era gets none of these, and that is now a statement rather
        # than a restriction: the history makes its own offshore land, out of
        # arcs that matured into continental crust and plateaus stacked over
        # plumes, and every one of those can be traced to the era and the
        # process that built it. Scattering unexplained blobs beside them would
        # only make the map harder to read back.
        microcontinents = 0 if self.foundation is not None else cfg.n_microcontinents
        for _ in range(microcontinents):
            p = rng.normal(size=3)
            p /= np.linalg.norm(p)
            p = self._temperate_pull(p)     # obeys the same latitude limit
            reach = rng.uniform(260.0, 720.0)
            d = tectonic_math.craton_distance(g.xyz, p, g.radius_km)
            signed += rng.uniform(500.0, 950.0) * tectonic_math.exp(-((d / reach) ** 2))

        # A counted world keeps its moats through every warp above: a bay dug
        # by the coast noise must not become a land bridge between two of the
        # continents the author counted.
        split = getattr(self, "continent_split", None)
        if split is not None:
            signed = np.minimum(signed, split)

        self.craton_distance = signed

        # Map signed distance -> base elevation with an explicit shelf bench.
        # The flat stretch between -260 and -60 km is the continental shelf,
        # which is what later produces broad beaches and shallow seas.
        so, si = cfg.shelf_outer_km, cfg.shelf_inner_km
        xs = np.array([-1400.0, -so * 2.26, -so, -so * 0.52, -si, 110.0, 420.0, 1400.0])
        ys = np.array(
            [
                cfg.oceanic_base_m,
                cfg.oceanic_base_m * 0.86,
                cfg.slope_depth_m,          # continental slope
                cfg.shelf_depth_outer_m,    # outer shelf
                cfg.shelf_depth_inner_m,    # inner shelf
                cfg.coastal_plain_m,        # coastal plain
                cfg.continental_base_m,
                cfg.continental_base_m + 210.0,
            ]
        )
        elev = np.interp(signed, xs, ys)

        # --- seafloor thermal subsidence: depth grows as sqrt(crustal age),
        # and age grows with distance from the spreading ridge.
        d_ridge, ridge_int, _ = self._field(RIDGE)
        ocean = signed < -160.0
        if self.foundation is not None:
            # Ocean floor the history thickened -- an island arc riding on its
            # own bank, an oceanic plateau stacked over a plume -- floats, and
            # it has to float here too. Without this the crust arrived carrying
            # the right thickness and was then laid on an abyssal plain that
            # ignored it, so every island four hundred million years of
            # volcanism had built drowned the moment the era was promoted.
            # Same Airy ratio the history used: 185 m of relief per kilometre
            # of crust above the seven-kilometre oceanic norm.
            self.foundation_ocean_buoyancy_m = np.where(
                self.foundation_fields["crust_kind"] > 0, 0.0,
                np.maximum(self.foundation_crust_thickness_km - 7.0, 0.0)
                * 185.0)
            subsid = -330.0 * np.sqrt(
                np.clip(self.foundation_crust_age_myr, 0.0, 220.0) / 10.0) \
                + self.foundation_ocean_buoyancy_m
        else:
            subsid = -300.0 * np.sqrt(np.clip(d_ridge, 0, 9000) / 55.0)
        elev = np.where(ocean, np.maximum(cfg.abyssal_floor_m, -2650.0 + subsid), elev)

        if self.foundation is not None:
            # What is inherited is the *anomaly*: how far the era's surface
            # stood from the height its own crust supports. Buoyancy is already
            # in the floor above, so counting it again here would double it.
            history_base = np.where(
                self.foundation_fields["crust_kind"] > 0,
                340.0 + (self.foundation_crust_thickness_km - 36.0) * 55.0,
                -2500.0 - 155.0 * np.sqrt(
                    np.clip(self.foundation_crust_age_myr, 0.0, 220.0))
                + self.foundation_ocean_buoyancy_m)
            inherited = g.smooth_km(
                self.foundation_elevation_m - history_base, 260.0)
            elev += np.clip(inherited, -2600.0, 4200.0) * 0.58

        # Ridge swell + axial rift valley
        swell = cfg.ridge_height_m * tectonic_math.exp(-((d_ridge / cfg.ridge_reach_km) ** 2))
        axial = -520.0 * tectonic_math.exp(-((d_ridge / 45.0) ** 2))
        elev += np.where(ocean, swell * (0.55 + 0.45 * ridge_int) + axial, 0.0)

        # --- collisional orogeny (continent vs continent): a high, wide belt
        # with a plateau behind the front. Sinuosity comes from ridged noise,
        # and the belt's internal grain from the comb of ranges across it.
        #
        # `fabric` decides which *stretch* of a belt stands high, at a
        # thousand-kilometre wavelength. `comb` decides where the ranges are
        # within the belt, at a hundred. Only the first existed before, which
        # is why a belt came out as one long swell instead of a mountain
        # system: the whole band of wavelengths a reader recognises as
        # mountains had no power in it at all.
        d_col, col_int, _ = self._field(COLLIDE)
        fabric = 0.55 + 0.45 * n.ridged(g.xyz, 6, 6.0, 2.05, 0.5, offset=13.1)
        share = float(np.clip(cfg.range_relief_share, 0.0, 0.9))
        comb = self._range_comb(COLLIDE, d_col, cfg.range_spacing_km,
                                227.0, share)
        belt = tectonic_math.exp(-((d_col / (cfg.collision_reach_km * 0.42)) ** 1.7))
        # The plateau behind the front is a broad hinterland rather than a
        # second belt: Iran, Anatolia and Mongolia stand at 1-2 km for a
        # thousand kilometres and more beyond the ranges, and the hold below
        # already keeps a Tibet at Tibet's height. Lower and wider than it
        # was (0.42 at one reach), so a collision builds upland, not more
        # ground above 2 km.
        plateau = 0.32 * tectonic_math.exp(-((d_col / (cfg.collision_reach_km * 1.3)) ** 2))
        # Kept apart as the belt's mean (`col_mean`) and its ranges about that
        # mean (`col_ranges`), because only the first is held below.
        on_crust = (signed > -220) * cfg.max_orogeny_m * cfg.relief_scale * col_int
        col_mean = on_crust * (belt * fabric + plateau)
        col_ranges = on_crust * belt * fabric * (comb - 1.0)

        # --- subduction: arc/cordillera on the overriding plate, trench on the
        # descending one, plus a small outer rise seaward of the trench.
        d_sub, sub_int, sub_over = self._field(SUBDUCT)
        on_over = self.plate_id == sub_over
        cordillera = tectonic_math.exp(-(((d_sub - 150.0) / 210.0) ** 2))
        backarc = 0.30 * tectonic_math.exp(-((d_sub / 520.0) ** 2))
        # An Andean margin is built of the same parallel cordilleras, at a
        # slightly tighter spacing because the belt itself is narrower.
        arc_comb = self._range_comb(
            SUBDUCT, d_sub, cfg.range_spacing_km * 0.78, 401.0, share)
        crust = smoothstep(ANDEAN_CRUST_KM[0], ANDEAN_CRUST_KM[1], signed)
        arc_m = np.where(on_over, 5100.0 * cfg.relief_scale * sub_int * crust, 0.0)
        cord_mean = arc_m * (cordillera * fabric + backarc)
        cord_ranges = arc_m * cordillera * fabric * (arc_comb - 1.0)

        # --- how high an orogen's crust can stand ---------------------------
        #
        # Belt, plateau, cordillera and back-arc used to stack linearly with
        # convergence, so every fast collision raised a Tibet: about 2.5% of
        # the land stood above 5 km, five times Earth's share, and the crest
        # band of every belt sat there for its whole length. Earth's crust
        # cannot hold a mean much above Tibet's: thickened crust spreads under
        # its own weight, which is why the highest plateaus are flat at
        # 4.5-5 km whatever the convergence beneath them. So the *mean* of an
        # orogen is held past a knee, smoothly, towards that limit. What
        # stands above the mean are the ranges themselves, carried by the
        # strength of the plate: the floors between them are held with the
        # mean so no basin opens below it, and their crests keep their full
        # height above the held mean. The highest crests, where a range is
        # within reach of its own top, also keep what the hold took from the
        # mean, so a belt's summits stand as tall as the collision paid for:
        # the Himalaya's peaks rise four kilometres above Tibet's mean, and
        # it is the mean, not the peaks, that the crust cannot hold.
        knee = OROGEN_MEAN_KNEE_M * cfg.relief_scale
        span = max((OROGEN_MEAN_LIMIT_M - OROGEN_MEAN_KNEE_M) * cfg.relief_scale, 1.0)
        mean = col_mean + cord_mean
        held = np.where(mean > knee,
                        knee + span * -np.expm1(-(mean - knee) / span), mean)
        hold = np.where(mean > knee, held / np.maximum(mean, 1.0), 1.0)

        def standing(mean_m, ranges_m, crest_m):
            summit = np.clip(ranges_m / np.maximum(SUMMIT_CREST_SHARE * crest_m, 1.0),
                             0.0, 1.0) ** 3
            return (mean_m * hold + mean_m * (1.0 - hold) * summit
                    + np.where(ranges_m > 0.0, ranges_m, ranges_m * hold))

        collision = standing(col_mean, col_ranges, on_crust * belt * fabric)
        cordillera_m = standing(cord_mean, cord_ranges, arc_m * cordillera * fabric)
        # The author's belts, built as an orogen is (world/mountain_guide.py);
        # away from them the plates' own major ranges stand lower, so they do
        # not compete with the ranges the author placed.
        author_belts = None
        kept = 1.0
        if self.mountain_guide is not None:
            from .mountain_guide import belt_relief, own_ranges_kept
            author_belts = belt_relief(self, signed)
            kept = own_ranges_kept(self.mountain_guide, author_belts["near"])
            collision = collision * kept
            cordillera_m = cordillera_m * kept
        elev += collision + cordillera_m
        orogen = collision + cordillera_m
        if author_belts is not None:
            belt_m = author_belts["mean"] + author_belts["ranges"]
            self.mountain_guide_relief_m = belt_m
            if not self.mountain_guide_standalone:
                # On continental crust only: a guide raises ranges, it does
                # not make land. Where the plates already raise a belt as
                # high, the author's adds no second one on top of it.
                added = (belt_m * smoothstep(-200.0, 60.0, signed)
                         * (1.0 - smoothstep(800.0, 3000.0, orogen)))
                elev += added
                orogen = orogen + added
        trench = cfg.trench_depth_m * tectonic_math.exp(-((d_sub / cfg.trench_reach_km) ** 2))
        outer_rise = 380.0 * tectonic_math.exp(-(((d_sub - 420.0) / 200.0) ** 2))
        sub_trench = np.where(~on_over & ocean, trench * sub_int, 0.0)
        elev += sub_trench + np.where(~on_over & ocean, outer_rise, 0.0)

        # --- intra-oceanic arcs: strings of volcanic islands over a trench.
        d_arc, arc_int, arc_over = self._field(ARC)
        arc_over_mask = self.plate_id == arc_over
        # A volcanic front stands where the slab under it first melts, and how
        # far behind the trench that is depends on how steeply the slab goes
        # in — which changes along the arc's own length. Read at the boundary
        # and carried across the strike, that variation is what bends a chain
        # into the arcs and cusps of a real one instead of ruling it parallel
        # to the trench at a constant offset. The beading is carried the same
        # way: a volcano is a place along the arc, not a lump of
        # three-dimensional noise that happens to cross it.
        front_noise = n.fbm(g.xyz, 3, 9.0, 2.0, 0.55, offset=88.3)
        bead_noise = n.ridged(g.xyz, 4, 22.0, 2.0, 0.5, offset=61.9)

        def volcanic_front(btype, distance, intensity):
            front_km = 95.0 + 45.0 * self._carry(btype, front_noise)
            beads = 0.5 + 0.5 * self._carry(btype, bead_noise)
            return (4600.0 * cfg.volcanism * intensity
                    * tectonic_math.exp(-(((distance - front_km) / 85.0) ** 2)) * beads)

        arc_ridge = volcanic_front(ARC, d_arc, arc_int)
        elev += np.where(arc_over_mask & ocean, arc_ridge, 0.0)
        orogen = orogen + np.where(arc_over_mask, arc_ridge, 0.0)
        # Where an Andean margin's overriding plate is still ocean at the
        # front -- its continent too far behind to carry the cordillera
        # (ANDEAN_CRUST_KM) -- the slab builds what it builds under any
        # oceanic plate: a chain of volcanic islands behind the trench.
        sub_front = np.where(on_over & ocean,
                             volcanic_front(SUBDUCT, d_sub, sub_int) * (1.0 - crust), 0.0)
        elev += sub_front
        orogen = orogen + sub_front
        # One slab cuts one trench. Where a margin changes from Andean to
        # island arc along its length, both classes' trenches reach the same
        # cells, and added together they cut a trench twice as deep -- a
        # gash, straight wherever the plate edge is. The deeper one stands.
        # An arc's trench is a little narrower than an Andean one, and the
        # trench reach setting widens or narrows both.
        arc_reach = cfg.trench_reach_km * ARC_TRENCH_REACH_SHARE
        arc_trench = np.where(
            ~arc_over_mask & ocean,
            cfg.trench_depth_m * 0.82 * arc_int * tectonic_math.exp(-((d_arc / arc_reach) ** 2)),
            0.0,
        )
        elev += np.minimum(arc_trench - sub_trench, 0.0)

        # --- continental rifts: floor drops, flanking shoulders rise.
        #
        # Rifting is segmented. Most stretches stall as a valley with high
        # shoulders -- an East African rift -- but a few propagate far enough
        # that the floor drops below the datum and the sea walks in, which is
        # how the Red Sea and the Caspian happened. A slow field along the
        # boundary picks which stretches fail, so a planet gets an inland sea or
        # two instead of an identical trench everywhere. This is the cheapest
        # thing in the whole simulation that gives a continent a silhouette.
        d_rift, rift_int, _ = self._field(RIFT)

        # A rift is a chain of grabens, not a ditch.
        #
        # The trough used to be cut at full depth along a boundary's entire
        # length, so a rift 5,000 km long became a 5,000 km trench -- and at any
        # generous land fraction that trench floods end to end and saws the
        # continent in half. Four such channels, 4,500 km by 240 km, are what a
        # rift boundary looked like from above.
        #
        # East Africa is the shape to copy: Albertine, Tanganyika, Malawi, each a
        # few hundred kilometres, separated by structural highs the rift never
        # broke through. This modulation puts those highs back, so the trough
        # comes in segments and a flooded one is a sea rather than a canal.
        segment = smoothstep(
            1.0 - cfg.rift_segment_share - 0.16,
            1.0 - cfg.rift_segment_share + 0.10,
            0.5 + 0.5 * n.fbm(g.xyz, 3, cfg.rift_segment_scale, 2.0, 0.5,
                              offset=419.0))
        rift_int_full = rift_int
        rift_int = rift_int * (cfg.rift_sill_floor
                               + (1.0 - cfg.rift_sill_floor) * segment)

        failed = smoothstep(1.0 - cfg.rift_flood_share - 0.18,
                            1.0 - cfg.rift_flood_share + 0.06,
                            0.5 + 0.5 * n.fbm(g.xyz, 3, 3.1, 2.0, 0.5, offset=307.1))
        depth = cfg.rift_floor_m * (1.0 + cfg.rift_flood_gain * failed)
        floor = depth * tectonic_math.exp(-((d_rift / 70.0) ** 2))
        # A rift that broke through has no shoulders left to speak of: the
        # flanks have subsided with the floor and been buried in sediment.
        shoulders = (cfg.rift_shoulder_m * (1.0 - 0.72 * failed)
                     * tectonic_math.exp(-(((d_rift - 135.0) / 95.0) ** 2)))
        trough = np.where(signed > -260, rift_int * (floor + shoulders), 0.0)
        if author_belts is not None:
            # A rift does not open through the ranges an author placed.
            trough = trough * (1.0 - 0.85 * author_belts["inside"])
        elev += trough

        # The ground between two grabens is an uplifted transfer zone, not
        # merely a stretch where the trough is shallower.
        #
        # Segmenting the *intensity* alone leaves the sills sitting at whatever
        # the ambient elevation happens to be, and where that is near sea level
        # the segments join up and flood as one channel anyway -- the chain is
        # only broken on paper. East Africa's grabens are separated by real
        # highs (the Ubende and Rungwe blocks stand well above both basins they
        # divide), and that is what actually keeps Tanganyika and Malawi two
        # lakes rather than one strait. So the sill is given its own relief.
        sills = np.where(signed > -260,
                         rift_int_full * (1.0 - segment) * cfg.rift_sill_uplift_m
                         * tectonic_math.exp(-((d_rift / 110.0) ** 2)), 0.0)
        elev += sills
        self.rift_flooded = (rift_int * failed * tectonic_math.exp(-((d_rift / 70.0) ** 2))) > 0.25
        # The sea finds its level on the rift as opened above; on land a
        # stalled rift is then cut into its half-grabens (`cut_grabens`).
        self.graben_m = self.stalled_grabens(rift_int_full, signed, d_rift, trough + sills)

        # --- transforms: fracture zones, modest but long and linear.
        d_tr, tr_int, _ = self._field(TRANSFORM)
        elev += tr_int * 520.0 * tectonic_math.exp(-((d_tr / 85.0) ** 2)) * (
            n.fbm(g.xyz, 3, 14.0, 2.0, 0.5, offset=77.3)
        )

        # --- pull-apart basins on continental transforms.
        #
        # Where a transform between two continents also opens a little, the
        # fault steps over and the block between its strands drops: the Dead
        # Sea, Death Valley, the Salton Trough. Such a basin is a stretch of
        # the fault a couple of hundred kilometres long, narrow, and closed
        # at both ends where the strands rejoin -- so it is the one kind of
        # continental hollow that sinks below the sea's level far from any
        # sea. Whether it then holds a lake is the water's call
        # (world/settled_water.py): a wet climate fills it to its rim, a dry
        # one leaves a terminal lake or a salt pan below the datum.
        opening = self._carry(TRANSFORM, self.b_opening)
        stepover = self._carry(TRANSFORM, smoothstep(
            PULL_APART_STEPOVER[0], PULL_APART_STEPOVER[1],
            0.5 + 0.5 * n.fbm(g.xyz, 3, PULL_APART_SEGMENT_SCALE, 2.0, 0.5, offset=611.3)))
        inland = smoothstep(PULL_APART_INLAND_KM[0], PULL_APART_INLAND_KM[1], signed)
        self.pull_apart = (PULL_APART_FLOOR_M
                           * smoothstep(PULL_APART_OPENING[0], PULL_APART_OPENING[1], opening)
                           * smoothstep(PULL_APART_SHEAR[0], PULL_APART_SHEAR[1], tr_int)
                           * stepover * inland
                           * tectonic_math.exp(-((d_tr / PULL_APART_HALF_WIDTH_KM) ** 2)))
        if author_belts is not None:
            self.pull_apart = self.pull_apart * (1.0 - author_belts["inside"])
        elev += self.pull_apart

        # --- hotspots: mantle plumes fixed while plates slide over them.
        plume = self._hotspots(elev, ocean)
        elev += plume
        orogen = orogen + np.maximum(plume, 0.0)

        # --- cratons, shields and ancient fold belts inside the continents ---
        interior = smoothstep(120.0, 900.0, signed)
        shield = n.ridged(g.xyz, 5, 4.4, 2.0, 0.55, offset=91.1)
        old_belt = smoothstep(0.25, 0.75, n.fbm(g.xyz, 3, 2.6, 2.0, 0.5, offset=133.7))
        fold_belt = interior * old_belt * np.maximum(shield, 0) * 1250.0
        if author_belts is not None:
            fold_belt = fold_belt * kept
        elev += fold_belt
        orogen = orogen + fold_belt
        # Interior sedimentary basins: the broad, diffuse background sag.
        basin = smoothstep(0.30, 0.85, -n.fbm(g.xyz, 3, 2.2, 2.0, 0.5, offset=201.5))
        sag = interior * basin * 620.0

        # And a handful of discrete ones, deep enough that some of them drown.
        #
        # The background term above is everywhere and therefore shapes nothing:
        # it lowers whole interiors uniformly and leaves the coastline a smooth
        # rim. What gives a continent a bite out of it is a *particular* basin
        # in a *particular* place -- Hudson Bay, the Baltic. Depth is drawn from
        # a long tail, so most read as lowland, a few flood into gulfs, and
        # rarely one is deep and broad enough to become an inland sea.
        sag = sag + self._interior_basins(interior)
        if author_belts is not None:
            sag = sag * (1.0 - author_belts["inside"])
        elev -= sag

        # --- broad uplands: the swells a continent rides on ------------------
        #
        # Nearly a third of Earth's land stands above a kilometre, and much
        # of what lies between one and two is not mountain at all: the
        # plateaus of southern and eastern Africa, the Brazilian and Deccan
        # uplands, the Colorado Plateau, held up by the mantle flowing
        # beneath them rather than by any plate boundary. Nothing here made
        # that ground. Every cell above 1 km was an orogen's flank, and a
        # continent went from coastal plain to mountain belt with almost
        # nothing between.
        #
        # So a slow field lifts part of each interior by up to a kilometre,
        # at the thousands-of-kilometres wavelength of dynamic topography.
        # It fades where an orogen already stands: a belt's height is the
        # crust's, held above, and a swell under it would only lift Tibet.
        # It stays off the sags too: an interior basin is where the mantle
        # draws the crust down, the opposite of a swell. Only how high it
        # may stand is decided here; `raise_swells` lifts the land once the
        # sea has found its level.
        lift = smoothstep(*CONTINENTAL_SWELL_BAND, n.fbm(
            g.xyz, 3, CONTINENTAL_SWELL_FREQUENCY, 2.0, 0.5, offset=1777.3))
        self.swell_m = (CONTINENTAL_SWELL_M * cfg.relief_scale * lift
                        * (1.0 - smoothstep(400.0, 1800.0, orogen))
                        * (1.0 - smoothstep(0.0, 400.0, sag)))

        # --- fractal detail, scaled by crust type ---------------------------
        detail = n.fbm(g.xyz, cfg.noise_octaves, cfg.noise_base_frequency,
                       cfg.noise_lacunarity, cfg.noise_gain, offset=3.3)
        fine = n.fbm(g.xyz, 5, 16.0, 2.1, 0.5, offset=44.4)
        land_w = smoothstep(-400.0, 200.0, signed)
        amp = cfg.oceanic_relief_m + (cfg.continental_relief_m - cfg.oceanic_relief_m) * land_w
        # Rougher where the crust is tectonically active
        activity = np.clip(col_int * tectonic_math.exp(-d_col / 800.0) + sub_int * tectonic_math.exp(-d_sub / 700.0), 0, 1.5)
        rough = (detail + fine * 0.28) * amp * (1.0 + 0.9 * activity) * cfg.relief_scale
        # Over continental crust, damp the *downward* excursions. Symmetric
        # noise of this amplitude drowns continental interiors below sea level
        # and leaves the landmasses moth-eaten; real cratons sit buoyantly
        # above the datum and are dissected, not flooded.
        elev += np.where(rough < 0, rough * (1.0 - 0.62 * land_w), rough)

        # --- the grain of an upland: ridges, spurs, and the valleys between --
        #
        # Everything above puts mountains in the right places and gives them
        # the right envelopes. What has been missing is the scale in between:
        # the hundred-kilometre grain of individual ranges and of the valleys
        # that drain them. The global `detail` fbm cannot supply it -- eight
        # octaves from a base frequency of 2.1 leave barely a percent of their
        # amplitude in that band, so a 4,000 m orogen picked up a few tens of
        # metres of texture and stayed a dome. The spectrum, not the geology,
        # is why mountains read as blobs while the coastline beside them reads
        # as a coastline: the shoreline has three warps of its own, reaching
        # down to a wavelength of about a hundred kilometres with hundreds of
        # metres of amplitude, and the mountains had nothing there at all.
        #
        # Ridged noise supplies it, centred on its own mean so the pass is a
        # redistribution rather than a haircut, and weighted towards building
        # crests rather than cutting troughs. The weighting is not cosmetic.
        # Nothing has run a river yet at this point in the pipeline, so a
        # trough dug here is a hole with no outlet: hydrology fills it, and
        # the reach that crosses it is measured climbing out of a lake that
        # only exists because the terrain generator dug one. Building the
        # ridge instead leaves the low ground where the smooth envelope had
        # it, which is ground that already drained, and lets the erosion
        # passes downstream cut the valleys with water, as they should.
        #
        # Amplitude follows the rock the tectonics actually piled up here, and
        # nothing else. Two more obvious gates are both wrong. Local relief --
        # how far a cell stands above its own neighbourhood -- has a blind spot
        # exactly where it is needed, because the middle of a massif four
        # hundred kilometres wide stands no higher than its surroundings: it
        # *is* its surroundings. It also picks up the metre-scale fbm added
        # just above, so the gate turns on and off from cell to cell and the
        # carve arrives as speckle across the whole continent rather than as
        # valleys in the mountains. Absolute height is no better; it would
        # gouge any high plain. Uplift has neither fault: it is smooth at
        # landform scale by construction, and it already says a craton is flat,
        # a coastal plain is a plain, and a young orogen is cut to pieces.
        upland = smoothstep(260.0, 2100.0, orogen)
        scale = min(float(cfg.dissection_scale), self._drawable_frequency())
        grain = n.ridged(g.xyz, self._resolved_octaves(scale, 2.1, 4),
                         scale, 2.1, 0.55, offset=163.7)
        carve = np.clip((1.0 - grain) * 0.5, 0.0, 1.0)
        carve = carve - float(np.mean(carve))
        carve = np.where(carve > 0.0, carve * 0.45, carve * 1.55)
        # Weighted, the pass builds more than it cuts, and that surplus was
        # a net uplift of 200-450 m across every upland above 2 km: rock a
        # carving pass has no business adding. Centred again after the
        # weighting, the crests and troughs keep their shapes and an
        # upland's mean stays where the tectonics put it.
        carve = carve - float(np.mean(carve))
        elev -= upland * cfg.dissection_m * cfg.relief_scale * carve
        if author_belts is not None and self.mountain_guide_standalone:
            # An imported map's belts are laid on its own ground later
            # (world/terrain_import.py), cut into valleys here as any upland.
            belt_m = self.mountain_guide_relief_m
            self.mountain_guide_relief_m = np.maximum(
                belt_m - smoothstep(260.0, 2100.0, belt_m) * cfg.dissection_m
                * cfg.relief_scale * carve, 0.0).astype(np.float32)

        # A fast trench cut into old, deep floor would sound below any real
        # one; a soft floor keeps the deepest sounding in the same range as a
        # real hadal trench. It hangs below the abyssal plain by a share of
        # the trench's own cut, so the trench depth setting moves the deepest
        # soundings and nothing else. It used to be the trench depth itself
        # times 1.12, a depth below sea level: a shallower setting raised it
        # into the abyss and pressed the whole ocean up against it, and 0 --
        # no trenches -- left every sea about a kilometre deep.
        floor = cfg.abyssal_floor_m + TRENCH_FLOOR_SHARE * cfg.trench_depth_m
        elev = np.where(elev < floor, floor - np.sqrt(np.maximum(floor - elev, 0)) * 12.0, elev)

        # Same treatment at the top. Crust cannot support arbitrary stacking of
        # orogeny, hotspot and noise; isostasy pushes back. Compress the tail
        # rather than clipping it, so summits stay distinct.
        ceil = cfg.summit_soft_ceiling_m * cfg.relief_scale
        elev = np.where(elev > ceil, ceil + np.sqrt(np.maximum(elev - ceil, 0)) * 22.0, elev)

        # The jump-flood seeds are flat indices into this frame, so they stop
        # meaning anything the moment the map is recentered on a new prime
        # meridian. Nothing downstream wants them; drop them here rather than
        # leave six planet-sized index arrays alive and wrong.
        self._boundary_seed.clear()

        # A moat caps everything built on it at the shelf-and-slope profile
        # its distance asks for. Without the cap an orogen at the boundary of
        # two plates spills across the strait and the two continents the
        # author counted come out as one.
        if split is not None:
            elev = np.minimum(elev, np.where(
                split < 0.0, np.interp(split, xs, ys), np.inf))
        # Nothing stands in an isolation moat: not an island arc, not a
        # hotspot, not the flank of an orogen. One volcanic island halfway
        # across would be a harbour a sea lane could reach.
        isolation = getattr(self, "isolation_split", None)
        if isolation is not None:
            elev = np.where(isolation < -ISOLATION_SLACK_KM / 2.0,
                            np.minimum(elev, cfg.oceanic_base_m * 0.6), elev)

        self.raw_elevation = elev
        return elev

    def _interior_basins(self, interior):
        """
        Discrete intracratonic sags, placed well inside continental crust.

        Returns the amount to subtract from the elevation. Placement uses the
        craton distance field, so a basin lands in a continental interior
        rather than on a shore or an orogen -- the simulation is asked where
        the interiors are rather than the renderer guessing.
        """
        g, cfg = self.grid, self.cfg
        out = np.zeros(g.xyz.shape[:2], np.float64)
        n_basins = int(getattr(cfg, "n_interior_basins", 0))
        if n_basins <= 0:
            return out

        # Placed where there is continental crust around, but not so far inside
        # that the sag can never reach a shore. A basin that cannot touch the
        # rim makes a lowland, not a gulf, and a gulf is the thing that gives a
        # coastline its shape.
        deep_inside = interior > 0.30
        if not deep_inside.any():
            return out
        reach = smoothstep(-150.0, 500.0, self.craton_field)
        rng = self._basin_rng()
        centres = self._basin_centres(interior, n_basins)

        self.interior_basins = []
        for k, (lat, lon) in enumerate(centres):
            radius = float(cfg.interior_basin_km
                           * rng.lognormal(0.0, 0.30))
            depth = float(cfg.interior_basin_depth_m
                          * rng.lognormal(0.0, cfg.interior_basin_depth_spread))
            # The rare deep one. Drawn explicitly rather than left to the tail
            # so the chance of a world having an inland sea is a number someone
            # can set, not an accident of the distribution.
            if rng.random() < cfg.interior_basin_flood_chance:
                depth *= float(rng.uniform(1.6, 2.6))
                radius *= float(rng.uniform(1.0, 1.5))

            # Intracratonic basins follow old sutures and failed rift axes. A
            # round radial depression floods into the artificial "blob sea"
            # readers notice immediately, so construct an elongated chain of
            # overlapping sub-basins in the local tangent plane instead.
            aspect_lo = max(1.0, float(cfg.interior_basin_aspect_min))
            aspect_hi = max(aspect_lo, float(cfg.interior_basin_aspect_max))
            aspect = float(rng.uniform(aspect_lo, aspect_hi))
            bearing = float(rng.uniform(0.0, 2.0 * np.pi))
            major = radius * np.sqrt(aspect)
            minor = radius / np.sqrt(aspect)

            # Laid out on the ground, not in degrees: offsets in longitude
            # bent a basin near a pole into an arc along its parallel.
            east, north = ground_offsets_km(g, lat, lon)
            along = north * np.cos(bearing) + east * np.sin(bearing)
            across = -north * np.sin(bearing) + east * np.cos(bearing)

            lobe_count = max(1, int(cfg.interior_basin_lobes))
            offsets = (np.linspace(-0.42, 0.42, lobe_count)
                       if lobe_count > 1 else np.array([0.0]))
            profile = np.zeros(out.shape, dtype=np.float64)
            for j, offset in enumerate(offsets):
                centrality = 1.0 - abs(float(offset)) / 0.43
                lobe_major = major * (0.62 + 0.10 * centrality) \
                    * rng.uniform(0.88, 1.12)
                lobe_minor = minor * rng.uniform(0.82, 1.18)
                bend = np.sin((j + 1) * 1.73 + bearing) * minor * 0.20
                elliptical = ((along - offset * major) / max(lobe_major, 1.0)) ** 2 \
                    + ((across - bend) / max(lobe_minor, 1.0)) ** 2
                profile = np.maximum(profile, np.clip(1.0 - elliptical, 0.0, 1.0))

            # Coherent edge wobble breaks the remaining elliptical regularity
            # without turning the depression back into high-frequency noise.
            wob = self.noise.fbm(g.xyz, 3, 6.5, 2.0, 0.5,
                                 offset=931.0 + 17.0 * float(k))
            prof = np.clip(
                profile + wob * cfg.interior_basin_wobble * 0.22,
                0.0, 1.0) ** 1.3
            # Gated only enough to keep the sag off the open sea floor. Gating
            # it by `interior` -- which is zero at the coast by construction --
            # is what stopped these from ever cutting a bay.
            out += reach * prof * depth
            self.interior_basins.append(
                {"lat": float(np.rad2deg(lat)),
                 "lon": float(np.rad2deg(lon)),
                 "radius_km": radius, "depth_m": depth,
                 "aspect_ratio": aspect,
                 "bearing_deg": float(np.rad2deg(bearing)),
                 "major_axis_km": major * 2.0,
                 "minor_axis_km": minor * 2.0,
                 "lobe_count": lobe_count})
        return out

    def _basin_rng(self):
        """Own stream, so adding a basin does not renumber every later draw."""
        return np.random.default_rng(self.cfg.seed * 7919 + 104729)

    def _basin_centres(self, interior, count):
        """Where the interior basins sit: ``(lat, lon)`` in radians, one each.

        Points on the sphere, kept where the continental interior is deep
        (``interior`` read between cell centres), each basin drawn from a
        stream of its own. The centres used to be picked from this grid's
        list of interior cells, a list as long as the grid is fine, so every
        grid put a seed's basins -- and the gulfs and inland seas they flood
        into -- somewhere else: the card, the Sketch, the Quick and the Full
        build of one seed each had their own, and a continent the card drew
        whole came out cut in two.
        """
        g = self.grid
        stream = int(self.cfg.seed) * 7919 + 104729
        centres = []
        for slot in range(count):
            points = np.random.default_rng([stream, slot]).normal(size=(BASIN_TRIES, 3))
            points /= np.linalg.norm(points, axis=1, keepdims=True)
            lat = np.arcsin(np.clip(points[:, 2], -1.0, 1.0))
            lon = np.arctan2(points[:, 1], points[:, 0])
            # Bilinear between the cell centres, longitude wrapping.
            row = np.clip((0.5 * np.pi - lat) / np.pi * g.h - 0.5, 0.0, g.h - 1.0)
            col = (lon + np.pi) / (2.0 * np.pi) * g.w - 0.5
            y0 = np.minimum(np.floor(row).astype(np.int64), max(g.h - 2, 0))
            x0 = np.floor(col).astype(np.int64)
            fy, fx = row - y0, col - x0
            y1, x0, x1 = np.minimum(y0 + 1, g.h - 1), x0 % g.w, (x0 + 1) % g.w
            value = ((interior[y0, x0] * (1.0 - fx) + interior[y0, x1] * fx) * (1.0 - fy)
                     + (interior[y1, x0] * (1.0 - fx) + interior[y1, x1] * fx) * fy)
            inside = np.flatnonzero(value > 0.30)
            if inside.size:
                centres.append((float(lat[inside[0]]), float(lon[inside[0]])))
        return centres

    def _hotspots(self, elev, ocean):
        cfg, g, rng = self.cfg, self.grid, self.rng
        contrib = np.zeros(elev.shape)
        self.hotspots = []

        pinned_hotspots = self._pinned_hotspots(cfg.n_hotspots)
        # A world built from a Deep Time era has plumes already: the ones
        # erupting in the era it kept, after any the author pinned.
        history_roots = self._history_plume_roots()
        for k in range(cfg.n_hotspots):
            # The draw happens either way, so a world with no intent consumes
            # exactly the random stream it always did.
            p = rng.normal(size=3)
            p /= np.linalg.norm(p)
            if k < len(pinned_hotspots):
                p = pinned_hotspots[k]["seed_xyz"]
            elif k - len(pinned_hotspots) < len(history_roots):
                p = history_roots[k - len(pinned_hotspots)]
            links = cfg.hotspot_chain_length
            if k < len(pinned_hotspots):
                links = (pinned_hotspots[k].get("chain_length")
                         or cfg.hotspot_chain_length)
            entry = self._plume_chain(p, links, rng, contrib)
            if entry is None:
                continue
            if k < len(pinned_hotspots):
                entry["intent_id"] = pinned_hotspots[k]["id"]
                entry["intent_name"] = pinned_hotspots[k]["name"]
            self.hotspots.append(entry)

        contrib = contrib * ocean.astype(float) + contrib * 0.35 * (~ocean)
        return contrib + self._igneous_provinces()

    def _plume_chain(self, p, links, rng, contrib):
        """One plume's chain of edifices on the plate riding over ``p``,
        added into ``contrib``; its record, or None when the plate stands
        still over it."""
        cfg, g = self.cfg, self.grid
        # Which plate is currently over the plume?
        dots = np.array([np.dot(p, pl.seed_xyz) for pl in self.plates])
        plate = self.plates[int(np.argmax(dots))]

        # Trail runs *backwards* along plate motion: the oldest island is
        # furthest along the direction the plate has already travelled.
        w = np.deg2rad(plate.omega) * plate.euler
        v = np.cross(w, p)
        vn = np.linalg.norm(v)
        if vn < 1e-9:
            return None
        v /= vn

        chain = []
        for j in range(links):
            # Angular step ~ 2.1 deg per link (about 225 km), jittered, so
            # neighbouring edifices sit in deep water rather than touching.
            ang = np.deg2rad(2.1 * j + rng.uniform(-0.45, 0.45))
            pos = p * np.cos(ang) + v * np.sin(ang)
            pos /= np.linalg.norm(pos)
            age_frac = j / max(links - 1, 1)
            chain.append((pos, age_frac))

        # The swell is a property of the *chain*, not of each island in it.
        # Adding it per link put seven overlapping 260 m swells along one
        # line, which built a continuous ridge some 1,800 m high -- so the
        # chain breached the surface as one long welt and every island in
        # it came out a sliver parallel to its neighbours. Summed once,
        # gently, it stays what it is: a broad rise the volcanoes sit on.
        swell = np.zeros(contrib.shape)
        from .seamounts import edifice
        for link, (pos, age_frac) in enumerate(chain):
            d = tectonic_math.craton_distance(g.xyz, pos, g.radius_km)
            # Young volcanoes are tall; old ones subside into guyots/atolls.
            height = (4700.0 * cfg.volcanism * (1.0 - 0.72 * age_frac)
                      * rng.uniform(0.75, 1.25))
            # Discrete edifices: a shield volcano is ~100 km across, and the
            # links are ~225 km apart, so they must not overlap or the chain
            # fuses into a ridge instead of reading as a string of islands.
            radius = cfg.hotspot_island_km * (1.0 + 0.55 * age_frac)
            lat = float(np.arcsin(np.clip(pos[2], -1.0, 1.0)))
            lon = float(np.arctan2(pos[1], pos[0]))
            # Its own stream: the shape must not renumber later heights.
            shape_rng = np.random.default_rng([
                int(cfg.seed) & 0xFFFF, 4711, link,
                int(round(np.degrees(lat) * 1000)) & 0xFFFF,
                int(round(np.degrees(lon) * 1000)) & 0xFFFF])
            contrib += height * edifice(
                g.lat2d, g.lon2d, centre_lat=lat, centre_lon=lon,
                radius_km=radius, planet_radius_km=g.radius_km,
                height_m=float(height), rng=shape_rng)
            swell = np.maximum(swell, tectonic_math.exp(-((d / 520.0) ** 2)))
        contrib += cfg.hotspot_swell_m * swell
        return {"root": p, "plate": plate.id, "chain": chain}

    def add_tidal_plumes(self):
        """Io-like volcanism on the moon of a giant: the plumes its tidal
        heat raises (world/exomoon.py ``tidal_plume_count``), where the
        eccentricity tide flexes the ground most, each building a chain on
        the plate over it as any plume does.

        Run on the map's own frame, after the seam is placed, because the
        host hangs over a longitude of the finished map. Drawn from a stream
        of their own, so nothing else about the world moves. Returns how many
        were added; 0 changes nothing.
        """
        from .exomoon import tidal_plume_count, tidal_plume_sites
        from .sea_basins import land_mask
        count = tidal_plume_count(self.cfg)
        if count <= 0:
            return 0
        rng = np.random.default_rng([int(self.cfg.seed) * 7919 + 33391, count])
        contrib = np.zeros(self.elevation.shape)
        added = 0
        for p in tidal_plume_sites(self.cfg, count, rng):
            entry = self._plume_chain(p, self.cfg.hotspot_chain_length, rng, contrib)
            if entry is None:
                continue
            entry["source"] = "tidal"
            self.hotspots.append(entry)
            added += 1
        ocean = ~np.asarray(self.land, dtype=bool)
        contrib = contrib * ocean + contrib * 0.35 * (~ocean)
        self.elevation = (self.elevation + contrib).astype(self.elevation.dtype)
        self.land = land_mask(self.grid, self.elevation)
        return added

    def _foundation_mantle(self):
        """The kept Deep Time era's mantle record, or None."""
        if self.foundation is None:
            return None
        return (self.foundation.manifest.get("metrics") or {}).get("mantle") or None

    def _history_provinces(self):
        """The provinces a Deep Time history erupted, youngest first, or None.

        Each sits where its plate has carried it by the kept era, at the
        angular size its plume head had. Flood basalt weathers and is buried:
        the Siberian Traps still stand 250 million years on, much reduced, so
        a province keeps ``exp(-age / 400 Myr)`` of its thickness, never less
        than a third.
        """
        from .tectonic_intent import seed_xyz
        mantle = self._foundation_mantle()
        if mantle is None:
            return None
        history_radius = float(((self.foundation.manifest.get("grid") or {})
                                .get("radius_km")) or self.grid.radius_km)
        rows = sorted(mantle.get("igneous_provinces") or [],
                      key=lambda row: float(row.get("age_myr", 0.0)))
        out = []
        for row in rows:
            lat, lon = (float(value) for value in row["lat_lon"])
            age = max(0.0, float(row.get("age_myr", 0.0)))
            out.append({
                "xyz": np.asarray(seed_xyz(lat, lon), dtype=float),
                "index": int(row.get("plume", -1)),
                "radius_rad": float(row["radius_km"]) / history_radius,
                "wear": max(1.0 / 3.0, float(tectonic_math.exp(-age / 400.0))),
                "age_myr": round(age, 3),
            })
        return out

    def _history_plume_roots(self):
        """Where the kept era's live plumes stand, as unit vectors."""
        from .tectonic_intent import seed_xyz
        mantle = self._foundation_mantle()
        if mantle is None:
            return []
        return [np.asarray(seed_xyz(*(float(v) for v in row["lat_lon"])), dtype=float)
                for row in mantle.get("live_plumes") or []]

    def _province_rng(self):
        """Own stream, so adding provinces does not renumber other draws."""
        return np.random.default_rng(self.cfg.seed * 15485863 + 2750159)

    def _igneous_provinces(self):
        """Flood basalt from a plume head, at the far end of a hotspot track.

        A hotspot chain is the *tail* of a mantle plume. The head arrives
        first and much larger, and what it leaves is not a volcano but a
        province: hundreds of thousands of square kilometres of stacked basalt,
        broad and low, erupted in a geological instant. On Earth these are the
        Deccan and Siberian Traps, and they are the most narratively loaded
        geology there is — every one of them sits near a mass extinction.

        Placed at the oldest link of an existing chain, because that is where
        the plate was when the head arrived. This makes them causal rather
        than scattered: a province and its island chain are one story. A
        world built from a Deep Time era places the provinces its history
        erupted instead, where their plates have carried them since, youngest
        first and worn down with age (``_history_provinces``).
        """
        g, cfg = self.grid, self.cfg
        out = np.zeros(g.xyz.shape[:2], np.float64)
        self.igneous_provinces = []
        wanted = int(getattr(cfg, "n_igneous_provinces", 0))
        history = self._history_provinces()
        if wanted <= 0 or not (getattr(self, "hotspots", None) or history):
            return out

        rng = self._province_rng()
        # Two traps stacked on the same ground read as one blob and waste the
        # second event. Separated by roughly three province radii, falling back
        # to the best available spacing if the planet cannot offer that many.
        minimum_separation = np.deg2rad(
            min(70.0, 3.0 * np.rad2deg(
                float(cfg.igneous_province_km) / g.radius_km)))
        if history is not None:
            candidates = history
        else:
            candidates = []
            for index in rng.permutation(len(self.hotspots)):
                hotspot = self.hotspots[int(index)]
                chain = hotspot.get("chain") or []
                if chain:
                    candidates.append({"xyz": np.asarray(chain[-1][0], dtype=float),
                                       "index": int(index),
                                       "plate": int(hotspot.get("plate", -1))})
        chosen: list[np.ndarray] = []
        for candidate in candidates:
            if len(chosen) >= wanted:
                break
            index = candidate["index"]
            centre = candidate["xyz"]
            if any(np.arccos(np.clip(np.dot(centre, prior), -1.0, 1.0))
                   < minimum_separation for prior in chosen):
                continue
            chosen.append(centre)
            radius = float(cfg.igneous_province_km) * float(
                rng.uniform(0.72, 1.55))
            thickness = float(cfg.igneous_province_height_m) * float(
                rng.uniform(0.65, 1.4)) * float(cfg.volcanism)
            if "radius_rad" in candidate:
                # The head's own size, and what erosion has left of it.
                radius = float(candidate["radius_rad"]) * g.radius_km
                thickness *= float(candidate["wear"])

            distance = tectonic_math.craton_distance(g.xyz, centre, g.radius_km)
            # Traps are plateaus with an escarpment, not domes: flat across
            # the interior, then a fall at the margin.
            profile = smoothstep(radius * 1.12, radius * 0.55, distance)
            # A little coherent relief so the surface is not glassy flat.
            texture = 0.86 + 0.14 * self.noise.fbm(
                g.xyz, 3, 9.0, 2.0, 0.5, offset=1301.0 + 29.0 * float(index))
            out += profile * texture * thickness

            self.igneous_provinces.append({
                "xyz": centre,
                "lat": float(np.rad2deg(np.arcsin(np.clip(centre[2], -1, 1)))),
                "lon": float(np.rad2deg(np.arctan2(centre[1], centre[0]))),
                "radius_km": radius,
                "thickness_m": thickness,
                "hotspot_plate": int(candidate.get("plate", -1)),
                **({"erupted_age_myr": candidate["age_myr"]}
                   if "age_myr" in candidate else {}),
            })

        self.igneous_province_intensity = np.clip(
            out / max(float(cfg.igneous_province_height_m), 1e-6), 0.0, 2.0)
        return out

    # -- 4. sea level -----------------------------------------------------

    def solve_sea_level(self, elev):
        """Pick the level that yields the configured land fraction by area."""
        g, cfg = self.grid, self.cfg
        area = g.cell_area_km2
        if disc_shape.is_disc(cfg):
            # A disc's land fraction is the disc's own.
            area = np.where(disc_shape.disc_cells(g.lat2d, cfg), area, 0.0)
        total = area.sum()
        lo, hi = float(elev.min()), float(elev.max())
        for _ in range(70):
            mid = 0.5 * (lo + hi)
            frac = float(area[elev > mid].sum() / total)
            if frac > cfg.target_land_fraction:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def grade_coastal_margins(self, elev, level):
        """Resolve a continuous shelf, coastal plain, and mountain approach.

        Tectonic uplift is applied after the continental shelf profile, so an
        active cordillera could previously overwrite the profile and place a
        4,000-metre cell directly beside deep water. This pass preserves the
        land/water outline while limiting the first few inland and offshore
        cells to physically legible elevation envelopes. Active margins retain
        a much steeper rise and a narrower shelf than passive margins.
        """
        cfg, g = self.cfg, self.grid
        land = elev > level
        if not land.any() or land.all():
            self.coastal_transition = {"applied": False, "reason": "no coastline"}
            return elev

        inland, _ = jump_flood_distance(g, ~land)
        offshore, _ = jump_flood_distance(g, land)
        # Measured once in `build_relief`, where the same distance decides how
        # ragged the outline is allowed to be. One jump flood, two questions.
        active_distance = getattr(self, "active_margin_km", None)
        if active_distance is None:
            active_source = np.isin(self.btype, (SUBDUCT, ARC))
            active_distance = (jump_flood_distance(g, active_source)[0]
                               if active_source.any()
                               else np.full(land.shape, g.radius_km * np.pi))
        active = active_distance <= max(
            cfg.arc_continent_reach_km, cfg.shelf_outer_km)

        # At diagnostic resolutions one cell can be wider than the configured
        # physical band. Always include at least the first coastal raster row;
        # production grids still use the kilometre controls unchanged.
        raster_floor = float(g.dlat_km) * 1.45
        passive_reach = max(float(cfg.coastal_transition_km), raster_floor)
        active_reach = max(float(cfg.active_margin_transition_km), raster_floor)
        land_reach = np.where(active, active_reach, passive_reach)
        rise = np.where(active, cfg.active_margin_rise_m_per_km,
                        cfg.coastal_rise_m_per_km)
        land_band = land & (inland <= land_reach)
        coastal_base = max(5.0, float(cfg.coastal_plain_m))
        land_ceiling = level + coastal_base + rise * inland

        shelf_reach = np.where(
            active, active_reach, max(passive_reach, cfg.shelf_outer_km))
        descent = np.where(active, cfg.active_nearshore_depth_m_per_km,
                           cfg.nearshore_depth_m_per_km)
        water_band = (~land) & (offshore <= shelf_reach)
        nearshore = np.minimum(
            -1.0, float(cfg.shelf_depth_inner_m) - descent * offshore)

        def shoreline_jumps(field):
            neighbours = g.neighbors8(field)
            neighbour_land = g.neighbors8(land)
            contacts = land[None, :, :] & ~neighbour_land
            values = (field[None, :, :] - neighbours)[contacts]
            return values[np.isfinite(values)]

        before = shoreline_jumps(elev)
        graded = np.where(land_band, np.minimum(elev, land_ceiling), elev)
        graded = np.where(water_band, np.maximum(graded, level + nearshore), graded)
        after = shoreline_jumps(graded)
        relative = graded - level
        intermediate = land_band & (relative > 0.0) & (relative <= 1500.0)

        def percentile(values, q):
            return round(float(np.percentile(values, q)), 1) if values.size else None

        self.coastal_transition = {
            "applied": True,
            "coastal_land_cells": int(land_band.sum()),
            "nearshore_water_cells": int(water_band.sum()),
            "active_margin_land_cells": int((land_band & active).sum()),
            "intermediate_elevation_share": round(
                float(intermediate.sum()) / max(int(land_band.sum()), 1), 5),
            "shoreline_jump_median_before_m": percentile(before, 50),
            "shoreline_jump_p90_before_m": percentile(before, 90),
            "shoreline_jump_median_after_m": percentile(after, 50),
            "shoreline_jump_p90_after_m": percentile(after, 90),
        }
        return graded

    def hold_island_count(self, elev, level):
        """Keep at most ``island_limit`` islands above the sea.

        On a supercontinent three islands in four are its own continental
        crust: the sea, solved for the land's share, stands over the low
        necks of the lobed fringe and leaves their ends standing. Fewer
        hotspots, fewer microcontinents or smoother coasts hardly touch
        them. So the islands the limit leaves out, smallest first, sink to
        shallow banks a little below the inner shelf, and the sea is solved
        again for the same land, which the larger landmasses take up along
        their coasts. Islets under the island size are left alone. -1 keeps
        every island and changes nothing.
        """
        cfg, g = self.cfg, self.grid
        limit = int(cfg.island_limit)
        if limit < 0 or is_dry_world(cfg):
            return elev, level
        from .analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2,
                               label_components)
        bank = min(float(cfg.shelf_depth_inner_m), -20.0)
        drowned = 0
        # The sea a little lower can bare a new island; a few rounds settle it.
        for _ in range(4):
            _, parts = label_components(g, elev > level, min_area_km2=ISLAND_MIN_AREA_KM2,
                                        describe=False)
            islands = sorted((part for part in parts
                              if part["area_km2"] < CONTINENT_MIN_AREA_KM2),
                             key=lambda part: -part["area_km2"])
            if len(islands) <= limit:
                break
            elev = elev.copy()
            for part in islands[limit:]:
                rows, cols = np.asarray(part["cells"]).T
                top = float(elev[rows, cols].max())
                # A bank keeps a trace of the island's shape: its old
                # summit is the shallowest ground.
                elev[rows, cols] = level + bank - 0.1 * (top - elev[rows, cols])
                drowned += 1
            level = self.solve_sea_level(elev)
        self.islands_drowned = drowned
        return elev, level

    def break_narrow_land(self, elev, level):
        """
        A strip of land a couple of cells wide is an island chain, not a blade.

        Where the sea stands near the crest of a ridge, the shoreline is a level
        set close to a maximum, and a level set near a maximum is a sliver. The
        relief field is smooth at this resolution, so that sliver comes out as a
        single unbroken blade — one world produced 2,350 km of ice 400 km wide,
        tapering to a point, which reads as an artefact whatever its aspect
        ratio says. Lower the land fraction and they multiply: at 15% land, 2.7%
        of all landmasses came out this way, and four in five sat on no plate
        boundary at all. Nothing structural was making them. Sea level was.

        Real ridges at the waterline are not blades either. The Aleutians are
        fourteen islands over 1,900 km; the Antarctic Peninsula trails a
        scatter of them. What breaks them is relief finer than the simulation
        resolves — drowned cross-valleys a few kilometres wide.

        So detail is added back exactly where the map is pretending: on land
        that is both near the waterline and narrow. A continent's interior is
        untouched however low it lies, and a coastal plain fifty cells wide is
        untouched however flat, because neither is where the lie is.
        """
        cfg, g = self.cfg, self.grid
        if cfg.land_break_m <= 0.0:
            return elev
        land = elev > level
        if not land.any():
            return elev
        from .sphere import jump_flood_distance
        inland_km, _ = jump_flood_distance(g, ~land)
        narrow = smoothstep(cfg.land_break_reach_km,
                            cfg.land_break_reach_km * 0.25, inland_km)
        low = tectonic_math.exp(-(((elev - level) / cfg.land_break_relief_m) ** 2))
        detail = self.noise.fbm(g.xyz, 4, cfg.land_break_scale, 2.0, 0.5,
                                offset=911.0)

        # More of it near the poles, because that is where the sheet lies most.
        #
        # An equirectangular map stretches east-west by 1/cos(latitude). The
        # blade that started this — 2,353 by 396 km, a perfectly ordinary
        # Italy-shaped landmass at true aspect 5.9 — sits at 74 deg south, where
        # that factor is 3.6, and it is therefore *drawn* at an aspect of about
        # 21. The terrain was never the problem; the projection was.
        #
        # The grid is stretched the same way, so a cell there is only about
        # 7 km wide against 26 km tall, and the noise fields — isotropic in 3D —
        # leave that extra east-west resolution unused. There is both room for
        # finer detail near the poles and a reason to want it.
        stretch = np.clip(1.0 / np.maximum(np.cos(np.deg2rad(g.lat2d_deg)), 1e-3),
                          1.0, cfg.land_break_polar_cap)
        return elev + land * narrow * low * stretch * cfg.land_break_m * detail

    def raise_swells(self, elev, level):
        """Lift the land onto the swells ``build_relief`` laid out.

        Only once the sea has found its level, and never the ocean, so the
        swells raise the interiors and leave the coasts, the land's share and
        the shelf seas where they were; a shallow or small enclosed water body
        rides the swell by how little it counts (``_swell_fade``). Lifted
        before the level was known, a swell raised flooded platforms out of
        the sea, the sea rose to keep the land's share, and a drowned
        continent lost the shelf seas it is made of. A swell climbs to full
        height a few hundred kilometres inland, so it ends in an escarpment
        above a coastal plain.
        """
        swell = getattr(self, "swell_m", None)
        self.swell_m = None
        land = elev > level
        if swell is None or not land.any() or land.all():
            return elev
        return elev + swell * self._swell_fade(elev, level)

    def _swell_fade(self, elev, level):
        """How much of its swell each cell takes, 0 to 1, by its distance from
        the water a swell fades toward.

        The world ocean counts whole: its coasts end the swell in an
        escarpment above a coastal plain. Other water counts by its depth and
        size (``SWELL_WATER_DEPTH_M``, ``SWELL_WATER_AREA_KM2``), so a shallow
        inland sea fades the swell on its shore only partly, and its own floor
        rides the swell by what it lacks. Then a few metres of sea level that
        drain or fill it move the uplift around it by a few metres' worth,
        not by the whole swell.
        """
        from .sea_basins import water_components
        g = self.grid
        labels, areas = water_components(g, elev <= level)
        deepest = np.full(areas.size, np.inf)
        water = labels >= 0
        np.minimum.at(deepest, labels[water], elev[water])
        weight = (smoothstep(*SWELL_WATER_DEPTH_M, level - deepest)
                  * smoothstep(*SWELL_WATER_AREA_KM2, areas))
        weight[0] = 1.0
        held = water & (weight[np.maximum(labels, 0)] >= 1.0)
        sea_km, _ = jump_flood_distance(g, held)
        fade = smoothstep(*CONTINENTAL_SWELL_INLAND_KM, sea_km)
        partial = water & ~held & (weight[np.maximum(labels, 0)] > 0.0)
        if partial.any():
            part_km, nearest = jump_flood_distance(g, partial, labels)
            near = weight[np.maximum(nearest, 0)]
            fade = np.minimum(fade, 1.0 - near * (1.0 - smoothstep(
                *CONTINENTAL_SWELL_INLAND_KM, part_km)))
        return fade

    def stalled_grabens(self, rift_int, signed, d_rift, opened):
        """How a stalled rift's relief differs from ``opened``, the rift as
        ``build_relief`` laid it out for the sea to find its level on.

        The trough used to be cut 140 km and more across on every grid: a
        three-cell band at Quick, where a segment 600 km long held a lake
        of 80,000-100,000 km2 and a lake over a sill spanned two or three
        (docs/scientific-evidence/rift-segments-2026-10-23/). A stalled rift
        is instead a chain of half-grabens (``rift_segments``): each a block
        ``RIFT_GRABEN_WIDTH_KM`` wide dropped on one side of the boundary,
        held by a cell in proportion to the share of it the block covers,
        with the shoulders rising just outside its walls, and closed at both
        ends by a transfer zone that stands ``rift_sill_uplift_m`` high across
        the whole rift. Only land is cut (``cut_grabens``): a rift the sea
        reached keeps the opened profile, so the rift seas stay as they were,
        and a failed stretch the sea did not reach is a chain of grabens like
        any other, not one trough kilometres deep.

        Also sets ``rift_graben``: each graben's segment number (-1
        elsewhere), the graben a rift lake keeps (world/basin_outlets.py).
        """
        g, cfg = self.grid, self.cfg
        rift = self.btype == RIFT
        self.rift_graben = None
        if not rift.any():
            return None
        cell_km = float(g.dlat_km)
        mean_km = max(RIFT_SEGMENT_KM / cfg.rift_segment_scale, CELLS_PER_LANDFORM * cell_km)
        along, number, deep = rift_segments(g, rift, self.plate_id, mean_km,
                                            cfg.rift_segment_share, cfg.seed)
        # Unsmoothed, so the graben's share of a cell is exact: a cell
        # ``distance`` from the boundary's nearest cell centre spans
        # [distance, distance + cell] from the plate edge between them.
        distance, seed = jump_flood_distance(g, rift)
        seed = np.maximum(seed, 0).reshape(-1)
        along = self._carry(RIFT, along)
        deep_side = self.plate_id.reshape(-1) == deep[seed]
        deep_side = deep_side.reshape(rift.shape)
        floor_share = np.where(
            deep_side, np.clip((RIFT_GRABEN_WIDTH_KM - distance) / cell_km, 0.0, 1.0), 0.0)
        outside_km = np.where(deep_side,
                              np.maximum(distance + 0.5 * cell_km - RIFT_GRABEN_WIDTH_KM, 0.0),
                              distance + 0.5 * cell_km)
        # Across a transfer zone the flanks fall to ``rift_sill_floor`` as
        # before, so the land's rivers still find a way across the rift, but
        # the graben itself closes under its walls' height: the zone is a
        # structural high between two basins (the Rungwe and Ubende blocks
        # stand well above Malawi and Tanganyika), not merely a stretch where
        # the trough is shallower.
        keep = cfg.rift_sill_floor + (1.0 - cfg.rift_sill_floor) * along
        flank = tectonic_math.exp(-(((d_rift - 135.0) / 95.0) ** 2))
        footwall = tectonic_math.exp(-(((outside_km - RIFT_SHOULDER_PEAK_KM) / RIFT_SHOULDER_WIDTH_KM) ** 2))
        shoulders = (cfg.rift_shoulder_m
                     * np.where(deep_side, np.maximum(footwall, flank), flank)
                     * (keep * (1.0 - floor_share) + (1.0 - along) * floor_share))
        stalled = np.where(
            signed > -260,
            rift_int * (keep * cfg.rift_floor_m * floor_share + shoulders
                        + (1.0 - along) * cfg.rift_sill_uplift_m
                        * tectonic_math.exp(-((d_rift / 110.0) ** 2))),
            0.0)
        # On a grid too coarse for any cell to be half graben, the cells on
        # the boundary that hold it.
        holds = min(RIFT_GRABEN_SHARE, RIFT_GRABEN_WIDTH_KM / cell_km)
        graben = ((floor_share >= holds) & (along >= RIFT_GRABEN_SHARE)
                  & (signed > -260))
        self.rift_graben = np.where(graben, number[seed].reshape(rift.shape), -1).astype(np.int32)
        return stalled - opened

    def cut_grabens(self, elev, level):
        """Cut the stalled rifts' half-grabens into the land at ``level``.

        After the sea has found its level, as the swells are raised: a
        stalled rift is a landlocked hollow, so it moves no coast, and the
        sea does not walk into it. A graben floor cut below the waterline
        where the sea would reach it keeps its ground, so every rift sea and
        coast stands where it was.
        """
        change = getattr(self, "graben_m", None)
        self.graben_m = None
        if change is None or not np.any(change):
            return elev
        from .sea_basins import land_mask
        land = land_mask(self.grid, elev - level)
        cut = np.where(land, elev + change, elev)
        flooded = land & ~land_mask(self.grid, cut - level)
        return np.where(flooded, elev, cut)

    def run(self, progress=None):
        self._progress = progress
        self._report(0.0)
        self.build_plates()
        self.classify_boundaries()
        self._report(0.54)
        elev = self.build_relief()
        # A volcano narrower than a cell lands on one cell; despike before
        # the sea level, the coastal grading and every later smooth can turn
        # that cell into a radially symmetric bump.
        from .dem_despike import despike
        elev = despike(elev)
        self._report(0.79)
        # Two passes: the first finds the waterline so narrowness can be
        # measured against it, the second re-solves it once the narrow ground
        # has been broken, so the configured land fraction still holds.
        level = self.solve_sea_level(elev)
        elev = self.break_narrow_land(elev, level)
        self._report(0.86)
        level = self.solve_sea_level(elev)
        elev, level = self.hold_island_count(elev, level)
        if disc_shape.is_disc(self.cfg):
            # A disc's Edge is always sea, graded as any coast.
            elev = disc_shape.hold_rim_sea(elev, level, self.grid.lat2d, self.cfg)
        elev = self.grade_coastal_margins(elev, level)
        self._report(0.95)
        level = self.solve_sea_level(elev)
        elev = self.raise_swells(elev, level)
        # At the solved waterline, so an ice age's lowstand below reads the
        # same ground against a lower sea.
        elev = self.cut_grabens(elev, level)
        from . import runaway_greenhouse
        if is_dry_world(self.cfg):
            elev, level = self.drain_to_dry_world(elev)
        elif runaway_greenhouse.drains(self.cfg):
            # Past the runaway-greenhouse edge with the seas boiled away: the
            # sea floor under the solved waterline is dry basin, as on a world
            # that never had an ocean, round the same continents.
            elev, level = self.drain_to_dry_world(elev, shore=level)
        elif runaway_greenhouse.sea_area_share(self.cfg) < 1.0:
            # A moist greenhouse: the seas have drawn back within the coasts
            # graded at the solved level, as an ice age's lowstand does.
            level = self.lower_sea_to_share(
                elev, level - float(self.cfg.glacial_sea_level_drop_m),
                runaway_greenhouse.sea_area_share(self.cfg))
        elif self.cfg.glacial_sea_level_drop_m:
            # An ice age's lowstand: the coasts were graded at the solved
            # level, so lowering the sea afterwards dries the shelves they
            # built -- land bridges where the shelf is shallow -- rather than
            # solving a bigger land fraction, which would grade fresh shelves
            # round larger continents and expose none.
            level -= float(self.cfg.glacial_sea_level_drop_m)
        self.elevation = elev - level          # re-datum so sea level == 0
        # A hollow the sea cannot reach is land holding a lake, not sea.
        from .sea_basins import land_mask
        self.land = land_mask(self.grid, self.elevation)
        self._report(1.0)
        return self.elevation

    def lower_sea_to_share(self, elev, level, share):
        """The waterline at which the sea covers ``share`` of the area it
        covers at ``level``."""
        area = self.grid.cell_area_km2
        want = float(area[elev < level].sum()) * float(share)
        lo, hi = float(elev.min()), float(level)
        for _ in range(70):
            mid = 0.5 * (lo + hi)
            if float(area[elev < mid].sum()) > want:
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)

    def drain_to_dry_world(self, elev, shore=None):
        """A planet with no ocean: the basins are dry lowlands.

        The waterline is found where the continental crust would put it, and
        everything beneath is raised toward it (``DRY_BASIN_DEPTH_SHARE``), so
        the old seafloor keeps its shape -- ridges, trenches and abyssal plains
        as low relief -- without leaving the continents kilometres up. The
        datum then sits just below the lowest ground, so every cell is land and
        heights read as they would on any world.

        ``shore`` is a waterline already solved, for a world whose seas
        boiled away (world/runaway_greenhouse.py): the basins are the ones
        its seas filled.
        """
        if shore is None:
            area = self.grid.cell_area_km2
            crust_land = min(float(self.crust_fraction) / CRUST_TO_LAND, 0.9)
            lo, hi = float(elev.min()), float(elev.max())
            for _ in range(70):
                mid = 0.5 * (lo + hi)
                if float(area[elev > mid].sum() / area.sum()) > crust_land:
                    lo = mid
                else:
                    hi = mid
            shore = 0.5 * (lo + hi)
        drained = np.where(elev < shore, shore + (elev - shore) * DRY_BASIN_DEPTH_SHARE, elev)
        self.dry_world = {"applied": True, "old_shoreline_m": round(shore, 1),
                          "basin_depth_share": DRY_BASIN_DEPTH_SHARE}
        return drained, float(drained.min()) - DRY_WORLD_FLOOR_M
