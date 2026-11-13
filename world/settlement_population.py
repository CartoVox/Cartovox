"""How many people live in each of the World map's settlements.

Until now the World map's places had a tier and nothing else: every town was
the same 800 people to Settlement Studio, every regional centre 3,000 and
every capital 12,000, whatever ground it stood on. A rank-size plot of such a
world is three flat steps, where real urban systems fall away smoothly (the
rank-size rule: the n-th city about 1/n the size of the first).

Each place is sized from the ground that feeds it, the way central place
theory reads a landscape:

* its *hinterland* is the farmland nearer to it than to any other place,
  out to :data:`HINTERLAND_KM`; the people that ground supports follow the
  same density the history engine's ground uses (``PEAK_DENSITY`` on the
  best ground, nothing below ``SUITABILITY_FLOOR``);
* :data:`URBAN_SHARE` of them live in the place itself, more where the
  place is central to a well-peopled country and less where it is remote:
  the share follows its *market potential* (Harris 1954), the people of
  every hinterland it can reach, weighed down with distance
  (:data:`POTENTIAL_DECAY_KM`), against the world's median place, to the
  power :data:`POTENTIAL_GAIN`. Hinterlands alone are much alike, since the
  places are spaced on the best ground, and gave a rank-size slope of -0.48
  on a Quick world; with the potential it is -0.81;
* every town also serves as a market to the countryside, and looks in turn
  to the nearest larger place: a regional centre takes :data:`MARKET_SHARE`
  of the towns that look to it, a capital the same of its regional centres
  and of the towns that look to it directly, so the larger places grow out
  of the system rather than being stamped on it;
* trade lifts a port and a town on a great river (:data:`PORT_TRADE`,
  :data:`RIVER_TRADE`), and a capital's court and offices
  (:data:`SEAT_GAIN`).

A reference figure for a pre-industrial world, not a census; the bounds by
tier (:data:`BOUNDS`) keep a frozen trading post from rounding to nobody and
a capital on the richest plain on the planet below a million.
"""

from __future__ import annotations

import numpy as np

#: How far a place's farmland reaches. Beyond it the ground is farmed from
#: villages the World map does not show, or not at all.
HINTERLAND_KM = 260.0
#: The share of its hinterland's people a place holds itself; pre-industrial
#: market towns held a few percent of the countryside they served.
URBAN_SHARE = 0.008
#: How fast a hinterland's pull on a place falls with distance, and how
#: strongly a place's market potential sets its share.
POTENTIAL_DECAY_KM = 600.0
POTENTIAL_GAIN = 1.5
#: The share of a smaller place's people its market and court draw to the
#: larger place it looks to.
MARKET_SHARE = 0.18
#: Trade: a port in full harbour, and a town on a river of this discharge.
PORT_TRADE = 0.7
RIVER_TRADE = 0.35
RIVER_TRADE_M3YR = (3.0e9, 6.0e10)
#: How much larger a place is than the largest place that looks to it.
OUTGROWS = 1.15
#: A capital's court, offices and garrison.
SEAT_GAIN = 1.6
#: The least and most people by tier.
BOUNDS = {"capital": (8000, 1_000_000), "regional": (2500, 250_000), "town": (250, 60_000)}

#: People per km^2 on the best ground, and the score below which ground
#: holds no farm (world/history_ground.py reads the same figures).
from .history_ground import PEAK_DENSITY, SUITABILITY_FLOOR  # noqa: E402


def _rounded(value: float) -> int:
    """A figure a reader takes as an estimate: two significant digits."""
    value = max(1.0, float(value))
    digits = int(np.floor(np.log10(value))) - 1
    step = 10 ** max(0, digits)
    return int(round(value / step) * step)


def _nearest(xyz_sites, xyz):
    """Index of the nearest site to each vector, by the largest dot product."""
    return np.argmax(xyz @ xyz_sites.T, axis=1)


