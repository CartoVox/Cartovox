"""Moving sea ice and icebergs, plankton blooms, and a world's impact history.

What has to hold:

* sea ice is grown through the year, so it follows Lebedev's law, lags the
  cold and is gone where the sea never freezes;
* it drifts after Nansen, turned right of the wind in the north and left
  in the south, plus the current;
* icebergs calve from land ice and melt faster in warmer water;
* a temperate sea blooms after midwinter and spends its nutrients by
  summer; a warm, stratified sea without supply stays poor; cold water has
  no toxic-bloom risk;
* the impact history follows Neukum's production function, is calibrated
  to Earth's rate, thins with thick air and hard erosion, and is the same
  for the same seed;
* every one of them only reads the saved world.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np
import pytest

from test_weather_year import build_world
from world import impact_history as ih
from world import ocean_blooms as ob
from world import sea_ice_year as si
from world import weather_year as wy


def _hashes(directory: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in directory.iterdir() if p.is_file()}


@pytest.fixture
def world(tmp_path):
    build_world(str(tmp_path))
    with np.load(tmp_path / "world_data.npz") as saved:
        fields = {key: saved[key] for key in saved.files}
    shape = fields["land"].shape
    # An ice sheet on the polar edge of the continent, so bergs calve.
    ice = np.zeros(shape)
    ice[20:23, 30:100] = 800.0
    fields.update(ice_thickness_m=ice, ice_fraction=(ice > 0).astype(float),
                  sst_anomaly=np.zeros(shape), discharge_mean_m3s=np.zeros(shape))
    # Seasons an ocean has: a small swing in the tropics, a wide one toward
    # the poles, opposite in the two hemispheres.
    half = fields["season_midwinter_temperature"].shape
    lat = np.linspace(90, -90, half[0])[:, None] + np.zeros((1, half[1]))
    swing = np.minimum(10.0, 10.0 * np.abs(lat) / 60.0) * np.sign(lat)
    for name, sign in zip(("midwinter", "spring", "midsummer", "autumn"), (-1, 0, 1, 0)):
        fields[f"season_{name}_temperature"] = (27.0 - 0.4 * np.abs(lat)
                                                + sign * swing).astype(np.float16)
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    return tmp_path


def test_ice_grows_by_lebedevs_law_and_melts_by_degree_days():
    sea = np.ones((1, 1), dtype=bool)
    cold = np.full((1, 1, 1), -10.0)
    grown = si.grow(cold, np.array([100.0]), 0.0, sea)
    # One step of 1,000 freezing degree-days: 1.33 * 1000 ** 0.58 cm.
    expected = 1.33 * 1000.0 ** 0.58 / 100.0
    # Repeated over the spin-up years it keeps thickening, ever slower.
    assert grown[0, 0, 0] > expected
    once = si.LEBEDEV_CM * np.power(np.array(1000.0), si.LEBEDEV_POWER) / 100.0
    assert math.isclose(float(once), expected)
    seasons = np.array([[[-15.0]], [[5.0]]])
    year = si.grow(seasons, np.array([120.0, 245.0]), 0.0, sea)
    assert year[0, 0, 0] > 0.5 and year[1, 0, 0] == 0.0, "summer melts the winter's ice"


def test_open_water_gives_up_its_heat_before_it_freezes():
    # A short cold spell over a sea that is warm the rest of the year cools
    # its mixed layer but does not freeze it; read from the air alone it grew
    # 40 cm of ice. A long polar winter freezes it as before.
    sea = np.ones((1, 2), dtype=bool)
    seasons = np.array([[[-4.0, -25.0]], [[10.0, 2.0]]])
    year = si.grow(seasons, np.array([90.0, 275.0]), 0.0, sea)
    assert year[0, 0, 0] == 0.0
    assert year[0, 0, 1] > 1.0
    assert si.MIXED_LAYER_DAYS == pytest.approx(178.0, abs=1.0)


def test_sea_ice_lags_the_cold_and_never_covers_warm_sea(world):
    year = wy.load_year(str(world))
    north = [si.extent_km2(year, p / 24)["north_km2"] for p in range(24)]
    # The swing is the climate's: largest after midwinter (phase 0), least
    # after midsummer (phase 0.5).
    assert max(north) > min(north) > 0
    assert int(np.argmax(north)) in range(0, 6)
    assert int(np.argmin(north)) in range(12, 18)
    for phase in (0.0, 0.5):
        warm = wy.blended_field(year, "temperature", phase) > 10
        assert not np.any(si.extent_mask(year, phase) & warm & ~year.land)
        assert not np.any(si.concentration(year, phase)[year.land] > 0)


def test_ice_drifts_right_of_the_wind_in_the_north_plus_the_current(world):
    from dataclasses import replace
    year = wy.load_year(str(world))
    still = replace(year, current_u=None, current_v=None)
    east, north = si.drift(still, 0.0)
    wind = math.hypot(4.0, -1.0)
    speed = np.hypot(east, north)
    np.testing.assert_allclose(speed, si.WIND_SHARE * wind, rtol=1e-3)
    # Turned toward the right (clockwise) of the (4, -1) wind in the north.
    wind_angle = math.atan2(-1.0, 4.0)
    turn_n = math.atan2(north[2, 0], east[2, 0]) - wind_angle
    turn_s = math.atan2(north[-3, 0], east[-3, 0]) - wind_angle
    assert math.isclose(math.degrees(turn_n), -si.TURN_DEG, abs_tol=0.5)
    assert math.isclose(math.degrees(turn_s), si.TURN_DEG, abs_tol=0.5)
    with_current = si.drift(year, 0.0)
    sea = ~year.land
    assert not np.allclose(with_current[0][sea], east[sea])


def test_compression_uses_wrapped_pack_neighbours_and_leaves_open_water_unmeasured(monkeypatch):
    from types import SimpleNamespace

    shape = (4, 8)
    pack = np.zeros(shape, dtype=bool)
    pack[0, [-1, 0, 1]] = True
    pack[-1, [-1, 0, 1]] = True
    land = np.zeros(shape, dtype=bool)
    land[0, 1] = True
    across = 6371. * (2 * np.pi / shape[1]) * np.cos(np.deg2rad([67.5, 22.5, -22.5, -67.5]))
    year = SimpleNamespace(shape=shape, land=land, cells_km=lambda: (across, 6371. * np.pi / shape[0]))
    east = np.full(shape, -100.)
    east[0, [-1, 0, 1]] = [2., 1., 0.]
    east[-1, [-1, 0, 1]] = [0., 1., 2.]
    north = np.zeros(shape)
    north[-1] = 900.  # The other side of the planet cannot enter a polar row.
    monkeypatch.setattr(si, "drift", lambda *_: (east, north))
    monkeypatch.setattr(si, "extent_mask", lambda *_: pack)

    result = si.compression_rate(year, .25)
    cell_meters = 6371e3 * (2 * np.pi / shape[1]) * np.cos(np.deg2rad(67.5))
    expected = 8_640_000. / cell_meters
    assert result[0, 0] == pytest.approx(expected)
    assert result[0, -1] == pytest.approx(expected)
    assert np.all(result[-1, [-1, 0, 1]] == 0.)
    assert np.isnan(result[0, 1]) and np.isnan(result[0, 7 - 1])


def test_icebergs_calve_from_land_ice_and_melt_in_warm_water(world):
    from world.weather_events import DayClock
    year = wy.load_year(str(world))
    coast = si.calving_coast(year)
    assert coast.any() and not np.any(coast & year.land)
    bergs = si.sample_icebergs(year, DayClock(year), np.random.default_rng(3))
    assert bergs
    for berg in bergs:
        lengths = [point["length_m"] for point in berg["track"]]
        assert lengths == sorted(lengths, reverse=True)
    assert si.melt_m_per_day(-2.5, -1.8, 10.0, 0.0) == 0.0
    assert (si.melt_m_per_day(1.0, -1.8, 10.0, 0.0)
            < si.melt_m_per_day(6.0, -1.8, 10.0, 0.0))
    assert (si.melt_m_per_day(3.0, -1.8, 10.0, 1.0)
            < si.melt_m_per_day(3.0, -1.8, 10.0, 0.0)), "sea ice damps the waves"


def test_temperate_sea_blooms_in_spring_and_tropics_stay_poor(world):
    year = wy.load_year(str(world))
    bloom = ob.cycle(year)["bloom"].astype(float)
    lat = year.latitude_deg
    sea = ~year.land
    temperate = (lat > 40) & (lat < 60)
    series = [bloom[k][temperate][sea[temperate]].mean() for k in range(si.CYCLE_STEPS)]
    peak = int(np.argmax(series))
    # After midwinter (step 23 holds phase 0) and by midsummer (phase 0.5).
    assert 0 <= peak <= 12
    assert max(series) > 2 * min(series)
    tropics = np.abs(lat) < 10
    assert bloom[:, tropics][:, sea[tropics]].mean() < max(series)
    toxic = ob.cycle(year)["toxic"].astype(float)
    cold = np.stack([wy.blended_field(year, "temperature", (k + 1) / si.CYCLE_STEPS)
                     for k in range(si.CYCLE_STEPS)]) < ob.TOXIC_WARM_C[0]
    assert not np.any(toxic[cold] > 0)
    nutrients = ob.cycle(year)["nutrients"].astype(float)
    assert np.all((nutrients >= 0.) & (nutrients <= 1.))
    assert np.isnan(ob.nutrient_index(year, .25)[year.land]).all()
    winter = nutrients[23][temperate][sea[temperate]].mean()
    summer = nutrients[11][temperate][sea[temperate]].mean()
    assert winter > summer


def test_the_weather_year_carries_ice_and_blooms_and_reads_only(world):
    from world.weather_events import weather_events
    before = _hashes(world)
    index = wy.year_index(str(world))
    layers = {row["id"]: row for row in index["layers"]}
    for key in ("sea_ice", "sea_ice_compression", "ocean_nutrients", "bloom", "toxic_bloom"):
        assert layers[key]["available"] and layers[key]["moves"]
        wy.frame_png(str(world), key, 3, 12)
    events = weather_events(str(world), seed=5)
    assert events["ice"]["icebergs"] and len(events["ice"]["extent"]) == 12
    for berg in events["ice"]["icebergs"]:
        assert berg["id"].startswith("iceberg-") and berg["steps"]
    for bloom in events["blooms"]["events"]:
        assert bloom["steps"] and 0 <= bloom["peak"] <= 1
    again = weather_events(str(world), seed=5)
    assert again["ice"] == events["ice"] and again["blooms"] == events["blooms"]
    vectors = wy.vectors(str(world), "ice_drift", 0, 12)
    assert np.any(vectors["sea"])
    assert _hashes(world) == before


def test_a_sea_journey_reads_the_grown_ice_and_its_icebergs(world):
    from world.weather_route import route_weather
    route = [[-100.0, 70.0], [100.0, 70.0]]
    result = route_weather(str(world), route, 20, mode="ship", departure_day=0)
    summary = result["chosen"]["summary"]
    assert "icebergs" in summary and summary["ice_days"] > 0
    assert all("icebergs" in row for row in result["chosen"]["timeline"])


def test_neukum_production_and_earth_calibration():
    assert math.isclose(float(ih.lunar_cumulative(1.0)), 10 ** -3.0876, rel_tol=1e-9)
    # Steeper than D^-2 near 1 km, as the lunar record is.
    assert ih.lunar_cumulative(1.0) / ih.lunar_cumulative(10.0) > 50
    assert math.isclose(float(ih.chronology(1.0)), 5.44e-14 * (math.exp(6.93) - 1) + 8.38e-4)
    earth = float(ih.production(20.0, ih.EARTH_GRAVITY_MS2)) * ih.CHRONOLOGY[2] / 1e9
    assert math.isclose(earth, ih.EARTH_RATE_20KM, rel_tol=1e-6)
    assert ih.air_survival(0.1, ih.air_cutoff_km(1.0, 9.81)) < 0.05
    assert ih.air_survival(10.0, ih.air_cutoff_km(1.0, 9.81)) > 0.99


def test_the_history_thins_with_air_and_erosion_and_keeps_its_seed():
    height, width = 90, 180
    elevation = np.full((height, width), -4000.0)
    elevation[20:70, 20:160] = 400.0
    fields = {"elevation": elevation, "land": elevation > 0,
              "precip_annual": np.full((height, width), 800.0)}

    def run(**overrides):
        settings = dict(seed=11, radius_km=6371.0, gravity_ms2=9.81, pressure_bar=1.0,
                        erosion_strength=1.0)
        settings.update(overrides)
        return ih.history_from(fields, **settings)

    earth = run()
    assert earth == run(), "the same seed draws the same history"
    assert run(seed=12)["craters"] != earth["craters"]
    assert run(pressure_bar=20.0)["table"]["counts"][0][0] < earth["table"]["counts"][0][0]
    assert run(erosion_strength=3.0)["total"] < earth["total"]
    assert run(pressure_bar=0.0, erosion_strength=0.05)["total"] > earth["total"]
    sizes = [row["diameter_km"] for row in earth["craters"]]
    assert sizes == sorted(sizes, reverse=True)
    assert {row["state"] for row in earth["craters"]} <= set(ih.STATES)
    assert sum(earth["states"].values()) == pytest.approx(earth["total"], abs=3)


def test_the_history_route_and_world_facts_read_it(tmp_path):
    from professionalization_world import build_professionalization_world
    from studio_routes.world_read import dispatch_world_read_route
    folder = build_professionalization_world(tmp_path)
    before = _hashes(folder)
    response = dispatch_world_read_route("/api/worlds/world_professionalization/impact-history",
                                         query={}, worlds_root=str(tmp_path))
    assert response.status == 200
    assert response.body["version"] == ih.HISTORY_VERSION
    facts = dispatch_world_read_route("/api/worlds/world_professionalization/facts",
                                      query={}, worlds_root=str(tmp_path)).body
    tables = {t["key"]: t for s in facts["sections"] for t in s["tables"]}
    rows = tables["impact_craters"]["rows"]
    assert [r["diameter_km"] for r in rows] == sorted((r["diameter_km"] for r in rows), reverse=True)
    assert _hashes(folder) == before


def test_stream_peak_returns_each_calendar_year_and_airless_world_has_no_visible_streams():
    from dataclasses import replace
    from world.config import CONFIG
    from world.sky_observatory import meteor_streams, solar_longitude
    from world.orbit import precessed_periapsis_phase_deg
    cfg = replace(CONFIG, seed=2117, orbital_eccentricity=.28)
    zenith = np.array([1., 0., 0.])
    streams = meteor_streams(cfg, 0., .4, 0., zenith)
    for stream in streams:
        at_peak = solar_longitude(stream['peak_day'], cfg.year_length_days,
                                  cfg.orbital_eccentricity, precessed_periapsis_phase_deg(cfg))
        row = next(r for r in meteor_streams(cfg, at_peak, .4, 0., zenith) if r['id'] == stream['id'])
        opposite = next(r for r in meteor_streams(cfg, at_peak, .4, 0., -zenith) if r['id'] == row['id'])
        assert row['relative_activity'] == 1.
        assert row['radiant_altitude_deg'] == -opposite['radiant_altitude_deg']
    assert meteor_streams(replace(cfg, surface_pressure_bar=0), 0., .4, 0., zenith) == []


def test_crater_relief_and_bright_ejecta_are_bound_to_surviving_land(world):
    from world import impact_history as history
    report = history.impact_history(str(world))
    assert report['craters']
    for crater in report['craters']:
        assert 0 <= crater['exposed_ejecta_contrast'] <= 1
        assert 0 <= crater['remaining_depth_m'] <= 1 + history.depth_m(
            crater['diameter_km'], report['planet']['gravity_ms2'])
        if crater['sea']:
            assert crater['exposed_ejecta_contrast'] == 0
        if crater['state'] == 'eroded':
            assert crater['remaining_depth_m'] == 0


def test_ejecta_is_drawn_on_resolved_craters_across_the_map_seam(world, monkeypatch):
    import io
    from PIL import Image
    from world.sky_observatory import _overview_png

    crater = dict(lat=20, lon=179, diameter_km=900, state="fresh", sea=False,
                  exposed_ejecta_contrast=0.)
    monkeypatch.setattr(ih, "impact_history", lambda _: {"craters": [crater]})

    def overview():
        rgb = np.full((180, 360, 3), 60.)
        png = _overview_png(world, rgb, {}, "craters", 0, 0, [], 0)
        return np.asarray(Image.open(io.BytesIO(png)))

    untreated = overview()
    crater["exposed_ejecta_contrast"] = 1.
    difference = (overview() != untreated).any(axis=-1)
    assert difference[:, :8].any() and difference[:, -8:].any()
    assert not difference[:, 8:-8].any()
    assert not difference[:60].any() and not difference[80:].any()
    crater["diameter_km"] = 20
    unresolved = overview()
    crater["exposed_ejecta_contrast"] = 0.
    np.testing.assert_array_equal(overview(), unresolved)
