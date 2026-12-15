"""Project recorded map paths onto history parcels without inventing journeys.

Longitude wraps; latitude does not. Saved sea lanes join their recorded named
landings, never every port near the line. Land routes retain their traversed
parcels (including mapped bridges); disconnected vector segments stay separate.
This is a connectivity model, not a traffic, speed or carrying-capacity model.
"""
from __future__ import annotations

from types import SimpleNamespace
import hashlib
import os
import pickle
import math

import numpy as np

from .feature_routes import ROUTE_LISTS
from .line_geometry import cell_centres
from .transport_facts import read_transport_source, transport_records

KINDS = {
    "roads": "road",
    "sea_lanes": "sea_lane",
    "railways": "railway",
    "river_services": "river_service",
}


def read_routes(world_dir, *, summary=None, shape=None, radius_km=None):
    source = read_transport_source(world_dir)
    if source is None:
        from .lore_map import build_lore_overlay
        try:
            rows = build_lore_overlay(world_dir).get("routes") or []
        except FileNotFoundError:
            rows = []
        return [{**{key: row.get(key) for key in
                    ("id", "name", "category", "segments", "endpoints", "source")},
                 "evidence_source": "world_features.geojson"}
                for row in rows if row.get("category") in KINDS]
    grid = source["grid"]
    if shape is not None and tuple(shape) != (grid["height"], grid["width"]):
        raise ValueError("History and saved transport grids disagree")
    if radius_km is not None and not math.isclose(float(radius_km), grid["radius_km"], rel_tol=1e-8):
        raise ValueError("History and saved transport planet sizes disagree")
    names = (summary or {}).get("names") or source["names"]
    # The routes drawn from one saved source and one set of names, kept by
    # both: every lore save reads the population's routes again, and they
    # change only when the roads or a town's name does.
    from .freshness import stat_stamp
    try:
        key = (os.path.abspath(str(world_dir)), stat_stamp(os.path.join(world_dir, "transport_source.json")),
               hashlib.blake2b(pickle.dumps(names, protocol=5), digest_size=24).hexdigest())
    except (pickle.PicklingError, TypeError, AttributeError):
        key = None
    held = _ROUTES.get(key) if key else None
    if held is not None:
        return pickle.loads(held)
    routes = routes_from_settlement(SimpleNamespace(**source["settlement"]), names,
        SimpleNamespace(h=grid["height"], w=grid["width"], radius_km=grid["radius_km"]))
    if key:
        _ROUTES.pop(key, None)
        _ROUTES[key] = pickle.dumps(routes, protocol=5)
        while len(_ROUTES) > 4:
            _ROUTES.pop(next(iter(_ROUTES)))
    return routes


#: Routes drawn by :func:`read_routes`, pickled, by world, source stamp and names.
_ROUTES: dict = {}


def routes_from_settlement(settlement, names, grid):
    """Identical route geometry before publication and after loading a save."""
    records = transport_records(settlement, names, grid=grid)
    paths = {kind: key for kind, key, *_ in ROUTE_LISTS}
    categories = {kind: key for key, kind in KINDS.items()}
    out = []
    for row in records:
        points = np.asarray(getattr(settlement, paths[row["kind"]])[row["index"]], float)
        line = cell_centres(grid, points)
        extra = {}
        if row["kind"] == "river_service":
            extra["reaches"] = list(row.get("reaches") or [])
            extra["direction"] = str(row.get("direction") or "both")
        out.append({key: row[key] for key in ("id", "name", "endpoints", "source")}
                   | {"category": categories[row["kind"]], "segments": [line.tolist()],
                      "evidence_source": "transport_source.json", **extra})
    return out


def _lines(segments):
    """Validate geometry and join only vector pieces meeting at the same point."""
    out = []
    for raw in segments or []:
        points = np.asarray(raw, float)
        if (points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all()
                or np.any(np.abs(points[:, 1]) > 90) or np.any(np.abs(points[:, 0]) > 180)):
            raise ValueError("History route geometry is invalid")
        if len(points) < 2:
            continue
        line = points.tolist()
        if out:
            last, first = out[-1][-1], line[0]
            dx = (first[0] - last[0] + 180) % 360 - 180
            if abs(dx) < 1e-7 and abs(first[1] - last[1]) < 1e-7:
                out[-1].extend(line[1:])
                continue
        out.append(line)
    return out


def _land_chain(ground, line, *, costs=False):
    """Sample every crossed grid cell along a saved line, without shore snapping."""
    H, W = ground.shape
    chain = []
    points, visits = [], []
    for a, b in zip(line, line[1:]):
        dx = (b[0] - a[0] + 180) % 360 - 180
        dy = b[1] - a[1]
        steps = max(1, int(math.ceil(max(abs(dx) * W / 360, abs(dy) * H / 180) * 2)))
        for t in np.linspace(0, 1, steps + 1):
            lon, lat = a[0] + t * dx, a[1] + t * dy
            r = min(H - 1, max(0, int((90 - lat) * H / 180)))
            c = int((lon + 180) * W / 360) % W
            parcel = int(ground.labels[r, c])
            points.append((lon, lat))
            if parcel >= 0 and (not chain or parcel != chain[-1]):
                chain.append(parcel)
                visits.append([len(points)-1, len(points)-1])
            elif parcel >= 0:
                visits[-1][1] = len(points)-1
    if not costs:
        return chain
    from .history_ground import gc_km
    points = np.asarray(points, float)
    distance = np.r_[0., np.cumsum(gc_km(points[:-1, 1], points[:-1, 0],
        points[1:, 1], points[1:, 0], ground.radius_km))]
    at = np.array([.5*(distance[a]+distance[b]) for a, b in visits])
    lat = np.interp(at, distance, points[:, 1])
    lon = np.interp(at, distance, np.unwrap(points[:, 0], period=360))
    access = gc_km(ground.lat[chain], ground.lon[chain], lat, lon, ground.radius_km)
    return chain, (np.diff(at) + access[:-1] + access[1:]).tolist()


