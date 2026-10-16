"""Lake Keep crosses production route, apply runner, publication and revisions."""
import json
from dataclasses import replace

import numpy as np


def test_lake_keep_production_apply_revision_and_reopen(tmp_path, monkeypatch):
    from generate import build_world
    from world.config import CONFIG
    from world.manifest import (load_manifest, restore_revision_files,
                                ensure_manifest, record_revision)
    from world.publication import verify
    from world.terrain_footprint import decode_mask
    from world.terrain_protection import TerrainProtection
    from world.sphere import Grid
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.jobs import dispatch_job_route
    from tests.test_job_resilience import _StubHandle
    from tests.test_studio_job_routes import Launcher

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    world = tmp_path / "data" / "worlds" / "world_lake_keep"
    # 180x90 is the smallest grid accepted by the saved-config loader. Lower
    # build-only resolutions silently resize on Apply and are correctly refused.
    cfg = replace(CONFIG, seed=7, width=180, height=90, out_dir=str(world),
                  moisture_iterations=20, current_iterations=40, erosion_passes=1,
                  n_cradles=3, n_secondary=4, n_towns=16, generate_city_maps=False)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    config = json.loads((world / "world_config.json").read_text())
    ensure_manifest(str(world), world_id=world.name, seed=7, preset="balanced",
                    resolved_config=config)
    record_revision(str(world), kind="generate", resolved_config=config)
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        before = saved["elevation"].copy()
        ids = saved["lake_id"]
        lake_id = int(np.unique(ids[ids >= 0])[0])
    source_revision = load_manifest(str(world))["active_revision"]
    feature_id = f"hydrology:lake:{lake_id}"
    route = dispatch_world_action_route(
        f"/api/worlds/{world.name}/feature-keep-operation",
        body={"feature_id": feature_id, "active_revision": source_revision},
        worlds_root=str(world.parent))
    assert route.status == 200, route.body
    keep = route.body["operation"]
    mask = decode_mask(keep["footprint"], before.shape)
    assert mask.any()
    latitude, longitude = keep["lat"], keep["lon"]

    def apply(overrides, revision):
        launcher = Launcher()
        response = dispatch_job_route(
            f"/api/worlds/{world.name}/resimulate",
            body={"active_revision": revision, "seed": 7,
                  "overrides": overrides, "override_strategy": "append"},
            worlds_root=str(world.parent),
            context={"worlds_root": lambda: str(world.parent), "launch": launcher})
        assert response.status == 200, response.body
        assert len(launcher.launches) == 1
        # Scheduling alone is substituted: execute the actual route's runner,
        # with every simulation/publication phase and revision writer intact.
        handle = _StubHandle()
        launcher.launches[0].runner(handle)
        assert handle.failed is None, handle.failed
        assert handle.cancelled_with is None and handle.completed
        assert verify(world)["verified"]
        return load_manifest(str(world))["active_revision"]

    first_revision = apply({"elevation_nudges": [keep, {
        "mode": "delta", "lat": latitude, "lon": longitude,
        "radius_km": 800., "delta_m": 500.,
    }]}, source_revision)
    assert first_revision != source_revision
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        np.testing.assert_array_equal(saved["elevation"][mask], before[mask])
    persisted = json.loads((world / "overrides.json").read_text())["elevation_nudges"]
    assert persisted[0]["source_feature_id"] == feature_id
    assert persisted[0]["footprint"] == keep["footprint"]
    snapshot = world / "terrain_preservation.npz"
    assert snapshot.is_file()
    from world.manifest import revision_file
    assert revision_file(str(world), first_revision, snapshot.name)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    reopened = TerrainProtection.from_world(grid, str(world), persisted)
    np.testing.assert_array_equal(reopened.mask, mask)
    np.testing.assert_array_equal(reopened.values, before[mask])

    # A stored Keep references its captured source footprint, never a future
    # lake ID. Deliberately retire that derived identity in this fixture before
    # the next real rebuild; a newly staged Keep then correctly fails.
    path = world / "world_data.npz"
    with np.load(path, allow_pickle=False) as saved:
        fields = {name: saved[name].copy() for name in saved.files}
    fields["lake_id"][fields["lake_id"] == lake_id] = -1
    np.savez_compressed(path, **fields)
    stale_selection = dispatch_world_action_route(
        f"/api/worlds/{world.name}/feature-keep-operation",
        body={"feature_id": feature_id, "active_revision": first_revision},
        worlds_root=str(world.parent))
    assert stale_selection.status == 400
    assert "no longer present" in stale_selection.body["error"]
    second_revision = apply({}, first_revision)
    assert second_revision != first_revision
    with np.load(path, allow_pickle=False) as saved:
        np.testing.assert_array_equal(saved["elevation"][mask], before[mask])
    assert json.loads((world / "overrides.json").read_text())["elevation_nudges"] == persisted
    restore_revision_files(str(world), first_revision)
    restored = TerrainProtection.from_world(grid, str(world), persisted)
    np.testing.assert_array_equal(restored.values, before[mask])
