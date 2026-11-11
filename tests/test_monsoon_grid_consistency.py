"""Grid geometry, classification evidence and wind ink must agree."""

import json
import math

import numpy as np
import pytest
from PIL import Image

from world import hazard_maps as hm
from world.grid_sampling import linear_grid, overlapping_mask
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.ui_text import signed_figure


def world(root, shape=(13, 29), seasons=(5, 11), *, gradient=False, year_days=365.25):
    land = np.ones(shape, bool)
    land[:, :2] = False
    fields = {"elevation": np.where(land, 100., -100.), "land": land,
              "precip_annual": np.full(shape, 1000.)}
    for season, temperature, rain, wind in zip(
            hm.SEASONS, (0., 10., 20., 10.), (1., 1., 7., 1.), (-6., 0., 6., 0.)):
        fields[f"season_{season}_temperature"] = np.full(seasons, temperature)
        fields[f"season_{season}_precip_raw"] = np.full(seasons, rain)
        fields[f"season_{season}_wind_u"] = np.full(seasons, wind)
        fields[f"season_{season}_wind_v"] = np.zeros(seasons)
    if gradient:
        fields["season_midsummer_precip_raw"][:, :seasons[1] // 2] = 1.
    np.savez_compressed(root / "world_data.npz", **fields)
    (root / "world_config.json").write_text(json.dumps({"width": shape[1], "height": shape[0],
                                                      "year_length_days": year_days}))
    return fields


@pytest.mark.parametrize("target", [(9, 17), (2, 5), (1, 1), (5, 2)])
def test_linear_sampling_matches_independent_four_neighbour_reference(target):
    source = np.arange(21, dtype=float).reshape(3, 7) ** 2
    expected = np.zeros(target)
    for r in range(target[0]):
        for c in range(target[1]):
            y = min(2., max(0., (r + .5) * 3 / target[0] - .5))
            x = (c + .5) * 7 / target[1] - .5
            i, j = math.floor(y), math.floor(x)
            for dy, wy in ((0, 1 - (y - i)), (1, y - i)):
                for dx, wx in ((0, 1 - (x - j)), (1, x - j)):
                    expected[r, c] += source[min(2, i + dy), (j + dx) % 7] * wy * wx
    np.testing.assert_allclose(linear_grid(source, target), expected, rtol=1e-14)


def test_periodic_seam_poles_constants_and_convex_bounds():
    source = np.array([[0., 0., 0., 8.], [100., 100., 100., 108.]])
    out = linear_grid(source, (5, 9))
    assert 0 < out[0, 0] < 8  # last longitude contributes across the seam
    assert out[0].max() <= 8  # southern polar row never wraps into the north
    assert out[-1].min() >= 100 - 1e-12
    np.testing.assert_allclose(linear_grid(np.full((2, 3), 7.), (11, 17)), 7.)
    rng = np.random.default_rng(710)
    for _ in range(30):
        field = rng.uniform(-10., 4., (7, 13))
        sampled = linear_grid(field, (11, 31))
        assert sampled.min() >= field.min() and sampled.max() <= field.max()
        # A longitude rotation by one source cell is 3 output cells.
        np.testing.assert_allclose(linear_grid(np.roll(field, 1, axis=1), (11, 39)),
                                   np.roll(linear_grid(field, (11, 39)), 3, axis=1), atol=1e-13)


@pytest.mark.parametrize("shape", [(3, 5), (13, 19), (1, 1), (8, 14)])
def test_coarse_land_support_matches_positive_overlap_geometry(shape):
    source = np.zeros((8, 14), bool)
    source[0, 13] = source[3, 6] = source[7, 0] = True
    expected = np.zeros(shape, bool)
    for r in range(shape[0]):
        for c in range(shape[1]):
            for i, j in zip(*np.where(source)):
                if (i * shape[0] < (r + 1) * 8 and (i + 1) * shape[0] > r * 8
                        and j * shape[1] < (c + 1) * 14 and (j + 1) * shape[1] > c * 14):
                    expected[r, c] = True
    np.testing.assert_array_equal(overlapping_mask(source, shape), expected)


@pytest.mark.parametrize("shape,seasons", [
    ((12, 24), (6, 12)), ((13, 29), (5, 11)), ((12, 24), (12, 24)),
    ((9, 21), (9, 7)), ((5, 7), (8, 13)), ((7, 11), (1, 1)), ((7, 11), (2, 3)),
])
def test_arbitrary_grids_keep_the_analytic_monsoon_and_ocean_mask(tmp_path, shape, seasons):
    fields = world(tmp_path, shape, seasons)
    data = hm.monsoon(str(tmp_path))
    assert data["classes"].shape == shape
    assert data["native"].shape == seasons
    assert np.all(data["classes"][fields["land"]] == 3)
    assert np.all(data["classes"][~fields["land"]] == 0)
    np.testing.assert_allclose(data["grid_swing"], 2400 / 365.25, rtol=1e-12)
    np.testing.assert_allclose(data["grid_share"], .8, rtol=1e-12)
    assert dynamic_map_spec(str(tmp_path), "monsoon")
    assert render_dynamic_map(str(tmp_path), "monsoon", scale=2).startswith(b"\x89PNG")


def test_inspector_uses_the_measures_that_classified_the_pixel(tmp_path):
    fields = world(tmp_path, gradient=True)
    data = hm.monsoon(str(tmp_path))
    expected = np.zeros(fields["land"].shape, dtype=np.int16)
    wet = (data["grid_swing"] >= 2) & (data["grid_share"] >= .55) & fields["land"]
    turning = (data["grid_cosine"] <= math.cos(math.radians(120))) & (data["grid_speed"] >= 3)
    expected[wet & ~turning] = 1
    expected[wet & turning] = 2
    expected[wet & turning & (data["grid_swing"] >= 5)] = 3
    np.testing.assert_array_equal(data["classes"], expected)
    differences = 0
    for c in range(fields["land"].shape[1]):
        swing = data["grid_swing"][6, c]
        reading = hm.reading(str(tmp_path), "monsoon", 6, c)
        line = reading["line"]
        assert f"summer {signed_figure(swing, 1)} mm/day" in line
        assert reading["evidence"]["rain_swing_mm_per_local_day"] == swing
        assert reading["evidence"]["class_id"] == expected[6, c]
        assert reading["evidence"]["source_revision"]
        assert reading["evidence"]["version"] == hm.MONSOON_RECIPE_VERSION
        native = data["swing"][6 * 5 // 13, c * 11 // 29]
        differences += abs(swing - native) > .1
    assert differences > 0  # exercises the former contradictory readout


@pytest.mark.parametrize("days,climate_class", [(365.25, 3), (730.5, 2), (1461., 0)])
def test_daily_rainfall_uses_the_saved_planets_year(tmp_path, days, climate_class):
    fields = world(tmp_path, year_days=days)
    data = hm.monsoon(str(tmp_path))
    np.testing.assert_allclose(data["grid_swing"], 2400 / days)
    assert np.all(data["classes"][fields["land"]] == climate_class)
    assert data["year_length_days"] == days


def test_arrow_centres_follow_both_grid_ratios(monkeypatch):
    shape = (5, 11)
    zone = np.zeros(shape, bool)
    zone[2, 2] = True
    monkeypatch.setattr(hm, "monsoon", lambda root: {
        "native": np.zeros(shape), "arrow_zone": zone,
        "summer_u": np.full(shape, 6.), "summer_v": np.zeros(shape)})
    centres = []
    def outline(x0, y0, x1, y1, *args):
        assert math.hypot(x1 - x0, y1 - y0) <= 29 / 36
        centres.append(((x0 + x1) / 2, (y0 + y1) / 2))
        return [(x0, y0), (x1, y1), (x1, y1 + 1)]
    monkeypatch.setattr(hm, "_arrow_outline", outline)
    hm.draw_marks(Image.new("RGB", (29, 13)), "unused", "monsoon", {"arrows"}, 1)
    assert any(np.allclose(centre, (2.5 * 29 / 11, 2.5 * 13 / 5)) for centre in centres)


def test_recipe_revision_invalidates_dynamic_and_scaled_caches(tmp_path, monkeypatch):
    from world import render_cache, upsample
    world(tmp_path)
    records = render_cache.view_records(str(tmp_path), "monsoon")
    scaled = upsample.scaled_source_cache_key(str(tmp_path), "monsoon", 1)
    previous = dict(upsample.SCALED_VIEW_REGISTRY)
    previous["monsoon"] = {**previous["monsoon"], "recipe_version": 1}
    monkeypatch.setattr(upsample, "SCALED_VIEW_REGISTRY", previous)
    assert records != render_cache.view_records(str(tmp_path), "monsoon")
    assert scaled != upsample.scaled_source_cache_key(str(tmp_path), "monsoon", 1)


def test_source_change_cannot_mislabel_old_reading_as_new_evidence(tmp_path, monkeypatch):
    from world.render_cache import view_revision
    world(tmp_path)
    before = view_revision(str(tmp_path), "monsoon")
    original = hm.monsoon
    def changed_during_read(root):
        data = original(root)
        path = tmp_path / "world_config.json"
        config = json.loads(path.read_text())
        config["year_length_days"] = 730.5
        path.write_text(json.dumps(config))
        return data
    monkeypatch.setattr(hm, "monsoon", changed_during_read)
    with pytest.raises(ValueError, match="changed while reading"):
        hm.reading(str(tmp_path), "monsoon", 6, 15)
    monkeypatch.setattr(hm, "monsoon", original)
    evidence = hm.reading(str(tmp_path), "monsoon", 6, 15)["evidence"]
    assert evidence["source_revision"] != before
    assert evidence["local_days_per_year"] == 730.5
    assert evidence["class_id"] == 2
