"""Direct vector editing of realm/province borders, coasts, rivers, roads and sea lanes.

Author vector edits are stored in ``vector_edits.json`` keyed by stable feature
identity and place name so edits follow the place across rebuilds. Borders can
snap to nearby rivers and mountain crests; editing a realm or province border
recalculates geodesic polygon area (km^2) and population live.

Rebuild policy is explicit:
- Borders (realm/province), roads, and sea lanes apply immediately with NO rebuild.
- Coastlines and rivers alter terrain/hydrology tiles, so the editor explicitly
  flags when a world rebuild is needed to bake them into shaded relief/drainage maps.
"""
from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .manifest import atomic_write_json, read_json
from .map_documents import synchronized

EDITS_FILE = "vector_edits.json"
SCHEMA_VERSION = 1
MAX_FEATURES = 240
MAX_NODES = 600
MAX_HISTORY = 40

EDIT_KINDS = ("realm_border", "province_border", "coast", "river", "road", "sea_lane")
CLOSED_KINDS = frozenset({"realm_border", "province_border", "coast"})
REBUILD_NEEDED_KINDS: Dict[str, str] = {
    "coast": "Coastline vector edits change land/sea relief, climate and coastal tiles — rebuild the world to bake them into terrain and shaded maps.",
    "river": "River course edits change watershed hydrology and relief valleys — rebuild the world to bake them into terrain and drainage tiles.",
}
NO_REBUILD_NOTE = "Border, road, and sea-lane edits apply immediately with no world rebuild needed."


def _auto_name(given: Any, template: str, idx: int) -> Dict[str, Any]:
    """A name the editor made up ("Coastline 2"), as its interface-language
    message, so the editor shows it in the author's language. An author's
    own name is theirs and has none."""
    if _clean_text(given):
        return {}
    return {"name_i18n": {"key": template, "values": {"number": idx}}}


