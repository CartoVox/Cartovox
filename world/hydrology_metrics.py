"""Hydrology validation metrics measured before any retuning (Phase 8.3).

Every metric here is descriptive.  None of them changes routing, carving, or
display extraction; they exist so a change to the river model can be argued
from measurements rather than from a prettier map.  Earth reference ranges
are quoted only as broad plausibility bands for a regional, non-CFD model,
each with its source in ``REFERENCE_SOURCES``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np

from .manifest import read_json


HYDROLOGY_METRICS_SCHEMA_VERSION = 3
SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: Broad Earth-like plausibility bands used only to label a measurement.
REFERENCE_RANGES = {
    "bifurcation_ratio_mean": (3.0, 5.0),
    "bifurcation_ratio_tokunaga": (3.0, 5.0),
    "hack_exponent": (0.5, 0.7),
    "hypsometric_integral_mean": (0.2, 0.6),
    "reach_uphill_share": (0.0, 0.05),
    "seasonal_flow_closure": (0.0, 0.05),
    "water_balance_ratio": (0.5, 1.5),
    "delta_coastal_share": (1.0, 1.0),
}

#: Where each band comes from. Three are Earth measurements from the papers
#: that defined the quantity; four are CartoVox's own tolerances on things
#: Earth gets exactly right, and are labelled as such rather than dressed up
#: as observations.
REFERENCE_SOURCES = {
    "bifurcation_ratio_mean": (
        "Horton, R. E. (1945), Erosional development of streams and their drainage "
        "basins, GSA Bulletin 56, 275–370; Strahler, A. N. (1957), Quantitative "
        "analysis of watershed geomorphology, Transactions AGU 38, 913–920."),
    "bifurcation_ratio_tokunaga": (
        "Horton (1945) and Strahler (1957), as above, for the 3–5 band; the ratio "
        "is read from side-branching as in Tokunaga, E. (1978), Consideration on "
        "the composition of drainage networks and their evolution, Geographical "
        "Reports of Tokyo Metropolitan University 13, and Peckham, S. D. "
        "(1995), New results for self-similar trees with applications to river "
        "networks, Water Resources Research 31, 1023–1029."),
    "hack_exponent": (
        "Hack, J. T. (1957), Studies of longitudinal stream profiles in Virginia and "
        "Maryland, USGS Professional Paper 294-B (about 0.6); Rigon, R. et al. "
        "(1996), On Hack's law, Water Resources Research 32, 3367–3374."),
    "hypsometric_integral_mean": (
        "Strahler, A. N. (1952), Hypsometric (area-altitude) analysis of erosional "
        "topography, GSA Bulletin 63, 1117–1142."),
    "reach_uphill_share": (
        "CartoVox tolerance, not an observation: water does not run uphill, and "
        "the allowance is for display resampling of the delivered elevation."),
    "seasonal_flow_closure": (
        "CartoVox tolerance, not an observation: the four seasons must average "
        "to the annual flow."),
    "water_balance_ratio": (
        "CartoVox tolerance, not an observation: water entering the sea against "
        "land runoff, with room for evaporation from lakes and closed basins."),
    "delta_coastal_share": (
        "By definition: a delta is built where a river meets standing water, so "
        "every delta's mouth should touch the sea."),
}

#: Metrics reported without a band, and why.
UNBANDED = {
    "stream_order_max": (
        "Depends on the scale the network is read at: Strahler order grows as "
        "finer tributaries are resolved (the Amazon is commonly given as order 12 "
        "on detailed maps), so a grid tens of kilometres across cannot be held to "
        "an Earth figure. Reported, not judged."),
    "bifurcation_ratio_basin_median": (
        "A finite-size figure: a basin of three or four orders is fitted through "
        "its outlet order, whose count is one by definition, so the fit reads low "
        "whatever the branching. A perfect Horton network with a ratio of 4 reads "
        "3.3 at order three and 3.5 at order four, and this grid's basins mostly "
        "stop at order three. The Tokunaga ratio is the one judged. Reported, not "
        "judged."),
}

HYDROLOGY_METRIC_LABELS = {
    "bifurcation_ratio_mean": "mean Strahler bifurcation ratio (all reaches pooled)",
    "bifurcation_ratio_tokunaga": "Horton bifurcation ratio implied by side-branching",
    "bifurcation_ratio_basin_median": "median per-basin Horton bifurcation ratio",
    "hack_exponent": "Hack's law exponent (length vs basin area)",
    "hypsometric_integral_mean": "mean basin hypsometric integral",
    "reach_uphill_share": "share of reaches ending higher on displayed terrain",
    "seasonal_flow_closure": "seasonal discharge closure (relative)",
    "water_balance_ratio": "water entering the sea / land runoff volume",
    "delta_coastal_share": "deltas whose mouth touches the sea",
    "stream_order_max": "maximum Strahler order",
}


def _cell_of(value: Any) -> int:
    if isinstance(value, Mapping):
        value = value.get("cell", -1)
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _reach_order(reach: Mapping[str, Any]) -> int:
    try:
        return int(reach.get("stream_order") or 0)
    except (TypeError, ValueError):
        return 0


def network_downstream(reach: Mapping[str, Any]) -> int:
    """The reach this reach's water flows into next, or -1.

    A visible channel stops at a lake shore, so the saved ``downstream_reach``
    is -1 for a river entering a lake; ``lake_outlet_reach`` names the reach
    the lake's water enters again, which is where the network continues.
    A river under built ground continues at ``culvert_outlet_reach``.
    """

    for key in ("downstream_reach", "lake_outlet_reach", "culvert_outlet_reach"):
        value = reach.get(key)
        try:
            value = int(value) if value is not None else -1
        except (TypeError, ValueError):
            value = -1
        if value >= 0:
            return value
    return -1


def strahler_stream_ends(reaches: Sequence[Mapping[str, Any]]) -> set[int]:
    """Ids of the reaches that end a Strahler *stream*.

    The saved graph splits a river into a reach at every junction, so a
    second-order trunk that takes three side tributaries is four reaches of
    order two.  Strahler counts that trunk once: a stream is the maximal chain
    of same-order reaches, and it ends where the next reach downstream has a
    higher order or where the water leaves the network.  Counting reaches
    instead drives every bifurcation ratio toward two whatever the network
    looks like, which is what the first measurements of this module did.
    """

    by_id: dict[int, Mapping[str, Any]] = {}
    for reach in reaches:
        try:
            by_id[int(reach.get("id"))] = reach
        except (TypeError, ValueError):
            continue
    ends: set[int] = set()
    for reach_id, reach in by_id.items():
        order = _reach_order(reach)
        if order <= 0:
            continue
        downstream = network_downstream(reach)
        if (downstream < 0 or downstream not in by_id
                or _reach_order(by_id[downstream]) != order):
            ends.add(reach_id)
    return ends


def stream_order_distribution(reaches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Strahler stream counts per order and the ratios between orders.

    ``reach_counts`` keeps the raw count of reaches per order for continuity
    with earlier measurements; the ratios use streams.
    """

    reach_counts: dict[int, int] = {}
    counts: dict[int, int] = {}
    ends = strahler_stream_ends(reaches)
    for reach in reaches:
        order = _reach_order(reach)
        if order <= 0:
            continue
        reach_counts[order] = reach_counts.get(order, 0) + 1
        try:
            reach_id = int(reach.get("id"))
        except (TypeError, ValueError):
            reach_id = -1
        if reach_id in ends or reach_id < 0:
            counts[order] = counts.get(order, 0) + 1
    orders = sorted(counts)
    ratios = []
    for lower, upper in zip(orders, orders[1:]):
        if upper == lower + 1 and counts[upper] > 0:
            ratios.append(counts[lower] / counts[upper])
    return {
        "counts": {str(order): counts[order] for order in orders},
        "reach_counts": {str(order): reach_counts[order]
                         for order in sorted(reach_counts)},
        "maximum_order": max(orders) if orders else 0,
        "bifurcation_ratios": [round(value, 4) for value in ratios],
        "bifurcation_ratio_mean": (
            float(np.mean(ratios)) if ratios else None),
    }


