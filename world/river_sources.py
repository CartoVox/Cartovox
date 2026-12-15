"""RV3: River source — live downhill tracing, catchment runoff input, and outcome reporting.

"Rain happens here, show me the consequences."

An author places a river source (a spring, a rain area, or glacier melt) on a
built world (Sculpt terrain) or on the Draw canvas. While placing or dragging,
the app traces that river live down the CURRENT elevation:
  - steepest descent down 8 neighbours,
  - priority-flood filling of closed hollows into lakes until spilling over the
    lowest rim (or terminating in an endorheic lake),
  - stopping at the sea or when joining an existing river,
  - growing discharge and width downstream with RV1 gradient-dependent meanders
    rendered through a smooth Catmull-Rom spline.

Committing adds the source as extra catchment runoff in hydrology (never a
forced channel line). After a rebuild, ``evaluate_source_outcome`` measures how
much of the traced course became a simulated river or lake.

``trace_river_source`` mirrors ``web/river-source-trace.js`` step-for-step so
the browser live trace and Python solver agree (verified by parity tests).
"""
from __future__ import annotations

import heapq
import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .manifest import load_manifest, read_json
from .ui_text import Text, messages

KINDS = ("spring", "rain_area", "glacier_melt")
REGIMES = ("perennial", "seasonal")
MAX_STEPS = 2000
MAX_LAKE_CELLS = 400
SECONDS_PER_YEAR = 31_557_600.0

# Exact 8-neighbour order shared with web/river-source-trace.js.
_DR = (-1, -1, -1, 0, 0, 1, 1, 1)
_DC = (-1, 0, 1, -1, 1, -1, 0, 1)
_SQRT2 = math.sqrt(2.0)
_STEP_DIST = (_SQRT2, 1.0, _SQRT2, 1.0, 1.0, _SQRT2, 1.0, _SQRT2)


def is_source(operation: Any) -> bool:
    """True when ``operation`` is a committed river-source catchment edit."""
    return bool(
        isinstance(operation, Mapping)
        and operation.get("domain") == "hydrology"
        and operation.get("feature_type") == "river_source"
        and operation.get("action") == "source"
    )


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else hi if val > hi else val


