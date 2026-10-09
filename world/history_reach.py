"""Controlled parcel-network distances for the political scenario.

These are equivalent kilometres, not Travel itineraries. Shared land edges
join parcel centres with a symmetric relief cost; recorded routes use their
projected geometry plus parcel-centre access. Every intermediate parcel must
be controlled. Disconnected territory has no capital path, not a guessed one.
"""
from __future__ import annotations
import heapq
import math
import numpy as np
from .history_ground import gc_km

ROAD_DISCOUNT = .6
MODEL = {
    'version': 1, 'units': 'equivalent km of scenario political cost',
    'basis': 'Shortest paths through the realm\'s own parcels. Shared land edges cost centre-to-centre kilometres times (1 + the two parcels\' relief indices). Recorded roads, railways and sea lanes use projected route length plus access to parcel centres, multiplied by 0.6. Only the traversed edges receive that discount; foreign or unclaimed corridors do not.',
    'isolation': 'A disconnected province has no capital path. Its stability penalty is bounded before population weighting, and its residents can still defend locally. Secession and new seats cannot silently acquire disconnected provinces.',
    'limits': 'A coarse administrative scenario, not measured travel time or a Travel-tool itinerary. Within-parcel access is approximated. Rail and sea speed, transport capacity, naval blockades, treaties and military logistics are not simulated. History-built roads are schematic parcel paths; source-world roads remain unchanged.',
}


def graph(ground, roads):
    neighbours = [dict() for _ in range(ground.count)]
    for a, b in sorted(ground.edge_cells):
        km = float(gc_km(ground.lat[a], ground.lon[a], ground.lat[b], ground.lon[b], ground.radius_km))
        cost = km * (1. + ground.rough[a] + ground.rough[b])
        neighbours[a][b] = neighbours[b][a] = max(float(cost), 1e-9)
    for route in roads:
        chain = route.get('parcels') or []
        lengths = route.get('edge_km')
        if lengths is not None and len(lengths) != max(0, len(chain)-1):
            raise ValueError('Political route costs must match their parcel edges.')
        for i, (a, b) in enumerate(zip(chain, chain[1:])):
            if a == b:
                continue
            km = float(lengths[i]) if lengths is not None else float(gc_km(
                ground.lat[a], ground.lon[a], ground.lat[b], ground.lon[b], ground.radius_km))
            if not math.isfinite(km) or km < 0:
                raise ValueError('Political route costs must be finite nonnegative kilometres.')
            cost = max(km * ROAD_DISCOUNT, 1e-9)
            neighbours[a][b] = neighbours[b][a] = min(neighbours[a].get(b, math.inf), cost)
    return [sorted(row.items()) for row in neighbours]


def shortest_paths(neighbours, allowed, seats):
    """Multi-source Dijkstra; unreachable assignments remain -1."""
    count = len(neighbours)
    distance = np.full(count, np.inf)
    assignment = np.full(count, -1, np.int64)
    heap = []
    for k, seat in enumerate(seats):
        if 0 <= seat < count and allowed[seat] and assignment[seat] < 0:
            distance[seat], assignment[seat] = 0., k
            heapq.heappush(heap, (0., k, seat))
    while heap:
        cost, k, p = heapq.heappop(heap)
        if (cost, k) != (distance[p], assignment[p]):
            continue
        for q, step in neighbours[p]:
            if not allowed[q]:
                continue
            candidate = (cost + step, k)
            if candidate < (distance[q], assignment[q]):
                distance[q], assignment[q] = candidate
                heapq.heappush(heap, (candidate[0], k, q))
    return distance, assignment


def distance_text(km):
    return (f'{km:,.0f} equivalent km on the controlled network' if math.isfinite(km)
            else 'not fully connected to the capital on the controlled network')
