"""Apply durable author exclusions to solved world features.

These edits enter the simulation at the stage that owns the feature.  They do
not paint over a rendered map: hydrology exclusions change the saved water
fields before downstream systems run, while ecology exclusions replace one
connected biome patch before surface geology and civilisation are rebuilt.

The geographic anchor is authoritative.  Generated ids are retained for the
Studio's description, but may legitimately change after a terrain rebuild.
If the selected feature is no longer present at its anchor, the operation is
reported as unmatched rather than being moved to a nearby feature.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

import numpy as np

from .edit_schema import enabled_operations


def anchor_cell(grid, operation: Mapping[str, Any]) -> tuple[int, int]:
    """Resolve an operation's geographic point to the current grid cell."""
    latitude = operation.get("lat")
    longitude = operation.get("lon")
    geometry = operation.get("geometry")
    if ((latitude is None or longitude is None)
            and isinstance(geometry, Mapping)
            and geometry.get("type") == "Point"):
        coordinates = geometry.get("coordinates")
        if isinstance(coordinates, (list, tuple)) and len(coordinates) >= 2:
            longitude, latitude = coordinates[:2]
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError) as exc:
        raise ValueError("Feature edit has no valid geographic anchor") from exc
    if not np.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
        raise ValueError("Feature edit latitude must be between -90 and 90")
    if not np.isfinite(longitude):
        raise ValueError("Feature edit longitude must be finite")
    longitude = (longitude + 180.0) % 360.0
    row = min(grid.h - 1, max(
        0, int((90.0 - latitude) / 180.0 * grid.h)))
    col = min(grid.w - 1, max(
        0, int(longitude / 360.0 * grid.w)))
    return row, col


def component_at(mask: np.ndarray, row: int, col: int) -> np.ndarray:
    """Return a four-connected component, wrapping at the longitude seam."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    selected = np.zeros(mask.shape, dtype=bool)
    if not (0 <= row < height and 0 <= col < width and mask[row, col]):
        return selected
    selected[row, col] = True
    stack = [(row, col)]
    while stack:
        y, x = stack.pop()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, (x + dx) % width
            if 0 <= ny < height and mask[ny, nx] and not selected[ny, nx]:
                selected[ny, nx] = True
                stack.append((ny, nx))
    return selected


def _result(operation: Mapping[str, Any], status: str, cells: int = 0,
            **extra: Any) -> dict[str, Any]:
    return {
        "id": operation.get("id"),
        "feature_id": operation.get("feature_id"),
        "feature_type": operation.get("feature_type"),
        "status": status,
        "affected_cells": int(cells),
        **extra,
    }


def configure_hydrology_feature_removals(
        grid, hydrology, operations: Iterable[Mapping[str, Any]]) -> None:
    """Install constraints that must participate in the hydrology solve.

    Lakes affect routed discharge, so suppressing them after ``run()`` would
    leave the visible water and the flux calculation disagreeing.  Their
    anchors are therefore registered before the solve; ``_solve_lake_nodes``
    skips a generated water body when its wet footprint contains one.
    """
    lake_anchors = np.zeros((grid.h, grid.w), dtype=bool)
    for operation in enabled_operations(operations):
        if (operation.get("domain") != "hydrology"
                or operation.get("feature_type") != "lake"):
            continue
        try:
            row, col = anchor_cell(grid, operation)
        except ValueError:
            continue
        lake_anchors[row, col] = True
    hydrology.lake_exclusion_mask = lake_anchors
    hydrology.lake_exclusion_counts = {}


def apply_hydrology_feature_removals(
        grid, hydrology, operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Apply river and standing-water exclusions, then retrace channels once."""
    reports: list[dict] = []
    exclusion = np.asarray(getattr(
        hydrology, "channel_exclusion_mask",
        np.zeros((grid.h, grid.w), dtype=bool)), dtype=bool).copy()
    changed = False

    for operation in enabled_operations(operations):
        if operation.get("domain") != "hydrology":
            continue
        kind = str(operation.get("feature_type") or "")
        try:
            row, col = anchor_cell(grid, operation)
        except ValueError as exc:
            reports.append(_result(operation, "invalid_anchor", reason=str(exc)))
            continue

        if kind == "river":
            river = np.asarray(getattr(
                hydrology, "is_river",
                np.zeros((grid.h, grid.w), dtype=bool)), dtype=bool)
            selected = component_at(river & ~exclusion, row, col)
            count = int(selected.sum())
            if not count:
                reports.append(_result(operation, "unmatched"))
                continue
            exclusion |= selected
            changed = True
            reports.append(_result(operation, "applied", count))
            continue

        if kind == "lake":
            solved_count = int(getattr(
                hydrology, "lake_exclusion_counts", {}).get((row, col), 0))
            if solved_count:
                reports.append(_result(operation, "applied", solved_count))
            else:
                reports.append(_result(operation, "unmatched"))
            continue

        reports.append(_result(operation, "unsupported"))

    if changed:
        hydrology.channel_exclusion_mask = exclusion
        hydrology.trace_rivers()
    return reports


def _boundary_values(values: np.ndarray, selected: np.ndarray,
                     allowed: np.ndarray) -> Counter:
    counts: Counter = Counter()
    height, width = selected.shape
    ys, xs = np.nonzero(selected)
    for y, x in zip(ys.tolist(), xs.tolist()):
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, (x + dx) % width
            if (0 <= ny < height and not selected[ny, nx]
                    and allowed[ny, nx]):
                counts[int(values[ny, nx])] += 1
    return counts


def apply_biome_feature_removals(
        grid, land: np.ndarray, biome_id: np.ndarray,
        operations: Iterable[Mapping[str, Any]]) -> tuple[np.ndarray, list[dict]]:
    """Replace selected biome patches with their dominant adjacent biome."""
    result = np.asarray(biome_id).copy()
    land = np.asarray(land, dtype=bool)
    reports: list[dict] = []
    for operation in enabled_operations(operations):
        if (operation.get("domain") != "ecology"
                or operation.get("feature_type") != "biome"):
            continue
        try:
            row, col = anchor_cell(grid, operation)
        except ValueError as exc:
            reports.append(_result(operation, "invalid_anchor", reason=str(exc)))
            continue
        old_id = int(result[row, col])
        # A patch may not jump from land to water simply because the same
        # numeric biome id happens to occur on both surfaces.
        surface = land if land[row, col] else ~land
        selected = component_at((result == old_id) & surface, row, col)
        candidates = _boundary_values(
            result, selected, surface & (result >= 0) & (result != old_id))
        if not selected.any():
            reports.append(_result(operation, "unmatched"))
            continue
        if not candidates:
            reports.append(_result(operation, "no_replacement"))
            continue
        replacement_id = candidates.most_common(1)[0][0]
        result[selected] = replacement_id
        reports.append(_result(
            operation, "applied", int(selected.sum()),
            previous_biome_id=old_id, replacement_biome_id=replacement_id))
    return result, reports
