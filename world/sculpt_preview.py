"""Read-only, authoritative previews for pending terrain sculpt operations.

The browser can draw a brush outline immediately, but only the terrain engine
knows what overlapping delta, smoothing, flattening, coast, basin, plateau and
roughness operations do in sequence.  This module reads the committed numeric
archive, calls the same :func:`apply_elevation_nudges` function used by
re-simulation, and returns a transparent delta image plus measured facts.

Nothing here writes to the world directory.  A preview is evidence about the
pending batch, never a revision or a substitute for the downstream rebuild.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np
from PIL import Image

from .manifest import load_manifest, read_json
from .override import apply_elevation_nudges
from .preview import render_fast_relief
from .range_brush import validate_range_path
from .sculpt_stroke import validate_stroke
from .sea_basins import land_mask
from .grid_for import grid_for
from .sphere import Grid


MAX_PREVIEW_OPERATIONS = 512
MAX_OVERLAY_WIDTH = 1440
MAX_TERRAIN_PREVIEW_WIDTH = 1440
CHANGE_EPSILON_M = 0.05


def _canonical_json(value: Any) -> str:
    """Canonical JSON shared with ``web/sculpt-preview.js``."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False)


def pending_digest(operations: Any) -> str:
    """Stable small digest for rejecting late responses in the dashboard."""
    value = dict(operations) if isinstance(operations, Mapping) \
        else list(operations)
    digest = 2166136261
    for byte in _canonical_json(value).encode("utf-8"):
        digest ^= byte
        digest = (digest * 16777619) & 0xFFFFFFFF
    return f"{digest:08x}"


