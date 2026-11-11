"""The classic triangular distance chart between a realm's towns.

Each town is searched once per mode over the ground the Journey Lab costs a
journey on (world/travel_reach.py ``surface_for``), and every other town's
days are read off that search: the quickest way, so a pair's days here are
the Journey Lab's Fastest journey between them. The distance is the ground
km of the walker's way.

A pair a mode cannot join (no sea between two ports, an island by land)
reads "—". Downloads: CSV of every pair, Markdown tables, and the chart
itself as SVG or PDF.
"""

from __future__ import annotations

import csv
import io
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence

from .travel_inputs import travel_places
from .travel_settings import MODES, SEASONS
from .ui_text import Text, say

#: The modes a chart gives by default: on foot, by horse and by ship.
DEFAULT_MODES = ("foot", "horse", "ship")

#: How many towns a chart holds, at most and by default.
MAX_TOWNS = 20
DEFAULT_TOWNS = 10


def choose_towns(catalog: Dict[str, Any], *, ids: Sequence[str] = (), realm: str = "",
                 count: int = DEFAULT_TOWNS) -> List[Dict[str, Any]]:
    """The chart's towns: those named, or a realm's capital and its largest
    towns, or the world's capitals."""
    count = max(2, min(int(count), MAX_TOWNS))
    places = catalog["places"]
    if ids:
        by_id = {place["id"]: place for place in places}
        chosen = [by_id[place_id] for place_id in dict.fromkeys(ids) if place_id in by_id]
        if len(chosen) < 2:
            raise LookupError(Text("Choose at least two known towns"))
        return chosen[:MAX_TOWNS]
    if realm:
        # The catalogue lists capitals, then regional centres, then towns by
        # how well they are placed: the realm's own order of importance.
        chosen = [place for place in places if place.get("realm") == realm][:count]
        if len(chosen) < 2:
            raise LookupError(Text("That realm has fewer than two towns"))
        return chosen
    chosen = [place for place in places if place.get("tier") == "Capital"][:count]
    if len(chosen) < 2:
        chosen = places[:count]
    return chosen


#: Recent charts, keyed by the world's saved files and the chart's choices,
#: so the panel and its downloads share one reckoning.
_KEPT: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_LOCK = threading.Lock()


def chart(world_dir: str, *, ids: Sequence[str] = (), realm: str = "", count: int = DEFAULT_TOWNS,
          modes: Optional[Sequence[str]] = None, season: str = "annual") -> Dict[str, Any]:
    """Km and days by each mode between every pair of the chosen towns."""
    from .travel_reach import _stamp
    key = (os.path.realpath(world_dir), _stamp(world_dir), tuple(ids), realm, int(count),
           tuple(modes or ()), season)
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    result = _chart(world_dir, ids=ids, realm=realm, count=count, modes=modes, season=season)
    with _LOCK:
        _KEPT[key] = result
        while len(_KEPT) > 4:
            _KEPT.popitem(last=False)
    return result


def _chart(world_dir, *, ids, realm, count, modes, season):
    from .travel import load_ground
    from .travel_reach import _arrival, surface_for
    if season not in SEASONS:
        raise ValueError(Text("Unknown travel season"))
    modes = [mode for mode in (modes or DEFAULT_MODES) if mode in MODES] or list(DEFAULT_MODES)
    catalog = travel_places(world_dir)
    towns = choose_towns(catalog, ids=ids, realm=realm, count=count)
    ground = load_ground(world_dir, season)
    n = len(towns)
    days = {mode: [[None] * n for _ in range(n)] for mode in modes}
    km = [[None] * n for _ in range(n)]
    for mode in modes:
        for i, town in enumerate(towns):
            if mode not in town["modes"]:
                continue
            try:
                found = surface_for(world_dir, town["id"], mode, season, ground=ground, catalog=catalog)
            except ValueError:
                continue
            for j, other in enumerate(towns):
                if i == j or mode not in other["modes"]:
                    continue
                value, ground_km = _arrival(found["days"], found["km"], other, found["passable"], mode)
                if value is None:
                    continue
                days[mode][i][j] = round(value, 1)
                if mode == "foot":
                    km[i][j] = round(ground_km)
    # One figure per pair: the quicker of the two directions, as a chart
    # prints one number for a pair (a current or a wind can favour one way).
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            row = {"a": towns[i]["id"], "b": towns[j]["id"],
                   "km": _pair(km, i, j), "days": {mode: _pair(days[mode], i, j) for mode in modes}}
            pairs.append(row)
    return {
        "towns": [{key: town.get(key) for key in ("id", "name", "realm", "tier", "lat", "lon", "port")}
                  for town in towns],
        "modes": [{"id": mode, "label": MODES[mode]["label"]} for mode in modes],
        "season": season, "season_label": SEASONS[season], "realm": realm or None,
        "pairs": pairs,
        "note": ("Days by the quickest way over the saved ground, the quicker direction where a current or "
                 "a wind favours one; the distance is the walker's way."),
    }


