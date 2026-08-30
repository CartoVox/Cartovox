"""Apply durable author changes to solved world features.

These edits enter the simulation at the stage that owns the feature.  They do
not paint over a rendered map: hydrology exclusions change the saved water
fields before downstream systems run, while ecology exclusions replace one
connected biome patch before surface geology and civilisation are rebuilt.
Settlement changes enter after site scoring but before roads and realms, so
their dependent names, lore and maps are regenerated from the authored result.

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


def neighbor_ring(selected: np.ndarray) -> np.ndarray:
    """Return the four-neighbour ring outside a wrapped feature mask."""
    selected = np.asarray(selected, dtype=bool)
    adjacent = np.roll(selected, 1, axis=1) | np.roll(selected, -1, axis=1)
    adjacent[1:] |= selected[:-1]
    adjacent[:-1] |= selected[1:]
    return adjacent & ~selected


def boundary_cells(selected: np.ndarray) -> np.ndarray:
    """Return feature cells touching their outside four-neighbour ring."""
    selected = np.asarray(selected, dtype=bool)
    outside = ~selected
    touches = np.roll(outside, 1, axis=1) | np.roll(outside, -1, axis=1)
    touches[1:] |= outside[:-1]
    touches[:-1] |= outside[1:]
    touches[0] = True
    touches[-1] = True
    return selected & touches


def boundary_values(values: np.ndarray, selected: np.ndarray,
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


def plan_biome_feature_change(
        land: np.ndarray, biome_id: np.ndarray, row: int, col: int,
        action: str, expected_biome_id: int | None = None
) -> dict[str, Any]:
    """Plan one connected biome edit without mutating the saved field."""
    result = np.asarray(biome_id)
    land = np.asarray(land, dtype=bool)
    old_id = int(result[row, col])
    if expected_biome_id is not None and old_id != int(expected_biome_id):
        return {"status": "unmatched", "old_id": old_id}
    surface = land if land[row, col] else ~land
    selected = component_at((result == old_id) & surface, row, col)
    if not selected.any():
        return {"status": "unmatched", "old_id": old_id}
    candidates = boundary_values(
        result, selected, surface & (result >= 0) & (result != old_id))
    action = str(action or "replace")
    if action == "expand":
        changed = neighbor_ring(selected) & surface & (result != old_id)
        if not changed.any():
            return {"status": "no_boundary", "old_id": old_id,
                    "selected": selected, "changed": changed}
        return {"status": "applied", "old_id": old_id,
                "selected": selected, "changed": changed,
                "replacement_id": old_id}
    if not candidates:
        return {"status": "no_replacement", "old_id": old_id,
                "selected": selected,
                "changed": np.zeros_like(selected)}
    replacement_id = candidates.most_common(1)[0][0]
    changed = boundary_cells(selected) if action == "shrink" else selected
    return {"status": "applied", "old_id": old_id,
            "selected": selected, "changed": changed,
            "replacement_id": replacement_id}


def apply_biome_feature_removals(
        grid, land: np.ndarray, biome_id: np.ndarray,
        operations: Iterable[Mapping[str, Any]]) -> tuple[np.ndarray, list[dict]]:
    """Expand, shrink, or replace connected biome patches authoritatively."""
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
        expected_id = None
        feature_parts = str(operation.get("feature_id") or "").split(":")
        if len(feature_parts) >= 3:
            try:
                expected_id = int(feature_parts[2])
            except (TypeError, ValueError):
                expected_id = None
        action = str(operation.get("action") or "replace")
        planned = plan_biome_feature_change(
            land, result, row, col, action, expected_id)
        if planned["status"] != "applied":
            reports.append(_result(operation, planned["status"]))
            continue
        changed = planned["changed"]
        replacement_id = int(planned["replacement_id"])
        result[changed] = replacement_id
        reports.append(_result(
            operation, "applied", int(changed.sum()), action=action,
            previous_biome_id=int(planned["old_id"]),
            replacement_biome_id=replacement_id))
    return result, reports


def apply_civilization_feature_changes(
        grid, civilization, operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Remove or move exact generated settlements before roads and realms."""
    groups = {
        "C": ("cradles", True),
        "s": ("secondary", False),
        "t": ("towns", False),
    }
    reports: list[dict] = []
    changed = False
    for operation in enabled_operations(operations):
        if (operation.get("domain") != "civilization"
                or operation.get("feature_type") != "settlement"):
            continue
        parts = str(operation.get("feature_id") or "").split(":")
        role = str(operation.get("feature_role") or (
            parts[2] if len(parts) == 3 else ""))
        prefix = role[:1]
        if prefix not in groups:
            reports.append(_result(operation, "unsupported"))
            continue
        try:
            source = anchor_cell(grid, operation)
        except ValueError as exc:
            reports.append(_result(
                operation, "invalid_anchor", reason=str(exc)))
            continue
        group_name, primary = groups[prefix]
        rows = getattr(civilization, group_name, None)
        if not isinstance(rows, list):
            reports.append(_result(operation, "unmatched"))
            continue
        index = next((i for i, row in enumerate(rows)
                      if (int(row.get("row", -1)), int(row.get("col", -1)))
                      == source), None)
        if index is None:
            reports.append(_result(operation, "unmatched"))
            continue
        action = str(operation.get("action") or "remove")
        if action == "remove":
            rows.pop(index)
            changed = True
            reports.append(_result(
                operation, "applied", 1, action="remove"))
            continue
        if action != "move":
            reports.append(_result(operation, "unsupported"))
            continue
        try:
            target = anchor_cell(grid, {
                "lat": operation.get("target_lat"),
                "lon": operation.get("target_lon"),
            })
        except ValueError as exc:
            reports.append(_result(
                operation, "invalid_destination", reason=str(exc)))
            continue
        if not bool(np.asarray(civilization.land, dtype=bool)[target]):
            reports.append(_result(operation, "destination_is_water"))
            continue
        occupied = {
            (int(row.get("row", -1)), int(row.get("col", -1)))
            for candidate_group, _candidate_primary in groups.values()
            for row in (getattr(civilization, candidate_group, []) or [])
            if row is not rows[index]
        }
        if target in occupied:
            reports.append(_result(operation, "destination_occupied"))
            continue
        previous = dict(rows[index])
        flat_index = target[0] * grid.w + target[1]
        moved = civilization._describe(flat_index, primary)
        for key in ("nation_realm_id", "nation_realm_name", "landmass_seat"):
            if key in previous:
                moved[key] = previous[key]
        rows[index] = moved
        changed = True
        reports.append(_result(
            operation, "applied", 1, action="move",
            destination_row=target[0], destination_col=target[1]))
    if changed:
        civilization._mark_ports()
    return reports


