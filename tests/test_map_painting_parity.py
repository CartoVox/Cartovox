"""Render Studio painting: the browser module and the export module, number for number.

``web/render-painting.js`` paints a stroke under the pointer and
``world/map_painting.py`` paints it again at the export's size. Both files say
they share one geometry -- the same hash, the same walk along a stroke, the
same dabs, the same scattered stamps, the same paper grain and, for brushes
and erasers, the same pixels -- so this file runs the browser module under
node and the export module in-process on one corpus of records and compares
what comes out:

* hashes, walks, dabs, scatters, grain and sheet ratios: exactly (the shared
  arithmetic avoids anything two languages round differently, so any
  difference at all is a divergence);
* brush and eraser pixels: byte for byte, whole sheets and offset tiles;
* stamp compositing: the same sprite at the same pixel size and the same
  place, blended within one level per channel (PIL's integer
  ``alpha_composite`` against the browser's floating-point blend). The
  browser draws its sprites from the stamp sheet's reference copies, so the
  sprites themselves are handed to both sides here; what is held to the
  export is which size is asked for and where it lands.

Export-only behaviour is left out on purpose: above ``STAMP_SNAP_PX`` the
export snaps stamp sizes to 2% steps so it can reuse drawings (the browser
scales one reference copy instead), so stamp parity runs below that size.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
import zlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import map_illustration, map_painting as painting, map_scene

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "render-painting.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

#: The sheet proportions a painting is measured on: the map (2:1) and every
#: named scene canvas, plus a custom one.
RATIOS = [.5, 2 / 3, 1.0, 1.5, 2.0, 9 / 16]

HARNESS = textwrap.dedent("""
    const p = require(process.argv[1]);
    let raw = '';
    process.stdin.on('data', chunk => raw += chunk);
    process.stdin.on('end', () => {
      const job = JSON.parse(raw), out = {};
      if (job.hash) out.hash = job.hash.map(([s, i, k]) => [p.mix(s), p.rand(s, i, k)]);
      if (job.walk) out.walk = job.walk.map(([points, ratio, step, limit]) => p.walk(points, ratio, step, limit));
      if (job.dabs) out.dabs = job.dabs.map(([stroke, ratio]) => p.dabs(stroke, ratio));
      if (job.scatter) out.scatter = job.scatter.map(([stroke, ratio]) => p.scatter(stroke, ratio));
      if (job.grain) out.grain = job.grain.points.map(([x, y]) => p.grain(x, y, job.grain.ratio));
      if (job.frame) out.frame = job.frame.map(([entry, px, mirror]) => p.spriteFrame(entry, px, mirror));
      if (job.ratio) out.ratio = job.ratio.map(([appearance, layers]) => p.sheetRatio(appearance, layers));
      if (job.validate) out.validate = job.validate.map(value => {
        try { return {ok: p.validate(value, ['base'], ['art-1'])}; } catch (error) { return {error: error.message}; }
      });
      if (job.paint) {
        const {cols, rows, width, height, ratio, origin, start, strokes} = job.paint;
        const pixels = Uint8ClampedArray.from(Buffer.from(start, 'base64'));
        for (const stroke of strokes) p.paintStroke(pixels, cols, rows, stroke, width, height, ratio, origin);
        out.paint = Buffer.from(pixels).toString('base64');
      }
      if (job.stamps) {
        const {cols, rows, width, height, origin, start, instances, sprites} = job.stamps, missing = [];
        const pixels = Uint8ClampedArray.from(Buffer.from(start, 'base64'));
        const sprite = (instance, px) => {
          const key = instance.kind === 'art' ? `art:${instance.asset}:${instance.mirror}:${px}`
            : `${p.spriteKey(instance)}:${instance.variant}:${instance.mirror}:${px}`;
          const entry = sprites[key];
          if (!entry) { missing.push(key); return null; }
          return {...entry, data: Uint8ClampedArray.from(Buffer.from(entry.data, 'base64'))};
        };
        const complete = p.paintStamps(pixels, cols, rows, instances, width, height, sprite, origin);
        out.stamps = {complete, missing, pixels: Buffer.from(pixels).toString('base64')};
      }
      process.stdout.write(JSON.stringify(out));
    });
