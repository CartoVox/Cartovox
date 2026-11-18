"""Evidence-backed mountain-range centerlines derived from solved terrain.

The ridge product is descriptive: it never edits elevation.  A versioned
evidence raster, thinned skeleton, system inventory, and GeoJSON linework let
renderers and naming share the same mountain structure instead of independently
guessing from a fixed elevation threshold.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Iterable, Mapping, Sequence

import numpy as np

from .analysis import label_components
from .manifest import atomic_write_json
from .physiography import local_relief
from .sphere import Grid, jump_flood_distance
from .tectonics import ARC, COLLIDE, SUBDUCT


SCHEMA_VERSION = 1
REPORT_FILENAME = "ridge_skeleton.json"
GEOJSON_FILENAME = "ridge_skeleton.geojson"


def _normalise(field: np.ndarray, mask: np.ndarray,
               low: float = 20.0, high: float = 92.0, *, scales: dict | None = None,
               name: str = "", held: Mapping[str, Any] | None = None) -> np.ndarray:
    """The field between two percentiles of it over ``mask``, clipped to 0..1.

    The two cut points are recorded in ``scales`` under ``name``; with
    ``held`` (a local rebuild) the saved ones are used, so the ground away
    from an edit reads as it did.
    """
    values = np.asarray(field, dtype=float)
    if held is not None and name in held:
        lo, hi = (float(value) for value in held[name])
    else:
        sample = values[mask & np.isfinite(values)]
        if sample.size == 0:
            return np.zeros_like(values)
        lo, hi = (float(value) for value in np.percentile(sample, (low, high)))
    if scales is not None:
        scales[name] = [lo, hi]
    return np.clip((values - lo) / max(float(hi - lo), 1e-9), 0.0, 1.0)


def _neighbours(mask: np.ndarray) -> Sequence[np.ndarray]:
    """Eight neighbours with longitude wrapping and no polar land bridge."""
    north = np.zeros_like(mask)
    south = np.zeros_like(mask)
    north[1:] = mask[:-1]
    south[:-1] = mask[1:]
    return (
        north, np.roll(north, -1, axis=1), np.roll(mask, -1, axis=1),
        np.roll(south, -1, axis=1), south, np.roll(south, 1, axis=1),
        np.roll(mask, 1, axis=1), np.roll(north, 1, axis=1),
    )


def _skeleton_degrees(mask: np.ndarray, flat: np.ndarray) -> np.ndarray:
    """How many of :func:`_neighbours` are set at each of the cells ``flat``
    (``np.flatnonzero(mask)``): the whole-grid sum of the eight planes, read
    only where it is asked, without building the planes."""
    height, width = mask.shape
    rows, columns = np.divmod(flat, width)
    plane = mask.reshape(-1)
    degrees = np.zeros(flat.size, dtype=np.int64)
    for dr in (-1, 0, 1):
        rr = rows + dr
        inside = (rr >= 0) & (rr < height)
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            cc = (columns + dc) % width
            at = np.where(inside, rr, 0) * width + cc
            degrees += inside & plane[at]
    return degrees


def _thin(mask: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning with wrapped longitude and bounded latitude."""
    out = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(out.shape) * 2):
        changed = False
        for second in (False, True):
            n = _neighbours(out)
            count = sum(item.astype(np.uint8) for item in n)
            transitions = sum((~n[i] & n[(i + 1) % 8]).astype(np.uint8)
                              for i in range(8))
            if second:
                protect_a = ~(n[0] & n[2] & n[6])
                protect_b = ~(n[0] & n[4] & n[6])
            else:
                protect_a = ~(n[0] & n[2] & n[4])
                protect_b = ~(n[2] & n[4] & n[6])
            remove = (out & (count >= 2) & (count <= 6)
                      & (transitions == 1) & protect_a & protect_b)
            if remove.any():
                out[remove] = False
                changed = True
        if not changed:
            break
    return out


