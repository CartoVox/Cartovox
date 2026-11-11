"""A world built from a kept Deep Time era inherits what its crust went through
(world/geologic_history.py FOUNDATION_RECORD): the foundation carries the ore
belts and old seas, and the deposits read them as ground that is no longer a
plate boundary (world/deposits.py RULES_VERSION 11)."""

from __future__ import annotations

import dataclasses
import json

import numpy as np

from world import deposits
from world.geologic_history import (
    EVENT_ARC, EVENT_SUTURE, FOUNDATION_RECORD, CycleConfig, GeologicCycle,
    load_foundation, save_history, select_saved_foundation, write_foundation_copy)

SMALL = dict(seed=11, width=48, height=24, duration_myr=60.0, step_myr=10.0,
             snapshot_interval_myr=20.0, breakup_end_myr=20.0,
             convergence_start_myr=27.0, n_plates=5)


def test_a_kept_era_hands_its_record_to_the_world(tmp_path):
    folder = tmp_path / "history_kept"
    history = GeologicCycle(dataclasses.replace(CycleConfig(), **SMALL)).run()
    save_history(history, str(folder), render_frames=False)
    rows = json.loads((folder / "history.json").read_text())["snapshots"]
    select_saved_foundation(str(folder), rows[2]["age_myr"])
    foundation = load_foundation(str(folder / "selected_foundation.json"))
    state = history.snapshots[2].state
    for name in FOUNDATION_RECORD:
        assert np.array_equal(getattr(foundation, name), getattr(state, name)), name
    resampled = foundation.resample(48, 96)
    assert resampled["event_mask"].dtype == np.uint8
    # Nearest sampling keeps the bits whole: every set read is one the era had.
    assert set(np.unique(resampled["event_mask"])) <= set(np.unique(state.event_mask))
    assert resampled["shelf_sea_myr"].shape == (48, 96)
    copied = write_foundation_copy(foundation, str(tmp_path / "world"))
    again = load_foundation(str(tmp_path / "world" / "geologic_foundation.json"))
    assert copied["copied_into_world"] is True
    for name in FOUNDATION_RECORD:
        assert np.array_equal(getattr(again, name), getattr(foundation, name)), name


def _fields(history: bool):
    rows, cols = np.mgrid[:60, :120]
    land = (rows > 10) & (rows < 50) & (cols > 10) & (cols < 110)
    fields = {"land": land, "elevation": np.where(land, 400.0, -3000.0).astype(np.float32),
              "surface_crust_age_myr": np.full(land.shape, 900.0, dtype=np.float32)}
    if history:
        mask = np.zeros(land.shape, dtype=np.uint8)
        mask[15:30, 20:45] = 1 << EVENT_ARC
        mask[30:45, 60:70] = 1 << EVENT_SUTURE
        warm = np.zeros(land.shape, dtype=np.float32)
        warm[20:40, 80:105] = 80.0
        fields.update(geologic_event_mask=mask, geologic_warm_shelf_myr=warm)
    return fields


def test_deposits_find_the_ore_belts_and_old_seas_of_the_history():
    placed = deposits.place(_fields(True), seed=4)
    by = {}
    for row in placed:
        by.setdefault(row["setting"], []).append(row)
    assert by.get("relict_arc"), "no copper in the old arc"
    assert all(15 <= row["row"] < 30 and 20 <= row["col"] < 45 for row in by["relict_arc"])
    assert by.get("relict_suture") and all(60 <= row["col"] < 70 for row in by["relict_suture"])
    assert by.get("old_sea") and all(80 <= row["col"] < 105 for row in by["old_sea"])
    for row in placed:
        assert row["reason"] == deposits.MINERALS_BY_ID[row["mineral"]]["settings"][row["setting"]]


def test_a_world_without_a_history_gets_no_history_settings():
    placed = deposits.place(_fields(False), seed=4)
    assert not {row["setting"] for row in placed} & {
        "relict_arc", "relict_rift", "relict_collision", "relict_suture", "old_sea"}
