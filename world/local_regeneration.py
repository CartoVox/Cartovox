"""Versioned boundaries and provenance for selective world rebuilds.

This module does not run a rebuild. It records the geographic footprint the
author actually changed, the pipeline dependencies which can escape that
footprint, and how Apply will carry the batch: from the names, from the
peoples, as a local rebuild of the area the edit reaches, or as a whole-world
rebuild with the reasons world/edit_influence.analyse gives (the decision
world/local_rebuild.py acts on)."""

from __future__ import annotations

import hashlib
import json
import math
import os
from typing import Any, Iterable, Mapping

import numpy as np

from .edit_influence import LOCAL_LAND_SHARE
from .feature_selection import selection_mask
from .range_brush import range_mask
from .terrain_footprint import decode_mask
from .ui_text import Joined, Text, messages


SCHEMA_VERSION = 2
ALGORITHM = "atlas-local-regeneration-boundary-v2"


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False, default=str)


def _point_mask(grid, latitude: Any, longitude: Any,
                radius_km: Any = 0.0) -> np.ndarray:
    try:
        latitude = float(latitude)
        longitude = float(longitude)
        radius_km = float(radius_km or 0.0)
    except (TypeError, ValueError) as exc:
        raise ValueError("Edit geometry needs numeric coordinates") from exc
    if (not math.isfinite(latitude) or not -90.0 <= latitude <= 90.0
            or not math.isfinite(longitude) or not math.isfinite(radius_km)
            or radius_km < 0.0):
        raise ValueError("Edit geometry is outside the saved world")
    longitude = ((longitude + 180.0) % 360.0) - 180.0
    if radius_km <= 0.0:
        row = min(grid.h - 1, max(
            0, int((90.0 - latitude) / 180.0 * grid.h)))
        col = min(grid.w - 1, max(
            0, int((longitude + 180.0) / 360.0 * grid.w)))
        result = np.zeros((grid.h, grid.w), dtype=bool)
        result[row, col] = True
        return result
    lat = math.radians(latitude)
    lon = math.radians(longitude)
    centre = np.array([
        math.cos(lat) * math.cos(lon),
        math.cos(lat) * math.sin(lon),
        math.sin(lat),
    ])
    distance = np.arccos(np.clip(
        np.einsum("ijk,k->ij", grid.xyz, centre), -1.0, 1.0))
    return distance * grid.radius_km <= min(radius_km, math.pi * grid.radius_km)


