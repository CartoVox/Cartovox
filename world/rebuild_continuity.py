"""Conservative saved settlement and route correspondence, without positional-ID claims."""
from collections import Counter, defaultdict
import math
from pathlib import Path
from .manifest import read_json
from .planar_grid import Sheet, sheet_of

GROUPS = (("cradles", "C", "Capital"), ("secondary_centres", "s", "Regional centre"), ("towns", "t", "Town"))
MAX_NAME_MATCH_KM = 500


def _number(value):
    if isinstance(value, bool): return None
    try: result = float(value)
    except (TypeError, ValueError): return None
    return result if math.isfinite(result) else None


def metric_record(config, directory=None):
    """Persist the original world's measure for later identity decisions."""
    sheet = sheet_of(config)
    if sheet is not None:
        return {"sheet": {"width_km": sheet.width_km, "height_km": sheet.height_km, "wraps": sheet.wraps,
                          **({"wraps_y": False} if sheet.wraps != sheet.wraps_y else {})}}
    radius = _number(config.get("radius_km")) if isinstance(config, dict) else None
    record = {"radius_km": radius if radius and radius > 0 else None}
    if directory:
        from .disc_worlds import disc_of
        disc = disc_of(str(directory))
        if isinstance(disc, dict) and _number(disc.get("globe_radius_km")):
            record["disc"] = {key: disc[key] for key in
                              ("diameter_km", "rim_km", "globe_radius_km", "rim_deg", "face")
                              if key in disc}
    return record


def saved_metric(record):
    if "sheet" in record:
        sheet = record["sheet"]
        if isinstance(sheet, dict) and type(sheet.get("wraps")) is bool:
            width, height = _number(sheet.get("width_km")), _number(sheet.get("height_km"))
            if width and height and min(width, height) > 0:
                return Sheet(width, height, sheet["wraps"], sheet.get("wraps_y"))
        raise ValueError("Invalid saved sheet dimensions for the comparison")
    radius = _number(record.get("radius_km"))
    return radius if radius and radius > 0 else None


def _position(row, metric=None):
    lat, lon = _number(row.get("lat")), _number(row.get("lon"))
    if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180: return None
    if isinstance(metric, Sheet):
        if not metric.wraps:
            return round(lat, 6), round(lon, 6)
        lat = (lat + 90) % 180 - 90
    return (round(lat, 6), round((lon + 180) % 360 - 180, 6))


def _distance(a, b, radius):
    if not radius or a is None or b is None: return None
    if isinstance(radius, Sheet):
        return radius.km(*a, *b)
    p, q = math.radians(a[0]), math.radians(b[0])
    dlat, dlon = q-p, math.radians(b[1]-a[1])
    angle = 2 * math.asin(min(1, math.sqrt(math.sin(dlat/2)**2 + math.cos(p)*math.cos(q)*math.sin(dlon/2)**2)))
    return angle * radius


def _settlements(summary, groups, metric):
    names = summary.get("names")
    names = names.get("cities") if isinstance(names, dict) else {}
    names = names if isinstance(names, dict) else {}
    registry = summary.get("name_registry")
    records = registry.get("records") if isinstance(registry, dict) else []
    records = records if isinstance(records, list) else []
    # Canonical names are evidence for a possible match, never persistent identities.
    canonical = {str(row.get("feature_id")): row.get("canonical") for row in records
                 if isinstance(row, dict) and row.get("type") == "cities" and isinstance(row.get("canonical"), str)}
    result, invalid = [], 0
    for key, prefix, tier in groups:
        for i, row in enumerate(summary[key], 1):
            if not isinstance(row, dict): invalid += 1; continue
            identifier = f"{prefix}{i}"
            name = canonical.get(identifier) or names.get(identifier) or row.get("name")
            result.append({"id": identifier, "name": str(name or identifier), "named": bool(name),
                           "tier": tier, "position": _position(row, metric), "kind": row.get("kind"), "port": row.get("port")})
    return result, invalid


def _index(rows, key):
    result = defaultdict(list)
    for row in rows:
        value = key(row)
        if value is not None: result[value].append(row)
    return result


def _public_place(row):
    result = {key: row[key] for key in ("id", "name", "tier", "kind", "port")}
    result["position"] = list(row["position"]) if row["position"] is not None else None
    return result


def _places(old, new, radius):
    groups = [group for group in GROUPS if isinstance(old.get(group[0]), list) and isinstance(new.get(group[0]), list)]
    a, invalid_a = _settlements(old, groups, radius); b, invalid_b = _settlements(new, groups, radius)
    paired_a, paired_b, links, rows = set(), set(), {}, []
    for basis, key in [("Same location", lambda v: (v["tier"], v["position"]) if v["position"] else None),
                       ("Possible nearby name match", lambda v: (v["tier"], v["name"].casefold().strip()) if v["named"] else None)]:
        left, right = _index(a, key), _index(b, key)
        for value in sorted(left.keys() & right.keys()):
            if len(left[value]) != 1 or len(right[value]) != 1: continue
            x, y = left[value][0], right[value][0]
            if x["id"] in paired_a or y["id"] in paired_b: continue
            distance = _distance(x["position"], y["position"], radius)
            possible = basis.startswith("Possible")
            if possible and (distance is None or distance > MAX_NAME_MATCH_KM): continue
            changes = []
            if x["name"] != y["name"]: changes.append("Name changed")
            if x["position"] != y["position"]: changes.append("Location changed")
            for field, label in [("kind", "Settlement character"), ("port", "Port status")]:
                if x[field] != y[field]: changes.append(label + " changed")
            rows.append({"category": "settlement", "status": "possible" if possible else "changed" if changes else "unchanged",
                         "basis": basis, "before": _public_place(x), "after": _public_place(y),
                         "distance_km": round(distance, 3) if distance is not None else None, "changes": changes})
            paired_a.add(x["id"]); paired_b.add(y["id"]); links[x["id"]] = (y["id"], possible)
    for values, paired, side in [(a, paired_a, "before"), (b, paired_b, "after")]:
        for row in values:
            if row["id"] not in paired:
                rows.append({"category": "settlement", "status": "original_only" if side == "before" else "rebuilt_only",
                             "basis": "No unique location or nearby-name correspondence; this does not prove creation or removal.",
                             side: _public_place(row), "changes": [], "distance_km": None})
    return rows, links, [group[2] for group in GROUPS if group not in groups], invalid_a + invalid_b


