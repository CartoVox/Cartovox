"""Recovery must use saved inputs, never silently invent a replacement recipe."""
import json
from dataclasses import asdict, replace

import pytest

from world.config import CONFIG
from world.manifest import ensure_manifest, update_manifest
from world.rebuild_recovery import offer
from studio_routes.jobs import dispatch_job_route


def unfinished_world(tmp_path):
    world = tmp_path / "world_recovery"
    world.mkdir()
    saved = asdict(replace(CONFIG, seed=5, width=180, height=90, out_dir=str(world)))
    (world / "world_config.json").write_text(json.dumps(saved))
    ensure_manifest(str(world), world_id=world.name, seed=5, project_status="incomplete")
    return world, saved


def test_missing_archive_can_be_rebuilt_but_a_missing_recipe_cannot(tmp_path):
    world, _saved = unfinished_world(tmp_path)
    assert offer(world)["available"]
    (world / "world_config.json").unlink()
    assert not offer(world)["available"]
    assert "settings" in offer(world)["reason"]


@pytest.mark.parametrize("changed", [None, [], {}, {"seed": 5}, {"seed": True}, {"seed": 6},
    {"height": 0}, {"seed": "not a number"}, {"radius_km": "unknown"}, {"width": float("nan")}])
def test_broken_or_conflicting_settings_do_not_fall_back_to_a_preset(tmp_path, changed):
    world, saved = unfinished_world(tmp_path)
    if isinstance(changed, dict) and changed:
        saved.update(changed)
    else:
        saved = changed
    if changed == {"seed": 5}:
        saved = changed
    (world / "world_config.json").write_text(json.dumps(saved))
    assert not offer(world)["available"]


@pytest.mark.parametrize("field", ["terrain_heightmap_path", "geologic_foundation_path", "tectonic_intent_path"])
def test_import_draw_and_deep_time_inputs_must_still_exist(tmp_path, field):
    world, saved = unfinished_world(tmp_path)
    saved[field] = "saved-input.png" if field == "terrain_heightmap_path" else "saved-input.json"
    (world / "world_config.json").write_text(json.dumps(saved))
    assert not offer(world)["available"]
    (world / saved[field]).write_text("recorded input")
    assert offer(world)["available"]  # contents are validated by the owning loader


def test_complete_and_running_worlds_do_not_offer_recovery(tmp_path):
    world, _saved = unfinished_world(tmp_path)
    for status in ("completed", "editing", "generating"):
        update_manifest(str(world), {"project_status": status, "active_revision": "r0001"})
        assert offer(world) is None


def test_recovery_api_enforces_preflight_and_preserves_applied_edits(tmp_path):
    world, _saved = unfinished_world(tmp_path)
    launches = []

    def request(body):
        return dispatch_job_route(f"/api/worlds/{world.name}/resimulate", body=body,
            worlds_root=str(tmp_path), context={"worlds_root": lambda: str(tmp_path),
                "launch": lambda spec: launches.append(spec) or ({}, 200)})

    assert request({"recovery": True, "override_strategy": "replace"}).status == 400
    assert request({"recovery": True, "overrides": {"delete_realms": ["C1"]}}).status == 400
    assert not launches
    assert request({"recovery": True}).status == 200
    assert launches[0].kind == "world_recovery" and launches[0].seed == 5
    (world / "world_config.json").unlink()
    assert request({"recovery": True}).status == 409
    assert len(launches) == 1


def test_a_queued_recovery_rechecks_missing_inputs_before_generation(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from world.world_update_job_runners import ResimulateSpec, run_resimulate
    from world.manifest import load_manifest
    world, _saved = unfinished_world(tmp_path)
    assert offer(world)["available"]
    (world / "world_config.json").unlink()
    failures = []
    handle = SimpleNamespace(fail=failures.append)

    def must_not_generate(*_args, **_kwargs):
        pytest.fail("Missing saved inputs must be caught before simulation")

    monkeypatch.setattr("world.override.resimulate_with_overrides", must_not_generate)
    run_resimulate(handle, ResimulateSpec(world.name, str(world), 5, "balanced", {}, "append", recovery=True))
    assert len(failures) == 1 and "settings" in str(failures[0])
    assert load_manifest(str(world))["project_status"] == "incomplete"