def _route_parts(operation: Mapping[str, Any]) -> tuple[str, str, str] | None:
    kind = str(operation.get("feature_type") or "")
    if kind not in {"road", "sea_lane"}:
        return None
    roles = operation.get("feature_roles")
    if isinstance(roles, (list, tuple)) and len(roles) == 2:
        first, second = map(str, roles)
    else:
        parts = str(operation.get("feature_id") or "").split(":")
        pair = parts[2] if len(parts) == 3 else ""
        endpoints = pair.split("~")
        if len(endpoints) != 2:
            return None
        first, second = endpoints
    if not first or not second or first == second:
        return None
    return kind, first, second


def configure_route_feature_changes(
        grid, settlement, operations: Iterable[Mapping[str, Any]]) -> None:
    """Install route exclusions and avoid zones before paths are solved."""
    changes: dict[tuple[str, tuple[str, str]], dict[str, Any]] = {}
    errors: dict[str, str] = {}
    counts: dict[str, int] = {}
    for operation in enabled_operations(operations):
        if operation.get("domain") != "settlement":
            continue
        route = _route_parts(operation)
        if route is None:
            continue
        kind, first, second = route
        action = str(operation.get("action") or "remove")
        if action not in {"remove", "reroute"}:
            errors[str(operation.get("id"))] = "unsupported"
            continue
        change = dict(operation)
        if action == "reroute":
            try:
                change["anchor"] = anchor_cell(grid, operation)
            except ValueError:
                errors[str(operation.get("id"))] = "invalid_anchor"
                continue
        key = settlement._route_key(kind, first, second)
        changes[key] = change
        if operation.get("id"):
            counts[str(operation["id"])] = 0
    settlement.route_feature_changes = changes
    settlement.route_edit_errors = errors
    settlement.route_edit_counts = counts


