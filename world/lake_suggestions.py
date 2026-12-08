"""Survey the settled-water hierarchy and replay authored lake levels."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from .edit_schema import normalise_operation
from .ui_text import Text


LIMIT = 8


def is_fill(operation):
    return (operation.get("domain") == "hydrology" and operation.get("feature_type") == "lake"
            and operation.get("action") == "fill")


def _root(hierarchy, node):
    while node.parent > 0:
        node = hierarchy.nodes[node.parent - 1]
    return node


def levels_for_ground(grid, hierarchy, elevation, operations):
    """Resolve geographic anchors on the current ground, including after edits."""
    from .feature_edits import anchor_cell

    z = elevation.ravel()
    levels = {}
    occupied = np.zeros(z.size, dtype=bool)
    for operation in reversed(operations):
        try:
            row, col = anchor_cell(grid, operation)
            wanted = float(operation["level_m"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        pit = row * grid.w + col
        owner = int(hierarchy.owner.flat[pit])
        if not owner or not math.isfinite(wanted):
            continue
        node = hierarchy.nodes[owner - 1]
        root = _root(hierarchy, node)
        # A terminal root has no outlet. Its highest contained ground is the
        # survey ceiling, keeping the edit within the mapped basin.
        ceiling = (root.spill_m if root.spill_m is not None else
                   float(z[hierarchy.cells(root.id)].max()))
        level = min(wanted, ceiling)
        if level <= z[pit]:
            continue
        while node.parent > 0 and hierarchy.nodes[node.parent - 1].birth_m < level:
            node = hierarchy.nodes[node.parent - 1]
        cells = hierarchy.cells(node.id)
        if occupied[cells].any():
            continue
        occupied[cells] = True
        levels[node.id] = (level, node.parent == 0 and level == node.spill_m)
    return levels


def candidates(hierarchy, elevation, precip):
    """Rank distinct basins by floodable area, depth and saved precipitation."""
    z = elevation.ravel()
    precip = precip.ravel()
    ranked = []
    for node in hierarchy.nodes:
        level = (node.spill_m if node.spill_m is not None else
                 float(z[hierarchy.cells(node.id)].max()))
        depth = level - z[node.pit]
        if depth <= 0:
            continue
        # Area drives the rank. Deeper bowls and wetter sites get a bounded
        # boost so that a broad, nearly flat depression does not dominate.
        plausibility = (min(depth / 100., 1.) + np.clip(precip[node.pit] / 1000., 0., 1.)) / 2.
        score = node.area_m2 * (.25 + .75 * plausibility)
        ranked.append((float(score), node, float(level)))
    occupied = np.zeros(z.size, dtype=bool)
    result = []
    for score, node, level in sorted(ranked, key=lambda item: (-item[0], item[1].pit, item[1].id)):
        cells = hierarchy.cells(node.id)
        if occupied[cells].any():
            continue
        wet = cells[z[cells] < level]
        if not wet.size:
            continue
        occupied[cells] = True
        result.append((node, level, score, wet))
        if len(result) == LIMIT:
            break
    return result


def fill_operation(grid, node, floor, ceiling, level):
    """An ordinary staged lake edit, bounded on the server by the surveyed pit and spill."""
    row, col = divmod(node.pit, grid.w)
    try:
        level = float(ceiling if level is None else level)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(Text("Lake level must be a finite number.")) from exc
    if not math.isfinite(level):
        raise ValueError(Text("Lake level must be a finite number."))
    if level <= floor:
        raise ValueError(Text("Lake level must be above the basin floor."))
    return normalise_operation("feature_removals", {
        "domain": "hydrology", "feature_type": "lake", "action": "fill",
        "lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col]),
        "level_m": min(level, ceiling),
    })


def survey(world_dir, expected_revision=None, basin=None, level=None):
    from .depression_hierarchy import build_hierarchy
    from .document_lock import document_lock
    from .feature_selection import _overlay_data_url
    from .manifest import load_manifest, read_json
    from .settled_water import _sea_boundary
    from .sphere import Grid

    root = Path(world_dir)
    with document_lock(world_dir, timeout=None, shared=True):
        revision = str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")
        if expected_revision is not None and expected_revision != revision:
            raise RuntimeError(Text("The saved world changed. Open Lake suggestions again."))
        config = read_json(str(root / "world_config.json"), {}) or {}
        graph = {}
        if basin is None:
            graph = read_json(str(root / "hydrology_graph.json"), {}) or {}
        with np.load(root / "world_data.npz", allow_pickle=False) as fields:
            if not {"elevation", "land", "precip_annual"} <= set(fields.files):
                raise ValueError(Text("Lake suggestions need saved terrain and water."))
            elevation, land, precip = (fields[name] for name in
                                       ("elevation", "land", "precip_annual"))
    grid = Grid(elevation.shape[1], elevation.shape[0], float(config.get("radius_km", 6371.)),
                drawing=True)
    water_land, ground, _, _ = _sea_boundary(grid, elevation, land)
    hierarchy = build_hierarchy(grid, ground, water_land)
    ranked = candidates(hierarchy, ground, precip)
    if basin is not None:
        for node, ceiling, _score, _cells in ranked:
            if basin == node.id:
                return {"operation": fill_operation(grid, node, ground.flat[node.pit], ceiling, level),
                        "active_revision": revision}
        raise ValueError(Text("This basin is no longer in the suggestions."))

    # A full lake is also a candidate: its present outlet tells the author
    # where water already spills, and the level can be set below that sill.
    open_levels = {lake["pit"]["cell"]: lake["level_m"] for lake in graph.get("lakes") or []
                   if lake.get("hydrologically_open") and lake.get("pit") and "level_m" in lake}
    suggestions = []
    for node, ceiling, score, cells in ranked:
        row, col = divmod(node.pit, grid.w)
        mask = np.zeros(ground.shape, dtype=bool)
        mask.flat[cells] = True
        suggestions.append({
            "id": node.id, "lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col]),
            "area_km2": float(grid.cell_area_km2[mask].sum()), "score": score,
            "floor_m": float(ground.flat[node.pit]), "max_m": ceiling,
            "overflowing": (node.spill_m is not None and node.pit in open_levels
                            and abs(open_levels[node.pit] - ceiling) <= .00005),
            "overlay": _overlay_data_url(mask),
        })
    return {"active_revision": revision, "basins": suggestions}