""")


def browser(**job):
    process = subprocess.run([NODE, "-e", HARNESS, str(MODULE)], input=json.dumps(job),
                             capture_output=True, text=True, timeout=300)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def b64(array):
    import base64
    return base64.b64encode(np.ascontiguousarray(array, dtype=np.uint8).tobytes()).decode("ascii")


def unb64(text, shape):
    import base64
    return np.frombuffer(base64.b64decode(text), dtype=np.uint8).reshape(shape)


# ---------------------------------------------------------------------------
# The corpus
# ---------------------------------------------------------------------------

def line(x0, y0, x1, y1, n=24, pressure=lambda t: 1.0, wobble=0.0):
    return [[round(x0 + (x1 - x0) * i / (n - 1), 3),
             round(y0 + (y1 - y0) * i / (n - 1) + (wobble if i % 3 == 1 else 0), 3),
             round(pressure(i / (n - 1)), 2)] for i in range(n)]


def random_path(rng, n, spread=100.0):
    points, x, y = [], float(rng.uniform(0, 100)), float(rng.uniform(0, 100))
    for _ in range(n):
        x = float(np.clip(x + rng.normal(0, spread / 8), 0, 100))
        y = float(np.clip(y + rng.normal(0, spread / 8), 0, 100))
        points.append([round(x, 3), round(y, 3), round(float(rng.uniform(.05, 1)), 2)])
    return points


PATHS = {
    "dot": [[50, 50, .6]],
    "repeated dot": [[20, 30, .2], [20, 30, .9], [20, 30, .4]],
    "starts still then moves": [[10, 10, .5], [10, 10, .7], [30, 80, .1], [30.001, 80, 1]],
    "vertical": line(40, 5, 40, 95, n=9),
    "backwards": line(95, 80, 5, 10, n=31, pressure=lambda t: 1 - .9 * t),
    "wobbly": line(12, 20, 70, 42, pressure=lambda t: .2 + .8 * t, wobble=2),
    "sheet corners": [[0, 0, 1], [100, 0, .5], [100, 100, .05], [0, 100, 1], [0, 0, .3]],
    "hairline steps": [[50 + i * .001, 50, 1] for i in range(40)],
    "zigzag": [[5 + i * 3.5, 40 + (8 if i % 2 else -8), round(.1 + .03 * i, 2)] for i in range(26)],
}


def brush(points, **extra):
    return {"id": "b", "layer": "base", "tool": "brush", "points": points, "size": 3, "opacity": .85,
            "pressure": "both", "hardness": .4, "grain": 0, "color": "#a83c22", **extra}


def eraser(points, **extra):
    return {"id": "e", "layer": "base", "tool": "erase", "points": points, "size": 2, "opacity": .9,
            "pressure": "none", "hardness": 1, "grain": 0, **extra}


def stamp(kind, points, **extra):
    return {"id": f"s-{kind}", "layer": "base", "tool": "stamp", "points": points, "size": 1.5, "opacity": 1,
            "pressure": "size", "stamp": kind, "seed": 4242, "spacing": .4, "jitter": .6, "scale_jitter": .3,
            "snow": 2, **({"asset": "art-1"} if kind == "art" else {}), **extra}


def as_lists(rows):
    return [list(row) for row in rows]


# ---------------------------------------------------------------------------
# Exact geometry
# ---------------------------------------------------------------------------

def test_the_hash_is_the_same_32_bit_integer_on_both_sides():
    rng = np.random.default_rng(1)
    triples = [[0, 0, 0], [2 ** 31 - 1, 599, 5], [2 ** 31 - 1, 0, 0], [1, 2 ** 31 - 1, 5], [4242, 5999, 3]]
    triples += [[int(s), int(i), int(k)] for s, i, k in zip(rng.integers(0, 2 ** 31, 3000),
                                                            rng.integers(0, 6000, 3000), rng.integers(0, 6, 3000))]
    theirs = browser(hash=triples)["hash"]
    ours = [[painting._mix(s), painting.rand(s, i, k)] for s, i, k in triples]
    assert theirs == ours
    # And the hash actually spreads: a constant would agree too.
    assert len({value for _, value in ours}) > len(ours) * .99


def test_walking_a_stroke_lands_on_the_same_positions():
    cases = []
    for points in PATHS.values():
        for ratio in RATIOS:
            for step in (1e-4, .0015, .02, .3):
                cases.append([points, ratio, step, 6000])
    # A limit that cuts the walk short, mid-segment and at the first point.
    cases += [[PATHS["backwards"], .5, 1e-4, 37], [PATHS["wobbly"], 1.0, 1e-4, 1]]
    theirs = browser(walk=cases)["walk"]
    ours = [as_lists(painting._walk(*case)) for case in cases]
    assert theirs == ours
    assert len(ours[-2]) == 37 and len(ours[-1]) == 1


@pytest.mark.parametrize("ratio", RATIOS)
def test_every_brush_and_eraser_lays_the_same_dabs(ratio):
    strokes = []
    for name, points in PATHS.items():
        for mode in painting.PRESSURE_MODES:
            strokes.append(brush(points, pressure=mode, size=.05 if name == "hairline steps" else 3))
            strokes.append(eraser(points, pressure=mode, size=25 if name == "zigzag" else 2))
    # Long and fine: stops at MAX_DABS on both sides.
    strokes.append(brush(PATHS["sheet corners"], size=.05, pressure="both"))
    theirs = browser(dabs=[[stroke, ratio] for stroke in strokes])["dabs"]
    ours = [as_lists(painting.dabs(stroke, ratio)) for stroke in strokes]
    assert theirs == ours
    assert len(ours[-1]) == painting.MAX_DABS


@pytest.mark.parametrize("kind", painting.STAMPS)
def test_every_stamp_scatters_to_the_same_places(kind):
    strokes = []
    for name, points in PATHS.items():
        for mode in painting.PRESSURE_MODES:
            strokes.append(stamp(kind, points, pressure=mode))
    strokes += [
        stamp(kind, PATHS["wobbly"], jitter=0, scale_jitter=0, seed=0, snow=0),
        stamp(kind, PATHS["backwards"], jitter=4, scale_jitter=1, seed=2 ** 31 - 1, snow=3, size=25, spacing=4),
        stamp(kind, PATHS["zigzag"], jitter=1, scale_jitter=.5, snow=1, opacity=.35, pressure="both"),
        # Fine and long: stops at MAX_STAMPS on both sides.
        stamp(kind, PATHS["sheet corners"], size=.05, spacing=.1),
    ]
    cases = [[stroke, ratio] for stroke in strokes for ratio in RATIOS]
    theirs = browser(scatter=cases)["scatter"]
    ours = [painting.scatter(stroke, ratio) for stroke, ratio in cases]
    assert theirs == ours
    assert max(len(placed) for placed in ours) == painting.MAX_STAMPS


@pytest.mark.parametrize("ratio", [.5, 1.5])
def test_paper_grain_is_the_same_noise(ratio):
    # Pixel centres of sheets and of tiles whose halo starts before the
    # sheet (negative positions), including exact lattice lines.
    xs = np.concatenate([np.linspace(-.05, 1.05, 211), np.arange(-3, 365) / 360])
    ys = np.concatenate([np.linspace(-.05, 1.05, 97), np.arange(-2, 12) / (360 * ratio)])
    grid = [[float(x), float(y)] for x in xs[::3] for y in ys]
    theirs = browser(grain={"points": grid, "ratio": ratio})["grain"]
    ours = painting._grain(np.array([x for x, _ in grid]), np.array([y for _, y in grid]), ratio)
    assert theirs == ours.tolist()
    assert 0 <= ours.min() and ours.max() < 1 and ours.std() > .05


def _mutations():
    """Each field of each kind of stroke pushed to its limits and past them."""
    bases = [brush(PATHS["wobbly"]), eraser(PATHS["vertical"]), stamp("range", PATHS["zigzag"]), stamp("art", PATHS["dot"])]
    values = {
        "size": [.05, .049, 25, 25.01, 0, -1, "3", None],
        "opacity": [0, 1, 1.01, -.01, True],
        "hardness": [0, 1, 1.5, "1"], "grain": [0, 1, -.1],
        "spacing": [.1, .09, 4, 4.5], "jitter": [0, 4, 4.01], "scale_jitter": [0, 1, 1.2],
        "seed": [0, 2 ** 31 - 1, 2 ** 31, -1, 1.5, True, "7"], "snow": [0, 3, 4, -1, 2.5, False],
        "pressure": ["both", "size", "opacity", "none", "tilt", ""],
        "color": ["#A83C22", "#a83c2", "#a83c22ff", "red", "#gggggg"],
        "stamp": [*painting.STAMPS, "dragon", ""], "id": ["a" * 80, "a" * 81, "", "x y", "ok_-9"],
        "layer": ["base", "missing"], "asset": ["art-1", "art-2", "", 5],
        "points": [[[0, 0, 0]], [[100, 100, 1]], [[100.01, 0, 1]], [[0, -0.01, 1]], [[0, 0, 1.01]], [[1, 2]],
                   [], [[1, 1, 1]] * 256, [[1, 1, 1]] * 257, [[1, 1, "1"]], [[1, 1, None]]],
    }
    cases = []
    for base in bases:
        for key, options in values.items():
            for value in options:
                if key in base:
                    cases.append([dict(base, **{key: value})])
        cases.append([{k: v for k, v in base.items() if k != "size"}])
        cases.append([dict(base, extra=1)])
    return cases


def test_both_sides_accept_and_refuse_the_same_strokes():
    cases = _mutations()
    theirs = browser(validate=cases)["validate"]
    refused_here = []
    for case, answer in zip(cases, theirs):
        try:
            kept = painting.clean(case, ["base"], ["art-1"])
        except (ValueError, TypeError, KeyError):
            refused_here.append(True)
            assert "error" in answer, f"the browser accepts what the server refuses: {json.dumps(case)[:200]}"
        else:
            refused_here.append(False)
            assert answer.get("ok") == kept, f"the browser refuses or alters what the server keeps: {json.dumps(case)[:200]}"
    assert 30 < sum(refused_here) < len(cases) - 30


def test_both_sides_measure_the_same_sheet():
    cases = [[{}, []], [{"scene": {"space": "local"}}, []], [{"scene": {"canvas": "square"}}, ["scene"]],
             [{"scene": {"canvas": "tall"}}, ["scene_grid"]], [{"scene": {"canvas": "portrait", "space": "auto"}}, ["objects"]]]
    cases += [[{"scene": {"space": "local", "canvas": canvas}}, []]
              for canvas in [*map_scene.CANVASES, "16:9", "9:16", "99:50", "50:99", "1:1", "3:2"]]
    theirs = browser(ratio=cases)["ratio"]
    assert theirs == [painting.sheet_ratio(appearance, layers) for appearance, layers in cases]


# ---------------------------------------------------------------------------
# Brush and eraser pixels
# ---------------------------------------------------------------------------

def _random_strokes(seed, count=14):
    rng = np.random.default_rng(seed)
    strokes = []
    for index in range(count):
        tool = ("brush", "erase")[index % 3 == 2]
        points = random_path(rng, int(rng.integers(1, 30)), spread=float(rng.uniform(5, 120)))
        common = {"id": f"r{index}", "points": points, "size": round(float(rng.choice([.05, .4, 1.5, 4, 12, 25])), 2),
                  "opacity": round(float(rng.choice([0, .2, .85, 1])), 2),
                  "pressure": str(rng.choice(painting.PRESSURE_MODES)),
                  "hardness": round(float(rng.choice([0, .4, 1])), 2), "grain": round(float(rng.choice([0, 0, .3, 1])), 2)}
        if tool == "brush":
            strokes.append(brush(**common, color="#%06x" % int(rng.integers(0, 2 ** 24))))
        else:
            strokes.append(eraser(**common))
    return strokes


def _start(rng, rows, cols):
    start = rng.integers(0, 256, (rows, cols, 4), dtype=np.uint8)
    start[: rows // 4, :, 3] = 0       # transparent ground
    start[rows // 2:, : cols // 5, 3] = 255  # opaque ground
    return start


@pytest.mark.parametrize("seed,ratio,size,origin,tile", [
    (3, .5, (257, 129), (0, 0), None),                  # a whole odd-sized map sheet
    (5, 2 / 3, (240, 160), (0, 0), None),                # a 3:2 scene
    (7, .5, (400, 200), (-16, -16), (150, 120)),         # a tile whose halo starts before the sheet
    (9, 1.5, (180, 270), (97, 131), (120, 160)),         # a tile running past the sheet's far corner
    (11, 2.0, (90, 180), (0, 0), None),                  # a tall scene, brushes larger than the sheet
])
def test_brushes_and_erasers_paint_the_same_pixels(seed, ratio, size, origin, tile):
    width, height = size
    cols, rows = tile or size
    strokes = _random_strokes(seed)
    start = _start(np.random.default_rng(seed + 100), rows, cols)
    theirs = browser(paint={"cols": cols, "rows": rows, "width": width, "height": height, "ratio": ratio,
                            "origin": list(origin), "start": b64(start), "strokes": strokes})["paint"]
    ours = start.copy()
    for stroke in strokes:
        painting.paint_stroke(ours, stroke, width, height, ratio, origin)
    theirs = unb64(theirs, ours.shape)
    differs = np.argwhere((theirs != ours).any(axis=2))
    assert not len(differs), f"{len(differs)} pixels differ, first at row/col {differs[0].tolist()}"
    assert (ours != start).any(axis=2).mean() > .05  # the strokes did paint something


# ---------------------------------------------------------------------------
# Stamp compositing
# ---------------------------------------------------------------------------

_TREE_NAMES = {index: name for name, index in {**painting.TREE_STAMPS, **painting.PAINTED_TREE_STAMPS}.items()}


def _sprite_pixels(key, w, h):
    rng = np.random.default_rng(zlib.crc32(key.encode()))
    data = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    alpha = rng.choice([0, 0, 40, 128, 255, 255, 255], size=(h, w)).astype(np.uint8)
    data[..., 3] = alpha
    return data


class _RecordingArt:
    """Stands in for the Illustrated and painted stamp sets: a deterministic
    sprite per request, remembered under the key the browser would ask for."""

    def __init__(self):
        self.sheet = {}

    def _sprite(self, name, variant, size, mirror, tall):
        key = f"{name}:{variant}:{'true' if mirror else 'false'}:{size}"
        w, h = (max(1, size * 2 // 3), size) if tall else (size, max(1, size * 3 // 4))
        data = _sprite_pixels(key, w, h)
        ax, ay = w // 2 - 1 if w > 2 else 0, h - 1
        if mirror:
            data, ax = data[:, ::-1].copy(), w - 1 - ax
        self.sheet[key] = {"data": b64(data), "width": w, "height": h, "ax": ax, "ay": ay}
        return Image.fromarray(data, "RGBA"), ax, ay

    def tree(self, index, variant, size, mirror):
        return self._sprite(_TREE_NAMES[index], variant, size, mirror, True)

    def mountain(self, variant, size, snow, mirror):
        return self._sprite(f"mountain-{snow}", variant, size, mirror, False)

    def hill(self, variant, size, mirror):
        return self._sprite("hill", variant, size, mirror, False)

    def volcano(self, variant, size, mirror):
        return self._sprite("volcano", variant, size, mirror, False)

    def dune(self, variant, size, mirror):
        return self._sprite("dune", variant, size, mirror, False)

    def place(self, kind, variant, size, mirror):
        return self._sprite(kind, variant, size, mirror, False)


def _art_reader(asset, px):
    return Image.fromarray(_sprite_pixels(f"asset:{asset}", 40, 28), "RGBA")


def _stamps_both_ways(strokes, ratio, width, height, origin=(0, 0), tile=None, seed=0):
    cols, rows = tile or (width, height)
    instances = [item for stroke in strokes for item in painting.scatter(stroke, ratio)]
    start = _start(np.random.default_rng(seed), rows, cols)
    art, sprites = _RecordingArt(), {}
    image = Image.fromarray(start.copy(), "RGBA")
    painting.paint_stamps(image, instances, width, height, art, origin, _art_reader, sprites)
    table = dict(art.sheet)
    for (asset, w, mirror), (sprite, ax, ay) in sprites.items():
        table[f"art:{asset}:{'true' if mirror else 'false'}:{w}"] = {
            "data": b64(np.asarray(sprite)), "width": sprite.width, "height": sprite.height, "ax": ax, "ay": ay}
    result = browser(stamps={"cols": cols, "rows": rows, "width": width, "height": height, "origin": list(origin),
                             "start": b64(start), "instances": instances, "sprites": table})["stamps"]
    return start, np.asarray(image), unb64(result["pixels"], start.shape), result


def _assert_composited_alike(start, ours, theirs):
    difference = np.abs(ours.astype(int) - theirs.astype(int))
    worst = np.unravel_index(int(np.argmax(difference)), difference.shape)
    assert difference.max() <= 1, f"stamps differ by {difference.max()} at row/col/channel {list(worst)}"
    # Same footprint: every pixel one side drew, the other drew too (bar
    # sprite pixels whose alpha rounds to nothing on the export side).
    drawn_ours, drawn_theirs = (ours != start).any(axis=2), (theirs != start).any(axis=2)
    assert (drawn_ours != drawn_theirs).mean() < .002
    assert drawn_ours.mean() > .02


def test_stamp_sizes_and_anchors_match_the_minimums():
    """The browser hard-codes the export's smallest stamp sizes."""
    source = MODULE.read_text(encoding="utf-8")
    assert f"MIN_TREE_PX = {map_illustration.MIN_TREE_PX}," in source
    assert f"MIN_RELIEF_PX = {map_illustration.MIN_RELIEF_PX};" in source


