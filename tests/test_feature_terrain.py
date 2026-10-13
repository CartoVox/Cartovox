"""Exact saved-feature footprints can become replayable terrain edits."""

from __future__ import annotations

import json

import numpy as np
import pytest

from world.feature_terrain import build_feature_terrain_operation
from world.override import apply_elevation_nudges
from world.sphere import Grid
from world.terrain_footprint import decode_mask, encode_mask


def _world(tmp_path):
    shape = (6, 12)
    land = np.zeros(shape, dtype=bool)
    land[2:4, 2:4] = True
    land[1:5, 7:11] = True
    elevation = np.full(shape, -900.0, dtype=np.float32)
    elevation[land] = 320.0
    elevation[2:4, 8:10] = 2100.0
    regions = np.full(shape, -1, dtype=np.int16)
    regions[2:4, 8:10] = 0
    river = np.zeros(shape, dtype=bool)
    river[1, 7:10] = True
    basin = np.zeros(shape, dtype=np.int16)
    basin[river] = 9
    lake_id = np.full(shape, -1, dtype=np.int16)
    lake_id[3, 10] = 4
    np.savez_compressed(
        tmp_path / "world_data.npz", elevation=elevation, land=land,
        physiographic_region=regions, is_river=river,
        drainage_basin_id=basin, lake_id=lake_id,
    )
    (tmp_path / "world_config.json").write_text(json.dumps({
        "radius_km": 1000.0,
    }))
    (tmp_path / "world.json").write_text(json.dumps({
        "active_revision": "rev_test",
        "resolved_config": {"radius_km": 1000.0},
    }))
    (tmp_path / "physiography.json").write_text(json.dumps({
        "regions": [{
            "id": "phys_0000", "name": "Crownspine",
            "landform": "mountains",
        }],
    }))
    return elevation, land, regions


def test_footprint_round_trips_and_scales_without_becoming_a_brush():
    mask = np.zeros((4, 8), dtype=bool)
    mask[1, 1:4] = True
    mask[2, 2:5] = True
    encoded = encode_mask(mask)
    np.testing.assert_array_equal(decode_mask(encoded, mask.shape), mask)
    scaled = decode_mask(encoded, (8, 16))
    assert scaled.sum() == mask.sum() * 4
    assert not scaled[0].any()
    assert scaled[2:6, 2:10].any()


def test_island_removal_targets_exact_connected_landmass(tmp_path):
    _elevation, land, _regions = _world(tmp_path)
    result = build_feature_terrain_operation(
        str(tmp_path), "terrain:surface:2-2", "remove",
        expected_revision="rev_test",
    )
    operation = result["operation"]
    footprint = decode_mask(operation["footprint"], land.shape)
    expected = np.zeros_like(land)
    expected[2:4, 2:4] = True
    np.testing.assert_array_equal(footprint, expected)
    assert operation["mode"] == "footprint_target"
    assert operation["target_m"] == -180.0
    assert operation["feature_action_label"] == "Remove island"
    assert result["summary"]["cells"] == 4


def test_mountain_removal_flattens_region_to_adjacent_land(tmp_path):
    elevation, land, regions = _world(tmp_path)
    result = build_feature_terrain_operation(
        str(tmp_path), "terrain:region:phys_0000", "remove")
    operation = result["operation"]
    assert operation["mode"] == "footprint_target"
    assert operation["feature_type"] == "mountains"
    assert operation["target_m"] == pytest.approx(320.0)
    changed = apply_elevation_nudges(
        Grid(land.shape[1], land.shape[0], 1000.0), elevation, [operation])
    selected = regions == 0
    assert np.allclose(changed[selected], 320.0)
    np.testing.assert_array_equal(changed[~selected], elevation[~selected])


@pytest.mark.parametrize("action,mode,sign", [
    ("raise", "footprint_delta", 1),
    ("lower", "footprint_delta", -1),
    ("smooth", "footprint_smooth", 0),
])
def test_region_reshape_modes_replay_only_inside_selected_shape(
        tmp_path, action, mode, sign):
    elevation, land, regions = _world(tmp_path)
    result = build_feature_terrain_operation(
        str(tmp_path), "terrain:region:phys_0000", action,
        amount_m=600, strength=0.5)
    operation = result["operation"]
    assert operation["mode"] == mode
    if sign:
        assert np.sign(operation["delta_m"]) == sign
    changed = apply_elevation_nudges(
        Grid(land.shape[1], land.shape[0], 1000.0), elevation, [operation])
    selected = regions == 0
    np.testing.assert_array_equal(changed[~selected], elevation[~selected])
    assert np.any(changed[selected] != elevation[selected])


def test_feature_edit_rejects_stale_revision_and_whole_continent(tmp_path):
    _elevation, land, _regions = _world(tmp_path)
    with pytest.raises(RuntimeError, match="active revision changed"):
        build_feature_terrain_operation(
            str(tmp_path), "terrain:surface:2-2", "raise",
            expected_revision="rev_old")
    with np.load(tmp_path / "world_data.npz") as source:
        arrays = {name: source[name] for name in source.files}
    arrays["land"] = np.ones_like(land)
    np.savez_compressed(tmp_path / "world_data.npz", **arrays)
    with pytest.raises(ValueError, match="continents are too large"):
        build_feature_terrain_operation(
            str(tmp_path), "terrain:surface:2-2", "raise")


