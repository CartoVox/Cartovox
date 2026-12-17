"""Translate a server-held trade run into the existing feature edit vocabulary.

This step is pure. The settlement builder checks land, fit and occupancy and
lays each route through configure_author_roads. Filing follows those checks.
"""
from __future__ import annotations

import math
import re

from .edit_schema import normalise_operation
from .feature_edits import author_road
from .trade_ground import MODES


def feature_operations(run):
    """Only surviving additions. Never copy inherited towns or recorded links.

    The returned coordinates are geographic. Region work belongs to that
    region's publisher and must never be submitted on the parent cell grid.
    """
    run_id = run["run_id"]
    if run["schema_version"] != 1 or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Invalid trade run")
    final, points = run["final"], run["points"]
    if tuple(run["modes"]) != MODES or len(final["modes"]) != len(run["edges"]):
        raise ValueError("Invalid trade links")
    operations = []
    places = {}

    def add(key, lon, lat, **fields):
        if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Invalid trade position")
        edit = dict(id=f"edit_trade_{run_id}_{key}", origin="trade", trade_run=run_id,
                    lon=lon, lat=lat, **fields)
        operations.append(normalise_operation("feature_removals", edit))

    for town in final["towns"]:
        if town["ended"] is not None or town["parcel"] < 0:
            continue
        parcel = town["parcel"]
        name = town["name"]
        places.setdefault(parcel, name)
        if town["founded"] is None:
            continue
        lon, lat = town["at"]
        if not name.strip() or len(name) > 80 or points[parcel] != town["at"]:
            raise ValueError("Invalid trade settlement")
        add(f"town_{parcel}", lon, lat, domain="civilization", action="add",
            feature_type="settlement", feature_id="civilization:settlement:author",
            feature_name=name, feature_role="t", settlement_tier="town", author_name=name,
            target_lat=lat, target_lon=lon, trade_role=town["role"], trade_town=town["id"])

    for key, road in run.get("promotions", {}).items():
        add("upgrade_"+key, *road["path"][0], domain="settlement", action="keep",
            feature_type="road", **{k: v for k, v in road.items() if k != "edges"})

    for i, ((a, b, recorded), mode) in enumerate(zip(run["edges"], final["modes"], strict=True)):
        if recorded or not mode:
            continue
        if mode not in (1, 2, 3, 4) or not 0 <= a < b < len(points):
            raise ValueError("Invalid trade corridor")
        ends = [places.get(p, "") for p in (a, b)]
        kind = MODES[mode]
        course = run["courses"][str(i)] if mode == 4 else dict(points=[points[a][:], points[b][:]], ends=ends)
        add(f"link_{a}_{b}", *course["points"][0], domain="settlement", action="draw",
            feature_type=kind, **course,
            feature_name=" – ".join(ends) if all(ends) else "",
            **({"road_class": "mainline" if mode == 3 else "spur"} if mode in (1, 3) else {}))
        if author_road(operations[-1]) is None:
            raise ValueError("Invalid trade course")
    if len({op["id"] for op in operations}) != len(operations):
        raise ValueError("Duplicate trade feature")
    if run.get("region") or run.get("local"):
        from .trade_regions import project
        project(run, operations)
    return operations


WORK_PINS = {"harbour": ("Great harbour", "lighthouse"), "market": ("Great market hall", "chest"),
             "granary": ("Great granary", "wheat"), "sanctuary": ("Great sanctuary", "temple"),
             "foundry": ("Great foundry", "anvil")}


def story_pins(run):
    """Completed great works that still stand become story pins (ES-2)."""
    run_id = run["run_id"]
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Invalid trade run")
    pins = []
    for i, work in enumerate((run.get("empire") or {}).get("works", [])):
        if work["completed"] is None or work["ended"] is not None:
            continue
        kind, icon = WORK_PINS[work["kind"]]
        lon, lat = work["at"]
        if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Invalid trade position")
        name = f"{kind} of {work['town']}"[:120]
        pins.append(normalise_operation("custom_pois", dict(
            id=f"edit_trade_{run_id}_work_{i}", name=name, lat=lat, lon=lon, kind=kind, icon=icon,
            magical=False, origin="trade", trade_run=run_id, trade_work=work["kind"],
            description=f"Built by {work['realm_name']} from {work['started']} to {work['completed']}.")))
    return pins


def promotions(folder, routes, g):
    """Match improvements to entire saved roads, respecting any author edit."""
    from pathlib import Path
    from .manifest import read_json
    root = Path(folder)
    saved = read_json(str(root/"transport_source.json"), {}) or {}
    settlement = saved.get("settlement") or {}
    ranks = {tuple(sorted(ends)): rank for ends, rank in
             zip(settlement.get("road_ends", []), settlement.get("road_kind") or settlement.get("road_class", []))
             if len(ends) == 2 and all(ends)}
    if not ranks:
        return {}
    edits = read_json(str(root/"overrides.json"), {}) or {}
    for change in edits.get("feature_removals", []):
        if change.get("feature_type") == "road":
            ranks.pop(tuple(sorted(change.get("feature_roles") or [])), None)
    candidates = {}
    edges = {tuple(sorted((a, b))): i for i, (a, b) in enumerate(zip(g.links.a, g.links.b))}
    pieces = {}
    for row in g.recorded_routes:
        if row["kind"] == "road":
            group = pieces.setdefault(row["id"].split("#")[0], set())
            group.update(edges[tuple(sorted(pair))] for pair in zip(row["parcels"], row["parcels"][1:])
                         if pair[0] != pair[1])
    for row in routes:
        key = row["id"]
        if row.get("source") != "simulation" or not pieces.get(key) or len(row.get("segments", [])) != 1:
            continue
        roles = row["endpoints"]
        rank = ranks.get(tuple(sorted(roles)))
        if rank in ("track", "spur"):
            candidates[key] = dict(edges=sorted(pieces[key]), feature_roles=roles,
                                   path=row["segments"][0], feature_name=row["name"],
                                   trade_upgrade="spur" if rank == "track" else "trunk")
    return candidates


def apply_promotions(settlement):
    """A funded keep edit raises the minimum class of its existing road."""
    if not getattr(settlement, "route_feature_changes", None):
        return
    for i, ends in enumerate(settlement.road_ends):
        if len(ends) != 2 or not all(ends):
            continue
        change = settlement._route_change("road", *ends) or {}
        rank = change.get("trade_upgrade")
        if change.get("action") != "keep" or rank not in ("spur", "trunk"):
            continue
        current = settlement.road_kind[i]
        if current == "track" or (current == "spur" and rank == "trunk"):
            settlement.road_kind[i] = settlement.road_class[i] = rank