def _clean_text(value: Any, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _clean_nodes(raw: Any, *, closed: bool) -> List[List[float]]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError("Vector feature nodes must be a list of [lon, lat] points.")
    min_pts = 3 if closed else 2
    if len(raw) < min_pts or len(raw) > MAX_NODES:
        raise ValueError(f"Feature must have between {min_pts} and {MAX_NODES} nodes.")
    out: List[List[float]] = []
    for pt in raw:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ValueError("Each node must be [longitude, latitude].")
        lon, lat = float(pt[0]), float(pt[1])
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise ValueError("Node coordinates must be finite numbers.")
        lon = max(-180.0, min(180.0, lon))
        lat = max(-90.0, min(90.0, lat))
        out.append([round(lon, 4), round(lat, 4)])
    return out


def spherical_polygon_area_km2(ring: Sequence[Sequence[float]], radius_km: float = 6371.0) -> float:
    """Approximate geodesic polygon area in km^2 using equirectangular cos-lat scaling."""
    pts = list(ring)
    if len(pts) < 3:
        return 0.0
    km_per_deg = (math.pi / 180.0) * float(radius_km)
    mean_lat = sum(float(p[1]) for p in pts) / len(pts)
    cos_lat = max(0.05, math.cos(math.radians(mean_lat)))
    area_deg2 = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = float(pts[i][0]) * cos_lat, float(pts[i][1])
        x2, y2 = float(pts[(i + 1) % n][0]) * cos_lat, float(pts[(i + 1) % n][1])
        area_deg2 += x1 * y2 - x2 * y1
    return round(abs(area_deg2) * 0.5 * (km_per_deg ** 2), 1)


def polyline_length_km(points: Sequence[Sequence[float]], radius_km: float = 6371.0) -> float:
    """Great-circle length of a polyline in km."""
    pts = list(points)
    if len(pts) < 2:
        return 0.0
    total = 0.0
    for a, b in zip(pts, pts[1:]):
        lon1, lat1 = math.radians(float(a[0])), math.radians(float(a[1]))
        lon2, lat2 = math.radians(float(b[0])), math.radians(float(b[1]))
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        total += 2.0 * float(radius_km) * math.asin(min(1.0, math.sqrt(max(0.0, h))))
    return round(total, 1)


def point_in_polygon(lon: float, lat: float, ring: Sequence[Sequence[float]]) -> bool:
    """Ray-casting point-in-polygon check."""
    n = len(ring)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        intersects = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def bezier_handles(nodes: Sequence[Sequence[float]], *, closed: bool = False,
                   tension: float = 0.2) -> List[Dict[str, Any]]:
    """Compute Catmull-Rom cubic Bezier control handles (in/out) for each node."""
    pts = [[float(p[0]), float(p[1])] for p in nodes]
    n = len(pts)
    if n < 2:
        return []
    handles: List[Dict[str, Any]] = []
    for i in range(n):
        prev_pt = pts[(i - 1) % n] if closed else pts[max(0, i - 1)]
        curr_pt = pts[i]
        next_pt = pts[(i + 1) % n] if closed else pts[min(n - 1, i + 1)]
        dx = (next_pt[0] - prev_pt[0]) * tension
        dy = (next_pt[1] - prev_pt[1]) * tension
        handles.append({
            "in": [round(curr_pt[0] - dx, 4), round(curr_pt[1] - dy, 4)],
            "out": [round(curr_pt[0] + dx, 4), round(curr_pt[1] + dy, 4)],
        })
    return handles


def _closest_point_on_segment(px: float, py: float,
                              ax: float, ay: float,
                              bx: float, by: float) -> Tuple[float, float, float]:
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        dist = math.hypot(px - ax, py - ay)
        return ax, ay, dist
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    cx, cy = ax + t * dx, ay + t * dy
    return cx, cy, math.hypot(px - cx, py - cy)


def snap_point_to_guides(lon: float, lat: float,
                         guides: Sequence[Mapping[str, Any]],
                         threshold_deg: float = 1.5) -> Dict[str, Any]:
    """Snap a dragged border node to the nearest river or mountain crest within threshold."""
    best_dist = float(threshold_deg)
    best: Optional[Dict[str, Any]] = None
    for guide in guides or ():
        pts = guide.get("points") or ()
        for a, b in zip(pts, pts[1:]):
            cx, cy, dist = _closest_point_on_segment(lon, lat, float(a[0]), float(a[1]), float(b[0]), float(b[1]))
            if dist <= best_dist:
                best_dist = dist
                best = {
                    "lon": round(cx, 4),
                    "lat": round(cy, 4),
                    "snapped": True,
                    "snap_kind": str(guide.get("kind") or "river"),
                    "snap_name": str(guide.get("name") or ""),
                    "distance_deg": round(dist, 4),
                }
    if best is not None:
        return best
    return {"lon": round(lon, 4), "lat": round(lat, 4), "snapped": False, "snap_kind": None, "snap_name": ""}


def _load_saved_store(world_dir: str) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, EDITS_FILE), None)
    if not isinstance(raw, Mapping):
        return {"version": SCHEMA_VERSION, "revision": 0, "edits": {}, "history": [], "redo": []}
    return {
        "version": SCHEMA_VERSION,
        "revision": raw.get("revision") if isinstance(raw.get("revision"), int) else 0,
        "edits": dict(raw.get("edits") or {}) if isinstance(raw.get("edits"), Mapping) else {},
        "history": list(raw.get("history") or [])[-MAX_HISTORY:],
        "redo": list(raw.get("redo") or [])[-MAX_HISTORY:],
    }


def _recalculate_population(ring: Sequence[Sequence[float]],
                            base_area_km2: float,
                            new_area_km2: float,
                            base_population: int,
                            settlements: Sequence[Mapping[str, Any]]) -> int:
    """Recalculate realm/province population from enclosed settlements + area density."""
    if new_area_km2 <= 0.0:
        return 0
    enclosed_pop = 0
    for st in settlements:
        lat, lon = st.get("lat"), st.get("lon")
        if lat is None or lon is None:
            continue
        if point_in_polygon(float(lon), float(lat), ring):
            enclosed_pop += int(st.get("population") or 0)
    if base_area_km2 > 0.0 and base_population > 0:
        scaled = int(round(base_population * (new_area_km2 / base_area_km2)))
        # Blend proportional area change with any settlements newly brought inside or excluded.
        if enclosed_pop > 0:
            return max(enclosed_pop, int(round(0.6 * scaled + 0.4 * enclosed_pop)))
        return max(0, scaled)
    return max(enclosed_pop, int(round(new_area_km2 * 4.5)))