def _geometry(feature, metric=None):
    geometry = feature.get("geometry") or {}
    if not isinstance(geometry, dict): return None
    kind, coordinates = geometry.get("type"), geometry.get("coordinates")
    if kind not in {"LineString", "MultiLineString"} or not isinstance(coordinates, list): return None
    lines = [coordinates] if kind == "LineString" else coordinates
    result = []
    for line in lines:
        if not isinstance(line, list) or len(line) < 2: return None
        points = []
        for point in line:
            if not isinstance(point, list) or len(point) != 2: return None
            pos = _position({"lon": point[0], "lat": point[1]}, metric)
            if pos is None: return None
            points.append(pos)
        points = tuple(points); result.append(min(points, points[::-1]))
    return tuple(sorted(result)) if result else None


def _routes(directory):
    data = read_json(str(Path(directory) / "world_features.geojson"), {}) or {}
    if not isinstance(data, dict) or not isinstance(data.get("features"), list): return None, 0
    metric = sheet_of(directory)
    rows, invalid = [], 0
    for i, feature in enumerate(data["features"]):
        if not isinstance(feature, dict): invalid += 1; continue
        props = feature.get("properties") or {}
        if not isinstance(props, dict) or props.get("type") not in {"Road", "Sea Lane"}: continue
        ends = props.get("endpoints")
        if not isinstance(ends, list) or len(ends) != 2 or any(not isinstance(end, str) or not end for end in ends):
            invalid += 1; continue
        rows.append({"id": str(props.get("id") or f"route_{i}"), "name": str(props.get("name") or props["type"]),
                     "tier": props["type"], "endpoints": ends, "route_class": props.get("route_class"),
                     "length_km": _number(props.get("length_km")), "geometry": _geometry(feature, metric)})
    return rows, invalid


def _public_route(row):
    from .rebuild_identity import digest
    return {**{key: value for key, value in row.items() if key != "geometry"}, "geometry_digest": digest(row["geometry"])}


def compare(before, after, old, new):
    config = read_json(str(Path(before) / "world_config.json"), {}) or {}
    measure = metric_record(config, before)
    rows, links, missing, invalid = _places(old, new, saved_metric(measure))
    a, bad_a = _routes(before); b, bad_b = _routes(after)
    route_available = a is not None and b is not None
    if route_available:
        def old_key(row):
            if any(end not in links for end in row["endpoints"]): return None
            return row["tier"], tuple(sorted(links[end][0] for end in row["endpoints"]))
        def new_key(row): return row["tier"], tuple(sorted(row["endpoints"]))
        left, right = _index(a, old_key), _index(b, new_key)
        matched_a, matched_b = set(), set()
        for key in sorted(left.keys() & right.keys()):
            if len(left[key]) != 1 or len(right[key]) != 1: continue
            x, y = left[key][0], right[key][0]
            possible = any(links[end][1] for end in x["endpoints"])
            changes = []
            if x["geometry"] is not None and y["geometry"] is not None and x["geometry"] != y["geometry"]: changes.append("Saved path changed")
            for field, label in [("name", "Name"), ("route_class", "Route class")]:
                if x[field] != y[field]: changes.append(label + " changed")
            delta = None if x["length_km"] is None or y["length_km"] is None else round(y["length_km"]-x["length_km"], 3)
            if delta is not None and abs(delta) >= .1: changes.append("Saved length changed")
            incomplete = x["geometry"] is None or y["geometry"] is None or delta is None
            rows.append({"category": "route", "status": "possible" if possible or incomplete else "changed" if changes else "unchanged",
                         "basis": "Matched endpoints" + (" (includes a possible settlement match)" if possible else "") + ("; path or length unavailable" if incomplete else ""),
                         "before": _public_route(x), "after": _public_route(y), "changes": changes,
                         "length_delta_km": round(delta, 3) if delta is not None else None})
            matched_a.add(id(x)); matched_b.add(id(y))
        for values, matched, side in [(a, matched_a, "before"), (b, matched_b, "after")]:
            for row in values:
                if id(row) not in matched:
                    rows.append({"category": "route", "status": "original_only" if side == "before" else "rebuilt_only",
                                 "basis": "Endpoints could not be uniquely paired, or no single route shares the matched endpoints.",
                                 side: _public_route(row), "changes": []})
    counts = dict(Counter(row["status"] for row in rows))
    from .rebuild_identity import enrich
    return enrich(before, {"rows": rows, "counts": counts, "missing_settlement_groups": missing,
            "routes_available": route_available, "invalid_records": invalid + bad_a + bad_b,
            **measure,
            "notice": "Generated IDs are list positions, not proof of identity. Same-location pairs use unique coordinates within a settlement tier (six decimals). Unique names within that tier are only possible matches within 500 km, measured on the original world. Duplicate or unmatched records are not automatically reconciled. Routes pair by matched endpoints and travel type, never route number. This review does not change canon or scene links."})
