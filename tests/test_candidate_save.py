"""Saved SH1 source, portable recipe and rebuild-point invariants."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from tests.test_candidate_build import cut, example
from tests.test_stage_checkpoint_terrain import _ctx
from tests.test_studio_job_routes import _dispatch
from world import candidate_build as build, stage_checkpoint as cp, stage_points, world_recipe
from world.build_stamp import GENERATOR_EPOCH
from world.generation_inputs import structural_inputs, inputs_hash
from world.manifest import ensure_manifest
from world.progress import cancel_scope
from world.recipe_code import decode, encode


def saved(folder, *, revision=1, intent=None):
    inputs = structural_inputs(dict(tectonic_intent=intent))
    setup = dict(seed=636, choice_id=700, preset="balanced", inputs=inputs)
    source = build.source_id(636, 700, "balanced", inputs_hash(inputs))
    frame = dict(version=1, generator_epoch=GENERATOR_EPOCH, width=1440, height=720, radius_km=6371,
                 seam_shift_cells=0, shift_turns=0., held=False, reason="test", ground_hash="e"*64)
    record = build.accept(dict(version=1, source=source, frame=frame, operations=[cut()]), revision)
    build.install(folder, record, setup=setup)
    return record


@pytest.mark.parametrize("intent", [None, {"plates": [{"lon": 35, "lat": 20}]}])
def test_reopen_and_portable_recipe_keep_the_card_and_layer(tmp_path, intent):
    folder = tmp_path / "saved"
    ensure_manifest(str(folder), seed=636, preset="balanced")
    accepted = saved(folder, intent=intent)
    report = dict(digest=accepted["digest"], plate_transport={"decisions": [{"action": "carry"}]})
    build.complete(folder, report)
    assert build.read(folder)["result"] == report
    world_recipe.write_world_recipe(str(folder))
    exported = json.loads((folder / "world_recipe.json").read_text())
    assert exported["candidate_shape"] == accepted
    for recipe in (world_recipe.normalise_recipe(exported)["recipe"], decode(encode(exported)["code"])["recipe"]):
        assert recipe["candidate_shape"] == accepted
        assert recipe["candidate"] == {"seed": 636, "choice_id": 700}
        response, queue = _dispatch(tmp_path, "/api/generate", recipe)
        assert response.status == 200 and len(queue.launches) == 1
    with patch("world.terrain_snapshot.capture", return_value=b"flat"):
        snapshot = world_recipe.build_recipe(str(folder), current_terrain=True)
    assert snapshot["terrain_import"] and "candidate_shape" not in snapshot
    assert world_recipe.normalise_recipe(dict(exported, seed=1))["recipe"] is None
    bad = dict(exported, candidate_shape=dict(accepted, digest="invalid"))
    assert world_recipe.normalise_recipe(bad)["recipe"] is None


def test_old_keys_are_unchanged_and_every_shaped_point_depends_on_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "user"))
    ctx = _ctx(tmp_path)
    ctx.grid, ctx.story_cfg = object(), ctx.cfg
    ctx.step = pytest.fail
    before = cp.terrain_inputs(ctx), cp.head_inputs(ctx)
    assert all("candidate_shape" not in key and "candidate_base" not in key for key in before)
    first = saved(tmp_path)
    ground = ctx.saved_ground = cp.terrain_inputs(ctx)
    head = cp.head_inputs(ctx)
    assert ground["candidate_shape"] == head["candidate_shape"] == first["digest"]
    stage_points.capture(ctx, "tec", SimpleNamespace(shape=first, land=np.ones((3, 4), bool)))
    stage_points.publish(ctx)
    stage, restored = stage_points.resume(ctx)
    assert stage == "tec" and restored.shape == first
    # Writing a derived report never changes the author input.
    build.complete(tmp_path, dict(digest=first["digest"], lost_cells=0))
    assert cp.terrain_inputs(ctx) == ground
    saved(tmp_path, revision=2)
    assert stage_points.resume(ctx) == (None, None)
    for stage in stage_points.POINTS:
        old, new = (head, cp.head_inputs(ctx)) if stage in ("civ", "fant") else (ground, cp.terrain_inputs(ctx))
        assert stage_points._key(ctx, stage, old) != stage_points._key(ctx, stage, new)
    (tmp_path / build.FILE).unlink()
    assert (cp.terrain_inputs(ctx), cp.head_inputs(ctx)) == before


def test_cancel_keeps_source_and_broken_or_missing_record_blocks_rebuild(tmp_path):
    from world.override import resimulate_with_overrides
    record = saved(tmp_path)
    path = tmp_path / build.FILE
    before = path.read_bytes()

    def stop():
        raise InterruptedError

    with cancel_scope(stop), pytest.raises(InterruptedError):
        saved(tmp_path, revision=2)
    assert path.read_bytes() == before
    (tmp_path / "world_summary.json").write_text(json.dumps({"candidate_shape": {"digest": record["digest"]}}))
    for broken in ({"schema_version": 99}, {"shape": dict(record, digest="bad")}, {"regions": [{}]}, None):
        if broken is None:
            path.unlink()
        else:
            path.write_text(json.dumps(json.loads(before) | broken))
        with pytest.raises(ValueError, match="backup"):
            resimulate_with_overrides("probe", 636, "balanced", {}, output_dir=str(tmp_path), register=False)


def test_cold_replay_and_real_tectonics_point_apply_the_region_only_once(tmp_path, monkeypatch):
    from world import override
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    cfg, _, record = example(tmp_path / "worlds", regions=True)
    build.install(cfg.out_dir, record)
    snapshots = []

    def at_water(ctx, point):
        snapshots.append((point.land.copy(), point.elev.copy(), point.tec.plate_id.copy()))
        assert not point.nudges
        if len(snapshots) == 1:
            ctx.previous_summary = dict(frame=point.frame_record)
            ctx.saved_ground = cp.terrain_inputs(ctx)
            stage_points.publish(ctx)
            stage, kept = stage_points.resume(ctx)
            assert stage == "tec"
            with patch.object(build, "apply", side_effect=AssertionError):
                override._resume_ground(ctx, stage, kept)

    with patch.object(override, "_simulate_water", side_effect=at_water), \
            patch.object(override, "_simulate_world", side_effect=override._simulate_terrain), \
            patch.object(override, "_publish_world", return_value={}):
        override.generate_world(cfg)
        override.generate_world(cfg)
    assert len(snapshots) == 3
    for other in snapshots[1:]:
        for actual, expected in zip(other, snapshots[0]):
            np.testing.assert_array_equal(actual, expected)


def test_browser_json_numbers_and_explicit_defaults_keep_digest(tmp_path):
    original = saved(tmp_path)
    history = {key: original[key] for key in ("version", "source", "frame", "operations")}
    layer = dict(schema_version=1, revision=3, rivers=[
        dict(id="a", name="River", nodes=[{"lon": 20., "lat": 0.}, {"lon": 0., "lat": -0.}])])
    accepted = build.accept(history, 1, layer)
    through_js = json.loads(json.dumps(accepted), parse_float=lambda n: int(float(n)))
    assert build.validate(through_js)["digest"] == accepted["digest"]
    assert accepted["operations"][0]["hardness_ppm"] == 500000
    with pytest.raises(ValueError):
        build.validate(dict(through_js, rivers=dict(through_js["rivers"], revision=4)))


def test_fit_recipe_pins_the_admitted_grid_before_launch(tmp_path):
    from world.config import CONFIG
    from world.generation_preflight import fit_grid
    from world import job_runners

    budget = 3 * 1024**3
    fit = fit_grid(CONFIG, budget_bytes=budget)
    raw = saved(tmp_path)
    history = {key: raw[key] for key in ("version", "source", "frame", "operations")}
    history["frame"].update(width=fit["width"], height=fit["height"])
    shape = build.accept(history, 1)
    body = dict(seed=636, preset="balanced", atlas=False, fit=True, fit_budget_bytes=budget,
                candidate=dict(seed=636, choice_id=700), candidate_shape=shape)
    response, queue = _dispatch(tmp_path, "/api/generate", body)
    assert response.status == 200
    with patch.object(job_runners, "run_generation") as run:
        queue.launches[0].runner("handle")
    spec = run.call_args.args[1]
    assert spec.fit_grid == (fit["width"], fit["height"])
    assert spec.candidate_setup["fit_budget_bytes"] == fit["estimate_bytes"]
    ensure_manifest(str(tmp_path), seed=636, preset="balanced")
    build.install(tmp_path, shape, setup=spec.candidate_setup)
    portable = world_recipe.build_recipe(str(tmp_path))
    portable["atlas"] = False
    restored = decode(encode(portable)["code"])["recipe"]
    assert restored["fit_budget_bytes"] == fit["estimate_bytes"]
    assert _dispatch(tmp_path, "/api/generate", restored)[0].status == 200
    history["frame"].update(width=360 if fit["width"] != 360 else 720)
    response, queue = _dispatch(tmp_path, "/api/generate", dict(body, candidate_shape=build.accept(history, 1)))
    assert response.status == 400 and not queue.launches
