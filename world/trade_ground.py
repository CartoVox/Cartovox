"""Read-only trade survey on the saved map in its native frame."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np

from . import history_ground as hg, history_wild, region_peoples
from .decision_maps import season_weights_for
from . import trade_geometry as tg, trade_map
from .manager import saved_world_seed
from .manifest import read_json
from .planar_grid import Sheet, measuring, sheet_of
from .tongues import specs_from_world_dir
from .trade_exchange import Links

DEPOSITS = (("canopy",), ("resource_iron", "resource_copper", "resource_banded_iron"),
            ("resource_coal", "resource_hydrocarbons"), ("resource_precious", "resource_diamonds"))
MODES = ("", "road", "sea_lane", "railway", "river_service")


def admit(shape):
    if (len(shape) != 2 or min(shape) <= 0 or max(shape) > 16384
            or math.prod(shape) > 16384*8192):
        raise ValueError("Choose a smaller built region for trade")


def geographic(frame, lon, lat):
    """Frame degrees are private to the political model. Return map [lon, lat]."""
    if frame is not None:
        lat, lon = frame.lonlat_at((lon+180)/360, (90-lat)/180)
    return [float(lon), float(lat)]


def _local(frame, summary, people):
    # Preserve parent identities even after filtering the positional C/s/t lists.
    keys = {}
    names = summary.get("names", {}).get("cities", {})
    local = {p["id"]: p for p in people["places"] if p.get("from_world")}
    for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        members = []
        for i, row in enumerate(summary.get(key) or [], 1):
            fid = f"{prefix}{i}"
            fx, fy = (local[fid]["at"] if fid in local
                      else frame.fractions(row["lat"], row["lon"]))
            if 0 <= fx < 1 and 0 <= fy < 1:
                members.append(dict(row, row=int(fy*frame.h), col=int(fx*frame.w),
                                    lon=360*fx-180, lat=90-180*fy, name=names.get(fid, fid)))
                keys[f"{prefix}{len(members)}"] = fid
        summary[key] = members
    summary.setdefault("names", {})["cities"] = {}
    towns = summary["towns"]
    retained = set(keys.values())
    for place in sorted(people["places"], key=lambda r: r["id"]):
        fx, fy = place["at"]
        if 0 <= fx < 1 and 0 <= fy < 1 and place["id"] not in retained:
            towns.append(dict(place, row=int(fy*frame.h), col=int(fx*frame.w),
                              lon=360*fx-180, lat=90-180*fy))
            keys[f"t{len(towns)}"] = place["id"]
    categories = {"railway": "railways", "sea_lane": "sea_lanes", "river_service": "river_services"}
    local_id = {parent: local for local, parent in keys.items()}
    routes = [dict(id=road["id"], category=categories.get(road.get("kind"), "roads"), name=road.get("name"),
                   endpoints=[local_id.get(k, k) for k in road.get("endpoints", [])], evidence_source="region",
                   segments=[[[360*x-180, 90-180*y] for x, y in road["path"]]])
              for road in people.get("roads", []) if road.get("path")]
    return keys, routes


def _sample(source, shape, summary, stop, *, regional=False):
    # NPZ members are decoded individually by FieldSource. Keep just the masks
    # needed to check proposed paths at native resolution. Never hold a stack
    # of full-sized fields. The analysis grid samples settlement cells first.
    from .history_engine import Stopped
    h, w = shape
    step = max(1, math.ceil(max(h, w)/512))
    H, W = math.ceil(h/step), math.ceil(w/step)
    rows = ((np.arange(H)+.5)*h/H).astype(int)
    cols = ((np.arange(W)+.5)*w/W).astype(int)
    rr, cc = [v.copy() for v in np.broadcast_arrays(rows[:, None], cols)]
    taken = set()
    for key in ("cradles", "secondary_centres", "towns"):
        for row in summary.get(key) or []:
            r, c = int(row["row"]), int(row["col"])
            if not (0 <= r < h and 0 <= c < w):
                raise ValueError("Settlement outside trade grid")
            i, j = r*H//h, c*W//w
            row.update(row=i, col=j)
            if (i, j) not in taken:
                rr[i, j], cc[i, j] = r, c
                taken.add((i, j))
    wanted = set(hg.HISTORY_FIELDS).union(*DEPOSITS)
    if regional:
        # Closer maps refine annual rainfall independently. A wet valley
        # can have four zero samples from its dry parent cell. In that
        # case use History's suitability fallback across the local frame.
        wanted.add("temp_annual")
    arrays, native = trade_map.sample(source, wanted, rr, cc, stop)
    if regional:
        seasons = sorted(k for k in arrays if k.endswith("_precip_raw"))
        if len(seasons) != 4 or np.any((arrays["precip_annual"] > 0) & (np.maximum.reduce([arrays[k] for k in seasons]) <= 0)):
            for key in seasons:
                del arrays[key]
    return arrays, native, rr, cc


def _resources(arrays, g):
    mask = g.labels >= 0
    labels = g.labels[mask]
    size = np.bincount(labels, minlength=g.count)
    out = []
    for names in DEPOSITS:
        potential = np.zeros(len(labels))
        for key in names:
            if key in arrays:
                np.maximum(potential, arrays[key][mask], out=potential)
        out.append(np.bincount(labels, np.clip(potential, 0, 1), g.count)/size)
    return np.asarray(out)


def _governments(lore):
    """Authored government designs by realm id. An unreadable one counts as none."""
    from .government import normalise
    out = {}
    for row in lore.get("realms") or []:
        if isinstance(row, dict) and row.get("id") and row.get("government") is not None:
            try:
                design = normalise(row["government"])
            except (TypeError, ValueError):
                continue
            if design:
                out[str(row["id"])] = design
    return out


def _corridors(g, native, graph, sites):
    """New corridors must stay on dry ground or cross one continuous sea."""
    lon, lat = g.seed_lonlat
    geo = native.geo
    h, w = geo.h, geo.w
    x, y = (lon+180)*w/360, (90-lat)*h/180
    recorded = {}
    for route in g.recorded_routes:
        for a, b in zip(route["parcels"], route["parcels"][1:]):
            pair = min(a, b), max(a, b)
            if a != b:
                recorded[pair] = max(recorded.get(pair, 0), MODES.index(route["kind"]))

    def trace(a, b):
        dx, dy = x[b]-x[a], y[b]-y[a]
        if geo.wraps_y:
            dy = (dy+h/2) % h-h/2
        if geo.wraps_x:
            dx = (dx+w/2) % w-w/2
        t = np.linspace(0, 1, 1+math.ceil(2*max(abs(dx), abs(dy))))
        return (y[a]+t*dy).astype(int) % h, (x[a]+t*dx).astype(int) % w

    pairs = set(recorded)
    for a, b in sorted(trade_map.contacts(g, graph)):
        if (a, b) in recorded:
            continue
        path = trace(a, b)
        if native.at("land", *path).all() and not native.at("lake", *path).any():
            if native.verified([(y[i]-.5, x[i]-.5) for i in (a, b)], "land"):
                pairs.add((a, b))
    water = {pair for pair, mode in recorded.items() if mode == 2}
    ports = np.flatnonzero(g.port)
    for a in ports:
        distance = geo.distance_km(y[a]-.5, x[a]-.5, y[ports]-.5, x[ports]-.5)
        for b in ports[np.argsort(distance, kind="stable")[1:7]]:
            pair = min(a, b), max(a, b)
            if a == b or pair in pairs:
                continue
            path = trace(a, b)
            wet = np.flatnonzero(~native.at("land", *path))
            if (wet.size and wet[0] <= 6 and wet[-1] >= len(path[0])-7
                    and wet.size == wet[-1]-wet[0]+1 and not native.at("lake", *path).any()
                    and native.verified([(path[0][i], path[1][i]) for i in (wet[0], wet[-1])], "water")
                    and native.verified([(y[i]-.5, x[i]-.5) for i in (a, b)], "any")):
                pairs.add(pair)
                water.add(pair)
    from .trade_rivers import services
    rivers = services(g, native, sites, recorded)
    pairs = sorted(pairs | rivers.keys())
    g.courses = {str(i): rivers[pair] for i, pair in enumerate(pairs) if pair in rivers}
    a, b = np.asarray(pairs, int).reshape(-1, 2).T
    km = geo.distance_km(y[a]-.5, x[a]-.5, y[b]-.5, x[b]-.5)
    for key, course in g.courses.items():
        km[int(key)] = course["length_km"]
    grade = np.abs(g.elevation[a]-g.elevation[b])/(1000*np.maximum(km, 1))
    links = Links(pairs, km, np.array([recorded.get(p, 0) for p in pairs], int),
                 np.array([p in water for p in pairs], bool), grade, g.river[a] | g.river[b])
    links.service |= np.array([p in rivers for p in pairs], bool)
    links.sea &= ~links.service
    links.river |= links.service
    return links


def survey(folder, region=None, stop=None, scope=None):
    scope = dict(scope or {})
    if region:
        scope.update(region=region[0], level=region[1])
    geo = tg.open_geometry(str(folder), scope)
    folder = geo.world_dir
    frame = None
    sheet = sheet_of(folder)
    shape = (geo.h, geo.w)
    admit(shape)
    keys = {}
    summary = read_json(str(Path(folder)/"world_summary.json"), {})
    lore = read_json(str(Path(folder)/"world_lore.json"), {})
    planet = summary["planet"]
    seed = saved_world_seed(folder)
    if seed is None:
        seed = planet["seed"]
    if geo.kind in ("region", "continent"):
        frame = geo.frame
        sheet = Sheet(frame.w*frame.cell_km, frame.h*frame.cell_km)
        if region:
            people = region_peoples.read(folder, *region, build_missing=False)
        else:
            from .trade_regions import continent_people
            people = continent_people(folder, scope["continent"], frame)
        keys, routes = _local(frame, summary, people)
    else:
        routes = hg.history_routes(folder, summary=summary, shape=shape, radius_km=planet["radius_km"])
    if stop and stop():
        from .history_engine import Stopped
        raise Stopped("Trade survey cancelled")
    sites = tg.world_sites(folder)
    graph = trade_map.graph_for(geo, scope, sites)
    arrays, native, rr, cc = _sample(geo, shape, summary, stop, regional=bool(frame))
    world = dict(seed=seed, summary=summary, lore=lore, arrays=arrays,
                 routes=sorted(routes, key=lambda row: json.dumps(row, sort_keys=True)),
                 growing_season_weights=season_weights_for(folder).tolist(),
                 tongue_specs=specs_from_world_dir(folder))
    with measuring(sheet):
        g = hg.build_ground(world, int(seed))
        if not any(np.any(g.initial_owner == realm["value"]) for realm in g.realms):
            raise ValueError("No saved realm in this area")
        for town in g.settlements:
            town["id"] = keys.get(town["id"], town["id"])
        history_wild.measure(world, g)
        # Return from sampled parcel seeds to their precise source positions.
        lon, lat = g.seed_lonlat
        h, w = g.shape
        ij = ((90-lat)*h/180).astype(int), ((lon+180)*w/360).astype(int)
        g.seed_lonlat = (cc[ij]+.5)*360/shape[1]-180, 90-(rr[ij]+.5)*180/shape[0]
        from .feature_edits import MIN_AUTHOR_SUITABILITY
        # Use exact sampled cell scores rather than parcel means. A parcel
        # can have fertile ground and a seed on a barren mountain.
        g.can_found = (arrays["suitability"][ij] >= MIN_AUTHOR_SUITABILITY
                       if "suitability" in arrays else np.zeros(g.count, bool))
        if frame is not None:
            g.site_fields = {key: arrays[key][ij] for key in
                             ("elevation", "temp_annual", "precip_annual", "suitability") if key in arrays}
        g.deposits = _resources(arrays, g)
        g.governments = _governments(lore)
        g.links = _corridors(g, native, graph, sites)
        from .trade_features import promotions
        g.promotions = promotions(folder, routes, g) if frame is None else {}
        g.geometry = dict(kind=geo.kind, scope=scope, digest=graph.digest)
    digest = hashlib.sha256(g.fingerprint.encode())
    digest.update(json.dumps([g.geometry, shape, keys, g.courses, g.governments], sort_keys=True).encode())
    for a in (g.deposits, *g.seed_lonlat, g.links.a, g.links.b, g.links.km, g.links.recorded):
        digest.update(a.tobytes())
    g.fingerprint = digest.hexdigest()
    g.frame, g.sheet, g.native_shape = frame, sheet, shape
    g.seed, g.specs = int(seed), world["tongue_specs"]
    return g