def project_routes(ground, routes):
    parcel_of = {ground.settlements[i]["id"]: p for p, towns in enumerate(ground.towns) for i in towns}
    out, evidence = [], []
    measure = all(hasattr(ground, key) for key in ('lat', 'lon', 'radius_km'))
    for route in routes:
        kind = KINDS.get(route.get("category"))
        if kind is None:
            continue
        lines = _lines(route.get("segments"))
        record = {"id": route.get("id"), "name": route.get("name"), "kind": kind,
                  "source": route.get("evidence_source", "provided_route"),
                  "endpoints": list(route.get("endpoints") or []), "pieces": 0}
        if not lines:
            record["omitted_reason"] = "No continuous line is recorded."
        elif kind == "sea_lane":
            ends = record["endpoints"]
            if len(ends) != 2 or any(role not in parcel_of for role in ends):
                record["omitted_reason"] = "Both named landings must have recorded settlement IDs and history parcels."
            elif len(lines) != 1:
                record["omitted_reason"] = "Disconnected sea-lane geometry cannot prove an end-to-end crossing."
            else:
                chain = [parcel_of[role] for role in ends]
                if chain[0] == chain[1]:
                    record["omitted_reason"] = "Both landings fall in the same history parcel."
                else:
                    costs = {}
                    if measure:
                        from .history_ground import gc_km
                        points = np.asarray(lines[0], float)
                        length = float(gc_km(points[:-1, 1], points[:-1, 0], points[1:, 1], points[1:, 0], ground.radius_km).sum())
                        length += float(gc_km(ground.lat[chain[0]], ground.lon[chain[0]], *points[0, ::-1], ground.radius_km))
                        length += float(gc_km(ground.lat[chain[1]], ground.lon[chain[1]], *points[-1, ::-1], ground.radius_km))
                        costs = {'edge_km': [length]}
                    out.append({"id": route.get("id"), "name": route.get("name") or "a recorded sea lane",
                                "parcels": chain, "line": lines[0], "kind": kind, **costs})
                    record["pieces"] = 1
        elif kind == "river_service":
            ends = record["endpoints"]
            if len(ends) != 2 or any(role not in parcel_of for role in ends):
                record["omitted_reason"] = "Both river landings must have recorded settlement IDs and history parcels."
            elif len(lines) != 1:
                record["omitted_reason"] = "Disconnected river-service geometry cannot prove an end-to-end river corridor."
            else:
                chain, lengths = (_land_chain(ground, lines[0], costs=True) if measure
                                  else (_land_chain(ground, lines[0]), None))
                start_p, end_p = parcel_of[ends[0]], parcel_of[ends[1]]
                if not chain or chain[0] != start_p:
                    chain = [start_p, *chain]
                    if lengths is not None and len(chain) >= 2:
                        from .history_ground import gc_km
                        d0 = float(gc_km(ground.lat[start_p], ground.lon[start_p],
                                         ground.lat[chain[1]], ground.lon[chain[1]], ground.radius_km))
                        lengths = [d0, *lengths]
                if chain[-1] != end_p:
                    chain = [*chain, end_p]
                    if lengths is not None and len(chain) >= 2:
                        from .history_ground import gc_km
                        d1 = float(gc_km(ground.lat[chain[-2]], ground.lon[chain[-2]],
                                         ground.lat[end_p], ground.lon[end_p], ground.radius_km))
                        lengths = [*lengths, d1]
                if len(chain) < 2 or (len(chain) == 2 and chain[0] == chain[1]):
                    record["omitted_reason"] = "Both river landings fall in the same history parcel."
                else:
                    out.append({
                        "id": route.get("id"),
                        "name": route.get("name") or "a recorded river service",
                        "parcels": chain,
                        "line": lines[0],
                        "kind": kind,
                        "direction": str(route.get("direction") or "both"),
                        "reaches": [int(r) for r in (route.get("reaches") or [])],
                        **({"edge_km": lengths} if lengths is not None else {}),
                    })
                    record["pieces"] = 1
        else:
            for i, line in enumerate(lines):
                chain, lengths = _land_chain(ground, line, costs=True) if measure else (_land_chain(ground, line), None)
                if len(chain) >= 2:
                    out.append({"id": f"{route.get('id')}#{i}", "name": route.get("name") or f"a recorded {kind}",
                                "parcels": chain, "line": line, "kind": kind,
                                **({'edge_km': lengths} if lengths is not None else {})})
                    record["pieces"] += 1
            if not record["pieces"]:
                record["omitted_reason"] = "The path does not cross two represented history parcels."
        evidence.append(record)
    return out, {"source_routes": len(evidence), "represented_routes": sum(row["pieces"] > 0 for row in evidence),
                 "routes": evidence,
                 "limits": "Only recorded paths connect distant parcels. Roads, railways and sea lanes share a scenario access bonus; speeds, capacity, tariffs and technology-specific logistics are not simulated."}
