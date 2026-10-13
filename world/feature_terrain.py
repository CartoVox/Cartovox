"""Turn a selected saved feature into an exact pending terrain operation."""

from __future__ import annotations

import json
import math
import os
from typing import Any, Mapping

import numpy as np

from .analysis import CONTINENT_MIN_AREA_KM2
from .feature_selection import selection_mask
from .manifest import load_manifest, read_json
from .sphere import Grid
from .terrain_footprint import encode_mask


#: An island is smaller than a continent.
MAX_ISLAND_AREA_KM2 = CONTINENT_MIN_AREA_KM2
RESHAPE_ACTIONS = {"raise", "lower", "smooth"}
#: How far either side of a kept river's channel its valley is preserved, in
#: cells of the world's own grid. Measured on Sketch 991 with a 2,000 m rise
#: across the Long River's main stem: unkept, 62% of the old course stayed
#: on channel and the mouth drained 30,000 km² instead of 6.5 million; with
#: the channel and one cell either side kept, 80% (84% before the rise) and
#: the mouth drained what it did. Two cells kept 82%. Cutting the course
#: into the ground instead made it less of a river (FUTURE-WORKS A-1c).
KEEP_VALLEY_CELLS = 1


def _grown(mask: np.ndarray, steps: int) -> np.ndarray:
    """The mask and every cell within ``steps`` grid steps of it, round the seam."""
    grown = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(0, int(steps))):
        step = grown.copy()
        step[1:] |= grown[:-1]
        step[:-1] |= grown[1:]
        step |= np.roll(step, 1, axis=1) | np.roll(step, -1, axis=1)
        grown = step
    return grown


def _radius(world_dir: str, manifest: Mapping[str, Any]) -> float:
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    for value in (
            config.get("radius_km"),
            (manifest.get("resolved_config") or {}).get("radius_km")):
        try:
            radius = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(radius) and radius > 0:
            return radius
    raise ValueError("This world has no saved planet radius")


def _region(world_dir: str, region_id: str) -> dict[str, Any]:
    try:
        with open(os.path.join(world_dir, "physiography.json"),
                  encoding="utf-8") as handle:
            regions = (json.load(handle) or {}).get("regions") or []
    except (OSError, TypeError, ValueError):
        regions = []
    for region in regions:
        if isinstance(region, dict) and str(region.get("id")) == region_id:
            return dict(region)
    raise ValueError("This natural region is no longer available")


def _boundary(mask: np.ndarray) -> np.ndarray:
    adjacent = (np.roll(mask, 1, axis=1) | np.roll(mask, -1, axis=1))
    adjacent[1:] |= mask[:-1]
    adjacent[:-1] |= mask[1:]
    return adjacent & ~mask


def _centroid(grid: Grid, mask: np.ndarray) -> tuple[float, float]:
    weights = np.asarray(grid.cell_area_km2[mask], dtype=float)
    xyz = np.asarray(grid.xyz[mask], dtype=float)
    centre = np.average(xyz, axis=0, weights=weights)
    centre /= max(float(np.linalg.norm(centre)), 1e-12)
    latitude = math.degrees(math.asin(float(np.clip(centre[2], -1.0, 1.0))))
    longitude = math.degrees(math.atan2(float(centre[1]), float(centre[0])))
    return latitude, longitude


