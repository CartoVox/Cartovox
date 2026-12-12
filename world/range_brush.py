"""Ranges an author draws as a trail of peaks, not as one round brush.

A single-centre brush can answer "how big is this mountain".  It cannot answer
"where does this range run", which is the question a cordillera actually poses:
the crest turns, the summits are not evenly spaced, and the saddles between
them are part of the landform.  Elongating one ellipse along a bearing gives a
straight sausage; several overlapping ellipses give a string of blobs whose
overlaps read as lumps rather than as a ridge line.

A range record therefore carries the whole crest -- the clicked peaks, in the
order they were clicked -- and this module turns that polyline into the same
two fields every other sculpt brush produces: a distance measured *across* the
crest and an amplitude measured *along* it.  Peaks land on the clicked points,
saddles fall between them, the crest's width breathes along its run, and the
flanks blend into saved terrain with exactly the Gaussian falloff a peak uses.

Nothing here reads or writes a world directory; a range is a pure function of
its own record, so the browser's outline, the preview, and the final
re-simulation all describe the same landform.
"""

from __future__ import annotations

import math
from typing import Any, List, Mapping, Sequence, Tuple

import numpy as np


#: Two clicks are a range; one click is a peak and belongs to the peak brush.
RANGE_MIN_NODES = 2
#: Enough for a continental cordillera; small enough that a preview stays cheap.
RANGE_MAX_NODES = 24
#: Nominal half-widths the Gaussian flank reaches, matching the other brushes.
RANGE_REACH = 2.0
#: How much the crest's half-width breathes between its narrowest and widest.
WIDTH_VARIATION = 0.22

Node = Tuple[float, float, "float | None"]


