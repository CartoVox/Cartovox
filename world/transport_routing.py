"""Native-cell generated routes, with hard ground/water barriers.

Friction is dimensionless. Edge weight is spherical kilometres times the
mean friction of its cells. These are placement costs, not journey times.
Longitude wraps; latitude ends do not join. Diagonals require both adjacent
edge cells, so a road or ship cannot squeeze through a zero-width corner.
"""
from __future__ import annotations

import copy
import heapq
import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .progress import checkpoint

MODEL_VERSION = 1
STEPS = ((-1, 0), (1, 0), (0, -1), (0, 1),
         (-1, -1), (-1, 1), (1, -1), (1, 1))


def components(mask, diagonal_links=None, *, wrap_rows=False):
    """Four-edge components, including the longitude seam, zero outside."""
    count, labels = cv2.connectedComponents(np.asarray(mask, dtype=np.uint8), connectivity=4)
    parent = np.arange(count, dtype=np.int32)

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for a, b in zip(labels[:, 0], labels[:, -1]):
        if a and b:
            parent[find(b)] = find(a)
    if wrap_rows:
        for a, b in zip(labels[0], labels[-1]):
            if a and b:
                parent[find(b)] = find(a)
    if diagonal_links is not None:
        links = np.asarray(diagonal_links, dtype=bool) & mask
        for step in (-1, 1):
            joined = links & np.roll(links, (-1, -step), axis=(0, 1))
            if not wrap_rows:
                joined[-1] = False
            for row, col in zip(*np.nonzero(joined)):
                a, b = labels[row, col], labels[(row + 1) % labels.shape[0], (col + step) % labels.shape[1]]
                parent[find(b)] = find(a)
    for n in range(1, count):
        parent[n] = find(n)
    return parent[labels]


