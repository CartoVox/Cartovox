"""Weather by the day (TP-1): a half-hourly model run around the saved climate.

What has to hold:

* a storm's low sits on its track, as deep as its winds say, and the
  frontal fall is capped;
* the upper level's thermal wind blows westerly where the pole is cold;
* fronts form only where a storm's wind carries warm air into cold, warm
  ahead of the low and cold behind it, and never on a day without storms;
* over days the model's mean is the saved seasonal climate: temperature,
  pressure, wind, rain and cloud;
* snow falls only where it rains below freezing;
* a day is the same every time for the same seed, and another seed differs;
* reading a day writes nothing beside the world;
* the index offers the day layers grouped and hourly, and the hour moves
  the frame.
"""

import math
import os

import numpy as np
import pytest

from world import weather_synoptic as ws
from world import weather_year as wy
from world.satellite_clouds import combine

from test_weather_year import build_world


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = str(tmp_path_factory.mktemp("synoptic"))
    build_world(directory)
    return directory


@pytest.fixture(scope="module")
def year(world):
    return wy.load_year(world)


def _listing(directory):
    out = {}
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            out[path] = os.stat(path).st_mtime_ns
    return out


def _nearest(grid, lat, lon):
    row = int(np.argmin(np.abs(grid.lat_deg - lat)))
    col = int(np.argmin(np.abs(((grid.lon_deg - lon + 180.0) % 360.0) - 180.0)))
    return row, col


def test_a_storm_low_sits_on_its_track_as_deep_as_its_winds(year):
    grid = ws.model_grid(year)
    # Centred on a model cell, so the coarse fixture grid samples the eye.
    lat, lon = float(grid.lat_deg[10]), float(grid.lon_deg[20])
    storm = ws.Storm("cyclone", 10.0, [{"lat": lat, "lon": lon, "wind": 40.0},
                                      {"lat": lat, "lon": lon, "wind": 40.0}])
    p, u, v, shield = ws._storm_fields(grid, [storm], 10.0, 400.0)
    row, col = np.unravel_index(int(np.argmin(p)), p.shape)
    assert (row, col) == (10, 20)
    fall = ws.pressure_fall_hpa("cyclone", 40.0, float(grid.f[10, 20]))
    assert -float(p.min()) == pytest.approx(fall, rel=0.15)
    assert shield[10, 20] == shield.max() > 0.5
    assert float(np.hypot(u, v).max()) > 5.0 and np.hypot(u, v)[10, 20] < 1e-6
    # A storm not yet born, or already dead, leaves no trace.
    p, *_ = ws._storm_fields(grid, [storm], 5.0, 400.0)
    assert not p.any()


def test_pressure_fall_grows_with_wind_and_frontal_lows_are_capped():
    f = 1.0e-4
    assert ws.pressure_fall_hpa("cyclone", 50.0, f) > ws.pressure_fall_hpa("cyclone", 25.0, f) > 0
    assert ws.pressure_fall_hpa("frontal", 400.0, f) == ws.MAX_FRONTAL_FALL_HPA


