"""Durable identities and compatibility for feature-aware author edits."""

from __future__ import annotations

import json

import numpy as np

from world.edit_schema import (
    SCHEMA_VERSION,
    enabled_operations,
    flatten_operations,
    normalise_operation,
    normalise_overrides,
)
from world.cell_inspector import inspect_world_cell
from world.override import (
    _merge_overrides,
    _resolve_override_submission,
    apply_elevation_nudges,
    get_world_overrides,
    save_world_overrides,
)
from world.sphere import Grid


def test_legacy_operations_gain_stable_identity_without_changing_meaning():
    source = {
        "elevation_nudges": [{
            "lat": 12.5, "lon": -40.25, "radius_km": 200,
            "mode": "island", "delta_m": 1800,
        }],
        "custom_pois": [],
        "future_key": {"keep": True},
    }
    first = normalise_overrides(source)
    second = normalise_overrides(source)
    operation = first["elevation_nudges"][0]
    assert first == second
    assert first["schema_version"] == SCHEMA_VERSION
    assert first["future_key"] == {"keep": True}
    assert operation["id"].startswith("edit_legacy_")
    assert operation["enabled"] is True
    assert operation["domain"] == "terrain"
    assert operation["action"] == "reshape"
    assert operation["geometry"] == {
        "type": "Point", "coordinates": [-40.25, 12.5]}
    assert operation["mode"] == "island"
    assert operation["delta_m"] == 1800


def test_authored_identity_is_preserved_and_disabled_edits_are_filterable():
    operation = normalise_operation("elevation_nudges", {
        "id": "edit_authored_1234", "lat": 1, "lon": 2,
        "mode": "delta", "delta_m": 500, "enabled": False,
    })
    assert operation["id"] == "edit_authored_1234"
    assert enabled_operations([operation]) == []
    assert enabled_operations([{**operation, "enabled": True}])[0]["id"] \
        == "edit_authored_1234"


def test_merge_appends_records_and_preserves_unknown_legacy_keys():
    stored = {
        "elevation_nudges": [{
            "id": "edit_existing_1234", "lat": 0, "lon": 0,
            "mode": "delta", "delta_m": 100,
        }],
        "custom_pois": [],
        "custom_realms": [{"name": "Vantis"}],
    }
    incoming = {"custom_pois": [{
        "id": "edit_new_pin_1234", "lat": 4, "lon": 5,
        "name": "The Gate",
    }]}
    merged = _merge_overrides(stored, incoming)
    assert merged["custom_realms"] == [{"name": "Vantis"}]
    assert [row["id"] for row in merged["elevation_nudges"]] == [
        "edit_existing_1234"]
    assert [row["id"] for row in merged["custom_pois"]] == [
        "edit_new_pin_1234"]


def test_revision_checked_replacement_does_not_reappend_stored_edits(tmp_path):
    save_world_overrides(str(tmp_path), {
        "elevation_nudges": [{
            "id": "edit_old_peak_1234", "lat": 0, "lon": 0,
            "mode": "delta", "delta_m": 100,
        }],
        "custom_pois": [],
    })
    replacement = _resolve_override_submission(str(tmp_path), {
        "elevation_nudges": [],
        "custom_pois": [{
            "id": "edit_kept_pin_1234", "lat": 4, "lon": 5,
            "name": "The Gate", "enabled": False,
        }],
        "future_key": {"preserved": True},
    }, merge_existing=False)
    assert replacement["elevation_nudges"] == []
    assert replacement["custom_pois"][0]["id"] == "edit_kept_pin_1234"
    assert replacement["custom_pois"][0]["enabled"] is False
    assert replacement["future_key"] == {"preserved": True}


def test_disabled_terrain_operation_does_not_change_elevation():
    grid = Grid(24, 12, 6100.0)
    elevation = np.zeros((grid.h, grid.w), dtype=float)
    disabled = [{
        "id": "edit_disabled_1234", "enabled": False,
        "lat": 0, "lon": 0, "radius_km": 500,
        "mode": "delta", "delta_m": 1800,
    }]
    np.testing.assert_array_equal(
        apply_elevation_nudges(grid, elevation, disabled), elevation)


def test_saved_overrides_round_trip_as_schema_two(tmp_path):
    save_world_overrides(str(tmp_path), {
        "elevation_nudges": [{
            "lat": 0, "lon": 0, "radius_km": 100,
            "mode": "delta", "delta_m": 300,
        }],
        "custom_pois": [],
    })
    raw = json.loads((tmp_path / "overrides.json").read_text())
    loaded = get_world_overrides(str(tmp_path))
    assert raw == loaded
    assert raw["schema_version"] == SCHEMA_VERSION
    assert len(flatten_operations(loaded)) == 1


