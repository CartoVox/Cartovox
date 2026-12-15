"""Navigable river-service route kind, hydrological reach network and routing API.

Implements ES-1 Part R (docs/design/es1-river-service.md):
- Evaluates river reach navigability directly from saved hydrology fields
  (hydrology_graph.json or world_data.npz fallback) without altering the
  physical river.
- Computes physically grounded upstream and downstream river speeds from
  open-channel Manning flow velocity and CartoVox's 45 km/day still-water
  riverboat baseline.
- Provides ``find_river_service_path`` so ES-1 and the author Route tool can
  propose and validate ordered, connected navigable reach corridors between two
  recorded landings.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import heapq
import math
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

import numpy as np

from .manifest import read_json, read_shared_json
from .measurements import route_length_km

#: Permitted service directions relative to ordered landings (origin -> destination).
RIVER_SERVICE_DIRECTIONS: tuple[str, ...] = ("both", "downstream", "upstream")

#: Market transport cost factor (road = 1.0, railway = 1.0, sea_lane = 0.5).
RIVER_SERVICE_COST_FACTOR: float = 0.65

#: Baseline speeds (km/day, 10 navigable hours/day).
#: Still-water speed matches world/travel_settings.py MODES["riverboat"]["speed_km_day"].
RIVER_SERVICE_SPEED_KM_DAY: dict[str, float] = {
    "still": 45.0,
    "downstream": 72.0,
    "upstream": 28.0,
}

#: Manning roughness coefficient for natural navigable lowland rivers.
MANNING_N: float = 0.032

#: Default maximum Chebyshev grid distance (cells) from a settlement to a navigable channel.
DEFAULT_LANDING_CELLS: int = 2


@dataclass(frozen=True)
class NavigableThresholds:
    """Physical criteria for commercial river-service navigability."""

    min_width_m: float = 8.0
    min_depth_m: float = 0.7
    min_low_discharge_m3s: float = 2.0
    max_gradient: float = 0.008


NAVIGABLE_THRESHOLDS = NavigableThresholds()


@dataclass(frozen=True)
class ReachInfo:
    """Immutable hydrologic summary and speeds of one directed river reach."""

    id: int
    cells: tuple[tuple[int, int], ...]
    upstream_reaches: tuple[int, ...]
    downstream_reach: int
    lake_outlet_reach: int | None
    lake_inflow_reaches: tuple[int, ...]
    distributary_of: int | None
    mean_discharge_m3s: float
    minimum_discharge_m3s: float
    bankfull_width_m: float
    bankfull_depth_m: float
    gradient: float
    length_km: float
    navigable: bool
    non_navigable_reason: str | None
    current_m_s: float
    downstream_km_day: float
    upstream_km_day: float
    culvert: int | None = None

    @property
    def start_cell(self) -> tuple[int, int]:
        return self.cells[0]

    @property
    def end_cell(self) -> tuple[int, int]:
        return self.cells[-1]


@dataclass(frozen=True)
class RiverServicePathResult:
    """Result of finding a navigable river-service corridor between two landings."""

    ok: bool
    reason: str | None
    detail: str
    reaches: tuple[int, ...] = ()
    reach_directions: tuple[str, ...] = ()
    direction: str = "both"
    cells: tuple[tuple[int, int], ...] = ()
    landings: tuple[str | None, str | None] = (None, None)
    length_km: float = 0.0
    forward_days: float = 0.0
    reverse_days: float = 0.0
    downstream_days: float = 0.0
    upstream_days: float = 0.0
    min_width_m: float = 0.0
    max_gradient: float = 0.0
    min_discharge_m3s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "detail": self.detail,
            "reaches": list(self.reaches),
            "reach_directions": list(self.reach_directions),
            "direction": self.direction,
            "cells": [[int(r), int(c)] for r, c in self.cells],
            "landings": [self.landings[0], self.landings[1]],
            "length_km": round(self.length_km, 1),
            "forward_days": round(self.forward_days, 2),
            "reverse_days": round(self.reverse_days, 2),
            "downstream_days": round(self.downstream_days, 2),
            "upstream_days": round(self.upstream_days, 2),
            "min_width_m": round(self.min_width_m, 1),
            "max_gradient": round(self.max_gradient, 6),
            "min_discharge_m3s": round(self.min_discharge_m3s, 2),
        }


def reach_speeds(depth_m: float, gradient: float) -> tuple[float, float, float]:
    """Compute (current_m_s, downstream_km_day, upstream_km_day) via Manning's equation."""
    d = max(float(depth_m), 0.1)
    s = max(float(gradient), 1e-5)
    v_c = min(2.20, max(0.35, (1.0 / MANNING_N) * (d ** (2.0 / 3.0)) * math.sqrt(s)))
    v_kmh = v_c * 3.6
    still_kmh = RIVER_SERVICE_SPEED_KM_DAY["still"] / 10.0  # 4.5 km/h
    down_kmh = min(9.5, max(5.5, still_kmh + 0.85 * v_kmh))
    up_kmh = min(3.6, max(1.5, still_kmh - 0.70 * v_kmh))
    return v_c, down_kmh * 10.0, up_kmh * 10.0


def evaluate_reach_navigability(
    *,
    mean_discharge_m3s: float,
    minimum_discharge_m3s: float | None,
    bankfull_width_m: float | None,
    bankfull_depth_m: float | None,
    gradient: float | None,
    culvert: Any = None,
    thresholds: NavigableThresholds = NAVIGABLE_THRESHOLDS,
) -> tuple[bool, str | None, float, float, float, float]:
    """Return (navigable, reason, width_m, depth_m, min_q, grad)."""
    mean_q = max(0.0, float(mean_discharge_m3s or 0.0))
    min_q = mean_q if minimum_discharge_m3s is None else max(0.0, float(minimum_discharge_m3s))
    width_m = (float(bankfull_width_m) if bankfull_width_m is not None and float(bankfull_width_m) > 0.0
               else 4.5 * math.sqrt(mean_q))
    depth_m = (float(bankfull_depth_m) if bankfull_depth_m is not None and float(bankfull_depth_m) > 0.0
               else 0.35 * (mean_q ** 0.4) if mean_q > 0.0 else 0.0)
    grad = max(0.0, float(gradient if gradient is not None else 0.0005))
    if culvert is not None:
        return False, "culverted", width_m, depth_m, min_q, grad
    if min_q < thresholds.min_low_discharge_m3s:
        return False, "ephemeral_or_low_flow", width_m, depth_m, min_q, grad
    if width_m < thresholds.min_width_m or depth_m < thresholds.min_depth_m:
        return False, "too_narrow_or_shallow", width_m, depth_m, min_q, grad
    if grad > thresholds.max_gradient:
        return False, "too_steep_rapids", width_m, depth_m, min_q, grad
    return True, None, width_m, depth_m, min_q, grad