def _adjacent(cell: tuple[int, int], mask: np.ndarray) -> list[tuple[int, int]]:
    row, column = cell
    height, width = mask.shape
    result = []
    for dr in (-1, 0, 1):
        rr = row + dr
        if rr < 0 or rr >= height:
            continue
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            cc = (column + dc) % width
            if mask[rr, cc]:
                result.append((rr, cc))
    return result


def _simplify(path: Sequence[tuple[int, int]], grid: Grid,
              tolerance_km: float) -> list[tuple[int, int]]:
    """Douglas-Peucker simplification in seam-safe unit-vector space."""
    if len(path) <= 2:
        return list(path)
    points = np.asarray([grid.xyz[row, column] for row, column in path])
    tolerance = 2.0 * math.sin(
        min(float(tolerance_km) / grid.radius_km, math.pi) / 2.0)

    def recurse(start: int, end: int) -> list[int]:
        if end <= start + 1:
            return [start, end]
        a, b = points[start], points[end]
        segment = b - a
        norm = float(np.dot(segment, segment))
        between = points[start + 1:end]
        if norm <= 1e-18:
            distances = np.linalg.norm(between - a, axis=1)
        else:
            fraction = np.clip(((between - a) @ segment) / norm, 0.0, 1.0)
            closest = a + fraction[:, None] * segment
            distances = np.linalg.norm(between - closest, axis=1)
        offset = int(np.argmax(distances))
        if float(distances[offset]) <= tolerance:
            return [start, end]
        middle = start + 1 + offset
        return recurse(start, middle)[:-1] + recurse(middle, end)

    return [path[index] for index in recurse(0, len(path) - 1)]


def _trace_lines(mask: np.ndarray, grid: Grid,
                 flat: np.ndarray | None = None) -> list[list[tuple[int, int]]]:
    """Trace graph edges between endpoints/forks; retain loops explicitly.

    ``flat`` may give ``np.flatnonzero(mask)``, which is ``np.argwhere``'s
    row-major order, so a caller that has it saves a pass over the grid.
    """
    if flat is None:
        found = np.argwhere(mask)
    else:
        found = np.stack(np.divmod(flat, mask.shape[1]), axis=1)
    cells = [tuple(cell) for cell in found]
    adjacency = {cell: _adjacent(cell, mask) for cell in cells}
    nodes = {cell for cell, neighbours in adjacency.items()
             if len(neighbours) != 2}
    visited: set[frozenset[tuple[int, int]]] = set()
    lines: list[list[tuple[int, int]]] = []

    def walk(start: tuple[int, int],
             nxt: tuple[int, int]) -> list[tuple[int, int]]:
        path = [start, nxt]
        previous, current = start, nxt
        visited.add(frozenset((previous, current)))
        while current not in nodes:
            options = [cell for cell in adjacency[current] if cell != previous]
            if not options:
                break
            candidate = options[0]
            edge = frozenset((current, candidate))
            if edge in visited:
                break
            path.append(candidate)
            visited.add(edge)
            previous, current = current, candidate
        return path

    for node in sorted(nodes):
        for neighbour in adjacency[node]:
            edge = frozenset((node, neighbour))
            if edge not in visited:
                lines.append(walk(node, neighbour))

    # Closed rings have no graph node. Start at the first unvisited edge.
    for cell in cells:
        for neighbour in adjacency[cell]:
            edge = frozenset((cell, neighbour))
            if edge not in visited:
                lines.append(walk(cell, neighbour))
    cell_km = math.pi * grid.radius_km / max(grid.h, 1)
    return [_simplify(line, grid, max(20.0, cell_km * 0.55))
            for line in lines if len(line) >= 2]


def _line_length(grid: Grid, line: Sequence[tuple[int, int]]) -> float:
    if len(line) < 2:
        return 0.0
    xyz = np.asarray([grid.xyz[row, column] for row, column in line])
    dots = np.sum(xyz[:-1] * xyz[1:], axis=1)
    return float(np.sum(np.arccos(np.clip(dots, -1.0, 1.0))) * grid.radius_km)


