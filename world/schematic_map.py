"""A world's routes drawn as a transit diagram: lines at 0, 45 and 90 degrees.

The schematic map is the network the world already saved
(transport_source.json: its roads, sea lanes and railways, the places each
joins), or the trade those routes carry (the markets' cheapest ways,
world/trade_flows.py), or the ley lines between the places of power
(world/fantasy.py), redrawn the way an underground map is drawn: every
place a station, every route a coloured line between two of them, and every
line straightened to one of the eight compass directions.

Geography is kept, roughly: each station starts where its place stands and
is held there by a weak spring while the lines are straightened, so the
north of the network stays north and a coast stays a coast. The topology is
kept exactly: a line joins the two stations its route joins and no other,
and a line no straightening can make octilinear is drawn with one bend, a
diagonal and a straight leg, so every segment on the sheet runs at a
multiple of 45 degrees. Stations snap to a lattice; two never share a point.

Interchanges (places served by two kinds of line, or by three or more
routes, and every capital) are drawn as rings and always named; the other
stations as dots, named where there is room. Each line carries its travel
time: on a road at the chosen party's pace on a made road, on a railway at
its line's pace, at sea at a sailing ship's (world/travel_settings.py).

Nothing is saved: the sheet is drawn on request from the saved world and
written as SVG or vector PDF through the vector map's own writers
(world/vector_map.py), so names stay live text.
"""
from __future__ import annotations

import math
import os
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .manifest import read_json
from .vector_map import (INK, PAPER_MM, PT_PER_MM, Label, Layer, Lines, Mark, VectorMap,
                         to_pdf, to_svg)
from .windows_safe import replace_file

FORMATS = ("svg", "pdf")
#: Which network the sheet draws.
NETWORKS = ("all", "roads", "railways", "sea_lanes", "river_services", "trade", "ley", "city_streets")
NETWORK_LABELS = {"all": "Roads, railways and sea lanes", "roads": "Roads",
                  "railways": "Railways", "sea_lanes": "Sea lanes",
                  "river_services": "River services",
                  "trade": "Trade routes", "ley": "Ley lines",
                  "city_streets": "City arterial streets"}
#: Every station, or only the interchanges and the ends of lines (a run of
#: stations between two is folded into one line with their count).
STATIONS = ("all", "hubs")
#: Whose pace a road's time is given at (world/travel_settings.MODES).
PACES = ("foot", "horse", "wagon", "courier")
SIZES = ("a4", "a3", "a2")
DEFAULT_SIZE = "a3"

#: Line colours, by what the line is: the bright, flat inks of a transit map.
ROAD_COLOURS = {"trunk": "#00782a", "royal": "#00782a", "spur": "#e1a100", "cart": "#e1a100",
                "pass": "#b36305", "causeway": "#b36305", "track": "#9b8f7f",
                "footpath": "#9b8f7f", "old": "#9b8f7f"}
RAIL_COLOURS = {"mainline": "#dc241f", "branch": "#9b0056"}
SEA_COLOUR = "#0098d4"
RIVER_SERVICE_COLOUR = "#135d6e"
LEY_COLOUR = "#7c3aed"
TRADE_COLOURS = {"road": "#b36305", "railway": "#dc241f", "sea_lane": "#0098d4",
                 "river_service": "#135d6e"}
CITY_STREET_COLOURS = {"city_high": "#dc241f", "city_avenue": "#00782a",
                       "city_bridge": "#0098d4", "city_street": "#e1a100"}
CITY_STREET_LABELS = {"city_high": "High street", "city_avenue": "Avenue / ring road",
                      "city_bridge": "Bridge", "city_street": "Connector street"}
#: Drawing order and key order of the kinds of line.
KIND_ORDER = {"street": 0, "railway": 0, "road": 1, "river_service": 2, "sea_lane": 3, "ley": 4}

#: The lattice: the median line is this many lattice steps long before
#: straightening, and no line is shorter than MIN_STEPS.
MEDIAN_STEPS = 4.0
MIN_STEPS = 2.0
ITERATIONS = 360
#: How strongly each station is held to where its place stands.
GEOGRAPHY_PULL = 0.03
#: Stations closer than this many steps push apart while the lines settle.
SPACING = 2.0
#: Lattice steps kept clear round each separate network (an island's roads).
PACKING_GAP = 3
BACKGROUND = "#ffffff"
#: The size of the buckets the room taken on the sheet is kept in, in points.
BUCKET_PT = 24.0
HUB_INK = "#1c1c1c"


# ---------------------------------------------------------------------------
# The network
# ---------------------------------------------------------------------------

def _clean(options: Mapping[str, Any]) -> Dict[str, str]:
    def pick(name: str, allowed: Sequence[str], default: str) -> str:
        value = str(options.get(name) or default).strip().lower().replace("-", "_")
        if value not in allowed:
            raise ValueError(f"Unknown schematic map {name}: {value}")
        return value
    scope = str(options.get("scope") or "world").strip()
    if scope.startswith("city:"):
        from .city_document import PLACE_ID
        if not PLACE_ID.fullmatch(scope[5:]):
            raise ValueError(f"Unknown schematic map area: {scope}")
    elif scope != "world" and not (scope.startswith("L") and scope[1:].isdigit()):
        raise ValueError(f"Unknown schematic map area: {scope}")
    return {"fmt": pick("fmt", FORMATS, "svg"), "network": pick("network", NETWORKS, "all"),
            "stations": pick("stations", STATIONS, "hubs"), "pace": pick("pace", PACES, "horse"),
            "size": pick("size", SIZES, DEFAULT_SIZE), "scope": scope}


class _World:
    """What the sheet reads from a saved world, once."""

    def __init__(self, world_dir: str):
        from .transport_facts import read_transport_source, saved_grid
        self.dir = world_dir
        self.summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        self.config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        self.source = read_transport_source(world_dir)
        if self.source is None:
            raise FileNotFoundError("This world has no saved routes to draw")
        self.grid = saved_grid(self.source)
        self.h, self.w = int(self.grid.h), int(self.grid.w)
        self.plane = bool(getattr(self.grid, "plane", False))
        self.settlement = self.source["settlement"]
        names = self.summary.get("names") or {}
        self.cities = dict((self.source.get("names") or {}).get("cities") or {})
        self.cities.update({str(key): str(value) for key, value in (names.get("cities") or {}).items()
                            if isinstance(value, str) and value.strip()})
        self.continents = {str(key): str(value) for key, value in (names.get("continents") or {}).items()}
        self.world_name = str(names.get("world") or self.config.get("world_name") or "").strip()
        self.places = {str(role): (int(cell[0]), int(cell[1]))
                       for role, cell in (self.settlement.get("route_places") or {}).items()
                       if isinstance(cell, (list, tuple)) and len(cell) == 2}
        self._landmass = None

    def landmass(self) -> Optional[np.ndarray]:
        if self._landmass is None:
            path = os.path.join(self.dir, "world_data.npz")
            try:
                with np.load(path, allow_pickle=False) as saved:
                    if "landmass_id" in saved.files:
                        self._landmass = np.asarray(saved["landmass_id"])
            except (OSError, ValueError):
                self._landmass = None
        return self._landmass

    def landmass_of(self, cell: Tuple[float, float]) -> Optional[int]:
        """The landmass a cell is on, or the nearest one within two cells (a
        port's centre may sit on a shore cell the mask calls sea)."""
        field = self.landmass()
        if field is None:
            return None
        row, col = int(round(cell[0])), int(round(cell[1]))
        for reach in range(3):
            found = field[max(0, row - reach):row + reach + 1,
                          [(col + d) % self.w for d in range(-reach, reach + 1)]]
            found = found[found > 0]
            if found.size:
                values, counts = np.unique(found, return_counts=True)
                return int(values[np.argmax(counts)])
        return None

    def latlon(self, cell: Tuple[float, float]) -> Tuple[float, float]:
        row, col = float(cell[0]), float(cell[1])
        return (90.0 - (row + 0.5) * 180.0 / self.h, -180.0 + (col + 0.5) * 360.0 / self.w)


