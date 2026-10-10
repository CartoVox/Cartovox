"""Bounded monotone escape search without changing any terrain.

The flood-parent proposal stays first. This fallback finds the shortest
admissible nearby escape, preserving protected ground and established cuts.
Higher retained head dominates a lower head at the same cell and no greater
step count: it needs no deeper future cuts and reaches at least the same exits.
"""
from __future__ import annotations

import numpy as np
from .progress import checkpoint


def alternate_escape(pit, ground, original, potential, forbidden, adjacent,
                     *, max_steps, max_cut, land, sea_level):
    """Return (native path, target heights) or None, with no mutations.

    forbidden prevents lowering, rather than traversal of unchanged ground.
    It includes existing accepted escapes so this fallback cannot strand one.
    The limit counts receiver steps after the pit, as in the parent algorithm.
    Ocean termination uses its surface head, never its bathymetry.
    """
    if max_steps <= 0:
        return None
    start = int(pit)
    # Records are persistent parent links; a later layer may improve a head
    # without altering the prefix of another live proposal.
    records = [(start, float(ground[start]), -1)]
    frontier = [0]
    best_head = {start: float(ground[start])}
    for step in range(1, max_steps + 1):
        checkpoint()
        next_layer = {}
        for state in frontier:
            checkpoint()
            cell, head, _ = records[state]
            for target in np.unique(adjacent[:, cell]):
                target = int(target)
                if not land[target]:
                    if head < sea_level:
                        continue
                    finish = (target, float(ground[target]), state)
                else:
                    next_head = min(head, float(ground[target]))
                    if ground[target] > next_head:
                        if forbidden[target] or original[target] - next_head > max_cut + 1e-9:
                            continue
                    if best_head.get(target, -np.inf) >= next_head:
                        continue
                    if potential[target] <= next_head:
                        finish = (target, next_head, state)
                    else:
                        # Earlier layers with at least this head dominate.
                        previous = next_layer.get(target)
                        if previous is not None and records[previous][1] >= next_head:
                            continue
                        records.append((target, next_head, state))
                        next_layer[target] = len(records) - 1
                        continue
                records.append(finish)
                cursor = len(records) - 1
                path, heights = [], []
                while cursor >= 0:
                    node, height, cursor = records[cursor]
                    path.append(node)
                    heights.append(height)
                return np.asarray(path[::-1], dtype=np.int64), np.asarray(heights[::-1])
        if not next_layer:
            break
        frontier = [next_layer[cell] for cell in sorted(next_layer)]
        for state in frontier:
            cell, head, _ = records[state]
            best_head[cell] = max(best_head.get(cell, -np.inf), head)
    return None
