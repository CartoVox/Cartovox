"""Tool overlays are drawn as sharp as the map under them (Delta V15).

A tester (Delta V14): "the map itself does get clear. but the tools dont
sharpen themselves". The Sculptor's footprints and numbered discs, the brush
ring and the measuring line are SVGs laid over the plate inside the map's
zoomed stage. Laid out at the plate's size there, WebKit drew one with a drop
shadow at the stage's pixels and magnified it: soft blobs over a crisp HD
region. ``web/map-geometry.js`` now lays such an overlay out at its size on
screen and scales it back down by the zoom, and draws a mark at a point at
its size on screen. These pin that arithmetic and where it is used.
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "map-geometry.js").as_posix()
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps(module)});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_overlay_is_laid_out_at_its_size_on_screen():
    result = _run("""
      const plate = {left: 12.5, top: 30.25, width: 1600, height: 800};
      const at = zoom => geometry.plateOverlayLayout(plate, zoom);
      process.stdout.write(JSON.stringify({one: at(1), eight: at(8), out: at(0.6),
        deep: at(64), street: at(40000)}));
    """)
    # At 1x nothing changes: no transform, the plate's own size.
    assert result["one"] == {"translate": "12.5px 30.25px", "width": 1600, "height": 800,
                             "scale": 1, "transform": "", "unzoom": 1}
    # At 8x it is laid out eight times larger and scaled back: the browser
    # draws it at the screen's pixels.
    assert result["eight"]["width"] == 12800 and result["eight"]["height"] == 6400
    assert result["eight"]["transform"] == "scale(0.125)"
    assert result["eight"]["unzoom"] == 0.125
    # Zoomed out, the stage's pixels are already finer than the screen's.
    assert result["out"]["scale"] == 1 and result["out"]["transform"] == ""
    assert result["out"]["unzoom"] == pytest.approx(1 / 0.6)
    assert result["deep"]["width"] == 1600 * 64
    # Never past the browser's layout limit (map-tiles.js stops there too),
    # but a mark still keeps its size on screen.
    assert result["street"]["width"] == pytest.approx(16e6)
    assert result["street"]["unzoom"] == pytest.approx(1 / 40000)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_fit_writes_a_translation_and_the_unzoom_and_marks_keep_their_point():
    result = _run("""
      const style = {setProperty(name, value) { this[name] = value; }};
      const element = {style, dataset: {}};
      geometry.fitPlateOverlay(element, {left: 4, top: 6, width: 200, height: 100}, 4);
      delete style.setProperty;
      process.stdout.write(JSON.stringify({style, dataset: element.dataset,
        none: geometry.fitPlateOverlay(null, {left: 0, top: 0, width: 1, height: 1}, 2),
        mark: geometry.plateMarkMarkup({x: 10.256, y: 20}, '<circle r="7"></circle>', 'is-x'),
        bare: geometry.plateMarkMarkup({x: 1, y: 2}, '<text>B</text>'),
        offSheet: geometry.plateMarkMarkup(null, '<text>B</text>')}));
    """)
    # Placed by a translation, not left and top: a rounded layout offset
    # is many screen pixels deep in the zoom.
    assert result["style"] == {
        "left": "0px", "top": "0px", "translate": "4px 6px",
        "width": "800px", "height": "400px",
        "transformOrigin": "0 0", "transform": "scale(0.25)", "--plate-unzoom": "0.25",
    }
    assert result["dataset"] == {"layoutScale": "4"}
    assert result["none"] is None
    assert result["mark"] == ('<g transform="translate(10.26 20.00)">'
                              '<g class="plate-mark is-x"><circle r="7"></circle></g></g>')
    assert result["bare"] == '<g transform="translate(1.00 2.00)"><g class="plate-mark"><text>B</text></g></g>'
    assert result["offSheet"] == ""


