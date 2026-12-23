"""How far a traveller gets in so many days from one town, and when word of
something there reaches every other.

One search from the town over the same ground a single journey is costed
on (world/travel.py ``load_ground`` and ``mode_surface``): the going of the
mode in the chosen season, its roads, its rivers' current for a boat and
the season's winds for a flyer. The search is the sailing search of the
decision maps (world/decision_routing.py ``sailing_cost_surface``),
compiled where the library carries it, run over any mode's ground: on
still air and water its step cost is the planner's own, km times the
going, so a day on this map is a day in the Journey Lab's reckoning, by
the quickest way.

A ship sets out from the town's quays, as a sea journey does, and is
timed from them; the walk down to the water is added to every day.

The news table runs the same search for each carrier: a relay courier for
word, a marching column for an army and a caravan's pace for a plague
(it moves with trade, and stops to take hold in every town it reaches).
A port hears by sea as well when that is sooner.
"""

from __future__ import annotations

import csv
import io
import math
import os
import threading
from collections import OrderedDict
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import numpy as np

from .travel_inputs import travel_places
from .travel_settings import APPROACH_WALK, MODES, SEASONS
from .ui_text import Text, say

#: The day bands drawn on the map, in days from the town.
BANDS = (1, 3, 7, 14, 30)

#: Band fills, nearest first: warm to cool, readable on the relief.
BAND_COLOURS = ((122, 38, 32), (196, 92, 44), (231, 165, 70), (126, 160, 112), (70, 112, 150), (112, 84, 134))

#: The news carriers: the mode each moves at, how much slower than the
#: mode's own pace it spreads, and whether it takes ship from a port.
CARRIERS = {
    "news": {"label": "Word by courier", "mode": "courier", "slowing": 1.0, "sea": True},
    "army": {"label": "An army on the march", "mode": "march", "slowing": 1.0, "sea": False},
    "plague": {"label": "A plague", "mode": "caravan", "slowing": 1.6, "sea": True},
}

#: How far the search runs, in days: past this a place is out of reach.
LIMIT_DAYS = 120.0


def _origin(catalog: Dict[str, Any], origin_id: str) -> Dict[str, Any]:
    for place in catalog["places"]:
        if place["id"] == origin_id:
            return place
    raise LookupError(Text("Unknown town"))


def _cell(place, shape):
    h, w = shape
    return int(np.clip(int(place["row"]), 0, h - 1)), int(place["col"]) % w


def _search(ground, surface, seeds, speed_km_day):
    """Days and ground km from the seed cells to every cell the mode can reach."""
    from .decision_routing import sailing_cost_surface
    passable, cost = surface["passable"], np.asarray(surface["cost"], dtype=np.float64)
    planes = surface["planes"]
    if planes is None:
        zeros = np.zeros(passable.shape, dtype=np.float64)
        planes = (zeros, zeros, zeros, zeros)
    planes = tuple(np.ascontiguousarray(np.nan_to_num(np.asarray(plane, dtype=np.float64))) for plane in planes)
    cost = np.where(passable, cost, 1.0)
    distance, _wind, _current, km = sailing_cost_surface(
        passable, np.ascontiguousarray(cost), *planes, seeds, "outbound", ground.radius, with_km=True,
        grid=ground.grid)
    days = distance / float(speed_km_day)
    days[~np.isfinite(days)] = np.inf
    return days, km


def _ship_ground(ground):
    """The sea search's planes: the season's winds and the saved currents."""
    return (np.asarray(ground.season_wind_u, dtype=np.float64), np.asarray(ground.season_wind_v, dtype=np.float64),
            np.asarray(ground.current_u, dtype=np.float64), np.asarray(ground.current_v, dtype=np.float64))


def _quays(ground, cell):
    """The town's quays: the nearest reachable water in each sea, and the
    days the walk to the nearest takes."""
    from .travel_geometry import travel_router
    water = ~ground.land & ~ground.lakes
    if water[cell]:
        return [cell], 0.0
    water_router = travel_router(ground.grid, water, ground.radius)
    walk = travel_router(ground.grid, ground.land & ~ground.lakes, ground.radius)
    reach = max(float(ground.config.get("port_max_coast_km", 160.)), ground.grid.dlat_km)
    access = walk.shore_access(cell, water_router.labels, reach)
    if not access:
        return [], 0.0
    nearest = min(km for km, _path in access.values())
    return [path[-1] for _km, path in access.values()], nearest / float(MODES[APPROACH_WALK]["speed_km_day"])


