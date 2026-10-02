"""The political map at any year of a Living History run, and why a border is where it is.

The event log is authoritative for what happened; this module turns it into
what a year *looked like*. A run's ownership changes are kept as a list of
``[year, parcel, realm]`` rows with a full keyframe every
:data:`KEYFRAME_YEARS`, so the map at a year is the keyframe before it plus
the few changes since -- the scrubber never replays the run. The same data
drives the browser, which redraws a year from parcel outlines it fetched
once (``history_eras.json``), and the server, which answers the border tracer.

The **border tracer** is the cell inspector's "why is this cell wet?" applied
to politics: click a border in a year and it walks back through the events
that produced each side -- the conquest, the secession, the drought behind
them -- and ends at the ground the line itself runs along: the ridge, the
river or the empty country between two peoples' farmland, measured from the
saved world.
"""
from __future__ import annotations

import bisect
import colorsys
import math
import os
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

KEYFRAME_YEARS = 50


def realm_colour(index: int) -> str:
    """A distinct, quiet colour per realm (golden-angle hues)."""
    hue = (index * 0.618033988749895 + 0.07) % 1.0
    light = 0.55 if index % 2 else 0.62
    sat = 0.42 if index % 3 else 0.5
    r, g, b = colorsys.hls_to_rgb(hue, light, sat)
    return "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))


def build_timeline(initial: Sequence[int], changes: Sequence[Sequence[int]], start_year: int,
                   end_year: int) -> Dict[str, Any]:
    """Keyframes and changes, sorted, for reading the owners at any year."""
    owner = np.asarray(initial, np.int32).copy()
    rows = sorted(([int(y), int(p), int(r)] for y, p, r in changes), key=lambda row: row[0])
    keyframes = []
    index = 0
    for year in range(start_year, end_year + 1, KEYFRAME_YEARS):
        while index < len(rows) and rows[index][0] < year:
            owner[rows[index][1]] = rows[index][2]
            index += 1
        keyframes.append({"year": year, "owner": owner.tolist()})
    return {"initial": [int(v) for v in initial], "keyframes": keyframes, "changes": rows}


def owners_at(timeline: Mapping[str, Any], year: int) -> np.ndarray:
    """Who held each parcel at the end of ``year`` (changes in that year included)."""
    frames = timeline.get("keyframes") or []
    years = [frame["year"] for frame in frames]
    k = bisect.bisect_right(years, year) - 1
    if k < 0:
        owner = np.asarray(timeline["initial"], np.int32).copy()
        floor = -math.inf
    else:
        owner = np.asarray(frames[k]["owner"], np.int32).copy()
        floor = frames[k]["year"]
    changes = timeline.get("changes") or []
    start = bisect.bisect_left([row[0] for row in changes], floor) if floor != -math.inf else 0
    for y, p, r in changes[start:]:
        if y > year:
            break
        if y >= floor:
            owner[p] = r
    return owner


def towns_at(towns: Sequence[Mapping[str, Any]], year: int) -> List[Dict[str, Any]]:
    """Each town that stood in ``year``, under the name it had then."""
    out = []
    for town in towns:
        if town.get("founded") is not None and town["founded"] > year:
            continue
        if town.get("ended") is not None and town["ended"] <= year:
            continue
        name = town["name"]
        for when, called in town.get("names") or []:
            if when is None or when <= year:
                name = called
        out.append({"id": town["id"], "name": name, "lon": town["lon"], "lat": town["lat"]})
    return out


def realms_at(realms: Sequence[Mapping[str, Any]], owner: np.ndarray, areas: np.ndarray,
              land_km2: float) -> List[Dict[str, Any]]:
    held = np.bincount(owner[owner >= 0], weights=areas[owner >= 0], minlength=len(realms))
    out = []
    for index, realm in enumerate(realms):
        if held[index] <= 0:
            continue
        out.append({"index": index, "id": realm["id"], "name": realm["name"],
                    "area_km2": round(float(held[index])), "share": round(float(held[index] / land_km2), 5)})
    return sorted(out, key=lambda row: -row["area_km2"])


# ---------------------------------------------------------------------------
# The border tracer
# ---------------------------------------------------------------------------

