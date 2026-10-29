"""The Satellite map look and its clouds: presentation only, never a saved field."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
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
    assert satellite.BIOME_TONES.shape == (len(BIOMES), 3)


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