def _validated_operations(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError("Terrain edits must be a list")
    if len(raw) > MAX_PREVIEW_OPERATIONS:
        raise ValueError(
            f"A sculpt preview is limited to {MAX_PREVIEW_OPERATIONS} terrain edits")
    operations: List[Dict[str, Any]] = []
    numeric_fields = {
        "lat", "lon", "radius_km", "delta_m", "aspect", "bearing_deg",
        "strength", "target_m", "detail_seed", "irregularity", "roughness",
        "hardness", "step_m", "scale_km",
    }
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"Terrain edit {index + 1} must be an object")
        operation = dict(item)
        for name in numeric_fields & operation.keys():
            try:
                value = float(operation[name])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Terrain edit {index + 1} has an unusable {name}") from exc
            if not math.isfinite(value):
                raise ValueError(
                    f"Terrain edit {index + 1} has a non-finite {name}")
        if operation.get("mode") == "range":
            try:
                validate_range_path(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "stroke":
            try:
                validate_stroke(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "fold":
            from .continent_sculpt import validate_fold
            try:
                validate_fold(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "built_island":
            from .built_islands import validate as validate_built_island
            try:
                validate_built_island(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "archipelago":
            from .archipelago import validate as validate_archipelago
            try:
                validate_archipelago(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "island":
            from .crisp_coasts import validate as validate_island
            try:
                validate_island(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "island_move":
            from .island_moves import validate as validate_island_move
            try:
                validate_island_move(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "level":
            from .flat_land import level_height
            try:
                level_height(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "plate_motion":
            from .plate_motion import validate as validate_plate_motion
            try:
                validate_plate_motion(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        elif operation.get("mode") == "mountain_guide":
            from .mountain_guide import validate as validate_mountain_guide
            try:
                validate_mountain_guide(operation)
            except ValueError as exc:
                raise ValueError(f"Terrain edit {index + 1}: {exc}") from exc
        operations.append(operation)
    # Prove the response can be keyed deterministically before doing the
    # expensive terrain pass. This also rejects values JSON cannot represent.
    _canonical_json(operations)
    return operations


def _world_radius_km(world_dir: str, manifest: Mapping[str, Any]) -> float:
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    candidates = [
        saved.get("radius_km") if isinstance(saved, dict) else None,
        (manifest.get("resolved_config") or {}).get("radius_km")
        if isinstance(manifest.get("resolved_config"), dict) else None,
    ]
    for raw in candidates:
        try:
            radius = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(radius) and radius > 0:
            return radius
    raise ValueError(
        "This world has no saved planet radius, so kilometre brushes cannot be previewed")


def _saved_holds(overrides: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The applied records a pending batch must respect: kept areas, and
    built islands, which hold their platform's height (world/built_islands)."""
    return [item for item in overrides.get("elevation_nudges", [])
            if isinstance(item, dict) and item.get("mode") in ("protect", "built_island")
            and item.get("enabled", True)]


def calculate_delta(
        world_dir: str,
        operations: Sequence[Mapping[str, Any]],
) -> Tuple[Grid, np.ndarray, np.ndarray]:
    """Return ``(grid, committed_elevation, exact_cumulative_delta)``."""
    operations = _validated_operations(list(operations))
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "This world has no saved numerical terrain to preview")
    manifest = load_manifest(world_dir) or {}
    with np.load(data_path, allow_pickle=False) as saved:
        if "elevation" not in saved.files:
            raise KeyError("The saved numerical archive has no elevation field")
        elevation = np.asarray(saved["elevation"], dtype=np.float64).copy()
    if elevation.ndim != 2 or not elevation.size:
        raise ValueError("The saved elevation field is not a world grid")
    grid = grid_for(world_dir, elevation.shape[1], elevation.shape[0],
                    _world_radius_km(world_dir, manifest))
    # Saved brushes have already contributed to the committed elevation.
    # Replay only their protection boundaries before this new pending batch.
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    protections = _saved_holds(overrides)
    from .craters import world_gravity_ms2
    sculpted = apply_elevation_nudges(grid, elevation, protections + operations,
                                      gravity_ms2=world_gravity_ms2(world_dir))
    return grid, elevation, np.asarray(sculpted - elevation, dtype=np.float64)


#: Painted tools the browser's live engine cannot run under the pointer:
#: Erode routes the whole planet's water (world/sculpt_stroke.eroded_ground).
#: The live layer shows what :func:`measure_stroke` answers instead.
MEASURED_TOOLS = ("erode",)


def stroke_change(grid: Grid, elevation: np.ndarray,
                  operations: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """What the last of ``operations`` changes, after the ones before it,
    on ``elevation``: ``{"grid": [h, w], "cells": [...], "delta_m": [...]}``,
    row-major cells and metres. The live engine adds these to its field in
    the edit's place in the list, which is what the rebuild applies there."""
    before = apply_elevation_nudges(grid, elevation, list(operations[:-1]))
    after = apply_elevation_nudges(grid, elevation, list(operations))
    change = (after - before).ravel()
    cells = np.flatnonzero(change != 0.0)
    return {"grid": [int(grid.h), int(grid.w)], "cells": cells.tolist(),
            "delta_m": change[cells].tolist()}


def measure_stroke(world_dir: str, operations: Any, operation_id: Any, *,
                   expected_revision: str | None = None) -> Dict[str, Any]:
    """The change one pending painted stroke makes on the saved world, after
    the pending edits before it, for the live layer (``MEASURED_TOOLS``)."""
    edits = _validated_operations(operations)
    index = next((k for k, op in enumerate(edits)
                  if str(op.get("id") or "") == str(operation_id or "")), None)
    if index is None:
        raise ValueError("The edit to measure is not in the pending list")
    target = edits[index]
    if target.get("mode") != "stroke" or target.get("tool") not in MEASURED_TOOLS:
        raise ValueError("Only an Erode stroke is measured on the server")
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical terrain to sculpt")
    with np.load(data_path, allow_pickle=False) as saved:
        elevation = np.asarray(saved["elevation"], dtype=np.float64).copy()
    grid = grid_for(world_dir, elevation.shape[1], elevation.shape[0],
                    _world_radius_km(world_dir, manifest))
    # The browser's field holds float32 elevations (field_payload); the change
    # is measured from the same numbers so its sum is the live field's.
    elevation = elevation.astype(np.float32).astype(np.float64)
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    answer = stroke_change(grid, elevation, _saved_holds(overrides) + edits[:index + 1])
    answer.update({"id": str(operation_id), "active_revision": revision,
                   "pending_digest": pending_digest(edits[:index + 1])})
    return answer


def _summary(grid: Grid, elevation: np.ndarray, delta: np.ndarray) -> Dict[str, Any]:
    affected = np.abs(delta) > CHANGE_EPSILON_M
    raised = delta > CHANGE_EPSILON_M
    lowered = delta < -CHANGE_EPSILON_M
    result = elevation + delta
    # Match the rebuild's land (world/sea_basins.land_mask): the datum itself
    # is water, and a hollow the sea cannot reach is a lake on the land.
    # Only an edit that moves something across the datum can change it.
    if np.any((elevation > 0.0) != (result > 0.0)):
        before, after = land_mask(grid, elevation), land_mask(grid, result)
    else:
        before = after = elevation > 0.0
    sea_to_land = ~before & after
    land_to_sea = before & ~after
    changed = delta[affected]
    return {
        "affected_cells": int(np.count_nonzero(affected)),
        "affected_area_km2": float(grid.cell_area_km2[affected].sum()),
        "minimum_change_m": float(changed.min()) if changed.size else 0.0,
        "maximum_change_m": float(changed.max()) if changed.size else 0.0,
        "raised_cells": int(np.count_nonzero(raised)),
        "lowered_cells": int(np.count_nonzero(lowered)),
        "sea_to_land_cells": int(np.count_nonzero(sea_to_land)),
        "land_to_sea_cells": int(np.count_nonzero(land_to_sea)),
    }


def _png_data_url(image: Image.Image) -> str:
    stream = io.BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return f"data:image/png;base64,{base64.b64encode(stream.getvalue()).decode('ascii')}"


def _present_image(image: Image.Image, projection: str) -> Image.Image:
    if projection == "equirectangular":
        return image
    from .presentation import project_image
    return project_image(image, projection)


def _overlay_data_url(delta: np.ndarray, projection: str = "equirectangular") -> str:
    magnitude = np.abs(delta)
    affected = magnitude > CHANGE_EPSILON_M
    pixels = np.zeros((*delta.shape, 4), dtype=np.uint8)
    if affected.any():
        scale = float(np.percentile(magnitude[affected], 98))
        scale = max(scale, CHANGE_EPSILON_M)
        alpha = np.clip(
            34.0 + 188.0 * np.sqrt(np.clip(magnitude / scale, 0.0, 1.0)),
            0.0, 222.0).astype(np.uint8)
        # Warm lift, cool cut. Vector outlines add non-colour patterns and
        # operation labels; this raster is the cumulative magnitude field.
        positive = delta > CHANGE_EPSILON_M
        negative = delta < -CHANGE_EPSILON_M
        pixels[positive, :3] = (240, 151, 65)
        pixels[negative, :3] = (64, 178, 224)
        pixels[affected, 3] = alpha[affected]

    image = Image.fromarray(pixels, mode="RGBA")
    if image.width > MAX_OVERLAY_WIDTH:
        height = max(1, round(image.height * MAX_OVERLAY_WIDTH / image.width))
        image = image.resize((MAX_OVERLAY_WIDTH, height), Image.Resampling.BOX)
    return _png_data_url(_present_image(image, projection))


def brush_picture(world_dir, incoming, append, projection):
    """Show newly painted strokes without applying any saved height twice."""
    from .edit_schema import enabled_operations, normalise_overrides
    from .override import get_world_overrides
    edits = normalise_overrides(incoming)
    operations = edits["elevation_nudges"]
    if append and edits["region_briefs"]:
        return None
    if not append:
        stored = get_world_overrides(world_dir)
        before = stored["elevation_nudges"]
        if operations[:len(before)] != before or edits["region_briefs"] != stored["region_briefs"]:
            return None
        operations = operations[len(before):]
    operations = enabled_operations(operations)
    if not operations or any(op.get("mode") not in ("stroke", "delta")
                             or op.get("tool") in MEASURED_TOOLS for op in operations):
        return None
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if config.get("world_shape", "globe") != "globe":
        return None
    grid, elevation, delta = calculate_delta(world_dir, operations)
    if not delta.any():
        return None
    return _terrain_preview(grid, elevation + delta, projection)


def _terrain_preview(grid: Grid, elevation: np.ndarray, projection: str) -> Image.Image:
    """Render the pending elevation as a bounded, map-like relief image.

    The delta overlay answers *where and by how much* a brush acts.  It does
    not answer the much more natural author question: "what terrain will I
    have if I apply this?"  This companion image is deliberately terrain-only
    (no old rivers, biomes, or labels) so it cannot imply that downstream
    systems have already been re-simulated.
    """
    preview_elevation = np.asarray(elevation, dtype=np.float32)
    preview_grid = grid
    if preview_elevation.shape[1] > MAX_TERRAIN_PREVIEW_WIDTH:
        width = MAX_TERRAIN_PREVIEW_WIDTH
        height = max(1, round(
            preview_elevation.shape[0] * width / preview_elevation.shape[1]))
        source = Image.fromarray(preview_elevation, mode="F")
        source = source.resize((width, height), Image.Resampling.BILINEAR)
        preview_elevation = np.asarray(source, dtype=np.float32)
        preview_grid = Grid(width, height, grid.radius_km)

    image = render_fast_relief(
        preview_grid, preview_elevation, land_mask(preview_grid, preview_elevation))
    return _present_image(image, projection)


def _terrain_preview_data_url(grid: Grid, elevation: np.ndarray,
                              projection: str = "equirectangular") -> str:
    return _png_data_url(_terrain_preview(grid, elevation, projection))


def preview_world(
        world_dir: str,
        world_id: str,
        operations: Any,
        *,
        expected_revision: str | None = None,
        region_briefs: Any = None,
        projection: str = "equirectangular",
) -> Dict[str, Any]:
    """Build a bounded preview response without changing project state."""
    from .presentation import PROJECTIONS, normalise_projection, sheet_aspect
    if not isinstance(projection, str) or (projection not in PROJECTIONS
                                           and normalise_projection(projection) != projection):
        raise ValueError("Unknown sculpt preview projection")
    edits = _validated_operations(operations)
    identity: Any = edits
    if region_briefs is not None:
        if not isinstance(region_briefs, list):
            raise ValueError("Described regions must be a list")
        if len(edits) + len(region_briefs) > MAX_PREVIEW_OPERATIONS:
            raise ValueError(
                f"A sculpt preview is limited to {MAX_PREVIEW_OPERATIONS} edits")
        from .region_briefs import terrain_operations
        identity = {
            "elevation_nudges": edits,
            "region_briefs": list(region_briefs),
        }
        edits = edits + _validated_operations(
            terrain_operations(region_briefs))
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    grid, elevation, delta = calculate_delta(world_dir, edits)
    result = elevation + delta
    overlay_width = min(delta.shape[1], MAX_OVERLAY_WIDTH)
    overlay_height = (max(2, round(overlay_width / sheet_aspect(projection)))
                      if projection != "equirectangular" else
                      max(1, round(delta.shape[0] * overlay_width / delta.shape[1])))
    return {
        "schema_version": 2,
        "world_id": str(world_id),
        "active_revision": revision,
        "pending_digest": pending_digest(identity),
        "projection": projection,
        "operation_count": len(edits),
        "terrain_only": True,
        "overlay": _overlay_data_url(delta, projection),
        "terrain_preview": _terrain_preview_data_url(grid, result, projection),
        "overlay_width": overlay_width,
        "overlay_height": overlay_height,
        "summary": _summary(grid, elevation, delta),
        "statement": (
            "Terrain-only preview; dependent world systems update after "
            "re-simulation."),
    }


#: Magic for the packed field the live Sculptor loads once per revision.
FIELD_MAGIC = b"CVSF"
FIELD_CONTENT_TYPE = "application/x-cartovox-sculpt-field"


def _runs(mask) -> list:
    """``[start, length]`` runs of the true cells of ``mask``, row-major."""
    if mask is None:
        return []
    flat = np.concatenate(([False], np.asarray(mask, dtype=bool).ravel(), [False]))
    edges = np.flatnonzero(flat[1:] != flat[:-1])
    return [[int(start), int(stop - start)] for start, stop in zip(edges[::2], edges[1::2])]


def field_payload(world_dir: str) -> bytes:
    """The saved elevation, packed for the browser's live sculpt engine.

    ``CVSF`` + little-endian uint32 header length + UTF-8 JSON header +
    float32 elevations in row-major order. The header names the grid, the
    planet radius, the active revision and the saved protections the pending
    batch must respect -- exactly what :func:`calculate_delta` starts from, so
    the browser's live field and this module's preview begin at one place.
    """
    import struct
    from .craters import world_gravity_ms2

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "This world has no saved numerical terrain to sculpt")
    manifest = load_manifest(world_dir) or {}
    with np.load(data_path, allow_pickle=False) as saved:
        if "elevation" not in saved.files:
            raise KeyError("The saved numerical archive has no elevation field")
        families = (json.loads(saved["island_families"].tobytes()) if "island_families" in saved.files else [])
        elevation = np.asarray(saved["elevation"], dtype=np.float32)
        land = (np.asarray(saved["land"], dtype=bool) if "land" in saved.files
                else None)
    if elevation.ndim != 2 or not elevation.size:
        raise ValueError("The saved elevation field is not a world grid")
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    protections = _saved_holds(overrides)
    sheet = {}
    radius = _world_radius_km(world_dir, manifest)
    from .grid_for import is_flat
    if is_flat(world_dir):
        grid = grid_for(world_dir, elevation.shape[1], elevation.shape[0], radius)
        radius = grid.height_km / math.pi
        sheet["sheet"] = dict(width_km=grid.width_km, height_km=grid.height_km,
                              edge=grid.edge, wraps=grid.wraps, wraps_y=grid.wraps_y,
                              outside=_runs(~grid.inside))
    header = json.dumps({
        **sheet,
        **({"island_families": families} if families else {}),
        "schema_version": 1,
        "width": int(elevation.shape[1]),
        "height": int(elevation.shape[0]),
        "radius_km": radius,
        # The planet's surface gravity: where an impact crater turns
        # complex (world/craters.py transition_km).
        "gravity_ms2": world_gravity_ms2(world_dir),
        "active_revision": str(manifest.get("active_revision") or "legacy"),
        "protections": protections,
        # Saved land below the datum (a hollow the ocean does not reach), as
        # [start, length] runs of row-major cells: the live map draws it as
        # land in its own band, as the saved maps do.
        "below_sea_land": _runs(land & (elevation <= 0.0)
                                if land is not None and land.shape == elevation.shape
                                else None),
        "dtype": "float32",
    }, separators=(",", ":")).encode("utf-8")
    body = np.ascontiguousarray(elevation, dtype="<f4").tobytes()
    return FIELD_MAGIC + struct.pack("<I", len(header)) + header + body
