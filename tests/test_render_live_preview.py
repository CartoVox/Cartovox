"""The live preview: the browser lays colour, opacity, blend and filter on the
server's drawn layers and must arrive at the server's own preview."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import textwrap

import numpy as np
from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from world import cartography, render_studio as rs  # noqa: E402
from test_render_studio import _synthetic_fields  # noqa: E402

MODULE = (ROOT / "web" / "render-live-preview.js").as_posix()
NODE = shutil.which("node")

#: Looks that exercise every part the browser lays on: a flat colour, a
#: tint, opacities, every blend mode and both filters.
LOOKS = {
    "plain": ({}, "none"),
    "styled": ({"coastline": {"color": "#aa3311", "opacity": .55},
                "relief": {"opacity": .4},
                "rivers": {"color": "#2266cc", "blend": "screen"},
                "land": {"blend": "overlay", "opacity": .9}}, "none"),
    "blends": ({"biomes": {"blend": "soft-light", "opacity": .7},
                "realms": {"blend": "color-burn", "opacity": .5},
                "lakes": {"blend": "darken"}, "graticule": {"blend": "lighten", "color": "#ffffff"},
                "borders": {"blend": "multiply", "color": "#663300"}}, "sepia"),
    "grey": ({"coastline": {"opacity": .3}}, "grayscale"),
}
LAYERS = ["ocean", "land", "biomes", "realms", "relief", "lakes", "rivers",
          "coastline", "borders", "graticule", "labels", "settlements"]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("live-world")
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **_synthetic_fields())
    with open(os.path.join(str(directory), "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 11, "radius_km": 6100.0, "river_threshold_km2": 20000.0}, handle)
    with open(os.path.join(str(directory), "world_summary.json"), "w", encoding="utf-8") as handle:
        json.dump({"cradles": [{"row": 12, "col": 20, "suitability": 1.0}],
                   "towns": [{"row": 14 + i, "col": 22 + i, "suitability": .5} for i in range(6)],
                   "names": {"cities": {"C1": "Harrowmoot", **{f"t{i + 1}": f"Town {i + 1}" for i in range(6)}}}},
                  handle)
    return str(directory)


def _appearance(styles, filter_name):
    return {"layer_styles": json.loads(json.dumps(styles)), "filter": filter_name}


def _package(world, appearance, width):
    header, sheets = rs.preview_layers(world, width=width, layers=LAYERS, appearance=appearance)
    offset = 0
    for entry, sheet in zip(header["layers"], sheets):
        entry.update(offset=offset, length=sheet.nbytes)
        offset += sheet.nbytes
    header["encoding"] = "raw"
    head = json.dumps(header).encode("utf-8")
    return struct.pack("<I", len(head)) + head + b"".join(sheet.tobytes() for sheet in sheets)


def _node(script, *inputs):
    source = textwrap.dedent(f"""
        const live = require({json.dumps(MODULE)});
        const fs = require('fs');
        (async () => {{ {script} }})().then(value => process.stdout.write(JSON.stringify(value)),
          error => {{ process.stderr.write(String(error.stack || error)); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source, *inputs], capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def _browser_sheet(tmp_path, package, settings):
    """The live preview's picture for `settings`, drawn by the browser module."""
    source = tmp_path / "package.bin"
    source.write_bytes(package)
    target = tmp_path / "browser.png"
    _node("""
      const bytes = fs.readFileSync(process.argv[1]);
      const settings = JSON.parse(process.argv[2]);
      let shown = null;
      const preview = live.create({settings: () => settings, worldId: () => 'w',
        fetchLayers: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length),
        show: frame => { shown = frame.png(); }});
      await preview.open();
      fs.writeFileSync(process.argv[3], shown);
      return true;
    """, str(source), json.dumps(settings), str(target))
    with Image.open(target) as image:
        return np.asarray(image.convert("RGBA")).astype(np.int16)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("look", sorted(LOOKS))
def test_the_browser_sheet_matches_the_server_preview(world, tmp_path, look):
    styles, filter_name = LOOKS[look]
    appearance = _appearance(styles, filter_name)
    width = 512
    server = tmp_path / "server.png"
    rs.preview(world, str(server), width=width, layers=LAYERS, appearance=appearance)
    with Image.open(server) as image:
        expected = np.asarray(image.convert("RGBA")).astype(np.int16)
    drawn = _browser_sheet(tmp_path, _package(world, appearance, width),
                           {"layers": LAYERS, "appearance": appearance})
    difference = np.abs(drawn - expected)
    assert drawn.shape == expected.shape
    # The same arithmetic in float64 rather than float32 may land a value
    # one step either side of a whole number before it is truncated.
    assert difference.max() <= 1, (look, int(difference.max()))
    assert difference.mean() < .05


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_colour_tweak_is_painted_from_the_layers_in_hand(world, tmp_path):
    """Colour, opacity, blend, filter and hiding a layer need no new layers;
    a line width does, and so does showing a layer the browser never had."""
    appearance = _appearance(LOOKS["styled"][0], "none")
    source = tmp_path / "package.bin"
    source.write_bytes(_package(world, appearance, 256))
    result = _node("""
      const bytes = fs.readFileSync(process.argv[1]);
      let settings = {layers: JSON.parse(process.argv[2]), appearance: JSON.parse(process.argv[3])};
      const fetched = [], timers = [];
      const preview = live.create({settings: () => settings, worldId: () => 'w',
        setTimeout: fn => { timers.push(fn); return timers.length; }, clearTimeout: () => {},
        fetchLayers: async body => { fetched.push(body.only || 'all');
          return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length); },
        show: () => {}});
      await preview.open();
      const tweak = change => { settings = JSON.parse(JSON.stringify(settings)); change(settings); return preview.update(); };
      const styles = s => s.appearance.layer_styles;
      return {
        colour: tweak(s => { styles(s).coastline.color = '#00ff00'; }),
        tint: tweak(s => { styles(s).rivers.opacity = .2; styles(s).relief.blend = 'darken'; }),
        filter: tweak(s => { s.appearance.filter = 'sepia'; }),
        hide: tweak(s => { s.layers = s.layers.filter(id => id !== 'graticule'); }),
        reshow: tweak(s => { s.layers.push('graticule'); }),
        settlementsHidden: tweak(s => { s.layers = s.layers.filter(id => id !== 'settlements'); }),
        width: tweak(s => { styles(s).coastline.width = 2; }),
        waitingAfterWidth: preview.stats().waiting,
        unseen: (settings = JSON.parse(JSON.stringify(settings)), styles(settings).coastline.width = 3,
                 [preview.update({redraw: false}), preview.active()]),
        timers: timers.length, fetched,
        paint: preview.stats().paintMs >= 0, waiting: preview.stats().waiting,
      };
    """, str(source), json.dumps(LAYERS), json.dumps(appearance))
    assert result["colour"] == "instant"
    assert result["tint"] == "instant"
    assert result["filter"] == "instant"
    assert result["hide"] == "instant"
    assert result["reshow"] == "instant"
    # Labels read whether settlements are drawn: painted now, redrawn after.
    assert result["settlementsHidden"] == "instant-pending"
    assert result["width"] == "pending"
    # A preview out of sight is let go rather than redrawn for every edit.
    assert result["unseen"] == ["inactive", False]
    assert result["fetched"] == ["all"] and result["timers"] == 2 and result["paint"]
    assert result["waitingAfterWidth"] and not result["waiting"]


def test_the_split_finish_is_the_server_finish(world):
    """`_drawn_layer` then the browser's part is `finish_layer`, for every kind."""
    appearance = cartography.clean_appearance(_appearance(LOOKS["styled"][0], "none"), rs.LAYER_IDS)
    plan_data = {"appearance": appearance, "map_style": "natural", "layer_ids": LAYERS}
    rng = np.random.default_rng(4)
    pixels = rng.integers(0, 256, (16, 16, 4), dtype=np.uint8)
    for layer in ("coastline", "rivers", "labels", "mountains"):
        spec = appearance["layer_styles"].setdefault(layer, {})
        spec.update(color="#3366aa", opacity=.45)
        whole = cartography.finish_layer(pixels, plan_data, layer)
        drawn = rs._drawn_layer(pixels, plan_data, layer).astype(np.float64)
        kind = rs.live_colour(plan_data, layer)
        if kind == "tint":
            drawn[..., :3] = cartography.recolour(drawn.astype(np.uint8), "#3366aa")
        elif kind == "flat":
            drawn[..., :3] = (0x33, 0x66, 0xaa)
        drawn[..., 3] = np.rint(drawn[..., 3] * .45)
        assert np.array_equal(drawn.astype(np.uint8), whole), layer


def _only_package(world, appearance, width, only):
    header, sheets = rs.preview_layers(world, width=width, layers=LAYERS, appearance=appearance, only=only)
    offset = 0
    for entry, sheet in zip(header["layers"], sheets):
        entry.update(offset=offset, length=sheet.nbytes)
        offset += sheet.nbytes
    header["encoding"] = "raw"
    head = json.dumps(header).encode("utf-8")
    return struct.pack("<I", len(head)) + head + b"".join(sheet.tobytes() for sheet in sheets)


def test_the_server_names_what_each_layer_reads_of_other_layers_styles(world):
    header, _sheets = rs.preview_layers(world, width=256, layers=[*LAYERS, "legend", "compass"], only=[])
    reads = header["style_reads"]
    assert reads["labels"] == ["settlements"] and reads["legend"] == ["*"]
    assert set(reads["compass"]) == {"labels", "captions", "border"}
    assert "coastline" not in reads and "rivers" not in reads


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_line_width_redraws_only_its_layer_and_the_sheet_matches_the_server(world, tmp_path):
    """A width asks for its own layer (and those drawn from its style) and
    keeps the rest; the sheet it then paints is the server's preview."""
    width = 256
    before = _appearance(LOOKS["styled"][0], "none")
    after = json.loads(json.dumps(before))
    after["layer_styles"]["coastline"]["width"] = 2.5
    full = tmp_path / "full.bin"
    full.write_bytes(_package(world, before, width))
    part = tmp_path / "part.bin"
    part.write_bytes(_only_package(world, after, width, ["coastline"]))
    target = tmp_path / "browser.png"
    result = _node("""
      const read = path => { const bytes = fs.readFileSync(path);
        return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length); };
      let settings = {layers: JSON.parse(process.argv[3]), appearance: JSON.parse(process.argv[4])};
      const fetched = [], timers = [];
      let shown = null;
      const preview = live.create({settings: () => settings, worldId: () => 'w',
        setTimeout: fn => { timers.push(fn); return timers.length; }, clearTimeout: () => {},
        fetchLayers: async body => { fetched.push(body.only || 'all');
          return read(body.only ? process.argv[2] : process.argv[1]); },
        show: frame => { shown = frame; }});
      await preview.open();
      const restyle = change => { const copy = JSON.parse(JSON.stringify(settings)); change(copy);
        return live.restyled(settings, copy, {colour: new Map(), shared: new Set(), colourRead: false,
          layerIds: settings.layers, styleReads: new Map([['labels', ['settlements']]])}); };
      const sizes = restyle(s => { s.appearance.layer_styles.settlements = {size: 2}; });
      const beyond = restyle(s => { s.appearance.layer_styles.coastline.width = 3; s.appearance.contour_interval = 900; });
      settings = {layers: settings.layers, appearance: JSON.parse(process.argv[5])};
      const state = preview.update();
      timers.shift()();
      for (let i = 0; i < 40; i += 1) await new Promise(done => setImmediate(done));
      fs.writeFileSync(process.argv[6], shown.png());
      return {state, fetched, sizes, beyond};
    """, str(full), str(part), json.dumps(LAYERS), json.dumps(before), json.dumps(after), str(target))
    assert result["state"] == "pending"
    assert result["fetched"] == ["all", ["coastline"]]
    # A symbol's size moves the names; anything beyond styles redraws all.
    assert result["sizes"] == ["labels", "settlements"]
    assert result["beyond"] is None
    server = tmp_path / "server.png"
    rs.preview(world, str(server), width=width, layers=LAYERS, appearance=after)
    with Image.open(server) as image:
        expected = np.asarray(image.convert("RGBA")).astype(np.int16)
    with Image.open(target) as image:
        drawn = np.asarray(image.convert("RGBA")).astype(np.int16)
    assert np.abs(drawn - expected).max() <= 1