@pytest.mark.parametrize("kinds,ratio,size", [
    (("forest", "range", "volcano", "reeds"), .5, (420, 210)),
    (("swamp", "grass", "dune", "town", "city", "castle", "ruins"), 2 / 3, (360, 240)),
    (("pine", "broadleaf", "tropical", "dead", "mountain", "hill", "art"), 1.0, (300, 300)),
])
def test_stamps_composite_alike_on_both_sides(kinds, ratio, size):
    width, height = size
    strokes = []
    for index, kind in enumerate(kinds):
        points = PATHS[list(PATHS)[index % len(PATHS)]] if index % 2 else line(5, 10 + 12 * index, 95, 20 + 12 * index, n=12)
        strokes.append(stamp(kind, points, id=f"k{index}", seed=index * 7919, size=3 if kind != "art" else 5,
                             pressure=painting.PRESSURE_MODES[index % 4], opacity=(1, .6, .25)[index % 3],
                             snow=index % 4, jitter=.6 + index % 3))
    start, ours, theirs, result = _stamps_both_ways(strokes, ratio, width, height, seed=len(kinds))
    assert result["missing"] == [] and result["complete"]
    _assert_composited_alike(start, ours, theirs)


def test_stamps_cut_by_a_tile_land_where_they_do_on_the_sheet():
    strokes = [stamp("range", line(5, 30, 95, 70, n=20), size=4), stamp("forest", PATHS["zigzag"], id="f", size=2.5)]
    start, ours, theirs, result = _stamps_both_ways(strokes, .5, 400, 200, origin=(-16, 37), tile=(230, 120), seed=4)
    assert result["missing"] == [] and result["complete"]
    _assert_composited_alike(start, ours, theirs)


