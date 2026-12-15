"""
Roads and realms.

Two things a fantasy map has that a physical atlas does not: lines showing where
people actually travel, and boundaries showing who claims what. Both are derived
from the terrain rather than drawn on top of it.

Roads take the cheapest ground, not the straight line: a route pays for slope,
for altitude, for swamp and for crossing a river, so it hugs valleys, runs along
the flat, and finds the pass instead of climbing the peak. Realms grow outward
from each hearth by the same travel cost, so a range or a strait becomes a
frontier without anyone having to say so.
"""

import heapq

import numpy as np

from .progress import checkpoint
from .sphere import smoothstep
from .biomes import BIOME_INDEX
from .drawn_rivers import ROAD_RANKS
from .held_passes import BYPASSED, DEARER_CROSSING, ONLY_CROSSING
from .route_kinds import rail_kind, rank_of, road_kind


#: What share of a disc of its own reach a realm actually ends up holding.
#: Realms are not discs: they meet each other along frontiers, stop at coasts
#: and mountain walls, and leave the ground between them unruled. Measured
#: against generated worlds rather than assumed — see `_realm_seats`.
REALM_PACKING = 0.45

#: The most polities a world will seat beyond its founding hearths. Every one
#: of them is named, given a language, a government and a dossier, so past
#: this a reader is holding a list rather than reading a map.
REALM_SEAT_CEILING = 60

#: How many times the seat count is allowed to correct itself before a world
#: settles for the share it holds. Each pass is one flood over the coarse
#: grid, and the shortfall closes geometrically, so a handful is plenty.
REALM_SEAT_PASSES = 6

#: How much cheaper a generated road makes the ground under it for the roads
#: laid after it, so the network shares trunks and bridges instead of running
#: parallel lines a cell apart (on a Quick world 23% of road cells ran beside
#: another road without joining it).
ROAD_REUSE = 0.6

#: A held pass is where a road crosses between higher ground. Across the road,
#: within this reach on both sides, the land must rise at least
#: :data:`PASS_FLANK_RISE_M` above the crossing; a road's high point on a
#: slope or an open crest is not a pass however high it climbs. The reach is
#: a few cells at the shipping size and never less than two cells.
PASS_FLANK_REACH_KM = 120.0
PASS_FLANK_RISE_M = 50.0

#: Whether a held pass is a chokepoint is measured, not assumed: the pass is
#: closed and, for every recorded road that crosses its col, the cheapest
#: overland route between that road's two approaches is solved on the same
#: terrain cost and ground the roads were built on
#: (:meth:`Settlements._measure_crossings`). The pass reads as the road it
#: costs most: a col one road could not go round is a chokepoint however
#: easily another road over it could.
#:
#: What is closed is the col's cross-section: the ground across the road at
#: the col, along the line its flanks were sampled on, out to the flank reach
#: (:data:`PASS_FLANK_REACH_KM`, never less than two cells) either side, and
#: this many cells deep along the road either side of the col. The pass was
#: found as the gap between higher ground within that reach, so a route
#: anywhere through it is the same pass, one cell aside or five. One cell
#: either side of the col is deep enough that no step of a route on the grid,
#: diagonal or not, crosses it; on the default world no detour came nearer a
#: col than two cells. A disc of the same reach was tried first: it closed a
#: road's end on 10 of the 18 passes of the default world (towns stand 53 km
#: below their col), leaving those passes unmeasurable.
PASS_BYPASS_CLOSED_CELLS = 1.0

#: The approaches are the road's cells this many flank reaches from the col
#: on either side, or the road's ends where those are nearer. Going round the
#: closed cross-section on open ground between points three reaches out adds
#: about 5% to the length, so closing the pass cannot by its geometry alone
#: push a crossing over the thresholds below. A road that ends nearer is
#: measured between its ends: the places it joins really are that near the
#: col, and a detour costs them that much more.
PASS_BYPASS_APPROACH_RADII = 3.0

#: The search stops at this multiple of what the road pays between its
#: approaches. Going round for as much again as the crossing itself costs is
#: no alternative a traveller would take: such a pass, or one no overland
#: route avoids at all, is the only practical crossing.
PASS_BYPASS_SEARCH_COST = 2.0

#: A pass another crossing avoids for at most this much more is easily
#: bypassed: turned back at it, a traveller loses about a day in four going
#: round, so the high ground has another way across rather than a dearer one.
#: Between the two the pass is crossed for a reason, and a detour is a
#: measured cost.
PASS_BYPASS_EASY_EXTRA = 0.25

#: What a provincial seat pays for ground a founding hearth would pay one for.
#: It reaches about three quarters as far in every direction, so its realm is
#: about half the area — a marked difference in rank that still leaves it a
#: country rather than a dot.
REALM_MINOR_COST = 1.35

#: What a nation crosses with difficulty, for its ``natural_borders``
#: (world/nation_brief.REALM_POWERS): ground this high, the great rivers
#: (``is_major_river``), and parched ground. A coarse cell of the realm flood
#: is such a border when at least this share of it is, so a great river one
#: fine cell wide still marks the coarse cells it runs through.
NATURAL_BORDER_HIGH_M = 1500.0
NATURAL_BORDER_SHARE = 0.25

#: A small island nobody's flood reached joins the realm holding the nearest
#: coast across the water, when the open water between the two shores is
#: within this crossing (times the realm's ``naval_reach``). Crete, Corsica
#: and the Balearics lie 80 to 200 km off the coasts that have held them
#: since antiquity; a crossing of a day or two under sail. The water is a
#: cell less than the distance between the two shore cells' centres, and a
#: strait this many cells wide is never too far, however coarse the grid.
ISLAND_CROSSING_KM = 150.0
ISLAND_CROSSING_CELLS = 1.0
#: An island larger than this is a country's worth of ground, not an
#: outlying isle: it is ruled by a capital of its own or left to the
#: wilderness, as the seat solve decides.
ISLAND_MAX_KM2 = 50000.0
#: An archipelago is taken one crossing at a time, outward from the coast.
ISLAND_PASSES = 4

#: How far past its traced border a drawn realm may still hold land: the
#: sliver an imprecise tracing leaves between the line and the coast. Stated
#: in cells, with a kilometre floor, like a pinned city's snap.
DRAWN_BORDER_SNAP_CELLS = 2.5
DRAWN_BORDER_SNAP_KM = 60.0

#: A road's rank, as the maps draw it: a trunk between founding hearths, a
#: spur off one, a track between lesser places. A drawn road takes the one
#: the author chose.
ROAD_CLASSES = ROAD_RANKS

#: Where a road or sea lane the author drew joins a town: within this ground
#: distance of the town, or within one grid cell where a cell is larger (a
#: town is a whole cell, and an end drawn anywhere on it means the town). The
#: Sculptor's Road tool shows an end joined by the same rule
#: (web/sculpt-landmarks.js roadJoinKm), so the town it shows is the town the
#: rebuild reaches. An end the author joined to a town follows that town
#: ``AUTHOR_ROUTE_FOLLOW`` times as far, so a sculpt that moves the town a
#: cell does not cut the road off it.
AUTHOR_ROUTE_JOIN_KM = 30.0
AUTHOR_ROUTE_JOIN_CELLS = 1.0
AUTHOR_ROUTE_FOLLOW = 2.0


def author_route_join_km(cell_km: float, *, joined: bool = False) -> float:
    """How far from a drawn route's end a town still takes the end, in km."""
    reach = max(AUTHOR_ROUTE_JOIN_KM, AUTHOR_ROUTE_JOIN_CELLS * float(cell_km))
    return reach * (AUTHOR_ROUTE_FOLLOW if joined else 1.0)


def ground_km(lon1, lat1, lon2, lat2, radius_km: float):
    """Great-circle distance in km (haversine); any argument may be an array."""
    phi1, phi2 = np.deg2rad(lat1), np.deg2rad(lat2)
    dphi = phi2 - phi1
    dlmb = np.deg2rad(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlmb / 2.0) ** 2
    return 2.0 * float(radius_km) * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _on_plane(grid) -> bool:
    """Whether ``grid`` is a flat world's plane (world/planar_grid.py)."""
    return bool(getattr(grid, "plane", False))


def _grid_ground_km(grid, lon1, lat1, lon2, lat2):
    """:func:`ground_km` on ``grid``'s world: a great circle on a globe,
    straight across a flat world's sheet (world/planar_grid.py)."""
    if _on_plane(grid):
        from .planar_grid import sheet_of
        return sheet_of(grid).km(lat1, lon1, lat2, lon2)
    return ground_km(lon1, lat1, lon2, lat2, float(getattr(grid, "radius_km", 6371.0)))


def _arc_km(grid, a, b) -> float:
    """Ground km between two of ``grid.xyz``'s points: the arc on a globe,
    the straight line (the nearest way round a torus) on a flat world's plane."""
    if _on_plane(grid):
        return float(grid.great_circle_km(a, b))
    return float(np.arccos(np.clip(np.dot(a, b), -1, 1)) * grid.radius_km)


def _window_sum(values, radius):
    """Sum over a (2r+1) square window; longitude wraps, latitude does not."""
    h, w = values.shape
    wrapped = np.concatenate([values[:, -radius:], values, values[:, :radius]],
                             axis=1)
    across = np.cumsum(wrapped, axis=1)
    across = np.concatenate([np.zeros((h, 1)), across], axis=1)
    rows = across[:, 2 * radius + 1:] - across[:, :-2 * radius - 1]
    padded = np.concatenate([np.zeros((radius, w)), rows,
                             np.zeros((radius, w))], axis=0)
    down = np.cumsum(padded, axis=0)
    down = np.concatenate([np.zeros((1, w)), down], axis=0)
    return down[2 * radius + 1:] - down[:-2 * radius - 1]


def fit_reach(reach, realm):
    """A realm reach grid (km from each realm's seat) fitted to the realm grid.

    Ground outside every realm has none (-1). Ground a realm holds that its
    own flood did not reach first (a smoothed frontier, an author's border,
    a realm edit) is taken last: it counts as lying at that realm's farthest
    reach."""
    reach = np.asarray(reach, dtype=np.float32)
    known_everywhere = np.isfinite(reach) & (reach >= 0)
    out = np.where((realm >= 0) & known_everywhere, reach, np.float32(-1.0)).astype(np.float32)
    for value in np.unique(realm[realm >= 0]):
        mine = realm == value
        gap = mine & (out < 0)
        if gap.any():
            known = out[mine & (out >= 0)]
            out[gap] = float(known.max()) if known.size else 0.0
    return out


def smooth_frontiers(realm, land, coarsen):
    """Round off the staircase a coarse flood leaves on every frontier.

    Each land cell takes the owner most of the land around it has, over a
    window as wide as the coarse cell. Water does not vote, so a coast is
    never eroded and a peninsula keeps the realm it has. Only frontier cells
    can change, and a realm the vote would halve -- a seat squeezed into one
    coarse cell -- keeps the ground it had instead.
    """
    radius = max(1, int(coarsen))
    if radius <= 1 or not land.any():
        return realm
    labels = np.unique(realm[land])
    if labels.size < 2:
        return realm
    best = np.full(realm.shape, -1.0)
    choice = realm.copy()
    for label in labels:
        mine = (realm == label) & land
        # A hair of preference for the owner a cell already has, so a tie
        # leaves it where it is.
        votes = _window_sum(mine.astype(np.float64), radius) + mine * 0.5
        better = votes > best
        best = np.where(better, votes, best)
        choice = np.where(better, np.int16(label), choice)
    smoothed = np.where(land, choice, np.int16(-1)).astype(np.int16)
    before = np.bincount(realm[land] + 1, minlength=int(labels.max()) + 2)
    after = np.bincount(smoothed[land] + 1, minlength=before.size)
    for label in labels:
        if label >= 0 and after[label + 1] < 0.5 * before[label + 1]:
            keep = realm == label
            smoothed = np.where(keep, realm, smoothed)
    return smoothed


def natural_border_mask(elev, biome_id, major_river, vocabulary="terran"):
    """Ground a nation crosses with difficulty: high mountains, the great
    rivers and parched ground (see :data:`NATURAL_BORDER_HIGH_M`)."""
    from .biome_traits import get_vocabulary
    terrain = get_vocabulary(vocabulary)
    parched = terrain.mask(biome_id, "parched")
    if "semi_arid" in terrain.keys:
        # Dry grassland is the ground steppe peoples ride across, not a
        # border: a desert is.
        parched &= np.asarray(biome_id) != terrain.index("semi_arid")
    barrier = (np.asarray(elev) >= NATURAL_BORDER_HIGH_M) | parched
    if major_river is not None:
        barrier |= np.asarray(major_river, dtype=bool)
    return barrier


def realm_flood(cc, starts, weight, ceiling=None, *, claims=None, mine_cost=1.0,
                theirs_cost=1.0, powers=None, sea=None, barrier=None, wrap_rows=False, wrap_columns=True,
                faces=None):
    """Grow every realm from its seat across the coarse cost field at once.

    ``starts`` is each seat's coarse cell, or None for a seat that raises no
    flag; ``weight`` is what each seat pays per unit of cost (its rank, over
    its ``strength``). A seat with ``powers`` -- ``(naval_reach,
    natural_borders)`` -- pays open water (``sea``) over its naval reach and
    may not cross it at all at 0, and pays the ``barrier`` cells times its
    natural borders. The cheapest seat to reach a cell takes it; a
    ``ceiling`` stops each seat's flood at its own cost. ``faces`` marks a
    two-sided disc's back (world/disc_faces.py): no flood steps from one
    face to the other, by land or by sea, so no realm holds ground on both.
    """
    h, w = cc.shape
    owner = np.full((h, w), -1, np.int16)
    dist = np.full((h, w), np.inf)
    pq = []
    for i, start in enumerate(starts):
        if start is None:
            continue
        y, x = start
        dist[y, x] = 0.0
        owner[y, x] = i
        heapq.heappush(pq, (0.0, y, x, i))
    if powers is not None and not any(row is not None for row in powers):
        powers = None

    steps = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
             (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414))
    popped = 0
    while pq:
        dcur, y, x, who = heapq.heappop(pq)
        popped += 1
        if not popped & 4095:
            checkpoint()
        if dcur > dist[y, x]:
            continue
        power = powers[who] if powers is not None else None
        for dy, dx, mul in steps:
            ny = y + dy
            nx = x + dx
            if wrap_rows:
                ny %= h
            if wrap_columns:
                nx %= w
            if not (0 <= ny < h and 0 <= nx < w):
                continue
            if faces is not None and faces[ny, nx] != faces[y, x]:
                continue
            price = mul
            if claims is not None:
                claimed = int(claims[ny, nx])
                if claimed == who:
                    price = mul * mine_cost
                elif claimed >= 0:
                    price = mul * theirs_cost
            cost = cc[ny, nx]
            if power is not None:
                naval, natural = power
                if sea is not None and sea[ny, nx]:
                    if naval <= 0.0:
                        continue
                    cost = cost / naval
                if barrier is not None and barrier[ny, nx]:
                    cost = cost * natural
            nd = dcur + cost * price * weight[who]
            if nd < dist[ny, nx] and (ceiling is None
                                      or nd < ceiling[who]):
                dist[ny, nx] = nd
                owner[ny, nx] = who
                heapq.heappush(pq, (nd, ny, nx, who))
    return owner, dist


def wilderness_line(dist, land_c, area_c, share):
    """The flood cost past which ``share`` of the land, by area, is ruled by
    nobody (see the wilderness in ``Settlements.build_realms``)."""
    area = area_c * land_c
    far = np.where(land_c, dist, np.inf)[land_c]
    weight = area[land_c]
    order = np.argsort(far)
    covered = np.cumsum(weight[order]) / max(float(weight.sum()), 1e-9)
    index = int(np.searchsorted(covered, 1.0 - share))
    return float(far[order[min(index, far.size - 1)]])


