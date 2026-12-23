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

A *keep* is the other way round: the author wants a generated settlement to
hold through every rebuild. It stands on the cell it stood on: the same kind
of settlement within two cells is moved back, and one is founded again when
none is near. The rebuild's report says whether it held, and why not when the
sea has taken the cell.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

import numpy as np

from .edit_schema import enabled_operations
from .lake_suggestions import is_fill


MIN_AUTHOR_SUITABILITY = 0.20


def author_site_fit(suitability, land, row: int, col: int) -> float:
    """The suitability an author-placed settlement is judged by.

    The saved score is smoothed with the sea counted as zero, so a shore or
    river-mouth cell reads well below the ground one cell inland. A town on
    the shore draws on that ground, so a cell that touches water is judged by
    the best land cell around it (itself and its eight neighbours, wrapping
    east-west). A cell with no water beside it keeps its own score.
    """
    scores = np.asarray(suitability, dtype=float)
    land = np.asarray(land, dtype=bool)
    height, width = scores.shape
    own = float(scores[row, col]) if land[row, col] else float("nan")
    best = own
    shore = False
    for dr in (-1, 0, 1):
        r = row + dr
        if not 0 <= r < height:
            continue
        for dc in (-1, 0, 1):
            c = (col + dc) % width
            if not land[r, c]:
                shore = True
                continue
            value = float(scores[r, c])
            if np.isfinite(value) and not value <= best:
                best = value
    return best if shore else own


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


def hydrology_feature_masks(grid, operations: Iterable[Mapping[str, Any]]):
    """Rasterise author constraints once for water solves on the same grid."""
    from .river_inclusion import inclusion_mask, is_line
    lake_anchors = np.zeros((grid.h, grid.w), dtype=bool)
    lines = []
    for operation in enabled_operations(operations):
        if is_line(operation):
            lines.append(operation)
            continue
        if (operation.get("domain") != "hydrology"
                or operation.get("feature_type") != "lake" or is_fill(operation)):
            continue
        try:
            row, col = anchor_cell(grid, operation)
        except ValueError:
            continue
        lake_anchors[row, col] = True
    return lake_anchors, inclusion_mask(lines, grid.w, grid.h) if lines else None


def configure_hydrology_feature_removals(
        grid, hydrology, operations: Iterable[Mapping[str, Any]], *, prepared=None,
        include_lake_fills=True) -> None:
    """Install constraints that must participate in the hydrology solve.

    Lakes affect routed discharge, so suppressing them after ``run()`` would
    leave the visible water and the flux calculation disagreeing. Their
    anchors are registered before the solve. Repeated solves may supply
    masks prepared on this grid from these operations; each gets its own
    arrays and exclusion counts, never another solve's mutable state.
    """
    if prepared is None:
        lake_anchors, lines = hydrology_feature_masks(grid, operations)
    else:
        lake_anchors, lines = prepared
        lake_anchors = lake_anchors.copy()
        lines = None if lines is None else lines.copy()
    hydrology.lake_exclusion_mask = lake_anchors
    hydrology.lake_exclusion_counts = {}
    if include_lake_fills:
        fills = [operation for operation in enabled_operations(operations) if is_fill(operation)]
        if fills:
            hydrology.authored_lake_fills = fills
    # A river the author laid along a line routes its water in the same solve
    # (world/river_inclusion.py), so the lakes it feeds and the discharge it
    # carries agree with it.
    if lines is not None:
        hydrology.channel_inclusion_mask = lines
    # River sources (world/river_sources.py, RV3) add extra catchment runoff in
    # hydrology without forcing any downstream channel line.
    from .river_sources import is_source
    sources = [operation for operation in enabled_operations(operations) if is_source(operation)]
    if sources:
        existing = list(getattr(hydrology, "author_river_sources", None) or ())
        hydrology.author_river_sources = [*existing, *sources]