def _ridge_crest_guides(world_dir: str, max_points: int = 4000) -> List[Dict[str, Any]]:
    """Mountain-crest snap guides from the world's ridge skeleton, longest ranges first."""
    doc = read_json(os.path.join(world_dir, "ridge_skeleton.json"), {}) or {}
    systems = [row for row in (doc.get("systems") or ()) if isinstance(row, Mapping)]
    systems.sort(key=lambda row: -float(row.get("length_km") or 0.0))
    guides: List[Dict[str, Any]] = []
    used = 0
    for system in systems:
        for index, line in enumerate(system.get("centerlines") or (), 1):
            if not isinstance(line, list):
                continue
            points = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in line
                      if isinstance(p, (list, tuple)) and len(p) >= 2]
            if len(points) < 2:
                continue
            if used + len(points) > max_points:
                return guides
            used += len(points)
            guides.append({
                "id": f"crest:ridge-{system.get('id')}-{index}",
                "kind": "mountain_crest",
                "name": "Mountain crest",
                "points": points,
            })
    return guides


def _extract_world_vectors(world_dir: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], float]:
    """Read editable borders, coasts, rivers, roads, sea lanes and snap guides from a world."""
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius_km = float(config.get("radius_km") or 6371.0)
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    transport = read_json(os.path.join(world_dir, "transport_source.json"), {}) or {}

    settlements: List[Dict[str, Any]] = []
    for row in lore.get("settlements") or ():
        if isinstance(row, Mapping) and row.get("lat") is not None and row.get("lon") is not None:
            settlements.append({
                "name": _clean_text(row.get("name"), 100),
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "population": int(row.get("population") or 5000),
            })

    realm_pops: Dict[str, int] = {}
    for row in (lore.get("realms") or lore.get("civilizations") or ()):
        if isinstance(row, Mapping):
            pop = int(row.get("population") or 0)
            if row.get("id"):
                realm_pops[str(row["id"])] = pop
            if row.get("name"):
                realm_pops[_clean_text(row["name"]).casefold()] = pop

    features: List[Dict[str, Any]] = []
    snap_guides: List[Dict[str, Any]] = []

    # 1. Realm borders (from realm_shapes or lore fallback)
    try:
        from .realm_shapes import realm_shapes
        rs = realm_shapes(world_dir).get("realms") or []
    except Exception:  # noqa: BLE001
        rs = []
    for idx, row in enumerate(rs[:32], 1):
        rings = row.get("rings") or []
        if not rings:
            continue
        ring = max(rings, key=len)
        # Keep nodes compact for smooth Bezier dragging (<= 36 nodes)
        step = max(1, len(ring) // 24)
        nodes = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in ring[::step]]
        if len(nodes) < 3:
            continue
        fid = f"realm:{row.get('id') or idx}"
        name = _clean_text(row.get("name") or row.get("id") or f"Realm {idx}")
        area = spherical_polygon_area_km2(nodes, radius_km)
        base_pop = realm_pops.get(str(row.get("id") or "")) or realm_pops.get(name.casefold()) or int(round(area * 8.0))
        features.append({
            "id": fid,
            "kind": "realm_border",
            "name": name,
            **_auto_name(row.get("name") or row.get("id"), "Realm {number}", idx),
            "closed": True,
            "nodes": nodes,
            "base_area_km2": area,
            "base_population": base_pop,
        })

    # Fallback realm polygons from lore if world_data.npz hasn't been built yet (e.g. unit test fixture)
    if not any(f["kind"] == "realm_border" for f in features):
        for idx, row in enumerate((lore.get("realms") or lore.get("civilizations") or ())[:16], 1):
            if not isinstance(row, Mapping):
                continue
            pts = row.get("ring") or row.get("border") or row.get("nodes")
            if isinstance(pts, list) and len(pts) >= 3:
                nodes = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in pts]
                fid = f"realm:{row.get('id') or idx}"
                name = _clean_text(row.get("name") or f"Realm {idx}")
                area = spherical_polygon_area_km2(nodes, radius_km)
                base_pop = int(row.get("population") or round(area * 8.0))
                features.append({
                    "id": fid, "kind": "realm_border", "name": name, "closed": True,
                    **_auto_name(row.get("name"), "Realm {number}", idx),
                    "nodes": nodes, "base_area_km2": area, "base_population": base_pop,
                })

    # 2. Province borders (from provinces.json)
    prov_doc = read_json(os.path.join(world_dir, "provinces.json"), {}) or {}
    for idx, prov in enumerate((prov_doc.get("provinces") or ())[:24], 1):
        if not isinstance(prov, Mapping):
            continue
        ring = prov.get("ring") or prov.get("border")
        if isinstance(ring, list) and len(ring) >= 3:
            nodes = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in ring]
            fid = f"province:{prov.get('id') or idx}"
            name = _clean_text(prov.get("name") or f"Province {idx}")
            area = spherical_polygon_area_km2(nodes, radius_km)
            base_pop = int(prov.get("population") or round(area * 6.0))
            features.append({
                "id": fid, "kind": "province_border", "name": name, "closed": True,
                **_auto_name(prov.get("name"), "Province {number}", idx),
                "nodes": nodes, "base_area_km2": area, "base_population": base_pop,
            })

    # 3. Coastlines (from world_data.npz land mask or lore continents)
    npz_path = os.path.join(world_dir, "world_data.npz")
    if os.path.isfile(npz_path):
        try:
            with np.load(npz_path, allow_pickle=False) as data:
                elev = np.asarray(data["elevation"]) if "elevation" in data.files else None
            if elev is not None:
                from .realm_shapes import trace as trace_mask
                land_mask = (elev > 0.0).astype(np.int16)
                traced = trace_mask(land_mask, {1: {"id": "coast", "name": "Coast"}})
                coast_rings = (traced.get("realms") or [{}])[0].get("rings") or []
                coast_rings.sort(key=len, reverse=True)
                for idx, ring in enumerate(coast_rings[:8], 1):
                    step = max(1, len(ring) // 28)
                    nodes = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in ring[::step]]
                    if len(nodes) >= 3:
                        features.append({
                            "id": f"coast:{idx}", "kind": "coast", "name": f"Coastline {idx}",
                            **_auto_name(None, "Coastline {number}", idx),
                            "closed": True, "nodes": nodes,
                            "base_area_km2": spherical_polygon_area_km2(nodes, radius_km),
                            "base_population": 0,
                        })
        except Exception:  # noqa: BLE001
            pass

    # Mountain crests are the solved ridge centerlines (ridge_skeleton.json).
    # The old guide joined the first and last high cell of every row, which
    # drew one zigzag between unrelated ranges right across the map.
    snap_guides.extend(_ridge_crest_guides(world_dir))

    for idx, row in enumerate((lore.get("mountain_ranges") or ())[:16], 1):
        if isinstance(row, Mapping) and isinstance(row.get("points"), list) and len(row["points"]) >= 2:
            pts = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in row["points"]]
            snap_guides.append({
                "id": f"crest:{row.get('id') or idx}",
                "kind": "mountain_crest",
                "name": _clean_text(row.get("name") or f"Mountain crest {idx}"),
                **_auto_name(row.get("name"), "Mountain crest {number}", idx),
                "points": pts,
            })

    # 4. Rivers (from lore or render_vectors / river_display)
    for idx, row in enumerate((lore.get("rivers") or ())[:24], 1):
        if not isinstance(row, Mapping):
            continue
        pts = row.get("points") or row.get("path")
        if isinstance(pts, list) and len(pts) >= 2:
            nodes = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in pts]
            fid = f"river:{row.get('id') or idx}"
            name = _clean_text(row.get("name") or f"River {idx}")
            auto = _auto_name(row.get("name"), "River {number}", idx)
            features.append({"id": fid, "kind": "river", "name": name, **auto, "closed": False, "nodes": nodes})
            snap_guides.append({"id": fid, "kind": "river", "name": name, **auto, "points": nodes})

    # 5. Roads and sea lanes (from transport_source.json or lore)
    grid = transport.get("grid") or {}
    gw, gh = float(grid.get("width") or 0), float(grid.get("height") or 0)
    sett_t = transport.get("settlement") or {}
    if gw > 0 and gh > 0:
        for t_key, kind, prefix in (("roads", "road", "Road"), ("sea_lanes", "sea_lane", "Sea lane")):
            for idx, course in enumerate((sett_t.get(t_key) or ())[:16], 1):
                cells = course.get("cells") or course.get("path") if isinstance(course, Mapping) else course
                if not isinstance(cells, list) or len(cells) < 2:
                    continue
                step = max(1, len(cells) // 16)
                nodes = [
                    [round(-180.0 + (float(c[1]) + 0.5) * 360.0 / gw, 3),
                     round(90.0 - (float(c[0]) + 0.5) * 180.0 / gh, 3)]
                    for c in cells[::step] if isinstance(c, (list, tuple)) and len(c) >= 2
                ]
                if len(nodes) >= 2:
                    label = _clean_text(course.get("name") if isinstance(course, Mapping) else "") or f"{prefix} {idx}"
                    given = course.get("name") if isinstance(course, Mapping) else ""
                    features.append({"id": f"{kind}:{idx}", "kind": kind, "name": label,
                                     **_auto_name(given, f"{prefix} {{number}}", idx),
                                     "closed": False, "nodes": nodes})

    for t_key, kind, prefix in (("roads", "road", "Road"), ("sea_lanes", "sea_lane", "Sea lane")):
        for idx, row in enumerate((lore.get(t_key) or ())[:16], 1):
            if isinstance(row, Mapping) and isinstance(row.get("points"), list) and len(row["points"]) >= 2:
                nodes = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in row["points"]]
                features.append({
                    "id": f"{kind}:{row.get('id') or idx}",
                    "kind": kind,
                    "name": _clean_text(row.get("name") or f"{prefix} {idx}"),
                    **_auto_name(row.get("name"), f"{prefix} {{number}}", idx),
                    "closed": False,
                    "nodes": nodes,
                })

    return features, snap_guides, settlements, radius_km


