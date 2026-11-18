"""Deltas that build land: prograding fans at big river mouths.

The hydrology decides which mouths owe a delta (``Hydrology.find_deltas``).
This module measures what each of those rivers carries and builds that much
ground out into the sea, then splits the river across it.

* **The load** is BQART (Syvitski and Milliman 2007), the empirical sediment
  yield of a river from its discharge, basin area, relief and temperature:
  ``Qs = w B Q^0.31 A^0.5 R T`` above 2 °C and ``2 w B Q^0.31 A^0.5 R`` below,
  with ``w`` 0.0006 for megatonnes a year. It gives the Mississippi about
  330 Mt a year, the Rhône about 30 and the Nile about 400 (before their dams:
  400, 30-60 and 120-230).
* **Lakes trap it.** A lake keeps most of what its inflow carries: Lake
  Geneva keeps the Upper Rhône's, a reservoir most of its river's. BQART
  carries that as its trapping term, ``(1 - TE)``; here each lake's ``TE``
  is Brune's (1953) curve from its residence time, and it holds back that
  share of its catchment's part of the load (``lake_trapped_share``).
* **The fan** holds the share of that load a delta traps since the sea
  reached its present level (``HOLOCENE_YEARS``), at a sediment's bulk
  density. It grows from the mouth into the cheapest water, a cell at a
  time, each costing its area times the water's depth plus the fan's height,
  so a river on a shallow shelf builds wide and the same river off a steep
  margin builds little or nothing. Distance from the mouth and a direction
  term keep it lobate, facing the way the river leaves the land. The
  Mississippi's load fills about 21,000 km² at 25 m of water (its delta is
  ~28,000), the Rhône's about 2,000 (~1,700).
* **The coast stays sane.** A cell is filled only if the sea round it stays
  one unbroken run (it never closes a bay or cuts off a lagoon), it shares an
  edge with the coast or the fan (it never stands alone), and every land cell
  it touches is the river's own coast or its own fan (no fan ever joins an
  island, another landmass or another fan); never in a kept area, on built
  ground or at the poles.
* **The height** of the new ground is a few metres at most, falling to its
  own shore by distance across the fan, and always below every old shore
  cell it touches, so no old coastal cell loses its way to the sea.

:func:`plan_distributaries` then splits the river over each built fan: a
trunk down the steepest way to the sea and up to three arms leaving it, each
running downhill across the fan to its own mouth. The split is an exact
partition of the water at each branch cell, so the arms' discharges add up
to the river's at the apex.

**The form** (:func:`delta_form`) is Galloway's triangle, measured as
Nienhuis et al. (2015, Geology 43:511; 2020, Nature 577:514) measure it: the
river's sediment flux against the most the waves can carry away along the
coast on either side of the mouth (CERC) and against the tide's sediment flux
through the mouth, the river's sediment concentration carried on the tidal
discharge. The largest of the three shapes the fan:

* **river-dominated** (Mississippi): the load runs out ahead of the coast in
  long lobes, split into up to four distributaries, a bird's foot;
* **wave-dominated** (São Francisco, Nile): the waves spread the load along
  the shore into a broad, smooth cusp with one or two mouths; the beach
  ridges that straighten its front are finer than the grid;
* **tide-dominated** (Fly, Ganges-Brahmaputra): the mouth stays open as a
  funnel with the load built into bars along its flanks, and the river leaves
  by one channel. Where no shallows beside the mouth can hold them, the tide
  carries the load away and the mouth stays an estuary with no delta.
"""

from __future__ import annotations

import heapq
import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .ui_text import Text

#: BQART's constant for megatonnes a year (km³/yr, km², km, °C).
BQART_OMEGA = 0.0006
#: Years since the sea reached its present level, over which a delta built.
HOLOCENE_YEARS = 6000.0
#: Share of a river's load its delta keeps; the rest goes to the shelf beyond.
TRAPPED_SHARE = 0.5
#: Bulk density of a delta's deposits, tonnes per cubic metre.
BULK_DENSITY_T_M3 = 1.6
#: The deepest water a fan builds into: the shelf, not the slope beyond it.
SHELF_DEPTH_M = 120.0
#: The fan's highest ground, metres above the sea.
TOP_M = 4.0
#: The smallest fan that counts as a delta at all (the Ebro's is ~320 km²,
#: the Rhône's ~1,700): below it a mouth is an estuary or a plain shore.
MIN_AREA_KM2 = 1000.0
#: How strongly the fan prefers the way the river faces (0: a round fan).
LOBE = 1.0
#: How far a fan may reach from its apex, as a multiple of its own
#: half-disc radius (it stops earlier when its load runs out).
REACH_LIMIT = 2.5
#: Why a described region's delta was not built: ``grow_fan``'s reasons, a
#: larger river's fan already on that coast, or a shore too low to build under.
REFUSALS = {
    "edge": "its mouth is too near a pole to build on",
    "blocked": "the coast at its mouth is kept as it is (a kept area)",
    "beside": "a larger river's delta already fills the coast at its mouth",
    "deep": "the sea at its mouth is deeper than the shelf a delta builds on",
    "closed": "a fan at its mouth would close off a bay or join another shore",
    "small": "its river carries too little load to build on",
    "low": "the shore beside its mouth is too low to build under",
}
#: Total distributaries a fan of this many cells is split into.
ARM_COUNTS = ((12, 4), (6, 3), (3, 2), (0, 1))
#: Least angle, seen from the apex, between the mouths of two arms.
MIN_ARM_SEPARATION_DEG = 20.0
#: The trunk's lead over its arms: it keeps the thalweg.
TRUNK_WEIGHT = 1.5

