"""Shared shortest-path search; callers own geometry and movement costs."""
from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from typing import Callable, Iterable

import numpy as np

Weight = float | Callable[[], float]

@dataclass(frozen=True)
class Routes:
    distance: np.ndarray
    previous: np.ndarray


def shortest_paths(size: int, sources: Iterable[int],
                   neighbors: Callable[[int], Iterable[tuple[int, Weight]]], *,
                   goal: int | None = None,
                   heuristic: Callable[[int], float] | None = None,
                   missing_parent: int = -1) -> Routes:
    """Dijkstra for a frontier, or settled A* for one destination.

    Ties use score then node identity, and only a strictly cheaper route
    replaces a parent. No geometry, corner policy or friction is invented
    here. An A* caller supplies its admissible heuristic; without one, all
    reachable distances are settled by cost alone.
    """
    distance = np.full(size, np.inf, dtype=float)
    previous = np.full(size, missing_parent, dtype=np.int32)
    estimate = heuristic or (lambda _node: 0.0)
    queue = []
    for node in dict.fromkeys(sources):
        if not 0 <= node < size:
            raise ValueError('Route origin lies outside the graph')
        distance[node] = 0.0
        queue.append((estimate(node), 0.0, node))
    heapq.heapify(queue)
    settled = np.zeros(size, dtype=bool) if heuristic else None
    while queue:
        _priority, score, node = heapq.heappop(queue)
        if settled is not None:
            if settled[node]:
                continue
            settled[node] = True
        elif score != distance[node]:
            continue
        if node == goal:
            break
        for target, weight in neighbors(node):
            if not 0 <= target < size:
                raise ValueError('Route edge lies outside the graph')
            if settled is not None and settled[target]:
                continue
            weight = weight() if callable(weight) else weight
            if weight < 0:
                raise ValueError('Route movement costs cannot be negative')
            if not math.isfinite(weight):
                continue
            candidate = score + weight
            if candidate < distance[target]:
                distance[target] = candidate
                previous[target] = node
                heapq.heappush(queue, (candidate + estimate(target), candidate, target))
    return Routes(distance, previous)
