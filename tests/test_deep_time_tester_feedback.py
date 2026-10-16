"""Deep Time and the time strip, after the September 2026 tester round.

Four complaints, four contracts:

* the time strip showed the newest history in the library over *every*
  world, so a world's own history has to be findable from the world;
* a history stopped at the present, so there was no way to see (or build
  from) the plates' future -- the look-ahead extends the run past the era
  the default foundation may fall in;
* colliding continents met along their outlines and stopped, because the
  suture welded the plates on the step it was recorded, and the overlap
  simply shared cells -- now welding takes time and the crust the
  thickening does not hold is squeezed out beside the collision;
* the Simulate button, while running, explained itself with a reason
  written for a different moment.
"""
import dataclasses
import os

import numpy as np
import pytest

from world.geologic_history import (
    CONTINENTAL, CycleConfig, GeologicCycle, most_distinct_era_myr)


def _cycle(**overrides):
    base = dict(seed=7, width=96, height=48, duration_myr=360.0,
                breakup_end_myr=360.0 * 0.36,
                convergence_start_myr=360.0 * 0.46)
    base.update(overrides)
    return GeologicCycle(dataclasses.replace(CycleConfig(), **base).validate())


@pytest.fixture(scope="module")
def welded_run():
    return _cycle().run()


@pytest.fixture(scope="module")
def instant_run():
    # No plumes: a plume head's flood basalt thickens the crust it erupts
    # through, and this run is the crust no collision ever shortened.
    return _cycle(collision_escape_share=0.0, collision_weld_myr=0.0,
                  n_hotspots=0).run()


def test_the_default_present_never_falls_inside_the_look_ahead():
    history = _cycle(duration_myr=400.0, lookahead_myr=200.0,
                     breakup_end_myr=200.0 * 0.36,
                     convergence_start_myr=200.0 * 0.46).run()
    present = most_distinct_era_myr(history)
    assert present <= 200.0
    # And there really is a future to scrub past it.
    assert history.snapshots[-1].age_myr == 400.0


def test_a_look_ahead_longer_than_the_run_is_refused():
    with pytest.raises(ValueError):
        dataclasses.replace(CycleConfig(), duration_myr=300.0,
                            lookahead_myr=300.0).validate()


def test_the_run_route_extends_the_run_by_the_look_ahead(tmp_path):
    from studio_routes.geologic_history import dispatch_history_route
    response = dispatch_history_route(
        "POST", "/api/geologic-history/run", worlds_root=str(tmp_path),
        body={"seed": 3, "height": 48, "duration_myr": 100,
              "lookahead_myr": 100, "step_myr": 10,
              "snapshot_interval_myr": 50, "n_plates": 5})
    from tests.test_geologic_history_jobs import wait_for_history
    manifest = wait_for_history(tmp_path, response)
    assert manifest["config"]["duration_myr"] == 200.0
    assert manifest["config"]["lookahead_myr"] == 100.0
    # The past keeps its own tempo: the phases are timed from the past alone.
    assert manifest["config"]["breakup_end_myr"] == pytest.approx(36.0)
    assert manifest["selected_foundation"]["selected_age_myr"] <= 100.0
    listing = dispatch_history_route(
        "GET", "/api/geologic-histories", worlds_root=str(tmp_path))
    rows = listing.body["histories"]
    assert rows[0]["lookahead_myr"] == 100.0
    assert rows[0]["height"] == 48


def test_collisions_now_thicken_and_squeeze_crust(welded_run, instant_run):
    escaped = sum(row.get("continental_escape", 0)
                  for row in welded_run.event_ledger)
    assert escaped > 0
    assert all(row.get("continental_escape", 0) == 0
               for row in instant_run.event_ledger)

    def thickest(history):
        return max(float(np.percentile(
            s.state.crust_thickness_km[s.state.crust_kind == CONTINENTAL], 95))
            for s in history.snapshots)
    # Crust that never shortened stays at the 36 km it started with.
    assert thickest(instant_run) == pytest.approx(36.0)
    assert thickest(welded_run) > 38.0


def test_squeezed_crust_conserves_the_continental_inventory(welded_run):
    grid = GeologicCycle(welded_run.config).grid
    fractions = [
        float(grid.cell_area_km2[s.state.crust_kind == CONTINENTAL].sum()
              / grid.total_area_km2) for s in welded_run.snapshots]
    # Escaping crust restores what the overlap took; it never invents more
    # than a few percent of the planet, and never loses a continent.
    assert min(fractions) > fractions[0] * 0.9
    assert max(fractions) < fractions[0] * 1.12


def test_welding_takes_time_and_is_undone_when_the_pair_parts():
    cycle = _cycle()
    cycle._suture_contact_km = {(0, 1): 2000.0}
    cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] != cycle.plate_group_id[1]
    cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] != cycle.plate_group_id[1]
    cycle._suture_contact_km = {}
    cycle._apply_sutures(5.0)
    cycle._suture_contact_km = {(0, 1): 2000.0}
    cycle._apply_sutures(5.0)
    cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] != cycle.plate_group_id[1], (
        "a pair that parted starts its clock again")
    cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] == cycle.plate_group_id[1]


def test_the_build_record_names_the_history_a_world_came_from(tmp_path):
    from world.manifest import atomic_write_json
    from studio_routes.library import get_build_record
    world_dir = tmp_path / "world_abc"
    world_dir.mkdir()
    atomic_write_json(str(world_dir / "world_config.json"), {
        "seed": 5, "geologic_foundation_path": "geologic_foundation.json"})
    atomic_write_json(str(world_dir / "world.json"), {
        "preset": "balanced", "revisions": [{
            "id": "r1", "kind": "generation",
            "metadata": {"geologic_history_id": "history_0123456789ab"}}]})
    atomic_write_json(str(world_dir / "geologic_foundation.json"), {
        "selected_age_myr": 180.0})
    response = get_build_record("world_abc", str(world_dir), {}, {}, {})
    record = response.body
    assert record["geologic_history_id"] == "history_0123456789ab"
    assert record["geologic_foundation_age_myr"] == 180.0


def test_a_world_built_without_deep_time_has_no_history_to_show(tmp_path):
    from world.manifest import atomic_write_json
    from studio_routes.library import get_build_record
    world_dir = tmp_path / "world_def"
    world_dir.mkdir()
    atomic_write_json(str(world_dir / "world_config.json"), {"seed": 5})
    atomic_write_json(str(world_dir / "world.json"), {
        "preset": "balanced", "revisions": [{"id": "r1", "kind": "generation"}]})
    record = get_build_record("world_def", str(world_dir), {}, {}, {}).body
    assert record["geologic_history_id"] is None
    assert record["geologic_foundation_age_myr"] is None


def test_the_simulate_button_says_it_is_simulating_while_it_runs():
    source = open(os.path.join(
        os.path.dirname(__file__), "..", "web", "geologic-history.js")).read()
    assert "Simulating the cycle now" in source
    assert "aria-busy" in source
    reasons = open(os.path.join(
        os.path.dirname(__file__), "..", "web", "interaction-state.js")).read()
    assert "'btn-run-history': 'Open a committed world" not in reasons
