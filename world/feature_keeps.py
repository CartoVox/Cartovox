"""Keep a generated settlement in place through every rebuild.

A rebuild solves the world again, and a sculpt on one coast can move a town on
another: of 441 settlements on a Sketch world, one broad sculpt disturbed 27.
Most of the time that is the point. When an author has set a chapter in a town
or a campaign in a port, they can keep it, and the edit built here says how
(:mod:`world.feature_edits` applies it): the settlement stands on the cell it
stood on. The rebuild moves the same kind of settlement back when one is within
two cells, founds it again when none is, and releases it -- and says so -- when
the sea has taken the cell. Name continuity then gives it back its number and
its name.

A keep is an ordinary author edit in ``feature_removals`` with the action
``keep``: listed, disabled and removed like the others, and priced by the stage
it enters, settlement suitability.

Rivers and roads are not kept this way. Cutting a generated river's course into
the ground, as a drawn river is cut, was measured to make it *less* of a river
(84% of its course on a channel after a ridge was raised across it, 57% with
the course cut), and a road is solved only between each place's nearest
neighbours, so keeping one needs its pair kept too.
"""

from __future__ import annotations

import os
from typing import Any, Dict

import numpy as np

from .manifest import load_manifest


def build_keep_operation(world_dir: str, feature_id: str, *,
                         expected_revision: str | None = None) -> Dict[str, Any]:
    """One durable keep edit for a selected settlement, with its preview."""
    from .feature_civilization import _centre, _preview, settlement_reference
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    feature_id = str(feature_id or "")
    if not feature_id.startswith("civilization:settlement:"):
        raise ValueError("Only a settlement can be kept in place through rebuilds")
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(path, allow_pickle=False) as saved:
        shape = tuple(saved["elevation"].shape)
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
