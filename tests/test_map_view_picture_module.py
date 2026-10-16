"""The map as shown: what the Export menu's on-screen chip says it holds,
and the address it draws from.

The pixels themselves are proved in the browser
(tests/e2e/test_save_view_and_rivers_flow.py); these hold the plan to the
screen.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(body):
    source = textwrap.dedent(f"""
      const picture = require({json.dumps((WEB / 'map-view-picture.js').as_posix())});
      const extras = require({json.dumps((WEB / 'map-extras.js').as_posix())});
      const density = require({json.dumps((WEB / 'map-density.js').as_posix())});
      (async () => {{
      {body}
      }})().catch(error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else None


def _context(extra=""):
    return """
      const nodes = new Map();
      const option = (value, text) => ({ value, textContent: text });
      nodes.set('map-projection-select', { options: [option('equirectangular', 'Stretched'),
        option('mercator', 'Mercator'), option('gott', 'Two hemispheres')] });
      const overlay = (id, hidden, count) => ({ id, childElementCount: count,
        classList: { contains: name => name === 'hidden' && overlay.hidden.has(id) } });
      overlay.hidden = new Set(['lore-map-overlay', 'deposit-map-overlay']);
      nodes.set('lore-map-overlay', overlay('lore-map-overlay', true, 3));
      nodes.set('deposit-map-overlay', overlay('deposit-map-overlay', true, 2));
      nodes.set('map-point-overlay', overlay('map-point-overlay', false, 0));
      const doc = { getElementById: id => nodes.get(id) || null };
      const view = { id: 'biomes', title: 'Biomes', available: true, layout: 'world-map',
        projection: { id: 'equirectangular', label: 'Equirectangular (Plate Carrée)' },
        resolution: { mode: 'saved_field_rerender', selector: true, current_scale: 1,
          supported_scales: [1, 2, 3, 4], endpoint: '/api/worlds/w/scaled', view: 'biomes' } };
      const state = { activeWorldId: 'w', activeLayer: 'biomes', activeWorldData: {},
        mapPresentation: { projection: 'equirectangular', rivers: false },
        mapDetailActiveUrl: '/api/worlds/w/dynamic-map?view=biomes&projection=equirectangular'
          + '&appearance=natural&include=_none&rivers=0&centre_lon=12&key=1',
        mapDetailActiveScale: 1 };
      let centre = 90;
      let grid = { lines: 'M 0 0', label: '10° grid' };
      const plan = picture.create({ document: doc, window: globalThis, state, URL,
        currentMapView: () => view, mapViewUrl: () => state.mapDetailActiveUrl,
        dynamicMapFilter: () => ({ variant: null }), extras: () => ({ gridDrawing: () => grid }),
        projection: { centreLongitude: () => centre }, density });
    """ + extra


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_label_says_the_map_is_saved_as_shown():
    result = _run(_context() + """
      const first = plan.describe();
      // Borders and places showing, then the deposit pins as well; an empty
      // overlay (no numbered pins placed) is not part of the map.
      overlay.hidden.delete('lore-map-overlay');
      const borders = plan.describe();
      overlay.hidden.delete('deposit-map-overlay');
      const pinned = plan.describe();
      overlay.hidden.add('lore-map-overlay'); overlay.hidden.add('deposit-map-overlay');
      grid = null; centre = -40.04;
      view.projection = { id: 'mercator', label: 'Mercator' };
      const mercator = plan.describe();
      view.layout = 'atlas-plate';
      const plate = plan.describe();
      view.layout = 'world-map'; state.activeLayer = 'relief';
      process.stdout.write(JSON.stringify({ first: [first.label, first.projection, first.grid],
        borders: [borders.label, borders.overlays], pinned: [pinned.label, pinned.overlays],
        mercator: [mercator.label, mercator.projection, mercator.turned], plate, none: plan.describe() }));
    """)
    assert result["first"] == ["Current map as shown: Stretched, turned 90° E, 10° grid",
                               "equirectangular", True]
    assert result["borders"] == [
        "Current map as shown: Stretched, turned 90° E, 10° grid, borders and places", ["lore-map-overlay"]]
    assert result["pinned"] == [
        "Current map as shown: Stretched, turned 90° E, 10° grid, borders and places, pins",
        ["lore-map-overlay", "deposit-map-overlay"]]
    assert result["mercator"] == ["Current map as shown: Mercator, turned 40° W", "mercator",
                                  "turned 40° W"]
    # A plate keeps its own projection: its chip saves as the others do.
    assert result["plate"] is None
    assert result["none"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_picture_is_the_viewers_own_address_drawn_denser_and_turned():
    result = _run(_context() + """
      centre = 40.123;
      const turned = plan.pictureAddress(view);
      centre = 0;
      const unturned = plan.pictureAddress(view);
      view.turnable = false; centre = 75;
      const fixed = plan.pictureAddress(view);
      view.turnable = true; view.resolution = { mode: 'original_only' };
      const original = plan.pictureAddress(view);
      process.stdout.write(JSON.stringify({ turned, unturned, fixed, original }));
    """)
    turned = result["turned"]
    assert turned["scale"] == 2
    assert turned["url"].startswith("/api/worlds/w/scaled?")
    for kept in ("view=biomes", "scale=2", "projection=equirectangular",
                 "appearance=natural", "include=_none", "rivers=0", "centre_lon=40.12"):
        assert kept in turned["url"], kept
    # The download key and the viewer's old turn are not part of the map.
    assert "key=" not in turned["url"] and "centre_lon=12" not in turned["url"]
    assert "centre_lon" not in result["unturned"]["url"]
    assert "centre_lon" not in result["fixed"]["url"]
    # A map that cannot be drawn denser is saved as it is shown.
    assert result["original"]["url"].startswith("/api/worlds/w/dynamic-map?")
    assert result["original"]["scale"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_file_names_read_world_map_projection_turn():
    result = _run("""
      process.stdout.write(JSON.stringify([
        picture.fileName(['Runwaldestad', 'Biomes', 'Mercator', 'turned 90° E']),
        picture.fileName(['Ash/Vale: "North"', 'Species & varieties', '']),
        picture.fileName(['', '', '']),
        picture.longitudeText(-120.04), picture.longitudeText(0)]));
    """)
    assert result == ["Runwaldestad - Biomes - Mercator - turned 90° E.png",
                      "Ash Vale North - Species & varieties.png",
                      "Map view.png", "120° W", "0°"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_greyscale_is_the_luma_the_server_writes():
    """The same fixed-point ITU-R 601 luma as Pillow's convert('L'), which
    world/heightmap.py greyscale_copy uses for the other chips."""
    result = _run("""
      const data = new Uint8ClampedArray([255, 0, 0, 255, 0, 255, 0, 128, 0, 0, 255, 0, 12, 200, 99, 255]);
      const ctx = { getImageData: () => ({ data }), putImageData() {} };
      picture.greyscale(ctx, 4, 1);
      process.stdout.write(JSON.stringify([...data]));
    """)
    from PIL import Image
    pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (12, 200, 99)]
    image = Image.new("RGB", (4, 1))
    image.putdata(pixels)
    luma = [image.convert("L").getpixel((x, 0)) for x in range(4)]
    assert result == [value for grey, alpha in zip(luma, (255, 128, 0, 255))
                      for value in (grey, grey, grey, alpha)]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_saved_grid_is_the_grid_the_screen_tiles():
    """The screen tiles an SVG pattern from the sheet's corner; the saved
    picture lays the same tiles down one by one."""
    result = _run("""
      const square = extras.gridLines('square', '10', 6371, null);
      const verticals = (square.lines.match(/V 500/g) || []).length;
      const horizontals = (square.lines.match(/H 1000/g) || []).length;
      const hex = extras.gridLines('hex', '1000', 6371, null);
      const hexes = (hex.lines.match(/Z/g) || []).length;
      const tile = extras.gridPatternMarkup('hex', '1000', 6371);
      const oval = { isActive: () => true, activeId: () => 'equal-earth', centreLongitude: () => 0,
        activeToFraction: (lon, lat) => ({ x: (lon + 180) / 360, y: (90 - lat) / 180 }),
        activeOutlines: () => null };
      const clipped = extras.gridLines('hex', '1000', 6371, oval);
      const projected = extras.gridLines('square', '30', 6371, oval);
      process.stdout.write(JSON.stringify({ verticals, horizontals, major: square.major,
        hexes, expected: 3 * (Math.ceil(1000 / tile.width) + 1) * (Math.ceil(500 / tile.height) + 1),
        clip: Boolean(clipped.clip && clipped.clip.length), projectedMajor: Boolean(projected.major),
        off: extras.gridLines('off', '10', 6371, null) }));
    """)
    # 10 degree squares: a line every 10 degrees from the sheet's left and
    # top edges, as the pattern's tiles draw them; the equator and the prime
    # meridian heavier.
    assert result["verticals"] == 36 and result["horizontals"] == 18
    assert result["major"] == "M 0 250 H 1000 M 500 0 V 500"
    assert result["hexes"] == result["expected"]
    assert result["clip"] is True and result["projectedMajor"] is True
    assert result["off"] is None