class NativeRouter:
    """Sparse A*: no coarse water/land averaging or silent search cutoff."""

    wrap_rows = False

    def __init__(self, mask, radius_km, *, diagonal_links=None):
        self.mask = np.asarray(mask, dtype=bool)
        self.h, self.w = self.mask.shape
        self.radius = float(radius_km)
        self.diagonal_links = diagonal_links
        self.labels = components(self.mask, diagonal_links, wrap_rows=self.wrap_rows)
        self._prepared_cost = None
        self.lat = np.pi / 2 - (np.arange(self.h) + .5) * np.pi / self.h
        self.cos_lat = np.cos(self.lat)
        self.sin_lon = np.sin(np.arange(self.w) * np.pi / self.w) ** 2
        self.vertical = self.radius * np.pi / self.h
        self.horizontal = 2 * self.radius * np.arcsin(np.clip(
            self.cos_lat * np.sin(np.pi / self.w), 0, 1))
        self.diagonal = 2 * self.radius * np.arcsin(np.sqrt(np.clip(
            np.sin(np.pi / (2 * self.h)) ** 2
            + self.cos_lat[:-1] * self.cos_lat[1:] * np.sin(np.pi / self.w) ** 2, 0, 1)))

    def prepare(self, cost):
        """Check a cost field once for the solves that follow, and keep it.

        A router :meth:`without` some cells shares the check: the cheapest
        open cell can only be dearer once cells are closed, so the search's
        estimate stays a lower bound.
        """
        cost = np.asarray(cost, dtype=float)
        if cost.shape != self.mask.shape:
            raise ValueError("Route costs and passable ground have different grids")
        if cost is not self._prepared_cost:
            values = cost[self.mask]
            if not np.isfinite(values).all() or (values <= 0).any():
                raise ValueError("Passable route costs must be finite and positive")
            self._minimum_cost = float(values.min())
            # Generation treats each base/edited field as immutable during its
            # batch of solves. Do not scan a full world again for every pair.
            self._prepared_cost = cost
        return cost

    def without(self, closed):
        """This router with the ``closed`` cells impassable, sharing its setup.

        The ground's component labels are the open grid's, so they still rule
        out a route between ground that was never joined, but not one the
        closure cuts: search this router with a ``max_cost``, which finds that
        cut by itself, rather than letting it search the whole component.
        """
        router = copy.copy(self)
        router.mask = self.mask & ~np.asarray(closed, dtype=bool)
        return router

    def neighbours(self, row, col):
        for dr, dc in STEPS:
            rr, cc = row + dr, (col + dc) % self.w
            if self.wrap_rows:
                rr %= self.h
                if (dr and rr == row) or (dc and cc == col):
                    continue
            if not 0 <= rr < self.h or not self.mask[rr, cc]:
                continue
            if dr and dc:
                explicit = (self.diagonal_links is not None
                            and self.diagonal_links[row, col] and self.diagonal_links[rr, cc])
                if not explicit and (not self.mask[row, cc] or not self.mask[rr, col]):
                    continue
                distance = self.diagonal[min(row, rr)]
            else:
                distance = self.vertical if dr else self.horizontal[row]
            yield rr, cc, float(distance)

    def lower(self, cost, cells, factor):
        """Make ``cells`` of the prepared ``cost`` cheaper by ``factor``, in
        place, keeping the search's lower bound true: a road already built
        is cheaper to travel than the ground it crosses."""
        cost = self.prepare(cost)
        cells = np.asarray(cells, dtype=int).reshape(-1, 2)
        if not len(cells):
            return cost
        rows, cols = cells[:, 0], cells[:, 1]
        cost[rows, cols] *= factor
        open_cells = self.mask[rows, cols]
        if open_cells.any():
            self._minimum_cost = min(self._minimum_cost, float(cost[rows, cols][open_cells].min()))
        return cost

    #: Paths an earlier build found on its own field (:class:`SolveMemo`).
    memo = None

    def solve(self, cost, start, goal, *, edge_multiplier=None, min_multiplier=1.,
              max_cost=None):
        """The least-cost path from ``start`` to ``goal``, or None.

        ``max_cost`` bounds the search: a route that would cost more is not
        looked for, and None then means none exists within that cost. The
        heuristic never overestimates, so once the cheapest open estimate
        passes the bound no cheaper route remains to be found.
        """
        start, goal = tuple(start), tuple(goal)
        if not self.mask[start] or not self.mask[goal] or self.labels[start] != self.labels[goal]:
            return None
        field = cost
        cost = self.prepare(cost)
        minimum = self._minimum_cost * min_multiplier
        if not math.isfinite(min_multiplier) or min_multiplier <= 0:
            raise ValueError("Route edge multiplier bound must be positive and finite")
        memo = self.memo
        if (memo is None or edge_multiplier is not None or min_multiplier != 1.
                or max_cost is None or field is not memo.field
                or self.diagonal_links is not None):
            return self._search(cost, start, goal, edge_multiplier, min_multiplier,
                                minimum, max_cost)
        found, path = memo.recall(start, goal, max_cost)
        if not found:
            path = self._search(cost, start, goal, None, 1., minimum, max_cost)
        memo.remember(start, goal, max_cost, path)
        return path

    def _search(self, cost, start, goal, edge_multiplier, min_multiplier, minimum, max_cost):
        gy, gx = goal
        if self.wrap_rows:
            dr = np.abs(np.arange(self.h) - gy)
            dy = np.minimum(dr, self.h - dr) * self.vertical
            dc = np.abs(np.arange(self.w) - gx)
            dx = np.minimum(dc, self.w - dc) * self.vertical

            def heuristic(row, col):
                return minimum * math.hypot(dy[row], dx[col])
        else:
            lat_term = np.sin((self.lat - self.lat[gy]) / 2) ** 2
            cos_term = self.cos_lat * self.cos_lat[gy]

            def heuristic(row, col):
                a = lat_term[row] + cos_term[row] * self.sin_lon[(col - gx) % self.w]
                return minimum * 2 * self.radius * math.asin(math.sqrt(min(1., max(0., a))))

        source, target = start[0] * self.w + start[1], gy * self.w + gx
        if not self.wrap_rows and edge_multiplier is None and min_multiplier <= 1.:
            # The same search compiled (world/route_kernel.py), which a
            # cancellation cannot stop part-way: it takes milliseconds.
            from . import route_kernel
            checkpoint()
            cells = route_kernel.astar(self, cost, source, target, minimum,
                                       lat_term, cos_term, max_cost)
            if cells is None:
                return None
            if cells is not False:
                return self._cells_path(cells[::-1], source, goal)
        distance, previous = {source: 0.}, {}
        queue = [(heuristic(*start), 0., source)]
        expanded = 0
        while queue:
            _bound, current, cell = heapq.heappop(queue)
            if max_cost is not None and _bound > max_cost:
                return None
            if current != distance[cell]:
                continue
            if cell == target:
                path = [goal]
                while cell != source:
                    cell = previous[cell]
                    path.append(divmod(cell, self.w))
                return path[::-1]
            expanded += 1
            if not expanded & 2047:
                checkpoint()
            row, col = divmod(cell, self.w)
            for rr, cc, km in self.neighbours(row, col):
                other = rr * self.w + cc
                factor = 1. if edge_multiplier is None else float(edge_multiplier((row, col), (rr, cc)))
                if not math.isfinite(factor) or factor < min_multiplier - 1e-12:
                    raise ValueError("Route edge multiplier violates its lower bound")
                proposed = current + km * .5 * (cost[row, col] + cost[rr, cc]) * factor
                if proposed < distance.get(other, math.inf):
                    distance[other], previous[other] = proposed, cell
                    heapq.heappush(queue, (proposed + heuristic(rr, cc), proposed, other))
        return None

    def _cells_path(self, cells, source, goal):
        """Flat cells, start first, as ``_search`` lists them: (row, col)
        pairs of the start's number type, ending with ``goal`` itself."""
        rows, cols = np.divmod(cells, self.w)
        kind = type(source)
        if kind is int:
            path = list(zip(rows.tolist(), cols.tolist()))
        else:
            path = [(kind(row), kind(col)) for row, col in zip(rows.tolist(), cols.tolist())]
        path[-1] = goal
        return path

    def shore_access(self, start, water_labels, reach_km):
        """Nearest reachable quay in each marine basin, with its land approach.

        Access is limited by travelled ground distance, allowing one raster
        cell's quay step at coarse resolution. Lakes are never a sea basin.
        """
        start = tuple(start)
        if not self.mask[start]:
            return {}
        source = start[0] * self.w + start[1]
        distance, previous, quays = {source: 0.}, {}, {}
        queue = [(0., source)]
        while queue:
            current, cell = heapq.heappop(queue)
            if current != distance[cell]:
                continue
            row, col = divmod(cell, self.w)
            for dr, dc in STEPS[:4]:
                rr, cc = row + dr, (col + dc) % self.w
                if self.wrap_rows:
                    rr %= self.h
                if not 0 <= rr < self.h:
                    continue
                basin = int(water_labels[rr, cc])
                if not basin:
                    continue
                total = current + (self.vertical if dr else float(self.horizontal[row]))
                if total > reach_km + 1e-8 or (basin in quays and total >= quays[basin][0]):
                    continue
                path, node = [(rr, cc), (row, col)], cell
                while node != source:
                    node = previous[node]
                    path.append(divmod(node, self.w))
                quays[basin] = (total, path[::-1])
            for rr, cc, km in self.neighbours(row, col):
                other, proposed = rr * self.w + cc, current + km
                if proposed <= reach_km and proposed < distance.get(other, math.inf):
                    distance[other], previous[other] = proposed, cell
                    heapq.heappush(queue, (proposed, other))
            if not len(previous) & 2047:
                checkpoint()
        return quays