def _wrap_lon(lon: float) -> float:
    x = ((float(lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if x == -180.0 and float(lon) > 0.0:
        x = 180.0
    return round(x, 4)


def _cell_lon_lat(cell: int, width: int, height: int) -> Tuple[float, float]:
    row, col = divmod(int(cell), width)
    lon = -180.0 + (col + 0.5) * 360.0 / width
    lat = 90.0 - (row + 0.5) * 180.0 / height
    return round(lon, 4), round(lat, 4)


def _lon_lat_to_cell(lon: float, lat: float, width: int, height: int, wraps_x: bool) -> int:
    x = (float(lon) + 180.0) / 360.0 * width
    y = (90.0 - float(lat)) / 180.0 * height
    col = int(math.floor(x)) % width if wraps_x else int(_clamp(math.floor(x), 0, width - 1))
    row = int(_clamp(math.floor(y), 0, height - 1))
    return row * width + col


def _neighbors(cell: int, width: int, height: int, wraps_x: bool) -> List[Tuple[int, float]]:
    row, col = divmod(cell, width)
    out: List[Tuple[int, float]] = []
    for k in range(8):
        nr = row + _DR[k]
        if nr < 0 or nr >= height:
            continue
        nc = col + _DC[k]
        if wraps_x:
            nc %= width
        elif nc < 0 or nc >= width:
            continue
        out.append((nr * width + nc, _STEP_DIST[k]))
    return out


def _source_cells_from_spec(
    width: int,
    height: int,
    cell_km: float,
    wraps_x: bool,
    land: Sequence[int],
    *,
    lon: Optional[float] = None,
    lat: Optional[float] = None,
    col: Optional[int] = None,
    row: Optional[int] = None,
    points: Optional[Sequence[Sequence[float]]] = None,
    source_cells: Optional[Sequence[int]] = None,
    radius_km: float = 0.0,
) -> Tuple[int, List[int]]:
    n = width * height
    if source_cells:
        cells = [int(c) for c in source_cells if 0 <= int(c) < n]
        if not cells:
            return -1, []
        start = cells[0]
        uniq = sorted(set(c for c in cells if land[c]))
        return start, uniq

    if col is not None and row is not None:
        c0 = int(col) % width if wraps_x else int(_clamp(int(col), 0, width - 1))
        r0 = int(_clamp(int(row), 0, height - 1))
        start = r0 * width + c0
    elif points and len(points) > 0:
        p0 = points[0]
        start = _lon_lat_to_cell(float(p0[0]), float(p0[1]), width, height, wraps_x)
    elif lon is not None and lat is not None:
        start = _lon_lat_to_cell(float(lon), float(lat), width, height, wraps_x)
    else:
        return -1, []

    chosen = set()
    if points and len(points) > 1:
        for pt in points:
            c = _lon_lat_to_cell(float(pt[0]), float(pt[1]), width, height, wraps_x)
            if land[c]:
                chosen.add(c)
    if land[start]:
        chosen.add(start)

    r_cells = max(0.0, float(radius_km) / max(float(cell_km), 1e-6))
    if r_cells >= 0.75:
        r_lim = min(int(math.ceil(r_cells)), 16)
        sr, sc = divmod(start, width)
        r2 = r_cells * r_cells
        for dr in range(-r_lim, r_lim + 1):
            nr = sr + dr
            if nr < 0 or nr >= height:
                continue
            for dc in range(-r_lim, r_lim + 1):
                if dr * dr + dc * dc > r2:
                    continue
                nc = (sc + dc) % width if wraps_x else sc + dc
                if nc < 0 or nc >= width:
                    continue
                cell = nr * width + nc
                if land[cell]:
                    chosen.add(cell)
    return start, sorted(chosen)


def _eval_catmull_rom(pts: List[Tuple[float, float]], samples_per_seg: int) -> List[Tuple[float, float]]:
    n = len(pts)
    if n < 2:
        return list(pts)
    if n == 2 or samples_per_seg <= 1:
        return list(pts)
    first_leg = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    last_leg = (pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
    ext = [
        (pts[0][0] - first_leg[0], pts[0][1] - first_leg[1]),
        *pts,
        (pts[-1][0] + last_leg[0], pts[-1][1] + last_leg[1]),
    ]

    def dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
        return max(math.hypot(b[0] - a[0], b[1] - a[1]), 1e-6)

    def lerp(a: Tuple[float, float], b: Tuple[float, float], ta: float, tb: float, t: float) -> Tuple[float, float]:
        w = (t - ta) / max(tb - ta, 1e-9)
        return (a[0] * (1.0 - w) + b[0] * w, a[1] * (1.0 - w) + b[1] * w)

    out = [pts[0]]
    for i in range(n - 1):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        t0 = 0.0
        t1 = t0 + math.sqrt(dist(p0, p1))
        t2 = t1 + math.sqrt(dist(p1, p2))
        t3 = t2 + math.sqrt(dist(p2, p3))
        for s in range(1, samples_per_seg + 1):
            t = t1 + (t2 - t1) * (s / samples_per_seg)
            a1 = lerp(p0, p1, t0, t1, t)
            a2 = lerp(p1, p2, t1, t2, t)
            a3 = lerp(p2, p3, t2, t3, t)
            b1 = lerp(a1, a2, t0, t2, t)
            b2 = lerp(a2, a3, t1, t3, t)
            out.append(lerp(b1, b2, t1, t2, t))
    return out


def _priority_flood_hollow(
    start_cell: int,
    elev: Sequence[float],
    land: Sequence[int],
    is_river: Sequence[int],
    visited: set[int],
    width: int,
    height: int,
    wraps_x: bool,
) -> Dict[str, Any]:
    """Fill a closed hollow starting at ``start_cell`` until water spills over
    its lowest rim into a lower cell, sea, or existing river, or hits
    ``MAX_LAKE_CELLS`` (endorheic lake)."""
    lake: set[int] = {start_cell}
    lake_order: List[int] = [start_cell]
    in_heap: set[int] = {start_cell}
    heap: List[Tuple[float, int]] = [(float(elev[start_cell]), start_cell)]
    water_level = float(elev[start_cell])

    while heap:
        z, u = heapq.heappop(heap)
        if z > water_level:
            water_level = z
        if not land[u]:
            return {
                "spilled": True,
                "ends": "sea",
                "spill_cell": u,
                "outlet_cell": u,
                "level_m": water_level,
                "cells": sorted(lake),
            }
        if u != start_cell and is_river[u] and u not in visited:
            return {
                "spilled": True,
                "ends": "river",
                "spill_cell": u,
                "outlet_cell": u,
                "level_m": water_level,
                "cells": sorted(lake),
            }

        best_outlet = -1
        best_outlet_z = water_level
        nbs = _neighbors(u, width, height, wraps_x)
        for v, _ in nbs:
            if v in lake or v in visited:
                continue
            vz = float(elev[v])
            if not land[v] or vz < water_level - 1e-12:
                if best_outlet < 0 or vz < best_outlet_z - 1e-12 or (abs(vz - best_outlet_z) <= 1e-12 and v < best_outlet):
                    best_outlet = v
                    best_outlet_z = vz
        if best_outlet >= 0:
            return {
                "spilled": True,
                "ends": "continue",
                "spill_cell": u,
                "outlet_cell": best_outlet,
                "level_m": water_level,
                "cells": sorted(lake),
            }

        for v, _ in nbs:
            if v in in_heap or v in visited:
                continue
            if len(lake) >= MAX_LAKE_CELLS:
                return {
                    "spilled": False,
                    "ends": "lake",
                    "spill_cell": u,
                    "outlet_cell": -1,
                    "level_m": water_level,
                    "cells": sorted(lake),
                }
            in_heap.add(v)
            lake.add(v)
            lake_order.append(v)
            heapq.heappush(heap, (float(elev[v]), v))

    return {
        "spilled": False,
        "ends": "lake",
        "spill_cell": lake_order[-1],
        "outlet_cell": -1,
        "level_m": water_level,
        "cells": sorted(lake),
    }


def trace_river_source(
    elevation: Sequence[float] | np.ndarray,
    land: Optional[Sequence[int] | np.ndarray],
    width: int,
    height: int,
    *,
    cell_km: float = 55.6,
    wraps_x: bool = True,
    is_river: Optional[Sequence[int] | np.ndarray] = None,
    river_id: Optional[Sequence[int] | np.ndarray] = None,
    river_names: Optional[Mapping[Any, str]] = None,
    towns: Optional[Sequence[Mapping[str, Any]]] = None,
    farmland: Optional[Sequence[int] | np.ndarray] = None,
    lon: Optional[float] = None,
    lat: Optional[float] = None,
    col: Optional[int] = None,
    row: Optional[int] = None,
    points: Optional[Sequence[Sequence[float]]] = None,
    source_cells: Optional[Sequence[int]] = None,
    kind: str = "spring",
    regime: str = "perennial",
    strength_m3s: float = 250.0,
    radius_km: float = 0.0,
    seed: int = 0,
) -> Dict[str, Any]:
    """Trace a single river from a source down the current elevation.

    Deterministic and matched step-for-step by ``web/river-source-trace.js``.
    """
    w = int(width)
    h = int(height)
    n = w * h
    elev = [float(x) for x in np.asarray(elevation, dtype=np.float64).reshape(-1)]
    if land is None:
        land_arr = [1 if z > 0.0 else 0 for z in elev]
    else:
        land_arr = [1 if bool(x) else 0 for x in np.asarray(land).reshape(-1)]
    riv_arr = ([1 if bool(x) else 0 for x in np.asarray(is_river).reshape(-1)]
               if is_river is not None else [0] * n)
    rid_arr = ([int(x) for x in np.asarray(river_id).reshape(-1)]
               if river_id is not None else [0] * n)
    farm_arr = ([1 if bool(x) else 0 for x in np.asarray(farmland).reshape(-1)]
                if farmland is not None else [0] * n)
    rnames: Dict[int, str] = {}
    if river_names:
        for k, v in river_names.items():
            try:
                rnames[int(k)] = str(v)
            except (TypeError, ValueError):
                pass

    kind = kind if kind in KINDS else "spring"
    regime = regime if regime in REGIMES else "perennial"
    strength = _clamp(float(strength_m3s), 5.0, 50000.0)
    radius = max(0.0, float(radius_km))
    ckm = max(0.5, float(cell_km))

    start, src_cells = _source_cells_from_spec(
        w, h, ckm, bool(wraps_x), land_arr,
        lon=lon, lat=lat, col=col, row=row, points=points,
        source_cells=source_cells, radius_km=radius,
    )
    if start < 0 or not land_arr[start]:
        return {
            "on_land": False,
            "ends": "sea",
            "joined_river": None,
            "source_cells": [],
            "path_cells": [],
            "course_points": [],
            "spline_points": [],
            "norm_spline_points": [],
            "widths": [],
            "discharges_m3s": [],
            "lakes": [],
            "lakes_filled": 0,
            "lakes_area_km2": 0.0,
            "length_km": 0.0,
            "mouth_discharge_m3s": 0.0,
            "low_discharge_m3s": 0.0,
            "peak_discharge_m3s": 0.0,
            "towns_passed": [],
            "fields_cells": 0,
            "fields_km2": 0.0,
            "kind": kind,
            "regime": regime,
        }

    # For a painted rain area / glacier melt, start tracing from the lowest
    # cell of the source footprint? No — start at the clicked/centre cell so
    # dragging feels anchored directly under the cursor, and gather area runoff!
    visited: set[int] = {start}
    path: List[int] = [start]
    step_kms: List[float] = [0.0]
    lakes: List[Dict[str, Any]] = []
    all_lake_cells: set[int] = set()
    ends = "lake"
    joined_river: Optional[str] = None

    cur = start
    steps = 0
    while steps < MAX_STEPS:
        steps += 1
        if not land_arr[cur]:
            ends = "sea"
            break
        if cur != start and riv_arr[cur]:
            ends = "river"
            rid = rid_arr[cur]
            joined_river = rnames.get(rid) or None
            break

        z = elev[cur]
        best_nb = -1
        best_slope = 0.0
        best_dist = 1.0
        for nb, dist_step in _neighbors(cur, w, h, bool(wraps_x)):
            if nb in visited:
                continue
            slope = (z - elev[nb]) / dist_step
            if slope > best_slope + 1e-12 or (
                best_nb >= 0 and abs(slope - best_slope) <= 1e-12 and nb < best_nb
            ):
                best_slope = slope
                best_nb = nb
                best_dist = dist_step

        if best_nb >= 0:
            visited.add(best_nb)
            path.append(best_nb)
            step_kms.append(best_dist * ckm)
            cur = best_nb
            continue

        # Local hollow or flat depression: fill into a lake until lowest rim spill.
        fill = _priority_flood_hollow(
            cur, elev, land_arr, riv_arr, visited, w, h, bool(wraps_x)
        )
        lake_cells = fill["cells"]
        area_km2 = round(len(lake_cells) * ckm * ckm, 1)
        lakes.append({
            "cells": lake_cells,
            "area_km2": area_km2,
            "level_m": round(float(fill["level_m"]), 1),
            "spill_cell": int(fill["spill_cell"]),
            "points": [list(_cell_lon_lat(c, w, h)) for c in lake_cells[:120]],
        })
        all_lake_cells.update(lake_cells)
        visited.update(lake_cells)

        if not fill["spilled"]:
            ends = "lake"
            break
        spill = int(fill["spill_cell"])
        outlet = int(fill["outlet_cell"])
        if spill != cur:
            sr, sc = divmod(cur, w)
            tr, tc = divmod(spill, w)
            dc = abs(tc - sc)
            if wraps_x:
                dc = min(dc, w - dc)
            path.append(spill)
            step_kms.append(max(1.0, math.hypot(tr - sr, dc)) * ckm)
            cur = spill
        if fill["ends"] == "sea":
            ends = "sea"
            break
        if fill["ends"] == "river":
            ends = "river"
            rid = rid_arr[spill]
            joined_river = rnames.get(rid) or None
            break
        if outlet >= 0 and outlet not in visited:
            sr, sc = divmod(cur, w)
            tr, tc = divmod(outlet, w)
            dc = abs(tc - sc)
            if wraps_x:
                dc = min(dc, w - dc)
            visited.add(outlet)
            path.append(outlet)
            step_kms.append(max(1.0, math.hypot(tr - sr, dc)) * ckm)
            cur = outlet
        else:
            ends = "lake"
            break

    # Compute growing discharge, gradient, and widths downstream.
    area_boost = 1.0 + 0.12 * min(max(len(src_cells) - 1, 0), 25)
    kind_factor = 1.15 if kind == "glacier_melt" else 1.0
    q0 = strength * area_boost * kind_factor
    gain_rate = (0.18 if kind == "rain_area" else 0.12) * max(1.0, q0 ** 0.35)

    discharges: List[float] = []
    grads: List[float] = []
    cum_cells: List[float] = []
    total_km = 0.0
    q_cur = q0
    for i, cell in enumerate(path):
        if i == 0:
            discharges.append(round(q_cur, 1))
            grads.append(0.0)
            cum_cells.append(0.0)
        else:
            skm = step_kms[i]
            total_km += skm
            dz = max(0.0, elev[path[i - 1]] - elev[cell])
            grads.append(dz / max(skm * 1000.0, 1.0))
            q_cur = q_cur + gain_rate * skm
            discharges.append(round(q_cur, 1))
            cum_cells.append(cum_cells[-1] + skm / ckm)
    if len(grads) > 1:
        grads[0] = grads[1]

    # Build unwrapped grid (col, row) coordinates and apply RV1 gradient-aware meander.
    coords: List[Tuple[float, float]] = []
    for i, cell in enumerate(path):
        r, c = divmod(cell, w)
        cx = float(c) + 0.5
        cy = float(r) + 0.5
        if i > 0 and wraps_x:
            dx = cx - coords[-1][0]
            if dx > w * 0.5:
                cx -= w
            elif dx < -w * 0.5:
                cx += w
        coords.append((cx, cy))

    phase = (((int(seed) * 2654435761 + int(start) * 40503) & 0xFFFF) / 65536.0) * 2.0 * math.pi
    meandered: List[Tuple[float, float]] = []
    m = len(coords)
    for i in range(m):
        cx, cy = coords[i]
        if 0 < i < m - 1:
            tx = coords[i + 1][0] - coords[i - 1][0]
            ty = coords[i + 1][1] - coords[i - 1][1]
            tlen = math.hypot(tx, ty)
            if tlen > 1e-6:
                nx = -ty / tlen
                ny = tx / tlen
                low_factor = _clamp(1.0 - grads[i] / 0.006, 0.0, 1.0)
                amp = 0.42 * low_factor * min(1.5, 0.5 + 0.12 * math.log1p(discharges[i]))
                s_pos = cum_cells[i]
                off = (amp * math.sin(2.0 * math.pi * s_pos / 7.5 + phase)
                       + 0.35 * amp * math.sin(2.0 * math.pi * s_pos / 13.0 + phase * 1.7))
                cx += nx * off
                cy = _clamp(cy + ny * off, 0.25, h - 0.25)
        meandered.append((cx, cy))

    samples_per_seg = 3 if m <= 80 else 2 if m <= 200 else 1
    dense = _eval_catmull_rom(meandered, samples_per_seg)

    spline_points: List[List[float]] = []
    norm_spline_points: List[List[float]] = []
    widths: List[float] = []
    dlen = len(dense)
    for idx, (gx, gy) in enumerate(dense):
        wx = gx % w if wraps_x else _clamp(gx, 0.0, float(w))
        wy = _clamp(gy, 0.0, float(h))
        lon_v = _wrap_lon(-180.0 + wx * 360.0 / w)
        lat_v = round(_clamp(90.0 - wy * 180.0 / h, -89.5, 89.5), 4)
        spline_points.append([lon_v, lat_v])
        norm_spline_points.append([round(wx / w, 5), round(wy / h, 5)])
        frac = idx / max(dlen - 1, 1)
        qi = discharges[min(m - 1, int(round(frac * (m - 1))))]
        widths.append(round(_clamp(0.75 + 0.52 * math.log1p(qi), 1.4, 7.0), 2))

    course_points = [list(_cell_lon_lat(c, w, h)) for c in path]

    # Consequences: towns passed, farmland cells, seasonal discharge range.
    touched = set(path) | all_lake_cells
    towns_passed: List[str] = []
    seen_towns: set[str] = set()
    if towns:
        # Build quick lookup from touched cells + 1-cell buffer.
        near_cells: set[int] = set(touched)
        for c in touched:
            for nb, _ in _neighbors(c, w, h, bool(wraps_x)):
                near_cells.add(nb)
        # Order towns roughly by downstream order along path.
        path_order = {c: idx for idx, c in enumerate(path)}
        matched: List[Tuple[int, str]] = []
        for town in towns:
            tc = town.get("cell")
            if tc is None:
                continue
            tci = int(tc)
            if tci in near_cells:
                tname = str(town.get("name") or "").strip()
                if tname and tname not in seen_towns:
                    seen_towns.add(tname)
                    rank_pos = path_order.get(tci, len(path))
                    if rank_pos == len(path):
                        for nb, _ in _neighbors(tci, w, h, bool(wraps_x)):
                            if nb in path_order:
                                rank_pos = min(rank_pos, path_order[nb])
                    matched.append((rank_pos, tname))
        matched.sort(key=lambda pair: (pair[0], pair[1]))
        towns_passed = [name for _, name in matched]

    fields_cells = sum(1 for c in touched if 0 <= c < n and farm_arr[c])
    fields_km2 = round(fields_cells * ckm * ckm, 1)
    mouth_q = round(discharges[-1], 1) if discharges else 0.0
    if kind == "glacier_melt":
        low_q = round(mouth_q * 0.25, 1)
        peak_q = round(mouth_q * 2.35, 1)
    elif regime == "seasonal":
        low_q = round(mouth_q * 0.20, 1)
        peak_q = round(mouth_q * 2.10, 1)
    else:
        low_q = round(mouth_q * 0.75, 1)
        peak_q = round(mouth_q * 1.30, 1)

    return {
        "on_land": True,
        "ends": ends,
        "joined_river": joined_river,
        "source_cells": src_cells,
        "path_cells": path,
        "course_points": course_points,
        "spline_points": spline_points,
        "norm_spline_points": norm_spline_points,
        "widths": widths,
        "discharges_m3s": discharges,
        "lakes": lakes,
        "lakes_filled": len(lakes),
        "lakes_area_km2": round(sum(l["area_km2"] for l in lakes), 1),
        "length_km": round(total_km, 1),
        "mouth_discharge_m3s": mouth_q,
        "low_discharge_m3s": low_q,
        "peak_discharge_m3s": peak_q,
        "towns_passed": towns_passed,
        "fields_cells": int(fields_cells),
        "fields_km2": fields_km2,
        "kind": kind,
        "regime": regime,
    }


def add_source_runoff(
    grid: Any,
    land: np.ndarray,
    runoff: np.ndarray,
    weights: np.ndarray,
    melt_record: Optional[np.ndarray],
    sources: Optional[Iterable[Mapping[str, Any]]],
) -> np.ndarray:
    """Inject committed river sources as physically conserved catchment runoff
    (m³/s -> mm/yr) into ``runoff`` (in place). Returns a boolean mask of cells
    that received extra source water (never forces any downstream channel line).
    """
    h, w = land.shape
    mask = np.zeros((h, w), dtype=bool)
    if not sources:
        return mask
    area_km2 = np.asarray(getattr(grid, "cell_area_km2", np.full((h, w), 3000.0)), dtype=float)
    if area_km2.ndim == 1 and area_km2.size == h:
        area_km2 = np.broadcast_to(area_km2[:, None], (h, w))
    elif area_km2.shape != (h, w):
        area_km2 = np.full((h, w), float(np.mean(area_km2)), dtype=float)
    mean_cell_km = math.sqrt(max(float(np.mean(area_km2)), 1.0))
    wraps_x = bool(getattr(grid, "wraps_x", True))
    land_flat = [1 if bool(x) else 0 for x in land.reshape(-1)]

    n_seasons = runoff.shape[0]
    w_arr = np.asarray(weights, dtype=float)
    w_sum = float(np.sum(w_arr))
    base_share = (w_arr / w_sum) if w_sum > 0 else np.full(n_seasons, 1.0 / max(n_seasons, 1))

    for op in sources:
        if not isinstance(op, Mapping) or op.get("enabled") is False:
            continue
        kind = str(op.get("kind") or "spring")
        regime = str(op.get("regime") or "perennial")
        strength = _clamp(float(op.get("strength_m3s") or 250.0), 5.0, 50000.0)
        radius = max(0.0, float(op.get("radius_km") or (180.0 if kind == "rain_area" else 0.0)))
        pts = op.get("points") if isinstance(op.get("points"), Sequence) else None
        lon = op.get("lon")
        lat = op.get("lat")
        start, cells = _source_cells_from_spec(
            w, h, mean_cell_km, wraps_x, land_flat,
            lon=None if lon is None else float(lon),
            lat=None if lat is None else float(lat),
            points=pts,
            radius_km=radius,
        )
        if not cells:
            continue
        total_area_m2 = sum(float(area_km2.reshape(-1)[c]) * 1e6 for c in cells)
        if total_area_m2 <= 0.0:
            continue
        # Convert m³/s to mm/yr over the source footprint so routed discharge matches strength_m3s.
        extra_annual_mm = (strength * SECONDS_PER_YEAR / total_area_m2) * 1000.0
        if kind == "glacier_melt" and n_seasons >= 2:
            # Peak melt in warm season(s), low winter baseflow.
            prof = np.ones(n_seasons, dtype=float) * 0.25
            prof[n_seasons // 2] = 2.35
            if n_seasons >= 4:
                prof[(n_seasons // 2 - 1) % n_seasons] = 1.15
            shares = prof * base_share
            shares = shares / max(float(np.sum(shares)), 1e-9)
        elif regime == "seasonal" and n_seasons >= 2:
            prof = np.ones(n_seasons, dtype=float) * 0.20
            for s in range(n_seasons // 2):
                prof[s] = 1.80
            shares = prof * base_share
            shares = shares / max(float(np.sum(shares)), 1e-9)
        else:
            shares = base_share

        for c in cells:
            r, col_i = divmod(c, w)
            mask[r, col_i] = True
            for s in range(n_seasons):
                added = extra_annual_mm * float(shares[s])
                runoff[s, r, col_i] += added
                if kind == "glacier_melt" and melt_record is not None:
                    melt_record[s, r, col_i] += added
    return mask


def evaluate_source_outcome(grid: Any, hydrology: Any, operation: Mapping[str, Any]) -> Dict[str, Any]:
    """Measure how much of the traced live course became a simulated river or
    lake after the hydrology rebuild (honest kept-course report, like drawn_rivers.py)."""
    from .river_inclusion import line_cells

    h, w = int(grid.h), int(grid.w)
    is_river = np.asarray(getattr(hydrology, "is_river", np.zeros((h, w), dtype=bool)), dtype=bool)
    lake_mask = np.asarray(getattr(hydrology, "lake_mask", np.zeros((h, w), dtype=bool)), dtype=bool)
    discharge = np.asarray(
        getattr(hydrology, "discharge_mean_m3s", np.zeros((h, w), dtype=float)), dtype=float
    )
    land = np.asarray(getattr(hydrology, "land", np.ones((h, w), dtype=bool)), dtype=bool)

    traced = operation.get("traced_points") or operation.get("points") or []
    cells = line_cells({"points": traced}, w, h) if len(traced) >= 2 else np.array([], dtype=np.int64)
    if cells.size == 0 and operation.get("lon") is not None and operation.get("lat") is not None:
        c0 = _lon_lat_to_cell(float(operation["lon"]), float(operation["lat"]), w, h, bool(getattr(grid, "wraps_x", True)))
        cells = np.array([c0], dtype=np.int64)

    on_land = [int(c) for c in cells if 0 <= int(c) < h * w and land.reshape(-1)[int(c)]]
    if not on_land:
        return {
            "id": str(operation.get("id") or ""),
            "domain": "hydrology",
            "feature_type": "river_source",
            "action": "source",
            "name": str(operation.get("feature_name") or operation.get("name") or "River source"),
            "status": "unmatched",
            "traced_cells": 0,
            "river_cells": 0,
            "lake_cells": 0,
            "kept_share": 0.0,
            "mouth_discharge_m3s": 0.0,
        }

    # Allow 1-cell neighbourhood tolerance (the real solver meanders on the fine grid).
    riv_flat = is_river.reshape(-1)
    lake_flat = lake_mask.reshape(-1)
    q_flat = discharge.reshape(-1)
    wraps_x = bool(getattr(grid, "wraps_x", True))

    river_hits = 0
    lake_hits = 0
    max_q = 0.0
    for c in on_land:
        if riv_flat[c]:
            river_hits += 1
            max_q = max(max_q, float(q_flat[c]))
        elif lake_flat[c]:
            lake_hits += 1
            max_q = max(max_q, float(q_flat[c]))
        else:
            # Check 1-cell corridor (the simulated meander may sit 1 cell beside the preview).
            near_riv = False
            near_lake = False
            for nb, _ in _neighbors(c, w, h, wraps_x):
                if riv_flat[nb]:
                    near_riv = True
                    max_q = max(max_q, float(q_flat[nb]))
                elif lake_flat[nb]:
                    near_lake = True
            if near_riv:
                river_hits += 1
            elif near_lake:
                lake_hits += 1

    kept = river_hits + lake_hits
    kept_share = round(kept / max(len(on_land), 1), 3)
    status = "applied" if kept_share >= 0.5 else "partial" if kept > 0 else "dry"
    return {
        "id": str(operation.get("id") or ""),
        "domain": "hydrology",
        "feature_type": "river_source",
        "action": "source",
        "name": str(operation.get("feature_name") or operation.get("name") or "River source"),
        "kind": str(operation.get("kind") or "spring"),
        "regime": str(operation.get("regime") or "perennial"),
        "status": status,
        "traced_cells": len(on_land),
        "river_cells": river_hits,
        "lake_cells": lake_hits,
        "kept_share": kept_share,
        "mouth_discharge_m3s": round(max_q, 1),
    }


def source_field_snapshot(world_dir: str, *, max_width: int = 240) -> Dict[str, Any]:
    """Return a compact grid snapshot for instant live JS river-source tracing
    in the browser (zero server roundtrips while dragging)."""
    from .river_lines import _course_steps, _river_label_for

    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    npz = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(npz):
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(npz, allow_pickle=False) as saved:
        if "elevation" not in saved.files or "land" not in saved.files:
            raise FileNotFoundError("This world has no saved elevation data")
        elev = np.asarray(saved["elevation"], dtype=np.float32)
        land = np.asarray(saved["land"], dtype=bool)
        is_river = (np.asarray(saved["is_river"], dtype=bool)
                    if "is_river" in saved.files else np.zeros(land.shape, dtype=bool))
        farmland = (np.asarray(saved["farmland"], dtype=bool)
                    if "farmland" in saved.files
                    else np.asarray(saved["cropland"], dtype=bool)
                    if "cropland" in saved.files else np.zeros(land.shape, dtype=bool))

    h0, w0 = land.shape
    step = max(1, int(math.ceil(w0 / max(int(max_width), 32))))
    elev_s = elev[::step, ::step]
    land_s = land[::step, ::step]
    # Preserve thin 1-cell rivers when downsampling by taking max over each stride block.
    hs, ws = land_s.shape
    if step > 1:
        riv_s = np.zeros((hs, ws), dtype=bool)
        farm_s = np.zeros((hs, ws), dtype=bool)
        for dr in range(step):
            for dc in range(step):
                sub_r = is_river[dr::step, dc::step][:hs, :ws]
                sub_f = farmland[dr::step, dc::step][:hs, :ws]
                riv_s[:sub_r.shape[0], :sub_r.shape[1]] |= sub_r
                farm_s[:sub_f.shape[0], :sub_f.shape[1]] |= sub_f
    else:
        riv_s = is_river
        farm_s = farmland

    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    _, ranks = _course_steps(graph)
    rid_s = np.zeros((hs, ws), dtype=np.int32)
    river_names: Dict[str, str] = {}
    if ranks:
        for cell, rank in ranks.items():
            r0, c0 = divmod(int(cell), w0)
            rs, cs = min(hs - 1, r0 // step), min(ws - 1, c0 // step)
            if rid_s[rs, cs] == 0:
                rid_s[rs, cs] = int(rank)
        for rank in sorted(set(ranks.values())):
            name, _ = _river_label_for(world_dir, int(rank))
            if name:
                river_names[str(int(rank))] = name

    # Collect settlements / towns for live "towns passed" read-out.
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    towns: List[Dict[str, Any]] = []
    for key in ("settlements", "towns", "cities"):
        rows = summary.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            name = str(row.get("name") or "").strip()
            lat = row.get("lat")
            lon = row.get("lon")
            if name and lat is not None and lon is not None:
                c = _lon_lat_to_cell(float(lon), float(lat), ws, hs, True)
                towns.append({"cell": c, "name": name, "lat": round(float(lat), 3), "lon": round(float(lon), 3)})
        if towns:
            break

    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius_km = float(cfg.get("radius_km") or 6371.0)
    wraps_x = str(cfg.get("world_kind") or "globe") not in ("disc", "flat")
    cell_km = round((2.0 * math.pi * radius_km) / max(ws, 1), 2) if wraps_x else round(
        float(cfg.get("flat_width_km") or 4000.0) / max(ws, 1), 2
    )
    seed = int(cfg.get("seed") or 0)

    return {
        "active_revision": revision,
        "width": int(ws),
        "height": int(hs),
        "cell_km": cell_km,
        "wraps_x": wraps_x,
        "seed": seed,
        "elevation": [round(float(v), 1) for v in elev_s.reshape(-1)],
        "land": [1 if bool(v) else 0 for v in land_s.reshape(-1)],
        "is_river": [1 if bool(v) else 0 for v in riv_s.reshape(-1)],
        "river_id": [int(v) for v in rid_s.reshape(-1)],
        "river_names": river_names,
        "farmland": [1 if bool(v) else 0 for v in farm_s.reshape(-1)],
        "towns": towns[:300],
    }


def trace_on_world(world_dir: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Server-side trace over a saved world's field snapshot (for parity / API)."""
    snap = source_field_snapshot(world_dir)
    expected = payload.get("active_revision")
    if expected and str(expected) != snap["active_revision"]:
        raise RuntimeError(
            f"The active revision changed from {expected} to {snap['active_revision']}"
        )
    res = trace_river_source(
        snap["elevation"],
        snap["land"],
        snap["width"],
        snap["height"],
        cell_km=snap["cell_km"],
        wraps_x=snap["wraps_x"],
        is_river=snap["is_river"],
        river_id=snap["river_id"],
        river_names=snap["river_names"],
        towns=snap["towns"],
        farmland=snap["farmland"],
        lon=payload.get("lon"),
        lat=payload.get("lat"),
        points=payload.get("points"),
        kind=str(payload.get("kind") or "spring"),
        regime=str(payload.get("regime") or "perennial"),
        strength_m3s=float(payload.get("strength_m3s") or 250.0),
        radius_km=float(payload.get("radius_km") or 0.0),
        seed=snap["seed"],
    )
    res["active_revision"] = snap["active_revision"]
    return res
