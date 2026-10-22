"""A world built from a kept Deep Time era publishes.

A tester (22 October 2026): every Deep Time build failed at the end with
"World publication validation failed: lore.military_evidence", while the
same world without the era published. The era runs the climate under its
own orbit (orbital_forcing.json); the saved-world recomputation of the
population reference read the season weights from the config alone, so the
military evidence disagreed with the reference the build saved
(world/koppen._season_weights, fixed in Delta V8). This builds the
tester's case small, end to end: a kept era, an ice-age check, a pinned
tectonic intent with set drifts, one climate worker.
"""
import dataclasses
import json

import pytest


@pytest.fixture(scope="module")
def deep_time_world(tmp_path_factory):
    from generate import build_world
    from studio_routes.geologic_history import dispatch_history_route
    from tests.test_geologic_history_jobs import wait_for_history
    from world.generation_quality import enforce_studio_quality
    from world.job_runners import kept_era_ice_age
    from world.low_memory import worker_policy
    from world.presets import get_preset_config

    root = tmp_path_factory.mktemp("deep-time-publication")
    response = dispatch_history_route(
        "POST", "/api/geologic-history/run", worlds_root=str(root),
        body={"seed": 7819, "height": 48, "duration_myr": 200, "step_myr": 10,
              "snapshot_interval_myr": 50, "n_plates": 8, "milankovitch_enabled": True})
    history = wait_for_history(root, response)
    selected = dispatch_history_route(
        "POST", f"/api/geologic-history/{history['id']}/select",
        worlds_root=str(root), body={"age_myr": 150})
    assert selected.status == 200, selected.body
    foundation = root / "geologic_histories" / history["id"] / "selected_foundation.json"
    if not foundation.is_file():
        foundation = next(root.rglob("selected_foundation.json"))

    out = root / "world"
    out.mkdir()
    (out / "tectonic_intent.json").write_text(json.dumps({"plates": [
        {"id": f"p{index}", "lat": lat, "lon": lon,
         **({"drift_bearing_deg": bearing} if bearing is not None else {})}
        for index, (lat, lon, bearing) in enumerate([
            (40, -100, 90), (-20, -60, 45), (50, 10, 180), (0, 20, 270),
            (30, 90, 135), (-30, 130, 315), (-60, 0, None), (70, 160, None)])]}))
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    cfg = dataclasses.replace(cfg, seed=7819, out_dir=str(out),
                              geologic_foundation_path=str(foundation),
                              tectonic_intent_path="tectonic_intent.json")
    cfg, _glacial = kept_era_ice_age(cfg, str(foundation), {})
    with worker_policy("low_memory"):
        # publication.finish raises on a failed validation, so building is
        # most of the test.
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    return out


def test_a_kept_era_builds_and_its_military_evidence_agrees(deep_time_world):
    from world.military_validation import check_saved_military
    forcing = json.loads((deep_time_world / "orbital_forcing.json").read_text())
    # The era's own orbit, not the config's circular one: the case that failed.
    assert forcing["orbital_state"]["eccentricity"] > 0
    result = check_saved_military(str(deep_time_world))
    assert result.status == "pass", result.evidence
    record = json.loads((deep_time_world / "publication_state.json").read_text())
    assert record["phase"] == "complete"
