"""Where one good is made, where it is sold, and the roads it travels between.

Read from the markets model (world/markets.py), which already prices every
good at every market along the recorded route from the nearest town that
makes it (``prices[good]``: its origin town, its path of roads, sea lanes
and railways, and the index it fetches). For one good this lists its makers
(every town a market credits with it, and how strongly), every market that
buys it from elsewhere with the price word it fetches there, and each such
purchase as a flow: the route's own course from the maker to the market,
weighted by the good's value at the market. Nothing is simulated or saved;
these are the cheapest ways the model already found.

The commodity sheet is the same reading for every good at once: how many
towns make it, how many markets buy it from elsewhere, and where it is
cheapest and dearest.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

#: route-id prefix -> the transport source's list of courses
ROUTE_LISTS = (("road_", "roads"), ("sea_lane_", "sea_lanes"), ("railway_", "railways"))
MAX_POINTS = 160
WORD_ORDER = {"cheap": 0, "fair": 1, "dear": 2, "rare": 3}


def _read(world_dir: str, name: str) -> Dict[str, Any]:
    from .manifest import read_json
    return read_json(os.path.join(world_dir, name), {}) or {}


class _Courses:
    """The transport source's courses, read once, as latitude and longitude."""

    def __init__(self, world_dir: str):
        source = _read(world_dir, "transport_source.json")
        grid = source.get("grid") or {}
        self.width = float(grid.get("width") or 0) or None
        self.height = float(grid.get("height") or 0) or None
        self.lists = {key: (source.get("settlement") or {}).get(key) or [] for _prefix, key in ROUTE_LISTS}

    def latlon(self, cell: Sequence[float]) -> Tuple[float, float]:
        row, col = float(cell[0]), float(cell[1])
        return (round(90.0 - (row + 0.5) * 180.0 / self.height, 3),
                round(-180.0 + (col + 0.5) * 360.0 / self.width, 3))

    def course(self, path_id: str) -> List[Tuple[float, float]]:
        if not self.width or not self.height:
            return []
        for prefix, key in ROUTE_LISTS:
            if str(path_id).startswith(prefix):
                number = str(path_id)[len(prefix):]
                rows = self.lists.get(key) or []
                if number.isdigit() and 1 <= int(number) <= len(rows):
                    return [self.latlon(cell) for cell in rows[int(number) - 1] if len(cell) >= 2]
        return []


def _join(courses: Sequence[List[Tuple[float, float]]], start: Tuple[float, float]) -> List[Tuple[float, float]]:
    """Courses end to end from ``start``: each turned to begin at the end
    nearest where the last one stopped."""
    line: List[Tuple[float, float]] = [start]
    for course in courses:
        if not course:
            continue
        here = line[-1]
        near = lambda point: (point[0] - here[0]) ** 2 + ((point[1] - here[1] + 180) % 360 - 180) ** 2
        if near(course[-1]) < near(course[0]):
            course = course[::-1]
        line.extend(course)
    if len(line) > MAX_POINTS:
        step = len(line) / MAX_POINTS
        line = [line[int(i * step)] for i in range(MAX_POINTS)] + [line[-1]]
    return line


def _places(world_dir: str) -> Dict[str, Dict[str, Any]]:
    from .settlement_context import settlement_records
    _summary, rows = settlement_records(world_dir)
    return {str(row["id"]): {"id": str(row["id"]), "name": row.get("name") or row["id"],
                             "lat": row.get("lat"), "lon": row.get("lon")} for row in rows if row.get("id")}


def goods_traded(lore: Mapping[str, Any]) -> List[str]:
    found = set()
    for market in lore.get("markets") or []:
        if isinstance(market, Mapping):
            found.update(good for good, price in (market.get("prices") or {}).items()
                         if isinstance(price, Mapping) and price.get("price") is not None)
    return sorted(found)


