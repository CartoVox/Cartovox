"""The World map's distance scale: round lengths, measured on this world."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _run(script):
    source = (
        f"const geometry=require({json.dumps((WEB / 'map-geometry.js').as_posix())});\n"
        f"const scale=require({json.dumps((WEB / 'map-scale.js').as_posix())});\n"
        + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_the_bar_is_the_longest_round_length_that_fits():
    result = _run("""
      process.stdout.write(JSON.stringify([28.6, 11.7, 9.43, 0.004, 1].map(k => scale.niceLength(k, 120))
        .concat([scale.niceLength(0, 120), scale.niceLength(-3, 120), scale.niceLength(NaN, 120)])));
    """)
    whole, zoomed, north, fine, one, zero, negative, nan = result
    assert whole["km"] == 2000 and whole["segments"] == 2
    assert whole["pixels"] == pytest.approx(2000 / 28.6)
    assert zoomed["km"] == 1000 and zoomed["segments"] == 2
    assert north["km"] == 1000 and north["pixels"] == pytest.approx(1000 / 9.43)
    assert fine["km"] == pytest.approx(0.2) and fine["segments"] == 2
    assert one["km"] == 100 and one["pixels"] == 100
    for bar in (whole, zoomed, north, fine, one):
        assert bar["pixels"] <= 120 + 1e-9
        # Never less than 40% of the room: the next round step up would not fit.
        assert bar["pixels"] > 120 * 0.4
    assert zero is None and negative is None and nan is None


def test_five_splits_into_five_and_labels_read_as_distances():
    result = _run("""
      process.stdout.write(JSON.stringify({
        five: scale.niceLength(4.4, 120),
        labels: [0.5, 1, 2000, 12500].map(scale.formatDistance),
        parallels: [0.3, -0.4, 47.2, -61.6, NaN].map(scale.formatParallel),
      }));
    """)
    assert result["five"]["km"] == 500 and result["five"]["segments"] == 5
    assert result["labels"] == ["500 m", "1 km", "2,000 km", "12,500 km"]
    assert result["parallels"] == ["at the equator", "at the equator", "at 47° N", "at 62° S", ""]


def test_distance_per_pixel_is_measured_on_this_worlds_radius_and_latitude():
    result = _run("""
      const rect = { left: 0, top: 0, width: 3600, height: 1800 };   // 0.1 degree a pixel
      const equator = scale.measure(geometry, rect, 1800, 900, 6371, 40);
      const sixty = scale.measure(geometry, rect, 1800, 300, 6371, 40);
      const small = scale.measure(geometry, rect, 1800, 900, 3185.5, 40);
      const edge = scale.measure(geometry, rect, 10, 900, 6371, 40);
      const off = scale.measure(geometry, rect, 1800, 2000, 6371, 40);
      process.stdout.write(JSON.stringify({ equator, sixty, small, edge, off }));
    """)
    per_degree = 2 * math.pi * 6371 / 360
    assert result["equator"]["kmPerPixel"] == pytest.approx(per_degree / 10, rel=1e-6)
    assert result["equator"]["lat"] == pytest.approx(0)
    assert result["sixty"]["lat"] == pytest.approx(60)
    assert result["sixty"]["kmPerPixel"] == pytest.approx(per_degree / 10 * 0.5, rel=1e-3)
    assert result["small"]["kmPerPixel"] == pytest.approx(per_degree / 20, rel=1e-6)
    # Near the plate's edge the probe shrinks until both ends are on the world.
    assert result["edge"]["kmPerPixel"] == pytest.approx(per_degree / 10, rel=1e-6)
    assert result["off"] is None


def test_the_scale_is_loaded_after_the_geometry_it_reads():
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    assert markup.index('src="map-geometry.js"') < markup.index('src="map-scale.js"')
    css = (WEB / "world-workspace.css").read_text(encoding="utf-8")
    # The scale hides through its hidden attribute, which the reset layer in
    # styles.css enforces over the readout line's own display.
    assert "[hidden] { display: none !important; }" in (WEB / "styles.css").read_text(encoding="utf-8")


def test_a_change_of_language_redraws_the_scale():
    # "at the equator" is written in the interface language; it used to stay
    # in the old language until the map next moved or resized.
    result = _run("""
      const listeners = new Map();
      const win = {
        addEventListener: (type, fn) => listeners.set(type, fn),
        removeEventListener: (type, fn) => { if (listeners.get(type) === fn) listeners.delete(type); },
        requestAnimationFrame: () => 1,
      };
      const doc = { getElementById: id => (id === 'map-container' || id === 'map-viewport') ? {} : null };
      const api = scale.create(doc, win);
      api.init();
      const listening = listeners.has('atlas:interface-language-changed');
      api.dispose();
      process.stdout.write(JSON.stringify([listening, listeners.has('atlas:interface-language-changed')]));
    """)
    assert result == [True, False]


def _run_with_laea(script):
    """With the continent viewer (continent-maps.js), which measures its
    frame for the bar, and the frame's projection."""
    return _run(f"const laea=require({json.dumps((WEB / 'map-projection-laea.js').as_posix())});\n"
                f"const viewer=require({json.dumps((WEB / 'continent-maps.js').as_posix())});\n"
                + script)


