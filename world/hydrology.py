"""
Surface water: where it collects, which way it runs, and how it cuts.

Steps
  1. Inventory depressions with Priority-Flood and choose fill, breach, or
     preservation while retaining spill and parent-basin topology.
  2. Route D-infinity-style hillslope flow between two receivers, then collapse
     it into one convergent directed channel graph.
  3. Accumulate seasonal rain, snow/glacier melt, infiltration and baseflow.
  4. Solve preserved depressions as open, closed, saline, or seasonal lake
     nodes, with explicit inlets, water budgets, storage, and one open outlet.
  5. Derive river permanence, Strahler order, hydraulic dimensions, channel
     morphology, continuous geometry, and stream-power erosion.

Endorheic basins are kept separate: a basin whose outlet is above sea level and
whose inflow cannot balance evaporation becomes a salt pan rather than a lake.
"""

import math
from types import SimpleNamespace

import numpy as np

from .hydrography import LakeNode, condition_terrain
from .sphere import Grid

# D8 neighbour offsets, matching Grid.neighbors8 order (N,NE,E,SE,S,SW,W,NW)
D8_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])    # row delta (row 0 = north pole)
D8_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])    # col delta (col + = east)

CHANNEL_REGIME_NAMES = {
    0: "none", 1: "perennial", 2: "seasonal", 3: "ephemeral",
}
CHANNEL_MORPHOLOGY_IDS = {
    "none": 0,
    "confined": 1,
    "wandering": 2,
    "meandering": 3,
    "braided": 4,
    "anastomosing": 5,
}
#: What a channel's bed is made of (``channel_bed_id``).
CHANNEL_BED_IDS = {"none": 0, "gravel": 1, "sand": 2}
LAKE_REGIME_NAMES = {
    0: "none",
    1: "open",
    2: "closed_fresh",
    3: "closed_saline",
    4: "small_freshwater_lake",
    5: "seasonal_salt_pan",
}



# ---------------------------------------------------------------------------
# The erosion kernel, shared with the Erosion Lab
# ---------------------------------------------------------------------------

#: A single pass cannot punch through a mountain.
MAX_INCISION_PER_PASS_M = 260.0

#: Stream-power erodibility of one pass, for catchment area in km² and slope
#: in m/m (``E = K A^0.45 S``). 0.026 cut a fifth of a metre at most, so the
#: rivers shaped nothing; at 40 an upland river cuts about 10 m a pass and a
#: steep trunk river up to about 150 m
#: (docs/scientific-evidence/erosion-incision-2026-10-17).
STREAM_POWER_K = 40.0
STREAM_POWER_M = 0.45
#: The catchment whose cut ``stream_power_area_exponent`` leaves where it
#: is. A larger exponent asks more of the rivers past it and less of the
#: streams under it, so it shapes how much more a great river carves than a
#: brook without also turning every river's cut up or down, which is
#: ``fluvial_erosion_scale``'s job. 10,000 km² is about the smallest river
#: the maps draw (``river_threshold_km2``).
STREAM_POWER_PIVOT_KM2 = 10000.0
#: The most hillslope wear one pass may ask for, as a multiple of the
#: default: ``hillslope_diffusion_scale``'s own ceiling. Past it the
#: smoothing overshoots, and a ridge flips into a trench.
HILLSLOPE_WEAR_CEILING = 4.0

#: Floodplain build-up where a large river has run out of gradient.
FLOODPLAIN_DEPOSITION_M = 12.0
FLOODPLAIN_MAX_SLOPE = 0.004
FLOODPLAIN_MIN_DRAINAGE_KM2 = 20000.0
# Cell-count floors under the physical km2 thresholds so a coarse grid never
# calls every rainy cell a river (see trace_rivers).
CHANNEL_MIN_CELLS = 5.0
MAJOR_CHANNEL_MIN_CELLS = 24.0
#: Ground at or above this infiltrability (substrate permeability times
#: ``runoff_infiltration_scale``) sends ``groundwater_baseflow_fraction`` of
#: the water draining through its soil to the groundwater; tighter ground
#: sends less, and the rest reaches the rivers as interflow. Near Earth's
#: share: recharge about a third of runoff (Döll and Fiedler 2008).
RECHARGE_INFILTRABILITY = 0.3


def channel_continuity(river_flat: np.ndarray, down: np.ndarray,
                       order: np.ndarray, allowed: np.ndarray,
                       regime_flat: np.ndarray):
    """A channel, once begun, runs to the sea: continuity along the tree.

    The convergence test decides where a channel *starts*.  It must not also
    decide where one stops: a long trunk crossing a plain with few
    tributaries gathers path faster than area, and without this pass its
    ratio could dip below the minimum mid-course and cut one river into
    several.  Every cell downstream of a channel cell along the single
    receiver graph is therefore a channel too, until the flow leaves the
    ``allowed`` cells (sea, lakes, excluded cells, terminal sinks).  Cells
    added this way inherit the regime of the channel that reaches them.

    ``order`` visits contributors before receivers, so one pass suffices.
    Returns ``(river_flat, regime_flat)`` as new arrays.
    """
    river = np.asarray(river_flat, dtype=bool).copy()
    regime = np.asarray(regime_flat).copy()
    down = np.asarray(down, dtype=np.int64)
    allowed = np.asarray(allowed, dtype=bool)
    for idx in order:
        if not river[idx]:
            continue
        destination = int(down[idx])
        if destination < 0 or not allowed[destination]:
            continue
        if not river[destination]:
            river[destination] = True
            regime[destination] = regime[idx]
        elif regime[destination] == 0:
            regime[destination] = regime[idx]
    return river, regime


def channel_tree(down: np.ndarray, order: np.ndarray, land_flat: np.ndarray,
                 sink_flat: np.ndarray, area_flat: np.ndarray):
    """Accumulate area along the single-receiver channel tree.

    D-infinity spreads hillslope runoff across every downslope cell, which is
    right for gathering water but wrong for deciding where a channel is: on a
    plain below a range every cell inherits a slice of the whole mountain's
    area, passes the drainage threshold, and the lowland draws as a solid
    sheet.  A channel is a tree: each cell hands its whole catchment to the
    one receiver the thalweg chose.  This walks that tree once, in the same
    contributor-before-receiver ``order`` ``accumulate`` uses, and also
    measures the longest upstream path so a caller can tell convergent flow
    (many contributing cells per cell of path) from sheet flow (about one).

    Returns ``(tree_area, path_cells)``.
    """
    down = np.asarray(down, dtype=np.int64)
    land = np.asarray(land_flat, dtype=bool)
    sink = np.asarray(sink_flat, dtype=bool)
    # Walked as Python's own numbers, the same float64 sums: one array
    # element at a time NumPy boxes each value it hands over.
    tree = np.where(land, np.asarray(area_flat, dtype=float), 0.0).tolist()
    path = [1] * down.size
    order = np.asarray(order, dtype=np.int64)
    order = order[land[order] & ~sink[order] & (down[order] >= 0)]
    for idx, destination in zip(order.tolist(), down[order].tolist()):
        tree[destination] += tree[idx]
        if path[destination] <= path[idx]:
            path[destination] = path[idx] + 1
    return np.array(tree, dtype=float), np.array(path, dtype=np.int32)


def catchment_top(down, order, land_flat, height_flat, trap_flat):
    """The highest ground draining to each cell along the channel tree. A
    trap (a lake) keeps what reaches it: nothing above it is passed on."""
    down = np.asarray(down, dtype=np.int64)
    land = np.asarray(land_flat, dtype=bool)
    trap = np.asarray(trap_flat, dtype=bool)
    top = np.where(land, np.asarray(height_flat, dtype=float), -np.inf).tolist()
    order = np.asarray(order, dtype=np.int64)
    order = order[land[order] & ~trap[order] & (down[order] >= 0)]
    for idx, destination in zip(order.tolist(), down[order].tolist()):
        if top[idx] > top[destination]:
            top[destination] = top[idx]
    return np.array(top, dtype=float)


#: Braiding (van den Berg 1995): a reach braids where its potential specific
#: stream power, rho g Qbf S / W with the reference width W = a sqrt(Qbf)
#: (a = 4.7 on sand, 3.0 on gravel), passes 0.9 D50^0.42 kW/m² for its bed
#: (D50 in m). Fine gravel, or medium sand.
BED_D50_M = {"gravel": 0.010, "sand": 0.0003}
BED_WIDTH_COEFFICIENT = {"gravel": 3.0, "sand": 4.7}
#: A gravel bed holds where its bankfull flood keeps the gravel just moving:
#: Shields stress about 1.2 times the critical 0.047 (Parker 1978). Where the
#: flood falls below that the gravel stops and the bed turns to sand, which
#: is the gravel-sand transition.
GRAVEL_BANKFULL_SHIELDS = 1.2 * 0.047
SUBMERGED_SPECIFIC_GRAVITY = 1.65
#: A reach's own grain (``bed_grain_m``): a river's bed is the grain its
#: bankfull flood keeps just moving, D50 = h S / (1.65 tau*), with tau* the
#: bankfull Shields stress of its class: 1.2 x 0.047 on gravel (Parker 1978),
#: about 1.9 on sand, whose beds stay in motion (Wilkerson & Parker 2011). As
#: the slope eases downstream the grain fines: cobbles in the hills to fine
#: gravel at the gravel-sand transition, then sand from coarse to fine (the
#: lower Mississippi's 0.2-0.3 mm). Bounded to the class.
SAND_BANKFULL_SHIELDS = 1.9
BED_GRAIN_RANGE_M = {"gravel": (BED_D50_M["gravel"], 0.256), "sand": (0.0001, 0.002)}
#: A catchment with less relief above the reach than this has no slope steep
#: enough to shed gravel into its channels (Sklar et al. 2017): its bed is the
#: sand and silt the ground weathers to.
SAND_SUPPLY_RELIEF_M = 300.0
#: Suspended sediment, kg per m³ of mean flow, that braids a reach at the
#: default ``channel_braiding_threshold`` (0.62). The Brahmaputra and the Ganges
#: carry about 1, the Mississippi about 0.7 (it meanders), the Amazon 0.2.
BRAID_CONCENTRATION_KG_M3 = 1.0
#: The load comes with the flood: on a sediment rating curve Qs ~ Q^b the
#: flood season's concentration is the year's times (peak / mean)^(b - 1).
#: b of 1 to 2 is usual (Syvitski et al. 2000); 1.5 here. The 1 kg/m³ above
#: is the Brahmaputra's, whose wettest season carries about twice its mean.
FLOOD_RATING_EXPONENT = 1.5
FLOOD_REFERENCE_VARIABILITY = 2.0
#: A meandering reach's sinuosity grows from the steepest slope a reach
#: meanders on to a near-level plain, and from a stream to a big river
#: (``meandering_sinuosity``): slopes in m/m, flows in m3/s.
MEANDER_MAX_SLOPE = 0.0035
MEANDER_LEVEL_SLOPE = 0.00005
MEANDER_SMALL_M3S = 30.0
MEANDER_LARGE_M3S = 3000.0


def braiding_concentration(threshold):
    """The sediment concentration (kg/m³) that braids a reach for a setting
    of ``channel_braiding_threshold``: 1 kg/m³ at 0.62, ten times less or
    more for every third of the range below or above it."""
    return BRAID_CONCENTRATION_KG_M3 * 10.0 ** (3.0 * (float(threshold) - 0.62))


def flood_concentration(concentration, variability):
    """The year's concentration (kg/m³) as the flood season carries it: more
    for a flashy river, less for a steady one."""
    return float(concentration) * (
        max(float(variability), 0.0) / FLOOD_REFERENCE_VARIABILITY) ** (FLOOD_RATING_EXPONENT - 1.0)


def channel_bed(gradient, bankfull_depth_m, relief_above_m):
    """``"sand"`` or ``"gravel"``: sand where the catchment sheds no gravel or
    the bankfull flood cannot keep fine gravel moving."""
    if float(relief_above_m) < SAND_SUPPLY_RELIEF_M:
        return "sand"
    shields = (max(float(bankfull_depth_m), 0.0) * max(float(gradient), 0.0)
               / (SUBMERGED_SPECIFIC_GRAVITY * BED_D50_M["gravel"]))
    return "gravel" if shields >= GRAVEL_BANKFULL_SHIELDS else "sand"


def bed_grain_m(gradient, bankfull_depth_m, bed):
    """The reach's bed grain, D50 in metres: what its bankfull flood keeps
    just moving on its class's bed, within that class's range."""
    shields = GRAVEL_BANKFULL_SHIELDS if bed == "gravel" else SAND_BANKFULL_SHIELDS
    low, high = BED_GRAIN_RANGE_M[bed]
    grain = (max(float(bankfull_depth_m), 0.0) * max(float(gradient), 0.0)
             / (SUBMERGED_SPECIFIC_GRAVITY * shields))
    return float(min(max(grain, low), high))


def braiding_gradient(bankfull_m3s, bed="gravel"):
    """The least channel gradient at which a reach of this bankfull flow
    braids on its bed (van den Berg 1995). It reads the class's reference
    grain, not the reach's own (``bed_grain_m``): the grid's cell-scale
    gradients are gentler than a reach's own, and the reference grain is what
    the braided share was measured against (packet
    docs/scientific-evidence/terrain-limits-2026-11-10)."""
    power = 9.81 / BED_WIDTH_COEFFICIENT[bed]
    return (0.9 * BED_D50_M[bed] ** 0.42
            / (power * math.sqrt(max(float(bankfull_m3s), 0.01))))


def meandering_sinuosity(slope, mean_m3s, confinement, maturity):
    """A meandering reach's sinuosity, from its slope and its water.

    Sinuosity rises as the valley flattens and the river grows (Schumm
    1963; Leopold and Wolman 1957): a small stream on a gentle slope bends
    a little (1.15), a big river on a near-level plain winds 1.5 to 2.0
    (the lower Mississippi, the Murray, the Ob). The flattening is counted
    on a log scale from 3.5 m/km (where a reach stops meandering) to
    0.05 m/km, the size from 30 to 3,000 m3/s; an unconfined valley and an
    old landscape let the bends grow fully.
    """
    low = float(np.clip(math.log(MEANDER_MAX_SLOPE / max(float(slope), 1e-9))
                        / math.log(MEANDER_MAX_SLOPE / MEANDER_LEVEL_SLOPE), 0.0, 1.0))
    size = float(np.clip(math.log(max(float(mean_m3s), 1e-9) / MEANDER_SMALL_M3S)
                         / math.log(MEANDER_LARGE_M3S / MEANDER_SMALL_M3S), 0.0, 1.0))
    room = float(np.clip(1.0 - float(confinement), 0.0, 1.0))
    return 1.15 + 0.85 * low * size * room * (0.6 + 0.4 * float(maturity))