#: Galloway's three delta forms, by what carries the most sediment at the mouth.
DELTA_FORMS = ("river", "wave", "tide")
#: CERC alongshore transport as Nienhuis et al. (2015) write it,
#: ``Q = K rho_s (1 - p) Hs^(12/5) T^(1/5) cos^(6/5)(phi) sin(phi)``: K in
#: m^(3/5) s^(-6/5), quartz sand and its bed porosity. At phi = 45° it is the
#: most the waves can carry along the coast, on each side of the mouth.
CERC_K = 0.06
SAND_DENSITY_KG_M3 = 2650.0
BED_POROSITY = 0.4
#: Mean significant wave height: on a coast sheltered from every sea; the
#: most that open water on every side adds, since storms and swell arrive
#: from any quarter (a straight coast has open sea on half of them, so about
#: 1 m in all, as on the US East Coast and the Gulf of Mexico, which face away
#: from the westerlies); and the most that facing the full fetch of the
#: prevailing wind belt adds (Southern Ocean and North Pacific coasts: 2.5 to
#: 3.5 m in all). The prevailing part is the coast's exposure
#: (world/coastal_erosion.py).
WAVE_HEIGHT_M = (0.4, 1.2, 1.8)
#: Directions open water is measured in for the any-quarter part.
OPEN_WATER_BEARINGS = 16
#: A fully developed sea's peak period per root metre of wave height
#: (Pierson & Moskowitz 1964: T = 0.785 U, Hs = 0.021 U^2).
WAVE_PERIOD_S_PER_ROOT_M = 5.4
#: The river's bankfull channel at the mouth, as the hydrology sizes reaches:
#: width 4.8 Q^0.5 m and depth 0.42 Q^0.3 m for discharge Q in m3/s.
CHANNEL_WIDTH = (4.8, 0.5)
CHANNEL_DEPTH = (0.42, 0.3)
#: The gentlest and steepest river slopes the tidal reach is measured on.
SLOPE_LIMITS = (1e-5, 1e-3)
#: How strongly each form's fan follows the way the river leaves the land
#: (``LOBE`` is the river's), and how far the waves push it along the shore.
LOBE_BY_FORM = {"river": LOBE, "wave": 0.0, "tide": 2.5}
WAVE_SPREAD = 1.0
#: Most distributaries a fan of each form is split into.
ARMS_BY_FORM = {"river": 4, "wave": 2, "tide": 1}


# ---------------------------------------------------------------------------
# The load
# ---------------------------------------------------------------------------

def sediment_load_mt_yr(discharge_km3_yr: float, area_km2: float, relief_km: float,
                        temperature_c: float, scale: float = 1.0) -> float:
    """BQART suspended load, megatonnes a year."""
    q = max(float(discharge_km3_yr), 0.0) ** 0.31
    a = max(float(area_km2), 0.0) ** 0.5
    r = max(float(relief_km), 0.0)
    t = float(temperature_c)
    base = BQART_OMEGA * max(float(scale), 0.0) * q * a * r
    return float(base * t if t >= 2.0 else 2.0 * base)


def trap_efficiency(residence_years: float) -> float:
    """The share of its inflow's sediment a lake keeps: Brune's (1953) median
    curve for normally ponded reservoirs, in Dendy's (1974) fit
    ``0.97 ** (0.19 ** log10(C/I))`` of capacity over annual inflow (years).
    About 43% at a hundredth of a year, 85% at a tenth, 97% at one, 99.4% at
    ten: a lake that holds a year of its river keeps nearly all its load."""
    tau = float(residence_years)
    if not tau > 0.0:
        return 0.0
    return float(0.97 ** (0.19 ** math.log10(max(tau, 1e-12))))


def _lake_passage(hydro: Any) -> Dict[str, Any]:
    """Where each open lake's water reaches the sea, and how much of the
    sediment reaching it leaves it.

    A lake's outflow is followed from its outlet down the channel receivers.
    It either reaches the sea (the lake is a lowest lake there: every cell
    it passes is recorded), or enters another lake (a chain), or ends in a
    closed one. A lake passes on ``(1 - TE)`` of what reaches it, and what
    reaches it is its catchment's load less what the lakes above it kept,
    each weighted by its share of the catchment (drainage at its outlet).
    """
    solved = getattr(hydro, "lake_nodes", None) or []
    cached = getattr(hydro, "_delta_lake_passage", None)
    if cached is not None and cached["nodes"] is solved:
        return cached
    nodes = {int(node.id): node for node in solved if int(node.outlet_cell) >= 0}
    through: Dict[int, list] = {}
    passes: Dict[int, float] = {}
    if nodes:
        down = np.asarray(hydro.channel_downstream, dtype=np.int64).reshape(-1)
        land = np.asarray(getattr(hydro, "routing_land", hydro.land), dtype=bool).reshape(-1)
        water = np.asarray(hydro.water, dtype=bool).reshape(-1)
        lake_id = np.asarray(hydro.lake_id, dtype=np.int64).reshape(-1)
        drainage = getattr(hydro, "channel_drainage_km2", None)
        drainage = np.asarray(hydro.drainage_km2 if drainage is None else drainage,
                              dtype=float).reshape(-1)
        feeders: Dict[int, List[int]] = {}
        for lake, node in nodes.items():
            cursor, walked = int(node.outlet_cell), []
            seen = set()
            while cursor >= 0 and cursor not in seen:
                seen.add(cursor)
                if not land[cursor]:
                    for cell in walked:
                        through.setdefault(cell, []).append(lake)
                    break
                other = int(lake_id[cursor])
                if water[cursor] and other != lake:
                    if other in nodes:
                        feeders.setdefault(other, []).append(lake)
                    break
                walked.append(cursor)
                cursor = int(down[cursor])
        catchment = {lake: float(drainage[int(node.outlet_cell)]) for lake, node in nodes.items()}

        # Feeders before the lakes they feed, without recursion: a chain of
        # lakes can be long. A feeder still open is a ring on one brim and
        # counts for nothing.
        for start in nodes:
            stack, open_ = [(start, False)], set()
            while stack:
                lake, ready = stack.pop()
                if lake in passes:
                    continue
                if not ready:
                    open_.add(lake)
                    stack.append((lake, True))
                    stack.extend((f, False) for f in feeders.get(lake, ())
                                 if f not in passes and f not in open_)
                    continue
                kept = sum(min(catchment[f] / max(catchment[lake], 1e-9), 1.0)
                           * (1.0 - passes[f]) for f in feeders.get(lake, ()) if f in passes)
                open_.discard(lake)
                passes[lake] = ((1.0 - trap_efficiency(nodes[lake].residence_time_years))
                                * max(1.0 - kept, 0.0))
        through = {cell: [(lake, catchment[lake]) for lake in lakes]
                   for cell, lakes in through.items()}
    hydro._delta_lake_passage = {"through": through, "passes": passes, "nodes": solved}
    return hydro._delta_lake_passage


