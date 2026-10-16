"""Synced ice ages: Deep Time eras are icehouses or greenhouses, read from the
history's own polar geography and carbon, and a kept ice-age era starts the
finished world glacial (docs/scientific-evidence/synced-ice-ages-2026-10-15)."""

from __future__ import annotations

import dataclasses
import json

import numpy as np
import pytest

from world.config import PlanetConfig
from world.geologic_history import (
    GLACIAL_THRESHOLDS_PPM,
    CycleConfig, GeologicCycle, GeologicState, _land_mask, _unloaded_elevation,
    kept_era_severity, milankovitch_state, save_history,
)
from world.job_runners import kept_era_ice_age
from world.presets import ICE_AGE_CLIMATE_FIELDS, PRESETS, get_preset_config


def _config(**overrides) -> CycleConfig:
    return dataclasses.replace(
        CycleConfig(), seed=4242, width=48, height=24, duration_myr=20.0,
        step_myr=5.0, snapshot_interval_myr=10.0, n_plates=5, n_terranes=4,
        **overrides)


def _cycle(**overrides) -> GeologicCycle:
    return GeologicCycle(_config(**overrides))


def _latitude(cycle):
    return cycle.grid.lat2d_deg


def test_polar_geography_reads_continents_seaways_and_ringed_seas():
    cycle = _cycle()
    lat = _latitude(cycle)
    # A continent on the south pole with open sea all round it.
    isolated = cycle._glacial_geography(lat <= -62.0)
    assert isolated["south"]["geography"] == "isolated polar continent"
    assert isolated["south"]["circumpolar_seaway"] is True
    assert isolated["north"]["geography"] is None
    # The same continent joined northward by a land bridge has no seaway.
    lon = cycle.grid.lon2d_deg
    bridge = (lat <= -62.0) | ((lat <= -20.0) & (np.abs(lon) < 20.0))
    joined = cycle._glacial_geography(bridge)
    assert joined["south"]["geography"] == "polar continent"
    assert joined["south"]["circumpolar_seaway"] is False
    # An open polar sea ringed by land, as the Arctic is.
    ringed = cycle._glacial_geography((lat >= 52.0) & (lat < 75.0))
    assert ringed["north"]["geography"] == "polar sea ringed by land"
    # Open ocean over both poles: nothing to glaciate.
    nothing = cycle._glacial_geography(np.abs(lat) < 40.0)
    assert {pole["geography"] for pole in nothing.values()} == {None}


def test_an_era_is_an_icehouse_below_its_geography_threshold():
    cycle = _cycle()
    land = _latitude(cycle) <= -62.0
    orbit = milankovitch_state(cycle.cfg, 10.0)
    threshold = GLACIAL_THRESHOLDS_PPM["isolated polar continent"]
    cold = cycle._glacial_epoch(land, threshold * 0.6, threshold * 0.6, orbit)
    assert cold["state"] == "icehouse"
    assert cold["trigger"] == [{"pole": "south", "geography": "isolated polar continent"}]
    assert cold["summary"].startswith(
        "An ice age: ice sheets on the south polar continent")
    assert 0.0 < cold["severity"] <= 1.0
    assert cold["ice_sheet_hold_c"] > 0.0 and cold["polar_warmth_c"] == 0.0
    warm = cycle._glacial_epoch(land, threshold * 1.5, threshold * 1.5, orbit)
    assert warm["state"] == "greenhouse"
    assert warm["summary"] == "" and warm["trigger"] == []
    assert warm["ice_sheet_hold_c"] == 0.0 and warm["polar_warmth_c"] > 0.0
    # No polar land, no ice age, however little carbon dioxide.
    open_poles = cycle._glacial_epoch(np.abs(_latitude(cycle)) < 40.0, 150.0, 150.0, orbit)
    assert open_poles["state"] == "greenhouse"


def test_orbit_sets_glacial_or_interglacial_inside_an_ice_age():
    cycle = _cycle()
    phases = [cycle._orbital_glacial_phase(milankovitch_state(cycle.cfg, age), "south")
              for age in np.linspace(0.0, 0.2, 40)]
    assert min(phases) < 0.4 and max(phases) > 0.6
    assert all(0.0 <= phase <= 1.0 for phase in phases)
    still = _cycle(milankovitch_enabled=False)
    assert still._orbital_glacial_phase(milankovitch_state(still.cfg, 3.0), "north") == 0.5


def _south_polar_mask(cycle):
    lat = _latitude(cycle)
    return lat <= -50.0


def test_icehouse_history_grows_sheets_and_lowers_the_sea_against_a_greenhouse():
    cold_cfg = _config(co2_start_ppm=320.0, co2_end_ppm=320.0)
    warm_cfg = _config(co2_start_ppm=1600.0, co2_end_ppm=1600.0)
    mask = _south_polar_mask(GeologicCycle(cold_cfg))
    cold = GeologicCycle(cold_cfg, mask).run().snapshots[-1]
    warm = GeologicCycle(warm_cfg, mask).run().snapshots[-1]
    assert cold.metrics["glacial_epoch"]["state"] == "icehouse"
    assert warm.metrics["glacial_epoch"]["state"] == "greenhouse"
    assert "south polar" in cold.metrics["glacial_epoch"]["summary"]
    assert cold.metrics["ice_area_fraction"] > warm.metrics["ice_area_fraction"] * 3
    assert cold.metrics["sea_level_m"] < warm.metrics["sea_level_m"] - 20.0
    assert cold.metrics["shelf_exposed_fraction"] > warm.metrics["shelf_exposed_fraction"]
    # The assembled start has not stepped and carries no epoch.
    start = GeologicCycle(cold_cfg, mask).run().snapshots[0]
    assert "glacial_epoch" not in start.metrics


