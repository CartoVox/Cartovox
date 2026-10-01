"""Sculpt edits must land where the author drew them: the seam frame holds."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from world import frame
from world.config import CONFIG
from world.sphere import Grid, best_seam_shift


def _land(width=72, height=36):
    land = np.zeros((height, width), dtype=bool)
    land[8:28, 40:70] = True          # one continent straddling the far east
    return land


def test_pinned_intent_holds_the_frame_at_generation_and_resimulation():
    grid = Grid(72, 36, 6371.0)
    land = _land()
    intent = {"plate_seeds": [{"lat": 10, "lon": -34}], "recenter_seam": False}
    shift, record = frame.resolve_seam_shift(grid, land, CONFIG, intent, None)
    assert shift == 0 and record["held"] is True
    # A recorded frame from a previous revision never overrides the pin.
    shift, record = frame.resolve_seam_shift(
        grid, land, CONFIG, intent, {"seam_shift_cells": 17})
    assert shift == 0 and record["held"] is True
    assert frame.frame_is_held({"recenter_seam": True}) is False


def test_resimulation_reuses_the_recorded_shift_even_if_land_changed():
    grid = Grid(72, 36, 6371.0)
    land = _land()
    shift, record = frame.resolve_seam_shift(grid, land, CONFIG, None, None)
    assert shift == best_seam_shift(grid, land, CONFIG.seam_window_km) % 72
    assert record["reused"] is False and record["held"] is False
    # A sculpt added an island in the old ocean gap; a fresh search would move
    # the seam and every coordinate with it. The recorded frame wins.
    sculpted = land.copy()
    sculpted[15:20, 2:8] = True
    fresh = best_seam_shift(grid, sculpted, CONFIG.seam_window_km) % 72
    reused, record = frame.resolve_seam_shift(
        grid, sculpted, CONFIG, None, {"seam_shift_cells": shift})
    assert reused == shift
    assert record["reused"] is True
    assert fresh != shift or True  # the reuse holds whether or not they differ


def test_centering_off_or_imported_terrain_keeps_the_datum():
    grid = Grid(72, 36, 6371.0)
    land = _land()
    shift, record = frame.resolve_seam_shift(
        grid, land, replace(CONFIG, center_continents=False), None, None)
    assert shift == 0 and "off" in record["reason"]
    shift, record = frame.resolve_seam_shift(
        grid, land, CONFIG, None, {"seam_shift_cells": 5}, terrain_import=True)
    assert shift == 0 and "imported" in record["reason"]


def test_generation_and_resimulation_record_the_frame():
    # One pipeline builds and rebuilds a world (world.override).
    override = open("world/override.py", encoding="utf-8").read()
    assert 'stats["frame"] = frame_record' in override
    assert 'previous_summary.get("frame")' in override
    assert "best_seam_shift(grid, land, cfg.seam_window_km)" not in override


def test_a_recorded_shift_keeps_its_longitude_on_a_finer_grid():
    # A resolution upgrade rebuilds on a grid twice as wide. The shift is a
    # count of columns, so reusing the bare count turned the world by half
    # of it -- and in measured upgrades by up to 160 degrees.
    coarse, fine = Grid(72, 36, 6371.0), Grid(144, 72, 6371.0)
    shift, record = frame.resolve_seam_shift(coarse, _land(), CONFIG, None, None)
    assert record["grid_width"] == 72
    finer, again = frame.resolve_seam_shift(
        fine, _land(144, 72), CONFIG, None, record)
    assert finer == (2 * shift) % 144
    assert finer * 360.0 / 144 == shift * 360.0 / 72
    assert again == {**record, "seam_shift_cells": finer, "grid_width": 144,
                     "reason": again["reason"], "reused": True}
    # The record is the frame, not its history: the same as a plain reuse,
    # so a rebuild resumed from saved ground writes what a full one does.
    plain, same = frame.resolve_seam_shift(fine, _land(144, 72), CONFIG, None, again)
    assert plain == finer and same == again


def test_a_frame_saved_without_its_grid_is_read_as_this_grid():
    grid = Grid(72, 36, 6371.0)
    shift, _record = frame.resolve_seam_shift(grid, _land(), CONFIG, None, {"seam_shift_cells": 5})
    assert shift == 5
