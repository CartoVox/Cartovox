"""Bounded, explicit terrain repair before final climate and water routing.

Microdepressions receive fill; shallow obstructions receive a real descending
cut, trying the Priority-Flood parent before a bounded search. Neither changes
ocean or protected ground. A cut
must reach lower hydraulic potential within the configured length and depth;
an unachievable proposal is rejected whole, never left as a partial trench.
This is a regional terrain-repair approximation, not sediment transport.
"""
from __future__ import annotations

import numpy as np
from .hydrography import condition_terrain
from .drainage_escape import alternate_escape

MODEL_VERSION = 3
SUPPORTED_MODELS = (1, 2, 3)


def repair(grid, cfg, elevation, land, *, protected=None):
    before = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    if (before.shape != (grid.h, grid.w) or before.shape != land.shape
            or not before.size or not np.isfinite(before).all()):
        raise ValueError('Drainage repair needs matching finite terrain fields')
    blocked = np.zeros(land.shape, bool) if protected is None else np.asarray(protected, bool)
    if blocked.shape != land.shape:
        raise ValueError('Drainage protection must match the terrain grid')
    result = before.copy()
    conditioned = condition_terrain(grid, cfg, before, land, propose_repairs=True)
    parent = conditioned.flood_parent.ravel()
    potential = conditioned.filled_elevation.ravel()
    z = result.ravel()
    original = before.ravel()
    forbid = blocked.ravel() | ~land.ravel()
    max_steps = int(cfg.hydro_breach_max_length_cells)
    max_cut = float(cfg.hydro_breach_max_depth_m)
    actions = []
    escape_cells = np.zeros(before.size, dtype=bool)
    outgoing = {}
    adjacent = None

    def conflict(path, heights):
        projected = dict(zip(path.tolist(), heights.tolist()))
        return any(projected[source] < projected.get(target, z[target])
                   for source in path for target in outgoing.get(int(source), ()))

    def accept(basin, path, heights, method, parent_status=None):
        changed = z[path] > heights
        z[path[changed]] = heights[changed]
        escape_cells[path] = True
        for source, target in zip(path[:-1], path[1:]):
            outgoing.setdefault(int(source), set()).add(int(target))
        action = {'basin_id': basin.id, 'kind': 'breach', 'status': 'applied',
                  'cells': int(changed.sum()), 'path_cells': len(path)-1,
                  'escape_path': path.tolist(), 'escape_method': method}
        if parent_status is not None:
            action['parent_status'] = parent_status
        actions.append(action)
    # Repair lower obstructions first. Parent-first proposals and alternate
    # searches use original flood potential and original-ground depth bounds.
    for basin in sorted(conditioned.basins, key=lambda b: (b.spill_elevation_m, b.id)):
        if basin.conditioning == 'preserve':
            continue
        cells = basin.cells[:, 0] * grid.w + basin.cells[:, 1]
        if basin.conditioning == 'fill':
            target = potential[cells]
            changed = target > z[cells]
            # A later fill must not close any point on an accepted escape.
            # Reject the whole competing proposal, preserving its escape.
            if np.any(escape_cells[cells[changed]]):
                actions.append({'basin_id': basin.id, 'kind': 'fill', 'status': 'cut_conflict'})
                continue
            if forbid[cells[changed]].any():
                actions.append({'basin_id': basin.id, 'kind': 'fill', 'status': 'protected'})
                continue
            z[cells] = np.maximum(z[cells], target)
            actions.append({'basin_id': basin.id, 'kind': 'fill', 'status': 'applied',
                            'cells': int(changed.sum())})
            continue
        pit = int(basin.pit)
        level = float(z[pit])
        if level <= float(cfg.sea_level_m):
            actions.append({'basin_id': basin.id, 'kind': 'breach', 'status': 'below_sea_level'})
            continue
        cursor = pit
        path = []
        targets = []
        head = level
        seen = {pit}
        reason = 'length_limit'
        reached = False
        for _ in range(max_steps):
            cursor = int(parent[cursor])
            if cursor < 0 or cursor in seen:
                reason = 'no_escape'
                break
            seen.add(cursor)
            next_head = min(head, float(z[cursor]))
            if potential[cursor] <= next_head:
                reached = True
                break
            # A lower pocket along the escape cannot be raised to the pit
            # level: later cuts must stay at or below that pocket too.
            head = next_head
            path.append(cursor)
            targets.append(head)
        if reached:
            path = np.asarray(path, dtype=np.int64)
            targets = np.asarray(targets, dtype=float)
            needs_cut = z[path] > targets
            changed = path[needs_cut]
            if forbid[changed].any():
                reason = 'protected'
            elif np.any(original[changed] - targets[needs_cut] > max_cut + 1e-9):
                reason = 'depth_limit'
            else:
                full_path = np.asarray([pit, *path.tolist(), cursor], dtype=np.int64)
                heights = np.asarray([level, *targets.tolist(), float(z[cursor])])
                if not land.ravel()[cursor] and head < float(cfg.sea_level_m):
                    reason = 'sea_head'
                elif conflict(full_path, heights):
                    reason = 'cut_conflict'
                else:
                    accept(basin, full_path, heights, 'flood_parent')
                    continue
        if adjacent is None:
            adjacent = grid.neighbors8(np.arange(before.size).reshape(before.shape)).reshape(8, -1)
        alternative = alternate_escape(pit, z, original, potential, forbid | escape_cells,
            adjacent, max_steps=max_steps, max_cut=max_cut, land=land.ravel(),
            sea_level=float(cfg.sea_level_m))
        if alternative is not None:
            path, heights = alternative
            if conflict(path, heights):
                raise ValueError('Alternate drainage escape would strand an accepted path')
            accept(basin, path, heights, 'bounded_search', reason)
        else:
            actions.append({'basin_id': basin.id, 'kind': 'breach', 'status': reason,
                            'alternate_status': 'no_admissible_escape'})
    # Evidence uses delivered archive precision. The archive retains both
    # surfaces: subtracting delta alone can lose tiny pre-fill elevations.
    delta = result.astype(np.float32).astype(float) - before.astype(np.float32).astype(float)
    from .climate_coupling import field_fingerprint
    if np.any(delta[blocked]) or np.any(delta[~land]):
        raise ValueError('Drainage repair modified protected or ocean ground')
    report = {
        'model_version': MODEL_VERSION, 'method': 'bounded fill and monotone parent-first escape search',
        'changed_cells': int(np.count_nonzero(delta)),
        'maximum_fill_m': float(max(0., delta.max())),
        'maximum_cut_m': float(max(0., -delta.min())),
        'filled_volume_km3': float((np.maximum(delta, 0) * grid.cell_area_km2).sum() / 1000.),
        'cut_volume_km3': float((np.maximum(-delta, 0) * grid.cell_area_km2).sum() / 1000.),
        'protected_cells': int(blocked.sum()), 'actions': actions,
        'shape': list(land.shape), 'radius_km': float(grid.radius_km),
        'before_fingerprint': field_fingerprint(before),
        'after_fingerprint': field_fingerprint(result),
        'land_fingerprint': field_fingerprint(land, mask=True),
        'protected_fingerprint': field_fingerprint(blocked, mask=True),
        'maximum_allowed_fill_m': float(cfg.hydro_micro_depression_depth_m),
        'maximum_allowed_cut_m': max_cut, 'maximum_path_cells': max_steps,
        'limits': 'One bounded regional repair pass before climate reconciliation; not sediment transport or a guarantee that every depression drains to the sea.',
    }
    return result, delta, report
