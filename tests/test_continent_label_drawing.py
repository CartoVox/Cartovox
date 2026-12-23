"""The continent viewer's lettering (web/continent-labels.js) agrees with the
placement that kept its names apart (world/continent_labels.py,
world/labels.py): the same glyph widths, the same tiles, the same zooms, and
a curved name set again along its line keeps its letter spacing."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from world.continent_labels import TILE_PX, cell_px, tile_grid
from world.labels import text_advances

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "continent-labels.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")


def _node(body: str, *args):
    script = "const api = require(process.argv[1]);\nconst args = JSON.parse(process.argv[2]);\n" + body
    result = subprocess.run(["node", "-e", script, str(MODULE), json.dumps(list(args))],
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def test_glyph_widths_are_the_placements_own():
    texts = ["Mount Tahilazur", "AL-TAHAQAFILA", "The Bay of el-Rasiyah", "Ïle d’Été 42", "", "a  b"]
    cases = [(text, size, track) for text in texts for size, track in ((9, 0.0), (12, 0.18), (24, 0.55))]
    browser = _node("process.stdout.write(JSON.stringify(args.map(([t, s, k]) => api.textAdvances(t, s, k))));",
                    *cases)
    for (text, size, track), widths in zip(cases, browser):
        assert widths == pytest.approx(text_advances(text, size, track), abs=1e-9)


def test_spaced_capitals_take_their_own_widths():
    """'F R I T H E H E  I MR': one width for every capital gapped round the
    I and crowded the M into the R. Each capital takes Cinzel's own."""
    widths = dict(zip("FRITHEM", text_advances("FRITHEM", 10)))
    assert widths["I"] < 0.4 * 10 < widths["F"] < widths["H"] < widths["M"]
    assert text_advances("ÉI", 10) == text_advances("EI", 10)


def test_the_label_zoom_and_its_tiles_follow_the_placements_grid():
    shape = (272, 264)
    frame = {"width": shape[1], "height": shape[0]}
    base = cell_px(shape[0], shape[1], 0)
    scales = [base * 0.6, base, base * 1.99, base * 2, base * 5.3, base * 16]
    zooms, grids = _node("""
      const [frame, base, scales] = args;
      const zooms = scales.map(s => api.labelZoom(s, base));
      const grids = [0, 1, 2, 3, 4].map(z => {
        const all = api.tilesAt(frame, z, 0, 0, frame.width, frame.height);
        return [Math.max(...all.map(t => t.x)) + 1, Math.max(...all.map(t => t.y)) + 1];
      });
      process.stdout.write(JSON.stringify([zooms, grids]));
    """, frame, base, scales)
    assert zooms == [0, 0, 0, 1, 2, 4]
    for zoom, grid in enumerate(grids):
        assert tuple(grid) == tile_grid(shape, zoom)
    assert TILE_PX == 512