def _mask_for_operation(world_dir: str, grid, operation: Mapping[str, Any]
                        ) -> tuple[np.ndarray, str, bool]:
    """Return a conservative saved-grid footprint and its evidence quality."""
    if (str(operation.get("action") or "") == "describe"
            and operation.get("shape") in {"circle", "rect", "polygon"}):
        # A terrain-producing described region uses the sculpt engine's
        # falloff, which can extend beyond the author's nominal shape.
        # Non-terrain prose affects exactly the region the author drew.
        from .region_briefs import region_mask, terrain_operations
        derived = terrain_operations([operation])
        if derived:
            # Kept ground along a long coast is a row of protections; the
            # footprint is all of them.
            mask, evidence, exact = _mask_for_operation(
                world_dir, grid, derived[0])
            for extra in derived[1:]:
                more, _evidence, more_exact = _mask_for_operation(
                    world_dir, grid, extra)
                mask = mask | more
                exact = exact and more_exact
            return mask, f"described region; {evidence}", exact
        return region_mask(grid, operation), "authored region shape", True
    if (str(operation.get("action") or "") == "draw"
            and str(operation.get("feature_type") or "") == "dam"):
        # A dam is its line and the reservoir it floods on the saved ground
        # (world/dams.py): the towns under the water move, the roads go round.
        from .dams import footprint
        return footprint(world_dir, grid, operation), "dam and its reservoir", False
    if (str(operation.get("action") or "") == "draw"
            and str(operation.get("feature_type") or "") in ("road", "sea_lane", "railway",
                                                             "river_service", "river", "wall", "canal")):
        # A drawn road, sea lane, railway, wall or river line is the cells
        # under its line (a route's ends may be taken to a town a cell away,
        # and a river line's water may leave it where the ground rises, so
        # not quite exact).
        from .drawn_rivers import river_cells
        mask = np.zeros((grid.h, grid.w), dtype=bool)
        try:
            for row, col in river_cells(operation.get("points") or [], grid.w, grid.h):
                mask[row, col] = True
        except (TypeError, ValueError, IndexError):
            pass
        # The old course a river line replaces goes dry: its cells too.
        from .river_inclusion import course_cells, replaces_course
        if replaces_course(operation):
            mask.reshape(-1)[course_cells(operation["replaces"]["points"], grid.w, grid.h)] = True
        return mask, f"drawn {str(operation['feature_type']).replace('_', ' ')}", False
    if (str(operation.get("action") or "") == "assign"
            and str(operation.get("feature_type") or "") == "realm"):
        # Ground painted for a nation (world/nations.py): exactly the cells
        # the stroke, lasso or merged footprint covers.
        from .nations import territory_mask
        return territory_mask(grid, operation), "painted realm ground", True
    footprint = operation.get("footprint")
    if isinstance(footprint, Mapping):
        return (decode_mask(footprint, (grid.h, grid.w)),
                "stored exact feature footprint", True)

    feature_id = operation.get("feature_id") or operation.get(
        "source_feature_id")
    if feature_id:
        try:
            selected, label = selection_mask(world_dir, str(feature_id))
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            selected = None
        if selected is not None:
            selected = np.asarray(selected, dtype=bool)
            # A moved settlement has both a saved source and an authored target.
            if (operation.get("target_lat") is not None
                    and operation.get("target_lon") is not None):
                selected |= _point_mask(
                    grid, operation["target_lat"], operation["target_lon"])
            # Rerouting can avoid this circle, although the eventual path can
            # travel beyond both the old line and the avoid area.
            if operation.get("avoid_radius_km") is not None:
                selected |= _point_mask(
                    grid, operation.get("lat"), operation.get("lon"),
                    operation.get("avoid_radius_km"))
            exact = str(operation.get("action") or "") not in {
                "expand", "shrink", "reroute", "move"}
            return selected, f"saved {label} reference", exact

    if str(operation.get("mode") or "") == "range":
        # A drawn crest reaches along its whole run, not around one centre.
        return (range_mask(grid, operation), "drawn range corridor", False)

    if str(operation.get("mode") or "") == "protect" and operation.get("polygon") is not None:
        # A drawn kept area is exactly its corners.
        from .terrain_protection import sculpt_protection_mask
        return (sculpt_protection_mask(grid, operation), "drawn kept area", True)

    if str(operation.get("mode") or "") == "plate_motion":
        # A plate's motion reaches the plate and every plate it borders:
        # each shared boundary is read again from the new relative motion.
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
            plates = np.asarray(saved["plate_id"])
        own = plates == int(operation.get("plate", -1))
        touching = set(np.unique(plates[grid.neighbors8(own.astype(np.int8)).any(axis=0)
                                        & ~own]).tolist())
        return (own | np.isin(plates, list(touching)), "a plate and its neighbours", False)

    if str(operation.get("mode") or "") == "mountain_guide":
        # The marked ground, and the generator's own ranges anywhere it
        # quiets them: in practice the whole land.
        from .mountain_guide import stroke_levels, validate
        return (stroke_levels(grid, validate(operation)) > 0, "the marked mountains", False)

    if str(operation.get("mode") or "") == "level":
        # Levelling reaches every piece of land the world has.
        from .flat_land import land_mask
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
            return (land_mask(saved["elevation"]), "all land", True)

    if str(operation.get("mode") or "") == "built_island":
        # A built island is exactly the cells inside its outline.
        from .built_islands import island_mask
        return (island_mask(grid, operation), "built island", True)

    if str(operation.get("mode") or "") == "archipelago":
        # Every island and every sea cell its shelf pass raises; the
        # generator is the same one the rebuild applies.
        from .archipelago import footprint as archipelago_footprint
        elevation = None
        try:
            with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
                if "elevation" in saved.files:
                    elevation = np.asarray(saved["elevation"], dtype=np.float64)
        except (OSError, ValueError):
            elevation = None
        return (archipelago_footprint(grid, operation, elevation),
                "archipelago islands and shelves", True)

    if str(operation.get("mode") or "") == "island_move":
        # A moved island reaches its old site and its new one.
        from .island_moves import masks as island_masks
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
            old, new = island_masks(grid, operation, saved["elevation"])
        return (old | new, "moved island", True)

    if str(operation.get("mode") or "") == "fold":
        # A stroke painted on a continent map changes exactly the world
        # cells its fold names (world/continent_sculpt.py); on another grid
        # it is painted as the stroke itself.
        fold = operation.get("fold") or {}
        if tuple(fold.get("grid") or ()) == (grid.h, grid.w):
            mask = np.zeros((grid.h, grid.w), dtype=bool)
            mask.reshape(-1)[np.asarray(fold.get("cells") or [], dtype=np.int64)] = True
            return (mask, "continent stroke", True)
        if str(operation.get("tool") or "") == "move_island":
            # A region island's move is its fold alone (continent_sculpt
            # apply_fold): on another grid it changes no world cell.
            return (np.zeros((grid.h, grid.w), dtype=bool), "moved region island", True)
        from .sculpt_stroke import stroke_mask
        return (stroke_mask(grid, {**operation, "mode": "stroke"}), "continent stroke", True)

    if str(operation.get("mode") or "") == "stroke":
        # A painted stroke touches exactly the capsule its path swept.
        from .sculpt_stroke import stroke_mask
        return (stroke_mask(grid, operation), "painted stroke", True)

    if operation.get("lat") is not None and operation.get("lon") is not None:
        radius = operation.get("avoid_radius_km")
        if radius is None:
            radius = operation.get("radius_km", 0.0)
            mode = str(operation.get("mode") or "")
            if radius and mode != "protect":
                # Sculpt falloff reaches two nominal radii.  Aspect and
                # irregularity stretch that support farther; enclosing the
                # maximum is conservative when the exact delta is unavailable.
                aspect = max(1.0, min(8.0, float(
                    operation.get("aspect", 1.0) or 1.0)))
                irregularity = max(0.0, min(1.0, float(
                    operation.get("irregularity", 0.0) or 0.0)))
                radius = float(radius) * 2.0 * aspect * (
                    1.34 if irregularity else 1.0)
        return (_point_mask(grid, operation.get("lat"), operation.get("lon"),
                            radius),
                "authored point" if not radius else "conservative authored radius",
                not bool(radius) or str(operation.get("mode") or "") == "protect")
    raise ValueError("Edit has no resolvable saved-grid footprint")