def join_islands(grid, realm, land, naval=None, exclude=(), back=None):
    """Give each small island no realm holds to the realm across the strait.

    The realm flood pays heavily for open water, so it rarely crosses it, and
    the wilderness cut, which goes by that cost, takes whatever it did cross
    first: islands a few dozen kilometres off a realm's coast were left
    outside it, and its border read as if drawn round the mainland alone.
    An island of at most :data:`ISLAND_MAX_KM2` with no realm on it joins the
    realm holding the nearest land, when the water between them is within
    :data:`ISLAND_CROSSING_KM` times that realm's naval reach (``naval``:
    realm value -> multiplier), or :data:`ISLAND_CROSSING_CELLS` cells.
    ``exclude`` realms take none (a border the author traced holds what it
    encloses and no more). On a two-sided disc (``back``, its back's cells)
    an island joins only a realm of its own face. Returns the realm grid and
    how many islands joined.
    """
    from .contact import label_landmasses
    from .sphere import jump_flood_distance
    realm = np.asarray(realm, dtype=np.int16).copy()
    land = np.asarray(land, dtype=bool)
    naval = dict(naval or {})
    excluded = {int(value) for value in exclude}
    if not land.any() or not (realm[land] >= 0).any():
        return realm, 0
    # A flat world's sheet joins its east and west edges only as a torus.
    masses = (label_landmasses(land, wrap=bool(grid.wraps), wrap_rows=bool(getattr(grid, "wraps_y", grid.wraps))) if _on_plane(grid)
              else label_landmasses(land))
    count = int(masses.max()) + 1
    area = np.bincount(masses[land], weights=np.asarray(grid.cell_area_km2)[land],
                       minlength=count)
    cell_km = np.pi * float(grid.radius_km) / max(grid.h, 1)
    joined = 0
    for _ in range(ISLAND_PASSES):
        held = land & (realm >= 0)
        open_mass = np.bincount(masses[held], minlength=count) == 0
        candidates = open_mass & (area <= ISLAND_MAX_KM2)
        if not candidates.any():
            break
        coast = held & ~np.isin(realm, list(excluded)) if excluded else held
        if not coast.any():
            break
        if back is None:
            near_km, nearest = jump_flood_distance(grid, coast)
        else:
            # The nearest held land of the island's own face: the far face's
            # coast across the Edge is never the realm across the strait.
            near_km = np.full(realm.shape, np.inf)
            nearest = np.full(realm.shape, -1, dtype=np.int64)
            for side in (False, True):
                own = back == side
                if (coast & own).any():
                    side_km, side_nearest = jump_flood_distance(grid, coast & own)
                    near_km = np.where(own, side_km, near_km)
                    nearest = np.where(own, side_nearest, nearest)
        holder = realm.reshape(-1)[np.maximum(nearest, 0)].reshape(realm.shape)
        # Each island's nearest held land, from its own nearest cell.
        on = land & candidates[np.maximum(masses, 0)]
        cells = np.flatnonzero(on.reshape(-1))
        if not cells.size:
            break
        ids = masses.reshape(-1)[cells]
        order = np.lexsort((near_km.reshape(-1)[cells], ids))
        first = np.ones(order.size, dtype=bool)
        first[1:] = ids[order][1:] != ids[order][:-1]
        taker = np.full(count, -1, dtype=np.int32)
        for cell in cells[order[first]]:
            owner = int(holder.reshape(-1)[cell])
            power = float(naval.get(owner, 1.0))
            water = near_km.reshape(-1)[cell] - cell_km
            if owner < 0 or power <= 0.0 or water > max(
                    ISLAND_CROSSING_KM * power, ISLAND_CROSSING_CELLS * cell_km):
                continue
            taker[masses.reshape(-1)[cell]] = owner
        took = land & (taker[np.maximum(masses, 0)] >= 0)
        if not took.any():
            break
        joined += int((taker >= 0).sum())
        realm = np.where(took, taker[np.maximum(masses, 0)], realm).astype(np.int16)
    return realm, joined


def confine_drawn_realms(grid, realm, claims, land):
    """A traced realm holds the ground inside its border and no more.

    The flood that shapes everything outside the drawn borders used to run on
    past them from the drawn realms' own seats, in coarse blocks, so a realm
    the author had traced carefully came back with rectangles hanging off it.
    Outside every border a drawn realm now keeps only the land within a snap
    of its line -- what a hand tracing a coastline misses -- and the rest is
    left to the realms nobody drew, or to nobody.
    """
    from .sphere import jump_flood_distance
    drawn = claims >= 0
    authored_land = drawn & land
    seats = np.unique(claims[drawn])
    outside = land & ~drawn
    near_km, nearest = jump_flood_distance(grid, drawn)
    cell_km = np.pi * float(grid.radius_km) / max(grid.h, 1)
    snap_km = max(DRAWN_BORDER_SNAP_KM, DRAWN_BORDER_SNAP_CELLS * cell_km)
    nearest_claim = claims.reshape(-1)[np.maximum(nearest, 0)].reshape(claims.shape)
    # Held by a drawn seat, or by nobody: a sliver the tracing missed. Land
    # a realm nobody drew holds stays that realm's.
    open_ground = outside & ((realm < 0) | np.isin(realm, seats))
    snapped = open_ground & (near_km <= snap_km)
    out = np.where(snapped, nearest_claim, realm)
    out = np.where(open_ground & ~snapped & np.isin(realm, seats),
                   np.int16(-1), out)
    return np.where(authored_land, claims, out).astype(np.int16)


def keep_realms_on_their_face(grid, realm, land, back, seats=()):
    """Split every realm that holds land on both faces of a two-sided disc.

    The flood never steps over the Edge (:func:`realm_flood`), so this is
    the safety net for everything after it: saved ground a local rebuild
    holds, a stroke or a removal the author made, a join across a strait.
    A realm keeps the face its capital stands on (``seats``, by realm
    value; a realm whose capital holds no ground of it keeps the face where
    most of its land lies). Its land on the other face goes to the nearest
    realm of that face, by ground distance on the globe, or to the
    wilderness where that face has no realm: the far face's peoples are
    already named, so the ground joins one of them rather than founding a
    realm that has no capital, name or tongue of its own. ``back`` is the
    back's cells (``disc_shape.back_cells``); returns the realm grid and an
    account: the realms that held both faces and the cells that moved.
    """
    realm = np.asarray(realm).copy()
    land = np.asarray(land, dtype=bool)
    back = np.asarray(back, dtype=bool)
    held = land & (realm >= 0)
    split = []
    stray = np.zeros(realm.shape, dtype=bool)
    for value in np.unique(realm[held]).tolist():
        own = held & (realm == value)
        on_back = int((own & back).sum())
        on_front = int(own.sum()) - on_back
        if not on_back or not on_front:
            continue
        home = None
        seat = seats[value] if 0 <= value < len(seats) else None
        try:
            row, col = int(seat["row"]), int(seat["col"])
            if own[row, col]:
                home = bool(back[row, col])
        except (KeyError, TypeError, ValueError, IndexError):
            pass
        if home is None:
            home = on_back > on_front
        stray |= own & (back != home)
        split.append(int(value))
    if not split:
        return realm, {"realms": [], "cells": 0}
    realm[stray] = -1
    from .sphere import jump_flood_distance
    for side in (False, True):
        own = back == side
        taken = held & ~stray & own
        cells = stray & own
        if not cells.any() or not taken.any():
            continue
        _km, nearest = jump_flood_distance(grid, taken)
        realm[cells] = realm.reshape(-1)[nearest[cells]]
    return realm, {"realms": split, "cells": int(stray.sum())}


#: The rule that chooses the generated sea lanes, saved with them
#: (``transport_source.json`` settlement.sea_network_model). 1: the hub
#: lanes (founding and regional centres, two nearest each, eligibility before
#: ranking) and one feeder per road network no lane reaches. 2: those, and
#: then a lane for every port that ends none
#: (:meth:`Settlements._port_sea_lanes`). 3: every generated lane, hub,
#: feeder and port, sails at most :data:`SEA_LANE_DETOUR` times its straight
#: line, or the pass tries its next partner (:meth:`Settlements._sea_lane_path`),
#: and a port with no port or lane end in reach joins the nearest other
#: harbour on its water.
SEA_NETWORK_MODEL_VERSION = 3

#: The sea-lane rules a saved transport source may name: the current one and
#: those before it, whose lanes are as legal and only chosen by an older rule.
SEA_NETWORK_MODELS = (1, 2, 3)

#: A generated lane may sail at most this many times the straight line
#: between its two quays: a coast hugged round a cape, not a continent sailed
#: round to the harbour across a neck of land, which is no neighbour by sea
#: (the pass takes its next nearest partner instead). Before it held for
#: every lane, the hub and feeder lanes of the compact 576601 and default
#: 60613 worlds fell in two groups: 34 of 43 within 1.64 times their line,
#: and 9 from 2.08 to 9.68 (a hub lane sailed 10,229 km for 1,056); the port
#: lanes, held to twice since sea_network_model 2, reached 2.00. Twice lies in
#: that gap. At 1.75, 2 or 2.5 both worlds keep the same road-and-sea
#: networks.
SEA_LANE_DETOUR = 2.0


