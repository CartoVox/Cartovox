"""The Satellite map look and its clouds: presentation only, never a saved field."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import satellite, satellite_clouds as clouds
from world.biomes import BIOMES, BIOME_INDEX
from world.config import CONFIG
from world.map_appearance import MAP_STYLES, grade_colors, style_options
from world.render import render_relief
from world.sphere import Grid

SEASONS = clouds.SEASONS


# ---------------------------------------------------------------------------
# The ground
# ---------------------------------------------------------------------------

def test_every_biome_has_a_photographic_tone():
    from world.custom_biomes import SLOT_KEYS, installed
    assert satellite.BIOME_TONES.shape == (len(BIOMES) - len(SLOT_KEYS), 3)
    with installed([{"name": "Glasswood", "kind": "conifer_forest"}]):
        ids = np.array([[BIOME_INDEX[key] for key in ("custom_1", "taiga", "built_ground")]])
        colors = satellite.land_albedo(ids, None, np.zeros(ids.shape), ids >= 0)
        assert np.array_equal(colors[0, 0], colors[0, 1])
        assert not np.array_equal(colors[0, 0], colors[0, 2])


def test_saved_albedo_follows_a_changed_host_without_rewriting_the_fields(tmp_path):
    grid = np.full((4, 8), BIOME_INDEX["custom_1"], dtype=np.int16)
    np.savez(tmp_path / "world_data.npz", biome_id=grid, land=grid >= 0,
             elevation=np.zeros(grid.shape))
    for kind, host in (("conifer_forest", "taiga"), ("desert", "hot_desert")):
        (tmp_path / "world_config.json").write_text(json.dumps({
            "custom_biomes": [{"name": "Ashland", "kind": kind}]}))
        image = satellite.native_inputs(str(tmp_path))["albedo"]
        assert np.allclose(image, satellite.BIOME_TONES[BIOME_INDEX[host]])


def test_satellite_is_a_map_look_with_its_own_water():
    assert "satellite" in MAP_STYLES
    option = next(row for row in style_options() if row["id"] == "satellite")
    assert option["label"] == "Satellite" and option["own_water"] is True
    assert not next(row for row in style_options() if row["id"] == "natural")["own_water"]
    # Class colours on the other maps are not regraded in this look.
    colours = np.array([[10, 120, 40], [200, 180, 90]], dtype=float)
    assert np.array_equal(grade_colors(colours, "satellite"), colours)


def _world(shape=(24, 48)):
    height, width = shape
    elevation = np.full(shape, -4500.0)
    land = np.zeros(shape, dtype=bool)
    land[6:18, 8:40] = True
    elevation[land] = 300.0
    elevation[6:18, 7] = -20.0   # a shallow coast to the west
    biome = np.full(shape, BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["hot_desert"]
    biome[6:18, 8:20] = BIOME_INDEX["tropical_rain"]
    canopy = np.zeros(shape, dtype=np.float32)
    canopy[6:18, 8:20] = 0.95
    blank = np.zeros(shape, dtype=bool)
    hydro = SimpleNamespace(
        lake=blank.copy(), salt_pan=blank.copy(),
        lake_id=np.full(shape, -1, dtype=np.int32),
        lake_regime_id=np.zeros(shape, dtype=np.int8),
        lake_depth_m=np.zeros(shape, dtype=np.float32),
        lake_outlet=blank.copy(), lake_nodes=[], is_river=blank.copy(),
        drainage_km2=np.zeros(shape), river_reaches=[], rivers=[], deltas=[], land=land)
    return Grid(width, height, 6371.0), elevation, land, biome, canopy, hydro


def test_satellite_relief_is_photographic_and_leaves_its_inputs_alone(tmp_path):
    grid, elevation, land, biome, canopy, hydro = _world()
    cfg = replace(CONFIG, draw_graticule=False, draw_titles=False,
                  data_map_detail_scale=1, data_map_coast_detail=0.0)
    warmth = np.ones(land.shape, np.float32)
    inputs = {"albedo": satellite.land_albedo(biome, canopy, elevation, land),
              "sea_ice": np.zeros(land.shape, np.float32), "warmth": warmth,
              "sea_floor": np.minimum(elevation, 0.0)}
    before = [array.tobytes() for array in (elevation, land, biome, canopy)]
    image = np.asarray(render_relief(grid, cfg, elevation, land, hydro, str(tmp_path / "s.png"),
                                     map_style="satellite", biome_id=biome, canopy=canopy,
                                     satellite=inputs).convert("RGB")).astype(int)
    forest, desert = image[12, 12], image[12, 30]
    deep, shallow = image[2, 30], image[12, 7]
    # Rainforest is dark green; desert is sand, brighter and redder.
    assert forest[1] > forest[0] and forest[1] > forest[2] and forest.sum() < 240
    assert desert[0] > desert[2] + 40 and desert.sum() > forest.sum() + 200
    # Deep ocean is dark blue; warm shallows are turquoise and brighter.
    assert deep[2] > deep[0] and deep.sum() < 200
    assert shallow[1] > deep[1] + 40 and shallow[2] > deep[2]
    assert before == [array.tobytes() for array in (elevation, land, biome, canopy)]


def test_turquoise_needs_warm_water():
    depth = np.array([-10.0, -10.0, -3000.0])
    colour = satellite.sea_colour(depth, np.array([1.0, 0.0, 1.0]))
    warm, cold, deep = colour
    assert warm[1] > cold[1] + 30
    assert np.allclose(satellite.sea_colour(np.array([-3000.0]), np.array([0.0]))[0], deep)


def test_grain_is_seeded_wraps_the_world_and_stays_off_at_grid_size():
    columns = 64
    sx, sy = np.meshgrid(np.linspace(0, columns, 257), np.linspace(0, 10, 41))
    a = satellite.grain(sx, sy, 16, seed=7, columns=columns)
    assert np.array_equal(a, satellite.grain(sx, sy, 16, seed=7, columns=columns))
    assert not np.array_equal(a, satellite.grain(sx, sy, 16, seed=8, columns=columns))
    # The last column is the first one again, a world later.
    assert np.allclose(a[:, 0], a[:, -1], atol=1e-6)
    assert np.abs(a).max() <= satellite.GRAIN_AMPLITUDE * 6
    assert not satellite.grain(sx, sy, 1, seed=7, columns=columns).any()


# ---------------------------------------------------------------------------
# Cloud cover from the season
# ---------------------------------------------------------------------------

def test_layer_cloud_follows_sundqvist():
    humidity = np.array([0.2, clouds.CRITICAL_HUMIDITY, 0.8, 1.0, 1.3])
    cover = clouds.layer_cover(humidity)
    assert cover[0] == 0.0 and cover[1] == 0.0
    assert 0.0 < cover[2] < 1.0 and cover[3] == 1.0 and cover[4] == 1.0
    expected = 1.0 - math.sqrt((1.0 - 0.8) / (1.0 - clouds.CRITICAL_HUMIDITY))
    assert math.isclose(cover[2], expected)


def test_rain_and_convection_follow_their_schemes():
    rain = np.array([0.0, 1.0, 10.0, 1000.0])
    convective = clouds.convective_cover(rain)
    assert convective[0] == 0.0 and convective[1] == 0.0
    assert math.isclose(convective[2], clouds.SLINGO_A + clouds.SLINGO_B * math.log(10.0))
    assert convective[3] == clouds.SLINGO_MAX
    raining = clouds.raining_cover(rain)
    assert raining[0] == 0.0 and np.all(np.diff(raining) > 0) and raining[-1] <= 1.0
    assert math.isclose(raining[1], 1.0 - math.exp(-1.0 / clouds.RAIN_COVER_MM_DAY))


def test_layers_overlap_at_random_and_high_pressure_is_clear():
    assert math.isclose(clouds.combine(np.array(.5), np.array(.5)), .75)
    assert clouds.ascent(np.array(10.0)) == 0.0 and clouds.ascent(np.array(-10.0)) == 1.0
    latitude = np.array([25.0, 25.0, 25.0, 60.0])
    low = clouds.stratocumulus_cover(np.array([-3.0, -3.0, 2.0, -3.0]), np.array([5.0, 5.0, 5.0, 5.0]),
                                     latitude, np.array([True, False, True, True]))
    assert low[0] > 0.2 and low[1] == 0.0 and low[3] == 0.0 and low[2] < low[0]


def _seasonal_world(path, *, wet_rows=slice(10, 14)):
    """A small archive with saved seasons: a wet, rising belt and dry highs."""
    height, width = 24, 48
    land = np.zeros((height, width), dtype=bool)
    land[4:20, 6:20] = True
    elevation = np.where(land, 400.0, -3000.0).astype(np.float32)
    fields = {"elevation": elevation, "land": land,
              "precip_annual": np.full((height, width), 200.0, np.float32)}
    fields["precip_annual"][wet_rows] = 3000.0
    small = (height // 2, width // 2)
    rows = slice(wet_rows.start // 2, wet_rows.stop // 2)
    for season in SEASONS:
        rain = np.full(small, 0.2, np.float32)
        rain[rows] = 3.0
        pressure = np.full(small, 8.0, np.float32)
        pressure[rows] = -8.0
        fields.update({
            f"season_{season}_temperature": np.full(small, 22.0, np.float16),
            f"season_{season}_pressure": pressure.astype(np.float16),
            f"season_{season}_wind_u": np.full(small, 6.0, np.float16),
            f"season_{season}_wind_v": np.zeros(small, np.float16),
            f"season_{season}_precip_raw": rain.astype(np.float16),
            f"season_{season}_moisture_ocean": np.where(
                np.arange(small[0])[:, None] // 1 == rows.start, 0.4, 0.1).repeat(small[1], 1).astype(np.float16),
            f"season_{season}_moisture_recycled": np.zeros(small, np.float16),
        })
    np.savez_compressed(path / "world_data.npz", **fields)
    (path / "world_config.json").write_text(json.dumps({"seed": 11}))
    return path


def test_season_cover_is_cloudy_under_rain_and_clear_under_high_pressure(tmp_path):
    world = _seasonal_world(tmp_path)
    cover = clouds.season_cover(str(world), "midsummer")
    belt = cover["cover"][5:7].mean()
    dry = np.concatenate([cover["cover"][:2], cover["cover"][-2:]]).mean()
    assert belt > 0.6 and dry < 0.4 and belt > dry + 0.35
    assert 0.0 <= cover["cover"].min() and cover["cover"].max() <= 1.0
    assert clouds.season_cover(str(world), "midsummer") is cover  # kept per revision


def test_cloud_pictures_are_caches_and_the_archive_is_untouched(tmp_path):
    world = _seasonal_world(tmp_path)
    archive = (tmp_path / "world_data.npz").read_bytes()
    first = clouds.cloud_sheet(str(world), "spring", 0, width=256)
    again = clouds.cloud_sheet(str(world), "spring", 0, width=256)
    assert first.shape == (128, 256, 4) and np.array_equal(first, again)
    drifted = clouds.cloud_sheet(str(world), "spring", 2, width=256)
    assert not np.array_equal(first, drifted)
    # More cloud over the wet belt than over the dry highs.
    alpha = first[..., 3].astype(float)
    assert alpha[52:76].mean() > alpha[:16].mean() + 30
    path = clouds.sheet_path(str(world), "spring", 0)
    assert path.parent.name == ".map-tiles" and path.suffix == ".webp"
    with Image.open(path) as picture:
        assert picture.mode == "RGBA"
    projected = clouds.cloud_layer(str(world), "spring", 0, projection="equal-earth")
    assert projected[:4] == b"RIFF"
    assert hashlib.sha256((tmp_path / "world_data.npz").read_bytes()).digest() == \
        hashlib.sha256(archive).digest()


def test_bad_season_and_frame_are_refused(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        clouds.normalise_season("monsoon")
    with pytest.raises(ValueError):
        clouds.normalise_frame(clouds.DRIFT_FRAMES)


# ---------------------------------------------------------------------------
# Storms
# ---------------------------------------------------------------------------

def test_a_storm_stands_on_its_track_for_the_date():
    track = [{"day": 10.0, "lat": 10.0, "lon": 170.0, "wind": 20.0},
             {"day": 11.0, "lat": 12.0, "lon": -170.0, "wind": 40.0}]
    lat, lon, wind = clouds.track_point(track, 10.5, 360.0)
    assert math.isclose(lat, 11.0) and math.isclose(abs(lon), 180.0) and math.isclose(wind, 30.0)
    # A date in the week either side is held at the track's end; further off, none.
    assert clouds.track_point(track, 12.5, 360.0)[0] == 12.0
    assert clouds.track_point(track, 20.0, 360.0) is None
    # Across the new year.
    assert clouds.track_point([{"day": 359.0, "lat": 5, "lon": 0}, {"day": 360.5, "lat": 7, "lon": 0}],
                              0.0, 360.0) is not None


def test_swirls_turn_cyclonically_and_mirror_across_the_equator():
    height, width = 180, 360
    lat = np.deg2rad(90 - (np.arange(height) + .5))[:, None] * np.ones((1, width))
    lon = np.deg2rad(-180 + (np.arange(width) + .5))[None, :] * np.ones((height, 1))
    north = clouds.swirl_density([{"kind": "cyclone", "lat": 20.0, "lon": 0.0, "wind": 50}],
                                 lat, lon, 1.0, 6371.0)
    south = clouds.swirl_density([{"kind": "cyclone", "lat": -20.0, "lon": 0.0, "wind": 50}],
                                 lat, lon, 1.0, 6371.0)
    assert north.max() > .9 and north[:, :90].max() == 0.0
    # The southern storm is the northern one seen in a mirror.
    assert np.allclose(south[::-1], north, atol=1e-5)
    # A planet turning the other way turns its storms the other way: the
    # northern storm mirrored east to west.
    retro = clouds.swirl_density([{"kind": "cyclone", "lat": 20.0, "lon": 0.0, "wind": 50}],
                                 lat, lon, -1.0, 6371.0)
    assert not np.allclose(retro, north, atol=1e-3)
    assert np.allclose(retro, north[:, ::-1], atol=1e-5)
    # A strong cyclone has a clear eye at its centre.
    eye = clouds.swirl_density([{"kind": "cyclone", "lat": 20.0, "lon": 0.0, "wind": 50}],
                               np.array([[math.radians(20.0)]]), np.array([[0.0]]), 1.0, 6371.0)
    assert eye[0, 0] == 0.0


def test_storm_tracks_are_read_once_per_revision(tmp_path, monkeypatch):
    from world import weather_events
    world = _seasonal_world(tmp_path)
    calls = []

    def year(world_dir, *args, **kwargs):
        calls.append(world_dir)
        return {"available": True, "events": [{"kind": "cyclone", "name": "Ada", "track": [
            {"day": 0.0, "lat": 15.0, "lon": 10.0, "wind": 40.0, "pressure": 970},
            {"day": 3.0, "lat": 20.0, "lon": 5.0, "wind": 45.0}]}]}

    monkeypatch.setattr(weather_events, "weather_events", year)
    day = clouds.season_day(str(world), "spring")
    assert day == 0.0
    storms = clouds.season_storms(str(world), "spring")
    assert [storm["name"] for storm in storms] == ["Ada"] and storms[0]["lat"] == 15.0
    # A day of this world's own length on: a third of the way along.
    day_hours = clouds._saved_config(str(world)).day_length_hours
    assert clouds.season_storms(str(world), "spring", day_hours)[0]["lat"] == round(15.0 + 5.0 / 3.0, 3)
    summary = clouds.season_summary(str(world), "spring")
    assert len(calls) == 1
    # Every season's day, for the date shared with the Weather year and Sky.
    assert summary["season_days"]["spring"] == day
    assert set(summary["season_days"]) <= set(clouds.SEASONS) and summary["year_days"] > 0
    kept = next((tmp_path / ".map-tiles").glob("storms-*.json"))
    assert "pressure" not in kept.read_text()


# ---------------------------------------------------------------------------
# Night side, town lights and edge glow
# ---------------------------------------------------------------------------

def _sky(tilt=23.44):
    from world import sky_observatory
    cfg = replace(CONFIG, axial_tilt_deg=tilt, day_length_hours=24.0, year_length_days=360.0,
                  orbital_eccentricity=0.0, longitude_of_periapsis_deg=90.0,
                  illumination_mode="rotating")
    return cfg, sky_observatory.clean({})


def _solstice(cfg):
    from world.calendar import day_for_solar_longitude
    return day_for_solar_longitude(90.0, cfg.year_length_days, 0.0, 0.0)


def test_the_terminator_stands_where_the_tilt_and_hour_put_it():
    from world import satellite_overlays as overlays
    from world.sky_observatory import sun_direction
    cfg, setup = _sky()
    day = _solstice(cfg)
    noon = sun_direction(cfg, setup, day, 12.0)
    # Northern midsummer noon on the prime meridian: the sun overhead at the
    # tropic, the terminator through the equator a quarter turn either side.
    assert math.isclose(float(overlays.sun_elevation(23.44, 0.0, noon)), 90.0, abs_tol=0.05)
    for lon in (90.0, -90.0):
        assert abs(float(overlays.sun_elevation(0.0, lon, noon))) < 0.05
    assert overlays.darkness(overlays.sun_elevation(0.0, 0.0, noon)) == 0.0
    assert overlays.darkness(overlays.sun_elevation(0.0, 180.0, noon)) == 1.0
    # Polar day in the north, polar night in the south, at any hour.
    for hour in (0.0, 6.0, 12.0, 18.0):
        sun = sun_direction(cfg, setup, day, hour)
        assert overlays.darkness(overlays.sun_elevation(80.0, 180.0, sun)) == 0.0
        assert overlays.darkness(overlays.sun_elevation(-80.0, 0.0, sun)) == 1.0
    # Midnight on the prime meridian puts the sun over the antimeridian; six
    # in the morning puts it a quarter turn east, where the day is older.
    midnight = sun_direction(cfg, setup, day, 0.0)
    assert overlays.darkness(overlays.sun_elevation(0.0, 0.0, midnight)) == 1.0
    morning = sun_direction(cfg, setup, day, 6.0)
    assert math.isclose(math.degrees(math.atan2(morning[1], morning[0])), 90.0, abs_tol=0.05)
    # Twilight is a band, not a line: part dark just past the terminator.
    assert 0.0 < overlays.darkness(-4.0) < 1.0
    # An upright world's sun keeps to the equator all year.
    cfg, setup = _sky(tilt=0.0)
    sun = sun_direction(cfg, setup, _solstice(cfg), 12.0)
    assert abs(math.degrees(math.asin(sun[2]))) < 0.05


def _lit_world(path):
    world = _seasonal_world(path)
    summary = {
        "cradles": [{"row": 12, "col": 24, "lat": 0.0, "lon": 0.0}],
        "towns": [{"row": 12, "col": 0, "lat": 0.0, "lon": -179.9},
                  {"row": 6, "col": 30, "lat": 30.0, "lon": 45.0, "population": 90000}],
    }
    (path / "world_summary.json").write_text(json.dumps(summary))
    return world


def test_town_lights_are_sized_by_residents_and_wrap_the_date_line(tmp_path):
    from world import satellite_overlays as overlays
    world = _lit_world(tmp_path)
    lights = overlays.town_lights(str(world))
    # The saved number, then the tiers' design figures (a capital's 12,000,
    # a town's 800) within a factor of two either way.
    assert [light["source"] for light in lights] == ["saved", "standing", "standing"]
    assert lights[0]["residents"] == 90000.0
    assert 6000.0 <= lights[1]["residents"] <= 24000.0 and 400.0 <= lights[2]["residents"] <= 1600.0
    assert lights[1]["capital"] and not lights[2]["capital"]
    big, capital, town = (overlays.light_size(light["residents"]) for light in lights)
    assert big[0] > capital[0] > town[0] and big[1] > capital[1] > town[1]
    field = overlays.light_field(lights, [[(-30.0, 10.0), (30.0, 10.0)]], 1024, 512)
    # Brightest on the capital itself.
    assert field[255:257, 511:513].max() == field[245:267, 500:524].max() > 0.5
    # A town beside the date line glows on both edges of the sheet.
    assert field[255, 0] > 0.05 and field[255, 1023] > 0.05
    # The road is a faint thread.
    assert 0.0 < field[227, 512 - 40] < 0.3


def _ranked_world(path, towns, centres=()):
    world = _seasonal_world(path)
    summary = {"cradles": [{"row": 12, "col": 24, "lat": 0.0, "lon": 0.0, "suitability": 0.9}],
               "secondary_centres": list(centres), "towns": list(towns)}
    (path / "world_summary.json").write_text(json.dumps(summary))
    return world


def _town(lon, **fields):
    return {"row": 12, "col": 30, "lat": 5.0, "lon": float(lon), **fields}


def _residents_by_lon(world):
    from world import satellite_overlays as overlays
    return {light["lon"]: (light["residents"], light["source"]) for light in overlays.town_lights(str(world))}


def test_towns_of_one_tier_are_lit_by_how_well_they_were_placed(tmp_path):
    from world import satellite_overlays as overlays
    world = _ranked_world(tmp_path, [_town(10, suitability=0.2), _town(20, suitability=0.5),
                                     _town(30, suitability=0.8), _town(40, suitability=0.5, port=True)],
                          centres=[_town(50, suitability=0.1), _town(60, suitability=0.7)])
    lit = _residents_by_lon(world)
    towns = [lit[float(lon)][0] for lon in (10, 20, 30, 40)]
    assert all(lit[float(lon)][1] == "standing" for lon in (10, 20, 30, 40, 50, 60))
    # Better ground, more people; a port stands above the same ground inland.
    assert towns[0] < towns[1] < towns[3] < towns[2]
    radii = [overlays.light_size(people)[0] for people in towns]
    assert radii[0] < radii[1] < radii[3] < radii[2]
    # Within a factor of two of the tier's figure, so the best town is never
    # far brighter than the least regional centre.
    assert all(400.0 <= people <= 1600.0 for people in towns)
    assert all(1500.0 <= lit[float(lon)][0] <= 6000.0 for lon in (50, 60))
    assert max(towns) <= 1.1 * min(lit[50.0][0], lit[60.0][0])


def test_towns_with_nothing_to_rank_them_by_still_differ_and_keep_their_light(tmp_path):
    world = _ranked_world(tmp_path, [_town(10), _town(20), _town(30, suitability=0.4)])
    first = _residents_by_lon(world)
    towns = [first[float(lon)][0] for lon in (10, 20, 30)]
    assert len(set(towns)) == 3 and all(400.0 <= people <= 1600.0 for people in towns)
    # The same towns are lit alike on every reading: nothing is random.
    assert _residents_by_lon(world) == first


def test_a_saved_number_beats_a_city_plan_beats_lore_beats_standing(tmp_path, monkeypatch):
    from test_lore_import import source
    from test_typed_lore_import import choice, save
    from world import city_document, satellite_overlays as overlays
    world = _ranked_world(tmp_path, [_town(10, suitability=0.2, population=40000), _town(20, suitability=0.4),
                                     _town(30, suitability=0.6), _town(40, suitability=0.5)])
    before = overlays.revision(str(world))
    files = [source("towns.csv", "title,kind,body,population\n"
                                 "Ashford,place,A ford.,\"about 5,000 souls\"\n"
                                 "Bree,place,A crossroads.,2.5k\n"
                                 "Crail,place,A harbour.,9000\n")]
    batch = save(world, files, {"1": choice("place"), "2": choice("place"), "3": choice("place")})["id"]
    # t1 keeps its saved number, t2 has a city plan, t3 only its lore.
    merges = {f"{batch}:1": {"entity": "cities:t1"}, f"{batch}:2": {"entity": "cities:t2"},
              f"{batch}:3": {"entity": "cities:t3"}}
    (tmp_path / "lore_merges.json").write_text(json.dumps({"schema_version": 1, "merges": merges}))
    planned = [{"id": "t2", "place_id": "t2", "population": 0, "target": 60000},
               {"id": "t1", "place_id": "t1", "population": 12000, "target": 20000}]
    monkeypatch.setattr(city_document, "listing", lambda world_dir=None: planned)
    lit = _residents_by_lon(world)
    assert lit[10.0] == (40000.0, "saved")
    assert lit[20.0] == (60000.0, "city plan")
    assert lit[30.0] == (9000.0, "lore")
    # Third of four by its ground: above the tier's 800, below its best.
    assert lit[40.0] == (pytest.approx(800.0 * 2.0 ** 0.25), "standing")
    assert overlays.revision(str(world)) != before
    # A city's placed people stand before its target; without the plan, the lore.
    planned[1]["place_id"] = planned[1]["id"] = "t3"
    assert _residents_by_lon(world)[30.0] == (12000.0, "city plan")
    monkeypatch.setattr(city_document, "listing", lambda world_dir=None: [])
    assert _residents_by_lon(world)[20.0] == (2500.0, "lore")


@pytest.mark.parametrize("text, people", [("900", 900.0), ("about 12,000", 12000.0), ("5k", 5000.0),
                                          ("2.5 million", 2.5e6), (["1 200", "souls"], 1200.0),
                                          ("1,200, and 30 in the hamlets", 1200.0),
                                          ("unknown", None), ("0", None)])
def test_a_lore_population_is_read_as_an_author_writes_it(text, people):
    from world.satellite_overlays import people_written
    assert people_written(text) == people


def test_night_darkens_the_far_side_and_lights_only_its_towns(tmp_path):
    from world import satellite_overlays as overlays
    world = _lit_world(tmp_path)
    archive = (tmp_path / "world_data.npz").read_bytes()
    # Midnight on the prime meridian: the capital at 0° in the dark, the town
    # by the date line in daylight.
    night = overlays.night_sheet(str(world), "spring", 0.0, width=1024).astype(int)
    assert night.shape == (512, 1024, 4)
    capital, beside = night[255, 511], night[255, 511 + 40]
    assert capital[3] > beside[3] and capital[0] > capital[2] + 60
    assert beside[3] > 180 and beside[2] > beside[0]
    assert night[255, 0][3] < 30
    noon = overlays.night_sheet(str(world), "spring", 12.0, width=1024)
    assert noon[255, 511][3] < 30 and noon[255, 0][3] > 180
    with pytest.raises(ValueError):
        overlays.normalise_hour(99, 24.0)
    summary = overlays.night_summary(str(world), "spring")
    assert summary["towns"] == 3 and summary["available"] and not summary["fixed_sun"]
    # The Planet is lit by the same sun: at each step of the day the point
    # it names has the sun overhead in the night picture's own geometry.
    from world.satellite_clouds import season_day
    from world.sky_observatory import saved_sky, sun_direction
    cfg, setup = saved_sky(str(world))
    assert len(summary["subsolar"]) == overlays.HOUR_STEPS
    for step in (0, 17, 24, 40):
        sun = sun_direction(cfg, setup, season_day(str(world), "spring") or 0.0,
                            step * cfg.day_length_hours / overlays.HOUR_STEPS)
        lat, lon = summary["subsolar"][step]
        assert overlays.sun_elevation(lat, lon, sun) > 89.9
    assert (tmp_path / "world_data.npz").read_bytes() == archive


def test_edge_glows_round_a_curved_limb_and_vignettes_a_rectangle():
    from world import satellite_overlays as overlays
    curved, margin = overlays.edge_sheet("equal-earth", width=512)
    h, w = curved.shape[:2]
    alpha = curved[..., 3].astype(int)
    # Glow just beyond the equator's limb, none at the box's far corner or
    # over the middle of the world.
    assert alpha[h // 2, margin - 3] > 20
    assert alpha[0, 0] == 0 and alpha[h // 2, w // 2] == 0
    flat, margin = overlays.edge_sheet("equirectangular", width=512)
    alpha = flat[..., 3].astype(int)
    assert alpha[flat.shape[0] // 2, flat.shape[1] // 2] == 0
    assert alpha[margin + 1, margin + 1] > 40 and alpha[0, 0] == 0
    assert flat[..., :3].max() == 0
    assert overlays.edge_layer("mollweide")[:4] == b"RIFF"


def test_the_browser_and_server_agree_on_the_edge_margin():
    from pathlib import Path
    from world import satellite_overlays as overlays
    script = (Path(__file__).resolve().parents[1] / "web" / "map-satellite.js").read_text()
    assert f"const EDGE_MARGIN = {overlays.EDGE_MARGIN};" in script


def test_a_download_carries_the_layers_being_looked_at(tmp_path):
    import io
    from world import satellite_overlays as overlays
    world = _lit_world(tmp_path)
    sheet = io.BytesIO()
    Image.new("RGB", (256, 128), (90, 140, 60)).save(sheet, format="PNG")
    out = Image.open(io.BytesIO(overlays.composite_png(
        str(world), sheet.getvalue(), night=("spring", 0.0), edge=True))).convert("RGB")
    assert out.size == (256, 128)
    # Midnight on the prime meridian: the middle of the sheet is darker than
    # its edges by the date line.
    assert sum(out.getpixel((128, 80))) < sum(out.getpixel((3, 80))) - 100


def test_lights_fall_only_on_settlements_and_only_in_the_dark(tmp_path):
    from world import satellite_overlays as overlays
    from world.sky_observatory import saved_sky, sun_direction
    world = _lit_world(tmp_path)
    width, height = 1024, 512
    night = overlays.night_sheet(str(world), "spring", 0.0, width=width).astype(int)
    cfg, setup = saved_sky(str(world))
    sun = sun_direction(cfg, setup, clouds.season_day(str(world), "spring") or 0.0, 0.0)
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    elevation = overlays.sun_elevation(lat[:, None], lon[None, :], sun)
    # Warm light where the night is otherwise blue: only within a glow's
    # reach of a settlement, and never where the sun is up.
    warm = (night[..., 0] > night[..., 2] + 40) & (night[..., 3] > 60)
    assert warm.any()
    assert not (warm & (elevation > overlays.TWILIGHT_DAY_DEG)).any()
    rows, cols = np.nonzero(warm & (elevation < overlays.TWILIGHT_NIGHT_DEG))
    near = np.zeros(rows.shape, bool)
    reach = overlays.LIGHT_RADIUS_MAX_PX * 2.5 * width / overlays.SHEET_WIDTH + 1
    for light in overlays.town_lights(str(world)):
        x = (light["lon"] + 180.0) / 360.0 * width
        y = (90.0 - light["lat"]) / 180.0 * height
        across = np.abs(cols + 0.5 - x)
        near |= np.hypot(np.minimum(across, width - across), rows + 0.5 - y) <= reach
    assert rows.size and near.all()
    # Both towns on the dark side are lit at their own pixels; the one by
    # the date line, in daylight, is not.
    for lat_deg, lon_deg in ((0.0, 0.0), (30.0, 45.0)):
        row = int((90.0 - lat_deg) / 180.0 * height)
        col = int((lon_deg + 180.0) / 360.0 * width)
        assert warm[row - 2:row + 3, col - 2:col + 3].any()
    assert not warm[:, :8].any() and not warm[:, -8:].any()


# ---------------------------------------------------------------------------
# Memory: the Satellite look's drawings keep to their working planes
# ---------------------------------------------------------------------------

def _peak_mb(call):
    import tracemalloc
    tracemalloc.start()
    try:
        call()
        return tracemalloc.get_traced_memory()[1] / 1e6
    finally:
        tracemalloc.stop()


@pytest.fixture
def year_world(tmp_path):
    """A 720 x 360 world with a saved year, its readers' imports warmed on a
    small one so the peaks measured are the drawings' own arrays."""
    from test_weather_year import build_world
    from world import weather_events
    warm = tmp_path / "warm"
    warm.mkdir()
    build_world(str(warm))
    weather_events.weather_events(str(warm))
    satellite.scaled_inputs(str(warm), 2)
    world = tmp_path / "world"
    world.mkdir()
    return str(build_world(str(world), height=360, width=720))