def assign(grid, suitability, land, lake, tiers):
    """Write ``population`` (and ``hinterland_people``) on every record.

    ``tiers`` is ``(capitals, regional centres, towns)``, the record lists
    as Civilization keeps them. Returns the rank-size reading of the result.
    """
    from .history_ground import _cell_area_km2
    capitals, regional, towns = (list(rows) for rows in tiers)
    everyone = capitals + regional + towns
    if not everyone:
        return rank_size([])
    h, w = grid.h, grid.w
    flat_xyz = grid.xyz.reshape(-1, 3)
    cells = np.array([int(rec["row"]) * w + int(rec["col"]) for rec in everyone])
    sites = flat_xyz[cells]

    # Each farmed cell's people, and the place it is nearest to.
    ground = np.asarray(land, bool) & ~np.asarray(lake, bool)
    area = _cell_area_km2(h, w, grid.radius_km)
    density = PEAK_DENSITY * np.clip(np.asarray(suitability, float) - SUITABILITY_FLOOR, 0.0, None) ** 1.6
    people = np.where(ground, area * density, 0.0).reshape(-1)
    farmed = np.flatnonzero(people > 0)
    hinterland = np.zeros(len(everyone))
    if farmed.size:
        best = np.empty(farmed.size, dtype=np.int64)
        reach = np.empty(farmed.size)
        # In slices, so a fine grid never holds a cells-by-places matrix.
        step = max(1, 4_000_000 // max(1, len(everyone)))
        for start in range(0, farmed.size, step):
            chunk = flat_xyz[farmed[start:start + step]]
            dots = chunk @ sites.T
            pick = np.argmax(dots, axis=1)
            best[start:start + step] = pick
            reach[start:start + step] = np.arccos(np.clip(
                dots[np.arange(len(pick)), pick], -1.0, 1.0)) * grid.radius_km
        inside = reach <= HINTERLAND_KM
        hinterland = np.bincount(best[inside], weights=people[farmed[inside]],
                                 minlength=len(everyone))

    tier_of = ["capital"] * len(capitals) + ["regional"] * len(regional) + ["town"] * len(towns)
    apart = np.arccos(np.clip(sites @ sites.T, -1.0, 1.0)) * grid.radius_km
    potential = (hinterland[None, :] * np.exp(-apart / POTENTIAL_DECAY_KM)).sum(axis=1)
    middle = float(np.median(potential))
    central = (potential / middle) ** POTENTIAL_GAIN if middle > 0 else np.ones(len(everyone))
    own = URBAN_SHARE * hinterland * central
    for k, rec in enumerate(everyone):
        trade = 1.0 + PORT_TRADE * bool(rec.get("port")) * min(1.0, 2.0 * float(rec.get("harbour") or 0.0) + 0.5)
        if rec.get("discharge_m3yr") is not None:
            flow = float(rec.get("discharge_m3yr") or 0.0)
            lo, hi = RIVER_TRADE_M3YR
            trade += RIVER_TRADE * float(np.clip((np.log10(max(flow, 1.0)) - np.log10(lo))
                                                 / (np.log10(hi) - np.log10(lo)), 0.0, 1.0))
        own[k] *= trade

    # Each smaller place looks to the nearest larger one: a town to its
    # nearest regional centre or capital, a regional centre to its nearest
    # capital. Larger places are summed after the places that look to them.
    # A larger place also outgrows every place that looks to it
    # (:data:`OUTGROWS`): a port town may be busy, but the centre its
    # trade answers to is the bigger place.
    size = own.copy()
    larger = len(capitals) + len(regional)
    if larger and towns:
        up = _nearest(sites[:larger], sites[larger:])
        np.add.at(size, up, MARKET_SHARE * size[larger:])
        np.maximum.at(size, up, OUTGROWS * size[larger:])
    if capitals and regional:
        up = _nearest(sites[:len(capitals)], sites[len(capitals):larger])
        np.add.at(size, up, MARKET_SHARE * size[len(capitals):larger])
        np.maximum.at(size, up, OUTGROWS * size[len(capitals):larger])
    size[:len(capitals)] *= SEAT_GAIN

    for k, rec in enumerate(everyone):
        lo, hi = BOUNDS[tier_of[k]]
        rec["population"] = _rounded(min(max(size[k], lo), hi))
        rec["hinterland_people"] = _rounded(hinterland[k]) if hinterland[k] >= 1 else 0
    return rank_size([rec["population"] for rec in everyone])


def rank_size(populations):
    """The rank-size reading: the slope of log population on log rank
    (Zipf's rule has it near -1) and how well a straight line fits."""
    values = np.sort(np.asarray([p for p in populations if p and p > 0], float))[::-1]
    if len(values) < 3:
        return {"places": int(len(values)), "slope": None, "r2": None}
    x = np.log10(np.arange(1, len(values) + 1))
    y = np.log10(values)
    slope, intercept = np.polyfit(x, y, 1)
    fit = slope * x + intercept
    r2 = 1.0 - float(np.sum((y - fit) ** 2)) / max(float(np.sum((y - y.mean()) ** 2)), 1e-12)
    return {"places": int(len(values)), "slope": round(float(slope), 3), "r2": round(r2, 3),
            "largest": int(values[0]), "median": int(np.median(values))}


# ---------------------------------------------------------------------------
# Crossroads growth: the people the roads draw to a place.
#
# The sizes above are read from the ground and its trade before any road is
# routed. A market drew trade, and with it people, where roads crossed and
# where a road crossed a river, so once the roads are laid
# (world/settlement.py ``Settlements.run``) each place grows by its roads
# (:func:`grow_at_crossroads`). The order is deliberate and one-way: the
# roads are laid, and their traffic ranks them (``_traffic_ranks``), between
# the places as the ground peopled them (``ground_population``); the growth
# then reads those roads, and everything after the roads (the lore, history,
# regiments, markets, the maps and pages) reads the grown ``population``.
# Growing first and routing again would chase its own tail; the roads do not
# move for the growth, and the growth is at most :data:`CROSSROADS_MAX`.
# ---------------------------------------------------------------------------

#: How much a place grows for each trunk road past the two of a through road
#: (a spur road counts half), for its river crossing, and at most, as a share
#: of its people.
JUNCTION_GROWTH = 0.08
CROSSING_GROWTH = 0.10
CROSSROADS_MAX = 0.30
#: A road is a road of the place when it passes within this many cells of
#: the place's cell, and it leaves on the bearing toward the point where it is
#: this many cells off (or its end, nearer than that but a cell or more off).
ROAD_NEAR_CELLS = 1
ROAD_LEAVES_CELLS = 3.0


def crossroads_growth(roads, surface, river):
    """How much larger a place grows where the world's highways meet.

    ``roads`` are the roads leaving it, ``{"bearing_deg", "kind"}``, the
    weightiest first; ``surface`` is ``"river"`` for a place on its river,
    ``river`` then ``{"flow_bearing_deg"}``. Every trunk road past a through
    road's two (a spur road half one) adds :data:`JUNCTION_GROWTH`, and a road
    leaving across the river on each bank (the place is its bridge)
    :data:`CROSSING_GROWTH`, up to :data:`CROSSROADS_MAX`.
    """
    import math
    from .route_kinds import rank_of
    weights = {"trunk": 1.0, "spur": .5}
    seen, weight = [], 0.0
    for road in roads or []:
        try:
            bearing = float(road.get("bearing_deg"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(bearing):
            continue
        # Two roads leaving within 40 degrees of each other are one road out.
        if any(abs((bearing - other + 180) % 360 - 180) < 40 for other in seen):
            continue
        seen.append(bearing)
        weight += weights.get(rank_of(road.get("kind")), 0.0)
    junction = max(0.0, weight - 2.0)
    crossing = False
    flow = (river or {}).get("flow_bearing_deg") if surface == "river" else None
    if flow is not None:
        # A road leaving across the river's line (not along its valley) on each side of it.
        sides = {math.copysign(1, math.sin(math.radians(b - flow))) for b in seen
                 if abs(math.sin(math.radians(b - flow))) > .34}
        crossing = len(sides) == 2
    growth = min(CROSSROADS_MAX, JUNCTION_GROWTH * junction + (CROSSING_GROWTH if crossing else 0.0))
    return {"roads": len(seen), "road_weight": round(weight, 2), "river_crossing": crossing,
            "growth": round(growth, 3)}


def crossroads_basis(crossroads):
    """The words a population's basis gains for a place grown at its crossroads."""
    where = ("road junction and river crossing" if crossroads["river_crossing"] and crossroads["road_weight"] > 2
             else "river crossing" if crossroads["river_crossing"] else "road junction")
    return f"; grown {round(crossroads['growth'] * 100)}% for its {where}"


def road_legs(row, col, paths, kinds, *, width, cos_lat, wrap):
    """The roads leaving the place in cell ``(row, col)``.

    ``paths`` are the roads as ``(n, 2)`` (row, col) cell arrays, ``kinds``
    their kinds. A road passing within :data:`ROAD_NEAR_CELLS` of the cell
    leaves it each way it runs on; a road ending at it, the one way. Each leg's
    bearing is toward where it is :data:`ROAD_LEAVES_CELLS` off. ``cos_lat``
    scales a column to a row's length; ``wrap`` wraps the columns round the
    globe. The weightiest roads come first, so a trunk and a track leaving
    together count as the trunk.
    """
    import math
    from .route_kinds import rank_of
    legs = []
    for path, kind in zip(paths, kinds):
        path = np.asarray(path)
        if path.ndim != 2 or len(path) < 2:
            continue
        drow = path[:, 0].astype(float) - row
        dcol = path[:, 1].astype(float) - col
        if wrap:
            dcol = (dcol + width / 2) % width - width / 2
        if np.min(np.maximum(np.abs(drow), np.abs(dcol))) > ROAD_NEAR_CELLS:
            continue
        east = dcol * cos_lat
        off = np.hypot(drow, east)
        at = int(np.argmin(off))
        for leg in (np.arange(at, -1, -1), np.arange(at, len(path))):
            far = np.flatnonzero(off[leg] >= ROAD_LEAVES_CELLS)
            end = int(leg[far[0]]) if len(far) else int(leg[-1])
            if off[end] < 1.0:
                continue
            bearing = math.degrees(math.atan2(east[end], -drow[end])) % 360
            legs.append({"bearing_deg": round(bearing, 1), "kind": kind})
    order = {"trunk": 0, "spur": 1}
    legs.sort(key=lambda leg: order.get(rank_of(leg["kind"]), 2))
    return legs


def grown(population, growth, ceiling):
    """A place's people grown by ``growth``: an estimate again, under ``ceiling``."""
    if growth <= 0:
        return int(population)
    return int(min(ceiling, _rounded(population * (1.0 + growth))))


def grow_at_crossroads(grid, hydro, elevation, land, civ, settle, sites=None):
    """Grow every World map place by the roads laid to it and its river crossing.

    Writes ``ground_population`` (the ground's figure, :func:`assign`),
    ``crossroads`` (:func:`crossroads_growth`) and the grown ``population`` on
    each record. Run once per build, after the roads; a local rebuild starts
    a place it kept from its saved ``ground_population``
    (``Civilization._size_places``), so a kept place is never grown twice.
    Returns how many places grew.
    """
    import math
    if sites is None:
        from .settlement_site import for_world
        sites = for_world(grid, hydro, elevation, land)
    paths = list(getattr(settle, "roads", None) or [])
    kinds = list(getattr(settle, "road_kind", None) or [])
    kinds += list(getattr(settle, "road_class", None) or [])[len(kinds):len(paths)]
    kinds += ["spur"] * (len(paths) - len(kinds))
    # Each road's cells, so a place reads only the roads through its own cells.
    flat, owner = [], []
    for k, path in enumerate(paths):
        path = np.asarray(path, dtype=np.int64)
        if path.ndim == 2 and len(path) >= 2:
            flat.append(path[:, 0] * grid.w + path[:, 1] % grid.w)
            owner.append(np.full(len(path), k))
    flat = np.concatenate(flat) if flat else np.zeros(0, dtype=np.int64)
    owner = np.concatenate(owner) if owner else np.zeros(0, dtype=np.int64)
    order = np.argsort(flat, kind="stable")
    flat, owner = flat[order], owner[order]
    tiers = (("capital", getattr(civ, "cradles", None) or []),
             ("regional", getattr(civ, "secondary", None) or []),
             ("town", getattr(civ, "towns", None) or []))
    count = 0
    for tier, records in tiers:
        ceiling = BOUNDS[tier][1]
        for rec in records:
            if rec.get("population") is None:
                continue
            row, col = int(rec["row"]), int(rec["col"])
            near = set()
            for dr in range(-ROAD_NEAR_CELLS, ROAD_NEAR_CELLS + 1):
                r = row + dr
                if not 0 <= r < grid.h:
                    continue
                for dc in range(-ROAD_NEAR_CELLS, ROAD_NEAR_CELLS + 1):
                    cell = r * grid.w + (col + dc) % grid.w
                    lo, hi = np.searchsorted(flat, cell), np.searchsorted(flat, cell, side="right")
                    near.update(int(k) for k in owner[lo:hi])
            roads = sorted(near)
            lat = 90.0 - (row + 0.5) * 180.0 / grid.h
            legs = road_legs(row, col, [paths[k] for k in roads], [kinds[k] for k in roads],
                             width=grid.w, cos_lat=max(0.05, math.cos(math.radians(lat))), wrap=True)
            river = None
            if rec.get("site_on") == "river":
                flow = sites.course_bearing(row, col)
                river = {"flow_bearing_deg": flow} if flow is not None else None
            reading = crossroads_growth(legs, "river" if river else "none", river)
            # Idempotent: a record that has grown once grows from its ground again.
            ground = int(rec.get("ground_population", rec["population"]))
            rec["ground_population"] = ground
            rec["crossroads"] = reading
            rec["population"] = grown(ground, reading["growth"], ceiling)
            count += rec["population"] > ground
    return count


def line_bearing(mask, row, col, radius=2):
    """The compass bearing of the line a mask's cells draw round ``(row, col)``,
    either way along it (their principal axis); None where fewer than three
    cells within ``radius`` draw one."""
    import math
    mask = np.asarray(mask, dtype=bool)
    r0, r1 = max(0, row - radius), min(mask.shape[0], row + radius + 1)
    c0, c1 = max(0, col - radius), min(mask.shape[1], col + radius + 1)
    rows, cols = np.nonzero(mask[r0:r1, c0:c1])
    if len(rows) < 3:
        return None
    points = np.stack([cols + c0 - col, -(rows + r0 - row)], axis=1).astype(float)
    points -= points.mean(axis=0)
    _values, vectors = np.linalg.eigh(points.T @ points)
    east, north = vectors[:, -1]
    return math.degrees(math.atan2(east, north)) % 360


def grow_region_places(places, roads, river):
    """Grow a region map's own places by the roads its build laid to them
    (world/region_peoples.py route_roads) and their river crossing, as
    :func:`grow_at_crossroads` grows the World map's.

    A place the World map gave the region (``from_world``) grew in the
    world's build and is not grown again; a castle is a household, not a
    market. ``places`` carry ``cell`` (row, col) on the region's work grid,
    ``roads`` ``endpoints`` and ``work_path``; ``river`` is the work grid's
    river mask. Returns how many places grew.
    """
    from .region_peoples import POPULATION_BOUNDS
    by_place = {}
    for road in roads or []:
        path = np.asarray(road.get("work_path") or [], dtype=float)
        for end in road.get("endpoints") or []:
            by_place.setdefault(end, []).append((path, road.get("kind")))
    count = 0
    for p in places:
        if p.get("from_world") or p.get("tier") == "castle":
            continue
        row, col = (int(v) for v in p["cell"])
        mine = by_place.get(p["id"], [])
        legs = road_legs(row, col, [path for path, _kind in mine], [kind for _path, kind in mine],
                         width=0, cos_lat=1.0, wrap=False)
        r0, c0 = max(0, row - 1), max(0, col - 1)
        on_river = bool(np.asarray(river, dtype=bool)[r0:row + 2, c0:col + 2].any())
        flow = line_bearing(river, row, col) if on_river else None
        reading = crossroads_growth(legs, "river" if flow is not None else "none",
                                    {"flow_bearing_deg": flow} if flow is not None else None)
        # populations() sized every place afresh this build, held ones too.
        ground = int(p["population"])
        p["ground_population"] = ground
        p["crossroads"] = reading
        # The region's figures are counts, not two-digit estimates.
        if reading["growth"] > 0:
            p["population"] = int(min(POPULATION_BOUNDS[p["tier"]][1], round(ground * (1.0 + reading["growth"]))))
        count += p["population"] > ground
    return count
