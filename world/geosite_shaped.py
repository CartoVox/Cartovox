"""Coastal landforms read from the ground the coastal steps shaped.

The coastal geosites (world/geosite_coastal.py) began as readings of the
shore's shape alone. Four steps now shape a coast and each saves what it did
cell by cell, so the sites can say what is there instead of guessing:

* **fjords**: the outlet glaciers' troughs (world/glaciation.py) as
  ``fjord_density``, 1 where a trough was cut below the sea and the trough's
  depth over its notch depth on the shore cells it left as land. A fjord
  system is one connected stretch of carved or notched coast.
* **drowned valleys and estuaries**: the sea's rise since the lowstand
  (world/coastal_forms.py) as ``coastal_form_m``; which mouths became rias
  and which tidal funnels is in its report (``coastal_forms`` in
  ``world_summary.json``), each named after its river where the river has a
  name.
* **headlands and sea cliffs**: the waves' wear (world/coastal_erosion.py)
  as ``coastal_wear_m``, negative where the sea cut a platform, positive
  where it raised a cliff. A headland is a cape by the Coast Lab's own test
  (world/coast_metrics.py) that held while the sea cut the shore beside it
  or raised a cliff on it; sea cliffs are a run of shore it raised.
* **isthmuses**: a neck of land, as the wear's isthmus guard finds one, that
  alone joins two landmasses of the size the guard protects.
* **island arcs**: the islands beside an ocean-ocean subduction boundary
  (world/tectonics.py ``ARC``), grouped into one chain where the gaps
  between them are short.
* **lagoons, barriers, spits, cays and reefs**: the ground the sea built
  (world/coastal_deposits.py) as ``coastal_deposit_kind`` (the barrier,
  lagoon, inlet and spit cells it raised or deepened), and the densities it
  saved for what it built finer than the grid (``barrier_density``,
  ``spit_density``, ``cay_density``), with the reef field (``reef_kind``,
  ``reef_density``).

Each family keeps few sites, the most prominent first, spaced like the
other coastal sites, so a map names the coast's landmarks rather than every
cell of it. Like the rest of the geosites this reads saved fields and
changes nothing.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from world.geosite_candidates import _record, _unitv
from world.geosite_ground import _Ground, _component_cells, _components, _dilate

#: A shore cell left as land counts toward a fjord coast where the troughs cut
#: into it reached at least this share of the notch depth (the Coast Lab's
#: fjord-coast class reads the same line).
FJORD_COAST_SHARE = 0.5
#: A fjord coast without a trough cut below the sea is named only when it
#: runs at least this many shore cells.
FJORD_COAST_CELLS = 3
FJORD_LIMIT = 20
RIA_LIMIT = 10
ESTUARY_LIMIT = 8
#: Raised by more than this, a shore cell is a cliff (world/coastal_erosion.py
#: counts its cliffs the same way).
CLIFF_RAISE_M = 5.0
#: Sea cliffs are named where they run at least this many shore cells.
CLIFF_CELLS = 4
CLIFF_LIMIT = 6
HEADLAND_LIMIT = 8
ISTHMUS_LIMIT = 8
#: Islands of an arc: smaller than a large island (world/coast_metrics.py),
#: within this reach of the boundary, chained across gaps no wider than this,
#: and at least this many to a chain.
ARC_ISLAND_MAX_KM2 = 2.5e5
ARC_REACH_KM = 350.0
ARC_GAP_KM = 220.0
ARC_MIN_ISLANDS = 3
ARC_LIMIT = 8
#: A coast's sub-grid barriers or spit count where their density reaches
#: this (the deposits build cells at 0.6).
DENSITY_SHARE = 0.5
#: A barrier coast narrower than the grid is named where it runs this many cells.
BARRIER_CELLS = 3
#: A reef coast is named where it runs this many cells; a fringing reef only
#: where the reef covers at least FRINGE_SHARE of its cells, the stretches
#: where it thrives (fringing reef lines most warm coasts thinly).
REEF_CELLS = 3
FRINGE_SHARE = 0.7
LAGOON_LIMIT = 8
BARRIER_LIMIT = 10
SPIT_LIMIT = 6
CAY_LIMIT = 10
REEF_LIMIT = 6


def _cells_km(g: _Ground, cells: np.ndarray) -> int:
    return int(round(cells.shape[0] * g.cell_km))


def _within(g: _Ground, cells: np.ndarray, mask: np.ndarray) -> bool:
    return bool(mask[cells[:, 0], cells[:, 1]].any())


def _around(g: _Ground, cells: np.ndarray, radius: int = 1):
    """``cells`` and every cell within ``radius`` of them (rows, cols)."""
    span = np.arange(-radius, radius + 1)
    rows = (cells[:, 0][:, None, None] + span[None, :, None]).repeat(span.size, axis=2)
    cols = (cells[:, 1][:, None, None] + span[None, None, :]).repeat(span.size, axis=1)
    rows, cols = rows.reshape(-1), cols.reshape(-1) % g.cols
    inside = (rows >= 0) & (rows < g.rows)
    flat = np.unique(rows[inside] * g.cols + cols[inside])
    return flat // g.cols, flat % g.cols


# ---------------------------------------------------------------------------
# Fjords
# ---------------------------------------------------------------------------

def reads_fjords(g: _Ground, authored: bool) -> bool:
    """Whether the fjords come from the saved troughs: the world saved them
    and its coast is the simulation's, not an author's map (whose fjords
    the ice never cut, so only the shape of the shore can show them)."""
    return "fjord_density" in g.has and not authored


def fjord_systems(g: _Ground, ctx) -> List[Dict[str, Any]]:
    """One site per connected stretch of coast the outlet glaciers cut.

    Carved cells are sea the troughs drowned whole; notched cells are shore
    left as land with troughs at least :data:`FJORD_COAST_SHARE` of the
    notch depth cut into it, fjords narrower than the grid. The site stands
    at the head of the longest carved inlet, else at the deepest notch.
    """
    from .glaciation import FJORD_NOTCH_M
    density = g.fjord_density
    carved = ctx.ocean & (density >= 1.0)
    notched = ctx.coast & g.land & (density >= FJORD_COAST_SHARE) & ~carved
    system = carved | notched
    ctx.taken |= system
    if not system.any():
        return []
    carved_labels, _ = _components(carved)
    labels, n = _components(_dilate(system, 1) & (ctx.ocean | g.land))
    found = []
    for group in _component_cells(labels, n):
        members = group[system[group[:, 0], group[:, 1]]]
        cut = members[carved[members[:, 0], members[:, 1]]]
        notch = members[notched[members[:, 0], members[:, 1]]]
        if not cut.shape[0] and notch.shape[0] < FJORD_COAST_CELLS:
            continue
        if any((int(r), int(c)) in ctx.named for r, c in cut):
            continue
        inlets = len(np.unique(carved_labels[cut[:, 0], cut[:, 1]])) if cut.shape[0] else 0
        if cut.shape[0]:
            reach = ctx.reach[cut[:, 0], cut[:, 1]]
            r, c = cut[int(np.argmax(np.where(reach < 99, reach, -1)))]
            depth = float(-g.elevation[cut[:, 0], cut[:, 1]].min())
        else:
            r, c = notch[int(np.argmax(density[notch[:, 0], notch[:, 1]]))]
            depth = float(density[notch[:, 0], notch[:, 1]].max() * FJORD_NOTCH_M)
        wall = float(ctx.wall1[members[:, 0], members[:, 1]].max())
        found.append((cut.shape[0], notch.shape[0], int(r), int(c), inlets,
                      _cells_km(g, members), depth, wall))
    found.sort(key=lambda t: (-t[0], -t[1], t[2], t[3]))
    out = []
    for cut, notch, r, c, inlets, length, depth, wall in found[:FJORD_LIMIT * 3]:
        if inlets:
            many = "inlets" if inlets > 1 else "inlet"
            reason = (f"{inlets} {many} the outlet glaciers cut below the sea, along about "
                      f"{length:,} km of fjorded coast between walls of {int(wall):,} m")
        else:
            reason = (f"About {length:,} km of coast where outlet glaciers cut troughs about "
                      f"{int(round(depth, -1)):,} m below the sea, each narrower than the map's cells")
        out.append(_record(g, "fjord", r, c, length_km=length, depth_m=int(round(depth)),
                           wall_m=int(round(wall)), fjords=int(inlets), reason=reason,
                           generic="fjord" if inlets == 1 and notch < FJORD_COAST_CELLS
                           else "fjord_system"))
    return out


# ---------------------------------------------------------------------------
# Drowned valleys and estuaries
# ---------------------------------------------------------------------------

def _window_labels(labels: np.ndarray, flat: int) -> List[int]:
    rows, cols = labels.shape
    r, c = divmod(int(flat), cols)
    out = []
    for dr in (-1, 0, 1):
        if 0 <= r + dr < rows:
            for dc in (-1, 0, 1):
                value = int(labels[r + dr, (c + dc) % cols])
                if value >= 0:
                    out.append(value)
    return out


def _river_beside(g: _Ground, cells: np.ndarray, river_cells: Mapping[int, str]) -> Optional[str]:
    """The largest named river with a channel cell within two cells of ``cells``."""
    if not river_cells:
        return None
    rows, cols = _around(g, cells, 2)
    ids = {river_cells.get(int(flat)) for flat in rows * g.cols + cols}
    ids.discard(None)
    if not ids:
        return None
    return min(ids, key=lambda rid: (int(rid[1:]) if rid[1:].isdigit() else 1 << 30, rid))


def _river_up_trunk(g: _Ground, trunk: Sequence[int], river_cells: Mapping[int, str]) -> Optional[str]:
    """The named river along the main channel the coastal-forms step cut the
    valley or funnel with (its report's ``trunk``, from the mouth upstream):
    the first of its cells, or a cell beside one, that a named river runs in
    once the final water is routed."""
    if not river_cells:
        return None
    for cell in trunk or ():
        if not isinstance(cell, int) or not 0 <= cell < g.rows * g.cols:
            continue
        r, c = divmod(cell, g.cols)
        found = river_cells.get(cell)
        if found is None:
            rows, cols = _around(g, np.array([[r, c]]), 1)
            ids = {river_cells.get(int(flat)) for flat in rows * g.cols + cols} - {None}
            found = min(ids, key=lambda rid: (int(rid[1:]) if rid[1:].isdigit() else 1 << 30, rid)) \
                if ids else None
        if found:
            return found
    return None


def drowned_mouths(g: _Ground, ctx, forms: Optional[Mapping[str, Any]],
                   river_cells: Mapping[int, str]) -> List[Dict[str, Any]]:
    """A drowned valley (ria) or a tidal estuary per connected stretch of
    sea the rise drowned, named for the river whose mouth it is.

    The coastal-forms report says which mouths it opened as funnels and
    which it drowned as valleys; a funnel's mouth is an estuary even where
    the river's valley drowned with it, since the tide keeps it open. A
    stretch the report does not list (it keeps the largest two dozen of
    each) is an estuary where the saved tide is a macrotidal one.

    Its river is the one the report says cut it (the named river found along
    the main channel it keeps), else a named river beside the drowned water;
    a stretch with neither takes an invented name.
    """
    from .coastal_forms import ESTUARY_MIN_TIDE_M
    drowned = ctx.ocean & (g.form < 0.0)
    if not drowned.any():
        return []
    labels, n = _components(drowned)
    rows: Dict[int, Dict[str, Mapping[str, Any]]] = {}
    for key, kind in (("estuary_mouths", "estuary"), ("ria_mouths", "ria")):
        for row in (forms or {}).get(key) or []:
            if not isinstance(row, Mapping):
                continue
            for cell in (row.get("last_land"), row.get("mouth")):
                if isinstance(cell, int) and 0 <= cell < labels.size:
                    for label in _window_labels(labels, cell):
                        rows.setdefault(label, {}).setdefault(kind, row)
    tide_near = np.maximum(g.tide, 0.0)
    # The report lists every funnel it opened only when it opened few: past
    # that, a mouth it lists as a drowned valley may have had a funnel too.
    listed = len((forms or {}).get("estuary_mouths") or [])
    all_listed = int((forms or {}).get("estuaries") or 0) <= listed
    found = {"ria": [], "estuary": []}
    for label, cells in enumerate(_component_cells(labels, n)):
        if any((int(r), int(c)) in ctx.named for r, c in cells):
            continue
        tagged = rows.get(label, {})
        tide = float(tide_near[_around(g, cells)].max())
        if "estuary" in tagged:
            kind, row = "estuary", tagged["estuary"]
            tide = float(row.get("tidal_range_m") or tide)
        elif "ria" in tagged and (all_listed or tide < ESTUARY_MIN_TIDE_M):
            kind, row = "ria", tagged["ria"]
        else:
            kind = "estuary" if tide >= ESTUARY_MIN_TIDE_M else "ria"
            row = tagged.get("ria") or {}
        reach = ctx.reach[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmax(np.where(reach < 99, reach, -1)))]
        area = float(g.area[cells[:, 0], cells[:, 1]].sum())
        depth = float(-g.elevation[cells[:, 0], cells[:, 1]].min())
        drainage = float(row.get("drainage_km2") or 0.0)
        extra = {"depth_m": int(round(depth)), "area_km2": int(round(area, -2)),
                 "tidal_range_m": round(tide, 1)}
        # The river that cut it, found along its own channel; else the named
        # river beside the drowned water.
        river = None
        for tag in (row, tagged.get("estuary"), tagged.get("ria")):
            river = river or _river_up_trunk(g, (tag or {}).get("trunk") or (), river_cells)
        river = river or _river_beside(g, cells, river_cells)
        if river:
            extra["river_id"] = river
        if kind == "estuary":
            length = float(row.get("length_km") or (cells.shape[0] * g.cell_km))
            extra["length_km"] = int(round(length))
            if row.get("mouth_width_km"):
                extra["mouth_width_km"] = int(round(float(row["mouth_width_km"])))
            reason = (f"A river mouth a {tide:.1f} m tide keeps open, scoured into a funnel "
                      f"about {int(round(length)):,} km long that narrows inland")
        else:
            extra["length_km"] = _cells_km(g, cells)
            if drainage:
                extra["drainage_km2"] = int(round(drainage, -2))
            reason = ("A river valley cut toward the lower sea of the last ice age and "
                      f"flooded as the sea rose, now water {int(round(depth)):,} m deep")
        found[kind].append((drainage, area, int(r), int(c), extra, reason))
    out = []
    for kind, limit in (("ria", RIA_LIMIT), ("estuary", ESTUARY_LIMIT)):
        # The mouths of the world's named rivers first: a firth is known by
        # its river, and the world names its largest rivers and every river
        # whose valley the sea drowned (worldbook.measure_only).
        found[kind].sort(key=lambda t: ("river_id" not in t[4], -t[0], -t[1], t[2], t[3]))
        for _drainage, _area, r, c, extra, reason in found[kind][:limit * 3]:
            out.append(_record(g, kind, r, c, reason=reason, **extra))
    return out


# ---------------------------------------------------------------------------
# Headlands and sea cliffs
# ---------------------------------------------------------------------------

def _stacks(g: _Ground, platform: np.ndarray) -> np.ndarray:
    """Islets of one or two cells standing on the platform the waves cut:
    the hard rock the sea cut off a cape and left."""
    labels, n = _components(g.land)
    if not n:
        return np.zeros(g.shape, dtype=bool)
    sizes = np.bincount(labels[labels >= 0], minlength=n)
    small = (labels >= 0) & (sizes[np.maximum(labels, 0)] <= 2)
    return small & _dilate(platform, 1)


def worn_coast(g: _Ground, ctx) -> List[Dict[str, Any]]:
    """Headlands where the waves' wear left hard capes, and the longest runs
    of sea cliff it raised."""
    if not (g.wear != 0.0).any():
        return []
    from .coast_metrics import CAPE_SHARE, shore_cells
    from .coastal_erosion import HEADLAND_KM
    shore = shore_cells(g.land)
    share = g.grid.smooth_km(g.land.astype(np.float64), HEADLAND_KM)
    platform = (g.wear < 0.0) & g.sea
    cliff = (g.wear > CLIFF_RAISE_M) & g.land
    stacks = _stacks(g, platform)
    out: List[Dict[str, Any]] = []

    # Headlands: capes, by the Coast Lab's test, the sea worked and could not cut.
    cape = shore & (share <= CAPE_SHARE)
    hard = cape & (cliff | _dilate(platform, 1)) & ~ctx.taken
    labels, n = _components(hard)
    capes = []
    for cells in _component_cells(labels, n):
        jut = share[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmin(jut))]
        count = int(stacks[_around(g, cells, 2)].sum())
        raise_m = float(max(g.wear[cells[:, 0], cells[:, 1]].max(), 0.0))
        capes.append((float(CAPE_SHARE - jut.min()) + 0.001 * raise_m, int(r), int(c),
                      raise_m, count))
    capes.sort(key=lambda t: (-t[0], t[1], t[2]))
    for _score, r, c, raise_m, count in capes[:HEADLAND_LIMIT * 3]:
        extra = {"stacks": count} if count else {}
        if raise_m > 0.0:
            extra["cliff_m"] = int(round(raise_m))
        what = (f"cliffs the swell raised {int(round(raise_m))} m" if raise_m > 0.0
                else "the shore beside it cut back")
        out.append(_record(g, "headland", r, c, reason=(
            f"Hard rock standing out into the open sea, with {what}"
            + (f" and {count} sea {'stack' if count == 1 else 'stacks'} off it" if count else "")),
            **extra))

    # Sea cliffs: the longest runs of shore the swell raised, between the
    # capes (a cliffed cape is its headland).
    run = shore & cliff & ~cape
    labels, n = _components(_dilate(run, 1) & g.land)
    runs = []
    for group in _component_cells(labels, n):
        cells = group[run[group[:, 0], group[:, 1]]]
        if cells.shape[0] < CLIFF_CELLS:
            continue
        raised = g.wear[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmax(raised))]
        runs.append((cells.shape[0] * float(raised.mean()), int(r), int(c), _cells_km(g, cells),
                     float(raised.max()), float(g.elevation[cells[:, 0], cells[:, 1]].max()),
                     int(stacks[_around(g, cells, 2)].sum())))
    runs.sort(key=lambda t: (-t[0], t[1], t[2]))
    for _score, r, c, length, raise_m, top, count in runs[:CLIFF_LIMIT * 3]:
        extra = {"stacks": count} if count else {}
        out.append(_record(g, "sea_cliffs", r, c, length_km=length,
                           cliff_m=int(round(raise_m)), top_m=int(round(top)),
                           reason=(f"About {length:,} km of hard coast the open swell "
                                   f"undercut, raised up to {int(round(raise_m))} m"),
                           **extra))
    return out


# ---------------------------------------------------------------------------
# Isthmuses
# ---------------------------------------------------------------------------

def _narrowest_cells(land: np.ndarray, cells: np.ndarray) -> float:
    """The fewest cells of land across the neck at its narrowest, along a
    row, a column or a diagonal (a diagonal cell counts its diagonal)."""
    from .coastal_erosion import NECK_CELLS, _shifted
    best = math.inf
    for (dr, dc), step in (((0, 1), 1.0), ((1, 0), 1.0), ((1, 1), math.sqrt(2.0)),
                           ((1, -1), math.sqrt(2.0))):
        across = np.ones(land.shape, dtype=np.float64)
        for sign in (1, -1):
            going = land.copy()
            for i in range(1, NECK_CELLS + 2):
                going &= _shifted(land, sign * i * dr, sign * i * dc)
                across += going
        best = min(best, float(across[cells[:, 0], cells[:, 1]].min()) * step)
    return best


def isthmuses(g: _Ground, ctx) -> List[Dict[str, Any]]:
    """Necks that alone join two landmasses the wear's isthmus guard
    protects (each at least ``ISTHMUS_SIDE_KM2``).

    The necks are the guard's own (``_necks``): land with sea within two
    cells on both sides. Taking them all away leaves pieces of land; a neck
    is an isthmus where, with every other neck kept, its two sides are not
    joined any other way.
    """
    from .coastal_erosion import ISTHMUS_SIDE_KM2, _components as pieces_of, _contacts, _necks
    land = g.land
    neck = _necks(land)
    if not neck.any():
        return []
    rest = land & ~neck
    pieces = pieces_of(rest)
    regions = pieces_of(neck)
    if pieces.max() < 1:
        return []
    sizes = np.bincount(pieces[rest], weights=g.area[rest])
    pairs = _contacts(regions, pieces)
    touches: Dict[int, List[int]] = {}
    for region, piece in pairs:
        touches.setdefault(int(region), []).append(int(piece))
    big = sizes >= ISTHMUS_SIDE_KM2
    n_pieces = sizes.size

    def side_areas(skip: int, ends: Sequence[int]) -> List[float]:
        parent = list(range(n_pieces))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for region, joined in touches.items():
            if region == skip:
                continue
            first = find(joined[0])
            for other in joined[1:]:
                root = find(other)
                if root != first:
                    parent[root] = first
        totals: Dict[int, float] = {}
        for piece in range(n_pieces):
            root = find(piece)
            totals[root] = totals.get(root, 0.0) + float(sizes[piece])
        return sorted({find(end): totals[find(end)] for end in ends}.values(), reverse=True)

    found = []
    region_cells = _component_cells(np.where(regions >= 0, regions, -1).astype(np.int32),
                                    int(regions.max()) + 1)
    for region, joined in touches.items():
        ends = sorted({piece for piece in joined if big[piece]})
        if len(ends) < 2:
            continue
        sides = side_areas(region, ends)
        if len(sides) < 2 or sides[1] < ISTHMUS_SIDE_KM2:
            continue
        cells = region_cells[region]
        if _within(g, cells, ctx.taken):
            continue
        mid = cells[len(cells) // 2]
        found.append((sides[1], sides[0], int(mid[0]), int(mid[1]), cells))
    found.sort(key=lambda t: (-t[0], t[2], t[3]))
    out = []
    for small, large, r, c, cells in found[:ISTHMUS_LIMIT * 3]:
        width = int(round(_narrowest_cells(land, cells) * g.cell_km))
        span = max(np.ptp(cells[:, 0]), min(np.ptp(cells[:, 1]), g.cols - np.ptp(cells[:, 1]))) + 1
        out.append(_record(g, "isthmus", r, c, width_km=width,
                           length_km=int(round(span * g.cell_km)),
                           sides_km2=[int(round(large, -3)), int(round(small, -3))],
                           reason=(f"A neck of land about {width:,} km wide, the only land joining "
                                   f"{int(round(large, -3)):,} km² to {int(round(small, -3)):,} km²")))
    return out


# ---------------------------------------------------------------------------
# Island arcs
# ---------------------------------------------------------------------------

def island_arcs(g: _Ground, volcanoes: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Chains of islands beside an ocean-ocean subduction boundary, each one
    landmark: the islands within :data:`ARC_REACH_KM` of an ``ARC`` boundary,
    joined across gaps of up to :data:`ARC_GAP_KM`."""
    from .tectonics import ARC
    arc = g.btype == ARC
    if not arc.any() or not g.land.any():
        return []
    near_arc = g._distance(arc) <= ARC_REACH_KM
    labels, n = _components(g.land)
    sizes = np.bincount(labels[labels >= 0], weights=g.area[labels >= 0], minlength=n)
    reached = np.zeros(n, dtype=bool)
    reached[np.unique(labels[near_arc & g.land])] = True
    keep = reached & (sizes < ARC_ISLAND_MAX_KM2)
    islands = (labels >= 0) & keep[np.maximum(labels, 0)]
    if not islands.any():
        return []
    steps = max(1, int(round(0.5 * ARC_GAP_KM / g.cell_km)))
    chains, m = _components(_dilate(islands, steps))
    xyz = g.grid.xyz.reshape(g.rows, g.cols, 3)
    live = {}
    for row in volcanoes:
        if row.get("setting") == "island_arc":
            key = (int(row["row"]), int(row["col"]))
            live[key] = row.get("status")
    found = []
    for group in _component_cells(chains, m):
        cells = group[islands[group[:, 0], group[:, 1]]]
        members = np.unique(labels[cells[:, 0], cells[:, 1]])
        if members.size < ARC_MIN_ISLANDS:
            continue
        centres = []
        for member in members:
            part = cells[labels[cells[:, 0], cells[:, 1]] == member]
            v = xyz[part[:, 0], part[:, 1]].mean(axis=0)
            centres.append(v / max(float(np.linalg.norm(v)), 1e-12))
        centres = np.asarray(centres)
        span = float(np.arccos(np.clip(centres @ centres.T, -1.0, 1.0)).max()) * g.radius_km
        middle = centres.mean(axis=0)
        index = int(np.argmax(xyz[cells[:, 0], cells[:, 1]] @ middle))
        r, c = cells[index]
        high = float(g.elevation[cells[:, 0], cells[:, 1]].max())
        on = {(int(a), int(b)) for a, b in cells}
        volcanoes_on = [state for key, state in live.items() if key in on]
        found.append((int(members.size), span, int(r), int(c), high,
                      sum(1 for state in volcanoes_on if state == "active"), len(volcanoes_on)))
    found.sort(key=lambda t: (-t[0], -t[1], t[2], t[3]))
    out = []
    for count, span, r, c, high, active, total in found[:ARC_LIMIT * 3]:
        extra = {"volcanoes": total, "active_volcanoes": active} if total else {}
        out.append(_record(g, "island_arc", r, c, islands=count, length_km=int(round(span)),
                           highest_m=int(round(high)),
                           reason=(f"{count} islands strung along about {int(round(span)):,} km "
                                   "above a plate sinking under the ocean floor"),
                           **extra))
    return out


# ---------------------------------------------------------------------------
# What the sea built: lagoons, barriers, spits, cays and reefs
# ---------------------------------------------------------------------------

def reads_deposits(g: _Ground, authored: bool) -> bool:
    """Whether lagoons, barriers, spits, cays and reefs come from the ground
    the sea built: the world saved it (the step ran; it does not on an
    author's map or with ``coastal_deposition`` at 0)."""
    return "barrier_density" in g.has and not authored


def _runs(g: _Ground, mask: np.ndarray, *, join: int = 1):
    """Groups of ``mask`` cells, joined across ``join`` cells of gap."""
    labels, n = _components(_dilate(mask, join) if join else mask)
    for group in _component_cells(labels, n):
        cells = group[mask[group[:, 0], group[:, 1]]]
        if cells.shape[0]:
            yield cells


def deposit_coasts(g: _Ground, ctx, atolls: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Lagoons, barrier coasts, cays, spits and reef coasts from the ground
    the sea built and the densities it saved for what it built finer than
    the grid (world/coastal_deposits.py).

    A built barrier system (cells of barrier, lagoon and inlet, on grids of
    30 km or finer) is one lagoon, with its barrier's length and inlets; a
    coast whose barriers stayed narrower than a cell is a barrier coast; a
    spit is a built spit or a coast corner the drift runs off; cays are the
    shallow reef banks they stand on, clear of the atolls; a barrier reef or
    a fringing reef coast is one connected reef field of that kind.
    """
    out: List[Dict[str, Any]] = []
    kind = g.deposit_kind
    lagoon, inlet, spit_built = kind == 2, kind == 3, kind == 4
    barrier_built = kind == 1

    # Lagoons: each built system, at its lagoon.
    system = lagoon | inlet | barrier_built
    lagoons = []
    for cells in _runs(g, system, join=0):
        water = cells[lagoon[cells[:, 0], cells[:, 1]]]
        if not water.shape[0] or _within(g, cells, ctx.taken):
            continue
        r, c = water[len(water) // 2]
        bar = cells[barrier_built[cells[:, 0], cells[:, 1]]]
        lagoons.append((float(g.area[water[:, 0], water[:, 1]].sum()), int(r), int(c),
                        _cells_km(g, bar), int(inlet[cells[:, 0], cells[:, 1]].sum())))
        ctx.taken[cells[:, 0], cells[:, 1]] = True
    lagoons.sort(key=lambda t: (-t[0], t[1], t[2]))
    for area, r, c, bar_km, inlets in lagoons[:LAGOON_LIMIT * 3]:
        out.append(_record(g, "lagoon", r, c, area_km2=int(round(area, -2)), barrier_km=bar_km,
                           inlets=inlets, reason=(
                               f"Shallow water behind about {bar_km:,} km of barrier islands the "
                               "drift built, open to the sea "
                               + (f"through {inlets} tidal {'inlet' if inlets == 1 else 'inlets'}"
                                  if inlets else "at the ends of its barrier"))))

    # Barrier coasts: runs of coast whose barriers are narrower than a cell.
    sub = (g.barrier_density >= DENSITY_SHARE) & ~ctx.taken
    barriers = []
    for cells in _runs(g, sub):
        if cells.shape[0] < BARRIER_CELLS:
            continue
        r, c = cells[len(cells) // 2]
        barriers.append((float(g.barrier_density[cells[:, 0], cells[:, 1]].sum()), int(r), int(c),
                         _cells_km(g, cells)))
    barriers.sort(key=lambda t: (-t[0], t[1], t[2]))
    for _score, r, c, length in barriers[:BARRIER_LIMIT * 3]:
        out.append(_record(g, "barrier", r, c, length_km=length, reason=(
            f"About {length:,} km of coast where the drift builds barrier islands and lagoons "
            "narrower than the map's cells")))

    # Spits: built ones, then the corners the drift runs off.
    spits = []
    for cells in _runs(g, spit_built, join=0):
        r, c = cells[-1]
        spits.append((2.0 + cells.shape[0], int(r), int(c), _cells_km(g, cells), True))
    for cells in _runs(g, (g.spit_density >= DENSITY_SHARE) & ~spit_built & ~ctx.taken):
        r, c = cells[int(np.argmax(g.spit_density[cells[:, 0], cells[:, 1]]))]
        spits.append((float(g.spit_density[cells[:, 0], cells[:, 1]].max()), int(r), int(c),
                      0, False))
    spits.sort(key=lambda t: (-t[0], t[1], t[2]))
    for _score, r, c, length, built in spits[:SPIT_LIMIT * 3]:
        extra = {"length_km": length} if built else {}
        out.append(_record(g, "spit", r, c, reason=(
            f"A spit of sand about {length:,} km long the drift built past a bend in the coast"
            if built else "A corner of the coast the drift runs off, building a spit narrower "
            "than the map's cells"), **extra))

    # Cays: the shallow banks of reef sand, clear of the atolls.
    bank = g.cay_density > 0.0
    for row in atolls:
        r, c = int(row["row"]), int(row["col"])
        for dr in range(-3, 4):
            if 0 <= r + dr < g.rows:
                bank[r + dr, [(c + dc) % g.cols for dc in range(-3, 4)]] = False
    cays = []
    for cells in _runs(g, bank):
        cover = g.area[cells[:, 0], cells[:, 1]] * g.cay_density[cells[:, 0], cells[:, 1]]
        r, c = cells[int(np.argmax(cover))]
        cays.append((float(cover.sum()), int(r), int(c)))
    cays.sort(key=lambda t: (-t[0], t[1], t[2]))
    for cover, r, c in cays[:CAY_LIMIT * 3]:
        out.append(_record(g, "cay", r, c, bank_km2=int(round(cover, -1)), reason=(
            "Sand cays on a reef bank under 10 m of warm, clear water, each smaller than the "
            "map's cells")))

    # Reef coasts: barrier reefs along a shelf's edge, fringing reefs along a coast.
    for kind_id, name, cover_share in ((2, "barrier_reef", 0.0), (1, "fringing_reef", FRINGE_SHARE)):
        field = (g.reef_kind == kind_id) & (g.reef_density >= cover_share)
        reefs = []
        for cells in _runs(g, field, join=0):
            if cells.shape[0] < REEF_CELLS:
                continue
            cover = g.area[cells[:, 0], cells[:, 1]] * g.reef_density[cells[:, 0], cells[:, 1]]
            r, c = cells[len(cells) // 2]
            reefs.append((float(cover.sum()), int(r), int(c), _cells_km(g, cells)))
        reefs.sort(key=lambda t: (-t[0], t[1], t[2]))
        for cover, r, c, length in reefs[:REEF_LIMIT * 3]:
            what = ("along a shelf's edge, calm water behind it" if name == "barrier_reef"
                    else "along the shore of warm, clear water")
            out.append(_record(g, name, r, c, length_km=length, reef_km2=int(round(cover, -1)),
                               reason=f"About {length:,} km of living reef {what}"))
    return out


# ---------------------------------------------------------------------------
# Keeping them apart
# ---------------------------------------------------------------------------

#: The most of each kind a world names, after spacing.
LIMITS = {"fjord": FJORD_LIMIT, "ria": RIA_LIMIT, "estuary": ESTUARY_LIMIT,
          "headland": HEADLAND_LIMIT, "sea_cliffs": CLIFF_LIMIT, "isthmus": ISTHMUS_LIMIT,
          "island_arc": ARC_LIMIT, "lagoon": LAGOON_LIMIT, "barrier": BARRIER_LIMIT,
          "spit": SPIT_LIMIT, "cay": CAY_LIMIT, "barrier_reef": REEF_LIMIT,
          "fringing_reef": REEF_LIMIT}


def clear_of(g: _Ground, rows: List[Dict[str, Any]], earlier: Sequence[Mapping[str, Any]]
             ) -> List[Dict[str, Any]]:
    """``rows`` without any site within a cell and a half of an earlier
    coastal site, so two names never stand on one place, and at most
    :data:`LIMITS` of each kind."""
    limit = math.cos(1.5 * g.cell_km / g.radius_km)
    held = [_unitv(row["lat"], row["lon"]) for row in earlier]
    counts: Dict[str, int] = {}
    out = []
    for row in rows:
        if counts.get(row["kind"], 0) >= LIMITS.get(row["kind"], 1 << 30):
            continue
        v = _unitv(row["lat"], row["lon"])
        if held and float(np.max(np.asarray(held) @ v)) > limit:
            continue
        held.append(v)
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
        out.append(row)
    return out
