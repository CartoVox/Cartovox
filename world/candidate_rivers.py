"""RV2a reserved revisioned layer for editable river splines on Create candidates.

Designed against ``docs/design/sh1-shape-candidates.md`` ("Reserve a separate
revisioned layer for RV2a. River nodes can anchor to a landmass in local
coordinates or to a fixed geographic point. Carry attached nodes through
transforms, flag cuts or missing outlets for review, and grade after Shape.").

Once SH1 phase 7 (``candidate_shape`` build integration) lands on ``main``,
Shape attaches this layer beside ``candidate_shape`` and calls
``compile_to_river_lines`` after Shape replay to hand the splines straight into
the shared RV2b hydrology pipeline (``world/river_inclusion.py``).
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

SCHEMA_VERSION = 1
ANCHOR_MODES = ("landmass", "geographic")


def _wrap_lon(lon: float) -> float:
    x = ((float(lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if x == -180.0 and float(lon) > 0.0:
        x = 180.0
    return round(x, 4)


def _clamp_lat(lat: float) -> float:
    return round(max(-89.5, min(89.5, float(lat))), 4)


def empty_layer(*, base_revision: int = 0) -> Dict[str, Any]:
    """Create a fresh empty RV2a candidate river-spline layer."""
    return {
        "schema_version": SCHEMA_VERSION,
        "revision": int(base_revision),
        "rivers": [],
    }


def normalise_node(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate and normalise one RV2a river spline node."""
    anchor = str(raw.get("anchor") or "geographic")
    if anchor not in ANCHOR_MODES:
        anchor = "geographic"
    lon = _wrap_lon(float(raw.get("lon", 0.0)))
    lat = _clamp_lat(float(raw.get("lat", 0.0)))
    node: Dict[str, Any] = {"anchor": anchor, "lon": lon, "lat": lat}
    if anchor == "landmass":
        lid = str(raw.get("landmass_id") or "").strip()
        if lid:
            node["landmass_id"] = lid
            off = raw.get("local_offset_deg")
            if isinstance(off, Sequence) and len(off) == 2:
                node["local_offset_deg"] = [round(float(off[0]), 4), round(float(off[1]), 4)]
        else:
            node["anchor"] = "geographic"
    return node


