"""The edited ground at the screen's resolution (web/sculpt-fine-patch.js).

A tester could not see a new stroke: the live terrain is the world's cells.
The fine patch draws the changed ground again at about one sample per
screen pixel. It may look finer, but it must be the same edit: the mean
change over every cell is that cell's change, ground the edit did not touch
stays untouched, and ground raised is never drawn lowered. Its sampling
follows the zoom, inside a budget.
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
  const live = require('./web/sculpt-live.js');
  const P = require('./web/sculpt-fine-patch.js');
  const W = data.w, H = data.h;
  const grid = engine.createGrid(W, H, 6100);
  const saved = new Float64Array(W * H);
  for (let r = 0; r < H; r++) for (let c = 0; c < W; c++) {
    saved[r * W + c] = 900 * Math.sin(c / 17) * Math.cos(r / 13) + 300 * Math.sin(c / 5 + r / 7) - 100;
  }
  // A smooth hill, a hard-edged flattened block and a dug hollow.
  const current = Float64Array.from(saved);
  for (let r = 0; r < H; r++) for (let c = 0; c < W; c++) {
    const i = r * W + c;
    current[i] += 500 * Math.exp(-((r - 70) ** 2 + (c - 115) ** 2) / 30);
    if (r >= 40 && r < 48 && c >= 200 && c < 214) current[i] = 150;
    current[i] -= 260 * Math.exp(-((r - 120) ** 2 + (c - 300) ** 2) / 12);
  }
  const source = { w: W, h: H, saved, current, lowWet: null, dlonKm: grid.dlonKm, dlatKm: grid.dlatKm };
"""


def _node(payload, script):
    if not NODE:
        pytest.skip("node is required to exercise browser modules")
    source = "const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + SETUP + script
    result = subprocess.run([NODE, "-e", source], input=json.dumps(payload), cwd=ROOT,
                            capture_output=True, text=True, check=True, timeout=120)
    return json.loads(result.stdout)


@pytest.mark.parametrize("s", [1, 4, 13, 32])
def test_the_fine_patch_conserves_every_cells_change(s):
    out = _node({"w": 360, "h": 180, "s": s}, """
      const tiles = P.changedTiles(W, H, saved, current);
      let worst = 0, wrongWay = 0, leaked = 0, cells = 0, fineSum = 0, cellSum = 0;
      for (const tile of tiles.values()) {
        const slice = P.sliceTile(source, tile.tr, tile.tc);
        const patch = P.buildPatch(slice, data.s, 7);
        const means = P.blockMeans(patch.delta, patch.fw, patch.cw, patch.ch, data.s);
        for (let cy = 1; cy <= patch.rows; cy++) for (let cx = 1; cx <= patch.cols; cx++) {
          const i = (slice.r0 + cy - 1) * W + slice.c0 + cx - 1;
          const change = current[i] - saved[i];
          worst = Math.max(worst, Math.abs(means[cy * patch.cw + cx] - change));
          fineSum += means[cy * patch.cw + cx];
          cellSum += change;
          cells += 1;
          for (let j = cy * data.s; j < (cy + 1) * data.s; j++) for (let k = cx * data.s; k < (cx + 1) * data.s; k++) {
            const value = patch.delta[j * patch.fw + k];
            if (change === 0 && value !== 0) leaked += 1;
            if (value * change < 0) wrongWay += 1;
          }
        }
        if (patch.fw !== (patch.cols + 2) * data.s) throw new Error('patch width');
      }
      console.log(JSON.stringify({ tiles: tiles.size, worst, wrongWay, leaked, cells, fineSum, cellSum }));
    """)
    assert out["tiles"] >= 3 and out["cells"] > 0
    # The mean change of every cell is the cell's change: the edit conserved.
    assert out["worst"] < 1e-6, out
    assert abs(out["fineSum"] - out["cellSum"]) < 1e-6 * max(1.0, abs(out["cellSum"]))
    # Never the other way, and nothing where the edit did not reach.
    assert out["wrongWay"] == 0, out
    assert out["leaked"] == 0, out