def _node(raw: Any, index: int) -> Node:
    if not isinstance(raw, Mapping):
        raise ValueError(
            f"Range peak {index + 1} must be an object with a latitude and longitude")
    try:
        lat = float(raw["lat"])
        lon = float(raw["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"Range peak {index + 1} needs a latitude and longitude") from exc
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
            and math.isfinite(lon) and -180.0 <= lon <= 180.0):
        raise ValueError(f"Range peak {index + 1} is not a point on the planet")
    height = raw.get("height_m")
    if height is None:
        return lat, lon, None
    try:
        height = float(height)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Range peak {index + 1} has an unusable height") from exc
    if not math.isfinite(height):
        raise ValueError(f"Range peak {index + 1} has a non-finite height")
    return lat, lon, height


def validate_range_path(operation: Mapping[str, Any]) -> List[Node]:
    """Validate before a job can persist a range no solver could replay."""
    raw = operation.get("path")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError("A drawn range needs a list of peaks")
    nodes = [_node(item, index) for index, item in enumerate(raw)]
    if len(nodes) < RANGE_MIN_NODES:
        raise ValueError(
            "A drawn range needs at least two peaks; one peak is the peak brush")
    if len(nodes) > RANGE_MAX_NODES:
        raise ValueError(f"A drawn range is limited to {RANGE_MAX_NODES} peaks")
    try:
        radius_km = float(operation.get("radius_km"))
        delta_m = float(operation.get("delta_m", 0.0))
    except (TypeError, ValueError) as exc:
        raise ValueError("A drawn range needs a half-width and a height") from exc
    if not (math.isfinite(radius_km) and 10.0 <= radius_km <= 800.0):
        raise ValueError("A drawn range needs a half-width of 10–800 km")
    if not math.isfinite(delta_m):
        raise ValueError("A drawn range needs a finite height")
    return nodes


def _unit_vector(lat: float, lon: float) -> np.ndarray:
    latitude, longitude = math.radians(lat), math.radians(lon)
    return np.array([math.cos(latitude) * math.cos(longitude),
                     math.cos(latitude) * math.sin(longitude),
                     math.sin(latitude)], dtype=np.float64)


def _range_seed(nodes: Sequence[Node], supplied: Any = None) -> int:
    """Stable seed shared with the browser's crest preview."""
    if supplied is not None:
        return int(supplied) & 0x7FFFFFFF
    lat, lon = nodes[0][0], nodes[0][1]
    derived = (round((lat + 90.0) * 1000) * 1_000_003
               + round((lon + 180.0) * 1000) * 97
               + len(nodes) * 131)
    return int(derived) & 0x7FFFFFFF


def _phases(seed: int) -> Tuple[float, float, float]:
    return (math.radians(seed % 360), math.radians((seed // 7) % 360),
            math.radians((seed // 31) % 360))


def _crest_profile(arc_km: np.ndarray, radius_km: float, roughness: float,
                   seed: int) -> np.ndarray:
    """Summits and saddles along the run, repeatable from the same record."""
    first, second, third = _phases(seed)
    turn = 2.0 * np.pi * arc_km
    wave = (0.55 * np.sin(turn / (2.6 * radius_km) + first)
            + 0.30 * np.sin(turn / (1.3 * radius_km) + second)
            + 0.15 * np.sin(turn / (0.65 * radius_km) + third))
    return np.clip(1.0 + roughness * 0.42 * wave, 0.42, 1.45)


def _width_profile(arc_km: np.ndarray, radius_km: float, roughness: float,
                   seed: int) -> np.ndarray:
    """A belt that narrows and widens; depends only on distance along the run,
    so neighbouring segments agree at the elbow where they meet."""
    first, second, _ = _phases(seed // 3 + 17)
    turn = 2.0 * np.pi * arc_km
    wave = (0.62 * np.sin(turn / (3.4 * radius_km) + first)
            + 0.38 * np.sin(turn / (1.7 * radius_km) + second))
    return np.clip(1.0 + roughness * WIDTH_VARIATION * wave, 0.7, 1.3)


def crest_fields(grid, operation: Mapping[str, Any]
                 ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(distance_km, amplitude_m, half_width_km)`` per cell.

    Each cell is described by the crest segment nearest to it: how far across
    the crest it lies, how high that stretch of crest stands, and how wide the
    belt is there.
    """
    nodes = validate_range_path(operation)
    radius_km = float(operation["radius_km"])
    default_m = float(operation.get("delta_m", 1500.0))
    roughness = min(1.0, max(0.0, float(operation.get("roughness", 0.45) or 0.0)))
    seed = _range_seed(nodes, operation.get("detail_seed"))
    saddle_depth = 0.12 + 0.28 * roughness

    heights = [default_m if height is None else height
               for _, _, height in nodes]
    plane = getattr(grid, "plane", False)
    if plane:
        from .sculpt_sheet import segments, sheet_grid
        grid = sheet_grid(grid)
        points = [grid.frame_point(lat, lon) for lat, lon, _ in nodes]
        spans = [grid.distance_km(*a, *b) for a, b in zip(points, points[1:])]
    else:
        points = [_unit_vector(lat, lon) for lat, lon, _ in nodes]
        spans = [math.acos(min(1.0, max(-1.0, float(np.dot(points[index],
                                                           points[index + 1])))))
                 * grid.radius_km for index in range(len(points) - 1)]

    shape = (grid.h, grid.w)
    distance_km = np.full(shape, np.inf, dtype=np.float64)
    amplitude_m = np.zeros(shape, dtype=np.float64)
    half_width_km = np.full(shape, radius_km, dtype=np.float64)

    travelled = 0.0
    described = False
    for index in range(len(points) - 1):
        if plane:
            if not spans[index]:
                continue
            _, separation, along, *_ = next(segments(grid, nodes[index:index+2], np.inf))
            separation[~grid.inside] = np.inf
        else:
            start, end = points[index], points[index + 1]
            chord = end - start
            chord_sq = float(np.dot(chord, chord))
            if chord_sq <= 1e-18:  # a peak clicked twice adds no run
                continue
            start_dot_chord = float(np.dot(start, chord))
            to_start = np.einsum("ijk,k->ij", grid.xyz, start)
            to_chord = np.einsum("ijk,k->ij", grid.xyz, chord)
            # Closest point of the chord, then projected back onto the sphere: the
            # nearest point of the great-circle segment without a per-cell solve.
            along = np.clip((to_chord - start_dot_chord) / chord_sq, 0.0, 1.0)
            length = np.sqrt(np.maximum(
                1e-18, 1.0 + 2.0 * along * start_dot_chord + along * along * chord_sq))
            cosine = np.clip((to_start + along * to_chord) / length, -1.0, 1.0)
            separation = np.arccos(cosine) * grid.radius_km

        closer = separation < distance_km
        described = True
        if closer.any():
            fraction = along[closer]
            # Chord fraction rather than angular fraction. The two agree at
            # both peaks and at the saddle between them, and differ only by a
            # smooth reparameterisation in between -- which moves where a
            # summit falls along the run, never whether one is there.
            arc_km = travelled + fraction * spans[index]
            crest_m = (heights[index]
                       + (heights[index + 1] - heights[index]) * fraction)
            saddle = 1.0 - saddle_depth * np.sin(np.pi * fraction)
            distance_km[closer] = separation[closer]
            amplitude_m[closer] = crest_m * saddle * _crest_profile(
                arc_km, radius_km, roughness, seed)
            half_width_km[closer] = radius_km * _width_profile(
                arc_km, radius_km, roughness, seed)
        travelled += spans[index]

    if not described:
        raise ValueError("A drawn range needs two peaks in different places")
    return distance_km, amplitude_m, half_width_km


def range_delta(grid, operation: Mapping[str, Any]
                ) -> Tuple[np.ndarray, np.ndarray]:
    """Return ``(mask, metres)`` — the elevation change this range makes."""
    distance_km, amplitude_m, half_width_km = crest_fields(grid, operation)
    mask = distance_km < half_width_km * RANGE_REACH
    if not mask.any():
        return mask, np.zeros(0, dtype=np.float64)
    sigma = half_width_km[mask] * 0.5
    falloff = np.exp(-0.5 * (distance_km[mask] / sigma) ** 2)
    return mask, amplitude_m[mask] * falloff


def range_mask(grid, operation: Mapping[str, Any]) -> np.ndarray:
    """The corridor a drawn range can reach, for footprint reporting."""
    distance_km, _, half_width_km = crest_fields(grid, operation)
    return distance_km < half_width_km * RANGE_REACH


def range_length_km(operation: Mapping[str, Any], planet_radius_km: float) -> float:
    """How far the crest runs, for plain-language description."""
    nodes = validate_range_path(operation)
    points = [_unit_vector(lat, lon) for lat, lon, _ in nodes]
    return float(sum(
        math.acos(min(1.0, max(-1.0, float(np.dot(points[index],
                                                  points[index + 1])))))
        * planet_radius_km for index in range(len(points) - 1)))