#: The last few searches, so the panel, its map layer and its downloads
#: share one; keyed by the saved files they read, so a rebuild or a new
#: road is searched afresh.
_KEPT: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_KEEP = 4
_LOCK = threading.Lock()


def _stamp(world_dir: str) -> tuple:
    stamps = []
    for name in ("world_data.npz", "transport_source.json", "world_summary.json",
                 "world_features.geojson", "underworld_edits.json"):
        try:
            stamps.append(os.stat(os.path.join(world_dir, name)).st_mtime_ns)
        except OSError:
            stamps.append(None)
    return tuple(stamps)


_CATALOGS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()


def kept_places(world_dir: str) -> Dict[str, Any]:
    """The towns a search runs between (world/travel_inputs.py), read once
    while the files the searches read stay as they are: reading them parses
    the saved transport, a quarter of a second on a Quick world. Callers
    treat the answer as read-only."""
    key = (os.path.realpath(world_dir), _stamp(world_dir))
    with _LOCK:
        if key in _CATALOGS:
            _CATALOGS.move_to_end(key)
            return _CATALOGS[key]
    found = travel_places(world_dir)
    with _LOCK:
        _CATALOGS[key] = found
        while len(_CATALOGS) > 2:
            _CATALOGS.popitem(last=False)
    return found


def surface_for(world_dir: str, origin_id: str, mode: str = "foot", season: str = "annual",
                *, ground=None, catalog=None) -> Dict[str, Any]:
    """The days and km from one town to every cell, by one mode in one season."""
    key = (os.path.realpath(world_dir), _stamp(world_dir), origin_id, mode, season)
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    found = _surface(world_dir, origin_id, mode, season, ground=ground, catalog=catalog)
    kept = {name: value for name, value in found.items() if name != "ground"}
    kept["ground"] = SimpleNamespace(radius=found["ground"].radius, land=found["ground"].land,
                                     grid=found["ground"].grid)
    with _LOCK:
        _KEPT[key] = kept
        while len(_KEPT) > _KEEP:
            _KEPT.popitem(last=False)
    return kept


def _surface(world_dir, origin_id, mode, season, *, ground=None, catalog=None):
    from .travel import load_ground, mode_surface
    if mode not in MODES:
        raise ValueError(Text("Unknown travel mode"))
    if season not in SEASONS:
        raise ValueError(Text("Unknown travel season"))
    catalog = catalog or travel_places(world_dir)
    origin = _origin(catalog, origin_id)
    if mode not in origin["modes"]:
        raise ValueError(Text("This town cannot set out by that mode"))
    ground = ground or load_ground(world_dir, season)
    surface = mode_surface(ground, mode)
    cell = _cell(origin, ground.land.shape)
    offset = 0.0
    if mode == "ship":
        surface = dict(surface, planes=_ship_ground(ground))
        seeds, offset = _quays(ground, cell)
        if not seeds:
            raise ValueError(Text("This town has no quay on the sea"))
    else:
        if not surface["passable"][cell]:
            raise ValueError(Text("The town has no passable ground in this travel mode"))
        seeds = [cell]
    days, km = _search(ground, surface, seeds, MODES[mode]["speed_km_day"])
    days = np.where(np.isfinite(days), days + offset, np.inf)
    return {"origin": origin, "mode": mode, "season": season, "days": days, "km": km,
            "ground": ground, "catalog": catalog, "passable": surface["passable"]}


def _arrival(days, km, place, passable, mode):
    """A town's days on the surface: its own cell, or for a ship the best
    water beside it."""
    h, w = days.shape
    row, col = _cell(place, days.shape)
    if mode != "ship":
        value = days[row, col]
        return (float(value), float(km[row, col])) if np.isfinite(value) else (None, None)
    best = (math.inf, None)
    for dr in range(-2, 3):
        rr = row + dr
        if not 0 <= rr < h:
            continue
        for dc in range(-2, 3):
            cc = (col + dc) % w
            if passable[rr, cc] and days[rr, cc] < best[0]:
                best = (float(days[rr, cc]), float(km[rr, cc]))
    return best if math.isfinite(best[0]) else (None, None)


