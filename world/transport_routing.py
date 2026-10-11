"""Native-cell generated routes, with hard ground/water barriers.

Friction is dimensionless. Edge weight is spherical kilometres times the
mean friction of its cells. These are placement costs, not journey times.
Longitude wraps; latitude ends do not join. Diagonals require both adjacent
edge cells, so a road or ship cannot squeeze through a zero-width corner.
"""
from __future__ import annotations

import copy
import heapq
import math

import cv2
import numpy as np

from .progress import checkpoint

MODEL_VERSION = 1
STEPS = ((-1, 0), (1, 0), (0, -1), (0, 1),
         (-1, -1), (-1, 1), (1, -1), (1, 1))


def components(mask, diagonal_links=None):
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
    if diagonal_links is not None:
        links = np.asarray(diagonal_links, dtype=bool) & mask
        for step in (-1, 1):
            joined = links[:-1] & np.roll(links[1:], -step, axis=1)
            for row, col in zip(*np.nonzero(joined)):
                a, b = labels[row, col], labels[row + 1, (col + step) % labels.shape[1]]
                parent[find(b)] = find(a)
    for n in range(1, count):
        parent[n] = find(n)
    return parent[labels]


class NativeRouter:
    """Sparse A*: no coarse water/land averaging or silent search cutoff."""

    def __init__(self, mask, radius_km, *, diagonal_links=None):
        self.mask = np.asarray(mask, dtype=bool)
        self.h, self.w = self.mask.shape
        self.radius = float(radius_km)
        self.diagonal_links = diagonal_links
        self.labels = components(self.mask, diagonal_links)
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
        cost = self.prepare(cost)
        minimum = self._minimum_cost * min_multiplier
        if not math.isfinite(min_multiplier) or min_multiplier <= 0:
            raise ValueError("Route edge multiplier bound must be positive and finite")
        gy, gx = goal
        lat_term = np.sin((self.lat - self.lat[gy]) / 2) ** 2
        cos_term = self.cos_lat * self.cos_lat[gy]

        def heuristic(row, col):
            a = lat_term[row] + cos_term[row] * self.sin_lon[(col - gx) % self.w]
            return minimum * 2 * self.radius * math.asin(math.sqrt(min(1., max(0., a))))

        source, target = start[0] * self.w + start[1], gy * self.w + gx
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
