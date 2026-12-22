"""A drawn journey over a region's own ground (world/travel_drawn.py).

The line is straight on the region's map from point to point. Its hours are
the ones the region's route finding counts a step by (world/region_travel.py
``search``): the ground's or road's pace, Tobler's share for the slope, the
wait at a river's edge, a river's current. Where the party cannot go it takes
one stated assumption: the sea by ship and a lake by boat, a broad river with
no crossing by ferry, a slope past its limit at a scramble, and land on foot
for a boat or a ship.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any, Dict, List, Sequence

import numpy as np

from .region_travel import (
    APPROACH, BACK_PREFIX, FERRY_KMH, FERRY_WAIT_H, MODES, PROFILES, SEASONS, RegionTravelError, _crossings,
    _profile, _road_shares, _wait_on_entering, face_region, ground, hours_per_day, land_speeds, tobler)
from .travel_drawn import DrawnLine, drawn_points, line_end
from .ui_text import Figure, Text

#: A slope too steep for the party, up or down it with hands and ropes (km/h).
SCRAMBLE_KMH = 1.0
#: An end this near a place is that place; within the second reach it is
#: said to be near it (km, and the first at least two working cells).
AT_PLACE_KM = 0.5
NEAR_PLACE_KM = 25.0
#: How a stretch goes: overland, on a river or lake, at sea.
LAND, RIVER, SEA = 0, 1, 2


def _chart(g) -> SimpleNamespace:
    """The region's map in working cells: a sheet with no seam."""
    def of(lon, lat):
        x, y = g.finest.frame.forward_km(np.atleast_1d(np.asarray(lat, dtype=float)),
                                         np.atleast_1d(np.asarray(lon, dtype=float)))
        return (np.asarray(x) - g.x_min_km) / g.cell_km, (g.y_max_km - np.asarray(y)) / g.cell_km

    def degrees(x, y):
        lat, lon = g.finest.frame.inverse_km(np.atleast_1d(g.x_min_km + np.asarray(x, dtype=float) * g.cell_km),
                                             np.atleast_1d(g.y_max_km - np.asarray(y, dtype=float) * g.cell_km))
        return float(np.asarray(lon)[0]), float(np.asarray(lat)[0])

    def km(x0, y0, x1, y1):
        return np.hypot(np.asarray(x1) - x0, np.asarray(y1) - y0) * g.cell_km
    return SimpleNamespace(h=g.h, w=g.w, wraps=False, wraps_y=False, of=of, degrees=degrees, km=km,
                           eastward=lambda dx, _y: dx)


def _geometry(g, line: DrawnLine, keep: np.ndarray) -> Dict[str, Any]:
    return {"type": "LineString", "coordinates": line._points(keep),
            "fractions": [g.fraction(float(line.y[i]) - 0.5, float(line.x[i]) - 0.5) for i in keep]}


def _runs(values: Sequence[Any]):
    begin = 0
    for i in range(1, len(values) + 1):
        if i == len(values) or values[i] != values[begin]:
            yield begin, i - 1, values[begin]
            begin = i


def _conveyance(held, kind: str, rows, cols) -> np.ndarray:
    """How each cell of the line is gone over: overland, by boat or by ship."""
    g = held["g"]
    sea, inland = g.sea[rows, cols], held["navigable"][rows, cols]
    if kind == "river":
        return np.where(sea | inland, RIVER, LAND)
    if kind == "sea":
        return np.where(sea, SEA, np.where(inland, RIVER, LAND))
    return np.where(sea, SEA, np.where(g.lake[rows, cols], RIVER, LAND))


