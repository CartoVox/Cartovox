"""The ringworld workshop's pictures (web/ringworld-stage.js) agree with the
model: two points picked on a saved globe give the great circle
world/ringworld.py copies, a click for the seam gives the phase that puts
the map's edge there, and the cross-section is drawn to one scale."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests.node_helpers import run_node
from world import ringworld

STAGE = Path(__file__).resolve().parents[1] / "web" / "ringworld-stage.js"


def _stage(script):
    return run_node(f"""
      require({json.dumps(str(STAGE))});
      const api = globalThis.AtlasRingworldStage;
      process.stdout.write(JSON.stringify(({script})(api)));
    """)


def _centreline(cfg, samples=7200):
    width = 7200.0
    x = (np.arange(samples) + 0.5) * width / samples - width / 2
    grid = SimpleNamespace(x2d_km=x[None, :], y2d_km=np.zeros((1, samples)), width_km=width, height_km=1000.0)
    lon, lat = ringworld.globe_coordinates(grid, cfg)
    return np.degrees(lon[0]), np.degrees(lat[0])


def _turn(degrees):
    """An angle's difference from nought, the short way round."""
    return (degrees + 180) % 360 - 180


def _nearest(lons, lats, point):
    phi, lam = np.radians(lats), np.radians(lons)
    p_phi, p_lam = math.radians(point["lat"]), math.radians(point["lon"])
    cosine = np.sin(phi) * math.sin(p_phi) + np.cos(phi) * math.cos(p_phi) * np.cos(lam - p_lam)
    index = int(np.argmax(cosine))
    return index, math.degrees(math.acos(min(1.0, float(cosine[index]))))


PAIRS = [({"lat": -18, "lon": -52}, {"lat": 24, "lon": 48}), ({"lat": 10, "lon": 170}, {"lat": -5, "lon": -170}),
         ({"lat": 60, "lon": 0}, {"lat": -60, "lon": 10}), ({"lat": 0, "lon": 30}, {"lat": 0, "lon": 100}),
         ({"lat": 0, "lon": 100}, {"lat": 0, "lon": 30}), ({"lat": 89, "lon": 45}, {"lat": -30, "lon": -120})]


def test_two_points_give_the_great_circle_the_server_copies():
    circles = _stage(f"api => {json.dumps(PAIRS)}.map(([a, b]) => api.greatCircle(a, b))")
    for (a, b), circle in zip(PAIRS, circles):
        assert 0 <= circle["inclination_deg"] <= 180 and -180 <= circle["node_deg"] <= 180
        cfg = SimpleNamespace(ring_globe_mode="great_circle", ring_globe_phase_deg=0.0,
                              ring_inclination_deg=circle["inclination_deg"], ring_node_deg=circle["node_deg"])
        lons, lats = _centreline(cfg)
        (at_a, off_a), (at_b, off_b) = _nearest(lons, lats, a), _nearest(lons, lats, b)
        # Both points lie on the belt's centreline (to the fields' 0.01 degree) ...
        assert off_a < 0.05 and off_b < 0.05, (a, b, circle)
        # ... and the map's east runs from A toward B, the short way round.
        assert 0 < (at_b - at_a) % lons.size < lons.size / 2, (a, b, circle)
    # One place twice, or two opposite places, has no single circle.
    assert _stage("api => [api.greatCircle({lat: 5, lon: 5}, {lat: 5, lon: 5}),"
                  " api.greatCircle({lat: 20, lon: 40}, {lat: -20, lon: -140})]") == [None, None]


def test_the_picker_draws_the_line_the_fields_set():
    rows = _stage("""api => [[0, 0, 0], [35, -40, 0], [35, -40, 90], [120, 170, 200]].map(
      ([i, node, along]) => api.circlePoint(i, node, along))""")
    for (inclination, node, along), point in zip([(0, 0, 0), (35, -40, 0), (35, -40, 90), (120, 170, 200)], rows):
        cfg = SimpleNamespace(ring_globe_mode="great_circle", ring_globe_phase_deg=0.0,
                              ring_inclination_deg=inclination, ring_node_deg=node)
        lons, lats = _centreline(cfg)
        index, off = _nearest(lons, lats, point)
        assert off < 0.05
        # ``along`` degrees past the node is that far along the map from its middle.
        assert _turn((index + 0.5) / lons.size * 360 - 180 - along) == pytest.approx(0, abs=0.1)


def test_a_seam_click_puts_the_map_edge_on_that_longitude():
    clicks = [0, 75.5, -179, 180, -32.25]
    phases = _stage(f"api => {json.dumps(clicks)}.map(api.seamPhase)")
    for lon, phase in zip(clicks, phases):
        assert -180 <= phase <= 180
        # A wrapped globe's node is not sent (its field is off), so it is nought.
        cfg = SimpleNamespace(ring_globe_mode="full_wrap", ring_globe_phase_deg=phase,
                              ring_inclination_deg=0, ring_node_deg=0.0)
        grid = SimpleNamespace(x2d_km=np.array([[-3600.0]]), y2d_km=np.zeros((1, 1)), width_km=7200.0,
                               height_km=1000.0)
        seam, _ = ringworld.globe_coordinates(grid, cfg)
        assert _turn(math.degrees(float(seam[0, 0])) - lon) == pytest.approx(0, abs=1e-9)


def test_the_cross_section_is_drawn_to_one_scale():
    habitat, ring, tall = _stage("""api => [
      api.sectionGeometry({width_km: 12, radius_km: 4, rim_km: 4, field: false, air_km: 8.4, sea_share: 0.02,
        lamp: {offset_deg: 0, swing_deg: 0}}),
      api.sectionGeometry({width_km: 2000, radius_km: 1909.86, rim_km: 50, field: false, air_km: 8.4, sea_share: 0.02,
        lamp: {offset_deg: 10, swing_deg: 5}}),
      api.sectionGeometry({width_km: 2000, radius_km: 149597870, rim_km: 1000, field: true, air_km: 8.4})]""")
    floor = habitat["right"] - habitat["left"]
    # The habitat's axis is a third of its floor's width above it, and its
    # end walls reach the axis: the cylinder is closed.
    assert (habitat["floorY"] - habitat["axisY"]) / floor == pytest.approx(4 / 12)
    assert habitat["wall"] == pytest.approx(habitat["floorY"] - habitat["axisY"]) and habitat["closed"]
    assert not habitat["broken"] and habitat["sea"] / floor == pytest.approx(0.02)
    # A 2,000 km belt: its 50 km walls and 8.4 km of air at the floor's scale,
    # its axis too far up to draw and so broken off.
    assert ring["broken"] and not ring["closed"]
    assert ring["wall"] / ring["scale"] == pytest.approx(50) and ring["air"] / ring["scale"] == pytest.approx(8.4)
    # The lamp stands R tan(offset) north of the middle, its swing either side.
    middle = (ring["left"] + ring["right"]) / 2
    assert (ring["lamp"]["x"] - middle) / ring["scale"] == pytest.approx(1909.86 * math.tan(math.radians(10)))
    assert ring["lamp"]["from"] < ring["lamp"]["x"] < ring["lamp"]["to"]
    # A field instead of walls has none; a sun-sized radius is broken off.
    assert tall["wall"] == 0 and tall["broken"] and tall["lamp"] is None
