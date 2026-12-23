"""Cloud kinds, km-sized cells and true shadows (TP-2).

What has to hold:

* the five kinds split the season's cloud by optical depth and put back
  together are exactly that cloud; warm heavy rain is cumulonimbus, cold
  rain a layer deck, humid air that does not rain mostly cirrus;
* a kind drawn on any map covers its own share of the sky, whether the map
  can show its cells or not, and a finer map shows them;
* the noise behind the cells never repeats, however fine it is read;
* shadows fall away from the world's own sun, further from higher cloud,
  and not at all at night;
* cumulus builds in the afternoon over land, keeps the season's mean over
  the day, and does not swing under a sun that stands still;
* a continent or region map's clouds are drawn without writing anything.
"""

import math

import numpy as np
import pytest

from world import frame_weather as fw
from world import satellite_clouds as sc

from test_satellite import _seasonal_world


def _window(lat0, lon0, km_per_px, n, radius_km=6371.0):
    r = (np.arange(n) - n / 2 + 0.5) * km_per_px
    y, x = np.meshgrid(-r, r, indexing="ij")
    lat = lat0 + np.degrees(y / radius_km)
    lon = lon0 + np.degrees(x / (radius_km * np.cos(np.radians(lat))))
    la, lo = np.radians(lat).astype(np.float32), np.radians(lon).astype(np.float32)
    cos = np.cos(la)
    return (cos * np.cos(lo), cos * np.sin(lo), np.sin(la)), lat, lon


def _calm(points):
    return [np.zeros_like(points[0])] * 3


def test_kinds_put_back_together_are_the_season_cloud(tmp_path):
    world = str(_seasonal_world(tmp_path))
    cover = sc.season_cover(world, "midsummer")
    kinds = [cover[f"kind_{name}"] for name in sc.KINDS]
    np.testing.assert_allclose(sc.combine(*kinds), cover["cover"], atol=1e-4)
    summary = sc.season_summary(world, "midsummer")
    assert set(summary["kinds"]) == set(sc.KINDS)
    assert sum(summary["kinds"].values()) >= summary["cover"] - 1e-3


def test_warm_heavy_rain_towers_and_cold_rain_lies_in_layers():
    rain = np.array([12.0, 12.0, 0.0])
    raining = sc.raining_cover(rain)
    convective = sc.convective_cover(rain)
    humid = np.array([0.0, 0.0, 0.5])
    low = np.zeros(3)
    temperature = np.array([28.0, 0.0, 10.0])
    shares = sc.kind_shares(raining, convective, humid, low, rain, temperature)
    assert shares["thunderstorm"][0] > 0.6
    assert shares["layer"][1] > 0.6 and shares["thunderstorm"][1] < 0.3
    assert shares["cirrus"][2] > shares["layer"][2]
    total = sum(shares[name] for name in sc.KINDS)
    np.testing.assert_allclose(total, 1.0, atol=1e-9)


@pytest.mark.parametrize("name", sc.KINDS)
@pytest.mark.parametrize("km_per_px", [18.7, 2.0, 0.2])
def test_a_kind_covers_its_own_share_at_every_zoom(name, km_per_px):
    # Many small windows, so the largest features (a weather system's
    # 1500 km) are sampled many times over, not once.
    look = sc.LOOKS[name]
    drawn = []
    rng = np.random.default_rng(3)
    for _ in range(400):
        lat0, lon0 = math.degrees(math.asin(rng.uniform(-0.9, 0.9))), rng.uniform(-180, 180)
        points, _lat, _lon = _window(lat0, lon0, km_per_px, 12)
        density, _field = sc.kind_density(points, look, np.full(points[0].shape, 0.3, np.float32),
                                          wind=_calm(points), radius_km=6371.0,
                                          km_per_px=km_per_px, seed=5)
        drawn.append(float(density.mean()))
    assert float(np.mean(drawn)) == pytest.approx(0.3, abs=0.05)


def test_a_finer_map_shows_the_cells_the_world_cannot():
    look = sc.LOOKS["cumulus"]
    crisp = {}
    for km_per_px in (18.7, 0.2):
        points, _lat, _lon = _window(20.0, 30.0, km_per_px, 96)
        density, _field = sc.kind_density(points, look, np.full(points[0].shape, 0.3, np.float32),
                                          wind=_calm(points), radius_km=6371.0,
                                          km_per_px=km_per_px, seed=5)
        # A cell is either there or not; a field too fine to draw is a haze.
        crisp[km_per_px] = float(((density < 0.1) | (density > 0.9)).mean())
    assert crisp[0.2] > 0.8 and crisp[18.7] < 0.5
    # The world can only show a cumulus field's clusters, never a cell.
    drawn, rest = sc.octaves(look, 18.7, smaller_than=look.cells_km)
    assert not drawn and rest == pytest.approx(1.0)
    drawn, _rest = sc.octaves(look, 0.2, smaller_than=look.cells_km)
    assert min(wave for wave, _w in drawn) < 2.0


def test_cell_noise_never_repeats():
    x = np.linspace(0.0, 1.0, 4000, dtype=np.float32)
    zero = np.zeros_like(x)
    near = sc._value_noise(x, zero, zero, 9)
    for lattice in (64.0, 256.0, 4096.0):
        far = sc._value_noise(x + np.float32(lattice), zero, zero, 9)
        assert not np.allclose(near, far)
    rng = np.random.default_rng(4)
    cells = sc._gaussian_cells(*(rng.uniform(-300, 300, 20000).astype(np.float32) for _ in range(3)), 9)
    assert abs(float(cells.mean())) < 0.05 and 0.9 < float(cells.std()) < 1.1


