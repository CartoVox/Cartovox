"""A pointcrawl sheet: a realm's towns and sites as points, its roads and sea
lanes as numbered links with the days each takes and what makes it
dangerous.

The points are the realm's settlements and the towns its roads and lanes
reach beyond its border, the high passes its roads climb over and its
places of power and its great caves and lava tubes. The links are the world's own recorded roads, tracks and
sea lanes (transport_source.json): each is timed along its own cells over
the ground the Journey Lab costs a journey on (world/travel.py
``mode_surface``), by the chosen overland mode on land and by ship at sea,
so a link's days are the days of walking or riding that very road. A road
that climbs above PASS_M is split at its highest point by a pass.

The sheet is laid out as the map has it, then nudged apart so no two
points overlap. It comes as SVG, PDF and PNG in a game master's version
and a players' one (only what a campaign's fog shows, no hazards, no
places of power or caves the table has not found), as JSON, and as a Foundry VTT
scene: the sheet as the background, every point a map note and every link
a drawing labelled with its number and days.
"""

from __future__ import annotations

import io
import json
import math
import os
import zipfile
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple

import numpy as np

from .travel_inputs import travel_places
from .travel_settings import LAND_COSTS, MODES, SEASONS
from .ui_text import Text, say

#: A road whose highest cell climbs above this is split there by a pass.
PASS_M = 1800.0

#: The sheet's frame in pixels, and the least gap between two points.
WIDTH, HEIGHT, MARGIN = 1800, 1200, 110
MIN_GAP = 74.0

#: A share of a link's length that makes a hazard worth naming.
HAZARD_SHARE = 0.15


def _realm_choice(catalog, realm: str) -> str:
    realms = [place.get("realm") for place in catalog["places"] if place.get("realm")]
    if realm:
        if realm not in realms:
            raise LookupError(Text("Unknown realm"))
        return realm
    if not realms:
        raise LookupError(Text("This world has no realms to draw"))
    return max(set(realms), key=lambda name: (realms.count(name), name))


def _records(world_dir: str):
    """The world's recorded roads and sea lanes with their cells."""
    from .transport_facts import read_transport_source, saved_grid, transport_records
    source = read_transport_source(world_dir)
    if source is None:
        return [], None
    settlement = SimpleNamespace(**source["settlement"])
    grid = source["grid"]
    summary_path = os.path.join(world_dir, "world_summary.json")
    names = source.get("names") or {}
    if os.path.isfile(summary_path):
        with open(summary_path, encoding="utf-8") as handle:
            names = (json.load(handle).get("names") or names)
    # A flat world's routes are measured in straight steps on its sheet.
    rows = transport_records(settlement, names, grid=saved_grid(source))
    lists = {"road": settlement.roads, "sea_lane": getattr(settlement, "sea_lanes", [])}
    out = []
    for row in rows:
        if row["kind"] not in lists or not row["connection_known"]:
            continue
        row = dict(row, cells=[(int(r), int(c)) for r, c in lists[row["kind"]][row["index"]]],
                   route_class=_class(settlement, row))
        out.append(row)
    return out, grid


def _class(settlement, row) -> str:
    if row["kind"] == "sea_lane":
        return "sea_lane"
    classes = list(getattr(settlement, "road_class", []) or [])
    return str(classes[row["index"]]) if row["index"] < len(classes) else "road"


def _hazards(ground, cells) -> List[str]:
    """What makes a stretch dangerous, read from the ground it crosses."""
    from .biomes import BIOME_INDEX
    if not cells:
        return []
    rows = np.asarray([cell[0] for cell in cells])
    cols = np.asarray([cell[1] for cell in cells])
    checks = [
        ("wild magic", ground.fantasy[rows, cols] > 0.28),
        ("high mountain ground", ground.elevation[rows, cols] > 2500.0),
        ("bitter cold", ground.temperature[rows, cols] < -15.0),
        ("desert heat", ground.temperature[rows, cols] > 34.0),
    ]
    for key, label in (("marsh", "marsh"), ("swamp", "swamp"), ("bog", "bog and fen")):
        if key in BIOME_INDEX:
            checks.append((label, ground.biome[rows, cols] == BIOME_INDEX[key]))
    realms = [int(ground.realm[cell]) for cell in cells if int(ground.realm[cell]) >= 0]
    words = [label for label, mask in checks if float(np.mean(mask)) >= HAZARD_SHARE]
    if len(set(realms)) > 1:
        words.append("a border")
    return words


