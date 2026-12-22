"""The build reveal's last picture is the World map's first frame
(web/map-first-frame.js): the tiles the map would ask for at that size,
in its projection and turn, laid with the map's own coast and river ink."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(body):
    source = textwrap.dedent(f"""
      const frame = require({json.dumps((WEB / 'map-first-frame.js').as_posix())});
      const tiles = require({json.dumps((WEB / 'map-tiles.js').as_posix())});
      const view = {{id: 'relief', layout: 'world-map',
        url: '/api/worlds/w1/file/01_relief.png?projection=equal-earth&rivers=0&appearance=natural',
        resolution: {{tiles: {{endpoint: '/api/worlds/w1/map-tile', revision: 'r7', max_level: 17}}}}}};
      (async () => {{
      {body}
      }})().catch(error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_frame_asks_for_the_tiles_the_map_would_at_that_size():
    result = _run("""
      const planned = frame.plan({view, address: view.url, projection: 'equal-earth', centre: 0,
        width: 1027, height: 500, dpr: 2, visibleTiles: tiles.visibleTiles});
      const none = frame.plan({view: {...view, layout: 'composite'}, address: view.url,
        width: 1027, height: 500, visibleTiles: tiles.visibleTiles});
      console.log(JSON.stringify({count: planned.length, first: planned[0].url,
        lefts: planned.map(tile => tile.left), none}));
    """)
    # 1,027 CSS pixels at twice the device pixels: level 2, four by eight.
    assert result["count"] == 32
    first = result["first"]
    assert first.startswith("/api/worlds/w1/map-tile?")
    for part in ("rivers=0", "view=relief", "rev=r7", "level=2", "projection=equal-earth", "x=0", "y=0"):
        assert part in first
    # The look's own address keys are the server's to read from the view.
    assert "appearance" not in first
    assert result["none"] is None


def test_the_frame_lays_each_tile_and_its_ink_as_the_map_does():
    result = _run("""
      const calls = [];
      const ctx = new Proxy({}, {get(target, name) {
        if (name in target) return target[name];
        return (...args) => calls.push([name, ...args.map(arg => typeof arg === 'object' ? 'obj' : arg)]);
      }, set(target, name, value) { target[name] = value; calls.push(['set', name, value]); return true; }});
      const document = {createElement: () => ({getContext: () => ctx})};
      const window = {createImageBitmap: async () => ({close() {}}),
        Path2D: function (d) { this.d = d; }};
      const fetch = async url => ({ok: true,
        blob: async () => ({}),
        json: async () => ({bleed: 2, paths: [
          {kind: 'coast', d: 'M0 0L1 1', colour: '#111', width: 0.8},
          {kind: 'rivers', d: 'M2 2L3 3', colour: '#68c', width: 1}]})});
      const canvas = await frame.draw({window, document, fetch, view, address: view.url,
        projection: 'equal-earth', width: 512, height: 250, dpr: 1, visibleTiles: tiles.visibleTiles});
      console.log(JSON.stringify({size: [canvas.width, canvas.height],
        images: calls.filter(call => call[0] === 'drawImage').length,
        strokes: calls.filter(call => call[0] === 'stroke').length,
        colours: calls.filter(call => call[0] === 'set' && call[1] === 'strokeStyle').map(call => call[2])}));
    """)
    assert result["size"] == [512, 250]
    assert result["images"] == 2
    # Per tile: the coast, then the river's casing, then its core.
    assert result["strokes"] == 6
    assert result["colours"][:3] == ["#111", "#244354", "#68c"]


def test_a_small_computers_tiles_leave_connections_for_the_page():
    """Six slow tiles held all six of the browser's connections, so the
    world's record and the settings waited 13 s behind the map (LOW-END)."""
    result = _run("""
      let open = 0, most = 0; const order = [], finish = [];
      const ask = tiles.limited(address => { order.push(address); most = Math.max(most, ++open);
        return new Promise((resolve, reject) => finish.push(
          address === 'c' ? () => { open--; reject(Error('aborted')); } : () => { open--; resolve(address); })); }, 4);
      const asked = ['a','b','c','d','e','f'].map(address => ask(address).catch(error => error.message));
      const before = order.length;
      while (finish.length) { finish.shift()(); for (let i = 0; i < 5; i++) await null; }
      const answers = await Promise.all(asked);
      const direct = () => 'same';
      console.log(JSON.stringify({before, most, order, answers,
        untouched: tiles.limited(direct, Infinity) === direct}));
    """)
    assert result == {"before": 4, "most": 4, "order": list("abcdef"),
                      "answers": ["a", "b", "aborted", "d", "e", "f"], "untouched": True}
