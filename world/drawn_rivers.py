"""Hand-drawn rivers and labels from the blank canvas.

The canvas carves a descending valley along every river the author draws, so
the hydrology solver has a lowest path to follow. It does not force the
river: water still goes where the solved surface sends it. This module keeps
the author's lines and names beside the world, and after the run says plainly
how much of each drawn river the simulation actually followed.

Labels are never read by the simulation. They return as an overlay on the
finished map, marked as author canon, so a name written on the canvas is
visible where it was written without pretending the world generated it.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

#: Label kinds the canvas offers, with their display names.
LABEL_KINDS = {
    "place": "Place",
    "region": "Region or realm",
    "water": "Sea or lake",
    "range": "Mountains",
    "river": "River",
}

MAX_RIVERS = 64
MAX_RIVER_POINTS = 500
MAX_LABELS = 200
MAX_LABEL_CHARS = 80

#: A drawn river counts as followed when this share of its cells lies on or
#: beside a simulated channel or lake.
FOLLOWED_SHARE = 0.6


def _coordinate(point: Any) -> tuple[float, float] | None:
    """`(lon, lat)` from a pair, wrapped and clamped; None when unusable."""
    try:
        lon = float(point[0])
        lat = float(point[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    lon = ((lon + 180.0) % 360.0) - 180.0
    lat = max(-90.0, min(90.0, lat))
    return round(lon, 4), round(lat, 4)


def _decimate(points: List[Any], limit: int) -> List[Any]:
    if len(points) <= limit:
        return points
    step = (len(points) - 1) / (limit - 1)
    return [points[round(index * step)] for index in range(limit)]


def normalise_rivers(raw: Any) -> List[Dict[str, Any]]:
    """Bounded, finite `{"points": [[lon, lat], ...]}` rows, source first."""
    rivers: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return rivers
    for river in raw:
        if not isinstance(river, Mapping):
            continue
        source = river.get("points")
        if not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        points = [list(point) for point in
                  (_coordinate(entry) for entry in source) if point]
        if len(points) < 2:
            continue
        rivers.append({"points": _decimate(points, MAX_RIVER_POINTS)})
        if len(rivers) >= MAX_RIVERS:
            break
    return rivers


def normalise_labels(raw: Any) -> List[Dict[str, Any]]:
    """Bounded `{"text", "kind", "lon", "lat"}` rows; empty names are dropped."""
    labels: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return labels
    for label in raw:
        if not isinstance(label, Mapping):
            continue
        text = str(label.get("text") or "").strip()[:MAX_LABEL_CHARS]
        coordinate = _coordinate((label.get("lon"), label.get("lat")))
        if not text or coordinate is None:
            continue
        kind = str(label.get("kind") or "place")
        labels.append({
            "text": text,
            "kind": kind if kind in LABEL_KINDS else "place",
            "lon": coordinate[0],
            "lat": coordinate[1],
        })
        if len(labels) >= MAX_LABELS:
            break
    return labels


def river_cells(points: Sequence[Sequence[float]], width: int,
                height: int) -> List[tuple[int, int]]:
    """Grid cells under a longitude/latitude polyline, in drawing order.

    Segments take the shorter way round the longitude seam, and each is
    sampled at least twice per cell so a steep diagonal cannot skip one.
    """
    def to_cell(lon: float, lat: float) -> tuple[float, float]:
        return ((lon + 180.0) / 360.0 * width,
                (90.0 - lat) / 180.0 * height)

    cells: List[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for start, end in zip(points, points[1:]):
        ax, ay = to_cell(float(start[0]), float(start[1]))
        bx, by = to_cell(float(end[0]), float(end[1]))
        if bx - ax > width / 2:
            bx -= width
        elif ax - bx > width / 2:
            bx += width
        steps = max(1, int(math.ceil(max(abs(bx - ax), abs(by - ay)) * 2)))
        for index in range(steps + 1):
            t = index / steps
            column = int(math.floor(ax + (bx - ax) * t)) % width
            row = min(height - 1, max(0, int(math.floor(ay + (by - ay) * t))))
            cell = (row, column)
            if cell not in seen:
                seen.add(cell)
                cells.append(cell)
    return cells


def _near_channel(channel: np.ndarray) -> np.ndarray:
    """Channel cells dilated by one cell, wrapping east-west only."""
    near = channel.copy()
    for column_shift in (-1, 0, 1):
        shifted = np.roll(channel, column_shift, axis=1)
        near |= shifted
        down = np.roll(shifted, 1, axis=0)
        down[0, :] = False
        up = np.roll(shifted, -1, axis=0)
        up[-1, :] = False
        near |= down
        near |= up
    return near


def evaluate(rivers: Sequence[Mapping[str, Any]],
             channel: np.ndarray) -> Dict[str, Any]:
    """How much of each drawn river lies on or beside a simulated channel."""
    channel = np.asarray(channel, dtype=bool)
    height, width = channel.shape
    near = _near_channel(channel)
    rows = []
    total_cells = 0
    followed_cells = 0
    for index, river in enumerate(rivers, 1):
        cells = river_cells(river.get("points") or [], width, height)
        followed = sum(1 for row, column in cells if near[row, column])
        share = followed / len(cells) if cells else 0.0
        rows.append({
            "index": index,
            "cells": len(cells),
            "followed_cells": followed,
            "followed_share": round(share, 4),
            "followed": share >= FOLLOWED_SHARE,
        })
        total_cells += len(cells)
        followed_cells += followed
    return {
        "count": len(rows),
        "followed_count": sum(1 for row in rows if row["followed"]),
        "followed_share": (round(followed_cells / total_cells, 4)
                           if total_cells else 0.0),
        "threshold": FOLLOWED_SHARE,
        "rivers": rows,
        "note": ("A drawn river was carved into the imported surface as a "
                 "descending valley. The hydrology solver routed water over "
                 "the solved terrain; these shares say how much of each "
                 "drawn line it actually followed. Nothing was forced."),
    }


def evaluate_from_recipe(world_dir: str, hydrology: Any) -> Dict[str, Any] | None:
    """Evaluate the rivers recorded in the world's import recipe, if any."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return None
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    rivers = normalise_rivers(drawn.get("rivers")) if isinstance(drawn, Mapping) else []
    if not rivers:
        return None
    is_river = getattr(hydrology, "is_river", None)
    if is_river is None:
        return None
    channel = np.asarray(is_river, dtype=bool)
    lake = getattr(hydrology, "lake", None)
    if lake is not None and np.shape(lake) == channel.shape:
        channel = channel | np.asarray(lake, dtype=bool)
    return evaluate(rivers, channel)