@pytest.mark.parametrize("kind,size,width", [
    ("pine", .5, 900),      # a tree 4.5 px tall
    ("mountain", 1.25, 360),  # a peak 4.5 px wide (raised to the 6 px floor either way)
    ("hill", 1.25, 600),    # a hill 7.5 px wide
    ("town", .5, 1300),     # a town 6.5 px wide
    ("art", .5, 1700),      # artwork 8.5 px wide
])
def test_a_stamp_on_a_half_pixel_is_drawn_at_the_same_size(kind, size, width):
    """Both sides round half up. Python's ``round`` rounds half to even, so a
    4.5 px tree was drawn 4 px tall in the export and 5 px in the browser."""
    stroke = stamp(kind, [[50, 50, 1]], size=size, pressure="none", scale_jitter=0, snow=0)
    (instance,) = painting.scatter(stroke, .5)
    assert instance["size"] * width % 1 == .5
    start, ours, theirs, result = _stamps_both_ways([stroke], .5, width, width // 2, seed=1)
    assert result["missing"] == [], f"the browser asked for {result['missing']}, the export drew another size"
    assert np.abs(ours.astype(int) - theirs.astype(int)).max() <= 1 and (ours != start).any()


def test_artwork_is_drawn_at_the_browsers_size_and_anchor():
    """The browser rounds an artwork's width, then scales the height by it;
    the export scaled the unrounded width, so a 40 x 28 picture drawn 7.6 px
    wide was 5 px tall in the export and 6 in the browser."""
    source = _art_reader("art-1", 0)
    cases, ours = [], []
    for width in (1300, 1440, 1520, 1700, 2600, 3000, 9000):
        stroke = stamp("art", [[50, 50, 1]], size=.5, pressure="none", scale_jitter=0, snow=0)
        for mirror in (False, True):
            (instance,) = painting.scatter(stroke, .5)
            instance["mirror"] = mirror
            sprites = {}
            sprite, ax, ay = painting.stamp_sprite(None, instance, width, _art_reader, sprites)
            ((_, drawn_px, _),) = sprites
            cases.append([{"art": True, "width": source.width, "height": source.height}, drawn_px, mirror])
            ours.append({"w": sprite.width, "h": sprite.height, "ax": ax, "ay": ay})
    assert browser(frame=cases)["frame"] == ours