def _point_segment_km(lon: float, lat: float, line: Sequence[Sequence[float]]) -> float:
    best = math.inf
    scale = math.cos(math.radians(lat))
    for (x0, y0), (x1, y1) in zip(line, line[1:]):
        dx0 = ((x0 - lon + 540) % 360 - 180) * scale
        dx1 = ((x1 - lon + 540) % 360 - 180) * scale
        dy0, dy1 = y0 - lat, y1 - lat
        vx, vy = dx1 - dx0, dy1 - dy0
        length = vx * vx + vy * vy
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(dx0 * vx + dy0 * vy) / length))
        px, py = dx0 + t * vx, dy0 + t * vy
        best = min(best, math.hypot(px, py))
    if len(line) == 1:
        x0, y0 = line[0]
        best = math.hypot(((x0 - lon + 540) % 360 - 180) * scale, y0 - lat)
    return best * 111.2


def ownership_steps(parcel: int, year: int, timeline: Mapping[str, Any]) -> List[Tuple[int, int, int]]:
    """Every change of owner a parcel saw up to ``year``: (year, from, to), newest first."""
    owner = int(timeline["initial"][parcel])
    steps = []
    for y, p, r in timeline.get("changes") or []:
        if y > year:
            break
        if p == parcel and r != owner:
            steps.append((y, owner, r))
            owner = r
    return steps[::-1]