class PlanarRouter(NativeRouter):
    """:class:`NativeRouter` on a flat world's plane (world/planar_grid.py).

    Every step is the plane's: a side ``cell_km``, a diagonal ``cell_km *
    sqrt(2)``, the same at every row, and the search's estimate is the
    straight distance to the goal. The east and west edges meet only on a
    torus (``wrap``); on any other sheet the router searches a twin of its
    ground one closed column wider, so neither the search nor the compiled
    kernel it shares with the globe's router (world/route_kernel.py) can
    step across the seam. A torus joins both axes, including diagonal steps
    at the four corners. Its components and cost bounds use the same joins.

    The estimate is written in the globe router's own terms so the same
    search and kernel read it: rows at "latitudes" ``-row * cell_km / R``
    with ``R`` (``radius``) a million sheets across, every row's weight 1
    (``cos_lat``, which also weighs a sea's area equally) and each column
    gap's ``sin_lon`` the squared half-angle of its east-west km, so that
    ``2 R asin(sqrt(a))`` is the straight distance to within a part in
    10^12 -- a lower bound on every path of side and diagonal steps.
    """

    def __init__(self, mask, grid, *, diagonal_links=None, wraps=None, wrap_rows=None):
        mask = np.asarray(mask, dtype=bool)
        self.wraps = bool(grid.wraps if wraps is None else wraps)
        self.wrap_rows = getattr(grid, "wraps_y", self.wraps) if wrap_rows is None else bool(wrap_rows)
        self.cell_km = float(grid.cell_km)
        super().__init__(mask, max(grid.width_km, grid.height_km) * 1.0e6,
                         diagonal_links=diagonal_links)
        if not self.wraps:
            self.labels = self._twin().labels[:, :self.w]
        self._plane_steps(self.h, self.w)

    def _plane_steps(self, h, w):
        cell, radius = self.cell_km, self.radius
        self.lat = -np.arange(h) * cell / radius
        self.cos_lat = np.ones(h)
        # A column gap read either way round: on a torus the nearer is the
        # real one; on a twin one of the two runs through the closed column,
        # so the smaller is still a lower bound.
        gap = np.arange(w)
        gap = np.minimum(gap, w - gap)
        self.sin_lon = np.sin(gap * cell / (2.0 * radius)) ** 2
        self.vertical = cell
        self.horizontal = np.full(h, cell)
        self.diagonal = np.full(max(h - 1, 0), cell * math.sqrt(2.0))

    def _twin(self):
        """A torus router on this ground with one closed column east of it:
        the same search, with no way across the seam. Kept per mask."""
        kept = getattr(self, "_twin_kept", None)
        if kept is not None and kept[0] is self.mask:
            return kept[1]
        h, w = self.mask.shape
        padded = np.zeros((h, w + 1), dtype=bool)
        padded[:, :w] = self.mask
        links = None
        if self.diagonal_links is not None:
            links = np.zeros((h, w + 1), dtype=bool)
            links[:, :w] = np.asarray(self.diagonal_links, dtype=bool)
        twin = NativeRouter.__new__(PlanarRouter)
        twin.mask = padded
        twin.h, twin.w = h, w + 1
        twin.radius = self.radius
        twin.cell_km = self.cell_km
        twin.wraps = True
        twin.wrap_rows = False
        twin.diagonal_links = links
        twin.labels = components(padded, links)
        twin._prepared_cost = None
        twin._plane_steps(h, w + 1)
        self._twin_kept = (self.mask, twin)
        return twin

    def neighbours(self, row, col):
        for rr, cc, km in super().neighbours(row, col):
            if self.wraps or abs(cc - col) <= 1:
                yield rr, cc, km

    def _search(self, cost, start, goal, edge_multiplier, min_multiplier, minimum, max_cost):
        if self.wraps:
            return super()._search(cost, start, goal, edge_multiplier, min_multiplier,
                                   minimum, max_cost)
        h, w = self.mask.shape
        padded = np.ones((h, w + 1), dtype=np.float64)
        padded[:, :w] = cost
        return self._twin()._search(padded, start, goal, edge_multiplier, min_multiplier,
                                    minimum, max_cost)

    def shore_access(self, start, water_labels, reach_km):
        if self.wraps:
            return super().shore_access(start, water_labels, reach_km)
        labels = np.asarray(water_labels)
        h, w = labels.shape
        padded = np.zeros((h, w + 1), dtype=labels.dtype)
        padded[:, :w] = labels
        return self._twin().shore_access(start, padded, reach_km)


