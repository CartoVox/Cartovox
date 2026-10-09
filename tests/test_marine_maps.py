"""The sea as a living place (tester round 2026-09-23).

"Adding underwater biome, food resources and water resource maps just like
in the land would provide much more depth to the oceans." Two library maps
answer it: marine zones and a fisheries index, both read from saved fields.
"""
from __future__ import annotations

import numpy as np

from world import marine
from world.map_catalog import STATIC_MAP_VIEWS
from world.upsample import SCALED_VIEW_REGISTRY


def _sea(height=60, width=120):
    lat = np.linspace(90, -90, height)[:, None] * np.ones((1, width))
    elevation = np.full((height, width), -4000.0)
    land = np.zeros((height, width), bool)
    land[20:40, 50:70] = True
    elevation[land] = 400.0
    elevation[18:42, 46:74][~land[18:42, 46:74]] = -40.0   # a shallow ring
    elevation[45, 10:30] = -7200.0                           # a trench
    temp = 30.0 - np.abs(lat) * 0.5
    return {"elevation": elevation, "land": land, "temp_annual": temp,
            "temp_coldest": temp - 4.0, "ice_fraction": np.where(
                np.abs(lat) > 70, 0.8, 0.0)}


def test_zones_follow_depth_warmth_and_ice():
    sea = _sea()
    zones = marine.classify_arrays(**sea)
    assert (zones[sea["land"]] == 0).all()
    assert (zones[0] == 6).all(), "the polar rows are polar sea"
    assert zones[45, 20] == 9, "a hadal trench"
    ring = zones[18:42, 46:74][~sea["land"][18:42, 46:74]]
    assert set(np.unique(ring)) <= {1, 2, 5}, "shallows are reef, kelp or shelf"
    assert (zones[30, 5] in (7, 8))


def test_upwelling_and_rivers_make_the_rich_water():
    sea = _sea()
    plain = marine.productivity_arrays(**sea)
    assert np.isnan(plain[sea["land"]]).all()
    assert plain[30, 48] > plain[30, 5], "a shelf beats the blue desert"
    anomaly = np.zeros_like(sea["elevation"])
    anomaly[20:40, 70:80] = -2.0                    # cold water off a coast
    cold = marine.productivity_arrays(**sea, sst_anomaly=anomaly)
    assert cold[30, 76] > plain[30, 76]
    discharge = np.zeros_like(sea["elevation"])
    discharge[30, 69] = 5000.0                      # a great river's mouth
    river = marine.productivity_arrays(**sea, discharge_mean_m3s=discharge)
    assert river[30, 71] > plain[30, 71]


def test_both_maps_are_in_the_library_with_honest_caveats():
    ids = {row["id"] for row in STATIC_MAP_VIEWS}
    assert {"marine_zones", "fisheries"} <= ids
    assert SCALED_VIEW_REGISTRY["marine_zones"]["computed"] == "marine_zones"
    fisheries = SCALED_VIEW_REGISTRY["fisheries"]
    assert fisheries["dynamic_mode"] == "scalar"
    assert fisheries["scalar"]["mask_land"] is True
    from world.map_catalog import MAP_SPECIFIC_LIMITATIONS
    assert "not a stock assessment" in MAP_SPECIFIC_LIMITATIONS["fisheries"]


def test_marine_temperature_does_not_join_opposite_poles_and_preserves_longitude_seam():
    land = np.zeros((12, 24), bool)
    temperature = np.zeros(land.shape)
    temperature[-1] = 40.
    mixed = marine.effective_sst(temperature, land)
    np.testing.assert_array_equal(mixed[0], 0.)
    assert mixed[-2].max() > 0
    temperature[:] = 0
    temperature[6, 0] = 40
    mixed = marine.effective_sst(temperature, land)
    assert mixed[6, -1] > 0
    np.testing.assert_allclose(
        marine.effective_sst(np.roll(temperature, 7, axis=1), land),
        np.roll(mixed, 7, axis=1))


def test_marine_scalar_neighbours_match_the_world_sphere_at_both_poles():
    from world.sphere import Grid
    for height, width in ((12, 24), (13, 25), (1, 4)):
        grid = Grid(width, height, 6100)
        values = np.arange(height * width, dtype=float).reshape(height, width)
        expected = (values + grid.roll_y(values, 1) + grid.roll_y(values, -1)
                    + grid.roll_x(values, 1) + grid.roll_x(values, -1))
        np.testing.assert_array_equal(marine._cross_sum(values), expected)


def test_temperature_mixing_excludes_land_and_cannot_cross_a_coastal_wall():
    land = np.zeros((12, 24), bool)
    land[:, [0, 10, 20]] = True
    temperature = np.full(land.shape, 8.)
    temperature[land] = 1000.
    mixed = marine.effective_sst(temperature, land)
    np.testing.assert_allclose(mixed[~land], 8.)
    temperature[4:8, 11:20] = 30.
    mixed = marine.effective_sst(temperature, land)
    np.testing.assert_allclose(mixed[4:8, 1:10], 8.)
    np.testing.assert_array_equal(temperature[land], 1000.)


def test_river_nutrients_do_not_wrap_poles_or_cross_land_but_do_cross_longitude_seam():
    # At this width there are three spread passes, enough to expose tunnelling
    # through a one-cell barrier next to a river mouth in the old implementation.
    shape = (20, 360)
    land = np.zeros(shape, bool)
    land[0, 180] = True
    land[10, 0] = True
    land[10, 40] = True
    land[:, 42] = True
    discharge = np.zeros(shape)
    discharge[0, 180] = discharge[10, 0] = discharge[10, 40] = 1e5
    args = dict(elevation=np.full(shape, -200.), land=land,
                temp_annual=np.full(shape, 8.), temp_coldest=np.full(shape, 8.),
                ice_fraction=np.zeros(shape), is_river=land)
    baseline = marine.productivity_arrays(**args)
    with_rivers = marine.productivity_arrays(**args, discharge_mean_m3s=discharge)
    delta = with_rivers - baseline
    np.testing.assert_array_equal(delta[-1, ~land[-1]], 0.)
    assert delta[1, 180] > 0
    assert delta[10, -1] > 0
    assert delta[10, 41] > 0
    np.testing.assert_array_equal(delta[4:16, 43:47], 0.)
    assert np.isnan(with_rivers[land]).all()
    assert np.nanmin(with_rivers) >= 0 and np.nanmax(with_rivers) <= 1


def test_coast_proximity_uses_same_pole_and_longitude_neighbors_as_marine_mixing():
    land = np.zeros((12, 24), bool)
    land[0, 0] = True
    distance = marine._coast_distance_cells(land, 1)
    assert distance[0, 12] == 1  # Across this pole, not to the south pole.
    assert distance[0, -1] == 1
    assert distance[1, 0] == 1
    assert np.all(distance[-1] == 2)