def test_legacy_runs_carry_no_glacial_epoch():
    history = _cycle(feedback_model="legacy").run()
    assert all("glacial_epoch" not in snapshot.metrics for snapshot in history.snapshots)


def test_ice_stands_as_land_and_the_handoff_is_unloaded():
    shape = (2, 3)
    zeros = np.zeros(shape, dtype=np.float32)
    elevation = np.array([[100.0, -50.0, -400.0], [-10.0, 20.0, -900.0]], dtype=np.float32)
    ice = np.array([[0.0, 1200.0, 0.0], [0.0, 0.0, 0.0]], dtype=np.float32)
    depression = ice * np.float32(917.0 / 3300.0)
    state = GeologicState(
        time_myr=0.0, plate_id=zeros.astype(np.int16), crust_kind=zeros.astype(np.uint8),
        terrane_id=zeros.astype(np.int16), crust_age_myr=zeros, crust_thickness_km=zeros,
        rift_progress=zeros, elevation_m=elevation, last_event=zeros.astype(np.uint8),
        last_event_myr=zeros, temperature_c=zeros, precipitation_mm=zeros,
        ice_thickness_m=ice, isostatic_depression_m=depression, sea_level_m=-30.0)
    assert _land_mask(state).tolist() == [[True, True, False], [True, True, False]]
    unloaded = _unloaded_elevation(state)
    assert unloaded[0, 1] == pytest.approx(-50.0 + 30.0 + 1200.0 * 917.0 / 3300.0)
    assert unloaded[0, 0] == pytest.approx(130.0)


def test_kept_era_severity_is_zero_outside_an_ice_age():
    icy = {"metrics": {"glacial_epoch": {"state": "icehouse", "severity": 0.5}}}
    assert kept_era_severity(icy) == 0.5
    assert kept_era_severity(
        {"metrics": {"glacial_epoch": {"state": "greenhouse", "severity": 0.0}}}) == 0.0
    assert kept_era_severity({"metrics": {}}) == 0.0


def _foundation(tmp_path, state, severity):
    path = tmp_path / "selected_foundation.json"
    path.write_text(json.dumps(
        {"metrics": {"glacial_epoch": {"state": state, "severity": severity}}}))
    return str(path)


def test_a_world_kept_in_an_ice_age_starts_glacial(tmp_path):
    cfg = PlanetConfig()
    ice_age = PRESETS["ice_age"]["config"]
    path = _foundation(tmp_path, "icehouse", 0.8)
    glacial, changes = kept_era_ice_age(cfg, path, {})
    # Four-fifths of the way from the default planet to the Ice age planet.
    assert set(changes) == set(ICE_AGE_CLIMATE_FIELDS)
    for name in ICE_AGE_CLIMATE_FIELDS:
        expected = getattr(cfg, name) + 0.8 * (ice_age[name] - getattr(cfg, name))
        assert getattr(glacial, name) == pytest.approx(expected, abs=1e-3)
    assert glacial.glacial_sea_level_drop_m == pytest.approx(96.0)
    assert glacial.ice_sheet_hold_c == pytest.approx(8.0)
    # The author's own Advanced value stands.
    own, changes = kept_era_ice_age(cfg, path, {"ice_sheet_hold_c": 0.0})
    assert own.ice_sheet_hold_c == 0.0 and "ice_sheet_hold_c" not in changes
    # An Ice age planet is already there: nothing moves past it.
    planet = get_preset_config("ice_age")
    same, changes = kept_era_ice_age(planet, path, {})
    assert changes == {} and same is planet


def test_a_greenhouse_era_leaves_the_world_as_it_was(tmp_path):
    cfg = PlanetConfig()
    same, changes = kept_era_ice_age(cfg, _foundation(tmp_path, "greenhouse", 0.0), {})
    assert same is cfg and changes == {}


def test_saved_history_and_scrubbed_foundation_carry_the_epoch(tmp_path):
    cfg = _config(co2_start_ppm=320.0, co2_end_ppm=320.0)
    cycle = GeologicCycle(cfg, _south_polar_mask(GeologicCycle(cfg)))
    manifest = save_history(cycle.run(), str(tmp_path), render_frames=False)
    rows = manifest["snapshots"]
    assert rows[-1]["metrics"]["glacial_epoch"]["state"] == "icehouse"
    assert manifest["feedback"]["steps"]["glacial_epochs"] is True
    from world.geologic_history import select_saved_foundation
    foundation = select_saved_foundation(str(tmp_path), rows[-1]["age_myr"])
    assert kept_era_severity(foundation) > 0.0
    with np.load(tmp_path / "selected_foundation.npz") as data:
        scrubbed = np.asarray(data["elevation_m"])
    with np.load(tmp_path / "history_data.npz") as data:
        prefix = rows[-1]["array_prefix"]
        loaded = np.asarray(data[f"{prefix}_elevation_m"])
        depression = np.asarray(data[f"{prefix}_isostatic_depression_m"])
    sea = rows[-1]["metrics"]["sea_level_m"]
    assert np.allclose(scrubbed, loaded - sea + depression, atol=1e-3)
