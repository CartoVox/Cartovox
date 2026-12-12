"""Phase 8.4 — opt-in, versioned Deep Time feedback progression."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from world.geologic_history import (
    FEEDBACK_MODELS, FEEDBACK_STEPS, CycleConfig, GeologicCycle,
    feedback_description, load_foundation, save_history,
)


def _config(**overrides) -> CycleConfig:
    return dataclasses.replace(
        CycleConfig(), seed=4242, width=48, height=24, duration_myr=20.0,
        step_myr=5.0, snapshot_interval_myr=10.0, n_plates=5, n_terranes=4,
        **overrides)


def _digest(array) -> str:
    return hashlib.sha256(np.ascontiguousarray(array).tobytes()).hexdigest()[:16]


# Digests of the legacy Deep Time model. What they guard is that a feedback
# model is opt-in against the current shared orbital forcing.
#
# Re-recorded 2026-09-15, when the nearest-plate test gained the same
# boundary warp the finished-world tectonics has always used. Before it, every
# plate boundary in a deep-time world was a great-circle arc — straight, with
# sharp corners at the triple junctions — and the island arcs built along one
# came out as a row of dots ruled across the ocean. The mosaic changes, so the
# continents that collide along it change, and every number below with them.
#
# Re-recorded again 2026-09-16, when a tester reported that Deep Time made
# nothing but enormous continents. It did: on three seeds in five, one
# landmass held over 90% of all the land, because the mosaic gave a
# supercontinent four plates to break along and the ocean had no process that
# could build anything. The plates are now laid densely over the assembled
# mass and sparsely over the sea, island arcs and mantle plumes make crust,
# and the area trim judges a cell against its own neighbourhood instead of
# against the planet, which is what used to eat every island. Those are
# changes to the geology itself, so every array below moves.
#
# Re-recorded a third time later on 2026-09-16, for the tester who saw
# continents meet along their outlines and stop. Plates used to weld on the
# step their suture was recorded; now a colliding pair keeps pushing for
# `collision_weld_myr` first, and the crust the overlap's thickening does not
# hold is squeezed out beside the collision instead of vanishing. Both change
# where crust ends up, so every array below moves again.
#
# Re-recorded 2026-09-27 (A-10). The escaping share of an overlap was taken
# off its thickness before the model looked for a coast to put it on, so an
# overlap with no sea within reach lost it: this run has one such cell at 15
# and 20 Myr. That share now stays in the overlap as thickening. The crust
# map is the same; the thicker cell stands higher, and the climate reads the
# height. This run never welds, so the torque-balanced weld in the same
# change does not reach it.
# Re-recorded 2026-10-05 for V6 A-10's exact solar-declination geometry.
# A controlled old-formula run reproduces all previous hashes. Across 58
# saved fields, only temperature and precipitation move; all geology is equal.
# Full paired hashes: docs/testing/delta-v6-deep-time-orbital-field-hashes.json.
# Re-recorded 12 Dec 2026 (G1): held to v1.1.5 (epoch 224); moved first at
# 29d8ae11a (despiking and irregular plume edifices in every era, 0.262872 ->
# 0.263310 dry land), then GR3 (epoch 228, every smooth as far east-west as
# north-south in km) and the climate epochs since (0.262392). Crust is
# unchanged throughout.
LEGACY_DIGESTS = {
    "elevation": "a42c8e0a6d20c2a1",
    "temperature": "a8109a806faf4092",
    "precip": "f2a69ad08d5a7ab4",
    "crust": "193e84546b03d834",
}


def test_default_ice_feedback_and_off_reproduce_the_current_forcing_baseline():
    # Delta V2: ice, isostasy and sea level are on unless a run turns them off,
    # and off reproduces the model without them exactly. The digests predate
    # the continent-aware plate layout and the mantle driver, so the plates
    # are laid and moved the old way too.
    assert CycleConfig().feedback_model == "ice_isostasy_v1"
    history = GeologicCycle(_config(feedback_model="legacy",
                                    plate_layout="legacy",
                                    mantle_model="scripted")).run()
    last = history.snapshots[-1].state
    assert len(history.snapshots) == 3
    assert _digest(last.elevation_m) == LEGACY_DIGESTS["elevation"]
    assert _digest(last.temperature_c) == LEGACY_DIGESTS["temperature"]
    assert _digest(last.precipitation_mm) == LEGACY_DIGESTS["precip"]
    assert _digest(last.crust_kind) == LEGACY_DIGESTS["crust"]
    assert history.snapshots[-1].metrics["dry_land_fraction"] == pytest.approx(
        0.262392, abs=1e-6)
    assert last.ice_thickness_m is None and last.sea_level_m == 0.0
    assert "ice_area_fraction" not in history.snapshots[-1].metrics


def test_feedback_models_are_versioned_opt_in_and_validated():
    assert set(FEEDBACK_MODELS) == {"legacy", "ice_isostasy_v1"}
    assert FEEDBACK_MODELS["legacy"]["steps"] == ()
    assert FEEDBACK_MODELS["ice_isostasy_v1"]["steps"] == FEEDBACK_STEPS
    description = feedback_description(_config(feedback_model="ice_isostasy_v1"))
    assert description["schema_version"] == 2
    assert description["time_resolution_myr"] == 5.0
    assert all(description["steps"].values())
    assert any("not thermochemical mantle physics" in line
               for line in description["assumptions"])
    with pytest.raises(ValueError):
        _config(feedback_model="mantle_convection").validate()


def test_v1_grows_ice_where_cold_and_feeds_back_on_sea_level_and_crust():
    # A cold, distant world grows ice; a warm one keeps the legacy result.
    cold = _config(feedback_model="ice_isostasy_v1", orbital_distance_au=1.25)
    history = GeologicCycle(cold).run()
    last = history.snapshots[-1]
    state = last.state
    assert state.ice_thickness_m is not None
    assert (state.ice_thickness_m > 0).any()
    frozen = state.ice_thickness_m > 0
    assert np.all(state.temperature_c[frozen] < cold.ice_threshold_c
                  + cold.albedo_cooling_c + 1e-3)
    assert state.sea_level_m < 0.0
    depression = state.isostatic_depression_m
    assert np.all(depression[frozen] > 0.0)
    assert np.all(depression[~frozen] <= 1e-6)
    metrics = last.metrics
    assert metrics["feedback_model"] == "ice_isostasy_v1"
    assert metrics["ice_area_fraction"] > 0.0
    assert metrics["sea_level_m"] == pytest.approx(state.sea_level_m)
    assert metrics["shelf_exposed_fraction"] >= 0.0
    assert last.events["ice_cells"] >= 1
    # Ice cools its own cells against the legacy climate of the same world.
    legacy = GeologicCycle(_config(orbital_distance_au=1.25, feedback_model="legacy")).run()
    legacy_state = legacy.snapshots[-1].state
    assert np.all(state.temperature_c[frozen] < legacy_state.temperature_c[frozen])
    assert np.array_equal(state.crust_kind, legacy_state.crust_kind)


def test_v1_without_ice_matches_legacy_geology_exactly():
    warm = _config(feedback_model="ice_isostasy_v1", star_luminosity_solar=1.6)
    history = GeologicCycle(warm).run()
    legacy = GeologicCycle(_config(star_luminosity_solar=1.6)).run()
    state, reference = history.snapshots[-1].state, legacy.snapshots[-1].state
    if not (state.ice_thickness_m > 0).any():
        np.testing.assert_array_equal(state.elevation_m, reference.elevation_m)
        np.testing.assert_array_equal(state.temperature_c, reference.temperature_c)
        assert state.sea_level_m == 0.0


def test_saved_history_and_foundation_record_the_feedback_contract(tmp_path):
    cold = _config(feedback_model="ice_isostasy_v1", orbital_distance_au=1.25)
    history = GeologicCycle(cold).run()
    manifest = save_history(history, str(tmp_path), render_frames=True)
    assert manifest["feedback"]["model"] == "ice_isostasy_v1"
    assert manifest["model_scope"]["thermochemical_mantle_physics"] is False
    assert manifest["model_scope"]["celestial_mechanics"] is False
    foundation = manifest["selected_foundation"]
    assert foundation["feedback"]["model"] == "ice_isostasy_v1"
    assert foundation["elevation_reference"] == "era sea level"
    assert foundation["sea_level_m"] < 0.0
    with np.load(tmp_path / "history_data.npz") as saved:
        assert any(name.endswith("_ice_thickness_m") for name in saved.files)
    with np.load(tmp_path / "selected_foundation.npz") as saved:
        assert "ice_thickness_m" in saved.files
        relative = np.asarray(saved["elevation_m"])
    last = history.snapshots[-1].state
    # Against the era's sea, with the ice's weight lifted off the ground: the
    # finished world grows its own ice and has no isostasy of its own.
    np.testing.assert_allclose(
        relative, last.relative_elevation_m + last.isostatic_depression_m,
        rtol=1e-6)
    loaded = load_foundation(str(tmp_path / "selected_foundation.json"))
    assert loaded.elevation_m.shape == relative.shape
    # Legacy saves keep their previous shape: no ice arrays, datum elevation.
    legacy = GeologicCycle(_config(feedback_model="legacy")).run()
    legacy_dir = tmp_path / "legacy"
    legacy_manifest = save_history(legacy, str(legacy_dir), render_frames=False)
    assert legacy_manifest["feedback"]["model"] == "legacy"
    assert legacy_manifest["selected_foundation"]["elevation_reference"] == (
        "model datum")
    with np.load(legacy_dir / "history_data.npz") as saved:
        assert not any(name.endswith("_ice_thickness_m") for name in saved.files)


def test_old_history_manifests_without_a_feedback_block_still_load(tmp_path):
    legacy = GeologicCycle(_config(feedback_model="legacy")).run()
    save_history(legacy, str(tmp_path), render_frames=False)
    manifest_path = tmp_path / "history.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("feedback")
    manifest["config"].pop("feedback_model")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    from world.geologic_history import history_from_json, select_saved_foundation

    loaded = history_from_json(str(manifest_path))
    assert "feedback" not in loaded
    # Its eras are saved arrays: selecting one never re-runs the model, so a
    # history from before the feedback field selects exactly as it was saved.
    selected = select_saved_foundation(str(tmp_path), 10.0)
    assert selected["selected_age_myr"] == pytest.approx(10.0)


def test_route_validates_the_feedback_model(tmp_path):
    from studio_routes.geologic_history import post_history_run

    bad = post_history_run(str(tmp_path), {}, {}, {
        "seed": 1, "height": 48, "duration_myr": 100, "step_myr": 10,
        "snapshot_interval_myr": 50, "n_plates": 4,
        "feedback_model": "mantle_convection"})
    assert bad.status == 400 and "feedback_model" in bad.body["error"]


def test_a_save_that_fails_part_way_leaves_the_previous_history_whole(tmp_path):
    # Deep Time wrote its archives straight onto the live paths, so running out
    # of memory part-way through left a short archive that np.load opens and
    # that later reads as a history with eras missing. The world archive was
    # fixed this way in 0.8.2; these saves now go through the same writer.
    history = GeologicCycle(_config()).run()
    save_history(history, str(tmp_path), render_frames=False)
    before = {name: (tmp_path / name).read_bytes()
              for name in ("history_data.npz", "selected_foundation.npz")}
    from world import manifest

    # The archive writer compresses members side by side since 66aa405a6;
    # it, not np.savez_compressed, is what writes the archive now.
    real = manifest.savez_compressed

    def fail_after_writing_some(target, arrays):
        first = next(iter(arrays))
        real(target, {first: arrays[first]})
        raise MemoryError("simulated exhaustion part-way through the archive")

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(manifest, "savez_compressed", fail_after_writing_some)
        with pytest.raises(MemoryError):
            save_history(history, str(tmp_path), render_frames=False)
    for name, content in before.items():
        assert (tmp_path / name).read_bytes() == content, name
    assert not list(tmp_path.glob(".tmp-*")), "the partial archive was left behind"
