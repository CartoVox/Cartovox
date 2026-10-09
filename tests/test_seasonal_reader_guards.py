"""Damaged seasons must neither take down the catalog nor invent climate."""

import hashlib
import os

import numpy as np
import pytest
from PIL import Image

from tests.test_dynamic_maps import _saved_world
from world import hazard_maps, koppen
from world.dynamic_map_controls import dynamic_map_spec, seasonal_source_issue
from world.dynamic_maps import render_dynamic_map
from world.map_catalog import build_map_catalog
from world.seasonal_inputs import validate_seasonal_fields
from world.upsample import render_scaled_source


def rewrite(root, name, value):
    path = root / "world_data.npz"
    with np.load(path, allow_pickle=False) as data:
        fields = {key: data[key] for key in data.files}
    if value is None:
        fields.pop(name)
    else:
        fields[name] = value
    np.savez_compressed(path, **fields)


@pytest.mark.parametrize("bad", [
    np.array(1.), np.ones(6), np.empty((0, 12)), np.ones((5, 12)),
    np.ones((1, 6, 12)), np.full((6, 12), np.nan),
    np.full((6, 12), np.inf), np.full((6, 12), "warm"),
    np.ones((6, 12), dtype=complex), np.ones((6, 12), dtype=bool), None,
], ids=["scalar", "vector", "empty", "mismatched", "3d", "nan", "inf",
        "text", "complex", "boolean", "missing"])
def test_bad_season_is_local_to_dependent_views(tmp_path, bad):
    _saved_world(str(tmp_path))
    rewrite(tmp_path, "season_midwinter_temperature", bad)
    archive = tmp_path / "world_data.npz"
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    rows = {row["id"]: row for row in build_map_catalog("legacy", str(tmp_path))["views"]}
    assert rows["temperature"]["available"]
    assert rows["bedrock"]["dynamic"]
    for view in ("koppen", "snow_depth", "snow_season", "monsoon",
                 "agricultural_calendar"):
        row = rows[view]
        assert not row["available"]
        assert not row["resolution"]["selector"]
        assert "season_" in row["contract"]["availability"]["message"]
        assert row["contract"]["availability"]["reason"] == (
            "required_saved_fields_missing" if bad is None
            else "required_saved_fields_invalid")
        with pytest.raises(ValueError, match="Saved seasonal"):
            render_dynamic_map(str(tmp_path), view)
        with pytest.raises(ValueError, match="Saved seasonal"):
            render_scaled_source(str(tmp_path), view, 2)
    for reader in (koppen.classify_saved_world, hazard_maps.snow, hazard_maps.monsoon):
        with pytest.raises(ValueError, match="seasonal|missing"):
            reader(str(tmp_path))
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


def test_existing_picture_survives_but_redraw_is_not_advertised(tmp_path):
    _saved_world(str(tmp_path))
    filename = "__dynamic_koppen.png"
    Image.new("RGB", (24, 12), "blue").save(tmp_path / filename)
    rewrite(tmp_path, "season_spring_temperature", np.array(7.))
    row = next(row for row in build_map_catalog("legacy", str(tmp_path))["views"]
               if row["id"] == "koppen")
    assert row["available"]
    assert filename in row["url"]
    assert "dynamic" not in row
    assert row["resolution"]["mode"] == "original_only"
    assert row["resolution"]["reason"] == "required_saved_fields_invalid"
    assert row["source_issue"]


def test_damage_and_repair_invalidate_metadata_even_when_mtime_restored(tmp_path):
    _saved_world(str(tmp_path))
    root = str(tmp_path)
    assert dynamic_map_spec(root, "koppen")
    path = tmp_path / "world_data.npz"
    stamp = path.stat()
    rewrite(tmp_path, "season_spring_temperature", np.full((6, 12), np.nan))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert dynamic_map_spec(root, "koppen") is None
    rewrite(tmp_path, "season_spring_temperature", np.full((6, 12), 15., dtype=np.float16))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert dynamic_map_spec(root, "koppen")


@pytest.mark.parametrize("shape", [(12, 24), (6, 12), (5, 11)])
def test_consistent_legacy_resolutions_remain_supported(tmp_path, shape):
    _saved_world(str(tmp_path))
    path = tmp_path / "world_data.npz"
    with np.load(path) as data:
        fields = {name: data[name] for name in data.files}
    for name in fields:
        if name.startswith("season_"):
            fields[name] = np.full(shape, fields[name].flat[0], dtype=np.float16)
    np.savez_compressed(path, **fields)
    validate_seasonal_fields(fields, koppen.REQUIRED_FIELDS)
    assert dynamic_map_spec(str(tmp_path), "koppen")
    assert koppen.classify_saved_world(str(tmp_path)).shape == (12, 24)
    assert render_dynamic_map(str(tmp_path), "koppen")[:8] == b"\x89PNG\r\n\x1a\n"
    if shape == (5, 11):
        assert seasonal_source_issue(str(tmp_path), "monsoon") is None
        row = next(row for row in build_map_catalog("legacy", str(tmp_path))["views"]
                   if row["id"] == "monsoon")
        assert row["available"] and row["resolution"]["selector"]
        assert hazard_maps.monsoon(str(tmp_path))["classes"].shape == (12, 24)