def test_the_sampling_follows_the_zoom_inside_its_budget():
    out = _node({"w": 48, "h": 24}, """
      const P2 = P;
      const at = px => P2.subsampleFor(px, 1);
      console.log(JSON.stringify({
        under: at(1.2), six: at(6), twenty: at(20.4), deep: at(400),
        crowded: P2.subsampleFor(40, 200), budget: P2.SAMPLE_BUDGET, tile: P2.TILE, max: P2.MAX_SUB,
      }));
    """)
    # Cells already as fine as the screen are left to the live terrain.
    assert out["under"] == 1
    # Then one sample per screen pixel of a cell, to the finest sampling.
    assert out["six"] == 6 and out["twenty"] == 20 and out["deep"] == out["max"] == 32
    # Many tiles at once share the budget.
    assert out["crowded"] < 32
    assert 200 * out["tile"] ** 2 * out["crowded"] ** 2 <= out["budget"]


def test_a_tile_is_drawn_at_the_screens_pixels_and_marked_by_which_way_it_moved():
    out = _node({"w": 360, "h": 180}, """
      const tiles = P.changedTiles(W, H, saved, current);
      const pick = (tr, tc) => [...tiles.values()].find(t => t.tr === tr && t.tc === tc);
      const draw = (tile, mark) => {
        const slice = P.sliceTile(source, tile.tr, tile.tc);
        // The tile's whole box on a flat, unturned sheet, 300 x 300 pixels.
        slice.warp = { flat: true, centre: 0, x0: slice.c0 / W, x1: (slice.c0 + slice.cols) / W,
          y0: slice.r0 / H, y1: (slice.r0 + slice.rows) / H, width: 300, height: 300 };
        return P.renderTile(slice, 8, { palette: live.palette, view: 'overlay', mark, hatchPx: 8 });
      };
      const tally = picture => {
        let warm = 0, cool = 0;
        for (let o = 0; o < picture.pixels.length; o += 4) {
          if (picture.pixels[o + 3] < 60) continue;
          if (picture.pixels[o] > picture.pixels[o + 2] + 60) warm += 1;
          if (picture.pixels[o + 2] > picture.pixels[o] + 60) cool += 1;
        }
        return { warm, cool, width: picture.width, height: picture.height };
      };
      console.log(JSON.stringify({
        hill: tally(draw(pick(2, 3), 'hatch')),
        hollow: tally(draw(pick(3, 9), 'hatch')),
        heat: tally(draw(pick(2, 3), 'heat')),
        none: tally(draw(pick(2, 3), 'none')),
      }));
    """)
    assert out["hill"]["width"] == 300 and out["hill"]["height"] == 300
    # Raised ground is hatched warm, a hollow cool; heat colours it too.
    assert out["hill"]["warm"] > 500 and out["hill"]["cool"] == 0, out
    assert out["hollow"]["cool"] > 100 and out["hollow"]["warm"] == 0, out
    assert out["heat"]["warm"] > out["hill"]["warm"], out
    assert out["none"]["warm"] == 0 and out["none"]["cool"] == 0, out


def test_the_outline_stops_at_the_cells_the_edit_changed():
    out = _node({"w": 360, "h": 180}, """
      const segments = P.contourSegments(W, H, saved, current, 4.5, 1, { r0: 30, r1: 60, c0: 190, c1: 225 });
      let beyond = 0;
      for (let k = 0; k < segments.length; k += 2) {
        const u = segments[k], v = segments[k + 1];
        // The flattened block is rows 40-47, columns 200-213: its outline
        // runs no further out than the edges of those cells.
        if (u < 199.5 - 1e-9 || u > 213.5 + 1e-9 || v < 39.5 - 1e-9 || v > 47.5 + 1e-9) beyond += 1;
      }
      console.log(JSON.stringify({ count: segments.length / 4, beyond }));
    """)
    assert out["count"] > 10
    assert out["beyond"] == 0, out


