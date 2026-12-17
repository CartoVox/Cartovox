"""The five weather-loop layers read saved fields. They do not invent a year."""
import os

import numpy as np

from world import weather_year as wy
from world.climate import CD, OVERTURNING_STRESS_N_M2, OVERTURNING_SV, RHO_AIR
from world.loop_layers import has_moisture
from world.satellite_clouds import _humidity, layer_cover, raining_cover
from test_weather_year import SEASONS, build_world

OLDER = ("rain", "temperature", "pressure", "wind", "storm", "tide", "itcz")


def _rewrite(directory, **extra):
    path = os.path.join(directory, "world_data.npz")
    with np.load(path) as data:
        fields = {key: np.asarray(data[key]) for key in data.files}
    fields.update(extra)
    np.savez_compressed(path, **fields)
    return path


def _half(directory):
    with np.load(os.path.join(directory, "world_data.npz")) as data:
        return np.asarray(data["season_midwinter_temperature"]).shape


def test_the_five_layers_are_registered_ahead_of_the_diagnostics():
    ids = list(wy.LAYERS)
    assert ["humidity", "snowpack", "sea_temperature", "cloud_cover", "overturning"] == [
        key for key in ids if key in
        {"humidity", "snowpack", "sea_temperature", "cloud_cover", "overturning"}]
    assert ids.index("overturning") < ids.index("hydrography")
    for key in ("humidity", "snowpack", "sea_temperature", "cloud_cover", "overturning"):
        assert key in wy.RAMPS


def test_a_world_without_moisture_or_snow_does_not_invent_them(tmp_path):
    build_world(str(tmp_path))
    year = wy.load_year(str(tmp_path))
    index = {row["id"]: row for row in wy.year_index(str(tmp_path))["layers"]}
    assert index["humidity"]["available"] is False
    assert index["snowpack"]["available"] is False
    assert index["sea_temperature"]["available"] is True
    assert index["cloud_cover"]["available"] is True
    assert index["overturning"]["available"] is True
    assert not np.isfinite(wy.scalar_field(year, "humidity", 0, 12)).any()
    assert not np.isfinite(wy.scalar_field(year, "snowpack", 0, 12)).any()
    # Cloud falls back to the rain rate, and it moves with the season.
    assert not np.allclose(wy.scalar_field(year, "cloud_cover", 0, 12),
                           wy.scalar_field(year, "cloud_cover", 6, 12))


def test_humidity_snow_sea_and_cloud_follow_the_saved_fields(tmp_path):
    directory = str(tmp_path)
    build_world(directory)
    half = _half(directory)
    with np.load(os.path.join(directory, "world_data.npz")) as data:
        full = np.asarray(data["elevation"]).shape
    moisture = np.full(half, 0.02, np.float32)
    extra = {"snowpack_mm": np.full(full, 80.0, np.float32),
             "sst_anomaly": np.full(full, -2.0, np.float32)}
    for name in SEASONS:
        extra[f"season_{name}_moisture_ocean"] = moisture
        extra[f"season_{name}_moisture_recycled"] = moisture
    _rewrite(directory, **extra)
    year = wy.load_year(directory)
    assert has_moisture(year)
    phase = wy.step_phase(0, 12)
    temperature = wy.blended_field(year, "temperature", phase)
    expected_humidity = _humidity(moisture.astype(np.float32) * 2.0, temperature) * 100.0
    np.testing.assert_allclose(wy.scalar_field(year, "humidity", 0, 12), expected_humidity, rtol=1e-5)
    snow = wy.scalar_field(year, "snowpack", 0, 12)
    assert np.allclose(snow[year.land], 80.0)
    assert not np.isfinite(snow[~year.land]).any()
    assert np.array_equal(snow, wy.scalar_field(year, "snowpack", 6, 12), equal_nan=True)
    sea = wy.scalar_field(year, "sea_temperature", 0, 12)
    np.testing.assert_allclose(sea[~year.land], temperature[~year.land])
    assert not np.isfinite(sea[year.land]).any()
    cover = layer_cover(expected_humidity / 100.0) * 100.0
    np.testing.assert_allclose(wy.scalar_field(year, "cloud_cover", 0, 12), cover, rtol=1e-5)
    reading = wy.layer_values(directory, "sea_temperature", 0, 12)
    quoted = [value for value in reading["anomaly"] if value is not None]
    assert quoted and all(value == -2.0 for value in quoted)
    assert reading["anomaly_unit"] == "C"


