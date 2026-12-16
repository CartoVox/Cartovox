"""Regional trade edits use the region's people, Gazetteer and local frame.

Only the author operations are durable. As with city names, the projection is
a view over a settled record. Disabling an edit restores the underlying data.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from threading import Lock
import math
import os
from functools import lru_cache


def frame_key(frame):
    return dict(width=frame.w, height=frame.h, lat0=frame.lat0, lon0=frame.lon0,
                cell_km=frame.cell_km, radius_km=frame.radius_km,
                x_min_km=frame.x_min_km, y_max_km=frame.y_max_km)


def local_sites(ground, result):
    sites = {}
    for town in result["final"]["towns"]:
        p = town["parcel"]
        if town["founded"] is None or town["ended"] is not None or p < 0:
            continue
        site = {"port": town["port"], "population": int(result["final"]["population"][p])}
        for label, field in (("height_m", "elevation"), ("temp_annual_c", "temp_annual"),
                             ("precip_mm", "precip_annual"), ("suitability", "suitability")):
            values = ground.site_fields.get(field)
            site[label] = float(values[p]) if values is not None and math.isfinite(values[p]) else None
        sites[town["id"]] = site
    return dict(frame=frame_key(ground.frame), sites=sites)


def project(run, edits):
    """Tag every operation before it leaves the private preview.

    A region cell may be smaller than one pixel on the parent. The region
    domain keeps it out of the parent civilization and route builders.
    """
    from .frames import LAEAFrame

    local = run.get("local")
    if not local:
        raise ValueError("Region frame required")
    frame = LAEAFrame(**local["frame"])
    for edit in edits:
        edit.update(domain="region", trade_region=run["region"], trade_frame=local["frame"])
        if not run["region"]:
            edit.update(domain="continent", trade_continent=run["geometry"]["scope"]["continent"])
        xy = []
        for lon, lat in edit.get("points", [[edit["lon"], edit["lat"]]]):
            u, v = frame.fractions(lat, lon)
            if not 0 <= u < 1 or not 0 <= v < 1:
                raise ValueError("Invalid region position")
            xy.append([float(u), float(v)])
        edit["local_path"] = xy
        if edit["action"] == "add":
            edit["site"] = local["sites"][edit["trade_town"]]


def _valid(edit):
    """An incomplete record in a shared world must not break the entire map."""
    if not isinstance(edit, dict) or not edit.get("enabled", True) or not edit.get("id"):
        return False
    if edit.get("domain") not in ("region", "continent") or edit.get("origin") != "trade":
        return False
    points = edit.get("local_path")
    if not isinstance(points, list) or any(
            not isinstance(p, list) or len(p) != 2 or
            not all(isinstance(v, (int, float)) and 0 <= v < 1 for v in p) for p in points):
        return False
    if edit.get("action") == "draw":
        if edit.get("feature_type") == "river_service":
            return (len(points) >= 2 and isinstance(edit.get("ends"), list)
                    and len(edit["ends"]) == 2 and all(isinstance(k, str) for k in edit["ends"]))
        return len(points) == 2 and edit.get("feature_type") in ("road", "sea_lane", "railway")
    site = edit.get("site")
    return (edit.get("action") == "add" and len(points) == 1
            and isinstance(edit.get("author_name"), str) and "lat" in edit and "lon" in edit
            and isinstance(site, dict) and isinstance(site.get("population"), int)
            and {"port", "height_m", "temp_annual_c", "precip_mm"} <= site.keys())


@lru_cache(maxsize=4)
def _edits(path, stamp):
    from .manifest import read_json
    data = read_json(path, {}) or {}
    return tuple(e for e in data.get("feature_removals") or () if _valid(e))


_views = OrderedDict()
_lock = Lock()


def view(folder, record):
    from .freshness import stat_stamp
    from .region_maps import plan_level, read_spec

    path = os.path.join(folder, "overrides.json")
    stamp = stat_stamp(path)
    if stamp in (("missing",), ("unreadable",)):
        return record
    key = (id(record), path, stamp)
    with _lock:
        cached = _views.get(key)
        if cached and cached[0] is record:
            return cached[1]
    scope = [record.get("region"), record.get("level")]
    edits = [op for op in _edits(path, stamp) if op.get("trade_region") == scope]
    if not edits:
        return record
    frame = plan_level(folder, read_spec(folder, scope[0]), scope[1])["steps"][-1].frame
    edits = [op for op in edits if op.get("trade_frame") == frame_key(frame)]
    if not edits:
        return record
    result = _apply(record, edits, frame)
    with _lock:
        _views[key] = (record, result)
        while len(_views) > 4:
            _views.popitem(last=False)
    return result


def _apply(record, edits, frame):
    from .region_peoples import _connected, _labels, _range
    work = record["work"]
    places, roads = list(record["places"]), list(record["roads"])
    counts = dict(record["measured"]["places_by_class"])

    def work_cell(x, y):
        return [int(y*work["height"]), int(x*work["width"])]

    def cell(x, y):
        return int(y*frame.h), int(x*frame.w)

    ids = {tuple(p["cell"]): p["id"] for p in places}
    for op in edits:
        if op["action"] != "add":
            continue
        at, = op["local_path"]
        loc = cell(*at)
        if loc in ids:
            continue
        ids[loc] = op["id"]
        counts["town"] = counts.get("town", 0)+1
        places.append({**op["site"], "id": op["id"], "name": op["author_name"],
                       "at": at, "lat": op["lat"], "lon": op["lon"], "cell": list(loc),
                       "work_cell": work_cell(*at), "class": "town", "rank": counts["town"],
                       "from_world": False, "drawn": True, "roads": 0, "realm": record.get("ruler"),
                       "division": None, "naming": {}, "lives_by": [], "features": [], "lore": "",
                       "trade_role": op.get("trade_role"), "actions": ["plan_settlement", "write_scene"]})
    lengths = dict(record["measured"]["roads_km"])
    for op in edits:
        if op["action"] != "draw":
            continue
        line = op["local_path"]
        length = sum(math.hypot((a[0]-b[0])*frame.w, (a[1]-b[1])*frame.h)
                     for a, b in zip(line, line[1:]))*frame.cell_km
        ends = op["ends"] if op["feature_type"] == "river_service" else [ids.get(cell(*p), "") for p in line]
        rank = "main_road" if op["feature_type"] == "railway" else "road"
        roads.append(dict(id=op["id"], rank=rank, kind=op["feature_type"], length_km=round(length, 2),
                          endpoints=ends, path=line,
                          work_path=[work_cell(*p) for p in line]))
        lengths[rank] = round(lengths.get(rank, 0)+length, 2)
    joined = Counter(k for road in roads[len(record["roads"]):] for k in road["endpoints"] if k)
    places = [{**p, "roads": p["roads"]+joined[p["id"]]} if p["id"] in joined else p for p in places]
    ranges = dict(record["measured"]["population_by_class"])
    if counts.get("town"):
        ranges["town"] = _range([p["population"] for p in places if p["class"] == "town"])
    connected = _connected(len(places), [r for r in roads if all(r["endpoints"])], places)
    result = {**record, "places": places, "roads": roads,
              "measured": {**record["measured"], "roads_km": lengths, "places_by_class": counts,
                           "population_by_class": ranges, "connected": connected}}
    result["labels"] = _labels(result)
    return result


def continent_edits(folder, number, frame):
    from .freshness import stat_stamp
    path = os.path.join(folder, "overrides.json")
    stamp = stat_stamp(path)
    if len(stamp) == 1:
        return ()
    return tuple(op for op in _edits(path, stamp) if op.get("trade_continent") == number
                 and op.get("trade_frame") == frame_key(frame))


def continent_towns(folder, number, frame):
    for op in continent_edits(folder, number, frame):
        if op["action"] == "add":
            at, = op["local_path"]
            yield dict(id=op["id"], name=op["author_name"], at=at, lon=op["lon"], lat=op["lat"],
                       cell=[int(at[1]*frame.h), int(at[0]*frame.w)], port=op["site"]["port"],
                       size=op["site"]["population"]/1e6, category="settlements", realm=None,
                       actions=["plan_settlement", "write_scene"], **{"class": "town"})


def continent_routes(folder, number, record):
    from .continents import map_frame
    if not os.path.isfile(os.path.join(folder, "overrides.json")):
        return record
    frame = map_frame(folder, number).frame
    extra = []
    for op in continent_edits(folder, number, frame):
        if op["action"] == "draw":
            kind = op["feature_type"]
            extra.append(dict(id=op["id"], category=kind+"s", kind=kind, name=op["feature_name"],
                              piece=0, rank=op.get("road_class", "spur"), endpoints=op["ends"],
                              path=op["local_path"]))
    return {**record, "routes": record["routes"]+extra} if extra else record


def continent_people(folder, number, frame):
    from .continent_peoples import read
    record = read(folder, number, build_missing=False) or {}
    return dict(places=list(continent_towns(folder, number, frame)),
                roads=[dict(row, kind=row["category"].removesuffix("s")) for row in record.get("routes", [])])