def _bounds(grid, mask: np.ndarray) -> dict[str, Any] | None:
    rows, columns = np.nonzero(mask)
    if not len(rows):
        return None
    first_row, last_row = int(rows.min()), int(rows.max())
    occupied = np.unique(columns)
    if len(occupied) == grid.w:
        start, end, crosses, span = 0, grid.w - 1, False, 360.0
    else:
        extended = np.r_[occupied, occupied[0] + grid.w]
        gaps = np.diff(extended) - 1
        gap_index = int(np.argmax(gaps))
        start = int(occupied[(gap_index + 1) % len(occupied)])
        end = int(occupied[gap_index])
        cells = grid.w - int(gaps[gap_index])
        span = cells * 360.0 / grid.w
        crosses = start > end
    west = -180.0 + start * 360.0 / grid.w
    east = 180.0 if not crosses and end == grid.w - 1 else (
        -180.0 + (end + 1) * 360.0 / grid.w)
    return {
        "north": round(90.0 - first_row * 180.0 / grid.h, 6),
        "south": round(90.0 - (last_row + 1) * 180.0 / grid.h, 6),
        "west": round(west, 6),
        "east": round(east, 6),
        "crosses_antimeridian": bool(crosses),
        "longitude_span_deg": round(span, 6),
    }


