"""Market access along recorded transport paths, with explicit cost assumptions."""
from __future__ import annotations

import heapq
from types import SimpleNamespace

from .freshness import digest
from .river_service import RIVER_SERVICE_COST_FACTOR
from .transport_facts import read_transport_source, saved_grid, transport_records

VERSION = 1
# Cost is an index expressed in road-equivalent kilometres, not physical km.
# Sea shipping retains the old 0.5 assumption. No uncalibrated rail discount
# is introduced: an authored railway establishes access at the road cost rate.
# River services enter at RIVER_SERVICE_COST_FACTOR (0.65) only when present,
# preserving exact fingerprints on worlds without river services.
COST_FACTORS = {"road": 1.0, "sea_lane": .5, "railway": 1.0}


def _cost_factors_for(records):
    if any(row.get("kind") == "river_service" for row in (records or ())):
        return {**COST_FACTORS, "river_service": RIVER_SERVICE_COST_FACTOR}
    return COST_FACTORS


def saved_records(world_dir, names):
    source = read_transport_source(world_dir)
    if source is None:
        return None  # Legacy worlds have no verified path source.
    return transport_records(SimpleNamespace(**source["settlement"]), names, grid=saved_grid(source))


def _network(records):
    """Edges by settlement (directed for one-way river services), and source records."""
    factors = _cost_factors_for(records)
    network = {}
    source = []
    for row in records:
        if not row["connection_known"]:
            continue
        left, right = row["endpoints"]
        distance = float(row["length_km"])
        cost = distance * factors[row["kind"]]
        edge = (cost, distance, row["id"])
        direction = row.get("direction", "both") if row["kind"] == "river_service" else "both"
        network.setdefault(left, []).append((right, *edge))
        if direction == "both":
            network.setdefault(right, []).append((left, *edge))
        source.append([row["id"], row["source_fingerprint"]])
    return network, source, factors


def _cheapest(network, start, max_cost_km):
    """Every settlement within ``max_cost_km`` of ``start``: (cost, length, edges).

    Ties go to the shorter path and then the lower edge ids, so a world reads
    the same paths on every reading whatever order its records came in.
    """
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
    return best


def _path(cost, length, edges):
    return {"cost_km": round(cost, 3), "distance_km": round(length, 3), "path_ids": list(edges)}


def connections(records, market_ids, max_cost_km):
    """Cheapest recorded path between markets; absence means unverified access.

    All named intermediate settlements participate. Edges are bidirectional;
    capacity, border restrictions, tariffs and off-road movement are not solved.
    """
    if records is None:
        return None
    network, source, factors = _network(records)
    fingerprint = digest({"version": VERSION, "paths": sorted(source), "cost_factors": factors})
    market_ids = set(market_ids)
    out = {}
    for start in sorted(market_ids):
        best = _cheapest(network, start, max_cost_km)
        out[start] = {other: _path(*best[other]) for other in sorted(best) if other in market_ids}
    return {"version": VERSION, "fingerprint": fingerprint, "connections": out,
            "cost_units": "road-equivalent km", "distance_units": "km",
            "cost_factors": factors,
            "limits": "Bidirectional mapped paths; capacity, tariffs, border restrictions and off-road access are not modelled."}


def reach(records, starts, max_cost_km, targets=None):
    """The cheapest recorded path from each start to every settlement (or to
    ``targets`` only) within ``max_cost_km``; None for a legacy world.

    The same paths and costs as ``connections``: a town's way to its market
    and a copper mine's way to a tin mine are read like a market's to another.
    """
    if records is None:
        return None
    network, _source, _factors = _network(records)
    targets = None if targets is None else set(targets)
    out = {}
    for start in sorted(set(starts)):
        best = _cheapest(network, start, max_cost_km)
        out[start] = {other: _path(*best[other]) for other in sorted(best)
                      if targets is None or other in targets}
    return out
