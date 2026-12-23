"""Heatwaves, gusts and the polar vortex, read from the saved climate.

What has to hold:

* reading the extremes never writes to, or changes, a saved world;
* heatwave statistics follow the relative definition (three days above the
  local 90th percentile) and land in the range real climatology reports;
* gusts use the standard gust factors and a once-a-decade gust is never
  below the yearly one;
* the polar vortex lives only in each hemisphere's dark winter, is absent
  under a fixed star or with no tilt, and weakens (followed by cold snaps)
  only where the land and sea stir planetary waves;
* storms carry their gusts, journeys carry gusts and heat/cold spells, and a
  campaign keeps them;
* the extremes have their own random stream: the storms of a seed are the
  same storms with or without them.
"""

import hashlib
import json
import os

import numpy as np
import pytest

from test_weather_events import SEASONS, build_world
from world import weather_extremes as wx
from world import weather_year as wy
from world.weather_events import DayClock, weather_events
from world.weather_route import route_weather


def _hashes(directory):
    out = {}
    for name in sorted(os.listdir(directory)):
        with open(os.path.join(directory, name), "rb") as handle:
            out[name] = hashlib.sha256(handle.read()).hexdigest()
    return out


def _stirred_world(directory, tilt=23.4, day_hours=24.0):
    """The storm test world with a cold continental winter in the north
    (a zonal temperature contrast that stirs planetary waves)."""
    os.makedirs(directory, exist_ok=True)
    build_world(directory)
    path = os.path.join(directory, "world_data.npz")
    with np.load(path) as data:
        fields = {key: data[key] for key in data.files}
    land = fields["land"][::2, ::2]
    lat = np.linspace(90, -90, land.shape[0], endpoint=False)[:, None] - 1.0
    for index, name in enumerate(SEASONS):
        key = f"season_{name}_temperature"
        winter = [1.0, 0.4, -0.2, 0.4][index]
        cold = np.where(land & (lat > 0), -14.0 * winter, 0.0)
        fields[key] = (fields[key].astype(np.float32) + cold).astype(np.float16)
    np.savez_compressed(path, **fields)
    config_path = os.path.join(directory, "world_config.json")
    with open(config_path, encoding="utf-8") as handle:
        config = json.load(handle)
    config.update({"axial_tilt_deg": tilt, "day_length_hours": day_hours})
    with open(config_path, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    return directory


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return _stirred_world(str(tmp_path_factory.mktemp("extremes")))


def test_reading_the_extremes_never_changes_the_saved_world(world):
    before = _hashes(world)
    events = weather_events(world, seed=5)
    for layer in ("heatwave_days", "heatwave_peak", "gust_1yr", "gust_10yr"):
        assert wy.frame_png(world, layer, 0, 12)[:4] == b"\x89PNG"
    route_weather(world, [[-60.0, 30.0], [20.0, 30.0]], 20, mode="caravan", seed=5)
    assert events["extremes"]["events"]
    assert _hashes(world) == before


def test_red_noise_runs_follow_the_relative_heatwave_definition():
    table = wx.red_noise_table()
    # More persistent days make more, and longer, heatwaves.
    assert np.all(np.diff(table["share"]) > 0)
    assert np.all(np.diff(table["mean_length"]) > 0)
    # A heatwave day sits well above the threshold, never below it.
    assert np.all(table["mean_z"] > wx.HEATWAVE_PERCENTILE_Z)
    series = wx._red_noise(np.random.default_rng(3), np.array([0.7]), 40000)[:, 0]
    assert abs(series.std() - 1.0) < 0.05
    assert abs(np.corrcoef(series[:-1], series[1:])[0, 1] - 0.7) < 0.03
    assert abs((series > wx.HEATWAVE_PERCENTILE_Z).mean() - 0.1) < 0.015


def test_heatwaves_are_land_only_and_in_the_observed_range(world):
    year = wy.load_year(world)
    clim = wx.climatology(year)
    days = clim["heatwave_days"]
    assert np.all(np.isnan(days[~year.land]))
    known = days[np.isfinite(days)]
    # Perkins & Alexander (2013) report a handful to about twenty heatwave
    # days a summer for the relative definition.
    assert known.size and 3.0 <= known.min() and known.max() <= 20.0
    peak = clim["heatwave_peak_c"][year.land]
    typical = clim["heatwave_typical_c"][year.land]
    warmest = np.max(np.stack(clim["highs"]), axis=0)[year.land]
    assert np.all(peak > warmest) and np.all(typical > warmest)


def test_gusts_use_standard_factors_and_rise_with_the_return_period(world):
    year = wy.load_year(world)
    clim = wx.climatology(year)
    assert np.allclose(clim["gust_scale"][~year.land], wx.GUST_FACTOR_SEA)
    ashore = clim["gust_scale"][year.land]
    assert ashore.min() >= wx.GUST_FACTOR_LAND - 1e-9
    assert ashore.max() <= (wx.GUST_FACTOR_LAND + wx.GUST_FACTOR_RUGGED_EXTRA) * (1 + wx.SUMMIT_SPEEDUP) + 1e-9
    assert np.all(clim["gust_10yr"] >= clim["gust_1yr"])
    assert 15.0 < float(np.median(clim["gust_1yr"])) < 45.0
    # The tropical sea, where cyclones are born, gusts harder once a decade.
    lat = year.latitude_deg[:, None] * np.ones((1, year.shape[1]))
    tropics = ~year.land & (np.abs(lat) > 10) & (np.abs(lat) < 25)
    poles = ~year.land & (np.abs(lat) > 70)
    assert clim["cyclone_passages"][tropics].mean() > 0.0
    assert clim["cyclone_passages"][poles].max() == 0.0


def test_storms_carry_their_gusts_and_keep_their_own_random_stream(world):
    year = weather_events(world, seed=11)
    for event in year["events"]:
        assert event["peak_gust"] >= event["peak_wind"] * 0.85 * wx.GUST_FACTOR_SEA - 0.2
        for point in event["track"]:
            assert point["gust"] >= point["wind"] * 0.85 * wx.GUST_FACTOR_SEA - 0.1
    # The extremes draw from their own stream: the storms do not depend on them.
    original = wx.sample_extremes
    try:
        wx.sample_extremes = lambda *args, **kwargs: {"events": [], "weakenings": [], "character": 0.0}
        bare = weather_events(world, seed=11)
    finally:
        wx.sample_extremes = original
    assert json.dumps(bare["events"], default=str) == json.dumps(year["events"], default=str)


def test_the_vortex_lives_in_the_dark_winter_and_weakens_where_waves_stir(world):
    year = wy.load_year(world)
    vortex = wx.climatology(year)["vortex"]
    assert vortex["available"]
    north, south = vortex["north"], vortex["south"]
    for record in (north, south):
        for strength, dark in zip(record["strength_ms"], record["darkness"]):
            assert (strength > 0) == (dark > 0)
    # Phase zero is northern midwinter.
    assert north["strength_ms"][0] > 0 and south["strength_ms"][0] == 0
    # The cold continent stirs the north; the south is ocean.
    assert north["stirring_c"] > south["stirring_c"]
    assert north["weakenings_per_winter"] > south["weakenings_per_winter"]
    clock = DayClock(year)
    snaps = []
    for seed in range(12):
        drawn = wx.sample_extremes(year, clock, seed, 0.5)
        snaps += [e for e in drawn["events"] if e["kind"] == "cold_snap"]
        for weakening in drawn["weakenings"]:
            assert weakening["strength_after_ms"] < weakening["strength_before_ms"]
    assert snaps
    for snap in snaps:
        assert 35.0 <= abs(snap["lat"]) <= 71.0 and snap["anomaly_c"] < 0.0


def test_no_vortex_without_tilt_or_under_a_fixed_star(tmp_path):
    flat = wy.load_year(_stirred_world(str(tmp_path / "flat"), tilt=0.0))
    record = wx.climatology(flat)["vortex"]
    assert record["north"]["winter_windows"] == [] and record["north"]["weakenings_per_winter"] == 0.0
    assert max(record["north"]["strength_ms"]) == 0.0
    slow = wy.load_year(_stirred_world(str(tmp_path / "slow"), day_hours=24.0 * 30))
    assert wx.spin_factor(slow) < 0.1
    # Under a star that never moves there is no winter pole to hold one.
    from types import SimpleNamespace
    assert wx.polar_vortex(SimpleNamespace(orbit={"illumination_mode": "fixed"}), []) == {"available": False}


def test_a_journey_carries_gusts_and_spells_and_a_campaign_keeps_them(world):
    from world.campaign import _normalise_weather
    route = [[float(lon), 30.0] for lon in np.arange(-76.0, 36.0, 4.0)]
    found = None
    for departure in range(0, 365, 15):
        data = route_weather(world, route, 30, mode="caravan", departure_day=departure, seed=2)
        summary = data["chosen"]["summary"]
        assert {"worst_gust_ms", "heatwave_days", "cold_snap_days"} <= set(summary)
        for row in data["chosen"]["timeline"]:
            assert "gust_ms" in row and isinstance(row["extremes"], list)
        if summary["heatwave_days"] or summary["cold_snap_days"]:
            found = data
            break
    assert found, "a month's caravan through the continent meets a heat or cold spell"
    kept = _normalise_weather({
        **found["chosen"]["summary"], "seed": 2, "timeline": [],
        "encounters": [{"name": "Aro", "kind": "cyclone", "day": 1, "distance_km": 90, "gust": 41.5}],
    })
    assert kept["encounters"][0]["gust"] == 41.5
    assert kept["heatwave_days"] == found["chosen"]["summary"]["heatwave_days"]


def test_a_small_globes_days_swing_no_wilder_than_its_size_allows(world):
    """The same warm middle and cold ends on a globe a sixth as wide make a
    gradient six times as steep; its eddies are smaller by as much."""
    import dataclasses
    earth = wy.load_year(world)
    temperature = np.asarray(earth.frames[earth.seasons[0]]["temperature"], dtype=np.float64)
    felt = {radius: float(wx._zonal_gradient(dataclasses.replace(earth, radius_km=radius), temperature).max())
            for radius in (6371.0, 4200.0, 2100.0, 1050.0)}
    assert felt[4200.0] == pytest.approx(felt[6371.0] * 6371.0 / 4200.0)
    assert felt[2100.0] == pytest.approx(felt[4200.0]) == pytest.approx(felt[1050.0])
