"""A weather station reads one place and does not write the world."""
from __future__ import annotations

import hashlib

import numpy as np

from tests.professionalization_world import build_professionalization_world
from world.hover_reading import _FIELDS
from world.station_card import read


def _digest(world):
    digest = hashlib.sha256()
    for name in ("world_data.npz", "world_config.json", "world_summary.json"):
        digest.update((world / name).read_bytes())
    return digest.hexdigest()


def test_a_station_posts_saved_wind_rain_and_sunrise_and_writes_nothing(tmp_path):
    world = build_professionalization_world(tmp_path)
    before = _digest(world)
    _FIELDS.clear()
    card = read(str(world), 10.0, -20.0)
    assert card["schema_version"] == 1
    assert card["wind"]["from"] == "W"
    assert card["wind"]["speed_m_s"] == 7.0
    assert card["temperature_c"] is not None
    assert card["temperature_basis"] == "annual"
    assert card["rain_mm_day"] is not None and card["rain_mm_day"] > 0
    assert card["rain_basis"] == "year-mean"
    assert card["humidity"] is None
    assert card["cloud_basis"] == "rain"
    assert 0.0 <= card["cloud"] <= 1.0
    assert card["pressure_hpa"] is None
    assert card["tide_range_m"] is None
    assert card["high_water_every_hours"] > 0
    assert card["sunrise"] and ":" in card["sunrise"]
    assert "no-humidity" in card["limits"]
    assert "no-pressure" in card["limits"]
    assert "tide-hour" in card["limits"]
    assert "no-sunrise" not in card["limits"]
    assert _digest(world) == before


def test_saved_moisture_and_a_coast_fill_humidity_and_the_tide(tmp_path):
    world = build_professionalization_world(tmp_path)
    path = world / "world_data.npz"
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    shape = fields["temp_annual"].shape
    fields["season_midsummer_moisture_ocean"] = np.full(shape, 0.4, dtype=np.float32)
    fields["season_midsummer_moisture_recycled"] = np.full(shape, 0.2, dtype=np.float32)
    fields["season_midsummer_pressure"] = np.full(shape, 1013.0, dtype=np.float32)
    height, width = shape
    row = int((90.0 - 10.0) / 180.0 * height)
    col = int((-20.0 + 180.0) / 360.0 * width)
    fields["coastal_tidal_range_m"] = np.zeros(shape, dtype=np.float32)
    fields["coastal_tidal_range_m"][row, col] = 2.5
    np.savez_compressed(path, **fields)
    before = _digest(world)
    _FIELDS.clear()
    card = read(str(world), 10.0, -20.0, season="midsummer")
    assert card["temperature_basis"] == "season"
    assert card["humidity"] is not None and 0.0 <= card["humidity"] <= 1.5
    assert card["cloud_basis"] == "column"
    assert card["pressure_hpa"] == 1013.0
    assert card["tide_range_m"] == 2.5
    assert "no-humidity" not in card["limits"]
    assert "no-pressure" not in card["limits"]
    assert _digest(world) == before


def test_a_solved_tide_names_the_next_high_water_without_solving(tmp_path, monkeypatch):
    world = build_professionalization_world(tmp_path)
    cache = world / ".tides-cache"
    cache.mkdir()
    (cache / "tides.npz").write_bytes(b"present")
    monkeypatch.setattr("world.weather_year.load_year", lambda *_args, **_kwargs: object())
    monkeypatch.setattr("world.tide_year.harbour_day", lambda *_args, **_kwargs: {
        "high_waters": [{"hour": 3.5, "height_m": 1.2}],
        "range_today_m": 2.4,
    })
    before = _digest(world)
    _FIELDS.clear()
    card = read(str(world), 10.0, -20.0)
    assert card["next_high_water"] == "3:30"
    assert card["next_high_water_m"] == 1.2
    assert card["tide_range_m"] == 2.4
    assert "tide-hour" not in card["limits"]
    assert _digest(world) == before


def test_an_anomaly_is_not_posted_as_sea_level_pressure(tmp_path):
    world = build_professionalization_world(tmp_path)
    path = world / "world_data.npz"
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    fields["pressure"] = np.full(fields["temp_annual"].shape, -6.0, dtype=np.float32)
    np.savez_compressed(path, **fields)
    _FIELDS.clear()
    card = read(str(world), 10.0, -20.0)
    assert card["pressure_hpa"] is None
    assert "no-pressure" in card["limits"]