def test_shadows_fall_away_from_the_sun_and_not_at_night():
    # The sun overhead at (0, 0): no offset there.
    sun = np.array([1.0, 0.0, 0.0])
    east, north = sc.sun_offsets(sun, np.array([0.0]), np.array([0.0]))
    assert abs(float(east[0])) < 1e-6 and abs(float(north[0])) < 1e-6
    # West of the sub-solar point the sun stands in the east: shadows fall west.
    east, north = sc.sun_offsets(sun, np.array([0.0]), np.array([-45.0]))
    assert float(east[0]) == pytest.approx(-1.0, abs=1e-5)  # cot 45 = 1 km per km of height
    # North of it the sun is south: shadows fall north.
    east, north = sc.sun_offsets(sun, np.array([30.0]), np.array([0.0]))
    assert float(north[0]) > 0.5 and abs(float(east[0])) < 1e-6
    # Night, and a sun too low: nothing.
    east, north = sc.sun_offsets(sun, np.array([0.0, 0.0]), np.array([120.0, 87.0]))
    assert not east.any() and not north.any()
    # Higher cloud is cast further: the offset is per km of height.
    assert sc.LOOKS["cirrus"].height_km > sc.LOOKS["layer"].height_km > sc.LOOKS["cumulus"].height_km


def test_a_frame_moves_north_up_and_east_right():
    lat = np.linspace(10.0, 0.0, 50)[:, None] * np.ones((1, 50))
    lon = np.linspace(0.0, 10.0, 50)[None, :] * np.ones((50, 1))
    col_per_km, row_per_km = fw._pixels_per_km(lat, lon, 6371.0)
    assert float(np.median(col_per_km[0])) > 0 and abs(float(np.median(col_per_km[1]))) < 1e-6
    assert float(np.median(row_per_km[1])) < 0 and abs(float(np.median(row_per_km[0]))) < 1e-6


def test_cumulus_builds_in_the_afternoon_over_land_and_keeps_the_mean(tmp_path):
    world = str(_seasonal_world(tmp_path))
    cover = sc.season_cover(world, "midsummer")
    land = np.asarray(cover["land"], dtype=bool)
    day_hours = float(sc._saved_config(world).day_length_hours)
    hours = np.arange(24) * day_hours / 24.0
    day = [sc.diurnal_amounts(world, "midsummer", cover, hour) for hour in hours]
    for name in ("cumulus", "thunderstorm"):
        mean = np.mean([d[name] for d in day], axis=0)
        np.testing.assert_allclose(mean, cover[f"kind_{name}"], atol=0.03)
    # A land cell on the prime meridian: afternoon over night.
    rows, cols = np.nonzero(land & (cover["kind_cumulus"] > 0.01))
    if len(rows):
        h, w = land.shape
        lon = -180.0 + (cols + 0.5) * 360.0 / w
        pick = int(np.argmin(np.abs(lon)))
        r, c = rows[pick], cols[pick]
        # Its own afternoon against its own small hours.
        assert day[15]["cumulus"][r, c] > day[3]["cumulus"][r, c]
    # The sea hardly warms by day: its cumulus swings far less than the land's.
    def swing(where):
        return np.ptp([d["cumulus"][where] for d in day], axis=0) / cover["kind_cumulus"][where]
    sea = ~land & (cover["kind_cumulus"] > 0.01)
    ground = land & (cover["kind_cumulus"] > 0.01)
    if sea.any() and ground.any():
        assert float(np.median(swing(sea))) < 0.35 * float(np.median(swing(ground)))


def test_a_sun_that_stands_still_does_not_swing_the_cumulus(tmp_path, monkeypatch):
    world = str(_seasonal_world(tmp_path))
    cover = sc.season_cover(world, "midsummer")
    import world.sky_observatory as sky
    monkeypatch.setattr(sky, "sun_direction", lambda cfg, setup, day, hour: np.array([1.0, 0.0, 0.0]))
    morning = sc.diurnal_amounts(world, "midsummer", cover, 6.0)
    evening = sc.diurnal_amounts(world, "midsummer", cover, 18.0)
    np.testing.assert_allclose(morning["cumulus"], evening["cumulus"])
    np.testing.assert_allclose(morning["cumulus"], cover["kind_cumulus"], atol=1e-6)


def test_a_maps_clouds_are_drawn_without_writing(tmp_path):
    world = str(_seasonal_world(tmp_path))

    class Frame:
        pass

    class Stub:
        key = ("stub", 1)
        frame = Frame()

        def km_per_px(self):
            return 2.0

        def disc(self):
            return None

        def geo(self):
            points, lat, lon = _window(12.0, 10.0, 2.0, 64)
            return lat, lon

    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()}
    body = fw.clouds_webp(world, Stub(), "midsummer", 4)
    assert body[:4] == b"RIFF"
    after = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()}
    # The saved world is untouched; only the tile cache's storm list (as the
    # World sheet's clouds already keep it) may appear.
    assert {p: t for p, t in after.items() if p in before} == before
    assert all(".map-tiles" in p.parts for p in after if p not in before)


def test_the_drawing_version_redraws_old_caches(tmp_path, monkeypatch):
    world = str(_seasonal_world(tmp_path))
    now = sc.revision(world)
    monkeypatch.setattr(sc, "CLOUD_VERSION", sc.CLOUD_VERSION - 1)
    assert sc.revision(world) != now