def _reach_median(sample):
    """nanmedian on short, 1-D channel samples, usually one or two cells.

    Keep long reaches and missing observations on NumPy's general path.
    Sorting a tiny vector avoids setting up a nan-reduction and a partition
    for each measurement at each junction.
    """
    n = sample.size
    if n == 1:
        return float(sample[0])
    if 1 < n <= 32:
        ordered = np.sort(sample)
        if not np.isnan(ordered[-1]):
            mid = n // 2
            if n % 2:
                return float(ordered[mid])
            return (float(ordered[mid - 1]) + float(ordered[mid])) / 2
    return float(np.nanmedian(sample))


def own_paths(reaches):
    """Each reach's own cells, by id: its path without the confluence it ends
    at, and a delta arm's without the trunk's branch cell it leaves from.

    A reach runs from junction to junction, so its last cell is the next
    reach's first, where the water of every reach meeting there has already
    joined: measured there, a tributary would carry the trunk's flow. A reach
    that ends anywhere else (a mouth, a lake shore, the edge of built ground)
    keeps its last cell."""
    paths = {int(reach["id"]): np.asarray(reach["path"], dtype=np.int64).reshape(-1)
             for reach in reaches}
    starts, ends = {}, {}
    for rid, path in paths.items():
        if path.size:
            starts.setdefault(int(path[0]), set()).add(rid)
            ends[int(path[-1])] = ends.get(int(path[-1]), 0) + 1
    own = {}
    for reach in reaches:
        rid = int(reach["id"])
        path = paths[rid]
        end = int(path[-1]) if path.size else -1
        if reach.get("distributary_of") is not None and path.size > 1:
            path = path[1:]
        if path.size > 1 and (starts.get(end, set()) - {rid} or ends.get(end, 0) > 1):
            path = path[:-1]
        own[rid] = path
    return own


def upstream_catchment(reaches, elevation, temperature, ice):
    """For each reach id: the highest channel ground above its lower end (m),
    the mean temperature and the mean ice cover of the channel cells feeding
    it, along the reach graph. A lake on the way traps what comes down to it
    (BQART's trapping term), so the walk stops at a lake. Each cell counts
    once, in the reach it belongs to (``own_paths``)."""
    by_id = {int(reach["id"]): reach for reach in reaches}
    own = own_paths(reaches)
    out = {}
    for start in by_id:
        if start in out:
            continue
        stack = [(start, False)]
        while stack:
            rid, ready = stack.pop()
            if rid in out:
                continue
            upstream = [int(u) for u in by_id[rid]["upstream_reaches"] if int(u) in by_id]
            if not ready:
                stack.append((rid, True))
                stack.extend((u, False) for u in upstream if u not in out)
                continue
            cells = own[rid]
            top = float(np.max(elevation[cells]))
            heat = float(np.sum(temperature[cells]))
            cover = float(np.sum(ice[cells]))
            count = int(cells.size)
            for u in upstream:
                u_top, u_heat, u_cover, u_count = out[u]
                top = max(top, u_top)
                heat += u_heat
                cover += u_cover
                count += u_count
            out[rid] = (top, heat, cover, count)
    return {rid: {"relief_m": max(top, 0.0), "temperature_c": heat / max(count, 1),
                  "ice_share": cover / max(count, 1)}
            for rid, (top, heat, cover, count) in out.items()}


def strahler_orders(reaches, lake_links=None):
    """Strahler order of every reach, and of every river-fed lake.

    Evaluated on the reach DAG with each river-fed open lake as a node in it:
    a lake orders like a confluence of the reaches and lakes flowing into it,
    and the reach its water next enters counts the lake as one more
    tributary.  Two third-order rivers meeting in a lake leave it as a
    fourth-order river, as they would meeting at a junction; one third-order
    river passing through leaves it third-order.  ``lake_links`` is what
    ``Hydrology._link_reaches_through_lakes`` returns; without it the lakes
    play no part.  Returns ``(orders, lake_orders)``.
    """
    links = lake_links or {}
    lake_inflow = links.get("inflow", {})
    upstream_lakes = links.get("upstream_lakes", {})
    source_lakes = {}
    for lake, target in links.get("outlet_reach", {}).items():
        source_lakes.setdefault(int(target), []).append(int(lake))
    lake_ids = sorted(set(lake_inflow) | set(upstream_lakes)
                      | set(links.get("outlet_reach", {}))
                      | set(links.get("downstream_lake", {})))
    lake_order = {lake: 0 for lake in lake_ids}

    def strahler(incoming):
        maximum = max(incoming)
        return maximum + 1 if incoming.count(maximum) >= 2 else maximum

    orders = [0] * len(reaches)
    # A river through a town's culverts reaches the channel below it
    # as it would at a junction (world/built_ground.link_culverts).
    feeders = [(int(reach["id"]),
                [int(value) for value in reach["upstream_reaches"]]
                + [int(value) for value in reach.get("culvert_inflow_reaches", ())],
                source_lakes.get(int(reach["id"]), []))
               for reach in reaches]
    for _ in range(len(reaches) + len(lake_ids) + 1):
        changed = False
        for lake in lake_ids:
            incoming = ([orders[value] for value in lake_inflow.get(lake, [])]
                        + [lake_order[value] for value in upstream_lakes.get(lake, [])])
            if not incoming or any(value == 0 for value in incoming):
                continue
            value = strahler(incoming)
            if lake_order[lake] != value:
                lake_order[lake] = value
                changed = True
        for rid, upstream, lakes in feeders:
            if not upstream and not lakes:
                value = 1
            else:
                incoming = ([orders[value] for value in upstream]
                            + [lake_order[value] for value in lakes])
                if any(value == 0 for value in incoming):
                    continue
                value = strahler(incoming)
            if orders[rid] != value:
                orders[rid] = value
                changed = True
        if not changed:
            break
    return np.array(orders, dtype=np.int16), {int(lake): int(value)
                    for lake, value in lake_order.items() if value}


def stream_power_surface(grid, elevation, land, drainage_km2, max_slope, K, receiver=None,
                         m=STREAM_POWER_M):
    """The ground after one pass of ``E = K A^m S``, solved implicitly.

    Each land cell with a descent is cut toward its steepest neighbour (the
    one ``max_slope`` measures), or toward ``receiver`` where that neighbour
    is given and lower (the channel the erosion routing's larger stream takes,
    world/erosion_flow.erosion_routing), solved from the sea and the pits upstream:
    ``z' = (z + F z'_receiver) / (1 + F)`` with ``F = K A^m / L`` (Braun &
    Willett 2013). However large ``K`` is, no cell is cut below the cell it
    drains to, so the law opens no hollow and a canyon cannot run away; the
    cut is still at most ``MAX_INCISION_PER_PASS_M``. A cell that drains to
    the sea is cut toward the datum, not the sea floor. Cells with no
    descent (pits, flats, the sea) keep their height. An exponent ``m``
    other than ``STREAM_POWER_M`` pivots on ``STREAM_POWER_PIVOT_KM2``: a
    river of that catchment cuts as it would at the default.
    """
    z = np.asarray(elevation, dtype=float)
    flat = z.ravel()
    land_flat = np.asarray(land, dtype=bool).ravel()
    count = flat.size
    cells = np.arange(count)
    index = grid.neighbors8(cells.reshape(z.shape)).reshape(8, -1)
    down = cells.copy()
    length = np.ones(count)
    steepest = np.zeros(count)
    given = None if receiver is None else np.asarray(receiver, dtype=np.int64).ravel()
    chosen = np.zeros(count, dtype=bool)
    given_length = np.ones(count)
    for k in range(8):
        dx = (0, 1, 1, 1, 0, -1, -1, -1)[k]
        dy = (-1, -1, 0, 1, 1, 1, 0, -1)[k]
        # The stencil `maximum_descent` measures the slope on.
        step = np.broadcast_to(np.maximum(
            np.hypot(dx * grid.dlon_km, dy * grid.dlat_km) * 1000., 1e-9), z.shape).ravel()
        slope = (flat - flat[index[k]]) / step
        better = slope > steepest
        steepest = np.where(better, slope, steepest)
        down = np.where(better, index[k], down)
        length = np.where(better, step, length)
        if given is not None:
            # The given channel where it descends, at its own step.
            taken = (given == index[k]) & (slope > 0.0)
            chosen |= taken
            given_length = np.where(taken, step, given_length)
    receiver = down if given is None else np.where(chosen, given, down)
    length = length if given is None else np.where(chosen, given_length, length)
    active = (land_flat & (receiver != cells)
              & (np.asarray(max_slope, dtype=float).ravel() > 0.0) & (K > 0.0))
    receiver = np.where(active, receiver, cells)
    if not active.any():
        return z.copy()
    out = np.where(land_flat, flat, np.maximum(flat, 0.0))
    # Hops to the cell's base (the sea, a pit or a flat), by pointer jumping;
    # each hop's cells are then solved together, base first.
    hops = active.astype(np.int64)
    onward = receiver.copy()
    while True:
        further = onward[onward]
        if np.array_equal(further, onward):
            break
        hops = hops + hops[onward]
        onward = further
    # At the default exponent the pivot's power is 1.0 exactly.
    F = np.where(active, K * (np.asarray(drainage_km2, dtype=float).ravel() ** m
                              * STREAM_POWER_PIVOT_KM2 ** (STREAM_POWER_M - m)) / length,
                 0.0)
    order = np.argsort(hops, kind="stable")
    bounds = np.searchsorted(hops[order], np.arange(int(hops.max()) + 2))
    for hop in range(1, int(hops.max()) + 1):
        group = order[bounds[hop]:bounds[hop + 1]]
        solved = (flat[group] + F[group] * out[receiver[group]]) / (1.0 + F[group])
        out[group] = np.maximum(solved, flat[group] - MAX_INCISION_PER_PASS_M)
    return np.where(land_flat, out, flat).reshape(z.shape)


def erosion_increment(grid, elevation, land, drainage_km2, max_slope, cfg, *,
                      strength=1.0, area_scale=1.0, receiver=None):
    """One erosion pass, and what each of its three terms moved.

    E = K * A^m * S for the channel (solved implicitly down the steepest
    descent, or down ``receiver`` where it is given,
    :func:`stream_power_surface`), Laplacian smoothing for the slope, and
    a flat build-up where a big river has lost its gradient. Returned as parts
    rather than only as a new surface, because the Erosion Lab's whole job is
    to show which of the three did what — and because the parts are what make
    the mass imbalance measurable instead of merely admitted.
    """
    z = np.asarray(elevation, dtype=float)
    A = np.maximum(drainage_km2, 1.0)
    S = np.maximum(max_slope, 0.0)

    K = (STREAM_POWER_K * strength * cfg.erosion_strength
         * getattr(cfg, "fluvial_erosion_scale", 1.0))
    m = float(getattr(cfg, "stream_power_area_exponent", STREAM_POWER_M))
    incision = z - stream_power_surface(grid, z, land, A, S, K, receiver, m=m)

    # Hillslope diffusion moves material off steep faces into the valleys.
    # ``erosion_strength`` is the rate the whole land wears at, so it scales
    # this as well as the rivers' cut.
    diff = (grid.smooth(z, passes=1, weight=1.0) - z)
    diff = np.where(land, diff * 0.22 * np.clip(S * 40.0, 0.0, 1.0), 0.0)
    diff = diff * min(getattr(cfg, "hillslope_diffusion_scale", 1.0) * cfg.erosion_strength,
                      HILLSLOPE_WEAR_CEILING)

    # `area_scale` exists for the Erosion Lab, which runs this kernel on a
    # coarsened copy of a world. The floodplain test is an absolute catchment
    # area, so on cells sixteen times larger it fires almost everywhere and
    # the bench builds four million cubic kilometres of floodplain that the
    # real run never would. Scaling the threshold by the cell-area ratio makes
    # the bench a scale model rather than a different model. The simulation
    # itself passes 1.0 and is untouched.
    floodplain_minimum = FLOODPLAIN_MIN_DRAINAGE_KM2 * float(area_scale)
    deposition = np.where(
        land & (S < FLOODPLAIN_MAX_SLOPE) & (A > floodplain_minimum),
        FLOODPLAIN_DEPOSITION_M, 0.0)

    out = z - incision + diff + deposition
    # Land stays above the datum, except a hollow already below it: that is
    # land only because the sea cannot reach it (world/sea_basins.py), and
    # lifting it would fill in the lake it holds.
    out = np.maximum(out, np.where(land & (z > 0.0), 1.0, out))
    return {"elevation": out, "incision": incision, "diffusion": diff,
            "deposition": deposition}


def shield_scale(tectonics, land) -> float:
    """The shields' share of the continental crust the rock's permeability
    is scaled by (:meth:`Hydrology._substrate_permeability`)."""
    continental = np.asarray(getattr(tectonics, "continental_mask", land), dtype=bool)
    craton = np.asarray(tectonics.craton_field)
    crust = continental if continental.any() else land
    return np.nanpercentile(np.maximum(craton[crust], 0.0), 85) if crust.any() else 1.0


class SourceMemo:
    """One build's climate-only source planes, for its next settle on the
    same climate (PERF-S7c, ``Hydrology._climate_planes``).

    It keeps one entry, keyed on the very objects it was drawn from (the
    climate, land, ice, configuration and annual fields): any other object
    misses. Only a build that knows nothing changes those objects in place
    between two settles gives one out (world/override.py: the second outlet
    pass and the final routing).
    """

    def __init__(self):
        self._key = None
        self._planes = None

    def take(self, key):
        """The planes drawn from exactly these objects, given up: one later
        settle reads them, and they are not held past it."""
        held = self._key
        if held is None or len(held) != len(key) or any(a is not b for a, b in zip(held, key)):
            return None
        planes = self._planes
        self._key = self._planes = None
        return planes

    def put(self, key, planes):
        self._key, self._planes = key, planes


