"""Sparse road candidates for major settlements and ordinary towns.

Major places retain their three-neighbour backbone. Towns first join their
nearest reachable neighbour; shortest inter-group links then complete the
forest permitted by the distance bound and hard ground components. This is an
access heuristic, not observed traffic or a measured economic optimum.
"""
from __future__ import annotations

import math
import numpy as np
from .progress import checkpoint

MODEL_VERSION = 1


def candidate_pairs(xyz, labels, *, major_count, radius_km, max_link_km, removed=()):
    """Deterministic endpoint pairs; native routing still supplies every path.

    Boruvka group joining scans one distance row at a time. Memory is linear
    in the settlement count instead of storing every eligible pair. Longitude
    and high-latitude distances follow the supplied spherical unit vectors.
    Labels zero denote cells unavailable to roads; removed pairs are forbidden.
    """
    xyz = np.asarray(xyz, dtype=float).reshape(-1, 3)
    labels = np.asarray(labels)
    count = len(xyz)
    if labels.shape != (count,) or not 0 <= major_count <= count:
        raise ValueError('Road nodes and ground components must align')
    if not np.isfinite(xyz).all() or not math.isfinite(radius_km) or radius_km <= 0:
        raise ValueError('Road coordinates and planet radius must be finite')
    if not math.isfinite(max_link_km) or max_link_km < 0:
        raise ValueError('Road link limit must be finite and nonnegative')
    bound = 4 * math.sin(min(math.pi, max_link_km / radius_km) / 2) ** 2
    denied = [set() for _ in range(count)]
    for a, b in removed:
        denied[a].add(b); denied[b].add(a)
    parent = list(range(count))
    pairs = set()

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def join(a, b):
        left, right = root(a), root(b)
        if left == right:
            return False
        parent[max(left, right)] = min(left, right)
        pairs.add((min(a, b), max(a, b)))
        return True

    def distances(a):
        delta = xyz - xyz[a]
        squared = np.einsum('ij,ij->i', delta, delta)
        legal = ((labels > 0) & (labels == labels[a]) & (squared <= bound)
                 & np.any(delta != 0, axis=1))
        if denied[a]:
            legal[list(denied[a])] = False
        return np.where(legal, squared, np.inf)

    for a in range(count):
        if not a % 64:
            checkpoint()
        distance = distances(a)
        if a < major_count:
            distance[major_count:] = np.inf
        nearest = np.argsort(distance, kind='stable')[:3 if a < major_count else 1]
        for b in nearest:
            if np.isfinite(distance[b]):
                pairs.add((min(a, int(b)), max(a, int(b))))
                join(a, int(b))

    while True:
        groups = np.array([root(a) for a in range(count)])
        best = {}
        for a in range(count):
            if not a % 64:
                checkpoint()
            distance = distances(a)
            distance[groups == groups[a]] = np.inf
            if not count:
                continue
            b = int(np.argmin(distance))
            if np.isfinite(distance[b]):
                edge = (float(distance[b]), min(a, b), max(a, b))
                group = int(groups[a])
                if group not in best or edge < best[group]:
                    best[group] = edge
        changed = False
        for _distance, a, b in sorted(set(best.values())):
            changed = join(a, b) or changed
        if not changed:
            break
    return sorted(pairs)