def read_vectors(world_dir: str) -> Dict[str, Any]:
    """Return editable world vectors with saved author edits applied, metrics, and rebuild policy."""
    base_features, snap_guides, settlements, radius_km = _extract_world_vectors(world_dir)
    store = _load_saved_store(world_dir)
    edits_by_id = store["edits"]

    # Also build a (kind, lowercased name) index so author edits follow the place if IDs shift after rebuild.
    edits_by_place: Dict[Tuple[str, str], Mapping[str, Any]] = {}
    for _eid, ed in edits_by_id.items():
        if isinstance(ed, Mapping) and ed.get("name"):
            edits_by_place[(str(ed.get("kind") or ""), _clean_text(ed["name"]).casefold())] = ed

    out_features: List[Dict[str, Any]] = []
    matched_ids: set[str] = set()
    rebuild_reasons: List[str] = []

    for feat in base_features:
        fid = feat["id"]
        kind = feat["kind"]
        name = feat["name"]
        closed = bool(feat["closed"])
        override = edits_by_id.get(fid) or edits_by_place.get((kind, name.casefold()))
        edited = False
        nodes = feat["nodes"]
        if isinstance(override, Mapping) and isinstance(override.get("nodes"), list):
            nodes = override["nodes"]
            edited = True
            matched_ids.add(str(override.get("id") or fid))

        entry: Dict[str, Any] = {
            "id": fid,
            "kind": kind,
            "name": name,
            "closed": closed,
            "edited": edited,
            "nodes": nodes,
            "handles": bezier_handles(nodes, closed=closed),
            "needs_rebuild": bool(edited and kind in REBUILD_NEEDED_KINDS),
        }
        if feat.get("name_i18n"):
            entry["name_i18n"] = feat["name_i18n"]
        if closed:
            base_area = float(feat.get("base_area_km2") or spherical_polygon_area_km2(feat["nodes"], radius_km))
            new_area = spherical_polygon_area_km2(nodes, radius_km)
            base_pop = int(feat.get("base_population") or 0)
            new_pop = (
                _recalculate_population(nodes, base_area, new_area, base_pop, settlements)
                if kind in ("realm_border", "province_border")
                else 0
            )
            entry["original_area_km2"] = base_area
            entry["area_km2"] = new_area
            entry["area_delta_km2"] = round(new_area - base_area, 1)
            entry["original_population"] = base_pop
            entry["population"] = new_pop
            entry["population_delta"] = new_pop - base_pop
        else:
            entry["length_km"] = polyline_length_km(nodes, radius_km)

        if entry["needs_rebuild"]:
            msg = REBUILD_NEEDED_KINDS[kind]
            if msg not in rebuild_reasons:
                rebuild_reasons.append(msg)
        out_features.append(entry)

    # Preserve any saved author edits whose base feature wasn't in the default list (author-added or orphaned).
    for eid, ed in edits_by_id.items():
        if eid in matched_ids or not isinstance(ed, Mapping) or not isinstance(ed.get("nodes"), list):
            continue
        kind = str(ed.get("kind") or "road")
        closed = kind in CLOSED_KINDS
        nodes = ed["nodes"]
        entry = {
            "id": eid,
            "kind": kind,
            "name": _clean_text(ed.get("name") or eid),
            "closed": closed,
            "edited": True,
            "nodes": nodes,
            "handles": bezier_handles(nodes, closed=closed),
            "needs_rebuild": kind in REBUILD_NEEDED_KINDS,
        }
        if closed:
            area = spherical_polygon_area_km2(nodes, radius_km)
            entry["original_area_km2"] = area
            entry["area_km2"] = area
            entry["area_delta_km2"] = 0.0
            entry["original_population"] = 0
            entry["population"] = _recalculate_population(nodes, area, area, 0, settlements) if kind != "coast" else 0
            entry["population_delta"] = 0
        else:
            entry["length_km"] = polyline_length_km(nodes, radius_km)
        if entry["needs_rebuild"] and REBUILD_NEEDED_KINDS[kind] not in rebuild_reasons:
            rebuild_reasons.append(REBUILD_NEEDED_KINDS[kind])
        out_features.append(entry)

    # Update river snap guides with any edited river courses.
    edited_rivers = {f["id"]: f["nodes"] for f in out_features if f["kind"] == "river" and f["edited"]}
    for g in snap_guides:
        if g["id"] in edited_rivers:
            g["points"] = edited_rivers[g["id"]]

    return {
        "schema_version": SCHEMA_VERSION,
        "features": out_features,
        "snap_guides": snap_guides,
        "needs_rebuild": bool(rebuild_reasons),
        "rebuild_reasons": rebuild_reasons,
        "rebuild_notice": " ".join(rebuild_reasons) if rebuild_reasons else NO_REBUILD_NOTE,
        "revision": store["revision"],
        "can_undo": bool(store["history"]),
        "can_redo": bool(store["redo"]),
    }


