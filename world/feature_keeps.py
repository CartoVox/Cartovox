"""Keep generated settlements, road lines, river valleys and lake basins.

A rebuild solves the world again, and a sculpt on one coast can move a town on
another: of 441 settlements on a Sketch world, one broad sculpt disturbed 27.
Most of the time that is the point. When an author has set a chapter in a town
or a campaign in a port, they can keep it, and the edit built here says how
(:mod:`world.feature_edits` applies it): the settlement stands on the cell it
stood on. The rebuild moves the same kind of settlement back when one is within
two cells, founds it again when none is, and releases it -- and says so -- when
the sea has taken the cell. Name continuity then gives it back its number and
its name.

A kept **road** joins its two places on every rebuild, even when they are no
longer among each other's nearest neighbours, and its old line costs half what
the cheapest open ground costs, so it holds its line over whatever the author
raises across it; only where the line now meets the sea does it bend
(world/settlement.py).
The rebuild reports how much of the old line it kept.

A keep is an ordinary author edit in ``feature_removals`` with the action
``keep``: listed, disabled and removed like the others, and priced by the stage
it enters (settlement suitability for a town, roads for a road).

A kept **river** is not a ``feature_removals`` edit: a river cannot be kept apart
from the ground it runs in. Cutting its old course into the ground, as a drawn
river is cut, was measured to make it *less* of a river (84% of its course on a
channel after a ridge was raised across it, 57% with the course cut). Instead
its channel and one cell either side are kept as preserved terrain (a
``protect`` edit in ``elevation_nudges`` with the valley's exact footprint,
built by world/feature_terrain.py), so the valley keeps its saved heights while
the world changes round it. A sculpt that moves its catchment can still take
the water away, and nothing here pretends otherwise.

A kept **lake** similarly preserves its basin and immediate land rim, while
water supply, outlet routing and classification rebuild normally. Changing
catchment or climate can still dry it out.
"""

from __future__ import annotations

import os
from typing import Any, Dict

import numpy as np

from .manifest import load_manifest


#: A kept road's line is saved as at most this many points.
MAX_ROAD_POINTS = 240


def _water(world_dir: str, feature_id: str, shape: tuple[int, int],
           revision: str) -> Dict[str, Any]:
    """A kept river valley or lake basin is preserved terrain (a terrain edit)."""
    from .feature_selection import _overlay_data_url
    from .feature_terrain import build_feature_terrain_operation
    from .terrain_footprint import decode_mask
    result = build_feature_terrain_operation(world_dir, feature_id, "keep",
                                             expected_revision=revision)
    result["bucket"] = "elevation_nudges"
    result["preview_overlay"] = _overlay_data_url(
        decode_mask(result["operation"]["footprint"], shape))
    return result


def _road(world_dir: str, feature_id: str, shape: tuple[int, int],
          revision: str) -> Dict[str, Any]:
    from .feature_routes import route_name, route_reference, route_selection_mask
    from .feature_selection import _overlay_data_url
    route = route_reference(world_dir, feature_id, shape)
    if route["kind"] != "road":
        raise ValueError("Only a road can be kept on its line; a sea lane follows the sea")
    height, width = shape
    cells = np.asarray(route["path"], dtype=int).reshape(-1, 2)
    if len(cells) < 2:
        raise ValueError("The selected road has no saved line to keep")
    points = [[round(-180.0 + (int(col) + 0.5) * 360.0 / width, 4),
               round(90.0 - (int(row) + 0.5) * 180.0 / height, 4)] for row, col in cells]
    if len(points) > MAX_ROAD_POINTS:
        step = (len(points) - 1) / (MAX_ROAD_POINTS - 1)
        points = [points[round(index * step)] for index in range(MAX_ROAD_POINTS)]
    longitude, latitude = points[len(points) // 2]
    name = route_name(world_dir, route)
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": {
            "domain": "settlement", "action": "keep", "feature_type": "road",
            "feature_id": feature_id, "feature_name": name,
            "feature_action_label": f"Keep the {name} on its line",
            "feature_roles": list(route["roles"]),
            "lat": latitude, "lon": longitude, "path": points,
        },
        "preview_overlay": _overlay_data_url(route_selection_mask(world_dir, feature_id, shape)),
        "summary": {
            "feature_id": feature_id, "feature_name": name,
            "statement": (f"The {name} joins the same two places on every rebuild and "
                          "holds this line over any ground raised across it; only where "
                          "the line meets the sea does it bend, and the rebuild says how "
                          "much of the line it kept."),
        },
    }


def build_keep_operation(world_dir: str, feature_id: str, *,
                         expected_revision: str | None = None) -> Dict[str, Any]:
    """One durable keep edit for a selected place, route or water feature."""
    from .feature_civilization import _centre, _preview, settlement_reference
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    feature_id = str(feature_id or "")
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(path, allow_pickle=False) as saved:
        shape = tuple(saved["elevation"].shape)
    if feature_id.startswith("settlement:road:"):
        return _road(world_dir, feature_id, shape, revision)
    if feature_id.startswith(("hydrology:river:", "hydrology:lake:")):
        return _water(world_dir, feature_id, shape, revision)
    if not feature_id.startswith("civilization:settlement:"):
        raise ValueError("Only a settlement, road, river or lake can be kept through rebuilds")
    prefix, number, tier, record = settlement_reference(world_dir, feature_id)
    row, col = int(record.get("row", -1)), int(record.get("col", -1))
    if not (0 <= row < shape[0] and 0 <= col < shape[1]):
        raise ValueError("The selected settlement has no valid saved location")
    latitude, longitude = _centre(row, col, shape)
    name = str(record["name"])
    operation = {
        "domain": "civilization", "action": "keep", "feature_type": "settlement",
        "feature_id": feature_id, "feature_name": name, "feature_detail": tier,
        "feature_action_label": f"Keep {name} in place",
        "feature_role": f"{prefix}{number}",
        "settlement_tier": {"C": "capital", "s": "regional", "t": "town"}[prefix],
        "lat": round(latitude, 6), "lon": round(longitude, 6),
        "source_row": row, "source_col": col,
    }
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "preview_overlay": _preview(shape, None, (row, col)),
        "summary": {
            "feature_id": feature_id, "feature_name": name, "tier": tier,
            "statement": (
                f"{name} stays on this cell through every rebuild. If a rebuild "
                "would move it, the same kind of settlement nearby is moved back "
                "or it is founded again; if the sea takes the cell, the rebuild "
                "says so."),
        },
    }