def lake_trapped_share(hydro: Any, last_land: int, drainage_km2: float) -> float:
    """The share of a river's load the lakes on its way keep, at its last land cell."""
    passage = _lake_passage(hydro)
    kept = sum(min(area / max(float(drainage_km2), 1e-9), 1.0) * (1.0 - passage["passes"][lake])
               for lake, area in passage["through"].get(int(last_land), ()))
    return float(min(kept, 1.0))


def fan_volume_m3(load_mt_yr: float) -> float:
    """The volume of ground a delta built from this load since the stillstand."""
    return float(load_mt_yr) * 1e6 * HOLOCENE_YEARS * TRAPPED_SHARE / BULK_DENSITY_T_M3


def potential_area_km2(volume_m3: float, depth_m: float) -> float:
    """The area that volume covers in water this deep, up to the fan's top."""
    return float(volume_m3) / ((max(float(depth_m), 0.0) + TOP_M) * 1e6)


def reach_km(area_km2: float) -> float:
    """The radius of a half disc this large: how far a fan of it reaches."""
    return math.sqrt(2.0 * max(float(area_km2), 0.0) / math.pi)


def basin_measures(hydro: Any) -> Dict[str, np.ndarray]:
    """Per drainage basin: highest ground (m) and mean annual temperature."""
    cached = getattr(hydro, "_delta_basin_measures", None)
    if cached is not None:
        return cached
    basin = np.asarray(hydro.drainage_basin_id, dtype=np.int64).reshape(-1)
    elev = np.asarray(hydro.elev, dtype=float).reshape(-1)
    temp = np.asarray(hydro.temp, dtype=float).reshape(-1)
    area = np.broadcast_to(np.asarray(hydro.g.cell_area_km2, dtype=float),
                           hydro.land.shape).reshape(-1)
    identities, grouped = np.unique(basin, return_inverse=True)
    count = len(identities)
    top = np.zeros(count)
    np.maximum.at(top, grouped, elev)
    weight = np.bincount(grouped, weights=area, minlength=count)
    mean_t = np.bincount(grouped, weights=area * temp, minlength=count) / np.maximum(weight, 1e-9)
    measures = {"ids": identities, "relief_m": top, "temperature_c": mean_t}
    hydro._delta_basin_measures = measures
    return measures


def river_load(hydro: Any, river: Mapping[str, Any], last_land: int) -> Dict[str, float]:
    """What a river brings to its mouth: BQART load and the fan it builds."""
    measures = basin_measures(hydro)
    basin = int(np.asarray(hydro.drainage_basin_id).reshape(-1)[int(last_land)])
    index = int(np.searchsorted(measures["ids"], basin))
    relief_m = float(measures["relief_m"][index]) if basin > 0 else 0.0
    temperature = float(measures["temperature_c"][index]) if basin > 0 else 0.0
    discharge = float(river.get("discharge_m3yr", 0.0)) / 1e9
    load = sediment_load_mt_yr(discharge, float(river["drainage_km2"]), relief_m / 1000.0,
                               temperature, float(getattr(hydro.cfg, "sediment_supply_scale", 1.0)))
    # BQART's trapping term: what the lakes on the way keep never reaches the sea.
    trapped = lake_trapped_share(hydro, last_land, float(river["drainage_km2"]))
    load *= 1.0 - trapped
    return {"sediment_mt_yr": load, "volume_m3": fan_volume_m3(load),
            "relief_m": relief_m, "basin_temperature_c": temperature,
            "discharge_km3_yr": discharge, "lake_trapped_share": trapped}


# ---------------------------------------------------------------------------
# The form: river, waves or tide
# ---------------------------------------------------------------------------

def wave_flux_kg_s(wave_height_m: float) -> float:
    """The most sediment the waves can carry along the coast away from a
    mouth, both sides together, kg/s (CERC at 45°, Nienhuis et al. 2015)."""
    hs = max(float(wave_height_m), 0.0)
    period = WAVE_PERIOD_S_PER_ROOT_M * math.sqrt(hs)
    angle = math.radians(45.0)
    side = (CERC_K * SAND_DENSITY_KG_M3 * (1.0 - BED_POROSITY) * hs ** 2.4 * period ** 0.2
            * math.cos(angle) ** 1.2 * math.sin(angle))
    return 2.0 * side


def tide_to_river(tidal_range_m: float, period_hours: Optional[float],
                  discharge_m3s: float, slope: float) -> float:
    """The tide's water discharge through the mouth over the river's.

    Nienhuis, Hoitink & Törnqvist (2018, Geophysical Research Letters) take the tide's
    discharge as half its angular frequency times the tidal prism. The prism
    here is the tide's full range over the river's own bankfull channel up to
    where its bed rises out of the tide, a backwater length of depth over
    slope: ``Q_tide = omega a W h / S``, with ``a`` half the range. Carrying the
    river's own sediment concentration, the tide's sediment flux over the
    river's is this same ratio.
    """
    q = float(discharge_m3s)
    if not (period_hours and math.isfinite(period_hours)) or q <= 0.0 or tidal_range_m <= 0.0:
        return 0.0
    omega = 2.0 * math.pi / (float(period_hours) * 3600.0)
    width = CHANNEL_WIDTH[0] * q ** CHANNEL_WIDTH[1]
    depth = CHANNEL_DEPTH[0] * q ** CHANNEL_DEPTH[1]
    slope = min(max(float(slope), SLOPE_LIMITS[0]), SLOPE_LIMITS[1])
    return omega * 0.5 * float(tidal_range_m) * width * depth / slope / q