def _grid_wraps(grid: Any) -> tuple[bool, bool]:
    if getattr(grid, "plane", False):
        wraps_x = bool(getattr(grid, "wraps", False))
        wraps_y = bool(getattr(grid, "wraps_y", wraps_x)) if wraps_x else False
        return wraps_x, wraps_y
    return True, False


def _chebyshev_distance(a: tuple[int, int], b: tuple[int, int],
                        h: int, w: int, wraps_x: bool, wraps_y: bool) -> int:
    dr = abs(a[0] - b[0])
    dc = abs(a[1] - b[1])
    if wraps_x:
        dc = min(dc, w - dc)
    if wraps_y:
        dr = min(dr, h - dr)
    return max(dr, dc)


def _step_between(a: tuple[int, int], b: tuple[int, int],
                  h: int, w: int, wraps_x: bool, wraps_y: bool) -> list[tuple[int, int]]:
    """Shortest 8-connected cell sequence from `a` to `b` inclusive."""
    if a == b:
        return [a]
    r0, c0 = a
    r1, c1 = b
    dr = r1 - r0
    dc = c1 - c0
    if wraps_x:
        if dc > w / 2:
            dc -= w
        elif dc < -w / 2:
            dc += w
    if wraps_y:
        if dr > h / 2:
            dr -= h
        elif dr < -h / 2:
            dr += h
    steps = max(abs(dr), abs(dc))
    out: list[tuple[int, int]] = []
    for k in range(steps + 1):
        t = k / steps
        r = int(round(r0 + dr * t))
        c = int(round(c0 + dc * t))
        if wraps_y:
            r %= h
        else:
            r = max(0, min(h - 1, r))
        if wraps_x:
            c %= w
        else:
            c = max(0, min(w - 1, c))
        if not out or out[-1] != (r, c):
            out.append((r, c))
    return out


def _bridge_cells(a: tuple[int, int], b: tuple[int, int],
                  h: int, w: int, wraps_x: bool, wraps_y: bool,
                  lake: np.ndarray | None = None) -> list[tuple[int, int]]:
    """8-connected path across a lake (if `lake` mask given) or straight grid step."""
    if a == b:
        return [a]
    if _chebyshev_distance(a, b, h, w, wraps_x, wraps_y) <= 1:
        return [a, b]
    if lake is not None:
        # Bounded BFS through lake cells (plus the two shoreline cells a, b).
        q: deque[tuple[int, int]] = deque([a])
        parent: dict[tuple[int, int], tuple[int, int] | None] = {a: None}
        limit = 4096
        while q and len(parent) < limit:
            cur = q.popleft()
            if cur == b:
                rev = []
                node: tuple[int, int] | None = b
                while node is not None:
                    rev.append(node)
                    node = parent[node]
                rev.reverse()
                return rev
            r, c = cur
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    nr, nc = r + dr, c + dc
                    if wraps_y:
                        nr %= h
                    elif not (0 <= nr < h):
                        continue
                    if wraps_x:
                        nc %= w
                    elif not (0 <= nc < w):
                        continue
                    nxt = (nr, nc)
                    if nxt in parent:
                        continue
                    if nxt == b or bool(lake[nr, nc]):
                        parent[nxt] = cur
                        q.append(nxt)
    return _step_between(a, b, h, w, wraps_x, wraps_y)


