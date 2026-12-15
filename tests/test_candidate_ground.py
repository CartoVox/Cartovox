"""SH1 uses the generation grid and the actual ground entering climate."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from tests.test_studio_job_routes import _dispatch
from world import job_runners
from world.candidate_ground import ground_frame, prepare_ground


def _spec(root, **changes):
    root.mkdir()
    response, launcher = _dispatch(root, "/api/generate", {
        "seed": 636, "preset": "balanced", "tier": "quick", "atlas": False, **changes})
    assert response.status == 200
    with patch.object(job_runners, "run_generation") as run:
        launcher.launches[0].runner("handle")
    return run.call_args.args[1]


@pytest.mark.parametrize("tier,profile,width", [
    ("sketch", "standard", 360), ("quick", "standard", 720),
    ("full", "standard", 1440), ("quick", "low_memory", 720)])
def test_effective_grid_uses_build_policy(tmp_path, tier, profile, width):
    spec = _spec(tmp_path / "worlds", tier=tier, memory_profile=profile)
    cfg, *_ = job_runners.compose_config(spec, spec.out_dir)
    resolved, _ = job_runners.effective_grid(spec, cfg)
    assert (resolved.width, resolved.height) == (width, width // 2)
    native = replace(spec, terrain_preparation={"rebuild_grid": [123, 246]})
    fitted, changes = job_runners.effective_grid(native, cfg)
    assert (fitted.width, fitted.height) == (246, 123)
    assert not changes.keys() & {"width", "height"}


def test_fit_uses_the_grid_admitted_by_the_route(tmp_path):
    spec = _spec(tmp_path / "worlds", fit=True, fit_budget_bytes=3 * 1024**3)
    cfg, *_ = job_runners.compose_config(spec, spec.out_dir)
    fitted, changes = job_runners.effective_grid(spec, cfg)
    assert (fitted.width, fitted.height) == spec.fit_grid
    assert not changes.keys() & {"width", "height"}


@pytest.mark.parametrize("held", [False, True])
def test_preview_matches_build_before_climate_without_creating_a_world(tmp_path, held):
    from world import override
    from world.thesis_places import read_places

    regions = [p["region"] for p in read_places("a strait in the east")["proposals"]]
    assert regions
    spec = _spec(tmp_path / "worlds", brief={"region_briefs": regions},
                 tectonic_intent={"plates": [{"lat": 20, "lon": 35}]} if held else None)
    # Exercise the actual Fit branch at a diagnostic size for the two solves.
    spec = replace(spec, fit_grid=(96, 48))
    folder = Path(spec.out_dir)
    with patch("world.stage_points.capture", side_effect=AssertionError), \
            patch("world.override._simulate_water", side_effect=AssertionError):
        preview = prepare_ground(spec)
    assert not folder.exists()
    assert preview.frame_record["held"] is held
    assert preview.land.shape == (48, 96)
    assert preview.nudges
    frame = ground_frame(preview)
    assert (frame["width"], frame["height"]) == (96, 48)
    assert frame["shift_turns"] == preview.seam_shift / 96
    assert frame["held"] is held

    # Take the ordinary new-world path up to the first climate solve.
    folder.mkdir()
    cfg, brief, *_ = job_runners.compose_config(spec, spec.out_dir)
    cfg, _ = job_runners.effective_grid(spec, cfg)
    job_runners.materialise_brief_ground(spec, brief, spec.out_dir)
    with patch("world.stage_points.capture"), \
            patch.object(override, "_simulate_water", return_value=None) as water, \
            patch.object(override, "_simulate_world", side_effect=override._simulate_terrain), \
            patch.object(override, "_publish_world", return_value={}):
        override.generate_world(cfg, log_callback=lambda line: None)
    point = water.call_args.args[1]
    assert preview.frame_record == point.frame_record
    assert frame == ground_frame(point)
    np.testing.assert_array_equal(preview.land, point.land)
    np.testing.assert_array_equal(preview.elev, point.elev)
    np.testing.assert_array_equal(preview.tec.plate_id, point.tec.plate_id)

    point.land[0, 0] = ~point.land[0, 0]
    assert ground_frame(point)["ground_hash"] != frame["ground_hash"]
    point.land[0, 0] = ~point.land[0, 0]
    point.tec.plate_id[0, 0] += 1
    assert ground_frame(point)["ground_hash"] != frame["ground_hash"]


def test_an_import_cannot_be_previewed_as_its_seed_alone(tmp_path):
    spec = _spec(tmp_path / "worlds")
    with pytest.raises(ValueError, match="procedural"):
        prepare_ground(replace(spec, terrain_preparation={}))
    assert not Path(spec.out_dir).exists()
