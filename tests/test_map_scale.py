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