def test_remove_rejects_non_mountain_natural_region(tmp_path):
    _world(tmp_path)
    report = json.loads((tmp_path / "physiography.json").read_text())
    report["regions"][0]["landform"] = "plain"
    (tmp_path / "physiography.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="Only islands, hills and mountain"):
        build_feature_terrain_operation(
            str(tmp_path), "terrain:region:phys_0000", "remove")


@pytest.mark.parametrize("feature_id,action,feature_type,label", [
    ("hydrology:river:9", "lower", "river", "Deepen river course"),
    ("hydrology:river:9", "raise", "river",
     "Raise river bed to encourage rerouting"),
    ("hydrology:lake:4", "lower", "lake", "Deepen lake basin"),
])
def test_water_features_build_exact_pre_hydrology_terrain_changes(
        tmp_path, feature_id, action, feature_type, label):
    elevation, land, _regions = _world(tmp_path)
    result = build_feature_terrain_operation(
        str(tmp_path), feature_id, action, amount_m=900, strength=0.6)
    operation = result["operation"]
    footprint = decode_mask(operation["footprint"], land.shape)
    assert operation["domain"] == "hydrology"
    assert operation["feature_type"] == feature_type
    assert operation["feature_action_label"] == label
    assert operation["mode"] == "footprint_delta"
    assert abs(operation["delta_m"]) <= 600
    if action == "lower":
        assert operation["floor_m"] == 5.0
    changed = apply_elevation_nudges(
        Grid(land.shape[1], land.shape[0], 1000.0), elevation, [operation])
    np.testing.assert_array_equal(changed[~footprint], elevation[~footprint])
    assert np.all(changed[footprint] != elevation[footprint])
    if action == "lower":
        assert np.all(changed[footprint] >= 5.0)


def test_water_feature_remove_stays_a_hydrology_constraint(tmp_path):
    _world(tmp_path)
    with pytest.raises(ValueError, match="generated-feature Remove"):
        build_feature_terrain_operation(
            str(tmp_path), "hydrology:river:9", "remove")


def test_a_kept_river_is_its_valley_kept_as_preserved_terrain(tmp_path):
    from world.feature_keeps import build_keep_operation
    from world.terrain_protection import sculpt_protection_mask
    elevation, land, _regions = _world(tmp_path)
    result = build_keep_operation(str(tmp_path), "hydrology:river:9",
                                  expected_revision="rev_test")
    operation = result["operation"]
    assert result["bucket"] == "elevation_nudges"
    assert operation["mode"] == "protect" and operation["protection_scope"] == "terrain"
    assert operation["source_feature_id"] == "hydrology:river:9"
    assert operation["feature_action_label"] == "Keep this river's valley"
    assert result["preview_overlay"].startswith("data:image/png;base64,")
    grid = Grid(elevation.shape[1], elevation.shape[0], 1000.0)
    kept = sculpt_protection_mask(grid, operation)
    river = np.zeros(elevation.shape, dtype=bool)
    river[1, 7:10] = True
    # The channel and one cell either side of it, on land: never the sea.
    assert kept[river].all()
    assert kept[1:3, 7:11].all()                  # the banks, on land
    assert not kept[0].any() and not kept[1, 6]   # the sea beside it is not kept
    assert not kept[3:].any()
    # A rise across it leaves the valley at its saved heights.
    raised = apply_elevation_nudges(grid, elevation.astype(float).copy(), [
        operation, {"mode": "delta", "lat": 45.0, "lon": 45.0, "radius_km": 3000.0,
                    "delta_m": 1500.0}])
    np.testing.assert_array_equal(raised[kept], elevation[kept])
    assert (raised[land & ~kept] > elevation[land & ~kept]).any()


def test_lake_keep_survives_reopen_and_rebuild_without_freezing_water(tmp_path):
    from world.feature_keeps import build_keep_operation
    from world.terrain_protection import TerrainProtection, sculpt_protection_mask
    elevation, land, _ = _world(tmp_path)
    built = build_keep_operation(str(tmp_path), "hydrology:lake:4",
                                 expected_revision="rev_test")
    op = built["operation"]
    grid = Grid(12, 6, 1000.0)
    mask = sculpt_protection_mask(grid, op)
    expected = np.zeros_like(land)
    expected[3, 10] = True
    expected[2:5, 9:11] = True
    np.testing.assert_array_equal(mask, expected)
    assert built["bucket"] == "elevation_nudges"
    assert built["preview_overlay"].startswith("data:image/png;base64,")
    assert op["feature_type"] == "lake"
    assert "dry out" in built["summary"]["statement"]
    protection = TerrainProtection.from_world(grid, str(tmp_path), [op])
    protection.save(str(tmp_path), grid)
    # A later saved world has different heights and no longer has this lake ID.
    np.savez_compressed(tmp_path / "world_data.npz",
                        elevation=elevation + 500, land=land,
                        lake_id=np.full(land.shape, -1))
    reopened = TerrainProtection.from_world(grid, str(tmp_path), [op])
    future = elevation.astype(float) + 900
    reopened.restore(future)
    np.testing.assert_array_equal(future[mask], elevation[mask])
    np.testing.assert_array_equal(future[~mask], (elevation + 900)[~mask])
    assert TerrainProtection.from_world(grid, str(tmp_path),
                                       [{**op, "enabled": False}]) is None
    with pytest.raises(RuntimeError, match="active revision changed"):
        build_keep_operation(str(tmp_path), "hydrology:lake:4",
                             expected_revision="old_revision")


def test_lake_keep_land_rim_wraps_the_seam_but_excludes_ocean(tmp_path):
    from world.feature_keeps import build_keep_operation
    from world.terrain_protection import sculpt_protection_mask
    _world(tmp_path)
    shape = (6, 12)
    land = np.zeros(shape, dtype=bool)
    land[2, 11] = land[1, 0] = True
    lake = np.full(shape, -1)
    lake[2, 0] = 4
    np.savez_compressed(tmp_path / "world_data.npz",
                        elevation=np.full(shape, 100.0), land=land, lake_id=lake)
    op = build_keep_operation(str(tmp_path), "hydrology:lake:4")["operation"]
    kept = sculpt_protection_mask(Grid(12, 6, 1000.0), op)
    assert kept.sum() == 3
    assert kept[2, 0] and kept[2, 11] and kept[1, 0]
    assert not kept[2, 1] and not kept[3, 0]


def test_lake_keep_polar_rim_and_fail_closed_resolution(tmp_path):
    from world.feature_keeps import build_keep_operation
    from world.terrain_protection import TerrainProtection, sculpt_protection_mask
    _world(tmp_path)
    shape = (6, 12)
    land = np.ones(shape, dtype=bool)
    ids = np.full(shape, -1)
    ids[0, 0] = 4
    np.savez_compressed(tmp_path / "world_data.npz",
                        elevation=np.full(shape, 100.0), land=land, lake_id=ids)
    op = build_keep_operation(str(tmp_path), "hydrology:lake:4")["operation"]
    mask = sculpt_protection_mask(Grid(12, 6, 1000.0), op)
    assert mask.sum() == 6
    assert mask[:2, [11, 0, 1]].all() and not mask[-1].any()
    with pytest.raises(ValueError, match="original saved grid resolution"):
        TerrainProtection.from_world(Grid(24, 12, 1000.0), str(tmp_path), [op])
    with pytest.raises(ValueError, match="planet radius"):
        TerrainProtection.from_world(Grid(12, 6, 2000.0), str(tmp_path), [op])
    with pytest.raises(ValueError, match="nonnegative lake identity"):
        build_keep_operation(str(tmp_path), "hydrology:lake:-1")
    np.savez_compressed(tmp_path / "world_data.npz",
                        elevation=np.full(shape, np.nan), land=land, lake_id=ids)
    with pytest.raises(ValueError, match="finite terrain"):
        build_keep_operation(str(tmp_path), "hydrology:lake:4")


def test_kept_lake_rebuild_solves_water_and_passes_existing_routing_audit(tmp_path):
    from tests.test_settled_water import one_cell_hollow, audit
    from world.hydrology import Hydrology
    from world.feature_keeps import build_keep_operation
    from world.terrain_protection import TerrainProtection
    cfg, grid, elevation, land = one_cell_hollow()
    wet = Hydrology(grid, cfg, elevation.copy(), land,
                    np.full(land.shape, 1000.), np.full(land.shape, 20.)).run()
    lake_id = int(wet.lake_id[3, 5])
    assert lake_id >= 0
    np.savez_compressed(tmp_path / "world_data.npz", elevation=wet.elev,
                        land=land, lake_id=wet.lake_id)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": cfg.radius_km}))
    (tmp_path / "world.json").write_text(json.dumps({"active_revision": "wet"}))
    op = build_keep_operation(str(tmp_path), f"hydrology:lake:{lake_id}")["operation"]
    constraint = TerrainProtection.from_world(grid, str(tmp_path), [op])
    altered = wet.elev.copy() + 200
    constraint.restore(altered)
    rebuilt = Hydrology(grid, cfg, altered, land,
                        np.full(land.shape, 1000.), np.full(land.shape, 20.),
                        terrain_protection=constraint).run()
    np.testing.assert_array_equal(rebuilt.elev[constraint.mask], wet.elev[constraint.mask])
    assert rebuilt.lake_id[3, 5] >= 0
    assert audit(rebuilt, land, cfg).status == "pass"
    dry = Hydrology(grid, cfg, altered.copy(), land,
                    np.zeros(land.shape), np.full(land.shape, 20.),
                    terrain_protection=constraint).run()
    np.testing.assert_array_equal(dry.elev[constraint.mask], wet.elev[constraint.mask])
    assert not dry.water[3, 5]  # Keep does not inject water or override the solver.
    assert audit(dry, land, cfg).status == "pass"