def report_route_feature_changes(
        settlement, operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Report whether each authored route pair matched the rebuilt network."""
    reports = []
    errors = getattr(settlement, "route_edit_errors", {}) or {}
    counts = getattr(settlement, "route_edit_counts", {}) or {}
    for operation in enabled_operations(operations):
        if operation.get("domain") != "settlement":
            continue
        if _route_parts(operation) is None:
            continue
        operation_id = str(operation.get("id"))
        error = errors.get(operation_id)
        if error:
            reports.append(_result(operation, error))
            continue
        matched = int(counts.get(operation_id, 0))
        reports.append(_result(
            operation, "applied" if matched else "unmatched", matched,
            action=str(operation.get("action") or "remove")))
    return reports


def plan_realm_feature_change(
        land: np.ndarray, realm: np.ndarray, row: int, col: int,
        action: str, expected_realm_id: int | None = None,
        protected: np.ndarray | None = None) -> dict[str, Any]:
    """Plan one connected realm-border band without mutating the field."""
    values = np.asarray(realm)
    land = np.asarray(land, dtype=bool)
    if not land[row, col]:
        return {"status": "unmatched"}
    old_id = int(values[row, col])
    if old_id < 0 or (expected_realm_id is not None
                      and old_id != int(expected_realm_id)):
        return {"status": "unmatched", "old_id": old_id}
    selected = component_at((values == old_id) & land, row, col)
    action = str(action or "")
    replacements = values.copy()
    if action == "expand":
        changed = neighbor_ring(selected) & land & (values != old_id)
        replacements[changed] = old_id
    elif action == "shrink":
        changed = boundary_cells(selected)
        if protected is not None:
            changed &= ~np.asarray(protected, dtype=bool)
        height, width = values.shape
        fallback = boundary_values(
            values, selected, land & (values != old_id))
        fallback_id = fallback.most_common(1)[0][0] if fallback else -1
        for y, x in zip(*np.nonzero(changed)):
            candidates = []
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, (x + dx) % width
                if (0 <= ny < height and land[ny, nx]
                        and int(values[ny, nx]) != old_id):
                    candidates.append(int(values[ny, nx]))
            replacements[y, x] = (
                Counter(candidates).most_common(1)[0][0]
                if candidates else fallback_id)
    else:
        return {"status": "unsupported", "old_id": old_id}
    if not changed.any():
        return {"status": "no_boundary", "old_id": old_id,
                "selected": selected, "changed": changed,
                "replacements": replacements}
    return {"status": "applied", "old_id": old_id,
            "selected": selected, "changed": changed,
            "replacements": replacements}


def apply_realm_feature_changes(
        grid, land: np.ndarray, settlement,
        operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Replay authored realm expansion/shrinkage after realm growth."""
    result = np.asarray(settlement.realm).copy()
    protected = np.zeros(result.shape, dtype=bool)
    protected_places = ((getattr(settlement.civ, "cradles", []) or [])
                        + (getattr(settlement.civ, "secondary", []) or []))
    for seat in protected_places:
        try:
            protected[int(seat["row"]), int(seat["col"])] = True
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    reports = []
    changed_any = False
    for operation in enabled_operations(operations):
        if (operation.get("domain") != "settlement"
                or operation.get("feature_type") != "realm"):
            continue
        try:
            row, col = anchor_cell(grid, operation)
        except ValueError as exc:
            reports.append(_result(
                operation, "invalid_anchor", reason=str(exc)))
            continue
        parts = str(operation.get("feature_id") or "").split(":")
        try:
            expected_id = int(parts[2]) if len(parts) >= 3 else None
        except (TypeError, ValueError):
            expected_id = None
        action = str(operation.get("action") or "")
        planned = plan_realm_feature_change(
            land, result, row, col, action, expected_id, protected)
        if planned["status"] != "applied":
            reports.append(_result(operation, planned["status"]))
            continue
        changed = planned["changed"]
        result[changed] = planned["replacements"][changed]
        changed_any = True
        reports.append(_result(
            operation, "applied", int(changed.sum()), action=action,
            realm_id=int(planned["old_id"])))
    if changed_any:
        settlement.realm = result.astype(np.int16)
        # Forts record their owning realm, so recompute them against the edited
        # frontier rather than leaving stale ownership metadata.
        settlement.find_passes()
    return reports