def test_feature_removals_are_durable_named_operations():
    normalised = normalise_overrides({
        "feature_removals": [{
            "id": "edit_remove_river_1234",
            "domain": "hydrology", "feature_type": "river",
            "feature_id": "hydrology:river:9", "lat": 2, "lon": 3,
        }],
    })
    operation = normalised["feature_removals"][0]
    assert operation["action"] == "remove"
    assert operation["domain"] == "hydrology"
    assert operation["geometry"]["coordinates"] == [3.0, 2.0]
    assert [row["bucket"] for row in flatten_operations(normalised)] == [
        "feature_removals"]


def test_cell_query_returns_typed_editor_targets_with_geographic_anchor(tmp_path):
    shape = (4, 8)
    river = np.zeros(shape, dtype=bool)
    river[2, 4] = True
    lake = np.zeros(shape, dtype=bool)
    lake[2, 4] = True
    lake_id = np.full(shape, -1, dtype=np.int16)
    lake_id[2, 4] = 3
    basin = np.zeros(shape, dtype=np.int16)
    basin[2, 4] = 9
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=np.full(shape, 120.0, dtype=np.float32),
        land=np.ones(shape, dtype=bool),
        biome_id=np.full(shape, 12, dtype=np.int16),
        is_river=river, lake=lake, lake_id=lake_id,
        drainage_basin_id=basin,
    )
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{
            "row": 2, "col": 4, "kind": "maritime / archipelagic",
        }],
        "names": {"cities": {"C1": "Namar"}},
    }))
    result = inspect_world_cell(str(tmp_path), 0.0, 0.0)
    by_type = {row["type"]: row for row in result["editable_features"]}
    assert by_type["settlement"]["id"] == "civilization:settlement:C1"
    assert by_type["settlement"]["name"] == "Namar"
    assert by_type["settlement"]["actions"] == [
        "select", "rename", "remove", "reshape", "keep"]
    assert by_type["settlement"]["name_entity_id"] == "cities:C1"
    assert by_type["river"]["id"] == "hydrology:river:9"
    assert by_type["lake"]["id"] == "hydrology:lake:3"
    assert by_type["biome"]["domain"] == "ecology"
    assert "remove" in by_type["river"]["actions"]
    assert "remove" in by_type["lake"]["actions"]
    assert "reshape" in by_type["river"]["actions"]
    why_targets = {
        target["id"]: target for target in result["why_here"]["targets"]}
    assert {"settlement", "biome", "rainfall"} <= set(why_targets)
    assert why_targets["settlement"]["subject"] == "Namar"
    assert result["why_here"]["preferred_target"] == "settlement"
    assert "reshape" in by_type["lake"]["actions"]
    assert "remove" not in by_type["biome"]["actions"]
    dry_land = inspect_world_cell(str(tmp_path), 22.5, -157.5)
    dry_biome = next(row for row in dry_land["editable_features"]
                     if row["type"] == "biome")
    assert "remove" in dry_biome["actions"]
    assert "reshape" in dry_biome["actions"]
    assert by_type["land"]["anchor"] == {
        "latitude": -22.5, "longitude": 22.5, "row": 2, "column": 4}


def test_cell_query_exposes_physical_island_and_mountain_actions(tmp_path):
    shape = (6, 12)
    land = np.zeros(shape, dtype=bool)
    land[2:4, 2:4] = True
    regions = np.full(shape, -1, dtype=np.int16)
    regions[land] = 0
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=np.where(land, 1600.0, -800.0).astype(np.float32),
        land=land, physiographic_region=regions,
        biome_id=np.where(land, 5, -1).astype(np.int16),
    )
    (tmp_path / "physiography.json").write_text(json.dumps({
        "regions": [{
            "id": "phys_0000", "name": "Needle Crown",
            "label": "mountain island", "landform": "mountains",
            "landmass_km2": 12000, "area_km2": 12000,
        }],
    }))
    result = inspect_world_cell(str(tmp_path), 15.0, -105.0)
    by_type = {row["type"]: row for row in result["editable_features"]}
    assert by_type["island"]["actions"] == ["select", "remove", "reshape"]
    assert by_type["mountains"]["actions"] == [
        "select", "reshape", "remove"]
    assert result["natural_region"]["landmass_km2"] == 12000.0
