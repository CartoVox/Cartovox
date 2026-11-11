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


def test_each_continent_is_offered_the_name_its_history_gave_it(tmp_path):
    from world.naming import past_landmass_names, write_name_registry
    # Two landmasses on a 72 x 36 world whose map was turned 90 degrees east
    # to put the seam in open ocean (world/frame.py).
    labels = np.zeros((36, 72), dtype=np.uint16)
    labels[5:15, 30:50] = 1
    labels[20:30, 5:20] = 2
    np.savez_compressed(tmp_path / "world_data.npz", landmass_id=labels)
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "frame": {"seam_shift_cells": 18, "grid_width": 72},
        "landmasses": [{"rank": 1, "label": 1, "area_km2": 9e6},
                       {"rank": 2, "label": 2, "area_km2": 5e6}]}))
    # The history placed them 90 degrees further west.
    (tmp_path / "geologic_foundation.json").write_text(json.dumps({"past_geography": {
        "kept_age_myr": 120,
        "supercontinents": [{"name": "Varuunel", "assembled_before_present_myr": 120.0}],
        "landmasses": [
            {"name": "Ostra", "lat": 50.0, "lon": -90.0, "share_of_land": 0.6, "supercontinent": False},
            {"name": "Kel", "lat": -32.0, "lon": 155.0, "share_of_land": 0.4, "supercontinent": False}]}}))
    assert {key: row["name"] for key, row in past_landmass_names(str(tmp_path)).items()} == {
        "L1": "Ostra", "L2": "Kel"}
    named = {"continents": {"L1": "Sigeofor", "L2": "Brennarik"}, "world": "Meridian"}
    records = {row["id"]: row for row in write_name_registry(str(tmp_path), named, 5)["records"]}
    offered = [(row["name"], row["gloss"]) for row in records["continents:L1"]["alternatives"]
               if row.get("source") == "deep_time"]
    assert offered == [("Ostra", "this land's own name in its Deep Time history"),
                       ("Varuunel", "the supercontinent of 120 million years before")]
    assert records["continents:L2"]["alternatives"][0]["name"] == "Kel"


def test_each_ocean_is_offered_the_name_its_history_gave_it(tmp_path):
    from world.naming import past_ocean_names, write_name_registry
    labels = np.zeros((36, 72), dtype=np.uint16)
    labels[5:15, 30:50] = 1
    np.savez_compressed(tmp_path / "world_data.npz", landmass_id=labels)
    # Two ocean labels, the world turned 90 degrees east (18 of 72 cells).
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "frame": {"seam_shift_cells": 18, "grid_width": 72},
        "landmasses": [{"rank": 1, "label": 1, "area_km2": 9e6}],
        "names": {"ocean_sites": [{"row": 25, "col": 10}, {"row": 25, "col": 55}]}}))
    (tmp_path / "geologic_foundation.json").write_text(json.dumps({"past_geography": {
        "kept_age_myr": 120,
        "supercontinents": [{"name": "Varuunel", "assembled_before_present_myr": 120.0,
                             "ocean": "Thalassor"}],
        "oceans": [
            # Over the second label once turned; the first is too far from any.
            {"name": "Meridan Deep", "lat": -36.0, "lon": 5.0, "share_of_planet": 0.4},
            {"name": "Lost Sea", "lat": 80.0, "lon": -170.0, "share_of_planet": 0.3},
            {"name": "Western Sea", "lat": -36.0, "lon": -175.0, "share_of_planet": 0.2}]}}))
    assert {key: row["name"] for key, row in past_ocean_names(str(tmp_path)).items()} == {
        "O2": "Meridan Deep", "O1": "Western Sea"}
    named = {"oceans": {"O1": "Grey Sea", "O2": "Long Deep"}, "continents": {"L1": "Sigeofor"},
             "world": "Meridian"}
    records = {row["id"]: row for row in write_name_registry(str(tmp_path), named, 5)["records"]}
    offered = [(row["name"], row["gloss"]) for row in records["oceans:O2"]["alternatives"]
               if row.get("source") == "deep_time"]
    assert offered == [("Meridan Deep", "this ocean's own name in its Deep Time history"),
                       ("Thalassor", "the world ocean round Varuunel, 120 million years before")]
    # Continents are not offered ocean names.
    assert "Thalassor" not in {row["name"] for row in records["continents:L1"]["alternatives"]}


def test_the_first_supercontinent_remembers_its_seams_from_the_start():
    from world.geologic_history import EVENT_SUTURE
    cycle = GeologicCycle(dataclasses.replace(CycleConfig(), **SMALL))
    state = cycle.state
    seams = state.event_codes[..., 0] == EVENT_SUTURE
    assert seams.any()
    # Only where two fragments of the first supercontinent meet.
    assert np.all(state.crust_kind[seams] == 1)
    neighbours = cycle.grid.neighbors8(state.terrane_id)
    assert np.all(((neighbours != state.terrane_id[None]) & (neighbours >= 0)).any(axis=0)[seams])
    assert np.all(state.event_from_myr[seams, 0] == 0.0)


def test_continent_and_region_maps_read_the_inherited_ore_belts():
    """Child maps take the world's resource provinces (world/resources.py,
    relict belts included) and the step above's, not a model of their own,
    and pin the world's own deposits: the ore belts reach them unasked."""
    from world import continent_surface, region_peoples, region_surface
    raised = ("resource_copper", "resource_precious", "resource_strategic")
    assert set(raised) <= set(continent_surface.FIELDS)
    assert set(raised) <= set(region_surface.ABOVE_SURFACE)
    assert {"resource_copper", "resource_precious"} <= set(region_peoples.WORLD_SMOOTH)
    # A continent tile reads the world's copper between its cells as it is.
    land = np.ones((4, 4), dtype=bool)
    copper = np.linspace(0.0, 0.9, 16).reshape(4, 4)

    class Settings:
        resource_model_enabled = True
        resource_min_prospectivity = 0.2

    out = continent_surface._resources(
        Settings(), land, lambda name: copper if name == "resource_copper" else np.zeros((4, 4)),
        np.zeros((4, 4)))
    assert np.allclose(out["resource_copper"], copper)