def router_for(grid, mask, **kwargs):
    """The router of the world ``grid`` is: ``NativeRouter(mask,
    grid.radius_km)`` on a globe or a disc, exactly as before, and a
    :class:`PlanarRouter` on a flat world's plane."""
    if getattr(grid, "plane", False):
        return PlanarRouter(mask, grid, **kwargs)
    return NativeRouter(mask, grid.radius_km, **kwargs)


def path_cost(path, cost, router):
    """Spherical edge cost, also used to compare alternative harbour basins."""
    total = 0.
    for (r, c), (rr, cc) in zip(path, path[1:]):
        km = (router.diagonal[min(r, rr)] if r != rr and c != cc else
              router.vertical if r != rr else router.horizontal[r])
        total += float(km * .5 * (cost[r, c] + cost[rr, cc]))
    return total


def path_km(path, router):
    """Ground length of a path along its cell steps, in km."""
    total = 0.
    for (r, c), (rr, cc) in zip(path, path[1:]):
        total += float(router.diagonal[min(r, rr)] if r != rr and c != cc else
                       router.vertical if r != rr else router.horizontal[r])
    return total


#: The marine lanes' memo, beside the world's checkpoints (world/stage_checkpoint.py).
SEA_LANE_MEMO = "sea-lanes.npz"
MEMO_SCHEMA = 1