def _station(world: _World, role: str, cell: Tuple[float, float], *, name: Optional[str] = None,
             major: Optional[bool] = None) -> Dict[str, Any]:
    lat, lon = world.latlon(cell)
    return {"id": role, "name": name or world.cities.get(role) or role, "cell": cell,
            "lat": lat, "lon": lon,
            "major": bool(role[:1] in ("C", "s") if major is None else major),
            "capital": role[:1] == "C"}


def _nearest_place(world: _World, cell: Sequence[float]) -> Optional[str]:
    """The place a drawn route's open end stops at, within three cells."""
    best = None
    for role, (row, col) in world.places.items():
        dx = abs(col - float(cell[1]))
        dx = min(dx, world.w - dx)
        distance = (row - float(cell[0])) ** 2 + dx ** 2
        if distance <= 9 and (best is None or distance < best[0]):
            best = (distance, role)
    return best[1] if best else None


def _route_rows(world: _World) -> List[Dict[str, Any]]:
    """Every saved route that joins two places, with its kind, class and length."""
    from .feature_routes import ROUTE_LISTS
    from .measurements import route_length_km
    from .route_kinds import kinds_of, rail_kind
    settlement = world.settlement
    road_kinds = kinds_of(list(settlement.get("road_class") or []), settlement.get("road_kind"))
    rail_kinds = [rail_kind(value) for value in settlement.get("railway_class") or []]
    rows = []
    for kind, path_key, role_key, _drawn_key, name_key in ROUTE_LISTS:
        ends = list(settlement.get(role_key) or [])
        names = list(settlement.get(name_key) or [])
        for index, path in enumerate(settlement.get(path_key) or []):
            points = np.asarray(path, dtype=float).reshape(-1, 2)
            if len(points) < 2:
                continue
            pair = ends[index] if index < len(ends) and isinstance(ends[index], (list, tuple)) else []
            pair = [str(value) if value else "" for value in pair] + ["", ""]
            first = pair[0] if pair[0] in world.places else _nearest_place(world, points[0])
            last = pair[1] if pair[1] in world.places else _nearest_place(world, points[-1])
            if not first or not last or first == last:
                continue
            if kind == "road":
                line = road_kinds[index] if index < len(road_kinds) else "spur"
            elif kind == "railway":
                line = rail_kinds[index] if index < len(rail_kinds) else "mainline"
            elif kind == "river_service":
                line = "river_service"
            else:
                line = "sea_lane"
            rows.append({"id": f"{kind}_{index + 1}", "kind": kind, "class": line, "pace_class": line,
                         "a": first, "b": last, "km": float(route_length_km(world.grid, points)),
                         "name": (names[index] if index < len(names) else None) or None})
    return rows


def _travel_days(kind: str, line: str, km: float, pace: str) -> float:
    from .route_kinds import RAIL_SPEED_KM_DAY
    from .travel_settings import MODES
    if kind == "railway":
        return km / RAIL_SPEED_KM_DAY.get(line, RAIL_SPEED_KM_DAY["mainline"])
    if kind == "river_service":
        from .river_service import RIVER_SERVICE_SPEED_KM_DAY
        return km / RIVER_SERVICE_SPEED_KM_DAY["still"]
    if kind == "sea_lane":
        return km / MODES["ship"]["speed_km_day"]
    mode = MODES[pace]
    return km / (mode["speed_km_day"] / max(mode["road"], 0.1))


def _trade_counts(world: _World) -> Dict[str, int]:
    """How many goods the markets bring along each route (by route id)."""
    lore = read_json(os.path.join(world.dir, "world_lore.json"), {}) or {}
    counts: Dict[str, int] = {}
    for market in lore.get("markets") or []:
        if not isinstance(market, Mapping):
            continue
        for price in (market.get("prices") or {}).values():
            if not isinstance(price, Mapping) or price.get("price") is None:
                continue
            for route in set(price.get("path_ids") or []):
                counts[str(route)] = counts.get(str(route), 0) + 1
    return counts


def _ley_network(world: _World) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """The ley lines between the places of power, as the impossible layer
    joins them (world/fantasy.py ``_leylines``): the shortest tree over the
    places, without a line between places of different themes or longer than
    the world's ley-line reach."""
    from .config import CONFIG
    sites = [row for row in world.summary.get("places_of_power") or []
             if isinstance(row, Mapping) and row.get("lat") is not None and row.get("lon") is not None]
    stations: Dict[str, Dict[str, Any]] = {}
    for index, row in enumerate(sites):
        lat, lon = float(row["lat"]), float(row["lon"])
        cell = ((90.0 - lat) * world.h / 180.0 - 0.5, (lon + 180.0) * world.w / 360.0 - 0.5)
        role = f"p{index + 1}"
        stations[role] = _station(world, role, cell, name=str(row.get("name") or role), major=True)
        stations[role]["theme"] = row.get("theme")
    roles = list(stations)
    if len(roles) < 2:
        return stations, []
    reach = float(world.config.get("leyline_max_km") or CONFIG.leyline_max_km)
    radius = float(world.grid.radius_km)
    xyz = np.array([[math.cos(math.radians(s["lat"])) * math.cos(math.radians(s["lon"])),
                     math.cos(math.radians(s["lat"])) * math.sin(math.radians(s["lon"])),
                     math.sin(math.radians(s["lat"]))] for s in stations.values()])
    distance = np.arccos(np.clip(xyz @ xyz.T, -1.0, 1.0)) * radius
    np.fill_diagonal(distance, np.inf)
    inside, outside, edges = [0], list(range(1, len(roles))), []
    while outside:
        _d, a, b = min((distance[a, b], a, b) for a in inside for b in outside)
        edges.append((a, b))
        inside.append(b)
        outside.remove(b)
    lines = []
    for a, b in edges:
        themes = stations[roles[a]].get("theme"), stations[roles[b]].get("theme")
        if (themes[0] and themes[1] and themes[0] != themes[1]) or distance[a, b] > reach:
            continue
        lines.append({"id": f"ley_{len(lines) + 1}", "kind": "ley", "class": "ley",
                      "a": roles[a], "b": roles[b], "km": float(distance[a, b]), "name": None})
    return stations, lines


def city_scopes(world_dir: str) -> List[Dict[str, Any]]:
    """Saved world cities that carry an arterial street graph."""
    from . import city_document as documents
    rows: List[Dict[str, Any]] = []
    root = documents.world_root(world_dir)
    if not root.is_dir() or root.is_symlink():
        return rows
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.is_symlink() or not documents.PLACE_ID.fullmatch(entry.name):
            continue
        try:
            header = documents.read_header(entry)
        except (OSError, ValueError):
            continue
        edges = ((header.get("plan") or {}).get("arterials") or {}).get("edges") or []
        valid = [e for e in edges if isinstance(e, Mapping)
                 and isinstance(e.get("points"), list) and len(e["points"]) >= 2]
        if not valid:
            continue
        rows.append({
            "id": f"city:{entry.name}",
            "place_id": entry.name,
            "name": str(header.get("name") or entry.name),
            "streets": len(valid),
        })
    rows.sort(key=lambda item: (-item["streets"], item["name"].lower(), item["id"]))
    return rows