def test_cloud_without_moisture_follows_the_rain_rate(tmp_path):
    directory = str(tmp_path)
    build_world(directory)
    year = wy.load_year(directory)
    phase = wy.step_phase(0, 12)
    rain = np.maximum(wy.blended_field(year, "precip_raw", phase), 0.0) * year.rain_mm_day
    np.testing.assert_allclose(
        wy.scalar_field(year, "cloud_cover", 0, 12), raining_cover(rain) * 100.0, rtol=1e-5)


def test_the_overturning_limb_follows_the_saved_westerlies(tmp_path):
    directory = str(tmp_path)
    build_world(directory)
    half = _half(directory)
    wind = {f"season_{name}_wind_u": np.full(half, 8.0, np.float16) for name in SEASONS}
    wind.update({f"season_{name}_wind_v": np.zeros(half, np.float16) for name in SEASONS})
    _rewrite(directory, **wind)
    year = wy.load_year(directory)
    strength = OVERTURNING_SV * (RHO_AIR * CD * 8.0 * 8.0) / OVERTURNING_STRESS_N_M2
    assert abs(year.overturning_sv - strength) < 1e-6
    limb = wy.scalar_field(year, "overturning", 0, 12)
    assert np.array_equal(limb, wy.scalar_field(year, "overturning", 6, 12), equal_nan=True)
    band = (np.abs(year.latitude_deg) >= 20.0) & (np.abs(year.latitude_deg) <= 35.0)
    row = int(np.flatnonzero(band)[0])
    sea = int(np.flatnonzero(~year.land[row])[0])
    expected = float(np.sign(year.latitude_deg[row]) * strength)
    assert abs(float(limb[row, sea]) - expected) < 1e-3
    assert not np.isfinite(limb[year.land]).any()
    calm_dir = tmp_path / "calm"
    calm_dir.mkdir()
    build_world(str(calm_dir))
    _rewrite(str(calm_dir), **{f"season_{name}_wind_{axis}": np.zeros(half, np.float16)
                               for name in SEASONS for axis in ("u", "v")})
    calm_year = wy.load_year(str(calm_dir))
    assert abs(calm_year.overturning_sv) < 1e-9


def test_a_frame_does_not_open_the_archive_again(tmp_path, monkeypatch):
    directory = str(tmp_path)
    build_world(directory)
    year = wy.load_year(directory)

    def refuse_load(*_args, **_kwargs):
        raise AssertionError("a frame must use the year already loaded")

    monkeypatch.setattr(np, "load", refuse_load)
    for layer in ("humidity", "snowpack", "sea_temperature", "cloud_cover", "overturning"):
        wy.scalar_field(year, layer, 3, 12)
    wy.layer_values(directory, "sea_temperature", 3, 12)


def test_older_layers_and_the_archive_stay_put(tmp_path):
    plain = tmp_path / "plain"
    added = tmp_path / "added"
    plain.mkdir()
    added.mkdir()
    build_world(str(plain))
    build_world(str(added))
    half = _half(str(added))
    with np.load(added / "world_data.npz") as data:
        full = np.asarray(data["elevation"]).shape
    extra = {"snowpack_mm": np.full(full, 10.0, np.float32),
             "sst_anomaly": np.full(full, 1.0, np.float32)}
    for name in SEASONS:
        extra[f"season_{name}_moisture_ocean"] = np.full(half, 0.01, np.float32)
        extra[f"season_{name}_moisture_recycled"] = np.full(half, 0.01, np.float32)
    path = _rewrite(str(added), **extra)
    before = open(path, "rb").read()
    for layer in OLDER:
        assert wy.frame_png(str(plain), layer, 3, 12) == wy.frame_png(str(added), layer, 3, 12)
    for layer in ("sea_temperature", "cloud_cover", "humidity", "snowpack", "overturning"):
        wy.frame_png(str(added), layer, 0, 12)
    assert open(path, "rb").read() == before
