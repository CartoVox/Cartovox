"""Market access along recorded transport paths, with explicit cost assumptions."""
from __future__ import annotations

import heapq
from types import SimpleNamespace

from .freshness import digest
from .transport_facts import read_transport_source, transport_records

VERSION = 1
# Cost is an index expressed in road-equivalent kilometres, not physical km.
# Sea shipping retains the old 0.5 assumption. No uncalibrated rail discount
# is introduced: an authored railway establishes access at the road cost rate.
COST_FACTORS = {"road": 1.0, "sea_lane": .5, "railway": 1.0}


def saved_records(world_dir, names):
    source = read_transport_source(world_dir)
    if source is None:
        return None  # Legacy worlds have no verified path source.
    grid = source["grid"]
    return transport_records(SimpleNamespace(**source["settlement"]), names,
                             grid=SimpleNamespace(w=grid["width"], h=grid["height"],
                                                  radius_km=grid["radius_km"]))


def connections(records, market_ids, max_cost_km):
    """Cheapest recorded path between markets; absence means unverified access.

    All named intermediate settlements participate. Edges are bidirectional;
    capacity, border restrictions, tariffs and off-road movement are not solved.
    """
    if records is None:
        return None
    network = {}
    source = []
    for row in records:
        if not row["connection_known"]:
            continue
        left, right = row["endpoints"]
        distance = float(row["length_km"])
        cost = distance * COST_FACTORS[row["kind"]]
        edge = (cost, distance, row["id"])
        network.setdefault(left, []).append((right, *edge))
        network.setdefault(right, []).append((left, *edge))
        source.append([row["id"], row["source_fingerprint"]])
    fingerprint = digest({"version": VERSION, "paths": sorted(source), "cost_factors": COST_FACTORS})
    market_ids = set(market_ids)
    out = {}
    for start in sorted(market_ids):
        best = {start: (0.0, 0.0, ())}
        pending = [(0.0, 0.0, (), start)]
        settled = set()
        while pending:
            cost, length, edges, node = heapq.heappop(pending)
            if node in settled or (cost, length, edges) != best[node]:
                continue
            settled.add(node)
            for other, extra_cost, extra_length, edge_id in sorted(network.get(node, [])):
                if other in settled:
                    continue
                candidate = (cost + extra_cost, length + extra_length, edges + (edge_id,))
                if candidate[0] <= max_cost_km and (other not in best or candidate < best[other]):
                    best[other] = candidate
                    heapq.heappush(pending, (*candidate, other))
        out[start] = {other: {"cost_km": round(cost, 3), "distance_km": round(length, 3),
                              "path_ids": list(edges)}
                      for other, (cost, length, edges) in sorted(best.items()) if other in market_ids}
    return {"version": VERSION, "fingerprint": fingerprint, "connections": out,
            "cost_units": "road-equivalent km", "distance_units": "km",
            "cost_factors": COST_FACTORS,
            "limits": "Bidirectional mapped paths; capacity, tariffs, border restrictions and off-road access are not modelled."}