class Hydrology:
    def __init__(self, grid: Grid, cfg, elevation, land, precip_mm, temp_c,
                 climate=None, glaciation=None, tectonics=None, terrain_protection=None,
                 sealed=None):
        self.terrain_protection = terrain_protection
        # Built-over ground sends liquid into drains with no infiltration or
        # vegetation losses, less a fixed urban loss. External rivers follow
        # the natural banks. Storm drains carry only local liquid to their
        # outlets (world/drain_outfalls.py).
        self.sealed = (None if sealed is None
                       else np.asarray(sealed, dtype=bool) & np.asarray(land, dtype=bool))
        if self.sealed is not None and self.sealed.any():
            self.sealed_runoff_schema = 1
            self.channel_exclusion_mask = self.sealed.copy()
        self.g = grid
        self.cfg = cfg
        self.elev = elevation.astype(np.float64)
        self.land = land
        self.precip = precip_mm
        self.temp = temp_c
        self.climate = climate
        self.glaciation = glaciation
        self.tectonics = tectonics

    #: Whether the rivers traced here get the courses the maps draw
    #: (world/river_course.py). A routing read only for its mouths and
    #: channels (the deltas, the drowned coasts) sets it False on itself:
    #: nothing it hands on is drawn, and on a Full world the courses take
    #: longer than the routing itself.
    draw_courses = True
    #: The courses an earlier build drew (world/river_course.CourseMemo),
    #: given back for the reaches whose ground did not change.
    course_memo = None

    # ------------------------------------------------------------------

    def fill_depressions(self):
        """Inventory remaining basins and their Priority-Flood potential.

        Real terrain repair is separate; eligibility alone never removes a
        basin or establishes a physical dry channel through its obstruction.
        The filled potential is an inventory, not the water routing surface:
        ``classify_water`` replaces ``routing_elevation`` with the settled
        water surface (ground, or lake level over standing water).
        """
        conditioned = condition_terrain(
            self.g, self.cfg, self.elev, self.land)
        self.conditioning = conditioned
        self.filled = conditioned.filled_elevation
        self.routing_elevation = conditioned.routing_elevation
        self.lake_depth = conditioned.depression_depth
        self.depression_depth = conditioned.depression_depth
        self.depression_id = conditioned.depression_id
        self.flood_parent = conditioned.flood_parent
        self.flat_distance = conditioned.flat_distance
        self.depression_basins = list(conditioned.basins)
        self.conditioning_diagnostics = dict(conditioned.diagnostics)
        return self.filled

    # ------------------------------------------------------------------

    def flow_directions(self):
        """Actual-ground slope and native step lengths.

        Water is routed by ``classify_water`` on the actual ground and the
        settled lake surfaces (lake routing model 2). Erosion, infiltration
        and every ground consumer use this maximum positive descent in m/m.
        """
        g = self.g
        # Physical step length differs N-S vs E-W and with latitude.
        # Native cell widths vary only by latitude. Do not allocate eight
        # full world planes on every pass over the same rows.
        widths = np.broadcast_to(g.dlon_km, self.land.shape)
        if np.array_equal(widths, np.broadcast_to(widths[:, :1], widths.shape)):
            widths = widths[:, :1]
        step = np.hypot(D8_DX[:, None, None] * widths, D8_DY[:, None, None] * g.dlat_km)
        self.step_len = np.broadcast_to(step, (8,) + self.land.shape)
        from .terrain_metrics import maximum_descent, MODEL_VERSION
        prior = getattr(self, "local_descent", None)
        if prior is None:
            self.max_slope = maximum_descent(g, self.elev)
        else:
            from .terrain_updates import descent
            self.max_slope = descent(g, self.elev, *prior)
        self.terrain_slope_m_m = self.max_slope
        self.terrain_slope_model_version = MODEL_VERSION
        return self.max_slope

    def _prepare_sources(self):
        """Seasonal runoff and direct liquid input, before any routing."""
        # A local rebuild's saved world, drawn ahead (world/local_sources.py):
        # the same numbers, drawn again only where an input differs.
        saved = getattr(self, "saved_sources", None)
        laid = None if saved is None else saved.laid_on(self)
        runoff, names, weights = laid if laid is not None else self._seasonal_runoff()
        self.discharge_season_names = tuple(names)
        self.discharge_season_weights = np.asarray(weights, dtype=float)
        return runoff

    def _substrate_permeability(self):
        """Pre-soil infiltration capacity from geology and glacial legacy."""

        L = self.land
        slope = np.asarray(self.max_slope, dtype=float)
        permeability = np.full(L.shape, 0.40, dtype=float)
        tectonics = self.tectonics
        if tectonics is not None:
            continental = np.asarray(
                getattr(tectonics, "continental_mask", L), dtype=bool)
            permeability += np.where(continental, -0.03, 0.08)
            craton = getattr(tectonics, "craton_field", None)
            if isinstance(craton, np.ndarray) and craton.shape == L.shape:
                # Scaled by the shields of the continental crust, which no
                # sculpt moves. Read over the land, the percentile moved with
                # every coast an edit flooded or raised, and with it the
                # water of the whole planet: each local rebuild held the
                # last one's land, so far rivers and canopy drifted in the
                # seventh figure and no atlas plate away from an edit was
                # kept (world/stage_checkpoint.py ``plate_reach_digest``).
                # A crop of the world (world/local_crop.py) is given the
                # world's own scale.
                scale = getattr(self, "shield_scale", None)
                if scale is None:
                    scale = shield_scale(tectonics, L)
                shield = np.clip(np.maximum(craton, 0.0) / max(scale, 1.0), 0.0, 1.0)
                permeability -= 0.15 * shield
            boundary = getattr(tectonics, "btype", None)
            if isinstance(boundary, np.ndarray) and boundary.shape == L.shape:
                # Rifted, volcanic and fractured boundary rocks admit more deep
                # drainage than intact continental interiors.
                permeability += 0.13 * np.isin(boundary, (3, 4, 5))

        glaciation = self.glaciation
        if glaciation is not None:
            deposition = np.asarray(
                getattr(glaciation, "deposition_m", np.zeros(L.shape)), dtype=float)
            erosion = np.asarray(
                getattr(glaciation, "erosion_m", np.zeros(L.shape)), dtype=float)
            permeability -= 0.22 * np.clip(deposition / max(
                float(getattr(self.cfg, "glacial_max_deposition_m", 75.0)), 1.0), 0, 1)
            permeability -= 0.08 * np.clip(erosion / max(
                float(getattr(self.cfg, "glacial_max_erosion_m", 185.0)), 1.0), 0, 1)

        # Water runs off steep ground before it can enter even permeable rock.
        permeability *= 1.0 - 0.62 * np.clip(slope / 0.08, 0.0, 1.0)
        permeability = np.where(L, np.clip(permeability, 0.03, 0.82), 0.0)
        if getattr(self, 'sealed_runoff_schema', None) == 1:
            permeability = np.where(self.sealed, 0., permeability)
        self.substrate_permeability = permeability
        return permeability

    def _climate_planes(self):
        """The sources' planes that read only the climate, the land and the ice.

        A build's last two settles (the second outlet pass and the final
        routing) share one climate and one land on ground that differs only
        by the second pass's cuts; with a :class:`SourceMemo` from the build
        (world/override.py) the second reads the first's planes instead of
        drawing them again (PERF-S7c). They are the same numbers either way.
        """
        memo = getattr(self, "source_memo", None)
        key = (self.climate, self.land, self.glaciation, self.cfg, self.precip, self.temp)
        if memo is not None:
            held = memo.take(key)
            if held is not None:
                return held
        cfg = self.cfg
        climate = self.climate
        if climate is not None and getattr(climate, "seasons", None):
            names = tuple(climate.seasons.keys())
            precip = np.stack([
                np.asarray(climate.seasons[name]["precip_mm"], dtype=float)
                for name in names])
            temperature = np.stack([
                np.asarray(climate.seasons[name]["temperature"], dtype=float)
                for name in names])
            weights = np.asarray(
                getattr(climate, "season_weights", np.full(len(names), 1.0 / len(names))),
                dtype=float)
            weights = weights / max(float(weights.sum()), 1e-9)
        else:
            names = ("annual",)
            precip = np.asarray(self.precip, dtype=float)[None, :, :]
            temperature = np.asarray(self.temp, dtype=float)[None, :, :]
            weights = np.array([1.0], dtype=float)
        cold = np.clip((-np.asarray(self.temp, dtype=float) - 1.0) / 12.0, 0.0, 1.0)
        from .soil_water import canopy_interception, _inputs as soil_inputs
        interception = canopy_interception(cfg, self.precip, self.temp)
        glacial_intensity = np.asarray(
            getattr(self.glaciation, "intensity", np.zeros(self.land.shape)),
            dtype=float)
        from .snow_reflection import seasonal_reflection
        from .soil_water import partition_snow
        # The soil, the rivers and the lakes share one snow year. Compute
        # it once, in the same season-by-land-cell order soil_inputs reads.
        land = np.asarray(self.land, dtype=bool)
        rain, snow, snowfall, capacity = partition_snow(
            cfg, precip[:, land], temperature[:, land], weights)

        def on_land(values):
            out = np.zeros((*values.shape[:-1], *land.shape), dtype=values.dtype)
            out[..., land] = values
            return out

        reflection = on_land(seasonal_reflection(snowfall, capacity, snow.initial_storage_mm))
        del snowfall, capacity
        liquid = on_land(rain + snow.melt_mm)
        glacier = np.stack([
            float(cfg.glacier_melt_mm_yr) * glacial_intensity
            * np.clip((temperature[index] + 5.0) / 15.0, 0.0, 1.0) * weight
            for index, weight in enumerate(weights)])
        seasons_climate = climate if climate is not None and getattr(climate, "seasons", None) \
            else SimpleNamespace(seasons={"annual": {"precip_mm": precip[0],
                                                     "temperature": temperature[0]}},
                                 season_weights=weights)
        planes = SimpleNamespace(
            names=names, shape=precip.shape, weights=weights,
            permafrost=np.where(self.land, cold, 0.0), interception=interception,
            melt=snow.melt_mm,
            reflection=reflection, liquid=liquid, liquid_annual=liquid.sum(axis=0),
            glacier=glacier, seasons_climate=seasons_climate,
            soil=soil_inputs(self.g, cfg, seasons_climate, land, rain_melt=(rain, snow.melt_mm)),
            snowpack_initial=on_land(snow.initial_storage_mm),
            snowpack=on_land(snow.final_storage_mm),
            accumulation=on_land(snow.accumulation_mm_year))
        # Read, never written: a settle that wrote one would raise rather than
        # hand the next settle changed numbers.
        for value in (*vars(planes).values(), *planes.soil):
            if isinstance(value, np.ndarray):
                value.setflags(write=False)
        if memo is not None:
            memo.put(key, planes)
        return planes

    def _seasonal_runoff(self):
        """Return per-season runoff depths whose sum is one climatological year."""

        cfg = self.cfg
        planes = self._climate_planes()
        names, weights = planes.names, planes.weights

        permeability = self._substrate_permeability()
        # Each settle owns what it publishes; the memo's planes stay as drawn.
        self.permafrost_fraction = planes.permafrost.copy()
        self.vegetation_interception = planes.interception.copy()
        if getattr(self, 'sealed_runoff_schema', None) == 1:
            self.vegetation_interception = np.where(self.sealed, 0., self.vegetation_interception)

        runoff = np.zeros(planes.shape, dtype=float)
        recharge_record = np.zeros(planes.shape, dtype=float)
        melt_record = np.zeros(planes.shape, dtype=float)
        if getattr(self, 'sealed_runoff_schema', None) == 1:
            from .built_ground import URBAN_LOSS_FRACTION
            self.sealed_glacier_melt_mm_yr = np.zeros(self.land.shape, dtype=float)
            self.sealed_urban_loss_mm_yr = np.zeros(self.land.shape, dtype=float)

        from .snow_cycle import MODEL_VERSION as SNOW_VERSION
        from .snow_reflection import MODEL_VERSION as REFLECTION_VERSION
        self.snow_reflection_model_version = REFLECTION_VERSION
        self.snow_reflection_season_names = names
        self.snow_reflection_seasonal_fraction = planes.reflection.copy()
        self.surface_liquid_season_names = names
        self.surface_liquid_seasonal_mm = planes.liquid.copy()
        self.surface_liquid_annual_mm = planes.liquid_annual.copy()
        self.surface_liquid_schema = 1
        # One land water balance feeds the rivers and the biomes: the soil's
        # seasons in order (world/soil_water.py), on this ground. What it
        # passes on is the runoff; a share of the part that went through the
        # soil recharges the groundwater, which returns it as baseflow.
        glacier = planes.glacier
        natural_glacier = glacier
        source_melt = None
        author_sources = getattr(self, "author_river_sources", None)
        if author_sources:
            from .river_sources import add_source_runoff
            source_water = np.zeros_like(glacier, dtype=float)
            source_melt = np.zeros_like(glacier, dtype=float)
            self.river_source_mask = add_source_runoff(
                self.g, self.land, source_water, weights, source_melt, author_sources)
            glacier = glacier + source_water
        infiltrability = np.clip(permeability * float(cfg.runoff_infiltration_scale), 0.0, 1.0)
        from .soil_water import solve as solve_soil_water
        self.soil_water = water = solve_soil_water(
            self.g, cfg, planes.seasons_climate, self.land, infiltrability=infiltrability,
            interception=self.vegetation_interception, glacier_melt_mm=glacier,
            sealed=self.sealed,
            bucket_readings=getattr(self, "local_soil_readings", None),
            inputs=planes.soil)
        recharge_share = float(cfg.groundwater_baseflow_fraction) * np.clip(
            infiltrability / RECHARGE_INFILTRABILITY, 0.0, 1.0)
        for index in range(len(weights)):
            melt = planes.melt[index]
            glacier_melt = glacier[index]
            yielded = water.season("surplus_mm", index)
            recharge = np.maximum(yielded - water.season("quick_mm", index), 0.0) * recharge_share
            seasonal = yielded - recharge
            if getattr(self, 'sealed_runoff_schema', None) == 1:
                liquid = planes.liquid[index] + glacier_melt
                # Every liquid source is handed to the drain, once, less the
                # urban loss (puddles that dry, leaking pipes). Snow that has
                # not melted remains in the shared snow-cycle storage.
                seasonal = np.where(self.sealed, liquid * (1. - URBAN_LOSS_FRACTION), seasonal)
                self.sealed_glacier_melt_mm_yr += np.where(self.sealed, glacier_melt, 0.)
                self.sealed_urban_loss_mm_yr += np.where(self.sealed, liquid * URBAN_LOSS_FRACTION, 0.)
            runoff[index] = np.where(self.land, seasonal, 0.0)
            recharge_record[index] = np.where(self.land, recharge, 0.0)
            melt_extra = (natural_glacier[index] + source_melt[index]) if source_melt is not None else glacier_melt
            melt_record[index, self.land] = melt + melt_extra[self.land]

        from .groundwater_cycle import periodic_groundwater, MODEL_VERSION
        groundwater = periodic_groundwater(
            recharge_record, weights, cfg.groundwater_recession_per_year)
        runoff += groundwater.baseflow_mm
        self.groundwater_model_version = MODEL_VERSION
        # Aquifer renewal must use the same input that actually charges this
        # reservoir, rather than an unrelated share of total surface runoff.
        self.groundwater_recharge_mm_yr = recharge_record.sum(axis=0)
        self.groundwater_baseflow_mm_yr = groundwater.baseflow_mm.sum(axis=0)
        self.groundwater_flux_schema = 1
        self.runoff_seasonal_mm = runoff
        self.runoff_annual_mm = runoff.sum(axis=0)
        self.snow_model_version = SNOW_VERSION
        self.snowpack_initial_mm = planes.snowpack_initial.copy()
        self.snowpack_mm = planes.snowpack.copy()
        self.snow_accumulation_mm_yr = planes.accumulation.copy()
        self.groundwater_storage_mm = groundwater.final_storage_mm
        self.snowmelt_fraction = np.divide(
            melt_record.sum(axis=0), np.maximum(self.runoff_annual_mm, 1e-9),
            out=np.zeros(self.land.shape, dtype=float),
            where=self.runoff_annual_mm > 0.0)
        return runoff, names, weights

    # ------------------------------------------------------------------

    def classify_water(self):
        """Settle standing water and route discharge (lake routing model 2).

        A lake is the annual equilibrium of its own hollow on the native
        depression hierarchy: it rises from dry until its wet surface uses
        the water delivered to it, spills at its saddle when full and merges
        with full neighbours. Water that cannot cover one whole map cell is
        recorded as a shoreline share, never painted. Each lake is then kept
        or marked a salt pan whole: depth is asked of its deepest point and
        size of its footprint, as before.
        """
        if getattr(self, "observations", None) is not None:
            from .observed_water import settle
            return settle(self)
        built = getattr(self, "built_deltas", None)
        if built:
            # The distributaries of every fan the build made, split before
            # the water is routed so lakes, discharge and channels agree.
            from .delta_building import plan_distributaries
            self.delta_routing = plan_distributaries(self.g, self.elev, self.land, built,
                                                    sealed=self.sealed)
        from .settled_water import settle
        return settle(self)

    # ------------------------------------------------------------------

    def trace_rivers(self):
        """
        Walk every headwater downstream to its mouth, collecting polylines and
        measuring true along-channel length.
        """
        g, cfg = self.g, self.cfg
        h, w = g.h, g.w
        drain = self.drainage_km2
        # At Preview/Quick resolution a single cell can cover more area than
        # the configured river threshold. Without a cell-count floor every
        # rainy land cell becomes a "river", producing the blue smudge users
        # see on coarse maps. Require a channel to gather at least five local
        # cells while retaining the physical km2 threshold at full resolution.
        effective_threshold = np.maximum(
            float(cfg.river_threshold_km2),
            np.asarray(g.cell_area_km2, dtype=float) * CHANNEL_MIN_CELLS)
        effective_major_threshold = np.maximum(
            float(cfg.major_river_threshold_km2),
            np.asarray(g.cell_area_km2, dtype=float) * MAJOR_CHANNEL_MIN_CELLS)
        water = np.asarray(getattr(self, "water", np.zeros_like(self.land)), dtype=bool)
        excluded = np.asarray(getattr(
            self, "channel_exclusion_mask", np.zeros((h, w), dtype=bool)),
            dtype=bool)
        # Ground a settled lake partly covers at its exact level is shoreline,
        # not a channel bed: a river ends there as it does at open water.
        shoreline = np.asarray(getattr(
            self, "shoreline_wet_fraction", np.zeros((h, w))), dtype=float) > 0.
        down = np.asarray(self.channel_downstream, dtype=np.int64).reshape(-1)
        land_flat = self.land.reshape(-1)
        # Land the sea surface floods ends a river at the sea, like ocean.
        sea_flat = ~np.asarray(getattr(self, "routing_land", self.land), dtype=bool).reshape(-1)
        sink_flat = self.is_sink.reshape(-1)
        convergent = np.ones((h, w), dtype=bool)
        # A channel is decided on the channel tree,
        # not on the dispersed hillslope field: area accumulated along
        # the single receiver each cell's thalweg chose, and only where
        # that flow has converged (more contributing cells than cells of
        # upstream path).  Without both, a wet plain below a range drew
        # as a solid sheet of "river" and a smooth mountain front as a
        # fan of parallel strips.  The saved drainage, discharge, lakes
        # and erosion are untouched; only which cells are drawn and
        # graphed as channels changes.
        # Contributors before receivers on the settled channel forest.
        order = np.asarray(self.channel_order, dtype=np.int64)
        area_flat = np.broadcast_to(
            np.asarray(g.cell_area_km2, dtype=float), (h, w)).reshape(-1)
        tree_km2, path_cells = channel_tree(
            down, order, land_flat, sink_flat, area_flat)
        drain = tree_km2.reshape(h, w)
        self.channel_drainage_km2 = drain
        self.flow_path_cells = path_cells.reshape(h, w)
        self.flow_convergence = (
            tree_km2 / np.maximum(area_flat, 1e-9)
            / np.maximum(path_cells, 1)).reshape(h, w)
        min_convergence = float(getattr(cfg, "river_convergence_min", 1.5))
        if min_convergence > 0.0:
            convergent = self.flow_convergence >= min_convergence
        base_channel = (
            self.land & ~water & ~shoreline & ~excluded & convergent
            & (drain >= effective_threshold))
        included = getattr(self, "channel_inclusion_routed", None)
        if included is not None:
            # A line the author says carries a river is a channel wherever
            # the routing carries its water along it (world/river_inclusion.py),
            # however small its catchment: the author decides where it
            # starts. It still needs water in it to be drawn.
            base_channel = base_channel | (
                self.land & ~water & ~shoreline & ~excluded
                & np.asarray(included, dtype=bool))
        if getattr(self, "author_river_sources", None) and hasattr(self, "discharge_mean_m3s"):
            # A river source injects extra catchment water without forcing a
            # path: allow a strong spring/melt source to start a channel once
            # its routed flow meets the river discharge threshold, even before
            # a large drainage area has accumulated upstream.
            src_min_q = max(float(cfg.river_min_mean_discharge_m3s), 25.0)
            base_channel = base_channel | (
                self.land & ~water & ~shoreline & ~excluded
                & (self.discharge_mean_m3s >= src_min_q)
                & (self.discharge_mean_m3s > 0.0)
                & (getattr(self, "river_source_mask", False) | (drain >= effective_threshold * 0.25)))
        arm_cells, arm_heads = self._distributary_cells()
        if arm_cells is not None:
            # A delta's arms carry their share of the river (the routing split
            # it at each branch), though the channel tree, which follows one
            # receiver per cell, gathers no catchment along them.
            base_channel = base_channel | (
                self.land & ~water & ~shoreline & ~excluded & arm_cells)
        if hasattr(self, "discharge_mean_m3s"):
            perennial = (
                (self.discharge_min_m3s >= float(
                    cfg.river_perennial_min_discharge_m3s))
                & (self.permanence_index >= float(
                    cfg.river_perennial_min_fraction)))
            seasonal = (
                self.discharge_mean_m3s >= float(
                    cfg.river_min_mean_discharge_m3s))
            ephemeral = (
                self.discharge_peak_m3s >= float(
                    cfg.river_min_peak_discharge_m3s))
            surveyed = getattr(self, "observations", None)
            if surveyed is not None:
                # Observations establish the bed even when the seasonal
                # water balance leaves a reach dry (intermittent regime).
                ephemeral = ephemeral | surveyed.channels
            drawn = getattr(self, "author_channels", None)
            if drawn is not None:
                # So does an author's map: a river they drew over a desert
                # is a dry bed there, not a gap in it.
                ephemeral = ephemeral | drawn
            active_channel = perennial | seasonal | ephemeral
            is_river = base_channel & active_channel
            self.channel_regime_id = np.zeros((h, w), dtype=np.int8)
            self.channel_regime_id[is_river & ephemeral] = 3
            self.channel_regime_id[is_river & seasonal] = 2
            self.channel_regime_id[is_river & perennial] = 1
        else:
            is_river = base_channel
            self.channel_regime_id = np.where(is_river, 1, 0).astype(np.int8)

        if hasattr(self, "flow_convergence"):
            # Convergence starts channels; continuity keeps them whole.
            allowed = (land_flat & ~water.reshape(-1) & ~shoreline.reshape(-1)
                       & ~excluded.reshape(-1) & ~sink_flat)
            river_flat, regime_flat = channel_continuity(
                is_river.reshape(-1), down, order, allowed,
                self.channel_regime_id.reshape(-1))
            is_river = river_flat.reshape(h, w)
            self.channel_regime_id = regime_flat.reshape(h, w).astype(np.int8)

        river_flat = is_river.reshape(-1)
        water_flat = water.reshape(-1)
        lake_id_flat = np.asarray(
            getattr(self, "lake_id", np.full((h, w), -1)), dtype=np.int32).reshape(-1)
        drain_flat = drain.reshape(-1)

        # A headwater is a river cell with no river cell flowing into it.
        inflow = np.zeros(h * w, dtype=np.int32)
        idxs = np.nonzero(river_flat & land_flat & ~sink_flat)[0]
        for idx in idxs:
            destination = int(down[idx])
            if destination >= 0 and river_flat[destination]:
                inflow[destination] += 1
        # An arm's first cell starts a channel but not a river: its water is
        # the trunk's, and the river it belongs to is named and measured there.
        heads = [i for i in idxs if inflow[i] == 0 and int(i) not in arm_heads]
        # Length of the step each cell actually takes, not a blanket diagonal:
        # using the diagonal everywhere inflates every river by up to 41%.
        seg_len = np.asarray(self.channel_step_km, dtype=float).reshape(-1)
        rivers = []
        # Channels too short to trace that end at the sea, by last land cell:
        # below a lake near the coast, the stretch a river runs on to its mouth.
        short_to_sea = {}
        visited_main = np.zeros(h * w, dtype=bool)

        for head in heads:
            path = [head]
            seen = {head}
            length = 0.0
            cur = head
            guard = 0
            terminal_kind = "sink"
            terminal_lake_id = -1
            while guard < 20000:
                guard += 1
                if sink_flat[cur] or sea_flat[cur]:
                    terminal_kind = "ocean" if sea_flat[cur] else "sink"
                    break
                nxt = int(down[cur])
                if nxt < 0:
                    terminal_kind = "sink"
                    break
                if water_flat[nxt]:
                    # Stop at the shore.  The lake node transports discharge to
                    # its one solved outlet; a visible channel never crosses the
                    # standing-water polygon.
                    length += seg_len[cur] * 0.5
                    terminal_kind = "lake"
                    terminal_lake_id = int(lake_id_flat[nxt])
                    break
                if nxt in seen:
                    terminal_kind = "loop"
                    break
                length += seg_len[cur]
                path.append(nxt)
                seen.add(nxt)
                cur = nxt
                if sea_flat[cur]:
                    terminal_kind = "ocean"
                    break
            if len(path) < 6 and not (terminal_kind == "ocean" and len(path) > 1):
                continue
            last_land = int(path[-1]) if land_flat[int(path[-1])] else int(path[-2])
            record = {
                "path": np.array(path, dtype=np.int64),
                "length_km": float(length),
                "mouth": int(path[-1]),
                "discharge_m3yr": float(
                    self.discharge_m3yr.reshape(-1)[last_land]),
                "drainage_km2": float(drain_flat[last_land]),
                "terminal_kind": terminal_kind,
                "terminal_lake_id": terminal_lake_id,
            }
            if len(path) < 6:
                kept = short_to_sea.get(last_land)
                if kept is None or len(path) > len(kept["path"]):
                    short_to_sea[last_land] = record
                continue
            rivers.append(record)

        # Preserve every headwater path for cartography. The public ``rivers``
        # list below remains one record per drainage basin, which is the useful
        # unit for naming and worldbook measurements.
        self.river_branches = list(rivers)
        self.is_river = is_river
        self._build_channel_graph(is_river, down, inflow)
        connections = {
            int(node.id): {"inlet_branch_ids": [], "outlet_branch_ids": []}
            for node in getattr(self, "lake_nodes", [])}
        outlet_to_lake = {
            int(node.outlet_cell): int(node.id)
            for node in getattr(self, "lake_nodes", []) if node.outlet_cell >= 0}
        for branch_id, branch in enumerate(self.river_branches):
            lake_id = int(branch.get("terminal_lake_id", -1))
            if lake_id in connections:
                connections[lake_id]["inlet_branch_ids"].append(branch_id)
            source_lake = outlet_to_lake.get(int(branch["path"][0]))
            if source_lake in connections:
                connections[source_lake]["outlet_branch_ids"].append(branch_id)
        self.lake_connections = connections

        # Every headwater traces to the sea, so a single large basin yields one
        # entry per tributary -- all sharing a mouth, a basin area and a
        # discharge. Collapse them to one record per outlet and quote the
        # longest headwater-to-mouth path, which is how river length is
        # conventionally measured. A river is keyed by its last land cell:
        # two channels entering one sea cell from different shores are two
        # rivers, not one that keeps the larger basin. Records are copies,
        # so the headwater branches keep their own paths.
        by_mouth = {}
        for r in rivers:
            path = r["path"]
            key = int(path[-1]) if land_flat[int(path[-1])] else int(path[-2])
            cur = by_mouth.get(key)
            if cur is None:
                by_mouth[key] = dict(r, tributaries=1)
                continue
            cur["tributaries"] += 1
            cur["drainage_km2"] = max(cur["drainage_km2"], r["drainage_km2"])
            cur["discharge_m3yr"] = max(cur["discharge_m3yr"], r["discharge_m3yr"])
            if r["length_km"] > cur["length_km"]:
                cur["length_km"] = r["length_km"]
                cur["path"] = r["path"]
        rivers = list(by_mouth.values())

        rivers.sort(key=lambda r: -r["drainage_km2"])
        self.rivers = rivers
        # The named rivers: traced rivers joined through the lakes they run
        # through, each measured from its farthest source to its end.
        from .river_courses import diagnostics as course_diagnostics, trace_courses
        self.river_courses = trace_courses(self)
        self.is_river = is_river
        self.is_major_river = is_river & (drain >= effective_major_threshold)
        self._label_drainage_basins()
        self.effective_river_threshold_km2 = effective_threshold
        self.effective_major_river_threshold_km2 = effective_major_threshold
        # A river that runs through a lake a few cells from the coast reaches
        # the sea below it, though that stretch is too short to trace: its
        # mouth can build a delta like any other, largest river first.
        mouths = rivers + self._past_lake_mouths(short_to_sea)
        mouths.sort(key=lambda r: -r["drainage_km2"])
        self.deltas = self.find_deltas(mouths)
        branch_lengths = [float(r["length_km"]) for r in self.river_branches]
        outlet_count = sum(
            bool(sea_flat[int(r["path"][-1])]) for r in self.river_branches)
        # A branch that ends at a lake shore still reaches the sea when that
        # lake, or the chain of lakes it overflows into, spills to the ocean.
        destination = {}
        for record in (getattr(self, "lake_routing", None) or {}).get("transfers") or []:
            source = int(record.get("source_lake", -1))
            if source >= 0:
                destination.setdefault(source, []).append(
                    "ocean" if record.get("to_ocean") else int(record.get("receiving_lake", -1)))
        # Lakes that overflow to the sea, found backwards from the ocean so a
        # long chain of lakes needs no recursion.
        feeds = {}
        sea_lakes = []
        for source, targets in destination.items():
            for target in targets:
                if target == "ocean":
                    sea_lakes.append(source)
                elif target >= 0:
                    feeds.setdefault(target, []).append(source)
        drains_to_sea = set(sea_lakes)
        pending = list(sea_lakes)
        while pending:
            for source in feeds.get(pending.pop(), ()):
                if source not in drains_to_sea:
                    drains_to_sea.add(source)
                    pending.append(source)

        def reaches_sea(lake):
            return lake in drains_to_sea

        sea_reached = outlet_count + sum(
            r.get("terminal_kind") == "lake" and reaches_sea(int(r.get("terminal_lake_id", -1)))
            for r in self.river_branches)
        routed_steps = []
        for branch in self.river_branches:
            path = np.asarray(branch["path"], dtype=np.int64)
            if path.size > 1:
                routed_steps.extend(self.flow_dir.reshape(-1)[path[:-1]].tolist())
        diagonal_steps = sum(int(direction) in (1, 3, 5, 7)
                             for direction in routed_steps)
        self.river_diagnostics = {
            "routed_river_cells": int(is_river.sum()),
            "headwater_branches": len(self.river_branches),
            **course_diagnostics(self.river_courses, rivers),
            "major_river_cells": int(self.is_major_river.sum()),
            "longest_channel_km": round(max(branch_lengths, default=0.0), 1),
            "median_channel_km": round(float(np.median(branch_lengths)), 1)
                if branch_lengths else 0.0,
            # Branches whose water reaches the sea, directly or through lakes
            # that overflow to it; the rest end in closed basins.
            "ocean_outlet_share": round(
                sea_reached / max(len(self.river_branches), 1), 4),
            "endorheic_outlet_share": round(
                1.0 - sea_reached / max(len(self.river_branches), 1), 4),
            "direct_ocean_outlet_share": round(
                outlet_count / max(len(self.river_branches), 1), 4),
            "diagonal_step_share": round(
                diagonal_steps / max(len(routed_steps), 1), 4),
            "lake_inlet_branches": sum(
                len(value["inlet_branch_ids"]) for value in connections.values()),
            "lake_outlet_branches": sum(
                len(value["outlet_branch_ids"]) for value in connections.values()),
            "open_lakes": sum(
                node.hydrologically_open
                for node in getattr(self, "lake_nodes", [])),
            # Every lake is one or the other: no outlet means closed, whatever
            # its regime's name (a salt pan or a small lake included).
            "closed_lakes": sum(
                not node.hydrologically_open
                for node in getattr(self, "lake_nodes", [])),
            "renderer": "canonical D-infinity tangent-constrained vector reaches",
        }
        return rivers

    def _label_drainage_basins(self):
        """Assign every land cell to its ocean or closed-basin terminus.

        Open lakes are transparent graph nodes: upstream cells follow their
        solved outlet and retain the downstream basin identifier. Closed lakes
        are terminal basins. The resulting raster powers watershed inspection,
        filtering, and scientific export without recomputing graph topology.
        """

        g = self.g
        n = g.h * g.w
        land = np.asarray(self.land, dtype=bool).reshape(-1)
        water = np.asarray(
            getattr(self, "water", np.zeros(self.land.shape)),
            dtype=bool).reshape(-1)
        downstream = np.asarray(self.channel_downstream, dtype=np.int64).reshape(-1)
        cell_area = np.broadcast_to(
            np.asarray(g.cell_area_km2, dtype=float), self.land.shape).reshape(-1)
        drainage = np.asarray(self.drainage_km2, dtype=float).reshape(-1)
        lake_id = np.asarray(
            getattr(self, "lake_id", np.full(self.land.shape, -1)),
            dtype=np.int32).reshape(-1)
        nodes = {int(node.id): node for node in getattr(self, "lake_nodes", [])}

        # Terminal keys are separate from presentation IDs. Ocean outlets use
        # their cell index; closed lakes and defensive sink fallbacks live in a
        # disjoint namespace above the raster's cell count.
        terminal = np.full(n, -1, dtype=np.int64)
        terminal[~land] = np.flatnonzero(~land)
        # Coastal land under the sea surface is an ocean terminal for water.
        sea = land & ~np.asarray(getattr(self, "routing_land", self.land), dtype=bool).reshape(-1)
        terminal[sea] = np.flatnonzero(sea)
        closed_offset = n
        for flat_cell in np.flatnonzero(water):
            lid = int(lake_id[flat_cell])
            node = nodes.get(lid)
            if lid < 0:
                # A playa floor (salt pan without a lake) ends its own basin.
                terminal[flat_cell] = closed_offset + n + int(flat_cell)
            elif (node is None or node.outlet_cell < 0
                    or not node.hydrologically_open):
                terminal[flat_cell] = closed_offset + lid

        visiting = np.zeros(n, dtype=np.int8)
        for start_value in np.flatnonzero(land):
            start = int(start_value)
            if terminal[start] >= 0:
                continue
            path = []
            cursor = start
            terminus = -1
            for _ in range(n + 1):
                if cursor < 0 or cursor >= n:
                    terminus = closed_offset + n + start
                    break
                if terminal[cursor] >= 0:
                    terminus = int(terminal[cursor])
                    break
                if visiting[cursor] == 1:
                    # Conditioning should make this impossible. A stable sink
                    # key still keeps corrupt imported terrain finite.
                    cycle = path[path.index(cursor):] if cursor in path else [cursor]
                    terminus = closed_offset + n + min(cycle)
                    break
                visiting[cursor] = 1
                path.append(cursor)
                if water[cursor]:
                    node = nodes.get(int(lake_id[cursor]))
                    if (node is not None and node.hydrologically_open
                            and node.outlet_cell >= 0):
                        cursor = int(node.outlet_cell)
                        continue
                    lid = int(lake_id[cursor])
                    terminus = (closed_offset + lid if lid >= 0
                                else closed_offset + n + cursor)
                    break
                nxt = int(downstream[cursor])
                if nxt < 0:
                    terminus = closed_offset + n + cursor
                    break
                cursor = nxt
            if terminus < 0:
                terminus = closed_offset + n + start
            for cell in path:
                terminal[cell] = terminus
                visiting[cell] = 2

        land_keys = terminal[land]
        unique, inverse = np.unique(land_keys, return_inverse=True)
        areas = np.bincount(inverse, weights=cell_area[land])
        maximum_drainage = np.zeros(len(unique), dtype=float)
        np.maximum.at(maximum_drainage, inverse, drainage[land])
        # Public identities follow terminal cells, never area ranks. Ocean
        # outlets, closed-lake pits and dry sinks occupy disjoint cells; the
        # +1 leaves zero for sea/unassigned. The tagged keys above only keep
        # the traversal's terminal kinds apart. Compact ``inverse`` indices
        # still serve reductions, and summaries remain ordered by area.
        lake_anchors = {identity: int(node.pit) for identity, node in nodes.items()}
        # A defensive stand-in with no lake record still has a deterministic
        # anchor: its first wet cell, rather than an arbitrary list position.
        wet_cells = np.flatnonzero(water & (lake_id >= 0))
        if wet_cells.size:
            identities, first = np.unique(lake_id[wet_cells], return_index=True)
            for identity, cell in zip(identities.tolist(), wet_cells[first].tolist()):
                lake_anchors.setdefault(identity, cell)
        terminal_cells = np.array([
            key if key < n else lake_anchors[int(key - n)] if key < 2 * n
            else key - 2 * n for key in unique], dtype=np.int64)
        identifiers = terminal_cells + 1
        if np.unique(identifiers).size != identifiers.size:
            raise ValueError("Drainage basins must have distinct terminal cells")
        order = np.argsort(-areas, kind="stable")
        basin = np.zeros(n, dtype=np.int32)
        basin[land] = identifiers[inverse]
        self.drainage_basin_id = basin.reshape(self.land.shape)

        summaries = []
        for source_index in order:
            key = int(unique[source_index])
            closed = key >= closed_offset
            lake_node = None
            if closed and key < closed_offset + n:
                lake_node = nodes.get(key - closed_offset)
            summaries.append({
                "id": int(identifiers[source_index]),
                "area_km2": float(areas[source_index]),
                "maximum_drainage_km2": float(maximum_drainage[source_index]),
                "terminal_kind": (
                    "closed_lake" if lake_node is not None else
                    "closed_sink" if closed else "ocean"),
                "terminal_cell": int(terminal_cells[source_index]),
                "lake_id": int(lake_node.id) if lake_node is not None else -1,
            })
        self.drainage_basins = summaries

    def _distributary_cells(self):
        """Cells of the delta arms leaving a trunk, and each arm's first cell."""
        routing = getattr(self, "delta_routing", None) or {}
        cells, heads = [], set()
        for arm in routing.get("arms") or []:
            if arm.get("trunk"):
                continue
            land_cells = [int(c) for c in arm["cells"][1:] if self.land.reshape(-1)[int(c)]]
            cells.extend(land_cells)
            if land_cells:
                heads.add(land_cells[0])
        if not cells:
            return None, heads
        mask = np.zeros(self.land.size, dtype=bool)
        mask[cells] = True
        return mask.reshape(self.land.shape), heads

    def _mark_distributaries(self, reaches):
        """Join each delta arm's reach to the trunk it leaves.

        An arm's reach starts at the arm's first cell, as a headwater would;
        it is given the branch cell it leaves from, so it is drawn and
        measured from there, and marked ``distributary_of`` the trunk reach
        that holds the branch, with its share of the water at the apex. The
        trunk reach lists its arms in ``distributary_reaches``. Each reach
        still has one downstream reach: arms run to the sea on their own.
        """
        routing = getattr(self, "delta_routing", None) or {}
        arms = [arm for arm in routing.get("arms") or [] if not arm.get("trunk")]
        if not arms:
            return
        by_start = {int(reach["start"]): reach for reach in reaches}
        shared_heads = set()
        if getattr(self, "observations", None) is not None:
            heads, counts = np.unique([arm["cells"][1] for arm in arms], return_counts=True)
            shared_heads = set(heads[counts > 1])
        for arm in arms:
            branch, head = int(arm["cells"][0]), int(arm["cells"][1])
            reach = by_start.get(head)
            if reach is None:
                continue
            parent = next((other for other in reaches if other is not reach
                           and branch in set(int(c) for c in other["path"][:-1])), None)
            if parent is None:
                parent = next((other for other in reaches if other is not reach
                               and int(other["end"]) == branch), None)
            if parent is None:
                continue
            if head in shared_heads:
                # Two surveyed branches can enter the same channel. A
                # separate junction edge for each keeps both local and
                # leaves the receiving reach on its measured path.
                receiving = reach
                reach = {"id": len(reaches), "start": branch, "end": head,
                         "path": np.asarray([branch, head], dtype=np.int64),
                         "upstream_reaches": [], "downstream_reach": receiving["id"]}
                receiving["upstream_reaches"].append(reach["id"])
                reaches.append(reach)
            else:
                reach["path"] = np.concatenate(([branch], np.asarray(reach["path"], dtype=np.int64)))
            reach["start"] = branch
            reach["distributary_of"] = int(parent["id"])
            reach["delta_index"] = int(arm["delta"])
            reach["discharge_share"] = float(arm["share"])
            parent.setdefault("distributary_reaches", []).append(int(reach["id"]))

    def _build_channel_graph(self, is_river, downstream, inflow):
        """Split the canonical channel forest into source/confluence reaches.

        A visible channel stops at a lake shore, so the reach graph alone
        breaks every river at every lake and the river leaving a lake would
        start again as a first-order stream.  A lake is a node of the drainage
        graph (inlets, one solved outlet), so the reaches are also linked
        through it: ``_link_reaches_through_lakes`` records, for each reach
        that ends in an open lake, the reach its water next flows in, and the
        lake is ordered like a confluence of everything entering it.
        """

        inflow = np.asarray(inflow, dtype=np.int32).reshape(-1)
        river = np.asarray(is_river, dtype=bool).reshape(-1)
        if not self.draw_courses:
            # A routing read only for its mouths and channels hands on no
            # reach: the deltas, the drowned coasts and the coastal deposits
            # read the traced rivers and the channel tree, not the graph.
            self.river_reaches, self.lake_reach_links, self.river_nodes = [], {}, []
            self._characterize_reaches()
            return
        reaches, links = self._segment_channels(is_river, downstream, inflow)
        self._mark_distributaries(reaches)
        drawn = getattr(self, "author_channels", None)
        if drawn is not None:
            # A map draws the author's own rivers sooner than the world's
            # (world/river_display.py ``AUTHOR_CLOSER``).
            drawn = np.asarray(drawn, dtype=bool).reshape(-1)
            for reach in reaches:
                if drawn[np.asarray(reach["path"], dtype=np.int64)].mean() >= .5:
                    reach["authored"] = True
        self.river_reaches = reaches
        self.lake_reach_links = links
        if getattr(self, 'sealed_runoff_schema', None) == 1:
            # Rivers run on under built ground in culverts; its drains are
            # sized and their overflow recorded (world/built_ground.py).
            from .built_ground import drain_report, link_culverts
            self.built_ground_drains = drain_report(
                self, link_culverts(self, reaches, river, downstream), reaches, river, downstream)
        self.river_nodes = [
            {"cell": int(cell), "upstream_count": int(inflow[cell]),
             "kind": ("source" if inflow[cell] == 0 else "confluence")}
            for cell in np.flatnonzero(river & (inflow != 1))
        ]
        self._characterize_reaches()

    def _segment_channels(self, is_river, downstream, inflow):
        """Reaches between junctions, and their links through lakes."""

        river = np.asarray(is_river, dtype=bool).reshape(-1)
        downstream = np.asarray(downstream, dtype=np.int64).reshape(-1)
        junction = np.asarray(inflow, dtype=np.int32).reshape(-1) != 1
        reaches = self._split_reaches(river, downstream, junction)
        links = self._link_reaches_through_lakes(reaches, river, downstream)
        if links["split_cells"]:
            # A lake's outflow can reach a river part-way along one of its
            # reaches (a trunk running past the outlet).  That cell is a
            # confluence in all but name, so the reach is split there and the
            # links are drawn again on the new segmentation.
            # The new reaches are numbered after the existing ones: a reach's
            # id seeds its drawn meander, so renumbering would redraw the bends
            # of every river on the map, not only the one split here.
            split = links["split_cells"]
            reaches = self._split_reaches(river, downstream, junction,
                                          extra_nodes=sorted(split))
            links = self._link_reaches_through_lakes(reaches, river, downstream)
            links["split_cells"] = split
        return reaches, links

    def _split_reaches(self, river, downstream, junction, extra_nodes=()):
        """Reaches from every junction cell down to the next junction.

        ``extra_nodes`` are further junctions, started after all the others
        so the reaches already numbered keep their ids.
        """

        g = self.g
        water = np.asarray(
            getattr(self, "water", np.zeros((g.h, g.w))), dtype=bool).reshape(-1)
        # A reach ends where the channel meets excluded ground or a shore.
        excluded = np.asarray(getattr(
            self, "channel_exclusion_mask", np.zeros((g.h, g.w))), dtype=bool).reshape(-1)
        nodes = np.flatnonzero(river & junction)
        if len(extra_nodes):
            extra = np.asarray(extra_nodes, dtype=np.int64)
            junction = junction.copy()
            junction[extra] = True
            nodes = np.concatenate((nodes, extra[river[extra]]))
        # Read once a cell of every channel: Python's own numbers, not a
        # NumPy scalar a look.
        stops = (water | excluded).tolist()
        river, junction = river.tolist(), np.asarray(junction, dtype=bool).tolist()
        downstream = downstream.tolist()
        reaches = []
        for start in nodes.tolist():
            path = [start]
            cursor = start
            seen = {start}
            for _ in range(g.h * g.w):
                nxt = downstream[cursor]
                if nxt < 0 or stops[nxt]:
                    break
                path.append(nxt)
                if not river[nxt]:
                    break
                if nxt in seen:
                    break
                seen.add(nxt)
                cursor = nxt
                if junction[cursor]:
                    break
            if len(path) < 2:
                continue
            reaches.append({
                "id": len(reaches),
                "start": start,
                "end": int(path[-1]),
                "path": np.asarray(path, dtype=np.int64),
                "upstream_reaches": [],
                "downstream_reach": -1,
            })

        starts = {}
        for reach in reaches:
            starts.setdefault(int(reach["start"]), []).append(int(reach["id"]))
        ends = {}
        for reach in reaches:
            ends.setdefault(int(reach["end"]), []).append(int(reach["id"]))
        for reach in reaches:
            rid = int(reach["id"])
            end = int(reach["end"])
            candidates = [value for value in starts.get(end, []) if value != rid]
            if candidates:
                reach["downstream_reach"] = int(candidates[0])
            reach["upstream_reaches"] = [
                int(value) for value in ends.get(int(reach["start"]), [])
                if value != rid]
        return reaches

    def _link_reaches_through_lakes(self, reaches, river, downstream):
        """Where the water of each river-fed open lake enters a reach again.

        From a lake's solved outlet the flow is followed down the channel
        receivers, through any cells too small to be drawn as channel, until
        it meets a reach start (the lake's successor), another lake (a chain),
        or leaves the land.  Closed lakes have no outlet and end their
        networks, as they do on Earth.  Nothing is recorded for a lake no
        reach enters, so a world whose rivers meet no lake is unchanged.

        Returns lake inflows, lake-to-lake and lake-to-reach successors, the
        reach cells a lake's outflow meets part-way along (``split_cells``),
        and writes ``lake_outlet_reach``/``through_lakes`` on each reach that
        ends in a linked lake and ``lake_inflow_reaches``/``source_lakes`` on
        the reach that receives it.
        """

        empty = {"inflow": {}, "upstream_lakes": {}, "outlet_reach": {},
                 "downstream_lake": {}, "split_cells": set()}
        nodes = {int(node.id): node for node in getattr(self, "lake_nodes", [])}
        if not nodes or not reaches:
            return empty
        water = np.asarray(self.water, dtype=bool).reshape(-1)
        land = np.asarray(self.land, dtype=bool).reshape(-1)
        lake_id = np.asarray(self.lake_id, dtype=np.int64).reshape(-1)
        excluded = np.asarray(getattr(
            self, "channel_exclusion_mask", np.zeros(self.land.shape)),
            dtype=bool).reshape(-1)

        # Reaches whose water enters a lake: the channel stops one cell short
        # of the shore, so the next receiver is standing water.
        inflow: dict[int, list[int]] = {}
        for reach in reaches:
            if int(reach["downstream_reach"]) >= 0:
                continue
            nxt = int(downstream[int(reach["end"])])
            if nxt >= 0 and water[nxt] and int(lake_id[nxt]) in nodes:
                inflow.setdefault(int(lake_id[nxt]), []).append(int(reach["id"]))
        if not inflow:
            return empty

        starts = {int(reach["start"]): int(reach["id"]) for reach in reaches}
        interior: dict[int, int] = {}
        for reach in reaches:
            for cell in np.asarray(reach["path"])[1:-1]:
                interior[int(cell)] = int(reach["id"])

        # Every lake's successor, walked once from its outlet.
        successor: dict[int, tuple[str, int]] = {}
        meets_part_way: dict[int, int] = {}
        for lake, node in nodes.items():
            cursor = int(node.outlet_cell)
            seen = set()
            while 0 <= cursor and cursor not in seen:
                seen.add(cursor)
                if not land[cursor] or excluded[cursor]:
                    break
                if water[cursor]:
                    other = int(lake_id[cursor])
                    if other != lake and other in nodes:
                        successor[lake] = ("lake", other)
                        break
                elif river[cursor]:
                    if cursor in starts:
                        successor[lake] = ("reach", starts[cursor])
                        break
                    if cursor in interior:
                        meets_part_way[lake] = cursor
                        break
                cursor = int(downstream[cursor])

        # A lake whose outflow finds its way back into itself, or round a
        # ring of lakes, cannot hand its order on: on a level spill rim the
        # receivers can lead from the solved outlet along the shore and back
        # in.  Every reach and lake has one successor, so each ring is found
        # by walking, and the lake in it with the lowest level (water cannot
        # leave it uphill) keeps no successor, as today.
        entering = {reach_id: lake for lake, ids in inflow.items() for reach_id in ids}
        part_way = {lake: ("reach", interior[cell])
                    for lake, cell in meets_part_way.items()}

        def after(node):
            kind, value = node
            if kind == "reach":
                below = int(reaches[value]["downstream_reach"])
                if below >= 0:
                    return ("reach", below)
                return ("lake", entering[value]) if value in entering else None
            return successor.get(value) or part_way.get(value)

        state: dict[tuple[str, int], int] = {}
        for lake in sorted(nodes):
            path, node = [], ("lake", lake)
            while node is not None and node not in state:
                state[node] = 1
                path.append(node)
                node = after(node)
            if node is not None and state.get(node) == 1:
                ring = [item[1] for item in path[path.index(node):]
                        if item[0] == "lake"]
                if ring:
                    lowest = min(ring, key=lambda value: (
                        float(nodes[value].level_m), value))
                    successor.pop(lowest, None)
                    meets_part_way.pop(lowest, None)
            for item in path:
                state[item] = 2

        # Only lakes that rivers feed, directly or through a chain, carry an
        # order onward; the rest keep the graph exactly as it was.
        fed = set(inflow)
        changed = True
        while changed:
            changed = False
            for lake, (kind, target) in successor.items():
                if kind == "lake" and lake in fed and target not in fed:
                    fed.add(target)
                    changed = True
        upstream_lakes: dict[int, list[int]] = {}
        outlet_reach: dict[int, int] = {}
        downstream_lake: dict[int, int] = {}
        for lake in sorted(fed):
            kind, target = successor.get(lake, ("", -1))
            if kind == "lake":
                upstream_lakes.setdefault(target, []).append(lake)
                downstream_lake[lake] = target
            elif kind == "reach":
                outlet_reach[lake] = target
        split_cells = {cell for lake, cell in meets_part_way.items() if lake in fed}

        for lake in sorted(inflow):
            chain = [lake]
            while chain[-1] in downstream_lake and downstream_lake[chain[-1]] not in chain:
                chain.append(downstream_lake[chain[-1]])
            target = outlet_reach.get(chain[-1])
            if target is None:
                continue
            for reach_id in inflow[lake]:
                reaches[reach_id]["lake_outlet_reach"] = int(target)
                reaches[reach_id]["through_lakes"] = [int(value) for value in chain]
                received = reaches[target].setdefault("lake_inflow_reaches", [])
                received.append(int(reach_id))
            sources = reaches[target].setdefault("source_lakes", [])
            if chain[-1] not in sources:
                sources.append(int(chain[-1]))
        for reach in reaches:
            if "lake_inflow_reaches" in reach:
                reach["lake_inflow_reaches"] = sorted(reach["lake_inflow_reaches"])
                reach["source_lakes"] = sorted(reach["source_lakes"])
        return {"inflow": inflow, "upstream_lakes": upstream_lakes,
                "outlet_reach": outlet_reach, "downstream_lake": downstream_lake,
                "split_cells": split_cells}

    def _characterize_reaches(self):
        """Attach physical hierarchy, dimensions, morphology, and geometry."""

        reaches = self.river_reaches
        if not reaches:
            shape = self.land.shape
            self.stream_order = np.zeros(shape, dtype=np.int16)
            self.channel_morphology_id = np.zeros(shape, dtype=np.int8)
            self.channel_bed_id = np.zeros(shape, dtype=np.int8)
            self.channel_width_m = np.zeros(shape, dtype=np.float32)
            self.channel_depth_m = np.zeros(shape, dtype=np.float32)
            self.floodplain_width_km = np.zeros(shape, dtype=np.float32)
            self.river_geometry_diagnostics = {
                "reach_count": 0, "orthogonal_turn_share": 0.0}
            return
        g, cfg = self.g, self.cfg
        q_mean = np.asarray(
            getattr(self, "discharge_mean_m3s", self.discharge_m3yr), dtype=float).reshape(-1)
        q_min = np.asarray(
            getattr(self, "discharge_min_m3s", q_mean.reshape(self.land.shape)),
            dtype=float).reshape(-1)
        q_peak = np.asarray(
            getattr(self, "discharge_peak_m3s", q_mean.reshape(self.land.shape)),
            dtype=float).reshape(-1)
        slope_field = np.asarray(self.max_slope, dtype=float).reshape(-1)
        vegetation = np.asarray(
            getattr(self, "vegetation_interception", np.zeros(self.land.shape)),
            dtype=float).reshape(-1)
        permeability = np.asarray(
            getattr(self, "substrate_permeability", np.full(self.land.shape, 0.4)),
            dtype=float).reshape(-1)
        glacial = np.asarray(
            getattr(self.glaciation, "erosion_m", np.zeros(self.land.shape)),
            dtype=float).reshape(-1)
        max_glacial = max(float(getattr(cfg, "glacial_max_erosion_m", 185.0)), 1.0)
        # What each reach carries: BQART (Syvitski and Milliman 2007, as the
        # deltas use it, world/delta_building.py) from the channel ground
        # above it, with its glaciers' share of the basin raising the load.
        from .delta_building import sediment_load_mt_yr
        routing = np.asarray(
            getattr(self, "routing_elevation", self.elev), dtype=float).reshape(-1)
        ice_cover = np.asarray(
            getattr(self.glaciation, "intensity", np.zeros(self.land.shape)),
            dtype=float).reshape(-1)
        catchment = upstream_catchment(
            reaches, routing, np.asarray(self.temp, dtype=float).reshape(-1), ice_cover)
        # Gravel comes off the slopes above a reach, not only its channels.
        ground_top = catchment_top(
            np.asarray(self.channel_downstream, dtype=np.int64).reshape(-1),
            np.asarray(self.channel_order, dtype=np.int64), self.land.reshape(-1),
            routing, np.asarray(self.lake, dtype=bool).reshape(-1))
        tree_km2 = np.asarray(
            getattr(self, "channel_drainage_km2", self.drainage_km2), dtype=float).reshape(-1)
        step_km = np.asarray(self.channel_step_km, dtype=float).reshape(-1)
        braid_concentration = braiding_concentration(cfg.channel_braiding_threshold)
        owned = own_paths(reaches)
        land_flat = self.land.reshape(-1)
        from .channel_wander import valley_width_field
        from .river_course import _clip, meander_sinuosity_target
        valley_w_cells = valley_width_field(
            self.elev, self.land, float(g.dlat_km), wraps_x=True, wraps_y=False
        ).reshape(-1)

        maturity = float(np.clip(
            np.log1p(float(cfg.landscape_erosional_age_myr)) / np.log(81.0),
            0.0, 1.0))
        for reach in reaches:
            path = full_path = np.asarray(reach["path"], dtype=np.int64)
            if reach.get("distributary_of") is not None:
                # Measured on its own cells, not on the trunk's branch cell.
                path = path[1:]
            land_path = path[land_flat[path]]
            sample = land_path if land_path.size else path[:1]
            # Its flow is read on its own cells: the confluence it ends at
            # already carries the water of every reach meeting there.
            own = owned[int(reach["id"])]
            own = own[land_flat[own]]
            flow = own if own.size else sample
            mean_q = float(np.fmax.reduce(q_mean[flow]))
            minimum_q = float(np.fmin.reduce(q_min[flow]))
            peak_q = float(np.fmax.reduce(q_peak[flow]))
            slope = _reach_median(np.maximum(slope_field[sample], 0.0))
            variability = peak_q / max(mean_q, 1e-6)
            permanence = minimum_q / max(mean_q, 1e-6)
            valley_cells = _reach_median(valley_w_cells[sample])
            valley_km = valley_cells * float(g.dlat_km)
            ice = _reach_median(glacial[sample] / max_glacial)
            base_conf = float(_clip(
                0.18 + 18.0 * slope + 0.28 * ice, 0.0, 1.0))
            if slope > 0.010 or base_conf > 0.78:
                # Steep or glacially confined valleys stay strictly neutral.
                confinement = base_conf
            else:
                # Narrow valleys confine low-gradient reaches; wide flat
                # valleys open up room for floodplains and sweeping meanders.
                valley_conf = float(_clip(1.0 - (valley_cells - 1.5) / 5.5, 0.0, 1.0))
                confinement = float(_clip(0.55 * base_conf + 0.45 * valley_conf, 0.0, 1.0))
            sediment = float(_clip(
                float(cfg.sediment_supply_scale)
                * (0.18 + 12.0 * slope
                   + 0.42 * ice),
                0.0, 1.0))
            cohesion = float(_clip(
                float(cfg.bank_cohesion_scale)
                * (0.28 + 3.2 * _reach_median(vegetation[sample])
                   + 0.22 * (1.0 - _reach_median(permeability[sample]))),
                0.0, 1.0))
            # A braided reach: a flood season (peak well above the mean), a
            # channel steep enough for its flood to braid its bed, and more
            # sediment in each cubic metre of the flood than one thread can
            # carry. The bed is sand where no gravel reaches it.
            above = catchment[int(reach["id"])]
            mean_km3_yr = mean_q * 365.25 * 86400.0 / 1e9
            load_mt_yr = sediment_load_mt_yr(
                mean_km3_yr, float(np.fmax.reduce(tree_km2[flow])),
                above["relief_m"] / 1000.0, above["temperature_c"],
                float(cfg.sediment_supply_scale) * (1.0 + 9.0 * above["ice_share"]))
            concentration = load_mt_yr / max(mean_km3_yr, 1e-9)
            run_km = float(np.sum(step_km[sample[:-1]])) if sample.size > 1 else 0.0
            gradient = (max(float(routing[sample[0]] - routing[sample[-1]]), 0.0)
                        / (run_km * 1000.0) if run_km > 0.0 else slope)
            bankfull = max(peak_q, mean_q, 0.01)
            depth_m = float(_clip(0.42 * bankfull ** 0.30, 0.18, 45.0))
            bed = channel_bed(gradient, depth_m,
                              float(np.max(ground_top[flow])) - float(routing[sample[-1]]))
            grain = bed_grain_m(gradient, depth_m, bed)

            if slope > 0.010 or confinement > 0.78:
                morphology = "confined"
                sinuosity = 1.05
            elif (variability > 1.55
                  and flood_concentration(concentration, variability) >= braid_concentration
                  and gradient >= braiding_gradient(bankfull, bed)):
                morphology = "braided"
                sinuosity = 1.10
            elif (slope < 0.00035 and cohesion > 0.62 and sediment < 0.45
                  and confinement < 0.38 and mean_q > 220.0
                  and permanence > 0.52):
                morphology = "anastomosing"
                sinuosity = 1.28
            elif slope < MEANDER_MAX_SLOPE and confinement < 0.62:
                morphology = "meandering"
                sinuosity = meander_sinuosity_target(
                    slope, mean_q, valley_km, confinement=confinement,
                    maturity=maturity)
            else:
                morphology = "wandering"
                sinuosity = 1.10 + 0.16 * maturity

            # Regional hydraulic-geometry relationships.  Exact cross-sections
            # are unresolved, but downstream reaches are now consistently wider
            # and deeper in physical units rather than only thicker ink.
            width_m = float(_clip(4.8 * bankfull ** 0.50, 1.2, 2600.0))
            floodplain_km = float(_clip(
                width_m / 1000.0 * (8.0 + 34.0 * (1.0 - confinement))
                * float(cfg.floodplain_development), 0.0, 95.0))
            step_km = np.asarray(self.channel_step_km, dtype=float).reshape(-1)
            length_km = (float(np.sum(step_km[full_path[:-1]]))
                         if full_path.size > 1 else 0.0)

            # The reach's own envelope (largest mean, lowest low, highest peak
            # anywhere along it) sizes the channel; where it ends -- a river
            # mouth, a lake shore, above a confluence -- is its last own cell's
            # flow, which a split or a lake upstream can leave smaller.
            end_q = float(q_mean[flow[-1]])
            reach.update({
                "end_mean_discharge_m3s": end_q,
                "mean_discharge_m3s": mean_q,
                "minimum_discharge_m3s": minimum_q,
                "peak_discharge_m3s": peak_q,
                "variability": variability,
                "permanence": permanence,
                "slope": slope,
                "confinement": confinement,
                "sediment_supply": sediment,
                "sediment_concentration_kg_m3": concentration,
                "channel_gradient": gradient,
                "bed": bed,
                "bed_d50_mm": round(grain * 1000.0, 3),
                "bank_cohesion": cohesion,
                "morphology": morphology,
                "sinuosity_target": sinuosity,
                "bankfull_width_m": width_m,
                "bankfull_depth_m": depth_m,
                "floodplain_width_km": floodplain_km,
                "valley_width_km": round(valley_km, 3),
                "length_km": length_km,
            })

        orders, self.lake_stream_order = strahler_orders(
            reaches, getattr(self, "lake_reach_links", None))
        for reach in reaches:
            rid = int(reach["id"])
            reach["stream_order"] = int(max(orders[rid], 1))
            reach["geometry_xy"] = None

        # Rasterize the canonical graph back into queryable physical fields.
        # Shared confluence cells retain the largest hierarchy/dimensions.
        shape = self.land.shape
        self.stream_order = np.zeros(shape, dtype=np.int16)
        self.channel_morphology_id = np.zeros(shape, dtype=np.int8)
        self.channel_bed_id = np.zeros(shape, dtype=np.int8)
        self.channel_width_m = np.zeros(shape, dtype=np.float32)
        self.channel_depth_m = np.zeros(shape, dtype=np.float32)
        self.floodplain_width_km = np.zeros(shape, dtype=np.float32)
        flat_order = self.stream_order.reshape(-1)
        flat_morphology = self.channel_morphology_id.reshape(-1)
        flat_bed = self.channel_bed_id.reshape(-1)
        flat_width = self.channel_width_m.reshape(-1)
        flat_depth = self.channel_depth_m.reshape(-1)
        flat_floodplain = self.floodplain_width_km.reshape(-1)
        for reach in sorted(reaches, key=lambda value: (
                int(value["stream_order"]), float(value["mean_discharge_m3s"]))):
            cells = np.asarray(reach["path"], dtype=np.int64)
            cells = cells[self.is_river.reshape(-1)[cells]]
            if cells.size == 0:
                continue
            flat_order[cells] = np.maximum(
                flat_order[cells], int(reach["stream_order"]))
            flat_morphology[cells] = CHANNEL_MORPHOLOGY_IDS[
                str(reach["morphology"])]
            flat_bed[cells] = CHANNEL_BED_IDS[str(reach["bed"])]
            flat_width[cells] = np.maximum(
                flat_width[cells], float(reach["bankfull_width_m"]))
            flat_depth[cells] = np.maximum(
                flat_depth[cells], float(reach["bankfull_depth_m"]))
            flat_floodplain[cells] = np.maximum(
                flat_floodplain[cells], float(reach["floodplain_width_km"]))

        if not self.draw_courses:
            self.river_geometry_diagnostics = {"reach_count": len(reaches), "drawn": False}
            return
        from .hydrology_export import drawn_values
        from .river_course import courses_for_reaches, GEOMETRY_MODEL_VERSION
        # Drawn from the values the saved graph keeps, so every later drawing
        # of this world has these very courses.
        drawn = [{**reach, **drawn_values(reach)} for reach in reaches]
        courses_for_reaches(
            drawn, self.g.w, self.g.h,
            land=np.asarray(self.land, dtype=bool),
            water=np.asarray(getattr(self, "water", np.zeros(self.land.shape)), dtype=bool),
            elevation=self.elev, lake=np.asarray(self.lake, dtype=bool),
            flow_angle=getattr(self, "flow_angle_rad", None),
            dlon_km=self.g.dlon_km, dlat_km=float(self.g.dlat_km),
            meander_scale=float(self.cfg.channel_meander_scale),
            seed=int(getattr(self.cfg, "seed", 0)), memo=self.course_memo,
            receiver=getattr(self, "channel_downstream", None))
        for reach, row in zip(reaches, drawn):
            reach.update((name, value) for name, value in row.items()
                         if name.startswith("geometry_") or name.endswith("_xy"))
        for reach in reaches:
            if reach.get("geometry_xy") is None:
                reach["geometry_xy"] = self._reach_geometry(reach)
        turns = 0
        orthogonal = 0
        for reach in reaches:
            points = np.asarray(reach["geometry_xy"], dtype=float)
            if len(points) < 3:
                continue
            vectors = np.diff(points, axis=0)
            norms = np.linalg.norm(vectors, axis=1)
            valid = (norms[:-1] > 1e-8) & (norms[1:] > 1e-8)
            if not valid.any():
                continue
            cosines = np.einsum("ij,ij->i", vectors[:-1], vectors[1:]) / np.maximum(
                norms[:-1] * norms[1:], 1e-9)
            turns += int(valid.sum())
            orthogonal += int((valid & (np.abs(cosines) < 0.08)).sum())
        self.river_geometry_diagnostics = {
            "reach_count": len(reaches),
            "geometry_model_version": GEOMETRY_MODEL_VERSION,
            "terrain_fallback_legs": sum(r.get("geometry_terrain_fallback_legs", 0) for r in reaches),
            "terrain_fallback_reaches": sum(bool(r.get("geometry_terrain_fallback")) for r in reaches),
            "orthogonal_turns": orthogonal,
            "routed_turns": turns,
            "orthogonal_turn_share": round(orthogonal / max(turns, 1), 6),
            "geometry": "shared river course: terrain-constrained centripetal spline and wander, native-leg fallback and polar projected parts",
        }

    def _reach_geometry(self, reach):
        """The reach's continuous course, from the shared river-course model."""
        from .river_course import reach_course
        water = np.asarray(getattr(self, "water", np.zeros(self.land.shape)), dtype=bool)
        return reach_course(
            np.asarray(reach["path"], dtype=np.int64), self.g.w, self.g.h,
            attributes=reach, land=np.asarray(self.land, dtype=bool), water=water,
            elevation=self.elev, lake=np.asarray(self.lake, dtype=bool),
            flow_angle=getattr(self, "flow_angle_rad", None),
            dlon_km=self.g.dlon_km, dlat_km=float(self.g.dlat_km),
            meander_scale=float(self.cfg.channel_meander_scale))

    # ------------------------------------------------------------------

    def _past_lake_mouths(self, short_to_sea):
        """The stretches below lakes by which named rivers reach the sea.

        A course runs on through a lake to the sea with no traced river below
        it (world/river_courses.py) where the stretch from the lake's outlet
        to the coast is shorter than a traced river. That stretch is the
        river's lowest reach, ending at its mouth.
        """
        out = []
        for course in getattr(self, "river_courses", None) or []:
            members = course.get("members") or []
            if course.get("terminal_kind") != "ocean" or not members:
                continue
            if self.rivers[members[-1]].get("terminal_kind") != "lake":
                continue
            stretch = short_to_sea.get(int(course["key"]))
            if stretch is not None:
                out.append(stretch)
        return out

    def find_deltas(self, rivers):
        """
        Which mouths build a delta, decided by the simulation rather than the pen.

        A delta forms where a big river arrives with almost no gradient left and
        drops its load onto a shelf shallow enough to build on. All three of
        those are already fields here, so the renderer never has to guess: it
        asks, and draws a fan only where one is owed. The load is measured
        (world/delta_building.py, BQART), and a mouth whose load could not
        build even a small delta on its own shelf is an estuary, not a delta.

        A mouth the build has already built a fan at (``built_deltas``) is a
        delta by definition, whatever its new mouth looks like. A described
        region that asks for a delta (``delta_requests``) relaxes the size
        and gradient tests for the largest river reaching the sea inside it;
        a mouth over deep water still builds nothing.

        Returns the mouth cell, the outward bearing of the channel, how far the
        fan reaches, the river's last land cell (``apex``) and its load.
        """
        from .delta_building import (MIN_AREA_KM2, potential_area_km2,
                                     reach_km as fan_reach, river_load)
        g, cfg = self.g, self.cfg
        h, w = g.h, g.w
        routing_land = np.asarray(getattr(self, "routing_land", self.land), dtype=bool)
        land_flat = np.asarray(self.land, dtype=bool).reshape(-1)
        # A river crossing a built fan, at its apex or anywhere on it, ends
        # in that delta; the largest such river (listed first) keeps it.
        built = {}
        for index, fan in enumerate(getattr(self, "built_deltas", None) or []):
            for cell in [fan["apex"], *fan["cells"]]:
                built[int(cell)] = (index, fan)
        # A tide-dominated mouth the build found no room for bars at stays an
        # estuary (world/delta_building.py, ``estuary_mouths``): no delta is owed,
        # nor beside it, where the drowned funnel moves the mouth a cell.
        estuary = set()
        for e in getattr(self, "estuary_mouths", None) or []:
            for key in ("apex", "mouth"):
                ey, ex = divmod(int(e[key]), w)
                estuary.update(yy * w + (ex + dx) % w for yy in range(max(0, ey - 1), min(h, ey + 2))
                               for dx in (-1, 0, 1))
        recorded = set()
        arms = {}
        for arm in (getattr(self, "delta_routing", None) or {}).get("arms") or []:
            arms[arm["delta"]] = arms.get(arm["delta"], 0) + 1
        requested = self._requested_delta_rivers(rivers)
        outcomes = {}
        out = []
        for index, r in enumerate(rivers):
            path = r["path"]
            region = requested.get(index)
            mouth = int(path[-1])
            my, mx = divmod(mouth, w)
            if routing_land[my, mx]:
                continue                    # ends in a sink, not at the sea
            b = int(path[-2])
            by, bx = divmod(b, w)
            # Outward bearing, from the last land cell to the mouth.
            dy, dx = my - by, mx - bx
            if dx > w // 2:
                dx -= w
            if dx < -w // 2:
                dx += w
            if dy == 0 and dx == 0:
                continue
            fan = next((built[int(c)] for c in path if int(c) in built), None)
            if fan is None and region is None and any(int(c) in estuary for c in path):
                continue                    # the tide keeps this mouth an estuary
            if fan is not None:
                fan_index, record = fan
                if fan_index in recorded:
                    continue
                recorded.add(fan_index)
                out.append({"row": my, "col": mx, "dy": float(dy), "dx": float(dx),
                            "drainage_km2": r["drainage_km2"],
                            "reach_km": float(record["reach_km"]),
                            "apex": int(record["apex"]), "built": True,
                            "fan_index": fan_index,
                            "fan_area_km2": float(record["area_km2"]),
                            "fan_cells": list(record["cells"]),
                            "sediment_mt_yr": float(record["sediment_mt_yr"]),
                            "distributaries": int(arms.get(fan_index, 1)),
                            "form": record.get("form", "river"),
                            "requested": record.get("requested")})
                continue
            if region is None and r["drainage_km2"] < cfg.delta_min_drainage_km2:
                continue
            if self.elev[my, mx] < cfg.delta_max_depth_m:
                if region is not None:
                    outcomes[region] = {
                        "built": False, "river_drainage_km2": round(float(r["drainage_km2"]), 1),
                        "reason": "the main river here drops straight into deep water"}
                continue                    # drops straight into deep water
            # Slope over the last stretch of channel, in m per m.
            a = int(path[max(0, len(path) - 6)])
            ay, ax = divmod(a, w)
            drop = float(self.elev[ay, ax] - self.elev[by, bx])
            run_km = 0.0
            step_km = np.asarray(self.channel_step_km, dtype=float).reshape(-1)
            for k in range(max(0, len(path) - 6), len(path) - 2):
                run_km += float(step_km[int(path[k])])
            slope = drop / max(run_km * 1000.0, 1.0)
            if region is None and slope > cfg.delta_max_slope:
                continue
            last_land = b if land_flat[b] else int(path[-3])
            load = river_load(self, r, last_land)
            area = potential_area_km2(load["volume_m3"], -float(self.elev[my, mx]))
            if region is None and area < MIN_AREA_KM2:
                continue
            reach = float(np.clip(1.25 * fan_reach(max(area, MIN_AREA_KM2)),
                                  0.25 * cfg.delta_reach_km, cfg.delta_reach_km))
            out.append({"row": my, "col": mx, "dy": float(dy), "dx": float(dx),
                        "drainage_km2": r["drainage_km2"], "reach_km": reach,
                        "apex": int(last_land), "built": False,
                        "approach": [int(c) for c in path[:list(path).index(last_land)][-4:]],
                        "sediment_mt_yr": load["sediment_mt_yr"],
                        "volume_m3": load["volume_m3"],
                        # What the tide's reach up the channel is measured on
                        # (delta_building.delta_form).
                        "discharge_m3s": load["discharge_km3_yr"] * 1e9 / (365.25 * 86400.0),
                        "slope": max(slope, 0.0),
                        "potential_area_km2": area, "requested": region})
        for row in getattr(self, "delta_requests", None) or []:
            if row["id"] not in set(requested.values()):
                outcomes.setdefault(row["id"], {
                    "built": False, "reason": "no river reaches the sea inside this region"})
        self.delta_request_outcomes = outcomes
        return out

    def _requested_delta_rivers(self, rivers):
        """River index -> the described region asking for a delta at its mouth.

        Each region asks for one: the largest river reaching the sea whose
        mouth, or the last land cell before it, lies inside the drawn shape.
        """
        requests = getattr(self, "delta_requests", None) or []
        if not requests:
            return {}
        w = self.g.w
        found = {}
        for request in requests:
            mask = np.asarray(request["mask"], dtype=bool).reshape(-1)
            best = None
            for index, r in enumerate(rivers):
                path = r["path"]
                if (r.get("terminal_kind", "ocean") != "ocean" or len(path) < 2
                        or not (mask[int(path[-1])] or mask[int(path[-2])])):
                    continue
                if index in found:
                    continue
                if best is None or r["drainage_km2"] > rivers[best]["drainage_km2"]:
                    best = index
            if best is not None:
                found[best] = request["id"]
        return found

    # ------------------------------------------------------------------

    def erode(self, strength=1.0, *, valley_mask=None):
        """One round of stream-power incision plus hillslope diffusion.

        The arithmetic lives in `erosion_increment` so the Erosion Lab can
        preview exactly what a run would do rather than an approximation of
        it. A lab that models the model is worse than no lab.
        """
        from .erosion_flow import erosion_routing, MODEL_VERSION
        sources = self.land if self.sealed is None else self.land & ~self.sealed
        # Valleys are cut where the rivers will wander (world/erosion_flow.py).
        obs = getattr(self, 'observations', None)
        heads = self.elev if obs is None else obs.water_surface(self.elev,self.land)
        drainage, receiver = erosion_routing(self.g, heads, self.land, source_mask=sources,
                                             seed=int(getattr(self.cfg, "seed", 0)))
        self.elev = erosion_increment(
            self.g, self.elev, self.land, drainage, self.max_slope,
            self.cfg, strength=strength, receiver=receiver)["elevation"]
        lines = getattr(self, "channel_inclusion_mask", None) if valley_mask is None else valley_mask
        if lines is not None and np.any(lines):
            # A river the author holds to a line cuts its valley along it
            # (world/river_inclusion.carve_valleys).
            from .river_inclusion import carve_valleys
            before = self.elev
            # Not on heights the author gave: their rivers lie in their own
            # valleys already (world/river_guide.shape_ground).
            kept = getattr(self, "line_ground_kept", None)
            self.elev = carve_valleys(self.g, self.elev, self.land,
                                      lines if kept is None else np.asarray(lines, bool) & ~kept,
                                      downstream=getattr(self, "line_downstream", None))
        self.erosion_flow_model_version = MODEL_VERSION
        if self.terrain_protection is not None:
            self.terrain_protection.restore(self.elev)
        if lines is not None and np.any(lines):
            # What the valleys took, after any kept ground is put back.
            self.line_valley_cut_m = (np.maximum(before - self.elev, 0.)
                                      + getattr(self, "line_valley_cut_m", 0.))
        return self.elev

    # ------------------------------------------------------------------

    def observe_finite_water(self, *, completed_steps, initial_depth_m,
                             steps_per_season=3, ocean_level_m=0., **kwargs):
        """Observe explicit elapsed liquid forcing before source compaction.

        Returns a separate finite product, leaving this annual proxy and all
        its consumers unchanged. Call on final terrain/climate at completion;
        neither old lake paint nor an automatic spin-up supplies the origin.
        """
        from .finite_hydrology import FiniteHydrologyObservation
        return FiniteHydrologyObservation.from_hydrology(
            self, completed_steps=completed_steps, initial_depth_m=initial_depth_m,
            steps_per_season=steps_per_season, ocean_level_m=ocean_level_m, **kwargs)

    def export_fields(self):
        """Return stable, lossless cell fields for the saved world archive."""

        fields = {
            'hydrology_conditioning_schema': np.asarray(
                getattr(self, 'conditioning_diagnostics', {}).get('model_version', 1), dtype=np.int16),
            "snow_model_version": np.asarray(
                getattr(self, "snow_model_version", 1), dtype=np.int16),
            "groundwater_model_version": np.asarray(
                getattr(self, "groundwater_model_version", 1), dtype=np.int16),
            "lake_routing_schema": np.asarray(self.lake_routing["model_version"], dtype=np.int16),
            "hydrology_runoff_source": self.land.copy(),
            "drainage_km2": self.drainage_km2.astype(np.float32),
            "is_river": self.is_river,
            "lake": self.lake,
            "salt_pan": self.salt_pan,
        }
        if getattr(self, 'sealed_runoff_schema', None) == 1:
            fields.update(sealed_runoff_schema=np.asarray(1, dtype=np.int16),
                          sealed_runoff_mask=self.sealed.copy(),
                          sealed_glacier_melt_mm_yr=self.sealed_glacier_melt_mm_yr.astype(np.float32),
                          sealed_urban_loss_mm_yr=self.sealed_urban_loss_mm_yr.astype(np.float32))
        if getattr(self,'terrain_slope_model_version',None) == 1:
            fields.update({
                'terrain_slope_schema': np.asarray(1,dtype=np.int16),
                'terrain_slope_m_m': np.asarray(self.terrain_slope_m_m,dtype=np.float32),
            })
        if getattr(self, 'erosion_flow_model_version', None) is not None:
            fields.update({'erosion_flow_model_version': np.asarray(
                self.erosion_flow_model_version, dtype=np.int16)})
        if getattr(self, 'groundwater_flux_schema', None) == 1:
            fields.update({
                'groundwater_flux_schema': np.asarray(1, dtype=np.int16),
                'groundwater_recharge_mm_yr': np.asarray(self.groundwater_recharge_mm_yr, dtype=np.float32),
                'groundwater_baseflow_mm_yr': np.asarray(self.groundwater_baseflow_mm_yr, dtype=np.float32),
            })
        fields.update({
            # Preserve the actual routing surface, including sub-millimetre
            # flat gradients. Float32 can erase their ordering at high elevation.
            "hydrology_routing_elevation_m": np.asarray(self.routing_elevation, dtype=np.float64),
            "hydrology_filled_elevation_m": np.asarray(self.filled, dtype=np.float64),
            "flow_angle_rad": self.flow_angle_rad.astype(np.float32),
            "flow_receiver_a": self.flow_receiver_a.astype(np.int32),
            "flow_receiver_b": self.flow_receiver_b.astype(np.int32),
            "flow_fraction_a": self.flow_fraction_a.astype(np.float32),
            "flow_fraction_b": self.flow_fraction_b.astype(np.float32),
            # The one receiver each cell's channel follows; drainage_km2 is
            # area accumulated along it (scientific_validation checks this).
            "channel_receiver": np.asarray(
                self.channel_downstream, dtype=np.int32).reshape(self.land.shape),
            "drainage_basin_id": self.drainage_basin_id.astype(np.int32),
            "depression_id": self.depression_id.astype(np.int32),
            "depression_depth_m": self.depression_depth.astype(np.float32),
            "lake_id": self.lake_id.astype(np.int32),
            "lake_regime_id": self.lake_regime_id.astype(np.int8),
            "lake_depth_m": self.lake_depth.astype(np.float32),
            "lake_outlet": self.lake_outlet,
            "runoff_annual_mm": self.runoff_annual_mm.astype(np.float32),
            "snowpack_mm": self.snowpack_mm.astype(np.float32),
            "snowmelt_fraction": self.snowmelt_fraction.astype(np.float32),
            "groundwater_storage_mm": self.groundwater_storage_mm.astype(np.float32),
            "substrate_permeability": self.substrate_permeability.astype(np.float32),
            "permafrost_fraction": self.permafrost_fraction.astype(np.float32),
            "discharge_mean_m3s": self.discharge_mean_m3s.astype(np.float32),
            "discharge_min_m3s": self.discharge_min_m3s.astype(np.float32),
            "discharge_peak_m3s": self.discharge_peak_m3s.astype(np.float32),
            "permanence_index": self.permanence_index.astype(np.float32),
            "channel_regime_id": self.channel_regime_id.astype(np.int8),
            "stream_order": self.stream_order.astype(np.int16),
            "channel_morphology_id": self.channel_morphology_id.astype(np.int8),
            "channel_bed_id": self.channel_bed_id.astype(np.int8),
            "channel_width_m": self.channel_width_m.astype(np.float32),
            "channel_depth_m": self.channel_depth_m.astype(np.float32),
            "floodplain_width_km": self.floodplain_width_km.astype(np.float32),
        })
        for key in ("snowpack_initial_mm", "snow_accumulation_mm_yr"):
            if hasattr(self, key):
                fields[key] = np.asarray(getattr(self, key), dtype=np.float32)
        if hasattr(self, "snow_reflection_seasonal_fraction"):
            from .snow_reflection import SEASONS, VERSION_FIELD
            names = tuple(self.snow_reflection_season_names)
            if names in (SEASONS, ('annual',)):
                fields[VERSION_FIELD] = np.asarray(self.snow_reflection_model_version, dtype=np.int16)
                for name, values in zip(names, self.snow_reflection_seasonal_fraction):
                    fields[f'snow_reflection_{name}_fraction'] = np.asarray(values, dtype=np.float32)
        if getattr(self, 'surface_liquid_schema', None) == 1:
            fields.update({
                'surface_liquid_schema': np.asarray(1, dtype=np.int16),
                'surface_liquid_annual_mm': np.asarray(self.surface_liquid_annual_mm, dtype=np.float32),
            })
            if tuple(self.surface_liquid_season_names) == ('midwinter', 'spring', 'midsummer', 'autumn'):
                for key, values in zip(self.surface_liquid_season_names, self.surface_liquid_seasonal_mm):
                    fields[f'surface_liquid_{key}_mm'] = np.asarray(values, dtype=np.float32)
        if hasattr(self, "terrain_repair_delta_m"):
            fields.update({
                "drainage_terrain_schema": np.asarray(getattr(self, "terrain_repair_model_version", 1), dtype=np.int16),
                "drainage_terrain_delta_m": np.asarray(self.terrain_repair_delta_m, dtype=np.float64),
                "drainage_terrain_before_m": np.asarray(self.terrain_repair_before_m, dtype=np.float32),
                "drainage_terrain_protected": np.asarray(self.terrain_repair_protected, dtype=bool),
            })
            # Fans the build laid out into the sea after the repair: their own
            # ground, so the repair's record still describes the repair.
            built = np.zeros(self.land.size, dtype=bool)
            for fan in getattr(self, "built_deltas", None) or []:
                built[np.asarray(fan["cells"], dtype=np.int64)] = True
            fields["delta_built_ground"] = built.reshape(self.land.shape)
            # Outlets humid basins cut after the repair (world/basin_outlets.py):
            # their own ground, exact, zero or negative.
            incised = getattr(self, "outlet_incision_m", None)
            if incised is not None:
                fields["outlet_incision_m"] = np.asarray(incised, dtype=np.float64)
            # Valleys the sea drowned and funnels the tide opened after the
            # repair (world/coastal_forms.py): their own ground too, exact.
            formed = getattr(self, "coastal_form_m", None)
            if formed is not None:
                fields["coastal_form_m"] = np.asarray(formed, dtype=np.float64)
            # Barriers, spits and atoll islands the sea built and the lagoons
            # behind them (world/coastal_deposits.py), exact, with the kinds
            # and densities child maps draw from.
            deposited = getattr(self, "coastal_deposit_m", None)
            if deposited is not None:
                fields["coastal_deposit_m"] = np.asarray(deposited, dtype=np.float64)
            from .coastal_deposits import FIELD_DTYPES
            for name, dtype in FIELD_DTYPES.items():
                values = getattr(self, name, None)
                if values is not None:
                    fields[name] = np.asarray(values, dtype=dtype)
        season_keys = ("midwinter", "spring", "midsummer", "autumn")
        for index, key in enumerate(season_keys):
            if index < self.runoff_seasonal_mm.shape[0]:
                fields[f"runoff_{key}_mm"] = self.runoff_seasonal_mm[
                    index].astype(np.float32)
            if index < self.discharge_seasonal_m3yr.shape[0]:
                seconds = (float(self.cfg.year_length_days)
                           * float(self.cfg.day_length_hours) * 3600.0
                           * max(float(self.discharge_season_weights[index]), 1e-6))
                fields[f"discharge_{key}_m3s"] = (
                    self.discharge_seasonal_m3yr[index] / seconds).astype(np.float32)
        return fields

    # ------------------------------------------------------------------

    def run(self, erosion_passes=None, *, water=True, valley_profiles=()):
        """Erode, then settle water and trace rivers on the final terrain.

        ``water=False`` stops after the erosion passes; ``settle_water``
        does the rest later, for a caller that may not need it.
        """
        if erosion_passes is None:
            erosion_passes = self.cfg.erosion_passes
        # Erosion reads only actual-ground slope and catchment area; water is
        # settled once, on the final terrain.
        ordinary = None
        if valley_profiles:
            ordinary = self.channel_inclusion_mask.copy()
            for channel, _, _ in valley_profiles:
                ordinary &= ~channel
        for _ in range(erosion_passes):
            self.flow_directions()
            self.erode(valley_mask=ordinary)
        if valley_profiles:
            # A specified cut is the total depth irrespective of the number
            # of erosion passes. Overlapping valleys take the deeper cut.
            from .river_inclusion import carve_valleys
            before = self.elev
            for channel, taper, depth in valley_profiles:
                carved = carve_valleys(self.g, before, self.land, channel,
                                       depth=depth, bank_taper=taper)
                self.elev = np.minimum(self.elev, carved)
            if self.terrain_protection is not None:
                self.terrain_protection.restore(self.elev)
            self.line_valley_cut_m = (np.maximum(before - self.elev, 0.)
                                      + getattr(self, "line_valley_cut_m", 0.))
        if water:
            self.settle_water()
        return self

    def settle_water(self):
        """Lakes, discharge and rivers on the current terrain."""
        self.fill_depressions()
        self.settle_lakes()
        self.trace_rivers()
        return self

    def settle_lakes(self):
        """Lakes and their water budgets on the current terrain, no rivers.

        Without the depression inventory, the lake records carry no
        ``basin_id``; ``settle_water`` takes the inventory first.
        """
        self.flow_directions()
        self._prepare_sources()
        self.classify_water()
        return self