def _timed(ground, surface, cells, speed) -> Tuple[float, float]:
    """(km, days) along a run of cells by the surface's going."""
    from .travel_ground import _edge_distances, _physical_edge_costs
    if len(cells) < 2:
        return 0.0, 0.0
    km = float(_edge_distances(ground.grid, cells).sum())
    cost = np.where(surface["passable"], surface["cost"], np.nanmax(surface["cost"][surface["passable"]]))
    days = float(_physical_edge_costs(ground.grid, cells, cost).sum()) / float(speed)
    return km, days


def pointcrawl(world_dir: str, *, realm: str = "", mode: str = "foot", season: str = "annual") -> Dict[str, Any]:
    """The realm's points and numbered links, laid out as a sheet."""
    from .travel import load_ground, mode_surface
    if mode not in LAND_COSTS:
        raise ValueError(Text("A pointcrawl walks or rides its roads: choose an overland mode"))
    if season not in SEASONS:
        raise ValueError(Text("Unknown travel season"))
    catalog = travel_places(world_dir)
    realm = _realm_choice(catalog, realm)
    by_id = {place["id"]: place for place in catalog["places"]}
    records, _grid = _records(world_dir)
    home = {place["id"] for place in catalog["places"] if place.get("realm") == realm}
    links = [row for row in records if row["endpoints"][0] in home or row["endpoints"][1] in home]
    ground = load_ground(world_dir, season)
    land_surface = mode_surface(ground, mode)
    sea_surface = mode_surface(ground, "ship")
    nodes: Dict[str, Dict[str, Any]] = {}

    def add_place(place_id):
        place = by_id.get(place_id)
        if place is None:
            return False
        if place_id not in nodes:
            nodes[place_id] = {"id": place_id, "name": place["name"], "kind": _kind(place),
                               "lat": place["lat"], "lon": place["lon"], "realm": place.get("realm"),
                               "beyond": place_id not in home, "port": bool(place.get("port"))}
        return True

    for place_id in sorted(home, key=lambda key: _order(by_id[key])):
        add_place(place_id)
    edges = []
    for row in links:
        a, b = row["endpoints"]
        if not (add_place(a) and add_place(b)):
            continue
        sea = row["kind"] == "sea_lane"
        surface, speed = (sea_surface, MODES["ship"]["speed_km_day"]) if sea else (
            land_surface, MODES[mode]["speed_km_day"])
        cells = row["cells"]
        heights = [float(ground.elevation[cell]) for cell in cells]
        top = int(np.argmax(heights)) if heights else 0
        legs = [(a, b, cells)]
        if not sea and heights and heights[top] >= PASS_M and 0 < top < len(cells) - 1:
            pass_id = f"pass-{row['id']}"
            r, c = cells[top]
            h, w = ground.land.shape
            nodes[pass_id] = {"id": pass_id, "name": Text("{road} pass", road=row["name"]), "kind": "pass",
                              "height_m": int(round(heights[top], -1)),
                              "lat": 90.0 - (r + 0.5) * 180.0 / h, "lon": -180.0 + (c + 0.5) * 360.0 / w,
                              "realm": realm, "beyond": False, "port": False}
            legs = [(a, pass_id, cells[:top + 1]), (pass_id, b, cells[top:])]
        for start, end, run in legs:
            km, days = _timed(ground, surface, run, speed)
            hazards = _hazards(ground, run)
            edges.append({"a": start, "b": end, "kind": "sea" if sea else row["route_class"],
                          "mode": "ship" if sea else mode, "route": row["id"], "name": row["name"],
                          "km": round(km), "days": round(days, 1), "hazards": hazards,
                          "dangerous": bool(set(hazards) - {"a border"})})
    _places_of_power(world_dir, ground, realm, nodes, edges, mode)
    _caves(world_dir, ground, realm, nodes, edges, mode)
    _number(edges, nodes)
    _layout(nodes, ground.grid)
    return {
        "realm": realm, "mode": mode, "mode_label": MODES[mode]["label"],
        "season": season, "season_label": SEASONS[season],
        "nodes": list(nodes.values()), "edges": edges,
        "note": ("Each link is a recorded road, track or sea lane, timed along its own course by the "
                 "Journey Lab's reckoning; sea lanes by ship."),
    }


