"""The shaped workshops' live pictures (web/shape-previews.js) agree with the
models they draw: the flat sun's path and reach (world/flat_sun.py), the
disc's climate rings (world/disc_shape.py climate_lat_deg on the rings
world/disc_worlds.py clean_disc places) and the doughnut's proportions."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.node_helpers import run_commonjs
from world import disc_shape, disc_worlds, flat_sun

PREVIEWS = Path(__file__).resolve().parents[1] / "web" / "shape-previews.js"


def _api(script):
    return run_commonjs(PREVIEWS, f"return ({script})(api);")


def test_the_flat_sun_rides_where_the_model_puts_it():
    values = {"flat_width_km": 6000, "flat_height_km": 4000, "flat_sun": "circling",
              "flat_season_swing": 0.35, "flat_sun_reach": 1.2, "flat_outline": "ellipse", "flat_edge": "walled"}
    got = _api(f"api => api.flatGeometry({json.dumps(values)})")
    half = 0.5 * math.hypot(6000, 4000)
    mean = flat_sun.PATH_SHARE * half
    assert got["path_km"] == pytest.approx(mean)
    assert (got["inner_km"], got["outer_km"]) == (pytest.approx(mean * 0.65), pytest.approx(mean * 1.35))
    assert got["reach_km"] == pytest.approx(1.2 * half)
    assert (got["outline"], got["edge"], got["sun"]) == ("ellipse", "walled", "circling")
    fixed = _api("api => api.flatGeometry({flat_sun: 'fixed', flat_season_swing: 0.5})")
    assert fixed["path_km"] == 0 and fixed["outer_km"] == 0
    assert _api("api => api.PATH_SHARE") == flat_sun.PATH_SHARE


DISCS = [
    {},
    {"warm": "middle"},
    {"warm": "outer", "band": "narrow"},
    {"cold": "middle"},
    {"cold": "custom", "cold_km": 900, "band": "wide"},
    {"sun": "hub"},
    {"sun": "hub", "band": "narrow", "span": "narrow"},
    {"size": "7500km", "span": "middle", "warm": "custom", "warm_km": 2000},
]


@pytest.mark.parametrize("asked", DISCS)
def test_the_disc_rings_follow_the_globe_reading(asked):
    disc = disc_worlds.clean_disc(dict(asked))
    zones = _api(f"api => api.discZones({json.dumps(disc)}, 24)")
    cfg = SimpleNamespace(world_shape="disc", disc_warm_ring_deg=disc["warm_ring_deg"],
                          disc_climate_scale=disc["climate_scale"],
                          disc_cold_ring_deg=disc.get("cold_ring_deg", 0.0))
    radius = disc["globe_radius_km"]
    assert len(zones) == 24 and zones[-1]["to_km"] == pytest.approx(disc["rim_km"])
    for row in zones:
        plane = (row["from_km"] + row["to_km"]) / 2
        arc = math.degrees(2 * math.asin(plane / (2 * radius)))
        expected = float(disc_shape.climate_lat_deg(90.0 - arc, cfg))
        assert row["lat"] == pytest.approx(expected, abs=1e-6)
    # The hub sun warms the hub; the default disc leaves it polar.
    if disc["sun"] == "hub":
        assert zones[0]["zone"] == "tropical"
    elif not asked:
        assert zones[0]["zone"] == "polar"


def test_the_disc_key_names_each_zone_once_hub_first():
    disc = disc_worlds.clean_disc({})
    legend = _api(f"api => api.discLegend(api.discZones({json.dumps(disc)}))")
    ids = [row[0] for row in legend]
    assert ids[0] == "polar" and len(ids) == len(set(ids))


def test_a_round_tube_is_as_tall_as_it_is_wide():
    tau = 2 * math.pi
    got = _api(f"api => api.torusGeometry({{major_km: 6000, aspect: 3, outer_km: {tau * 8000},"
               f" inner_km: {tau * 4000}, wide_by: 1}})")
    assert got["minor_km"] == pytest.approx(2000)
    assert got["outer_radius_km"] == pytest.approx(8000) and got["hole_radius_km"] == pytest.approx(4000)
    assert got["tall_km"] == pytest.approx(4000)
    wide = _api(f"api => api.torusGeometry({{major_km: 6000, aspect: 3, outer_km: {tau * 8000},"
                f" inner_km: {tau * 4000}, wide_by: 2}})")
    assert wide["tall_km"] == pytest.approx(2000)