def _city_arterial_network(world_dir: str, place_id: str, *, stations: str = "hubs",
                           pace: str = "foot") -> Dict[str, Any]:
    """Build a schematic station-and-line network from a saved world city's arterial street graph."""
    from . import city_document as documents
    from . import city_world
    folder = city_world.city_folder(world_dir, place_id)
    if folder is None or not (folder / "city.json").is_file():
        raise FileNotFoundError("That saved city was not found in this world")
    header = documents.read_header(folder)
    names_map = city_world._names(folder)
    plan_data = header.get("plan") or {}
    arterials = plan_data.get("arterials") or {}
    raw_edges = [e for e in (arterials.get("edges") or [])
                 if isinstance(e, Mapping) and isinstance(e.get("points"), list) and len(e["points"]) >= 2]
    non_outline = [e for e in raw_edges if e.get("kind") != "outline"]
    chosen_edges = non_outline if non_outline else raw_edges

    city_name = str(header.get("name") or place_id).strip()
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    world_name = str((summary.get("names") or {}).get("world") or config.get("world_name") or "").strip()

    if not chosen_edges:
        return {"stations": {}, "lines": [], "network": "city_streets", "scope": f"city:{place_id}",
                "scope_name": city_name, "world_name": world_name, "city_name": city_name,
                "pace": pace, "plane": True}

    # Collect named reference points (gates, squares, bridges, arterial nodes, districts).
    landmarks: List[Tuple[float, float, str, bool, bool]] = []
    for index, gate in enumerate(plan_data.get("gates") or []):
        if not isinstance(gate, Mapping):
            continue
        pt = gate.get("point") or gate.get("pos")
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            gid = str(gate.get("id") or "")
            gname = names_map.get(gid) or str(gate.get("name") or f"Gate {index + 1}")
            landmarks.append((float(pt[0]), float(pt[1]), gname, True, False))
    for index, sq in enumerate(plan_data.get("squares") or []):
        if not isinstance(sq, Mapping):
            continue
        pt = sq.get("point") or sq.get("centre") or sq.get("center")
        if not (isinstance(pt, (list, tuple)) and len(pt) >= 2):
            poly = sq.get("polygon") or sq.get("ring")
            if isinstance(poly, list) and poly:
                pt = [sum(float(p[0]) for p in poly) / len(poly),
                      sum(float(p[1]) for p in poly) / len(poly)]
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            sid = str(sq.get("id") or "")
            sname = names_map.get(sid) or str(sq.get("name") or f"Square {index + 1}")
            landmarks.append((float(pt[0]), float(pt[1]), sname, True, index == 0))
    for index, bridge in enumerate(plan_data.get("bridges") or []):
        if not isinstance(bridge, Mapping):
            continue
        a, b = bridge.get("a"), bridge.get("b")
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) >= 2 and len(b) >= 2:
            bid = str(bridge.get("id") or "")
            bname = names_map.get(bid) or str(bridge.get("name") or f"Bridge {index + 1}")
            landmarks.append(((float(a[0]) + float(b[0])) / 2.0, (float(a[1]) + float(b[1])) / 2.0,
                              bname, True, False))
    for node in arterials.get("nodes") or []:
        if not isinstance(node, Mapping):
            continue
        pt = node.get("point")
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            nid = str(node.get("id") or "")
            kind = str(node.get("kind") or "")
            nname = names_map.get(nid) or str(node.get("name") or "")
            if not nname and kind in ("centre", "center", "hub", "core"):
                nname = "City Centre"
            elif not nname and kind == "gate":
                nname = "Gate"
            if nname:
                landmarks.append((float(pt[0]), float(pt[1]), nname, True, kind in ("centre", "center", "core")))

    # District centroids as fallback names for unnamed junctions.
    district_centres: List[Tuple[float, float, str]] = []
    for district in plan_data.get("districts") or []:
        if not city_world.is_quarter(district):
            continue
        did = str(district.get("id") or "")
        dname = names_map.get(did) or str(district.get("name") or "").strip()
        if not dname:
            continue
        poly = district.get("boundary")
        if isinstance(poly, list) and poly:
            cx = sum(float(p[0]) for p in poly) / len(poly)
            cy = sum(float(p[1]) for p in poly) / len(poly)
            district_centres.append((cx, cy, dname))
        else:
            box = district.get("bbox")
            if isinstance(box, list) and len(box) == 4:
                district_centres.append(((float(box[0]) + float(box[2])) / 2.0,
                                         (float(box[1]) + float(box[3])) / 2.0, dname))

    # Cluster endpoints into schematic stations (within 15 m).
    cluster_tol = 15.0
    clusters: List[Dict[str, Any]] = []

    def snap_node(x: float, y: float) -> str:
        for item in clusters:
            if math.hypot(item["x"] - x, item["y"] - y) <= cluster_tol:
                return item["id"]
        role = f"n{len(clusters) + 1}"
        # Match nearest landmark within 35 m.
        best_lm = None
        for lx, ly, lname, lmajor, lcap in landmarks:
            dist = math.hypot(lx - x, ly - y)
            if dist <= 35.0 and (best_lm is None or dist < best_lm[0]):
                best_lm = (dist, lname, lmajor, lcap)
        if best_lm is not None:
            _, label, major, capital = best_lm
        else:
            label, major, capital = "", False, False
        clusters.append({"id": role, "x": x, "y": y, "name": label, "major": major, "capital": capital})
        return role

    lines: List[Dict[str, Any]] = []
    for index, edge in enumerate(chosen_edges):
        pts = [[float(p[0]), float(p[1])] for p in edge["points"]
               if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(pts) < 2:
            continue
        a_id = snap_node(pts[0][0], pts[0][1])
        b_id = snap_node(pts[-1][0], pts[-1][1])
        if a_id == b_id:
            continue
        length_m = sum(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) for p0, p1 in zip(pts, pts[1:]))
        km = max(0.01, length_m / 1000.0)
        ekind = str(edge.get("kind") or "")
        ecls = str(edge.get("class") or "")
        if ekind == "bridge" or edge.get("bridge"):
            scls = "city_bridge"
        elif ecls in ("royal", "high") or ekind == "radial":
            scls = "city_high"
        elif ecls in ("main", "avenue") or ekind == "ring":
            scls = "city_avenue"
        else:
            scls = "city_street"
        eid = str(edge.get("id") or f"street_{index + 1}")
        lines.append({
            "id": f"street_{index + 1}",
            "kind": "street",
            "class": scls,
            "pace_class": "trunk",
            "a": a_id,
            "b": b_id,
            "km": km,
            "days": _travel_days("road", "trunk", km, pace),
            "via": 0,
            "name": names_map.get(eid) or None,
        })

    # Name any remaining unnamed stations deterministically (nearest district or Junction N).
    used_names: Dict[str, int] = {}
    places: Dict[str, Dict[str, Any]] = {}
    for item in clusters:
        label = item["name"]
        if not label and district_centres:
            near = min(district_centres, key=lambda d: math.hypot(d[0] - item["x"], d[1] - item["y"]))
            if math.hypot(near[0] - item["x"], near[1] - item["y"]) <= 350.0:
                label = near[2]
        if not label:
            label = f"Junction {item['id'][1:]}"
        count = used_names.get(label, 0) + 1
        used_names[label] = count
        if count > 1:
            label = f"{label} {count}"
        places[item["id"]] = {
            "id": item["id"],
            "name": label,
            "cell": (item["y"], item["x"]),
            "lat": 0.0,
            "lon": 0.0,
            "major": bool(item["major"]),
            "capital": bool(item["capital"]),
        }

    # Ensure at least one station is marked capital (the highest-degree central hub).
    if places and not any(p["capital"] for p in places.values()):
        cx = sum(p["cell"][1] for p in places.values()) / len(places)
        cy = sum(p["cell"][0] for p in places.values()) / len(places)
        central = min(places.values(), key=lambda p: math.hypot(p["cell"][1] - cx, p["cell"][0] - cy))
        central["capital"] = True
        central["major"] = True

    lines = _merge_parallel(lines)
    if stations == "hubs":
        places, lines = _fold_runs(places, lines)
    _mark_hubs(places, lines)
    return {"stations": places, "lines": lines, "network": "city_streets", "scope": f"city:{place_id}",
            "scope_name": city_name, "world_name": world_name, "city_name": city_name,
            "pace": pace, "plane": True}