def test_optional_rain_damage_is_not_used_or_confused_with_absence(tmp_path):
    from world.uv_exposure import uv_saved_world
    from world.vegetation_types import classify_saved_world
    _saved_world(str(tmp_path))
    rewrite(tmp_path, "season_spring_precip_raw", np.full((6, 12), np.nan))
    for view in ("vegetation_types", "uv_exposure", "water_security"):
        assert seasonal_source_issue(str(tmp_path), view)
        assert dynamic_map_spec(str(tmp_path), view) is None
    assert dynamic_map_spec(str(tmp_path), "temperature")
    for reader in (uv_saved_world, classify_saved_world):
        with pytest.raises(ValueError, match="season_spring_precip_raw"):
            reader(str(tmp_path))
    # The pre-existing annual-only interpretation remains allowed when the
    # optional four-frame group was not saved; no seasonal arrays are created.
    rewrite(tmp_path, "season_spring_precip_raw", None)
    assert seasonal_source_issue(str(tmp_path), "vegetation_types") is None
    assert seasonal_source_issue(str(tmp_path), "uv_exposure") is None


def test_bad_wind_does_not_disable_temperature_and_rain_interpretations(tmp_path):
    _saved_world(str(tmp_path))
    rewrite(tmp_path, "season_spring_wind_u", np.empty((0, 12)))
    assert dynamic_map_spec(str(tmp_path), "koppen")
    assert dynamic_map_spec(str(tmp_path), "snow_depth")
    assert dynamic_map_spec(str(tmp_path), "monsoon") is None


def test_http_catalog_survives_and_bad_draws_return_actionable_errors(tmp_path, monkeypatch):
    import studio
    from tests.test_scaled_map_api import _handler
    root = tmp_path / "world_test"
    root.mkdir()
    _saved_world(str(root))
    monkeypatch.setattr("world.paths.worlds_root", lambda: tmp_path)
    monkeypatch.setattr(studio.StudioHandler, "_trusted_host", lambda self: True)
    warm = _handler("/api/worlds/world_test/dynamic-map?view=koppen")
    warm.do_GET()
    assert not warm.json_responses
    assert warm.byte_responses or warm.file_responses
    rewrite(root, "season_midwinter_temperature", np.array(2.))
    catalog = _handler("/api/worlds/world_test/maps")
    catalog.do_GET()
    assert catalog.json_responses[-1][1] == 200
    for route, status in (("dynamic-map?view=koppen", 400),
                          ("scaled-map?view=koppen&scale=2", 422)):
        request = _handler("/api/worlds/world_test/" + route)
        request.do_GET()
        body, actual = request.json_responses[-1]
        assert actual == status
        assert "season_midwinter_temperature" in str(body)
        assert not request.byte_responses and not request.file_responses


def test_wet_annual_without_seasonal_pattern_is_unavailable_and_repairable(tmp_path):
    _saved_world(str(tmp_path))
    for season in koppen.SEASONS:
        rewrite(tmp_path, f"season_{season}_precip_raw", np.zeros((6, 12)))
    Image.new("RGB", (24, 12), "blue").save(tmp_path / "__dynamic_koppen.png")
    rows = {row["id"]: row for row in build_map_catalog("legacy", str(tmp_path))["views"]}
    assert rows["temperature"]["available"]
    assert rows["koppen"]["available"]  # its durable picture survives
    for view in ("koppen", "snow_depth", "snow_season", "monsoon",
                 "storm_climate", "agricultural_calendar"):
        assert "no rainfall pattern" in rows[view]["source_issue"]
        assert not rows[view]["resolution"]["selector"]
        assert "dynamic" not in rows[view]
        with pytest.raises(ValueError, match="no rainfall pattern"):
            render_dynamic_map(str(tmp_path), view)
    for reader in (koppen.classify_saved_world, hazard_maps.snow, hazard_maps.monsoon):
        with pytest.raises(ValueError, match="no rainfall pattern"):
            reader(str(tmp_path))
    # Repair is noticed without restarting the process or editing the annual total.
    rewrite(tmp_path, "season_spring_precip_raw", np.ones((6, 12)))
    assert dynamic_map_spec(str(tmp_path), "koppen")
    assert dynamic_map_spec(str(tmp_path), "monsoon")


def test_dry_annual_with_zero_seasons_stays_available(tmp_path):
    _saved_world(str(tmp_path))
    for season in koppen.SEASONS:
        rewrite(tmp_path, f"season_{season}_precip_raw", np.zeros((6, 12)))
    rewrite(tmp_path, "precip_annual", np.zeros((12, 24)))
    assert seasonal_source_issue(str(tmp_path), "koppen") is None
    assert dynamic_map_spec(str(tmp_path), "koppen")
