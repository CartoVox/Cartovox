"""The Cataclysm Lab (world/cataclysm.py): its physics, its frames, its
routes and the Chronicle entry that keeps an event."""
import io
import json
import math

import numpy as np
import pytest
from PIL import Image

from world import cataclysm
from world.manifest import atomic_write_json


H, W = 60, 120


def _lat(row):
    return 90.0 - (row + 0.5) * 180.0 / H


def _lon(col):
    return -180.0 + (col + 0.5) * 360.0 / W


def build_world(path, *, wind_east=10.0):
    """A small round world: one continent rising from a deep ocean with a
    shallow shelf on its west coast, a walled lagoon and a basin behind a
    ridge, a steady east wind and farmland everywhere warm."""
    rows, cols = np.mgrid[0:H, 0:W]
    elevation = np.full((H, W), -4000.0)
    land = (cols >= 60) & (cols < 90) & (rows >= 15) & (rows < 45)
    elevation[land] = 300.0
    shelf = (cols >= 52) & (cols < 60) & (rows >= 15) & (rows < 45)
    elevation[shelf] = -40.0
    # A low coastal plain on the east coast, and behind it a basin below
    # sea level walled by a 200 m ridge.
    elevation[15:45, 88:90] = 2.0
    elevation[24:32, 83:88] = 200.0
    elevation[25:31, 84:87] = -50.0
    zeros = np.zeros((H, W), dtype=np.float32)
    seasons = {}
    for season in cataclysm.SEASONS:
        seasons[f"season_{season}_wind_u"] = np.full((H // 2, W // 2), wind_east, dtype=np.float32)
        seasons[f"season_{season}_wind_v"] = np.zeros((H // 2, W // 2), dtype=np.float32)
    boundary = np.zeros((H, W), dtype=np.int8)
    boundary[15:45, 50] = 2
    np.savez_compressed(
        path / "world_data.npz", elevation=elevation.astype(np.float32), land=land,
        temp_warmest=np.where(land, 18.0, 10.0).astype(np.float32),
        farming_potential=np.where(land, 0.6, 0.0).astype(np.float32),
        boundary_type=boundary, wind_u=zeros + wind_east, wind_v=zeros, **seasons)
    atomic_write_json(str(path / "world_config.json"), {"seed": 7, "radius_km": 6371.0, "gravity": 9.81})
    atomic_write_json(str(path / "world_summary.json"), {
        "towns": [{"lat": _lat(30), "lon": _lon(89), "name": "Lowharbour"},
                  {"lat": _lat(30), "lon": _lon(70), "name": "Highfold"}]})
    return path


@pytest.fixture
def world(tmp_path):
    return str(build_world(tmp_path))


def test_events_are_checked_clamped_and_rounded():
    event = cataclysm.clean_event({"kind": "impact", "lat": 12.3456, "lon": 190.0,
                                   "diameter_m": 1e9, "velocity_kms": "20", "angle_deg": 5,
                                   "impactor": "cheese"})
    assert event == {"kind": "impact", "lat": 12.35, "lon": -170.0, "diameter_m": 20000.0,
                     "velocity_kms": 20.0, "angle_deg": 15.0, "impactor": "rock"}
    assert cataclysm.clean_event({"kind": "flood"}) == {"kind": "flood", "rise_m": 60.0}
    eruption = cataclysm.clean_event({"kind": "eruption", "lat": 0, "lon": 0, "collapse": False})
    assert eruption["season"] == "midsummer" and eruption["collapse"] is False
    measured = cataclysm.clean_event({"kind": "eruption", "lat": 0, "lon": 0, "volume_km3": 1.23456})
    assert measured["volume_km3"] == 1.23
    for bad in ({"kind": "plague"}, {"kind": "impact"}, {"kind": "impact", "lat": "x", "lon": 0},
                {"kind": "megathrust", "lat": float("nan"), "lon": 0}, None):
        with pytest.raises(ValueError):
            cataclysm.clean_event(bad)


def test_vei_follows_the_bulk_volume():
    assert [cataclysm.vei(volume) for volume in (0.5, 1, 9.9, 10, 150, 1000, 5000)] == [4, 5, 5, 6, 7, 8, 8]


def test_waves_cross_deep_water_at_the_shallow_water_speed_and_stop_at_walls():
    grid = cataclysm._Grid(20, 40, 6371.0)
    sea = np.ones((20, 40), dtype=bool)
    sea[:, 20] = False                      # a wall from pole to pole
    depth = np.full((20, 40), 4000.0)
    speed = np.sqrt(9.81 * depth)
    sources = np.zeros_like(sea)
    sources[10, 5] = True
    seconds, km = cataclysm.travel_times(grid, sea, speed, sources)
    assert seconds[10, 5] == 0.0
    # Due east along one row: distance over the wave speed.
    assert seconds[10, 9] == pytest.approx(km[10, 9] * 1000.0 / speed[0, 0])
    assert km[10, 9] == pytest.approx(4 * grid.dlon_km[10])
    # The wall is crossed only by going round the sphere the other way.
    assert np.isinf(seconds[10, 20])
    assert np.isfinite(seconds[10, 30]) and km[10, 30] < km[10, 19] + 40 * grid.dlon_km[10]
    shallow = speed.copy()
    shallow[:, 6:9] = math.sqrt(9.81 * 10.0)
    slow, _ = cataclysm.travel_times(grid, sea, shallow, sources)
    assert slow[10, 9] > seconds[10, 9]


def test_a_basin_behind_a_ridge_floods_only_once_the_sea_tops_the_ridge():
    height = np.array([[-100.0, 5.0, 50.0, -20.0, 60.0]] * 3)
    sea = height < 0
    sea[:, 3] = False                       # the basin is land below sea level
    levels = cataclysm.spill_levels(height, sea)
    assert levels[1, 1] == 5.0
    assert levels[1, 3] == 50.0             # not -20: the ridge holds the sea out
    # The world wraps east to west, so the last column is reached from the
    # first ocean column round the back.
    assert levels[1, 4] == 60.0


def test_impact_sizes_follow_the_earth_impact_effects_program(world):
    event = {"kind": "impact", "lat": _lat(30), "lon": _lon(70), "diameter_m": 1000,
             "velocity_kms": 20, "angle_deg": 45}
    reading = cataclysm.reading(world, event)
    facts = reading["facts"]
    # Collins et al. (2005) eq. 21 for a rock impactor into 2,500 kg/m^3 crust.
    transient = (1.161 * (3000 / 2500) ** (1 / 3) * 1000 ** 0.78 * 20000 ** 0.44
                 * 9.81 ** -0.22 * math.sin(math.radians(45)) ** (1 / 3))
    assert facts["transient_km"] == pytest.approx(transient / 1000, abs=0.05)
    assert facts["crater_km"] == pytest.approx(1.17 * transient ** 1.13 / 3200 ** 0.13 / 1000, abs=0.05)
    energy = 0.5 * 3000 * math.pi * 1000 ** 3 / 6 * 20000 ** 2
    assert facts["energy_mt"] == pytest.approx(energy / 4.184e15, abs=1)
    assert facts["magnitude"] == pytest.approx(0.67 * math.log10(energy) - 5.87, abs=1e-3)
    assert not facts["at_sea"] and reading["tsunami"] is None
    assert reading["unit"] == "minutes"
    terrain = reading["terrain"]
    assert terrain["tool"] == "crater" and terrain["crater_kind"] == "impact"
    assert terrain["radius_km"] == pytest.approx(facts["crater_km"] / 2 * 1.6, abs=0.1)


def test_an_ocean_impact_raises_a_tsunami_that_grows_on_the_shelf(world):
    event = {"kind": "impact", "lat": _lat(30), "lon": _lon(30), "diameter_m": 300}
    reading = cataclysm.reading(world, event)
    assert reading["facts"]["at_sea"] and reading["unit"] == "hours"
    tsunami = reading["tsunami"]
    assert tsunami["max_runup_m"] > 0.5 and tsunami["first_landfall_h"] > 0
    result = cataclysm.simulate(world, event)
    wave = result["wave"]
    # Green's law: the same path reaches the 40 m shelf higher than the
    # 4,000 m ocean beside it.
    assert wave["offshore_m"][30, 55] > wave["offshore_m"][30, 45]
    # The shelf slows the wave: it reaches the coast later than open water
    # the same distance away.
    assert wave["arrival_h"][30, 59] > wave["arrival_h"][30, 1]
    # Run-up on the coast, nothing far inland.
    assert wave["runup_m"][30, 60] > 0 and wave["runup_m"][30, 70] == 0


def test_a_megathrust_on_land_makes_no_tsunami_and_one_at_sea_does(world):
    inland = cataclysm.reading(world, {"kind": "megathrust", "lat": _lat(30), "lon": _lon(75),
                                       "magnitude": 7.5})
    assert inland["tsunami"] is None
    offshore = cataclysm.reading(world, {"kind": "megathrust", "lat": _lat(30), "lon": _lon(51),
                                         "magnitude": 9.0})
    facts = offshore["facts"]
    assert facts["length_km"] == pytest.approx(10 ** (-2.81 + 0.62 * 9.0), rel=1e-3)
    moment = 10 ** (1.5 * 9.0 + 9.1)
    area = facts["length_km"] * facts["width_km"] * 1e6
    assert facts["slip_m"] == pytest.approx(moment / (4e10 * area), rel=1e-2)
    assert facts["on_seam"] is True
    # The rupture runs along the north-south coast.
    assert min(facts["strike_deg"], 180 - facts["strike_deg"]) < 20
    assert offshore["tsunami"]["max_runup_m"] > 1.0
    names = {row["name"] for row in offshore["places"]}
    assert "Highfold" not in names


def test_eruption_ash_follows_the_saved_wind_and_costs_harvests(tmp_path):
    east = str(build_world(tmp_path))
    event = {"kind": "eruption", "lat": _lat(30), "lon": _lon(65), "volume_km3": 1000,
             "season": "midwinter"}
    result = cataclysm.simulate(east, event)
    ash = result["ash"]["final_m"]
    row = 30
    # Downwind (east) holds more ash than the same distance upwind.
    assert ash[row, 75:90].sum() > ash[row, 40:55].sum()
    # The deposit is the volume carried: never more than was erupted.
    grid = cataclysm.world_for(east).grid
    deposited_km3 = float((ash * grid.area_km2).sum() / 1000.0)
    assert 0.5 * 1000 < deposited_km3 <= 1000.0 + 1e-6
    frames = result["ash"]["deposit"]
    assert frames.shape[0] == cataclysm.FRAMES
    assert all(frames[k].sum() <= frames[k + 1].sum() + 1e-6 for k in range(cataclysm.FRAMES - 1))
    reading = cataclysm.reading(east, event)
    winter = reading["winter"]
    assert winter["peak_c"] == pytest.approx(0.5 * 100 ** 0.3, abs=0.01)
    lost = [row["harvest_lost"] for row in winter["years"]]
    assert max(lost) > 0 and lost[-1] < max(lost)
    assert reading["terrain"]["crater_kind"] == "caldera"
    assert reading["layers"] == ["event", "winter", "harvest"]
    # Seeded: the same event reads the same.
    cataclysm._simulate_cached.cache_clear()
    again = cataclysm.reading(east, event)
    assert json.dumps(again, sort_keys=True) == json.dumps(reading, sort_keys=True)


def test_a_rising_sea_drowns_low_coasts_first_and_spares_the_walled_basin(world):
    low = cataclysm.reading(world, {"kind": "flood", "rise_m": 10})
    high = cataclysm.reading(world, {"kind": "flood", "rise_m": 300})
    assert 0 < low["facts"]["land_lost_km2"] < high["facts"]["land_lost_km2"]
    drowned = {row["name"] for row in low["places"]}
    assert drowned == {"Lowharbour"}
    result = cataclysm.simulate(world, {"kind": "flood", "rise_m": 100})
    drowns = result["drowns"]
    assert drowns[27, 85] == pytest.approx(200.0)   # the basin waits for the ridge
    assert drowns[30, 89] == pytest.approx(2.0)


def test_frames_are_pictures_of_the_whole_world(world):
    event = {"kind": "impact", "lat": _lat(30), "lon": _lon(30), "diameter_m": 2000}
    first = np.asarray(cataclysm.frame_image(world, event, 0))
    last = np.asarray(cataclysm.frame_image(world, event, cataclysm.FRAMES - 1))
    assert first.shape == (H, W, 4) and last.shape == (H, W, 4)
    assert (last[..., 3] > 0).sum() > (first[..., 3] > 0).sum()
    with pytest.raises(ValueError):
        cataclysm.frame_image(world, event, 0, layer="plague")
    caption = cataclysm.caption(cataclysm.simulate(world, event), 3)
    assert caption.startswith("Impact |") and "frame 4/24" in caption


def test_the_routes_read_and_draw_without_writing(world):
    from pathlib import Path
    from studio_routes.world_reference_reads import get_cataclysm, get_cataclysm_frame
    before = {path.name: path.read_bytes() for path in Path(world).iterdir()}
    query = {"kind": ["megathrust"], "lat": [str(_lat(30))], "lon": [str(_lon(51))],
             "magnitude": ["8.5"]}
    response = get_cataclysm("w", world, query, {})
    assert response.status == 200
    body = response.body
    assert body["kind"] == "megathrust" and len(body["times"]) == cataclysm.FRAMES
    picture = get_cataclysm_frame("w", world, {**query, "frame": ["10"], "projection": ["equal-earth"]}, {})
    assert picture.status == 200 and picture.content_type == "image/png"
    assert Image.open(io.BytesIO(picture.body)).mode == "RGBA"
    bad = get_cataclysm("w", world, {"kind": ["plague"]}, {})
    assert bad.status == 400
    assert {path.name: path.read_bytes() for path in Path(world).iterdir()} == before


def test_keeping_an_event_writes_one_dated_disaster_that_undo_takes_back(world):
    from world.historical_maps import load_historical_map, update_historical_map
    event = {"kind": "impact", "lat": _lat(30), "lon": _lon(70), "diameter_m": 5000}
    kept = cataclysm.keep_in_chronicle(world, {
        "event": event, "title": "The Skyfall", "description": "A star fell on Highfold.",
        "year": "412", "era_title": "Cataclysms",
        "evidence": [{"label": "Crater", "value": "15 km"}]})
    assert kept["era_title"] == "Cataclysms" and kept["year"] == 412
    chronicle = load_historical_map(world)
    events = [row for era in chronicle["eras"] for row in era["events"]]
    assert len(events) == 1
    entry = events[0]
    assert entry["type"] == "disaster" and entry["year"] == 412 and entry["persistent"]
    assert entry["geometry"]["type"] == "area" and len(entry["geometry"]["coordinates"]) == 24
    assert entry["measured_evidence"][0]["value"] == "15 km"
    assert entry["source_event_id"].startswith("cataclysm:")
    # A second event lands in the era that spans its year.
    cataclysm.keep_in_chronicle(world, {"event": {"kind": "flood", "rise_m": 20},
                                        "title": "The Drowning", "year": 500})
    chronicle = load_historical_map(world)
    assert len(chronicle["eras"]) == 1 and len(chronicle["eras"][0]["events"]) == 2
    update_historical_map(world, {"action": "undo"})
    assert [row["title"] for row in load_historical_map(world)["eras"][0]["events"]] == ["The Skyfall"]
    for bad in ({"event": event, "title": "", "year": 1}, {"event": event, "title": "x", "year": "soon"}):
        with pytest.raises(ValueError):
            cataclysm.keep_in_chronicle(world, bad)


def test_a_flat_world_is_refused(tmp_path):
    build_world(tmp_path)
    atomic_write_json(str(tmp_path / "world_config.json"), {"seed": 7, "world_shape": "flat"})
    with pytest.raises(ValueError):
        cataclysm.reading(str(tmp_path), {"kind": "flood", "rise_m": 10})


def test_small_meteor_breaks_up_and_large_impacts_cool_the_world_without_writing(world):
    import hashlib
    from pathlib import Path
    archive = Path(world) / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).digest()
    event = {'kind': 'impact', 'lat': _lat(30), 'lon': _lon(70), 'velocity_kms': 20}
    small = cataclysm.reading(world, {**event, 'diameter_m': 20})
    assert small['facts']['airburst'] and small['facts']['crater_km'] == 0
    assert not small['terrain'] and not small['tsunami'] and not small['winter']
    assert small['facts']['sound_front_km'] == pytest.approx(79.2)
    moderate = cataclysm.reading(world, {**event, 'diameter_m': 1000})
    large = cataclysm.reading(world, {**event, 'diameter_m': 10000})
    assert 0 < moderate['winter']['peak_c'] < large['winter']['peak_c'] <= 15
    assert large['layers'] == ['event', 'winter', 'harvest']
    assert max(year['harvest_lost'] for year in large['winter']['years']) > 0
    assert hashlib.sha256(archive.read_bytes()).digest() == before


def test_a_kept_flood_and_quake_are_ordinary_replayable_terrain_edits(world):
    from world.override import apply_elevation_nudges
    from world.sphere import Grid
    observed = cataclysm.world_for(world)
    grid = Grid(W, H, observed.radius_km)
    elevation = observed.elevation_full
    flood = cataclysm.simulate(world, {'kind': 'flood', 'rise_m': 60})
    saved = apply_elevation_nudges(grid, elevation, flood['world_edits'])
    assert np.array_equal(observed.land_full & (saved <= 0), flood['drowns'] < 60)
    assert np.array_equal(apply_elevation_nudges(grid, elevation, []), elevation)
    quake = cataclysm.reading(world, {'kind': 'megathrust', 'lat': _lat(30), 'lon': _lon(70), 'magnitude': 9.4})
    up, down = quake['world_edits']
    assert up['delta_m'] > 0 > down['delta_m']
    assert abs(up['bearing_deg'] - quake['facts']['strike_deg']) < 1
    assert (up['lat'], up['lon']) != (down['lat'], down['lon'])