class Settlements:
    #: Where the last build kept the sea lanes' searches (the rebuild sets
    #: it), and this build's, for the rebuild to keep
    #: (transport_routing.SolveMemo).
    lane_memo_path = None
    lane_memo_found = None

    def __init__(self, grid, cfg, elev, land, hydro, biome_id, civ,
                 fantasy=None, surface=None, drawn_realms=None,
                 zones=None):
        self.g = grid
        self.cfg = cfg
        self.elev = elev
        self.land = land
        self.hyd = hydro
        self.biome = biome_id
        self.civ = civ
        self.fant = fantasy
        self.surface = surface
        # Borders the author drew on the canvas, if any. Full strength keeps
        # their land as author canon; lower strengths bias the realm flood.
        # See `build_realms`.
        self.drawn_realms = list(drawn_realms or [])
        # How the roster's realms claim ground, by roster id
        # (world/nation_brief.powers_by_id); empty, every realm grows alike.
        self.realm_powers = {}
        # How generated realms claim ground, by the id each had when the
        # author set it (world/nation_brief.powers_by_realm), and the id each
        # founding hearth had then, by its index now (None: the ids are the
        # seats' own numbers). Set by the re-simulation only.
        self.realm_id_powers = {}
        self.previous_capitals = None
        # Zones of continents the author said cannot be reached, as
        # (zone centres, which are isolated); see `build_sea_lanes`.
        self.zones = zones
        # Where the minor realms' seats stood before a re-simulation, so a
        # realm that is still the same place keeps its number (and with it the
        # name and canon keyed to it). Set by the re-simulation only.
        self.previous_seats = None
        self.previous_seat_rows = None
        self.seat_renumbering = None
        # The previous world's realm raster (seat index per cell, -1 for
        # none), on this grid; a realm whose seat is gone takes a new one on
        # its old ground (`_previous_realm_seats`). Set by the re-simulation.
        self.previous_realm = None
        # The previous hearths whose number another hearth now has, by id,
        # where their capitals stood (name_continuity.fallen_hearths).
        self.previous_hearths = {}
        # Previous realm id -> where its new seat stands, for a realm whose
        # capital moved to another town of its homeland; and the previous
        # realms the rebuild could not keep, with why.
        self.seat_successors = {}
        self.realms_ended = []
        # Route edit id -> the two roles its line's ends resolved to in this
        # rebuild (see _place_route_changes); read by the rebuild's report.
        self.route_change_ends = {}
        # Roads the author drew on the saved world (the Sculptor's Road
        # tool, the blank canvas, an imported map): `{"id", "points":
        # [[lon, lat], ...], "name", "road_class", "joined": [bool, bool]}`,
        # set by world/feature_edits.configure_author_roads. They are built
        # as drawn, after the generated network, whether or not the world
        # generates roads; `drawn_roads` off ("No roads") builds none.
        self.author_roads = []
        # Per road, parallel to `roads`: the author edit a drawn road came
        # from (None for a generated one), and the name the author gave it.
        self.road_drawn = []
        self.road_names = []
        # Sea lanes the author drew or imported, the same records with
        # `feature_type: sea_lane`: laid as drawn after the generated lanes;
        # `drawn_sea_lanes` off ("No sea lanes") lays none.
        self.author_sea_lanes = []
        self.sea_lane_drawn = []
        self.sea_lane_names = []
        # Railways the author drew (the Road tool's railway kinds, the blank
        # canvas): the same records, laid by the same rule, never generated.
        # Parallel lists like the roads': path, kind (mainline or branch),
        # ends, the edit it came from, and its name.
        self.author_railways = []
        self.railways = []
        self.railway_class = []
        self.railway_ends = []
        self.railway_drawn = []
        self.railway_names = []
        # Navigable river services (ES-1 Part R, world/river_service.py):
        # never generated, never modify the physical river; keyed by ordered
        # connected navigable reaches, direction and two recorded landings.
        self.author_river_services = []
        self.river_services = []
        self.river_service_class = []
        self.river_service_ends = []
        self.river_service_drawn = []
        self.river_service_names = []
        self.river_service_reaches = []
        self.river_service_direction = []
        # Walls the author drew (the Sculptor's Wall tool, world/walls.py):
        # not routes, laid exactly as drawn over sea and land. Parallel
        # lists: the cells under each, the line as drawn, its kind, the edit
        # it came from and its name.
        self.author_walls = []
        self.walls = []
        self.wall_points = []
        self.wall_class = []
        self.wall_drawn = []
        self.wall_names = []
        # Canals the author cut (the Road tool's Canal kind, world/canals.py):
        # lines of navigable water over the land that the sea lanes may sail.
        # Parallel lists: the cells under each, the line as drawn, the edit it
        # came from and its name; `canal_mask` is the land they open, or None.
        self.author_canals = []
        self.canals = []
        self.canal_points = []
        self.canal_drawn = []
        self.canal_names = []
        self.canal_mask = None
        # Ground under the author's reservoirs (world/dams.py): no generated
        # road crosses it. None for a world with no dam.
        self.reservoir_mask = None
        # Per road, parallel to `roads`: what it is on the ground
        # (world/route_kinds.py); a generated road's kind is its rank.
        self.road_kind = []
        # Drawn route edit id -> how it was built, for the rebuild's report.
        self.author_road_results = {}
        # The saved world's roads and realms, held outside the area a local
        # rebuild reaches (world/local_peoples.py). Set by that rebuild only.
        self.held = None

    @staticmethod
    def _place_roles(civilization):
        """Stable editor roles for route-capable generated places."""
        return ([f"C{i + 1}" for i in range(len(civilization.cradles))]
                + [f"s{i + 1}" for i in range(len(civilization.secondary))])

    @staticmethod
    def _route_key(kind, first, second):
        return str(kind), tuple(sorted((str(first), str(second))))

    def _route_change(self, kind, first, second):
        return (getattr(self, "route_feature_changes", {}) or {}).get(
            self._route_key(kind, first, second))

    def _edited_route_cost(self, base, change, k, start, goal, land=None):
        """Add a local avoid zone, or a kept road's old line, to one route's solve."""
        if change and change.get("action") == "keep":
            return self._kept_route_cost(base, change, land)
        if not change or change.get("action") != "reroute":
            return base
        row, col = change.get("anchor", (-1, -1))
        if not (0 <= row < self.g.h and 0 <= col < self.g.w):
            return base
        result = np.asarray(base, dtype=float).copy()
        radius_km = max(25.0, float(change.get("avoid_radius_km", 180.0)))
        coarse_km = max(float(self.g.dlat_km) * k, 1.0)
        radius = max(1, int(np.ceil(radius_km / coarse_km)))
        cy = min(result.shape[0] - 1, row // k)
        cx = min(result.shape[1] - 1, col // k)
        yy = np.arange(result.shape[0])[:, None]
        xx = np.arange(result.shape[1])[None, :]
        dx = np.minimum(np.abs(xx - cx), result.shape[1] - np.abs(xx - cx))
        cos_lat = max(0.15, np.cos(np.deg2rad(
            90.0 - (row + 0.5) * 180.0 / self.g.h)))
        if _on_plane(self.g):
            # A flat world's sheet: square cells, the edges joined only on a torus.
            cos_lat = 1.0
            if not getattr(self.g, "wraps", False):
                dx = np.abs(xx - cx)
        avoid = ((yy - cy) ** 2 + (dx * cos_lat) ** 2) <= radius ** 2
        result[avoid] += 5000.0
        # Never wall off the endpoints themselves.
        result[start] = base[start]
        result[goal] = base[goal]
        return result

    #: What a land cell on a kept road's old line costs: half the cheapest
    #: open ground (which costs 1), so the solve takes the line over any way
    #: round it. A kept road holds its line over whatever the author raised
    #: across it (a road that was there becomes a pass); only where the line
    #: now meets the sea does it bend, and the rebuild reports how much of the
    #: line it kept.
    KEPT_ROUTE_COST = 0.5

    def _kept_route_cost(self, base, change, land=None):
        """Make a kept road's old line the cheap way between its two places."""
        from .drawn_rivers import river_cells
        points = change.get("path") or []
        if len(points) < 2:
            return base
        height, width = np.shape(base)
        result = np.asarray(base, dtype=float).copy()
        for row, col in river_cells(points, width, height):
            if land is None or land[row, col]:
                result[row, col] = self.KEPT_ROUTE_COST
        return result

    def _place_route_changes(self, kind, roles, pts, shape, *, tolerance=1):
        """Re-key each route edit of one kind by the places at its line's ends.

        A route edit names its two places by role, but a rebuild can renumber
        roles: a sculpt reorders the hearths, and a kept town founded again
        joins the end of the list. Keyed by role, a removal then missed its
        road or took another road that now joined places with the same
        numbers. The edit belongs to the places where its line ended, so an
        end is the place standing within a coarse cell of it, and the role
        only when none does (or the edit was saved without its line's ends).
        """
        changes = getattr(self, "route_feature_changes", None) or {}
        height, width = shape
        row_step = max(1, self.g.h // height)
        col_step = max(1, self.g.w // width)
        for key, change in list(changes.items()):
            if key[0] != kind:
                continue
            line = change.get("feature_ends") or change.get("path") or []
            if len(line) < 2:
                continue
            ends = []
            for lon, lat in (line[0], line[-1]):
                row = min(height - 1, max(0, int((90.0 - float(lat)) / 180.0 * self.g.h) // row_step))
                col = int(((float(lon) + 180.0) % 360.0) / 360.0 * self.g.w) // col_step % width
                near = [(max(abs(r - row), min(abs(c - col), width - abs(c - col))), i)
                        for i, (r, c) in enumerate(pts)]
                reach, index = min(near) if near else (2, None)
                ends.append(roles[index] if reach <= tolerance else None)
            if None in ends or ends[0] == ends[1]:
                continue
            new_key = self._route_key(kind, *ends)
            if new_key != key and new_key in changes:
                continue
            changes.pop(key)
            changes[new_key] = change
            if change.get("id"):
                self.route_change_ends[str(change["id"])] = sorted(ends)

    def _record_route_edit(self, change):
        operation_id = change.get("id") if change else None
        if operation_id:
            counts = getattr(self, "route_edit_counts", None)
            if counts is not None:
                counts[operation_id] = counts.get(operation_id, 0) + 1

    # ------------------------------------------------------------------

    def _cost_field(self):
        """Dimensionless terrain friction; route passability is a separate mask."""
        cfg = self.cfg
        slope = self.hyd.max_slope
        elev = self.elev
        L = self.land

        cost = np.ones(elev.shape, np.float64)
        cost += 22.0 * np.clip(slope, 0, 0.25) / 0.25          # climbing hurts
        cost += 6.0 * smoothstep(700.0, 3200.0, elev)          # altitude hurts
        # High ground strongly discourages roads. This is a preference, not
        # proof that every generated summit is a strategically necessary pass.
        cost += 90.0 * smoothstep(cfg.road_wall_elev_m - 700.0,
                                  cfg.road_wall_elev_m, elev)
        # Soft ground and permanent ice, by trait: a road is slowed by what
        # the ground is like, not by what this planet calls it.
        from .biome_traits import get_vocabulary
        _terrain = get_vocabulary(getattr(self.cfg, "biome_vocabulary",
                                          "terran"))
        cost += 5.0 * _terrain.weight(self.biome, "waterlogged")  # marsh hurts
        cost += 4.0 * _terrain.weight(self.biome, "impassable_cold")
        cost += 3.0 * self.hyd.is_river                         # fords and bridges
        if self.surface is not None:
            # Rocky shield ground and waterlogged organic soils do not make
            # travel impossible, but they measurably redirect roads toward
            # deeper, better-drained corridors.
            cost += 3.4 * np.asarray(self.surface.rockiness, dtype=float)
            cost += 2.6 * (1.0 - np.asarray(self.surface.drainage, dtype=float))
        # A blight (and the ash that rides with a volcanic theme) is ground
        # people stop travelling through. Roads bend around it; the realm
        # frontier hardens on its edge and the interior goes unclaimed.
        if self.fant is not None and getattr(self.fant, "id_map", None) is not None:
            from .fantasy import FANTASY_INDEX
            fid = self.fant.id_map
            cost += 22.0 * (fid == FANTASY_INDEX["blightland"])
            cost += 10.0 * (fid == FANTASY_INDEX["ashland"])
            cost += 14.0 * (fid == FANTASY_INDEX["firelands"])
        cost = np.where(L, cost, 260.0)                         # sea is not a road
        if getattr(self, "barred_mask", None) is not None:
            cost = np.where(self.barred_mask, 260.0, cost)      # nor is ground without air
        return cost

    def _coarse(self, a, k, how="mean"):
        h, w = a.shape
        hh, ww = h // k, w // k
        b = a[: hh * k, : ww * k].reshape(hh, k, ww, k)
        return b.mean(axis=(1, 3)) if how == "mean" else b.max(axis=(1, 3))

    def build_routes(self):
        """The world's roads: the generated network, then the author's.

        ``build_roads`` switches the generated network; the roads the author
        drew are built either way ("Only the roads I draw"), unless
        ``drawn_roads`` is off too ("No roads").
        """
        from .transport_routing import MODEL_VERSION
        from .road_network import MODEL_VERSION as NETWORK_VERSION
        self.routing_model = MODEL_VERSION
        self.road_network_model = NETWORK_VERSION
        self.roads = []
        self.road_class = []
        self.road_ends = []
        if self.cfg.build_roads:
            self._build_generated_routes()
        self.road_drawn = [None] * len(self.roads)
        self.road_names = [None] * len(self.roads)
        self.road_kind = list(self.road_class)
        self.build_author_roads()
        return self.roads

    def _author_road_places(self):
        """Every settlement a drawn road may end at, keyed as the names are:
        ``(role, row, col, record)``, where ``record`` is the hearth's row for a
        founding hearth or a secondary seat (the sea-lane network's nodes) and
        None for a town."""
        civ = self.civ
        places = []
        for prefix, rows in (("C", getattr(civ, "cradles", None) or []),
                             ("s", getattr(civ, "secondary", None) or []),
                             ("t", getattr(civ, "towns", None) or [])):
            for index, row in enumerate(rows, 1):
                try:
                    places.append((f"{prefix}{index}", int(row["row"]), int(row["col"]),
                                   row if prefix != "t" else None))
                except (KeyError, TypeError, ValueError):
                    continue
        return places

    def _lay_author_routes(self, routes, kind):
        """Lay the author's roads or sea lanes as drawn: author canon.

        A drawn route is not solved. It runs where the author's line runs,
        cell by cell. Each end joins the nearest settlement within
        :func:`author_route_join_km` of where it was drawn -- the rule the
        Sculptor's preview uses, so the town an end is shown joined to is the
        town it reaches. An end the author joined to a town (``joined``)
        follows that town a little further, so a road drawn to a town still
        reaches it after a sculpt moves the town a cell.

        Returns ``(key, path, ends, places, distance_km, route)`` per route
        laid; ``places`` are the hearth records the ends joined (None for a
        town or open country).
        """
        from .drawn_rivers import river_cells
        from .route_repair import mend, wraps
        height, width = self.land.shape
        wrap_x, wrap_y = wraps(self.g)
        sea = ~np.asarray(self.land, dtype=bool)
        radius_km = float(getattr(self.g, "radius_km", 6371.0))
        cell_km = np.pi * radius_km / height
        places = self._author_road_places()
        place_lon = np.array([-180.0 + (col + 0.5) * 360.0 / width for _r, _y, col, _p in places])
        place_lat = np.array([90.0 - (row + 0.5) * 180.0 / height for _r, row, _x, _p in places])
        laid = []
        for route in routes:
            key = str(route.get("id") or "")
            points = [[float(lon), float(lat)] for lon, lat in route.get("points") or []]
            if len(points) < 2:
                self.author_road_results[key] = {"status": "invalid"}
                continue
            joined = list(route.get("joined") or [False, False])
            ends, records = [], []
            for slot, which in enumerate((0, -1)):
                lon, lat = points[which]
                best = None
                if places:
                    distance = _grid_ground_km(self.g, lon, lat, place_lon, place_lat)
                    nearest = int(np.argmin(distance))
                    reach = author_route_join_km(
                        cell_km, joined=bool(joined[slot]) if slot < len(joined) else False)
                    # Trade nodes are exact cell centres. A loose snap can
                    # pull both ends of a short link into the same town.
                    if route.get("fixed_nodes"):
                        reach = 1e-4
                    if float(distance[nearest]) <= reach:
                        best = nearest
                if best is None:
                    ends.append("")
                    records.append(None)
                    continue
                ends.append(places[best][0])
                records.append(places[best][3])
                points[which] = [float(place_lon[best]), float(place_lat[best])]
            # The line as it walks the grid, mended into a path of touching
            # cells (world/route_repair.py): a loop opened, a doubled-back
            # stretch folded away. One that cannot be is left out and
            # reported; a route never stops the build.
            cells = river_cells(points, width, height, wrap_x=wrap_x, wrap_y=wrap_y, walk=True)
            cells, mends = mend(cells, width, height, wrap_x=wrap_x, wrap_y=wrap_y,
                                passable=sea if kind == "sea_lane" else self.land)
            if cells is None:
                self.author_road_results[key] = {"status": "invalid", "kind": kind,
                                                 "reason": "no_path",
                                                 "mended": {k: n for k, n in mends.items() if n}}
                continue
            if mends["loops"] and ends[0] and ends[0] == ends[1]:
                # Opened, its last step is beside its town, not on it.
                ends[1], records[1] = "", None
            # Retain every bend in the authored line; decimation can shortcut
            # an isthmus or a deliberate shore-following route.
            kept = cells
            rows, cols = np.asarray(cells).T
            on_land = float(np.mean(self.land[rows, cols]))
            self.author_road_results[key] = {
                "status": "applied", "kind": kind, "ends": ends, "cells": len(cells),
                "land_share": round(on_land, 3)}
            if any(mends.values()):
                self.author_road_results[key]["mended"] = {
                    name: count for name, count in mends.items() if count}
            span = float(_grid_ground_km(self.g, points[0][0], points[0][1],
                                         points[-1][0], points[-1][1]))
            laid.append((key, np.asarray(kept, dtype=int), ends, records, span, route))
        return laid

    def build_author_roads(self):
        """The roads the author drew, built as drawn (see _lay_author_routes)."""
        self.author_road_results = {
            key: row for key, row in (getattr(self, "author_road_results", None) or {}).items()
            if row.get("kind") in ("sea_lane", "railway")}
        roads = list(getattr(self, "author_roads", None) or [])
        if not roads:
            return []
        if not bool(getattr(self.cfg, "drawn_roads", True)):
            for road in roads:
                self.author_road_results[str(road.get("id"))] = {"status": "roads_off"}
            return []
        built = []
        if len(getattr(self, "road_kind", None) or []) != len(self.road_class):
            self.road_kind = list(self.road_class)
        for key, path, ends, _records, _span, road in self._lay_author_routes(roads, "road"):
            # A drawn road's kind (a royal road, a causeway...) and the rank
            # the maps draw it at.
            kind = road_kind(road.get("road_class"))
            self.roads.append(path)
            self.road_class.append(rank_of(kind))
            self.road_kind.append(kind)
            self.road_ends.append(ends)
            self.road_drawn.append(key)
            self.road_names.append(str(road.get("name") or "").strip() or None)
            built.append(path)
        return built

    def build_author_railways(self):
        """The railways the author drew, laid as drawn (see _lay_author_routes).

        Never generated, and not switched by Roads: a world has exactly the
        railways its author drew."""
        self.railways, self.railway_class, self.railway_ends = [], [], []
        self.railway_drawn, self.railway_names = [], []
        rails = list(getattr(self, "author_railways", None) or [])
        built = []
        for key, path, ends, _records, _span, rail in self._lay_author_routes(rails, "railway"):
            self.railways.append(path)
            self.railway_class.append(rail_kind(rail.get("road_class")))
            self.railway_ends.append(ends)
            self.railway_drawn.append(key)
            self.railway_names.append(str(rail.get("name") or "").strip() or None)
            built.append(path)
        return built

    def build_author_river_services(self):
        """Navigable river services drawn by the author or accepted from ES-1.

        Keyed by ordered, connected navigable reaches, direction and two
        recorded landings. The physical river is never modified.
        """
        from .river_service import (
            DEFAULT_LANDING_CELLS,
            RIVER_SERVICE_DIRECTIONS,
            build_river_network,
            find_river_service_path,
            validate_river_service_record,
        )
        from .route_kinds import river_service_kind

        self.river_services = []
        self.river_service_class = []
        self.river_service_ends = []
        self.river_service_drawn = []
        self.river_service_names = []
        self.river_service_reaches = []
        self.river_service_direction = []
        services = list(getattr(self, "author_river_services", None) or [])
        if not services:
            return []

        places = {role: (int(row), int(col)) for role, row, col, _rec in self._author_road_places()}
        network = build_river_network(
            self.hyd, self.g,
            places=places,
            land=self.land,
            lake=getattr(self.hyd, "lake", None),
            elevation=getattr(self.hyd, "elevation", None),
            discharge_mean=getattr(self.hyd, "discharge_mean_m3s", None),
            discharge_min=getattr(self.hyd, "discharge_min_m3s", None),
            channel_receiver=getattr(self.hyd, "channel_receiver", None),
        )
        results = getattr(self, "author_road_results", None)
        if results is None:
            results = {}
            self.author_road_results = results

        def _snap_lonlat_to_place(lon, lat):
            row = int(np.clip(round((90.0 - float(lat)) * self.g.h / 180.0 - 0.5), 0, self.g.h - 1))
            col = int(round((float(lon) + 180.0) * self.g.w / 360.0 - 0.5)) % self.g.w
            best = None
            for role, (pr, pc) in places.items():
                dr = abs(pr - row)
                dc = abs(pc - col)
                if not getattr(self.g, "plane", False) or getattr(self.g, "wraps", False):
                    dc = min(dc, self.g.w - dc)
                d = max(dr, dc)
                if d <= DEFAULT_LANDING_CELLS + 2 and (best is None or d < best[0]):
                    best = (d, role)
            return best[1] if best is not None else None

        built = []
        for svc in services:
            key = str(svc.get("id") or "")
            direction = str(svc.get("direction") or "both").strip().lower()
            if direction not in RIVER_SERVICE_DIRECTIONS:
                results[key] = {"status": "rejected", "kind": "river_service",
                                "reason": f"invalid direction {direction!r}"}
                continue
            ends = [str(e).strip() if e else "" for e in (svc.get("ends") or [])][:2]
            pts = list(svc.get("points") or [])
            if len(ends) < 2 or not ends[0] or not ends[1]:
                if len(pts) >= 2:
                    ends = [_snap_lonlat_to_place(pts[0][0], pts[0][1]) or "",
                            _snap_lonlat_to_place(pts[-1][0], pts[-1][1]) or ""]
            if len(ends) != 2 or not ends[0] or not ends[1] or ends[0] == ends[1]:
                results[key] = {"status": "rejected", "kind": "river_service",
                                "reason": "river service requires two distinct recorded landings"}
                continue
            if ends[0] not in places or ends[1] not in places:
                results[key] = {"status": "rejected", "kind": "river_service",
                                "reason": "unknown settlement landing"}
                continue

            explicit_reaches = [int(r) for r in (svc.get("reaches") or [])]
            if explicit_reaches:
                issues = validate_river_service_record(
                    {"endpoints": ends, "reaches": explicit_reaches, "direction": direction},
                    network, places=places,
                )
                if issues:
                    results[key] = {"status": "rejected", "kind": "river_service",
                                    "reason": "; ".join(issues)}
                    continue
                # Assemble contiguous cell path along the validated explicit reaches.
                ok, _err, rdirs = network.are_reaches_connected(
                    explicit_reaches, direction=direction, navigable_only=True)
                if not ok:
                    results[key] = {"status": "rejected", "kind": "river_service",
                                    "reason": "reaches are not connected in requested direction"}
                    continue
                from .river_service import _append_cells
                cells_acc = [places[ends[0]]]
                for rid, rdir in zip(explicit_reaches, rdirs):
                    reach = network.reaches[rid]
                    seq = reach.cells if rdir == "downstream" else reach.cells[::-1]
                    _append_cells(cells_acc, seq, network, is_lake_bridge=True)
                _append_cells(cells_acc, [places[ends[1]]], network)
                path = np.asarray(cells_acc, dtype=int)
                reaches_used = explicit_reaches
            else:
                solved = find_river_service_path(network, ends[0], ends[1], direction=direction)
                if not solved.ok:
                    results[key] = {"status": "rejected", "kind": "river_service",
                                    "reason": solved.detail or solved.reason}
                    continue
                path = np.asarray(solved.cells, dtype=int)
                reaches_used = list(solved.reaches)

            self.river_services.append(path)
            self.river_service_class.append(river_service_kind(svc.get("road_class")))
            self.river_service_ends.append(list(ends))
            self.river_service_drawn.append(key or None)
            self.river_service_names.append(str(svc.get("name") or "").strip() or None)
            self.river_service_reaches.append(reaches_used)
            self.river_service_direction.append(direction)
            results[key] = {
                "status": "applied", "kind": "river_service",
                "ends": list(ends), "reaches": reaches_used,
                "direction": direction, "cells": len(path),
            }
            built.append(path)
        return built

    def build_author_sea_lanes(self):
        """The sea lanes the author drew or imported, laid as drawn, after the
        generated lanes; ``drawn_sea_lanes`` off ("No sea lanes") lays none."""
        lanes = list(getattr(self, "author_sea_lanes", None) or [])
        if not lanes:
            return []
        if not bool(getattr(self.cfg, "drawn_sea_lanes", True)):
            for lane in lanes:
                self.author_road_results[str(lane.get("id"))] = {
                    "status": "lanes_off", "kind": "sea_lane"}
            return []
        built = []
        for key, path, ends, records, span, lane in self._lay_author_routes(lanes, "sea_lane"):
            self.sea_lanes.append(path)
            if not hasattr(self, "sea_lane_access"):
                self.sea_lane_access = [None] * (len(self.sea_lanes) - 1)
            self.sea_lane_access.append(None)
            self.sea_lane_roles.append(ends)
            # The harbours it joins, as a generated lane records them, so the
            # plates can name it and travel can take it; a town or open water
            # is not a node of that network.
            self.sea_lane_ends.append((records[0], records[1], span))
            self.sea_lane_drawn.append(key)
            self.sea_lane_names.append(str(lane.get("name") or "").strip() or None)
            built.append(path)
        return built

    def _road_ground(self):
        """The ground a generated road may cross: land, not a lake, and not
        under one of the author's reservoirs (world/dams.py)."""
        ground = self.land & ~np.asarray(getattr(self.hyd, "lake", False), dtype=bool)
        if getattr(self, "reservoir_mask", None) is not None:
            ground = ground & ~self.reservoir_mask
        # Ground no one can live or travel on: a ring's strip exposed to
        # space (world/flat_peoples.py).
        if getattr(self, "barred_mask", None) is not None:
            ground = ground & ~self.barred_mask
        return ground

    def _build_generated_routes(self):
        """Nearby settlements joined by valid paths on the native ground."""
        from .transport_routing import router_for
        cfg, g = self.cfg, self.g
        cost = self._cost_field()
        ground = self._road_ground()
        router = router_for(g, ground)
        towns = list(getattr(self.civ, "towns", None) or [])
        nodes = self.civ.cradles + self.civ.secondary + towns
        major_count = len(self.civ.cradles) + len(self.civ.secondary)
        roles = self._place_roles(self.civ) + [f"t{i+1}" for i in range(len(towns))]
        pts = [(int(n["row"]), int(n["col"])) for n in nodes]

        xyz = g.xyz
        self.roads = []
        self.road_class = []
        self.road_ends = []
        seen_pairs = set()
        self._place_route_changes("road", roles, pts, cost.shape,
                                  tolerance=max(1, int(cfg.road_coarsen)))

        from .road_network import candidate_pairs
        index = {role: position for position, role in enumerate(roles)}
        removed = set()
        for key, change in (getattr(self, "route_feature_changes", {}) or {}).items():
            if key[0] == "road" and change.get("action") == "remove":
                ends = [index.get(role) for role in key[1]]
                if len(ends) == 2 and None not in ends:
                    removed.add(tuple(sorted(ends)))
                    self._record_route_edit(change)
        vectors = np.asarray([xyz[r, c] for r, c in pts]).reshape(-1, 3)
        labels = np.asarray([router.labels[r, c] for r, c in pts])
        # On a flat world's plane the places' chords are the sheet's own
        # (PlanarGrid.chord_points); on a globe the unit vectors, as ever.
        chords, chord_radius = (g.chord_points(pts) if _on_plane(g)
                                else (vectors, g.radius_km))
        periods = (np.array([g.width_km, g.height_km]) / chord_radius
                   if _on_plane(g) and g.wraps else None)
        pairs = candidate_pairs(chords, labels, major_count=major_count,
            radius_km=chord_radius, max_link_km=cfg.road_max_link_km, removed=removed, periods=periods,
            wrap_rows=getattr(g, "wraps_y", True))
        if self.held is not None:
            # A local rebuild: away from the edit the roads join the places
            # they joined (world/local_peoples.py).
            pairs = self.held.road_pairs(pairs, roles, pts, removed, vectors=vectors,
                                         radius_km=g.radius_km, max_link_km=cfg.road_max_link_km)

        # Roads share their ground: a road already built is cheaper to travel
        # than the country beside it (ROAD_REUSE), so a later road between
        # nearby places joins it rather than running alongside, and the
        # network grows trunks, junctions and shared bridges. The backbone
        # between the larger places is laid first (their indices lead).
        travel = cost.copy()
        router.prepare(travel)
        on_road = np.zeros(cost.shape, dtype=bool)
        pair_index = []

        def lay(path, a, b, change):
            path = np.asarray(path, dtype=int)
            self.roads.append(path)
            self.road_ends.append([roles[a], roles[b]])
            self._record_route_edit(change)
            pair_index.append((a, b))
            fresh = path[~on_road[path[:, 0], path[:, 1]]]
            on_road[fresh[:, 0], fresh[:, 1]] = True
            router.lower(travel, fresh, ROAD_REUSE)

        for a, b in pairs:
            seen_pairs.add((a, b))
            change = self._route_change("road", roles[a], roles[b])
            path = (self.held.road(roles[a], pts[a], roles[b], pts[b])
                    if self.held is not None and change is None else None)
            if path is None:
                edited_cost = (travel if change is None else
                               self._edited_route_cost(travel, change, 1, pts[a], pts[b], ground))
                path = router.solve(edited_cost, pts[a], pts[b])
            if path and len(path) > 1:
                lay(path, a, b, change)
        # A road the author kept joins its two places even when they are no
        # longer among each other's nearest neighbours or within the usual
        # reach: it was a road, and the author asked for it to stay one.
        index = {role: position for position, role in enumerate(roles)}
        for change in (getattr(self, "route_feature_changes", {}) or {}).values():
            if change.get("action") != "keep" or change.get("feature_type") != "road":
                continue
            ends = [index.get(str(role)) for role in
                    self.route_change_ends.get(str(change.get("id")))
                    or change.get("feature_roles") or []]
            if len(ends) != 2 or None in ends or ends[0] == ends[1]:
                continue
            a, b = sorted(ends)
            if (a, b) in seen_pairs:
                continue
            seen_pairs.add((a, b))
            path = router.solve(self._kept_route_cost(cost, change, ground), pts[a], pts[b])
            if path and len(path) > 1:
                lay(path, a, b, change)
        self.road_class = self._traffic_ranks(nodes, pair_index)
        if self.held is not None:
            # A local rebuild: every road kept on its path keeps its class,
            # and every road its number (world/local_peoples.py).
            self.held.hold_classes(self)
            self.held.number_roads(self)
        return self.roads

    def _traffic_ranks(self, nodes, pair_index):
        """Each generated road's rank by the traffic its places send along
        it (world/road_network.traffic)."""
        from .road_network import ranks_by_traffic, traffic
        from .settlement_context import DESIGN_POPULATION
        tiers = (["Capital"] * len(self.civ.cradles)
                 + ["Regional centre"] * len(self.civ.secondary)
                 + ["Town"] * (len(nodes) - len(self.civ.cradles) - len(self.civ.secondary)))
        weights = [float(node.get("population") or DESIGN_POPULATION[tier])
                   for node, tier in zip(nodes, tiers)]
        xyz = self.g.xyz
        lengths = []
        for path in self.roads:
            vectors = xyz[path[:, 0], path[:, 1]]
            if _on_plane(self.g):
                lengths.append(float(self.g.great_circle_km(vectors[1:], vectors[:-1]).sum()))
                continue
            dots = np.einsum("ij,ij->i", vectors[1:], vectors[:-1])
            lengths.append(float(np.arccos(np.clip(dots, -1.0, 1.0)).sum() * self.g.radius_km))
        flow = traffic(pair_index, lengths, weights)
        return ranks_by_traffic(flow)

    # ------------------------------------------------------------------

    def _drawn_claims(self, coarsen, shape):
        """The drawn borders on the realm flood's own coarse grid.

        Nearest-neighbour, never averaged: a claim is a realm index, and the
        mean of two realm indices is a third realm that does not exist.
        """
        if not self.drawn_realms or not getattr(self, "realm_seats", None):
            return None
        from .drawn_rivers import realm_claims
        claims = realm_claims(self.drawn_realms, self.realm_seats,
                              self.land.shape)
        if claims is None:
            return None
        height, width = shape
        rows = np.minimum(np.arange(height) * coarsen, claims.shape[0] - 1)
        columns = np.minimum(np.arange(width) * coarsen, claims.shape[1] - 1)
        return claims[np.ix_(rows, columns)]

    def _rulable(self):
        """The land a realm can rule: what the settlement score found
        liveable (civilization.liveable_ground), else all of it."""
        live = getattr(self.civ, "liveable", None)
        if live is None or np.shape(live) != self.land.shape or not np.any(live):
            return self.land
        return self.land & np.asarray(live, dtype=bool)

    def _realm_candidates(self, walk_km):
        """Every place that could raise a flag, strongest first, and how many
        of them to start with.

        A planet divided between a dozen capitals is a dozen empires whatever
        else the solver does: on four measured worlds the largest realm held
        between a quarter and two fifths of all the land, which is what a
        tester meant by "a tendency to produce massive continent spanning
        empires rather than regular sized countries". The old seat list was a
        fixed count — seven hearths and eight more — so the bigger the world,
        the bigger its countries.

        They rise in the order they really would: founding hearths first, then
        the secondary cities, then the largest towns. Every one of them is
        already a named place on the map with a language and a position, so a
        realm seated on one costs the world nothing it did not already have.

        The opening count is a guess from geometry — a capital for about every
        `REALM_PACKING` disc of its own reach — which `build_realms` then
        corrects against the ruled share it actually achieves.
        """
        cfg, g = self.cfg, self.g
        cradles = list(self.civ.cradles)
        # A centre that is its continent's only city sorts first: it has to
        # clear the cut, or that continent stays unruled however good the
        # farmland is elsewhere.
        # A place whose realm the author removed stays a place, and never
        # raises a flag again (world/feature_edits.apply_realm_removals).
        pool = sorted((c for c in self.civ.secondary if not c.get("no_seat")),
                      key=lambda c: (not c.get("landmass_seat", False),
                                     -c["suitability"]))
        pool += sorted((c for c in getattr(self.civ, "towns", []) or []
                        if not c.get("no_seat")),
                       key=lambda c: -c["suitability"])
        if (str(getattr(cfg, "civilisation", "full") or "full") == "authored"
                or str(getattr(cfg, "realm_source", "generated") or "generated") == "authored"):
            # "Only the places I place" or "Only the realms I draw": the
            # author's hearths are the realms. The self-sizing that seats
            # provincial capitals to rule a share of the land would put
            # generated realms back.
            return cradles, pool, 0, 0
        land_km2 = float(np.broadcast_to(g.cell_area_km2, self.land.shape)[self._rulable()].sum())
        ruled_km2 = land_km2 * (1.0 - float(np.clip(cfg.wilderness_share, 0.0, 0.9)))
        typical_km2 = np.pi * max(walk_km, 1.0) ** 2 * REALM_PACKING
        requested_minors = int(np.clip(
            cfg.n_minor_realms, 0, REALM_SEAT_CEILING))
        if self.drawn_realms:
            # A traced political map already says how many principal realms
            # it contains. In this mode the minor-realm control is a limit,
            # not a floor the solver may silently exceed. Treating zero as
            # "add as many as coverage needs" was especially destructive:
            # the added seats were then absorbed by the drawn borders, so the
            # map gained phantom realms in its lore without gaining coverage.
            opening = requested_minors
            minor_limit = requested_minors
        else:
            # Generated worlds remain self-sizing. Every otherwise empty
            # substantial landmass gets a seat, and the opening count follows
            # how much land the requested reach can plausibly rule.
            floor = max(requested_minors,
                        sum(1 for c in pool if c.get("landmass_seat", False)))
            opening = int(np.clip(
                round(ruled_km2 / typical_km2) - len(cradles),
                floor, REALM_SEAT_CEILING))
            minor_limit = REALM_SEAT_CEILING
        return cradles, pool, opening, minor_limit

    def _cost_per_km(self, owner, dist, seeds, k, land_c, walk_km):
        """What a kilometre of ground costs each capital, on its own terrain.

        Travel cost is a number without units until a world is under it: the
        same cost buys a thousand kilometres of plain and a hundred of broken
        highland. Comparing the cost each cell was reached at against its
        great-circle distance from the capital that reached it converts the
        two, so a reach stated in kilometres means those kilometres here.

        Per capital rather than per planet, because a rate averaged over a
        world is the wrong rate for the realm it matters most to: the one on
        the flattest, emptiest ground spends below the average everywhere it
        goes, so a ceiling set at the world rate let precisely the largest
        realm run two or three times past it. Its own rate binds it where it
        stands.
        """
        g = self.g
        rates = np.ones(len(seeds))
        held = owner >= 0
        if not held.any():
            return rates
        seat_xyz = np.stack([
            g.xyz[min(int(c["row"]), g.h - 1), min(int(c["col"]), g.w - 1)]
            for c, _ in seeds])
        coarse = g.xyz[:owner.shape[0] * k:k, :owner.shape[1] * k:k]
        if _on_plane(g):
            km = g.great_circle_km(coarse, seat_xyz[np.maximum(owner, 0)])
        else:
            dots = np.einsum("ijc,pc->ijp", coarse, seat_xyz)
            to_owner = np.take_along_axis(
                dots, np.maximum(owner, 0)[..., None].astype(np.intp), axis=2)[..., 0]
            km = np.arccos(np.clip(to_owner, -1.0, 1.0)) * g.radius_km
        # Measured on the ground a realm will actually hold: land only, far
        # enough out to be a rate rather than the rounding of one cell, and no
        # further than the reach being calibrated. The unbounded flood hands
        # every seat a tail of cells thousands of kilometres off across open
        # water at 260 cost a cell; averaging those in tripled the rate, and a
        # tripled rate is a tripled budget to spend back on cheap land.
        near = (km > 2.0 * float(g.dlat_km) * k) & (km < 1.5 * walk_km)
        useful = held & np.isfinite(dist) & near & land_c
        if not useful.any():
            return rates
        ratio = np.where(useful, dist / np.maximum(km, 1e-9), np.nan)
        rates[:] = max(float(np.nanmedian(ratio[useful])), 1e-9)
        for index in range(len(seeds)):
            mine = useful & (owner == index)
            # A seat with almost nothing around it has no rate of its own to
            # speak of; the world's is a better estimate than four cells.
            if int(mine.sum()) >= 8:
                rates[index] = max(float(np.median(ratio[mine])), 1e-9)
        return rates

    def keep_on_faces(self, back):
        """Hold each realm to one face of a two-sided disc
        (:func:`keep_realms_on_their_face`), its reach grid fitted to match."""
        realm, account = keep_realms_on_their_face(
            self.g, self.realm, self.land, back, getattr(self, "realm_seats", None) or [])
        if account["cells"]:
            self.realm = realm.astype(np.int16)
            if getattr(self, "realm_growth_km", None) is not None:
                self.realm_growth_km = fit_reach(self.realm_growth_km, self.realm)
        return account

    def build_realms(self):
        """
        Grow a realm outward from each hearth by travel cost.

        Using travel cost rather than straight-line distance is what makes the
        frontiers fall on the ranges and the straits, which is where real
        borders end up.
        """
        cfg, g = self.cfg, self.g
        if not cfg.build_realms or not self.civ.cradles:
            self.realm = np.full(self.land.shape, -1, np.int16)
            self.realm_growth_km = np.full(self.land.shape, -1.0, np.float32)
            return self.realm

        k = max(1, int(cfg.road_coarsen))
        cc = self._coarse(self._cost_field(), k)
        h, w = cc.shape
        land_c = self._coarse(self.land.astype(float), k) > 0.4
        walk_km = float(cfg.realm_reach_km)
        cradles, pool, opening, minor_limit = self._realm_candidates(walk_km)
        # A two-sided disc's faces (world/disc_faces.py): no realm grows over
        # the Edge, by land or by sea, so a realm is one face's.
        from .disc_shape import back_cells
        back = back_cells(g, cfg)
        back_c = None if back is None else self._coarse(back.astype(float), k) > 0.5

        # The flood runs on the coarsened grid, so two capitals inside one
        # coarse cell are one capital as far as it can tell: the second is
        # overwritten and finishes with no ground at all, while the naming and
        # the lore go on describing the realm it never had. A hearth is seated
        # regardless — the world is built around those — but no lesser seat
        # takes a cell that is already somebody's.
        def cell_of(place):
            return (min(int(place["row"]) // k, h - 1),
                    min(int(place["col"]) // k, w - 1))

        occupied = {cell_of(c) for c in cradles}
        seeds = [(c, True) for c in cradles]
        seated = set()
        # Pool index -> previous realm id, for the seats a whole rebuild
        # keeps, and their coarse cells, which no other town takes first.
        kept, reserved = {}, set()
        # A local rebuild seats the saved realms, in their saved order.
        held_seats = (self.held.seat_records(self.civ) if self.held is not None else None)

        def seat(indices, limit):
            """Raise a flag over the first `limit` of these, skipping doubles."""
            for index in indices:
                if len(seated) >= len(pool) or limit <= 0:
                    break
                cell = cell_of(pool[index])
                seated.add(index)
                if cell in occupied or (cell in reserved and index not in kept):
                    continue
                occupied.add(cell)
                seeds.append((pool[index], False))
                limit -= 1

        if held_seats is not None:
            seeds = [(c, index < len(cradles)) for index, c in enumerate(held_seats)]
        else:
            if self.previous_seats is not None:
                # The previous world's seats, each still standing or moved to
                # another town of its homeland. The solve below runs exactly
                # as it always has -- a rebuild that changed nothing seats
                # every one of them again and is the world it was -- and any
                # it did not reach is seated after it.
                kept = self._previous_realm_seats(pool, len(cradles), minor_limit,
                                                  cell_of, occupied)
                reserved = {cell_of(pool[index]) for index in kept}
            seat(range(len(pool)), opening)
        # The drawn-border reading below keys on the seat list, and the seat
        # list grows as the flood learns how much ground it left unruled.
        # Publishing it here keeps the claims and the indices they name in
        # step; every later seat is appended, so no index ever moves.
        self.realm_seats = [c for c, _ in seeds]

        # A border drawn on the canvas, where the author has one. At reduced
        # strength it changes the flood's price: ground inside your own border
        # is cheap to hold and ground inside somebody else's is dear. At the
        # default full strength the land inside is author canon and is restored
        # exactly after travel reach and wilderness have shaped everything
        # outside it. Water inside the polygon never becomes territory.
        #
        # Without this the drawn border reached the solver only as the homeland
        # point its capital sat on, so a realm drawn across a continent was
        # seeded in the right place and then took whatever share of it the
        # greedy flood happened to leave. On the measured world this was built
        # against, the realm held 10.3% of its own drawn ground and a stranger
        # held the rest of it.
        hold = float(np.clip(getattr(cfg, "drawn_realm_hold", 1.0), 0.0, 1.0))
        claims = self._drawn_claims(k, (h, w)) if hold > 0.0 else None
        fixed_claims = claims is not None and hold >= 1.0 - 1e-9
        mine_cost = 1.0 - 0.55 * hold
        theirs_cost = 1.0 + 2.4 * hold

        # A hearth inside somebody's drawn border is one of that realm's
        # cities, not the capital of a rival.
        #
        # Pricing alone cannot say this. A hearth that *starts* inside the
        # border starts at cost zero, so it founds a country in the middle of
        # the one the author drew and carves it up from within: five of them
        # took two fifths of one measured realm's ground. The obvious remedy
        # is the wrong one. Stopping the settlement model founding hearths
        # there would hand the author a continent-sized realm with nothing in
        # it, which is worse than the fault it fixes -- and it would answer a
        # request nobody made, because drawing a border says whose ground this
        # is, not that the ground is empty.
        #
        # So every hearth is founded exactly where it always was, keeps its
        # city, its roads, its port and its name, and simply does not raise a
        # flag of its own. It holds its seat for the indices downstream, which
        # key realms and their languages by position, and the ground beneath
        # it goes to whichever realm's flood reaches it -- normally the one
        # whose border it stands in, which is the point, and sometimes nobody,
        # which is a city outside anyone's writ and a thing this world already
        # has plenty of.
        # A founding hearth outreaches a provincial seat, and the way it does
        # that is by holding ground more cheaply, not by starting its rival in
        # debt. The handicap used to be additive -- a minor seat began a fifth
        # of the ceiling behind -- which did not make its realm smaller, it
        # deleted it: any seat a cradle's flood could reach for less than the
        # debt was swallowed whole, capital and all. That is most of why a
        # world with twenty-one candidate capitals came out with seven
        # empires. Spending cost faster leaves a lesser seat with a lesser
        # realm, which is the thing that was meant, and always leaves it the
        # ground it stands on.
        #
        # A realm on the author's roster may claim ground its own way
        # (world/nation_brief.REALM_POWERS): stronger, further across the
        # sea, or stopping at mountains and rivers. A seat with none set pays
        # exactly what it always did.
        powered = bool(self.realm_powers) or bool(self.realm_id_powers)
        sea_c = ~land_c if powered else None
        barrier_c = None
        if powered:
            barrier = natural_border_mask(
                self.elev, self.biome, getattr(self.hyd, "is_major_river", None),
                getattr(cfg, "biome_vocabulary", "terran"))
            barrier_c = self._coarse(barrier.astype(float), k) >= NATURAL_BORDER_SHARE

        def realm_ids():
            """The id each seat's realm had when the author set its powers:
            its own number on a new world and in a local rebuild (which
            seats the saved realms in their saved order), else the number
            the names follow it by (world/name_continuity.carry)."""
            if not self.realm_id_powers:
                return {}
            ids = {index: f"C{index + 1}" for index in range(len(seeds))}
            if held_seats is not None:
                return ids
            if self.previous_capitals is not None:
                for index in range(len(cradles)):
                    ids[index] = self.previous_capitals.get(index)
            if self.previous_seats is not None:
                from .name_continuity import previous_seat_ids
                found = previous_seat_ids([c for c, _ in seeds], len(cradles),
                                          {**self.previous_seats, **self.seat_successors},
                                          g, float(g.radius_km),
                                          previous_rows=self.previous_seat_rows)
                for index in range(len(cradles), len(seeds)):
                    ids[index] = found.get(index)
            return ids

        def seat_powers():
            """Each seat's powers, or None: a roster realm's from the roster,
            any other's from the author's record for its realm."""
            if not powered:
                return [None] * len(seeds)
            ids = realm_ids()
            out = []
            for index, (c, _is_cradle) in enumerate(seeds):
                roster_id = str(c.get("nation_realm_id") or "")
                out.append(self.realm_powers.get(roster_id) if roster_id
                           else self.realm_id_powers.get(ids.get(index) or ""))
            return out

        def strengths(found):
            return np.array([(row or {}).get("strength", 1.0) for row in found])

        def flood(ceiling, plain=False):
            """``plain`` grows every seat as a generated one, whatever its
            powers: the flood the cost of a kilometre is measured on."""
            weight = np.array([1.0 if is_cradle else REALM_MINOR_COST
                               for _, is_cradle in seeds])
            starts = []
            absorbed = []
            powers = [] if powered and not plain else None
            each = seat_powers() if powers is not None else None
            for i, (c, is_cradle) in enumerate(seeds):
                y, x = min(c["row"] // k, h - 1), min(c["col"] // k, w - 1)
                if powers is not None:
                    found = each[i]
                    powers.append(None if found is None else (
                        found["naval_reach"], found["natural_borders"]))
                    if found is not None and found["strength"] != 1.0:
                        weight[i] = weight[i] / found["strength"]
                if claims is not None:
                    claimed = int(claims[y, x])
                    if claimed >= 0 and claimed != i:
                        absorbed.append({"seat": i, "into": claimed,
                                         "row": int(c["row"]), "col": int(c["col"]),
                                         "cradle": bool(is_cradle)})
                        starts.append(None)
                        continue
                starts.append((y, x))
            owner, dist = realm_flood(
                cc, starts, weight, ceiling, claims=claims, mine_cost=mine_cost,
                theirs_cost=theirs_cost, powers=powers, sea=sea_c, barrier=barrier_c,
                wrap_rows=_on_plane(g) and getattr(g, "wraps_y", g.wraps), wrap_columns=not _on_plane(g) or g.wraps,
                faces=back_c)
            return owner, dist, absorbed

        # How far a capital's writ runs, in kilometres.
        #
        # The ceiling on a realm's reach used to be a bare number of cost
        # units, and a cost unit is a coarse cell of the easiest possible
        # ground: 1,250 of them was on the order of a hundred thousand
        # kilometres of road, so it never bound anything, and it stood for a
        # different distance on every grid size. What set a realm's size in
        # practice was that there were only a dozen floods to divide a planet
        # between, and the largest of them took two fifths of all its land.
        #
        # A cost cannot be converted to a distance in advance: how much cost a
        # kilometre of this world charges depends on its relief, and a flood
        # does not walk in straight lines through the average of it. So the
        # first flood is unbounded and is used to measure exactly that -- the
        # cost the solver actually paid per kilometre of ground covered -- and
        # the second spends the author's kilometres at that rate. Frontiers
        # between neighbours are identical either way, because a frontier is
        # decided by which capital is cheaper and not by any ceiling; all the
        # ceiling does is say where the far edge of the last one falls.
        #
        # The rate is measured as if no realm had powers of its own, so the
        # reach is the same kilometres for every capital: a strong realm pays
        # less for them and so runs further, and one that spills over
        # mountains spends what it saves there on the plains beyond, not on
        # a shorter writ.
        if held_seats is not None:
            reach = np.asarray(self.held.seat_reach, dtype=float)
            rates = reach / max(walk_km, 1e-9)
        else:
            owner, dist, _absorbed = flood(None, plain=True)
            rates = self._cost_per_km(owner, dist, seeds, k, land_c, walk_km)
            reach = walk_km * rates

        # Then enough capitals to rule the share the author asked for.
        #
        # A reach that binds is a reach that leaves ground outside it, and the
        # only honest way to rule more ground is to seat more capitals — the
        # previous answer, one realm spreading five thousand kilometres, is
        # the empire this is here to stop. So the seat count is solved the
        # same way the wilderness is: flood, measure the share held, and if it
        # falls short, raise a flag over the strongest towns standing on
        # ground nobody reached, until the share is met, the candidates run
        # out, or a world has as many polities as a reader can hold.
        area_c = self._coarse(g.cell_area_km2, k)
        ruled_target = 1.0 - float(np.clip(cfg.wilderness_share, 0.0, 0.9))
        # The share is of the ground people can live on: an ice sheet no one
        # settles is outside every writ, and counting it seated twenty more
        # realms elsewhere to make up for it (world sweep, 2026-12-11).
        rulable_c = land_c & (self._coarse(self._rulable().astype(float), k) > 0.4)
        land_area = float(area_c[rulable_c].sum())
        for _ in range(1 if held_seats is not None else REALM_SEAT_PASSES):
            owner, dist, absorbed = flood(reach)
            if held_seats is not None:
                break
            held = (owner >= 0) & rulable_c
            ruled = float(area_c[held].sum()) / max(land_area, 1e-9)
            room = minor_limit - (len(seeds) - len(cradles))
            if ruled >= ruled_target or len(seated) >= len(pool) or room <= 0:
                break
            free = land_c & (owner < 0)
            spare = [i for i in range(len(pool)) if i not in seated]
            unruled = [i for i in spare if free[cell_of(pool[i])]]
            # Proportional to the shortfall, so a world a long way short
            # closes the gap in a pass or two rather than in twenty.
            add = int(np.clip(round(len(seeds) * (ruled_target - ruled)
                                    / max(ruled, 0.08)), 2, room))
            before = len(seeds)
            seat(unruled or spare, add)
            if len(seeds) == before:
                break
            reach = np.concatenate([
                reach, np.full(len(seeds) - before,
                               walk_km * float(np.median(rates)))])
        if kept:
            # The previous seats the solve met its share without, seated now
            # at a pass seat's reach: a realm the author has does not end
            # because the land was ruled before the count reached it.
            before = len(seeds)
            seat([index for index in kept if index not in seated], len(kept))
            if len(seeds) > before:
                reach = np.concatenate([
                    reach, np.full(len(seeds) - len(reach), walk_km * float(np.median(rates)))])
                owner, dist, absorbed = flood(reach)
            # A seat that shares a coarse cell with a hearth or another seat
            # is one capital to the flood: its realm is the one already there.
            raised = {id(c) for c, _ in seeds}
            for index, old_id in kept.items():
                if id(pool[index]) not in raised:
                    self.seat_successors.pop(old_id, None)
                    self.realms_ended.append({"id": old_id, "reason": "shared"})
        self.realm_seats = [c for c, _ in seeds]
        self.absorbed_seats = absorbed

        # How far from its seat the flood took each piece of ground, in the
        # kilometres its own travel cost stands for: the order the realms grew
        # in, which the Chronicle reads as time. Only recorded; nothing below
        # reads it.
        seed_rates = np.concatenate([np.asarray(rates, float), np.full(
            max(0, len(seeds) - len(rates)), float(np.median(rates)))])
        final_powers = seat_powers()
        if powered:
            # A strong seat's flood paid its cost over its strength.
            seed_rates = seed_rates / strengths(final_powers)
        with np.errstate(invalid="ignore", divide="ignore"):
            reach_c = np.where(owner >= 0, dist / np.maximum(
                seed_rates[np.maximum(owner, 0)], 1e-9), np.nan)

        # Wilderness.
        #
        # A fixed cost ceiling cannot produce it: the same number that leaves a
        # third of one world unclaimed swallows the next one whole, because the
        # cost field's scale depends on the relief. With the shipped ceiling
        # every world came out 99% claimed -- a Risk board, with a frontier
        # everywhere and a wilderness nowhere.
        #
        # So the reach is solved instead of declared: take the travel-cost
        # distance the flood produced and cut it at whatever level leaves the
        # requested share of the land outside anyone's writ. That share is the
        # thing a worldbuilder actually has an opinion about.
        #
        # Ground no capital could reach at all counts toward that share, or
        # the two would fight: a world already half beyond anybody's writ
        # would have another 28% of the rest cut off it for good measure.
        #
        # By area, not by cell: an equirectangular grid packs its polar rows
        # with cells a fraction of the size of its equatorial ones, and the
        # wilderness is mostly in the far north and south, so counting cells
        # delivered 19% of a world's ground where 28% was asked for.
        share = float(np.clip(cfg.wilderness_share, 0.0, 0.9))
        cut = None
        if held_seats is not None:
            cut = self.held.wilderness_cut
            if cut is not None:
                owner = np.where(dist > cut, np.int16(-1), owner)
        elif share > 0 and rulable_c.any():
            cut = wilderness_line(dist, rulable_c, self._coarse(self.g.cell_area_km2, k), share)
            owner = np.where(dist > cut, np.int16(-1), owner)

        # A capital rules the ground it stands on.
        #
        # Nothing above guarantees that: a seat out-competed by a stronger
        # neighbour, or standing past the wilderness cut, could finish with no
        # territory at all — while the naming, the lore and the Compendium all went
        # on describing it, because they are keyed to the seat list rather
        # than to the map. That is a country in the index of the book and
        # nowhere on the plate. A seat the author's own drawn border folded
        # into somebody else's realm is the one exception: it was never a
        # rival, and it never raised a flag to begin with.
        folded = {int(row["seat"]) for row in absorbed}
        for index, (seat, _is_cradle) in enumerate(seeds):
            if index in folded:
                continue
            owner[min(seat["row"] // k, h - 1),
                  min(seat["col"] // k, w - 1)] = np.int16(index)

        H, W = self.land.shape
        full = np.repeat(np.repeat(owner, k, axis=0), k, axis=1)[:H, :W]
        if full.shape != (H, W):
            # A grid that is not a multiple of the coarsening leaves its last
            # rows and columns outside every coarse cell. They take their
            # neighbour's owner rather than reading as a strip of wilderness
            # down the map seam.
            full = np.pad(full, ((0, H - full.shape[0]),
                                 (0, W - full.shape[1])), mode="edge")
        realm = np.where(self.land, full, -1).astype(np.int16)
        # The flood ran on the coarse grid, so every frontier it drew is a
        # staircase of k-cell blocks -- the "blocky rectangles" a tester saw
        # beside the borders they had traced. A majority vote at full
        # resolution rounds the steps off without moving the frontier.
        realm = smooth_frontiers(realm, self.land, k)
        fixed_realm_count = 0
        traced = []
        if fixed_claims:
            # Enforce against the full-resolution polygon rather than the
            # route solver's coarse grid. Otherwise a four-cell stair-step can
            # visibly leak wilderness or a neighbour across the line the
            # author actually traced.
            from .drawn_rivers import realm_claims
            exact = realm_claims(
                self.drawn_realms, self.realm_seats, self.land.shape)
            if exact is not None:
                authored_land = (exact >= 0) & self.land
                fixed_realm_count = int(np.unique(exact[authored_land]).size)
                realm = confine_drawn_realms(g, realm, exact, self.land)
                traced = [int(value) for value in np.unique(exact[exact >= 0])]
        # The small islands off a realm's coast that its flood never crossed
        # to. A traced realm holds what its border encloses and no more.
        naval = {index: found["naval_reach"] for index, found in enumerate(final_powers)
                 if found is not None}
        realm, islands_joined = join_islands(
            g, realm, self.land, naval, exclude=traced + sorted(folded), back=back)
        # Re-stamped at full resolution: the smoothing above must not take a
        # capital's own cell from it.
        for index, (seat, _is_cradle) in enumerate(seeds):
            row, col = min(int(seat["row"]), H - 1), min(int(seat["col"]), W - 1)
            if index not in folded and self.land[row, col]:
                realm[row, col] = np.int16(index)
        seat_reach = np.asarray(reach, dtype=float)
        if self.previous_seats is not None and held_seats is None:
            realm, seeds, absorbed = self._keep_seat_numbers(realm, seeds, absorbed, len(cradles))
            self.realm_seats = [c for c, _ in seeds]
            self.absorbed_seats = absorbed
            if self.seat_renumbering["order"] is not None:
                seat_reach = seat_reach[self.seat_renumbering["order"]]
                final_powers = [final_powers[index] for index in self.seat_renumbering["order"]]
        else:
            # A new world numbers its seats as they fall, and held seats are
            # already in their saved order; kept so a rebuild can ask whether
            # the next one would number them the same way.
            self.seat_renumbering = {"natural": [seat for seat, _ in seeds], "order": None}
        self.realm = realm.astype(np.int16)
        self.realm_growth_km = self._reach_grid(reach_c, k)
        if held_seats is not None:
            # Only the realms whose towns changed take their new borders.
            self.realm, self.realm_growth_km = self.held.compose_realms(
                self.realm, self.realm_growth_km, self.civ)
        face_split = None
        if back is not None:
            face_split = self.keep_on_faces(back)

        area = np.broadcast_to(g.cell_area_km2, self.land.shape)
        rulable = self._rulable()
        actual_ruled = float(area[(self.realm >= 0) & rulable].sum()) / max(
            float(area[rulable].sum()), 1e-9)
        self.realm_reach = {
            "reach_km": walk_km,
            "seats": len(seeds),
            "cradles": len(cradles),
            "ruled_share": round(actual_ruled, 4),
            "requested_ruled_share": round(ruled_target, 4),
            # What a local rebuild holds the realms to (world/local_peoples.py):
            # each seat's reach in travel cost, in seat order, and the
            # wilderness line.
            "seat_reach": [float(value) for value in seat_reach],
            "wilderness_cut": None if cut is None else float(cut),
            "islands_joined": int(islands_joined),
        }
        if face_split is not None:
            # Realms that still held both faces after the flood (a local
            # rebuild's saved ground, say), and the far-face cells they gave
            # up: none on a world grown here.
            self.realm_reach["face_split"] = face_split
        if self.realm_powers:
            # The claim parameters this build grew the roster's realms with,
            # by roster id: the Nations panel compares them with the roster
            # to say which changes wait for a rebuild.
            self.realm_reach["powers"] = {
                key: dict(value) for key, value in sorted(self.realm_powers.items())}
        realm_powers = {f"C{index + 1}": dict(found)
                        for index, (found, (seat, _c)) in enumerate(zip(final_powers, seeds))
                        if found is not None and not seat.get("nation_realm_id")}
        if realm_powers:
            # And the generated realms', by their realm id now: the Nations
            # panel compares them with lore_overrides ``realm_powers``.
            self.realm_reach["realm_powers"] = realm_powers
        if claims is not None:
            self.realm_reach["drawn_border_mode"] = (
                "fixed" if fixed_claims else "influence")
            self.realm_reach["drawn_realms"] = (
                fixed_realm_count if fixed_claims
                else int(np.unique(claims[claims >= 0]).size))
        return self.realm

    def _reach_grid(self, reach_c, k):
        """The coarse reach at full resolution, on the realms' final ground."""
        H, W = self.land.shape
        full = np.repeat(np.repeat(reach_c, k, axis=0), k, axis=1)[:H, :W]
        if full.shape != (H, W):
            full = np.pad(full, ((0, H - full.shape[0]), (0, W - full.shape[1])), mode="edge")
        return fit_reach(full, self.realm)

    def _previous_realm_seats(self, pool, cradles, limit, cell_of=None, occupied=()):
        """The candidates that seat the previous world's minor realms again:
        pool index -> previous realm id, in the previous realms' order.

        ``cell_of`` gives a place's coarse flood cell and ``occupied`` the
        cells the hearths hold.

        The seat solve picks the strongest towns until the land is ruled, and
        an edit anywhere moves what "strongest" and "enough" mean: a two-stroke
        raise over a fifth of the land re-ranked the towns, and two realms
        holding 4.3% and 1.7% of the territory were not seated again while
        their capitals still stood. A realm is the author's as much as a
        name is, so each previous seat is seated whatever the solve picks --
        the same town where it still stands (within a settlement's reach),
        else the strongest town on the ground the realm held, where that
        ground is still land and a town stands on it. Only a realm with
        neither ends, and says why (``realms_ended``).
        """
        from .name_continuity import _cell, pair_settlements, settlement_reach_km
        g = self.g
        old = {key: point for key, point in (self.previous_seats or {}).items()
               if str(key)[:1] == "C" and str(key)[1:].isdigit() and int(str(key)[1:]) > cradles}
        # A hearth that is a hearth no longer -- its number went to another
        # hearth's capital -- is a realm all the same, and is seated as one.
        fallen = dict(getattr(self, "previous_hearths", None) or {})
        old.update(fallen)
        if not old or limit <= 0:
            return {}

        def points(prefix, places):
            return {f"{prefix}{index}": point for index, place in enumerate(places)
                    for point in [_cell(g, place.get("row"), place.get("col"))] if point}

        now = points("p", pool)
        # A seat that is now a hearth's capital is that hearth's city; one the
        # author took the flag from (feature_edits.apply_realm_removals) stays
        # down. Both are paired here so neither hands its realm to the next
        # town along.
        hearths = points("h", self.civ.cradles)
        removed = points("x", [c for group in ("secondary", "towns")
                               for c in getattr(self.civ, group, None) or [] if c.get("no_seat")])
        reach = settlement_reach_km(g, float(g.radius_km), {"grid_rows": self.previous_seat_rows})
        paired = pair_settlements(old, {**now, **hearths, **removed}, reach, float(g.radius_km))
        # Two capitals in one coarse cell are one capital to the flood
        # (`build_realms`), so a kept town whose cell a hearth or an earlier
        # kept seat already holds is no seat at all: its realm looks for
        # another town on its ground, as if its capital were gone.
        used = set(occupied)
        found, settled, crowded = {}, set(), set()
        for new, old_id in sorted(paired.items(), key=lambda item: int(item[1][1:])):
            if new[:1] != "p":
                # Now a hearth's capital, a minor realm rules on as that
                # hearth's realm and under its name (name_continuity.carry).
                settled.add(old_id)
                continue
            cell = cell_of(pool[int(new[1:])]) if cell_of is not None else None
            if cell is not None and cell in used:
                crowded.add(old_id)
                continue
            used.add(cell)
            found[old_id] = int(new[1:])
            settled.add(old_id)
        homeland = self.previous_realm
        if homeland is not None and np.shape(homeland) != self.land.shape:
            homeland = None
        taken = set(found.values())
        H, W = self.land.shape
        for old_id in sorted(old, key=lambda key: int(key[1:])):
            if old_id in settled:
                continue
            if homeland is None:
                if old_id in crowded:
                    self.realms_ended.append({"id": old_id, "reason": "shared"})
                continue
            ground = (homeland == int(old_id[1:]) - 1) & self.land
            if not ground.any():
                self.realms_ended.append({"id": old_id, "reason": "land"})
                continue
            # The pool is strongest first: the homeland's best town is its
            # new capital.
            successor = next((index for index, place in enumerate(pool) if index not in taken
                              and ground[min(int(place["row"]), H - 1), min(int(place["col"]), W - 1)]
                              and (cell_of is None or cell_of(place) not in used)),
                             None)
            if successor is None:
                self.realms_ended.append({"id": old_id,
                                          "reason": "shared" if old_id in crowded else "town"})
                continue
            taken.add(successor)
            if cell_of is not None:
                used.add(cell_of(pool[successor]))
            found[old_id] = successor
            self.seat_successors[old_id] = now[f"p{successor}"]
        for old_id in fallen:
            if old_id in found:
                # A fallen hearth was never a minor seat: it pairs at its
                # new seat as a moved one does.
                self.seat_successors[old_id] = now[f"p{found[old_id]}"]
        ordered = sorted(found.items(), key=lambda item: int(item[0][1:]))
        for old_id, _index in ordered[limit:]:
            # Past the number of realms the author asked for.
            self.seat_successors.pop(old_id, None)
        return {index: old_id for old_id, index in ordered[:limit]}

    def _keep_seat_numbers(self, realm, seeds, absorbed, cradles):
        """Renumber the minor realms so each still-same seat has its old number."""
        from .name_continuity import seat_order
        natural = [seat for seat, _ in seeds]
        # A realm whose capital moved within its homeland stands at its new seat.
        previous = {**self.previous_seats, **(getattr(self, "seat_successors", None) or {})}
        order = seat_order(natural, cradles, previous, self.g, float(self.g.radius_km),
                           previous_rows=getattr(self, "previous_seat_rows", None))
        # Kept so a finished rebuild can ask whether the next one, reading the
        # seats this one saves, would number them the same way
        # (world.stage_checkpoint).
        self.seat_renumbering = {"natural": natural, "order": order}
        if order is None:
            return realm, seeds, absorbed
        renumber = np.empty(len(order), dtype=np.int16)
        renumber[order] = np.arange(len(order), dtype=np.int16)
        realm = np.where(realm >= 0, renumber[np.clip(realm, 0, None)], realm).astype(np.int16)
        absorbed = [dict(row, seat=int(renumber[row["seat"]]),
                         into=int(renumber[row["into"]]) if int(row["into"]) >= 0 else row["into"])
                    for row in absorbed]
        return realm, [seeds[index] for index in order], absorbed

    # ------------------------------------------------------------------

    def build_sea_lanes(self):
        """
        Shipping between ports.

        The land cost field makes the sea impassable, which is wrong for a world
        whose settlement model already rewards harbours: several hearths here
        are maritime, and without lanes an island realm cannot exist. Water is
        cheap, the open ocean slightly less cheap than the coast, and land is a
        wall -- the mirror of the road problem.
        """
        from .transport_routing import MODEL_VERSION
        self.routing_model = MODEL_VERSION
        self.sea_network_model = SEA_NETWORK_MODEL_VERSION
        self.sea_lane_access = []
        self.sea_lanes = []
        self.sea_lane_ends = []
        self.sea_lane_roles = []
        self.ports = []
        if self.cfg.build_sea_lanes:
            self._build_generated_sea_lanes()
        # Per lane, parallel to `sea_lanes`: the author edit a drawn or
        # imported lane came from (None for a generated one), and its name.
        self.sea_lane_drawn = [None] * len(self.sea_lanes)
        self.sea_lane_names = [None] * len(self.sea_lanes)
        self.build_author_sea_lanes()
        measured = self.__dict__.pop("_canal_measure", None)
        if self.canals and measured is not None:
            # What each canal changed: the lanes through it, and how far they
            # would sail with it shut (world/canals.py).
            from .canals import measure_canals
            measure_canals(self, *measured)
        return self.sea_lanes

    def _build_generated_sea_lanes(self):
        """The least-cost lanes between the world's harbours."""
        cfg, g = self.cfg, self.g
        from .transport_routing import router_for
        lake = np.asarray(getattr(self.hyd, "lake", False), dtype=bool)
        ground = self.land & ~lake
        water = ~self.land & ~lake
        if getattr(self, "barred_mask", None) is not None:
            # A sea frozen solid under no air carries no ship.
            ground = ground & ~self.barred_mask
            water = water & ~self.barred_mask
        canal = getattr(self, "canal_mask", None)
        sea_alone = None
        if canal is not None:
            # The author's canals are sea to a ship (world/canals.py); the
            # sea without them is kept to measure what each one saves.
            sea_alone = water
            water = water | canal
        marine = router_for(g, water)
        shore = router_for(g, ground)
        # Shallow water is preferred, but land and lakes are hard barriers.
        cost = 1.0 + 2.2 * np.clip(-self.elev / 4000.0, 0, 1)
        if sea_alone is not None:
            self._canal_measure = (router_for(g, sea_alone), cost, 1.0)
        if self.lane_memo_path and water.any():
            # The lanes the last build laid answer every search the ground it
            # changed does not reach (transport_routing.SolveMemo).
            from .transport_routing import SolveMemo
            marine.memo = SolveMemo(marine, cost, SolveMemo.read(self.lane_memo_path))
        ports = []
        nodes = self.civ.cradles + self.civ.secondary
        roles = self._place_roles(self.civ)
        for role, c in zip(roles, nodes):
            if c["coast_distance_km"] > cfg.port_max_coast_km:
                continue
            quays = shore.shore_access((int(c["row"]), int(c["col"])), marine.labels,
                                       max(float(cfg.port_max_coast_km), shore.vertical))
            if quays:
                ports.append((quays, c, role))
        self.ports = [p[1] for p in ports]
        # Towns are harbours too: a feeder lane may end at one (below).
        harbours = []
        for index, c in enumerate(getattr(self.civ, "towns", None) or []):
            if c.get("coast_distance_km", np.inf) > cfg.port_max_coast_km:
                continue
            quays = shore.shore_access((int(c["row"]), int(c["col"])), marine.labels,
                                       max(float(cfg.port_max_coast_km), shore.vertical))
            if quays:
                harbours.append((quays, c, f"t{index + 1}"))
        self._place_route_changes("sea_lane", [p[2] for p in ports + harbours],
                                  [(p[1]["row"], p[1]["col"]) for p in ports + harbours],
                                  cost.shape, tolerance=max(1, int(cfg.road_coarsen)))

        xyz = g.xyz
        # A zone the author set beyond reach has no lane into or out of it.
        # Its ocean is wide, but width is only a number: a lane builder asked
        # for the two nearest harbours would still find one across it from a
        # harbour with no neighbour closer.
        def zone_of_point(c):
            if self.zones is None:
                return 0
            return int(np.argmax(np.asarray(self.zones[0]) @ xyz[c["row"], c["col"]]))

        zone_of = [zone_of_point(p[1]) for p in ports]
        cut_off = self.zones[1] if self.zones is not None else None
        # The dearest sea cell bounds every lane's search (_sea_lane_path).
        dearest = float(np.max(cost[water])) if water.any() else 1.0
        laid, tried = set(), set()
        removed_seen = set()
        for a in range(len(ports)):
            d = []
            for b in range(len(ports)):
                if a == b:
                    continue
                if cut_off is not None and zone_of[a] != zone_of[b] and (
                        cut_off[zone_of[a]] or cut_off[zone_of[b]]):
                    continue
                if self._out_of_contact(ports[a][1], ports[b][1]):
                    continue
                # Sparse slots belong to reachable, permitted destinations.
                # Nearer ports on another water body must not hide a valid
                # neighbour, and an authored removal must not consume a slot.
                if not ports[a][0].keys() & ports[b][0].keys():
                    continue
                pa = xyz[ports[a][1]["row"], ports[a][1]["col"]]
                pb = xyz[ports[b][1]["row"], ports[b][1]["col"]]
                distance = _arc_km(g, pa, pb)
                if distance > cfg.sea_lane_max_km:
                    continue
                change = self._route_change("sea_lane", ports[a][2], ports[b][2])
                if change and change.get("action") == "remove":
                    # By role, as the feeder and port passes key it, so a
                    # removal they meet again is still counted once.
                    pair = tuple(sorted((ports[a][2], ports[b][2])))
                    if pair not in removed_seen:
                        self._record_route_edit(change)
                        removed_seen.add(pair)
                    continue
                d.append((distance, b))
            d.sort()
            # The two nearest a lane can be laid to: a neighbour the sea
            # reaches only far round (SEA_LANE_DETOUR) gives its slot to the
            # next nearest. A lane laid from the other end fills a slot here
            # too, as it always has.
            filled = 0
            for dist, b in d:
                if filled == 2:
                    break
                key = (min(a, b), max(a, b))
                if key in laid:
                    filled += 1
                    continue
                if key in tried:
                    continue
                tried.add(key)
                change = self._route_change(
                    "sea_lane", ports[a][2], ports[b][2])
                best = self._sea_lane_path(ports[a][0], ports[b][0], change, marine,
                                           cost, water, dearest)
                if best is None:
                    continue
                laid.add(key)
                filled += 1
                self.sea_lanes.append(np.asarray(best[1], dtype=int))
                self.sea_lane_access.append(best[2])
                self.sea_lane_roles.append([ports[a][2], ports[b][2]])
                self._record_route_edit(change)
                self.sea_lane_ends.append((ports[a][1], ports[b][1], dist))
        # Every road network with a harbour reaches a lane, then every port
        # ends one. The port lanes only add to the network: laid first, they
        # took the place of feeders whose crossings other routes ran along,
        # and 29 prices of the default world grew dearer.
        self._feeder_sea_lanes(ports + harbours, marine, cost, water, removed_seen,
                               zone_of_point, dearest)
        self._port_sea_lanes(ports + harbours, marine, cost, water, removed_seen,
                             zone_of_point, dearest)
        # Handed to the rebuild, which keeps it beside its checkpoints; never
        # part of the settlements themselves.
        self.lane_memo_found = marine.memo
        if self.held is not None:
            # A local rebuild: the saved lanes away from the edit stand
            # (world/local_peoples.py).
            self.held.hold_sea_lanes(self, self.civ)
        return self.sea_lanes

    def _out_of_contact(self, a, b):
        """Whether the author keeps the two places' worlds out of contact.

        An ocean at least contact.DIVIDE_GAP_KM wide between two inhabited
        worlds, with Contact between continents set to out of contact: no
        generated lane crosses it (the author's own lanes still do).
        """
        contact = getattr(self.civ, "contact", None)
        return bool(contact is not None and contact.unreachable(a, b))

    def _sea_lane_path(self, quays_a, quays_b, change, marine, cost, water, dearest,
                       *, sails=False):
        """The cheapest lane between two harbours, or None if none may be laid.

        Tried on every marine basin both harbours have a quay on, a lane
        sails at most :data:`SEA_LANE_DETOUR` times the straight line between
        its quays: a coast hugged round a cape, not a continent sailed round
        to the harbour across a neck of land, which is no neighbour by sea.
        Every generated lane keeps that rule, hub, feeder and port alike, and
        the pass that asked tries its next partner. A lane the author
        rerouted sails as far round as the edit makes it. Two harbours on one
        quay cross there, as a ferry crosses a strait one cell wide; a lane
        that ``sails`` (a port's own, laid so that ships call) needs two.
        Returns ``(score, cells, [first access steps, last access steps])``.
        """
        from .transport_routing import path_cost, path_km
        g = self.g
        authored = bool(change) and change.get("action") == "reroute"
        best = None
        for basin in sorted(quays_a.keys() & quays_b.keys()):
            access_a, first = quays_a[basin]
            access_b, last = quays_b[basin]
            start, goal = first[-1], last[-1]
            if start == goal and sails:
                continue
            edited_cost = self._edited_route_cost(cost, change, 1, start, goal, water)
            if start == goal:
                path = [start]
            elif authored:
                path = marine.solve(edited_cost, start, goal)
            else:
                line = (float(g.great_circle_km(g.xyz[start], g.xyz[goal])) if _on_plane(g)
                        else float(np.arccos(np.clip(g.xyz[start] @ g.xyz[goal], -1.0, 1.0))
                                   * g.radius_km))
                path = marine.solve(edited_cost, start, goal,
                                    max_cost=SEA_LANE_DETOUR * line * dearest)
                if path is not None and path_km(path, marine) > SEA_LANE_DETOUR * line:
                    path = None
            if path is None:
                continue
            score = access_a + path_cost(path, edited_cost, marine) + access_b
            if best is None or score < best[0]:
                best = (score, first[:-1] + path + last[-2::-1],
                        [len(first) - 1, len(last) - 1])
        return best

    def _port_sea_lanes(self, harbours, marine, cost, water, removed_seen, zone, dearest):
        """Every port ends a sea lane.

        A port is the better-sheltered half of the places near the sea
        (civilization._mark_ports), and its dossier says ships call there,
        but the hub lanes join only founding and regional centres and the
        feeders one harbour per road network: 112 of the compact test world's
        125 ports ended no lane, and the catch of 16 of them reached no
        coastal market to be landed at. Each port that ends no lane gets one,
        to the nearest harbour already on the sea network (a lane's end),
        nearest first, so a coast of ports joins hop by hop instead of each
        sailing to a distant hub. Only when no waiting port has a lane end in
        reach does one join the nearest other port, and only when none has a
        port either, the nearest other harbour on its water: a port is on
        water a ship can leave (civilization._open_water), which another
        harbour may share with it alone, and its ships load at that town's
        shore.

        A port lane keeps the hub lanes' rules -- a shared marine basin,
        within ``sea_lane_max_km``, never into a zone the author cut off or
        along a lane the author removed, at most :data:`SEA_LANE_DETOUR`
        times the straight line between its quays (:meth:`_sea_lane_path`)
        -- and one of its own: it sails from one quay to another, not from
        one quay to itself. A port no harbour is in reach of ends no lane,
        and its dossier says so.
        """
        cfg, g = self.cfg, self.g
        ports = np.array([bool(c.get("port")) for _q, c, _r in harbours], dtype=bool)
        if not ports.any():
            return
        roles = [role for _q, _c, role in harbours]
        index = {role: i for i, role in enumerate(roles)}
        lane_ends = {str(end) for ends in self.sea_lane_roles for end in ends}
        ended = np.array([role in lane_ends for role in roles], dtype=bool)
        if not (ports & ~ended).any():
            return
        points = np.array([g.xyz[int(c["row"]), int(c["col"])] for _q, c, _r in harbours])
        if _on_plane(g):
            km = g.great_circle_km(points[:, None, :], points[None, :, :])
        else:
            km = np.arccos(np.clip(points @ points.T, -1.0, 1.0)) * g.radius_km
        allowed = km <= cfg.sea_lane_max_km
        np.fill_diagonal(allowed, False)
        shared = np.zeros_like(allowed)
        basins = {}
        for i, (quays, _c, _r) in enumerate(harbours):
            for basin in quays:
                basins.setdefault(basin, []).append(i)
        for members in basins.values():
            shared[np.ix_(members, members)] = True
        allowed &= shared
        cut_off = self.zones[1] if self.zones is not None else None
        if cut_off is not None:
            zones = np.array([zone(c) for _q, c, _r in harbours])
            closed = np.asarray(cut_off, dtype=bool)[zones]
            allowed &= (zones[:, None] == zones[None, :]) | ~(closed[:, None] | closed[None, :])
        contact = getattr(self.civ, "contact", None)
        if contact is not None and contact.mode == "out_of_contact" and contact.divided:
            worlds = np.array([contact.world_at(c["row"], c["col"]) for _q, c, _r in harbours])
            allowed &= ((worlds[:, None] == worlds[None, :])
                        | (worlds[:, None] < 0) | (worlds[None, :] < 0))
        # A lane the author removed is not laid; the removal is counted once
        # where it decided something, between a waiting port and a harbour
        # it could have sailed to.
        waiting = ports & ~ended
        for key, change in (getattr(self, "route_feature_changes", None) or {}).items():
            if key[0] != "sea_lane" or change.get("action") != "remove":
                continue
            i, j = index.get(key[1][0]), index.get(key[1][1])
            if i is None or j is None:
                continue
            if allowed[i, j] and (waiting[i] or waiting[j]) and key[1] not in removed_seen:
                self._record_route_edit(change)
                removed_seen.add(key[1])
            allowed[i, j] = allowed[j, i] = False
        while True:
            waiting = ports & ~ended
            if not waiting.any():
                return
            candidates = allowed & waiting[:, None]
            for pick in (candidates & ended[None, :], candidates & ports[None, :], candidates):
                if pick.any():
                    break
            else:
                return
            # Nearest first; equal distances go to the earlier places.
            i, j = np.unravel_index(int(np.argmin(np.where(pick, km, np.inf))), km.shape)
            allowed[i, j] = allowed[j, i] = False
            (qa, ca, ra), (qb, cb, rb) = harbours[i], harbours[j]
            change = self._route_change("sea_lane", ra, rb)
            best = self._sea_lane_path(qa, qb, change, marine, cost, water, dearest,
                                       sails=True)
            if best is None:
                continue
            self.sea_lanes.append(np.asarray(best[1], dtype=int))
            self.sea_lane_access.append(best[2])
            self.sea_lane_roles.append([ra, rb])
            self._record_route_edit(change)
            self.sea_lane_ends.append((ca, cb, float(km[i, j])))
            ended[i] = ended[j] = True

    def _feeder_sea_lanes(self, harbours, marine, cost, water, removed_seen, zone, dearest):
        """One lane for each road network no lane reaches, from its best harbour.

        The generated lanes join the founding and secondary cities. A town is
        a harbour too, and a town alone on its island -- or an island's whole
        road network -- otherwise has no recorded way to anywhere though the
        map marks it a port. Each such network gets one lane: from whichever
        of its harbours is nearest a harbour the sea network already reaches
        (another unreached network's harbour only when none is in reach),
        within the usual lane reach, never into a zone the author cut off or
        along a lane the author removed, and by the lane rules every
        generated lane keeps (:meth:`_sea_lane_path`): a harbour the sea
        reaches only far round gives way to the next nearest. A network with
        no harbour in reach stays apart, and the connectivity check says so.
        """
        cfg, g = self.cfg, self.g
        towns = list(getattr(self.civ, "towns", None) or [])
        roles = self._place_roles(self.civ) + [f"t{i + 1}" for i in range(len(towns))]
        parent = {role: role for role in roles}

        def find(role):
            while parent[role] != role:
                parent[role] = parent[parent[role]]
                role = parent[role]
            return role

        for ends in (list(getattr(self, "road_ends", []) or [])
                     + list(getattr(self, "railway_ends", []) or [])
                     + list(self.sea_lane_roles)):
            if len(ends) == 2 and all(str(end) in parent for end in ends):
                parent[find(str(ends[0]))] = find(str(ends[1]))
        laned = {find(str(end)) for ends in self.sea_lane_roles for end in ends
                 if str(end) in parent}
        xyz = g.xyz
        cut_off = self.zones[1] if self.zones is not None else None
        order = {role: index for index, role in enumerate(roles)}
        while True:
            groups = {}
            for quays, c, role in harbours:
                groups.setdefault(find(role), []).append((quays, c, role))
            unreached = sorted((root for root in groups if root not in laned),
                               key=lambda root: order[root])
            added = False
            for root in unreached:
                if find(root) in laned:
                    continue
                choices = []
                for qa, ca, ra in groups[root]:
                    pa = xyz[ca["row"], ca["col"]]
                    for qb, cb, rb in harbours:
                        if find(rb) == find(ra) or not qa.keys() & qb.keys():
                            continue
                        if cut_off is not None and zone(ca) != zone(cb) and (
                                cut_off[zone(ca)] or cut_off[zone(cb)]):
                            continue
                        if self._out_of_contact(ca, cb):
                            continue
                        pb = xyz[cb["row"], cb["col"]]
                        distance = _arc_km(g, pa, pb)
                        if distance > cfg.sea_lane_max_km:
                            continue
                        change = self._route_change("sea_lane", ra, rb)
                        if change and change.get("action") == "remove":
                            pair = tuple(sorted((ra, rb)))
                            if pair not in removed_seen:
                                self._record_route_edit(change)
                                removed_seen.add(pair)
                            continue
                        choices.append((find(rb) not in laned, distance,
                                        order[ra], order[rb], qa, ca, ra, qb, cb, rb))
                for _far, distance, _oa, _ob, qa, ca, ra, qb, cb, rb in sorted(
                        choices, key=lambda row: row[:4]):
                    change = self._route_change("sea_lane", ra, rb)
                    # One the sea reaches only far round gives way to the next.
                    best = self._sea_lane_path(qa, qb, change, marine, cost, water, dearest)
                    if best is None:
                        continue
                    self.sea_lanes.append(np.asarray(best[1], dtype=int))
                    self.sea_lane_access.append(best[2])
                    self.sea_lane_roles.append([ra, rb])
                    self._record_route_edit(change)
                    self.sea_lane_ends.append((ca, cb, distance))
                    # The joined network now has a lane: a way somewhere.
                    parent[find(ra)] = find(rb)
                    laned.add(find(rb))
                    added = True
                    break
            if not added:
                return

    def _pass_flanks(self, road, k):
        """How far the ground rises above road cell ``k`` on each side across it.

        Sampled along the ground-true perpendicular to the road's local
        heading, one cell height per step out to :data:`PASS_FLANK_REACH_KM`.
        """
        height, width = self.land.shape
        y, x = int(road[k, 0]), int(road[k, 1]) % width
        before, after = road[max(0, k - 2)], road[min(len(road) - 1, k + 2)]
        step_km = float(self.g.dlat_km)
        across_km = max(1e-6, float(self.g.dlon_km[y, 0]))
        d_col = float(after[1] - before[1])
        if d_col > width / 2:
            d_col -= width
        elif d_col < -width / 2:
            d_col += width
        heading = np.array([float(after[0] - before[0]) * step_km, d_col * across_km])
        heading /= float(np.hypot(*heading)) or 1.0
        normal = (heading[1], -heading[0])
        steps = max(2, int(np.ceil(PASS_FLANK_REACH_KM / step_km)))
        ground = float(self.elev[y, x])
        rises = []
        for sign in (1.0, -1.0):
            highest = -np.inf
            for step in range(1, steps + 1):
                row = int(round(y + sign * normal[0] * step))
                col = int(round(x + sign * normal[1] * step * step_km / across_km)) % width
                if 0 <= row < height:
                    highest = max(highest, float(self.elev[row, col]))
            rises.append(highest - ground)
        return rises

    def find_passes(self):
        """
        The places worth fortifying: where a road crosses between higher ground.

        A fortress is not a decoration scattered on high ground -- it is built
        where traffic is funnelled. The roads are already solved as least-cost
        paths; a held pass is a high point of one that climbs real relief and
        has land rising on both sides across it (:data:`PASS_FLANK_RISE_M`
        within :data:`PASS_FLANK_REACH_KM`), so the map marks a col the
        simulation found. A road's summit on a hillside or an open crest is
        not one. Whether another route could avoid the pass is measured for
        every road over each one (:meth:`_measure_crossings`).
        """
        cfg = self.cfg
        self.forts = []
        taken = []
        crossings = []
        for index, road in enumerate(getattr(self, "roads", [])):
            if len(road) < 6:
                continue
            ys = np.clip(road[:, 0], 0, self.land.shape[0] - 1)
            xs = np.mod(road[:, 1], self.land.shape[1])
            prof = self.elev[ys, xs]
            best = None
            # Ignore the ends: a road's highest point being its own start is a
            # hill town, not a pass.
            for k in range(2, len(prof) - 2):
                summit = float(prof[k])
                if summit < cfg.pass_min_elev_m or summit < float(prof[k - 2:k + 3].max()):
                    continue
                # The climb from the lower approach along this road.
                climb = summit - float(min(prof[:k].min(), prof[k + 1:].min()))
                if climb < cfg.pass_min_climb_m or (best is not None and climb <= best[1]):
                    continue
                flanks = self._pass_flanks(road, k)
                if min(flanks) < PASS_FLANK_RISE_M:
                    continue
                best = (k, climb, flanks)
            if best is None:
                continue
            k, climb, flanks = best
            y, x = int(ys[k]), int(xs[k])
            p = self.g.xyz[y, x]
            if _on_plane(self.g):
                if any(float(self.g.great_circle_km(p, q)) < cfg.pass_min_separation_km
                       for q in taken):
                    continue
            elif any(np.arccos(np.clip(float(np.dot(p, q)), -1, 1)) * self.g.radius_km
                     < cfg.pass_min_separation_km for q in taken):
                continue
            taken.append(p)
            realm = int(self.realm[y, x]) if getattr(self, "realm", None) is not None else -1
            self.forts.append({"row": y, "col": x, "elev_m": float(prof[k]),
                               "climb_m": climb, "realm": realm,
                               "flank_rise_m": [round(float(rise), 1) for rise in flanks]})
            crossings.append((index, k))
        if self.forts:
            self._measure_crossings(crossings)
        return self.forts

    def _measure_crossings(self, crossings):
        """Record on each held pass whether another route avoids it, for every
        recorded road that crosses its col.

        ``crossings`` pairs each pass in :attr:`forts` with the road it was
        found on and the road cell it tops out at. The col's cross-section is
        closed once, across that road's heading (:meth:`_closed_cross_section`),
        and every road that passes through it from one side to the other
        (:meth:`_roads_over`) is measured between its own approaches
        (:meth:`_measure_crossing`). A road over the col need not be the one
        the pass was found on: its own high point may lie elsewhere, or a pass
        nearer than ``pass_min_separation_km`` was taken on it first. Roads
        that share their approaches share one solve.

        The pass keeps the reading of the road closing it costs most
        (:func:`world.held_passes.strictest`), and ``roads`` lists each road's
        own: its index in :attr:`roads`, its ``ends`` where known, and its
        ``crossing``, ``bypass_extra_cost`` and ``bypass_extra_length``, the
        road the pass was found on first. The terrain cost and the passable
        ground are the generated roads' own (:meth:`_build_generated_routes`),
        checked once for every pass.
        """
        from .held_passes import strictest
        from .transport_routing import router_for
        ground = self._road_ground()
        router = router_for(self.g, ground)
        cost = router.prepare(self._cost_field())
        height, width = self.land.shape
        roads = [np.column_stack([np.clip(road[:, 0], 0, height - 1),
                                  np.mod(road[:, 1], width)]).astype(int)
                 for road in self.roads]
        ends = list(getattr(self, "road_ends", None) or [])
        for fort, (index, k) in zip(self.forts, crossings):
            closed, col, heading = self._closed_cross_section(roads[index], k)
            solved = {}
            rows = []
            for road, at in self._roads_over(roads, closed, col, heading, (index, k)):
                row = {"road": int(road)}
                if road < len(ends) and ends[road]:
                    row["ends"] = [str(end) for end in ends[road]]
                row.update(self._measure_crossing(roads[road], at, closed, cost, router, solved))
                rows.append(row)
            fort.update(strictest(rows))
            fort["roads"] = rows

    def _col_heading(self, road, k):
        """The col's unit vector and the road's ground-true heading across it."""
        xyz = self.g.xyz
        col = xyz[int(road[k, 0]), int(road[k, 1])]
        before, after = road[max(0, k - 2)], road[min(len(road) - 1, k + 2)]
        heading = xyz[after[0], after[1]] - xyz[before[0], before[1]]
        heading = heading - float(heading @ col) * col
        heading /= float(np.linalg.norm(heading)) or 1.0
        return col, heading

    def _closed_cross_section(self, road, k):
        """The col's cross-section as a mask: the cells across the road's heading
        at the col (as its flanks were sampled) out to the flank reach either
        side, :data:`PASS_BYPASS_CLOSED_CELLS` deep along the road. Returns the
        mask, the col's unit vector and the heading."""
        height, width = self.land.shape
        xyz = self.g.xyz
        cell_km = float(self.g.dlat_km)
        reach_km = max(PASS_FLANK_REACH_KM, 2.0 * cell_km)
        row = int(road[k, 0])
        col, heading = self._col_heading(road, k)
        # Only rows within the reach can hold any of it.
        span = int(np.ceil(reach_km / cell_km)) + 1
        top, bottom = max(0, row - span), min(height, row + span + 1)
        offset = xyz[top:bottom] - col
        closed = np.zeros((height, width), dtype=bool)
        closed[top:bottom] = ((xyz[top:bottom] @ col > 0.0)
                              & (np.abs(offset @ heading) * float(self.g.radius_km)
                                 <= PASS_BYPASS_CLOSED_CELLS * cell_km)
                              & (np.abs(offset @ np.cross(col, heading))
                                 * float(self.g.radius_km) <= reach_km))
        return closed, col, heading

    def _roads_over(self, roads, closed, col, heading, found):
        """The roads that cross a closed col, as ``(road, cell)`` pairs.

        ``found`` is the road and cell the pass was found at, and comes first.
        Another road crosses where it enters the closed cross-section through
        one face and leaves it through the other: the cells either side of its
        run inside lie beyond the closure's depth on opposite sides of the col,
        along the found road's heading. A road that touches the cross-section
        and turns back, ends in it or slips in past its end does not cross the
        col. A road crosses at its cell in the cross-section nearest the col.
        """
        xyz = self.g.xyz
        depth = PASS_BYPASS_CLOSED_CELLS * float(self.g.dlat_km) / float(self.g.radius_km)
        over = [found]
        for index, cells in enumerate(roads):
            if index == found[0]:
                continue
            inside = closed[cells[:, 0], cells[:, 1]]
            if not inside.any():
                continue
            points = xyz[cells[:, 0], cells[:, 1]]
            side = (points - col) @ heading
            run_cells = np.flatnonzero(inside)
            for run in np.split(run_cells, np.flatnonzero(np.diff(run_cells) > 1) + 1):
                before, after = int(run[0]) - 1, int(run[-1]) + 1
                if (before >= 0 and after < len(cells)
                        and min(abs(side[before]), abs(side[after])) > depth
                        and side[before] * side[after] < 0):
                    over.append((index, int(run[np.argmax(points[run] @ col)])))
                    break
        return over

    def _measure_crossing(self, cells, k, closed, cost, router, solved=None):
        """Can this road cross the high ground without the closed col?

        The cheapest route between the road's approaches on either side of
        its cell ``k`` (:data:`PASS_BYPASS_APPROACH_RADII` flank reaches out,
        or the road's ends if nearer) is solved on the roads' terrain cost and
        ground with the col's cross-section ``closed``, stopping at
        :data:`PASS_BYPASS_SEARCH_COST` times what the road pays between them.
        ``solved`` keeps the detours already found by their approaches, so
        roads that share them share one solve. Returns ``crossing`` (one of the
        held-pass classifications in world/held_passes.py, or None when an
        approach is not open ground outside the closed cross-section), and the
        detour's ``bypass_extra_cost`` and ``bypass_extra_length`` as
        fractions of the road's own between the approaches (None when no
        route was found).
        """
        from .transport_routing import path_cost, path_km
        xyz = self.g.xyz
        reach_km = max(PASS_FLANK_REACH_KM, 2.0 * float(self.g.dlat_km))
        if _on_plane(self.g):
            away_km = self.g.great_circle_km(xyz[cells[:, 0], cells[:, 1]],
                                             xyz[cells[k, 0], cells[k, 1]])
        else:
            away_km = np.arccos(np.clip(
                xyz[cells[:, 0], cells[:, 1]] @ xyz[cells[k, 0], cells[k, 1]],
                -1.0, 1.0)) * float(self.g.radius_km)

        def approach(steps):
            return next((i for i in steps
                         if away_km[i] >= PASS_BYPASS_APPROACH_RADII * reach_km), steps[-1])

        first = approach(range(k - 1, -1, -1))
        last = approach(range(k + 1, len(cells)))
        start, goal = tuple(cells[first]), tuple(cells[last])
        if not (router.mask[start] and router.mask[goal]) or closed[start] or closed[goal]:
            return {"crossing": None, "bypass_extra_cost": None, "bypass_extra_length": None}
        stretch = [tuple(cell) for cell in cells[first:last + 1]]
        own_cost = path_cost(stretch, cost, router)
        own_km = path_km(stretch, router)
        solved = {} if solved is None else solved
        key = (start, goal, round(own_cost, 6))
        if key not in solved:
            solved[key] = router.without(closed).solve(
                cost, start, goal, max_cost=PASS_BYPASS_SEARCH_COST * own_cost)
        detour = solved[key]
        if detour is None:
            return {"crossing": ONLY_CROSSING,
                    "bypass_extra_cost": None, "bypass_extra_length": None}
        extra_cost = path_cost(detour, cost, router) / own_cost - 1.0
        extra_km = path_km(detour, router) / max(own_km, 1e-9) - 1.0
        return {"crossing": (BYPASSED if extra_cost <= PASS_BYPASS_EASY_EXTRA
                             else DEARER_CROSSING),
                "bypass_extra_cost": round(float(extra_cost), 3),
                "bypass_extra_length": round(float(extra_km), 3)}

    def run(self):
        self.build_routes()
        self.build_author_railways()
        self.build_author_river_services()
        from .walls import lay_walls
        lay_walls(self)
        from .canals import lay_canals
        lay_canals(self)
        self.build_realms()
        self.build_sea_lanes()
        self.find_passes()
        return self