def _coordinates(grid: Grid, line: Sequence[tuple[int, int]]) -> list[list[float]]:
    return [[round(float(grid.lon2d_deg[row, column]), 5),
             round(float(grid.lat2d_deg[row, column]), 5)]
            for row, column in line]


def _provenance(boundary_type: np.ndarray, cells: np.ndarray,
                igneous: np.ndarray | None) -> str:
    kinds = np.asarray(boundary_type)[cells[:, 0], cells[:, 1]]
    if np.count_nonzero(kinds == ARC) >= max(1, len(cells) // 20):
        return "volcanic_island_arc"
    if igneous is not None and float(np.mean(igneous[cells[:, 0], cells[:, 1]])) > 0.35:
        return "volcanic_uplift"
    if np.count_nonzero(kinds == COLLIDE) >= max(1, len(cells) // 25):
        return "boundary_driven_collision"
    if np.count_nonzero(kinds == SUBDUCT) >= max(1, len(cells) // 25):
        return "boundary_driven_subduction"
    return "uplifted_interior"


def build_ridge_skeleton(
        grid: Grid, elevation: np.ndarray, land: np.ndarray,
        boundary_type: np.ndarray | None = None,
        boundary_intensity: np.ndarray | None = None,
        igneous_intensity: np.ndarray | None = None,
        held: Mapping[str, Any] | None = None) -> Dict[str, Any]:
    """Derive ridge evidence, topology, and named-system geometry.

    The evidence is each measure scaled between percentiles of it over the
    whole world's land, and the cut is a percentile of the evidence; all are
    recorded in the report's ``scales``. ``held`` (a local rebuild,
    world/local_rebuild.py) gives the saved ``scales`` and ``skeleton_id``:
    the ground away from the edit is read on the saved scales, and a system
    that is still the same line keeps its saved number.
    """
    scales: Dict[str, Any] = {}
    held_scales = (held or {}).get("scales")
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    boundary_type = (np.zeros(elevation.shape, dtype=np.int8)
                     if boundary_type is None else np.asarray(boundary_type))
    boundary_intensity = (np.zeros(elevation.shape, dtype=float)
                          if boundary_intensity is None
                          else np.asarray(boundary_intensity, dtype=float))
    igneous = (None if igneous_intensity is None
               else np.asarray(igneous_intensity, dtype=float))

    surface = np.maximum(elevation, 0.0)
    relief = local_relief(grid, elevation)
    broad = grid.smooth_km(surface, 180.0)
    crest = np.maximum(surface - broad, 0.0)
    geological = np.isin(boundary_type, (COLLIDE, SUBDUCT, ARC)) & land
    if geological.any():
        distance, _ = jump_flood_distance(grid, geological)
        boundary_near = np.exp(-((distance / 420.0) ** 2))
    else:
        boundary_near = np.zeros(elevation.shape)
    scale = dict(scales=scales, held=held_scales)
    boundary_signal = boundary_near * (
        0.55 + 0.45 * _normalise(boundary_intensity, geological | land,
                                 name="boundary_intensity", **scale))

    evidence = land * np.clip(
        0.34 * _normalise(crest, land, name="crest", **scale)
        + 0.28 * _normalise(relief, land, name="relief", **scale)
        + 0.20 * _normalise(surface, land, 45.0, 95.0, name="surface", **scale)
        + 0.18 * boundary_signal,
        0.0, 1.0)
    if igneous is not None:
        evidence = np.clip(evidence + 0.10 * land * _normalise(igneous, land, name="igneous",
                                                               **scale),
                           0.0, 1.0)

    if held_scales is not None and {"threshold", "height_floor_m"} <= set(held_scales):
        threshold = float(held_scales["threshold"])
        height_floor = float(held_scales["height_floor_m"])
    else:
        land_values = evidence[land]
        threshold = max(0.38, float(np.percentile(land_values, 68.0))
                        if land_values.size else 1.0)
        height_floor = max(450.0, float(np.percentile(surface[land], 48.0))
                           if land.any() else 450.0)
    scales.update(threshold=threshold, height_floor_m=height_floor)
    candidate = land & (evidence >= threshold) & (
        (surface >= height_floor) | (boundary_signal >= 0.62))
    labels, components = label_components(
        grid, candidate, min_area_km2=max(2500.0, grid.total_area_km2 * 0.00001))
    skeleton = _thin(candidate) & candidate

    systems = []
    runtime_systems = []
    cell_km = math.pi * grid.radius_km / max(grid.h, 1)
    for component in components:
        cells = np.asarray(component["cells"], dtype=np.int64)
        if cells.size == 0:
            continue
        component_id = int(labels[cells[0, 0], cells[0, 1]])
        component_skeleton = skeleton & (labels == component_id)
        if not component_skeleton.any():
            best = cells[int(np.argmax(evidence[cells[:, 0], cells[:, 1]]))]
            component_skeleton[best[0], best[1]] = True
        skeleton_cells = np.flatnonzero(component_skeleton)
        lines = _trace_lines(component_skeleton, grid, skeleton_cells)
        line_lengths = [_line_length(grid, line) for line in lines]
        retained = [(line, length) for line, length in zip(lines, line_lengths)
                    if length >= max(40.0, cell_km * 0.75)]
        if not retained:
            continue
        total_length = float(sum(length for _line, length in retained))
        origin = _provenance(boundary_type, cells, igneous)
        degrees = _skeleton_degrees(component_skeleton, skeleton_cells)
        system = {
            "length_km": round(total_length, 2),
            "area_km2": round(float(component["area_km2"]), 2),
            "maximum_elevation_m": round(float(np.max(
                elevation[cells[:, 0], cells[:, 1]])), 2),
            "mean_elevation_m": round(float(np.mean(
                elevation[cells[:, 0], cells[:, 1]])), 2),
            "centroid_latitude": round(float(component["centroid_lat"]), 5),
            "centroid_longitude": round(float(component["centroid_lon"]), 5),
            "provenance": origin,
            "line_count": len(retained),
            "endpoint_count": int(np.count_nonzero(degrees == 1)),
            "fork_count": int(np.count_nonzero(degrees >= 3)),
            "centerlines": [_coordinates(grid, line) for line, _length in retained],
        }
        systems.append(system)
        # The system's skeleton cells, not a whole-grid mask: a world has
        # hundreds of systems, and a mask each was some 65 MiB at Quick (four
        # times that at Full) held from the ground to the last file written.
        runtime_systems.append({**system, "support_cells": cells,
                                "skeleton_cells": skeleton_cells})

    order = sorted(range(len(systems)),
                   key=lambda index: (-systems[index]["length_km"],
                                      -systems[index]["area_km2"]))
    saved_id = (held or {}).get("skeleton_id")
    if saved_id is not None and np.shape(saved_id) == elevation.shape and order:
        # Numbered by length over the world: a system that is still the same
        # line keeps its saved number (world/name_continuity.overlap_slots).
        from .name_continuity import overlap_slots
        now = np.full(elevation.shape, -1, dtype=np.int64)
        for position, index in enumerate(order):
            now.reshape(-1)[runtime_systems[index]["skeleton_cells"]] = position
        slots, _pairs = overlap_slots(now, np.asarray(saved_id, dtype=np.int64) - 1, len(order))
        order = [order[slot - 1] for slot in slots]
    skeleton_id = np.zeros(elevation.shape, dtype=np.int16)
    ordered, ordered_runtime = [], []
    for rank, index in enumerate(order, 1):
        system = {"id": rank, **systems[index]}
        runtime = {"id": rank, **runtime_systems[index]}
        skeleton_id.reshape(-1)[runtime["skeleton_cells"]] = rank
        ordered.append(system)
        ordered_runtime.append(runtime)

    report = {
        "schema_version": SCHEMA_VERSION,
        "method": "terrain evidence plus topology-preserving thinning",
        "evidence_threshold": round(threshold, 6),
        "height_floor_m": round(height_floor, 2),
        # The cut points the evidence was scaled and cut on, unrounded, so a
        # local rebuild reads the ground away from its edit the same way.
        "scales": scales,
        "system_count": len(ordered),
        "systems": ordered,
        "checks": {
            "skeleton_on_land": bool(not np.any(skeleton & ~land)),
            "skeleton_inside_candidate_evidence": bool(
                not np.any(skeleton & ~candidate)),
            "centerlines_present_for_every_system": bool(all(
                system["centerlines"] for system in ordered)),
        },
        "model_scope": (
            "Centerlines describe solved relief and geological evidence; they "
            "do not alter terrain or prove a unique tectonic history."
        ),
    }
    return {
        "evidence": evidence.astype(np.float32),
        "candidate": candidate,
        "skeleton": skeleton,
        "skeleton_id": skeleton_id,
        "systems": ordered_runtime,
        "report": report,
    }


def ridge_export_fields(analysis: Mapping[str, Any]) -> Dict[str, np.ndarray]:
    return {
        "ridge_evidence": np.asarray(analysis["evidence"], dtype=np.float32),
        "ridge_skeleton_id": np.asarray(analysis["skeleton_id"], dtype=np.int16),
        "ridge_skeleton_schema": np.asarray([SCHEMA_VERSION], dtype=np.int16),
    }


def write_ridge_skeleton(out_dir: str,
                         analysis: Mapping[str, Any]) -> Dict[str, Any]:
    report = dict(analysis["report"])
    atomic_write_json(os.path.join(out_dir, REPORT_FILENAME), report)
    features = []
    for system in report["systems"]:
        for index, coordinates in enumerate(system["centerlines"], 1):
            features.append({
                "type": "Feature",
                "properties": {
                    "schema_version": SCHEMA_VERSION,
                    "system_id": system["id"],
                    "segment_id": index,
                    "provenance": system["provenance"],
                    "system_length_km": system["length_km"],
                },
                "geometry": {"type": "LineString", "coordinates": coordinates},
            })
    atomic_write_json(os.path.join(out_dir, GEOJSON_FILENAME), {
        "type": "FeatureCollection",
        "schema_version": SCHEMA_VERSION,
        "features": features,
    })
    return report


RIDGE_FIELD_NAMES = ("ridge_evidence", "ridge_skeleton_id", "ridge_skeleton_schema")


def saved_skeleton_mask(saved: Mapping[str, Any]) -> np.ndarray | None:
    """Return the saved centerline mask, or None for worlds without one.

    Renderers gate crest-following symbol and label placement on this so a
    world saved before ridge skeletons keeps drawing exactly as it did.
    """
    if "ridge_skeleton_id" not in getattr(saved, "files", saved):
        return None
    return np.asarray(saved["ridge_skeleton_id"]) > 0


def ridge_systems_fields(fields: Mapping[str, Any]) -> Dict[str, np.ndarray]:
    """Map-facing layers: continuous evidence and the centerline presence."""
    evidence = np.asarray(fields["ridge_evidence"], dtype=np.float32)
    skeleton_id = np.asarray(fields["ridge_skeleton_id"])
    land = np.asarray(fields["land"], dtype=bool)
    if evidence.shape != skeleton_id.shape or evidence.shape != land.shape:
        raise ValueError("ridge fields must share the simulation grid")
    centerline = (skeleton_id > 0).astype(np.float32)
    return {
        "ridge_evidence": np.where(land, evidence, np.nan).astype(np.float32),
        "ridge_centerline": np.where(land, centerline, np.nan).astype(np.float32),
    }
