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
them -- and reports measured ground beside the line. Nearby terrain is context, not
proof of a border's cause; the starting ownership need not have been generated.
"""
from __future__ import annotations

import bisect
import math
import os
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

KEYFRAME_YEARS = 50


def realm_colour(index: int, author=None) -> str:
    """A realm's colour in Living History: the realm map's own
    (world/styles.realm_colour), so a realm is the same colour on the
    Chronicle as on every map; ``author`` is the author's choices."""
    from .styles import realm_colour_hex
    return realm_colour_hex(index, author)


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

def _point_segment_km(lon: float, lat: float, line: Sequence[Sequence[float]],
                      radius_km: float) -> float:
    from .planar_grid import current_sheet
    sheet = current_sheet()
    if sheet is not None:
        # Straight to the nearest point of each straight piece of the line,
        # in km on the flat world's sheet.
        points = np.array([sheet.offsets(lat, lon, y, x) for x, y in line], dtype=float)
        if len(points) == 1:
            return float(np.hypot(*points[0]))
        start, end = points[:-1], points[1:]
        step = end - start
        share = np.clip(-(start * step).sum(axis=1) / np.maximum((step * step).sum(axis=1), 1e-12),
                        0.0, 1.0)
        return float(np.hypot(*(start + step * share[:, None]).T).min())
    from .measurements import spherical_polyline_distance_km
    return spherical_polyline_distance_km((lat, lon), [(y, x) for x, y in line], radius_km)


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
    fields = {}
    statuses = {}
    keys = ("elevation", "drainage_km2", "suitability")
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            for key in keys:
                try:
                    fields[key] = np.asarray(data[key], dtype=float)
                except (ValueError, KeyError, TypeError):
                    statuses[key] = "missing or unreadable"
    except (OSError, ValueError):
        statuses = {key: "archive unavailable" for key in keys}
    texts = []
    measured = 0
    for key in keys:
        if key not in fields:
            continue
        values = fields[key]
        if (step < 1 or values.ndim != 2 or values.shape[0] // step != H
                or values.shape[1] // step != W):
            statuses[key] = "grid does not match the saved parcels"
            continue
        # Older runs used blocks. Keep that coarser sampling scope explicit;
        # do not pretend their labels recover exact native-cell ownership.
        weights = np.cos(np.pi / 2 - (np.arange(values.shape[0]) + .5) * np.pi / values.shape[0])
        values = values[:H * step, :W * step]
        weights = np.broadcast_to(weights[:H * step, None], values.shape)
        sides = np.repeat(np.repeat((labels == a) | (labels == b), step, axis=0), step, axis=1)
        edge = np.repeat(np.repeat(on_edge, step, axis=0), step, axis=1)
        selected = values[sides]
        if (not np.isfinite(selected).all()
                or (key == "suitability" and ((selected < 0) | (selected > 1)).any())
                or (key == "drainage_km2" and (selected < 0).any())):
            statuses[key] = "invalid measured values"
            continue
        statuses[key] = "measured"
        measured += 1
        if key == "elevation":
            ridge = float(np.percentile(values[edge], 75))
            side_elev = float(np.average(values[sides], weights=weights[sides]))
            evidence.update({"edge_elevation_m": round(ridge), "sides_elevation_m": round(side_elev)})
            if ridge - side_elev >= 400:
                texts.append(f"the boundary sample includes high ground (75th-percentile elevation "
                             f"{ridge:z,.0f} m, compared with a {side_elev:z,.0f} m area mean across both parcels)")
        elif key == "drainage_km2":
            biggest = float(values[edge].max())
            evidence["edge_drainage_km2"] = round(biggest)
            if biggest >= 60_000:
                texts.append(f"the boundary sample includes drainage of up to {biggest:,.0f} km²; "
                             "this can be a crossing and does not establish that the border follows a river")
        else:
            edge_suit = float(np.average(values[edge], weights=weights[edge]))
            sides_suit = float(np.average(values[sides], weights=weights[sides]))
            evidence.update({"edge_suitability": round(edge_suit, 3), "sides_suitability": round(sides_suit, 3)})
            if edge_suit < .6 * sides_suit:
                texts.append(f"settlement suitability averages {edge_suit:.2f} beside the boundary "
                             f"against {sides_suit:.2f} across both parcels; this does not measure actual settlement")
    evidence.update({"status": "complete" if measured == len(keys) else "partial" if measured else "unavailable",
                     "fields": statuses, "basis": "Cells on both sides of a shared boundary; area-weighted means. "
                     "Elevation percentile and drainage maximum describe samples, not a continuous ridge or river.",
                     "step": step})
    if not texts and measured:
        texts.append("the available terrain samples do not single out high ground, major drainage or lower settlement suitability")
    if measured < len(keys):
        missing = ", ".join(key.replace("_", " ") for key in keys if statuses.get(key) != "measured")
        texts.append(f"terrain evidence is unavailable for {missing}")
    if step > 1:
        texts.append(f"this older history samples {step} × {step} cell blocks, so the boundary location is approximate")
    texts.append("terrain alone does not establish why the border formed")
    return {"text": "The line itself: " + "; ".join(texts) + ".", "evidence": evidence}


def trace_border(world_dir: str, run: Mapping[str, Any], eras: Mapping[str, Any], labels: np.ndarray,
                 lon: float, lat: float, year: int, *, geography_current: bool = True) -> Dict[str, Any]:
    """Walk back through the events that put a border where it is in ``year``."""
    from .planar_grid import current_sheet, measuring, sheet_of
    sheet = sheet_of(world_dir) if current_sheet() is None else None
    if sheet is not None:
        # A flat world's borders are measured on its sheet.
        with measuring(sheet):
            return trace_border(world_dir, run, eras, labels, lon, lat, year,
                                geography_current=geography_current)
    from .history_ground import gc_km
    from .history_years import KEY, settle, year as dated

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
    invalid_geometry = False
    radius = float(run.get("radius_km") or 6371.0)
    for (a, b), lines in edges.items():
        if here not in (a, b):
            continue
        other = b if a == here else a
        if owner[other] == owner[here]:
            continue
        try:
            distance = min(_point_segment_km(lon, lat, line, radius) for line in lines)
        except ValueError:
            invalid_geometry = True
            continue
        candidates.append((distance, other, lines))
    name = lambda index: realms[index]["name"] if index >= 0 else "no realm"  # noqa: E731
    if invalid_geometry:
        return {"found": False, "message": "The saved border geometry cannot be measured; rerun history to rebuild it."}
    if not candidates:
        return settle({"found": False, "parcel": here, "owner": name(int(owner[here])),
                       "message": f"No border here in year {dated(year)}: {name(int(owner[here]))} holds all the "
                                  "ground around."}, ("message",))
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
                    **({KEY: row[KEY]} if row.get(KEY) else {}),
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
                                radius))
                bits.append(f"{name(index)}: {seat['name']}, {d:,.0f} km from this parcel centre by great-circle distance")
            else:
                bits.append(f"{name(index)}: no starting capital location recorded" if index >= 0 else "unclaimed land")
        origin = (f"At the start of the run (year {dated(start_year)}) this was already the line between "
                  f"{name(first_a)} and {name(first_b)} in the saved starting ownership. "
                  f"Starting capital evidence: {'; '.join(bits)}. The run does not record how this earlier border formed.")
    else:
        starting = f"held by {name(first_a)}" if first_a >= 0 else "unclaimed"
        origin = (f"At the start of the run (year {dated(start_year)}) both sides were {starting}; the line was "
                  "drawn later, by the events above, along the edge between two provinces.")
    geography = (edge_geography(world_dir, labels, here, other, int(run.get("step") or 1), parcels)
                 if geography_current else {"text": "The line itself: terrain evidence is unavailable because the "
                     "current world cannot be verified against this run's starting inputs. The saved ownership events remain readable.",
                     "evidence": {"status": "unavailable", "reason": "starting inputs not verified"}})
    return settle({
        "found": True, "year": year,
        "border": {"a": {"index": a_owner, "name": name(a_owner)}, "b": {"index": b_owner, "name": name(b_owner)}},
        "parcels": [here, other], "distance_km": round(distance, 1), "edge": lines,
        "distance_basis": ("Shortest spherical distance to the saved border segments, using the run's planet radius."
                           if run.get("radius_km") else "Shortest spherical distance using the legacy 6371 km radius assumption."),
        "steps": ordered, "origin": origin, "geography": geography,
    }, ("origin",))