def delta_form(sediment_mt_yr: float, discharge_m3s: float, slope: float,
               wave_height_m: float, tidal_range_m: float,
               period_hours: Optional[float]) -> Dict[str, Any]:
    """Galloway's form for a mouth: the share of the sediment flux each of the
    river, the waves and the tide carries (Nienhuis et al. 2020), and the
    largest of them."""
    river = max(float(sediment_mt_yr), 0.0) * 1e9 / (365.25 * 86400.0)
    waves = wave_flux_kg_s(wave_height_m)
    tide = river * tide_to_river(tidal_range_m, period_hours, discharge_m3s, slope)
    total = river + waves + tide
    if total <= 0.0:
        return {"form": "river", "river": 1.0, "wave": 0.0, "tide": 0.0}
    shares = {"river": river / total, "wave": waves / total, "tide": tide / total}
    form = max(DELTA_FORMS, key=lambda key: shares[key])
    return {"form": form, **{key: round(value, 4) for key, value in shares.items()}}


def mouth_forcing(grid: Any, cfg: Any, elev: np.ndarray, land: np.ndarray,
                  records: Sequence[Mapping[str, Any]]) -> List[Dict[str, float]]:
    """Each mouth's mean wave height and tidal range, on the coast before the
    fans: the waves from the coast's exposure at the river's last land cell
    (world/coastal_erosion.py), the tide from the tide model at the mouth."""
    if not records:
        return []
    from .coastal_erosion import (FETCH_CAP_KM, FETCH_FLOOR_KM, exposure, fetch_km,
                                  wave_climate)
    from .tides import Tides
    land = np.asarray(land, dtype=bool)
    cells = np.array([int(r["apex"]) for r in records], dtype=np.int64)
    apexes = np.zeros(land.shape, dtype=bool)
    apexes.reshape(-1)[cells] = True
    exposed = exposure(grid, land, apexes & land, wave_climate(grid, cfg)).reshape(-1)
    rows, cols = np.divmod(cells, grid.w)
    open_water = np.zeros(cells.size)
    for k in range(OPEN_WATER_BEARINGS):
        angle = 2.0 * math.pi * k / OPEN_WATER_BEARINGS
        reach = fetch_km(grid, land, rows, cols, np.full(cells.size, math.sin(angle)),
                         np.full(cells.size, math.cos(angle)))
        open_water += np.clip((reach - FETCH_FLOOR_KM) / (FETCH_CAP_KM - FETCH_FLOOR_KM),
                              0.0, 1.0) / OPEN_WATER_BEARINGS
    tides = Tides(grid, cfg, elev, land).run()
    ranges = np.asarray(tides.tidal_range_m, dtype=float).reshape(-1)
    period = tides.stats.get("semidiurnal_period_hours")
    calm, any_quarter, prevailing = WAVE_HEIGHT_M
    out = []
    for k, r in enumerate(records):
        mouth = int(r["row"]) * grid.w + int(r["col"])
        height = (calm + any_quarter * float(open_water[k])
                  + prevailing * float(exposed[int(r["apex"])]))
        out.append({"wave_height_m": height, "tidal_range_m": float(ranges[mouth]),
                    "tide_period_hours": period})
    return out


# ---------------------------------------------------------------------------
# Growing a fan
# ---------------------------------------------------------------------------

def _ring_is_simple(ring_land: Sequence[bool]) -> bool:
    """Whether filling a cell keeps the sea round it in one piece.

    ``ring_land`` is its eight neighbours in ring order (N, NE, E ... NW);
    two cells next to each other in that order always share an edge. The
    cell may be filled only where its sea neighbours make one unbroken run
    round it (so filling it closes no bay and cuts off no lagoon: the sea
    on either side stays joined round it) and it shares an edge with land
    (so it adds to a coast and never stands alone, as landmasses are
    four-connected, ``analysis.label_components``).
    """
    land = [bool(v) for v in ring_land]
    if all(land) or not any(land[i] for i in (0, 2, 4, 6)):
        return False
    runs = sum(1 for i in range(8) if not land[i] and land[(i - 1) % 8])
    return runs == 1


def _distance_km(grid: Any, a: int, b: int) -> float:
    xyz = np.asarray(grid.xyz).reshape(-1, 3)
    return float(np.arccos(np.clip(np.dot(xyz[a], xyz[b]), -1.0, 1.0))) * float(grid.radius_km)


