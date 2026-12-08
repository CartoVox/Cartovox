"""Deterministic shoreline relief within a filled sculpt stroke."""
from __future__ import annotations

import numpy as np

from .edit_schema import EDIT_BUCKETS, enabled_operations
from .terrain_protection import TerrainProtection, polygon_mask, protection_polygon


TOOL = "coast_lasso"
CONTROLS = {
    "roughness_km": (250.0, 1500.0, "coast roughness"),
    "bays_km": (500.0, 1500.0, "bay width"),
    "islands_km": (250.0, 1500.0, "island size"),
    "shelf_depth_m": (120.0, 1000.0, "shelf depth"),
}


def is_lasso(operation):
    return operation.get("tool") == TOOL and operation.get("mode") in {"stroke", "fold"}


def mask(grid, operation):
    return polygon_mask(grid, protection_polygon({"polygon": operation["path"]}))


def mask_on(operations, lat, lon, cell_km, planet_radius_km):
    """The loop footprints on a continent or region window."""
    from .continent_sculpt import cell_weights, edit_params

    inside = np.zeros(lat.shape, dtype=bool)
    for op in operations:
        params = edit_params(op, planet_radius_km)
        inside |= cell_weights(params, lat, lon, cell_km) > 0.0
    return inside


def clip_fold(grid, operation, cells, means):
    """A closer map changes its own cells whole. Its fold reaches only world
    cell centres in the loop, even if a boundary straddles a world cell."""
    if operation.get("tool") != TOOL or not cells.size:
        return cells, means
    inside = mask(grid, operation).ravel()[cells]
    return cells[inside], means[inside]


def changed_loops(grid, before, after):
    """The only ground allowed to move in a lasso-only edit batch.

    Include both outlines when a revision replaces an earlier lasso, so
    that the old footprint can return to its unedited shape. Mixed sculpt
    batches use the ordinary rebuild scope for their other terrain edits.
    """
    old = before.get("elevation_nudges", [])
    new = after.get("elevation_nudges", [])
    old_loops = [op for op in enabled_operations(old) if is_lasso(op)]
    new_loops = [op for op in enabled_operations(new) if is_lasso(op)]
    # Taking away the last loop restores the ordinary world rebuild.
    if not new_loops or old_loops == new_loops:
        return None
    if [op for op in old if not is_lasso(op)] != [op for op in new if not is_lasso(op)]:
        return None
    if any(before.get(key, []) != after.get(key, [])
           for key in EDIT_BUCKETS if key != "elevation_nudges"):
        return None
    changed = np.zeros((grid.h, grid.w), dtype=bool)
    for op in edited_loops(old_loops, new_loops):
        changed |= mask(grid, op)
    return changed


def edited_loops(before, after):
    """The former and current outlines of the lasso records that changed."""
    old_by_id = {op["id"]: op for op in before}
    new_by_id = {op["id"]: op for op in after}
    retained = old_by_id.keys() & new_by_id.keys()
    reordered = ([op["id"] for op in before if op["id"] in retained]
                 != [op["id"] for op in after if op["id"] in retained])
    return ([op for op in before if reordered or new_by_id.get(op["id"]) != op]
            + [op for op in after if reordered or old_by_id.get(op["id"]) != op])


def hold_mask(held, elevation, protection):
    """Hold finished heights through the geomorphic passes."""
    if not held.any():
        return protection
    ground = elevation
    if protection is not None:
        ground = elevation.copy()
        protection.restore(ground)
        held |= protection.mask
    return TerrainProtection(held, np.asarray(ground[held], dtype=np.float64).copy())


def hold(grid, operations, elevation, protection):
    """Keep the reshaped World shore through the later erosion and coast passes."""
    loops = [op for op in enabled_operations(operations)
             if is_lasso(op) and op["mode"] == "stroke"
             and any(float(op.get(key) if op.get(key) is not None else control[0]) > 0
                     for key, control in CONTROLS.items())]
    if not loops:
        return protection
    held = np.zeros(elevation.shape, dtype=bool)
    for op in loops:
        held |= mask(grid, op)
    return hold_mask(held, elevation, protection)


def heights(params, base, weight, xyz, planet_radius_km):
    """Redraw the low coastal relief and taper inward from the loop.

    The contours depend only on elevation and position on the sphere, so
    one tile can draw them without knowing the extent of its neighbours.
    The original shore controls where coastline detail can be added. Shelf
    depth is applied last and preserves the sign of the new shore.
    """
    from .sculpt_stroke import PortableNoise

    roughness = params["roughness_km"]
    bays = params["bays_km"]
    islands = params["islands_km"]
    shelf = params["shelf_depth_m"]
    noise = PortableNoise(params["seed"])
    offset = (params["seed"] % 997) * 0.013

    def texture(length, phase):
        frequency = planet_radius_km / length
        return noise.fbm(xyz[:, 0], xyz[:, 1], xyz[:, 2],
                         octaves=2, freq=frequency, offset=offset + phase)

    def fade(value):
        t = np.clip(value, 0.0, 1.0)
        return t * t * (3.0 - 2.0 * t)

    coast = fade(1.0 - np.abs(base) / 650.0)
    out = base.copy()
    if roughness > 0.0:
        amplitude = min(420.0, roughness * 18.0)
        out += weight * coast * amplitude * texture(roughness, 0.0)
    if bays > 0.0:
        # Broad, one-sided cuts rather than another layer of roughness.
        inlets = fade((texture(bays, 37.0) + 0.15) / 0.55)
        out -= weight * coast * min(950.0, bays * 50.0) * inlets
    if islands > 0.0:
        # Leave a water gap at the original shore. Round noise peaks in
        # shallow water become distinct banks and, where high enough, islets.
        offshore = fade((-base - 25.0) / 95.0) * fade((base + 700.0) / 480.0)
        banks = fade((texture(islands, 79.0) - 0.06) / 0.36)
        out += weight * offshore * min(1050.0, islands * 100.0) * banks
    if shelf > 0.0:
        depth = -out
        share = fade(depth / 60.0) * fade((1000.0 - depth) / 580.0)
        out += weight * share * (-shelf - out)
    return out
