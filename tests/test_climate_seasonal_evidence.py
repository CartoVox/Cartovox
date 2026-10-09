"""Saved seasonal readings must keep their grid, annual anchor and evidence."""
import json

import numpy as np
import pytest

from tests.test_dynamic_maps import _saved_world
from tests.test_seasonal_reader_guards import rewrite
from world import climate_lab as lab
from world.decision_maps import SEASONS, season_weights_for
from world.hazard_maps import _season_rates


@pytest.mark.parametrize("shape", [(12, 24), (6, 12), (5, 11), (17, 29), (1, 1)])
def test_supported_grid_shapes_keep_rain_and_point_measurements(tmp_path, shape):
    _saved_world(str(tmp_path))
    for i, s in enumerate(SEASONS):
        rewrite(tmp_path, f"season_{s}_precip_raw", np.full(shape, i + 1.))
        rewrite(tmp_path, f"season_{s}_temperature", np.full(shape, 15.))
    # Far corner is wet: cropping a noninteger grid used to discard it.
    rain = np.full((12, 24), 100.)
    rain[-1, -1] = 1700.
    rewrite(tmp_path, "precip_annual", rain)
    out = lab.seasonal_frames(str(tmp_path), "precip_raw", at={"lat": -89., "lon": 179.})
    assert out["available"] and out["unit"] == "mm/year"
    assert out["evidence"]["frame_grid_shape"] == list(shape)
    assert out["evidence"]["native_point_cell"] == [11, 23]
    weights = season_weights_for(str(tmp_path))
    assert np.dot(weights, [p["value"] for p in out["at_point"]]) == pytest.approx(1700., abs=.001)
    if shape != (6, 12):
        assert "half" not in out["resolution_note"]


def test_point_rain_agrees_with_native_hazard_samples(tmp_path):
    _saved_world(str(tmp_path))
    rng = np.random.default_rng(120)
    for s in SEASONS:
        rewrite(tmp_path, f"season_{s}_precip_raw", rng.uniform(.01, 4., (5, 11)))
    with np.load(tmp_path / "world_data.npz") as data:
        fields = dict(data)
    _, rates, _ = _season_rates(fields, str(tmp_path), (12, 24))
    for lat, lon in [(80., 179.), (-80., -179.), (0., 0.)]:
        out = lab.seasonal_frames(str(tmp_path), "precip_raw", at={"lat": lat, "lon": lon})
        row, col = lab._grid_position(lat, lon, (12, 24))
        np.testing.assert_allclose([p["value"] for p in out["at_point"]], rates[:, row, col], atol=.00051)


def test_global_mean_is_area_weighted_and_not_missing_data_filtered(tmp_path):
    _saved_world(str(tmp_path))
    values = np.zeros((4, 8)); values[0] = values[-1] = 100.
    for s in SEASONS:
        rewrite(tmp_path, f"season_{s}_temperature", values)
    out = lab.seasonal_frames(str(tmp_path))
    # Equal angular polar bands hold 1-cos(45 degrees) of the sphere.
    assert out["frames"][0]["mean"] == pytest.approx(100 * (1 - np.sqrt(.5)), abs=.001)
    rewrite(tmp_path, "season_spring_temperature", np.full((4, 8), np.nan))
    with pytest.raises(ValueError, match="finite real"):
        lab.seasonal_frames(str(tmp_path))


def test_partial_year_is_not_presented_as_complete(tmp_path):
    _saved_world(str(tmp_path))
    rewrite(tmp_path, "season_spring_temperature", None)
    out = lab.seasonal_frames(str(tmp_path))
    assert out["available"] is False
    assert out["missing_fields"] == ["season_spring_temperature"]
    assert lab.seasonal_frames(str(tmp_path), "precip_raw")["available"]


def test_source_mutation_cannot_attach_new_revision_to_old_reading(tmp_path, monkeypatch):
    from world import measurements
    _saved_world(str(tmp_path))
    (tmp_path / "world_config.json").write_text("{}")
    initial = lab.seasonal_frames(str(tmp_path))["evidence"]["source_revision"]
    original = measurements.area_mean
    def changing(*args, **kwargs):
        path = tmp_path / "world_config.json"
        config = json.loads(path.read_text()); config["year_length_days"] = 400.
        path.write_text(json.dumps(config))
        return original(*args, **kwargs)
    monkeypatch.setattr(measurements, "area_mean", changing)
    with pytest.raises(ValueError, match="changed while reading"):
        lab.seasonal_frames(str(tmp_path))
    monkeypatch.setattr(measurements, "area_mean", original)
    assert lab.seasonal_frames(str(tmp_path))["evidence"]["source_revision"] != initial


@pytest.mark.parametrize("at", [{"lat": 91., "lon": 0.}, {"lat": 0., "lon": np.inf}])
def test_invalid_point_is_not_silently_moved(at, tmp_path):
    _saved_world(str(tmp_path))
    with pytest.raises(ValueError, match="coordinates"):
        lab.seasonal_frames(str(tmp_path), at=at)


@pytest.mark.parametrize("damage, status", [("nan", 400), ("annual_shape", 400), ("missing", 200)])
def test_http_invalid_or_incomplete_seasons_return_local_explanation(tmp_path, monkeypatch, damage, status):
    import studio
    from tests.test_scaled_map_api import _handler
    root = tmp_path / "world_test"; root.mkdir()
    _saved_world(str(root))
    if damage == "nan":
        rewrite(root, "season_spring_precip_raw", np.full((6, 12), np.nan))
    elif damage == "annual_shape":
        rewrite(root, "precip_annual", np.ones((3, 6)))
    else:
        rewrite(root, "season_spring_precip_raw", None)
    monkeypatch.setattr("world.paths.worlds_root", lambda: tmp_path)
    monkeypatch.setattr(studio.StudioHandler, "_trusted_host", lambda self: True)
    request = _handler("/api/worlds/world_test/climate-seasons?layer=precip_raw")
    request.do_GET()
    body, actual = request.json_responses[-1]
    assert actual == status
    if damage == "missing":
        assert not body["available"] and body["missing_fields"]
    else:
        assert body["error"]