def _offset_km(grid: Any, origin: int, cell: int):
    """(east, north) kilometres from ``origin`` to ``cell``."""
    w = grid.w
    y0, x0 = divmod(int(origin), w)
    y1, x1 = divmod(int(cell), w)
    dx = x1 - x0
    if dx > w / 2:
        dx -= w
    elif dx < -w / 2:
        dx += w
    kx = float(np.asarray(grid.dlon_km).reshape(grid.h, -1)[(y0 + y1) // 2, 0])
    return dx * kx, -(y1 - y0) * float(grid.dlat_km)


def _home(adjacent: np.ndarray, land: np.ndarray, apex: int, limit: int, w: int) -> set:
    """The old land joined to the apex edge to edge, within ``limit`` cells of it.

    Edge to edge, as a landmass is (``analysis.label_components``): an
    island touching the coast only at a corner is another landmass.
    """
    ay, ax = divmod(int(apex), w)
    seen = {int(apex)}
    stack = [int(apex)]
    while stack:
        cell = stack.pop()
        for other in adjacent[0:8:2, cell]:
            other = int(other)
            if other in seen or not land[other]:
                continue
            oy, ox = divmod(other, w)
            dx = abs(ox - ax)
            if max(abs(oy - ay), min(dx, w - dx)) > limit:
                continue
            seen.add(other)
            stack.append(other)
    return seen


def grow_fan(grid: Any, elev: np.ndarray, land: np.ndarray, apex: int, mouth: int,
             volume_m3: float, *, blocked: Optional[np.ndarray] = None,
             adjacent: Optional[np.ndarray] = None, at_least_one: bool = False,
             form: str = "river") -> Dict[str, Any]:
    """The sea cells a river's load fills, cheapest water first.

    ``form`` (:func:`delta_form`) shapes it: a river-dominated fan reaches
    out the way the river faces, a wave-dominated one spreads along the
    shore, and a tide-dominated one leaves the mouth open as a funnel and
    builds its bars along the flanks, reaching out the way the river faces.

    ``apex`` is the river's last land cell and ``mouth`` the sea cell it
    enters. Returns the cells (flat indices, in the order they filled) and
    the volume they took. ``at_least_one`` fills the mouth whatever the load
    (an author asked for a delta there), where the water is shallow enough.
    With no cells, ``reason`` says why: the mouth is ``"edge"`` (by a pole),
    ``"blocked"``, ``"deep"`` (off the shelf), ``"closed"`` (filling it
    would close a bay or join another shore) or the load is ``"small"``.
    """
    from .surface_topology import neighbours
    h, w = grid.h, grid.w
    adjacent = neighbours(grid)[:8] if adjacent is None else adjacent[:8]
    z = np.asarray(elev, dtype=float).reshape(-1)
    is_land = np.asarray(land, dtype=bool).reshape(-1).copy()
    stop = np.zeros(h * w, dtype=bool)
    if blocked is not None:
        stop |= np.asarray(blocked, dtype=bool).reshape(-1)
    stop[:2 * w] = True
    stop[(h - 2) * w:] = True
    area_m2 = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), (h, w)).reshape(-1) * 1e6
    if is_land[mouth] or stop[mouth] or not -SHELF_DEPTH_M <= z[mouth] <= 0.0:
        edge = mouth < 2 * w or mouth >= (h - 2) * w
        reason = ("edge" if edge else "blocked" if is_land[mouth] or stop[mouth] else "deep")
        return {"cells": [], "volume_m3": 0.0, "reason": reason}

    def cost(cell):
        return area_m2[cell] * (max(-z[cell], 0.0) + TOP_M)

    remaining = float(volume_m3)
    if at_least_one:
        remaining = max(remaining, cost(mouth))
    # Generous bounds: the load stops the fan long before these.
    cell_km = math.sqrt(float(area_m2[mouth]) / 1e6)
    limit_km = max(REACH_LIMIT * reach_km(remaining / ((TOP_M + 30.0) * 1e6)), 1.5 * cell_km)
    limit_cells = int(math.ceil(limit_km / max(float(grid.dlat_km), 1e-6))) + 2
    home = _home(adjacent, is_land, apex, limit_cells + 2, w)
    east0, north0 = _offset_km(grid, apex, mouth)
    norm = math.hypot(east0, north0) or 1.0
    bearing = (east0 / norm, north0 / norm)
    lobe = LOBE_BY_FORM.get(form, LOBE)
    spread = WAVE_SPREAD if form == "wave" else 0.0

    def priority(cell):
        east, north = _offset_km(grid, apex, cell)
        dist = math.hypot(east, north)
        facing = (east * bearing[0] + north * bearing[1]) / dist if dist > 0 else 1.0
        # Sediment settles nearest the mouth: each cell farther out costs
        # one more share, so the fan spreads along a coast only where the
        # water off the mouth is much deeper than the water beside it. The
        # waves carry it along the shore: ground straight out costs more.
        return (cost(cell) * (1.0 + lobe * (1.0 - facing))
                * (1.0 + spread * max(facing, 0.0)) * (1.0 + dist / cell_km))

    fan: List[int] = []
    in_fan = set()

    def eligible(cell):
        if is_land[cell] or stop[cell] or not -SHELF_DEPTH_M <= z[cell] <= 0.0:
            return False
        if _distance_km(grid, apex, cell) > limit_km:
            return False
        ring = adjacent[:, cell]
        if not _ring_is_simple(is_land[ring]):
            return False
        # Every land cell it touches is the river's own coast or its own fan,
        # so it never joins an island or another landmass to them.
        return all(int(n) in home or int(n) in in_fan for n in ring if is_land[n])

    heap = [(priority(mouth), int(mouth))]
    queued = {int(mouth)}
    if form == "tide":
        # The tide keeps its funnel open: the mouth stays water, and the
        # load settles in bars on the shallows either side of it.
        stop[mouth] = True
        heap = [(priority(int(n)), int(n)) for n in adjacent[:, mouth]
                if not is_land[n] and not stop[n]]
        heapq.heapify(heap)
    used = 0.0
    while heap:
        _, cell = heapq.heappop(heap)
        if cell in in_fan or not eligible(cell):
            continue
        price = cost(cell)
        if price > remaining:
            if remaining >= 0.5 * price:
                fan.append(cell)
                in_fan.add(cell)
                used += remaining
            break
        fan.append(cell)
        in_fan.add(cell)
        is_land[cell] = True
        remaining -= price
        used += price
        for other in adjacent[:, cell]:
            other = int(other)
            if other not in queued and not is_land[other]:
                queued.add(other)
                heapq.heappush(heap, (priority(other), other))
    if not fan:
        return {"cells": fan, "volume_m3": used,
                "reason": "small" if eligible(mouth) or form == "tide" else "closed"}
    return {"cells": fan, "volume_m3": used}