def test_a_curved_name_set_again_keeps_its_spacing_on_its_line():
    # Glyph centres along a quarter circle, as drawn twice as large.
    points = [[200 + 160 * math.cos(a), 200 - 160 * math.sin(a)]
              for a in [math.pi * (0.75 - i * 0.05) for i in range(9)]]
    advances = text_advances("Riverford", 11, 0.05)
    placed = _node("process.stdout.write(JSON.stringify(api.relay(args[0], args[1])));", points, advances)
    assert len(placed) == len(advances)
    # Neighbours sit one mean advance apart along the arc, as set.
    for i in range(1, len(placed)):
        gap = math.dist(placed[i][:2], placed[i - 1][:2])
        assert gap == pytest.approx((advances[i] + advances[i - 1]) / 2, rel=0.03)
    # Every glyph stays on the circle, and the run is centred on the line.
    for x, y, _angle in placed:
        assert math.hypot(x - 200, y - 200) == pytest.approx(160, rel=0.01)
    middle = placed[len(placed) // 2]
    assert math.dist(middle[:2], points[4]) < advances[4]


def test_a_place_is_drawn_inside_the_boxes_its_placement_kept_clear():
    from world.continent_labels import layout
    shape = (100, 100)
    zoom = 2
    ppc = cell_px(shape[0], shape[1], zoom)
    candidate = {"text": "Nub-Suquka", "size": 14, "tracking": 0.0, "anchor": [40.0, 60.0],
                 "placement": "point", "mark": True, "mark_px": 9}
    server = layout(candidate, (1.0, -0.4, "lm"), zoom, shape)
    label = {"id": "s2", "text": "Nub-Suquka", "kind": "place", "class": "capital", "set_zoom": zoom,
             "style": {"size_px": 14, "tracking_em": 0.0},
             "at": [60.5 / shape[1], 40.5 / shape[0]], "offset_px": server["offset_px"],
             "align": "lm", "mark": True}
    boxes = _node("""
      const [label, scale] = args;
      const shape = api.geometry(label, {
        frame: { width: 100, height: 100 }, scale, toScreen: (x, y) => [x * scale, y * scale] });
      process.stdout.write(JSON.stringify(shape.boxes));
    """, label, ppc)
    assert len(boxes) == len(server["boxes"]) == 2
    for mine, theirs in zip(boxes, server["boxes"]):
        assert mine == pytest.approx(list(theirs), abs=1e-6)


def test_area_and_line_names_do_not_jump_between_label_zooms():
    """A name drawn from the tile of one label zoom and from that of the
    next lands in the same place at the scale where the viewer switches
    from one to the other: it moves with the ground, never by a jump."""
    from world.continent_labels import drawn
    shape = (100, 100)
    area = {"id": "forest-1", "text": "The Greywood", "kind": "forest", "class": "forest",
            "rank": 1, "priority": 5, "min_zoom": 1, "max_zoom": 4, "placement": "area",
            "size": 12, "tracking": 0.1, "upper": False, "bold": False, "italic": True,
            "anchor": [40.0, 60.0], "variant": (0.0, -1.0)}
    path = [[50.0, 10.0 + i] for i in range(70)]
    line = {**area, "id": "river-1", "kind": "river", "class": "river", "placement": "line",
            "text": "Riverford", "path": path, "variant": 0.34, "anchor": [50.0, 45.0]}
    scale = cell_px(shape[0], shape[1], 3)
    for label in (area, line):
        centres = []
        for zoom in (2, 3):
            record = {**drawn(label, zoom, shape), "set_zoom": zoom}
            centres.append(_node("""
              const [label, scale] = args;
              const shape = api.geometry(label, {
                frame: { width: 100, height: 100 }, scale, toScreen: (x, y) => [x * scale, y * scale] });
              const xs = shape.boxes.map(b => (b[0] + b[2]) / 2);
              const ys = shape.boxes.map(b => (b[1] + b[3]) / 2);
              process.stdout.write(JSON.stringify([xs.reduce((a, v) => a + v) / xs.length,
                                                   ys.reduce((a, v) => a + v) / ys.length]));
            """, record, scale))
        assert math.dist(*centres) < 1.0, (label["id"], centres)


def test_a_place_name_on_two_lines_is_drawn_in_the_placements_own_line_boxes():
    """The viewer sets a two-line place name (``lines``) line by line in the
    boxes the placement kept clear (world/continent_labels.line_boxes)."""
    from world.continent_labels import drawn, layout
    shape = (64, 64)
    offsets = {"lm": (1.0, -0.35), "rm": (-1.0, -0.35), "ms": (0.0, -1.25), "mt": (0.0, 1.45)}
    for align, (dx, dy) in offsets.items():
        label = {"id": "t1", "text": "Saint Aldric upon Wendmere", "kind": "place", "class": "town",
                 "rank": 1, "priority": 55, "min_zoom": 0, "max_zoom": 0, "placement": "point",
                 "size": 10, "tracking": 0.0, "upper": False, "bold": False, "italic": False,
                 "anchor": [32.0, 32.0], "mark": True, "mark_px": 5,
                 "lines": ["Saint Aldric", "upon Wendmere"], "variant": (dx, dy, align)}
        server = layout(label, label["variant"], 0, shape)["line_boxes"]
        record = {**drawn(label, 0, shape), "set_zoom": 0}
        scale = cell_px(shape[0], shape[1], 0)
        browser = _node("""
          const [label, scale] = args;
          const shape = api.geometry(label, {
            frame: { width: 64, height: 64 }, scale, toScreen: (x, y) => [x * scale, y * scale] });
          const rows = [...new Set(shape.glyphs.map(g => Math.round(g.y * 1000) / 1000))];
          process.stdout.write(JSON.stringify({ boxes: shape.boxes.slice(0, 2), rows: rows.length,
            glyphs: shape.glyphs.length }));
        """, record, scale)
        assert browser["rows"] == 2 and browser["glyphs"] == len("Saint Aldric") + len("upon Wendmere")
        for mine, theirs in zip(browser["boxes"], server):
            assert mine == pytest.approx(list(theirs), abs=0.11), align


def test_a_curved_name_the_projection_shortens_fits_its_line_or_is_left_off():
    """World sweep 2026-12-11: towards the outline's edge the projection
    drew a name's line shorter than its letters ("XENB" of Rixenbar, the
    rest past the line's ends never drawn; letters crowding elsewhere).
    The name is set smaller to fit its own line, or left off."""
    frame = {"width": 100, "height": 100}
    zoom = 2
    ppc = cell_px(100, 100, zoom)
    text, size = "RIXENBAR", 12.0
    advances = text_advances(text, size, 0.2)
    x, glyphs = 20.0 * ppc, []
    for ch, advance in zip(text, advances):
        x += advance / 2
        glyphs.append([ch, x / ppc / 100, 0.5, 0.0])
        x += advance / 2
    label = {"id": "c1", "text": text, "kind": "continent", "set_zoom": zoom,
             "style": {"size_px": size, "tracking_em": 0.2}, "glyphs": glyphs}

    def drawn(squeeze):
        return _node("""
          const [label, scale, squeeze] = args;
          const shape = api.geometry(label, { frame: { width: 100, height: 100 }, scale,
            toScreen: (x, y) => [x * scale * squeeze, y * scale] });
          process.stdout.write(JSON.stringify([shape.size, shape.glyphs.map(g => [g.x, g.advance])]));
        """, label, ppc, squeeze)

    size_at, placed = drawn(1.0)
    assert size_at == pytest.approx(size) and len(placed) == len(text)
    line = [g[1] * ppc * 100 * 0.85 for g in glyphs]
    size_at, placed = drawn(0.85)
    assert size_at == pytest.approx(size * 0.85, rel=0.01)
    for i in range(1, len(placed)):
        # Neighbours a mean of their own (smaller) advances apart: none crowds.
        assert placed[i][0] - placed[i - 1][0] == pytest.approx(
            (placed[i][1] + placed[i - 1][1]) / 2, rel=0.01)
    # Every letter on the drawn line, none past its ends.
    assert line[0] - 1e-6 <= placed[0][0] and placed[-1][0] <= line[-1] + 1e-6
    size_at, placed = drawn(0.5)
    assert placed == []


def test_conflict_retries_once_and_never_repaints_a_replaced_continent():
    assert _node("""
      const delays = [];
      global.setTimeout = fn => delays.push(fn);
      const flush = () => new Promise(resolve => setImmediate(resolve));
      (async () => {
        let calls = 0, paints = 0;
        const layer = api.createLayer({onLoad: () => paints++, fetchJson: async () => {
          calls++;
          return calls === 2 ? {ok:true, body:{labels:[{id:'town'}]}} : {ok:false, status:409};
        }});
        const read = () => layer.gather({width:100,height:80}, 0, {left:0,top:0,right:90,bottom:70});
        layer.reset('a', 1);
        read(); await flush();
        const pending = !read().complete;
        delays.shift()?.(); await flush();
        const id = read().labels[0]?.id;
        layer.reset('a', 2);
        read(); await flush(); delays.shift()?.(); await flush();
        read(); await flush();
        const queued = delays.length;
        layer.reset('a', 3);
        read(); await flush(); layer.reset('b', 1);
        delays.shift()?.(); await flush();
        console.log(JSON.stringify({pending,id,calls,paints,queued}));
      })();
    """) == {"pending": True, "id": "town", "calls": 5, "paints": 2, "queued": 0}


def test_a_name_moved_along_its_line_never_runs_off_its_end():
    """'Hanatanbo Long Water' read 'anatanbo Long Wate': shifted further than
    its line goes, its first letters were all set on the line's end point."""
    text = "Hanatanbo Long Water"
    advances = text_advances(text, 13, 0.05)
    points = [[10 * i, 5 * i] for i in range(len(text))]
    for shift in (-60, 60):
        placed = _node("process.stdout.write(JSON.stringify(api.relay(args[0], args[1], args[2])));",
                       points, advances, shift)
        for i in range(1, len(placed)):
            assert math.dist(placed[i][:2], placed[i - 1][:2]) == pytest.approx(
                (advances[i - 1] + advances[i]) / 2, abs=1e-6)


def test_a_straight_name_takes_the_width_its_face_needs():
    frame = {"width": 100, "height": 50}
    label = {"id": "place:C1", "text": "Namimachi", "kind": "place", "class": "capital", "set_zoom": 0,
             "style": {"size_px": 14, "bold": True}, "at": [0.5, 0.5], "offset_px": [6, 0],
             "align": "lm", "mark": True}
    widths = _node("""
      const [frame, label] = args;
      const view = {frame, scale: api.cellPx(frame, 0), toScreen: (x, y) => [x, y]};
      const width = shape => shape.textBox[2] - shape.textBox[0];
      const wide = api.geometry(label, {...view, measure: () => 90});
      process.stdout.write(JSON.stringify([width(api.geometry(label, view)),
        width(wide), wide.glyphs.reduce((sum, g) => sum + g.advance, 0),
        width(api.geometry(label, {...view, measure: () => 10}))]));
    """, frame, label)
    estimate = sum(text_advances("Namimachi", 14))
    assert widths == pytest.approx([estimate, 90, 90, estimate])