def flows(world_dir: str, good: str) -> Dict[str, Any]:
    """One good's makers, its buyers and the routes between them."""
    from .markets import GOODS, label
    lore = _read(world_dir, "world_lore.json")
    markets = [row for row in lore.get("markets") or [] if isinstance(row, Mapping)]
    if good not in GOODS and good not in goods_traded(lore):
        raise LookupError(f"No market in this world trades {good!r}")
    places = _places(world_dir)
    courses = _Courses(world_dir)
    makers: Dict[str, Dict[str, Any]] = {}
    for market in markets:
        for row in (market.get("goods_evidence") or {}).get(good) or []:
            town = places.get(str(row.get("settlement")))
            if town is None:
                continue
            entry = makers.setdefault(town["id"], {**town, "weight": 0, "market": market.get("name")})
            entry["weight"] += int(row.get("weight") or 0)
    buyers, lines = [], []
    for market in markets:
        price = (market.get("prices") or {}).get(good)
        seat = places.get(str(market.get("settlement")))
        if not isinstance(price, Mapping) or price.get("price") is None or seat is None:
            continue
        origin = places.get(str(price.get("origin") or ""))
        local = not origin or origin["id"] == seat["id"]
        buyers.append({"id": market.get("id"), "name": market.get("name"), "lat": seat["lat"], "lon": seat["lon"],
                       "price": price["price"], "word": price.get("word") or "", "local": local,
                       "from": price.get("from_name") or "", "origin": origin["name"] if origin else ""})
        if local:
            continue
        # The model records the way from the buying market's seat out to the
        # maker; it is followed from the seat and turned to run to market.
        start = (float(seat["lat"]), float(seat["lon"]))
        path = _join([courses.course(path_id) for path_id in price.get("path_ids") or []], start)[::-1]
        maker = (float(origin["lat"]), float(origin["lon"]))
        if path[0] != maker:
            path.insert(0, maker)
        lines.append({"from": origin["id"], "from_name": origin["name"], "to": market.get("id"),
                      "to_name": market.get("name"), "value": price["price"], "word": price.get("word") or "",
                      "distance_km": price.get("distance_km"), "straight": not price.get("path_ids"),
                      "points": [[lat, lon] for lat, lon in path]})
    buyers.sort(key=lambda row: (WORD_ORDER.get(row["word"], 9), row["price"]))
    top = max((line["value"] for line in lines), default=1.0) or 1.0
    for line in lines:
        line["weight"] = round(line["value"] / top, 3)
    lines.sort(key=lambda line: line["value"])
    return {"schema_version": 1, "good": good, "label": label(good),
            "category": GOODS.get(good, ("", ""))[1],
            "makers": sorted(makers.values(), key=lambda row: (-row["weight"], row["name"])),
            "markets": buyers, "flows": lines,
            "caveat": "The cheapest ways the markets model found from each good's nearest maker; "
                      "no cargo, demand or shipments are modelled."}


def commodity_sheet(world_dir: str) -> Dict[str, Any]:
    """Every traded good: how many make it, who buys it, where it is cheap and dear."""
    from .markets import CATEGORY_LABELS, GOODS, label
    lore = _read(world_dir, "world_lore.json")
    markets = [row for row in lore.get("markets") or [] if isinstance(row, Mapping)]
    rows = []
    for good in goods_traded(lore):
        makers = {str(row.get("settlement")) for market in markets
                  for row in (market.get("goods_evidence") or {}).get(good) or []}
        priced = [(float(price["price"]), market.get("name"), price.get("word") or "",
                   str(price.get("origin") or "") != str(market.get("settlement")))
                  for market in markets for price in [(market.get("prices") or {}).get(good)]
                  if isinstance(price, Mapping) and price.get("price") is not None]
        if not priced:
            continue
        priced.sort()
        rows.append({"id": good, "label": label(good),
                     "category": CATEGORY_LABELS.get(GOODS.get(good, ("", ""))[1], ""),
                     "makers": len(makers), "markets": len(priced),
                     "bought_in": sum(1 for row in priced if row[3]),
                     "cheapest": {"market": priced[0][1], "word": priced[0][2]},
                     "dearest": {"market": priced[-1][1], "word": priced[-1][2]}})
    order = list(CATEGORY_LABELS.values())
    rows.sort(key=lambda row: (order.index(row["category"]) if row["category"] in order else 99, row["label"]))
    return {"schema_version": 1, "goods": rows}