def fan_heights(grid: Any, elev: np.ndarray, land: np.ndarray, cells: Sequence[int], *,
                adjacent: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """Heights for a new fan: highest farthest from its shore, under its old coast.

    ``land`` is the land before the fan. Heights rise with the distance
    across the fan to its own sea, from a quarter of the top to the top,
    and the top stays below four fifths of every old land cell the fan
    touches. None when the old shore is too low to build under.
    """
    from .surface_topology import neighbours, step_lengths_m
    adjacent = neighbours(grid)[:8] if adjacent is None else adjacent[:8]
    steps = step_lengths_m(grid, adjacent)[:8]
    z = np.asarray(elev, dtype=float).reshape(-1)
    old = np.asarray(land, dtype=bool).reshape(-1)
    cells = [int(c) for c in cells]
    member = set(cells)
    shore = [int(n) for c in cells for n in adjacent[:, c] if old[n]]
    if not shore:
        return None
    top = min(TOP_M, 0.8 * float(min(z[shore])))
    if top <= 0.02:
        return None
    # Distance across the fan to its own sea (Dijkstra from the sea side).
    dist = {c: math.inf for c in cells}
    heap = []
    for c in cells:
        for k, n in enumerate(adjacent[:, c]):
            n = int(n)
            if not old[n] and n not in member:
                dist[c] = min(dist[c], float(steps[k, c]))
        if math.isfinite(dist[c]):
            heap.append((dist[c], c))
    heapq.heapify(heap)
    while heap:
        d, c = heapq.heappop(heap)
        if d > dist[c]:
            continue
        for k, n in enumerate(adjacent[:, c]):
            n = int(n)
            if n in member:
                nd = d + float(steps[k, c])
                if nd < dist[n]:
                    dist[n] = nd
                    heapq.heappush(heap, (nd, n))
    values = np.array([dist[c] for c in cells])
    if not np.isfinite(values).all():
        return None
    return top * (0.25 + 0.75 * values / values.max())


def build_deltas(grid: Any, hydro: Any, elev: np.ndarray, land: np.ndarray, *,
                 blocked: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Build the fans the hydrology's deltas owe, largest river first.

    Reads ``hydro.deltas`` (``Hydrology.find_deltas``) and returns the new
    elevation and land, the fans (apex, mouth, cells, area, load) and how
    each author's request came out.
    """
    from .surface_topology import neighbours
    adjacent = neighbours(grid)[:8]
    z = np.asarray(elev, dtype=float).copy()
    shape = z.shape
    flat = z.reshape(-1)
    old_land = np.asarray(land, dtype=bool)
    is_land = old_land.copy()
    stop = np.zeros(shape, dtype=bool) if blocked is None else np.asarray(blocked, dtype=bool).copy()
    fanned = np.zeros(shape, dtype=bool)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), shape).reshape(-1)
    fans: List[Dict[str, Any]] = []
    estuaries: List[Dict[str, Any]] = []
    requests = dict(getattr(hydro, "delta_request_outcomes", None) or {})
    records = list(getattr(hydro, "deltas", None) or [])
    from .config import CONFIG
    forcing = mouth_forcing(grid, getattr(hydro, "cfg", None) or CONFIG, z, old_land, records)
    for record, forced in zip(records, forcing):
        apex, mouth = int(record["apex"]), int(record["row"]) * grid.w + int(record["col"])
        requested = record.get("requested")
        shape = delta_form(float(record.get("sediment_mt_yr", 0.0)),
                           float(record.get("discharge_m3s", 0.0)),
                           float(record.get("slope", 0.0)), forced["wave_height_m"],
                           forced["tidal_range_m"], forced["tide_period_hours"])
        grown = grow_fan(grid, z, is_land, apex, mouth, float(record.get("volume_m3", 0.0)),
                         blocked=stop, adjacent=adjacent, at_least_one=bool(requested),
                         form=shape["form"])
        if shape["form"] == "tide" and not grown["cells"]:
            if not requested:
                # No shallows beside the funnel to hold its bars: the tide
                # carries the load away and the mouth stays an estuary with
                # no delta (the Thames, the Severn, the Río de la Plata). The
                # final hydrology is told, so it does not owe one there.
                estuaries.append({"apex": apex, "mouth": mouth,
                                  "drainage_km2": round(float(record["drainage_km2"]), 1),
                                  "tidal_range_m": round(forced["tidal_range_m"], 2)})
                continue
            # A delta the author asked for: the bars build in the mouth
            # itself, and the river still leaves by one channel.
            grown = grow_fan(grid, z, is_land, apex, mouth, float(record.get("volume_m3", 0.0)),
                             blocked=stop, adjacent=adjacent, at_least_one=True)
        cells = grown["cells"]
        heights = fan_heights(grid, z, is_land, cells, adjacent=adjacent) if cells else None
        if heights is None:
            if requested:
                why = grown.get("reason", "low")
                if why == "blocked" and fanned.reshape(-1)[mouth]:
                    why = "beside"
                requests[requested] = {
                    "built": False, "river_drainage_km2": round(float(record["drainage_km2"]), 1),
                    "reason": REFUSALS[why]}
            continue
        flat[cells] = heights
        is_land.reshape(-1)[cells] = True
        # Ground beside a fan is never filled by the next one: fans stay apart.
        ring = np.unique(adjacent[:, cells].ravel())
        stop.reshape(-1)[ring] = True
        fanned.reshape(-1)[ring] = True
        fanned.reshape(-1)[cells] = True
        fan_area = float(area[cells].sum())
        fans.append({
            "apex": apex, "mouth": mouth, "cells": [int(c) for c in cells],
            "approach": [int(c) for c in record.get("approach") or []],
            "area_km2": round(fan_area, 1),
            "volume_km3": round(grown["volume_m3"] / 1e9, 3),
            "sediment_mt_yr": round(float(record.get("sediment_mt_yr", 0.0)), 2),
            "drainage_km2": round(float(record["drainage_km2"]), 1),
            "reach_km": round(max(float(record["reach_km"]),
                                  max(_distance_km(grid, apex, c) for c in cells)), 2),
            "requested": requested,
            # Galloway's form and the shares of the sediment flux behind it.
            "form": shape["form"],
            "flux_shares": {key: shape[key] for key in DELTA_FORMS},
            "wave_height_m": round(forced["wave_height_m"], 2),
            "tidal_range_m": round(forced["tidal_range_m"], 2),
        })
        if requested:
            requests[requested] = {"built": True, "area_km2": round(fan_area, 1),
                                   "river_drainage_km2": round(float(record["drainage_km2"]), 1)}
    land_km2 = float(area[old_land.reshape(-1)].sum())
    added = float(sum(f["area_km2"] for f in fans))
    return {
        "elevation": z, "land": is_land, "fans": fans, "requests": requests,
        "estuaries": estuaries,
        "report": {
            "model": ("BQART load (Syvitski and Milliman 2007) less what lakes upstream "
                      "trap (Brune 1953), over the stillstand, half trapped; fans fill "
                      "the cheapest shelf water first, shaped by the river's, the waves' "
                      "and the tide's sediment flux (Galloway 1975; Nienhuis et al. 2020)"),
            "fans": len(fans), "area_km2": round(added, 1),
            "forms": {form: sum(f["form"] == form for f in fans) for form in DELTA_FORMS},
            "land_share_added": round(added / max(land_km2, 1e-9), 6),
            "requests": requests,
            # Tide-dominated mouths with no room for bars: estuaries, no delta.
            **({"estuaries": estuaries} if estuaries else {}),
            "deltas": [{key: value for key, value in fan.items() if key != "cells"}
                       for fan in fans],
        },
    }


# ---------------------------------------------------------------------------
# Distributaries
# ---------------------------------------------------------------------------

def _descend(start: int, heads: np.ndarray, sea: np.ndarray, member: set, banned: set,
             adjacent: np.ndarray, steps: np.ndarray) -> Optional[List[int]]:
    """The steepest way down from ``start`` over the fan to the sea, avoiding
    ``banned`` cells. Ends with the sea cell; None if it cannot get there."""
    path = [int(start)]
    cell = int(start)
    for _ in range(len(member) + 2):
        best, best_slope = -1, 0.0
        for k, other in enumerate(adjacent[:, cell]):
            other = int(other)
            if other == cell or other in banned or other in path:
                continue
            if not (sea[other] or other in member):
                continue
            drop = heads[cell] - heads[other]
            if drop <= 0:
                continue
            slope = drop / max(float(steps[k, cell]), 1e-9)
            if slope > best_slope:
                best, best_slope = other, slope
        if best < 0:
            return None
        path.append(best)
        if sea[best]:
            return path
        cell = best
    return None


def _length_km(path: Sequence[int], adjacent: np.ndarray, steps: np.ndarray) -> float:
    total = 0.0
    for a, b in zip(path[:-1], path[1:]):
        k = int(np.flatnonzero(adjacent[:, a] == b)[0])
        total += float(steps[k, a]) / 1000.0
    return total


def _arm_count(cells: int) -> int:
    return next(count for least, count in ARM_COUNTS if cells >= least)


def plan_distributaries(grid: Any, elev: np.ndarray, land: np.ndarray,
                        fans: Iterable[Mapping[str, Any]], *, sealed=None) -> Dict[str, Any]:
    """Split each built fan's river into a trunk and arms, with exact shares.

    Returns ``arms`` (one row per channel: the delta's index, the branch cell
    it leaves, its cells from the branch to the sea cell it enters, and its
    share of the water at the apex; the trunk first, leaving the apex) and
    the forced flow (``cells``, ``receiver_a``/``fraction_a``,
    ``receiver_b``/``fraction_b``) that carries those shares: every channel
    cell sends all its water on down its own channel, and each branch cell
    sends the arm its share of what reaches it. The river's last few cells
    before the apex (``approach``) keep sending it there.
    """
    from .surface_topology import neighbours, step_lengths_m
    adjacent = neighbours(grid)[:8]
    steps = step_lengths_m(grid, adjacent)[:8]
    land_flat = np.asarray(land, dtype=bool).reshape(-1)
    heads = np.where(land_flat, np.asarray(elev, dtype=float).reshape(-1), 0.0)
    sea = ~land_flat
    paved = None if sealed is None else np.asarray(sealed, dtype=bool).ravel()
    arms: List[Dict[str, Any]] = []
    forced: Dict[int, tuple] = {}
    for index, fan in enumerate(fans):
        apex = int(fan["apex"])
        member = {int(c) for c in fan["cells"]}
        if paved is not None:
            if paved[apex]:
                continue
            member = {cell for cell in member if not paved[cell]}
        if not land_flat[apex] or not member or not all(land_flat[c] for c in member):
            continue
        form = fan.get("form", "river")
        mouth = int(fan["mouth"])
        if (form == "tide" and sea[mouth]
                and mouth in set(int(n) for n in adjacent[:, apex])):
            # The river leaves by its open funnel, straight to the sea.
            trunk = [apex, mouth]
        else:
            first = mouth if mouth in member else None
            if first is None or heads[first] >= heads[apex]:
                lower = [c for c in member if c in set(int(n) for n in adjacent[:, apex])
                         and heads[c] < heads[apex]]
                if not lower:
                    continue
                first = min(lower, key=lambda c: heads[c])
            rest = _descend(first, heads, sea, member, {apex}, adjacent, steps)
            if rest is None:
                continue
            trunk = [apex] + rest
        # The river keeps the course it came to its apex by: the new ground
        # beside its last cells must not turn it aside to another shore.
        following = apex
        for cell in reversed([int(c) for c in fan.get("approach") or []]):
            if (not land_flat[cell] or (paved is not None and paved[cell])
                    or heads[cell] <= heads[following]
                    or following not in set(int(n) for n in adjacent[:, cell])):
                break
            forced[cell] = (following, 1.0, -1, 0.0)
            following = cell
        channels = [{"branch": apex, "cells": trunk}]
        used = set(trunk[:-1])
        ends = [trunk[-1]]

        def bearing(cell):
            east, north = _offset_km(grid, apex, cell)
            return math.degrees(math.atan2(east, north))

        def separation(cell):
            here = bearing(cell)
            return min(abs((here - bearing(end) + 180.0) % 360.0 - 180.0) for end in ends)

        branches = {apex: None}
        for _ in range(min(_arm_count(len(member)), ARMS_BY_FORM.get(form, 4)) - 1):
            best = None
            for branch in trunk[:-1]:
                if branch in branches and branches[branch] is not None:
                    continue
                for head in adjacent[:, branch]:
                    head = int(head)
                    if head not in member or head in used or heads[head] >= heads[branch]:
                        continue
                    path = _descend(head, heads, sea, member, used, adjacent, steps)
                    if path is None or path[-1] in ends:
                        continue
                    gap = separation(path[-1])
                    if gap < MIN_ARM_SEPARATION_DEG:
                        continue
                    if best is None or gap > best[0]:
                        best = (gap, branch, [branch] + path)
            if best is None:
                break
            _, branch, path = best
            branches[branch] = len(channels)
            channels.append({"branch": branch, "cells": path})
            used.update(path[1:-1])
            ends.append(path[-1])
        # Shares: steeper (shorter) ways to the sea take more; the trunk leads.
        position = {cell: k for k, cell in enumerate(trunk)}
        weights = []
        for k, channel in enumerate(channels):
            along = _length_km(trunk[:position[channel["branch"]] + 1], adjacent, steps)
            total = along + _length_km(channel["cells"], adjacent, steps)
            weights.append((TRUNK_WEIGHT if k == 0 else 1.0) / max(total, 1e-6))
        weights = np.asarray(weights)
        if len(weights) > 1 and weights[1:].max() >= weights[0]:
            weights[0] = weights[1:].max() * 1.1
        shares = weights / weights.sum()
        # Forced flow. Arms branch in trunk order; each takes its share of
        # the apex's water from what is still on the trunk at its branch.
        for k, channel in enumerate(channels):
            cells = channel["cells"]
            for a, b in zip(cells[1:-1], cells[2:]):
                forced[a] = (b, 1.0, -1, 0.0)
        remaining = 1.0
        for cell in trunk[:-1]:
            nxt = trunk[position[cell] + 1]
            arm = branches.get(cell)
            if arm is None:
                forced[cell] = (nxt, 1.0, -1, 0.0)
                continue
            take = float(shares[arm]) / remaining
            forced[cell] = (nxt, 1.0 - take, channels[arm]["cells"][1], take)
            remaining -= float(shares[arm])
        for k, channel in enumerate(channels):
            arms.append({"delta": index, "branch": int(channel["branch"]),
                         "cells": [int(c) for c in channel["cells"]],
                         "share": float(shares[k]), "trunk": k == 0})
    cells = np.array(sorted(forced), dtype=np.int64)
    rows = [forced[c] for c in cells]
    return {
        "arms": arms,
        "cells": cells,
        "receiver_a": np.array([r[0] for r in rows], dtype=np.int64),
        "fraction_a": np.array([r[1] for r in rows], dtype=float),
        "receiver_b": np.array([r[2] for r in rows], dtype=np.int64),
        "fraction_b": np.array([r[3] for r in rows], dtype=float),
    }


def check_distributaries(hydro: Any, routing: Mapping[str, Any], *, grid: Any = None,
                         elevation: Optional[np.ndarray] = None,
                         land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Independent check of a hydrology's delta arms on its own fields.

    Each arm must leave its delta's trunk (or the apex), step between
    neighbours strictly downhill on the delivered ground, and end in the sea;
    each delta's shares must sum to one; the routed split at every branch
    must send the arm its stated share; and the water reaching the sea down
    the arms must be at least all the water at the apex (the arms also
    gather their own rain), so none is lost at a split.
    """
    from .surface_topology import neighbours
    adjacent = neighbours(grid if grid is not None else hydro.g)[:8]
    land = np.asarray(hydro.land if land is None else land, dtype=bool).reshape(-1)
    elevation = hydro.elev if elevation is None else elevation
    heads = np.where(land, np.asarray(elevation, dtype=float).reshape(-1), 0.0)
    receiver_b = np.asarray(hydro.flow_receiver_b).reshape(-1)
    fraction_b = np.asarray(hydro.flow_fraction_b, dtype=float).reshape(-1)
    discharge = np.asarray(hydro.discharge_m3yr, dtype=float).reshape(-1)
    problems: List[Text] = []
    by_delta: Dict[int, List[Mapping[str, Any]]] = {}
    for arm in routing.get("arms") or []:
        by_delta.setdefault(int(arm["delta"]), []).append(arm)
    for delta, arms in by_delta.items():
        trunk = next((arm for arm in arms if arm.get("trunk")), None)
        if trunk is None:
            problems.append(Text("delta {delta} has no trunk", delta=delta))
            continue
        trunk_cells = [int(c) for c in trunk["cells"]]
        apex = trunk_cells[0]
        if not math.isclose(sum(float(arm["share"]) for arm in arms), 1.0, abs_tol=1e-9):
            problems.append(Text("delta {delta} shares do not sum to one", delta=delta))
        remaining = 1.0
        for arm in sorted(arms, key=lambda a: (not a.get("trunk"),
                                               trunk_cells.index(int(a["branch"]))
                                               if int(a["branch"]) in trunk_cells else -1)):
            cells = [int(c) for c in arm["cells"]]
            if int(arm["branch"]) not in trunk_cells[:-1]:
                problems.append(Text("delta {delta} arm leaves off its trunk", delta=delta))
                continue
            steps = list(zip(cells[:-1], cells[1:]))
            if not all(b in set(int(n) for n in adjacent[:, a]) for a, b in steps):
                problems.append(Text("delta {delta} arm skips a neighbour", delta=delta))
            if any(heads[b] >= heads[a] for a, b in steps):
                problems.append(Text("delta {delta} arm climbs", delta=delta))
            if land[cells[-1]] or not all(land[c] for c in cells[:-1]):
                problems.append(Text("delta {delta} arm does not end at the sea", delta=delta))
            if not arm.get("trunk"):
                branch = int(arm["branch"])
                expected = float(arm["share"]) / remaining
                if (receiver_b[branch] != cells[1]
                        or not math.isclose(fraction_b[branch], expected, rel_tol=1e-5)):
                    problems.append(Text("delta {delta} branch does not route the arm its share", delta=delta))
                remaining -= float(arm["share"])
        delivered = sum(discharge[int(arm["cells"][-2])] for arm in arms)
        if delivered < discharge[apex] * (1.0 - 1e-6):
            problems.append(Text("delta {delta} arms carry less water than its apex", delta=delta))
    return {"deltas": len(by_delta), "arms": sum(len(a) for a in by_delta.values()),
            "problems": problems}