def _kind(place) -> str:
    return {"Capital": "capital", "Regional centre": "city", "City": "city"}.get(place.get("tier"), "town")


def _order(place) -> Tuple[int, str]:
    return ({"Capital": 0, "Regional centre": 1, "City": 1}.get(place.get("tier"), 2), place["name"])


def _cell(ground, lat, lon):
    h, w = ground.land.shape
    return int(np.clip((90.0 - lat) / 180.0 * h, 0, h - 1)), int((lon + 180.0) / 360.0 * w) % w


def _places_of_power(world_dir, ground, realm, nodes, edges, mode):
    """The realm's places of power, each joined by a track to the nearest
    point, timed as the crow flies over rough going."""
    path = os.path.join(world_dir, "world_features.geojson")
    near = [node for node in nodes.values() if not node["beyond"] and node["kind"] != "pass"]
    if not os.path.isfile(path) or not near:
        return
    owners = [int(ground.realm[_cell(ground, node["lat"], node["lon"])]) for node in near]
    owners = [owner for owner in owners if owner >= 0]
    if not owners:
        return
    home = max(set(owners), key=owners.count)
    with open(path, encoding="utf-8") as handle:
        features = json.load(handle).get("features") or []
    for feature in features:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        if props.get("type") != "Place of Power" or geometry.get("type") != "Point":
            continue
        lon, lat = geometry["coordinates"][:2]
        if int(ground.realm[_cell(ground, lat, lon)]) != home:
            continue
        nearest = min(near, key=lambda node: _km(node, lat, lon, ground.radius, ground.grid))
        km = _km(nearest, lat, lon, ground.radius)
        node_id = str(props.get("id") or f"P{len(nodes)}")
        nodes[node_id] = {"id": node_id, "name": str(props.get("name") or "") or Text("Place of power"),
                          "kind": "power",
                          "lat": float(lat), "lon": float(lon), "realm": realm, "beyond": False, "port": False,
                          "power": str(props.get("kind") or "")}
        # Off the roads the going is rough: half again the crow's distance.
        days = km * 1.5 / float(MODES[mode]["speed_km_day"])
        edges.append({"a": nearest["id"], "b": node_id, "kind": "wild", "mode": mode, "route": None,
                      "name": Text("Off the road to {place}", place=nodes[node_id]["name"]), "km": round(km * 1.5),
                      "days": round(days, 1), "hazards": ["wild magic"], "dangerous": True})


#: The world's caves a pointcrawl visits (world/geosite_caves.py), and what
#: one is called when the world has not named it.
CAVE_KINDS = {"karst_cave": "Cave", "lava_tube": "Lava tube"}


def _cave_sites(world_dir):
    """The world's caves and lava tubes; none if its geosites cannot be read."""
    from .geosites import world_geosites
    try:
        sites = world_geosites(world_dir).get("sites") or []
    except (OSError, KeyError, ValueError, TypeError):
        return []
    return [site for site in sites if site.get("kind") in CAVE_KINDS and site.get("lat") is not None]


def _caves(world_dir, ground, realm, nodes, edges, mode):
    """The realm's great caves and lava tubes, each a point of its own
    joined by a track to the nearest point, timed as a place of power's is."""
    near = [node for node in nodes.values() if not node["beyond"] and node["kind"] not in ("pass", "power", "cave")]
    if not near:
        return
    owners = [int(ground.realm[_cell(ground, node["lat"], node["lon"])]) for node in near]
    owners = [owner for owner in owners if owner >= 0]
    if not owners:
        return
    home = max(set(owners), key=owners.count)
    for site in _cave_sites(world_dir):
        lat, lon = float(site["lat"]), float(site["lon"])
        if int(ground.realm[_cell(ground, lat, lon)]) != home:
            continue
        nearest = min(near, key=lambda node: _km(node, lat, lon, ground.radius, ground.grid))
        km = _km(nearest, lat, lon, ground.radius)
        # The geosite's own id, which a campaign reveals it by.
        node_id = str(site.get("id") or f"cave-{len(nodes)}")
        nodes[node_id] = {"id": node_id, "name": str(site.get("name") or "") or Text(CAVE_KINDS[site["kind"]]),
                          "kind": "cave", "cave": site["kind"], "length_km": site.get("length_km"),
                          "lat": lat, "lon": lon, "realm": realm, "beyond": False, "port": False}
        days = km * 1.5 / float(MODES[mode]["speed_km_day"])
        edges.append({"a": nearest["id"], "b": node_id, "kind": "wild", "mode": mode, "route": None,
                      "name": Text("Off the road to {place}", place=nodes[node_id]["name"]), "km": round(km * 1.5),
                      "days": round(days, 1), "hazards": ["the dark under the ground"], "dangerous": True})