def build_network(world_dir: str, *, network: str = "all", scope: str = "world",
                  stations: str = "hubs", pace: str = "horse", world: Optional[_World] = None
                  ) -> Dict[str, Any]:
    """The stations and lines the sheet draws, before any layout.

    Each line: ``a``, ``b`` (station ids), ``kind`` (road, railway,
    sea_lane, ley, street), ``class`` (its colour's key), ``km``, ``days`` and
    ``via`` (the stations folded into it when only hubs are kept)."""
    if scope.startswith("city:"):
        return _city_arterial_network(world_dir, scope[5:], stations=stations, pace=pace)
    if network == "city_streets":
        saved_cities = city_scopes(world_dir)
        if not saved_cities:
            return {"stations": {}, "lines": [], "network": "city_streets", "scope": "world",
                    "scope_name": "", "world_name": "", "pace": pace, "plane": True}
        return _city_arterial_network(world_dir, saved_cities[0]["place_id"], stations=stations, pace=pace)
    world = world or _World(world_dir)
    if network == "ley":
        places, lines = _ley_network(world)
    else:
        rows = _route_rows(world)
        wanted = {"all": ("road", "railway", "sea_lane", "river_service"), "roads": ("road",),
                  "railways": ("railway",), "sea_lanes": ("sea_lane",),
                  "river_services": ("river_service",),
                  "trade": ("road", "railway", "sea_lane", "river_service")}[network]
        rows = [row for row in rows if row["kind"] in wanted]
        if network == "trade":
            counts = _trade_counts(world)
            rows = [dict(row, goods=counts[row["id"]], **{"class": "trade_" + row["kind"]})
                    for row in rows if counts.get(row["id"])]
        places = {}
        for row in rows:
            for end in (row["a"], row["b"]):
                if end not in places:
                    places[end] = _station(world, end, world.places[end])
        lines = rows
    for line in lines:
        line["days"] = (None if line["kind"] == "ley"
                        else _travel_days(line["kind"], line["pace_class"], line["km"], pace))
        line["via"] = 0
    if scope != "world":
        number = int(scope[1:])
        on = {role for role, place in places.items() if world.landmass_of(place["cell"]) == number}
        # A road or railway with both ends on the landmass; a sea lane or
        # ley line with either, so its harbours abroad stand at the edge.
        lines = [line for line in lines
                 if (line["a"] in on and line["b"] in on)
                 or (line["kind"] in ("sea_lane", "ley") and (line["a"] in on or line["b"] in on))]
        used = {end for line in lines for end in (line["a"], line["b"])}
        places = {role: place for role, place in places.items() if role in used}
    lines = _merge_parallel(lines)
    if stations == "hubs":
        places, lines = _fold_runs(places, lines)
    _mark_hubs(places, lines)
    return {"stations": places, "lines": lines, "network": network, "scope": scope,
            "scope_name": _scope_name(world, scope), "world_name": world.world_name,
            "pace": pace, "plane": world.plane}


def _merge_parallel(lines: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One line per pair of stations and class: two roads of one rank that
    join the same towns are one line on a transit map."""
    seen: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for line in lines:
        key = (*sorted((line["a"], line["b"])), line["class"])
        kept = seen.get(key)
        if kept is None:
            seen[key] = dict(line)
        else:
            kept["km"] = min(kept["km"], line["km"])
            if line.get("days") is not None:
                kept["days"] = min(kept["days"], line["days"])
            kept["goods"] = kept.get("goods", 0) + line.get("goods", 0)
    return sorted(seen.values(), key=lambda line: (KIND_ORDER.get(line["kind"], 9), line["id"]))


def _fold_runs(places: Dict[str, Dict[str, Any]], lines: List[Dict[str, Any]]):
    """Fold every station that is only a stop on one line (two lines of one
    class meet there, nothing else does, and it is no capital or centre)
    into the line through it, adding its time and counting it in ``via``."""
    lines = [dict(line) for line in lines]
    changed = True
    while changed:
        changed = False
        touching: Dict[str, List[int]] = {}
        for index, line in enumerate(lines):
            for end in (line["a"], line["b"]):
                touching.setdefault(end, []).append(index)
        for role in sorted(touching):
            pair = touching[role]
            if len(pair) != 2 or places[role]["major"]:
                continue
            first, second = lines[pair[0]], lines[pair[1]]
            if first["class"] != second["class"]:
                continue
            ends = [first["a"] if first["b"] == role else first["b"],
                    second["a"] if second["b"] == role else second["b"]]
            if ends[0] == ends[1] or ends[0] == role or ends[1] == role:
                continue
            if any(sorted((line["a"], line["b"])) == sorted(ends) and line["class"] == first["class"]
                   for line in lines):
                continue
            merged = dict(first, a=ends[0], b=ends[1], km=first["km"] + second["km"],
                          via=first["via"] + second["via"] + 1,
                          days=None if first.get("days") is None else first["days"] + second["days"],
                          goods=max(first.get("goods", 0), second.get("goods", 0)))
            lines = [line for index, line in enumerate(lines) if index not in pair] + [merged]
            del places[role]
            changed = True
            break
    lines.sort(key=lambda line: (KIND_ORDER.get(line["kind"], 9), line["id"]))
    return places, lines


def _mark_hubs(places: Dict[str, Dict[str, Any]], lines: List[Dict[str, Any]]) -> None:
    kinds: Dict[str, set] = {role: set() for role in places}
    degree: Dict[str, int] = {role: 0 for role in places}
    for line in lines:
        for end in (line["a"], line["b"]):
            kinds[end].add(line["kind"])
            degree[end] += 1
    for role, place in places.items():
        place["degree"] = degree[role]
        place["interchange"] = len(kinds[role]) >= 2
        place["hub"] = place["interchange"] or degree[role] >= 3 or place["capital"]


def _scope_name(world: _World, scope: str) -> str:
    if scope == "world":
        return ""
    return world.continents.get(scope) or f"Landmass {scope[1:]}"


def scopes(world_dir: str, world: Optional[_World] = None) -> List[Dict[str, Any]]:
    """The landmasses with at least two stations on them, largest network first."""
    world = world or _World(world_dir)
    counts: Dict[int, int] = {}
    for role, cell in world.places.items():
        number = world.landmass_of(cell)
        if number:
            counts[number] = counts.get(number, 0) + 1
    rows = [{"id": f"L{number}", "name": world.continents.get(f"L{number}") or f"Landmass {number}",
             "places": count} for number, count in counts.items() if count >= 2]
    rows.sort(key=lambda row: (-row["places"], row["id"]))
    return rows


# ---------------------------------------------------------------------------
# The octilinear layout
# ---------------------------------------------------------------------------

def _geographic_positions(places: Sequence[Dict[str, Any]], plane: bool) -> np.ndarray:
    """Each station where its place stands, x east and y down, with a globe's
    longitudes turned so the widest empty meridian band is the sheet's edge."""
    if plane:
        return np.array([[float(p["cell"][1]), float(p["cell"][0])] for p in places], dtype=float)
    lon = np.array([p["lon"] for p in places], dtype=float)
    lat = np.array([p["lat"] for p in places], dtype=float)
    if len(lon) > 1:
        order = np.sort(lon)
        gaps = np.diff(np.concatenate([order, [order[0] + 360.0]]))
        widest = int(np.argmax(gaps))
        seam = order[widest] + gaps[widest] / 2.0
        lon = (lon - seam) % 360.0
    squeeze = max(0.25, math.cos(math.radians(float(np.mean(lat))))) if len(lat) else 1.0
    return np.column_stack([lon * squeeze, -lat])


OCTILINEAR = np.array([[math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)] for k in range(8)])


