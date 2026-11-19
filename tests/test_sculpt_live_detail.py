"""The live Sculpt terrain sharpens with zoom (web/sculpt-live.js layoutDetail).

The whole-plate canvas is never finer than the grid. A second canvas covers
the part of the plate on screen at the screen's resolution and shades each
pixel from the height and slope sampled between four cells. At one pixel a
cell it must draw the cells' own colours; finer, it must sample between
them; and a stroke repainted a box at a time must leave exactly the picture
a full repaint draws.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

SETUP = """
  const engine = require('./web/sculpt-engine.js');
  const {LiveSculpt} = require('./web/sculpt-live.js');
  const W = data.w, H = data.h;
  const field = new Float64Array(W * H);
  for (let r = 0; r < H; r++) for (let c = 0; c < W; c++) {
    field[r * W + c] = 900 * Math.sin(c / 17) * Math.cos(r / 13) + 300 * Math.sin(c / 5 + r / 7) - 100;
  }
  function canvas() {
    return { width: 0, height: 0, getContext() {
      return { createImageData(w, h) { return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; },
        putImageData() {}, clearRect() {} };
    } };
  }
  function live(projection = null) {
    const sculpt = new LiveSculpt({ engine, canvas: canvas(), detailCanvas: canvas(), projection: () => projection });
    sculpt.adopt({ width: W, height: H, radius_km: 6100 }, field);
    sculpt.cancelWater();
    return sculpt;
  }
  const FOREST = { id: 'f', mode: 'stroke', tool: 'forest', radius_km: 900, strength: 1,
    path: [{ lat: 10, lon: 10 }, { lat: 20, lon: 40 }] };
  const RAISE = { id: 'r', mode: 'stroke', tool: 'raise', radius_km: 600, delta_m: 700, strength: 1,
    path: [{ lat: -10, lon: -30 }, { lat: -20, lon: 0 }] };