def _km(node, lat, lon, radius, grid=None) -> float:
    if getattr(grid, "plane", False):
        # Straight across a flat world's sheet (world/travel_geometry.py).
        east = grid._nearest((lon - node["lon"]) / 360.0 * grid.width_km, grid.width_km)
        north = grid._nearest((lat - node["lat"]) / 180.0 * grid.height_km, grid.height_km, north=True)
        return float(math.hypot(east, north))
    a, b = math.radians(node["lat"]), math.radians(lat)
    d = math.radians(lon - node["lon"])
    value = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(d / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(min(1.0, value)))


def _number(edges, nodes):
    """Number the links in reading order: by their first point, then their second."""
    order = {node_id: index for index, node_id in enumerate(nodes)}
    edges.sort(key=lambda edge: (min(order[edge["a"]], order[edge["b"]]),
                                 max(order[edge["a"]], order[edge["b"]]), edge["kind"]))
    for number, edge in enumerate(edges, 1):
        edge["n"] = number


def _layout(nodes, grid=None):
    """Place the points as the map has them, then nudge them apart."""
    if not nodes:
        return
    items = list(nodes.values())
    lon0 = math.degrees(math.atan2(np.mean([math.sin(math.radians(n["lon"])) for n in items]),
                                   np.mean([math.cos(math.radians(n["lon"])) for n in items])))
    lat0 = float(np.mean([n["lat"] for n in items]))
    squeeze = max(0.2, math.cos(math.radians(lat0)))
    if getattr(grid, "plane", False):
        # A flat world's frame degrees: a degree across is the sheet's width
        # over 360, a degree down its height over 180, at every row.
        squeeze = (grid.width_km / 360.0) / (grid.height_km / 180.0)
        if not grid.wraps:
            lon0 = 0.0
    raw = np.array([[((n["lon"] - lon0 + 180.0) % 360.0 - 180.0) * squeeze, -n["lat"]] for n in items], float)
    span = np.maximum(raw.max(axis=0) - raw.min(axis=0), 1e-6)
    scale = min((WIDTH - 2 * MARGIN) / span[0], (HEIGHT - 2 * MARGIN) / span[1])
    anchor = (raw - raw.min(axis=0)) * scale
    anchor += (np.array([WIDTH, HEIGHT]) - span * scale) / 2.0
    points = anchor.copy()
    for _ in range(240):
        moved = False
        for i in range(len(points)):
            for j in range(i + 1, len(points)):
                delta = points[j] - points[i]
                gap = float(np.hypot(*delta))
                if gap < MIN_GAP:
                    if gap < 1e-6:
                        delta, gap = np.array([1.0, 0.3]), 1.0
                    push = (MIN_GAP - gap) / 2.0 * delta / gap
                    points[i] -= push
                    points[j] += push
                    moved = True
        points += 0.04 * (anchor - points)
        points[:, 0] = np.clip(points[:, 0], MARGIN / 2, WIDTH - MARGIN / 2)
        points[:, 1] = np.clip(points[:, 1], MARGIN / 2, HEIGHT - MARGIN / 2)
        if not moved:
            break
    for node, (x, y) in zip(items, points):
        node["x"], node["y"] = round(float(x), 1), round(float(y), 1)