def normalise_layer(raw: Any) -> Dict[str, Any]:
    """Normalise an RV2a revisioned river-spline layer."""
    if not isinstance(raw, Mapping):
        return empty_layer()
    revision = max(0, int(raw.get("revision") or 0))
    rivers: List[Dict[str, Any]] = []
    for idx, row in enumerate(raw.get("rivers") or []):
        if not isinstance(row, Mapping):
            continue
        raw_nodes = row.get("nodes") or []
        if not isinstance(raw_nodes, Sequence) or len(raw_nodes) < 2:
            continue
        nodes = [normalise_node(n) for n in raw_nodes if isinstance(n, Mapping)]
        if len(nodes) < 2:
            continue
        rivers.append({
            "id": str(row.get("id") or f"cand_river_{idx + 1}"),
            "name": str(row.get("name") or f"River {idx + 1}").strip()[:80],
            "nodes": nodes,
            "flags": list(row.get("flags") or []),
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "revision": revision,
        "rivers": rivers,
    }


def layer_digest(layer: Mapping[str, Any]) -> str:
    """Stable digest for RB1 / SH1 cache keys."""
    canon = json.dumps(normalise_layer(layer), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def carry_through_transform(
    layer: Mapping[str, Any],
    transform: Mapping[str, Any],
    *,
    landmass_pivots: Optional[Mapping[str, Tuple[float, float]]] = None,
) -> Dict[str, Any]:
    """Carry landmass-attached spline nodes through an SH1 Shape transform.

    Supported ``transform`` kinds (matching SH1):
      - ``move`` / ``transform``: ``target_ids``, ``pivot`` ``[lon, lat]``,
        ``dest`` ``[lon, lat]``, ``turn_deg`` (clockwise), ``scale`` (uniform).
      - ``delete``: ``target_ids`` -> flags affected rivers ``"landmass_deleted"``.
      - ``cut`` / ``erase``: ``bbox`` ``[min_lon, min_lat, max_lon, max_lat]`` ->
        flags any river crossing the cut ``"cut_for_review"``.

    Fixed ``geographic`` nodes remain pinned at their exact coordinates.
    """
    norm = normalise_layer(layer)
    kind = str(transform.get("kind") or "transform")
    targets = {str(tid) for tid in (transform.get("target_ids") or ())}
    pivots = landmass_pivots or {}

    pivot = transform.get("pivot")
    dest = transform.get("dest")
    turn_rad = -math.radians(float(transform.get("turn_deg") or 0.0))  # clockwise turn
    scale = max(0.1, float(transform.get("scale") or 1.0))
    cos_t = math.cos(turn_rad)
    sin_t = math.sin(turn_rad)

    updated_rivers: List[Dict[str, Any]] = []
    for river in norm["rivers"]:
        flags = set(river.get("flags") or ())
        new_nodes: List[Dict[str, Any]] = []
        for node in river["nodes"]:
            out = dict(node)
            lid = out.get("landmass_id")
            if kind == "delete" and out["anchor"] == "landmass" and lid in targets:
                flags.add("landmass_deleted")
            elif kind in ("move", "transform") and out["anchor"] == "landmass" and lid in targets:
                p_lon, p_lat = (
                    (float(pivot[0]), float(pivot[1]))
                    if isinstance(pivot, Sequence) and len(pivot) == 2
                    else pivots.get(lid, (out["lon"], out["lat"]))
                )
                d_lon, d_lat = (
                    (float(dest[0]), float(dest[1]))
                    if isinstance(dest, Sequence) and len(dest) == 2
                    else (p_lon, p_lat)
                )
                rx = out["lon"] - p_lon
                if rx > 180.0:
                    rx -= 360.0
                elif rx < -180.0:
                    rx += 360.0
                ry = out["lat"] - p_lat
                sx = rx * scale
                sy = ry * scale
                nx = d_lon + (sx * cos_t - sy * sin_t)
                ny = d_lat + (sx * sin_t + sy * cos_t)
                out["lon"] = _wrap_lon(nx)
                out["lat"] = _clamp_lat(ny)
            if kind in ("cut", "erase"):
                bbox = transform.get("bbox")
                if isinstance(bbox, Sequence) and len(bbox) == 4:
                    min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox]
                    if min_lon <= out["lon"] <= max_lon and min_lat <= out["lat"] <= max_lat:
                        flags.add("cut_for_review")
            new_nodes.append(out)
        updated_rivers.append({
            **river,
            "nodes": new_nodes,
            "flags": sorted(flags),
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "revision": norm["revision"] + 1,
        "rivers": updated_rivers,
    }


def review_outlets(
    layer: Mapping[str, Any],
    land: np.ndarray,
) -> Dict[str, Any]:
    """Check each RV2a spline against the post-Shape land mask and flag rivers
    whose mouth no longer reaches the coast / ocean (``"missing_outlet"``)."""
    norm = normalise_layer(layer)
    h, w = land.shape
    out_rivers: List[Dict[str, Any]] = []
    for river in norm["rivers"]:
        flags = set(river.get("flags") or ())
        mouth = river["nodes"][-1]
        col = int(math.floor((mouth["lon"] + 180.0) / 360.0 * w)) % w
        row = max(0, min(h - 1, int(math.floor((90.0 - mouth["lat"]) / 180.0 * h))))
        # Mouth is valid if it lands on water or within 1 cell of coast.
        has_outlet = not bool(land[row, col])
        if not has_outlet:
            for dr in (-1, 0, 1):
                nr = row + dr
                if not 0 <= nr < h:
                    continue
                for dc in (-1, 0, 1):
                    if not bool(land[nr, (col + dc) % w]):
                        has_outlet = True
                        break
                if has_outlet:
                    break
        if has_outlet:
            flags.discard("missing_outlet")
        else:
            flags.add("missing_outlet")
        out_rivers.append({**river, "flags": sorted(flags)})
    return {**norm, "rivers": out_rivers}


def compile_to_river_lines(layer: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Compile a post-Shape RV2a layer into standard RV2b ``feature_removals``
    river-spline edits ready for the shared hydrology solver."""
    norm = normalise_layer(layer)
    ops: List[Dict[str, Any]] = []
    for river in norm["rivers"]:
        if "landmass_deleted" in (river.get("flags") or ()):
            continue
        pts = [[n["lon"], n["lat"]] for n in river["nodes"]]
        mid = pts[len(pts) // 2]
        ops.append({
            "id": f"edit_rv2a_{river['id']}",
            "domain": "hydrology",
            "action": "draw",
            "feature_type": "river",
            "feature_name": river["name"],
            "feature_action_label": f"Draw {river['name']}",
            "name": river["name"],
            "points": pts,
            "spline_nodes": pts,
            "lon": mid[0],
            "lat": mid[1],
            "geometry": {"type": "Point", "coordinates": [mid[0], mid[1]]},
            "source_layer": "rv2a_candidate_rivers",
            "source_revision": norm["revision"],
        })
    return ops