"""


def _node(payload, script):
    if not NODE:
        pytest.skip("node is required to exercise browser modules")
    source = "const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + SETUP + script
    result = subprocess.run([NODE, "-e", source], input=json.dumps(payload), cwd=ROOT,
                            capture_output=True, text=True, check=True, timeout=60)
    return json.loads(result.stdout)


@pytest.mark.parametrize("view", ["terrain", "change"])
def test_at_one_pixel_a_cell_the_window_draws_the_cells_own_colours(view):
    out = _node({"w": 360, "h": 180, "view": view}, """
      const sculpt = live();
      sculpt.setOperations([FOREST, RAISE]);
      sculpt.cancelWater();
      sculpt.setView(data.view);
      sculpt.layout({ width: W, height: H });
      sculpt.colourRows(0, H - 1);
      sculpt.detail = sculpt.buildAxes(null, W, H, 'k', { x0: 0, y0: 0, x1: 1, y1: 1 });
      sculpt.detail.coast = 1;
      sculpt.paintDetail(0, H - 1);
      const a = sculpt.colour, b = sculpt.detailImage.data;
      let worst = 0;
      // The plate's edges are left out: a cell's shore ink reads across the
      // seam and over the pole, a window pixel's only within the window.
      for (let r = 1; r < H - 1; r++) for (let c = 1; c < W - 1; c++) {
        for (let k = 0; k < 4; k++) {
          const i = (r * W + c) * 4 + k;
          worst = Math.max(worst, Math.abs(a[i] - b[i]));
        }
      }
      console.log(JSON.stringify({ worst }));
    """)
    assert out["worst"] <= 1


def test_finer_than_the_grid_the_coast_falls_between_cells():
    """A coast between a +300 m and a -300 m cell is drawn half way between
    them, not on a cell edge: the height is sampled, not the cell."""
    out = _node({"w": 64, "h": 32}, """
      const ramp = new Float64Array(W * H);
      for (let r = 0; r < H; r++) for (let c = 0; c < W; c++) ramp[r * W + c] = c < 32 ? 300 : -300;
      const sculpt = new LiveSculpt({ engine, canvas: canvas(), detailCanvas: canvas(), projection: () => null });
      sculpt.adopt({ width: W, height: H, radius_km: 6100 }, ramp);
      sculpt.setOperations([{ ...FOREST, path: [{lat: 0, lon: -5}, {lat: 0, lon: 5}] }]);
      sculpt.cancelWater();
      sculpt.layout({ width: W, height: H });
      const shown = sculpt.layoutDetail({ x0: 0.25, y0: 0.25, x1: 0.75, y1: 0.75, width: 320, height: 160, pixelRatio: 1 });
      sculpt.render();
      const row = 80, land = [];
      for (let x = 0; x < 320; x++) land.push(sculpt.detailMask[row * 320 + x] === 0 ? 1 : 0);
      clearTimeout(sculpt.waterTimer);
      console.log(JSON.stringify({ shown, size: [sculpt.detailCanvas.width, sculpt.detailCanvas.height],
                                   firstSea: land.indexOf(0),
                                   paintedLand: land.some((dry, x) => dry && sculpt.detailImage.data[(row * 320 + x) * 4 + 3]),
                                   paintedSea: land.some((dry, x) => !dry && sculpt.detailImage.data[(row * 320 + x) * 4 + 3]) }));
    """)
    assert out["shown"] and out["size"] == [320, 160]
    # Columns 16..48 span 320 pixels, 10 a cell; cells 31 and 32 meet at the
    # boundary between them, pixel 160. The datum is crossed half way
    # between their centres, at that boundary, not a cell earlier or later.
    assert abs(out["firstSea"] - 160) <= 1
    assert out["paintedLand"] and not out["paintedSea"]


@pytest.mark.parametrize("projection", ["equirectangular", "turned", "mollweide"])
def test_a_stroke_repainted_box_by_box_is_the_full_repaint(projection):
    out = _node({"w": 240, "h": 120, "projection": projection}, """
      const proj = require('./web/map-projection.js');
      if (data.projection === 'mollweide') proj.setActive('mollweide');
      if (data.projection === 'turned') proj.setCentre(40);
      const sculpt = live(proj);
      sculpt.layout({ width: 480, height: 240 });
      sculpt.render();
      const view = { x0: 0.3, y0: 0.2, x1: 0.62, y1: 0.7, width: 900, height: 700, pixelRatio: 2 };
      const shown = sculpt.layoutDetail(view);
      sculpt.render();
      sculpt.beginStroke({ mode: 'stroke', tool: 'raise', radius_km: 400, hardness: 0.35, delta_m: 900, strength: 0.8 });
      const lon0 = (view.x0 + 0.1) * 360 - 180 + (data.projection === 'turned' ? 40 : 0);
      for (let k = 0; k < 14; k++) {
        sculpt.addNode({ lat: 20 - k * 1.5, lon: lon0 + k * 3, p: 1 });
        sculpt.render();
      }
      const boxed = Array.from(sculpt.detailImage.data);
      sculpt.detailImage = null;
      sculpt.detailFull = true;
      sculpt.render();
      const full = sculpt.detailImage.data;
      let differ = 0, painted = 0;
      for (let i = 0; i < full.length; i++) {
        if (full[i] !== boxed[i]) differ++;
        if (i % 4 === 3 && full[i]) painted++;
      }
      clearTimeout(sculpt.waterTimer);
      console.log(JSON.stringify({ shown, differ, painted, kind: sculpt.detail.separable ? 'axes' : 'lookup' }));
    """)
    assert out["shown"] and out["painted"] > 0
    assert out["kind"] == ("lookup" if projection == "mollweide" else "axes")
    assert out["differ"] == 0


def test_the_window_follows_the_screen_not_the_grid():
    """Zoomed in, the window's backing size is the screen's (up to its pixel
    budget); at a size no finer than the plate canvas it is not drawn."""
    out = _node({"w": 1440, "h": 720}, """
      const sculpt = live();
      sculpt.layout({ width: 1400, height: 700 });
      const sizes = {};
      for (const zoom of [1, 4, 6]) {
        const fx = Math.min(1, 1500 / (1400 * zoom)), fy = Math.min(1, 900 / (700 * zoom));
        const view = { x0: 0.4, y0: 0.3, x1: 0.4 + fx, y1: 0.3 + fy,
          width: Math.round(fx * 1400 * zoom * 2), height: Math.round(fy * 700 * zoom * 2), pixelRatio: 2 };
        sizes[zoom] = [sculpt.layoutDetail(view), sculpt.detailCanvas.width, sculpt.detailCanvas.height,
                       Math.round(sculpt.detailCanvas.width / (fx * W))];
      }
      // One device pixel a CSS pixel on a plate narrower than the grid.
      const coarse = sculpt.layoutDetail({ x0: 0, y0: 0, x1: 1, y1: 1, width: 1400, height: 700, pixelRatio: 1 });
      clearTimeout(sculpt.waterTimer);
      console.log(JSON.stringify({ sizes, coarse, detail: sculpt.detail }));
    """)
    sizes = out["sizes"]
    assert all(row[0] for row in sizes.values())
    # Canvas pixels per grid cell grow with the zoom.
    assert sizes["1"][3] < sizes["4"][3] < sizes["6"][3]
    assert sizes["6"][1] * sizes["6"][2] <= 4_200_000
    assert out["coarse"] is False and out["detail"] is None


def test_the_lit_world_is_visible_except_where_the_raise_changes_ground():
    result = _node({"w": 360, "h": 180}, """
      const sculpt = live();
      sculpt.setView('terrain');
      sculpt.colourRows(0, H - 1);
      const painted = () => sculpt.colour.filter((v, i) => i % 4 === 3 && v > 0).length;
      const untouched = painted();
      sculpt.setOperations([RAISE]);
      sculpt.cancelWater();
      sculpt.colourRows(0, H - 1);
      const edited = painted();
      const moved = sculpt.displayField().filter((z, i) => Math.abs(z - field[i]) > .05).length;
      console.log(JSON.stringify({ untouched, edited, moved }));
    """)
    assert result["untouched"] == 0
    assert 0 < result["edited"] == result["moved"] < 360 * 180 // 10
