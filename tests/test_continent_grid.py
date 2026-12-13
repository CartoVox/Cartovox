"""The grid on continent and region maps (the owner, 5 November 2026: "add
grid lines to continent and region maps too").

A continent or region map is drawn on its own Lambert azimuthal equal-area
frame, so its grid is traced through that frame; a region is often under a
degree across, so it offers tenths and quarters of a degree. Its marked
lines are the world's (presentation.json), so a line marked on the World
map is drawn on the world's continents, in the reprojected sheets and in
the Large map, and a region world's come from its own presentation and its
planet's tilt. Measure distance on those maps sums great circles. The
browser half is held in node.
"""

import json
import math
import shutil
import subprocess
import textwrap
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import continent_projections as cp
from world import large_maps as lm
from world import presentation
from world.frames import LAEAFrame
from world.manifest import atomic_write_json

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
EARTH_KM = 6371.0
MILE_KM = 1.609344

LINE = {"id": "line-a", "axis": "lat", "value": 45, "name": "Mid-latitudes", "colour": "blue", "shown": True}


def _node(body):
    source = textwrap.dedent(f"""
      const grid = require({json.dumps((WEB / 'continent-grid.js').as_posix())});
      const extras = require({json.dumps((WEB / 'map-extras.js').as_posix())});
      const laea = require({json.dumps((WEB / 'map-projection-laea.js').as_posix())});
      const measure = require({json.dumps((WEB / 'continent-measure.js').as_posix())});
      {body}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _frame(lat0, lon0, width_km, cell_km=1.0, radius_km=EARTH_KM):
    cells = int(round(width_km / cell_km))
    return {"lat0": lat0, "lon0": lon0, "radius_km": radius_km, "cell_km": cell_km, "width": cells,
            "height": cells, "x_min_km": -cells * cell_km / 2, "y_max_km": cells * cell_km / 2}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_region_offers_spacings_finer_than_a_degree():
    sizes = {"region_50mi": 50 * MILE_KM, "region_1000mi": 1000 * MILE_KM, "continent": 4500.0}
    frames = {name: _frame(45.0, 10.0, km, cell_km=km / 400) for name, km in sizes.items()}
    result = _node(f"""
      const frames = {json.dumps(frames)};
      const out = {{}};
      for (const [name, frame] of Object.entries(frames)) {{
        const extent = grid.frameExtentDeg(frame);
        out[name] = {{ extent, offered: grid.offeredSpacings(extent), opening: grid.openingSpacing(extent) }};
      }}
      console.log(JSON.stringify(out));
    """)
    small, large, continent = result["region_50mi"], result["region_1000mi"], result["continent"]
    # 50 miles is under a degree of an Earth-sized planet: tenths and quarters.
    assert small["extent"] < 1 and small["offered"] == [0.1, 0.25] and small["opening"] == 0.1
    assert large["offered"][0] == 0.1 and 1 in large["offered"] and large["opening"] == 2
    assert continent["offered"] == [0.25, 0.5, 1, 2, 5, 10, 15] and continent["opening"] == 5


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lines_trace_through_the_frame_and_thin_when_they_would_crowd():
    frame = _frame(50.2, -79.8, 80.0, cell_km=0.2)
    result = _node(f"""
      const frame = {json.dumps(frame)};
      const width = 800, height = 800, scale = 2;  // screen px per frame cell
      const camera = {{ cx: frame.width / 2, cy: frame.height / 2, scale }};
      const project = (lon, lat) => {{
        const at = laea.toFraction(frame, lat, lon);
        return at && [(at.fx * frame.width - camera.cx) * scale + width / 2, (at.fy * frame.height - camera.cy) * scale + height / 2];
      }};
      const unproject = (x, y) => laea.fromFraction(frame, (camera.cx + (x - width / 2) / scale) / frame.width,
        (camera.cy + (y - height / 2) / scale) / frame.height);
      const span = extras.visibleSpan(width, height, unproject);
      const ppd = grid.pixelsPerDegree(frame, scale);
      const fine = grid.gridPlan(span, 0.1, [0.1, 0.25], ppd);
      // Every point of a traced parallel reads back at its latitude.
      const parallel = fine.lines.find(line => line.axis === 'lat' && Math.abs(line.value - 50.2) < 1e-9);
      const back = grid.traceLine('lat', parallel.value, span, project)
        .flat().map(([x, y]) => unproject(x, y).lat);
      const meridian = grid.traceLine('lon', -79.8, span, project)
        .flat().map(([x, y]) => unproject(x, y).lon);
      // Zoomed far out the tenths would be a wash: they thin.
      const thin = grid.gridPlan(span, 0.1, [0.1, 0.25], 30);
      console.log(JSON.stringify({{
        step: fine.step, thinned: fine.thinned, values: fine.lines.filter(l => l.axis === 'lat').map(l => l.value),
        majors: fine.lines.filter(l => l.major).map(l => l.value),
        back: [Math.min(...back), Math.max(...back)], lons: [Math.min(...meridian), Math.max(...meridian)],
        thin: [thin.step, thin.thinned],
      }}));
    """)
    assert result["step"] == 0.1 and not result["thinned"]
    assert 50.2 in result["values"] and 50.3 in result["values"]
    # A tenth of a degree is counted, not summed: no 50.300000000000004.
    assert all(abs(v * 10 - round(v * 10)) < 1e-9 for v in result["values"])
    # Heavier every degree under a degree.
    assert 50 in result["majors"] and -80 in result["majors"] and 50.1 not in result["majors"]
    assert result["back"][0] == pytest.approx(50.2, abs=1e-6) and result["back"][1] == pytest.approx(50.2, abs=1e-6)
    assert result["lons"][0] == pytest.approx(-79.8, abs=1e-6) and result["lons"][1] == pytest.approx(-79.8, abs=1e-6)
    assert result["thin"] == [0.25, True]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_world_lines_are_the_continent_lines_and_measure_sums_great_circles(tmp_path):
    atomic_write_json(str(tmp_path / "world_config.json"), {"axial_tilt_deg": 23.4})
    presentation.save_presentation(str(tmp_path), {"graticule": {"parallels": True, "lines": [LINE]}})
    shown = presentation.load_presentation(str(tmp_path))
    shown["parallels"] = presentation.world_parallels(str(tmp_path))
    result = _node(f"""
      const presentation = {json.dumps(shown)};
      const marks = extras.markedLines(presentation);
      const london = {{ lat: 51.5, lon: -0.13 }}, paris = {{ lat: 48.86, lon: 2.35 }};
      const arc = measure.greatCircle(london, paris, 8);
      console.log(JSON.stringify({{
        marks: marks.map(m => [m.kind, m.value, m.name]),
        km: measure.pathKm([london, paris], 6371), end: arc[arc.length - 1],
        key: grid.marksKey(marks), other: grid.marksKey(marks.slice(1)),
      }}));
    """)
    assert ["own", 45, "Mid-latitudes"] in result["marks"]
    assert ["tropic", 23.4, "Tropic 23.4° N"] in result["marks"]
    assert result["km"] == pytest.approx(343.5, abs=2)
    assert result["end"]["lat"] == pytest.approx(48.86) and result["end"]["lon"] == pytest.approx(2.35)
    # A reprojected sheet's address changes when the lines do.
    assert result["key"] != result["other"]


def test_the_sheet_grid_is_the_viewers_spacing_or_none():
    assert cp.grid_step(None) is None and cp.grid_step("") is None
    assert cp.grid_step("0.25") == 0.25 and cp.grid_step(10) == 10.0
    with pytest.raises(ValueError):
        cp.grid_step("3")
    # Lines a sheet would crowd are thinned as the viewer thins them.
    assert cp.thinned_step(0.1, 0.001) == 0.1
    assert cp.thinned_step(0.1, 0.05) == 0.5


def test_a_sheet_draws_the_world_lines_marked_on_its_grid(tmp_path):
    atomic_write_json(str(tmp_path / "world_config.json"), {"axial_tilt_deg": 23.4})
    presentation.save_presentation(str(tmp_path), {"graticule": {"parallels": False, "lines": [LINE]}})
    proj = cp.Projection("equirectangular", 45.0, 10.0, (40.0, 50.0))
    box = (-0.2, 0.2, math.radians(40.0), math.radians(50.0))
    image = Image.new("RGBA", (400, 400), (0, 0, 0, 255))
    cp._draw_marked_lines(image, SimpleNamespace(world_dir=str(tmp_path)), proj,
                          cp._to_sheet(proj, box, 400, 400))
    pixels = np.asarray(image)[..., :3]
    blue = np.all(pixels == (0x6c, 0xc4, 0xff), axis=-1)
    rows = np.nonzero(blue.any(axis=1))[0]
    # 45° N is halfway down a sheet from 50° N to 40° N.
    assert blue.sum() > 400 and abs(np.median(rows) - 200) <= 2


def test_large_maps_take_the_grid_spacing_and_the_world_lines(tmp_path):
    atomic_write_json(str(tmp_path / "world_config.json"), {"axial_tilt_deg": 23.4})
    presentation.save_presentation(str(tmp_path), {"graticule": {"parallels": True, "lines": [
        LINE, {**LINE, "id": "line-b", "axis": "lon", "value": 10.05, "name": "", "colour": "red"}]}})
    request = lm.clean_request({"subject": {"kind": "continent", "number": 1}, "size": "4k",
                                "layers": ["graticule"], "graticule_step": "0.1"})
    assert request["graticule_step"] == 0.1
    assert "graticule_step" not in lm.clean_request({"subject": {"kind": "continent", "number": 1}})
    with pytest.raises(lm.LargeMapError):
        lm.clean_request({"subject": {"kind": "continent", "number": 1}, "graticule_step": 0.3})
    # A region 80 km across at 45° N: lines every tenth of a degree.
    frame = LAEAFrame(45.0, 10.0, 0.2, 400, 400, EARTH_KM)
    layout = lm.Layout(frame, 1024, 1.0)
    lines, labels = lm.graticule(layout, 0.1)
    texts = {text for text, *_rest in labels}
    assert "45° N" in texts and "45.1° N" in texts and len(lines) >= 10
    # Without a spacing a region still gets more than one line.
    assert len(lm.graticule(layout)[0]) >= 4
    marked = lm.frame_marked_lines(SimpleNamespace(world_dir=str(tmp_path)), layout)
    names = [name for _pieces, _ink, name in marked]
    # 45° N and 10.05° E cross the region; the tropics and polar circles do not.
    assert names == ["Mid-latitudes", ""]
    for pieces, _ink, _name in marked:
        inside = [p for part in pieces for p in part if 0 <= p[0] <= layout.width and 0 <= p[1] <= layout.height]
        assert inside


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_measure_area_is_the_area_the_closed_path_encloses():
    """Area on a continent or region map: a 1° square at the equator holds
    about 12,360 km², a polar cap's ring the cap's area either way round,
    and a disc's flat square its own area."""
    result = _node("""
      const square = [{ lat: 0, lon: 0 }, { lat: 0, lon: 1 }, { lat: 1, lon: 1 }, { lat: 1, lon: 0 }];
      const ring = Array.from({ length: 72 }, (_, k) => ({ lat: 80, lon: -180 + 5 * k }));
      console.log(JSON.stringify({
        square: measure.sphereAreaKm2(square, 6371),
        backwards: measure.sphereAreaKm2(square.slice().reverse(), 6371),
        cap: measure.sphereAreaKm2(ring, 6371),
        disc: measure.discAreaKm2([{ lat: 89, lon: 0 }, { lat: 89, lon: 90 }, { lat: 89, lon: 180 },
          { lat: 89, lon: 270 }], 6371),
        two: measure.sphereAreaKm2(square.slice(0, 2), 6371),
      }));
    """)
    assert result["square"] == pytest.approx(12364, rel=0.01)
    assert result["backwards"] == pytest.approx(result["square"])
    cap = 2 * math.pi * EARTH_KM ** 2 * (1 - math.sin(math.radians(80)))
    assert result["cap"] == pytest.approx(cap, rel=0.01)
    # Four points 1° from the hub: a square of side sqrt(2) times the arc.
    side = 2 * EARTH_KM * math.sin(math.radians(1) / 2) * math.sqrt(2)
    assert result["disc"] == pytest.approx(side ** 2, rel=0.001)
    assert result["two"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_hex_lattice_stays_in_the_map_frame_and_limits_very_dense_draws():
    got = _node("""process.stdout.write(JSON.stringify({
      presets: grid.HEX_PRESETS,
      imperial: grid.HEX_PRESETS.imperial.map(width => grid.hexWidthKm(width, 'imperial')),
      metric: grid.HEX_PRESETS.metric.map(width => grid.hexWidthKm(width, 'metric')),
      typed: grid.hexWidthKm(2.75, 'imperial'),
      tooSmall: grid.hexWidthKm(.1, 'imperial'),
      rows: grid.hexRows({left: 117, top: 102, right: 172, bottom: 152}, 5),
      dense: grid.hexRows({left: 0, top: 0, right: 10000, bottom: 10000}, 1)
    }));""")
    assert got["presets"] == {"metric": [2, 5, 10, 20, 40], "imperial": [1, 3, 6, 12, 24]}
    assert got["metric"] == [2, 5, 10, 20, 40]
    assert got["imperial"] == pytest.approx([n * MILE_KM for n in [1, 3, 6, 12, 24]])
    assert got["typed"] == pytest.approx(2.75 * MILE_KM)
    assert got["dense"] is None and got["tooSmall"] is None
    for row in got["rows"]:
        ordinal = round(row["y"] / (5 * math.sqrt(3) / 2))
        assert row["left"] % 5 == pytest.approx((ordinal & 1) * 2.5)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_typed_hex_width_in_miles_is_on_the_fields_step():
    # A number field's 0.001 step counts from its min. 1 km in miles
    # (0.621371...) as the min refused every typed width such as 12.5 mi.
    got = _node("""process.stdout.write(JSON.stringify({
      metric: grid.hexWidthBounds('metric'), imperial: grid.hexWidthBounds('imperial'),
      low: grid.hexWidthKm(grid.hexWidthBounds('imperial').min, 'imperial'),
      high: grid.hexWidthKm(grid.hexWidthBounds('imperial').max, 'imperial'),
    }));""")
    assert got["metric"] == {"min": 1, "max": 2000}
    assert got["imperial"] == {"min": 0.622, "max": 1242.742}
    # On the 0.001 step from zero, so 12.5 or 2.5 mi is (value - min) / step whole.
    for value in (12.5, 2.5, 6.214):
        steps = (value - got["imperial"]["min"]) * 1000
        assert steps == pytest.approx(round(steps), abs=1e-6)
    # The bounds are themselves widths the map accepts.
    assert got["low"] is not None and got["high"] is not None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_sheet_spacing_uses_each_axis_and_wraps_across_the_belt_seam():
    result = _node("""
      const sheet = {width_km: 12000, height_km: 2000};
      const plan = extras.sheetPlan(sheet, 500, 1);
      const edge = extras.sheetPlan(sheet, 500, 1, {west: 160, arc: 40, south: -1, north: 1});
      const hex = extras.gridPatternMarkup('hex', 500, 6371, sheet);
      console.log(JSON.stringify({
        labels: Object.fromEntries(plan.lines.map(line => [line.text, line.value])),
        wrapped: edge.lines.filter(line => line.axis === 'lon').map(line => line.value),
        ratio: hex.height / hex.width,
        thinned: extras.sheetPlan(sheet, 1, 0.05).thinned,
      }));
    """)
    assert result["labels"]["X 500 km"] == pytest.approx(15)
    assert result["labels"]["Y -500 km"] == pytest.approx(-45)
    assert all("°" not in label for label in result["labels"])
    assert result["wrapped"] == pytest.approx([165, 180, -180, -165])
    assert result["ratio"] == pytest.approx(3 * math.sqrt(3))
    assert result["thinned"]