def test_fronts_are_warm_ahead_and_cold_behind(tmp_path):
    # A degree-scale grid and a sharp baroclinic zone, cold to the pole.
    build_world(str(tmp_path), height=360, width=720)
    grid = ws.model_grid(wy.load_year(str(tmp_path)))
    lat = grid.lat_deg[:, None] * np.ones(grid.shape)
    theta = -15.0 * np.tanh((lat - 35.0) / 4.0)
    row, col = _nearest(grid, 35.0, 0.0)
    point = {"lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col]), "wind": 30.0}
    storm = ws.Storm("frontal", 0.0, [point, point])
    _p, u, v, _shield = ws._storm_fields(grid, [storm], 0.5, 400.0)
    front = ws.front_mask(grid, theta, u, v)
    warm_cols = np.nonzero((front == 2).any(axis=0))[0]
    cold_cols = np.nonzero((front == 1).any(axis=0))[0]
    assert len(warm_cols) >= ws.FRONT_MIN_CELLS and len(cold_cols) >= ws.FRONT_MIN_CELLS
    # In the northern hemisphere the southerly ahead (east) brings warmth.
    assert warm_cols.min() >= col >= cold_cols.max()
    assert ws.count_fronts(front, grid.wraps) == 2
    # The same air without a storm's wind holds no front.
    assert not ws.front_mask(grid, theta, np.zeros(grid.shape), np.zeros(grid.shape)).any()


def test_the_upper_level_blows_westerly_where_the_pole_is_cold(year):
    grid = ws.model_grid(year)
    lat = grid.lat_deg[:, None] * np.ones(grid.shape)
    theta = 30.0 - 0.5 * np.abs(lat)
    u, v = ws.thermal_wind(grid, theta)
    north = (grid.lat_deg > 30) & (grid.lat_deg < 60)
    south = (grid.lat_deg < -30) & (grid.lat_deg > -60)
    assert (u[north] > 3.0).all() and (u[south] > 3.0).all()
    assert np.abs(v).max() < 1e-6
    equator = int(np.argmin(np.abs(grid.lat_deg)))
    assert abs(u[equator]).max() < 1.0
    assert np.hypot(u, v).max() <= ws.MAX_THERMAL_WIND_MS + 1e-9


def test_a_day_without_storms_has_no_fronts(year):
    for _day, moment in ws.run(year, [], 1, 3, 1, spin_up=1):
        assert not moment.front.any()


def test_days_average_back_to_the_saved_seasonal_climate(year, world):
    storms, seed = ws.storms_for(world)
    grid = ws.model_grid(year)
    climate = ws.Climate(year, grid)
    scale = float(year.rain_mm_day) / 24.0
    sums = {k: 0.0 for k in ("T", "Tref", "p", "pref", "rain", "rainref", "cloud", "cloudref")}
    weight = np.cos(np.radians(grid.lat_deg))[:, None] * np.ones(grid.shape)
    weight /= weight.sum()
    n = 0
    for day, m in ws.run(year, storms, seed, 60, 12):
        c = climate.at(day % climate.clock.year_days)
        sums["T"] += float((weight * m.temperature).sum())
        sums["Tref"] += float((weight * c["temperature"]).sum())
        sums["p"] += float((weight * m.pressure).sum())
        sums["pref"] += float((weight * c["pressure"]).sum())
        sums["rain"] += float((weight * m.rain).sum())
        sums["rainref"] += float((weight * c["precip_raw"] * scale).sum())
        sums["cloud"] += float((weight * m.cloud).sum())
        sums["cloudref"] += float((weight * combine(c["humid_cloud"], c["rain_cloud"])).sum())
        n += 1
    assert n == 12 * 48
    assert abs(sums["T"] - sums["Tref"]) / n < 0.1
    assert abs(sums["p"] - sums["pref"]) / n < 0.3
    assert sums["rain"] / sums["rainref"] == pytest.approx(1.0, abs=0.06)
    assert abs(sums["cloud"] - sums["cloudref"]) / n < 0.02


def test_snow_only_where_rain_falls_below_freezing(year):
    day = ws.weather_day(year, 20)
    for moment in day.moments[::6]:
        assert not (moment.snow & (moment.temperature >= ws.SNOW_BELOW_C)).any()
        assert not (moment.snow & (moment.rain <= 0)).any()
    assert any(m.snow.any() for m in day.moments)


def test_rain_falls_in_patches_not_as_drizzle(year):
    day = ws.weather_day(year, 120)
    dry = np.mean([float((m.rain <= 1e-6).mean()) for m in day.moments])
    assert 0.3 < dry < 0.95


def test_a_day_is_the_same_for_its_seed_and_differs_for_another(year):
    ws._DAYS.clear()
    first = ws.weather_day(year, 150)
    ws._DAYS.clear()
    again = ws.weather_day(year, 150)
    for a, b in zip(first.moments, again.moments):
        np.testing.assert_array_equal(a.rain, b.rain)
        np.testing.assert_array_equal(a.pressure, b.pressure)
    other = ws.weather_day(year, 150, seed=first.stats["seed"] + 1)
    assert not np.array_equal(other.moments[24].rain, first.moments[24].rain)
    assert len(first.moments) == 48 and first.moments[1].hour == 0.5


def test_reading_a_day_writes_nothing_beside_the_world(world):
    before = _listing(world)
    year = wy.load_year(world)
    ws.weather_day(year, 200)
    for layer in ws_layers():
        wy.frame_png(world, layer, 7, 24, hour=9.0)
    assert _listing(world) == before


def ws_layers():
    from world.synoptic_year import DAY_LAYERS
    return DAY_LAYERS


def test_the_index_offers_hourly_day_layers_and_the_hour_moves_the_frame(world):
    index = wy.year_index(world)
    layers = {layer["id"]: layer for layer in index["layers"]}
    for name in ws_layers():
        assert layers[name]["hourly"] is True
        assert layers[name]["group"] == "day"
        assert layers[name]["available"] is True
        assert layers[name]["max"] > layers[name]["min"]
    assert layers["temperature"]["group"] == "year"
    night = wy.frame_png(world, "day_temperature", 7, 24, hour=3.0)
    noon = wy.frame_png(world, "day_temperature", 7, 24, hour=15.0)
    assert night != noon


def test_model_fields_come_back_on_the_year_grid(year):
    grid = ws.model_grid(year)
    values = np.arange(grid.shape[0] * grid.shape[1], dtype=np.float64).reshape(grid.shape)
    assert ws.on_year_grid(year, values).shape == tuple(year.shape)
    assert ws.on_year_grid(year, values, nearest=True).shape == tuple(year.shape)