def _memo_identity(router) -> str:
    """The code and grid a memo's paths were found with: after any world-code
    change (world/stage_checkpoint._code_fingerprint), a new routing model,
    another grid or planet radius, it is not read."""
    from .stage_checkpoint import _code_fingerprint
    identity = [MEMO_SCHEMA, MODEL_VERSION, _code_fingerprint(), router.h, router.w, router.radius]
    if isinstance(router, PlanarRouter):
        identity.extend(("plane", router.cell_km, router.wraps, router.wrap_rows))
    return json.dumps(identity)


class SolveMemo:
    """Bounded searches an earlier build ran, answered again without searching.

    A search bounded by ``max_cost`` (:meth:`NativeRouter.solve`) expands only
    cells whose estimate ``g + h`` is within the bound. ``g`` is at least the
    cheapest open cell's cost times the great-circle distance from the start
    (every step is a great-circle step and costs at least that much a
    kilometre) and ``h`` is exactly that cost times the distance to the goal,
    so every expanded cell lies inside the ellipse ``d(start, c) + d(c, goal)
    <= max_cost / cheapest``, and every cell the search reads, cost or
    passable ground, within one step of one. When no cell inside that
    ellipse widened by three steps (two for the neighbours read, one for
    rounding) changed since the earlier build, and the cheapest open cell
    costs what it did, the search reads the same numbers in the same order
    and finds the same path, or none: the saved answer is the answer.

    A local rebuild (world/local_rebuild.py) changes the ground near the
    edit only, so every lane laid away from it is the saved world's.
    ``saved`` is what :meth:`read` found; ``cost`` the field the searches it
    answers run on (a search on any other field, an edited one, searches).
    """

    def __init__(self, router: "NativeRouter", cost, saved: Optional[dict] = None):
        self.router = router
        self.field = cost
        self.cost = router.prepare(cost)
        self.minimum = router._minimum_cost
        self.identity = _memo_identity(router)
        self.found: Dict[str, Any] = {}
        self.paths: Dict[str, Any] = {}
        self.changed = np.zeros((0, 3))
        if (saved is not None and saved.get("identity") == self.identity
                and saved.get("minimum") == self.minimum
                and np.shape(saved.get("mask")) == router.mask.shape):
            self.paths = saved["paths"]
            mask = router.mask
            moved = (mask != saved["mask"]) | (mask & (self.cost != saved["cost"]))
            rows, cols = np.nonzero(moved)
            if isinstance(router, PlanarRouter):
                self.changed = np.column_stack((rows, cols))
            else:
                lat = router.lat[rows]
                lon = cols * (2 * np.pi / router.w)
                self.changed = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                                         np.sin(lat)], axis=1)
        self.step_km = max(float(router.vertical), float(np.max(router.horizontal)),
                           float(np.max(router.diagonal)) if router.diagonal.size else 0.0)
        self.recalled = 0

    @staticmethod
    def _key(start, goal, max_cost) -> str:
        return f"{start[0]},{start[1]},{goal[0]},{goal[1]},{float(max_cost)!r}"

    def _unit(self, cell):
        lat = float(self.router.lat[cell[0]])
        lon = cell[1] * (2 * np.pi / self.router.w)
        return np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon),
                         math.sin(lat)])

    def recall(self, start, goal, max_cost) -> Tuple[bool, Optional[List[Tuple[int, int]]]]:
        """(True, the saved answer) when the search would find it again."""
        key = self._key(start, goal, max_cost)
        if key not in self.paths:
            return False, None
        if len(self.changed):
            reach_km = float(max_cost) / self.minimum + 3 * self.step_km
            if isinstance(self.router, PlanarRouter):
                def distance(cell):
                    dr, dc = np.abs(self.changed - cell).T
                    if self.router.wrap_rows:
                        dr = np.minimum(dr, self.router.h - dr)
                    if self.router.wraps:
                        dc = np.minimum(dc, self.router.w - dc)
                    return np.hypot(dr, dc) * self.router.cell_km
                intersects = np.any(distance(start) + distance(goal) <= reach_km)
            else:
                a, b = self._unit(start), self._unit(goal)
                angle = (np.arccos(np.clip(self.changed @ a, -1.0, 1.0))
                         + np.arccos(np.clip(self.changed @ b, -1.0, 1.0)))
                intersects = np.any(angle <= reach_km / self.router.radius)
            if intersects:
                return False, None
        self.recalled += 1
        path = self.paths[key]
        return True, None if path is None else [(int(r), int(c)) for r, c in path]

    def remember(self, start, goal, max_cost, path) -> None:
        self.found[self._key(start, goal, max_cost)] = (
            None if path is None else [[int(r), int(c)] for r, c in path])

    def save(self, path: str) -> None:
        """This build's searches on its field, for the next build to answer from."""
        from .windows_safe import replacing
        os.makedirs(os.path.dirname(path), exist_ok=True)
        meta = {"identity": self.identity, "minimum": self.minimum, "paths": self.found}
        if isinstance(self.router, PlanarRouter):
            meta["wrap_rows"] = self.router.wrap_rows
            meta["wrap_columns"] = self.router.wraps
        record = json.dumps(meta).encode("utf-8")
        with replacing(path, if_changed=True) as temporary:
            with open(temporary, "wb") as handle:
                np.savez_compressed(handle, mask=self.router.mask,
                                    cost=np.asarray(self.cost, dtype=np.float64),
                                    record=np.frombuffer(record, dtype=np.uint8))

    @staticmethod
    def read(path: str) -> Optional[dict]:
        """A saved memo, or None. A memo is a derived cache: one that cannot be
        read is no memo, and a path in it that does not run step by step from
        its start to its goal over the ground it was saved with is left out."""
        try:
            with np.load(path, allow_pickle=False) as data:
                mask = np.asarray(data["mask"], dtype=bool)
                cost = np.asarray(data["cost"], dtype=np.float64)
                record = json.loads(bytes(data["record"]).decode("utf-8"))
        except (OSError, KeyError, ValueError, TypeError):
            return None
        if (not isinstance(record, dict) or not isinstance(record.get("paths"), dict)
                or mask.ndim != 2 or cost.shape != mask.shape):
            return None
        h, w = mask.shape
        def adjacent(first, second):
            r, c = first
            rr, cc = second
            dr, dc = abs(r - rr), abs(c - cc)
            if record.get("wrap_rows") is True:
                dr = min(dr, h - dr)
            if record.get("wrap_columns", True) is True:
                dc = min(dc, w - dc)
            return max(dr, dc) == 1 and (dr == 0 or dc == 0 or (mask[r, cc] and mask[rr, c]))
        paths = {}
        for key, cells in record["paths"].items():
            try:
                parts = str(key).split(",")
                start, goal = (int(parts[0]), int(parts[1])), (int(parts[2]), int(parts[3]))
                float(parts[4])
                if cells is not None:
                    cells = [(int(r), int(c)) for r, c in cells]
                    if (not cells or cells[0] != start or cells[-1] != goal
                            or not all(0 <= r < h and 0 <= c < w and mask[r, c]
                                       for r, c in cells)
                            or not all(adjacent(a, b) for a, b in zip(cells, cells[1:]))):
                        continue
            except (TypeError, ValueError, IndexError):
                continue
            paths[key] = cells
        return {"identity": record.get("identity"), "minimum": record.get("minimum"),
                "mask": mask, "cost": cost, "paths": paths}
