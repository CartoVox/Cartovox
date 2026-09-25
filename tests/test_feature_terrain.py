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


def test_only_a_river_valley_can_be_kept_as_terrain(tmp_path):
    _world(tmp_path)
    with pytest.raises(ValueError, match="river's valley"):
        build_feature_terrain_operation(str(tmp_path), "hydrology:lake:4", "keep",
                                        expected_revision="rev_test")