def _cell_area_km2(ground):
    h, w = ground.land.shape
    if getattr(ground.grid, "plane", False):
        # A flat world's cells are one size (world/planar_grid.py).
        return np.full((h, w), float(ground.grid.cell_km) ** 2)
    lat = np.radians(90.0 - (np.arange(h) + 0.5) * 180.0 / h)
    band = (2 * math.pi * ground.radius ** 2) * (np.sin(lat + math.pi / h / 2) - np.sin(lat - math.pi / h / 2)) / w
    return np.abs(band)[:, None] * np.ones((1, w))


def _band_days(max_days: int) -> List[int]:
    max_days = max(1, min(int(max_days), int(LIMIT_DAYS)))
    return [band for band in BANDS if band < max_days] + [max_days]


def reach(world_dir: str, origin_id: str, mode: str = "foot", season: str = "annual",
          max_days: int = 30, *, found=None) -> Dict[str, Any]:
    """The day bands from one town and every town within them, nearest first."""
    bands = _band_days(max_days)
    max_days = bands[-1]
    found = found or surface_for(world_dir, origin_id, mode, season)
    days, km, ground = found["days"], found["km"], found["ground"]
    area = _cell_area_km2(ground)
    rows = []
    for place in found["catalog"]["places"]:
        if place["id"] == origin_id or (mode in ("ship", "riverboat") and mode not in place["modes"]):
            continue
        arrived, ground_km = _arrival(days, km, place, found["passable"], mode)
        if arrived is None or arrived > max_days:
            continue
        rows.append({"id": place["id"], "name": place["name"], "tier": place.get("tier"),
                     "realm": place.get("realm"), "lat": place["lat"], "lon": place["lon"],
                     "days": round(arrived, 1), "km": round(ground_km or 0.0)})
    rows.sort(key=lambda row: (row["days"], row["name"]))
    previous = -1.0
    summary = []
    for band in bands:
        inside = (days > previous) & (days <= band)
        summary.append({"days": band, "area_km2": int(round(float(area[inside & found["passable"]].sum()), -2)),
                        "towns": sum(1 for row in rows if previous < row["days"] <= band)})
        previous = float(band)
    origin = found["origin"]
    return {
        "origin": {key: origin.get(key) for key in ("id", "name", "realm", "lat", "lon", "tier")},
        "mode": mode, "mode_label": MODES[mode]["label"],
        "season": season, "season_label": SEASONS[season],
        "max_days": max_days, "bands": summary, "places": rows,
        "note": ("Days by the quickest way over the saved ground, as the Journey Lab reckons them; "
                 "a ship's include the walk to its quay."),
    }


def _bands_rgba(days, bands, *, alpha=150):
    """The bands as an RGBA plane, one colour per band, clear beyond."""
    h, w = days.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    previous = -1.0
    for index, band in enumerate(bands):
        colour = BAND_COLOURS[min(index, len(BAND_COLOURS) - 1)]
        inside = (days > previous) & (days <= band)
        out[inside, :3] = colour
        out[inside, 3] = alpha
        previous = float(band)
    return out