def _area(grid, mask: np.ndarray) -> dict[str, Any]:
    return {
        "cells": int(mask.sum()),
        "area_km2": float(grid.cell_area_km2[mask].sum()),
        "bounds": _bounds(grid, mask),
    }


def _mask_summary(grid, mask: np.ndarray, request: np.ndarray
                  ) -> dict[str, Any]:
    result = _area(grid, mask)
    overlap = mask & request
    result.update({
        "overlap_cells": int(overlap.sum()),
        "overlap_area_km2": float(grid.cell_area_km2[overlap].sum()),
    })
    return result


#: A plain title for each reason world/edit_influence.analyse gives for
#: rebuilding the whole world; its own reason text is the detail. The
#: review's titles and statements are ``Text`` (world/ui_text.py), so the
#: review says them in the reader's language.
FULL_REBUILD_TITLES = {
    "imported": "An imported map is read again whole",
    "replay": "An earlier edit changed",
    "coast": "The coast moves",
    "valley": "A river line moved or was taken away",
    "geometry": "An edited feature could not be found",
    "placed_climate": "A described region places a climate",
    "described_sand": "A described region names a desert's sand",
    "delta": "A described region asks for a delta",
    "island_move": "An island moves",
    "archipelago": "An archipelago rises",
    "plate_motion": "A plate's motion changes",
    "mountain_guide": "The mountain guide changes",
    "ice": "The edit reaches ice or lasting snow",
    "glacial_history": "The ground was worn by the ice age",
    "too_large": "The edit reaches too much of the land",
    "saved_ground": "The saved ground cannot be read back",
    "updated": "CartoVox was updated",
    "unmeasured": "The edit's reach could not be measured",
}


def _sentence(text: str) -> str:
    if isinstance(text, Text) and text.key[:1].isalpha():
        # The same sentence capitalised and stopped, as its own message.
        key = text.key.strip()
        return Text(key[0].upper() + key[1:] + ("" if key.endswith(".") else "."), **text.values)
    text = str(text or "").strip()
    if not text:
        return ""
    return text[0].upper() + text[1:] + ("" if text.endswith(".") else ".")


def _said(record: dict[str, Any], *fields: str) -> dict[str, Any]:
    """``record`` with the sidecar its ``Text`` fields are said from."""
    sidecar = messages(record, fields)
    if sidecar:
        record["i18n"] = sidecar
    return record


def _full_rebuild_reasons(local_rebuild: Mapping[str, Any] | None,
                          resume_reason: str) -> list[dict[str, Any]]:
    """Why Apply rebuilds the whole world, from the decision the rebuild makes.

    ``local_rebuild`` is the report of world/edit_influence.analyse, the same
    decision world/local_rebuild.py acts on; nothing here runs a rebuild.
    """
    reasons = []
    for row in (local_rebuild or {}).get("blockers") or []:
        code = str(row.get("code") or "")
        if code == "nothing":
            # Nothing the simulation reads changes, yet the rebuild cannot
            # start at the names: the saved simulation is missing or stale.
            reasons.append(_said({
                "code": "no_saved_simulation",
                "title": Text("No saved simulation to start from"),
                "detail": _sentence(resume_reason or Text("the world has no saved simulation this rebuild could start from")),
            }, "title", "detail"))
            continue
        reasons.append(_said({
            "code": code,
            "title": Text(FULL_REBUILD_TITLES.get(code, "The whole world is solved again")),
            "detail": _sentence(row.get("reason")),
        }, "title", "detail"))
    if not reasons:
        reasons.append(_said({
            "code": "whole_world_batch",
            "title": Text("This batch is applied by the whole-world rebuild"),
            "detail": Text("Only terrain, river and built-ground edits can rebuild just the area they reach."),
        }, "title", "detail"))
    return reasons