def apply_hydrology_feature_removals(
        grid, hydrology, operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Apply river and standing-water exclusions, then retrace channels once.

    Rivers laid along a line were routed in the solve itself; each is
    reported here, after the last trace, cell by cell, with the old course
    it replaces when it replaces one.
    """
    from . import river_branches as branches
    from .river_inclusion import (is_line, replaces_course, report as line_report,
                                  retire_courses, traced_fields)
    from .river_sources import evaluate_source_outcome, is_source
    reports: list[dict] = []
    lines: list[tuple[int, dict]] = []
    sources: list[tuple[int, dict]] = []
    exclusion = np.asarray(getattr(
        hydrology, "channel_exclusion_mask",
        np.zeros((grid.h, grid.w), dtype=bool)), dtype=bool).copy()
    changed = False

    for operation in enabled_operations(operations):
        if operation.get("domain") != "hydrology":
            continue
        if is_line(operation):
            lines.append((len(reports), operation))
            reports.append({})
            continue
        if is_source(operation):
            sources.append((len(reports), operation))
            reports.append({})
            continue
        if branches.is_removal(operation):
            # One tributary, read off the channels just traced
            # (world/river_branches.py); its water still runs where it did.
            row, selected = branches.apply(grid, hydrology, operation, exclusion)
            reports.append(row)
            if selected is not None:
                exclusion |= selected
                changed = True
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
            if is_fill(operation):
                lake_id = int(hydrology.lake_id[row, col])
                node = next((node for node in hydrology.lake_nodes
                             if node.id == lake_id and node.routing.get("authored_level")), None)
                reports.append(_result(operation, "unmatched") if node is None else
                               _result(operation, "applied", len(node.cells), level_m=node.level_m))
                continue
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
    # A line that replaces the old course leaves that stretch dry where no
    # other river still runs into it (world/river_inclusion.retire_courses).
    replaced = {}
    if any(replaces_course(operation) for _index, operation in lines):
        retired, details = retire_courses(hydrology, [operation for _index, operation in lines])
        replaced = {lines[position][0]: detail for position, detail in details.items()}
        if retired.any():
            exclusion |= retired.reshape(exclusion.shape)
            hydrology.channel_exclusion_mask = exclusion
            hydrology.trace_rivers()
    traced = traced_fields(hydrology) if lines else None
    for index, operation in lines:
        reports[index] = line_report(grid, hydrology, operation, replaced.get(index), traced)
    for index, operation in sources:
        reports[index] = evaluate_source_outcome(grid, hydrology, operation)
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
        action = str(operation.get("action") or "remove")
        parts = str(operation.get("feature_id") or "").split(":")
        role = str(operation.get("feature_role") or (
            parts[2] if len(parts) == 3 else ""))
        prefix = role[:1]
        if prefix not in groups:
            reports.append(_result(operation, "unsupported"))
            continue
        group_name, primary = groups[prefix]
        rows = getattr(civilization, group_name, None)
        if not isinstance(rows, list):
            reports.append(_result(operation, "unmatched"))
            continue
        if action == "keep":
            report, moved = _keep_settlement(grid, civilization, groups, rows,
                                             primary, operation)
            reports.append(report)
            changed = changed or moved
            continue
        if action == "add":
            try:
                target = anchor_cell(grid, {
                    "lat": operation.get("target_lat", operation.get("lat")),
                    "lon": operation.get("target_lon", operation.get("lon")),
                })
            except ValueError as exc:
                reports.append(_result(
                    operation, "invalid_destination", reason=str(exc)))
                continue
            if not bool(np.asarray(civilization.land, dtype=bool)[target]):
                reports.append(_result(operation, "destination_is_water"))
                continue
            suitability = getattr(civilization, "suitability", None)
            if (suitability is not None
                    and not author_site_fit(
                        suitability, civilization.land, *target)
                    >= MIN_AUTHOR_SUITABILITY):
                reports.append(_result(
                    operation, "destination_below_suitability",
                    reason="Settlement suitability is below 20%"))
                continue
            occupied = {
                (int(row.get("row", -1)), int(row.get("col", -1)))
                for candidate_group, _candidate_primary in groups.values()
                for row in (getattr(civilization, candidate_group, []) or [])
            }
            if target in occupied:
                reports.append(_result(operation, "destination_occupied"))
                continue
            flat_index = target[0] * grid.w + target[1]
            placed = civilization._describe(flat_index, primary)
            placed["author_placed"] = True
            placed["author_tier"] = str(
                operation.get("settlement_tier") or "town")
            author_name = str(operation.get("author_name") or "").strip()
            if author_name:
                placed["author_name"] = author_name
            rows.append(placed)
            changed = True
            reports.append(_result(
                operation, "applied", 1, action="add",
                destination_row=target[0], destination_col=target[1]))
            continue
        try:
            source = anchor_cell(grid, operation)
        except ValueError as exc:
            reports.append(_result(
                operation, "invalid_anchor", reason=str(exc)))
            continue
        index = next((i for i, row in enumerate(rows)
                      if (int(row.get("row", -1)), int(row.get("col", -1)))
                      == source), None)
        if index is None:
            reports.append(_result(operation, "unmatched"))
            continue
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


#: How far a kept settlement may have drifted and still be the one the author
#: kept, in cells: the reach name continuity uses for "the same place".
KEEP_REACH_CELLS = 2
#: What a settlement moved back to its kept cell carries with it.
_CARRIED_KEYS = ("nation_realm_id", "nation_realm_name", "landmass_seat",
                 "author_placed", "author_tier", "author_name")


def _keep_settlement(grid, civilization, groups, rows, primary,
                     operation: Mapping[str, Any]) -> tuple[dict, bool]:
    """Hold one kept settlement on its cell; the report and whether it moved."""
    try:
        target = anchor_cell(grid, operation)
    except ValueError as exc:
        return _result(operation, "invalid_anchor", reason=str(exc)), False
    if not bool(np.asarray(civilization.land, dtype=bool)[target]):
        return _result(operation, "released", action="keep",
                       reason="the ground it stood on is under the sea now"), False
    cell = lambda row: (int(row.get("row", -1)), int(row.get("col", -1)))  # noqa: E731
    if any(cell(row) == target for row in rows):
        return _result(operation, "applied", 0, action="keep", kept="in place"), False
    if any(cell(row) == target
           for group, _primary in groups.values()
           for row in (getattr(civilization, group, None) or [])):
        return _result(operation, "released", action="keep",
                       reason="another kind of settlement stands on its cell"), False
    nearest = None
    for index, row in enumerate(rows):
        row_cells = abs(cell(row)[0] - target[0])
        col_cells = abs(cell(row)[1] - target[1])
        steps = max(row_cells, min(col_cells, grid.w - col_cells))
        if steps <= KEEP_REACH_CELLS and (nearest is None or (steps, index) < nearest):
            nearest = (steps, index)
    placed = civilization._describe(target[0] * grid.w + target[1], primary)
    if nearest is not None:
        previous = rows[nearest[1]]
        for key in _CARRIED_KEYS:
            if key in previous:
                placed[key] = previous[key]
        rows[nearest[1]] = placed
        return _result(operation, "applied", 1, action="keep", kept="moved back",
                       from_row=cell(previous)[0], from_col=cell(previous)[1]), True
    placed["author_kept"] = True
    rows.append(placed)
    return _result(operation, "applied", 1, action="keep", kept="founded again"), True


def _route_parts(operation: Mapping[str, Any]) -> tuple[str, str, str] | None:
    kind = str(operation.get("feature_type") or "")
    if kind not in {"road", "sea_lane", "river_service"}:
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
        if action not in {"remove", "reroute", "keep"} or (action == "keep" and kind != "road"):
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
        extra = {}
        if operation.get("action") == "keep":
            extra["followed_share"] = _kept_road_share(settlement, operation)
        reports.append(_result(
            operation, "applied" if matched else "released", matched,
            action=str(operation.get("action") or "remove"), **extra)
            if operation.get("action") == "keep" else _result(
            operation, "applied" if matched else "unmatched", matched,
            action=str(operation.get("action") or "remove")))
    return reports


#: The routes an author draws: a road, a sea lane between harbours, a
#: railway, or a navigable river service. One record (``domain: settlement, action: draw``).
AUTHOR_ROUTE_TYPES = ("road", "sea_lane", "railway", "river_service")


def is_author_route(operation: Any) -> bool:
    """A road or sea lane the author drew on a saved world (the Sculptor's
    Road tool), or one a drawing or an imported map brought (world/recipe_roads.py)."""
    return (isinstance(operation, Mapping) and operation.get("domain") == "settlement"
            and operation.get("action") == "draw"
            and operation.get("feature_type") in AUTHOR_ROUTE_TYPES)


def is_author_road(operation: Any) -> bool:
    """A road the author drew (not a sea lane)."""
    return is_author_route(operation) and operation.get("feature_type") == "road"


def author_road(operation: Mapping[str, Any]) -> dict | None:
    """One drawn road or sea lane as the settlements build it, or None when it
    has no line.

    The line is the blank canvas's road record (`{"points": [[lon, lat],
    ...]}`, world/drawn_rivers.normalise_roads), so the two are bounded and
    read alike; the name and rank are the author's. ``joined`` says which
    ends the author joined to a town (the Road tool's ``ends``), which follow
    that town a little further on a rebuild (world/settlement.AUTHOR_ROUTE_FOLLOW).
    """
    from .drawn_rivers import normalise_roads
    from .river_service import RIVER_SERVICE_DIRECTIONS
    from .route_kinds import rail_kind, river_service_kind, road_kind
    ftype = operation.get("feature_type")
    if ftype == "river_service":
        raw_ends = operation.get("ends")
        ends = [str(item).strip() if item else "" for item in (raw_ends if isinstance(raw_ends, (list, tuple)) else [])]
        raw_reaches = operation.get("reaches")
        reaches = []
        if isinstance(raw_reaches, (list, tuple)):
            for item in raw_reaches:
                try:
                    reaches.append(int(item))
                except (TypeError, ValueError):
                    return None
        direction = str(operation.get("direction") or "both").strip().lower()
        if direction not in RIVER_SERVICE_DIRECTIONS:
            return None
        rows = normalise_roads([{"points": operation.get("points")}]) if operation.get("points") else []
        points = rows[0]["points"] if rows else []
        if not points and len([e for e in ends if e]) != 2:
            return None
        return {
            "id": str(operation.get("id") or ""),
            "points": points,
            "name": str(operation.get("name") or "").strip()[:120],
            "road_class": river_service_kind(operation.get("road_class")),
            "direction": direction,
            "reaches": reaches,
            "ends": ends[:2],
            "joined": [bool(ends[index]) if index < len(ends) else False for index in (0, 1)],
        }
    rows = normalise_roads([{"points": operation.get("points")}])
    if not rows:
        return None
    # A road's kind (world/route_kinds.py: the three ranks and the kinds
    # beyond them), or a railway's.
    road_class = (rail_kind(operation.get("road_class"))
                  if ftype == "railway"
                  else road_kind(operation.get("road_class")))
    ends = operation.get("ends")
    ends = list(ends) if isinstance(ends, (list, tuple)) else []
    return {"id": str(operation.get("id") or ""), "points": rows[0]["points"],
            "name": str(operation.get("name") or "").strip()[:120],
            "road_class": road_class,
            **({"fixed_nodes": True} if operation.get("origin") == "trade" else {}),
            "joined": [bool(ends[index]) if index < len(ends) else False for index in (0, 1)]}


def configure_author_roads(settlement, operations: Iterable[Mapping[str, Any]]) -> None:
    """Hand the settlements every enabled road, sea lane, railway and river
    service the author drew, in drawing order."""
    roads, lanes, rails, river_services, invalid = [], [], [], [], []
    for operation in enabled_operations(operations):
        if not is_author_route(operation):
            continue
        road = author_road(operation)
        if road is None:
            invalid.append(str(operation.get("id")))
            continue
        {"sea_lane": lanes, "railway": rails, "river_service": river_services}.get(
            operation.get("feature_type"), roads).append(road)
    settlement.author_roads = roads
    settlement.author_sea_lanes = lanes
    settlement.author_railways = rails
    settlement.author_river_services = river_services
    settlement.author_road_invalid = invalid


def report_author_roads(settlement, operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Say, route by route, whether each drawn road or sea lane was built and
    where it ends."""
    results = getattr(settlement, "author_road_results", {}) or {}
    reports = []
    for operation in enabled_operations(operations):
        if not is_author_route(operation):
            continue
        row = results.get(str(operation.get("id"))) or {"status": "invalid"}
        status = row.get("status", "invalid")
        extra = {key: row[key] for key in ("ends", "land_share", "mended", "reason")
                 if key in row}
        if "mended" in extra or "reason" in extra:
            # Mended onto the grid or left out (world/route_repair.py): named,
            # so the build log and the import report can say which.
            extra["feature_name"] = str(operation.get("feature_name")
                                        or operation.get("name") or operation.get("id") or "")
        reports.append(_result(operation, status, int(row.get("cells", 0)),
                               action="draw", **extra))
    return reports


def _kept_road_share(settlement, operation: Mapping[str, Any]) -> float | None:
    """How much of a kept road's old line the rebuilt road runs within a cell of."""
    from .drawn_rivers import river_cells
    land = np.asarray(getattr(settlement, "land", None))
    if land.ndim != 2:
        return None
    wanted = ((getattr(settlement, "route_change_ends", None) or {}).get(str(operation.get("id")))
              or sorted(map(str, operation.get("feature_roles") or [])))
    for ends, path in zip(getattr(settlement, "road_ends", []) or [], getattr(settlement, "roads", []) or []):
        if sorted(map(str, ends)) != wanted:
            continue
        height, width = land.shape
        old = set(map(tuple, river_cells(operation.get("path") or [], width, height)))
        # A road is saved as points a coarse step apart; both lines are drawn
        # cell by cell before they are compared.
        rows_cols = np.asarray(path, dtype=int).reshape(-1, 2)
        new = river_cells([[-180.0 + (col + 0.5) * 360.0 / width, 90.0 - (row + 0.5) * 180.0 / height]
                           for row, col in rows_cols.tolist()], width, height)
        if not old or not new:
            return None
        near = set()
        for row, col in new:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    near.add((min(height - 1, max(0, row + dy)), (col + dx) % width))
        return round(len(old & near) / len(old), 3)
    return None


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


def apply_realm_removals(
        grid, civilization, operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Take away the realms the author removed, before realms are grown.

    A realm is the ground its capital's flood reaches, so removing one means
    its capital stops raising a flag: a founding hearth steps down to a
    regional centre and a provincial seat is never seated again. The places
    themselves stay, with their names, roads and ports. The ground goes to
    whichever neighbouring realm reaches it by travel cost, and what nobody
    reaches is wilderness -- the realm is simply never founded, which is
    what makes the edit hold through every later rebuild: the capital is
    found again by where it stands (``seat_lat``/``seat_lon``), within the
    reach name continuity uses for "the same place", not by a number that a
    rebuild may give to another realm.
    """
    groups = ("cradles", "secondary", "towns")
    reports: list[dict] = []
    changed = False
    for operation in enabled_operations(operations):
        if (operation.get("domain") != "settlement"
                or operation.get("feature_type") != "realm"
                or str(operation.get("action") or "") != "remove"):
            continue
        try:
            row, col = anchor_cell(grid, {"lat": operation.get("seat_lat"),
                                          "lon": operation.get("seat_lon")})
        except ValueError as exc:
            reports.append(_result(operation, "invalid_anchor", reason=str(exc)))
            continue
        best = None
        for group in groups:
            for index, place in enumerate(getattr(civilization, group, None) or []):
                try:
                    d_row = abs(int(place["row"]) - row)
                    d_col = abs(int(place["col"]) - col)
                except (KeyError, TypeError, ValueError):
                    continue
                d_col = min(d_col, grid.w - d_col)
                reach = max(d_row, d_col)
                if reach <= KEEP_REACH_CELLS and (best is None or reach < best[0]):
                    best = (reach, group, index)
        if best is None:
            reports.append(_result(operation, "unmatched"))
            continue
        _reach, group, index = best
        rows = getattr(civilization, group)
        place = rows[index]
        if group == "cradles":
            rows.pop(index)
            place = dict(place, primary=False, no_seat=True, realm_removed=True)
            civilization.secondary.append(place)
        else:
            place["no_seat"] = True
            place["realm_removed"] = True
        # A merge (world/nations.py) carries the ground the realm held: no
        # other place on it raises a flag in its stead, or the self-sizing
        # flood seats the next town there and the merged realm comes back
        # under its old name. The places stay, as towns of the realm that
        # took the ground.
        absorbed = 0
        if isinstance(operation.get("footprint"), Mapping):
            from .terrain_footprint import decode_mask
            try:
                held = decode_mask(operation["footprint"], (grid.h, grid.w))
            except ValueError:
                held = None
            for other_group in ("secondary", "towns") if held is not None else ():
                for other in getattr(civilization, other_group, None) or []:
                    try:
                        inside = bool(held[int(other["row"]), int(other["col"])])
                    except (KeyError, TypeError, ValueError, IndexError):
                        continue
                    if inside and not other.get("no_seat"):
                        other["no_seat"] = True
                        absorbed += 1
        changed = True
        reports.append(_result(operation, "applied", 1, action="remove",
                               stepped_down=group,
                               **({"merged_places": absorbed} if absorbed else {})))
    if changed and hasattr(civilization, "_mark_ports"):
        civilization._mark_ports()
    return reports


def is_author_realm(place: Mapping[str, Any]) -> bool:
    """Whether a founding hearth is one of the author's realms.

    The author's realms are the ones they named on the realm roster
    (pinned, traced as a border, or named alone and carried by one of the
    model's hearths: all three carry ``nation_realm_id`` or
    ``nation_realm_name``) and the capitals they placed with the Sculptor's
    Settlement tool (``author_placed``). Everything else is the model's.
    """
    return bool(place.get("nation_realm_id") or place.get("nation_realm_name")
                or place.get("author_placed"))


def apply_realm_source(civilization, cfg) -> dict:
    """Keep only the author's realms when ``realm_source`` is ``"authored"``.

    "Clear generated realms": every founding hearth the model chose steps
    down to a regional centre that never raises a flag -- the place, its
    name, its roads and its port all stay -- exactly as a removed realm's
    capital does (:func:`apply_realm_removals`). The author's realms are the
    whole cradle list, so with none of them the realm map is empty and all
    the land is unclaimed. No provincial seat is raised either
    (``Settlements._realm_candidates``). Returns an account for the log.
    """
    source = str(getattr(cfg, "realm_source", "generated") or "generated")
    cradles = list(getattr(civilization, "cradles", None) or [])
    if source != "authored":
        return {"source": source, "kept": len(cradles), "stepped_down": 0}
    kept, stepped = [], []
    for place in cradles:
        if is_author_realm(place):
            kept.append(place)
        else:
            stepped.append(dict(place, primary=False, no_seat=True,
                                realm_generated=True))
    civilization.cradles = kept
    # The same places, so the same ports: nothing is marked again.
    civilization.secondary = list(getattr(civilization, "secondary", None) or []) + stepped
    return {"source": source, "kept": len(kept), "stepped_down": len(stepped)}


def apply_realm_feature_changes(
        grid, land: np.ndarray, settlement,
        operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Replay authored realm edits after realm growth, in the order made.

    Expand and shrink move one band of a frontier; ``assign`` gives painted
    ground to a nation or to the wilderness (world/nations.py). A removed
    realm was never founded (:func:`apply_realm_removals`).
    """
    from .nations import apply_assignment, apply_capital_move, is_assignment
    from .disc_shape import back_cells
    back = back_cells(grid, getattr(settlement, "cfg", None))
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
    capital_moves = {}
    political_seats = {}
    for operation in enabled_operations(operations):
        if (operation.get("domain") != "settlement"
                or operation.get("feature_type") != "realm"
                or str(operation.get("action") or "") == "remove"):
            # A removed realm is never founded (apply_realm_removals).
            continue
        if operation.get("action") == "make_capital":
            moved = apply_capital_move(grid, land, result, settlement, operation, capital_moves,
                                       political_seats)
            reports.append(_result(operation, **moved, action="make_capital"))
            continue
        if is_assignment(operation):
            painted = apply_assignment(
                grid, land, result, getattr(settlement, "realm_seats", None) or [],
                operation, back=back, political_seats=political_seats)
            if painted["status"] == "applied":
                changed_any = True
            reports.append(_result(
                operation, painted["status"], painted["cells"], action="assign",
                **({"realm_id": painted["target"]} if "target" in painted else {}),
                **({"other_face": painted["other_face"]} if painted.get("other_face") else {}),
                **({"reason": painted["reason"]} if painted.get("reason") else {})))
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
        protected_cells = protected
        if political_seats:
            protected_cells = protected.copy()
            for cell in political_seats.values():
                protected_cells[cell] = True
        planned = plan_realm_feature_change(
            land, result, row, col, action, expected_id, protected_cells)
        if planned["status"] != "applied":
            reports.append(_result(operation, planned["status"]))
            continue
        changed = planned["changed"]
        result[changed] = planned["replacements"][changed]
        changed_any = True
        reports.append(_result(
            operation, "applied", int(changed.sum()), action=action,
            realm_id=int(planned["old_id"])))
    if capital_moves:
        settlement.capital_moves = capital_moves
    elif "capital_moves" in vars(settlement):
        del settlement.capital_moves
    if changed_any:
        settlement.realm = result.astype(np.int16)
        if getattr(settlement, "realm_growth_km", None) is not None:
            from .settlement import fit_reach
            settlement.realm_growth_km = fit_reach(settlement.realm_growth_km, settlement.realm)
        if back is not None and hasattr(settlement, "keep_on_faces"):
            # A two-sided disc: whatever the edits did, a realm is one face's.
            settlement.keep_on_faces(back)
        # Forts record their owning realm, so recompute them against the edited
        # frontier rather than leaving stale ownership metadata.
        settlement.find_passes()
    return reports


def plan_fantasy_feature_change(
        land: np.ndarray, fantasy_id: np.ndarray, row: int, col: int,
        action: str, expected_fantasy_id: int | None = None
) -> dict[str, Any]:
    """Plan a whole generated magical footprint or one boundary band.

    ``fantasy_id`` identifies a generated place/type rather than an arbitrary
    painted component.  Some valid features (floating isles and drowned ruins
    in particular) are naturally fragmented, so selection and editing retain
    every cell with that id instead of silently leaving orphan fragments.
    """
    values = np.asarray(fantasy_id)
    land = np.asarray(land, dtype=bool)
    old_id = int(values[row, col])
    if old_id <= 0 or (expected_fantasy_id is not None
                       and old_id != int(expected_fantasy_id)):
        return {"status": "unmatched", "old_id": old_id}
    selected = values == old_id
    surface = land if bool(land[row, col]) else ~land
    action = str(action or "remove")
    if action == "remove":
        changed = selected.copy()
    elif action == "expand":
        # A magical place may claim ordinary ground of the same surface type,
        # but never overwrite another generated place of power.
        changed = neighbor_ring(selected) & surface & (values == 0)
    elif action == "shrink":
        changed = boundary_cells(selected)
    else:
        return {"status": "unsupported", "old_id": old_id}
    if not changed.any():
        return {"status": "no_boundary", "old_id": old_id,
                "selected": selected, "changed": changed}
    return {"status": "applied", "old_id": old_id,
            "selected": selected, "changed": changed}


def _fantasy_expansion_intensity(
        intensity: np.ndarray, selected: np.ndarray) -> np.ndarray:
    """Blend a new boundary band from its strongest existing neighbour."""
    source = np.where(selected, np.asarray(intensity, dtype=float), 0.0)
    neighbours = np.maximum(np.roll(source, 1, axis=1),
                            np.roll(source, -1, axis=1))
    neighbours[1:] = np.maximum(neighbours[1:], source[:-1])
    neighbours[:-1] = np.maximum(neighbours[:-1], source[1:])
    return np.clip(np.maximum(0.31, neighbours * 0.82), 0.0, 1.0)


def _refresh_fantasy_region(grid, fantasy, fantasy_id: int) -> None:
    """Keep region metadata and leyline nodes aligned with the edited raster."""
    values = np.asarray(fantasy.id_map)
    matching = [
        index for index, region in enumerate(getattr(fantasy, "regions", []) or [])
        if int(region.get("fantasy_id", 0) or 0) == int(fantasy_id)
        and not region.get("author_named") and not region.get("custom_lore")
    ]
    mask = values == int(fantasy_id)
    if not mask.any():
        removed_themes = {
            fantasy.regions[index].get("theme") for index in matching
            if fantasy.regions[index].get("theme")
        }
        fantasy.regions = [
            region for index, region in enumerate(fantasy.regions)
            if index not in set(matching)
        ]
        remaining_themes = {
            region.get("theme") for region in fantasy.regions
            if region.get("theme")
        }
        descriptions = {
            "volcanic": "a volcanic chain and the country it poisons",
            "blight": "a blight eating one realm's farmland",
            "fey": "a fey hinterland and the isles above it",
            "ocean": "a maelstrom and the coast it drowned",
            "frost": "a frostbound reach",
            "fungal": "a fungal wood in the wet tropics",
        }
        discarded = {
            descriptions[theme] for theme in removed_themes - remaining_themes
            if theme in descriptions
        }
        fantasy.themes = [
            theme for theme in (getattr(fantasy, "themes", []) or [])
            if theme not in discarded
        ]
        return
    if not matching:
        # A generated raster without its source record is an old/incomplete
        # world. Preserve the raster edit, but do not invent lore metadata.
        return
    weights = np.asarray(grid.cell_area_km2, dtype=float)[mask]
    xyz = np.asarray(grid.xyz, dtype=float)[mask]
    centre = np.average(xyz, axis=0, weights=weights)
    centre /= max(float(np.linalg.norm(centre)), 1e-12)
    latitude = float(np.rad2deg(np.arcsin(np.clip(centre[2], -1.0, 1.0))))
    longitude = float(np.rad2deg(np.arctan2(centre[1], centre[0])))
    area = float(weights.sum())
    region = fantasy.regions[matching[0]]
    region["lat"] = latitude
    region["lon"] = longitude
    region["area_km2"] = area
    region["radius_km"] = float(np.sqrt(area / np.pi))


def apply_fantasy_feature_changes(
        grid, land: np.ndarray, fantasy,
        operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Replay magical-region removal/resizing before roads are solved.

    Leylines are a derived network of region nodes, so they are regenerated
    after the authoritative footprints and metadata have changed.
    """
    relevant = [
        operation for operation in enabled_operations(operations)
        if operation.get("domain") == "fantasy"
        and operation.get("feature_type") == "magical_region"
    ]
    if not relevant:
        return []
    if fantasy is None:
        return [_result(operation, "unmatched") for operation in relevant]

    values = np.asarray(fantasy.id_map).copy()
    intensity = np.asarray(fantasy.intensity, dtype=float).copy()
    reports = []
    changed_any = False
    for operation in relevant:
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
        action = str(operation.get("action") or "remove")
        planned = plan_fantasy_feature_change(
            land, values, row, col, action, expected_id)
        if planned["status"] != "applied":
            reports.append(_result(operation, planned["status"]))
            continue
        changed = np.asarray(planned["changed"], dtype=bool)
        fantasy_id = int(planned["old_id"])
        if action == "expand":
            intensity[changed] = _fantasy_expansion_intensity(
                intensity, planned["selected"])[changed]
            values[changed] = fantasy_id
        else:
            values[changed] = 0
            intensity[changed] = 0.0
        fantasy.id_map = values.astype(np.int16)
        fantasy.intensity = np.clip(intensity, 0.0, 1.0).astype(np.float32)
        _refresh_fantasy_region(grid, fantasy, fantasy_id)
        changed_any = True
        reports.append(_result(
            operation, "applied", int(changed.sum()), action=action,
            fantasy_id=fantasy_id))
    if changed_any:
        fantasy.leylines = fantasy._leylines()
    return reports