def solve_drawn(world_dir: str, points: Any, mode: str = "foot", season: str = "annual",
                party_size: int = 4, face: str = "front") -> Dict[str, Any]:
    """The journey along a line drawn on a region world's map, as
    ``region_travel.solve`` gives a found one; ``face`` "back" is drawn on
    the other side of a two-sided disc."""
    if mode not in MODES:
        raise RegionTravelError(Text("Unknown travel mode for a region"))
    if season not in SEASONS:
        raise RegionTravelError(Text("Unknown travel season"))
    drawn = drawn_points(points)
    rid, level = face_region(world_dir, face)
    prefix = BACK_PREFIX if face == "back" else ""
    held = ground(world_dir, rid, level)
    g = held["g"]
    chart = _chart(g)
    x, y = chart.of([p[0] for p in drawn], [p[1] for p in drawn])
    # Half a cell's grace at the frame's edge, for a point set on it.
    if not (np.isfinite(x).all() and np.isfinite(y).all()
            and x.min() >= -0.5 and y.min() >= -0.5 and x.max() <= g.w + 0.5 and y.max() <= g.h + 0.5):
        raise RegionTravelError(Text("The line leaves this region's map; draw it within the map"))
    line = DrawnLine(chart, x, y)
    path = line.path
    rows, cols = np.array(path).T
    flat = [int(r) * g.w + int(c) for r, c in path]
    kind = MODES[mode]["kind"]
    how = _conveyance(held, kind, rows, cols)

    # A passage shorter than a cell is a step over the water's edge.
    cell_km = path.cell_km()
    for begin, end, _value in list(_runs(how.tolist())):
        if 0 < begin and end < len(how) - 1 and cell_km[begin:end + 1].sum() < g.cell_km:
            how[begin:end + 1] = how[begin - 1]

    gait = mode if kind == "land" else APPROACH
    spec = MODES[gait]
    pace = land_speeds(held, gait, season)[rows, cols]
    wait = _wait_on_entering(held)[rows, cols]
    river = held["river"][rows, cols]
    on_road = held["roads"][rows, cols] > 0
    assumed: List[Any] = [None] * len(path)
    if kind == "land":
        assumed = ["sea" if v == SEA else "lake" if v == RIVER else None for v in how]
    elif kind == "sea":
        assumed = ["land" if v == LAND else "lake" if v == RIVER else None for v in how]
    else:
        assumed = ["land" if v == LAND else "sea" if g.sea[r, c] else None
                   for v, r, c in zip(how, rows, cols)]
    # A broad river with no crossing of its own is taken as a ferry's.
    ferried = (how == LAND) & river & (pace <= 0.0)
    pace = np.where(ferried, FERRY_KMH, pace)
    wait = np.where(ferried, FERRY_WAIT_H, wait)
    # Past the region's border, and at the water's edge, open country.
    pace = np.where(pace <= 0.0, spec["speeds"]["open"] * held["terrain"][rows, cols], pace)
    z = g.elevation[rows, cols]
    hours = np.zeros((len(path) - 1, 2))
    steep = np.zeros(len(path) - 1, dtype=bool)
    boat, ship = MODES["boat"], MODES["ship"]
    for i in range(len(path) - 1):
        lengths = (path.before[i], path.after[i])
        for side, j in enumerate((i, i + 1)):
            if how[j] == SEA:
                speed = ship["speed"]
            elif how[j] == RIVER:
                drop = z[i + 1] - z[i] if how[i] == how[i + 1] else 0.0
                speed = (boat["downstream"] if drop < -0.5 else boat["upstream"] if drop > 0.5
                         else boat["still"])
            else:
                speed = pace[j]
            hours[i, side] = lengths[side] / speed
        if how[i] == LAND and how[i + 1] == LAND:
            across = math.hypot(rows[i + 1] - rows[i], cols[i + 1] - cols[i]) * g.cell_km or g.cell_km
            slope = (z[i + 1] - z[i]) / (across * 1000.0)
            steepest = spec["max_slope"] * (2.0 if on_road[i] and on_road[i + 1] else 1.0)
            if abs(slope) > steepest and not (river[i] or river[i + 1]):
                steep[i] = True
                hours[i] = np.maximum(hours[i], np.array(lengths) / SCRAMBLE_KMH)
            else:
                hours[i] /= tobler(max(-steepest, min(steepest, slope)), spec["slope"])
            if river[i + 1] and not river[i]:
                hours[i, 1] += wait[i + 1]
    cell_hours = np.zeros(len(path))
    cell_hours[:-1] += hours[:, 0]
    cell_hours[1:] += hours[:, 1]

    def day_of(way):
        return hours_per_day(way, float(drawn[0][1]), season, held["sky"], held.get("always_day", False))

    # The way in legs, each by what carries the party there.
    ways = {LAND: gait, RIVER: "boat", SEA: "ship"}
    legs, crossings, land_steps, land_cells = [], [], [], []
    for begin, end, value in _runs(how.tolist()):
        way = ways[value]
        km = float(cell_km[begin:end + 1].sum())
        spent = float(cell_hours[begin:end + 1].sum())
        legs.append({"mode": way, "mode_label": MODES[way]["label"], "kind": MODES[way]["kind"],
                     "from": None, "to": None, "distance_km": round(km, 2), "travel_hours": round(spent, 2),
                     "hours_per_day": day_of(way), "travel_days": round(spent / day_of(way), 2),
                     "route": _geometry(g, line, line.kept_between(begin, end))})
        if value == LAND:
            for row in _crossings(held, flat[begin:end + 1]):
                if not row["on_road"] and row["river_width_m"] > spec["ford_m"]:
                    row["kind"] = "ferry"
                crossings.append(row)
            # Between two land legs lies the water, which is no road.
            if land_cells:
                land_steps.append(0.0)
            land_cells += flat[begin:end + 1]
            land_steps += path.edge_km[begin:end].tolist()
    shares = (_road_shares(held, land_cells, land_steps)
              if len(land_cells) > 1 and sum(land_steps) > 0 else [])

    crossed: Dict[str, Dict[str, Any]] = {}

    def note(what, by, km, spent, stretch):
        row = crossed.setdefault(what, {"kind": what, "km": 0.0, "hours": 0.0, "by": by, "stretches": []})
        row["km"] += km
        row["hours"] += spent
        row["stretches"].append(line.stretch(*stretch))
    by = {"sea": "boat" if mode == "boat" else "ship", "lake": "boat", "land": APPROACH}
    for begin, end, what in _runs(assumed):
        if what:
            note(what, by[what], float(cell_km[begin:end + 1].sum()),
                 float(cell_hours[begin:end + 1].sum()), (begin, end))
    for begin, end, yes in _runs((ferried & (how == LAND)).tolist()):
        if yes:
            note("river", "ferry", float(cell_km[begin:end + 1].sum()),
                 float(cell_hours[begin:end + 1].sum()), (begin, end))
    for begin, end, yes in _runs(steep.tolist()):
        if yes:
            note("steep", gait, float(path.edge_km[begin:end + 1].sum()),
                 float(hours[begin:end + 1].sum()), (begin, end + 1))
    assumptions = [{**row, "km": round(row["km"], 2), "hours": round(row["hours"], 2),
                    "share": round(row["km"] / (line.km or 1.0), 3),
                    "km_hour": round(row["km"] / row["hours"], 1) if row["hours"] > 0 else None}
                   for row in sorted(crossed.values(), key=lambda row: -row["km"])]

    tier = {"capital": "Capital", "city": "City", "town": "Town", "village": "Village",
            "hamlet": "Hamlet", "castle": "Castle"}
    places = [{"id": prefix + p["id"], "name": p["name"], "tier": tier.get(p["class"], p["class"]),
               "class": p["class"], "port": bool(p.get("port")), "cell": p["work_cell"]}
              for p in held["record"]["places"]]

    def end_at(which, i):
        px, py = float(line.x[i]), float(line.y[i])
        end = line_end(which, *drawn[0 if which == "start" else -1], places, lambda found: np.hypot(
            np.array([row["cell"][1] + 0.5 for row in found]) - px,
            np.array([row["cell"][0] + 0.5 for row in found]) - py) * g.cell_km,
            at_km=max(AT_PLACE_KM, 2.0 * g.cell_km), near_km=NEAR_PLACE_KM)
        end.pop("cell", None)
        end["at"] = g.fraction(py - 0.5, px - 0.5)
        return end
    start, finish = end_at("start", 0), end_at("end", -1)
    legs[0]["from"], legs[-1]["to"] = start["name"], finish["name"]
    total_hours = float(cell_hours.sum())
    days = sum(leg["travel_hours"] / leg["hours_per_day"] for leg in legs)
    counts = {name: sum(1 for row in crossings if row["kind"] == name) for name in ("bridge", "ford", "ferry")}
    grid_note = Text("Your line, followed exactly as you drew it, over the region's own {width}×{height} ground "
                     "of {size} m cells. Times are estimates.",
                     width=g.w, height=g.h, size=Figure(g.cell_km * 1000, ".0f"))
    door_to_door = ({"legs": legs, "distance_km": round(line.km, 2), "travel_hours": round(total_hours, 2),
                     "travel_days": round(days, 2)} if len(legs) > 1 else None)
    profile = "balanced"
    return {
        "scope": "region", "region": rid, "level": level, **({"face": face} if prefix else {}),
        "start": start, "end": finish,
        "mode": mode, "mode_label": MODES[mode]["label"],
        "season": season, "season_label": SEASONS[season],
        "profile": profile, "profile_label": PROFILES[profile]["label"],
        "profile_description": PROFILES[profile]["description"],
        "party_size": max(1, min(50, int(party_size or 4))),
        "year": None, "history_branch": "canon",
        "distance_km": round(line.km, 2),
        "straight_km": round(float(chart.km(line.x[0], line.y[0], line.x[-1], line.y[-1])), 2),
        "travel_hours": round(total_hours, 2), "travel_days": round(days, 2),
        "hours_per_day": day_of(mode),
        "crossings": crossings, "crossing_counts": counts, "river_crossings": len(crossings),
        "road_share": round(sum(row["share"] for row in shares if row["kind"] != "open"), 3) if shares else None,
        "route_kinds": [row for row in shares if row["kind"] != "open"],
        "ground_kinds": shares,
        "elevation_profile": _profile(held, land_cells, land_steps) if len(land_cells) > 1 else None,
        "legs": legs, "door_to_door": door_to_door,
        "route": _geometry(g, line, line.kept()),
        "journal": [], "alternatives": [], "hazards": [],
        "drawn": {"points": [list(point) for point in drawn], "crossings": assumptions},
        "grid_note": grid_note,
        "i18n": {"grid_note": grid_note.message()},
    }