def test_before_draws_the_saved_ground_in_the_same_colours():
    out = _node({"w": 120, "h": 60}, """
      const W2 = 120, H2 = 60;
      const field = new Float64Array(W2 * H2).fill(300);
      function canvas() {
        return { width: 0, height: 0, getContext() {
          return { createImageData(w, h) { return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; },
            putImageData() {}, clearRect() {} };
        } };
      }
      const sculpt = new live.LiveSculpt({ engine, canvas: canvas(), detailCanvas: canvas(), projection: () => null });
      sculpt.adopt({ width: W2, height: H2, radius_km: 6100 }, field);
      sculpt.cancelWater();
      sculpt.layout({ width: 600, height: 300 });
      sculpt.setOperations([{ id: 'r', mode: 'stroke', tool: 'raise', radius_km: 900, delta_m: 700, strength: 1,
        path: [{ lat: 0, lon: -20 }, { lat: 0, lon: 20 }] }]);
      sculpt.render();
      const after = Array.from(sculpt.colour.slice((30 * W2 + 60) * 4, (30 * W2 + 60) * 4 + 3));
      sculpt.setBefore(true);
      sculpt.render();
      const before = Array.from(sculpt.colour.slice((30 * W2 + 60) * 4, (30 * W2 + 60) * 4 + 3));
      const shown = sculpt.displayField() === sculpt.saved;
      sculpt.setBefore(false);
      sculpt.render();
      const again = Array.from(sculpt.colour.slice((30 * W2 + 60) * 4, (30 * W2 + 60) * 4 + 3));
      console.log(JSON.stringify({ after, before, again, shown, changed: sculpt.current()[30 * W2 + 60] - 300 }));
    """)
    assert out["changed"] > 100
    assert out["shown"]
    assert out["before"] != out["after"]
    assert out["again"] == out["after"]


def test_an_exact_shape_island_draws_its_own_coast_sample_by_sample():
    """A square island drawn with Exact shape (cells 200..213 by 40..47,
    raised to 150 m out of the sea): near its edge every sample is land
    inside the square and sea outside, where the smooth upsampling alone
    rounds the corners and blurs the sides."""
    out = _node({"w": 360, "h": 180}, """
      for (let r = 34; r < 54; r++) for (let c = 194; c < 220; c++) {
        const i = r * W + c;
        saved[i] = -400;
        current[i] = (r >= 40 && r < 48 && c >= 200 && c < 214) ? 150 : -400;
      }
      const lat = r => 90 - r * 180 / H;
      const lon = c => -180 + c * 360 / W;
      const corners = [[lat(40), lon(200)], [lat(40), lon(214)], [lat(48), lon(214)], [lat(48), lon(200)]];
      const s = 8;
      const slice = P.sliceTile(source, Math.floor(44 / P.TILE), Math.floor(207 / P.TILE));
      const plain = P.buildPatch(slice, s, 7);
      const exact = P.buildPatch(slice, s, 7, [{ corners, land: true }]);
      let wrongPlain = 0, wrongExact = 0, sided = 0;
      for (let j = 0; j < exact.fh; j++) for (let i = 0; i < exact.fw; i++) {
        const row = slice.r0 - 1 + (j + 0.5) / s;
        const col = slice.c0 - 1 + (i + 0.5) / s;
        if (row < 39 || row > 49 || col < 199 || col > 215) continue;
        const inside = row > 40 && row < 48 && col > 200 && col < 214;
        const p = j * exact.fw + i;
        if (exact.side[p]) sided += 1;
        if ((plain.ground[p] + plain.delta[p] > 0) !== inside) wrongPlain += 1;
        if ((exact.ground[p] + exact.delta[p] > 0) !== inside) wrongExact += 1;
      }
      console.log(JSON.stringify({ wrongPlain, wrongExact, sided }));
    """)
    assert out["sided"] > 0
    assert out["wrongPlain"] > 0, "the blur alone rounds the square"
    assert out["wrongExact"] == 0, out