def edge_geography(world_dir: str, labels: np.ndarray, a: int, b: int, step: int,
                   parcels: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """What the ground does along the edge between two parcels, from the saved world."""
    H, W = labels.shape
    right = np.roll(labels, -1, axis=1)
    on_edge = np.zeros((H, W), bool)
    pair = ((labels == a) & (right == b)) | ((labels == b) & (right == a))
    on_edge |= pair | np.roll(pair, 1, axis=1)
    below = np.zeros((H, W), bool)
    vertical = ((labels[:-1] == a) & (labels[1:] == b)) | ((labels[:-1] == b) & (labels[1:] == a))
    below[:-1] |= vertical
    below[1:] |= vertical
    on_edge |= below
    rows, cols = np.nonzero(on_edge)
    evidence: Dict[str, Any] = {"edge_cells": int(rows.size)}
    if not rows.size:
        return {"text": "The two sides do not share ground.", "evidence": evidence}
    elevation = drainage = suitability = None
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            elevation = np.asarray(data["elevation"]) if "elevation" in data.files else None
            drainage = np.asarray(data["drainage_km2"]) if "drainage_km2" in data.files else None
            suitability = np.asarray(data["suitability"]) if "suitability" in data.files else None
    except (OSError, ValueError, KeyError):
        pass

    def fine(values: np.ndarray, how: str) -> np.ndarray:
        out = []
        for r, c in zip(rows.tolist(), cols.tolist()):
            block = values[r * step:(r + 1) * step, c * step:(c + 1) * step]
            out.append(float(np.nanmax(block) if how == "max" else np.nanmean(block)))
        return np.asarray(out)
    texts = []
    side_elev = np.mean([parcels[a]["elevation"], parcels[b]["elevation"]])
    if elevation is not None:
        crest = fine(elevation, "max")
        ridge = float(np.percentile(crest, 75))
        evidence.update({"edge_elevation_m": round(ridge), "sides_elevation_m": round(float(side_elev))})
        if ridge - side_elev >= 400:
            texts.append(f"it runs along high ground rising to about {ridge:,.0f} m, {ridge - side_elev:,.0f} m above "
                         "the country on either side, which the realms' growth found dear to cross")
    if drainage is not None:
        flow = fine(drainage, "max")
        biggest = float(flow.max())
        evidence["edge_drainage_km2"] = round(biggest)
        if biggest >= 60_000:
            texts.append(f"it follows a river draining {biggest:,.0f} km², a crossing of its own")
    if suitability is not None:
        empty = float(np.mean(fine(suitability, "mean")))
        evidence["edge_suitability"] = round(empty, 3)
        sides = [parcels[a].get("suitability", empty), parcels[b].get("suitability", empty)]
        if empty < 0.6 * float(np.mean(sides)):
            texts.append(f"it crosses poor ground (settlement suitability {empty:.2f} against {np.mean(sides):.2f} "
                         "in the farmland either side), where neither people had reason to settle")
    if not texts:
        texts.append("it falls where the two realms' growth from their seats met on open ground, about halfway "
                     "by the cost of travel between them")
    return {"text": "The line itself: " + "; ".join(texts) + ".", "evidence": evidence}


def trace_border(world_dir: str, run: Mapping[str, Any], eras: Mapping[str, Any], labels: np.ndarray,
                 lon: float, lat: float, year: int) -> Dict[str, Any]:
    """Walk back through the events that put a border where it is in ``year``."""
    from .history_ground import gc_km

    timeline = eras["owners"]
    realms = eras["realms"]
    parcels = run["parcels"]
    H, W = labels.shape
    r = int(np.clip((90.0 - lat) / 180.0 * H, 0, H - 1))
    c = int(np.clip((lon + 180.0) / 360.0 * W, 0, W - 1)) % W
    here = int(labels[r, c])
    if here < 0:
        for d in range(1, 4):
            window = labels[max(0, r - d):r + d + 1][:, [(c + dc) % W for dc in range(-d, d + 1)]]
            found = window[window >= 0]
            if found.size:
                values, counts = np.unique(found, return_counts=True)
                here = int(values[np.argmax(counts)])
                break
    if here < 0:
        return {"found": False, "message": "That is open water; click on or beside a border on land."}
    owner = owners_at(timeline, year)
    edges = {(int(a), int(b)): lines for a, b, lines in eras["geometry"]["edges"]}
    candidates = []
    for (a, b), lines in edges.items():
        if here not in (a, b):
            continue
        other = b if a == here else a
        if owner[other] == owner[here]:
            continue
        distance = min(_point_segment_km(lon, lat, line) for line in lines)
        candidates.append((distance, other, lines))
    name = lambda index: realms[index]["name"] if index >= 0 else "no realm"  # noqa: E731
    if not candidates:
        return {"found": False, "parcel": here, "owner": name(int(owner[here])),
                "message": f"No border here in year {year}: {name(int(owner[here]))} holds all the ground around."}
    distance, other, lines = min(candidates, key=lambda row: row[0])
    a_owner, b_owner = int(owner[here]), int(owner[other])
    by_change: Dict[Tuple[int, int], List[Mapping[str, Any]]] = {}
    for row in run["events"]:
        for p, _old, _new in row.get("parcels") or []:
            by_change.setdefault((int(row["year"]), int(p)), []).append(row)
    steps: Dict[str, Dict[str, Any]] = {}
    for side in (here, other):
        for y, before, after in ownership_steps(side, year, timeline):
            for row in by_change.get((y, side), [])[:1]:
                entry = steps.setdefault(row["id"], {
                    "year": row["year"], "id": row["id"], "kind": row["kind"], "title": row["title"],
                    "causes": row.get("causes") or [], "consequence": row.get("consequence") or "",
                    "places": []})
                entry["places"].append(f"{name(before)} → {name(after)}")
    ordered = sorted(steps.values(), key=lambda row: (-row["year"], row["id"]))
    start_year = int(run["params"]["start_year"])
    first_a = int(timeline["initial"][here])
    first_b = int(timeline["initial"][other])
    if first_a != first_b:
        cap = lambda index: realms[index].get("capital_at_start") if index >= 0 else None  # noqa: E731
        bits = []
        for index, parcel in ((first_a, here), (first_b, other)):
            seat = cap(index)
            if seat:
                d = float(gc_km(parcels[parcel]["lat"], parcels[parcel]["lon"], seat["lat"], seat["lon"],
                                float(run.get("radius_km") or 6371.0)))
                bits.append(f"{name(index)} from {seat['name']}, {d:,.0f} km away")
            else:
                bits.append(f"{name(index)}" if index >= 0 else "unclaimed land")
        origin = (f"At the start of the run (year {start_year}) this was already the line between "
                  f"{name(first_a)} and {name(first_b)}, as the simulation drew it: each realm grew from its seat "
                  f"({'; '.join(bits)}) until they met here.")
    else:
        origin = (f"At the start of the run (year {start_year}) both sides were {name(first_a)}'s; the line was "
                  "drawn later, by the events above, along the edge between two provinces.")
    geography = edge_geography(world_dir, labels, here, other, int(run.get("step") or 1), parcels)
    return {
        "found": True, "year": year,
        "border": {"a": {"index": a_owner, "name": name(a_owner)}, "b": {"index": b_owner, "name": name(b_owner)}},
        "parcels": [here, other], "distance_km": round(distance, 1), "edge": lines,
        "steps": ordered, "origin": origin, "geography": geography,
    }