def octilinear_layout(geo: np.ndarray, edges: Sequence[Tuple[int, int]],
                      iterations: int = ITERATIONS) -> np.ndarray:
    """Lattice positions for the stations, each line pulled toward the
    nearest of the eight directions while every station is held near its
    place and kept apart from the others. Deterministic: no random draw."""
    count = len(geo)
    if count == 0:
        return np.zeros((0, 2), dtype=int)
    geo = np.asarray(geo, dtype=float)
    pairs = np.asarray(edges, dtype=int).reshape(-1, 2)
    if len(pairs):
        lengths = np.hypot(*(geo[pairs[:, 1]] - geo[pairs[:, 0]]).T)
        median = float(np.median(lengths[lengths > 0])) if (lengths > 0).any() else 1.0
    else:
        spread = np.ptp(geo, axis=0).max() if count > 1 else 1.0
        median = max(spread / max(1.0, math.sqrt(count)), 1e-6)
    anchor = (geo - geo.min(axis=0)) * (MEDIAN_STEPS / max(median, 1e-9))
    position = anchor.copy()
    a, b = (pairs[:, 0], pairs[:, 1]) if len(pairs) else (np.zeros(0, int), np.zeros(0, int))
    touches = np.bincount(np.concatenate([a, b]), minlength=count).astype(float) if len(pairs) else np.zeros(count)
    for step in range(iterations):
        moved = np.zeros_like(position)
        if len(pairs):
            vector = position[b] - position[a]
            length = np.maximum(np.hypot(vector[:, 0], vector[:, 1]), 1e-9)
            direction = OCTILINEAR[np.argmax((vector / length[:, None]) @ OCTILINEAR.T, axis=1)]
            target = direction * np.maximum(length, MIN_STEPS)[:, None]
            correction = (target - vector) / 2.0
            np.add.at(moved, a, -correction)
            np.add.at(moved, b, correction)
            moved /= np.maximum(touches, 1.0)[:, None]
        moved += GEOGRAPHY_PULL * (anchor - position)
        if count > 1:
            offset = position[:, None, :] - position[None, :, :]
            distance = np.hypot(offset[..., 0], offset[..., 1])
            np.fill_diagonal(distance, np.inf)
            crowd = np.clip(SPACING - distance, 0.0, None)
            # Two stations on one point part along their order, not at random.
            same = distance < 1e-6
            if same.any():
                rows, cols = np.nonzero(same & (np.arange(count)[:, None] < np.arange(count)[None, :]))
                position[cols] += np.array([0.37, 0.21])
                continue
            push = (crowd / np.maximum(distance, 1e-9))[..., None] * offset
            moved += 0.25 * push.sum(axis=1)
        cool = 0.7 * (1.0 - step / max(iterations, 1)) + 0.1
        position += cool * moved
    return _snap(position)


def _snap(position: np.ndarray) -> np.ndarray:
    """Round to the lattice, giving each station its own point: the most
    connected settle first, the rest take the nearest free point."""
    taken: set = set()
    out = np.zeros(position.shape, dtype=int)
    order = sorted(range(len(position)), key=lambda index: (position[index, 1], position[index, 0]))
    for index in order:
        x, y = position[index]
        home = (int(round(x)), int(round(y)))
        if home in taken:
            best = None
            for reach in range(1, 50):
                ring = [(home[0] + dx, home[1] + dy) for dx in range(-reach, reach + 1)
                        for dy in range(-reach, reach + 1) if max(abs(dx), abs(dy)) == reach]
                free = [point for point in ring if point not in taken]
                if free:
                    best = min(free, key=lambda point: ((point[0] - x) ** 2 + (point[1] - y) ** 2, point))
                    break
            home = best if best is not None else home
        taken.add(home)
        out[index] = home
    return out


def network_layout(geo: np.ndarray, edges: Sequence[Tuple[int, int]]) -> np.ndarray:
    """Lattice positions for every station: each connected network (a
    continent's roads, an island's) laid out on its own scale, then the
    networks set as close together as they go without touching, in the
    directions they lie from one another on the globe."""
    count = len(geo)
    parent = list(range(count))

    def root(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for a, b in edges:
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: Dict[int, List[int]] = {}
    for node in range(count):
        groups.setdefault(root(node), []).append(node)
    members = [groups[key] for key in sorted(groups)]
    if len(members) <= 1:
        return octilinear_layout(geo, edges)
    geo = np.asarray(geo, dtype=float)
    pieces, boxes, centres = [], [], []
    for nodes in members:
        local = {node: n for n, node in enumerate(nodes)}
        own = [(local[a], local[b]) for a, b in edges if a in local]
        lattice = octilinear_layout(geo[nodes], own)
        lattice = lattice - lattice.min(axis=0)
        pieces.append(lattice)
        boxes.append(lattice.max(axis=0) + 1)
        centres.append(geo[nodes].mean(axis=0))
    centres = np.asarray(centres)
    centres = centres - centres.mean(axis=0)
    sizes = np.asarray(boxes, dtype=float)

    def placed(scale: float) -> np.ndarray:
        return np.round(centres * scale - sizes / 2.0).astype(int)

    def clear(origins: np.ndarray) -> bool:
        low, high = origins - PACKING_GAP / 2.0, origins + sizes + PACKING_GAP / 2.0
        for i in range(len(origins)):
            for j in range(i + 1, len(origins)):
                if (low[i] < high[j]).all() and (low[j] < high[i]).all():
                    return False
        return True

    # Networks whose places share a centre are parted along their order.
    spread = np.ptp(centres, axis=0).max() or 1.0
    centres = centres + np.arange(len(centres))[:, None] * spread * 1e-3
    upper = 1.0
    while not clear(placed(upper)) and upper < 1e9:
        upper *= 2.0
    lower = 0.0
    for _ in range(40):
        middle = (lower + upper) / 2.0
        if clear(placed(middle)):
            upper = middle
        else:
            lower = middle
    origins = _compact(placed(upper), sizes, clear)
    out = np.zeros((count, 2), dtype=int)
    for nodes, lattice, origin in zip(members, pieces, origins):
        out[nodes] = lattice + origin
    return out


def _compact(origins: np.ndarray, sizes: np.ndarray, clear) -> np.ndarray:
    """Slide each network straight toward the middle while it touches no
    other, nearest first, so the networks keep the directions they lie in
    from one another and the sheet holds no wide strip of empty sea; then
    close what gaps are left, up and down and across."""
    origins = origins.copy()

    def centre(n: int) -> np.ndarray:
        return origins[n] + sizes[n] / 2.0

    middle = np.mean([centre(n) for n in range(len(origins))], axis=0)
    for _round in range(6):
        moved = False
        order = sorted(range(len(origins)), key=lambda n: (float(np.hypot(*(centre(n) - middle))), n))
        for n in order:
            towards = middle - centre(n)
            share = 0.5
            while np.abs(towards * share).max() >= 1.0:
                trial = origins.copy()
                trial[n] += np.round(towards * share).astype(int)
                if clear(trial):
                    origins = trial
                    moved = True
                    break
                share /= 2.0
        if not moved:
            break
    for axis in (1, 0):
        moved = True
        while moved:
            moved = False
            for n in sorted(range(len(origins)), key=lambda n: (abs(centre(n)[axis] - middle[axis]), n)):
                gap = middle[axis] - centre(n)[axis]
                step = int(abs(gap)) // 2
                while step >= 1:
                    trial = origins.copy()
                    trial[n, axis] += step if gap > 0 else -step
                    if clear(trial):
                        origins = trial
                        moved = True
                        break
                    step //= 2
    return origins


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)