def for_players(result: Dict[str, Any], world_dir: str, campaign_id: str = "") -> Dict[str, Any]:
    """What a table may see: points its campaign's fog shows (all, without
    a campaign or fog), links between two shown points, no hazards, and
    places of power only once the campaign has revealed them. The world's
    active campaign unless one is named."""
    from . import campaign_fog
    from .campaign import load_campaigns
    fog, revealed = None, set()
    saved = load_campaigns(world_dir)
    campaign_id = campaign_id or saved.get("active_id") or ""
    if campaign_id:
        found = next((row for row in saved.get("campaigns") or [] if row.get("id") == campaign_id), None)
        if found is None:
            raise LookupError(Text("Unknown campaign"))
        fog, revealed = found.get("fog"), set(found.get("revealed_feature_ids") or [])
    shown = {node["id"] for node in result["nodes"]
             if campaign_fog.visible(fog, node["lon"], node["lat"])
             and (node["kind"] not in ("power", "cave") or node["id"] in revealed)}
    nodes = [dict(node) for node in result["nodes"] if node["id"] in shown]
    for node in nodes:
        node.pop("power", None)
        node.pop("length_km", None)
    edges = [{key: value for key, value in edge.items() if key not in ("hazards", "dangerous")}
             for edge in result["edges"] if edge["a"] in shown and edge["b"] in shown]
    return {**result, "nodes": nodes, "edges": edges, "players": True}


#: Ink for each kind of link and point.
INK, PAPER, SEA, DANGER = "#2c281d", "#fbf8f0", "#2f5d7c", "#9c2a1f"
LINE_STYLES = {"sea": (SEA, (0, (5, 3)), 1.4), "wild": (INK, (0, (1, 2.5)), 1.1),
               "trunk": (INK, "solid", 2.4), "spur": (INK, "solid", 1.8), "track": (INK, "solid", 1.1)}
NODE_STYLES = {"capital": ("s", 11), "city": ("o", 9), "town": ("o", 6.5), "pass": ("^", 8), "power": ("*", 13),
               "cave": ("D", 8)}