def test_reading_the_storm_year_holds_no_native_grid(year_world):
    from world import weather_year
    from world.weather_events import weather_events
    # Was ~40 MB here: a native-resolution grid and its smoothing planes for
    # a layer the storms never read, and every genesis window's potential map.
    # Read as the Satellite look reads it (world/satellite_clouds.py): the
    # storms alone. The year's extremes (97b6a219c) and its ice and blooms
    # (28490b43d) took this read to 63 MB until storm-only readers left them.
    assert _peak_mb(lambda: weather_events(year_world, storms_only=True)) < 22
    year = weather_year.load_year(year_world)
    assert callable(year.land_pull_source)
    assert year.itcz_land_pull.shape == year.shape
    assert not callable(year.land_pull_source)


def test_satellite_inputs_are_carried_a_plane_at_a_time(year_world):
    # Was ~39 MB (native) and ~59 MB (2x, in float64) on this world.
    assert _peak_mb(lambda: satellite.native_inputs(year_world)) < 31
    scaled = {}
    assert _peak_mb(lambda: scaled.update(satellite.scaled_inputs(year_world, 2))) < 45
    assert {key: value.dtype for key, value in scaled.items()} == {
        key: np.dtype(np.float32) for key in ("albedo", "sea_ice", "warmth", "sea_floor", "grain")}
    from world.upsample import upsample_continuous
    native = satellite.native_inputs(year_world)
    assert np.array_equal(scaled["albedo"][..., 1],
                          upsample_continuous(native["albedo"][..., 1], 2).astype(np.float32))