def terminal_reach_of(reaches: Sequence[Mapping[str, Any]]) -> dict[int, int]:
    """Map every reach id to the terminal reach its water ends in."""

    by_id: dict[int, Mapping[str, Any]] = {}
    for reach in reaches:
        try:
            by_id[int(reach.get("id"))] = reach
        except (TypeError, ValueError):
            continue
    terminal_of: dict[int, int] = {}

    def resolve(reach_id: int) -> int:
        chain = []
        current = reach_id
        while current not in terminal_of:
            chain.append(current)
            downstream = network_downstream(by_id[current])
            if downstream < 0 or downstream not in by_id or downstream in chain:
                terminal_of[current] = current
                break
            current = downstream
        terminal = terminal_of[current] if current in terminal_of else current
        for member in chain:
            terminal_of[member] = terminal
        return terminal

    for reach_id in by_id:
        resolve(reach_id)
    return terminal_of


def horton_bifurcation_ratio(counts: Mapping[int, int]) -> float | None:
    """Horton's estimate: fit log N(order) against order, ratio = e^-slope.

    The ratio of consecutive counts is defined for one drainage network.
    Pooling many independent basins inflates the top ratio, because every
    small coastal basin contributes lower-order streams and none of the top
    order; a regression across all orders of one basin is the standard
    estimate and is far less sensitive to a sparse top order.
    """

    orders = sorted(order for order, count in counts.items() if count > 0)
    if len(orders) < 3:
        return None
    xs = np.asarray(orders, dtype=float)
    ys = np.log(np.asarray([counts[order] for order in orders], dtype=float))
    slope = float(np.polyfit(xs, ys, 1)[0])
    return float(math.exp(-slope))