@synchronized
def update_vectors(world_dir: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Save a vector edit (with optional river/crest snapping), undo, redo, or reset."""
    if not isinstance(payload, Mapping):
        raise ValueError("Vector edit payload must be an object.")
    action = str(payload.get("action") or "save").strip().lower()
    store = _load_saved_store(world_dir)

    store["revision"] += 1
    if action == "undo":
        if store["history"]:
            store["redo"].append(dict(store["edits"]))
            store["edits"] = dict(store["history"].pop())
            store["redo"] = store["redo"][-MAX_HISTORY:]
        atomic_write_json(os.path.join(world_dir, EDITS_FILE), store)
        return read_vectors(world_dir)

    if action == "redo":
        if store["redo"]:
            store["history"].append(dict(store["edits"]))
            store["edits"] = dict(store["redo"].pop())
            store["history"] = store["history"][-MAX_HISTORY:]
        atomic_write_json(os.path.join(world_dir, EDITS_FILE), store)
        return read_vectors(world_dir)

    if action == "reset":
        fid = _clean_text(payload.get("id"), 120)
        store["history"].append(dict(store["edits"]))
        store["redo"] = []
        if fid:
            store["edits"].pop(fid, None)
        else:
            store["edits"] = {}
        store["history"] = store["history"][-MAX_HISTORY:]
        atomic_write_json(os.path.join(world_dir, EDITS_FILE), store)
        return read_vectors(world_dir)

    if action != "save":
        raise ValueError("Unknown vector edit action.")

    fid = _clean_text(payload.get("id"), 120)
    kind = str(payload.get("kind") or "").strip().lower()
    if not fid or kind not in EDIT_KINDS:
        raise ValueError("Choose a valid border, coast, river, road or sea lane to edit.")
    closed = kind in CLOSED_KINDS
    nodes = _clean_nodes(payload.get("nodes"), closed=closed)
    name = _clean_text(payload.get("name") or fid, 120)

    # Optional server-side snapping for borders to rivers and mountain crests.
    snapped_events: List[Dict[str, Any]] = []
    if bool(payload.get("snap", False)) and kind in ("realm_border", "province_border"):
        threshold = float(payload.get("snap_threshold_deg") or 1.5)
        _feats, guides, _st, _rad = _extract_world_vectors(world_dir)
        snapped_nodes: List[List[float]] = []
        for idx, pt in enumerate(nodes):
            res = snap_point_to_guides(pt[0], pt[1], guides, threshold_deg=threshold)
            snapped_nodes.append([res["lon"], res["lat"]])
            if res["snapped"]:
                snapped_events.append({"node_index": idx, "kind": res["snap_kind"], "name": res["snap_name"]})
        nodes = snapped_nodes

    if len(store["edits"]) >= MAX_FEATURES and fid not in store["edits"]:
        raise ValueError(f"At most {MAX_FEATURES} vector edits can be saved.")

    store["history"].append(dict(store["edits"]))
    store["history"] = store["history"][-MAX_HISTORY:]
    store["redo"] = []
    store["edits"][fid] = {
        "id": fid,
        "kind": kind,
        "name": name,
        "nodes": nodes,
    }
    atomic_write_json(os.path.join(world_dir, EDITS_FILE), store)
    result = read_vectors(world_dir)
    result["snapped"] = snapped_events
    return result