def test_a_cloud_sheet_is_drawn_in_bands(tmp_path):
    world = _seasonal_world(tmp_path)
    clouds.cloud_sheet(str(world), "spring", 0, width=64)
    # A 1024-wide sheet's whole float64 plane is 4 MB; drawn whole, the
    # sheet held dozens of them.
    assert _peak_mb(lambda: clouds.cloud_sheet(str(world), "spring", 0, width=1024)) < 40


def _snowy_world(path):
    """Land whose northern half is snowy in midwinter only, with a cap that
    is white all year."""
    from world.snow_reflection import FIELDS, VERSION_FIELD
    height, width = 24, 48
    land = np.zeros((height, width), dtype=bool)
    land[2:22, 8:40] = True
    fields = {"elevation": np.where(land, 300.0, -2000.0).astype(np.float32), "land": land,
              VERSION_FIELD: np.int64(1)}
    for name in FIELDS:
        cover = np.zeros((height, width), np.float32)
        cover[2:5] = 1.0                       # the cap: white in every season
        if "midwinter" in name:
            cover[5:12] = 0.9                  # winter snow on the north
        fields[name] = cover
    np.savez_compressed(path / "world_data.npz", **fields)
    return path


def test_the_ground_keeps_the_years_least_snow_and_the_season_lays_its_own(tmp_path):
    import io
    from world import satellite, satellite_overlays as overlays
    world = str(_snowy_world(tmp_path))
    albedo = satellite.native_inputs(world)["albedo"]
    # The cap is white on the ground; winter's snow is not.
    assert albedo[3, 20].min() > 220 and albedo[8, 20].max() < 200
    winter = overlays.season_snow(world, "midwinter")
    assert winter[8, 20] == pytest.approx(0.9) and winter[3, 20] == 0 and winter[15, 20] == 0
    assert winter[8, 2] == 0                  # sea takes none
    assert not overlays.season_snow(world, "midsummer").any()
    sheet = overlays.snow_sheet(world, "midwinter", width=256)
    assert sheet[int(8.5 / 24 * 128), 128, 3] > 180 and sheet[100, 128, 3] == 0
    assert not overlays.snow_sheet(world, "midsummer", width=256)[..., 3].any()
    summary = overlays.snow_summary(world, "midwinter")
    assert summary["available"] and 0.3 < summary["land_share"] < 0.45
    # A download in midwinter carries the snow, under everything else.
    plain = io.BytesIO()
    Image.new("RGB", (256, 128), (60, 90, 40)).save(plain, format="PNG")
    out = Image.open(io.BytesIO(overlays.composite_png(world, plain.getvalue(), snow="midwinter"))).convert("RGB")
    assert min(out.getpixel((128, 45))) > 180 and out.getpixel((128, 100)) == (60, 90, 40)


def test_a_world_without_seasonal_snow_lays_none(tmp_path):
    from world import satellite_overlays as overlays
    world = _seasonal_world(tmp_path)
    assert overlays.season_snow(str(world), "midwinter") is None
    assert not overlays.snow_sheet(str(world), "midwinter", width=128)[..., 3].any()
    assert overlays.snow_summary(str(world), "midwinter") == {"available": False}