def test_a_closer_map_of_a_sheet_measures_straight_km_and_names_no_parallel():
    # A flat world's continent map 60 degrees up its sheet (menu audit, 1.2):
    # the bar read "at 60 N" and, along the sphere's parallel, a sixth too few km.
    # On the sheet a cell is cell_km wherever it is, as on the World map.
    result = _run_with_laea("""
      const sheet = { width_km: 24000, height_km: 12000, wraps: false };
      const frame = { lat0: 60, lon0: 20, radius_km: 6371, cell_km: 6, width: 600, height: 600,
        x_min_km: -1800, y_max_km: 1800, sheet };
      const camera = { cx: 300, cy: 300, scale: 1.5 };
      const flat = viewer.frameScale(laea, geometry, frame, camera, 900, 600, 40, sheet);
      const sphere = viewer.frameScale(laea, geometry, frame, camera, 900, 600);
      process.stdout.write(JSON.stringify({ flat, sphere, at: scale.formatParallel(flat.lat) }));
    """)
    assert result["flat"]["kmPerPixel"] == pytest.approx(6 / 1.5, rel=1e-6)
    assert result["flat"]["lat"] is None  # NaN: no parallel on a sheet
    assert result["at"] == ""
    assert result["sphere"]["kmPerPixel"] < 6 / 1.5 * 0.9


def test_a_continent_or_region_map_measures_on_its_own_frame():
    # A 50-mile region's 40 m frame, 2,000 cells across, centred on its
    # projection centre: at 2.5 screen pixels a cell the bar reads 16 m a
    # pixel, the frame's cell_km over the camera's scale.
    result = _run_with_laea("""
      const frame = { lat0: 61, lon0: 8, radius_km: 6100, cell_km: 0.04, width: 2000, height: 2000,
        x_min_km: -40, y_max_km: 40 };
      const camera = { cx: 1000, cy: 1000, scale: 2.5 };
      const middle = viewer.frameScale(laea, geometry, frame, camera, 900, 600);
      const fitted = viewer.frameScale(laea, geometry, frame, { ...camera, scale: 0.3 }, 900, 600);
      // A continent's 1.5 km frame, 2,600 km from its centre: equal-area,
      // so the scale along the parallel is no longer the frame's cell.
      const far = viewer.frameScale(laea, geometry, { ...frame, cell_km: 1.5, width: 4000, height: 4000,
        x_min_km: -3000, y_max_km: 3000 }, { cx: 3733, cy: 2000, scale: 1 }, 900, 600);
      process.stdout.write(JSON.stringify({ middle, fitted, far,
        bar: scale.barFor(middle.kmPerPixel), fittedBar: scale.barFor(fitted.kmPerPixel),
        miles: scale.barFor(fitted.kmPerPixel, 'imperial'), feet: scale.barFor(0.004, 'imperial'),
        none: viewer.frameScale(laea, geometry, frame, { ...camera, scale: 0 }, 900, 600) }));
    """)
    assert result["middle"]["kmPerPixel"] == pytest.approx(0.04 / 2.5, rel=1e-6)
    assert result["middle"]["lat"] == pytest.approx(61, abs=1e-6)
    assert result["fitted"]["kmPerPixel"] == pytest.approx(0.04 / 0.3, rel=1e-6)
    assert result["far"]["kmPerPixel"] != pytest.approx(1.5, rel=1e-3)
    assert 1.5 < result["far"]["kmPerPixel"] < 1.5 * 1.15
    # The fitted 50-mile region reads in km, not thousands of km.
    assert result["bar"]["km"] == pytest.approx(1.0) and result["bar"]["unit"] == "km"
    assert result["fittedBar"]["km"] == 10 and result["fittedBar"]["pixels"] == pytest.approx(75)
    assert result["miles"]["unit"] == "mi" and result["miles"]["length"] == 5
    assert result["miles"]["km"] == pytest.approx(5 * 1.609344)
    assert result["feet"]["unit"] == "ft" and result["feet"]["length"] == 1000
    assert result["none"] is None


def test_miles_and_feet_read_as_distances():
    result = _run("""
      process.stdout.write(JSON.stringify([scale.formatDistance(5 * 1.609344, 'mi', 5),
        scale.formatDistance(0.6096, 'ft', 2000), scale.formatDistance(2.5, 'mi')]));
    """)
    assert result == ["5 mi", "2,000 ft", "1.553 mi"]


def test_an_open_continent_or_region_map_gives_the_bar_its_measurer():
    result = _run("""
      const win = { addEventListener() {}, removeEventListener() {}, requestAnimationFrame: () => 1,
        AtlasUnits: { current: () => 'metric' } };
      const doc = { getElementById: () => null };
      const api = scale.create(doc, win);
      const before = api.reading();
      api.useMeasurer(() => ({ kmPerPixel: 0.016, lat: 61 }));
      const during = api.reading();
      win.AtlasUnits.current = () => 'imperial';
      const miles = api.reading();
      api.useMeasurer(() => ({ kmPerPixel: 0.004, lat: 61 }));
      const imperial = api.reading();
      api.useMeasurer(null);
      process.stdout.write(JSON.stringify({ before, during, miles, imperial, after: api.reading() }));
    """)
    assert result["before"] is None and result["after"] is None
    assert result["during"]["km"] == pytest.approx(1.0) and result["during"]["lat"] == 61
    assert result["miles"]["unit"] == "mi" and result["miles"]["length"] == 1
    assert result["imperial"]["unit"] == "ft" and result["imperial"]["length"] == 1000