def octilinear_course(start: Sequence[int], end: Sequence[int], stations: Iterable[Tuple[int, int]],
                      prefer: Optional[Sequence[float]] = None) -> List[Tuple[int, int]]:
    """The points a line runs through from one station to another: straight
    when they lie on one of the eight directions, otherwise one bend, the
    diagonal leg first or last, whichever passes fewer other stations (then
    whichever bends nearer ``prefer``, the geography between them)."""
    (x0, y0), (x1, y1) = (int(start[0]), int(start[1])), (int(end[0]), int(end[1]))
    dx, dy = x1 - x0, y1 - y0
    if dx == 0 or dy == 0 or abs(dx) == abs(dy):
        return [(x0, y0), (x1, y1)]
    run = min(abs(dx), abs(dy))
    diagonal_first = (x0 + _sign(dx) * run, y0 + _sign(dy) * run)
    diagonal_last = (x1 - _sign(dx) * run, y1 - _sign(dy) * run)
    others = {tuple(point) for point in stations} - {(x0, y0), (x1, y1)}

    def blocked(points):
        hits = 0
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            steps = max(abs(bx - ax), abs(by - ay))
            for k in range(1, steps):
                if (ax + (bx - ax) * k // steps, ay + (by - ay) * k // steps) in others:
                    hits += 1
        return hits + (points[1] in others) * 4

    options = []
    for bend in (diagonal_first, diagonal_last):
        points = [(x0, y0), bend, (x1, y1)]
        near = 0.0 if prefer is None else (bend[0] - prefer[0]) ** 2 + (bend[1] - prefer[1]) ** 2
        options.append((blocked(points), near, points))
    options.sort(key=lambda option: (option[0], option[1]))
    return options[0][2]


# ---------------------------------------------------------------------------
# The sheet
# ---------------------------------------------------------------------------

def _offset(points: np.ndarray, by: float) -> np.ndarray:
    """A polyline moved ``by`` points to its left, mitred at the bends."""
    if abs(by) < 1e-9 or len(points) < 2:
        return points
    segments = np.diff(points, axis=0)
    normals = np.column_stack([-segments[:, 1], segments[:, 0]])
    normals /= np.maximum(np.hypot(normals[:, 0], normals[:, 1]), 1e-9)[:, None]
    out = [points[0] + normals[0] * by]
    for index in range(1, len(points) - 1):
        joined = normals[index - 1] + normals[index]
        size = np.hypot(*joined)
        if size < 1e-9:
            out.append(points[index] + normals[index] * by)
            continue
        joined /= size
        out.append(points[index] + joined * by / max(float(joined @ normals[index]), 0.3))
    out.append(points[-1] + normals[-1] * by)
    return np.asarray(out)


def _days_text(days: Optional[float], *, street: bool = False) -> str:
    if days is None:
        return ""
    if street and days * 24.0 < 1.0:
        return f"{max(1, int(round(days * 24.0 * 60.0)))} min"
    if days < 1.0:
        return f"{max(1, int(round(days * 24)))} h"
    if days < 10.0:
        whole = round(days * 2) / 2
        return f"{whole:g} d"
    return f"{int(round(days))} d"


def line_colour(line: Mapping[str, Any]) -> str:
    kind, cls = line["kind"], line["class"]
    if kind == "street":
        return CITY_STREET_COLOURS.get(cls, CITY_STREET_COLOURS["city_street"])
    if cls.startswith("trade_"):
        return TRADE_COLOURS.get(kind, "#b36305")
    if kind == "railway":
        return RAIL_COLOURS.get(cls, RAIL_COLOURS["mainline"])
    if kind == "river_service":
        return RIVER_SERVICE_COLOUR
    if kind == "sea_lane":
        return SEA_COLOUR
    if kind == "ley":
        return LEY_COLOUR
    return ROAD_COLOURS.get(cls, ROAD_COLOURS["spur"])


def line_key_label(line: Mapping[str, Any]) -> str:
    from .route_kinds import RAIL_KIND_LABELS, ROAD_KIND_LABELS
    kind, cls = line["kind"], line["class"]
    if kind == "street":
        return CITY_STREET_LABELS.get(cls, "Street")
    if cls.startswith("trade_"):
        return {"road": "Trade by road", "railway": "Trade by rail",
                "river_service": "Trade by river",
                "sea_lane": "Trade by sea"}.get(kind, "Trade")
    if kind == "railway":
        return RAIL_KIND_LABELS.get(cls, "Railway")
    if kind == "river_service":
        return "River service"
    if kind == "sea_lane":
        return "Sea lane"
    if kind == "ley":
        return "Ley line"
    return ROAD_KIND_LABELS.get(cls, "Road")


def _text_width(text: str, size: float) -> float:
    return 0.56 * size * len(text)


class _Sheet:
    """The lattice placed on paper, with the room each name takes."""

    def __init__(self, lattice: np.ndarray, size: str):
        long_mm = PAPER_MM[size]
        self.width_mm, self.height_mm = long_mm, long_mm / math.sqrt(2.0)
        self.width_pt, self.height_pt = self.width_mm * PT_PER_MM, self.height_mm * PT_PER_MM
        self.margin = 16 * PT_PER_MM
        self.top = 30 * PT_PER_MM
        self.bottom = 36 * PT_PER_MM
        low = lattice.min(axis=0) if len(lattice) else np.zeros(2)
        span = np.maximum(np.ptp(lattice, axis=0) if len(lattice) else np.ones(2), 1)
        room_x = self.width_pt - 2 * self.margin
        room_y = self.height_pt - self.top - self.bottom
        self.unit = float(min(room_x / span[0], room_y / span[1]))
        # A network wider than the paper's shape is set on a sheet as tall as
        # it needs (as the vector map's sheet is), never under a third as tall
        # as it is wide.
        needed = span[1] * self.unit + self.top + self.bottom
        if needed < self.height_pt:
            self.height_pt = max(needed, self.width_pt / 3.0)
            self.height_mm = self.height_pt / PT_PER_MM
            room_y = self.height_pt - self.top - self.bottom
        used = span * self.unit
        self.origin = np.array([self.margin + (room_x - used[0]) / 2.0,
                                self.top + (room_y - used[1]) / 2.0]) - low * self.unit
        self.line_width = float(np.clip(self.unit * 0.16, 1.6, 6.0))
        #: The room taken so far (names, stations, lines), bucketed by area.
        self.buckets: Dict[Tuple[int, int], List[Tuple[float, float, float, float]]] = {}

    def at(self, point: Sequence[float]) -> np.ndarray:
        return self.origin + np.asarray(point, dtype=float) * self.unit

    def _cells(self, box: Tuple[float, float, float, float]):
        x0, y0, x1, y1 = box
        for bx in range(int(x0 // BUCKET_PT), int(x1 // BUCKET_PT) + 1):
            for by in range(int(y0 // BUCKET_PT), int(y1 // BUCKET_PT) + 1):
                yield bx, by

    def take(self, box: Tuple[float, float, float, float]) -> None:
        for cell in self._cells(box):
            self.buckets.setdefault(cell, []).append(box)

    def take_line(self, points: np.ndarray, reach: float) -> None:
        """The room a drawn line takes: small boxes along it."""
        for start, end in zip(points[:-1], points[1:]):
            length = float(np.hypot(*(end - start)))
            for t in np.linspace(0.0, 1.0, max(2, int(length // max(reach * 2.0, 1.0)) + 1)):
                x, y = start + (end - start) * t
                self.take((x - reach, y - reach, x + reach, y + reach))

    def free(self, box: Tuple[float, float, float, float]) -> bool:
        x0, y0, x1, y1 = box
        if x0 < 4 or y0 < 4 or x1 > self.width_pt - 4 or y1 > self.height_pt - 4:
            return False
        for cell in self._cells(box):
            for a, b, c, d in self.buckets.get(cell, ()):
                if not (x1 <= a or x0 >= c or y1 <= b or y0 >= d):
                    return False
        return True


def _station_layout(network):
    """Use the same station order and positions on the preview and sheet."""
    roles = sorted(network["stations"], key=lambda role: (role[:1] != "C", role[:1] != "s", role))
    places = [network["stations"][role] for role in roles]
    index = {role: number for number, role in enumerate(roles)}
    lines = network["lines"]
    pairs = sorted({tuple(sorted((index[line["a"]], index[line["b"]]))) for line in lines})
    geo = _geographic_positions(places, network["plane"])
    lattice = network_layout(geo, pairs)
    return places, index, pairs, geo, lattice


def _comparison(network):
    # A dense network can take seconds to lay out. Limit both sides to
    # the same routes and label the sample. The export keeps every route.
    if not network["lines"]:
        return None
    sample = len(network["stations"]) > 256 or len(network["lines"]) > 512
    if sample:
        stations, lines = {}, []
        for line in network["lines"]:
            a, b = line["a"], line["b"]
            if len(stations) + (a not in stations) + (b not in stations) > 256:
                break
            stations[a] = network["stations"][a]
            stations[b] = network["stations"][b]
            lines.append(line)
            if len(lines) == 512:
                break
        network = {**network, "stations": stations, "lines": lines}
    _, _, pairs, geo, lattice = _station_layout(network)
    occupied = {tuple(point) for point in lattice.tolist()}
    return {"sample": sample, "source": [geo[[a, b]].round(4).tolist() for a, b in pairs],
            "diagram": [np.asarray(octilinear_course(lattice[a], lattice[b], occupied)).tolist()
                        for a, b in pairs]}


def build_document(world_dir: str, **options: Any) -> Tuple[VectorMap, Dict[str, Any]]:
    """The schematic sheet as a vector document, and what it holds."""
    chosen = _clean(options)
    network = build_network(world_dir, network=chosen["network"], scope=chosen["scope"],
                            stations=chosen["stations"], pace=chosen["pace"])
    places, index, pairs, geo, lattice = _station_layout(network)
    roles = list(index)
    lines = network["lines"]
    sheet = _Sheet(lattice, chosen["size"])
    occupied = {tuple(point) for point in lattice.tolist()}
    unit, width = sheet.unit, sheet.line_width

    # One course per pair of stations; the lines that share it sit side by side.
    courses: Dict[Tuple[int, int], np.ndarray] = {}
    anchor = (geo - geo.min(axis=0)) if len(geo) else geo
    for a, b in pairs:
        prefer = None
        if len(lattice):
            middle_geo = (anchor[a] + anchor[b]) / 2.0
            span = np.ptp(anchor, axis=0)
            box = np.ptp(lattice, axis=0)
            scale = np.where(span > 0, box / np.maximum(span, 1e-9), 1.0)
            prefer = lattice.min(axis=0) + middle_geo * scale
        course = octilinear_course(lattice[a], lattice[b], occupied, prefer)
        courses[(a, b)] = np.array([sheet.at(point) for point in course])
    shared: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
    for line in lines:
        a, b = index[line["a"]], index[line["b"]]
        shared.setdefault((min(a, b), max(a, b)), []).append(line)

    line_items: Dict[str, Lines] = {}
    casing: List[np.ndarray] = []
    times: List[Label] = []
    timed: List[Tuple[np.ndarray, List[Dict[str, Any]]]] = []
    keyed: Dict[str, str] = {}
    ids = iter(range(1, 1_000_000))
    for pair, group in sorted(shared.items()):
        course = courses[pair]
        group.sort(key=lambda line: (KIND_ORDER.get(line["kind"], 9), line["class"]))
        for slot, line in enumerate(group):
            shift = (slot - (len(group) - 1) / 2.0) * width * 1.15
            drawn = _offset(course, shift)
            colour = line_colour(line)
            keyed.setdefault(line_key_label(line), colour)
            thick = width * (0.7 + 0.6 * min(1.0, line.get("goods", 0) / 12.0)
                             if line["class"].startswith("trade_") else 1.0)
            key = f"{colour}|{thick:.2f}|{line['kind']}"
            item = line_items.get(key)
            if item is None:
                item = Lines(id=f"line-{len(line_items) + 1}", label=line_key_label(line), lines=[],
                             stroke=colour, width=thick,
                             dash=(thick * 2.2, thick * 1.1) if line["kind"] == "ley" else None,
                             exact_dash=True)
                line_items[key] = item
            item.lines.append(drawn)
            if line["kind"] == "sea_lane":
                casing.append(drawn)
        timed.append((course, group))

    for item in line_items.values():
        for drawn in item.lines:
            sheet.take_line(drawn, item.width * 0.6)

    # Stations: rings for interchanges, dots for the rest, names beside them.
    marks: List[Mark] = []
    names: List[Label] = []
    order = sorted(range(len(places)), key=lambda n: (not places[n]["capital"], not places[n]["hub"],
                                                      -places[n].get("degree", 0), roles[n]))
    radii = {}
    for number in order:
        place = places[number]
        x, y = sheet.at(lattice[number])
        radius = width * (1.15 if place["hub"] else 0.6) * (1.25 if place["capital"] else 1.0)
        radii[number] = radius
        sheet.take((x - radius, y - radius, x + radius, y + radius))
    for number in order:
        place = places[number]
        x, y = sheet.at(lattice[number])
        hub = place["hub"]
        radius = radii[number]
        marks.append(Mark(id=f"station-{roles[number]}", label=place["name"], shape="circle",
                          x=float(x), y=float(y), size=radius, fill=BACKGROUND,
                          stroke=HUB_INK if hub else _station_ink(place, lines),
                          stroke_width=width * (0.42 if hub else 0.36)))
        size = float(np.clip(unit * (0.34 if hub else 0.27), 5.0, 11.0 if hub else 8.5))
        label = _place_name(sheet, place["name"], float(x), float(y), radius, size,
                            bold=hub, need=hub or chosen["stations"] == "hubs")
        if label is not None:
            label.id = f"name-{roles[number]}"
            names.append(label)
    for course, group in timed:
        times.extend(_time_labels(sheet, course, group, width, ids))

    if network.get("city_name"):
        title = network["city_name"]
        subtitle = "Arterial streets" + (f" · {network['world_name']}" if network["world_name"] else "")
    else:
        title = (network["world_name"] or "The world")
        subtitle = NETWORK_LABELS[chosen["network"]] + (f" · {network['scope_name']}" if network["scope_name"] else "")
    furniture = _furniture(sheet, title, subtitle, keyed, chosen, network)
    layers = [
        Layer("layer-paper", "Paper", [Mark(id="paper", label="Paper", shape="square",
                                            x=sheet.width_pt / 2, y=sheet.height_pt / 2,
                                            size=max(sheet.width_pt, sheet.height_pt) / 2,
                                            fill=BACKGROUND, stroke=BACKGROUND, stroke_width=0)]),
        Layer("layer-lines", "Lines", list(line_items.values())
              + ([Lines(id="sea-lane-centre", label="Sea lane centre", lines=casing,
                        stroke=BACKGROUND, width=width * 0.3)] if casing else [])),
        Layer("layer-stations", "Stations", marks),
        Layer("layer-times", "Travel times", times),
        Layer("layer-names", "Station names", names),
        Layer("layer-key", "Title and key", furniture),
    ]
    description = (f"A schematic diagram of {subtitle.lower()} on {title}: lines straightened to "
                   "0, 45 and 90 degrees, stations near where their places stand. Not to scale.")
    document = VectorMap(title=f"{title} — {subtitle}", description=description,
                         width_pt=sheet.width_pt, height_pt=sheet.height_pt,
                         width_mm=sheet.width_mm, height_mm=sheet.height_mm,
                         projection="schematic", requested_projection="schematic", centre_lon=0.0,
                         land="flat", size=chosen["size"], layers=layers)
    facts = {"stations": len(places), "interchanges": sum(1 for p in places if p["hub"]),
             "lines": len(lines), "scope": chosen["scope"], "scope_name": network["scope_name"],
             "network": chosen["network"]}
    return document, facts


def _station_ink(place: Mapping[str, Any], lines: Sequence[Mapping[str, Any]]) -> str:
    for line in lines:
        if place["id"] in (line["a"], line["b"]):
            return line_colour(line)
    return HUB_INK


def _place_name(sheet: _Sheet, text: str, x: float, y: float, radius: float, size: float,
                *, bold: bool, need: bool) -> Optional[Label]:
    """A station's name in the first of eight places round it that is free;
    an interchange's name is set even where it must overlap."""
    width = _text_width(text, size)
    gap = radius + size * 0.35
    spots = [(gap, size * 0.35, "start"), (gap * 0.8, -gap * 0.6, "start"),
             (-gap, size * 0.35, "end"), (gap * 0.8, gap + size * 0.7, "start"),
             (0.0, -gap - size * 0.1, "middle"), (0.0, gap + size * 0.85, "middle"),
             (-gap * 0.8, -gap * 0.6, "end"), (-gap * 0.8, gap + size * 0.7, "end")]
    first = None
    for dx, dy, anchor in spots:
        left = x + dx - (width if anchor == "end" else width / 2 if anchor == "middle" else 0.0)
        box = (left, y + dy - size * 0.8, left + width, y + dy + size * 0.2)
        label = Label(id="", text=text, x=x + dx, y=y + dy, size=size, fill=INK,
                      anchor=anchor, bold=bold, sans=True)
        if first is None:
            first = (label, box)
        if sheet.free(box):
            sheet.take(box)
            return label
    if need and first is not None:
        sheet.take(first[1])
        return first[0]
    return None


def _time_labels(sheet: _Sheet, course: np.ndarray, group: Sequence[Mapping[str, Any]],
                 width: float, ids) -> List[Label]:
    """The time on a course's longest leg, beside the lines that share it."""
    text = " / ".join(part for part in (_days_text(line.get("days"), street=line.get("kind") == "street")
                                        for line in group) if part)
    if not text:
        return []
    legs = np.diff(course, axis=0)
    longest = int(np.argmax(np.hypot(legs[:, 0], legs[:, 1])))
    start, end = course[longest], course[longest + 1]
    size = float(np.clip(sheet.unit * 0.22, 4.5, 7.5))
    room = float(np.hypot(*(end - start)))
    if room < _text_width(text, size) * 0.9:
        return []
    middle = (start + end) / 2.0
    normal = np.array([-(end - start)[1], (end - start)[0]]) / max(room, 1e-9)
    if normal[1] > 0 or (abs(normal[1]) < 1e-9 and normal[0] < 0):
        normal = -normal
    reach = width * (0.6 * len(group) + 0.6) + size * 0.5
    x, y = middle + normal * reach
    box = (x - _text_width(text, size) / 2, y - size * 0.8, x + _text_width(text, size) / 2, y + size * 0.2)
    if not sheet.free(box):
        x, y = middle - normal * reach
        y += size * 0.6
        box = (x - _text_width(text, size) / 2, y - size * 0.8, x + _text_width(text, size) / 2, y + size * 0.2)
        if not sheet.free(box):
            return []
    sheet.take(box)
    return [Label(id=f"time-{next(ids)}", text=text, x=float(x), y=float(y + size * 0.3), size=size,
                  fill="#55504a", anchor="middle", italic=True, sans=True)]


def _furniture(sheet: _Sheet, title: str, subtitle: str, keyed: Mapping[str, str],
               chosen: Mapping[str, str], network: Mapping[str, Any]) -> List[Any]:
    from .travel_settings import MODES
    margin = sheet.margin
    items: List[Any] = [
        Label(id="title", text=title, x=margin, y=14 * PT_PER_MM, size=20, fill=INK, bold=True, sans=True),
        Label(id="subtitle", text=subtitle, x=margin, y=21 * PT_PER_MM, size=11, fill="#55504a", sans=True),
    ]
    y = sheet.height_pt - 22 * PT_PER_MM
    x = margin
    for label, colour in keyed.items():
        items.append(Lines(id=f"key-{len(items)}", label=label,
                           lines=[np.array([[x, y], [x + 18, y]])], stroke=colour, width=sheet.line_width,
                           dash=(sheet.line_width * 2.2, sheet.line_width * 1.1) if label == "Ley line" else None,
                           exact_dash=True))
        items.append(Label(id=f"key-text-{len(items)}", text=label, x=x + 24, y=y + 3.5, size=8.5,
                           fill=INK, sans=True))
        x += 24 + _text_width(label, 8.5) + 18
        if x > sheet.width_pt - margin - 120:
            x, y = margin, y + 13
    y += 15
    items.append(Mark(id="key-interchange", label="Interchange", shape="circle", x=margin + 9, y=y,
                      size=sheet.line_width * 1.15, fill=BACKGROUND, stroke=HUB_INK,
                      stroke_width=sheet.line_width * 0.42))
    items.append(Label(id="key-interchange-text", text="Interchange or capital", x=margin + 24, y=y + 3.5,
                       size=8.5, fill=INK, sans=True))
    if network.get("city_name"):
        pace = MODES[chosen["pace"]]["label"].lower()
        note = f"City arterial streets at the pace of {pace} (minutes and hours)."
        if chosen["stations"] == "hubs":
            note += " Minor junctions along a street are folded into the line."
    elif chosen["network"] != "ley":
        pace = MODES[chosen["pace"]]["label"].lower()
        note = (f"Travel times in hours (h) and days (d): roads at the pace of {pace} on a made road, "
                "railways at their line's pace, sea lanes under sail.")
        if chosen["stations"] == "hubs":
            note += " Stops between interchanges are folded into the line."
    else:
        note = "Ley lines join the places of power, as the world's own ley network does."
    items.append(Label(id="key-note", text=note, x=margin + 140, y=y + 3.5, size=7.5, fill="#55504a",
                       italic=True, sans=True))
    items.append(Label(id="key-scale", text="Not to scale: directions straightened to 45°, places kept "
                       "near where they stand.", x=sheet.width_pt - margin, y=14 * PT_PER_MM, size=8,
                       fill="#55504a", anchor="end", italic=True, sans=True))
    return items


# ---------------------------------------------------------------------------
# Plans and files
# ---------------------------------------------------------------------------

def plan(world_dir: str, **options: Any) -> Dict[str, Any]:
    """What a sheet with these choices holds, and the areas it could show,
    including station positions for a small network."""
    chosen = _clean(options)
    cities = city_scopes(world_dir)
    if chosen["scope"].startswith("city:") or chosen["network"] == "city_streets":
        try:
            world = _World(world_dir)
            landmasses = scopes(world_dir, world)
        except FileNotFoundError:
            landmasses = []
        network = build_network(world_dir, network=chosen["network"], scope=chosen["scope"],
                                stations=chosen["stations"], pace=chosen["pace"])
        places = network["stations"].values()
        return {"preview": _comparison(network), "stations": len(network["stations"]),
                "interchanges": sum(1 for p in places if p["hub"]),
                "lines": len(network["lines"]), "network": network["network"], "scope": network["scope"],
                "scope_name": network["scope_name"], "scopes": landmasses, "cities": cities}
    try:
        world = _World(world_dir)
    except FileNotFoundError:
        # A saved map can predate transport data and still offer city sheets.
        return {"stations": 0, "interchanges": 0, "lines": 0, "cities": cities,
                "scope": chosen["scope"], "scope_name": "", "scopes": [], "network": chosen["network"]}
    network = build_network(world_dir, network=chosen["network"], scope=chosen["scope"],
                            stations=chosen["stations"], pace=chosen["pace"], world=world)
    places = network["stations"].values()
    return {"preview": _comparison(network), "stations": len(network["stations"]),
            "interchanges": sum(1 for p in places if p["hub"]),
            "lines": len(network["lines"]), "network": chosen["network"], "scope": chosen["scope"],
            "scope_name": network["scope_name"], "scopes": scopes(world_dir, world), "cities": cities}


def export_schematic_map(world_dir: str, **options: Any) -> Dict[str, Any]:
    """Write the sheet under ``exports/`` and say what it is."""
    chosen = _clean(options)
    document, facts = build_document(world_dir, **chosen)
    if not facts["lines"]:
        raise ValueError("There are no routes of that kind to draw here")
    fmt = chosen["fmt"]
    payload = to_svg(document).encode("utf-8") if fmt == "svg" else to_pdf(document)
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f"schematic_map.{fmt}")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"path": target, "format": fmt, "bytes": len(payload), **facts,
            "content_type": "image/svg+xml" if fmt == "svg" else "application/pdf"}