def build_feature_terrain_operation(
        world_dir: str, feature_id: str, action: str, *,
        amount_m: float = 1200.0, strength: float = 0.8,
        expected_revision: str | None = None) -> dict[str, Any]:
    """Create one replayable exact-footprint elevation operation."""
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    action = str(action or "").strip().lower()
    if action not in RESHAPE_ACTIONS | {"remove", "keep"}:
        raise ValueError("Terrain feature action is unsupported")
    try:
        amount_m = float(amount_m)
        strength = float(strength)
    except (TypeError, ValueError) as exc:
        raise ValueError("Terrain reshape settings must be numeric") from exc
    if not math.isfinite(amount_m) or not math.isfinite(strength):
        raise ValueError("Terrain reshape settings must be finite")
    amount_m = float(np.clip(abs(amount_m), 100.0, 6000.0))
    strength = float(np.clip(strength, 0.05, 1.0))

    mask, selection_label = selection_mask(world_dir, feature_id)
    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        elevation = np.asarray(saved["elevation"], dtype=float)
        land = np.asarray(saved["land"], dtype=bool)
    if (elevation.ndim != 2 or land.shape != elevation.shape
            or mask.shape != elevation.shape or not np.isfinite(elevation).all()):
        raise ValueError("Selected feature needs finite terrain and matching saved cell grids")
    grid = Grid(elevation.shape[1], elevation.shape[0],
                _radius(world_dir, manifest))
    area_km2 = float(grid.cell_area_km2[mask].sum())
    parts = str(feature_id).split(":")
    if len(parts) < 3 or parts[0] not in {"terrain", "hydrology"}:
        raise ValueError(
            "Only selected terrain and water features can reshape elevation")

    domain = parts[0]
    feature_type = parts[1]
    feature_name = selection_label.title()
    landform = None
    if action == "keep":
        if domain != "hydrology" or feature_type not in {"river", "lake"}:
            raise ValueError("Only a river valley or lake basin can be kept through rebuilds")
        if feature_type == "lake":
            if len(parts) != 3 or not parts[2].isdigit():
                raise ValueError("A lake keep needs a saved nonnegative lake identity")
            return _kept_lake(grid, mask, land, feature_id, revision)
        return _kept_valley(grid, mask, land, feature_id, revision)
    if domain == "hydrology" and feature_type in {"river", "lake"}:
        if action == "remove":
            raise ValueError(
                "Use the generated-feature Remove action for rivers and lakes")
        feature_name = "River course" if feature_type == "river" else "Lake basin"
        amount_m = float(np.clip(amount_m, 100.0, 600.0))
    elif domain == "terrain" and feature_type == "surface":
        if not bool(land[mask].all()):
            raise ValueError("Seafloor reshaping still uses the Deep water brush")
        if area_km2 >= MAX_ISLAND_AREA_KM2:
            raise ValueError(
                "Whole continents are too large for one exact feature edit")
        feature_type = "island"
        feature_name = "Island"
    elif domain == "terrain" and feature_type == "region":
        region = _region(world_dir, parts[2])
        feature_name = str(
            region.get("name") or region.get("label") or "Natural region")
        landform = str(region.get("landform") or "region")
        feature_type = landform
    else:
        raise ValueError("This selected terrain feature cannot be reshaped")

    if action == "remove" and feature_type == "island":
        mode = "footprint_target"
        target_m = -180.0
        operation_strength = 1.0
        label = "Remove island"
    elif action == "remove" and landform in {"mountains", "hills"}:
        nearby = _boundary(mask) & land
        candidates = elevation[nearby]
        if not candidates.size:
            candidates = elevation[mask]
        mode = "footprint_target"
        target_m = float(np.median(candidates))
        operation_strength = 1.0
        label = f"Flatten {feature_name}"
    elif action == "remove":
        raise ValueError("Only islands, hills and mountain regions can be removed")
    elif action in {"raise", "lower"}:
        mode = "footprint_delta"
        target_m = None
        operation_strength = strength
        if feature_type == "river":
            label = ("Raise river bed to encourage rerouting"
                     if action == "raise" else "Deepen river course")
        elif feature_type == "lake":
            label = ("Raise lake basin" if action == "raise"
                     else "Deepen lake basin")
        else:
            label = f"{action.title()} {feature_name}"
    else:
        mode = "footprint_smooth"
        target_m = None
        operation_strength = strength
        label = ("Smooth river valley" if feature_type == "river"
                 else f"Smooth {feature_name}")

    latitude, longitude = _centroid(grid, mask)
    equivalent_radius = math.sqrt(max(area_km2, 1.0) / math.pi)
    operation = {
        "domain": domain,
        "action": action,
        "mode": mode,
        "lat": round(latitude, 6),
        "lon": round(longitude, 6),
        "radius_km": round(equivalent_radius, 3),
        "strength": operation_strength,
        "source_feature_id": feature_id,
        "feature_type": feature_type,
        "feature_name": feature_name,
        "feature_action_label": label,
        "footprint": encode_mask(mask),
    }
    if mode == "footprint_target":
        operation["target_m"] = round(float(target_m), 3)
    elif mode == "footprint_delta":
        operation["delta_m"] = amount_m if action == "raise" else -amount_m
        if domain == "hydrology" and action == "lower" and bool(land[mask].all()):
            operation["floor_m"] = 5.0
    else:
        operation["smoothing_km"] = round(float(np.clip(
            equivalent_radius * 0.35, 35.0, 650.0)), 3)
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "summary": {
            "feature_id": feature_id,
            "feature_name": feature_name,
            "feature_type": feature_type,
            "action": action,
            "area_km2": area_km2,
            "cells": int(mask.sum()),
            "statement": (
                "Exact selected footprint; terrain-only until Apply & "
                "re-simulate rebuilds dependent systems."),
        },
    }


