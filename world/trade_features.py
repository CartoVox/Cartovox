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

    for (a, b, recorded), mode in zip(run["edges"], final["modes"], strict=True):
        if recorded or not mode:
            continue
        if mode not in (1, 2, 3) or not 0 <= a < b < len(points):
            raise ValueError("Invalid trade corridor")
        ends = [places.get(p, "") for p in (a, b)]
        kind = MODES[mode]
        add(f"link_{a}_{b}", *points[a], domain="settlement", action="draw",
            feature_type=kind, points=[points[a][:], points[b][:]], ends=ends,
            feature_name=" – ".join(ends) if all(ends) else "",
            **({"road_class": "mainline" if mode == 3 else "spur"} if mode != 2 else {}))
        if author_road(operations[-1]) is None:
            raise ValueError("Invalid trade course")
    if len({op["id"] for op in operations}) != len(operations):
        raise ValueError("Duplicate trade feature")
    if run.get("region") or run.get("local"):
        from .trade_regions import project
        project(run, operations)
    return operations
