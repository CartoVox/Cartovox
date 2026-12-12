"""Hazard and weather-climate maps read from a saved world (world/hazard_maps.py)."""

import io
import json
import os
import tempfile
import unittest

import numpy as np
from PIL import Image

from world import hazard_maps as hm
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.map_catalog import (
    MAP_EVIDENCE_CLASS_BY_ID, MAP_SPECIFIC_LIMITATIONS, STATIC_MAP_VIEWS)
from world.upsample import SCALED_VIEW_REGISTRY

H, W = 360, 720
SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def _world(root):
    """A sea in the west, a continent in the east, a subduction seam offshore.

    Half-degree cells, rows north to south. The continent spans columns
    300 to 649; the seam runs down columns 296-297, just offshore, between the ocean plate
    (0) and the continental plate (1). A collision seam crosses the
    continent at column 500. The north is cold, the tropics hot; tropical
    land has a wet summer and a wind that turns round.
    """
    rows, cols = np.indices((H, W))
    lat = 90.0 - (rows + 0.5) * 180.0 / H
    land = (cols >= 300) & (cols < 650)
    elevation = np.where(land, 180.0 + 0.8 * (cols - 300), -3800.0)
    elevation[land & (cols < 315)] = 12.0          # a low coastal plain
    elevation = elevation.astype(np.float32)
    plate = np.where(cols < 297, 0, np.where(cols < 501, 1, 2)).astype(np.int16)
    boundary = np.zeros((H, W), dtype=np.int8)
    boundary[:, 296:298] = hm.SUBDUCT
    boundary[:, 500:502] = hm.COLLIDE
    intensity = np.where(boundary > 0, 0.9, 0.0).astype(np.float32)
    temp_annual = (28.0 - 0.55 * np.abs(lat)).astype(np.float32)
    temp_annual[land] -= 0.0065 * np.maximum(elevation[land], 0.0)
    fields = {
        "elevation": elevation, "land": land, "plate_id": plate,
        "boundary_type": boundary, "boundary_intensity": intensity,
        "temp_annual": temp_annual,
        "temp_warmest": (temp_annual + 8.0).astype(np.float32),
        "temp_coldest": (temp_annual - 8.0).astype(np.float32),
        "precip_annual": np.where(land, 900.0, 1100.0).astype(np.float32),
        "aridity": np.where(land & (cols > 550), 0.15, 1.6).astype(np.float32),
        "canopy": np.where(land & (cols < 550), 0.5, 0.02).astype(np.float32),
        "wind_u": np.full((H, W), -3.0, dtype=np.float32),
        "wind_v": np.zeros((H, W), dtype=np.float32),
        "sst_anomaly": np.where(~land & (cols > 275), -1.5, 0.0).astype(np.float32),
        "salt_pan": np.zeros((H, W), dtype=bool),
        "lake": np.zeros((H, W), dtype=bool),
        "is_river": np.zeros((H, W), dtype=bool),
        "drainage_km2": np.zeros((H, W), dtype=np.float32),
        "ice_fraction": np.zeros((H, W), dtype=np.float32),
    }
    # Half-resolution seasons, as the climate saves them.
    hr, hc = np.indices((H // 2, W // 2))
    hlat = 90.0 - (hr + 0.5) * 180.0 / (H // 2)
    hland = (hc >= 150) & (hc < 325)
    tropics = hland & (np.abs(hlat) < 22.0)
    for index, season in enumerate(SEASONS):
        # +1 in the northern summer, -1 in the northern winter.
        phase = np.cos(np.pi * (index - 2) / 2.0)
        temperature = (28.0 - 0.55 * np.abs(hlat)
                       + phase * 0.45 * hlat * (1.0 + hland))
        rain = np.full(hlat.shape, 1.0)
        rain[tropics] = 1.0 + 3.0 * max(phase, 0.0)
        u = np.full(hlat.shape, -4.0)
        u[tropics] = -6.0 * phase + 0.5
        fields[f"season_{season}_temperature"] = temperature.astype(np.float16)
        fields[f"season_{season}_precip_raw"] = rain.astype(np.float16)
        fields[f"season_{season}_wind_u"] = u.astype(np.float16)
        fields[f"season_{season}_wind_v"] = np.zeros(hlat.shape, np.float16)
        fields[f"season_{season}_pressure"] = np.zeros(hlat.shape, np.float16)
    np.savez_compressed(os.path.join(root, "world_data.npz"), **fields)
    with open(os.path.join(root, "world_config.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"width": W, "height": H, "radius_km": 6371.0,
                   "seed": 11}, handle)
    return fields


class HazardMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.world = cls._tmp.name
        cls.fields = _world(cls.world)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    # -- seismic -----------------------------------------------------------

    def test_seismic_hazard_is_high_at_seams_and_quiet_in_the_interior(self):
        data = hm.seismic(self.world)
        classes = data["classes"]
        self.assertGreaterEqual(int(classes[180, 297]), 3)
        self.assertGreaterEqual(int(classes[180, 500]), 2)
        self.assertEqual(int(classes[180, 400]), 0)
        self.assertTrue(np.all((data["score"] >= 0.0) & (data["score"] <= 1.0)))

    def test_subduction_reaches_further_behind_the_trench(self):
        score = hm.seismic(self.world)["score"]
        # The continent is the overriding side: 200 km in, it still shakes;
        # 200 km out over the sinking ocean plate, it barely does.
        cell_km = 2 * np.pi * 6371.0 / W
        steps = int(round(200.0 / cell_km))
        self.assertGreater(score[180, 297 + steps], 2.0 * score[180, 296 - steps])

    def test_focal_zones_deepen_inland_of_a_subduction_seam(self):
        foci = hm.seismic(self.world)["foci"]
        depths = {focus["depth"] for focus in foci}
        self.assertTrue({"focus_shallow", "focus_intermediate"} <= depths)
        factor = hm.seismic(self.world)["factor"]
        intermediate = [f for f in foci if f["depth"] == "focus_intermediate"]
        self.assertTrue(all(f["col"] * factor > 298 for f in intermediate))

    def test_classification_is_deterministic(self):
        first = hm._seismic_cached.__wrapped__(
            os.path.realpath(self.world), ("a",))
        second = hm._seismic_cached.__wrapped__(
            os.path.realpath(self.world), ("b",))
        np.testing.assert_array_equal(first["classes"], second["classes"])

    # -- tsunami -----------------------------------------------------------

    def test_low_coast_facing_the_seam_is_exposed(self):
        classes = hm.tsunami(self.world)["classes"]
        self.assertGreaterEqual(int(classes[180, 300]), 2)
        self.assertEqual(int(classes[180, 450]), 0)         # inland
        self.assertEqual(int(classes[180, 296]), 9)         # the seam at sea

    # -- snow --------------------------------------------------------------

    def test_snow_cycle_follows_the_hydrology_rule(self):
        temperature = np.array([[-10.0], [-2.0], [5.0], [-2.0]])
        precip = np.full((4, 1), 400.0)
        middle, end = hm.snow_cycle(
            temperature, precip, np.full(4, 0.25), melt_base_c=0.0,
            melt_factor=3.0, year_days=365.0, cycles=4)
        self.assertGreater(middle[0, 0], 0.0)
        self.assertEqual(end[2, 0], 0.0)        # a 5 C summer melts it all

    def test_snow_classes_follow_the_tester_scale(self):
        data = hm.snow(self.world)
        land = self.fields["land"]
        peak = data["peak_cm"]
        depth = data["depth_class"]
        bounds = hm.SNOW_DEPTH_BOUNDS_CM
        for value in np.unique(depth[land & ~data["lasting"]]):
            if value == 0:
                continue
            chosen = peak[(depth == value) & ~data["lasting"]]
            self.assertTrue(np.all(chosen >= bounds[value - 1] - 1e-6))
            if value < len(bounds):
                self.assertTrue(np.all(chosen < bounds[value] + 1e-6))
        self.assertTrue(np.all(data["months"][~land] == 0))
        self.assertTrue(np.all((data["months"] >= 0) & (data["months"] <= 12)))
        # Cold north has snow, the tropics none.
        self.assertGreater(int(data["months"][20, 450]), 0)
        self.assertEqual(int(data["months"][180, 450]), 0)

    # -- monsoon -----------------------------------------------------------

    def test_monsoon_needs_the_wind_to_turn(self):
        classes = hm.monsoon(self.world)["classes"]
        self.assertGreaterEqual(int(classes[150, 450]), 2)
        self.assertTrue(np.all(classes[~self.fields["land"]] == 0))

    # -- storms ------------------------------------------------------------

    def test_storm_indices_are_bounded_and_land_hazards_stay_on_land(self):
        data = hm.storms(self.world)
        land = self.fields["land"]
        for key in hm.STORM_VARIANTS:
            values = data[key]
            self.assertTrue(np.all((values >= 0.0) & (values <= 1.0)), key)
        for key in ("thunderstorms", "tornadoes", "dust", "blizzards"):
            self.assertTrue(np.all(data[key][~land] == 0.0), key)
        # The dry, bare, windy east raises dust; the wooded west does not.
        self.assertGreater(float(data["dust"][180, 600]),
                           float(data["dust"][180, 400]))

    def test_storms_and_snow_read_the_seasons_one_shared_reading(self):
        """The storm map read the half-resolution seasons at each cell's
        height by the lapse rate, as the calendar and Köppen did, and the
        snow map took the annual mean's fine detail instead, which is closer
        to the seasons a build solves (land RMSE 0.18, 0.08 and 0.04 °C
        against 0.24, 0.11 and 0.10 on the compact 576601 and 60613 and Dim
        Star 576601 worlds). Both read the snow map's reading now, the one
        every season reader makes (seasonal_temperature), and the monsoon
        reads the frames on their own grid."""
        from world.grid_sampling import box_grid
        from world.koppen import _resize_continuous
        from world.seasonal_temperature import season_temperature_grids
        fields = hm._fields(self.world)
        shape = fields["land"].shape
        temperature, _rain, _weights = hm._season_rates(fields, self.world, shape)
        grids = season_temperature_grids(fields)
        np.testing.assert_array_equal(temperature, np.stack([grids[s] for s in hm.SEASONS]))
        # The snow map's own arithmetic, as it was written.
        annual = np.asarray(fields["temp_annual"], dtype=float)
        frames = fields["season_midwinter_temperature"].shape
        coarse = _resize_continuous(box_grid(annual, frames).astype(float), shape)
        snow = np.stack([_resize_continuous(np.asarray(fields[f"season_{s}_temperature"], float), shape)
                         for s in hm.SEASONS]) + (annual - coarse)[None]
        np.testing.assert_array_equal(temperature, snow)
        native, _rain, _weights = hm._season_rates(fields, self.world, frames)
        np.testing.assert_array_equal(native[0], np.asarray(fields["season_midwinter_temperature"], float))

    # -- catalogue, rendering and readings ---------------------------------

    def test_every_view_is_catalogued_with_a_short_description(self):
        rows = {row["id"]: row for row in STATIC_MAP_VIEWS}
        for view_id in hm.HAZARD_VIEW_IDS:
            self.assertIn(view_id, SCALED_VIEW_REGISTRY)
            self.assertIn(MAP_EVIDENCE_CLASS_BY_ID[view_id],
                          {"heuristic", "deterministic_derivative"})
            self.assertIn(view_id, MAP_SPECIFIC_LIMITATIONS)
            self.assertLessEqual(len(rows[view_id]["description"].split()), 15)

    def test_every_view_renders_with_a_key(self):
        for view_id in hm.HAZARD_VIEW_IDS:
            if view_id == "tropical_cyclones":
                continue        # covered below; it needs the weather year
            spec = dynamic_map_spec(self.world, view_id)
            self.assertIsNotNone(spec, view_id)
            self.assertTrue(spec.get("categories") or spec.get("variants"),
                            view_id)
            for row in spec.get("categories") or []:
                self.assertLessEqual(len(row.get("description", "").split()),
                                     15, row)
            for variant in spec.get("variants") or [None]:
                body = render_dynamic_map(
                    self.world, view_id,
                    variant=variant["key"] if variant else None)
                image = Image.open(io.BytesIO(body))
                self.assertEqual(image.size, (W, H))

    def test_cyclone_density_is_counted_per_decade(self):
        data = hm.cyclones(self.world)
        self.assertTrue(np.all(data["passages"] >= 0.0))
        self.assertTrue(np.all(data["severe"] <= data["passages"] + 1e-9))
        again = hm._draw_cyclones(os.path.realpath(self.world))
        np.testing.assert_array_equal(data["passages"], again["passages"])
        body = render_dynamic_map(self.world, "tropical_cyclones",
                                  variant="passages")
        self.assertEqual(Image.open(io.BytesIO(body)).size, (W, H))

    def test_hover_and_inspector_readings(self):
        from world.hover_reading import read_point
        lat = 90.0 - 180.5 * 180.0 / H
        lon = 297.5 / W * 360.0 - 180.0
        reading = read_point(self.world, lat, lon, None, "seismic_hazard")
        self.assertIn("seismic hazard", reading["hazard"]["line"])
        plain = read_point(self.world, lat, lon, None, "koppen")
        self.assertNotIn("hazard", plain)
        hazards = hm.cell_hazards(self.world, 180, 300)
        self.assertIn("seismic", hazards)
        self.assertIn("tsunami", hazards)


if __name__ == "__main__":
    unittest.main()


def test_first_dossier_in_a_new_session_reuses_cyclone_tracks_until_weather_changes(tmp_path, monkeypatch):
    from world import kept_answers, map_tiles, map_tile_pool, underworld, weather_events

    _world(tmp_path)
    reads = []
    original = weather_events._genesis_windows

    def windows(*args, **kwargs):
        reads.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(weather_events, "_genesis_windows", windows)
    monkeypatch.setattr(kept_answers, "map_catalog", lambda *_: {})
    monkeypatch.setattr(kept_answers, "held", lambda *_, **__: True)
    monkeypatch.setattr(map_tiles, "keep_source", lambda _: True)
    monkeypatch.setattr(map_tile_pool, "target", lambda _: None)
    monkeypatch.setattr(underworld, "world_underworld", lambda _: {})
    kept_answers.warm(tmp_path.name, str(tmp_path))
    assert len(reads) == 1
    first = hm.cyclones(str(tmp_path))
    # A change outside the renderer's inputs must not retrace the storms.
    (tmp_path / "divisions.json").write_text('{"revision":1}')
    hm._cyclones_cached.cache_clear()
    reopened = hm.cyclones(str(tmp_path))
    assert len(reads) == 1
    np.testing.assert_array_equal(first["passages"], reopened["passages"])
    np.testing.assert_array_equal(first["severe"], reopened["severe"])
    assert type(reopened["years"]) is int

    (tmp_path / "weather_sheet.json").write_text('{"frequency":"high"}')
    hm.cyclones(str(tmp_path))
    assert len(reads) == 2
    # The orbit affects storm warmth even with an unchanged weather sheet.
    (tmp_path / "orbital_forcing.json").write_text('{}')
    hm.cyclones(str(tmp_path))
    assert len(reads) == 3


def test_speculative_cyclone_reads_neither_create_nor_replace_a_kept_grid(tmp_path):
    from world import kept_answers

    _world(tmp_path)
    folder = str(tmp_path)
    cache = tmp_path / kept_answers.KEPT_DIR
    before = hm.cyclones(folder)
    assert not cache.exists()
    hm.keep_cyclones(folder)
    bundle, = cache.glob("cyclone-passages-*.npz")
    original = bundle.read_bytes()

    # A rebuild can inspect a changed climate before validation fails.
    sheet = tmp_path / "weather_sheet.json"
    sheet.write_text('{"frequency":"high"}')
    hm.cyclones(folder)
    assert bundle.read_bytes() == original
    sheet.unlink()
    hm._cyclones_cached.cache_clear()
    restored = hm.cyclones(folder)
    for key in ("passages", "severe"):
        assert restored[key].tobytes() == before[key].tobytes()


def test_storm_dust_does_not_turn_cached_freshwater_into_a_salt_pan(tmp_path, monkeypatch):
    fields = _world(tmp_path)
    fields['lake_regime_id'] = np.zeros((H, W), dtype=np.int8)
    monkeypatch.setattr(hm, '_fields', lambda _root: fields)
    baseline = hm._storms_cached.__wrapped__(str(tmp_path), ())['dust']
    # A dry, windy part of the fixture isolates the lake regime from climate.
    cells = np.s_[170:180, 590:600]
    fields['lake_regime_id'][cells] = 4
    fields['lake'][cells] = True
    before = {key: value.copy() for key, value in fields.items()}
    freshwater = hm._storms_cached.__wrapped__(str(tmp_path), ())['dust']
    assert np.all(freshwater[cells] == 0)
    outside = np.ones((H, W), bool); outside[cells] = False
    np.testing.assert_array_equal(freshwater[outside], baseline[outside])
    for key, value in fields.items():
        np.testing.assert_array_equal(value, before[key], err_msg=key)
    # Regime 5 can supply dust without mutating the source salt-pan mask.
    fields['lake_regime_id'][cells] = 5
    fields['lake'][cells] = False
    pan = hm._storms_cached.__wrapped__(str(tmp_path), ())['dust']
    assert np.max(pan - baseline) > 0
    assert not fields['salt_pan'].any()


def test_monsoon_arrows_keep_their_place_on_a_maps_own_frame(tmp_path, monkeypatch):
    """A continent's tiles draw the wet-season arrows on frames of their
    own, one a pixel at each zoom: an arrow stands on the same ground on a
    frame and on one twice as fine over part of it, as a symbol must."""
    from world.frames import LAEAFrame
    world = str(tmp_path)
    _world(world)
    centres = []
    real = hm._arrow_outline

    def outline(x0, y0, x1, y1, half_width, head):
        centres.append(((x0 + x1) / 2.0, (y0 + y1) / 2.0))
        return real(x0, y0, x1, y1, half_width, head)

    monkeypatch.setattr(hm, "_arrow_outline", outline)

    def arrows(frame):
        centres.clear()
        hm.draw_marks(Image.new("RGB", (frame.w, frame.h)), world, "monsoon", {"arrows"}, 1,
                      frame=frame)
        # Each arrow's middle on the plane, in km.
        return [(frame.x_min_km + x * frame.cell_km, frame.y_max_km - y * frame.cell_km)
                for x, y in centres]

    coarse = LAEAFrame(0.0, 60.0, 40.0, 220, 160, 6371.0)
    fine = LAEAFrame(0.0, 60.0, 20.0, 240, 160, 6371.0,
                     x_min_km=coarse.x_min_km + 1200.0, y_max_km=coarse.y_max_km - 800.0)
    wide, close = arrows(coarse), arrows(fine)
    inside = [(x, y) for x, y in wide
              if fine.x_min_km + 200 < x < fine.x_min_km + fine.w * fine.cell_km - 200
              and fine.y_max_km - fine.h * fine.cell_km + 200 < y < fine.y_max_km - 200]
    assert len(inside) >= 3
    for x, y in inside:
        assert min(np.hypot(x - cx, y - cy) for cx, cy in close) < 1.0, (x, y)


def test_polar_open_water_only_builds_hazards_that_can_reach_it(tmp_path, monkeypatch):
    fields = _world(tmp_path)
    fields["sst_anomaly"][:] = 0
    monkeypatch.setattr(hm, "_fields", lambda _: fields)
    world = str(tmp_path)
    expected = {"seismic": hm._label(hm.SEISMIC_CLASSES,
                                      hm.seismic(world)["classes"][0, 0]) or "Stable"}

    def unrelated(*args):
        raise AssertionError("computed an unreachable hazard")

    for name in ("monsoon", "tsunami", "snow", "storms", "cyclones"):
        monkeypatch.setattr(hm, name, unrelated)
    assert hm.cell_hazards(world, 0, 0) == expected
    # Sea fog can reach across the seam and a small world puts even
    # the poles within range of the final day of a cyclone.
    fields["sst_anomaly"][0, -1] = -1.
    assert hm._possible_sea_fog(world, fields, 0, 0)
    assert hm._cyclone_row_in_range(world, fields, 30)
    monkeypatch.setattr(hm, "_radius_km", lambda _: 500.)
    assert hm._cyclone_row_in_range(world, fields, 0)


def test_cell_hazards_match_the_full_grids_at_sea_and_on_the_coast(tmp_path):
    fields = _world(tmp_path)
    world = str(tmp_path)
    storms = hm.storms(world)
    passages = hm.cyclones(world)["passages"]
    for row in (0, 5, 22, 30, 100, 180, 320, 350, 359):
        for col in (0, 296, 297, 299, 300, 650, 719):
            actual = hm.cell_hazards(world, row, col)
            assert actual.get("monsoon") == hm._label(
                hm.MONSOON_CLASSES, hm.monsoon(world)["classes"][row, col])
            warning = hm.tsunami(world)["classes"][row, col]
            assert actual.get("tsunami") == (
                hm._label(hm.TSUNAMI_CLASSES, warning) if warning in (1, 2, 3) else None)
            assert ("cyclones" in actual) == (hm._cell(
                passages, row, col, fields["land"].shape) >= .5)
            frequent = [hm.STORM_NAMES[k] for k in hm.STORM_VARIANTS
                        if hm.storm_word(float(storms[k][row, col])) == "frequent"]
            assert actual.get("storms") == (", ".join(frequent) or None)