def sheet_csv(sheet: Mapping[str, Any]) -> str:
    import csv
    import io
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["good", "group", "towns making it", "markets selling it", "markets buying it in",
                     "cheapest at", "dearest at"])
    for row in sheet.get("goods") or []:
        writer.writerow([row["label"], row["category"], row["makers"], row["markets"], row["bought_in"],
                         f"{row['cheapest']['market']} ({row['cheapest']['word']})",
                         f"{row['dearest']['market']} ({row['dearest']['word']})"])
    return out.getvalue()


def _base_map(world_dir: str):
    """A quiet base for the flows: parchment land shaded by its height, pale sea."""
    import numpy as np
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path) as archive:
        if "elevation" not in archive.files or "land" not in archive.files:
            return None
        elevation = np.asarray(archive["elevation"], dtype=float)
        land = np.asarray(archive["land"]).astype(bool)
    north, east = np.gradient(elevation)
    slope = east - north
    shade = np.clip(1.0 + 0.18 * slope / (np.percentile(np.abs(slope[land]), 99) + 1e-9 if land.any() else 1.0),
                    0.8, 1.15)
    height = np.clip(elevation / 4000.0, 0.0, 1.0)
    rgb = np.empty(elevation.shape + (3,))
    sea = np.array([0.80, 0.87, 0.90])
    low, high = np.array([0.93, 0.89, 0.78]), np.array([0.78, 0.70, 0.58])
    rgb[:] = sea
    tone = low + (high - low) * height[..., None]
    rgb[land] = np.clip(tone[land] * shade[land][:, None], 0.0, 1.0)
    return rgb


def draw_png(world_dir: str, good: str, width: int = 2400) -> bytes:
    """The flows over the world's relief, as a picture to keep or print."""
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    result = flows(world_dir, good)
    fig = plt.figure(figsize=(width / 200, width / 400), dpi=200)
    axes = fig.add_axes([0, 0, 1, 1])
    base = _base_map(world_dir)
    if base is not None:
        axes.imshow(base, extent=(-180, 180, -90, 90), aspect="auto", interpolation="bilinear")
    for line in result["flows"]:
        points = line["points"]
        lons = [point[1] for point in points]
        lats = [point[0] for point in points]
        axes.plot(lons, lats, color="#7a2f12", linewidth=0.6 + 3.0 * line["weight"], alpha=0.85,
                  solid_capstyle="round")
        if len(points) >= 2:
            axes.annotate("", xy=(lons[-1], lats[-1]), xytext=(lons[-2], lats[-2]),
                          arrowprops={"arrowstyle": "-|>", "color": "#7a2f12", "lw": 1.0})
    if result["makers"]:
        axes.scatter([row["lon"] for row in result["makers"]], [row["lat"] for row in result["makers"]],
                     s=[8 + 4 * min(10, row["weight"]) for row in result["makers"]], c="#e9b949",
                     edgecolors="#2c281d", linewidths=0.5, zorder=3)
    bought = [row for row in result["markets"] if not row["local"]]
    if bought:
        axes.scatter([row["lon"] for row in bought], [row["lat"] for row in bought], s=26, marker="s",
                     c="#fbf8f0", edgecolors="#7a2f12", linewidths=1.0, zorder=4)
    axes.set_xlim(-180, 180)
    axes.set_ylim(-90, 90)
    axes.axis("off")
    axes.text(-176, -86, f"Trade in {result['label']}", fontsize=12, color="#2c281d",
              bbox={"facecolor": "#fbf8f0", "edgecolor": "#2c281d", "boxstyle": "square,pad=0.4"})
    out = io.BytesIO()
    fig.savefig(out, format="png")
    plt.close(fig)
    return out.getvalue()