def _pair(table, i, j):
    values = [value for value in (table[i][j], table[j][i]) if value is not None]
    return min(values) if values else None


def _lookup(result):
    return {(row["a"], row["b"]): row for row in result["pairs"]} | {
        (row["b"], row["a"]): row for row in result["pairs"]}


def chart_csv(result: Dict[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    names = {town["id"]: town["name"] for town in result["towns"]}
    modes = [mode["id"] for mode in result["modes"]]
    writer.writerow(["from", "to", "km"] + [f"{mode} days" for mode in modes])
    for row in result["pairs"]:
        writer.writerow([names[row["a"]], names[row["b"]], "" if row["km"] is None else row["km"]]
                        + ["" if row["days"][mode] is None else row["days"][mode] for mode in modes])
    return out.getvalue()


def _cell(value, unit=""):
    return "—" if value is None else f"{value:g}{unit}"


def chart_markdown(result: Dict[str, Any]) -> str:
    """One triangular table for the distance and one for each mode's days."""
    towns = result["towns"]
    lookup = _lookup(result)
    tables = [("Distance (km)", lambda row: row["km"])] + [
        (f"{mode['label']} (days)", lambda row, key=mode["id"]: row["days"][key]) for mode in result["modes"]]
    lines = [f"# Distances between {len(towns)} towns", "", result["note"], ""]
    for title, value in tables:
        lines += [f"## {title}", "", "| | " + " | ".join(town["name"] for town in towns[:-1]) + " |",
                  "|---" * len(towns) + "|"]
        for i, town in enumerate(towns[1:], 1):
            cells = [_cell(value(lookup[(town["id"], other["id"])])) for other in towns[:i]]
            lines.append(f"| **{town['name']}** | " + " | ".join(cells + [""] * (len(towns) - 1 - i)) + " |")
        lines.append("")
    return "\n".join(lines)


def draw(result: Dict[str, Any], fmt: str = "svg", *, language: str = "en") -> bytes:
    """The staircase chart: each pair's square holds its km and each mode's
    days, the towns named down the diagonal; its own words in ``language``."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    if fmt not in ("svg", "pdf", "png"):
        raise ValueError(Text("The chart draws as SVG, PDF or PNG"))
    towns = result["towns"]
    modes = result["modes"]
    lookup = _lookup(result)
    n = len(towns)
    size = 1.0
    label_w = 3.2
    fig_w = label_w + (n - 1) * size + 0.6
    fig_h = n * size + 1.6
    fig = plt.figure(figsize=(fig_w * 0.62, fig_h * 0.62))
    axes = fig.add_axes([0, 0, 1, 1])
    axes.set_xlim(0, fig_w)
    axes.set_ylim(fig_h, 0)
    axes.axis("off")
    ink, paper, shade = "#2c281d", "#fbf8f0", "#efe7d3"
    fig.patch.set_facecolor(paper)
    axes.text(0.2, 0.55, say(Text("Distances and days between {count} towns", count=n), language),
              fontsize=11, color=ink, weight="bold")
    axes.text(0.2, 0.95, " · ".join(["km"] + [say(Text("{mode} (days)", mode=Text(mode["label"])), language)
                                             for mode in modes]),
              fontsize=7, color=ink)
    top = 1.3
    for i, town in enumerate(towns):
        y = top + i * size
        axes.text(label_w - 0.1, y + size / 2, town["name"], ha="right", va="center", fontsize=8, color=ink)
        for j in range(i):
            other = towns[j]
            x = label_w + j * size
            row = lookup[(town["id"], other["id"])]
            axes.add_patch(Rectangle((x, y), size, size, facecolor=shade if (i + j) % 2 else paper,
                                     edgecolor=ink, linewidth=0.4))
            lines = [_cell(row["km"])] + [_cell(row["days"][mode["id"]]) for mode in modes]
            step = size / (len(lines) + 1)
            for k, text in enumerate(lines):
                axes.text(x + size / 2, y + step * (k + 1), text, ha="center", va="center",
                          fontsize=6.5 if k == 0 else 5.5, color=ink, weight="bold" if k == 0 else "normal")
    # The columns are named where each town's row ends: along the diagonal.
    for j, town in enumerate(towns[:-1]):
        x = label_w + j * size + size / 2
        y = top + (j + 1) * size - 0.04
        axes.text(x, y, town["name"], ha="left", va="bottom", rotation=45, fontsize=6.5, color=ink)
    out = io.BytesIO()
    fig.savefig(out, format=fmt, facecolor=paper, dpi=200 if fmt == "png" else None)
    plt.close(fig)
    return out.getvalue()

