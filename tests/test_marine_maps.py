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