class RiverNetwork:
    """Immutable navigable river-reach network for ES-1, Travel, validation and UI."""

    def __init__(
        self,
        reaches: Sequence[ReachInfo],
        grid: Any,
        *,
        places: Mapping[str, tuple[int, int]] | None = None,
        lake: np.ndarray | None = None,
        thresholds: NavigableThresholds = NAVIGABLE_THRESHOLDS,
    ) -> None:
        self.grid = grid
        self.h = int(grid.h)
        self.w = int(grid.w)
        self.wraps_x, self.wraps_y = _grid_wraps(grid)
        self.thresholds = thresholds
        self.lake = None if lake is None else np.asarray(lake, dtype=bool)
        self.reaches: dict[int, ReachInfo] = {r.id: r for r in reaches}
        self.navigable_ids: frozenset[int] = frozenset(r.id for r in reaches if r.navigable)
        self.places: dict[str, tuple[int, int]] = {
            str(role): (int(cell[0]), int(cell[1]))
            for role, cell in (places or {}).items()
            if isinstance(cell, (list, tuple)) and len(cell) == 2
        }

        # Cell -> list of (reach_id, cell_index_in_reach) for fast landing snapping.
        self._cell_to_reaches: dict[tuple[int, int], list[tuple[int, int]]] = {}
        self._nav_cell_to_reaches: dict[tuple[int, int], list[tuple[int, int]]] = {}
        # Junction cell -> reach ids starting or ending at that cell.
        self._starts_at: dict[tuple[int, int], list[int]] = {}
        self._ends_at: dict[tuple[int, int], list[int]] = {}
        # Explicit directed downstream reach links (including lake bridges and distributaries).
        self._downstream_links: dict[int, list[tuple[int, bool]]] = {}  # rid -> [(next_rid, is_lake_bridge)]
        self._upstream_links: dict[int, list[tuple[int, bool]]] = {}    # rid -> [(prev_rid, is_lake_bridge)]

        for r in reaches:
            for idx, cell in enumerate(r.cells):
                self._cell_to_reaches.setdefault(cell, []).append((r.id, idx))
                if r.navigable:
                    self._nav_cell_to_reaches.setdefault(cell, []).append((r.id, idx))
            self._starts_at.setdefault(r.start_cell, []).append(r.id)
            self._ends_at.setdefault(r.end_cell, []).append(r.id)

        def _add_link(u: int, v: int, is_lake: bool) -> None:
            if u not in self.reaches or v not in self.reaches or u == v:
                return
            lst = self._downstream_links.setdefault(u, [])
            if not any(target == v for target, _ in lst):
                lst.append((v, is_lake))
            rev = self._upstream_links.setdefault(v, [])
            if not any(target == u for target, _ in rev):
                rev.append((u, is_lake))

        for r in reaches:
            if r.downstream_reach >= 0 and r.downstream_reach in self.reaches:
                _add_link(r.id, r.downstream_reach, False)
            if r.lake_outlet_reach is not None and r.lake_outlet_reach in self.reaches:
                _add_link(r.id, r.lake_outlet_reach, True)
            for up in r.upstream_reaches:
                if up in self.reaches:
                    _add_link(up, r.id, False)
            for inflow in r.lake_inflow_reaches:
                if inflow in self.reaches:
                    _add_link(inflow, r.id, True)
            if r.distributary_of is not None and r.distributary_of in self.reaches:
                # A distributary leaves its parent at its start cell.
                _add_link(r.distributary_of, r.id, False)

    def resolve_landing(self, landing: Any) -> tuple[tuple[int, int] | None, str | None]:
        """Resolve a role string, (row, col) cell, or mapping into ((row, col), role)."""
        if isinstance(landing, str):
            role = landing.strip()
            cell = self.places.get(role)
            return (cell, role) if cell is not None else (None, role)
        if isinstance(landing, Mapping):
            role = str(landing.get("role") or landing.get("id") or "").strip() or None
            if "row" in landing and "col" in landing:
                try:
                    return (int(landing["row"]), int(landing["col"])), role
                except (TypeError, ValueError):
                    return None, role
            if role and role in self.places:
                return self.places[role], role
            return None, role
        if isinstance(landing, (list, tuple)) and len(landing) == 2:
            try:
                r, c = int(landing[0]), int(landing[1])
            except (TypeError, ValueError):
                return None, None
            if 0 <= r < self.h and 0 <= c < self.w:
                return (r, c), None
        return None, None

    def snap_to_reaches(
        self,
        cell: tuple[int, int],
        *,
        max_cells: int = DEFAULT_LANDING_CELLS,
        navigable_only: bool = True,
    ) -> list[tuple[int, int, int]]:
        """Return [(distance_cells, reach_id, cell_index)] near `cell`, sorted closest first."""
        table = self._nav_cell_to_reaches if navigable_only else self._cell_to_reaches
        r0, c0 = cell
        best_by_reach: dict[int, tuple[int, int]] = {}
        for dr in range(-max_cells, max_cells + 1):
            nr = r0 + dr
            if self.wraps_y:
                nr %= self.h
            elif not (0 <= nr < self.h):
                continue
            for dc in range(-max_cells, max_cells + 1):
                nc = c0 + dc
                if self.wraps_x:
                    nc %= self.w
                elif not (0 <= nc < self.w):
                    continue
                hits = table.get((nr, nc))
                if not hits:
                    continue
                dist = max(abs(dr), abs(dc))
                for rid, idx in hits:
                    prev = best_by_reach.get(rid)
                    if prev is None or (dist, idx) < prev:
                        best_by_reach[rid] = (dist, idx)
        result = [(dist, rid, idx) for rid, (dist, idx) in best_by_reach.items()]
        result.sort()
        return result

    def adjacent_reaches(
        self,
        reach_id: int,
        exit_end: str,
        *,
        navigable_only: bool = True,
    ) -> list[tuple[int, str, bool]]:
        """Reaches reachable when exiting `reach_id` at `exit_end` ('start' or 'end').

        Returns [(next_reach_id, travel_direction_on_next_reach, is_lake_bridge)].
        """
        r = self.reaches[reach_id]
        allowed = self.navigable_ids if navigable_only else self.reaches
        found: dict[tuple[int, str], bool] = {}

        def _offer(nxt_id: int, nxt_dir: str, is_lake: bool) -> None:
            if nxt_id == reach_id or nxt_id not in allowed:
                return
            key = (nxt_id, nxt_dir)
            if key not in found or (found[key] and not is_lake):
                found[key] = is_lake

        if exit_end == "end":
            # Moving downstream out of `r`: enter downstream links at their start (downstream).
            for nxt_id, is_lake in self._downstream_links.get(reach_id, ()):
                _offer(nxt_id, "downstream", is_lake)
            # At the confluence cell r.end_cell, can also enter other reaches starting there
            # (downstream) or turn upstream into sibling tributaries ending at the same confluence.
            for nxt_id in self._starts_at.get(r.end_cell, ()):
                _offer(nxt_id, "downstream", False)
            for nxt_id in self._ends_at.get(r.end_cell, ()):
                _offer(nxt_id, "upstream", False)
        else:
            # Moving upstream out of `r`: enter upstream links at their end (upstream).
            for prev_id, is_lake in self._upstream_links.get(reach_id, ()):
                _offer(prev_id, "upstream", is_lake)
            # At r.start_cell, can enter reaches ending there (upstream) or another distributary
            # / sibling branch starting there (downstream).
            for prev_id in self._ends_at.get(r.start_cell, ()):
                _offer(prev_id, "upstream", False)
            for sib_id in self._starts_at.get(r.start_cell, ()):
                _offer(sib_id, "downstream", False)

        return sorted((nid, ndir, is_lake) for (nid, ndir), is_lake in found.items())

    def are_reaches_connected(
        self,
        reach_ids: Sequence[int],
        *,
        direction: str = "both",
        navigable_only: bool = True,
    ) -> tuple[bool, str | None, tuple[str, ...]]:
        """Check whether `reach_ids` form an ordered, connected sequence of reaches.

        Returns (ok, error_message, reach_directions).
        """
        if direction not in RIVER_SERVICE_DIRECTIONS:
            return False, f"Unsupported river service direction: {direction!r}", ()
        ids = [int(x) for x in reach_ids]
        if not ids:
            return False, "River service requires at least one navigable reach", ()
        if len(set(ids)) != len(ids):
            return False, "River service repeats a reach", ()
        for rid in ids:
            if rid not in self.reaches:
                return False, f"Unknown river reach id: {rid}", ()
            if navigable_only and rid not in self.navigable_ids:
                reason = self.reaches[rid].non_navigable_reason or "not_navigable"
                return False, f"Reach {rid} is not navigable ({reason})", ()
        if len(ids) == 1:
            rdir = "upstream" if direction == "upstream" else "downstream"
            return True, None, (rdir,)

        # Determine valid travel direction for every step (u -> v).
        allowed_dirs = (
            ("downstream",) if direction == "downstream"
            else ("upstream",) if direction == "upstream"
            else ("downstream", "upstream")
        )
        # Dynamic programming over possible direction of the first reach.
        possible: list[tuple[str, ...]] = []
        for first_dir in allowed_dirs:
            seq = [first_dir]
            ok = True
            for u, v in zip(ids, ids[1:]):
                exit_end = "end" if seq[-1] == "downstream" else "start"
                adj = self.adjacent_reaches(u, exit_end, navigable_only=navigable_only)
                match = [ndir for nid, ndir, _lake in adj if nid == v and ndir in allowed_dirs]
                if not match:
                    ok = False
                    break
                seq.append(match[0])
            if ok:
                possible.append(tuple(seq))
        if not possible:
            return False, "River service reaches are not connected in the requested direction", ()
        return True, None, possible[0]


def _reach_length_km(grid: Any, cells: Sequence[tuple[int, int]]) -> float:
    if len(cells) < 2:
        return 0.0
    return float(route_length_km(grid, np.asarray(cells, dtype=float)))


