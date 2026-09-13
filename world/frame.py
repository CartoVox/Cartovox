"""The world's longitude frame: where the map seam sits, and why it stays.

Longitude is a free choice on a generated planet, so CartoVox normally rotates a
finished world until the map seam falls in open ocean.  Two things must never
move that frame afterwards:

* an author who pinned plate seeds, cratons, or shields to longitudes chose
  those longitudes, so the frame is **held** at generation and at every
  re-simulation;
* sculpt edits, feature operations, and revisions are authored against the
  frame the saved maps show, so a re-simulation must reuse the **same** shift
  the world was generated with rather than searching again on terrain that
  the edits themselves may have changed.

The chosen frame is recorded in ``world_summary.json`` under ``frame`` so a
later rebuild can prove it kept the coordinates the author drew on.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from .sphere import best_seam_shift


FRAME_SCHEMA_VERSION = 1


def frame_is_held(intent: Mapping[str, Any] | None) -> bool:
    """An author-pinned intent keeps its longitudes unless it opted back in."""
    return intent is not None and not bool(intent.get("recenter_seam"))


def resolve_seam_shift(grid: Any, land: np.ndarray, cfg: Any,
                       intent: Mapping[str, Any] | None,
                       previous_frame: Mapping[str, Any] | None = None,
                       *, terrain_import: bool = False) -> tuple[int, dict[str, Any]]:
    """Decide the column shift for this build and explain the decision.

    Returns ``(shift_cells, record)``.  ``shift_cells`` is zero when the frame
    is held or centering is off; otherwise it is the recorded shift of the
    revision being rebuilt, or a fresh search when no record exists.
    """
    width = int(grid.w)
    if not bool(getattr(cfg, "center_continents", True)) or terrain_import:
        return 0, {
            "schema_version": FRAME_SCHEMA_VERSION, "seam_shift_cells": 0,
            "held": False,
            "reason": ("imported map keeps its own frame" if terrain_import
                       else "continent centering is off"),
        }
    if frame_is_held(intent):
        return 0, {
            "schema_version": FRAME_SCHEMA_VERSION, "seam_shift_cells": 0,
            "held": True,
            "reason": ("author-pinned tectonic intent keeps its longitudes; "
                       "the seam is not moved at generation or re-simulation"),
        }
    if previous_frame and previous_frame.get("seam_shift_cells") is not None:
        try:
            shift = int(previous_frame["seam_shift_cells"]) % width
        except (TypeError, ValueError):
            shift = None
        if shift is not None:
            return shift, {
                "schema_version": FRAME_SCHEMA_VERSION,
                "seam_shift_cells": shift, "held": False,
                "reason": ("reused the recorded seam shift so sculpt edits and "
                           "revisions keep the coordinates they were drawn on"),
                "reused": True,
            }
    shift = int(best_seam_shift(grid, land, cfg.seam_window_km)) % width
    return shift, {
        "schema_version": FRAME_SCHEMA_VERSION, "seam_shift_cells": shift,
        "held": False,
        "reason": "seam moved into the widest open-ocean gap",
        "reused": False,
    }
