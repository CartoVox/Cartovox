"""Sparse road candidates for major settlements and ordinary towns.

Major places retain their three-neighbour backbone. Towns first join their
nearest reachable neighbour; shortest inter-group links then complete the
forest permitted by the distance bound and hard ground components.

A forest alone is a tree of spurs: on a Quick world it held two loops among
441 places, and the road between two places 100-1,500 km apart ran a median
2.8 times the straight line, half of them more than twice. Real road
networks are meshes -- the Roman roads of Gaul, or a county's lanes, run
1.2-1.4 times the crow's flight between towns. So the forest is closed into
loops by the greedy spanner rule: each place's nearest neighbours, shortest
pair first, gain a road wherever the network so far would make the journey
more than :data:`LOOP_DETOUR` times the straight line. This is an access
heuristic, not observed traffic or a measured economic optimum.
"""
from __future__ import annotations

import math
import numpy as np
from .progress import checkpoint

MODEL_VERSION = 2

#: How many of each place's nearest neighbours may gain a loop road, and the
#: detour over the straight line past which one does.
LOOP_NEIGHBOURS = 4
LOOP_DETOUR = 1.6


def candidate_pairs(xyz, labels, *, major_count, radius_km, max_link_km, removed=(), periods=None, wrap_rows=True):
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
    if periods is not None:
        periods = np.asarray(periods, dtype=float)
        if periods.shape != (2,) or not np.isfinite(periods).all() or np.any(periods <= 0):
            raise ValueError('Road sheet periods must be two finite positive lengths')
        bound = np.nextafter((max_link_km / radius_km) ** 2, np.inf)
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
        if periods is not None:
            delta[:, 0] -= periods[0] * np.rint(delta[:, 0] / periods[0])
            if wrap_rows:
                delta[:, 1] -= periods[1] * np.rint(delta[:, 1] / periods[1])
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
    close_loops(pairs, distances, count, radius_km)
    return sorted(pairs)


def _km(squared, radius_km):
    """Great-circle km from a squared chord between unit vectors."""
    return 2.0 * radius_km * np.arcsin(np.minimum(1.0, np.sqrt(squared) / 2.0))


def close_loops(pairs, distances, count, radius_km):
    """Add to ``pairs`` (in place) the loop roads the spanner rule asks for.

    ``distances(a)`` is each place's squared chord to ``a`` (inf where no
    road may join them). Candidates are each place's
    :data:`LOOP_NEIGHBOURS` nearest, shortest first; one is taken when the
    network's shortest straight-line journey between its ends is more than
    :data:`LOOP_DETOUR` times their distance.
    """
    import heapq
    adjacency = [dict() for _ in range(count)]

    def link(a, b, km):
        adjacency[a][b] = km
        adjacency[b][a] = km

    candidates = {}
    for a in range(count):
        if not a % 64:
            checkpoint()
        distance = distances(a)
        nearest = np.argsort(distance, kind='stable')[:LOOP_NEIGHBOURS]
        for b in nearest:
            b = int(b)
            if np.isfinite(distance[b]):
                candidates[(min(a, b), max(a, b))] = float(_km(distance[b], radius_km))
    for a, b in pairs:
        known = candidates.get((a, b))
        link(a, b, known if known is not None else float(_km(distances(a)[b], radius_km)))

    def journey(a, b, bound):
        """Whether the network joins ``a`` to ``b`` within ``bound`` km."""
        best = {a: 0.0}
        queue = [(0.0, a)]
        while queue:
            km, node = heapq.heappop(queue)
            if node == b:
                return True
            if km > best[node]:
                continue
            for other, step in adjacency[node].items():
                total = km + step
                if total <= bound and total < best.get(other, np.inf):
                    best[other] = total
                    heapq.heappush(queue, (total, other))
        return False

    for (a, b), km in sorted(candidates.items(), key=lambda item: (item[1], item[0])):
        if (a, b) in pairs:
            continue
        if not journey(a, b, LOOP_DETOUR * km):
            pairs.add((a, b))
            link(a, b, km)


#: Roads by the traffic the places at their ends send along them: the
#: busiest :data:`TRUNK_SHARE` of the roads are trunk roads, the next
#: :data:`SPUR_SHARE` roads, the rest tracks. Traffic is the gravity model of
#: transport geography: between two places, the product of their people over
#: the square of the road distance between them, carried along the shortest
#: road between them, out to :data:`TRAFFIC_PLACES` places from each.
TRUNK_SHARE = 0.15
SPUR_SHARE = 0.35
TRAFFIC_PLACES = 80
#: The road distance below which two places count as this near, so two
#: neighbouring towns do not swamp a whole realm's traffic.
TRAFFIC_NEAR_KM = 60.0


def traffic(ends, lengths, weights):
    """Each road's traffic: ``ends`` are its two node indices, ``lengths``
    its km, ``weights`` each node's people."""
    import heapq
    count = len(weights)
    adjacency = [[] for _ in range(count)]
    for road, ((a, b), km) in enumerate(zip(ends, lengths)):
        if a == b:
            continue
        adjacency[a].append((b, float(km), road))
        adjacency[b].append((a, float(km), road))
    flow = np.zeros(len(ends))
    weights = np.asarray(weights, dtype=float)
    for source in range(count):
        if not source % 64:
            checkpoint()
        if not adjacency[source]:
            continue
        best = {source: 0.0}
        via = {}
        order = []
        done = set()
        queue = [(0.0, source)]
        while queue and len(order) < TRAFFIC_PLACES:
            km, node = heapq.heappop(queue)
            if node in done:
                continue
            done.add(node)
            order.append(node)
            for other, step, road in adjacency[node]:
                total = km + step
                if total < best.get(other, np.inf):
                    best[other] = total
                    via[other] = (node, road)
                    heapq.heappush(queue, (total, other))
        carried = {node: 0.0 for node in order}
        for node in order[1:]:
            carried[node] = (weights[source] * weights[node]
                             / max(best[node], TRAFFIC_NEAR_KM) ** 2)
        for node in reversed(order[1:]):
            parent, road = via[node]
            flow[road] += carried[node]
            if parent in carried:
                carried[parent] += carried[node]
    return flow / 2.0


def ranks_by_traffic(flow):
    """``trunk``, ``spur`` or ``track`` for each road, by its traffic."""
    flow = np.asarray(flow, dtype=float)
    out = ["track"] * len(flow)
    if not len(flow):
        return out
    order = np.argsort(-flow, kind="stable")
    trunks = int(round(TRUNK_SHARE * len(flow)))
    spurs = int(round((TRUNK_SHARE + SPUR_SHARE) * len(flow)))
    for position, road in enumerate(order):
        if flow[road] <= 0:
            break
        out[int(road)] = "trunk" if position < trunks else "spur" if position < spurs else "track"
    return out
