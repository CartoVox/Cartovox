"""Shapes drawn in km keep their shape on a flat sheet (tester bug, 1.2).

A ring's, a flat world's or a torus's continent and region maps are the
same flat sheet in km as their World map, so True size, Measure and a
sculpt brush must not take a globe's latitude stretch there. Every km
overlay asks one question, map-geometry.js ``groundSheet``: the open closer
map's own frame sheet, else the World map's, else none (a globe or a disc,
drawn on the sphere exactly as before). The server half
(world/continent_sculpt.py ``_sheet_weights``) is held here too: a brush's
applied footprint on a ring's continent map is round at its middle, at its
seam and by its rim.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

needs_node = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

#: (name, sheet as the browser keeps it): a ring, a walled flat sheet, a torus.
SHEETS = {
    "ring": {"width_km": 12000, "height_km": 2000, "wraps": True, "wraps_y": False, "edge": "ring"},
    "flat": {"width_km": 8000, "height_km": 5000, "wraps": False},
    "torus": {"width_km": 30000, "height_km": 9000, "wraps": True},
}


def _node(body):
    source = textwrap.dedent(f"""
      const geometry = require({json.dumps((WEB / 'map-geometry.js').as_posix())});
      globalThis.AtlasMapGeometry = geometry;
      const laea = require({json.dumps((WEB / 'map-projection-laea.js').as_posix())});
      const size = require({json.dumps((WEB / 'map-true-size.js').as_posix())});
      const data = require({json.dumps((WEB / 'assets' / 'reference' / 'true-size-shapes.json').as_posix())});
      const shape = id => data.shapes.find(row => row.id === id);
      /* A closer map open on `sheet` (null: a globe's or a disc's). */
      const openOn = sheet => {{ globalThis.AtlasContinentMaps = {{ instance: {{
        isOpen: () => true, sheet: () => sheet }} }}; }};
      /* A sheet frame round (lat0, lon0), 4 km cells, 1000 x 1000. */
      const frameAt = (sheet, lat0, lon0) => ({{ lat0, lon0, radius_km: 6371, cell_km: 4,
        width: 1000, height: 1000, x_min_km: -2000, y_max_km: 2000, sheet }});
      /* A ring of frame points' box on a frame, in km across and down. */
      const boxKm = (frame, points) => {{
        const at = points.map(p => laea.toFraction(frame, p.lat, p.lon));
        const xs = at.map(p => p.fx * frame.width * frame.cell_km);
        const ys = at.map(p => p.fy * frame.height * frame.cell_km);
        return [Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
      }};
      const out = (() => {{ {body} }})();
      process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@needs_node
def test_the_ground_sheet_is_the_open_maps_own_or_the_world_maps():
    out = _node(f"""
      const ring = {json.dumps(SHEETS['ring'])};
      const torus = {json.dumps(SHEETS['torus'])};
      globalThis.AtlasFlatSheet = torus;
      globalThis.AtlasContinentMaps = {{ instance: {{ isOpen: () => false, sheet: () => ring }} }};
      const world = geometry.groundSheet();
      openOn(ring);
      const closer = geometry.groundSheet();
      openOn(null);
      const globeOrDisc = geometry.groundSheet();
      globalThis.AtlasFlatSheet = null;
      globalThis.AtlasContinentMaps = null;
      return {{ world, closer, globeOrDisc, globe: geometry.groundSheet() }};
    """)
    assert out["world"]["width_km"] == 30000 and out["world"]["wraps_y"] is True
    assert out["closer"] == {**SHEETS["ring"], "wraps_y": False}
    assert out["globeOrDisc"] is None and out["globe"] is None


@needs_node
@pytest.mark.parametrize("kind", sorted(SHEETS))
def test_a_thousand_km_circle_is_the_same_circle_at_the_middle_and_by_the_ends(kind):
    sheet = SHEETS[kind]
    out = _node(f"""
      const sheet = {json.dumps(sheet)};
      openOn(sheet);
      const places = [[0, 0], [60, 120], [-75, 179.9], [80, -179.5]];
      return places.map(([lat, lon]) => {{
        const circle = geometry.groundCircle({{ lat, lon }}, 1000, 96);
        const box = boxKm(frameAt(sheet, lat, lon), circle);
        const across = circle.map(p => geometry.groundOffsetKm({{ lat, lon }}, p));
        return {{ box, radii: across.map(d => Math.hypot(d.east, d.north)) }};
      }});
    """)
    for row in out:
        width, height = row["box"]
        assert width == pytest.approx(2000, rel=0.002) and height == pytest.approx(2000, rel=0.002)
        assert min(row["radii"]) == pytest.approx(1000, rel=1e-9)
        assert max(row["radii"]) == pytest.approx(1000, rel=1e-9)


@needs_node
def test_measure_on_a_sheet_is_straight_km_the_nearest_way_round():
    out = _node(f"""
      const ring = {json.dumps(SHEETS['ring'])};
      openOn(ring);
      // A 1,200 km by 400 km box straddling the ring's seam, near its rim.
      const kmLon = 360 / 12000, kmLat = 180 / 2000;
      const corners = [[70, 180 - 600 * kmLon], [70, -180 + 600 * kmLon],
        [70 - 400 * kmLat, -180 + 600 * kmLon], [70 - 400 * kmLat, 180 - 600 * kmLon]]
        .map(([lat, lon]) => ({{ lat, lon }}));
      return {{ length: geometry.groundPathKm([...corners, corners[0]]),
        area: geometry.groundAreaKm2(corners) }};
    """)
    assert out["length"] == pytest.approx(3200, rel=1e-9)
    assert out["area"] == pytest.approx(480_000, rel=1e-9)


@needs_node
def test_true_size_keeps_the_united_states_shape_on_a_rings_closer_map():
    """The tester's case: the contiguous United States on a ringworld's
    continent map was a sliver five times wider than tall."""
    # The United States is about 4,600 by 2,900 km: a belt tall enough
    # to hold it (on a narrower one its rims clip it, as they should).
    tall = {**SHEETS["ring"], "width_km": 60000, "height_km": 8000}
    out = _node(f"""
      const ring = {json.dumps(tall)};
      const prepared = size.prepare(shape('usa'));
      const xs = prepared.rings.flat().map(p => p[0]), ys = prepared.rings.flat().map(p => p[1]);
      const real = (Math.max(...xs) - Math.min(...xs)) / (Math.max(...ys) - Math.min(...ys));
      openOn(ring);
      const flat = geometry.groundSheet();
      return {{ real, at: [[-3, 20], [30, 178.5]].map(([lat, lon]) => {{
        const placed = size.place(prepared, {{ centre: {{ lat, lon }}, bearing: 0, flat }});
        const box = boxKm(frameAt(ring, lat, lon), placed.flat().map(([lon, lat]) => ({{ lat, lon }})));
        return box[0] / box[1];
      }}) }};
    """)
    assert 1.4 < out["real"] < 2.0
    for aspect in out["at"]:
        assert aspect == pytest.approx(out["real"], rel=0.02)


@needs_node
def test_on_a_globe_true_size_is_laid_on_the_sphere_as_before():
    out = _node("""
      openOn(null);
      globalThis.AtlasFlatSheet = null;
      const prepared = size.prepare(shape('usa'));
      const before = size.place(prepared, { centre: { lat: 40, lon: 10 }, bearing: 30 });
      const now = size.place(prepared, { centre: { lat: 40, lon: 10 }, bearing: 30,
        flat: geometry.groundSheet() });
      return { same: JSON.stringify(before) === JSON.stringify(now), sheet: geometry.groundSheet() };
    """)
    assert out == {"same": True, "sheet": None}


def _ring_dab(lat0, lon0, tool="raise", **extra):
    from world import continent_sculpt as cs
    from world.planar_grid import Sheet, measuring
    sheet = Sheet(12000, 2000, True, False)
    with measuring(sheet):
        params = cs.stroke_params({"tool": tool, "path": [{"lat": lat0, "lon": lon0}],
                                   "radius_km": 300, "strength": 1, "hardness": 0.5, **extra}, 6371)
    east, north = np.meshgrid(np.arange(-600.0, 601.0, 10.0), np.arange(-600.0, 601.0, 10.0))
    lat = lat0 + north * 180.0 / 2000.0
    lon = (lon0 + east * 360.0 / 12000.0 + 180.0) % 360.0 - 180.0
    return params, east, north, cs.cell_weights(params, lat, lon, 10.0)


@pytest.mark.parametrize("lat0,lon0", [(0.0, 0.0), (0.0, 179.5), (80.0, -179.9)])
def test_a_brush_applied_on_a_rings_closer_map_is_round(lat0, lon0):
    params, east, north, weights = _ring_dab(lat0, lon0)
    assert params["sheet"] == (12000.0, 2000.0, True, False)
    reached = weights > 0
    assert np.ptp(east[reached]) == pytest.approx(np.ptp(north[reached]))
    assert np.ptp(east[reached]) == pytest.approx(580.0)


def test_a_stamp_on_a_rings_closer_map_is_its_own_size_both_ways():
    _params, east, north, weights = _ring_dab(80.0, 179.8, tool="stamp", stamp_shape="mesa")
    reached = weights > 0
    assert np.ptp(east[reached]) == pytest.approx(np.ptp(north[reached]), abs=20.0)


def test_a_globe_brush_has_no_sheet():
    from world import continent_sculpt as cs
    params = cs.stroke_params({"tool": "raise", "path": [{"lat": 10, "lon": 10}], "radius_km": 300,
                               "strength": 1, "hardness": 0.5}, 6371)
    assert "sheet" not in params


@needs_node
def test_a_closer_maps_place_is_said_in_km_on_its_own_sheet():
    # Menu audit (1.2): a flat world's continent map said "10.8°N 35.2°W"
    # in its readout and place card, a globe's words; the World map says km
    # from the sheet's middle. The closer map passes its own sheet.
    out = _node(f"""
      globalThis.AtlasFlatSheet = null;
      const flat = {json.dumps(SHEETS['flat'])};
      return {{ closer: geometry.sheetPointText({{ lat: 18, lon: -36 }}, flat),
        none: geometry.sheetPointText({{ lat: 18, lon: -36 }}) }};
    """)
    # 36/360 of 8,000 km west; 18/90 of half of 5,000 km north.
    assert out["closer"] == "800 km W · 500 km N"
    assert out["none"] is None