def basin_bifurcation(reaches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per-basin Horton ratios (Strahler streams) for basins reaching order three."""

    terminal_of = terminal_reach_of(reaches)
    ends = strahler_stream_ends(reaches)
    per_basin: dict[int, dict[int, int]] = {}
    for reach in reaches:
        try:
            reach_id = int(reach.get("id"))
            order = int(reach.get("stream_order") or 0)
        except (TypeError, ValueError):
            continue
        if order <= 0 or reach_id not in terminal_of or reach_id not in ends:
            continue
        counts = per_basin.setdefault(terminal_of[reach_id], {})
        counts[order] = counts.get(order, 0) + 1
    ratios = []
    for counts in per_basin.values():
        ratio = horton_bifurcation_ratio(counts)
        if ratio is not None:
            ratios.append(ratio)
    return {
        "basin_count": len(per_basin),
        "basins_with_three_orders": len(ratios),
        "ratios": [round(value, 4) for value in sorted(ratios)],
        "median": float(np.median(ratios)) if ratios else None,
    }


#: Streams of order three or more needed before ``T_2`` is read. With five,
#: one side tributary more or less moves the implied ratio by about 0.15; on
#: the 180x90 calibration grid a world has one or two such streams, and the
#: ratio they gave ranged from 2.3 to 7.4.
TOKUNAGA_MIN_STREAMS = 5


def tokunaga_ratio(a: float, c: float) -> float:
    """Horton's bifurcation ratio for a Tokunaga tree with parameters ``a, c``.

    A Tokunaga tree gives every stream of order k on average
    ``T_j = a * c**(j - 1)`` side tributaries of order k - j.  Its stream
    counts then fall by a constant factor per order, the larger root of
    ``R**2 - (2 + a + c) R + 2c = 0`` (Tokunaga 1978; Peckham 1995).  With no
    side tributaries at all (a = 0) the tree is binary and the ratio is 2.
    """
    total = 2.0 + float(a) + float(c)
    return (total + math.sqrt(max(total * total - 8.0 * float(c), 0.0))) / 2.0


def tokunaga_branching(reaches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Side-branching of the whole network, and the Horton ratio it implies.

    The per-basin Horton fit counts streams order by order, which is exact in
    the limit of a large basin but reads low on small ones: a basin's outlet
    order holds one stream by definition and the order below it usually two,
    so a three-order basin's fit is only the square root of its first-order
    count.  This grid's basins mostly stop at order three.  Tokunaga measured
    the same branching another way: how many side tributaries, one order
    lower (``T_1``) and two orders lower (``T_2``), join a stream along its
    length.  Those averages are taken over every stream on the map, so they
    do not depend on where a basin happens to stop, and they give the ratio a
    large basin would reach.

    A tributary is a *side* tributary when the stream it joins goes on at the
    same order; at a junction that raises the order, the two highest inflows
    form the new stream and any further inflow joins it from the side.
    Returns ``ratio`` None when fewer than ``TOKUNAGA_MIN_STREAMS`` streams
    reach order three, so there is too little to read ``T_2`` from.
    """

    by_id: dict[int, Mapping[str, Any]] = {}
    for reach in reaches:
        try:
            by_id[int(reach.get("id"))] = reach
        except (TypeError, ValueError):
            continue
    inflows: dict[int, list[int]] = {}
    for reach_id, reach in by_id.items():
        downstream = network_downstream(reach)
        if downstream in by_id and downstream != reach_id:
            inflows.setdefault(downstream, []).append(_reach_order(reach))
    side: dict[int, int] = {}
    for reach_id, orders in inflows.items():
        order = _reach_order(by_id[reach_id])
        orders = sorted((value for value in orders if value > 0), reverse=True)
        if not orders or order <= 0:
            continue
        # A junction that raises the order spends its two highest inflows on
        # starting the new stream; everything else arrives from the side.
        joining = orders if orders[0] == order else orders[2:]
        for value in joining:
            if 0 < value < order:
                side[order - value] = side.get(order - value, 0) + 1
    streams: dict[int, int] = {}
    for reach_id in strahler_stream_ends(reaches):
        order = _reach_order(by_id[reach_id])
        streams[order] = streams.get(order, 0) + 1

    def per_stream(difference: int) -> float | None:
        receiving = sum(count for order, count in streams.items()
                        if order > difference)
        return side.get(difference, 0) / receiving if receiving else None

    t1, t2 = per_stream(1), per_stream(2)
    a = c = ratio = None
    enough = sum(count for order, count in streams.items()
                 if order >= 3) >= TOKUNAGA_MIN_STREAMS
    if enough and t1 is not None and t2 is not None:
        if t1 > 0:
            a, c = t1, t2 / t1
            ratio = tokunaga_ratio(a, c)
        elif t2 == 0:
            a, c, ratio = 0.0, 0.0, 2.0
    return {
        "enough_streams": enough,
        "side_tributaries": {str(key): side[key] for key in sorted(side)},
        "streams": {str(key): streams[key] for key in sorted(streams)},
        "t1": t1, "t2": t2, "a": a, "c": c, "ratio": ratio,
    }


def main_stem_lengths(reaches: Sequence[Mapping[str, Any]],
                      drainage_km2: np.ndarray | None) -> list[tuple[float, float]]:
    """Return ``(basin_area_km2, main_stem_km)`` for every terminal reach.

    The main stem is the longest upstream chain of reach lengths draining to
    the terminal reach; the basin area is the drainage area saved at the
    terminal reach's end cell, or at its last cell above the end when other
    terminal reaches end in the same cell.
    """

    by_id = {}
    for reach in reaches:
        try:
            by_id[int(reach.get("id"))] = reach
        except (TypeError, ValueError):
            continue
    # Iterative on purpose: a main stem can run to thousands of reaches once
    # networks are joined through lakes, past Python's recursion limit.
    terminal_of: dict[int, int] = {}
    distance: dict[int, float] = {}
    for reach_id in by_id:
        chain: list[int] = []
        on_chain: set[int] = set()
        current = reach_id
        while current not in terminal_of:
            downstream = network_downstream(by_id[current])
            if (downstream < 0 or downstream not in by_id
                    or downstream == current or downstream in on_chain):
                terminal_of[current] = current
                distance[current] = float(by_id[current].get("length_km") or 0.0)
                break
            chain.append(current)
            on_chain.add(current)
            current = downstream
        for member in reversed(chain):
            below = network_downstream(by_id[member])
            terminal_of[member] = terminal_of[below]
            distance[member] = (float(by_id[member].get("length_km") or 0.0)
                                + distance[below])

    longest: dict[int, float] = {}
    for reach_id in by_id:
        terminal = terminal_of[reach_id]
        longest[terminal] = max(longest.get(terminal, 0.0), distance[reach_id])
    flat = (np.asarray(drainage_km2, dtype=float).reshape(-1)
            if drainage_km2 is not None else None)
    ends = [_cell_of(by_id[terminal].get("end")) for terminal in longest]
    sharing = {cell for cell in ends if ends.count(cell) > 1}
    pairs = []
    for terminal, length in longest.items():
        end = _cell_of(by_id[terminal].get("end"))
        if flat is None or not (0 <= end < flat.size):
            continue
        area = float(flat[end])
        if end in sharing:
            # Rivers that reach the sea in one cell (a drowned confluence, a
            # ria taking two rivers) each drain only their own basin, not the
            # sum that cell holds: read the reach's last cell above the end.
            cells = [_cell_of(cell) for cell in by_id[terminal].get("cells") or ()]
            if len(cells) >= 2 and cells[-1] == end and 0 <= cells[-2] < flat.size:
                area = float(flat[cells[-2]])
        if area > 0 and length > 0:
            pairs.append((area, length))
    return pairs


def hack_exponent(pairs: Sequence[tuple[float, float]], *,
                  minimum_area_km2: float = 0.0) -> dict[str, Any]:
    """Fit L = c * A^h across basins (log-log regression)."""

    areas = [area for area, length in pairs if area >= minimum_area_km2]
    lengths = [length for area, length in pairs if area >= minimum_area_km2]
    if len(lengths) < 8:
        return {"exponent": None, "coefficient": None, "sample": len(lengths)}
    x = np.log(np.asarray(areas))
    y = np.log(np.asarray(lengths))
    if float(np.ptp(x)) <= 1e-9:
        return {"exponent": None, "coefficient": None, "sample": len(lengths)}
    slope, intercept = np.polyfit(x, y, 1)
    return {"exponent": float(slope), "coefficient": float(math.exp(intercept)),
            "sample": len(lengths)}


def basin_hypsometry(elevation: np.ndarray, basin_id: np.ndarray, land: np.ndarray,
                     *, largest: int = 12) -> dict[str, Any]:
    """Hypsometric integral (mean-min)/(max-min) for the largest basins."""

    ids = np.asarray(basin_id).reshape(-1)
    heights = np.asarray(elevation, dtype=float).reshape(-1)
    mask = np.asarray(land, dtype=bool).reshape(-1) & (ids >= 0)
    if not mask.any():
        return {"integrals": [], "mean": None}
    unique, counts = np.unique(ids[mask], return_counts=True)
    order = np.argsort(-counts)[:largest]
    integrals = []
    for index in order:
        basin = unique[index]
        values = heights[mask & (ids == basin)]
        span = float(values.max() - values.min())
        if values.size < 8 or span <= 1e-6:
            continue
        integrals.append(float((values.mean() - values.min()) / span))
    return {"integrals": [round(value, 4) for value in integrals],
            "mean": float(np.mean(integrals)) if integrals else None}


def reach_monotonicity(reaches: Sequence[Mapping[str, Any]],
                       elevation: np.ndarray) -> dict[str, Any]:
    """Share of reaches whose end cell sits above their start cell."""

    heights = np.asarray(elevation, dtype=float).reshape(-1)
    uphill = total = 0
    worst = 0.0
    for reach in reaches:
        start, end = _cell_of(reach.get("start")), _cell_of(reach.get("end"))
        if not (0 <= start < heights.size and 0 <= end < heights.size):
            continue
        total += 1
        rise = float(heights[end] - heights[start])
        if rise > 1e-6:
            uphill += 1
            worst = max(worst, rise)
    return {"reach_count": total, "uphill_count": uphill,
            "uphill_share": (uphill / total) if total else None,
            "maximum_rise_m": worst}


def seasonal_flow_closure(fields: Mapping[str, np.ndarray]) -> dict[str, Any]:
    """Relative gap between the seasonal mean and the saved annual mean."""

    if "discharge_mean_m3s" not in fields or any(
            f"discharge_{season}_m3s" not in fields for season in SEASONS):
        return {"closure": None, "note": "seasonal discharge fields not saved"}
    annual = np.asarray(fields["discharge_mean_m3s"], dtype=float)
    seasonal = np.mean([np.asarray(fields[f"discharge_{season}_m3s"], dtype=float)
                        for season in SEASONS], axis=0)
    scale = max(float(np.sum(np.abs(annual))), 1e-9)
    return {"closure": float(np.sum(np.abs(seasonal - annual)) / scale),
            "annual_total_m3s": float(np.sum(annual)),
            "seasonal_total_m3s": float(np.sum(seasonal))}


def water_balance(fields: Mapping[str, np.ndarray], basins: Sequence[Mapping[str, Any]],
                  *, radius_km: float = 6371.0,
                  seconds_per_year: float = 365.25 * 86400.0) -> dict[str, Any]:
    """Water entering the sea against land runoff volume (dimensionless).

    Every sea cell's discharge is the water arriving there, from both split
    hillslope branches and lake spills. Summing only the channel tree's basin
    terminal cells missed the share entering the sea elsewhere (about 30% on
    compact worlds), so the ratio described the tree, not the water budget.
    Saved discharge is per second of the world's own year, which is not
    Earth's on most worlds; convert with that year.
    """

    if "runoff_annual_mm" not in fields or "discharge_mean_m3s" not in fields:
        return {"ratio": None, "note": "runoff or discharge not saved"}
    runoff = np.asarray(fields["runoff_annual_mm"], dtype=float)
    land = np.asarray(fields["land"], dtype=bool)
    height, width = runoff.shape
    latitudes = np.radians(90.0 - (np.arange(height) + 0.5) * 180.0 / height)
    cell_area_km2 = ((2 * math.pi * radius_km / width)
                     * (math.pi * radius_km / height)
                     * np.cos(latitudes))[:, None]
    runoff_m3 = float(np.sum(np.where(land, runoff, 0.0) * 1e-3 * cell_area_km2 * 1e6))
    discharge = np.asarray(fields["discharge_mean_m3s"], dtype=float).reshape(-1)
    outlets = [_cell_of(row.get("terminal_cell")) for row in basins
               if str(row.get("terminal_kind") or "") == "ocean"]
    outlets = [cell for cell in outlets if 0 <= cell < discharge.size]
    sea = ~land.reshape(-1)
    year = float(seconds_per_year)
    sea_m3 = float(np.sum(discharge[sea]) * year)
    return {"ratio": (sea_m3 / runoff_m3) if runoff_m3 > 0 else None,
            "basis": "all sea cells",
            "land_runoff_m3_per_year": runoff_m3,
            "ocean_outlet_m3_per_year": sea_m3,
            "basin_outlet_m3_per_year": float(np.sum(discharge[outlets]) * year),
            "seconds_per_year": year,
            "outlet_count": len(outlets)}


def delta_placement(deltas: Sequence[Mapping[str, Any]], land: np.ndarray) -> dict[str, Any]:
    """Every delta mouth must sit on a coast: land within one cell of sea."""

    land = np.asarray(land, dtype=bool)
    height, width = land.shape
    coastal = 0
    for delta in deltas:
        try:
            row, col = int(delta["row"]), int(delta["col"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= row < height):
            continue
        window = land[max(0, row - 1):row + 2, :]
        cols = [(col + d) % width for d in (-1, 0, 1)]
        if (~window[:, cols]).any():
            coastal += 1
    return {"count": len(deltas), "coastal": coastal,
            "coastal_share": (coastal / len(deltas)) if deltas else None}


def _saved_delta_positions(source, summary, shape):
    """Prefer atlas records, then real summary positions on compact worlds.

    An explicit empty atlas list is authoritative. Malformed or absent records
    are unavailable, rather than invented zero coordinates or a partial sample.
    """
    hydrology = source.get("hydrology")
    choices = (("atlas_source", hydrology), ("world_summary", summary))
    for name, container in choices:
        records = container.get("deltas") if isinstance(container, Mapping) else None
        if not isinstance(records, list):
            continue
        valid = True
        for record in records:
            if not isinstance(record, Mapping):
                valid = False
                break
            for key, limit in zip(("row", "col"), shape):
                value = record.get(key)
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        # Bounds first: converting an arbitrary JSON integer
                        # to float in isfinite can itself overflow.
                        or not 0 <= value < limit
                        or not math.isfinite(value) or int(value) != value):
                    valid = False
                    break
            if not valid:
                break
        if valid:
            return records, name
    return None, None


def diagnose(metrics: Mapping[str, Any]) -> list[dict[str, str]]:
    """Name the most likely pipeline stage behind each out-of-band metric.

    This is a documented heuristic for the change protocol, not a proof:
    it tells a maintainer where to look first.
    """

    findings = []

    def outside(key: str) -> bool:
        value = metrics.get(key)
        if value is None:
            return False
        low, high = REFERENCE_RANGES[key]
        return not (low <= float(value) <= high)

    if outside("reach_uphill_share"):
        findings.append({"metric": "reach_uphill_share",
                         "stage": "terrain conditioning",
                         "why": "reaches climb on delivered terrain; compare "
                                "the routing water surface (ground and lake "
                                "levels) before attributing this to a routing failure"})
    if outside("bifurcation_ratio_tokunaga"):
        findings.append({"metric": "bifurcation_ratio_tokunaga",
                         "stage": "terrain conditioning",
                         "why": "side tributaries per stream follow the valley "
                                "pattern of the routing surface; the channel "
                                "threshold, convergence rule and receiver choice "
                                "barely move them (HYDROLOGY-VALIDATION.md, "
                                "Correction 3)"})
    elif outside("bifurcation_ratio_mean"):
        if metrics.get("bifurcation_ratio_tokunaga") is None:
            findings.append({"metric": "bifurcation_ratio_mean",
                             "stage": "thresholding",
                             "why": "order counts fall outside the dendritic "
                                    "band, which the channel threshold controls"})
        else:
            findings.append({"metric": "bifurcation_ratio_mean",
                             "stage": "measurement scope",
                             "why": "the pooled ratio is outside the band while "
                                    "the network's branching is inside it: the top order is "
                                    "sparse because many independent basins "
                                    "never reach it"})
    if outside("hack_exponent"):
        findings.append({"metric": "hack_exponent",
                         "stage": "flow routing",
                         "why": "main-stem length scales unusually with basin "
                                "area, pointing at routing or basin delineation"})
    if outside("hypsometric_integral_mean"):
        findings.append({"metric": "hypsometric_integral_mean",
                         "stage": "terrain conditioning",
                         "why": "basin relief distribution is outside the "
                                "mature/young landscape band"})
    if outside("seasonal_flow_closure"):
        findings.append({"metric": "seasonal_flow_closure",
                         "stage": "lake handling",
                         "why": "seasonal discharge does not average to the "
                                "annual mean; lake storage routing is the usual "
                                "source"})
    if outside("water_balance_ratio"):
        findings.append({"metric": "water_balance_ratio",
                         "stage": "flow routing",
                         "why": "ocean outlet discharge does not match land "
                                "runoff volume"})
    coastal = metrics.get("delta_coastal_share")
    if coastal is not None and coastal < 1.0:
        findings.append({"metric": "delta_coastal_share",
                         "stage": "display extraction",
                         "why": "a delta fan was placed away from the coast"})
    return findings


def cell_area_km2(radius_km: float, width: int) -> float:
    """Nominal equatorial cell area for a grid ``width`` cells around."""
    return (2 * math.pi * float(radius_km)) ** 2 / max(1, 2 * (int(width) ** 2))


def network_form_metrics(reaches: Sequence[Mapping[str, Any]], *,
                         elevation: np.ndarray | None,
                         drainage_km2: np.ndarray | None,
                         radius_km: float) -> dict[str, Any]:
    """The river-network form metrics, from reaches and two fields.

    Shared by ``hydrology_metrics`` (saved world, validator CLI) and the
    simulation health report (live objects, every build), so the number an
    author sees in the health panel is the number the validator prints.
    ``elevation`` and ``drainage_km2`` may be absent; the metrics that need
    them are then ``None``.
    """
    orders = stream_order_distribution(reaches)
    basin_orders = basin_bifurcation(reaches)
    tokunaga = tokunaga_branching(reaches)
    width = int(np.asarray(elevation).shape[-1]) if elevation is not None else 0
    hack = hack_exponent(
        main_stem_lengths(reaches, drainage_km2),
        minimum_area_km2=25.0 * (cell_area_km2(radius_km, width) if width else 0.0))
    monotonic = (reach_monotonicity(reaches, elevation)
                 if elevation is not None else
                 {"reach_count": 0, "uphill_count": 0, "uphill_share": None,
                  "maximum_rise_m": 0.0})
    return {
        "orders": orders, "basin_orders": basin_orders, "tokunaga": tokunaga,
        "hack": hack, "monotonicity": monotonic,
        "metrics": {
            "bifurcation_ratio_mean": orders["bifurcation_ratio_mean"],
            "bifurcation_ratio_tokunaga": tokunaga["ratio"],
            "bifurcation_ratio_basin_median": basin_orders["median"],
            "hack_exponent": hack["exponent"],
            "reach_uphill_share": monotonic["uphill_share"],
            "stream_order_max": (float(orders["maximum_order"])
                                 if reaches else None),
        },
    }


def hydrology_metrics(world_dir: str | Path) -> dict[str, Any]:
    """Measure every 8.3 metric from a saved world without changing it."""

    root = Path(world_dir)
    config = read_json(str(root / "world_config.json"), {}) or {}
    radius_km = float(config.get("radius_km") or 6371.0)
    graph = read_json(str(root / "hydrology_graph.json"), {}) or {}
    summary = read_json(str(root / "world_summary.json"), {}) or {}
    source = read_json(str(root / "atlas_source.json"), {}) or {}
    fields: dict[str, np.ndarray] = {}
    archive = root / "world_data.npz"
    if archive.is_file():
        with np.load(archive, allow_pickle=False) as saved:
            for name in ("elevation", "land", "drainage_basin_id",
                         "drainage_km2",
                         "runoff_annual_mm", "discharge_mean_m3s",
                         *(f"discharge_{season}_m3s" for season in SEASONS)):
                if name in saved.files:
                    fields[name] = np.asarray(saved[name])
    reaches = graph.get("river_reaches") or []
    basins = graph.get("drainage_basins") or []
    form = network_form_metrics(
        reaches, elevation=fields.get("elevation"),
        drainage_km2=fields.get("drainage_km2"), radius_km=radius_km)
    orders, basin_orders, hack = form["orders"], form["basin_orders"], form["hack"]
    hypsometry = (basin_hypsometry(fields["elevation"], fields["drainage_basin_id"],
                                   fields["land"])
                  if {"elevation", "drainage_basin_id", "land"} <= set(fields)
                  else {"integrals": [], "mean": None})
    monotonic = form["monotonicity"]
    seasonal = seasonal_flow_closure(fields)
    # The hydrology's own year, as recorded beside its lake routing.
    year = (graph.get("lake_routing") or {}).get("seconds_per_year")
    if not year:
        year = (float(config.get("year_length_days") or 365.25)
                * float(config.get("day_length_hours") or 24.0) * 3600.0)
    balance = (water_balance(fields, basins, radius_km=radius_km, seconds_per_year=float(year))
               if "land" in fields else {"ratio": None})
    deltas, delta_source = (_saved_delta_positions(source, summary, fields["land"].shape)
                            if "land" in fields else (None, None))
    placement = (delta_placement(deltas, fields["land"])
                 if deltas is not None else {"count": None, "coastal": None,
                                             "coastal_share": None})
    placement["source"] = delta_source
    metrics = {
        "bifurcation_ratio_mean": orders["bifurcation_ratio_mean"],
        "bifurcation_ratio_tokunaga": form["tokunaga"]["ratio"],
        "bifurcation_ratio_basin_median": basin_orders["median"],
        "hack_exponent": hack["exponent"],
        "hypsometric_integral_mean": hypsometry["mean"],
        "reach_uphill_share": monotonic["uphill_share"],
        "seasonal_flow_closure": seasonal["closure"],
        "water_balance_ratio": balance["ratio"],
        "delta_coastal_share": placement["coastal_share"],
        "stream_order_max": float(orders["maximum_order"]) if reaches else None,
    }
    return {
        "schema_version": HYDROLOGY_METRICS_SCHEMA_VERSION,
        "scope": ("Regional, non-CFD river metrics measured on the saved world. "
                  "Reach uphill share uses delivered elevation, not the routing "
                  "water surface (ground and settled lake levels)."),
        "metrics": metrics,
        "reference_ranges": {key: list(value) for key, value in REFERENCE_RANGES.items()},
        "reference_sources": dict(REFERENCE_SOURCES),
        "unbanded": dict(UNBANDED),
        "detail": {
            "stream_orders": orders, "basin_orders": basin_orders,
            "tokunaga": form["tokunaga"], "hack": hack, "hypsometry": hypsometry,
            "monotonicity": monotonic, "seasonal": seasonal,
            "water_balance": balance, "deltas": placement,
        },
        "diagnosis": diagnose(metrics),
    }
