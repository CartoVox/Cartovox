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

The shift is counted in grid columns, so the record also carries the grid
width it was counted on. A resolution upgrade rebuilds on a grid two or four
times as wide; reusing the bare column count there turned the new world by
the difference -- 7 to 160 degrees in measured upgrades -- and every place an
author named landed somewhere else. A reused shift is therefore rescaled to
the same longitude on the new grid.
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
                       *, terrain_import: bool = False,
                       mountain_marks: bool = False) -> tuple[int, dict[str, Any]]:
    """Decide the column shift for this build and explain the decision.

    Returns ``(shift_cells, record)``.  ``shift_cells`` is zero when the frame
    is held or centering is off; otherwise it is the recorded shift of the
    revision being rebuilt, or a fresh search when no record exists.

    ``mountain_marks`` says the tectonics built a mountain guide. With no
    recorded shift its marks were read where they were drawn, so a first
    build holds the frame rather than moving them with the seam
    (world/mountain_guide.py ``holds_frame``); its record of 0 is what every
    rebuild reuses.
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
    recorded = bool(previous_frame and previous_frame.get("seam_shift_cells") is not None)
    if mountain_marks and not recorded:
        return 0, {
            "schema_version": FRAME_SCHEMA_VERSION, "seam_shift_cells": 0,
            "grid_width": width, "held": True,
            "reason": ("mountains marked before the world existed keep the "
                       "longitudes they were drawn at"),
        }
    if recorded:
        try:
            shift = int(previous_frame["seam_shift_cells"])
            counted_on = int(previous_frame.get("grid_width") or width)
        except (TypeError, ValueError):
            shift = None
        if shift is not None:
            record = {
                "schema_version": FRAME_SCHEMA_VERSION,
                "seam_shift_cells": 0, "grid_width": width, "held": False,
                "reason": ("reused the recorded seam shift so sculpt edits and "
                           "revisions keep the coordinates they were drawn on"),
                "reused": True,
            }
            # The record says what the frame is, not how it was reached, so
            # a rebuild that resumes from saved ground and one that simulates
            # it again write the same record.
            if counted_on > 0 and counted_on != width:
                shift = int(round(shift * width / counted_on))
            record["seam_shift_cells"] = shift % width
            return shift % width, record
    shift = int(best_seam_shift(grid, land, cfg.seam_window_km)) % width
    return shift, {
        "schema_version": FRAME_SCHEMA_VERSION, "seam_shift_cells": shift,
        "grid_width": width, "held": False,
        "reason": "seam moved into the widest open-ocean gap",
        "reused": False,
    }