def _keeps(effective_overrides: Mapping[str, Any]) -> dict[str, Any]:
    """The places this batch keeps through the rebuild (world/feature_keeps.py)."""
    counts = {"towns": 0, "roads": 0, "river_valleys": 0, "lake_basins": 0}
    keys = {"settlement": "towns", "road": "roads", "river": "river_valleys",
            "lake": "lake_basins"}
    for bucket in ("feature_removals", "elevation_nudges"):
        for row in effective_overrides.get(bucket) or []:
            if (isinstance(row, Mapping) and row.get("action") == "keep"
                    and row.get("enabled", True) is not False):
                key = keys.get(str(row.get("feature_type") or ""))
                if key:
                    counts[key] += 1
    kept = [Text("{count} " + (label if count != 1 else label[:-1]), count=count)
            for label, count in (
                ("towns", counts["towns"]), ("roads", counts["roads"]),
                ("river valleys", counts["river_valleys"]),
                ("lake basins", counts["lake_basins"])) if count]
    how = Text("To hold a place through this rebuild, select it on the map and choose Keep: a kept town stays on its cell, a kept road holds its line, and a kept river valley or lake basin keeps its saved heights, though the water in it still follows the rebuild.")
    statement = (Joined([Text("This world keeps {places}.", places=Joined(kept, ", ")), how])
                 if kept else how)
    return _said({**counts, "statement": statement}, "statement")