def draw(result: Dict[str, Any], fmt: str = "svg", *, title: str = "", language: str = "en") -> bytes:
    """The sheet: points, numbered links with their days and a danger mark;
    its own words in ``language``."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if fmt not in ("svg", "pdf", "png"):
        raise ValueError(Text("The pointcrawl draws as SVG, PDF or PNG"))
    dpi = 100
    fig = plt.figure(figsize=(WIDTH / dpi, HEIGHT / dpi), dpi=dpi)
    axes = fig.add_axes([0, 0, 1, 1])
    axes.set_xlim(0, WIDTH)
    axes.set_ylim(HEIGHT, 0)
    axes.axis("off")
    fig.patch.set_facecolor(PAPER)
    nodes = {node["id"]: node for node in result["nodes"]}
    for edge in result["edges"]:
        a, b = nodes[edge["a"]], nodes[edge["b"]]
        colour, style, width = LINE_STYLES.get(edge["kind"], LINE_STYLES["track"])
        axes.plot([a["x"], b["x"]], [a["y"], b["y"]], color=colour, linestyle=style, linewidth=width, zorder=1)
        mx, my = (a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2
        label = f"{edge['n']} · " + say(Text("{days} d", days=f"{edge['days']:g}"), language) + (
            " !" if edge.get("dangerous") else "")
        axes.text(mx, my, label, ha="center", va="center", fontsize=7.5, zorder=3,
                  color=DANGER if edge.get("dangerous") else INK,
                  bbox={"facecolor": PAPER, "edgecolor": DANGER if edge.get("dangerous") else colour,
                        "boxstyle": "round,pad=0.25", "linewidth": 0.6})
    for node in result["nodes"]:
        marker, size = NODE_STYLES.get(node["kind"], NODE_STYLES["town"])
        face = PAPER if node.get("beyond") else (DANGER if node["kind"] == "power" else INK)
        axes.plot(node["x"], node["y"], marker=marker, markersize=size, markerfacecolor=face,
                  markeredgecolor=INK, markeredgewidth=1.0, zorder=4)
        name = say(node["name"], language) + (f" ({node['height_m']:,} m)" if node.get("height_m") else "")
        axes.text(node["x"], node["y"] - size - 4, name, ha="center", va="bottom", fontsize=8.5, color=INK,
                  zorder=5, style="italic" if node.get("beyond") else "normal",
                  bbox={"facecolor": PAPER, "edgecolor": "none", "pad": 0.6, "alpha": 0.85})
    heading = title or say(Text("{realm}: a pointcrawl", realm=result["realm"]), language)
    axes.text(24, 30, heading, fontsize=15, color=INK, weight="bold", va="top")
    reading = say(Text("{mode}, {season}: days on roads and tracks, by ship on sea lanes.",
                       mode=Text(result["mode_label"]), season=Text(result["season_label"])), language)
    if not result.get("players"):
        reading += "  ! " + say(Text("a dangerous stretch"), language)
    axes.text(24, 62, reading, fontsize=8.5, color=INK, va="top")
    out = io.BytesIO()
    fig.savefig(out, format=fmt, facecolor=PAPER, dpi=dpi)
    plt.close(fig)
    return out.getvalue()


def key_markdown(result: Dict[str, Any], language: str = "en") -> str:
    """The links as a numbered key a game master can read at the table; the
    names the sheet gives its own points (a pass, a place of power) in
    ``language``."""
    names = {node["id"]: say(node["name"], language) for node in result["nodes"]}
    lines = [f"# {result['realm']}: pointcrawl key", "", result["note"], "",
             "| # | From | To | Way | Days | km | Hazards |", "|---|---|---|---|---|---|---|"]
    for edge in result["edges"]:
        hazards = ", ".join(edge.get("hazards") or []) if not result.get("players") else ""
        lines.append(f"| {edge['n']} | {names[edge['a']]} | {names[edge['b']]} | {edge['kind']} | "
                     f"{edge['days']:g} | {edge['km']} | {hazards} |")
    return "\n".join(lines) + "\n"


def foundry_zip(result: Dict[str, Any], *, title: str = "", language: str = "en") -> bytes:
    """A Foundry VTT scene and its background: import the scene JSON onto a
    new scene and upload the picture beside it."""
    name = title or f"{result['realm']} pointcrawl"
    background = "pointcrawl.png"
    nodes = {node["id"]: node for node in result["nodes"]}
    notes = [{"x": node["x"], "y": node["y"], "text": say(node["name"], language)[:80], "entryId": None,
              "texture": {"src": "icons/svg/" + ("tower.svg" if node["kind"] in ("capital", "city")
                                                 else "mountain.svg" if node["kind"] == "pass"
                                                 else "aura.svg" if node["kind"] == "power"
                                                 else "cave.svg" if node["kind"] == "cave" else "village.svg")},
              "iconSize": 32, "fontSize": 22,
              "flags": {"cartovox": {"pointcrawl": node["id"], "kind": node["kind"]}}} for node in result["nodes"]]
    drawings = []
    for edge in result["edges"]:
        a, b = nodes[edge["a"]], nodes[edge["b"]]
        x, y = min(a["x"], b["x"]), min(a["y"], b["y"])
        drawings.append({
            "x": x, "y": y,
            "shape": {"type": "p", "width": abs(a["x"] - b["x"]), "height": abs(a["y"] - b["y"]),
                      "points": [a["x"] - x, a["y"] - y, b["x"] - x, b["y"] - y]},
            "strokeWidth": 4, "strokeColor": DANGER if edge.get("dangerous") else INK, "strokeAlpha": 0.0,
            "text": f"{edge['n']} · {edge['days']:g} d", "fontSize": 20, "textColor": "#ffffff",
            "flags": {"cartovox": {"link": edge["n"], "route": edge.get("route"),
                                   "hazards": edge.get("hazards") or []}},
        })
    scene = {"name": name[:120], "width": WIDTH, "height": HEIGHT, "padding": 0.0,
             "grid": {"type": 0, "size": 100}, "background": {"src": background},
             "notes": notes, "drawings": drawings, "tokenVision": False,
             "flags": {"cartovox": {"generator": "cartovox-pointcrawl", "version": 1}}}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("pointcrawl-scene.json", json.dumps(scene, indent=2))
        archive.writestr(background, draw(result, "png", title=title, language=language))
        archive.writestr("pointcrawl-key.md", key_markdown(result, language))
    return out.getvalue()


def players_or_gm(world_dir: str, result: Dict[str, Any], audience: str, campaign_id: str = "") -> Dict[str, Any]:
    if audience == "players":
        return for_players(result, world_dir, campaign_id)
    if audience not in ("", "gm"):
        raise ValueError(Text("A pointcrawl is for the game master or the players"))
    return result

