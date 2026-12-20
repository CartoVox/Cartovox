"""Authoritative, read-only terrain sculpt preview contracts."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world.manifest import ensure_manifest, update_manifest
from world.override import apply_elevation_nudges
from world.sculpt_preview import (
    MAX_PREVIEW_OPERATIONS, calculate_delta, pending_digest, preview_world)


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "world_preview"
    world.mkdir()
    height, width = 48, 96
    latitude = np.linspace(90, -90, height, endpoint=False)[:, None]
    longitude = np.linspace(-180, 180, width, endpoint=False)[None, :]
    elevation = (420 * np.sin(np.deg2rad(longitude * 1.7))
                 + 260 * np.cos(np.deg2rad(latitude * 2.2))).astype(np.float32)
    np.savez_compressed(world / "world_data.npz", elevation=elevation,
                        land=elevation >= 0)
    (world / "world_config.json").write_text(
        json.dumps({"radius_km": 6100.0, "seed": 42}), encoding="utf-8")
    ensure_manifest(str(world), world_id=world.name, seed=42,
                    resolved_config={"radius_km": 6100.0})
    update_manifest(str(world), {"active_revision": "r0003"})
    return world


def _operations():
    return [
        {"lat": 8.0, "lon": 176.0, "radius_km": 310,
         "delta_m": 1250, "mode": "delta"},
        {"lat": 8.0, "lon": 179.0, "radius_km": 260,
         "delta_m": -800, "aspect": 2.4, "bearing_deg": 75,
         "mode": "basin", "strength": 0.84},
        {"lat": -18.0, "lon": -40.0, "radius_km": 220,
         "mode": "flatten", "target_m": 120, "strength": 0.65},
        {"lat": 30.0, "lon": 25.0, "radius_km": 180,
         "mode": "smooth", "strength": 0.7},
        {"lat": 45.0, "lon": 90.0, "radius_km": 160,
         "delta_m": 420, "mode": "roughen", "strength": 0.72,
         "detail_seed": 91},
    ]


def _fingerprints(folder: Path):
    result = {}
    for path in sorted(folder.iterdir()):
        if path.is_file():
            result[path.name] = (
                hashlib.sha256(path.read_bytes()).hexdigest(),
                path.stat().st_mtime_ns,
            )
    return result


def test_preview_delta_is_the_authoritative_sculpt_result(tmp_path):
    world = _world(tmp_path)
    grid, elevation, delta = calculate_delta(str(world), _operations())
    authoritative = apply_elevation_nudges(grid, elevation, _operations())
    np.testing.assert_array_equal(delta, authoritative - elevation)


def test_overlapping_and_non_delta_operations_keep_exact_order(tmp_path):
    world = _world(tmp_path)
    operations = _operations()
    grid, elevation, ordered = calculate_delta(str(world), operations)
    _grid, _base, reversed_delta = calculate_delta(
        str(world), list(reversed(operations)))
    assert not np.array_equal(ordered, reversed_delta)
    np.testing.assert_array_equal(
        ordered,
        apply_elevation_nudges(grid, elevation, operations) - elevation)


def test_shaped_island_is_deterministic_and_differs_from_a_round_brush(tmp_path):
    world = _world(tmp_path)
    base = {"lat": -8.0, "lon": 32.0, "radius_km": 260,
            "delta_m": 2200, "mode": "island"}
    shaped = {**base, "aspect": 2.75, "bearing_deg": 60,
              "irregularity": 0.7}
    _grid, _elevation, round_delta = calculate_delta(str(world), [base])
    _grid, _elevation, shaped_delta = calculate_delta(str(world), [shaped])
    _grid, _elevation, repeated = calculate_delta(str(world), [shaped])
    assert not np.array_equal(round_delta, shaped_delta)
    np.testing.assert_array_equal(shaped_delta, repeated)
    assert np.count_nonzero(np.abs(shaped_delta) > 0.05) > np.count_nonzero(
        np.abs(round_delta) > 0.05)


def test_island_mode_reliably_crosses_sea_level_from_deep_water(tmp_path):
    world = _world(tmp_path)
    grid, elevation, _delta = calculate_delta(str(world), [])
    deepest_y, deepest_x = np.unravel_index(
        np.argmin(elevation), elevation.shape)
    operation = {"lat": float(grid.lat_deg[deepest_y]),
                 "lon": float(grid.lon_deg[deepest_x]), "radius_km": 220,
                 "delta_m": 1600, "mode": "island", "aspect": 1.8,
                 "bearing_deg": 25, "irregularity": 0.5}
    grid, elevation, delta = calculate_delta(str(world), [operation])
    result = elevation + delta
    nearest_y = int(np.argmin(np.abs(grid.lat_deg - operation["lat"])))
    nearest_x = int(np.argmin(np.abs(grid.lon_deg - operation["lon"])))
    assert elevation[nearest_y, nearest_x] < 0
    assert result[nearest_y, nearest_x] > 1200
    response = preview_world(str(world), world.name, [operation])
    assert response["summary"]["sea_to_land_cells"] > 0


def test_response_measures_delta_and_returns_change_and_result_maps(tmp_path):
    world = _world(tmp_path)
    response = preview_world(
        str(world), world.name, _operations(), expected_revision="r0003")
    assert response["world_id"] == world.name
    assert response["active_revision"] == "r0003"
    assert response["pending_digest"] == pending_digest(_operations())
    assert response["terrain_only"] is True
    assert response["schema_version"] == 2
    assert "dependent world systems" in response["statement"]
    summary = response["summary"]
    assert summary["affected_area_km2"] > 0
    assert summary["minimum_change_m"] < 0 < summary["maximum_change_m"]
    assert summary["raised_cells"] > 0
    assert summary["lowered_cells"] > 0
    encoded = response["overlay"].split(",", 1)[1]
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
        assert image.mode == "RGBA"
        assert image.size == (96, 48)
        assert np.asarray(image)[..., 3].max() > 0
    terrain_encoded = response["terrain_preview"].split(",", 1)[1]
    with Image.open(io.BytesIO(base64.b64decode(terrain_encoded))) as image:
        assert image.mode == "RGB"
        assert image.size == (96, 48)
        pixels = np.asarray(image)
        assert pixels.std() > 0


def test_polar_sculpt_preview_uses_the_same_two_disks_as_the_map(tmp_path):
    world = _world(tmp_path)
    operation = {"lat": 86, "lon": 30, "radius_km": 500,
                 "delta_m": 1600, "mode": "delta"}
    result = preview_world(str(world), world.name, [operation],
                           expected_revision="r0003", projection="gott")
    assert result["projection"] == "gott"
    assert result["summary"]["affected_cells"] > 0
    for field in ("overlay", "terrain_preview"):
        with Image.open(io.BytesIO(base64.b64decode(
                result[field].split(",", 1)[1]))) as image:
            assert image.mode == "RGBA"
            assert image.size == (result["overlay_width"], result["overlay_height"])
            pixels = np.asarray(image)
            assert pixels[0, 0, 3] == 0  # sky outside both hemispheres
            assert pixels[image.height // 2, image.width // 4, 3] > 0
    with pytest.raises(ValueError, match="projection"):
        preview_world(str(world), world.name, [], projection="unknown")


def test_preview_does_not_write_or_touch_any_world_file(tmp_path):
    world = _world(tmp_path)
    before = _fingerprints(world)
    preview_world(str(world), world.name, _operations(),
                  expected_revision="r0003")
    assert _fingerprints(world) == before


def test_stale_revision_and_unbounded_batches_are_rejected(tmp_path):
    world = _world(tmp_path)
    with pytest.raises(RuntimeError, match="active revision changed"):
        preview_world(str(world), world.name, _operations(),
                      expected_revision="r0002")
    with pytest.raises(ValueError, match="limited"):
        preview_world(
            str(world), world.name,
            [{"lat": 0, "lon": 0}] * (MAX_PREVIEW_OPERATIONS + 1))


def test_story_pins_are_not_part_of_the_terrain_preview_contract(tmp_path):
    world = _world(tmp_path)
    response = preview_world(str(world), world.name, [],
                             expected_revision="r0003")
    assert response["operation_count"] == 0
    assert response["summary"]["affected_cells"] == 0


def test_a_cave_region_uses_its_execution_operation_in_the_preview(tmp_path):
    world = _world(tmp_path)
    regions = [{
        "id": "edit_region_cave", "shape": "circle", "lat": 8.79,
        "lon": -5.49, "radius_km": 250, "text": "cave system",
        "name": "Lantern Caves",
    }]
    identity = {"elevation_nudges": [], "region_briefs": regions}
    response = preview_world(
        str(world), world.name, [], expected_revision="r0003",
        region_briefs=regions)
    assert response["pending_digest"] == pending_digest(identity)
    assert response["operation_count"] == 1
    assert response["summary"]["affected_cells"] > 0


def test_a_prose_only_region_truthfully_previews_no_terrain_change(tmp_path):
    world = _world(tmp_path)
    regions = [{
        "id": "edit_region_meeting", "shape": "circle", "lat": 0,
        "lon": 0, "radius_km": 100, "text": "ancient meeting place",
    }]
    response = preview_world(
        str(world), world.name, [], expected_revision="r0003",
        region_briefs=regions)
    assert response["operation_count"] == 0
    assert response["summary"]["affected_cells"] == 0


def test_first_rebuild_picture_draws_only_the_pending_brush(tmp_path):
    from world.sculpt_preview import brush_picture

    world = _world(tmp_path)
    old = dict(_operations()[0], id="old", radius_km=800)
    new = dict(old, id="new", lon=40, lat=15)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [old]}))

    def picture(*ops, append=False):
        return brush_picture(str(world), {"elevation_nudges": list(ops)}, append, "equirectangular")

    expected = preview_world(str(world), world.name, [new])["terrain_preview"]
    pixels = np.asarray(Image.open(io.BytesIO(base64.b64decode(expected.split(",")[1]))))
    np.testing.assert_array_equal(np.asarray(picture(new, append=True)), pixels)
    np.testing.assert_array_equal(np.asarray(picture(old, new)), pixels)
    assert picture(new) is None
    assert picture(old) is None
    assert picture(dict(old, delta_m=50), new) is None


def test_worker_startup_cleans_the_brush_even_if_the_child_exits(tmp_path):
    from unittest.mock import Mock
    from world.world_update_job_runners import ResimulateSpec, show_brush

    world = _world(tmp_path)
    overrides = {"elevation_nudges": [dict(_operations()[0], radius_km=800)]}
    spec = ResimulateSpec(world.name, str(world), 42, "balanced", overrides, "append", local=True)
    handle = Mock()
    with pytest.raises(RuntimeError, match="worker failed"):
        with show_brush(handle, spec):
            frame = handle.update.call_args.kwargs["live_preview"]
            assert frame["provisional"] and frame["file"] == "previews/rebuild-brush.png"
            assert (world / frame["file"]).read_bytes().startswith(b"\x89PNG")
            raise RuntimeError("worker failed")
    assert not (world / frame["file"]).exists()