def overlay_png(world_dir: str, origin_id: str, mode: str = "foot", season: str = "annual",
                max_days: int = 30, width: int = 2048) -> bytes:
    """The bands alone, clear elsewhere, on the plate's equirectangular frame:
    the layer the Journey Lab lays over its map."""
    from PIL import Image
    found = surface_for(world_dir, origin_id, mode, season)
    image = Image.fromarray(_bands_rgba(found["days"], _band_days(max_days)), "RGBA")
    image = image.resize((int(width), int(width) // 2), Image.NEAREST)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _key_box(around, labels):
    """The caption in the lower left corner, with every band's colour beside its days."""
    from matplotlib.offsetbox import AnchoredOffsetbox, DrawingArea, HPacker, TextArea
    from matplotlib.patches import Rectangle
    ink = {"fontsize": 9, "color": "#2c281d"}
    parts = [TextArea(around[0].strip(), textprops=ink)]
    for index, label in enumerate(labels):
        colour = tuple(part / 255 for part in BAND_COLOURS[min(index, len(BAND_COLOURS) - 1)])
        swatch = DrawingArea(9, 9)
        swatch.add_artist(Rectangle((0, 0), 9, 9, facecolor=(*colour, 135 / 255), edgecolor="#2c281d", linewidth=0.5))
        parts.append(HPacker(children=[swatch, TextArea(label, textprops=ink)], align="center", pad=0, sep=3))
    if "".join(around[1:]).strip():
        parts.append(TextArea("".join(around[1:]).strip(), textprops=ink))
    box = AnchoredOffsetbox("lower left", child=HPacker(children=parts, align="center", pad=0, sep=8),
                            pad=0.4, borderpad=0.8, prop={"size": 9})
    box.patch.set(facecolor="#fbf8f0", edgecolor="#2c281d")
    box.set_zorder(5)
    return box


def draw_png(world_dir: str, origin_id: str, mode: str = "foot", season: str = "annual",
             max_days: int = 30, width: int = 2400, *, language: str = "en") -> bytes:
    """The bands over the world's relief with a key, as a picture to keep;
    its caption in ``language``."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from .quiet_base_map import quiet_base
    found = surface_for(world_dir, origin_id, mode, season)
    result = reach(world_dir, origin_id, mode, season, max_days, found=found)
    bands = [row["days"] for row in result["bands"]]
    fig = plt.figure(figsize=(width / 200, width / 400), dpi=200)
    axes = fig.add_axes([0, 0, 1, 1])
    base = quiet_base(world_dir)
    if base is not None:
        axes.imshow(base, extent=(-180, 180, -90, 90), aspect="auto", interpolation="bilinear")
    axes.imshow(_bands_rgba(found["days"], bands, alpha=135), extent=(-180, 180, -90, 90),
                aspect="auto", interpolation="nearest")
    near = [row for row in result["places"] if row["tier"] in ("Capital", "City", "Regional centre")][:40]
    if near:
        axes.scatter([row["lon"] for row in near], [row["lat"] for row in near], s=10, c="#fbf8f0",
                     edgecolors="#2c281d", linewidths=0.6, zorder=3)
    origin = result["origin"]
    axes.scatter([origin["lon"]], [origin["lat"]], s=60, marker="*", c="#fbf8f0", edgecolors="#2c281d",
                 linewidths=0.9, zorder=4)
    axes.set_xlim(-180, 180)
    axes.set_ylim(-90, 90)
    axes.axis("off")
    caption = Text("{town}: {mode}, {season} — {key}", town=origin["name"], mode=Text(result["mode_label"]),
                   season=Text(result["season_label"]), key="\0")
    axes.add_artist(_key_box(say(caption, language).split("\0"),
                             ["≤ " + say(Text("{days} d", days=band), language) for band in bands]))
    out = io.BytesIO()
    fig.savefig(out, format="png")
    plt.close(fig)
    return out.getvalue()


def _date_label(calendar, start_day: int, day: int) -> str:
    from .campaign import clock_label
    # The campaign clock's label without its own day count ("Day 3 · ").
    return clock_label(calendar, {"day": day, "start_day_of_year": start_day}).split(" · ", 1)[-1]


def news_spread(world_dir: str, origin_id: str, start_day: int = 0, season: str = "annual",
                carriers: Optional[List[str]] = None) -> Dict[str, Any]:
    """The day word, an army and a plague reach every town from one, by the
    quickest way each can travel; a port hears by sea when that is sooner."""
    from .campaign import world_calendar
    from .travel import load_ground
    carriers = [key for key in (carriers or list(CARRIERS)) if key in CARRIERS] or list(CARRIERS)
    start_day = max(0, int(start_day))
    catalog = travel_places(world_dir)
    origin = _origin(catalog, origin_id)
    ground = load_ground(world_dir, season)
    sea = None
    if "ship" in origin["modes"] and any(CARRIERS[key]["sea"] for key in carriers):
        try:
            sea = surface_for(world_dir, origin_id, "ship", season, ground=ground, catalog=catalog)
        except ValueError:
            sea = None
    columns = {}
    for key in carriers:
        spec = CARRIERS[key]
        land = surface_for(world_dir, origin_id, spec["mode"], season, ground=ground, catalog=catalog)
        columns[key] = (spec, land)
    calendar = world_calendar(world_dir)
    rows = []
    for place in catalog["places"]:
        if place["id"] == origin_id:
            continue
        row = {"id": place["id"], "name": place["name"], "realm": place.get("realm"),
               "port": bool(place.get("port")), "arrivals": {}}
        for key, (spec, land) in columns.items():
            days, _km = _arrival(land["days"], land["km"], place, land["passable"], spec["mode"])
            by = "land"
            if sea is not None and spec["sea"] and "ship" in place["modes"]:
                sea_days, _sea_km = _arrival(sea["days"], sea["km"], place, sea["passable"], "ship")
                if sea_days is not None and (days is None or sea_days < days):
                    days, by = sea_days, "sea"
            if days is None:
                row["arrivals"][key] = None
                continue
            days = days * spec["slowing"]
            day = start_day + int(math.ceil(days))
            row["arrivals"][key] = {"days": round(days, 1), "day": day, "by": by,
                                    "date": _date_label(calendar, start_day, int(math.ceil(days)))}
        if any(row["arrivals"].values()):
            rows.append(row)
    first = carriers[0]
    rows.sort(key=lambda row: ((row["arrivals"].get(first) or {}).get("days", math.inf), row["name"]))
    return {
        "origin": {key: origin.get(key) for key in ("id", "name", "realm", "lat", "lon")},
        "start_day": start_day, "start_date": _date_label(calendar, start_day, 0),
        "season": season, "season_label": SEASONS[season],
        "carriers": [{"id": key, "label": CARRIERS[key]["label"], "mode": CARRIERS[key]["mode"],
                      "mode_label": MODES[CARRIERS[key]["mode"]]["label"]} for key in carriers],
        "places": rows,
        "note": ("Each carrier by the quickest way it can travel; a plague moves at a caravan's pace "
                 "and stops to take hold in every town it reaches, so it spreads slower still."),
    }


def news_days_to(world_dir: str, place_id: str, origin_ids: List[str],
                 season: str = "annual") -> Dict[str, tuple]:
    """How many days word by courier takes to reach one town from each of
    ``origin_ids``, and whether it comes by land or by sea: the news table's
    search run from the town that hears, since a courier's roads, rivers and
    sea lanes are the same both ways (world/living_world.py reads it for the
    news a campaign's town has heard). A town word cannot reach is left out."""
    spec = CARRIERS["news"]
    catalog = kept_places(world_dir)
    place = _origin(catalog, place_id)
    by_id = {row["id"]: row for row in catalog["places"]}
    try:
        land = surface_for(world_dir, place_id, spec["mode"], season, catalog=catalog)
    except ValueError:
        land = None
    sea = None
    if "ship" in place["modes"]:
        try:
            sea = surface_for(world_dir, place_id, "ship", season, catalog=catalog)
        except ValueError:
            sea = None
    out: Dict[str, tuple] = {}
    for origin_id in origin_ids:
        origin = by_id.get(origin_id)
        if origin is None:
            continue
        days, by = (None, "land")
        if land is not None:
            days, _km = _arrival(land["days"], land["km"], origin, land["passable"], spec["mode"])
        if sea is not None and "ship" in origin["modes"]:
            sea_days, _sea_km = _arrival(sea["days"], sea["km"], origin, sea["passable"], "ship")
            if sea_days is not None and (days is None or sea_days < days):
                days, by = sea_days, "sea"
        if days is not None:
            out[origin_id] = (days * spec["slowing"], by)
    return out


def news_csv(result: Dict[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    carriers = result["carriers"]
    writer.writerow(["town", "realm", "port"] + [f"{row['id']} days" for row in carriers]
                    + [f"{row['id']} day" for row in carriers] + [f"{row['id']} by" for row in carriers])
    for row in result["places"]:
        arrivals = [row["arrivals"].get(carrier["id"]) or {} for carrier in carriers]
        writer.writerow([row["name"], row.get("realm") or "", "yes" if row["port"] else "no"]
                        + [value.get("days", "") for value in arrivals]
                        + [value.get("day", "") for value in arrivals]
                        + [value.get("by", "") for value in arrivals])
    return out.getvalue()


def reach_csv(result: Dict[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["town", "tier", "realm", "days", "km"])
    for row in result["places"]:
        writer.writerow([row["name"], row.get("tier") or "", row.get("realm") or "", row["days"], row["km"]])
    return out.getvalue()