def review_boundary(world_dir: str, world_id: str, grid,
                    changed_records: Iterable[Mapping[str, Any]],
                    dependency_plan: Mapping[str, Any],
                    effective_overrides: Mapping[str, Any], *,
                    active_revision: str, override_strategy: str,
                    source_snapshot: Mapping[str, Any],
                    measured_delta: np.ndarray | None,
                    terrain_protection: np.ndarray,
                    released_terrain: np.ndarray,
                    sculpt_protection: np.ndarray,
                    local_rebuild: Mapping[str, Any] | None = None,
                    resume_reason: str = "") -> dict[str, Any]:
    """Describe the smallest evidenced request and its larger dependency edge."""
    records = [dict(row) for row in changed_records]
    request = np.zeros((grid.h, grid.w), dtype=bool)
    operations = []
    for record in records:
        row_mask = np.zeros_like(request)
        sources: list[str] = []
        exact = True
        error = None
        for side in ("before", "after"):
            operation = record.get(side)
            if not isinstance(operation, Mapping):
                continue
            try:
                part, source, part_exact = _mask_for_operation(
                    world_dir, grid, operation)
            except (KeyError, TypeError, ValueError) as exc:
                error = str(exc)
                exact = False
                continue
            row_mask |= part
            sources.append(source)
            exact = exact and part_exact
        request |= row_mask
        operation = record.get("after") or record.get("before") or {}
        operations.append({
            "id": str(operation.get("id") or "unknown"),
            "bucket": str(record.get("bucket") or "unknown"),
            "change": str(record.get("change") or "changed"),
            "label": str(operation.get("feature_action_label")
                         or operation.get("label")
                         or operation.get("name") or "Author edit"),
            "geometry_sources": sorted(set(sources)),
            "geometry_exact": bool(exact and row_mask.any()),
            "geometry_error": error if not row_mask.any() else None,
            **_area(grid, row_mask),
        })

    measured = (np.asarray(measured_delta) if measured_delta is not None
                else None)
    if measured is not None and measured.shape == request.shape:
        exact_delta = np.abs(measured) > 0.05
        request |= exact_delta

    needs = dependency_plan.get("needs") or {}
    required = [dict(row) for row in (needs.get("rebuilds") or [])]
    earliest = needs.get("stage")
    unresolved = [row["id"] for row in operations if not row["cells"]]
    applied_via = dependency_plan.get("applied_via")
    blockers = _full_rebuild_reasons(local_rebuild, resume_reason)
    if unresolved:
        blockers.insert(0, {
            "code": "unresolved_edit_geometry",
            "title": Text("Some edit geometry could not be recovered"),
            "detail": Text("Repair or recreate these edits so the review can measure them: {edits}",
                           edits=", ".join(unresolved)),
        })
        _said(blockers[0], "title", "detail")
    payload = {
        "world_id": str(world_id),
        "active_revision": str(active_revision),
        "override_strategy": str(override_strategy),
        "effective_overrides": effective_overrides,
        "grid": {"width": int(grid.w), "height": int(grid.h),
                 "planet_radius_km": float(grid.radius_km)},
    }
    digest = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    dependency_scope = (
        "targeted_outputs" if earliest in {"names", "render", "atlas", "lore"}
        else "connected_world_systems")
    return {
        "schema_version": SCHEMA_VERSION,
        "review_id": f"local_{digest[:20]}",
        "requested_footprint": _said({
            **_area(grid, request),
            "operation_count": len(operations),
            "geometry_complete": not unresolved,
            "statement": Text("This is the evidenced authored footprint on the saved grid. It is not the guaranteed limit of downstream change."),
        }, "statement"),
        "operations": operations,
        "dependency_boundary": _said({
            "scope": dependency_scope,
            "earliest_stage": earliest,
            "earliest_stage_name": needs.get("stage_name"),
            "systems": required,
            "statement": (
                Text("The required stages contain connected world systems whose effects can cross the authored footprint.")
                if dependency_scope == "connected_world_systems" else
                Text("The edit reaches only derived names, maps, atlas plates or lore.")),
        }, "statement"),
        "protections": _said({
            "terrain": _mask_summary(grid, terrain_protection, request),
            "released_terrain": _mask_summary(
                grid, released_terrain, request),
            "sculpt_only": _mask_summary(grid, sculpt_protection, request),
            "statement": Text("Protected terrain keeps its saved elevation, and kept towns, roads, river valleys and lake basins hold their place. Everything else the edit reaches is solved again: rivers, climate, biomes, settlements, routes, names and lore."),
        }, "statement"),
        "keeps": _keeps(effective_overrides),
        "execution": _said({
            "selective_available": True,
            "current_mode": "resume_after_simulation",
            "blockers": [],
            "statement": Text("Apply starts at the names. Terrain, climate, water, biomes, settlements, routes and borders are kept from the last rebuild, which read exactly what this one would; names, lore and maps are drawn again."),
        } if applied_via == "resume" else {
            "selective_available": True,
            "current_mode": "resume_at_stage",
            "blockers": [],
            "statement": dependency_plan["restart"]["text"],
        } if applied_via == "resume_stage" else {
            "selective_available": True,
            "current_mode": "resume_at_peoples",
            "blockers": [],
            "statement": Text("Apply starts at the peoples. Terrain, climate and water are kept from the last rebuild; settlements, roads, realms, names, lore and maps are made again."),
        } if applied_via == "resume_peoples" else {
            "selective_available": True,
            "current_mode": "local_rebuild",
            "blockers": [],
            "statement": Text("Apply rebuilds the area the edit reaches: its climate is solved again in a window held to the saved world at its edge, water is routed again and the ground read again; the rest of the planet is kept from the last rebuild."),
            "fallback": Text("Apply still rebuilds the whole world, and says why, if the edited ground turns a river into another channel and that takes the area past {share} of the land, or if it lifts the sea floor under a delta or a barrier above the sea, which makes new coast.",
                             share=f"{LOCAL_LAND_SHARE:.0%}"),
        } if applied_via == "local" else {
            "selective_available": False,
            "current_mode": "full_world",
            "blockers": blockers,
            "statement": Text("Apply rebuilds the whole world, for the reasons listed."),
        }, "statement", "fallback"),
        "provenance": {
            "algorithm": ALGORITHM,
            "active_revision": str(active_revision),
            "override_strategy": str(override_strategy),
            "edit_digest_sha256": digest,
            "grid": {"width": int(grid.w), "height": int(grid.h),
                     "planet_radius_km": float(grid.radius_km)},
            "coordinate_system": "equirectangular saved-cell grid; WGS84-style latitude/longitude labels on a spherical world",
            "sources": ["manifest.active_revision", "world_data.npz grid",
                        "effective overrides and changed edit identities"],
            "world_data_snapshot": dict(source_snapshot),
            "read_only": True,
        },
    }