def build_river_network(
    source: Any,
    grid: Any,
    *,
    places: Mapping[str, tuple[int, int]] | None = None,
    land: np.ndarray | None = None,
    lake: np.ndarray | None = None,
    elevation: np.ndarray | None = None,
    discharge_mean: np.ndarray | None = None,
    discharge_min: np.ndarray | None = None,
    channel_width: np.ndarray | None = None,
    channel_receiver: np.ndarray | None = None,
    thresholds: NavigableThresholds = NAVIGABLE_THRESHOLDS,
) -> RiverNetwork:
    """Build a :class:`RiverNetwork` from a saved ``hydrology_graph.json`` dict,
    an in-memory ``Hydrology`` object, or raw raster fields."""
    h, w = int(grid.h), int(grid.w)
    raw_reaches: list[Mapping[str, Any]] = []
    if isinstance(source, Mapping):
        raw_reaches = list(source.get("river_reaches") or [])
    elif source is not None and getattr(source, "river_reaches", None):
        raw_reaches = list(getattr(source, "river_reaches") or [])
        if elevation is None and hasattr(source, "elevation"):
            elevation = getattr(source, "elevation")
        if lake is None and hasattr(source, "lake"):
            lake = getattr(source, "lake")
        if discharge_mean is None and hasattr(source, "discharge_mean_m3s"):
            discharge_mean = getattr(source, "discharge_mean_m3s")
        if discharge_min is None and hasattr(source, "discharge_min_m3s"):
            discharge_min = getattr(source, "discharge_min_m3s")
    elif channel_receiver is not None and discharge_mean is not None:
        from .flat_atlas import river_reaches as _trace_reaches
        is_river = (np.asarray(discharge_mean, dtype=float) >= 2.0)
        if land is not None:
            is_river = is_river & np.asarray(land, dtype=bool)
        if lake is not None:
            is_river = is_river & ~np.asarray(lake, dtype=bool)
        cell_km = float(getattr(grid, "cell_km", 2.0 * math.pi * float(grid.radius_km) / max(w, 1)))
        raw_reaches = _trace_reaches(
            is_river,
            channel_receiver,
            np.zeros(is_river.shape, dtype=float),
            discharge_mean,
            elevation=elevation,
            land=land,
            discharge_min_m3s=discharge_min,
            cell_km=cell_km,
            wraps=_grid_wraps(grid),
        )

    elev_arr = None if elevation is None else np.asarray(elevation, dtype=float)
    q_mean_arr = None if discharge_mean is None else np.asarray(discharge_mean, dtype=float)
    q_min_arr = None if discharge_min is None else np.asarray(discharge_min, dtype=float)
    w_arr = None if channel_width is None else np.asarray(channel_width, dtype=float)

    built: list[ReachInfo] = []
    for index, raw in enumerate(raw_reaches):
        rid = int(raw.get("id", index))
        flat_cells = raw.get("cells")
        if flat_cells is None:
            flat_cells = raw.get("path")
        if flat_cells is None:
            continue
        arr = np.asarray(flat_cells)
        if arr.ndim == 2 and arr.shape[1] == 2:
            cells = tuple((int(r), int(c)) for r, c in arr
                          if 0 <= int(r) < h and 0 <= int(c) < w)
        else:
            flat = arr.reshape(-1)
            cells = tuple((int(cell) // w, int(cell) % w) for cell in flat
                          if 0 <= int(cell) < h * w)
        if len(cells) < 2:
            continue

        # Deduplicate consecutive repeats cleanly.
        clean: list[tuple[int, int]] = []
        for rc in cells:
            if not clean or clean[-1] != rc:
                clean.append(rc)
        if len(clean) < 2:
            continue
        cells = tuple(clean)

        length_km = float(raw.get("length_km") or 0.0)
        if length_km <= 0.0:
            length_km = _reach_length_km(grid, cells)

        mean_q = raw.get("mean_discharge_m3s")
        if mean_q is None and q_mean_arr is not None:
            own = cells[:-1]
            mean_q = float(np.max([q_mean_arr[r, c] for r, c in own]))
        mean_q = float(mean_q or 0.0)

        min_q = raw.get("minimum_discharge_m3s")
        if min_q is None and q_min_arr is not None:
            own = cells[:-1]
            min_q = float(np.min([q_min_arr[r, c] for r, c in own]))

        bf_width = raw.get("bankfull_width_m")
        if (bf_width is None or float(bf_width) <= 0.0) and w_arr is not None:
            own = cells[:-1]
            bf_width = float(np.median([w_arr[r, c] for r, c in own]))

        bf_depth = raw.get("bankfull_depth_m")

        grad = raw.get("channel_gradient")
        if grad is None or float(grad) <= 0.0:
            grad = raw.get("slope")
        if (grad is None or float(grad) <= 0.0) and elev_arr is not None and length_km > 0.0:
            drop = max(0.0, float(elev_arr[cells[0]] - elev_arr[cells[-1]]))
            grad = drop / (length_km * 1000.0)

        culvert = raw.get("culvert")
        nav, reason, width_m, depth_m, min_q_val, grad_val = evaluate_reach_navigability(
            mean_discharge_m3s=mean_q,
            minimum_discharge_m3s=min_q,
            bankfull_width_m=bf_width,
            bankfull_depth_m=bf_depth,
            gradient=grad,
            culvert=culvert,
            thresholds=thresholds,
        )
        v_c, down_day, up_day = reach_speeds(depth_m, grad_val)
        lake_out = raw.get("lake_outlet_reach")
        dist_of = raw.get("distributary_of")
        built.append(ReachInfo(
            id=rid,
            cells=cells,
            upstream_reaches=tuple(int(x) for x in raw.get("upstream_reaches") or ()),
            downstream_reach=int(raw.get("downstream_reach", -1)),
            lake_outlet_reach=None if lake_out is None else int(lake_out),
            lake_inflow_reaches=tuple(int(x) for x in raw.get("lake_inflow_reaches") or ()),
            distributary_of=None if dist_of is None else int(dist_of),
            mean_discharge_m3s=mean_q,
            minimum_discharge_m3s=min_q_val,
            bankfull_width_m=width_m,
            bankfull_depth_m=depth_m,
            gradient=grad_val,
            length_km=length_km,
            navigable=nav,
            non_navigable_reason=reason,
            current_m_s=v_c,
            downstream_km_day=down_day,
            upstream_km_day=up_day,
            culvert=None if culvert is None else int(culvert),
        ))
    return RiverNetwork(built, grid, places=places, lake=lake, thresholds=thresholds)


def load_river_network(
    world_dir: str,
    *,
    thresholds: NavigableThresholds = NAVIGABLE_THRESHOLDS,
) -> RiverNetwork:
    """Load the world's :class:`RiverNetwork` from saved files on disk."""
    root = Path(world_dir)
    config = read_json(str(root / "world_config.json"), {}) or {}
    radius_km = float(config.get("radius_km") or 6371.0)
    graph = read_shared_json(str(root / "hydrology_graph.json"), None)

    places: dict[str, tuple[int, int]] = {}
    summary = (read_shared_json(str(root / "world_summary.json"), {}) or {}
               if config.get("save_json", True) else {})
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for idx, row in enumerate(summary.get(key) or [], 1):
            if isinstance(row, Mapping) and "row" in row and "col" in row:
                places[f"{prefix}{idx}"] = (int(row["row"]), int(row["col"]))
    if not places:
        tsrc = read_json(str(root / "transport_source.json"), None) or {}
        for role, cell in (tsrc.get("settlement") or {}).get("route_places", {}).items():
            if isinstance(cell, (list, tuple)) and len(cell) == 2:
                places[str(role)] = (int(cell[0]), int(cell[1]))

    land = lake = elev = q_mean = q_min = width = receiver = None
    shape = None
    data_path = root / "world_data.npz"
    if data_path.exists():
        with np.load(str(data_path), allow_pickle=False) as saved:
            if "elevation" in saved:
                elev = np.asarray(saved["elevation"], dtype=float)
                shape = elev.shape
            elif "land" in saved:
                shape = saved["land"].shape
            if "land" in saved:
                land = np.asarray(saved["land"], dtype=bool)
            if "lake" in saved:
                lake = np.asarray(saved["lake"], dtype=bool)
            if "discharge_mean_m3s" in saved:
                q_mean = np.asarray(saved["discharge_mean_m3s"], dtype=float)
            if "discharge_min_m3s" in saved:
                q_min = np.asarray(saved["discharge_min_m3s"], dtype=float)
            if "channel_width" in saved:
                width = np.asarray(saved["channel_width"], dtype=float)
            if "channel_receiver" in saved:
                receiver = np.asarray(saved["channel_receiver"], dtype=np.int64)

    if shape is None:
        shape = (int(config.get("height") or 180), int(config.get("width") or 360))

    grid_ns: Any = SimpleNamespace(h=shape[0], w=shape[1], radius_km=radius_km)
    flat_meta = read_json(str(root / "flat_world.json"), None)
    if isinstance(flat_meta, Mapping) and flat_meta.get("cell_km"):
        grid_ns = SimpleNamespace(
            h=shape[0], w=shape[1], radius_km=radius_km,
            plane=True, cell_km=float(flat_meta["cell_km"]),
            wraps=bool(flat_meta.get("wraps")),
            wraps_y=bool(flat_meta.get("wraps_y", flat_meta.get("wraps"))),
        )

    return build_river_network(
        graph,
        grid_ns,
        places=places,
        land=land,
        lake=lake,
        elevation=elev,
        discharge_mean=q_mean,
        discharge_min=q_min,
        channel_width=width,
        channel_receiver=receiver,
        thresholds=thresholds,
    )


def _subreach_metrics(
    network: RiverNetwork,
    reach: ReachInfo,
    sub_cells: Sequence[tuple[int, int]],
    travel_dir: str,
) -> tuple[float, float, float]:
    """Return (km, forward_days, reverse_days) for traversing `sub_cells` of `reach`."""
    km = _reach_length_km(network.grid, sub_cells)
    if km <= 0.0:
        return 0.0, 0.0, 0.0
    if travel_dir == "downstream":
        return km, km / reach.downstream_km_day, km / reach.upstream_km_day
    return km, km / reach.upstream_km_day, km / reach.downstream_km_day


def _append_cells(
    acc: list[tuple[int, int]],
    extra: Sequence[tuple[int, int]],
    network: RiverNetwork,
    *,
    is_lake_bridge: bool = False,
) -> None:
    if not extra:
        return
    if acc and acc[-1] != extra[0]:
        bridge = _bridge_cells(
            acc[-1], extra[0], network.h, network.w,
            network.wraps_x, network.wraps_y,
            lake=network.lake if is_lake_bridge else None,
        )
        for pt in bridge:
            if not acc or acc[-1] != pt:
                acc.append(pt)
    for pt in extra:
        if not acc or acc[-1] != pt:
            acc.append(pt)


def _solve_reach_route(
    network: RiverNetwork,
    origin_cell: tuple[int, int],
    dest_cell: tuple[int, int],
    origin_snaps: Sequence[tuple[int, int, int]],
    dest_snaps: Sequence[tuple[int, int, int]],
    *,
    direction: str,
    navigable_only: bool,
) -> dict[str, Any] | None:
    """Deterministic Dijkstra over ordered, connected reaches from origin_snaps to dest_snaps."""
    allowed_dirs = (
        ("downstream",) if direction == "downstream"
        else ("upstream",) if direction == "upstream"
        else ("downstream", "upstream")
    )
    dest_by_reach: dict[int, list[tuple[int, int]]] = {}
    for dist, rid, idx in dest_snaps:
        dest_by_reach.setdefault(rid, []).append((dist, idx))

    # Candidate complete solutions: (score_days, km, reaches_tuple, record_dict)
    best_complete: tuple[float, float, tuple[int, ...], dict[str, Any]] | None = None

    def _consider(score: float, km: float, reaches: tuple[int, ...], record: dict[str, Any]) -> None:
        nonlocal best_complete
        cand = (round(score, 6), round(km, 6), reaches)
        if best_complete is None or cand < (best_complete[0], best_complete[1], best_complete[2]):
            best_complete = (cand[0], cand[1], cand[2], record)

    # Same-reach direct routes.
    for _odist, rid, oidx in origin_snaps:
        if rid not in dest_by_reach:
            continue
        r = network.reaches[rid]
        for _ddist, didx in dest_by_reach[rid]:
            if oidx == didx:
                if origin_cell == dest_cell:
                    continue
                # Two distinct landings snapping to the same reach cell: short ferry crossing.
                tdir = "upstream" if direction == "upstream" else "downstream"
                cells_list: list[tuple[int, int]] = []
                _append_cells(cells_list, [origin_cell, r.cells[oidx], dest_cell], network)
                km = _reach_length_km(network.grid, cells_list)
                speed_f = r.downstream_km_day if tdir == "downstream" else r.upstream_km_day
                speed_r = r.upstream_km_day if tdir == "downstream" else r.downstream_km_day
                fdays, rdays = km / speed_f, km / speed_r
                score = fdays if direction != "both" else 0.5 * (fdays + rdays)
                _consider(score, km, (rid,), {
                    "reaches": (rid,),
                    "reach_directions": (tdir,),
                    "cells": tuple(cells_list),
                    "length_km": km,
                    "forward_days": fdays,
                    "reverse_days": rdays,
                })
                continue
            if oidx < didx:
                if "downstream" not in allowed_dirs:
                    continue
                sub = r.cells[oidx:didx + 1]
                tdir = "downstream"
            else:
                if "upstream" not in allowed_dirs:
                    continue
                sub = r.cells[didx:oidx + 1][::-1]
                tdir = "upstream"
            km, fdays, rdays = _subreach_metrics(network, r, sub, tdir)
            cells_list = []
            _append_cells(cells_list, [origin_cell], network)
            _append_cells(cells_list, sub, network)
            _append_cells(cells_list, [dest_cell], network)
            score = fdays if direction != "both" else 0.5 * (fdays + rdays)
            _consider(score, km, (rid,), {
                "reaches": (rid,),
                "reach_directions": (tdir,),
                "cells": tuple(cells_list),
                "length_km": km,
                "forward_days": fdays,
                "reverse_days": rdays,
            })

    # Multi-reach Dijkstra: state is (reach_id, exit_end) where exit_end in ('start', 'end').
    # Queue item: (score_days, km, reaches_tuple, reach_dirs_tuple, fdays, rdays, exit_end, cells_tuple)
    pq: list[tuple[float, float, tuple[int, ...], tuple[str, ...], float, float, str, tuple[tuple[int, int], ...]]] = []
    settled: dict[tuple[int, str], tuple[float, float, tuple[int, ...]]] = {}

    for _odist, rid, oidx in origin_snaps:
        r = network.reaches[rid]
        for tdir in allowed_dirs:
            if tdir == "downstream":
                sub = r.cells[oidx:]
                exit_end = "end"
            else:
                sub = r.cells[:oidx + 1][::-1]
                exit_end = "start"
            km, fdays, rdays = _subreach_metrics(network, r, sub, tdir)
            cells_list = []
            _append_cells(cells_list, [origin_cell], network)
            _append_cells(cells_list, sub, network)
            score = fdays if direction != "both" else 0.5 * (fdays + rdays)
            heapq.heappush(pq, (score, km, (rid,), (tdir,), fdays, rdays, exit_end, tuple(cells_list)))

    while pq:
        score, km, reaches, rdirs, fdays, rdays, exit_end, path_cells = heapq.heappop(pq)
        if best_complete is not None and score > best_complete[0] + 1e-6:
            break
        cur_rid = reaches[-1]
        state = (cur_rid, exit_end)
        key = (round(score, 6), round(km, 6), reaches)
        if state in settled and settled[state] <= key:
            continue
        settled[state] = key

        for nxt_rid, nxt_dir, is_lake in network.adjacent_reaches(
            cur_rid, exit_end, navigable_only=navigable_only
        ):
            if nxt_dir not in allowed_dirs or nxt_rid in reaches:
                continue
            nxt_r = network.reaches[nxt_rid]
            nxt_exit = "end" if nxt_dir == "downstream" else "start"
            # Lake bridge cost (if any) at still-water pace 45 km/day.
            bridge_km = 0.0
            bridge_days = 0.0
            entry_cell = nxt_r.start_cell if nxt_dir == "downstream" else nxt_r.end_cell
            if is_lake and path_cells[-1] != entry_cell:
                bridge = _bridge_cells(
                    path_cells[-1], entry_cell, network.h, network.w,
                    network.wraps_x, network.wraps_y, lake=network.lake,
                )
                bridge_km = _reach_length_km(network.grid, bridge)
                bridge_days = bridge_km / RIVER_SERVICE_SPEED_KM_DAY["still"]

            # Check if destination lies on nxt_rid.
            if nxt_rid in dest_by_reach:
                for _ddist, didx in dest_by_reach[nxt_rid]:
                    sub = nxt_r.cells[:didx + 1] if nxt_dir == "downstream" else nxt_r.cells[didx:][::-1]
                    skm, sf, sr = _subreach_metrics(network, nxt_r, sub, nxt_dir)
                    tot_km = km + bridge_km + skm
                    tot_f = fdays + bridge_days + sf
                    tot_r = rdays + bridge_days + sr
                    tot_score = tot_f if direction != "both" else 0.5 * (tot_f + tot_r)
                    cells_list = list(path_cells)
                    _append_cells(cells_list, sub, network, is_lake_bridge=is_lake)
                    _append_cells(cells_list, [dest_cell], network)
                    _consider(tot_score, tot_km, reaches + (nxt_rid,), {
                        "reaches": reaches + (nxt_rid,),
                        "reach_directions": rdirs + (nxt_dir,),
                        "cells": tuple(cells_list),
                        "length_km": tot_km,
                        "forward_days": tot_f,
                        "reverse_days": tot_r,
                    })

            # Otherwise continue traversing the entire reach nxt_rid.
            full_sub = nxt_r.cells if nxt_dir == "downstream" else nxt_r.cells[::-1]
            skm, sf, sr = _subreach_metrics(network, nxt_r, full_sub, nxt_dir)
            tot_km = km + bridge_km + skm
            tot_f = fdays + bridge_days + sf
            tot_r = rdays + bridge_days + sr
            tot_score = tot_f if direction != "both" else 0.5 * (tot_f + tot_r)
            if best_complete is not None and tot_score > best_complete[0] + 1e-6:
                continue
            cells_list = list(path_cells)
            _append_cells(cells_list, full_sub, network, is_lake_bridge=is_lake)
            heapq.heappush(pq, (
                tot_score, tot_km, reaches + (nxt_rid,), rdirs + (nxt_dir,),
                tot_f, tot_r, nxt_exit, tuple(cells_list),
            ))

    return None if best_complete is None else best_complete[3]


def _reason_label(code: str | None) -> str:
    return {
        "culverted": "culverted underground channel",
        "ephemeral_or_low_flow": "seasonal or insufficient low-water flow",
        "too_narrow_or_shallow": "channel too narrow or shallow",
        "too_steep_rapids": "steep rapids or falls",
    }.get(str(code or ""), "not navigable")


def find_river_service_path(
    network: RiverNetwork,
    origin: Any,
    destination: Any,
    *,
    max_landing_cells: int = DEFAULT_LANDING_CELLS,
    direction: str = "both",
) -> RiverServicePathResult:
    """Find an ordered, connected navigable river-reach path between two landings.

    Designed for ES-1 to propose river services and for the author Route tool
    to preview and validate drawn river services.
    """
    if direction not in RIVER_SERVICE_DIRECTIONS:
        return RiverServicePathResult(
            ok=False, reason="invalid_direction",
            detail=f"Direction must be one of {', '.join(RIVER_SERVICE_DIRECTIONS)}.",
            direction=str(direction),
        )
    o_cell, o_role = network.resolve_landing(origin)
    d_cell, d_role = network.resolve_landing(destination)
    if o_cell is None or d_cell is None:
        return RiverServicePathResult(
            ok=False, reason="unknown_landing",
            detail="Both river service landings must resolve to valid grid cells or recorded settlements.",
            direction=direction, landings=(o_role, d_role),
        )
    if (o_role and d_role and o_role == d_role) or (o_role is None and d_role is None and o_cell == d_cell):
        return RiverServicePathResult(
            ok=False, reason="same_landing",
            detail="Choose two different landings for a river service.",
            direction=direction, landings=(o_role, d_role),
        )

    o_snaps = network.snap_to_reaches(o_cell, max_cells=max_landing_cells, navigable_only=True)
    if not o_snaps:
        any_o = network.snap_to_reaches(o_cell, max_cells=max_landing_cells, navigable_only=False)
        if any_o:
            r = network.reaches[any_o[0][1]]
            detail = f"Origin lies on reach {r.id}, which is not navigable ({_reason_label(r.non_navigable_reason)})."
        else:
            detail = "Origin landing is not beside a navigable river."
        return RiverServicePathResult(
            ok=False, reason="origin_not_on_navigable_river", detail=detail,
            direction=direction, landings=(o_role, d_role),
        )

    d_snaps = network.snap_to_reaches(d_cell, max_cells=max_landing_cells, navigable_only=True)
    if not d_snaps:
        any_d = network.snap_to_reaches(d_cell, max_cells=max_landing_cells, navigable_only=False)
        if any_d:
            r = network.reaches[any_d[0][1]]
            detail = f"Destination lies on reach {r.id}, which is not navigable ({_reason_label(r.non_navigable_reason)})."
        else:
            detail = "Destination landing is not beside a navigable river."
        return RiverServicePathResult(
            ok=False, reason="destination_not_on_navigable_river", detail=detail,
            direction=direction, landings=(o_role, d_role),
        )

    solved = _solve_reach_route(
        network, o_cell, d_cell, o_snaps, d_snaps,
        direction=direction, navigable_only=True,
    )
    if solved is None:
        if direction != "both":
            both_solved = _solve_reach_route(
                network, o_cell, d_cell, o_snaps, d_snaps,
                direction="both", navigable_only=True,
            )
            if both_solved is not None:
                return RiverServicePathResult(
                    ok=False, reason="wrong_flow_direction",
                    detail=(f"A navigable corridor exists between these landings, but it does not run strictly "
                            f"{direction} from origin to destination."),
                    direction=direction, landings=(o_role, d_role),
                )
        # Check if a hydrological path exists through non-navigable reaches to explain why.
        any_o = network.snap_to_reaches(o_cell, max_cells=max_landing_cells, navigable_only=False)
        any_d = network.snap_to_reaches(d_cell, max_cells=max_landing_cells, navigable_only=False)
        hydro_path = _solve_reach_route(
            network, o_cell, d_cell, any_o, any_d,
            direction="both", navigable_only=False,
        )
        if hydro_path is not None:
            blockers = sorted({
                _reason_label(network.reaches[rid].non_navigable_reason)
                for rid in hydro_path["reaches"]
                if rid not in network.navigable_ids
            })
            detail = "Connected river channel is blocked by " + ", ".join(blockers or ["unnavigable water"]) + "."
        else:
            detail = "Landings lie on disconnected river basins."
        return RiverServicePathResult(
            ok=False, reason="no_connected_navigable_path", detail=detail,
            direction=direction, landings=(o_role, d_role),
        )

    reaches = solved["reaches"]
    rdirs = solved["reach_directions"]
    reach_objs = [network.reaches[rid] for rid in reaches]
    fdays = float(solved["forward_days"])
    rdays = float(solved["reverse_days"])
    if all(d == "downstream" for d in rdirs):
        down_days, up_days = fdays, rdays
    elif all(d == "upstream" for d in rdirs):
        down_days, up_days = rdays, fdays
    else:
        down_days, up_days = min(fdays, rdays), max(fdays, rdays)

    return RiverServicePathResult(
        ok=True,
        reason=None,
        detail="",
        reaches=reaches,
        reach_directions=rdirs,
        direction=direction,
        cells=solved["cells"],
        landings=(o_role, d_role),
        length_km=float(solved["length_km"]),
        forward_days=fdays,
        reverse_days=rdays,
        downstream_days=down_days,
        upstream_days=up_days,
        min_width_m=min(r.bankfull_width_m for r in reach_objs),
        max_gradient=max(r.gradient for r in reach_objs),
        min_discharge_m3s=min(r.minimum_discharge_m3s for r in reach_objs),
    )


def river_service_travel_days(
    network: RiverNetwork,
    reaches: Sequence[int],
    *,
    reverse: bool = False,
    temp_field: np.ndarray | None = None,
) -> float:
    """Compute hydrological travel days along an ordered sequence of reaches.

    ``reverse=False`` travels in the service's recorded order (origin -> destination);
    ``reverse=True`` travels back (destination -> origin). When ``temp_field`` is
    supplied (degrees C on the grid), cold-water / river-ice penalties apply below -2 C.
    """
    ok, err, rdirs = network.are_reaches_connected(reaches, direction="both", navigable_only=False)
    if not ok:
        raise ValueError(err or "Invalid river service reach sequence")
    ids = [int(r) for r in reaches]
    dirs = list(rdirs)
    if reverse:
        ids = list(reversed(ids))
        dirs = ["upstream" if d == "downstream" else "downstream" for d in reversed(dirs)]
    total = 0.0
    for rid, rdir in zip(ids, dirs):
        reach = network.reaches[rid]
        speed = reach.downstream_km_day if rdir == "downstream" else reach.upstream_km_day
        ice_mult = 1.0
        if temp_field is not None:
            temps = [float(temp_field[r, c]) for r, c in reach.cells]
            mean_t = sum(temps) / max(1, len(temps))
            if mean_t < -2.0:
                ice_mult = 1.0 + min(1.5, max(0.0, (-mean_t - 2.0) / 25.0))
        total += (reach.length_km / max(speed, 1.0)) * ice_mult
    return total


def validate_river_service_record(
    record: Mapping[str, Any],
    network: RiverNetwork,
    *,
    places: Mapping[str, Any] | None = None,
    cities: Mapping[str, str] | None = None,
    max_landing_cells: int = DEFAULT_LANDING_CELLS,
) -> list[str]:
    """Validate one river-service record against a saved :class:`RiverNetwork`."""
    issues: list[str] = []
    direction = str(record.get("direction") or "both")
    if direction not in RIVER_SERVICE_DIRECTIONS:
        issues.append(f"invalid direction {direction!r}")
    ends = record.get("endpoints") if "endpoints" in record else record.get("ends")
    if not isinstance(ends, (list, tuple)) or len(ends) != 2 or not ends[0] or not ends[1]:
        issues.append("river service requires two recorded landings")
        return issues
    if ends[0] == ends[1]:
        issues.append("river service landings must be distinct")
    if cities is not None:
        for role in ends:
            if str(role) not in cities:
                issues.append(f"unknown settlement landing {role!r}")
    reaches = record.get("reaches")
    if not isinstance(reaches, (list, tuple)) or not reaches:
        issues.append("river service requires ordered connected navigable reaches")
        return issues
    ok, err, _dirs = network.are_reaches_connected(reaches, direction=direction, navigable_only=True)
    if not ok:
        issues.append(err or "reaches are not connected and navigable")
        return issues
    # Verify both landings stand beside the first and last reaches.
    place_map = places if places is not None else network.places
    first_r, last_r = network.reaches[int(reaches[0])], network.reaches[int(reaches[-1])]
    for label, role, reach in (("origin", str(ends[0]), first_r), ("destination", str(ends[1]), last_r)):
        cell = place_map.get(role)
        if cell is None:
            continue
        rc = (int(cell[0]), int(cell[1]))
        dist = min(_chebyshev_distance(rc, pt, network.h, network.w, network.wraps_x, network.wraps_y)
                   for pt in reach.cells)
        if dist > max_landing_cells:
            issues.append(f"{label} landing {role!r} is {dist} cells from reach {reach.id} (max {max_landing_cells})")
    return issues


def navigable_reaches_geojson(world_dir: str) -> dict[str, Any]:
    """Return a GeoJSON FeatureCollection of ONLY navigable river reaches and eligible landings."""
    from .line_geometry import cell_centres, line_geometry

    network = load_river_network(world_dir)
    root = Path(world_dir)
    summary = read_shared_json(str(root / "world_summary.json"), {}) or {}
    city_names = (summary.get("names") or {}).get("cities") or {}

    features: list[dict[str, Any]] = []
    for rid in sorted(network.navigable_ids):
        reach = network.reaches[rid]
        pts = cell_centres(network.grid, np.asarray(reach.cells, dtype=float))
        if getattr(network.grid, "plane", False):
            from .line_geometry import split_sheet_line
            lines = (split_sheet_line(pts, (360.0, 180.0), wrap_rows=network.wraps_y)
                     if network.wraps_x else [pts.round(6).tolist()])
            geom = ({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1
                    else {"type": "MultiLineString", "coordinates": lines})
        else:
            geom = line_geometry(pts)
        features.append({
            "type": "Feature",
            "properties": {
                "id": reach.id,
                "length_km": round(reach.length_km, 1),
                "mean_discharge_m3s": round(reach.mean_discharge_m3s, 1),
                "minimum_discharge_m3s": round(reach.minimum_discharge_m3s, 1),
                "bankfull_width_m": round(reach.bankfull_width_m, 1),
                "bankfull_depth_m": round(reach.bankfull_depth_m, 2),
                "gradient": round(reach.gradient, 6),
                "downstream_km_day": round(reach.downstream_km_day, 1),
                "upstream_km_day": round(reach.upstream_km_day, 1),
            },
            "geometry": geom,
        })

    landings: list[dict[str, Any]] = []
    for role, cell in sorted(network.places.items()):
        snaps = network.snap_to_reaches(cell, max_cells=DEFAULT_LANDING_CELLS, navigable_only=True)
        if not snaps:
            continue
        pt = cell_centres(network.grid, np.asarray([cell], dtype=float))[0]
        landings.append({
            "role": role,
            "name": city_names.get(role) or role,
            "row": int(cell[0]),
            "col": int(cell[1]),
            "lon": round(float(pt[0]), 5),
            "lat": round(float(pt[1]), 5),
            "reach_id": int(snaps[0][1]),
        })

    return {
        "type": "FeatureCollection",
        "features": features,
        "landings": landings,
        "count": len(features),
        "thresholds": {
            "min_width_m": network.thresholds.min_width_m,
            "min_depth_m": network.thresholds.min_depth_m,
            "min_low_discharge_m3s": network.thresholds.min_low_discharge_m3s,
            "max_gradient": network.thresholds.max_gradient,
        },
    }


def _resolve_preview_endpoint(network: RiverNetwork, raw: Any,
                              max_landing_cells: int = DEFAULT_LANDING_CELLS) -> Any:
    """Resolve a preview endpoint given as a settlement role, [lon, lat], or {lon, lat, role}."""
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, Mapping):
        if raw.get("role"):
            return str(raw["role"]).strip()
        if "row" in raw and "col" in raw:
            return (int(raw["row"]), int(raw["col"]))
        if "lon" in raw and "lat" in raw:
            lon, lat = float(raw["lon"]), float(raw["lat"])
        else:
            return None
    elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
        lon, lat = float(raw[0]), float(raw[1])
    else:
        return None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    h, w = network.h, network.w
    row = int(min(max((90.0 - lat) / 180.0 * h, 0), h - 1))
    col = int(((lon + 180.0) / 360.0 * w) % w)
    # Snap to nearest settlement landing within reach if one exists.
    best_role = None
    best_dist = max_landing_cells + 1
    for role, pcell in sorted(network.places.items()):
        dist = _chebyshev_distance((row, col), (int(pcell[0]), int(pcell[1])),
                                   h, w, network.wraps_x, network.wraps_y)
        if dist < best_dist:
            best_dist = dist
            best_role = role
    if best_role is not None:
        return best_role
    return (row, col)


def preview_river_service(
    world_dir: str,
    origin: Any,
    destination: Any,
    *,
    direction: str = "both",
    max_landing_cells: int = DEFAULT_LANDING_CELLS,
) -> dict[str, Any]:
    """Preview a river service between two landings (roles or [lon, lat]) for the Route tool."""
    from .line_geometry import cell_centres

    network = load_river_network(world_dir)
    root = Path(world_dir)
    summary = read_shared_json(str(root / "world_summary.json"), {}) or {}
    city_names = (summary.get("names") or {}).get("cities") or {}

    orig = _resolve_preview_endpoint(network, origin, max_landing_cells=max_landing_cells)
    dest = _resolve_preview_endpoint(network, destination, max_landing_cells=max_landing_cells)
    if orig is None or dest is None:
        return {
            "ok": False,
            "reason": "unknown_landing",
            "detail": "Choose two landings on a navigable river.",
            "reaches": [],
            "reach_directions": [],
            "direction": str(direction or "both"),
            "landings": [None, None],
            "landing_names": ["", ""],
            "coordinates": [],
            "length_km": 0.0,
            "forward_days": 0.0,
            "reverse_days": 0.0,
        }
    res = find_river_service_path(network, orig, dest,
                                  max_landing_cells=max_landing_cells,
                                  direction=str(direction or "both"))
    coords: list[list[float]] = []
    if res.ok and res.cells:
        pts = cell_centres(network.grid, np.asarray(res.cells, dtype=float))
        coords = [[round(float(p[0]), 5), round(float(p[1]), 5)] for p in pts]
    landings = [res.landings[0], res.landings[1]]
    landing_names = [city_names.get(r) or r or "" for r in landings]
    return {
        "ok": res.ok,
        "reason": res.reason,
        "detail": res.detail,
        "reaches": list(res.reaches),
        "reach_directions": list(res.reach_directions),
        "direction": res.direction,
        "landings": landings,
        "landing_names": landing_names,
        "coordinates": coords,
        "length_km": round(float(res.length_km), 1),
        "forward_days": round(float(res.forward_days), 1),
        "reverse_days": round(float(res.reverse_days), 1),
        "downstream_days": round(float(res.downstream_days), 1),
        "upstream_days": round(float(res.upstream_days), 1),
        "min_width_m": round(float(res.min_width_m), 1),
        "max_gradient": round(float(res.max_gradient), 6),
        "min_discharge_m3s": round(float(res.min_discharge_m3s), 1),
    }