def _kept_valley(grid: Grid, river: np.ndarray, land: np.ndarray, feature_id: str,
                 revision: str) -> dict[str, Any]:
    """Preserve a river's channel and the ground either side of it.

    A river cannot be kept apart from the ground it runs in: a later edit that
    raises ground across its course dams it, and cutting the old course back
    into that ground was measured to make it less of a river, not more. Kept
    as preserved terrain, the valley stays as it was saved through every
    rebuild while the rest of the world changes around it, so the water that
    still reaches it runs where it ran.
    """
    mask = _grown(river, KEEP_VALLEY_CELLS) & (land | river)
    area_km2 = float(grid.cell_area_km2[mask].sum())
    latitude, longitude = _centroid(grid, mask)
    operation = {
        "domain": "hydrology",
        "action": "keep",
        "mode": "protect",
        "protection_scope": "terrain",
        "lat": round(latitude, 6),
        "lon": round(longitude, 6),
        "radius_km": round(math.sqrt(max(area_km2, 1.0) / math.pi), 3),
        "source_feature_id": feature_id,
        "feature_type": "river",
        "feature_name": "River course",
        "feature_action_label": "Keep this river's valley",
        "footprint": encode_mask(mask),
    }
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "summary": {
            "feature_id": feature_id,
            "feature_name": "River course",
            "feature_type": "river",
            "action": "keep",
            "area_km2": area_km2,
            "cells": int(mask.sum()),
            "statement": (
                "The river's channel and the ground either side of it keep their "
                "saved heights through every rebuild, so water that still reaches "
                "the valley runs where it ran. Ground raised elsewhere can still "
                "take water away from it."),
        },
    }


def _kept_lake(grid: Grid, lake: np.ndarray, land: np.ndarray, feature_id: str,
               revision: str) -> dict[str, Any]:
    """Hold the basin and its immediate land rim, never fabricate water.

    The saved wet footprint and one-cell rim preserve the local depression
    against terrain edits. Catchment, precipitation, evaporation and outlet
    routing still solve normally; keeping ground cannot guarantee wetness.
    """
    mask = _grown(lake, 1) & (land | lake)
    area_km2 = float(grid.cell_area_km2[mask].sum())
    latitude, longitude = _centroid(grid, mask)
    return {
        "schema_version": 1, "active_revision": revision,
        "operation": {
            "domain": "hydrology", "action": "keep", "mode": "protect",
            "protection_scope": "terrain",
            "lat": round(latitude, 6), "lon": round(longitude, 6),
            "radius_km": round(math.sqrt(max(area_km2, 1.0) / math.pi), 3),
            "source_feature_id": feature_id, "feature_type": "lake",
            "source_radius_km": float(grid.radius_km),
            "feature_name": "Lake basin",
            "feature_action_label": "Keep this lake's basin",
            "footprint": encode_mask(mask),
        },
        "summary": {
            "feature_id": feature_id, "feature_name": "Lake basin",
            "feature_type": "lake", "action": "keep",
            "area_km2": area_km2, "cells": int(mask.sum()),
            "statement": (
                "The lake basin and its immediate land rim keep their saved "
                "heights through every rebuild. Water supply and drainage still "
                "rebuild: the lake can change extent, seasonality or dry out "
                "if its catchment or climate changes."),
        },
    }
